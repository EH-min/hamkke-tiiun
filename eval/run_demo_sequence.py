"""시연용 연속 사진을 실제 서비스와 같은 단계·비교·일기 규칙으로 돌려 본다. Firestore·Storage에는 쓰지 않는다.

장면마다 사진 분석(understand_photos)은 한 번만 하고, 같은 분석 결과로 일기를 두 번 쓴다.
- before: 개선 전 일기 흐름 (개선 전 프롬프트 파일, 사실값 없음, 금지 표현 검사·재작성 없음)
- after: 지금 서비스 흐름 (graph.draft_request → draft_diary → graph.check_draft, 금지 표현이면 최대 3번까지 생성)
그래서 일기 차이는 프롬프트·규칙 차이만 보여 준다.

서비스와 같은 입력 조건 (2026-12-13 PR #68 리뷰 반영):
- recent_diaries: 개선 전·후 모두 빈 배열. 서버 load_context가 예전 이름이 섞일 수 있는 지난 일기를 넘기지 않는다.
  (graph.draft_request가 지난 기록의 단계 근거를 겹치지 않게 참고로 더한다. 서비스와 같다)
- before는 개선 전 전처리 그대로: 개선 후 넣은 활동 필터(수확 단계가 아닌데 harvest_taste면 빼기)를 적용하지 않는다.
- after가 최종 실패(AI_ERROR)하면 빈 일기로 바꾸지 않고 draft_error로 남긴다. 그 장면은 서비스에서 failed라
  저장된 기록(비교 사진·단계 달성일)에 넣지 않는다. 집계할 때 실패 장면은 성공 지표 분모에서 따로 센다.

사진 보호 (2026-12-13 PR #68 재리뷰 반영):
- 이 스크립트는 시연용 **생성 이미지 전용**이다. 실제 가족·아이 사진은 절대 넣지 않는다.
  서비스와 달리 Cloud Vision SafeSearch 검사를 거치지 않고, 정리한 사진 바이트를 바로 Vertex AI Gemini로 보낸다.
  아이가 보이는 사진은 서비스처럼 Cloud Vision 얼굴 감지(표정만, 신원 인식 없음)에도 보낸다.
- 그래서 --confirm-generated-images 를 붙여야만 Gemini를 부른다. 먼저 --dry-run 으로 보낼 폴더·장수·전송 대상을 확인한다.
- GCP_PROJECT·GEMINI_LOCATION·GEMINI_MODEL 은 기본값 없이 직접 지정해야 한다(서버 공용 클라이언트와 같은 규칙).
- 결과 파일이 이미 있으면 덮어쓰지 않고 멈춘다. 실행 중에 다른 실행이 같은 이름으로 먼저 썼으면
  덮어쓰지 않고 KST 시각을 붙인 새 이름으로 남긴다(eval/result_files.py).

사용법 (server/.venv 의 파이썬, GCP 인증 필요):
  python eval/run_demo_sequence.py <결과.json> [seq|gap] [사진폴더] [개선전_프롬프트.txt] --dry-run
  GCP_PROJECT=… GEMINI_LOCATION=… GEMINI_MODEL=… \
    python eval/run_demo_sequence.py <결과.json> [seq|gap] [사진폴더] [개선전_프롬프트.txt] --confirm-generated-images
사진폴더 기본값: eval/images/demo (단계별 하위 폴더에 PNG). 사진은 팀 공유 드라이브에서 받아 두고 저장소에 올리지 않는다.
개선전 프롬프트를 주지 않으면 before 일기는 만들지 않는다.
"""
import argparse
import glob
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "server"))

from agent import graph  # noqa: E402
from agent.graph import (  # noqa: E402
    STAGE_REASON_MAX_CHARS, STAGE_TO_STEP, STEP_RANK, _comparison_candidate, _max_stage_jump, previous_observation,
    check_draft, draft_request, quality_thresholds, stage_history,
)
from agent.vision import detect_emotion, draft_diary, sanitize_image, understand_photos  # noqa: E402
from app.services.kits import build_cultivation_schedule, get_kit  # noqa: E402
sys.path.insert(0, str(ROOT_DIR / "eval"))
from result_files import write_result_keeping_existing  # noqa: E402

