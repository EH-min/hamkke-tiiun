import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Annotated, Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import (
    CreateRecordRequest,
    CreateRecordResponse,
    AnalysisRunRequest,
    RecordStatus,
    RetryRecordRequest,
    RoadmapStep,
    SaveRecordRequest,
)
from app.services.care import refresh_plan_best_effort
from app.services.queue import analysis_task_name, enqueue_analyze_record
from app.services.stages import calculate_cultivation_progress
from app.services.storage import delete_photos, object_generation
from app.services import timing


router = APIRouter(tags=["records"])
KST = ZoneInfo("Asia/Seoul")
STEP_ORDER: tuple[RoadmapStep, ...] = ("plant", "wait", "sprout", "leaf", "harvest")
CLAIM_LEASE = timedelta(minutes=5)
END_CLEANUP_RECORD_LIMIT = 25
END_CLEANUP_CULTIVATION_LIMIT = 5
UNSAVED_RECORD_STATUSES = ("analyzing", "needs_retake", "draft", "failed")


def _error(code: str, message: str, http_status: int) -> HTTPException:
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _reject_ended_cultivation(transaction: Any, user_ref: Any, record: dict[str, Any]) -> None:
    if record.get("status") == "saved" or not record.get("cultivation_id"):
        return
    cultivation = user_ref.collection("cultivations").document(record["cultivation_id"])
    if (cultivation.get(transaction=transaction).to_dict() or {}).get("status") == "ended":
        raise _error("CULTIVATION_ENDED", "종료된 재배의 미저장 기록은 처리할 수 없어요.", 409)


def _claim_is_active(record: dict[str, Any], claim_key: str, now: datetime) -> bool:
    if not record.get(claim_key):
        return False
    expires_at = record.get(f"{claim_key}_until")
    return isinstance(expires_at, datetime) and expires_at > now


def _photo_ref(photo: dict[str, Any] | str) -> dict[str, str]:
    if isinstance(photo, str):
        return {"path": photo, "generation": ""}
    return {"path": str(photo["path"]), "generation": str(photo.get("generation") or "")}


def _same_photo_ref(left: dict[str, str], right: dict[str, str]) -> bool:
    return left["path"] == right["path"] and left["generation"] == right["generation"]


