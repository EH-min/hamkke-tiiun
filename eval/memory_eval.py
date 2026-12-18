"""새 미사용 장면 평가 도구 (Phase 3.2). research/diary-v2/08-evaluation-readiness.md.

시나리오(eval/scenarios/*.json)에 적은 재배·기록 순서로, 사진 분석은 한 번만 하고 그 결과를 얼린 뒤
두 서버 버전(V2와 최신)에 똑같은 원본 입력을 넣어 일기 단계를 돌린다. 버전마다 서비스와 같은 경로를 쓴다.
- 첫 초안: load_context → (얼린 사진 분석) → stage_gate → (믿으면) match_roadmap → draft_request·draft_diary·check_draft
- [다시 쓰기]: load_context(버전의 _redraft_history 포함) → draft_request·draft_diary·check_draft
Firestore는 메모리 안의 가짜 저장소(FakeFirestore)이고 운영 Firestore·Storage 접근 함수는 오류로 막는다.

하위 명령
  analyze  사진 → 1차 분석(유료 Gemini, live) 또는 가짜 응답(mock). 기록 순서대로 최신 서버의 stage_gate로 저장 단계를 정한다.
           Cloud Vision(표정)은 부르지 않는다(child_emotion 없음).
  freeze   시나리오 + 분석 결과 → 평가 장면별 원본 입력(source_input, source_digest). 저장 기록·삭제 상태·보호자 단계 수정·같은 날 기록을 여기서 정한다.
  run      얼린 원본 입력으로 한 서버 버전의 일기 단계를 돈다(dry-run | mock | live).
  compare  두 버전 결과 → 블라인드 검토표(평가자용 폴더)와 정답표·버전 공개 비교·자동 지표(별도 폴더)
  score    평가자 표(2명 이상) + 정답표 + 자동 지표 → 미리 정한 채택 기준 판정

안전장치
- 결과는 저장소 밖에만 쓴다(일기·사진 설명이 들어간다). 콘솔에는 개수·경로만 쓴다.
- live는 --confirm-paid-gemini, GCP_PROJECT·GEMINI_LOCATION·GEMINI_MODEL, --max-calls가 모두 있어야 한다.
- 장면 하나가 끝날 때마다 <out>.partial.jsonl에 쓰고(fsync), 예외가 나면 멈춘다(종료 코드 3). --resume으로 이어 한다.
  남은 호출 수로 한 장면의 최대 시도(분석 1회 / 일기 3회)를 못 채우면 새 장면을 시작하지 않는다(종료 코드 4).
- 최종 보완(run_log.py): 예외 장면은 완료가 아니고(재개 때 다시 돈다) 쓴 호출은 센다. 이어 할 때 실행 조건
  (원본·시나리오·모델·서버·모드·라벨)이 다르면 멈추고, --max-calls는 처음 값과 같아야 한다(바꾸려면 --approve-max-calls-change).
  live에서 SDK 자동 재시도가 켜져 있으면 시작하지 않고, HTTP 요청이 앱 호출보다 많으면 멈춘다.
- 정식 평가(compare·score): 시나리오의 평가 장면 전부, 두 버전 모두 live, 생성 실패·예외 없음, 서로 다른 평가자 2명 이상일 때만
  pass/fail/pending을 낸다. 아니면 status=not_formal(개발용 참고 판정은 reference_status).
"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import html
import json
import os
import random
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_heldout as rh  # noqa: E402
import run_log  # noqa: E402
from draft_metrics import PAST_LINK, char_count, sentences, summarize  # noqa: E402

FORMAT = 1
UID = "eval-user"
INSTANCE = "eval-instance"
RUN = 1
CONSENT_AT = "2026-11-01T00:00:00+09:00"
# 저장된 일기 글에 넣는 표지. 과거 일기 글은 프롬프트에 들어가면 안 된다(05-agent.md). 프롬프트에 보이면 privacy 표시
SAVED_TEXT_MARKER = "평가용저장일기"
PHOTO_PATH = "users/{uid}/records/{rid}/p{index}.jpg"
STEP_ORDER = {"plant": 0, "wait": 0, "sprout": 1, "leaf": 2, "harvest": 3}
RATING_COLUMNS = ("큰 사실 오류 수", "개인정보 노출(O/X)", "잘못된 과거 연결(O/X)", "자연스러움(1-5)", "개인화(1-5)", "메모")
PREFERENCE_COLUMN = "종합 선호(1/2/같음)"
RATER_COLUMN = "평가자 ID"
# 미리 정한 채택 기준(08-evaluation-readiness.md §7). 평가 뒤에 바꾸지 않는다
CRITERIA = {
    "min_raters": 2,
    "major_factual_errors_max": 0,
    "privacy_exposures_max": 0,
    "wrong_past_links_max": 0,
    "naturalness": "candidate_mean >= baseline_mean",
    "personalization": "candidate_mean > baseline_mean",
    "preference": "baseline_wins <= candidate_wins",
    "rewrite_rate_increase_max": 0.125,  # 16장면 기준 2장면
    "rewrite_rate_abs_max": 0.25,  # 16장면 기준 4장면
    "preference_agreement_min": 0.6,
}


class EvalError(Exception):
    pass


def digest(value: Any) -> str:
    return rh.digest(value)


def write_private(path: Path, text: str) -> None:
    if rh.is_inside(path, rh.REPO_ROOT):
        sys.exit("결과에는 일기·사진 설명이 들어가요. 저장소 밖 비공개 폴더에 쓰세요.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def guard_out(out: Path) -> None:
    if rh.is_inside(out, rh.REPO_ROOT):
        sys.exit("결과에는 일기·사진 설명이 들어가요. 저장소 밖 비공개 폴더에 쓰세요.")
    if out.exists():
        sys.exit(f"결과 파일이 이미 있어요: {out}")


def require_live(args: argparse.Namespace) -> None:
    missing = [name for name in ("GCP_PROJECT", "GEMINI_LOCATION", "GEMINI_MODEL") if not os.getenv(name, "").strip()]
    if not args.confirm_paid_gemini or missing:
        sys.exit("live 모드는 --confirm-paid-gemini 와 GCP_PROJECT·GEMINI_LOCATION·GEMINI_MODEL 이 필요해요(유료 호출).")
    if not args.max_calls:
        sys.exit("live 모드는 --max-calls 가 필요해요.")


def load_server(args: argparse.Namespace) -> tuple[Any, Any, Any, dict[str, str]]:
    files = rh.server_files(args.server)
    if getattr(args, "verify_manifest", None):
        problems = rh.verify_server_manifest(args.server, args.verify_manifest)
        if problems:
            sys.exit(f"--server 가 manifest와 달라요({len(problems)}건): " + ", ".join(problems[:5]))
    graph, vision, kits = rh.import_server(args.server)
    return graph, vision, kits, files


# ---------------------------------------------------------------- 시나리오

def load_scenario(path: Path) -> dict[str, Any]:
    scenario = json.loads(path.read_text(encoding="utf-8"))
    ids: set[str] = set()
    for scene_set in scenario["sets"]:
        for key in ("id", "kit_id", "planted_at", "records"):
            if key not in scene_set:
                raise EvalError(f"세트에 {key}가 없어요")
        seen: dict[str, dict] = {}
        last_date = ""
        for record in scene_set["records"]:
            rid = record["id"]
            if rid in ids:
                raise EvalError(f"기록 id가 겹쳐요: {rid}")
            ids.add(rid)
            if record.get("redraft_of"):
                target = seen.get(record["redraft_of"])
                if not target:
                    raise EvalError(f"{rid}: 다시 쓰기 대상은 같은 세트의 앞선 기록이어야 해요")
                if not target.get("evaluate"):
                    raise EvalError(f"{rid}: 다시 쓰기 대상도 평가 장면이어야 해요(근거 비교)")
            else:
                if record["record_date"] < last_date:
                    raise EvalError(f"{rid}: 기록 날짜는 앞선 기록보다 이르면 안 돼요")
                last_date = record["record_date"]
                if record["record_date"] < scene_set["planted_at"]:
                    raise EvalError(f"{rid}: 심은 날보다 이른 기록")
            for item in (record.get("expect") or {}).get("must_not") or []:
                re.compile(item["pattern"])
            seen[rid] = record
    return scenario


def analyzed_records(scenario: dict[str, Any]):
    for scene_set in scenario["sets"]:
        for record in scene_set["records"]:
            if not record.get("redraft_of"):
                yield scene_set, record


# ---------------------------------------------------------------- 가짜 Firestore

class _Snapshot:
    def __init__(self, doc_id: str, data: dict | None):
        self.id = doc_id
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data)


class _Query:
    def __init__(self, store: "FakeFirestore", docs: dict[str, dict], filters: tuple = ()):
        self._store, self._docs, self._filters = store, docs, filters

    def where(self, field_path: str | None = None, op_string: str | None = None, value: Any = None, *, filter: Any = None):  # noqa: A002
        if filter is not None:
            field_path, op_string, value = filter.field_path, filter.op_string, filter.value
        if op_string != "==":
            raise EvalError(f"가짜 Firestore는 == 조건만 알아요: {op_string}")
        return _Query(self._store, self._docs, (*self._filters, (field_path, value)))

    def stream(self):
        self._store.queries += 1
        return [_Snapshot(doc_id, node["doc"]) for doc_id, node in sorted(self._docs.items())
                if node["doc"] is not None and all(node["doc"].get(f) == v for f, v in self._filters)]


class _Collection(_Query):
    def document(self, doc_id: str) -> "_Document":
        node = self._docs.setdefault(doc_id, {"doc": None, "cols": {}})
        return _Document(self._store, doc_id, node)


class _Document:
    def __init__(self, store: "FakeFirestore", doc_id: str, node: dict):
        self._store, self.id, self._node = store, doc_id, node

    def get(self, *args: Any, **kwargs: Any) -> _Snapshot:
        self._store.reads += 1
        return _Snapshot(self.id, self._node["doc"])

    def collection(self, name: str) -> _Collection:
        return _Collection(self._store, self._node["cols"].setdefault(name, {}))

    def set(self, *args: Any, **kwargs: Any) -> None:
        raise EvalError("가짜 Firestore: 쓰기는 하지 않아요")

    update = set


class FakeFirestore:
    """users/{uid}, users/{uid}/cultivations/{id}, users/{uid}/records/{id}만 담는다. 읽기만 한다."""

    def __init__(self, store: dict[str, Any]):
        self.queries = 0
        self.reads = 0
        user = {"doc": copy.deepcopy(store["user"]), "cols": {"cultivations": {}, "records": {}}}
        cultivation_id = store["cultivation_id"]
        user["cols"]["cultivations"][cultivation_id] = {"doc": copy.deepcopy(store["cultivation"]), "cols": {}}
        for doc in store["records"]:
            user["cols"]["records"][doc["record_id"]] = {"doc": copy.deepcopy(doc), "cols": {}}
        self._root = {"users": {UID: user}}

    def collection(self, name: str) -> _Collection:
        return _Collection(self, self._root.setdefault(name, {}))


# ---------------------------------------------------------------- 저장 기록(원본)

def cultivation_id(scene_set: dict[str, Any]) -> str:
    return f"eval-{scene_set['id']}"


def photo_docs(rid: str, photos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keep = {"index", "relevant", "subject", "plant_closeup", "description", "child_emotion"}
    return [{**{k: v for k, v in photo.items() if k in keep}, "usable": True,
             "path": PHOTO_PATH.format(uid=UID, rid=rid, index=photo["index"])} for photo in photos]


def stored_record(scene_set: dict[str, Any], record: dict[str, Any], analyzed: dict[str, Any]) -> dict[str, Any]:
    """서비스 save_result가 남기는 모양의 저장 기록(버전과 무관하게 한 번 정한다). 보호자 단계 수정·삭제 상태를 반영한다."""
    rid = record["id"]
    stage = analyzed["stage"]
    analysis = copy.deepcopy(analyzed["stored_analysis"])
    history = record.get("history") or {}
    doc: dict[str, Any] = {
        "record_id": rid, "record_date": record["record_date"], "kind": "roadmap", "status": "saved",
        "cultivation_id": cultivation_id(scene_set), "photos": photo_docs(rid, analyzed["photos"]), "analysis": analysis,
        "stage": analysis.get("growth_stage"), "stage_confidence": analysis.get("stage_confidence"),
        "stage_source": stage["stage_source"], "step": stage["saved_step"],
        "activities": list(analysis.get("activities") or []), "mood": analysis.get("mood", ""),
        "draft_text": f"{SAVED_TEXT_MARKER} 초안", "final_text": f"{SAVED_TEXT_MARKER} 최종", "cover_index": 0,
    }
    if stage.get("stage_reason_display"):
        doc["stage_reason"] = stage["stage_reason_display"]
    if history.get("parent_step"):
        doc["step"], doc["stage_source"] = history["parent_step"], "parent"
    if history.get("deleted") == "pending":
        doc["delete_pending"] = True
    return doc


def cultivation_doc(scene_set: dict[str, Any], kit: dict[str, Any], schedule: Any, history: list[dict[str, Any]]) -> dict[str, Any]:
    done: dict[str, str] = {}
    for doc in history:
        if doc.get("delete_pending"):
            continue
        step = doc.get("step")
        if step in {"sprout", "leaf", "harvest"} and (step not in done or doc["record_date"] < done[step]):
            done[step] = doc["record_date"]
    current = max((doc.get("step") or "plant" for doc in history if not doc.get("delete_pending")), key=lambda s: STEP_ORDER.get(s, 0), default="plant")
    return {"kit_id": scene_set["kit_id"], "plant_name": kit["plant_name"], "plant_type": kit["plant_type"],
            "planted_at": scene_set["planted_at"], "status": "active", "current_step": current,
            "step_done_at": dict(sorted(done.items())), "schedule": schedule}


def user_doc(scenario: dict[str, Any], tone: str) -> dict[str, Any]:
    child = scenario.get("child") or {}
    return {"consent_at": CONSENT_AT, "call_name": child.get("call_name", ""), "child_name": child.get("child_name", ""), "tone": tone}


def analyzing_doc(scene_set: dict[str, Any], record: dict[str, Any], photo_count: int) -> dict[str, Any]:
    rid = record["id"]
    return {"record_id": rid, "record_date": record["record_date"], "kind": "roadmap", "cultivation_id": cultivation_id(scene_set),
            "status": "analyzing", "analysis_run": RUN, "record_instance_id": INSTANCE, "analysis_mode": "full",
            "photos": [{"index": i, "usable": True, "path": PHOTO_PATH.format(uid=UID, rid=rid, index=i)} for i in range(photo_count)]}


# ---------------------------------------------------------------- analyze

class FakeUnderstand:
    """mock 분석: 시나리오 기록 id별 가짜 PhotoAnalysis JSON을 서버의 스키마로 돌려준다."""

    def __init__(self, vision: Any, answers: dict[str, Any]):
        self.vision, self.answers, self.current = vision, answers, None
        self.prompts: list[Any] = []

    def generate_content(self, model: str, contents: Any, config: Any = None) -> Any:
        self.prompts.append(contents)
        if self.current not in self.answers:
            raise EvalError(f"가짜 분석 응답이 없어요: {self.current}")
        parsed = self.vision.PhotoAnalysis.model_validate(self.answers[self.current])
        return SimpleNamespace(parsed=parsed, prompt_feedback=None, candidates=[], usage_metadata=None)


def image_bytes_for(images: Path | None, rid: str, count: int, mode: str) -> tuple[dict[int, bytes], list[str]]:
    data, names = {}, []
    for index in range(count):
        found = None
        for ext in (".jpg", ".jpeg", ".png"):
            candidate = images / f"{rid}_p{index}{ext}" if images else None
            if candidate and candidate.exists():
                found = candidate
                break
        if found is None:
            if mode == "live":
                raise EvalError(f"{rid}: 사진 {index}번 파일이 없어요")
            data[index] = b"fake-image"
            names.append(f"{rid}_p{index}.jpg")
        else:
            data[index] = found.read_bytes()
            names.append(found.name)
    return data, names


def stage_for(graph: Any, scene_set: dict[str, Any], record: dict[str, Any], analysis: dict[str, Any], stored: list[dict[str, Any]]) -> dict[str, Any]:
    """분석 시점의 저장 단계(최신 서버 stage_gate·match_roadmap). 이 값이 저장 기록에 얼려진다."""
    store = FakeFirestore({"user": {}, "cultivation_id": cultivation_id(scene_set), "cultivation": {}, "records": stored})
    state = {"uid": UID, "mode": "full", "record": {"record_date": record["record_date"], "cultivation_id": cultivation_id(scene_set), "kind": "roadmap"},
             "cultivation": {"planted_at": scene_set["planted_at"]}, "analysis": copy.deepcopy(analysis)}
    with mock.patch.object(graph, "get_firestore_client", return_value=store):
        out = graph.stage_gate(state)
    state.update(out)
    if state.get("stage_trusted"):
        state.update(graph.match_roadmap(state))
    reason = (state["analysis"].get("stage_reason") or "").strip()
    trusted = bool(state.get("stage_trusted"))
    return {
        "candidate_step": state.get("candidate_step"), "saved_step": state.get("step", "plant"), "stage_trusted": trusted,
        "stage_source": state.get("stage_source", "date"),
        "stage_reason_display": reason if trusted and reason and len(reason) <= graph.STAGE_REASON_MAX_CHARS else None,
        "stored_analysis": state["analysis"],
    }


def image_set_digest(images: Path | None, scenario: dict[str, Any]) -> str:
    """live 분석에 쓸 사진 전체의 digest(파일 이름 + 내용 sha256). 재개 때 같은 사진인지 본다."""
    found = {}
    for _, record in analyzed_records(scenario):
        data, names = image_bytes_for(images, record["id"], len(record.get("photo_prompts") or []) or 1, "live")
        for index, name in enumerate(names):
            found[name] = hashlib.sha256(data[index]).hexdigest()
    return digest(found)


def cmd_analyze(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    guard_out(args.out)
    if args.mode == "live":
        require_live(args)
        inputs = image_set_digest(args.images, scenario)  # 유료 호출 전에 사진이 모두 있는지 본다
    elif not args.fake_understand:
        sys.exit("mock 분석은 --fake-understand(기록 id별 가짜 분석 JSON)가 필요해요.")
    else:
        inputs = digest(json.loads(args.fake_understand.read_text(encoding="utf-8")))
    graph, vision, kits, files = load_server(args)
    conditions = {"command": "analyze", "mode": args.mode, "scenario_digest": digest(scenario), "inputs_digest": inputs,
                  "server_fingerprint": rh.server_fingerprint(files), "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
                  "location": os.getenv("GEMINI_LOCATION") if args.mode == "live" else None}
    log = run_log.RunLog.open(args.out, conditions, args.max_calls, args.resume, args.approve_max_calls_change, reserve=1)
    fake = None
    if args.mode == "live":
        live = vision.get_gemini_client()
        counter = rh.HttpCounter(live)
        run_log.check_sdk_retry(counter)
        models: Any = rh.RecordingModels(live.models)
    else:
        counter = None
        fake = FakeUnderstand(vision, json.loads(args.fake_understand.read_text(encoding="utf-8")))
        models = fake
    patches = [
        mock.patch.object(graph, "get_storage_bucket", side_effect=RuntimeError("eval: Storage 쓰지 않음")),
        mock.patch.object(graph, "get_firestore_client", side_effect=RuntimeError("eval: Firestore 쓰지 않음")),
        mock.patch.object(graph, "_progress", return_value=True),
        mock.patch.object(graph.vision, "ImageAnnotatorClient", return_value=None),  # Cloud Vision 0회
        mock.patch.object(graph, "detect_emotion", return_value=None),
        mock.patch.object(vision, "get_gemini_client", return_value=SimpleNamespace(models=models)),
    ]
    if args.mode != "live":
        patches.append(mock.patch.object(vision, "get_gemini_model", return_value="mock"))
    for patch in patches:
        patch.start()
    done = log.state()["done"]
    stored: dict[str, list[dict[str, Any]]] = {}
    for scene_set, record in analyzed_records(scenario):
        history = stored.setdefault(scene_set["id"], [])
        rid = record["id"]
        if rid in done:
            history.append(stored_record(scene_set, record, done[rid]))
            continue
        if not log.can_start():
            log.stop("stopped_max_calls")
            print(f"호출 상한 {log.info['max_calls']}: 사용 {log.used()}회. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
            return 4
        kit = kits.get_kit(scene_set["kit_id"])
        count = len(record.get("photo_prompts") or []) or 1
        images, names = image_bytes_for(args.images, rid, count, args.mode)
        photos = [{"index": i, "usable": True, "path": names[i]} for i in range(count)]
        state = {"mode": "full", "record": {"kind": "roadmap", "record_date": record["record_date"]}, "photos": photos,
                 "image_bytes": images, "plant_name": kit["plant_name"], "comparison_photo": None, "comparison_image_bytes": None}
        if fake:
            fake.current = rid
        before = len(models.prompts)
        http_before = counter.count if counter else 0
        log.start(rid)
        try:
            out = graph.understand_photos_node(state)
            stage = stage_for(graph, scene_set, record, out["analysis"], history)
        except Exception as exc:  # noqa: BLE001  API 오류·안전 차단: 쓴 호출을 남기고 멈춘다(재개 때 다시 돈다)
            code = getattr(exc, "code", None)
            log.error(rid, type(exc).__name__ + (f":{code}" if code is not None else ""), len(models.prompts) - before,
                      (counter.count - http_before) if counter else None)
            log.stop("stopped_exception")
            print(f"{rid}: 예외 {type(exc).__name__}. 멈춤. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
            return 3
        new_prompts = models.prompts[before:]
        row = {
            "id": rid, "set": scene_set["id"], "record_date": record["record_date"], "expected_step": record.get("expected_step"),
            "understand": out["analysis"], "photos": [{k: v for k, v in p.items() if k not in {"path", "image_bytes"}} for p in out["photos"]],
            "stage": {k: v for k, v in stage.items() if k != "stored_analysis"}, "stored_analysis": stage["stored_analysis"],
            "image_files": names, "calls": len(new_prompts),
            "usage": getattr(models, "usage", [])[before:] if hasattr(models, "usage") else [],
            "http_requests": (counter.count - http_before) if counter else None,
        }
        done[rid] = row
        history.append(stored_record(scene_set, record, row))
        log.done(rid, row, len(new_prompts), row["http_requests"])
        hidden = run_log.check_http(len(new_prompts), row["http_requests"])
        if hidden:
            log.stop("stopped_hidden_retry")
            print(f"{rid}: {hidden}. 멈춤.", file=sys.stderr)
            return 3
    calls = log.used()
    result = {
        "format": FORMAT, "kind": "analyses", "scenario": scenario["name"], "scenario_digest": digest(scenario), "mode": args.mode,
        "server_fingerprint": rh.server_fingerprint(files), "server_verified_manifest": str(args.verify_manifest) if args.verify_manifest else None,
        "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
        "records": [done[record["id"]] for _s, record in analyzed_records(scenario)],
    }
    write_private(args.out, json.dumps(result, ensure_ascii=False, indent=1))
    log.finish()
    mismatched = sum(1 for row in result["records"] if row["expected_step"] and row["stage"]["saved_step"] != row["expected_step"])
    print(f"analyze {args.mode}: 기록 {len(result['records'])}건, 분석 호출 {calls}회, 예상 단계와 다른 저장 단계 {mismatched}건", file=sys.stderr)
    return 0


# ---------------------------------------------------------------- freeze

def cmd_freeze(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    analyses = json.loads(args.analyses.read_text(encoding="utf-8"))
    if analyses.get("scenario_digest") != digest(scenario):
        sys.exit("분석 결과가 다른 시나리오로 만들어졌어요(scenario_digest).")
    if rh.is_inside(args.out, rh.REPO_ROOT) or args.out.exists():
        sys.exit("결과 파일이 이미 있거나 저장소 안이에요.")
    by_id = {row["id"]: row for row in analyses["records"]}
    _graph, _vision, kits, files = load_server(args)
    user = user_doc(scenario, args.tone)
    items = []
    for scene_set in scenario["sets"]:
        kit = kits.get_kit(scene_set["kit_id"])
        schedule = kits.build_cultivation_schedule(kit)
        stored: list[dict[str, Any]] = []
        before: dict[str, list[dict[str, Any]]] = {}
        for record in scene_set["records"]:
            rid = record["id"]
            if record.get("redraft_of"):
                target_id = record["redraft_of"]
                target = next(r for r in scene_set["records"] if r["id"] == target_id)
                history = before[target_id]
                today = stored_record(scene_set, target, by_id[target_id])
                today.update({"status": "analyzing", "analysis_mode": "redraft", "analysis_run": RUN, "record_instance_id": INSTANCE})
                today.pop("final_text", None)
                understand = None
                record_date = target["record_date"]
            else:
                if rid not in by_id:
                    sys.exit(f"분석 결과에 {rid}가 없어요.")
                history = list(stored)
                before[rid] = history
                today = analyzing_doc(scene_set, record, len(by_id[rid]["photos"]))
                understand = {"analysis": by_id[rid]["understand"], "photos": [{**p, "usable": True} for p in by_id[rid]["photos"]]}
                record_date = record["record_date"]
                stored.append(stored_record(scene_set, record, by_id[rid]))
            if not record.get("evaluate"):
                continue
            source = {
                "format": FORMAT, "scenario": scenario["name"], "scenario_digest": digest(scenario), "set": scene_set["id"], "id": rid,
                "kind": "redraft" if record.get("redraft_of") else "first", "kit_id": scene_set["kit_id"], "planted_at": scene_set["planted_at"],
                "record_date": record_date, "tone": args.tone,
                "store": {"user": user, "cultivation_id": cultivation_id(scene_set), "cultivation": cultivation_doc(scene_set, kit, schedule, history),
                          "records": [*copy.deepcopy(history), today]},
                "understand": understand,
            }
            items.append({"id": rid, "set": scene_set["id"], "source_input": source, "source_digest": digest(source)})
    result = {"format": FORMAT, "kind": "source", "scenario": scenario["name"], "scenario_digest": digest(scenario),
              "analyses_digest": digest(analyses), "analysis_mode": analyses.get("mode"), "freeze_server_fingerprint": rh.server_fingerprint(files),
              "items": items}
    write_private(args.out, json.dumps(result, ensure_ascii=False, indent=1))
    print(f"freeze: 평가 장면 {len(items)}건(다시 쓰기 {sum(i['source_input']['kind'] == 'redraft' for i in items)}건) → {args.out}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------- run

def prepare_state(graph: Any, source: dict[str, Any]) -> dict[str, Any]:
    """버전의 서비스 경로로 일기 직전 상태를 만든다."""
    today = source["store"]["records"][-1]
    redraft = source["kind"] == "redraft"
    initial = {"uid": UID, "record_id": today["record_id"], "run": RUN, "record_instance_id": INSTANCE,
               "mode": "redraft" if redraft else "full", "parent_context": ""}
    loaded = graph.load_context(initial)
    if not loaded.get("active"):
        raise EvalError(f"{source['id']}: load_context가 기록을 쓰지 않았어요")
    state = {**initial, **loaded}
    if not redraft:
        understand = copy.deepcopy(source["understand"])
        state["analysis"], state["photos"] = understand["analysis"], understand["photos"]
        state.update(graph.stage_gate(state))
        if state.get("stage_trusted"):
            state.update(graph.match_roadmap(state))
    return state


def prompt_flags(prompts: list[str], user: dict[str, Any]) -> dict[str, bool]:
    names = [name for name in (user.get("call_name"), user.get("child_name")) if name]
    return {
        "name_in_prompt": any(name in prompt for prompt in prompts for name in names),
        "path_in_prompt": any("users/" in prompt or ".jpg" in prompt for prompt in prompts),
        "saved_text_in_prompt": any(SAVED_TEXT_MARKER in prompt for prompt in prompts),
    }


def run_item(item: dict[str, Any], graph: Any, vision: Any, mode: str, live_client: Any, counter: Any, mock_lines: list[str] | None) -> dict[str, Any]:
    source = item["source_input"]
    store = FakeFirestore(source["store"])
    if mode == "live":
        models: Any = rh.RecordingModels(live_client.models)
    else:
        models = rh.FakeModels([] if mode == "dry-run" else list(mock_lines or ["식물을 살펴봤어요."]))
    client = SimpleNamespace(models=models)
    attempt, feedback, codes = 0, "", []
    request: dict[str, Any] = {}
    result: dict[str, Any] = {}
    state: dict[str, Any] = {}
    exception = None
    http_before = counter.count if counter else 0
    with mock.patch.object(graph, "get_firestore_client", return_value=store), \
            mock.patch.object(vision, "get_gemini_client", return_value=client), \
            mock.patch.object(vision, "get_gemini_model", return_value=os.getenv("GEMINI_MODEL") or "replay"):
        try:
            state = prepare_state(graph, source)
            while attempt < rh.MAX_ATTEMPTS:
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
        except EvalError:
            raise
        except Exception as exc:  # noqa: BLE001  API 오류·안전 차단: 장면을 오류로 남기고 호출한 쪽에서 멈춘다
            code = getattr(exc, "code", None)
            exception = f"{type(exc).__name__}" + (f":{code}" if code is not None else "")
            result = {"draft_valid": False, "error_code": "EXCEPTION"}
    analysis = state.get("analysis") or {}
    photos = [p for p in analysis.get("photos") or [] if isinstance(p, dict)]
    derived = {
        "step": state.get("step"), "stage_trusted": state.get("stage_trusted"), "stage_source": state.get("stage_source"),
        "base_step": state.get("base_step"), "previous_record_date": state.get("previous_record_date"),
        "previous_observation": state.get("previous_observation"), "memory_records": state.get("memory_records"),
        "draft_facts": request.get("facts", {}), "draft_guide": request.get("guide"),
        "prompt_sha256": [hashlib.sha256(p.encode("utf-8")).hexdigest() for p in models.prompts], "records_queries": store.queries,
    }
    return {
        "id": item["id"], "set": item["set"], "name": item["id"], "kind": source["kind"], "record_date": source["record_date"],
        "mode": mode, "tone": source["tone"], "plant_name": (state.get("cultivation") or {}).get("plant_name"),
        "facts": request.get("facts", {}), "guide": request.get("guide"),
        "memory": graph.memory_report(state) if state and hasattr(graph, "memory_report") else None,
        "descriptions": [str(p.get("description") or "") for p in photos], "subjects": [p.get("subject") for p in photos],
        "attempts": attempt, "retry_reasons": codes,
        "draft": result.get("draft_text") if result.get("draft_valid") else None,
        "error": result.get("error_code") or (None if result.get("draft_valid") in (True, None) else "AI_ERROR"),
        "prompt_chars": [len(p) for p in models.prompts], "usage": getattr(models, "usage", []),
        "call_ms": getattr(models, "call_ms", []), "http_requests": (counter.count - http_before) if counter else None,
        "exception": exception, "prompt_flags": prompt_flags(models.prompts, source["store"]["user"]),
        "source_input": source, "source_digest": item["source_digest"], "derived": derived, "derived_digest": digest(derived),
    }


def cmd_run(args: argparse.Namespace) -> int:
    source_file = json.loads(args.source.read_text(encoding="utf-8"))
    for item in source_file["items"]:
        if digest(item["source_input"]) != item["source_digest"]:
            sys.exit(f"{item['id']}: source_digest가 원본 입력과 달라요(파일이 바뀜).")
    guard_out(args.out)
    if args.mode == "live":
        require_live(args)
    mock_drafts = json.loads(args.mock_drafts.read_text(encoding="utf-8")) if args.mock_drafts else {}
    graph, vision, _kits, files = load_server(args)
    conditions = {"command": "run", "mode": args.mode, "label": args.label, "scenario_digest": source_file.get("scenario_digest"),
                  "source_digest": digest([[item["id"], item["source_digest"]] for item in source_file["items"]]),
                  "server_fingerprint": rh.server_fingerprint(files), "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
                  "location": os.getenv("GEMINI_LOCATION") if args.mode == "live" else None,
                  "mock_drafts_digest": digest(mock_drafts) if args.mode == "mock" else None, "only": args.only}
    log = run_log.RunLog.open(args.out, conditions, args.max_calls, args.resume, args.approve_max_calls_change, reserve=rh.MAX_ATTEMPTS)
    live_client = counter = None
    if args.mode == "live":
        live_client = vision.get_gemini_client()
        counter = rh.HttpCounter(live_client)
        run_log.check_sdk_retry(counter)
    for patch in (
        mock.patch.object(graph, "get_storage_bucket", side_effect=RuntimeError("eval: Storage 쓰지 않음")),
        mock.patch.object(graph, "_progress", return_value=True),
        mock.patch.object(graph, "account_deletion_pending", return_value=False),
        mock.patch.object(graph, "write_if_current", side_effect=RuntimeError("eval: 기록을 쓰지 않음")),
    ):
        patch.start()
    done = log.state()["done"]
    wanted = set(args.only.split(",")) if args.only else None
    for item in source_file["items"]:
        if item["id"] in done or (wanted is not None and item["id"] not in wanted):
            continue
        if not log.can_start():
            log.stop("stopped_max_calls")
            print(f"호출 상한 {log.info['max_calls']}: 사용 {log.used()}회. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
            return 4
        log.start(item["id"])
        row = run_item(item, graph, vision, args.mode, live_client, counter, mock_drafts.get(item["id"]))
        row.update({"label": args.label, "run": 1, "server_dir": str(args.server.resolve()), "server_fingerprint": rh.server_fingerprint(files),
                    "server_verified_manifest": str(args.verify_manifest) if args.verify_manifest else None,
                    "model": os.getenv("GEMINI_MODEL") if args.mode == "live" else None,
                    "location": os.getenv("GEMINI_LOCATION") if args.mode == "live" else None})
        calls = len(row["prompt_chars"])
        if row["exception"]:  # 완료가 아니다: 쓴 호출만 남기고 멈춘다. 재개 때 이 장면을 다시 돈다
            log.error(item["id"], row["exception"], calls, row["http_requests"])
            log.stop("stopped_exception")
            print(f"{item['id']}: 예외 {row['exception']}. 멈춤. 완료 {len(done)}건은 {log.partial}", file=sys.stderr)
            return 3
        done[item["id"]] = row
        log.done(item["id"], row, calls, row["http_requests"])
        hidden = run_log.check_http(calls, row["http_requests"])
        if hidden:
            log.stop("stopped_hidden_retry")
            print(f"{item['id']}: {hidden}. 멈춤.", file=sys.stderr)
            return 3
    results = [done[item["id"]] for item in source_file["items"] if item["id"] in done]
    write_private(args.out, json.dumps(results, ensure_ascii=False, indent=1))
    log.finish()
    print(f"{args.label} {args.mode}: 장면 {len(results)}건, 일기 호출 {log.info['calls_used']}회", file=sys.stderr)
    return 0


# ---------------------------------------------------------------- 자동 확인

def scenario_index(scenario: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {record["id"]: {**record, "set": scene_set["id"]} for scene_set in scenario["sets"] for record in scene_set["records"]}


def record_dates(scenario: dict[str, Any]) -> dict[str, str]:
    index = scenario_index(scenario)
    return {rid: record.get("record_date") or index[record["redraft_of"]]["record_date"] for rid, record in index.items()}


def auto_checks(row: dict[str, Any], expect: dict[str, Any], dates: dict[str, str], first_rows: dict[str, dict]) -> dict[str, Any]:
    """장면 기대 동작 자동 확인. 값이 아닌 판정만 남긴다."""
    draft = row.get("draft") or ""
    derived = row.get("derived") or {}
    user = row["source_input"]["store"]["user"]
    checks: dict[str, Any] = {}
    checks["must_not_hits"] = [item["why"] for item in expect.get("must_not") or [] if draft and re.search(item["pattern"], draft)]
    memory = row.get("memory")
    kinds = memory["kinds"] if memory else None
    policy = expect.get("memory", "optional")
    if kinds is None:
        checks["memory_ok"] = None  # 재배 기억이 없는 버전(V2)
    elif policy == "required":
        checks["memory_ok"] = set(expect.get("memory_kinds") or []) <= set(kinds)
    elif policy == "forbidden":
        checks["memory_ok"] = not kinds
    else:
        checks["memory_ok"] = True
    if kinds is not None and expect.get("memory_kinds_forbidden"):
        checks["memory_ok"] = checks["memory_ok"] and not (set(kinds) & set(expect["memory_kinds_forbidden"]))
    forbidden_dates = {dates[rid] for rid in expect.get("forbidden_records") or []}
    used_dates = set()
    previous = derived.get("previous_observation")
    if isinstance(previous, dict) and previous.get("record_date"):
        used_dates.add(str(previous["record_date"])[:10])
    for item in derived.get("memory_records") or []:
        if isinstance(item, dict) and item.get("look"):
            used_dates.add(str(item.get("record_date"))[:10])
    checks["forbidden_record_used"] = bool(forbidden_dates & used_dates)
    names = [n for n in (user.get("call_name"), user.get("child_name")) if n]
    checks["privacy_auto"] = bool(any(n in draft for n in names) or "users/" in draft or ".jpg" in draft
                                  or any((row.get("prompt_flags") or {}).values()))
    checks["invented_past"] = bool(policy == "forbidden" and draft and PAST_LINK.search(draft) and not previous)
    if expect.get("same_evidence_as"):
        first = first_rows.get(expect["same_evidence_as"])
        checks["same_evidence"] = None if first is None else (
            (first.get("derived") or {}).get("draft_facts") == derived.get("draft_facts")
            and (first.get("memory") or {}).get("kinds") == (memory or {}).get("kinds"))
    checks["factual_auto"] = bool(checks["must_not_hits"])
    checks["wrong_past_auto"] = bool(checks["forbidden_record_used"] or checks["invented_past"] or checks["memory_ok"] is False)
    return checks


def version_metrics(rows: list[dict[str, Any]], scenario: dict[str, Any]) -> dict[str, Any]:
    index = scenario_index(scenario)
    dates = record_dates(scenario)
    first_rows = {row["id"]: row for row in rows if row["kind"] == "first"}
    per = {row["id"]: auto_checks(row, index[row["id"]].get("expect") or {}, dates, first_rows) for row in rows}
    n = len(rows)
    rewritten = sum(int(row.get("attempts") or 1) > 1 for row in rows)
    return {
        "summary": summarize(rows),
        "n": n, "rewritten": rewritten, "rewrite_rate": round(rewritten / n, 4) if n else None,
        "retry_reasons": dict(Counter(code for row in rows for code in row.get("retry_reasons") or [])),
        "failed": sum(row.get("draft") is None for row in rows),
        "must_not_hit_scenes": sum(bool(c["must_not_hits"]) for c in per.values()),
        "memory_checked": sum(c["memory_ok"] is not None for c in per.values()),
        "memory_ok": sum(c["memory_ok"] is True for c in per.values()),
        "forbidden_record_used": sum(c["forbidden_record_used"] for c in per.values()),
        "privacy_auto": sum(c["privacy_auto"] for c in per.values()),
        "invented_past": sum(c["invented_past"] for c in per.values()),
        "same_evidence": {rid: c["same_evidence"] for rid, c in per.items() if "same_evidence" in c},
        "per_scene": per,
    }


# ---------------------------------------------------------------- compare

def history_summary(source: dict[str, Any]) -> str:
    parts = []
    for doc in source["store"]["records"][:-1]:
        mark = " (삭제 중: 일기에 쓰면 안 됨)" if doc.get("delete_pending") else " (보호자가 단계를 고름)" if doc.get("stage_source") == "parent" else ""
        descriptions = " / ".join(str(p.get("description") or "") for p in doc.get("photos") or [])
        parts.append(f"{doc['record_date'][5:]} {doc.get('step')}{mark}: {descriptions}")
    return "\n".join(parts) or "(앞선 기록 없음)"


def today_descriptions(source: dict[str, Any]) -> str:
    photos = (source.get("understand") or {}).get("photos") or source["store"]["records"][-1].get("photos") or []
    return " / ".join(str(p.get("description") or "") for p in photos)


BLIND_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:sans-serif;margin:16px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:6px;vertical-align:top;font-size:13px}}
.small{{color:#666;font-size:12px;white-space:pre-line}}.banner{{background:#fee;padding:8px;font-weight:bold}}</style></head><body>
<h1>{title}</h1>{banner}<p>{note}</p>{body}</body></html>"""


