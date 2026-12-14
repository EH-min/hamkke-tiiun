"""관리 기록(care_logs)과 관리 계획(care_plans/current). docs/03 "관리 기록 상태 전이", docs/04 "관리 계획·관리 기록".

규칙 판단은 순수 함수(apply_action, agent.care_graph)이고, 이 파일은 Firestore 트랜잭션만 맡는다.
로그에는 오류 종류만 남긴다(사진 경로·일기·이름 없음).
"""
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from google.cloud import firestore

from agent.care_graph import run_care_graph, weekly_cycle
from app.firestore import get_firestore_client
from app.services.kits import get_kit

logger = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")
MAX_REQUEST_IDS = 20
TASK_KEY = re.compile(r"^(weekly_care|water_refill)-(\d{4}-\d{2}-\d{2})$|^(thinning|extension_pole)$")
ANSWER_KEY = re.compile(r"^(confirm_thinning|confirm_weekly_care)-([A-Za-z0-9_-]{1,128})$"
                        r"|^(extension_height)-(\d{4}-\d{2}-\d{2})$")
VIEW_FIELDS = ("entry_key", "entry_type", "log_type", "state", "performed_date", "snooze_until", "previous_state",
               "question_type", "answer", "answered_date", "source", "record_id")


class CareError(Exception):
    def __init__(self, code: str, status: int, message: str):
        super().__init__(code)
        self.code, self.status, self.message = code, status, message


NOT_FOUND = ("CULTIVATION_NOT_FOUND", 404, "재배 기록을 찾을 수 없어요")
ENDED = ("CULTIVATION_ENDED", 409, "끝난 재배예요")
BAD_KEY = ("INVALID_ENTRY_KEY", 422, "이 재배에 없는 할 일이에요")
TX_ATTEMPTS = 10
BAD_DATE = ("INVALID_CARE_DATE", 422, "날짜를 다시 골라 주세요")


def kst_today() -> str:
    return datetime.now(KST).date().isoformat()


def _plus(value: str, days: int) -> str:
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _transact(fn: Callable[[Any], Any]) -> Any:
    """테스트는 이 함수를 가짜 트랜잭션으로 바꾼다.
    재시도 10회: 에뮬레이터에서 같은 기록에 3개가 동시에 오면 기본 5회로는 1/9이 실패했다(10회는 0/9).
    ponytail: 한도를 넘으면 503이고, 앱이 같은 request_id로 다시 보내면 중복 없이 반영된다."""
    return firestore.transactional(fn)(get_firestore_client().transaction(max_attempts=TX_ATTEMPTS))


def _refs(uid: str, cid: str):
    user_ref = get_firestore_client().collection("users").document(uid)
    return user_ref, user_ref.collection("cultivations").document(cid)


def _require_active(snapshot: Any) -> dict[str, Any]:
    if not snapshot.exists:
        raise CareError(*NOT_FOUND)
    cultivation = snapshot.to_dict() or {}
    if cultivation.get("status") != "active":
        raise CareError(*ENDED)
    return cultivation


def _kst_date(value: Any) -> str | None:
    return value.astimezone(KST).date().isoformat() if isinstance(value, datetime) else None


def plan_view(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k != "computed_at"} | {"computed_at": doc["computed_at"]}


# ---------- 계획 ----------

def _read_inputs(tx: Any, user_ref: Any, cultivation_ref: Any, cid: str) -> dict[str, Any]:
    cultivation = _require_active(cultivation_ref.get(transaction=tx))
    logs = {}
    for snapshot in cultivation_ref.collection("care_logs").stream(transaction=tx):
        log = snapshot.to_dict() or {}
        log["updated_date"] = _kst_date(log.get("updated_at"))
        logs[snapshot.id] = log
    # ponytail: 재배의 저장 기록을 전부 읽고 코드에서 거른다. 재배당 수십 건 기준. 늘면 record_date DESC + limit 색인 쿼리
    saved = [{**(s.to_dict() or {}), "record_id": s.id} for s in user_ref.collection("records").where("cultivation_id", "==", cid)
             .where("status", "==", "saved").stream(transaction=tx)]
    roadmap = sorted(((r, s) for r, s in ((r, str(r.get("created_at"))) for r in saved)
                      if r.get("kind", "roadmap") == "roadmap" and not r.get("delete_pending")),
                     key=lambda pair: (str(pair[0].get("record_date")), pair[1]))
    records = []
    for record, _ in roadmap[-2:]:
        item = {"record_id": record["record_id"], "record_date": str(record.get("record_date"))[:10],
                "stage": record.get("stage"), "activities": list(record.get("activities") or []),
                "analysis_run": record.get("analysis_run")}
        if (record.get("change") or {}).get("kind"):
            item["change_kind"] = record["change"]["kind"]
        if (record.get("care_note") or {}).get("sign"):
            item["care_note_sign"] = record["care_note"]["sign"]
        records.append(item)
    return {"cultivation": cultivation, "logs": logs, "records": records}