def _unique_photo_refs(items: list[dict[str, str] | str]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        photo = _photo_ref(item)
        key = (photo["path"], photo["generation"])
        if key not in seen:
            seen.add(key)
            result.append(photo)
    return result


def _invalidate_album_in_transaction(
    transaction: Any,
    user_ref: Any,
    cultivation_id: str | None,
    record_id: str | None = None,
    photo_paths: set[str] | None = None,
) -> None:
    if not cultivation_id:
        return
    album_ref = user_ref.collection("albums").document(cultivation_id)
    snapshot = album_ref.get(transaction=transaction)
    if not snapshot.exists:
        return
    album = snapshot.to_dict() or {}

    # 완성된 앨범: 지운 기록과 그 사진 참조만 뺀다. 날짜와 글은 그대로 둔다 (02-ux S11)
    if album.get("status") == "done" and record_id:
        paths = photo_paths or set()
        chapters = []
        for chapter in album.get("chapters", []):
            chapter = {**chapter, "record_ids": [i for i in chapter.get("record_ids", []) if i != record_id]}
            for key in ("child_photo", "plant_photo"):
                if chapter.get(key) in paths:
                    chapter.pop(key)
            chapters.append(chapter)
        updates: dict[str, Any] = {
            "chapters": chapters,
            "plant_sequence": [p for p in (album.get("plant_sequence") or []) if p not in paths],
        }
        for key in ("cover_child", "cover_plant"):
            cover = album.get(key) or {}
            first, last = cover.get("first"), cover.get("last")
            if first not in paths and last not in paths:
                continue
            remaining = [p for p in (first, last) if p and p not in paths]
            if key == "cover_plant" and not remaining:
                remaining = updates["plant_sequence"][:1] + updates["plant_sequence"][-1:]
            if remaining:
                updates[key] = {"first": remaining[0], "last": remaining[-1]}
            else:
                updates[key] = firestore.DELETE_FIELD
        transaction.update(album_ref, updates)
        return

    # 만드는 중인 앨범: 지금처럼 무효로 만들어 다시 만들게 한다
    transaction.update(album_ref, {
        "status": "failed",
        "build_id": uuid4().hex,
        "dispatch_status": firestore.DELETE_FIELD,
        "dispatch_lease_until": firestore.DELETE_FIELD,
        "chapters": [],
        "cover_child": firestore.DELETE_FIELD,
        "cover_plant": firestore.DELETE_FIELD,
        "plant_sequence": firestore.DELETE_FIELD,
        "done_at": firestore.DELETE_FIELD,
    })


def _require_consent(uid: str) -> None:
    user_ref = get_firestore_client().collection("users").document(uid)
    snapshot = user_ref.get()
    if not snapshot.exists:
        raise _error("USER_NOT_FOUND", "사용자 정보를 찾을 수 없습니다.", 404)
    if not (snapshot.to_dict() or {}).get("consent_at"):
        raise _error("CONSENT_REQUIRED", "보호자 동의 후 사진 분석을 시작할 수 있습니다.", 403)


async def _enqueue_record_analysis(uid: str, rid: str, record: dict[str, Any]) -> None:
    instance_id = str(record["record_instance_id"])
    mode = str(record["analysis_mode"])
    run = int(record["analysis_run"])
    timing.set_attr(mode=mode)
    timing.set_trace_id(timing.trace_id_for(instance_id, run, mode))
    try:
        with timing.span("enqueue"):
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
    user_ref = client.collection("users").document(uid)
    record_ref = user_ref.collection("records").document(rid)

    @firestore.transactional
    def inspect(transaction: Any) -> dict[str, Any] | None:
        snapshot = record_ref.get(transaction=transaction)
        if not snapshot.exists:
            return None
        record = snapshot.to_dict() or {}
        _reject_ended_cultivation(transaction, user_ref, record)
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
            with timing.span("storage_metadata", index=index):
                generation = object_generation(photo.path)
        except Exception:
            raise _error("STORAGE_UNAVAILABLE", "Storage에 연결할 수 없습니다.", 503) from None
        if generation is None:
            raise _error("PHOTO_NOT_UPLOADED", "Storage에 사진 업로드가 완료되지 않았습니다.", 422)
        photos.append({"index": index, "photo_id": photo_id, "path": photo.path, "generation": generation})
    return photos


@router.post("/records", status_code=status.HTTP_202_ACCEPTED, response_model=CreateRecordResponse)
async def create_record(
    request: CreateRecordRequest,
    # 계측(DIARY_TIMING_LOG)용. 인증 의존성보다 먼저 선언해야 인증·요청 검증 시간을 잴 수 있다.
    started_ns: Annotated[int | None, Depends(timing.request_started)],
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CreateRecordResponse:
    with timing.trace("api_create_record", started_ns=started_ns, photo_count=len(request.photos)):
        response = await _create_record(request, user["uid"])
        timing.set_result("accepted", only_if_unset=True)
        return response


async def _create_record(request: CreateRecordRequest, uid: str) -> CreateRecordResponse:
    with timing.span("consent"):
        await asyncio.to_thread(_require_consent, uid)
    with timing.span("ensure_existing"):
        existing = await asyncio.to_thread(_ensure_existing_task_identity, uid, request.record_id)
    if existing is not None:
        if existing.get("delete_pending"):
            raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
        if existing.get("status") == "analyzing":
            timing.set_attr(outcome="resume")
            return await _resume_analysis(uid, request.record_id, existing, True)
        timing.set_attr(outcome="already_exists")
        return CreateRecordResponse(record_id=request.record_id)

    with timing.span("validate_photos", photo_count=len(request.photos)):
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
            _reject_ended_cultivation(transaction, user_ref, existing)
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
        if not user_data.get("consent_at"):
            return "consent_required"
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

    with timing.span("create_tx"):
        outcome = await asyncio.to_thread(create_once, client.transaction())
    timing.set_attr(outcome=outcome)
    if outcome == "user_not_found":
        raise _error("USER_NOT_FOUND", "사용자 정보를 찾을 수 없습니다.", 404)
    if outcome == "consent_required":
        raise _error("CONSENT_REQUIRED", "보호자 동의 후 사진 분석을 시작할 수 있습니다.", 403)
    if outcome == "no_active_cultivation":
        raise _error("NO_ACTIVE_CULTIVATION", "진행 중인 재배를 찾을 수 없습니다.", 409)
    if outcome == "invalid_record_date":
        raise _error("INVALID_RECORD_DATE", "기록 날짜는 심은 날부터 오늘까지여야 합니다.", 422)
    if outcome == "deleting":
        raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
    if outcome == "enqueue_existing":
        return await _resume_analysis(uid, request.record_id, result["record"], True)
    if outcome == "created":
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
    initial_run = int(initial_data.get("analysis_run", 0))
    initial_instance_id = initial_data.get("record_instance_id")
    if not initial_instance_id:
        raise _error("RECORD_CHANGED", "기록 버전을 확인할 수 없습니다. 새로고침 후 다시 시도해 주세요.", 409)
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
    cleanup_paths: list[dict[str, str]] = []
    cleanup_claim = uuid4().hex

    @firestore.transactional
    def save_once(transaction: Any) -> str:
        nonlocal cleanup_paths
        record_snapshot = record_ref.get(transaction=transaction)
        if not record_snapshot.exists:
            return "not_found"
        current = record_snapshot.to_dict() or {}
        if (
            current.get("record_instance_id") != initial_instance_id
            or int(current.get("analysis_run", 0)) != initial_run
            or current.get("cultivation_id") != initial_data.get("cultivation_id")
        ):
            return "record_changed"
        if current.get("delete_pending") is True:
            return "deleting"
        if _claim_is_active(current, "photo_cleanup_claim", now):
            return "cleanup_in_progress"
        current_photos = current.get("photos", [])
        retained = {
            (str(photo["path"]), str(photo.get("generation") or ""))
            for photo in current_photos if photo.get("usable") is not False
        }
        pending_cleanup = _unique_photo_refs(current.get("photo_cleanup_pending") or [])
        if any(
            (photo["path"], photo["generation"]) in retained
            or (not photo["generation"] and any(path == photo["path"] for path, _ in retained))
            for photo in pending_cleanup
        ):
            return "photo_generation_pending"
        candidates = _unique_photo_refs([
            *pending_cleanup,
            *(photo for photo in current_photos if photo.get("usable") is False),
        ])
        cleanup_paths = [
            photo for photo in candidates
            if (photo["path"], photo["generation"]) not in retained
        ]
        current_status = current.get("status")
        if current_status not in ("draft", "failed", "saved"):
            return "not_savable"
        cultivation_snapshot = cultivation_ref.get(transaction=transaction)
        if not cultivation_snapshot.exists:
            return "cultivation_not_found"
        cultivation = cultivation_snapshot.to_dict() or {}
        if current_status != "saved" and cultivation.get("status") == "ended":
            raise _error("CULTIVATION_ENDED", "종료된 재배의 미저장 기록은 처리할 수 없어요.", 409)
        stale_album_ref = None
        if current_status == "saved" and cultivation.get("status") == "done":
            album_ref = user_ref.collection("albums").document(cultivation_id)
            album = album_ref.get(transaction=transaction).to_dict() or {}
            if album.get("status") == "building":
                lease_until = album.get("dispatch_lease_until")
                if isinstance(lease_until, datetime) and lease_until > now:
                    return "album_building"
                stale_album_ref = album_ref  # 기한이 지났거나 없음: 기존 작업을 무효화한다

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
        cleaned_photos = []
        retained_photo_indexes: dict[int, int] = {}
        for source_index, photo in enumerate(current_photos):
            if photo.get("usable") is False:
                continue
            old_index = int(photo.get("index", source_index))
            retained_photo_indexes[old_index] = len(cleaned_photos)
            cleaned_photos.append({**photo, "index": len(cleaned_photos)})
        if request.cover_index >= len(cleaned_photos):
            return "invalid_cover_index"
        updates: dict[str, Any] = {
            "status": "saved",
            "final_text": request.final_text,
            "cover_index": request.cover_index,
            "photos": cleaned_photos,
            "photo_cleanup_pending": cleanup_paths or firestore.DELETE_FIELD,
            "photo_cleanup_claim": cleanup_claim if cleanup_paths else firestore.DELETE_FIELD,
            "photo_cleanup_claim_until": now + CLAIM_LEASE if cleanup_paths else firestore.DELETE_FIELD,
            "updated_at": now,
            "progress": firestore.DELETE_FIELD,
            "error": firestore.DELETE_FIELD,
            "retake_reason": firestore.DELETE_FIELD,
            "retake_tip": firestore.DELETE_FIELD,
        }
        current_change = current.get("change")
        if isinstance(current_change, dict):
            saved_index = retained_photo_indexes.get(current_change.get("photo_index"))
            if saved_index is None:
                updates["change"] = firestore.DELETE_FIELD
            else:
                updates["change"] = {**current_change, "photo_index": saved_index}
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
        if stale_album_ref is not None:
            transaction.update(stale_album_ref, {
                "status": "failed",
                "build_id": uuid4().hex,
                "dispatch_status": firestore.DELETE_FIELD,
                "dispatch_lease_until": firestore.DELETE_FIELD,
            })
        transaction.update(record_ref, updates)
        transaction.update(cultivation_ref, progress)
        return "saved"

    outcome = save_once(client.transaction())
    if outcome == "not_found":
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    if outcome == "record_changed":
        raise _error("RECORD_CHANGED", "기록이 변경되었습니다. 새로고침 후 다시 시도해 주세요.", 409)
    if outcome == "not_savable":
        raise _error("RECORD_NOT_SAVABLE", "현재 상태에서는 기록을 저장할 수 없습니다.", 409)
    if outcome == "cultivation_not_found":
        raise _error("CULTIVATION_NOT_FOUND", "재배 정보를 찾을 수 없습니다.", 404)
    if outcome == "deleting":
        raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
    if outcome == "cleanup_in_progress":
        raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
    if outcome == "photo_generation_pending":
        raise _error("PHOTO_GENERATION_PENDING", "정리 대기 중인 사진이 현재 기록에 포함되어 있습니다. 사진을 다시 확인해 주세요.", 409)
    if outcome == "invalid_cover_index":
        raise _error("INVALID_COVER_INDEX", "Select an available cover photo.", 422)
    if outcome == "album_building":
        raise _error("ALBUM_BUILDING", "앨범을 만드는 중이에요. 잠시 뒤 다시 저장해 주세요.", 409)
    refresh_plan_best_effort(user["uid"], cultivation_id, "record_saved")
    if cleanup_paths:
        try:
            delete_photos(cleanup_paths)
        except Exception:
            @firestore.transactional
            def release_cleanup(transaction: Any) -> None:
                snapshot = record_ref.get(transaction=transaction)
                if snapshot.exists and (snapshot.to_dict() or {}).get("photo_cleanup_claim") == cleanup_claim:
                    transaction.update(record_ref, {
                        "photo_cleanup_claim": firestore.DELETE_FIELD,
                        "photo_cleanup_claim_until": firestore.DELETE_FIELD,
                    })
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
            remaining = [
                item for item in pending
                if not any(_same_photo_ref(_photo_ref(item), cleared) for cleared in cleanup_paths)
            ]
            transaction.update(
                record_ref,
                {
                    "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
                    "photo_cleanup_claim": firestore.DELETE_FIELD,
                    "photo_cleanup_claim_until": firestore.DELETE_FIELD,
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
    _require_consent(uid)
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    record_ref = user_ref.collection("records").document(rid)
    preflight = record_ref.get()
    if not preflight.exists:
        raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
    preflight_record = preflight.to_dict() or {}
    if int(preflight_record.get("analysis_run", 0)) > expected_run:
        @firestore.transactional
        def replay_accepted(transaction: Any) -> tuple[dict[str, Any], bool] | None:
            snapshot = record_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise _error("RECORD_NOT_FOUND", "기록을 찾을 수 없습니다.", 404)
            current = snapshot.to_dict() or {}
            _reject_ended_cultivation(transaction, user_ref, current)
            if current.get("record_instance_id") != preflight_record.get("record_instance_id"):
                raise _error("RECORD_CHANGED", "기록이 변경되었습니다. 새로고침 후 다시 시도해 주세요.", 409)
            if int(current.get("analysis_run", 0)) <= expected_run:
                return None
            if current.get("delete_pending") is True:
                raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
            return current, current.get("status") == "analyzing"

        replay = replay_accepted(client.transaction())
        if replay is not None:
            return replay
    if (
        mode == "retry"
        and replacement_uploads is not None
        and preflight_record.get("analysis_mode") == "redraft"
        and preflight_record.get("status") in {"failed", "analyzing"}
    ):
        raise _error("INVALID_REQUEST", "초안 다시 쓰기 재시도에는 사진 교체를 지정할 수 없습니다.", 422)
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
        _reject_ended_cultivation(transaction, user_ref, record)
        current_run = int(record.get("analysis_run", 0))
        if record.get("record_instance_id") != preflight_record.get("record_instance_id"):
            raise _error("RECORD_CHANGED", "기록이 변경되었습니다. 새로고침 후 다시 시도해 주세요.", 409)
        if current_run > expected_run:
            if record.get("delete_pending") is True:
                raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)
            return record, record.get("status") == "analyzing"
        if _claim_is_active(record, "photo_cleanup_claim", now):
            raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
        if current_run != expected_run:
            raise _error("RUN_CONFLICT", "Record has changed. Refresh and try again.", 409)
        if record.get("delete_pending") is True:
            raise _error("RECORD_DELETING", "Record deletion is in progress.", 409)

        record_status = record.get("status")
        stale_operation = record.get("analysis_mode") if record_status == "analyzing" else None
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
            if stale and stale_operation == "redraft" and replacement_photos is not None:
                raise _error("INVALID_REQUEST", "초안 다시 쓰기 복구에는 사진 교체를 지정할 수 없습니다.", 422)
            if (
                record_status == "failed"
                and record.get("analysis_mode") == "redraft"
                and replacement_photos is not None
            ):
                raise _error("INVALID_REQUEST", "초안 다시 쓰기 재시도에는 사진 교체를 지정할 수 없습니다.", 422)
        elif mode == "free":
            if record_status != "needs_retake" or record.get("retake_reason") != "IRRELEVANT":
                raise _error("INVALID_STATE", "사진 관련성 때문에 재촬영이 필요한 경우에만 자유 기록으로 저장할 수 있습니다.", 409)
        elif mode == "redraft":
            if record_status != "draft" or int(record.get("redraft_count", 0)) >= 3:
                raise _error("INVALID_STATE", "초안 상태이고 다시 쓰기 횟수가 남은 기록만 다시 작성할 수 있습니다.", 409)

        old_paths = (
            [_photo_ref(photo) for photo in record.get("photos", [])]
            if replacement_photos is not None
            else []
        )
        new_refs = {
            (photo["path"], photo["generation"])
            for photo in replacement_photos or []
        }
        new_paths = {path for path, _ in new_refs}
        pending_refs = {
            (_photo_ref(item)["path"], _photo_ref(item)["generation"])
            for item in record.get("photo_cleanup_pending", [])
        }
        if pending_refs & new_refs or any(
            not generation and path in new_paths for path, generation in pending_refs
        ):
            raise _error(
                "PHOTO_GENERATION_PENDING",
                "이 사진은 정리 대기 중입니다. 다른 사진 경로로 다시 업로드해 주세요.",
                409,
            )
        cleanup_paths = [
            photo for photo in _unique_photo_refs([
                *(record.get("photo_cleanup_pending") or []), *old_paths,
            ])
            if (photo["path"], photo["generation"]) not in new_refs
            and not (not photo["generation"] and photo["path"] in new_paths)
        ]
        next_run = current_run + 1
        record_instance_id = str(record.get("record_instance_id") or uuid4().hex)
        if mode != "retry":
            task_mode = mode
        elif stale and stale_operation in {"free", "redraft", "full"}:
            task_mode = str(stale_operation)
        elif record_status == "failed" and record.get("analysis_mode") in {"free", "redraft"}:
            task_mode = str(record["analysis_mode"])
        else:
            task_mode = "full"
        updates: dict[str, Any] = {
            "status": "analyzing",
            "progress": "writing" if task_mode == "redraft" else "checking",
            "analysis_run": next_run,
            "record_instance_id": record_instance_id,
            "analysis_mode": task_mode,
            "delete_pending": False,
            "photo_cleanup_pending": cleanup_paths or firestore.DELETE_FIELD,
            "photo_cleanup_claim": firestore.DELETE_FIELD,
            "photo_cleanup_claim_until": firestore.DELETE_FIELD,
            "error": firestore.DELETE_FIELD,
            "retake_reason": firestore.DELETE_FIELD,
            "retake_tip": firestore.DELETE_FIELD,
        }
        if task_mode != "redraft":
            updates["analysis"] = firestore.DELETE_FIELD
        if replacement_photos is not None:
            updates["photos"] = replacement_photos
        if task_mode == "free":
            updates["kind"] = "free"
        elif mode == "retry" and task_mode == "full":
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
    uid: str, rid: str, record_instance_id: str, paths: list[dict[str, str]]
) -> None:
    client = get_firestore_client()
    record_ref = client.collection("users").document(uid).collection("records").document(rid)
    claim_id = uuid4().hex
    expected_run: int | None = None
    expected_mode: str | None = None
    claimed_paths: list[dict[str, str]] = []

    @firestore.transactional
    def claim_cleanup(
        transaction: Any,
    ) -> tuple[int | None, str | None, list[dict[str, str]]]:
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
        now = datetime.now(timezone.utc)
        if _claim_is_active(current, "photo_cleanup_claim", now):
            raise RuntimeError("photo cleanup already claimed")
        pending = list(current.get("photo_cleanup_pending") or [])
        pending_refs = _unique_photo_refs(pending)
        referenced = [
            (str(photo.get("path", "")), str(photo.get("generation") or ""))
            for photo in current.get("photos", [])
        ]
        def is_referenced(photo: dict[str, str]) -> bool:
            return any(
                path == photo["path"]
                and (not photo["generation"] or generation == photo["generation"])
                for path, generation in referenced
            )
        safe_paths = [
            _photo_ref(item) for item in paths
            if any(_same_photo_ref(_photo_ref(item), entry) for entry in pending_refs)
            and not is_referenced(_photo_ref(item))
        ]
        still_referenced = [item for item in paths if is_referenced(_photo_ref(item))]
        remaining = [
            item for item in pending
            if not any(_same_photo_ref(_photo_ref(item), _photo_ref(done)) for done in still_referenced)
        ]
        transaction.update(record_ref, {
            "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
            "photo_cleanup_claim": claim_id if safe_paths else firestore.DELETE_FIELD,
            "photo_cleanup_claim_until": now + CLAIM_LEASE if safe_paths else firestore.DELETE_FIELD,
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
                transaction.update(record_ref, {
                    "photo_cleanup_claim": firestore.DELETE_FIELD,
                    "photo_cleanup_claim_until": firestore.DELETE_FIELD,
                })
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
        remaining = [
            item for item in pending
            if not any(_same_photo_ref(_photo_ref(item), done) for done in claimed_paths)
        ]
        transaction.update(
            record_ref,
            {
                "photo_cleanup_pending": remaining or firestore.DELETE_FIELD,
                "photo_cleanup_claim": firestore.DELETE_FIELD,
                "photo_cleanup_claim_until": firestore.DELETE_FIELD,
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
    if not should_enqueue:
        return CreateRecordResponse(record_id=rid)
    if _claim_is_active(record, "photo_cleanup_claim", datetime.now(timezone.utc)):
        return CreateRecordResponse(record_id=rid)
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
    # 사용자가 삭제를 확인한 시점의 기록 내용. 주면 삭제를 선점하는 같은 트랜잭션에서 비교해, 다르면 409 RECORD_CHANGED로 거절한다.
    # (앱의 확인과 이 요청 사이에 다른 기기에서 저장하거나 사진을 다시 올린 기록을 안내와 다르게 지우지 않기 위해서다.) 모두 생략하면 기존 동작과 같다.
    # expected_status는 여러 번 줄 수 있다(허용하는 상태). 기록의 지금 상태가 이 안에 없으면 거절한다.
    expected_status: Annotated[list[RecordStatus] | None, Query()] = None,
    expected_run: Annotated[int | None, Query(ge=0)] = None,
    # 확인한 기록의 record_instance_id. 같은 rid로 지우고 다시 만든 기록을 지우지 않기 위해서다. 빈 문자열은 "확인할 때 인스턴스 값이 없었다"는 뜻이다(옛 기록).
    expected_instance: Annotated[str | None, Query(max_length=64)] = None,
    confirmed_diary: Annotated[bool, Query()] = True,
) -> Response:
    cultivation_id = _delete_record(
        user["uid"],
        rid,
        expected_status=expected_status,
        expected_run=expected_run,
        expected_instance=expected_instance,
        confirmed_diary=confirmed_diary,
    )
    refresh_plan_best_effort(user["uid"], cultivation_id, "record_deleted")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _delete_record(
    uid: str,
    rid: str,
    ended_cultivation_id: str | None = None,
    *,
    # 사용자가 삭제를 확인한 시점의 기록 내용(delete_record의 query와 같다). 재배 종료 정리처럼 확인 없이 지우는 경로는 모두 생략한다.
    expected_status: list[str] | None = None,
    expected_run: int | None = None,
    expected_instance: str | None = None,
    confirmed_diary: bool = True,
) -> str | None:
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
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
        if ended_cultivation_id is not None and (
            record.get("cultivation_id") != ended_cultivation_id or record.get("status") == "saved"
        ):
            return None
        if record.get("record_instance_id") not in (None, expected_instance_id):
            raise _error("RECORD_CHANGED", "Record changed. Refresh and try again.", 409)
        now = datetime.now(timezone.utc)
        if _claim_is_active(record, "photo_cleanup_claim", now):
            raise _error("PHOTO_CLEANUP_IN_PROGRESS", "Photo cleanup is in progress. Retry shortly.", 409)
        if _claim_is_active(record, "delete_claim", now):
            raise _error("RECORD_DELETE_IN_PROGRESS", "Record deletion is in progress.", 409)
        # 기록 인스턴스는 삭제 재시도(delete_pending)에서도 비교한다. 같은 ID로 다시 만들어진 다른 기록을 지우지 않기 위해서다.
        if expected_instance is not None and (record.get("record_instance_id") or "") != expected_instance:
            raise _error("RECORD_CHANGED", "Record changed since it was confirmed. Refresh and try again.", 409)
        # 삭제를 마치지 못해 다시 지우는 기록(delete_pending)은 상태·회차·일기 유무를 비교하지 않는다. 이미 지우기로 한 기록이다.
        if record.get("delete_pending") is not True:
            diary_exists = bool(record.get("draft_text") or record.get("final_text"))
            if (
                (expected_status is not None and record.get("status") not in expected_status)
                or (expected_run is not None and int(record.get("analysis_run", 0)) != expected_run)
                or (not confirmed_diary and diary_exists)
            ):
                raise _error("RECORD_CHANGED", "Record changed since it was confirmed. Refresh and try again.", 409)
        if record.get("status") == "saved":
            _invalidate_album_in_transaction(
                transaction,
                user_ref,
                record.get("cultivation_id"),
                rid,
                {str(p.get("path")) for p in record.get("photos", []) if isinstance(p, dict)},
            )
        transaction.update(
            record_ref,
            {
                "record_instance_id": expected_instance_id,
                "delete_pending": True,
                "delete_claim": deletion_claim,
                "delete_claim_until": now + CLAIM_LEASE,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        record["record_instance_id"] = expected_instance_id
        record["delete_pending"] = True
        record["delete_claim"] = deletion_claim
        record["delete_claim_until"] = now + CLAIM_LEASE
        return record

    record = claim_deletion(client.transaction())
    if record is None:
        if ended_cultivation_id is not None:
            return
        raise _error("RECORD_NOT_FOUND", "Record not found.", 404)

    paths = _unique_photo_refs([
        *record.get("photos", []),
        *(record.get("photo_cleanup_pending") or []),
    ])
    try:
        delete_photos(paths)
    except Exception:
        @firestore.transactional
        def release_delete_claim(transaction: Any) -> None:
            snapshot = record_ref.get(transaction=transaction)
            if not snapshot.exists:
                return
            current = snapshot.to_dict() or {}
            if current.get("delete_claim") == deletion_claim:
                transaction.update(record_ref, {
                    "delete_claim": firestore.DELETE_FIELD,
                    "delete_claim_until": firestore.DELETE_FIELD,
                })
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
        if cultivation_snapshot.exists and ended_cultivation_id is None:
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

        if current.get("status") == "saved":
            _invalidate_album_in_transaction(
                transaction,
                user_ref,
                str(cultivation_id) if cultivation_id else None,
                rid,
                {str(p.get("path")) for p in current.get("photos", []) if isinstance(p, dict)},
            )
        transaction.delete(record_ref)
        if progress is not None:
            transaction.update(cultivation_ref, progress)
        return "deleted"

    result = finalize_deletion(client.transaction())
    if result == "not_claimed":
        raise _error("RECORD_DELETE_CONFLICT", "Record changed while deletion was in progress.", 409)
    return (initial_snapshot.to_dict() or {}).get("cultivation_id")


def cleanup_ended_cultivation(uid: str, cid: str) -> None:
    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    cultivation_ref = user_ref.collection("cultivations").document(cid)
    cultivation = cultivation_ref.get().to_dict() or {}
    if cultivation.get("status") != "ended" or not cultivation.get("end_cleanup_pending"):
        return
    records = (
        user_ref.collection("records")
        .where(filter=FieldFilter("cultivation_id", "==", cid))
        .where(filter=FieldFilter("status", "in", UNSAVED_RECORD_STATUSES))
        .limit(END_CLEANUP_RECORD_LIMIT + 1)
    )
    unsaved_ids = [record.id for record in records.select([]).stream()]
    failed = False
    for rid in unsaved_ids[:END_CLEANUP_RECORD_LIMIT]:
        try:
            _delete_record(uid, rid, ended_cultivation_id=cid)
        except HTTPException as exc:
            if exc.status_code != 404:
                failed = True
    if failed or len(unsaved_ids) > END_CLEANUP_RECORD_LIMIT:
        raise RuntimeError("Ended cultivation still has records pending cleanup")

    @firestore.transactional
    def finish(transaction: Any) -> None:
        current = cultivation_ref.get(transaction=transaction).to_dict() or {}
        if current.get("status") == "ended" and current.get("end_cleanup_pending"):
            transaction.update(cultivation_ref, {"end_cleanup_pending": firestore.DELETE_FIELD})

    finish(client.transaction())


def cleanup_pending_ended_cultivations() -> None:
    client = get_firestore_client()
    cursor_ref = client.collection("maintenance").document("ended_cultivation_cleanup")
    pending = (
        client.collection_group("cultivations")
        .where(filter=FieldFilter("end_cleanup_pending", "==", True))
        .order_by("end_cleanup_pending")
        .order_by("__name__")
        .limit(1)
    )

    @firestore.transactional
    def take_next(transaction: Any) -> tuple[tuple[str, str] | None, bool]:
        cursor = cursor_ref.get(transaction=transaction).to_dict() or {}
        last_path = cursor.get("last_path")
        query = pending
        if last_path:
            query = query.start_after([True, client.document(last_path)])
        targets = list(transaction.get(query))
        if not targets:
            if not last_path:
                return None, False
            # Firestore requires reads before writes in the transaction.
            pending_on_wrap = bool(list(transaction.get(pending)))
            transaction.delete(cursor_ref)
            return None, pending_on_wrap
        ref = targets[0].reference
        transaction.set(cursor_ref, {"last_path": ref.path})
        return (ref.parent.parent.id, ref.id), False

    failed = False
    for _ in range(END_CLEANUP_CULTIVATION_LIMIT):
        target, pending_on_wrap = take_next(client.transaction())
        if target is None:
            failed = failed or pending_on_wrap
            break
        try:
            cleanup_ended_cultivation(*target)
        except Exception:
            failed = True
    else:
        failed = True  # Another scheduler attempt can continue from the cursor.
    if failed:
        raise RuntimeError("Some ended cultivations need another cleanup attempt")
