import asyncio
from datetime import datetime, timezone
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response, status
from google.cloud import firestore

from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import CreateCultivationRequest, CreateCultivationResponse, EmptyRequest
from app.services.kits import build_cultivation_schedule, get_kit
from app.services.queue import enqueue_build_album


router = APIRouter(tags=["cultivations"])
KST = ZoneInfo("Asia/Seoul")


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


@router.post(
    "/cultivations/{cid}/complete",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
)
async def complete_cultivation(
    cid: str,
    _request: EmptyRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    client = await asyncio.to_thread(get_firestore_client)
    user_ref = client.collection("users").document(user["uid"])
    cultivation_ref = user_ref.collection("cultivations").document(cid)
    album_ref = user_ref.collection("albums").document(cid)
    now = datetime.now(timezone.utc)
    harvested_at = datetime.now(KST).date().isoformat()

    @firestore.transactional
    def complete_once(transaction: Any) -> str:
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        if not cultivation_snapshot.exists:
            return "not_found"
        cultivation = cultivation_snapshot.to_dict() or {}
        album_snapshot = album_ref.get(transaction=transaction)
        album = album_snapshot.to_dict() or {}
        cultivation_status = cultivation.get("status")

        if cultivation_status == "done":
            if album.get("status") in {"building", "done"}:
                return "already_queued"
            if album_snapshot.exists and album.get("status") != "failed":
                return "invalid_album_state"
            transaction.set(
                album_ref,
                {
                    "status": "building",
                    "chapters": [],
                    "created_at": album.get("created_at", now),
                    "done_at": firestore.DELETE_FIELD,
                    "cover_child": firestore.DELETE_FIELD,
                    "cover_plant": firestore.DELETE_FIELD,
                    "plant_sequence": firestore.DELETE_FIELD,
                },
                merge=True,
            )
            return "enqueue"

        if cultivation_status != "active":
            return "invalid_cultivation_state"

        user_snapshot = user_ref.get(transaction=transaction)
        user_data = user_snapshot.to_dict() or {} if user_snapshot.exists else {}
        transaction.update(
            cultivation_ref,
            {"status": "done", "harvested_at": harvested_at},
        )
        if user_data.get("active_cultivation_id") == cid:
            transaction.update(
                user_ref,
                {"active_cultivation_id": firestore.DELETE_FIELD},
            )
        transaction.set(
            album_ref,
            {
                "status": "building",
                "chapters": [],
                "created_at": now,
            },
        )
        return "enqueue"

    outcome = await asyncio.to_thread(complete_once, client.transaction())
    if outcome == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CULTIVATION_NOT_FOUND", "message": "재배 정보를 찾을 수 없습니다."},
        )
    if outcome == "invalid_cultivation_state":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVALID_STATE", "message": "종료할 수 있는 재배 상태가 아닙니다."},
        )
    if outcome == "invalid_album_state":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVALID_STATE", "message": "앨범 상태를 확인해 주세요."},
        )
    if outcome == "enqueue":
        try:
            await enqueue_build_album({"uid": user["uid"], "cultivation_id": cid})
        except Exception:
            @firestore.transactional
            def mark_enqueue_failed(transaction: Any) -> None:
                snapshot = album_ref.get(transaction=transaction)
                if snapshot.exists and (snapshot.to_dict() or {}).get("status") == "building":
                    transaction.update(album_ref, {"status": "failed"})

            await asyncio.to_thread(mark_enqueue_failed, client.transaction())
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "TASK_ENQUEUE_FAILED", "message": "앨범 생성을 시작하지 못했습니다. 다시 요청해 주세요."},
            ) from None
    return Response(status_code=status.HTTP_202_ACCEPTED)
