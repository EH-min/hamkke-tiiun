import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.auth import require_user
from app.services.account_deletion import delete_account


router = APIRouter(tags=["users"])


@router.delete("/me", status_code=status.HTTP_202_ACCEPTED, response_class=Response)
async def delete_me(user: Annotated[dict[str, Any], Depends(require_user)]) -> Response:
    try:
        await asyncio.to_thread(delete_account, user["uid"])
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ACCOUNT_DELETION_FAILED",
                "message": "계정 데이터를 모두 삭제하지 못했습니다. 잠시 후 다시 요청해 주세요.",
            },
        ) from None
    return Response(status_code=status.HTTP_202_ACCEPTED)
