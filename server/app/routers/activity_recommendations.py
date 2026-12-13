from typing import Annotated, Any
import logging

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.auth import require_user
from agent.activity_graph import activity_graph


router = APIRouter(prefix="/cultivations", tags=["family activities"])
logger = logging.getLogger(__name__)


@router.post("/{cultivationId}/activity-recommendations", status_code=status.HTTP_200_OK)
def recommend_family_activity(
    cultivation_id: Annotated[str, Path(alias="cultivationId")],
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> dict[str, Any]:
    try:
        result = activity_graph.invoke({"uid": user["uid"], "cultivation_id": cultivation_id})
    except Exception as exc:
        logger.exception("Could not create family activity recommendation for %s", cultivation_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "ACTIVITY_RECOMMENDATION_FAILED", "message": "가족 활동 추천을 만들지 못했습니다. 잠시 후 다시 시도해 주세요."},
        ) from exc
    result_status = result.get("status")
    if result_status == "not_found":
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "재배 기록을 찾을 수 없습니다."})
    if result_status == "cultivation_ended":
        raise HTTPException(status_code=409, detail={"code": "CULTIVATION_ENDED", "message": "종료된 재배에서는 새 활동을 추천하지 않습니다."})
    if result_status == "consent_required":
        raise HTTPException(status_code=403, detail={"code": "CONSENT_REQUIRED", "message": "보호자 동의가 필요해요."})
    if result_status == "not_due":
        return {"status": "not_due", "nextSuggestedDate": result.get("scheduled_date")}
    recommendation = result["recommendation"]
    return {
        "status": "suggested",
        "activity": {
            "activityId": recommendation.get("activity_id") or f"slot-{recommendation['cadence_slot']}",
            "activityType": recommendation["activity_type"],
            "title": recommendation["title"],
            "description": recommendation["description"],
            "childQuestion": recommendation["child_question"],
            "scheduledDate": recommendation["scheduled_date"],
        },
    }
