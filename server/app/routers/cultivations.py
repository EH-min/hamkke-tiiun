from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from google.cloud import firestore

from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import CreateCultivationRequest, CreateCultivationResponse
from app.services.kits import build_cultivation_schedule, get_kit


router = APIRouter(tags=["cultivations"])


@router.post(
    "/cultivations",
    status_code=status.HTTP_201_CREATED,
    response_model=CreateCultivationResponse,
)
def create_cultivation(
    request: CreateCultivationRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateCultivationResponse:
    kit = get_kit(request.kit_id)
    if kit is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_KIT", "message": "등록된 키트만 선택할 수 있어요."},
        )

    client = get_firestore_client()
    user_ref = client.collection("users").document(user["uid"])
    cultivation_ref = user_ref.collection("cultivations").document()
    planted_at = request.planted_at
    now = datetime.now(timezone.utc)
    cultivation = {
        "kit_id": kit["kit_id"],
        "crop_id": kit["crop_id"],
        "plant_name": kit["plant_name"],
        "plant_type": kit["plant_type"],
        "planted_at": planted_at,
        "status": "active",
        "current_step": "plant",
        "step_done_at": {"plant": planted_at},
        "guide_index": 0,
        "schedule": build_cultivation_schedule(kit),
        "created_at": now,
    }

    @firestore.transactional
    def create_once(transaction):
        user_snapshot = user_ref.get(transaction=transaction)
        if not user_snapshot.exists:
            return "user_not_found"
        if (user_snapshot.to_dict() or {}).get("active_cultivation_id"):
            return "active_exists"

        transaction.create(cultivation_ref, cultivation)
        transaction.update(user_ref, {"active_cultivation_id": cultivation_ref.id})
        return "created"

    result = create_once(client.transaction())
    if result == "user_not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_NOT_FOUND", "message": "사용자 정보를 찾을 수 없습니다."},
        )
    if result == "active_exists":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ACTIVE_EXISTS", "message": "진행 중인 재배가 있어요"},
        )

    return CreateCultivationResponse(cultivation_id=cultivation_ref.id)