parser = argparse.ArgumentParser(description="시연용 생성 이미지 연속 평가 (실제 가족 사진 금지)")
parser.add_argument("out_path", help="새 결과 JSON 경로 (이미 있으면 멈춤)")
parser.add_argument("scenario", nargs="?", default="seq", choices=["seq", "gap"])
parser.add_argument("photo_root", nargs="?", type=Path, default=ROOT_DIR / "eval" / "images" / "demo")
parser.add_argument("before_prompt", nargs="?", type=Path, default=None)
parser.add_argument("--confirm-generated-images", action="store_true",
                    help="사진폴더가 시연용 생성 이미지뿐임을 확인했다. 이 옵션이 있어야 Gemini를 부른다")
parser.add_argument("--dry-run", action="store_true", help="보낼 폴더·장수·전송 대상만 보여 주고 끝낸다")
args = parser.parse_args()
out_path = args.out_path
scenario = args.scenario
photo_root = args.photo_root
before_prompt = args.before_prompt
if Path(out_path).exists():
    sys.exit(f"결과 파일이 이미 있어요. 지난 평가 결과를 덮어쓰지 않도록 새 이름을 주세요: {out_path}")

KIT_ID = "vitamin_greens"
KIT = get_kit(KIT_ID)
PLANT = KIT["plant_name"]
PLANTED = date(2026, 11, 12)  # 05-agent.md 시연 시나리오: 발표일 12/22 기준 T−40
SCHEDULE = build_cultivation_schedule(KIT)
folders = sorted(glob.glob(f"{photo_root}/*/"))
# 05-agent.md 시연 12장면의 d(심은 날 0). gap은 심은 날 → 38일째 → 40일째.
SEQ_DAYS = [0, 5, 9, 13, 16, 19, 22, 25, 29, 33, 37, 40]
# 05-agent.md 표의 "저장 단계"
EXPECTED_STEPS = ["plant", "wait", "wait", "sprout", "sprout", "leaf", "leaf", "leaf", "leaf", "leaf", "harvest", "harvest"]
if scenario == "gap":
    plan = [(folders[0], 0, "plant"), (folders[7], 38, None), (folders[9], 40, None)]
else:
    if len(folders) != len(SEQ_DAYS):
        sys.exit(f"시연 장면 폴더가 {len(folders)}개예요. 12개여야 해요: {photo_root}")
    plan = list(zip(folders, SEQ_DAYS, EXPECTED_STEPS))

# 외부 API를 부르기 전에 무엇을 어디로 보내는지 먼저 보여 준다
photo_count = sum(len(glob.glob(f"{folder}*.png")) for folder, _, _ in plan)
print(
    f"사진폴더: {photo_root.resolve()}\n장면 {len(plan)}개 · 사진 {photo_count}장 (비교 사진으로 지난 장면 사진도 다시 보냄)\n"
    f"전송 대상: Vertex AI Gemini (GCP_PROJECT={os.getenv('GCP_PROJECT') or '(없음)'}, "
    f"GEMINI_LOCATION={os.getenv('GEMINI_LOCATION') or '(없음)'}, GEMINI_MODEL={os.getenv('GEMINI_MODEL') or '(없음)'})\n"
    "Cloud Vision SafeSearch 검사는 하지 않아요. 시연용 생성 이미지만 넣어야 해요.",
    file=sys.stderr,
)
if args.dry_run:
    sys.exit(0)
if not args.confirm_generated_images:
    sys.exit("생성 이미지만 들어 있는지 확인한 뒤 --confirm-generated-images 를 붙여 다시 실행하세요. 실제 가족 사진은 넣지 마세요.")
missing = [name for name in ("GCP_PROJECT", "GEMINI_LOCATION", "GEMINI_MODEL") if not os.getenv(name, "").strip()]
if missing:
    sys.exit(f"환경 변수를 직접 지정하세요(기본값 없음): {', '.join(missing)}")


