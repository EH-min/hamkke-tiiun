"""held-out 장면의 저장된 1차 사진 분석을 그대로 두고, 일기 단계(draft_request → draft_diary → check_draft)만 다시 돌린다.

변경 전·후를 같은 1차 분석으로 비교하려고 만들었다(research/diary-v2/02-draft-quality.md 9·10절).
- 1차 분석: held-out 결과 파일(out/after_{A,B}_run{N}.json)의 행. 사진 분석 Gemini는 다시 부르지 않는다.
- 사진 subject: 저장 결과에 없어서 scenes.json의 사진 생성 문구로 정한다("no people"이면 plant, 아니면 both).
- 단계 이력(지난 기록 모습·처음 달성한 단계): 같은 실행 파일의 앞 장면들로 서비스와 같은 함수(stage_history,
  previous_observation)를 써서 다시 만든다. 저장 여부는 원래 실행의 결과(draft_error)를 따른다. 그래서 두 버전이 같은 이력을 본다.
- 서버 코드: --server 로 고른다. 변경 전은 `git archive HEAD server`로 꺼낸 폴더, 변경 후는 이 저장소의 server/.

모드
- dry-run(기본): Gemini를 부르지 않는다. 장면별 작성 요청(사실값·작성 안내)과 프롬프트 글자 수만 남긴다.
- mock: Gemini 대신 원래 실행에서 나온 최종 일기를 모델 응답으로 돌려준다. 후처리(check_draft)만 실제로 돈다.
  모델이 새 프롬프트로 무엇을 쓸지는 알 수 없다. 이 결과는 "같은 글에 새 후처리를 적용한 효과"만 보여 준다.
- live: 실제 Gemini 호출(유료). --confirm-paid-gemini 와 GCP_PROJECT·GEMINI_LOCATION·GEMINI_MODEL 이 있어야 한다.

입력 출처 (행마다 input_provenance로 남긴다, Phase 2.1)
- 저장값: held-out 결과 행에 그대로 있던 값(사진 설명, 아이 감정, stage_reason, 활동 코드, 성장 단계·확신도, 기록 날짜, change)
- 추정값: 저장되지 않아 이 도구가 정한 값(사진 subject·plant_closeup은 scenes.json 생성 문구, relevant는 True)
- 재구성값: 같은 실행의 앞 장면들로 서버 함수가 다시 만든 값(기준 단계, 지난 기록 날짜·모습, 처음 달성 날짜)
그래서 이 도구의 결과는 원래 held-out 실행(run1 등)의 일기와 입력이 같지 않다(원래 실행은 실제 사진 분석의 subject를 썼다).
두 버전 비교는 같은 재구성 입력으로 두 버전을 모두 새로 돌린 결과끼리만 한다. 원래 run 일기는 참고용이다.
행마다 input_state(두 버전이 같아야 하는 입력)와 그 sha256(input_digest)을 남긴다. pilot_compare.py가 두 버전의 값을 대조한다.

사용 예 (server/.venv 의 파이썬, 저장소 루트에서). 결과는 저장소 밖 비공개 폴더에만 쓴다(일기 원문이 들어간다)
  python eval/replay_heldout.py --heldout <held-out 폴더> --server <스냅샷>/server --verify-commit 333506a --label before --out <저장소 밖>/before.json
  python eval/replay_heldout.py --heldout <held-out 폴더> --server server --label after --out <저장소 밖>/after.json
  python eval/replay_heldout.py ... --mode mock
결과 파일이 이미 있거나 저장소·held-out 폴더 안이면 멈춘다. 사진 파일은 읽지 않는다. 콘솔에는 개수만 쓴다.

Phase 2.3 추가
- --verify-manifest <manifest.json>: --server 폴더가 스냅샷 manifest의 server_files(파일별 git blob sha)와 모두 같아야만 실행한다.
  커밋되지 않은 작업 트리(미추적 파일 포함)를 저장소 밖에 보존한 스냅샷을 쓸 때 --verify-commit 대신 쓴다.
- --mock-source <이전 결과 JSON>: mock 모드에서 원래 held-out 일기 대신 이전 결과(예: Phase 2.2 live)의 최종 일기를 모델 응답으로 쓴다.
  "같은 글에 새 후처리를 적용하면 어떻게 되는가"만 보여 준다. 새 프롬프트로 모델이 무엇을 쓸지는 알 수 없다.

Phase 3 추가(재배 기억)
- 서버에 memory_candidates가 있으면 앞 장면들의 저장 기록(서비스 기록과 같은 필드 이름)으로 state["memory_records"]를 만든다.
- 행마다 memory(고른 기억 종류·개수·고르지 않은 이유, 본문 없음)를 남긴다. input_state·input_digest는 바꾸지 않아 V2 결과와 그대로 견줄 수 있다.

Phase 3.2 추가(입력 동일성 분리)
- input_state·input_digest는 그대로 둔다(V2·Phase 3 결과와 같은 형식). 다만 여기에는 버전마다 다르게 계산되는 값
  (base_step·지난 기록 날짜·지난 기록 모습)이 들어 있어, 원본 입력이 같아도 버전의 과거 근거 규칙이 바뀌면 digest가 달라진다.
- source_input·source_digest: 두 버전이 반드시 같아야 하는 원본 입력만(오늘 사진 분석 원본, 재배 정보, 날짜, 앞선 기록의 원본 행).
- derived·derived_digest: 버전마다 달라도 되는 파생 결과(base_step, 지난 기록 날짜·모습, memory_records, 사실값, 작성 안내,
  최종 프롬프트의 sha256). pilot_compare.py는 두 결과에 source_digest가 있으면 이것으로 입력 동일성을 보고, 파생 차이는 평가 항목으로 남긴다.

중간 저장(Phase 2.2): 장면 하나가 끝날 때마다 <out>.partial.jsonl에 한 줄씩 덧붙인다(flush·fsync).
예외(API 오류·안전 차단 등)가 나면 바로 멈춘다(종료 코드 3). 자동으로 다시 시도하지 않는다.
--max-calls는 일기 호출 상한이며 남은 호출로 한 장면의 최대 시도(3회)를 못 채우면 새 장면을 시작하지 않는다(종료 코드 4).
모두 끝나면 <out>을 쓰고 partial을 지운다.

Phase 3.2 최종 보완(run_log.py, memory_eval.py와 같은 규칙):
- 예외 장면은 완료가 아니다. 쓴 호출은 누적 호출 수에 넣고, --resume 때 그 장면을 다시 돈다(예전에는 건너뛰었다).
- <out>.run.json에 실행 조건(라벨·모드·톤·장면·held-out 입력 digest·서버 fingerprint·모델 등)을 남기고, 이어 할 때 다르면 멈춘다.
- 이어 할 때 --max-calls는 처음 값과 같아야 한다. 바꾸려면 추가 승인 뒤 --approve-max-calls-change.
- live에서 SDK 자동 재시도가 켜져 있으면 시작하지 않고, HTTP 요청이 앱 호출보다 많으면 멈춘다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_log  # noqa: E402

# runall.sh와 같은 값(심은 날, 키트). held-out 결과 파일에는 키트 이름만 남아 있다
SETS = {"A": {"kit_id": "dill", "planted": "2026-11-10"}, "B": {"kit_id": "marigold_orange", "planted": "2026-11-01"}}
# 대표 12장면: 심은 날 2, 아이 행동 4(물·키 재기·향·그림), 식물만 2, 첫 싹·첫 꽃·첫 수확, 맛보기
PILOT_SCENES = (
    "A01_심기", "A02_물_붓기", "A03_첫_싹", "A05_키_재기", "A06_저녁_식물만", "A07_향_맡기", "A08_첫_수확", "A10_맛보기",
    "B01_심기", "B06_그림_그리기", "B07_꽃봉오리_식물만", "B08_첫_꽃",
)
REPLAY_CULTIVATION = "replay"  # 재배 하나의 기록만 쓰므로 재배 id는 고정 값이다
MAX_ATTEMPTS = 3  # graph.check_draft와 같다(최대 2회 다시 생성)
REPO_ROOT = Path(__file__).resolve().parents[1]
# 행마다 남기는 입력 출처. 값의 이름은 input_state의 키다
INPUT_PROVENANCE = {
    "stored": ["descriptions", "child_emotions", "stage_reason", "activities", "growth_stage", "stage_confidence", "record_date", "change", "saved_step", "stage_trusted"],
    "estimated": {"subjects": "scenes.json 사진 생성 문구에 'no people'이 있으면 plant, 아니면 both", "plant_closeup": "subject == plant", "relevant": "True"},
    "reconstructed": ["base_step", "previous_record_date", "previous_observation", "step_done_at"],
}
# Phase 3.2: input_state 가운데 버전의 서버 함수(stage_history·previous_observation)가 계산한 값. source_input에서 뺀다.
# step_done_at은 이 도구가 원본 행으로 정한 값이라(버전과 무관) 원본 쪽에 둔다
DERIVED_INPUT_FIELDS = ("base_step", "previous_record_date", "previous_observation")
# 앞선 기록의 원본 행에서 source_input에 넣는 값(held-out 결과 행의 키)
SOURCE_ROW_FIELDS = ("name", "record_date", "day", "saved_step", "trusted", "ai_stage", "conf", "stage_reason", "activities",
                     "photos", "child_emotions", "change", "draft_error")
SOURCE_FORMAT = 1


def is_inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def server_files(server_dir: Path) -> dict[str, str]:
    """서버 폴더의 파일 → git blob sha. 캐시(__pycache__, .pyc)와 가상환경은 뺀다."""
    files = {}
    for path in sorted(server_dir.rglob("*")):
        rel = path.relative_to(server_dir)
        if not path.is_file() or "__pycache__" in rel.parts or rel.parts[0] in {".venv", "venv"} or path.suffix == ".pyc":
            continue
        files[rel.as_posix()] = git_blob_sha(path.read_bytes())
    return files


def server_fingerprint(files: dict[str, str]) -> str:
    return hashlib.sha256("\n".join(f"{name} {sha}" for name, sha in sorted(files.items())).encode()).hexdigest()


def verify_server_commit(server_dir: Path, commit: str, repo: Path = REPO_ROOT) -> list[str]:
    """server_dir이 commit의 server/와 파일 하나하나 같은지 본다. 다른 점 목록을 돌려준다(빈 목록이면 같다)."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", commit, "--", "server"], capture_output=True, text=True, check=True).stdout
    expected = {}
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        expected[path[len("server/"):]] = meta.split()[2]
    actual = server_files(server_dir)
    problems = [f"없음: {name}" for name in sorted(set(expected) - set(actual))]
    problems += [f"추가: {name}" for name in sorted(set(actual) - set(expected))]
    problems += [f"다름: {name}" for name in sorted(set(expected) & set(actual)) if expected[name] != actual[name]]
    return problems


