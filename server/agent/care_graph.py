"""재배 관리 그래프 (docs/05-agent.md "재배 관리 그래프").

판단은 규칙 + LG 공식 사실 표(config/care_facts.json)로만 한다. Gemini를 부르지 않는다.
노드는 순수 함수이고, Firestore 읽기·쓰기는 invoke 때 config["configurable"]의 load·save로 주입한다
(테스트는 시나리오 입력을 그대로 넘긴다). 날짜는 모두 KST 문자열(YYYY-MM-DD)이다.
"""
import hashlib
import json
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, StateGraph

from app.services.growth_situation import display_step, growth_situation, situation_copy
from app.services.kits import get_kit, get_roadmap_templates

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
WEEKLY_DAYS = 7
THINNING_AFTER_SPROUT_DAYS = 3        # 새싹 기록 뒤 3일은 just_sprouted, 4일째부터 솎아주기
RECENT_DAYS = 3                       # 확인 질문·점검의 "최근 3일 안 기록"
EXTENSION_ASK_AFTER_DAYS = 5          # 잎 단계 5일째부터 높이 질문
EXTENSION_REASK_DAYS = 3
STALL_GAP_DAYS = 5
GERMINATION_LIMIT_DAYS = 28
DEFAULT_SOURCE = "https://www.lge.co.kr/support/solutions-20152666777834"
SAFE_FALLBACK_CODES = {"waiting_early", "waiting", "just_sprouted", "waiting_long", "harvest_check"}
OBSERVE_COPY_CODES = {"waiting_early", "waiting", "just_sprouted", "leaf_growing"}
OBSERVE_FACTS = {"waiting_early": ["germination_days"], "waiting": ["germination_days"], "leaf_growing": ["extension_pole"]}
# ponytail: 단순 문자열 목록. 문구가 늘면 draft_banned_phrases.json처럼 설정 파일로
BANNED = ("영양제를 더", "{", "}", "진단", "처방", "물을 부어", "물을 붓고")
COPY_VERSION = "2026-12-15c"  # 문구·판단 규칙을 바꾸면 올린다(input_hash에 들어가 같은 날 저장 계획도 다시 계산)