_face_client = None


def face_client():
    global _face_client
    if _face_client is None:
        from google.cloud import vision
        _face_client = vision.ImageAnnotatorClient()
    return _face_client


def load(path: str) -> bytes:
    with open(path, "rb") as file:
        return sanitize_image(file.read(), path)


def after_draft(state: dict) -> tuple[str | None, int, list[str], dict, str | None]:
    """서비스와 같은 write_draft → check_draft 반복. 금지 표현 피드백을 다음 시도에 넘긴다.
    최종 실패면 (None, …, error_code)를 돌려준다."""
    feedback, attempt, feedbacks = "", 0, []
    while True:
        attempt += 1
        request = draft_request({**state, "draft_feedback": feedback})
        candidate = draft_diary(**request)
        result = check_draft({**state, "draft_candidate": candidate, "draft_attempt": attempt, "user": {}})  # 사진 subject 검사까지 서비스와 같게
        if result["draft_valid"]:
            return result["draft_text"], attempt, feedbacks, request["facts"], None
        if result.get("error_code") or attempt >= 3:
            return None, attempt, feedbacks, request["facts"], result.get("error_code", "AI_ERROR")
        feedback = result["draft_feedback"]
        feedbacks.append(feedback)


def before_draft(state: dict) -> str:
    """개선 전 흐름: 사실값 없이 개선 전 프롬프트로 한 번 생성한다(당시 check_draft는 빈 글·길이만 봤다).
    활동은 개선 전처럼 걸러내지 않고 분석 결과 그대로 넘긴다."""
    request = draft_request(state)
    request.pop("facts")
    request["analysis"]["activities"] = list(state["analysis"].get("activities", []))
    request["recent_diaries"] = []
    return draft_diary(**request, prompt_path=before_prompt)


# 평가 중 Firestore·Storage를 실수로 부르면 바로 멈추게 한다
no_cloud = [
    mock.patch.object(graph, "get_firestore_client", side_effect=RuntimeError("eval: Firestore 쓰지 않음")),
    mock.patch.object(graph, "get_storage_bucket", side_effect=RuntimeError("eval: Storage 쓰지 않음")),
]
for patch in no_cloud:
    patch.start()

