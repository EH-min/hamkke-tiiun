import asyncio
import logging
from typing import Any

from google.cloud import firestore

from app.firestore import get_firestore_client
from agent.album_graph import AlbumValidationError, album_graph


logger = logging.getLogger(__name__)


class RetryableAlbumError(Exception):
    """Raised so Cloud Tasks retries a transient album-generation failure."""


def _mark_failed(uid: str, cultivation_id: str, build_id: str) -> None:
    album_ref = (
        get_firestore_client()
        .collection("users")
        .document(uid)
        .collection("albums")
        .document(cultivation_id)
    )

    @firestore.transactional
    def write(transaction: Any) -> None:
        snapshot = album_ref.get(transaction=transaction)
        album = snapshot.to_dict() or {}
        if (
            snapshot.exists
            and album.get("status") == "building"
            and album.get("build_id") == build_id
        ):
            transaction.update(album_ref, {
                "status": "failed",
                "dispatch_status": firestore.DELETE_FIELD,
                "dispatch_lease_until": firestore.DELETE_FIELD,
            })

    write(get_firestore_client().transaction())


def process_album_job(payload: dict[str, Any], task_retry_count: int = 0) -> None:
    uid = str(payload["uid"])
    cultivation_id = str(payload["cultivation_id"])
    build_id = str(payload["build_id"])
    try:
        album_graph.invoke({
            "uid": uid,
            "cultivation_id": cultivation_id,
            "build_id": build_id,
            "active": True,
        })
    except Exception as exc:
        logger.error(
            "Album generation failed for cultivation %s (%s%s)",
            cultivation_id,
            type(exc).__name__,
            # 검증 실패라면 어떤 규칙인지 알려 주는 고정 코드만 덧붙인다(메시지 전체는 남기지 않는다).
            f", {exc.code}" if isinstance(exc, AlbumValidationError) else "",
        )
        if task_retry_count < 2:
            raise RetryableAlbumError("Album generation failed and should be retried.") from exc
        _mark_failed(uid, cultivation_id, build_id)


async def run_local_album(payload: dict[str, Any]) -> None:
    for retry_count in range(3):
        try:
            await asyncio.to_thread(process_album_job, payload, retry_count)
            return
        except RetryableAlbumError:
            if retry_count == 2:
                raise
            await asyncio.sleep(retry_count + 1)