def verify_server_manifest(server_dir: Path, manifest_path: Path) -> list[str]:
    """server_dir이 스냅샷 manifest의 server_files와 파일 하나하나 같은지 본다(빈 목록이면 같다)."""
    expected = json.loads(manifest_path.read_text(encoding="utf-8"))["server_files"]
    actual = server_files(server_dir)
    problems = [f"없음: {name}" for name in sorted(set(expected) - set(actual))]
    problems += [f"추가: {name}" for name in sorted(set(actual) - set(expected))]
    problems += [f"다름: {name}" for name in sorted(set(expected) & set(actual)) if expected[name] != actual[name]]
    return problems


def mock_source_drafts(path: Path) -> dict[tuple[str, str], str]:
    """이전 결과 파일의 최종 일기(run 1). 일기가 없는(실패한) 장면은 빈 응답으로 돌린다."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {(row["set"], row["name"]): row.get("draft") or "" for row in rows if row.get("run", 1) == 1}


def photo_subjects(scenes_json: dict[str, Any]) -> dict[str, list[str]]:
    subjects = {}
    for scene_set in scenes_json.values():
        for scene in scene_set["scenes"]:
            subjects[scene["name"]] = ["plant" if "no people" in text.lower() else "both" for text in scene["photos"]]
    return subjects


def load_rows(heldout: Path, scene_set: str, source_run: int) -> list[dict[str, Any]]:
    rows = json.loads((heldout / "out" / f"after_{scene_set}_run{source_run}.json").read_text(encoding="utf-8"))
    return sorted(rows, key=lambda row: row["record_date"])


def analysis_from_row(row: dict[str, Any], subjects: list[str], change_conf_min: float) -> dict[str, Any]:
    """저장된 행에서 서비스의 analysis 모양을 다시 만든다(graph.understand_photos_node 결과와 같은 키)."""
    photos = []
    for index, description in enumerate(row["photos"]):
        subject = subjects[index] if index < len(subjects) else "both"
        photo = {"index": index, "relevant": True, "subject": subject, "plant_closeup": subject == "plant", "description": description}
        emotions = row.get("child_emotions") or []
        if index < len(emotions) and emotions[index]:
            photo["child_emotion"] = emotions[index]
        photos.append(photo)
    analysis: dict[str, Any] = {
        "relevant_any": True,
        "growth_stage": row["ai_stage"],
        "stage_confidence": row["conf"],
        "activities": list(row["activities"]),
        "photos": photos,
        "mood": ", ".join(e for e in ("joy", "surprise") if e in {p.get("child_emotion") for p in photos}),
    }
    if row.get("stage_reason"):
        analysis["stage_reason"] = row["stage_reason"]
    change = row.get("change")
    if isinstance(change, dict) and float(change.get("confidence", 0)) >= change_conf_min:  # 서비스와 같은 기준
        analysis["change"] = change
    return analysis


def build_states(rows: list[dict[str, Any]], scene_set: str, subjects: dict[str, list[str]], graph: Any, kits: Any, tone: str) -> list[dict[str, Any]]:
    """run_demo_sequence.py와 같은 순서로 상태를 만든다. 저장 이력은 원래 실행 결과를 따른다."""
    kit_id, planted = SETS[scene_set]["kit_id"], SETS[scene_set]["planted"]
    kit = kits.get_kit(kit_id)
    schedule = kits.build_cultivation_schedule(kit)
    change_conf_min = float(graph.quality_thresholds()["CHANGE_CONF_MIN"])
    saved: list[dict[str, Any]] = []
    step_done_at: dict[str, str] = {}
    states = []
    history: list[dict[str, Any]] = []  # 앞선 기록의 원본 행(Phase 3.2 source_input)
    for row in rows:
        analysis = analysis_from_row(row, subjects.get(row["name"], []), change_conf_min)
        record_date = row["record_date"]
        if row["day"] == 0:
            base, previous_date = "plant", None
        else:
            base, _base_date, previous_date = graph.stage_history(saved, record_date, planted)
        step, trusted = row["saved_step"], bool(row["trusted"])
        state = {
            "mode": "roadmap",
            "record": {"record_date": record_date, "kind": "roadmap", "analysis": analysis, "cultivation_id": REPLAY_CULTIVATION},
            "analysis": analysis,
            "user": {"tone": tone},
            "cultivation": {
                "kit_id": kit_id, "plant_name": kit["plant_name"], "plant_type": kit["plant_type"], "planted_at": planted,
                "current_step": base, "step_done_at": dict(step_done_at), "schedule": schedule,
            },
            "step": step, "base_step": base, "stage_trusted": trusted, "previous_record_date": previous_date,
            "previous_observation": graph.previous_observation(saved, record_date),
            "recent_diaries": [],
        }
        if hasattr(graph, "memory_candidates"):  # Phase 3 서버만. 앞선 서버 스냅샷은 이 값을 모른다
            state["memory_records"] = graph.memory_candidates(saved, state["record"])
        states.append({"set": scene_set, "name": row["name"], "row": row, "state": state, "history": [dict(item) for item in history]})
        history.append({key: row.get(key) for key in SOURCE_ROW_FIELDS})
        if row.get("draft_error") is None:
            if step in {"sprout", "leaf", "harvest"} and step not in step_done_at:
                step_done_at[step] = record_date
            reason = (analysis.get("stage_reason") or "").strip()
            shown = reason if trusted and reason and len(reason) <= graph.STAGE_REASON_MAX_CHARS else None
            saved.append({
                "record_date": record_date, "step": step, "photos": analysis["photos"], "stage_reason": shown,
                "stage_source": "date" if row["day"] == 0 else "ai" if trusted else "date",
                "analysis": {"stage_reason": reason} if trusted and reason else {},
                # Phase 3 재배 기억 후보에 쓰는 저장 필드(서비스 기록과 같은 이름). 앞선 함수(stage_history 등)는 쓰지 않는다
                "kind": "roadmap", "status": "saved", "cultivation_id": REPLAY_CULTIVATION, "stage": row["ai_stage"],
                "activities": list(analysis["activities"]), "change": analysis.get("change"),
            })
    return states


def input_state(item: dict[str, Any]) -> dict[str, Any]:
    """두 버전이 같아야 하는 입력. 버전마다 일부러 다른 draft_request(사실값·안내·이름 정규화)는 넣지 않는다."""
    state, row = item["state"], item["row"]
    analysis, cultivation = state["analysis"], state["cultivation"]
    photos = analysis["photos"]
    return {
        "set": item["set"], "name": item["name"], "tone": state["user"]["tone"],
        "kit_id": cultivation["kit_id"], "planted_at": cultivation["planted_at"], "record_date": state["record"]["record_date"],
        "descriptions": [p["description"] for p in photos], "child_emotions": [p.get("child_emotion") for p in photos],
        "subjects": [p["subject"] for p in photos], "plant_closeup": [p["plant_closeup"] for p in photos], "relevant": [p["relevant"] for p in photos],
        "stage_reason": analysis.get("stage_reason"), "activities": list(analysis["activities"]),
        "growth_stage": analysis["growth_stage"], "stage_confidence": analysis["stage_confidence"], "change": analysis.get("change"),
        "saved_step": state["step"], "stage_trusted": state["stage_trusted"], "base_step": state["base_step"],
        "previous_record_date": state["previous_record_date"], "previous_observation": state["previous_observation"],
        "step_done_at": dict(sorted(cultivation["step_done_at"].items())), "source_draft_error": row.get("draft_error"),
    }


def source_input(item: dict[str, Any]) -> dict[str, Any]:
    """두 버전이 반드시 같아야 하는 원본 입력(Phase 3.2). input_state에서 버전이 계산한 값을 빼고 앞선 기록의 원본 행을 더한다."""
    values = {key: value for key, value in input_state(item).items() if key not in DERIVED_INPUT_FIELDS}
    values["history"] = item.get("history", [])
    values["source_format"] = SOURCE_FORMAT
    return values


def derived_values(state: dict[str, Any], request: dict[str, Any], prompts: list[str]) -> dict[str, Any]:
    """버전마다 달라도 되는 파생 결과(Phase 3.2). 두 버전의 차이는 비교에서 빼는 이유가 아니라 평가 항목이다."""
    return {
        "base_step": state.get("base_step"), "previous_record_date": state.get("previous_record_date"),
        "previous_observation": state.get("previous_observation"), "memory_records": state.get("memory_records"),
        "draft_facts": request.get("facts", {}), "draft_guide": request.get("guide"),
        "prompt_sha256": [hashlib.sha256(prompt.encode("utf-8")).hexdigest() for prompt in prompts],
    }


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


class FakeModels:
    """Gemini 대신 정해 둔 줄을 돌려주고, 보낸 프롬프트를 기록한다."""

    def __init__(self, lines: list[str]):
        self.lines = lines
        self.prompts: list[str] = []

    def generate_content(self, model: str, contents: str, config: Any = None) -> Any:
        self.prompts.append(contents)
        return SimpleNamespace(parsed=SimpleNamespace(lines=list(self.lines)), prompt_feedback=None, candidates=[], usage_metadata=None)


class RecordingModels:
    """live 모드: 실제 클라이언트를 감싸 프롬프트 글자 수, 호출별 시간, 설정, usage_metadata만 남긴다(본문은 남기지 않음)."""

    def __init__(self, models: Any):
        self.models = models
        self.prompts: list[str] = []
        self.usage: list[dict[str, int]] = []
        self.call_ms: list[float] = []
        self.settings: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.prompts.append(kwargs.get("contents", ""))
        config = kwargs.get("config")
        self.settings.append({
            "model": kwargs.get("model"), "temperature": getattr(config, "temperature", None),
            "response_mime_type": getattr(config, "response_mime_type", None),
            "thinking_config": str(getattr(config, "thinking_config", None)),
        })
        started = time.perf_counter()
        try:
            response = self.models.generate_content(**kwargs)
        finally:
            self.call_ms.append(round((time.perf_counter() - started) * 1000, 1))
        usage = getattr(response, "usage_metadata", None)
        self.usage.append({
            key: value for key, value in (
                ("input_tokens", getattr(usage, "prompt_token_count", None)),
                ("output_tokens", getattr(usage, "candidates_token_count", None)),
                ("thought_tokens", getattr(usage, "thoughts_token_count", None)),
                ("total_tokens", getattr(usage, "total_token_count", None)),
            ) if isinstance(value, int)
        })
        return response


class HttpCounter:
    """SDK가 실제로 보낸 HTTP 요청 수를 센다(_request_once 한 번 = 요청 한 번). SDK 재시도가 있으면 앱 호출 수보다 많아진다."""

    def __init__(self, client: Any):
        self.count = 0
        api = client._api_client  # noqa: SLF001  (google-genai 내부. 평가 도구에서만 감싼다)
        original = api._request_once  # noqa: SLF001

        def counted(*args: Any, **kwargs: Any) -> Any:
            self.count += 1
            return original(*args, **kwargs)

        api._request_once = counted  # noqa: SLF001
        self.retry_options = getattr(api._http_options, "retry_options", None)  # noqa: SLF001


def run_scene(item: dict[str, Any], graph: Any, vision: Any, mode: str, live_client: Any = None,
              counter: HttpCounter | None = None) -> dict[str, Any]:
    state = item["state"]
    row = item["row"]
    if mode == "live":
        models = RecordingModels(live_client.models)
    else:
        stored = row.get("draft") or ""
        models = FakeModels([] if mode == "dry-run" else [line for line in stored.split("\n") if line.strip()])
    client = SimpleNamespace(models=models)
    feedback, attempt, codes = "", 0, []
    result: dict[str, Any] = {}
    request: dict[str, Any] = {}
    started = time.perf_counter()
    http_before = counter.count if counter else 0
    exception: str | None = None
    with mock.patch.object(vision, "get_gemini_client", return_value=client), \
            mock.patch.object(vision, "get_gemini_model", return_value=os.getenv("GEMINI_MODEL") or "replay"):
        try:
            while attempt < MAX_ATTEMPTS:
                attempt += 1
                request = graph.draft_request({**state, "draft_feedback": feedback})
                candidate = vision.draft_diary(**request)
                if mode == "dry-run":
                    result = {"draft_valid": None}
                    break
                result = graph.check_draft({**state, "draft_candidate": candidate, "draft_attempt": attempt})
                if result["draft_valid"] or result.get("error_code"):
                    break
                feedback = result["draft_feedback"]
                codes.append(graph.draft_retry_reason(feedback) if hasattr(graph, "draft_retry_reason") else feedback[:12])
        except Exception as exc:  # noqa: BLE001  API 오류·안전 차단: 장면을 오류로 남기고 호출한 쪽에서 멈춘다
            code = getattr(exc, "code", None)
            exception = f"{type(exc).__name__}" + (f":{code}" if code is not None else "")
            result = {"draft_valid": False, "error_code": "EXCEPTION"}
    photos = state["analysis"]["photos"]
    return {
        "set": item["set"], "name": item["name"], "record_date": state["record"]["record_date"], "mode": mode,
        "tone": state["user"]["tone"], "plant_name": state["cultivation"]["plant_name"],
        "facts": request.get("facts", {}), "guide": request.get("guide"),
        # Phase 3: 고른 재배 기억 종류·개수·고르지 않은 이유(본문 없음). 앞선 서버는 None
        "memory": graph.memory_report(state) if hasattr(graph, "memory_report") else None,
        "stage_reason_sent": bool(request.get("analysis", {}).get("stage_reason")),
        "change_sent": "change" in request.get("analysis", {}),
        "descriptions": [p["description"] for p in photos], "subjects": [p["subject"] for p in photos],
        "attempts": attempt, "retry_reasons": codes,
        "draft": result.get("draft_text") if result.get("draft_valid") else None,
        "error": result.get("error_code") or (None if result.get("draft_valid") in (True, None) else "AI_ERROR"),
        "prompt_chars": [len(prompt) for prompt in models.prompts],
        "usage": getattr(models, "usage", []),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1) if mode == "live" else None,
        "call_ms": getattr(models, "call_ms", []), "call_settings": getattr(models, "settings", []),
        "http_requests": (counter.count - http_before) if counter else None, "exception": exception,
        "input_state": input_state(item), "input_digest": digest(input_state(item)), "input_provenance": INPUT_PROVENANCE,
        **source_and_derived(item, state, request, models.prompts),
    }


def source_and_derived(item: dict[str, Any], state: dict[str, Any], request: dict[str, Any], prompts: list[str]) -> dict[str, Any]:
    source = source_input(item)
    derived = derived_values(state, request, prompts)
    return {"source_input": source, "source_digest": digest(source), "derived": derived, "derived_digest": digest(derived)}


def import_server(server_dir: Path) -> tuple[Any, Any, Any]:
    sys.path.insert(0, str(server_dir.resolve()))
    from agent import graph, vision  # noqa: PLC0415
    from app.services import kits  # noqa: PLC0415

    return graph, vision, kits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="held-out 일기 단계 재실행(1차 분석 재사용)")
    parser.add_argument("--heldout", type=Path, required=True, help="held-out 폴더 (out/, scenes.json). 읽기만 한다")
    parser.add_argument("--server", type=Path, required=True, help="쓸 서버 코드 폴더 (변경 전: git archive로 꺼낸 폴더)")
    parser.add_argument("--label", required=True, help="결과에 남길 버전 이름 (before/after)")
    parser.add_argument("--out", type=Path, required=True, help="새 결과 JSON (이미 있으면 멈춤)")
    parser.add_argument("--scenes", default="pilot", help="pilot | all | 쉼표로 나열한 장면 이름")
    parser.add_argument("--source-run", type=int, default=1, help="1차 분석을 가져올 원래 실행 번호")
    parser.add_argument("--runs", type=int, default=1, help="장면마다 일기 단계를 몇 번 돌릴지")
    parser.add_argument("--tone", choices=["parent", "child"], default="parent")
    parser.add_argument("--mode", choices=["dry-run", "mock", "live"], default="dry-run")
    parser.add_argument("--confirm-paid-gemini", action="store_true", help="live 모드에서 실제 유료 호출을 한다는 확인")
    parser.add_argument("--verify-commit", help="--server 폴더가 이 커밋의 server/와 파일 단위로 같아야만 실행한다 (예: 333506a)")
    parser.add_argument("--max-calls", type=int, help="일기 호출 상한(live는 필수). 남은 호출로 장면 하나의 최대 시도를 못 채우면 멈춘다")
    parser.add_argument("--resume", action="store_true", help="<out>.partial.jsonl에 완료로 남은 장면은 건너뛰고 이어서 돈다")
    parser.add_argument("--approve-max-calls-change", action="store_true", help="이어 할 때 처음과 다른 --max-calls를 쓴다(추가 승인을 받은 경우만)")
    parser.add_argument("--verify-manifest", type=Path, help="--server 폴더가 이 스냅샷 manifest.json의 server_files와 같아야만 실행한다")
    parser.add_argument("--mock-source", type=Path, help="mock 모드: 이 결과 파일의 최종 일기를 모델 응답으로 쓴다(set·장면 이름으로 맞춤)")
    args = parser.parse_args(argv)
    if args.mock_source and args.mode != "mock":
        sys.exit("--mock-source 는 mock 모드에서만 써요.")
    if args.out.exists():
        sys.exit(f"결과 파일이 이미 있어요: {args.out}")
    if is_inside(args.out, REPO_ROOT) or is_inside(args.out, args.heldout):
        sys.exit("결과에는 일기 원문이 들어가요. 저장소와 held-out 폴더 밖의 비공개 폴더에 쓰세요.")
    files = server_files(args.server)
    if args.verify_commit:
        problems = verify_server_commit(args.server, args.verify_commit)
        if problems:
            sys.exit(f"--server 가 {args.verify_commit} 와 달라요({len(problems)}건): " + ", ".join(problems[:5]))
        print(f"서버 코드 확인: {args.verify_commit} 와 파일 {len(files)}개 모두 같음", file=sys.stderr)
    if args.verify_manifest:
        problems = verify_server_manifest(args.server, args.verify_manifest)
        if problems:
            sys.exit(f"--server 가 manifest와 달라요({len(problems)}건): " + ", ".join(problems[:5]))
        print(f"서버 코드 확인: manifest와 파일 {len(files)}개 모두 같음", file=sys.stderr)
    mock_drafts = mock_source_drafts(args.mock_source) if args.mock_source else None
    live_client = None
    if args.mode == "live":
        missing = [name for name in ("GCP_PROJECT", "GEMINI_LOCATION", "GEMINI_MODEL") if not os.getenv(name, "").strip()]
        if not args.confirm_paid_gemini or missing:
            sys.exit("live 모드는 --confirm-paid-gemini 와 GCP_PROJECT·GEMINI_LOCATION·GEMINI_MODEL 이 필요해요(유료 호출).")
        if not args.max_calls:
            sys.exit("live 모드는 --max-calls 가 필요해요.")
    inputs = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in [args.heldout / "scenes.json", *[args.heldout / "out" / f"after_{s}_run{args.source_run}.json" for s in SETS]]}
    conditions = {"command": "replay_heldout", "mode": args.mode, "label": args.label, "tone": args.tone, "scenes": args.scenes,
                  "runs": args.runs, "source_run": args.source_run, "heldout_digest": digest(inputs),
                  "server_fingerprint": server_fingerprint(files), "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
                  "location": os.getenv("GEMINI_LOCATION") if args.mode == "live" else None,
                  "mock_source_digest": digest(mock_drafts and sorted([list(k), v] for k, v in mock_drafts.items()))}
    log = run_log.RunLog.open(args.out, conditions, args.max_calls, args.resume, args.approve_max_calls_change, reserve=MAX_ATTEMPTS)
    graph, vision, kits = import_server(args.server)
    counter = None
    if args.mode == "live":
        live_client = vision.get_gemini_client()
        counter = HttpCounter(live_client)
        print(f"SDK 재시도 설정(retry_options): {counter.retry_options}", file=sys.stderr)
        run_log.check_sdk_retry(counter)
    for patch in (
        mock.patch.object(graph, "get_firestore_client", side_effect=RuntimeError("replay: Firestore 쓰지 않음")),
        mock.patch.object(graph, "get_storage_bucket", side_effect=RuntimeError("replay: Storage 쓰지 않음")),
    ):
        patch.start()
    subjects = photo_subjects(json.loads((args.heldout / "scenes.json").read_text(encoding="utf-8")))
    wanted = set(PILOT_SCENES) if args.scenes == "pilot" else None if args.scenes == "all" else set(args.scenes.split(","))
    done = log.state()["done"]
    order: list[str] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for scene_set in SETS:
        states = build_states(load_rows(args.heldout, scene_set, args.source_run), scene_set, subjects, graph, kits, args.tone)
        for item in states:
            if wanted is not None and item["name"] not in wanted:
                continue
            for run in range(1, args.runs + 1):
                key = f"{scene_set}/{item['name']}/{run}"
                order.append(key)
                if key in done:
                    continue
                if not log.can_start():
                    log.stop("stopped_max_calls")
                    print(f"호출 상한 {log.info['max_calls']}: 사용 {log.used()}회, 남은 장면은 돌리지 않음. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
                    return 4
                if mock_drafts is not None:
                    source_key = (scene_set, item["name"])
                    if source_key not in mock_drafts:
                        sys.exit(f"--mock-source 에 {item['name']} 장면이 없어요.")
                    item = {**item, "row": {**item["row"], "draft": mock_drafts[source_key]}}
                log.start(key)
                row = run_scene(item, graph, vision, args.mode, live_client, counter)
                row.update({
                    "label": args.label, "run": run, "source_run": args.source_run,
                    "server_dir": str(args.server.resolve()), "server_fingerprint": server_fingerprint(files),
                    "server_verified_commit": args.verify_commit,
                    "server_verified_manifest": str(args.verify_manifest) if args.verify_manifest else None,
                    "mock_source": str(args.mock_source) if args.mock_source else None,
                    "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
                    "location": os.getenv("GEMINI_LOCATION") if args.mode == "live" else None,
                })
                calls = len(row["prompt_chars"])
                if row["exception"]:  # 완료가 아니다. 쓴 호출만 남기고 멈춘다(재개 때 다시 돈다)
                    log.error(key, row["exception"], calls, row.get("http_requests"))
                    log.stop("stopped_exception")
                    print(f"{item['name']}: 예외 {row['exception']}. 멈춤. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
                    return 3
                done[key] = row
                log.done(key, row, calls, row.get("http_requests"))
                hidden = run_log.check_http(calls, row.get("http_requests"))
                if hidden:
                    log.stop("stopped_hidden_retry")
                    print(f"{item['name']}: {hidden}. 멈춤.", file=sys.stderr)
                    return 3
    results = [done[key] for key in order if key in done]
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    log.finish()
    calls = sum(len(r["prompt_chars"]) for r in results)
    chars = [c for r in results for c in r["prompt_chars"]]
    http = sum(r.get("http_requests") or 0 for r in results)
    print(f"{args.label} {args.mode}: 장면 {len(results)}건, 일기 프롬프트 {calls}개, 글자 수 평균 {sum(chars) / max(len(chars), 1):.0f}"
          + (f", HTTP 요청 {http}회" if args.mode == "live" else ""), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