def refresh_plan(uid: str, cid: str, trigger: str, today: str | None = None) -> dict[str, Any]:
    """오늘 계획을 계산해 저장하고 돌려준다. 입력이 같으면(또는 더 새 날짜 계획이 있으면) 쓰지 않는다."""
    user_ref, cultivation_ref = _refs(uid, cid)
    plan_ref = cultivation_ref.collection("care_plans").document("current")
    today = today or kst_today()

    def run(tx: Any) -> dict[str, Any]:
        inputs = _read_inputs(tx, user_ref, cultivation_ref, cid)
        stored_snapshot = plan_ref.get(transaction=tx)
        stored = stored_snapshot.to_dict() if stored_snapshot.exists else None

        def save(plan: dict[str, Any]) -> dict[str, Any]:
            if stored and (str(stored.get("plan_date")) > today
                           or (stored.get("plan_date") == today and stored.get("input_hash") == plan["input_hash"])):
                return stored  # 같은 입력이거나, 늦게 끝난 어제 요청이 오늘 계획을 덮지 않게
            doc = {**plan, "computed_at": datetime.now(timezone.utc)}
            tx.set(plan_ref, doc)
            return doc

        return run_care_graph({**inputs, "today": today}, trigger=trigger, save=save)

    try:
        return _transact(run)
    except CareError:
        raise
    except Exception as exc:
        logger.warning("Care plan unavailable (%s)", type(exc).__name__)
        raise CareError("CARE_PLAN_UNAVAILABLE", 503, "관리 계획을 불러오지 못했어요") from None


def refresh_plan_best_effort(uid: str, cid: str | None, trigger: str) -> None:
    """재배 생성·기록 저장/삭제 뒤. 실패해도 원래 요청은 성공으로 둔다."""
    if not cid:
        return
    try:
        refresh_plan(uid, cid, trigger)
    except CareError as exc:
        if exc.code != "CULTIVATION_ENDED":
            logger.warning("Care plan refresh skipped (%s)", exc.code)
    except Exception as exc:
        logger.warning("Care plan refresh skipped (%s)", type(exc).__name__)


# ---------- 관리 기록 ----------

def apply_action(existing: dict[str, Any] | None, request: dict[str, Any], today: str,
                 extra: dict[str, Any]) -> tuple[dict[str, Any] | None, bool, bool]:
    """(새 문서 또는 None(쓰지 않음), changed, replayed). 순수 함수."""
    request_id, action = request["request_id"], request["action"]
    if existing and request_id in existing.get("request_ids", []):
        return existing, False, True
    doc = dict(existing or {})
    if action == "answer":
        changed = doc.get("answer") != request["answer"]
        doc.update(entry_key=request["entry_key"], entry_type="answer", question_type=extra["question_type"],
                   answer=request["answer"], answered_date=today, source="user")
        if extra.get("record_id"):
            doc["record_id"] = extra["record_id"]
    else:
        state = doc.get("state")
        if action == "undo":
            if state not in ("done", "snoozed"):
                if not existing:
                    return None, False, False
                changed = False
            else:
                doc.update(state="canceled", previous_state=state)
                changed = True
        elif action == "done":
            changed = state != "done"
            if changed:
                doc.pop("snooze_until", None)
                doc.pop("previous_state", None)
                doc.update(state="done", performed_date=request.get("performed_date") or today,
                           source=extra.get("source", "user"))
                if extra.get("record_id"):
                    doc["record_id"] = extra["record_id"]
        else:  # snooze. 이미 완료한 일은 미루기로 되돌리지 않는다
            until = request.get("snooze_until") or _plus(today, 1)
            changed = state != "done" and not (state == "snoozed" and doc.get("snooze_until") == until)
            if changed:
                doc.pop("previous_state", None)
                doc.update(state="snoozed", snooze_until=until, source="user")
        doc.update(entry_key=request["entry_key"], entry_type="task", log_type=extra["log_type"])
        doc.setdefault("source", "user")
    doc["request_ids"] = [*doc.get("request_ids", []), request_id][-MAX_REQUEST_IDS:]
    return doc, changed, False


