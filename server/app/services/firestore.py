from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from app.firestore import get_firestore_client


def write_if_current(
    uid: str,
    record_id: str,
    run: int,
    record_instance_id: str,
    mode: str,
    values: dict[str, Any],
) -> bool:
    """Write only for the active record incarnation, mode, and analysis run."""
    record_ref = (
        get_firestore_client()
        .collection("users")
        .document(uid)
        .collection("records")
        .document(record_id)
    )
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
        transaction.update(record_ref, updates)
        return True

    return write(get_firestore_client().transaction())
