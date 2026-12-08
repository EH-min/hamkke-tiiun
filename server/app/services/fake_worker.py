from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from app.firestore import get_firestore_client


def run_fake_analysis(payload: dict[str, object]) -> None:
    uid = str(payload["uid"])
    record_id = str(payload["record_id"])
    record_instance_id = str(payload["record_instance_id"])
    mode = str(payload["mode"])
    run = int(payload["run"])
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    record_ref = user_ref.collection("records").document(record_id)
    now = datetime.now(timezone.utc)

    @firestore.transactional
    def save_result(transaction: Any) -> None:
        record_snapshot = record_ref.get(transaction=transaction)
        if not record_snapshot.exists:
            return
        record = record_snapshot.to_dict() or {}
        if (
            record.get("status") != "analyzing"
            or record.get("analysis_run") != run
            or record.get("record_instance_id") != record_instance_id
            or record.get("analysis_mode") != mode
            or record.get("delete_pending") is True
        ):
            return
        cultivation_id = record.get("cultivation_id")
        if cultivation_id:
            cultivation = user_ref.collection("cultivations").document(cultivation_id)
            if (cultivation.get(transaction=transaction).to_dict() or {}).get("status") == "ended":
                return
        user_snapshot = user_ref.get(transaction=transaction)
        user = user_snapshot.to_dict() or {}
        call_name = user.get("call_name", "아이")
        transaction.update(
            record_ref,
            {
                "status": "draft",
                "draft_text": f"{call_name}가 오늘 식물의 변화를 살펴봤어요. 내일도 함께 관찰해 볼까요?",
                "cover_index": 0,
                "stage": "leaf_growth",
                "stage_confidence": 0.82,
                "step": "leaf",
                "stage_source": "ai",
                "updated_at": now,
                "progress": firestore.DELETE_FIELD,
            },
        )

    save_result(client.transaction())
