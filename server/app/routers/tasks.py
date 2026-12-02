import asyncio
import hmac
import os
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

from app.models import AnalyzeRecordTask
from app.services.fake_worker import run_fake_analysis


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
) -> Response:
    await asyncio.to_thread(run_fake_analysis, task.model_dump())
    return Response(status_code=status.HTTP_200_OK)
