import asyncio
import logging
import os
from datetime import datetime, time, timedelta, timezone
from math import ceil
from typing import Annotated, Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from agent.kit_recommendation_graph import RecommendationAccountDeleting, kit_recommendation_graph
from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import (
    CreateCultivationRequest,
    CreateCultivationResponse,
    EmptyRequest,
    KitRecommendationAcknowledgment,
    KitRecommendationRequest,
    KitRecommendationResponse,
    PhotoGuide,
    PhotoGuideResponse,
)
from app.routers.records import cleanup_ended_cultivation
from app.services.growth_situation import growth_situation
from app.services.kits import build_cultivation_schedule, get_kit
from app.services.photo_guides import photo_guide_ref, photo_guide_text
from app.services.queue import enqueue_build_album
from app.services.stages import STAGE_TO_STEP


router = APIRouter(tags=["cultivations"])
logger = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")
ALBUM_DISPATCH_LEASE = timedelta(minutes=5)
KIT_RECOMMENDATION_NOTICE_VERSION = "1"
KIT_RECOMMENDATION_DAILY_LIMIT = 10


def _recommendation_profile(client: Any, uid: str, transaction: Any) -> tuple[dict[str, Any], Any]:
    if client.collection("account_deletions").document(uid).get(transaction=transaction).exists:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ACCOUNT_DELETION_PENDING", "message": "계정 삭제가 진행 중이에요."},
        )
    user_ref = client.collection("users").document(uid)
    profile = user_ref.get(transaction=transaction).to_dict() or {}
    if not profile.get("consent_at"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CONSENT_REQUIRED", "message": "보호자 동의가 필요해요."},
        )
    return profile, user_ref.collection("kit_recommendation_settings").document("current")


def _has_current_recommendation_acknowledgment(settings: dict[str, Any]) -> bool:
    return (
        settings.get("notice_version") == KIT_RECOMMENDATION_NOTICE_VERSION
        and isinstance(settings.get("acknowledged_at"), datetime)
    )


@router.post("/kit-recommendations/acknowledgment", status_code=status.HTTP_204_NO_CONTENT)
def acknowledge_kit_recommendation(
    request: KitRecommendationAcknowledgment,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    client = get_firestore_client()

    @firestore.transactional
    def acknowledge(transaction: Any) -> None:
        _, settings_ref = _recommendation_profile(client, user["uid"], transaction)
        if request.notice_version != KIT_RECOMMENDATION_NOTICE_VERSION:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "KIT_RECOMMENDATION_NOTICE_CHANGED", "message": "최신 추천 안내를 확인해 주세요."},
            )
        settings = settings_ref.get(transaction=transaction).to_dict() or {}
        if not _has_current_recommendation_acknowledgment(settings):
            transaction.set(settings_ref, {
                "notice_version": KIT_RECOMMENDATION_NOTICE_VERSION,
                "acknowledged_at": firestore.SERVER_TIMESTAMP,
            }, merge=True)

    acknowledge(client.transaction())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/kit-recommendations", response_model=KitRecommendationResponse)
def recommend_kit(
    request: KitRecommendationRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> KitRecommendationResponse:
    uid = user["uid"]
    client = get_firestore_client()

    @firestore.transactional
    def admit_request(transaction: Any) -> str | None:
        profile, settings_ref = _recommendation_profile(client, uid, transaction)
        settings = settings_ref.get(transaction=transaction).to_dict() or {}
        if not _has_current_recommendation_acknowledgment(settings):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "KIT_RECOMMENDATION_ACK_REQUIRED", "message": "키트 추천 안내를 확인해 주세요."},
            )

        now = datetime.now(KST)
        today = now.date().isoformat()
        used = settings.get("request_count", 0) if settings.get("budget_date") == today else 0
        if used >= KIT_RECOMMENDATION_DAILY_LIMIT:
            midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=KST)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={"code": "KIT_RECOMMENDATION_LIMIT_REACHED", "message": "오늘 추천 횟수를 모두 사용했어요."},
                headers={"Retry-After": str(ceil((midnight - now).total_seconds()))},
            )
        transaction.update(settings_ref, {"budget_date": today, "request_count": used + 1})
        return profile.get("active_cultivation_id")

    active_id = admit_request(client.transaction())
    try:
        result = kit_recommendation_graph.invoke({
            "uid": uid,
            "active_id": active_id,
            "answers": request,
        })
    except RecommendationAccountDeleting:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ACCOUNT_DELETION_PENDING", "message": "계정 삭제가 진행 중이에요."},
        ) from None
    return result["result"]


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