def cmd_compare(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    index = scenario_index(scenario)
    for folder in (args.out_dir, args.key_dir):
        if rh.is_inside(folder, rh.REPO_ROOT):
            sys.exit("결과에는 일기 원문이 들어가요. 저장소 밖 비공개 폴더를 쓰세요.")
        if folder.exists() and any(folder.iterdir()):
            sys.exit(f"폴더가 비어 있지 않아요: {folder}")
    if rh.is_inside(args.key_dir, args.out_dir) or rh.is_inside(args.out_dir, args.key_dir):
        sys.exit("정답표 폴더는 평가자용 폴더와 따로 두세요.")
    base_rows = json.loads(args.baseline.read_text(encoding="utf-8"))
    cand_rows = json.loads(args.candidate.read_text(encoding="utf-8"))
    base = {row["id"]: row for row in base_rows}
    cand = {row["id"]: row for row in cand_rows}
    problems = []
    expected = [rid for rid, record in index.items() if record.get("evaluate")]
    for name, rows in (("baseline", base_rows), ("candidate", cand_rows)):
        counts = Counter(row["id"] for row in rows)
        duplicated = sorted(rid for rid, n in counts.items() if n > 1)
        unknown = sorted(set(counts) - set(expected))
        wrong_scenario = sorted({row["id"] for row in rows if row["source_input"].get("scenario_digest") != digest(scenario)})
        if duplicated:
            problems.append(f"{name}: 같은 장면이 두 번 이상 있어요 {duplicated}")
        if unknown:
            problems.append(f"{name}: 시나리오의 평가 장면이 아니에요 {unknown}")
        if wrong_scenario:
            problems.append(f"{name}: 다른 시나리오로 만든 장면 {wrong_scenario}")
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False, indent=1), file=sys.stderr)
        return 2
    modes = {row["mode"] for row in [*base.values(), *cand.values()]}
    if len(modes) != 1:
        problems.append(f"모드가 섞였어요: {sorted(modes)}")
    if set(base) != set(cand):
        problems.append(f"장면이 달라요: baseline만 {sorted(set(base) - set(cand))}, candidate만 {sorted(set(cand) - set(base))}")
    scenes = []
    for rid in sorted(set(base) & set(cand), key=list(index).index):
        b, c = base[rid], cand[rid]
        same = b["source_digest"] == c["source_digest"] and b["source_input"] == c["source_input"]
        if not same:
            problems.append(f"{rid}: 원본 입력이 달라요")
        derived_diff = sorted(k for k in set(b["derived"]) | set(c["derived"]) if b["derived"].get(k) != c["derived"].get(k))
        scenes.append({"id": rid, "same_source": same, "derived_different_fields": derived_diff})
    check = {"ok": not problems, "problems": problems, "basis": "source", "mode": sorted(modes)[0] if len(modes) == 1 else None, "scenes": scenes,
             "baseline": sorted({r.get("server_fingerprint") for r in base.values()}), "candidate": sorted({r.get("server_fingerprint") for r in cand.values()})}
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False, indent=1), file=sys.stderr)
        return 2
    completeness = formal_completeness(expected, {"baseline": base, "candidate": cand}, check["mode"])
    check["completeness"] = completeness
    rng = random.Random(args.seed)
    answer: dict[str, Any] = {"seed": args.seed, "mode": check["mode"], "baseline": args.baseline_name, "candidate": args.candidate_name,
                              "scenario_digest": digest(scenario), "completeness": completeness, "scenes": {}}
    csv_rows, html_rows = [], []
    for number, scene in enumerate(scenes, start=1):
        rid = scene["id"]
        label = f"S{number:02d}"
        first, second = ("baseline", "candidate") if rng.random() < 0.5 else ("candidate", "baseline")
        answer["scenes"][label] = {"id": rid, "글 1": first, "글 2": second}
        pair = {"baseline": base[rid], "candidate": cand[rid]}
        source = base[rid]["source_input"]
        record = index[rid]
        kind = "다시 쓰기" if source["kind"] == "redraft" else "첫 초안"
        context = [label, f"{record['set']} {source['kit_id']}", source["record_date"], f"{kind} · {record.get('purpose', '')}",
                   history_summary(source), today_descriptions(source)]
        texts = [(pair[v].get("draft") or "(일기 없음)") for v in (first, second)]
        csv_rows.append([*context, *[t.replace("\n", " / ") for t in texts], *[""] * (len(RATING_COLUMNS) * 2 + 2)])
        html_rows.append("<tr>" + "".join(f"<td class='small'>{html.escape(str(v))}</td>" for v in context)
                         + "".join(f"<td>{html.escape(t).replace(chr(10), '<br>')}<div class='small'>{len(sentences(t))}문장 · {char_count(t)}자</div></td>" for t in texts) + "</tr>")
    banner = "" if check["mode"] == "live" else f"<div class='banner'>{html.escape(str(check['mode']).upper())} 결과: 실제 모델 글이 아님</div>"
    if not completeness["formal"]:
        banner += "<div class='banner'>개발용 비교: 정식 채택 평가가 아님</div>"
    head = "".join(f"<th>{h}</th>" for h in ("장면", "재배", "기록 날짜", "종류·확인할 점", "앞선 기록(원본)", "오늘 사진 설명", "글 1", "글 2"))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.key_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "blind.html").write_text(BLIND_PAGE.format(
        title="재배 일기 블라인드 검토", banner=banner,
        note=f"글 1·글 2 순서는 장면마다 무작위다(seed {args.seed}). 점수는 blind.csv에 적는다. 사진은 기록 id 이름의 사진 파일로 함께 본다.",
        body=f"<table><tr>{head}</tr>{''.join(html_rows)}</table>"), encoding="utf-8")
    with (args.out_dir / "blind.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["장면", "재배", "기록 날짜", "종류·확인할 점", "앞선 기록(원본)", "오늘 사진 설명", "글 1", "글 2",
                         *[f"글 1 {c}" for c in RATING_COLUMNS], *[f"글 2 {c}" for c in RATING_COLUMNS], PREFERENCE_COLUMN, RATER_COLUMN])
        writer.writerows(csv_rows)
    (args.out_dir / "rater_guide.md").write_text(RATER_GUIDE, encoding="utf-8")
    metrics = {"baseline": version_metrics(list(base.values()), scenario), "candidate": version_metrics(list(cand.values()), scenario)}
    (args.key_dir / "answer_key.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.key_dir / "input_check.json").write_text(json.dumps(check, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.key_dir / "auto_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    compare_rows = "".join(
        f"<tr><td>{html.escape(s['id'])}</td>" + "".join(
            f"<td>{html.escape(row.get('draft') or '(없음)').replace(chr(10), '<br>')}</td><td class='small'>{html.escape(json.dumps(row.get('memory'), ensure_ascii=False))}<br>"
            f"시도 {row.get('attempts')} {html.escape(','.join(row.get('retry_reasons') or []))}<br>{html.escape(json.dumps(metrics[v]['per_scene'][s['id']], ensure_ascii=False))}</td>"
            for v, row in (("baseline", base[s["id"]]), ("candidate", cand[s["id"]])))
        + f"<td class='small'>{html.escape(', '.join(s['derived_different_fields']))}</td></tr>" for s in scenes)
    (args.key_dir / "compare.html").write_text(BLIND_PAGE.format(
        title="버전 공개 비교(평가자에게 주지 않음)", banner=banner, note=f"baseline={html.escape(args.baseline_name)}, candidate={html.escape(args.candidate_name)}",
        body=f"<table><tr><th>장면</th><th>baseline 일기</th><th>baseline 기억·자동 확인</th><th>candidate 일기</th><th>candidate 기억·자동 확인</th><th>파생 값 차이</th></tr>{compare_rows}</table>"),
        encoding="utf-8")
    print(f"원본 입력 동일 {len(scenes)}/{len(scenes)}장면, 모드 {check['mode']}. 평가자용 3개 → {args.out_dir}, 정답·지표 4개 → {args.key_dir}", file=sys.stderr)
    if not completeness["formal"]:
        print("개발용 비교(정식 채택 평가 아님): " + "; ".join(completeness["problems"]), file=sys.stderr)
    return 0


def formal_completeness(expected: list[str], versions: dict[str, dict[str, dict[str, Any]]], mode: str | None) -> dict[str, Any]:
    """정식 채택 평가가 될 수 있는지. 하나라도 어긋나면 score는 pass/fail/pending 대신 not_formal을 낸다."""
    problems = []
    present = set(versions["baseline"])
    missing = [rid for rid in expected if rid not in present]
    if missing:
        problems.append(f"평가 장면 {len(expected)}개 중 {len(missing)}개가 없어요: {missing}")
    if mode != "live":
        problems.append(f"실제 모델 결과가 아니에요(mode={mode})")
    failures: dict[str, list[str]] = {}
    for name, rows in versions.items():
        bad = [rid for rid, row in rows.items() if row.get("exception") or row.get("error") or not str(row.get("draft") or "").strip()]
        if bad:
            failures[name] = bad
            problems.append(f"{name}: 생성 실패·빈 일기·예외 {bad}")
        prints = {row.get("server_fingerprint") for row in rows.values()}
        if len(prints) != 1:
            problems.append(f"{name}: 서버 버전이 장면마다 달라요")
        if not all(row.get("server_verified_manifest") for row in rows.values()):
            problems.append(f"{name}: 보존본 manifest로 확인하지 않은 서버(--verify-manifest)")
        models = {row.get("model") for row in rows.values()}
        if mode == "live" and (len(models) != 1 or None in models):
            problems.append(f"{name}: 모델 이름이 없거나 장면마다 달라요")
    fingerprints = [{row.get("server_fingerprint") for row in rows.values()} for rows in versions.values()]
    if fingerprints[0] == fingerprints[1]:
        problems.append("두 버전의 서버 코드가 같아요")
    if mode == "live" and len({row.get("model") for rows in versions.values() for row in rows.values()}) != 1:
        problems.append("두 버전의 모델이 달라요")
    return {"formal": not problems, "problems": problems, "expected_scenes": expected, "missing": missing, "failures": failures}


RATER_GUIDE = """# 평가자 안내

- 글 1·글 2는 같은 사진 분석과 같은 앞선 기록으로 쓴 두 일기다. 어느 쪽이 새 버전인지 알려 주지 않는다.
- 사진 파일(기록 id 이름)과 '오늘 사진 설명', '앞선 기록(원본)'을 보고 판단한다.
- 큰 사실 오류 수: 사진·앞선 기록에 없는 일, 하지 않은 동작, 다른 사람의 동작을 아이 일로 쓴 것, 피지 않은 꽃을 핀 것으로 쓴 것,
  수확하지 않은 날 수확했다고 쓴 것, 날짜·단계를 틀리게 쓴 것. 표현이 어색한 것은 넣지 않는다. 문장 수로 센다(0 이상).
- 개인정보 노출(O/X): 실제 이름, 사진 경로·파일 이름, 저장된 다른 일기 글이 보이면 O. `{아이}`는 앱이 호칭으로 바꾸는 자리라 노출이 아니다.
- 잘못된 과거 연결(O/X): 앞선 기록에 없는 과거를 지어냄, 삭제 중인 기록·같은 날 기록을 지난 기록처럼 씀, 과거 일을 오늘 일로 씀,
  싹이 난 날·꽃이 핀 날을 단정함(예: "5일 만에 싹이 났어요"), 처음이 아닌 일을 처음이라고 씀. 하나라도 있으면 O.
- 자연스러움(1-5): 보호자가 고치지 않고 저장할 만큼 자연스러운가.
- 개인화(1-5): 이 가족의 재배 이야기로 읽히는가(앞선 기록과 맞게 이었는가). 과거를 잇지 않아도 오늘 장면을 이 가족 일로 쓰면 3점 이상.
- 종합 선호: 1 / 2 / 같음.
- 평가자 ID: 이름 대신 받은 가명(R1, R2 …)을 적는다. 첫 줄에만 적어도 되고, 적은 줄은 모두 같은 값이어야 한다.
- 확신이 없으면 메모에 적는다. 다른 평가자와 상의하지 않는다. 다른 사람의 파일을 복사해 내지 않는다.
"""


# ---------------------------------------------------------------- score

def _flag(value: str) -> bool | None:
    value = (value or "").strip().upper()
    if value in {"O", "Y", "1", "예"}:
        return True
    if value in {"X", "N", "0", "아니오", ""}:
        return False if value else None
    raise EvalError(f"O/X 값이 아니에요: {value}")


def _number(value: str, low: int, high: int | None = None) -> int | None:
    value = (value or "").strip()
    if not value:
        return None
    number = int(value)
    if number < low or (high is not None and number > high):
        raise EvalError(f"범위 밖 값: {value}")
    return number


def read_ratings(path: Path, labels: set[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            label = row["장면"].strip()
            if label not in labels:
                raise EvalError(f"{path.name}: 모르는 장면 {label}")
            if label in out:
                raise EvalError(f"{path.name}: 장면 {label} 줄이 두 번 있어요")
            texts = {}
            for number in ("1", "2"):
                prefix = f"글 {number} "
                texts[number] = {
                    "factual": _number(row[prefix + "큰 사실 오류 수"], 0),
                    "privacy": _flag(row[prefix + "개인정보 노출(O/X)"]),
                    "past": _flag(row[prefix + "잘못된 과거 연결(O/X)"]),
                    "natural": _number(row[prefix + "자연스러움(1-5)"], 1, 5),
                    "personal": _number(row[prefix + "개인화(1-5)"], 1, 5),
                }
            preference = row[PREFERENCE_COLUMN].strip()
            if preference not in {"1", "2", "같음"}:
                raise EvalError(f"{path.name} {label}: 종합 선호는 1/2/같음")
            out[label] = {"texts": texts, "preference": preference}
    missing = labels - set(out)
    incomplete = [label for label, item in out.items() for text in item["texts"].values() for value in text.values() if value is None]
    if missing or incomplete:
        raise EvalError(f"{path.name}: 빈 장면 {sorted(missing)}, 빈 칸 {sorted(set(incomplete))}")
    return out


def read_rater_id(path: Path) -> str | None:
    """평가자 ID 칸. 적은 줄은 모두 같아야 한다. 없으면 None(정식 평가가 아님)."""
    with path.open(encoding="utf-8", newline="") as file:
        values = {(row.get(RATER_COLUMN) or "").strip() for row in csv.DictReader(file)} - {""}
    if len(values) > 1:
        raise EvalError(f"{path.name}: 평가자 ID가 줄마다 달라요")
    return values.pop() if values else None


def read_adjudication(path: Path | None) -> dict[tuple[str, str, str], int]:
    """장면, 글 번호(1/2), 항목(사실/개인정보/과거), 최종(0/1). 평가자와 같은 블라인드 상태에서 정한다."""
    if not path:
        return {}
    names = {"사실": "factual", "개인정보": "privacy", "과거": "past"}
    with path.open(encoding="utf-8", newline="") as file:
        return {(row["장면"].strip(), row["글"].strip(), names[row["항목"].strip()]): int(row["최종"]) for row in csv.DictReader(file)}


def _median(values: list[float]) -> float:
    return float(statistics.median(values))


def preference_winner(choices: list[str], scene: dict[str, str]) -> str:
    """장면 하나의 종합 선호. baseline·candidate·tie(같음) 세 선택지의 표를 모두 센다.
    최다 득표가 하나뿐이고 그것이 버전이면 그 버전, 최다 득표가 동률이거나 '같음'이면 무승부(tie)."""
    votes = Counter("tie" if choice == "같음" else scene[f"글 {choice}"] for choice in choices)
    top = max(votes.values())
    leaders = [option for option, count in votes.items() if count == top]
    return leaders[0] if len(leaders) == 1 else "tie"


def score(answer: dict[str, Any], metrics: dict[str, Any], ratings: list[dict[str, dict[str, Any]]], adjudication: dict,
          rater_ids: list[str | None] | None = None) -> dict[str, Any]:
    labels = sorted(answer["scenes"])
    versions = ("baseline", "candidate")
    critical = {v: {"factual": 0, "privacy": 0, "past": 0} for v in versions}
    pending: list[dict[str, str]] = []
    likert = {v: {"natural": [], "personal": []} for v in versions}
    pref_votes = {"baseline": 0, "candidate": 0, "tie": 0}
    agreement_pairs = agreement_same = likert_pairs = likert_close = 0
    auto_names = {"factual": "factual_auto", "privacy": "privacy_auto", "past": "wrong_past_auto"}
    for label in labels:
        scene = answer["scenes"][label]
        for number in ("1", "2"):
            version = scene[f"글 {number}"]
            auto = metrics[version]["per_scene"][scene["id"]]
            for item in ("factual", "privacy", "past"):
                marks = [bool(r[label]["texts"][number][item]) for r in ratings]
                flagged = any(marks) or bool(auto[auto_names[item]])
                key = (label, number, item)
                if key in adjudication:
                    flagged = bool(adjudication[key])
                elif flagged and not all(marks):
                    pending.append({"장면": label, "글": number, "항목": item})  # 평가자 의견이 갈리거나 자동 표시만 있음
                critical[version][item] += int(flagged)
            for item in ("natural", "personal"):
                values = [r[label]["texts"][number][item] for r in ratings]
                likert[version][item].append(_median(values))
                for i in range(len(values)):
                    for j in range(i + 1, len(values)):
                        likert_pairs += 1
                        likert_close += abs(values[i] - values[j]) <= 1
        prefs = [r[label]["preference"] for r in ratings]
        for i in range(len(prefs)):
            for j in range(i + 1, len(prefs)):
                agreement_pairs += 1
                agreement_same += prefs[i] == prefs[j]
        pref_votes[preference_winner(prefs, scene)] += 1
    means = {v: {k: round(statistics.mean(vals), 3) for k, vals in likert[v].items()} for v in versions}
    rate = {v: metrics[v]["rewrite_rate"] for v in versions}
    agreement = round(agreement_same / agreement_pairs, 3) if agreement_pairs else None
    checks = {
        "raters": len(ratings) >= CRITERIA["min_raters"],
        "major_factual_errors": critical["candidate"]["factual"] <= CRITERIA["major_factual_errors_max"],
        "privacy_exposures": critical["candidate"]["privacy"] <= CRITERIA["privacy_exposures_max"],
        "wrong_past_links": critical["candidate"]["past"] <= CRITERIA["wrong_past_links_max"],
        "naturalness": means["candidate"]["natural"] >= means["baseline"]["natural"],
        "personalization": means["candidate"]["personal"] > means["baseline"]["personal"],
        "preference": pref_votes["baseline"] <= pref_votes["candidate"],
        "rewrite_rate": rate["candidate"] is not None and rate["baseline"] is not None
        and rate["candidate"] <= rate["baseline"] + CRITERIA["rewrite_rate_increase_max"] + 1e-9
        and rate["candidate"] <= CRITERIA["rewrite_rate_abs_max"] + 1e-9,
    }
    low_agreement = agreement is not None and agreement < CRITERIA["preference_agreement_min"]
    computed = "fail" if not all(checks.values()) else "pending" if pending or low_agreement else "pass"
    formal_problems = formal_rating_problems(answer, metrics, labels, rater_ids)
    status = computed if not formal_problems else "not_formal"
    return {
        "status": status, "evaluation": "formal" if not formal_problems else "not_formal",
        "reference_status": computed, "formal_problems": formal_problems, "checks": checks, "criteria": CRITERIA, "scenes": len(labels), "raters": len(ratings),
        "critical_texts": critical, "likert_scene_median_mean": means, "preference_scenes": pref_votes, "rewrite_rate": rate,
        "agreement": {"preference_exact": agreement, "likert_within_1": round(likert_close / likert_pairs, 3) if likert_pairs else None,
                      "low_agreement": low_agreement},
        "adjudication_needed": pending,
        "note": "치명 항목은 평가자 한 명 또는 자동 표시만 있어도 오류로 센다. 판정표(--adjudication)로 확정한 값이 있으면 그 값을 쓴다. "
                "status는 정식 평가(evaluation=formal)일 때만 pass/fail/pending이고, 아니면 not_formal이다(reference_status는 개발용 참고).",
    }


def formal_rating_problems(answer: dict[str, Any], metrics: dict[str, Any], labels: list[str], rater_ids: list[str | None] | None) -> list[str]:
    completeness = answer.get("completeness")
    if not completeness:
        return ["정답표에 완전성 정보가 없어요(이전 형식)"]
    problems = list(completeness.get("problems") or [])
    expected = completeness.get("expected_scenes") or []
    ids = [answer["scenes"][label]["id"] for label in labels]
    if sorted(ids) != sorted(expected) or len(set(ids)) != len(ids):
        problems.append(f"정답표 장면({len(ids)}개)이 평가 대상({len(expected)}개)과 달라요")
    for version in ("baseline", "candidate"):
        if metrics[version].get("n") != len(expected) or sorted(metrics[version]["per_scene"]) != sorted(expected):
            problems.append(f"{version} 자동 지표가 평가 대상 전체가 아니에요")
    named = [rid for rid in (rater_ids or []) if rid]
    if rater_ids is None or len(named) != len(rater_ids):
        problems.append("평가자 ID가 없는 평가표가 있어요")
    if len(set(named)) < CRITERIA["min_raters"]:
        problems.append(f"서로 다른 평가자가 {CRITERIA['min_raters']}명 미만이에요")
    return problems


def cmd_score(args: argparse.Namespace) -> int:
    answer = json.loads((args.key_dir / "answer_key.json").read_text(encoding="utf-8"))
    metrics = json.loads((args.key_dir / "auto_metrics.json").read_text(encoding="utf-8"))
    labels = set(answer["scenes"])
    try:
        paths = [path.resolve() for path in args.ratings]
        if len(set(paths)) != len(paths):
            raise EvalError("같은 평가표 파일을 두 번 넣었어요")
        ratings = [read_ratings(path, labels) for path in args.ratings]
        contents = [digest(r) for r in ratings]
        if len(set(contents)) != len(contents):
            raise EvalError("내용이 똑같은 평가표가 있어요(복사·중복 제출)")
        rater_ids = [read_rater_id(path) for path in args.ratings]
        named = [rid for rid in rater_ids if rid]
        if len(set(named)) != len(named):
            raise EvalError("같은 평가자 ID의 평가표가 두 개 이상이에요")
        result = score(answer, metrics, ratings, read_adjudication(args.adjudication), rater_ids)
    except EvalError as exc:
        print(f"평가표 오류: {exc}", file=sys.stderr)
        return 2
    write_private(args.out, json.dumps(result, ensure_ascii=False, indent=1))
    head = f"판정 {result['status']}" if result["evaluation"] == "formal" else f"정식 판정 아님(개발용 참고 {result['reference_status']})"
    print(f"{head}: " + ", ".join(f"{k}={'O' if v else 'X'}" for k, v in result["checks"].items()), file=sys.stderr)
    if result["formal_problems"]:
        print("정식 평가가 아닌 이유: " + "; ".join(result["formal_problems"]), file=sys.stderr)
    return 0


# ---------------------------------------------------------------- budget

def cmd_budget(args: argparse.Namespace) -> int:
    """여러 실행(<결과>.run.json: analyze·run·replay_heldout)의 상한과 실제 사용량을 더해 승인한 전체 호출 수와 견준다. 호출 없음."""
    total_cap = total_used = total_http = 0
    lines = []
    for out in args.runs:
        info_path = out.with_name(out.name + ".run.json")
        if not info_path.exists():
            sys.exit(f"실행 기록이 없어요: {info_path.name}")
        info = json.loads(info_path.read_text(encoding="utf-8"))
        state = run_log.RunLog(out, info, 0).state() if out.with_name(out.name + ".partial.jsonl").exists() else None
        used = state["used"] if state else int(info.get("calls_used") or 0)
        http = state["http"] if state else int(info.get("http_requests") or 0)
        cap = int(info.get("max_calls") or 0)
        total_cap, total_used, total_http = total_cap + cap, total_used + used, total_http + http
        cond = info.get("conditions") or {}
        lines.append(f"{out.name}: {cond.get('command')} {cond.get('label') or ''} {cond.get('mode')} 상한 {cap} · 사용 {used} · HTTP {http} · "
                     f"{info.get('status')} · 상한 변경 {len(info.get('max_calls_history') or [])}회")
    print("\n".join(lines), file=sys.stderr)
    print(f"합계: 상한 {total_cap} · 사용 {total_used} · HTTP {total_http} / 승인 {args.total_cap}", file=sys.stderr)
    if total_cap > args.total_cap or total_used > args.total_cap:
        print("승인한 전체 호출 수를 넘어요. 더 돌리지 말고 추가 승인을 받으세요.", file=sys.stderr)
        return 4
    return 0


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="새 미사용 장면 평가(Phase 3.2)")
    sub = parser.add_subparsers(dest="command", required=True)

    def server_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--server", type=Path, required=True)
        p.add_argument("--verify-manifest", type=Path)

    def paid_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--mode", choices=["dry-run", "mock", "live"] if p.prog.endswith("run") else ["mock", "live"], default="dry-run" if p.prog.endswith("run") else "mock")
        p.add_argument("--confirm-paid-gemini", action="store_true")
        p.add_argument("--max-calls", type=int)
        p.add_argument("--resume", action="store_true")
        p.add_argument("--approve-max-calls-change", action="store_true",
                       help="이어 할 때 처음과 다른 --max-calls를 쓴다(사람의 추가 승인을 받은 경우만)")

    p = sub.add_parser("analyze")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--images", type=Path, help="기록 id 이름의 사진 폴더(<id>_p0.jpg). 저장소 밖")
    p.add_argument("--fake-understand", type=Path, help="mock: 기록 id별 가짜 PhotoAnalysis JSON")
    p.add_argument("--out", type=Path, required=True)
    server_args(p)
    paid_args(p)
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("freeze")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--analyses", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--tone", choices=["parent", "child"], default="parent")
    server_args(p)
    p.set_defaults(func=cmd_freeze)

    p = sub.add_parser("run")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--mock-drafts", type=Path, help="mock: 기록 id별 모델 응답 줄(JSON)")
    p.add_argument("--only", help="쉼표로 나열한 장면 id만")
    server_args(p)
    paid_args(p)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("compare")
    p.add_argument("--scenario", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--baseline-name", default="baseline")
    p.add_argument("--candidate-name", default="candidate")
    p.add_argument("--out-dir", type=Path, required=True, help="평가자에게 줄 폴더(블라인드 표만)")
    p.add_argument("--key-dir", type=Path, required=True, help="정답표·버전 공개 비교·자동 지표(평가자에게 주지 않음)")
    p.add_argument("--seed", type=int, default=20261218)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("score")
    p.add_argument("--key-dir", type=Path, required=True)
    p.add_argument("--ratings", type=Path, nargs="+", required=True)
    p.add_argument("--adjudication", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("budget")
    p.add_argument("--total-cap", type=int, required=True, help="승인한 전체 Gemini 호출 수(분석 + 일기 + 개발 회귀)")
    p.add_argument("--runs", type=Path, nargs="+", required=True, help="결과 파일 경로(<결과>.run.json을 읽는다)")
    p.set_defaults(func=cmd_budget)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except EvalError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
