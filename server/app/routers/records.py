import asyncio
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated, Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response, status
from google.cloud import firestore

from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import (
    CreateRecordRequest,
    CreateRecordResponse,
    AnalysisRunRequest,
    RetryRecordRequest,
    RoadmapStep,
    SaveRecordRequest,
)
from app.services.queue import analysis_task_name, enqueue_analyze_record
from app.services.stages import calculate_cultivation_progress
from app.services.storage import delete_photos, object_exists


router = APIRouter(tags=["records"])
KST = ZoneInfo("Asia/Seoul")
STEP_ORDER: tuple[RoadmapStep, ...] = ("plant", "wait", "sprout", "leaf", "harvest")


def _error(code: str, message: str, http_status: int) -> HTTPException:
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


async def _enqueue_record_analysis(uid: str, rid: str, record: dict[str, Any]) -> None:
    instance_id = str(record["record_instance_id"])
    mode = str(record["analysis_mode"])
    run = int(record["analysis_run"])
    try:
        await enqueue_analyze_record(
            {
                "uid": uid,
                "record_id": rid,
                "record_instance_id": instance_id,
                "mode": mode,
                "run": run,
            },
            name=analysis_task_name(uid, rid, instance_id, run, mode),
        )
    except Exception:
        raise _error("TASK_ENQUEUE_FAILED", "분석 작업을 등록하지 못했습니다. 다시 시도해 주세요.", 503) from None


def _ensure_existing_task_identity(uid: str, rid: str) -> dict[str, Any] | None:
    client = get_firestore_client()
    record_ref = client.collection("users").document(uid).collection("records").document(rid)

    @firestore.transactional
    def inspect(transaction: Any) -> dict[str, Any] | None:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return None
        record = snapshot.to_dict() or {}
        if record.get("status") == "analyzing" and not record.get("delete_pending"):
            updates = {}
            if not record.get("record_instance_id"):
                updates["record_instance_id"] = uuid4().hex
            if not record.get("analysis_mode"):
                updates["analysis_mode"] = "full"
            if updates:
                transaction.update(record_ref, updates)
                record.update(updates)
        return record

    return inspect(client.transaction())


def _validate_uploaded_photos(uid: str, record_id: str, uploads: list[Any]) -> list[dict[str, Any]]:
    prefix = f"users/{uid}/records/{record_id}/"
    seen_photo_ids: set[str] = set()
    photos = []
    for index, photo in enumerate(uploads):
        photo_id = photo.photo_id
        if not photo_id or "/" in photo_id or photo_id in seen_photo_ids:
            raise _error("INVALID_PHOTO_PATH", "사진 경로를 확인해 주세요.", 422)
        seen_photo_ids.add(photo_id)
        allowed_paths = {f"{prefix}{photo_id}.jpg", f"{prefix}{photo_id}.png"}
        path = PurePosixPath(photo.path)
        if photo.path not in allowed_paths or path.is_absolute() or ".." in path.parts:
            raise _error("INVALID_PHOTO_PATH", "사진 경로를 확인해 주세요.", 422)
        try:
            uploaded = object_exists(photo.path)
        except Exception:
            raise _error("STORAGE_UNAVAILABLE", "Storage에 연결할 수 없습니다.", 503) from None
        if not uploaded:
            raise _error("PHOTO_NOT_UPLOADED", "Storage에 사진 업로드가 완료되지 않았습니다.", 422)
        photos.append({"index": index, "photo_id": photo_id, "path": photo.path})
    return photos


