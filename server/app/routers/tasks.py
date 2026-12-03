import asyncio
import hmac
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

from app.models import AnalyzeRecordTask, BuildAlbumTask, DeleteAccountTask, EmptyRequest
from app.services.analysis import RetryableAnalysisError, process_analysis_job
from app.services.albums import RetryableAlbumError, process_album_job
from app.services.account_deletion import (
    account_deletion_task_name,
    finalize_account_deletion,
    finalize_due_account_deletions,
)
from app.services.queue import enqueue_account_deletion


router = APIRouter(prefix="/tasks", tags=["tasks"])


def require_task_caller(authorization: Annotated[str | None, Header()] = None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHENTICATED", "message": "Task identity is required."},
        )
    audience = os.getenv("WORKER_URL", "").rstrip("/")
    expected_email = os.getenv("TASKS_SA_EMAIL", "").strip()
    if not audience or not expected_email:
        raise HTTPException(
            status_code=503,
            detail={"code": "TASK_AUTH_UNAVAILABLE", "message": "Task authentication is not configured."},
        )
    try:
        claims = id_token.verify_oauth2_token(
            authorization.removeprefix("Bearer "), GoogleAuthRequest(), audience=audience
        )
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TASK_TOKEN", "message": "Task identity token is invalid."},
        ) from None
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"code": "TASK_AUTH_UNAVAILABLE", "message": "Task identity could not be verified."},
        ) from None
    if not hmac.compare_digest(str(claims.get("email", "")), expected_email) or claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN_TASK_CALLER", "message": "Task caller is not permitted."},
        )


@router.post("/analyze-record", status_code=status.HTTP_200_OK)
async def analyze_record_task(
    task: AnalyzeRecordTask,
    _caller: Annotated[None, Depends(require_task_caller)],
    retry_count: Annotated[int, Header(alias="X-CloudTasks-TaskRetryCount")] = 0,
) -> Response:
    try:
        await asyncio.to_thread(process_analysis_job, task.model_dump(), retry_count)
    except RetryableAnalysisError:
        raise HTTPException(
            status_code=500,
            detail={"code": "ANALYSIS_RETRYABLE", "message": "Record analysis will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)


@router.post("/build-album", status_code=status.HTTP_200_OK)
async def build_album_task(
    task: BuildAlbumTask,
    _caller: Annotated[None, Depends(require_task_caller)],
    retry_count: Annotated[int, Header(alias="X-CloudTasks-TaskRetryCount")] = 0,
) -> Response:
    try:
        await asyncio.to_thread(process_album_job, task.model_dump(), retry_count)
    except RetryableAlbumError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "ALBUM_RETRYABLE", "message": "Album generation will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)


@router.post("/delete-account", status_code=status.HTTP_200_OK)
async def delete_account_task(
    task: DeleteAccountTask,
    _caller: Annotated[None, Depends(require_task_caller)],
) -> Response:
    try:
        cleanup_after = await asyncio.to_thread(
            finalize_account_deletion, task.uid, task.deletion_id
        )
        if cleanup_after is not None:
            await enqueue_account_deletion(
                {"uid": task.uid, "deletion_id": task.deletion_id},
                name=account_deletion_task_name(task.uid, task.deletion_id, "release"),
                schedule_time=cleanup_after,
            )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "ACCOUNT_DELETION_RETRYABLE", "message": "Account cleanup will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)


@router.post("/cleanup", status_code=status.HTTP_200_OK)
async def cleanup_task(
    _request: EmptyRequest,
    _caller: Annotated[None, Depends(require_task_caller)],
) -> Response:
    try:
        await asyncio.to_thread(finalize_due_account_deletions)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "ACCOUNT_CLEANUP_RETRYABLE", "message": "Account cleanup will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)