@lru_cache(maxsize=1)
def care_tasks() -> dict[str, Any]:
    return json.loads((CONFIG_DIR / "care_tasks.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def care_facts() -> dict[str, dict[str, Any]]:
    data = json.loads((CONFIG_DIR / "care_facts.json").read_text(encoding="utf-8"))
    return {fact["fact_id"]: fact for fact in data["facts"]}


def _d(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _plus(value: str, days: int) -> str:
    return (_d(value) + timedelta(days=days)).isoformat()


def _md(value: str) -> str:
    day = _d(value)
    return f"{day.month}월 {day.day}일"


def _gap(start: str, end: str) -> int:
    return (_d(end) - _d(start)).days


class CareState(TypedDict, total=False):
    uid: str
    cultivation_id: str
    trigger: str
    today: str
    inputs_ok: bool
    ended: bool
    cultivation: dict[str, Any]
    logs: dict[str, dict[str, Any]]      # entry_key → care_logs 문서
    records: list[dict[str, Any]]        # 최근 저장 roadmap 기록 최대 2개, record_date 오름차순
    input_hash: str
    derived: dict[str, Any]
    signals: dict[str, Any]
    check: dict[str, Any]
    question: dict[str, Any]
    candidates: list[dict[str, Any]]
    snoozed: list[dict[str, Any]]
    plan: dict[str, Any]
    valid: bool
    path: list[str]
    saved: dict[str, Any]


def _visit(state: CareState, name: str) -> list[str]:
    return [*state.get("path", []), name]


# ---------- 순수 규칙 ----------

def _task_log(logs: dict[str, Any], key: str) -> dict[str, Any] | None:
    log = logs.get(key)
    return log if log and log.get("entry_type", "task") == "task" else None


def _is_done(log: dict[str, Any] | None) -> bool:
    return bool(log) and log.get("state") == "done"


def _snoozed_until(log: dict[str, Any] | None, today: str) -> str | None:
    if log and log.get("state") == "snoozed" and str(log.get("snooze_until", "")) > today:
        return str(log["snooze_until"])
    return None


def weekly_cycle(planted_at: str, logs: dict[str, Any], today: str) -> dict[str, Any]:
    """주간 관리 회차. 다음 예정일 = 가장 최근 실제 완료일 + 7 (기록이 없으면 심은 날 + 7).
    완료 없이 다음 예정일(지난 예정일 + 7)이 되면 지난 회차는 missed로 보고 넘어간다."""
    done = [(str(log["performed_date"]), key) for key, log in logs.items()
            if key.startswith("weekly_care-") and _is_done(_task_log(logs, key)) and log.get("performed_date")]
    last = max(done, default=None)
    due = _plus(last[0] if last else planted_at, WEEKLY_DAYS)
    while today >= _plus(due, WEEKLY_DAYS):
        due = _plus(due, WEEKLY_DAYS)
    key = f"weekly_care-{due}"
    log = _task_log(logs, key)
    state = "due" if today == due else "overdue" if today > due else "upcoming"
    return {"key": key, "due": due, "state": state, "log": log,
            "last_done": {"entry_key": last[1], "date": last[0], "log": logs[last[1]]} if last else None,
            "snooze_until": _snoozed_until(log, today)}


def _latest_answer(logs: dict[str, Any], question_type: str) -> dict[str, Any] | None:
    answers = [log for log in logs.values()
               if log.get("entry_type") == "answer" and log.get("question_type") == question_type]
    return max(answers, key=lambda log: (str(log.get("answered_date")), str(log.get("entry_key"))), default=None)


def _recent(records: list[dict[str, Any]], today: str) -> list[dict[str, Any]]:
    """최근 3일 안 기록, 최신 먼저."""
    return [r for r in reversed(records) if 0 <= _gap(str(r["record_date"]), today) <= RECENT_DAYS]


def _stage_guide(cultivation: dict[str, Any], step: str) -> dict[str, str]:
    items = [i for i in cultivation.get("schedule", []) if i.get("kind") == "growth" and i.get("step") == step]
    item = items[0] if items else dict(get_roadmap_templates()["common_template"]["growth_steps"][step])
    index = int(cultivation.get("guide_index") or 0) if step == "leaf" else 0
    guides, questions = item.get("guides") or [""], item.get("questions") or [""]
    name = str(cultivation.get("plant_name") or "식물")
    return {
        "headline": item["title"].replace("{plant_name}", name),
        "guide": guides[min(index, len(guides) - 1)].replace("{plant_name}", name),
        "child_question": questions[min(index, len(questions) - 1)].replace("{plant_name}", name),
    }


def _thinning_method(cultivation: dict[str, Any]) -> dict[str, Any] | None:
    for item in cultivation.get("schedule", []):
        if item.get("kind") == "management" and item.get("management_type") == "thinning" and item.get("method"):
            return item["method"]
    return get_roadmap_templates()["common_template"]["management_schedules"]["thinning"].get("method")


def observe_task(cultivation: dict[str, Any], step: str, today: str, code: str | None,
                 copy: dict[str, Any] | None, extension_done: bool) -> dict[str, Any]:
    use_copy = copy and code in OBSERVE_COPY_CODES and not (code == "leaf_growing" and extension_done)
    task = {"task_key": f"observe-{today}", "task_type": "observe", "state": "observe", "can_complete": False}
    if use_copy:
        task.update(headline=copy["headline"], guide=copy["guide"], child_question=copy["question"],
                    fact_ids=list(OBSERVE_FACTS.get(code, [])), source_url=copy.get("source_url") or DEFAULT_SOURCE)
        if copy.get("method") and copy.get("method_title"):
            task.update(method_title=copy["method_title"], method=copy["method"])
    else:
        task.update(**_stage_guide(cultivation, step), fact_ids=[], source_url=DEFAULT_SOURCE)
    return task


def _situation_task(task_type: str, copy: dict[str, Any], reason: str | None) -> dict[str, Any]:
    spec = care_tasks()["tasks"][task_type]
    task = {"task_key": task_type, "task_type": task_type, "state": "due", "headline": copy["headline"],
            "guide": copy["guide"], "child_question": copy["question"], "can_complete": False,
            "fact_ids": list(spec["fact_ids"]), "source_url": copy.get("source_url") or DEFAULT_SOURCE}
    if reason:
        task["reason"] = reason
    if copy.get("push"):
        task["push"] = copy["push"]
    return task


def _growth(cultivation: dict[str, Any], today: str, code: str | None = None) -> dict[str, Any]:
    situation = growth_situation(cultivation, _d(today), None)
    if code is not None:
        situation = {**situation, "code": code}
    return situation


# ---------- 노드 ----------

def load_context(state: CareState, config: RunnableConfig) -> dict:
    loaded = config["configurable"]["load"]()
    return {**loaded, "path": _visit(state, "load_context")}


def check_inputs(state: CareState) -> dict:
    ok = bool(state.get("inputs_ok", True)) and bool(state.get("cultivation"))
    return {"inputs_ok": ok, "path": _visit(state, "check_inputs")}


def derive_state(state: CareState) -> dict:
    cultivation, logs, today = state["cultivation"], state.get("logs", {}), state["today"]
    step = display_step(cultivation, _d(today))
    planted = str(cultivation["planted_at"])[:10]
    kit = get_kit(str(cultivation.get("kit_id", ""))) or {}
    situation = _growth(cultivation, today)
    sprout_at = (cultivation.get("step_done_at") or {}).get("sprout")
    thinning_log = _task_log(logs, "thinning")
    pole_log = _task_log(logs, "extension_pole")
    height = _latest_answer(logs, "extension_height")
    derived = {
        "step": step, "d": _gap(planted, today), "planted_at": planted,
        "days_in_step": situation["days_in_step"], "situation": situation,
        "thinning_required": kit.get("thinning_required") is True,
        "harvest_from": situation["harvest_from_days"],
        "weekly": weekly_cycle(planted, logs, today),
        "sprout_at": str(sprout_at)[:10] if sprout_at else None,
        "thinning_log": thinning_log, "thinning_done": _is_done(thinning_log),
        "pole_log": pole_log, "pole_done": _is_done(pole_log),
        "height_answer": height,
        "height_yes": height if height and height.get("answer") == "yes" else None,
    }
    return {"derived": derived, "path": _visit(state, "derive_state")}


def detect_signals(state: CareState) -> dict:
    dv, today, records, logs = state["derived"], state["today"], state.get("records", []), state.get("logs", {})
    step, recent = dv["step"], _recent(state.get("records", []), today)
    check: dict[str, Any] | None = None
    if step == "wait" and dv["d"] > GERMINATION_LIMIT_DAYS:
        check = {"check_type": "germination_delay"}
    elif (step in ("sprout", "leaf") and len(records) >= 2
          and all(r.get("change_kind") == "similar" for r in records[-2:])
          and _gap(records[-2]["record_date"], records[-1]["record_date"]) >= STALL_GAP_DAYS
          and not (step == "leaf" and dv["harvest_from"] and dv["d"] >= dv["harvest_from"])):
        check = {"check_type": "growth_stall", "records": records[-2:]}
    else:
        noted = next((r for r in recent if r.get("care_note_sign")), None)
        if noted:
            check = {"check_type": "care_sign", "record": noted}

    question: dict[str, Any] | None = None
    weekly = dv["weekly"]
    for record in recent:
        rid = record["record_id"]
        activities = record.get("activities") or []
        if ("thinning" in activities and dv["thinning_required"] and not dv["thinning_done"]
                and f"confirm_thinning-{rid}" not in logs):
            question = {"question_type": "confirm_thinning", "record": record}
            break
        if ("water_nutrient" in activities and step != "plant" and f"confirm_weekly_care-{rid}" not in logs
                and record["record_date"] >= _plus(weekly["due"], -2)):
            question = {"question_type": "confirm_weekly_care", "record": record}
            break
    if question is None and step == "leaf" and not dv["pole_done"] and not dv["height_yes"]:
        grew = bool(records) and records[-1].get("change_kind") in ("grew", "more_leaves")
        last = dv["height_answer"]
        rested = last is None or _gap(str(last["answered_date"]), today) >= EXTENSION_REASK_DAYS
        if ((dv["days_in_step"] or 0) >= EXTENSION_ASK_AFTER_DAYS or grew) and rested:
            question = {"question_type": "extension_height"}
    return {"signals": {"check": check, "question": question}, "path": _visit(state, "detect_signals")}


def build_check(state: CareState) -> dict:
    dv, signal = state["derived"], state["signals"]["check"]
    kind = signal["check_type"]
    spec = care_tasks()["checks"][kind]
    done_dates = {
        "thinning": dv["thinning_log"].get("performed_date") if dv["thinning_done"] else None,
        "weekly_care": (dv["weekly"]["last_done"]["date"]
                        if dv["weekly"]["last_done"] and dv["weekly"]["state"] == "upcoming" else None),
        "extension_pole": dv["pole_log"].get("performed_date") if dv["pole_done"] else None,
    }
    todo, done = [], []
    for item in spec["items"]:
        if item.get("key") == "thinning" and not dv["thinning_required"]:
            continue
        done_date = done_dates.get(item.get("key", ""))
        entry = {"text": item["text"], "fact_id": item["fact_id"], "state": "done" if done_date else "check"}
        if done_date:
            entry["done_date"] = str(done_date)
        (done if done_date else todo).append(entry)
    if kind == "growth_stall":
        first, second = signal["records"]
        reason = spec["reason"].format(first=_md(first["record_date"]), second=_md(second["record_date"]))
    elif kind == "care_sign":
        reason = spec["reason"].format(date=_md(signal["record"]["record_date"]))
    else:
        reason = spec["reason"]
    check = {"check_type": kind, "title": spec["title"], "reason": reason,
             "items": todo + done, "source_url": spec["source_url"]}
    return {"check": check, "path": _visit(state, "build_check")}


def build_question(state: CareState) -> dict:
    signal = state["signals"]["question"]
    kind = signal["question_type"]
    spec = care_tasks()["questions"][kind]
    record = signal.get("record")
    key = f"{kind}-{record['record_id']}" if record else f"{kind}-{state['today']}"
    question = {"question_key": key, "question_type": kind, "text": spec["text"],
                "options": [dict(option) for option in spec["options"]]}
    if record:
        question["record_id"] = record["record_id"]
    return {"question": question, "path": _visit(state, "build_question")}


def collect_tasks(state: CareState) -> dict:
    """규칙상 할 일이 될 수 있는 후보 전부 (완료·미룸은 apply_logs에서 뺀다)."""
    dv = state["derived"]
    step, weekly = dv["step"], dv["weekly"]
    candidates: list[dict[str, Any]] = []
    if step == "wait" and dv["d"] > GERMINATION_LIMIT_DAYS:
        candidates.append({"task_type": "germination_check", "task_key": "germination_check"})
    if step != "plant" and weekly["state"] in ("due", "overdue"):
        candidates.append({"task_type": "weekly_care", "task_key": weekly["key"], "due_date": weekly["due"],
                           "state": weekly["state"]})
    if (dv["thinning_required"] and step == "sprout"
            and (dv["days_in_step"] is None or dv["days_in_step"] > THINNING_AFTER_SPROUT_DAYS)):
        item = {"task_type": "thinning", "task_key": "thinning"}
        if dv["sprout_at"]:
            item["due_date"] = _plus(dv["sprout_at"], THINNING_AFTER_SPROUT_DAYS + 1)
        candidates.append(item)
    if step == "leaf" and dv["height_yes"]:
        candidates.append({"task_type": "extension_pole", "task_key": "extension_pole",
                           "due_date": str(dv["height_yes"]["answered_date"])})
    if step == "leaf" and dv["harvest_from"] and dv["d"] >= dv["harvest_from"]:
        candidates.append({"task_type": "harvest_check", "task_key": "harvest_check"})
    return {"candidates": candidates, "path": _visit(state, "collect_tasks")}


def apply_logs(state: CareState) -> dict:
    logs, today = state.get("logs", {}), state["today"]
    remaining, snoozed = [], []
    for item in state["candidates"]:
        log = _task_log(logs, item["task_key"])
        if _is_done(log):
            continue
        until = _snoozed_until(log, today)
        if until:
            snoozed.append({**item, "snooze_until": until})
            continue
        remaining.append(item)
    return {"candidates": remaining, "snoozed": snoozed, "path": _visit(state, "apply_logs")}


def _upcoming(state: CareState, today_key: str) -> list[dict[str, Any]]:
    dv, logs, today = state["derived"], state.get("logs", {}), state["today"]
    titles = {k: v["title"] for k, v in care_tasks()["tasks"].items()}
    items: list[dict[str, Any]] = []
    weekly = dv["weekly"]
    if weekly["snooze_until"]:
        items.append({"task_key": weekly["key"], "task_type": "weekly_care", "due_date": weekly["snooze_until"],
                      "snoozed": True})
    elif weekly["state"] == "upcoming" or today_key != weekly["key"]:
        items.append({"task_key": weekly["key"], "task_type": "weekly_care", "due_date": weekly["due"]})
    for item in state.get("snoozed", []):
        if item["task_type"] != "weekly_care":
            items.append({"task_key": item["task_key"], "task_type": item["task_type"],
                          "due_date": item["snooze_until"], "snoozed": True})
    snoozed_keys = {i["task_key"] for i in items}
    if dv["thinning_required"] and not dv["thinning_done"] and "thinning" not in snoozed_keys:
        if dv["step"] in ("plant", "wait"):
            items.append({"task_key": "thinning", "task_type": "thinning",
                          "when_text": care_tasks()["tasks"]["thinning"]["when_text"]})
        elif dv["step"] == "sprout" and dv["sprout_at"]:
            items.append({"task_key": "thinning", "task_type": "thinning",
                          "due_date": _plus(dv["sprout_at"], THINNING_AFTER_SPROUT_DAYS + 1)})
    if dv["step"] == "leaf" and dv["harvest_from"] and dv["d"] < dv["harvest_from"]:
        items.append({"task_key": "harvest_check", "task_type": "harvest_check",
                      "due_date": _plus(dv["planted_at"], dv["harvest_from"])})
    # 지난 날짜는 다음 일정이 아니다(밀린 회차는 후보·상태 줄에 그대로). when_text 일정은 날짜가 없어 남는다
    items = [i for i in items if i["task_key"] != today_key and (i.get("due_date") or today) >= today]
    items.sort(key=lambda i: (i.get("due_date") is None, i.get("due_date") or ""))
    # 미룬 일이 2개 제한에 잘리면 되돌릴 수 없다. 가장 가까운 일정은 첫째로 두고 둘째 자리에 남긴다
    if len(items) > 2 and not any(i.get("snoozed") for i in items[:2]):
        items[1] = next((i for i in items[2:] if i.get("snoozed")), items[1])
    return [{**i, "title": titles[i["task_type"]]} for i in items[:2]]


def _can_undo(log: dict[str, Any], today: str) -> bool:
    updated = log.get("updated_date")  # load가 updated_at을 KST 날짜로 바꿔 넣는다
    return (updated or str(log.get("performed_date"))) == today


def _status_lines(state: CareState) -> list[dict[str, Any]]:
    dv, logs, today = state["derived"], state.get("logs", {}), state["today"]
    names = care_tasks()["status_lines"]

    def line(log_type: str, key: str | None, log: dict[str, Any] | None) -> dict[str, Any]:
        if key and _is_done(log):
            done_date = str(log["performed_date"])
            done = "" if log_type == "water_refill" else " 완료"  # 물 보충은 정기 관리가 아니라 선택 기록
            return {"log_type": log_type, "text": f"{names[log_type]} · {_md(done_date)}{done}",
                    "done_date": done_date, "entry_key": key, "can_undo": _can_undo(log, today)}
        return {"log_type": log_type, "text": f"{names[log_type]} · 아직 기록 없음", "can_undo": False}

    lines = []
    if dv["d"] >= WEEKLY_DAYS:
        last = dv["weekly"]["last_done"]
        lines.append(line("weekly_care", last and last["entry_key"], last and last["log"]))
    if dv["thinning_required"] and dv["step"] in ("sprout", "leaf", "harvest"):
        lines.append(line("thinning", "thinning", dv["thinning_log"]))
    if dv["step"] in ("leaf", "harvest"):
        lines.append(line("extension_pole", "extension_pole", dv["pole_log"]))
    refills = sorted((k for k, v in logs.items() if k.startswith("water_refill-") and _is_done(v)), reverse=True)
    if refills:
        lines.append(line("water_refill", refills[0], logs[refills[0]]))
    return lines[:3]


PRIORITY = ("germination_check", "weekly_care", "thinning", "extension_pole", "harvest_check")


def prioritize(state: CareState) -> dict:
    by_type = {c["task_type"]: c for c in state["candidates"]}
    chosen = next((by_type[t] for t in PRIORITY if t in by_type), None)
    today_key = chosen["task_key"] if chosen else f"observe-{state['today']}"
    plan = {"today": chosen or {"task_type": "observe", "task_key": today_key},
            "upcoming": _upcoming(state, today_key), "status_lines": _status_lines(state)}
    return {"plan": plan, "path": _visit(state, "prioritize")}


def compose(state: CareState) -> dict:
    dv, today, cultivation = state["derived"], state["today"], state["cultivation"]
    situation = dv["situation"]
    chosen = state["plan"]["today"]
    kind = chosen["task_type"]
    specs = care_tasks()["tasks"]
    if kind == "observe":
        task = observe_task(cultivation, dv["step"], today, situation["code"],
                            situation_copy(situation), dv["pole_done"])
    elif kind == "germination_check":
        recent = next((r for r in _recent(state.get("records", []), today) if r.get("stage") == "no_sprout"), None)
        reasons = specs[kind]["reason"]
        reason = (reasons["with_photo"].format(d=dv["d"], record_date=_md(recent["record_date"])) if recent
                  else reasons["default"].format(d=dv["d"]))
        task = _situation_task(kind, situation_copy(_growth(cultivation, today, "waiting_long")), reason)
    elif kind == "harvest_check":
        reason = specs[kind]["reason"]["default"].format(harvest_weeks=dv["harvest_from"] // 7)
        task = _situation_task(kind, situation_copy(_growth(cultivation, today, "harvest_check")), reason)
    else:
        spec = specs[kind]
        state_name = chosen.get("state", "due")
        if kind == "weekly_care" and state_name == "overdue":
            reason = spec["reason"]["overdue"].format(due_date=_md(chosen["due_date"]))
        elif kind == "weekly_care":
            last = dv["weekly"]["last_done"]
            reason = spec["reason"]["after"].format(last_date=_md(last["date"])) if last else spec["reason"]["first"]
        elif kind == "thinning":
            reason = spec["reason"]["default"].format(days=dv["days_in_step"] or 0)
        else:
            reason = spec["reason"]["default"].format(answered_date=_md(chosen["due_date"]))
        method = _thinning_method(cultivation) if spec.get("method_from") else spec.get("method")
        task = {"task_key": chosen["task_key"], "task_type": kind, "state": state_name,
                "headline": spec["headline"][state_name], "guide": spec["guide"], "reason": reason,
                "child_question": spec["child_question"], "can_complete": True,
                "fact_ids": list(spec["fact_ids"]), "source_url": spec["source_url"]}
        if chosen.get("due_date"):
            task["due_date"] = chosen["due_date"]
        if method:
            task.update(method_title=spec["method_title"], method=method)
        if spec.get("push") and state_name == "due" and (kind != "weekly_care" or chosen["due_date"] == today):
            task["push"] = spec["push"]
    plan = {**state["plan"], "today": task}
    question = state.get("question")
    # 수확 확인이 오늘 할 일인 날만 높이 질문을 뺀다. confirm_*·[네] 뒤 연장 막대는 그대로 (05-agent.md "확인 질문")
    if question and not (kind == "harvest_check" and question["question_type"] == "extension_height"):
        plan["question"] = question
    if state.get("check"):
        plan["check"] = state["check"]
    return {"plan": plan, "path": _visit(state, "compose")}


def _texts(plan: dict[str, Any]) -> list[str]:
    task = plan["today"]
    texts = [task.get(k, "") for k in ("headline", "guide", "reason", "push", "child_question")]
    if plan.get("check"):
        texts += [plan["check"]["reason"], *(i["text"] for i in plan["check"]["items"])]
    if plan.get("question"):
        texts.append(plan["question"]["text"])
    return [t for t in texts if t]


def validation_errors(plan: dict[str, Any], state: CareState) -> list[str]:
    """05-agent.md "검사" 1~6. 비어 있으면 통과."""
    facts, task, errors = care_facts(), plan["today"], []
    fact_ids = list(task["fact_ids"]) + [i["fact_id"] for i in (plan.get("check") or {}).get("items", [])]
    if any(f not in facts or facts[f].get("use") is not True for f in fact_ids):
        errors.append("fact")
    dv, today = state["derived"], state["today"]
    allowed = set()
    for f in fact_ids:
        allowed |= set(re.findall(r"\d+", f"{facts[f]['fact']} {facts[f].get('applies_when', '')}"))
    values = [today, *(i.get("due_date", "") for i in plan["upcoming"]), task.get("due_date", ""),
              str(dv["d"]), str(dv["days_in_step"] or 0), str((dv["harvest_from"] or 0) // 7),
              str((dv["situation"] or {}).get("germination_rate") or ""),
              str((dv["situation"] or {}).get("expected_harvest_date") or "")]
    values += [r["record_date"] for r in state.get("records", [])]
    values += [str(v.get("performed_date") or v.get("answered_date") or "") for v in state.get("logs", {}).values()]
    for value in values:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or ""):
            day = _d(value)
            allowed |= {str(day.month), str(day.day)}
        allowed |= set(re.findall(r"\d+", value or ""))
    if task["task_type"] != "observe":  # 관찰 문구는 기존 템플릿 그대로라 숫자 검사를 하지 않는다
        if any(n not in allowed for text in _texts(plan) for n in re.findall(r"\d+", text)):
            errors.append("number")
    if task["task_type"] in ("weekly_care", "thinning", "extension_pole") and "보호자" not in task["guide"]:
        errors.append("guardian")
    if any(b in text for text in _texts(plan) for b in BANNED):
        errors.append("banned")
    log = _task_log(state.get("logs", {}), task["task_key"])
    if _is_done(log) or _snoozed_until(log, today):
        errors.append("resolved")
    if len(task.get("push", "")) > 60:
        errors.append("push")
    return errors


def validate(state: CareState) -> dict:
    return {"valid": not validation_errors(state["plan"], state), "path": _visit(state, "validate")}


def safe_fallback(state: CareState) -> dict:
    """관리 기록을 모를 때: 관리 행동 없이 관찰만 (05-agent.md "안전한 대체 계획")."""
    cultivation, today = state["cultivation"], state["today"]
    situation = _growth(cultivation, today)
    code = situation["code"]
    step = situation["step"]
    if code in SAFE_FALLBACK_CODES and (copy := situation_copy(situation)):
        if code in ("waiting_long", "harvest_check"):
            task_type = "germination_check" if code == "waiting_long" else "harvest_check"
            task = _situation_task(task_type, copy, None)
            task.pop("push", None)
        else:
            task = observe_task(cultivation, step, today, code, copy, False)
    else:
        task = observe_task(cultivation, step, today, None, None, False)
    plan = {"today": task, "upcoming": [], "status_lines": []}
    return {"plan": plan, "valid": False, "path": _visit(state, "safe_fallback")}


def save_plan(state: CareState, config: RunnableConfig) -> dict:
    cultivation, today = state["cultivation"], state["today"]
    fallback = "safe_fallback" in state.get("path", [])
    situation = growth_situation(cultivation, _d(today), None)
    path = _visit(state, "save_plan")
    plan = {
        "schema_version": 1, "plan_date": today,
        "source": "rules_fallback" if fallback else "care_graph",
        "trigger": state.get("trigger", "home"), "input_hash": state.get("input_hash", ""),
        "step": situation["step"], "days_grown": situation["days_grown"],
        **({"situation": situation["code"]} if situation["code"] else {}),
        **state["plan"], "path": path,
    }
    save = config["configurable"].get("save")
    # 입력을 읽지 못한 대체 계획은 저장하지 않는다(API는 503, 04-api.md)
    saved = save(plan) if save and state.get("inputs_ok", True) else plan
    return {"saved": saved, "path": path}


# ---------- 그래프 ----------

def _after_inputs(state: CareState) -> str:
    return "derive_state" if state["inputs_ok"] else "safe_fallback"


def _after_signals(state: CareState) -> str:
    signals = state["signals"]
    return "build_check" if signals["check"] else "build_question" if signals["question"] else "collect_tasks"


def _after_check(state: CareState) -> str:
    return "build_question" if state["signals"]["question"] else "collect_tasks"


def _after_validate(state: CareState) -> str:
    return "save_plan" if state["valid"] else "safe_fallback"


_builder = StateGraph(CareState)
for _name, _node in [
    ("load_context", load_context), ("check_inputs", check_inputs), ("derive_state", derive_state),
    ("detect_signals", detect_signals), ("build_check", build_check), ("build_question", build_question),
    ("collect_tasks", collect_tasks), ("apply_logs", apply_logs), ("prioritize", prioritize),
    ("compose", compose), ("validate", validate), ("safe_fallback", safe_fallback), ("save_plan", save_plan),
]:
    _builder.add_node(_name, _node)
_builder.set_entry_point("load_context")
_builder.add_edge("load_context", "check_inputs")
_builder.add_conditional_edges("check_inputs", _after_inputs, ["derive_state", "safe_fallback"])
_builder.add_edge("derive_state", "detect_signals")
_builder.add_conditional_edges("detect_signals", _after_signals, ["build_check", "build_question", "collect_tasks"])
_builder.add_conditional_edges("build_check", _after_check, ["build_question", "collect_tasks"])
_builder.add_edge("build_question", "collect_tasks")
_builder.add_edge("collect_tasks", "apply_logs")
_builder.add_edge("apply_logs", "prioritize")
_builder.add_edge("prioritize", "compose")
_builder.add_edge("compose", "validate")
_builder.add_conditional_edges("validate", _after_validate, ["save_plan", "safe_fallback"])
_builder.add_edge("safe_fallback", "save_plan")
_builder.add_edge("save_plan", END)
care_graph = _builder.compile()


def input_hash(today: str, cultivation: dict[str, Any], logs: dict[str, Any], records: list[dict[str, Any]]) -> str:
    """같은 입력이면 다시 쓰지 않기 위한 해시 (05-agent.md "다시 계산하는 때")."""
    keep = ("entry_key", "entry_type", "log_type", "state", "performed_date", "snooze_until", "question_type",
            "answer", "answered_date", "record_id", "updated_date")
    payload = {
        "v": COPY_VERSION, "today": today,
        "cultivation": {k: cultivation.get(k) for k in ("kit_id", "planted_at", "status", "current_step",
                                                        "step_done_at", "guide_index")},
        "logs": sorted(([k, {f: v.get(f) for f in keep}] for k, v in logs.items()), key=lambda x: x[0]),
        "records": records,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def run_care_graph(inputs: dict[str, Any], *, trigger: str = "home", save: Any = None) -> dict[str, Any]:
    """inputs = {today, cultivation, logs, records, inputs_ok?}. 계획 dict(computed_at 제외)를 돌려준다."""
    inputs = {**inputs}
    if inputs.get("inputs_ok", True) and inputs.get("cultivation"):
        inputs["input_hash"] = input_hash(inputs["today"], inputs["cultivation"], inputs.get("logs", {}),
                                          inputs.get("records", []))
    result = care_graph.invoke(
        {"trigger": trigger, "path": []},
        config={"configurable": {"load": lambda: inputs, "save": save}},
    )
    return result["saved"]


def activity_basis(plan: dict[str, Any] | None, cultivation: dict[str, Any], today: str) -> tuple[str, str]:
    """가족 활동 추천의 (activity_situation, care_basis). 05-agent.md "관리 계획 연동"."""
    if plan and plan.get("plan_date") == today and plan.get("source") == "care_graph":
        task = plan["today"]
        mapping = {"weekly_care": "nutrient_day", "thinning": "thinning_check", "extension_pole": "leaf_growing",
                   "germination_check": "waiting_long", "harvest_check": "harvest_check"}
        if task["task_type"] == "observe":
            code = plan.get("situation")
            return ("none" if code in (None, "nutrient_day", "thinning_check") else code), "observe"
        return mapping[task["task_type"]], task["task_key"]
    code = growth_situation(cultivation, _d(today), None)["code"]
    return ("none" if code in (None, "nutrient_day", "thinning_check") else code), "fallback"