@router.post("/records", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def create_record(
    request: CreateRecordRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    uid = user["uid"]
    existing = await asyncio.to_thread(_ensure_existing_task_identity, uid, request.record_id)
    if existing is not None:
        if existing.get("delete_pending"):
            raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
        if existing.get("status") == "analyzing":
            await _enqueue_record_analysis(uid, request.record_id, existing)
        return CreateRecordResponse(record_id=request.record_id)

    photos = await asyncio.to_thread(
        _validate_uploaded_photos, uid, request.record_id, request.photos
    )
    client = await asyncio.to_thread(get_firestore_client)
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
            if existing.get("delete_pending"):
                return "deleting"
            if existing.get("status") == "analyzing":
                updates = {}
                if not existing.get("record_instance_id"):
                    updates["record_instance_id"] = uuid4().hex
                if not existing.get("analysis_mode"):
                    updates["analysis_mode"] = "full"
                if updates:
                    transaction.update(record_ref, updates)
                    existing.update(updates)
                result.update(record=existing, record_id=record_ref.id)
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
        record_instance_id = uuid4().hex
        transaction.create(
            record_ref,
            {
                "cultivation_id": cultivation_id,
                "kind": "roadmap",
                "record_date": record_date,
                "status": "analyzing",
                "record_instance_id": record_instance_id,
                "analysis_mode": "full",
                "delete_pending": False,
                "progress": "checking",
                "photos": photos,
                "redraft_count": 0,
                "analysis_run": 1,
                "created_at": now,
                "updated_at": now,
            },
        )
        result.update(
            record={
                "record_instance_id": record_instance_id,
                "analysis_mode": "full",
                "analysis_run": 1,
            },
            record_id=record_ref.id,
        )
        return "created"

    outcome = await asyncio.to_thread(create_once, client.transaction())
    if outcome == "user_not_found":
        raise _error("USER_NOT_FOUND", "사용자 정보를 찾을 수 없습니다.", 404)
    if outcome == "no_active_cultivation":
        raise _error("NO_ACTIVE_CULTIVATION", "진행 중인 재배를 찾을 수 없습니다.", 409)
    if outcome == "invalid_record_date":
        raise _error("INVALID_RECORD_DATE", "기록 날짜는 심은 날부터 오늘까지여야 합니다.", 422)
    if outcome == "deleting":
        raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
    if outcome in ("created", "enqueue_existing"):
        await _enqueue_record_analysis(uid, request.record_id, result["record"])
    return CreateRecordResponse(record_id=request.record_id)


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
    if initial_data.get("delete_pending") is True:
        raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
    if initial_status not in ("draft", "failed", "saved"):
        raise _error("RECORD_NOT_SAVABLE", "현재 상태에서는 기록을 저장할 수 없습니다.", 409)
    if request.step is not None and initial_data.get("kind") == "free":
        raise _error("INVALID_REQUEST", "자유 기록에는 단계를 지정할 수 없습니다.", 422)

    photos = initial_data.get("photos", [])
    usable_photos = [photo for photo in photos if photo.get("usable") is not False]
    if request.cover_index >= len(usable_photos):
        raise _error("INVALID_COVER_INDEX", "대표 사진을 확인해 주세요.", 422)

    # Storage cleanup happens after the Firestore save transaction.
    now = datetime.now(timezone.utc)
    cultivation_id = initial_data.get("cultivation_id")
    cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)
    cleanup_paths: list[str] = []
    cleanup_claim = uuid4().hex

    @firestore.transactional
    def save_once(transaction: Any) -> str:
        nonlocal cleanup_paths
        record_snapshot = record_ref.get(transaction=transaction)
        if not record_snapshot.exists:
            return "not_found"
        current = record_snapshot.to_dict() or {}
        if current.get("delete_pending") is True:
            return "deleting"
        if current.get("photo_cleanup_claim"):
            return "cleanup_in_progress"
        current_photos = current.get("photos", [])
        retained_paths = {
            photo["path"] for photo in current_photos if photo.get("usable") is not False
        }
        cleanup_paths = list(
            dict.fromkeys(
                path for path in [
                    *(current.get("photo_cleanup_pending") or []),
                    *(
                        photo["path"]
                        for photo in current_photos
                        if photo.get("usable") is False
                    ),
                ]
                if path not in retained_paths
            )
        )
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
                photo for photo in current_photos if photo.get("usable") is not False
            )
        ]
        if request.cover_index >= len(cleaned_photos):
            return "invalid_cover_index"
        updates: dict[str, Any] = {
            "status": "saved",
            "final_text": request.final_text,
            "cover_index": request.cover_index,
            "photos": cleaned_photos,
            "photo_cleanup_pending": cleanup_paths or firestore.DELETE_FIELD,
            "photo_cleanup_claim": cleanup_claim if cleanup_paths else firestore.DELETE_FIELD,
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
        progress = calculate_cultivation_progress(cultivation, saved_records)
        transaction.update(record_ref, updates)
        transaction.update(cultivation_ref, progress)
        return "saved"

    outcome = save_once(client.transaction())
    if outcome == "not_found":
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    if outcome == "not_savable":
        raise _error("RECORD_NOT_SAVABLE", "현재 상태에서는 기록을 저장할 수 없습니다.", 409)
    if outcome == "cultivation_not_found":
        raise _error("CULTIVATION_NOT_FOUND", "재배 정보를 찾을 수 없습니다.", 404)
    if outcome == "deleting":
        raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
    if outcome == "cleanup_in_progress":
        raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
    if outcome == "invalid_cover_index":
        raise _error("INVALID_COVER_INDEX", "Select an available cover photo.", 422)
    if cleanup_paths:
        try:
            delete_photos(cleanup_paths)
        except Exception:
            @firestore.transactional
            def release_cleanup(transaction: Any) -> None:
                snapshot = record_ref.get(transaction=transaction)
                if snapshot.exists and (snapshot.to_dict() or {}).get("photo_cleanup_claim") == cleanup_claim:
                    transaction.update(record_ref, {"photo_cleanup_claim": firestore.DELETE_FIELD})
            release_cleanup(client.transaction())
            raise _error(
                "PHOTO_CLEANUP_FAILED",
                "기록은 저장됐지만 사진 정리가 실패했습니다. 저장을 다시 시도해 정리를 재시도해 주세요.",
                503,
            ) from None

        @firestore.transactional
        def clear_cleanup(transaction: Any) -> None:
            snapshot = record_ref.get(transaction=transaction)
            if not snapshot.exists:
                return
            current = snapshot.to_dict() or {}
            if current.get("status") != "saved" or current.get("photo_cleanup_claim") != cleanup_claim:
                return
            pending = current.get("photo_cleanup_pending") or []
            remaining = [path for path in pending if path not in cleanup_paths]
            transaction.update(
                record_ref,
                {
                    "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
                    "photo_cleanup_claim": firestore.DELETE_FIELD,
                    "updated_at": datetime.now(timezone.utc),
                },
            )

        clear_cleanup(client.transaction())
    return Response(status_code=status.HTTP_200_OK)


def _start_analysis(
    uid: str,
    rid: str,
    expected_run: int,
    mode: str,
    replacement_uploads: list[Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    client = get_firestore_client()
    record_ref = client.collection("users").document(uid).collection("records").document(rid)
    replacement_photos = (
        _validate_uploaded_photos(uid, rid, replacement_uploads)
        if replacement_uploads is not None
        else None
    )
    now = datetime.now(timezone.utc)

    @firestore.transactional
    def start(transaction: Any) -> tuple[dict[str, Any], bool]:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
        record = snapshot.to_dict() or {}
        current_run = int(record.get("analysis_run", 0))
        if record.get("photo_cleanup_claim"):
            raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
        if current_run > expected_run:
            return record, record.get("status") == "analyzing"
        if current_run != expected_run:
            raise _error("RUN_CONFLICT", "Record has changed. Refresh and try again.", 409)
        if record.get("delete_pending") is True:
            raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)

        record_status = record.get("status")
        if mode == "retry":
            updated_at = record.get("updated_at")
            if isinstance(updated_at, datetime) and updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            stale = (
                record_status == "analyzing"
                and isinstance(updated_at, datetime)
                and (now - updated_at).total_seconds() > 300
            )
            if record_status not in {"failed", "needs_retake"} and not stale:
                raise _error("INVALID_STATE", "실패하거나 재촬영이 필요한 기록만 다시 분석할 수 있습니다.", 409)
            if record_status == "needs_retake" and replacement_photos is None:
                raise _error("PHOTOS_REQUIRED", "다시 찍은 사진을 먼저 업로드해 주세요.", 422)
        elif mode == "free":
            if record_status != "needs_retake" or record.get("retake_reason") != "IRRELEVANT":
                raise _error("INVALID_STATE", "사진 관련성 때문에 재촬영이 필요한 경우에만 자유 기록으로 저장할 수 있습니다.", 409)
        elif mode == "redraft":
            if record_status != "draft" or int(record.get("redraft_count", 0)) >= 3:
                raise _error("INVALID_STATE", "초안 상태이고 다시 쓰기 횟수가 남은 기록만 다시 작성할 수 있습니다.", 409)

        old_paths = (
            [photo["path"] for photo in record.get("photos", [])]
            if replacement_photos is not None
            else []
        )
        new_paths = {photo["path"] for photo in replacement_photos or []}
        cleanup_paths = list(
            dict.fromkeys(
                path
                for path in [*(record.get("photo_cleanup_pending") or []), *old_paths]
                if path not in new_paths
            )
        )
        next_run = current_run + 1
        record_instance_id = str(record.get("record_instance_id") or uuid4().hex)
        task_mode = "full" if mode == "retry" else mode
        updates: dict[str, Any] = {
            "status": "analyzing",
            "progress": "writing" if mode == "redraft" else "checking",
            "analysis_run": next_run,
            "record_instance_id": record_instance_id,
            "analysis_mode": task_mode,
            "delete_pending": False,
            "photo_cleanup_pending": cleanup_paths or firestore.DELETE_FIELD,
            "error": firestore.DELETE_FIELD,
            "retake_reason": firestore.DELETE_FIELD,
            "retake_tip": firestore.DELETE_FIELD,
        }
        if mode != "redraft":
            updates["analysis"] = firestore.DELETE_FIELD
        if replacement_photos is not None:
            updates["photos"] = replacement_photos
        if mode == "free":
            updates["kind"] = "free"
        elif mode == "retry":
            updates["kind"] = "roadmap"
        transaction.update(record_ref, {**updates, "updated_at": now})
        for key, value in updates.items():
            if value is firestore.DELETE_FIELD:
                record.pop(key, None)
            else:
                record[key] = value
        record["analysis_run"] = next_run
        record["record_instance_id"] = record_instance_id
        record["analysis_mode"] = task_mode
        record["updated_at"] = now
        return record, True

    return start(client.transaction())


def _delete_and_clear_pending_photos(
    uid: str, rid: str, record_instance_id: str, paths: list[str]
) -> None:
    client = get_firestore_client()
    record_ref = client.collection("users").document(uid).collection("records").document(rid)
    claim_id = uuid4().hex
    expected_run: int | None = None
    expected_mode: str | None = None
    claimed_paths: list[str] = []

    @firestore.transactional
    def claim_cleanup(transaction: Any) -> tuple[int | None, str | None, list[str]]:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return None, None, []
        current = snapshot.to_dict() or {}
        if (
            current.get("record_instance_id") != record_instance_id
            or current.get("status") != "analyzing"
            or current.get("delete_pending") is True
        ):
            return None, None, []
        if current.get("photo_cleanup_claim"):
            raise RuntimeError("photo cleanup already claimed")
        pending = list(current.get("photo_cleanup_pending") or [])
        referenced = {photo.get("path") for photo in current.get("photos", [])}
        safe_paths = [path for path in paths if path in pending and path not in referenced]
        still_referenced = [path for path in paths if path in pending and path in referenced]
        remaining = [path for path in pending if path not in still_referenced]
        transaction.update(record_ref, {
            "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
            "photo_cleanup_claim": claim_id if safe_paths else firestore.DELETE_FIELD,
        })
        return int(current.get("analysis_run", 0)), str(current.get("analysis_mode", "")), safe_paths

    expected_run, expected_mode, claimed_paths = claim_cleanup(client.transaction())
    if not claimed_paths:
        return
    try:
        delete_photos(claimed_paths)
    except Exception:
        @firestore.transactional
        def release_claim(transaction: Any) -> None:
            snapshot = record_ref.get(transaction=transaction)
            if not snapshot.exists:
                return
            current = snapshot.to_dict() or {}
            if (
                current.get("record_instance_id") == record_instance_id
                and current.get("analysis_run") == expected_run
                and current.get("analysis_mode") == expected_mode
                and current.get("photo_cleanup_claim") == claim_id
            ):
                transaction.update(record_ref, {"photo_cleanup_claim": firestore.DELETE_FIELD})
        release_claim(client.transaction())
        raise

    @firestore.transactional
    def clear_pending(transaction: Any) -> None:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return
        current = snapshot.to_dict() or {}
        if (
            current.get("record_instance_id") != record_instance_id
            or current.get("analysis_run") != expected_run
            or current.get("analysis_mode") != expected_mode
            or current.get("photo_cleanup_claim") != claim_id
        ):
            return
        pending = current.get("photo_cleanup_pending") or []
        remaining = [path for path in pending if path not in claimed_paths]
        transaction.update(
            record_ref,
            {
                "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
                "photo_cleanup_claim": firestore.DELETE_FIELD,
                "updated_at": datetime.now(timezone.utc),
            },
        )

    clear_pending(client.transaction())


async def _resume_analysis(
    uid: str,
    rid: str,
    record: dict[str, Any],
    should_enqueue: bool,
) -> CreateRecordResponse:
    cleanup_paths = record.get("photo_cleanup_pending") or []
    if cleanup_paths:
        try:
            await asyncio.to_thread(
                _delete_and_clear_pending_photos,
                uid,
                rid,
                str(record["record_instance_id"]),
                cleanup_paths,
            )
        except Exception:
            raise _error(
                "PHOTO_CLEANUP_FAILED",
                "Photo cleanup did not finish. Retry this request to continue it.",
                503,
            ) from None
    if should_enqueue:
        await _enqueue_record_analysis(uid, rid, record)
    return CreateRecordResponse(record_id=rid)


@router.post("/records/{rid}/retry", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def retry_record(
    rid: str,
    request: RetryRecordRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    record, should_enqueue = await asyncio.to_thread(
        _start_analysis, user["uid"], rid, request.expected_run, "retry", request.photos
    )
    return await _resume_analysis(user["uid"], rid, record, should_enqueue)


@router.post("/records/{rid}/free", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def save_as_free_record(
    rid: str,
    request: AnalysisRunRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    record, should_enqueue = await asyncio.to_thread(
        _start_analysis, user["uid"], rid, request.expected_run, "free"
    )
    return await _resume_analysis(user["uid"], rid, record, should_enqueue)


@router.post("/records/{rid}/redraft", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def redraft_record(
    rid: str,
    request: AnalysisRunRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    record, should_enqueue = await asyncio.to_thread(
        _start_analysis, user["uid"], rid, request.expected_run, "redraft"
    )
    return await _resume_analysis(user["uid"], rid, record, should_enqueue)


@router.delete("/records/{rid}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_record(
    rid: str,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> Response:
    client = get_firestore_client()
    user_ref = client.collection("users").document(user["uid"])
    record_ref = user_ref.collection("records").document(rid)
    deletion_claim = uuid4().hex
    initial_snapshot = record_ref.get()
    if not initial_snapshot.exists:
        raise _error("RECORD_NOT_FOUND", "Record not found.", 404)
    expected_instance_id = str((initial_snapshot.to_dict() or {}).get("record_instance_id") or uuid4().hex)

    @firestore.transactional
    def claim_deletion(transaction: Any) -> dict[str, Any] | None:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return None
        record = snapshot.to_dict() or {}
        if record.get("record_instance_id") not in (None, expected_instance_id):
            raise _error("RECORD_CHANGED", "Record changed. Refresh and try again.", 409)
        if record.get("photo_cleanup_claim"):
            raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
        if record.get("delete_claim"):
            raise _error("RECORD_DELETE_IN_PROGRESS", "Record deletion is in progress.", 409)
        transaction.update(
            record_ref,
            {
                "record_instance_id": expected_instance_id,
                "delete_pending": True,
                "delete_claim": deletion_claim,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        record["record_instance_id"] = expected_instance_id
        record["delete_pending"] = True
        record["delete_claim"] = deletion_claim
        return record

    record = claim_deletion(client.transaction())
    if record is None:
        raise _error("RECORD_NOT_FOUND", "Record not found.", 404)

    paths = [photo["path"] for photo in record.get("photos", [])]
    paths.extend(record.get("photo_cleanup_pending") or [])
    try:
        delete_photos(list(dict.fromkeys(paths)))
    except Exception:
        @firestore.transactional
        def release_delete_claim(transaction: Any) -> None:
            snapshot = record_ref.get(transaction=transaction)
            if not snapshot.exists:
                return
            current = snapshot.to_dict() or {}
            if current.get("delete_claim") == deletion_claim:
                transaction.update(record_ref, {"delete_claim": firestore.DELETE_FIELD})
        release_delete_claim(client.transaction())
        raise _error("PHOTO_CLEANUP_FAILED", "Photo cleanup failed; retry record deletion.", 503) from None

    @firestore.transactional
    def finalize_deletion(transaction: Any) -> str:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return "deleted"
        current = snapshot.to_dict() or {}
        if (
            current.get("delete_pending") is not True
            or current.get("record_instance_id") != expected_instance_id
            or current.get("delete_claim") != deletion_claim
        ):
            return "not_claimed"

        cultivation_id = current.get("cultivation_id")
        cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        progress = None
        if cultivation_snapshot.exists:
            cultivation = cultivation_snapshot.to_dict() or {}
            saved_query = (
                user_ref.collection("records")
                .where("cultivation_id", "==", cultivation_id)
                .where("status", "==", "saved")
            )
            saved_snapshots = list(transaction.get(saved_query))
            remaining_records = [
                {**(item.to_dict() or {}), "_id": item.id}
                for item in saved_snapshots
                if item.id != rid
            ]
            progress = calculate_cultivation_progress(cultivation, remaining_records)

        transaction.delete(record_ref)
        if progress is not None:
            transaction.update(cultivation_ref, progress)
        return "deleted"

    result = finalize_deletion(client.transaction())
    if result == "not_claimed":
        raise _error("RECORD_DELETE_CONFLICT", "Record changed while deletion was in progress.", 409)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
