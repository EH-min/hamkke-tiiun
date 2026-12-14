from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from app.firestore import get_firestore_client
from app.services.photo_guides import PhotoObservationCode, photo_guide_ref


def failure_updates(mode: str, code: str) -> dict[str, Any]:
    """분석 실패를 기록할 값. 다시 쓰기(redraft)가 실패하면 이전 초안을 그대로 두고 draft로 돌린다.

    redraft는 draft 상태에서만 시작하고(04-api.md) 진행 중에도 draft_text를 지우지 않으므로,
    status만 draft로 되돌리면 앱이 이전 초안을 다시 편집·저장할 수 있다. 시도는 다시 쓰기 횟수에 센다.
    """
    if mode == "redraft":
        return {
            "status": "draft",
            "progress": firestore.DELETE_FIELD,
            "error": code,
            "redraft_count": firestore.Increment(1),
        }
    return {
        "status": "failed",
        "progress": firestore.DELETE_FIELD,
        "error": code,
    }


def write_if_current(
    uid: str,
    record_id: str,
    run: int,
    record_instance_id: str,
    mode: str,
    values: dict[str, Any],
    *,
    photo_guide_observation: PhotoObservationCode | None = None,
) -> bool:
    """Write only for the active record incarnation, mode, and analysis run."""
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    record_ref = user_ref.collection("records").document(record_id)
    updates = {**values, "updated_at": datetime.now(timezone.utc)}

    @firestore.transactional
    def write(transaction: Any) -> bool:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return False
        current = snapshot.to_dict() or {}
        if (
            current.get("status") != "analyzing"
            or current.get("analysis_run") != run
            or current.get("record_instance_id") != record_instance_id
            or current.get("analysis_mode") != mode
            or current.get("delete_pending") is True
        ):
            return False
        cultivation_id = current.get("cultivation_id")
        if cultivation_id:
            cultivation = user_ref.collection("cultivations").document(cultivation_id)
            if (cultivation.get(transaction=transaction).to_dict() or {}).get("status") == "ended":
                return False
        transaction.update(record_ref, updates)
        if photo_guide_observation is not None:
            transaction.set(photo_guide_ref(client, uid, record_id), {
                "record_instance_id": record_instance_id,
                "observation": photo_guide_observation,
            })
        return True

    return write(client.transaction())