saved: list[dict] = []
step_done_at: dict[str, str] = {}
results = []
for folder, day, expected_step in plan:
    record_date = (PLANTED + timedelta(days=day)).isoformat()
    files = sorted(glob.glob(f"{folder}*.png"))
    if not files:
        sys.exit(f"사진이 없어요: {folder}")
    photos = [{"index": k, "path": f} for k, f in enumerate(files)]
    images = {k: load(f) for k, f in enumerate(files)}

    # graph._comparison_photo 와 같은 규칙: 최근 기록부터 식물이 보이는 사진을 찾는다.
    comparison = None
    for previous in reversed(saved):
        selected = _comparison_candidate(previous["photos"])
        if selected is not None:
            comparison = {"record_date": previous["record_date"], "path": selected["path"]}
            break
    analysis = understand_photos(
        photos, PLANT, images, comparison, load(comparison["path"]) if comparison else None,
    ).model_dump(mode="json")
    if comparison is None:
        analysis.pop("change", None)
    # graph.understand_photos 와 같은 규칙: 아이가 보이는 사진만 Cloud Vision 얼굴 감지로 표정(기쁨·놀람)을 붙이고 mood를 만든다
    for observation in analysis["photos"]:
        if observation["subject"] in {"child", "both"}:
            emotion = detect_emotion(face_client(), images[observation["index"]])
            if emotion:
                observation["child_emotion"] = emotion
    emotions = {observation.get("child_emotion") for observation in analysis["photos"]}
    analysis["mood"] = ", ".join(item for item in ("joy", "surprise") if item in emotions)

    # graph.stage_gate 와 같은 규칙 (같은 함수 stage_history를 쓴다)
    if day == 0:
        step, trusted, candidate, base = "plant", True, "plant", "plant"
        previous_date = None
    else:
        base, base_date, previous_date = stage_history(saved, record_date, PLANTED.isoformat())
        candidate = STAGE_TO_STEP.get(analysis["growth_stage"], base)
        delta = STEP_RANK[candidate] - STEP_RANK[base]
        trusted = (
            analysis["stage_confidence"] >= float(os.getenv("STAGE_CONF_MIN", "0.7"))
            and 0 <= delta <= _max_stage_jump(base_date, record_date)
        )
        step = candidate if trusted else base
        if not trusted:
            analysis.pop("stage_reason", None)

    state = {
        "mode": "roadmap",
        "record": {"record_date": record_date, "kind": "roadmap", "analysis": analysis},
        "analysis": analysis,
        "user": {"tone": "parent"},
        "cultivation": {
            "kit_id": KIT_ID, "plant_name": PLANT, "plant_type": KIT["plant_type"],
            "planted_at": PLANTED.isoformat(), "current_step": base, "step_done_at": dict(step_done_at),
            "schedule": SCHEDULE,
        },
        "step": step, "base_step": base, "stage_trusted": trusted, "previous_record_date": previous_date,
        "previous_observation": previous_observation(saved, record_date),  # graph.stage_gate와 같게
        "recent_diaries": [],  # 서비스와 같게 (load_context)
    }
    draft, attempts, feedbacks, facts, draft_error = after_draft(state)
    draft_before = before_draft(state) if before_prompt else None
    if draft_error is None:
        # 서비스에서 저장되는 기록만 이후 장면의 비교 사진·단계 달성일에 쓴다
        if step in {"sprout", "leaf", "harvest"} and step not in step_done_at:
            step_done_at[step] = record_date
        stored_photos = [
            {**photo, "usable": True, "path": files[photo["index"]]} for photo in analysis["photos"]
        ]
        # graph._display_stage_reason 과 같은 규칙: 단계를 믿고 화면 한 줄 길이일 때만 기록에 근거를 저장한다
        reason = (analysis.get("stage_reason") or "").strip()
        shown_reason = reason if trusted and reason and len(reason) <= STAGE_REASON_MAX_CHARS else None
        # 서비스처럼 분석 결과(믿지 못한 단계의 근거는 뺀 것)와 단계 출처도 저장한다(graph.previous_observation이 쓴다)
        saved.append({
            "record_date": record_date, "step": step, "photos": stored_photos, "stage_reason": shown_reason,
            "stage_source": "date" if day == 0 else "ai" if trusted else "date",
            "analysis": {"stage_reason": reason} if trusted and reason else {},
        })
    change = analysis.get("change")
    row = {
        "name": os.path.basename(folder.rstrip("/")),
        "photo_count": len(files),
        "record_date": record_date,
        "day": day,
        "expected_step": expected_step,
        "ai_stage": analysis["growth_stage"],
        "conf": analysis["stage_confidence"],
        "saved_step": step,
        "trusted": trusted,
        "reason": analysis.get("stage_reason"),
        "compared_with": comparison["record_date"] if comparison else None,
        "change": change,
        "care": analysis.get("care_note"),
        "activities": analysis["activities"],
        "photos": [p["description"] for p in analysis["photos"]],
        "child_emotions": [p.get("child_emotion") for p in analysis["photos"]],
        "stage_reason": analysis.get("stage_reason"),
        "facts": facts,
        "draft_attempts": attempts,
        "draft_feedbacks": feedbacks,
        "draft_before": draft_before,
        "draft": draft,
        "draft_error": draft_error,
    }
    results.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)

# 시작할 때 검사한 뒤 다른 실행이 같은 이름으로 먼저 썼어도 덮어쓰지 않는다(새 이름으로 남김)
written = write_result_keeping_existing(Path(out_path), results)
if written != Path(out_path):
    print(f"같은 이름의 결과가 그사이 생겨서 덮어쓰지 않고 새 이름으로 남겼어요: {written}", file=sys.stderr)