@router.get(
    "/cultivations/{cid}/photo-guide",
    response_model=PhotoGuideResponse,
    response_model_exclude_unset=True,
)
def get_photo_guide(
    cid: str,
    response: Response,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> PhotoGuideResponse:
    response.headers["Cache-Control"] = "private, no-store"
    client = get_firestore_client()
    uid = user["uid"]
    user_ref = client.collection("users").document(uid)
    today = datetime.now(KST).date()

    @firestore.transactional
    def read_guide(transaction: Any) -> PhotoGuide | None:
        profile = user_ref.get(["consent_at"], transaction=transaction).to_dict() or {}
        if not profile.get("consent_at"):
            raise HTTPException(403, detail={"code": "CONSENT_REQUIRED", "message": "보호자 동의가 필요해요."})

        cultivation_ref = user_ref.collection("cultivations").document(cid)
        cultivation = cultivation_ref.get(transaction=transaction).to_dict()
        if cultivation is None:
            raise HTTPException(404, detail={"code": "CULTIVATION_NOT_FOUND", "message": "재배를 찾을 수 없어요."})
        if cultivation.get("status") != "active":
            return None
        if growth_situation(cultivation, today, None)["code"] == "nutrient_day":
            return None

        records = (
            user_ref.collection("records")
            .where(filter=FieldFilter("cultivation_id", "==", cid))
            .where(filter=FieldFilter("status", "==", "saved"))
            .where(filter=FieldFilter("record_date", "==", today.isoformat()))
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .select(["status", "kind", "step", "stage", "delete_pending", "record_instance_id"])
        )
        for snapshot in records.stream(transaction=transaction):
            record = snapshot.to_dict() or {}
            if (
                record.get("status") != "saved"
                or record.get("kind", "roadmap") != "roadmap"
                or record.get("delete_pending") is True
            ):
                continue
            step = STAGE_TO_STEP.get(record.get("stage"))
            instance_id = record.get("record_instance_id")
            if not step or step != record.get("step") or step != cultivation.get("current_step") or not instance_id:
                return None
            guide_ref = photo_guide_ref(client, uid, snapshot.id)
            guide = guide_ref.get(transaction=transaction).to_dict() or {}
            observation = guide.get("observation")
            if guide.get("record_instance_id") != instance_id or not isinstance(observation, str):
                return None
            text = photo_guide_text(observation, cultivation.get("kit_id", ""), step)
            return PhotoGuide(text=text) if text else None
        return None

    return PhotoGuideResponse(guide=read_guide(client.transaction(read_only=True)))


def _cleanup_after_end(uid: str, cid: str) -> None:
    try:
        cleanup_ended_cultivation(uid, cid)
    except Exception as exc:
        logger.warning("Ended cultivation cleanup will be retried (%s)", type(exc).__name__)


@router.post("/cultivations/{cid}/end", status_code=status.HTTP_202_ACCEPTED)
def end_cultivation(
    cid: str,
    _request: EmptyRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    uid = user["uid"]
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    cultivation_ref = user_ref.collection("cultivations").document(cid)

    @firestore.transactional
    def end_once(transaction: Any) -> bool:
        snapshot = cultivation_ref.get(transaction=transaction)
        if not snapshot.exists:
            raise HTTPException(
                status_code=404,
                detail={"code": "CULTIVATION_NOT_FOUND", "message": "재배를 찾을 수 없어요."},
            )
        cultivation = snapshot.to_dict() or {}
        if cultivation.get("status") == "ended":
            return cultivation.get("end_cleanup_pending") is True
        if cultivation.get("status") != "active":
            raise HTTPException(
                status_code=409,
                detail={"code": "INVALID_STATE", "message": "현재 상태에서는 재배를 종료할 수 없어요."},
            )
        if os.getenv("CULTIVATION_END_ENABLED", "").lower() != "true":
            raise HTTPException(
                status_code=503,
                detail={"code": "CULTIVATION_END_UNAVAILABLE", "message": "지금은 재배를 종료할 수 없어요."},
            )
        profile = user_ref.get(transaction=transaction).to_dict() or {}
        transaction.update(cultivation_ref, {
            "status": "ended",
            "ended_at": datetime.now(KST).date().isoformat(),
            "end_cleanup_pending": True,
        })
        if profile.get("active_cultivation_id") == cid:
            transaction.update(user_ref, {"active_cultivation_id": firestore.DELETE_FIELD})
        return True

    if end_once(client.transaction()):
        background_tasks.add_task(_cleanup_after_end, uid, cid)
    return Response(status_code=status.HTTP_202_ACCEPTED)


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
    def complete_once(transaction: Any) -> tuple[str, str | None]:
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        if not cultivation_snapshot.exists:
            return "not_found", None
        cultivation = cultivation_snapshot.to_dict() or {}
        album_snapshot = album_ref.get(transaction=transaction)
        album = album_snapshot.to_dict() or {}
        cultivation_status = cultivation.get("status")

        if cultivation_status == "done":
            if album.get("status") == "done":
                return "already_queued", None
            if album.get("status") == "building":
                lease_until = album.get("dispatch_lease_until")
                if (
                    album.get("dispatch_status") in {"pending", "dispatched"}
                    and isinstance(lease_until, datetime)
                    and lease_until > now
                ):
                    return "already_queued", None
            elif album_snapshot.exists and album.get("status") != "failed":
                return "invalid_album_state", None
        elif cultivation_status != "active":
            return "invalid_cultivation_state", None

        if cultivation_status == "active":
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

        build_id = uuid4().hex
        album_values = {
            "status": "building",
            "build_id": build_id,
            "dispatch_status": "pending",
            "dispatch_lease_until": now + ALBUM_DISPATCH_LEASE,
            "chapters": [],
            "created_at": album.get("created_at", now),
            "done_at": firestore.DELETE_FIELD,
            "cover_child": firestore.DELETE_FIELD,
            "cover_plant": firestore.DELETE_FIELD,
            "plant_sequence": firestore.DELETE_FIELD,
        }
        transaction.set(
            album_ref,
            album_values,
            merge=True,
        )
        return "enqueue", build_id

    outcome, build_id = await asyncio.to_thread(complete_once, client.transaction())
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
    if outcome == "enqueue" and build_id is not None:
        try:
            payload = {"uid": user["uid"], "cultivation_id": cid, "build_id": build_id}
            await enqueue_build_album(payload, name=f"album-{build_id}")
        except Exception:
            @firestore.transactional
            def release_dispatch_lease(transaction: Any) -> None:
                snapshot = album_ref.get(transaction=transaction)
                album = snapshot.to_dict() or {} if snapshot.exists else {}
                if album.get("status") == "building" and album.get("build_id") == build_id:
                    transaction.update(album_ref, {
                        "dispatch_status": "pending",
                        "dispatch_lease_until": firestore.DELETE_FIELD,
                    })

            await asyncio.to_thread(release_dispatch_lease, client.transaction())
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "TASK_ENQUEUE_FAILED", "message": "앨범 생성을 시작하지 못했습니다. 다시 요청해 주세요."},
            ) from None
        lease_until = datetime.now(timezone.utc) + ALBUM_DISPATCH_LEASE

        @firestore.transactional
        def mark_dispatched(transaction: Any) -> None:
            snapshot = album_ref.get(transaction=transaction)
            album = snapshot.to_dict() or {} if snapshot.exists else {}
            if (
                album.get("status") == "building"
                and album.get("build_id") == build_id
                and album.get("dispatch_status") == "pending"
            ):
                transaction.update(
                    album_ref,
                    {"dispatch_status": "dispatched", "dispatch_lease_until": lease_until},
                )

        await asyncio.to_thread(mark_dispatched, client.transaction())
    return Response(status_code=status.HTTP_202_ACCEPTED)
