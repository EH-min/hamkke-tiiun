import asyncio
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
            marker = await asyncio.to_thread(begin_account_deletion, uid)

        deletion_id = str(marker["deletion_id"])
        cleanup_after = marker["cleanup_after"]
        await enqueue_account_deletion(
            {"uid": uid, "deletion_id": deletion_id},
            name=account_deletion_task_name(uid, deletion_id),
            schedule_time=cleanup_after,
        )
        try:
            await asyncio.to_thread(
                auth.delete_user, uid, app=get_firebase_app()
            )
        except auth.UserNotFoundError:
            pass
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ACCOUNT_DELETION_FAILED",
                "message": "계정 데이터를 모두 삭제하지 못했습니다. 잠시 후 다시 요청해 주세요.",
            },
        ) from None
    return Response(status_code=status.HTTP_202_ACCEPTED)
