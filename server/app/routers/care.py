"""관리 계획·관리 기록 API (docs/04-api.md "관리 계획·관리 기록")."""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from app.auth import require_user
from app.models import CareActionRequest, CareActionResponse, CarePlanResponse, EmptyRequest
from app.services import care

router = APIRouter(tags=["care"])


def _http(exc: care.CareError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


@router.post("/cultivations/{cid}/care-plan", response_model=CarePlanResponse)
def care_plan(
    cid: str, _request: EmptyRequest, user: Annotated[dict[str, Any], Depends(require_user)]
) -> CarePlanResponse:
    try:
        plan = care.refresh_plan(user["uid"], cid, "home")
    except care.CareError as exc:
        raise _http(exc) from None
    return CarePlanResponse.model_validate({"plan": care.plan_view(plan)}, strict=False)


@router.post("/cultivations/{cid}/care-actions", response_model=CareActionResponse)
def care_actions(
    cid: str, request: CareActionRequest, user: Annotated[dict[str, Any], Depends(require_user)]
) -> CareActionResponse:
    try:
        result = care.record_action(user["uid"], cid, request.model_dump())
    except care.CareError as exc:
        raise _http(exc) from None
    return CareActionResponse.model_validate(result, strict=False)