def _check_key(request: dict[str, Any], cultivation: dict[str, Any], today: str) -> dict[str, Any]:
    """entry_key·날짜 검증. 답이면 question_type, 할 일이면 log_type을 돌려준다."""
    key, action = request["entry_key"], request["action"]
    planted = str(cultivation["planted_at"])[:10]
    if action == "answer":
        match = ANSWER_KEY.match(key)
        if not match:
            raise CareError(*BAD_KEY)
        if match.group(3):
            if not _valid_date(match.group(4)) or not planted <= match.group(4) <= today:
                raise CareError(*BAD_KEY)
            return {"question_type": "extension_height"}
        return {"question_type": match.group(1), "record_id": match.group(2)}
    match = TASK_KEY.match(key)
    if not match:
        raise CareError(*BAD_KEY)
    log_type = match.group(1) or match.group(3)
    if log_type == "water_refill" and action == "snooze":
        raise CareError(*BAD_KEY)
    if log_type == "thinning" and (get_kit(str(cultivation.get("kit_id"))) or {}).get("thinning_required") is not True:
        raise CareError(*BAD_KEY)
    if match.group(2):
        day = match.group(2)
        latest = _plus(today, 7) if log_type == "weekly_care" else today  # 다음 회차 예정일까지
        if not _valid_date(day) or not planted <= day <= latest:
            raise CareError(*BAD_KEY)
    if request.get("performed_date") and not planted <= request["performed_date"] <= today:
        raise CareError(*BAD_DATE)
    if request.get("snooze_until") and not _plus(today, 1) <= request["snooze_until"] <= _plus(today, 3):
        raise CareError(*BAD_DATE)
    return {"log_type": log_type}


def _view(doc: dict[str, Any] | None, request: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    if doc is None:  # 기록이 없는데 되돌리기
        return {"entry_key": request["entry_key"], "entry_type": "task", "log_type": extra["log_type"],
                "source": "user"}
    return {k: doc[k] for k in VIEW_FIELDS if doc.get(k) is not None}


def record_action(uid: str, cid: str, request: dict[str, Any], today: str | None = None,
                  refresh: Callable[..., dict[str, Any]] = refresh_plan) -> dict[str, Any]:
    user_ref, cultivation_ref = _refs(uid, cid)
    logs_ref = cultivation_ref.collection("care_logs")
    today = today or kst_today()

    def run(tx: Any) -> tuple[dict[str, Any], bool, bool]:
        cultivation = _require_active(cultivation_ref.get(transaction=tx))
        extra = _check_key(request, cultivation, today)
        record = None
        if extra.get("record_id"):
            snapshot = user_ref.collection("records").document(extra["record_id"]).get(transaction=tx)
            record = snapshot.to_dict() if snapshot.exists else None
            if (not record or record.get("cultivation_id") != cid or record.get("status") != "saved"
                    or record.get("delete_pending")):
                raise CareError(*BAD_KEY)
        logs = {s.id: s.to_dict() or {} for s in logs_ref.stream(transaction=tx)}
        doc, changed, replayed = apply_action(logs.get(request["entry_key"]), request, today, extra)
        writes: list[tuple[str, dict[str, Any]]] = []
        if doc is not None and not replayed:
            writes.append((request["entry_key"], doc))
            if record and request.get("answer") == "yes":
                # [네] = 사진 기록 날짜로 완료 (같은 트랜잭션, source=photo_confirm). 답 기록의 request_ids가 재전송을 막는다
                record_date = str(record["record_date"])[:10]
                target = ("thinning" if extra["question_type"] == "confirm_thinning"
                          else weekly_cycle(str(cultivation["planted_at"])[:10], logs, record_date)["key"])
                task, _, _ = apply_action(
                    logs.get(target), {"request_id": request["request_id"], "action": "done", "entry_key": target,
                                       "performed_date": record_date}, today,
                    {"log_type": target.split("-")[0], "source": "photo_confirm", "record_id": extra["record_id"]})
                if task and task.get("source") == "photo_confirm":
                    writes.append((target, task))
        now = datetime.now(timezone.utc)
        for key, values in writes:
            tx.set(logs_ref.document(key), {**values, "created_at": values.get("created_at", now), "updated_at": now})
        return _view(doc, request, extra), changed, replayed

    try:
        entry, changed, replayed = _transact(run)
    except CareError:
        raise
    except Exception as exc:
        logger.warning("Care log unavailable (%s)", type(exc).__name__)
        raise CareError("CARE_LOG_UNAVAILABLE", 503, "저장하지 못했어요") from None

    response: dict[str, Any] = {"entry": entry, "changed": changed, "replayed": replayed}
    try:
        response["plan"] = plan_view(refresh(uid, cid, "care_action", today))
    except CareError as exc:
        if exc.code == "CULTIVATION_ENDED":
            raise
        response["plan_error"] = "CARE_PLAN_UNAVAILABLE"
    except Exception as exc:
        logger.warning("Care plan after action failed (%s)", type(exc).__name__)
        response["plan_error"] = "CARE_PLAN_UNAVAILABLE"
    return response
