from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response, status
from google.cloud import firestore

from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import (
    CreateRecordRequest,
    CreateRecordResponse,
    RoadmapStep,
    SaveRecordRequest,
)
from app.services.queue import enqueue_analyze_record
from app.services.storage import delete_photos


router = APIRouter(tags=["records"])
KST = ZoneInfo("Asia/Seoul")
STEP_ORDER: tuple[RoadmapStep, ...] = ("plant", "wait", "sprout", "leaf", "harvest")


def _error(code: str, message: str, http_status: int) -> HTTPException:
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _validate_photo_paths(uid: str, record_id: str, request: CreateRecordRequest) -> None:
    prefix = f"users/{uid}/records/{record_id}/"
    for photo in request.photos:
        photo_id = photo.photo_id
        if not photo_id or "/" in photo_id:
            raise _error("INVALID_PHOTO_PATH", "사진 경로를 확인해 주세요.", 422)
        allowed_paths = {f"{prefix}{photo_id}.jpg", f"{prefix}{photo_id}.png"}
        path = PurePosixPath(photo.path)
        if photo.path not in allowed_paths or path.is_absolute() or ".." in path.parts:
            raise _error("INVALID_PHOTO_PATH", "사진 경로를 확인해 주세요.", 422)


@router.post("/records", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def create_record(
    request: CreateRecordRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    uid = user["uid"]
    _validate_photo_paths(uid, request.record_id, request)
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    record_ref = user_ref.collection("records").document(request.record_id)
    result: dict[str, Any] = {}

    @firestore.transactional
    def create_once(transaction: Any) -> str:
        user_snapshot = user_ref.get(transaction=transaction)
        if not user_snapshot.exists:
            return "user_not_found"
        record_snapshot = record_ref.get(transaction=transaction)
        if record_snapshot.exists:
            existing = record_snapshot.to_dict() or {}
            if existing.get("status") == "analyzing":
                result.update(run=existing.get("analysis_run"), record_id=record_ref.id)
                return "enqueue_existing"
            return "already_exists"

        user_data = user_snapshot.to_dict() or {}
        cultivation_id = user_data.get("active_cultivation_id")
        if not cultivation_id:
            return "no_active_cultivation"
        cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        if (
            not cultivation_snapshot.exists
            or (cultivation_snapshot.to_dict() or {}).get("status") != "active"
        ):
            return "no_active_cultivation"

        today = datetime.now(KST).date()
        record_date = request.record_date or today.isoformat()
        planted_at = (cultivation_snapshot.to_dict() or {}).get("planted_at")
        if not planted_at or record_date < planted_at or record_date > today.isoformat():
            return "invalid_record_date"

        now = datetime.now(timezone.utc)
        transaction.create(
            record_ref,
            {
                "cultivation_id": cultivation_id,
                "kind": "roadmap",
                "record_date": record_date,
                "status": "analyzing",
                "progress": "checking",
                "photos": [
                    {"index": index, "photo_id": photo.photo_id, "path": photo.path}
                    for index, photo in enumerate(request.photos)
                ],
                "redraft_count": 0,
                "analysis_run": 1,
                "created_at": now,
                "updated_at": now,
            },
        )
        result.update(run=1, record_id=record_ref.id)
        return "created"

    outcome = create_once(client.transaction())
    if outcome == "user_not_found":
        raise _error("USER_NOT_FOUND", "사용자 정보를 찾을 수 없습니다.", 404)
    if outcome == "no_active_cultivation":
        raise _error("NO_ACTIVE_CULTIVATION", "진행 중인 재배를 찾을 수 없습니다.", 409)
    if outcome == "invalid_record_date":
        raise _error("INVALID_RECORD_DATE", "기록 날짜는 심은 날부터 오늘까지여야 합니다.", 422)
    if outcome in ("created", "enqueue_existing"):
        run = result["run"]
        try:
            await enqueue_analyze_record(
                {"uid": uid, "record_id": request.record_id, "mode": "full", "run": run},
                name=f"rec-{request.record_id}-{run}",
            )
        except Exception:
            raise _error("TASK_ENQUEUE_FAILED", "분석 작업을 등록하지 못했습니다. 다시 시도해 주세요.", 503) from None
    return CreateRecordResponse(record_id=request.record_id)


def _stage_dates(
    cultivation: dict[str, Any], records: list[dict[str, Any]]
) -> tuple[str, dict[str, str]]:
    planted_at = cultivation["planted_at"]
    step_dates: dict[str, str] = {"plant": planted_at}
    for record in records:
        if record.get("status") != "saved" or record.get("kind") != "roadmap":
            continue
        step = record.get("step")
        record_date = record.get("record_date")
        if step not in STEP_ORDER or not isinstance(record_date, str):
            continue
        current = step_dates.get(step)
        if current is None or record_date < current:
            step_dates[step] = record_date
    current_step = max(step_dates, key=STEP_ORDER.index)
    ordered_dates = {step: step_dates[step] for step in STEP_ORDER if step in step_dates}
    return current_step, ordered_dates


@router.patch("/records/{rid}", status_code=status.HTTP_200_OK, response_class=Response)
def save_record(
    rid: str,
    request: SaveRecordRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    if not rid or "/" in rid:
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    client = get_firestore_client()
    user_ref = client.collection("users").document(user["uid"])
    record_ref = user_ref.collection("records").document(rid)
    initial = record_ref.get()
    if not initial.exists:
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    initial_data = initial.to_dict() or {}
    initial_status = initial_data.get("status")
    if initial_status not in ("draft", "failed", "saved"):
        raise _error("RECORD_NOT_SAVABLE", "현재 상태에서는 기록을 저장할 수 없습니다.", 409)
    if request.step is not None and initial_data.get("kind") == "free":
        raise _error("INVALID_REQUEST", "자유 기록에는 단계를 지정할 수 없습니다.", 422)

    photos = initial_data.get("photos", [])
    usable_photos = [photo for photo in photos if photo.get("usable") is not False]
    if request.cover_index >= len(usable_photos):
        raise _error("INVALID_COVER_INDEX", "대표 사진을 확인해 주세요.", 422)

    discard_paths = (
        [photo["path"] for photo in photos if photo.get("usable") is False]
        if initial_status in ("draft", "failed")
        else []
    )
    # Removing unusable photos shifts the displayed indexes; the request index refers to the kept list.
    if discard_paths:
        try:
            delete_photos(discard_paths)
        except Exception:
            raise _error("PHOTO_CLEANUP_FAILED", "사용할 수 없는 사진을 정리하지 못했습니다.", 503) from None

    now = datetime.now(timezone.utc)
    cultivation_id = initial_data.get("cultivation_id")
    cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)

    @firestore.transactional
    def save_once(transaction: Any) -> str:
        record_snapshot = record_ref.get(transaction=transaction)
        if not record_snapshot.exists:
            return "not_found"
        current = record_snapshot.to_dict() or {}
        current_status = current.get("status")
        if current_status not in ("draft", "failed", "saved"):
            return "not_savable"
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        if not cultivation_snapshot.exists:
            return "cultivation_not_found"
        cultivation = cultivation_snapshot.to_dict() or {}

        record_query = (
            user_ref.collection("records")
            .where("cultivation_id", "==", cultivation_id)
            .where("status", "==", "saved")
        )
        query_results = list(transaction.get(record_query))
        saved_records = [
            {**(snapshot.to_dict() or {}), "_id": snapshot.id}
            for snapshot in query_results
        ]
        if current_status != "saved" and not any(snapshot.id == rid for snapshot in query_results):
            saved_records.append(
                {
                    **current,
                    "status": "saved",
                    "kind": current.get("kind", "roadmap"),
                    "record_date": current.get("record_date"),
                    "step": request.step if request.step is not None else current.get("step"),
                    "_id": rid,
                }
            )

        next_step = request.step if request.step is not None else current.get("step")
        cleaned_photos = [
            {**photo, "index": index}
            for index, photo in enumerate(
                photo for photo in current.get("photos", []) if photo.get("usable") is not False
            )
        ]
        updates: dict[str, Any] = {
            "status": "saved",
            "final_text": request.final_text,
            "cover_index": request.cover_index,
            "photos": (
                cleaned_photos
                if current_status in ("draft", "failed")
                else current.get("photos", [])
            ),
            "updated_at": now,
            "progress": firestore.DELETE_FIELD,
            "error": firestore.DELETE_FIELD,
            "retake_reason": firestore.DELETE_FIELD,
            "retake_tip": firestore.DELETE_FIELD,
        }
        if current_status != "saved":
            updates["saved_at"] = now
        if request.step is not None:
            updates["step"] = request.step
            updates["stage_source"] = "parent"
        elif next_step is not None and current.get("step") is not None:
            updates["step"] = current["step"]

        # The current record can already be saved and appear in the query; override its contribution.
        replaced = False
        for index, record in enumerate(saved_records):
            if record.get("_id") == rid:
                saved_records[index] = {**record, "status": "saved", "step": next_step}
                replaced = True
        if not replaced and current_status == "saved":
            saved_records.append({**current, "status": "saved", "step": next_step, "_id": rid})
        next_current_step, next_step_dates = _stage_dates(cultivation, saved_records)
        transaction.update(record_ref, updates)
        transaction.update(
            cultivation_ref,
            {"current_step": next_current_step, "step_done_at": next_step_dates},
        )
        return "saved"

    outcome = save_once(client.transaction())
    if outcome == "not_found":
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    if outcome == "not_savable":
        raise _error("RECORD_NOT_SAVABLE", "현재 상태에서는 기록을 저장할 수 없습니다.", 409)
    if outcome == "cultivation_not_found":
        raise _error("CULTIVATION_NOT_FOUND", "재배 정보를 찾을 수 없습니다.", 404)
    return Response(status_code=status.HTTP_200_OK)
