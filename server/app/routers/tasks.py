import asyncio
import hmac
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

from app.models import AnalyzeRecordTask, BuildAlbumTask, DeleteAccountTask, EmptyRequest
from app.routers.records import cleanup_pending_ended_cultivations
from app.services.account_deletion import (
    account_deletion_task_name,
    finalize_account_deletion,
    finalize_due_account_deletions,
)
from app.services.albums import RetryableAlbumError, process_album_job
from app.services.analysis import RetryableAnalysisError, process_analysis_job
from app.services.daily_push import DailyPushError, collect_push_receipts, send_daily_guides
from app.services.queue import enqueue_account_deletion
from app.services import timing


router = APIRouter(prefix="/tasks", tags=["tasks"])


def _require_service_account(authorization: str | None, expected_email: str) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHENTICATED", "message": "Task identity is required."},
        )
    audience = os.getenv("WORKER_URL", "").rstrip("/")
    expected_email = expected_email.strip()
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


def require_task_caller(authorization: Annotated[str | None, Header()] = None) -> None:
    _require_service_account(authorization, os.getenv("TASKS_SA_EMAIL", ""))


def require_daily_push_caller(authorization: Annotated[str | None, Header()] = None) -> None:
    task_email = os.getenv("TASKS_SA_EMAIL", "").strip()
    scheduler_email = os.getenv("DAILY_PUSH_SA_EMAIL", "").strip()
    if not scheduler_email or (task_email and hmac.compare_digest(task_email, scheduler_email)):
        raise HTTPException(
            status_code=503,
            detail={"code": "DAILY_PUSH_AUTH_UNAVAILABLE", "message": "Daily push authentication is not configured."},
        )
    _require_service_account(authorization, scheduler_email)


@router.post("/analyze-record", status_code=status.HTTP_200_OK)
async def analyze_record_task(
    task: AnalyzeRecordTask,
    # 계측(DIARY_TIMING_LOG)용. OIDC 검증 의존성보다 먼저 선언해야 검증 시간을 잴 수 있다.
    started_ns: Annotated[int | None, Depends(timing.request_started)],
    _caller: Annotated[None, Depends(require_task_caller)],
    retry_count: Annotated[int, Header(alias="X-CloudTasks-TaskRetryCount")] = 0,
) -> Response:
    with timing.trace(
        "worker_analysis",
        started_ns=started_ns,
        trace_id=timing.trace_id_for(task.record_instance_id, task.run, task.mode),
        mode=task.mode,
        task_retry_count=retry_count,
    ):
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


@router.post("/cleanup-ended-cultivations", status_code=status.HTTP_200_OK)
async def cleanup_ended_cultivations_task(
    _request: EmptyRequest,
    _caller: Annotated[None, Depends(require_task_caller)],
) -> Response:
    try:
        await asyncio.to_thread(cleanup_pending_ended_cultivations)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "CULTIVATION_CLEANUP_RETRYABLE", "message": "Cultivation cleanup will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)


@router.post("/daily-push", status_code=status.HTTP_200_OK)
async def daily_push_task(
    _request: EmptyRequest,
    _caller: Annotated[None, Depends(require_daily_push_caller)],
) -> Response:
    try:
        await asyncio.to_thread(send_daily_guides)
    except DailyPushError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "DAILY_PUSH_RETRYABLE", "message": "Daily guide notifications will be retried."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)


@router.post("/push-receipts", status_code=status.HTTP_200_OK)
async def push_receipts_task(
    _request: EmptyRequest,
    _caller: Annotated[None, Depends(require_daily_push_caller)],
) -> Response:
    try:
        await asyncio.to_thread(collect_push_receipts)
    except DailyPushError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PUSH_RECEIPTS_RETRYABLE", "message": "Push receipt reconciliation did not complete."},
        ) from None
    return Response(status_code=status.HTTP_200_OK)
