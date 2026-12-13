"""시연용 연속 사진을 실제 서비스와 같은 단계·비교·일기 규칙으로 돌려 본다. Firestore·Storage에는 쓰지 않는다.

장면마다 사진 분석(understand_photos)은 한 번만 하고, 같은 분석 결과로 일기를 두 번 쓴다.
- before: 개선 전 일기 흐름 (개선 전 프롬프트 파일, 사실값 없음, 금지 표현 검사·재작성 없음)
- after: 지금 서비스 흐름 (graph.draft_request → draft_diary → graph.check_draft, 금지 표현이면 최대 3번까지 생성)
그래서 일기 차이는 프롬프트·규칙 차이만 보여 준다.

서비스와 같은 입력 조건 (2026-12-13 PR #68 리뷰 반영):
- recent_diaries: 개선 전·후 모두 빈 배열. 서버 load_context가 예전 이름이 섞일 수 있는 지난 일기를 넘기지 않는다.
- before는 개선 전 전처리 그대로: 개선 후 넣은 활동 필터(수확 단계가 아닌데 harvest_taste면 빼기)를 적용하지 않는다.
- after가 최종 실패(AI_ERROR)하면 빈 일기로 바꾸지 않고 draft_error로 남긴다. 그 장면은 서비스에서 failed라
  저장된 기록(비교 사진·단계 달성일)에 넣지 않는다. 집계할 때 실패 장면은 성공 지표 분모에서 따로 센다.

사용법 (server/.venv 의 파이썬, GCP 인증과 GCP_PROJECT 필요):
  python eval/run_demo_sequence.py <결과.json> [seq|gap] [사진폴더] [개선전_프롬프트.txt]
사진폴더 기본값: eval/images/demo (단계별 하위 폴더에 PNG). 사진은 팀 공유 드라이브에서 받아 두고 저장소에 올리지 않는다.
개선전 프롬프트를 주지 않으면 before 일기는 만들지 않는다.
"""
import glob
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "server"))
os.environ.setdefault("GEMINI_LOCATION", "global")
os.environ.setdefault("GEMINI_MODEL", "gemini-3.1-flash-lite")

from agent import graph  # noqa: E402
from agent.graph import (  # noqa: E402
    STAGE_TO_STEP, STEP_RANK, _comparison_candidate, _max_stage_jump,
    check_draft, draft_request, quality_thresholds,
)
from agent.vision import draft_diary, sanitize_image, understand_photos  # noqa: E402
from app.services.kits import build_cultivation_schedule, get_kit  # noqa: E402

out_path = sys.argv[1]
scenario = sys.argv[2] if len(sys.argv) > 2 else "seq"
photo_root = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT_DIR / "eval" / "images" / "demo"
before_prompt = Path(sys.argv[4]) if len(sys.argv) > 4 else None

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
        result = check_draft({"draft_candidate": candidate, "draft_attempt": attempt, "user": {}})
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

    # graph.stage_gate 와 같은 규칙
    previous_date = max((r["record_date"] for r in saved), default=None)
    if day == 0:
        step, trusted, candidate, base = "plant", True, "plant", "plant"
    else:
        base = max((r["step"] for r in saved), key=lambda s: STEP_RANK[s], default="plant")
        if base == "plant":
            base = "wait"
        # 허용 칸 수는 기준 단계를 정한 마지막 저장 기록일부터 (graph.stage_gate와 같게)
        last_date = max(
            (r["record_date"] for r in saved if r["step"] == base or (base == "wait" and r["step"] == "plant")),
            default=PLANTED.isoformat(),
        )
        candidate = STAGE_TO_STEP.get(analysis["growth_stage"], base)
        delta = STEP_RANK[candidate] - STEP_RANK[base]
        trusted = (
            analysis["stage_confidence"] >= float(os.getenv("STAGE_CONF_MIN", "0.7"))
            and 0 <= delta <= _max_stage_jump(last_date, record_date)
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
        saved.append({"record_date": record_date, "step": step, "photos": stored_photos})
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
        "change_used_in_draft": bool(change) and float(change.get("confidence", 0)) >= quality_thresholds()["CHANGE_CONF_MIN"],
        "care": analysis.get("care_note"),
        "activities": analysis["activities"],
        "photos": [p["description"] for p in analysis["photos"]],
        "facts": facts,
        "draft_attempts": attempts,
        "draft_feedbacks": feedbacks,
        "draft_before": draft_before,
        "draft": draft,
        "draft_error": draft_error,
    }
    results.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)

Path(out_path).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
