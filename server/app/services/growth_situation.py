"""'지금 상태'(growth situation): 오늘 할 일과 다음에 올 일 (05-agent.md "지금 상태").

홈 가이드, 가족 활동 추천, 일기 초안의 '다음에 올 일', 할 일이 있는 날 푸시가 같은 규칙을 쓴다.
앱 `app/src/services/situation.ts`와 같은 규칙이다. 한쪽을 고치면 다른 쪽도 같은 커밋에서 고친다.
문구는 `config/roadmap_templates.json`의 `common_template.situations`에 있다.
"""
from datetime import date, timedelta
from typing import Any

from app.services.kits import get_kit, get_roadmap_templates

WAIT_NORMAL_FROM_DAYS = 10  # LG 공식 안내: 틔운 미니는 싹이 트는 데 10~28일
WAIT_NORMAL_UNTIL_DAYS = 28
JUST_SPROUTED_DAYS = 3
NUTRIENT_INTERVAL_DAYS = 7  # LG: 재배 2주 차부터 매주. 심은 날을 빼고 7일마다 (팀 해석, 2026-12-13)

# 푸시를 보낼 수 있는 상황 (템플릿에 push 문구가 있는 코드, 07-infra.md)
PUSH_SITUATIONS = ("nutrient_day", "thinning_check", "harvest_check", "waiting_long")


def _days(start: str | None, end: date) -> int | None:
    try:
        return (end - date.fromisoformat(str(start)[:10])).days
    except (TypeError, ValueError):
        return None


def _month_day(value: date) -> str:
    return f"{value.month}월 {value.day}일"


def display_step(cultivation: dict[str, Any], today: date) -> str:
    step = str(cultivation.get("current_step") or "plant")
    if step == "plant" and today.isoformat() > str(cultivation.get("planted_at", ""))[:10]:
        return "wait"
    return step


def _has_management(cultivation: dict[str, Any], management_type: str) -> bool:
    return any(
        isinstance(item, dict)
        and item.get("kind") == "management"
        and item.get("management_type") == management_type
        for item in cultivation.get("schedule", [])
    )


def _kit_values(cultivation: dict[str, Any]) -> dict[str, Any]:
    kit = get_kit(str(cultivation.get("kit_id", ""))) or {}
    plant_type = cultivation.get("plant_type") or kit.get("plant_type")
    harvest_from = get_roadmap_templates()["common_template"].get("harvest_from_days", {})
    return {
        "plant_type": plant_type,
        "expected_days": kit.get("expected_days"),
        "germination_rate": kit.get("germination_rate"),
        "harvest_from_days": harvest_from.get(plant_type) if plant_type else None,
    }


def expected_harvest_date(cultivation: dict[str, Any]) -> date | None:
    """심은 날 + 키트 평균 성장기간. 화면에는 항상 'M월 D일쯤'으로 쓴다."""
    expected_days = _kit_values(cultivation)["expected_days"]
    try:
        planted = date.fromisoformat(str(cultivation.get("planted_at", ""))[:10])
    except ValueError:
        return None
    return planted + timedelta(days=int(expected_days)) if expected_days else None


def growth_situation(
    cultivation: dict[str, Any], today: date, last_record_date: str | None
) -> dict[str, Any]:
    """상황 코드와 계산에 쓴 값. 해당하는 상황이 없으면 code는 None이고 단계 가이드를 그대로 쓴다.

    last_record_date는 상황을 정하는 데 쓰지 않는다. 가족 활동·일기에 '지난 기록 뒤 N일'로만 넘긴다.
    """
    step = display_step(cultivation, today)
    planted_at = str(cultivation.get("planted_at", ""))[:10]
    days_grown = max(0, _days(planted_at, today) or 0)
    step_done_at = cultivation.get("step_done_at") or {}
    days_in_step = _days(step_done_at.get(step), today)
    kit = _kit_values(cultivation)
    harvest_from = kit["harvest_from_days"]
    has_thinning = _has_management(cultivation, "thinning")

    code: str | None = None
    if step == "wait" and days_grown > WAIT_NORMAL_UNTIL_DAYS:
        code = "waiting_long"
    elif step != "plant" and days_grown >= NUTRIENT_INTERVAL_DAYS and days_grown % NUTRIENT_INTERVAL_DAYS == 0:
        code = "nutrient_day"
    elif step == "leaf" and harvest_from and days_grown >= harvest_from:
        code = "harvest_check"
    elif step == "wait":
        code = "waiting_early" if days_grown < WAIT_NORMAL_FROM_DAYS else "waiting"
    elif step == "sprout" and days_in_step is not None and days_in_step <= JUST_SPROUTED_DAYS:
        code = "just_sprouted"
    elif step == "sprout" and has_thinning:
        code = "thinning_check"
    elif step == "leaf":
        code = "leaf_growing"
    harvest_date = expected_harvest_date(cultivation)
    return {
        "code": code,
        "step": step,
        "today": today.isoformat(),
        "days_grown": days_grown,
        "days_in_step": days_in_step,
        "days_since_record": _days(last_record_date or planted_at, today),
        "has_thinning": has_thinning,
        "plant_name": str(cultivation.get("plant_name") or "식물"),
        "plant_type": kit["plant_type"],
        "germination_rate": kit["germination_rate"],
        "harvest_from_days": harvest_from,
        "expected_harvest_date": harvest_date.isoformat() if harvest_date else None,
    }


def _use_next_alt(situation: dict[str, Any]) -> bool:
    code = situation.get("code")
    if code in {"waiting_early", "waiting", "just_sprouted"}:
        return not situation.get("has_thinning")
    if code == "leaf_growing":
        return situation.get("plant_type") == "fruiting" or not situation.get("expected_harvest_date")
    return False


def situation_copy(situation: dict[str, Any]) -> dict[str, Any] | None:
    """상황 문구를 값으로 채운다. next는 조건에 따라 next_alt로 바뀐다 (05-agent.md 문구 표)."""
    code = situation.get("code")
    if not code:
        return None
    entry = get_roadmap_templates()["common_template"].get("situations", {}).get(code)
    if not entry:
        return None
    today = date.fromisoformat(situation["today"])
    harvest = situation.get("expected_harvest_date")
    harvest_from = situation.get("harvest_from_days")
    values = {
        "{plant_name}": situation.get("plant_name") or "식물",
        "{rate}": str(situation.get("germination_rate") or ""),
        "{harvest_date}": _month_day(date.fromisoformat(harvest)) if harvest else "",
        "{next_nutrient_date}": _month_day(today + timedelta(days=NUTRIENT_INTERVAL_DAYS)),
        "{harvest_weeks}": str(harvest_from // 7) if harvest_from else "",
    }

    def fill(value: Any) -> Any:
        if isinstance(value, str):
            for key, replacement in values.items():
                value = value.replace(key, replacement)
            return value
        if isinstance(value, list):
            return [fill(item) for item in value]
        if isinstance(value, dict):
            return {key: fill(item) for key, item in value.items()}
        return value

    copy = fill(dict(entry))
    if _use_next_alt(situation) and copy.get("next_alt"):
        copy["next"] = copy["next_alt"]
    copy.pop("next_alt", None)
    return copy
