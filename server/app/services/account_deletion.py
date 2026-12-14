from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from firebase_admin import auth
from google.api_core.exceptions import NotFound
from google.cloud import firestore

from app.firebase import get_firebase_app
from app.firestore import get_firestore_client
from app.services.photo_guides import photo_guide_owner_ref
from app.services.storage import get_storage_bucket


# Cloud Storage resumable upload sessions remain usable for up to one week.
# The extra day makes the final object sweep strictly later than that window.
UPLOAD_SESSION_DRAIN = timedelta(days=8)
AUTH_TOKEN_DRAIN = timedelta(hours=2)
RETRYABLE_BULK_WRITER_CODES = {2, 4, 8, 10, 13, 14}
MAX_BULK_WRITER_ATTEMPTS = 15


class AccountDeletionNotReady(Exception):
    """Raised if a scheduled cleanup arrives before upload sessions expire."""


def _deletion_ref(uid: str):
    return get_firestore_client().collection("account_deletions").document(uid)


def account_deletion_pending(uid: str) -> bool:
    return _deletion_ref(uid).get().exists


def get_account_deletion(uid: str) -> dict | None:
    snapshot = _deletion_ref(uid).get()
    return (snapshot.to_dict() or {}) if snapshot.exists else None


def begin_account_deletion(uid: str) -> dict:
    client = get_firestore_client()
    deletion_ref = client.collection("account_deletions").document(uid)
    proposed_id = uuid4().hex
    now = datetime.now(timezone.utc)

    @firestore.transactional
    def create_or_resume(transaction):
        snapshot = deletion_ref.get(transaction=transaction)
        if snapshot.exists:
            return snapshot.to_dict() or {}
        marker = {
            "deletion_id": proposed_id,
            "created_at": now,
            "cleanup_after": now + UPLOAD_SESSION_DRAIN,
        }
        transaction.create(deletion_ref, marker)
        return marker

    return create_or_resume(client.transaction())


def account_deletion_task_name(uid: str, deletion_id: str, phase: str = "drain") -> str:
    identity = f"{uid}\0{deletion_id}\0{phase}".encode("utf-8")
    return f"account-delete-{sha256(identity).hexdigest()[:32]}"


def _delete_storage_prefix(uid: str) -> None:
    bucket = get_storage_bucket()
    for listed_blob in bucket.list_blobs(prefix=f"users/{uid}/"):
        generation = listed_blob.generation
        if generation is None:
            listed_blob.reload()
            generation = listed_blob.generation
        if generation is None:
            raise RuntimeError("Storage object generation is unavailable")
        try:
            bucket.blob(listed_blob.name).delete(if_generation_match=int(generation))
        except NotFound:
            continue


def _has_remaining_documents(doc_ref) -> bool:
    if doc_ref.get().exists:
        return True
    for subcol in doc_ref.collections():
        for child_ref in subcol.list_documents():
            if _has_remaining_documents(child_ref):
                return True
    return False


def _delete_firestore_tree(uid: str) -> None:
    client = get_firestore_client()
    terminal_errors: list[str] = []

    def record_write_error(error, writer) -> bool:
        if (
            error.code in RETRYABLE_BULK_WRITER_CODES
            and error.attempts < MAX_BULK_WRITER_ATTEMPTS
        ):
            return True
        terminal_errors.append(str(error.code))
        return False

    user_ref = client.collection("users").document(uid)
    guide_owner_ref = photo_guide_owner_ref(client, uid)
    for ref in (user_ref, guide_owner_ref):
        bulk_writer = client.bulk_writer()
        bulk_writer.on_write_error(record_write_error)
        client.recursive_delete(ref, bulk_writer=bulk_writer, chunk_size=400)
    if terminal_errors:
        raise RuntimeError("Firestore account deletion had terminal write failures")
    if _has_remaining_documents(user_ref) or _has_remaining_documents(guide_owner_ref):
        raise RuntimeError("Firestore account deletion left remaining documents")


def finalize_account_deletion(uid: str, deletion_id: str) -> datetime | None:
    client = get_firestore_client()
    deletion_ref = client.collection("account_deletions").document(uid)
    snapshot = deletion_ref.get()
    if not snapshot.exists:
        return None
    marker = snapshot.to_dict() or {}
    if marker.get("deletion_id") != deletion_id:
        return None
    cleanup_after = marker.get("cleanup_after")
    if not isinstance(cleanup_after, datetime):
        raise AccountDeletionNotReady("Storage upload sessions have not expired")
    if cleanup_after > datetime.now(timezone.utc):
        # A retry of the first task repairs a possibly lost release-task
        # handoff after Auth deletion, even while the token-drain window runs.
        if marker.get("auth_deleted_at"):
            return cleanup_after
        raise AccountDeletionNotReady("Storage upload sessions have not expired")

    # The tombstone has denied new Storage sessions since deletion began. Wait
    # for sessions already authorized before the fence, then sweep every object.
    _delete_storage_prefix(uid)
    _delete_firestore_tree(uid)

    if not marker.get("auth_deleted_at"):
        try:
            auth.delete_user(uid, app=get_firebase_app())
        except auth.UserNotFoundError:
            pass

        auth_deleted_at = datetime.now(timezone.utc)
        release_after = auth_deleted_at + AUTH_TOKEN_DRAIN
        deletion_ref.update({
            "auth_deleted_at": auth_deleted_at,
            "cleanup_after": release_after,
        })
        return release_after

    # A still-valid ID token can outlive Auth deletion. Keep the tombstone for
    # that token window, then sweep once more before removing the access fence.
    try:
        auth.delete_user(uid, app=get_firebase_app())
    except auth.UserNotFoundError:
        pass
    current = deletion_ref.get()
    current_marker = current.to_dict() or {} if current.exists else {}
    if current_marker.get("deletion_id") == deletion_id:
        deletion_ref.delete()
    return None


def finalize_due_account_deletions() -> None:
    now = datetime.now(timezone.utc)
    due_markers = (
        get_firestore_client()
        .collection("account_deletions")
        .where("cleanup_after", "<=", now)
        .stream()
    )
    failures: list[Exception] = []
    for snapshot in due_markers:
        marker = snapshot.to_dict() or {}
        deletion_id = marker.get("deletion_id")
        if not deletion_id:
            failures.append(RuntimeError("Account deletion marker is missing its generation"))
            continue
        try:
            finalize_account_deletion(snapshot.id, str(deletion_id))
        except Exception as exc:
            failures.append(exc)
    if failures:
        raise RuntimeError("One or more due account deletions could not be finalized") from failures[0]
