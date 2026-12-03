import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from firebase_admin import auth

from app.auth import require_deletion_user
from app.firebase import get_firebase_app
from app.services.account_deletion import (
    account_deletion_task_name,
    begin_account_deletion,
    get_account_deletion,
)
from app.services.queue import enqueue_account_deletion, validate_account_deletion_queue


router = APIRouter(tags=["users"])
logger = logging.getLogger(__name__)


@router.delete("/me", status_code=status.HTTP_202_ACCEPTED, response_class=Response)
async def delete_me(user: Annotated[dict[str, Any], Depends(require_deletion_user)]) -> Response:
    try:
        uid = user["uid"]
        marker = await asyncio.to_thread(get_account_deletion, uid)
        if marker is None:
            await asyncio.to_thread(validate_account_deletion_queue)
            try:
                await asyncio.to_thread(auth.get_user, uid, app=get_firebase_app())
            except auth.UserNotFoundError:
                return Response(status_code=status.HTTP_202_ACCEPTED)
            try:
                marker = await asyncio.to_thread(begin_account_deletion, uid)
            except Exception:
                # Firestore may have committed before the client observed an
                # error. Confirm the durable marker before reporting failure.
                marker = await asyncio.to_thread(get_account_deletion, uid)
                if marker is None:
                    raise

        deletion_id = str(marker["deletion_id"])
        cleanup_after = marker["cleanup_after"]
        phase = "release" if marker.get("auth_deleted_at") else "drain"
        try:
            await enqueue_account_deletion(
                {"uid": uid, "deletion_id": deletion_id},
                name=account_deletion_task_name(uid, deletion_id, phase),
                schedule_time=cleanup_after,
            )
        except Exception as exc:
            # The committed tombstone is also recoverable by the required daily
            # cleanup Scheduler; task submission failure does not cancel deletion.
            logger.error("Account deletion task submission failed (%s)", type(exc).__name__)
        try:
            await asyncio.to_thread(auth.delete_user, uid, app=get_firebase_app())
        except auth.UserNotFoundError:
            pass
        except Exception as exc:
            # Keep the tombstone; the delayed worker will retry Auth deletion.
            logger.error("Account Auth deletion deferred (%s)", type(exc).__name__)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ACCOUNT_DELETION_STATE_UNKNOWN",
                "message": "계정 삭제 접수 여부를 확인하지 못했습니다. 삭제가 이미 시작됐을 수 있으니 같은 요청을 다시 확인해 주세요.",
            },
        ) from None
    return Response(status_code=status.HTTP_202_ACCEPTED)
