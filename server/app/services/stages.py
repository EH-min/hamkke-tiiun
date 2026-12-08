from typing import Any

from app.firestore import get_firestore_client


STAGE_TO_STEP = {
    "no_sprout": "wait",
    "sprout": "sprout",
    "leaf_growth": "leaf",
    "harvest_bloom": "harvest",
}
STEP_ORDER = ("plant", "wait", "sprout", "leaf", "harvest")


def calculate_cultivation_progress(
    cultivation: dict[str, Any], records: list[dict[str, Any]]
) -> dict[str, Any]:
    step_dates: dict[str, str] = {"plant": str(cultivation["planted_at"])[:10]}
    for record in records:
        if record.get("status") != "saved" or record.get("kind", "roadmap") != "roadmap":
            continue
        step = record.get("step") or STAGE_TO_STEP.get(record.get("stage"))
        # wait(② 싹 기다리기)는 기간 기반 표시 단계라 달성일·current_step에 넣지 않는다 (05-agent.md).
        if step == "wait" or step not in STEP_ORDER:
            continue
        record_date = str(record.get("record_date", ""))[:10]
        if record_date and (step not in step_dates or record_date < step_dates[step]):
            step_dates[step] = record_date

    current_step = max(step_dates, key=STEP_ORDER.index)
    return {
        "current_step": current_step,
        "step_done_at": {
            step: step_dates[step] for step in STEP_ORDER if step in step_dates
        },
    }


def recalculate_cultivation_progress(uid: str, cultivation_id: str) -> None:
    user_ref = get_firestore_client().collection("users").document(uid)
    cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)
    cultivation_snapshot = cultivation_ref.get()
    if not cultivation_snapshot.exists:
        return
    cultivation = cultivation_snapshot.to_dict() or {}
    snapshots = (
        user_ref.collection("records")
        .where("cultivation_id", "==", cultivation_id)
        .where("status", "==", "saved")
        .stream()
    )
    records = [snapshot.to_dict() or {} for snapshot in snapshots]
    cultivation_ref.update(calculate_cultivation_progress(cultivation, records))
