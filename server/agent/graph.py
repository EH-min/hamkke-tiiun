import json
import logging
import os
import re
from collections.abc import Callable, Iterable
from datetime import date
from functools import lru_cache, wraps
from pathlib import Path
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from google.cloud import firestore
from google.cloud import vision
from langgraph.graph import END, StateGraph

from app.firestore import get_firestore_client
from app.services import timing
from app.services.account_deletion import account_deletion_pending
from app.services.firestore import failure_updates, write_if_current
from app.services.storage import get_storage_bucket, object_generation
from agent.privacy import mask_child_name, restore_child_name
from agent.vision import (
    SafetyBlockedError,
    assess_photo_quality,
    assess_safe_search,
    detect_emotion,
    draft_diary,
    quality_thresholds,
    sanitize_image,
    understand_photos,
)


logger = logging.getLogger(__name__)
SEOUL = ZoneInfo("Asia/Seoul")
STAGE_TO_STEP = {
    "no_sprout": "wait",
    "sprout": "sprout",
    "leaf_growth": "leaf",
    "harvest_bloom": "harvest",
}
STEP_RANK = {"plant": 0, "wait": 0, "sprout": 1, "leaf": 2, "harvest": 3}
RETAKE_TIPS = {
    "BLURRY": "식물과 씨앗 키트가 선명하게 보이도록 카메라를 잠깐 고정해 다시 찍어 주세요.",
    "TOO_DARK": "조명이 켜진 곳에서 식물이 밝게 보이도록 다시 찍어 주세요.",
    "TOO_BRIGHT": "빛이 사진에 직접 번지지 않도록 각도를 바꾸어 다시 찍어 주세요.",
    "UNSAFE": "안전한 재배 사진을 선택해 주세요.",
    "IRRELEVANT": "식물, 씨앗 키트 또는 함께 관찰하는 장면이 보이도록 다시 찍어 주세요.",
}
STEP_TITLES = {
    "plant": "씨앗 심기",
    "wait": "싹 기다리기",
    "sprout": "새싹 만나기",
    "leaf": "잎이 자라요",
    "harvest": "수확",
}
# 일기 초안에만 넘기는 단계 표현 (2026-12-17 Phase 2.3). 앱의 단계 이름(STEP_TITLES)을 그대로 넘기면
# "이제 싹 기다리기 단계를 시작해요", 꽃 키트의 "수확 단계에 처음으로 도달한 오늘"처럼 앱 내부 이름이 일기에 나왔다
# (Phase 2.2 파일럿 A01·B07). 저장 값(step·current_step·step_done_at)과 단계 판정은 그대로 두고 일기 요청의 말만 바꾼다.
DIARY_STEP_PERIODS = {
    "plant": "씨앗을 심는 시기",
    "wait": "싹을 기다리는 시기",
    "sprout": "새싹이 자라는 시기",
    "leaf": "잎이 자라는 시기",
    "harvest": "수확할 수 있는 시기",
}
FLOWER_HARVEST_PERIOD = "꽃봉오리나 꽃이 보이는 시기"  # 꽃 키트의 harvest는 꽃을 보는 시기다. '수확'이라 부르지 않는다
# Phase 4: 값은 "기록에 처음 보인 것"이다(처음 생긴 날이 아니다). 예전 값("~을 처음 확인한 날")은 일기에
# "처음 확인한 날이에요"로 그대로 옮겨져 보고서처럼 읽혔다(V2·P3.2 실제 결과). 명사구로 넘기고 '날'을 붙이지 않는다.
# 수확 단계는 수확한 근거가 있을 때만 수확 말로 넘긴다(_first_reached_label). 수확 단계 ≠ 수확한 일(초록 열매)
# Phase 4.2: 값에 "기록"을 넣지 않는다. "기록에 처음 보인"이 그대로 옮겨져 "기록을 보니" 같은 기록 이야기가 됐다.
# "처음 눈에 띈"은 처음 본 것이지 싹이 튼 날·꽃이 핀 날이 아니라는 뜻을 그대로 지닌다
FIRST_REACHED_LABELS = {
    "sprout": "처음 눈에 띈 싹",
    "leaf": "처음 눈에 띈 자란 잎",
    "harvest": "처음 눈에 띈 지금 모습(수확한 일은 아님)",
}
FIRST_HARVEST_LABEL = "처음 사진에 남긴 수확"
FIRST_BLOOM_LABEL = "처음 눈에 띈 핀 꽃"
FIRST_BUD_LABEL = "처음 눈에 띈 꽃봉오리"
FIRST_BUD_OR_BLOOM_LABEL = "처음 눈에 띈 꽃봉오리나 꽃"
NEXT_EVENT_LABELS = {
    "wait": "싹이 트기를 기다리기",
    "sprout": "새싹이 나오기를 기다리기",
    "leaf": "잎이 자라기를 기다리기",
    "harvest": "수확할 날을 기다리기",
}
# 꽃이 핀 근거(사진 설명·단계 근거·change·보호자 메모)와 초안의 개화 주장. 꽃봉오리만 보이는 날에 "피었어요"를 막는다
# 꽃이 핀 근거(Phase 4.1). 핀 모습을 말하는 술어만 본다: 피었·폈·피어 있·피어났·피운(꽃을 피운 상태)·핀(핀 꽃)·
# 개화했·꽃잎이 펼쳐져/벌어져/열려. 예전 식(피었|피어|폈|활짝|개화|핀)은 "꽃을 피운 상태"를 놓치고
# "피어날 것 같아요"·"개화 직전"을 핀 꽃으로 봤다(Phase 4 독립 리뷰). "활짝 웃고"는 사람 표정이라 보지 않는다
# Phase 4.2: 피다·개화 말은 낱말 첫머리(또는 "꽃" 바로 뒤)에서만 본다. "살폈어요"·"살피었다"의 "폈·피었"을 핀 꽃으로 봤다
# (Phase 4.1 독립 리뷰). 아래 세 식(근거·주장·처음 핀 꽃)이 같은 첫머리 조건을 쓴다
BLOOM_START = r"(?:(?<![가-힣])|(?<=꽃))"
BLOOM_EVIDENCE = re.compile(
    BLOOM_START + r"(?:피었|폈|피어\s*있|피어있|피어났|피워|피웠|피운|피기\s*시작(?:했|한)|핀(?=\s|$|[,.])|개화(?:했|한|된|되었|해\s*있))"
    r"|꽃잎(?:이|들이)?\s*(?:[가-힣]+\s+)?(?:펼쳐|벌어|열려|열렸)"
)
# 같은 절에 있으면 핀 꽃으로 보지 않는 말: 짐작·앞으로의 일(것 같·듯·곧·직전·예정·머지않·기를·지도 모르).
# 부정·미완료·바람(않·아직 ~지 않·기다리·려고)은 _affirmed_clauses가 먼저 뺀다
BLOOM_UNSURE = re.compile(r"것\s*같|듯|(?<![가-힣])곧|직전|예정|머지않|기를|지도\s*모르|ㄹ지|을지|날지|필지")
BLOOM_CLAIM = re.compile(
    BLOOM_START + r"(?:피었|피어났|피어 있|피어있|폈|피웠|피운|개화)"
    r"|활짝(?!\s*웃)|꽃이 핀|핀 꽃|꽃잎(?:이|들이)?\s*(?:[가-힣]+\s+)?(?:펼쳐|벌어)"
)


class AgentState(TypedDict, total=False):
    uid: str
    record_id: str
    record_instance_id: str
    mode: str
    run: int
    active: bool
    record: dict[str, Any]
    cultivation: dict[str, Any]
    user: dict[str, Any]
    template: dict[str, Any]
    photos: list[dict[str, Any]]
    image_bytes: dict[int, bytes]
    analysis: dict[str, Any]
    care_note: dict[str, Any] | None
    usable_photos: list[dict[str, Any]]
    recent_diaries: list[str]
    comparison_photo: dict[str, Any] | None
    comparison_image_bytes: bytes | None
    parent_context: str
    plant_name: str
    candidate_step: str
    base_step: str
    step: str
    stage_source: str
    stage_trusted: bool
    previous_record_date: str | None
    previous_observation: dict | None
    # 재배 기억 후보(Phase 3, memory_candidates). 저장하지 않는다. None은 [다시 쓰기]에서 저장 기록을 읽지 못해 과거를 모르는 것이고,
    # []은 읽었는데 앞선 기록이 없는 것이다(_past_records_unknown)
    memory_records: list[dict[str, Any]] | None
    draft_attempt: int
    draft_candidate: str
    draft_feedback: str
    draft_valid: bool
    draft_text: str
    cover_index: int
    retake_reason: str
    retake_tip: str
    error_code: str


def _record_ref(uid: str, record_id: str):
    return (
        get_firestore_client()
        .collection("users")
        .document(uid)
        .collection("records")
        .document(record_id)
    )


def _progress(state: AgentState, value: str) -> bool:
    with timing.span("progress_tx"):
        return write_if_current(
            state["uid"],
            state["record_id"],
            state["run"],
            state["record_instance_id"],
            state["mode"],
            {"progress": value},
        )


def _templates() -> dict[str, dict[str, Any]]:
    path = Path(__file__).resolve().parents[1] / "config" / "roadmap_templates.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return data.get("kits", data)


def _template_for(kit_id: str) -> dict[str, Any]:
    templates = _templates()
    if isinstance(templates, list):
        return next((item for item in templates if item.get("kit_id") == kit_id), {})
    return templates.get(kit_id, {})


def _comparison_candidate(photos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """비교에 쓸 사진: 식물 클로즈업 → 식물만 찍은 사진 → 식물과 아이가 함께 나온 사진 순서.

    subject가 plant 또는 both인 사진만 고른다. 분류가 모순돼도(예: subject=child,
    plant_closeup=true) 아이만 나온 사진은 이전 기록 비교로 외부 분석에 보내지 않는다.
    """
    usable = [
        photo for photo in photos
        if photo.get("usable") is True
        and photo.get("relevant") is not False
        and photo.get("path")
        and photo.get("subject") in ("plant", "both")
    ]
    for matches in (
        lambda photo: photo.get("plant_closeup") is True and photo.get("subject") == "plant",
        lambda photo: photo.get("plant_closeup") is True,
        lambda photo: photo.get("subject") == "plant",
        lambda photo: photo.get("subject") == "both",
    ):
        selected = next((photo for photo in usable if matches(photo)), None)
        if selected is not None:
            return selected
    return None


def _comparison_photo(user_ref: Any, record: dict[str, Any]) -> dict[str, Any] | None:
    if record.get("kind", "roadmap") != "roadmap":
        return None
    record_date = str(record.get("record_date", ""))[:10]
    snapshots = user_ref.collection("records").where(
        "cultivation_id", "==", record.get("cultivation_id")
    ).where("status", "==", "saved").stream()
    previous_records = []
    for snapshot in snapshots:
        previous = snapshot.to_dict() or {}
        previous_date = str(previous.get("record_date", ""))[:10]
        if (
            previous.get("kind", "roadmap") == "roadmap"
            and previous.get("delete_pending") is not True
            and previous_date < record_date
        ):
            previous_records.append((previous_date, snapshot.id, previous))
    # 가장 최근 기록부터 거슬러 올라가며 식물이 보이는 사진이 있는 첫 기록과 비교한다.
    for previous_date, previous_id, previous in sorted(
        previous_records, key=lambda item: (item[0], item[1]), reverse=True
    ):
        selected = _comparison_candidate(list(previous.get("photos", [])))
        if selected is None:
            continue
        selected_generation = selected.get("generation")
        if selected_generation is None:
            # Do not compare an unversioned path that may now point to different bytes.
            continue
        return {
            "record_id": previous_id,
            "record_date": previous_date,
            "path": selected["path"],
            "generation": str(selected_generation),
        }
    return None


def _redraft_history(user_ref: Any, record: dict[str, Any], cultivation: dict[str, Any]) -> dict[str, Any]:
    """[다시 쓰기]는 stage_gate를 거치지 않아 지난 기록 날짜·모습과 재배 기억이 없었다. 첫 초안과 같은 과거 근거를 쓰도록
    stage_gate와 같은 조건(같은 재배, saved)으로 저장 기록을 한 번 읽는다(Phase 3. 다시 쓰기에만 조회 1회 추가).
    과거 근거는 첫 초안과 같은 diary_history로 만든다(Phase 3.1. 같은 날 기록 처리도 같다).
    조회가 실패하면 예전처럼 과거 근거 없이 쓴다(다시 쓰기 자체를 실패시키지 않는다).
    다만 실패는 "앞선 기록 없음"이 아니다. memory_records를 None(모름)으로 넘겨 처음 수확·첫 꽃의 근거로 쓰지 않게 한다."""
    if record.get("kind", "roadmap") != "roadmap":
        return {}
    record_date = str(record.get("record_date", ""))[:10]
    planted_at = str(cultivation.get("planted_at", ""))[:10]
    if not record_date or record_date == planted_at:
        return {}
    try:
        with timing.span("records_query"):
            snapshots = list(
                user_ref.collection("records")
                .where("cultivation_id", "==", record.get("cultivation_id"))
                .where("status", "==", "saved")
                .stream()
            )
            timing.annotate(records_count=len(snapshots))
    except Exception:
        logger.warning("Saved records for the redraft history could not be read.")
        return {"memory_records": None}
    return diary_history([snapshot.to_dict() or {} for snapshot in snapshots], record, planted_at)


def diary_history(saved_records: list[dict], record: dict[str, Any], planted_at: str) -> dict[str, Any]:
    """일기에 쓰는 과거 근거 세 가지. 첫 초안(stage_gate)과 [다시 쓰기](_redraft_history)가 이 함수 하나를 쓴다(Phase 3.1).
    - previous_record_date: 단계 판정과 같은 stage_history 값(같은 날 저장 기록이 있으면 오늘 날짜다. Phase 4부터 일기 사실값에는 쓰지 않는다)
    - previous_observation: 이 기록보다 앞선 날의 믿을 수 있는 식물 모습(같은 날 기록은 앞뒤를 몰라 뺀다)
    - memory_records: 재배 기억 후보(같은 날 기록은 뺀다)
    단계 판정 값(base_step·base_date)은 stage_gate가 따로 계산하며 여기서 바꾸지 않는다."""
    record_date = str(record.get("record_date", ""))[:10]
    _base_step, _base_date, previous_record_date = stage_history(saved_records, record_date, planted_at)
    return {
        "previous_record_date": previous_record_date,
        "previous_observation": previous_observation(saved_records, record_date),
        "memory_records": memory_candidates(saved_records, record),
    }


def load_context(state: AgentState) -> dict:
    with timing.span("deletion_check"):
        deletion_pending = account_deletion_pending(state["uid"])
    if deletion_pending:
        return {"active": False}
    with timing.span("record_get"):
        snapshot = _record_ref(state["uid"], state["record_id"]).get()
    if not snapshot.exists:
        return {"active": False}
    record = snapshot.to_dict() or {}
    if (
        record.get("status") != "analyzing"
        or record.get("analysis_run") != state["run"]
        or record.get("record_instance_id") != state["record_instance_id"]
        or record.get("analysis_mode") != state["mode"]
        or record.get("delete_pending") is True
    ):
        return {"active": False}

    user_ref = get_firestore_client().collection("users").document(state["uid"])
    with timing.span("user_get"):
        user_snapshot = user_ref.get()
    user = user_snapshot.to_dict() or {} if user_snapshot.exists else {}
    if not user.get("consent_at"):
        timing.set_result("failed", error_code="CONSENT_REQUIRED")
        write_if_current(
            state["uid"], state["record_id"], state["run"],
            state["record_instance_id"], state["mode"],
            failure_updates(state["mode"], "CONSENT_REQUIRED"),
        )
        return {"active": False}
    cultivation_id = record.get("cultivation_id")
    with timing.span("cultivation_get"):
        cultivation_snapshot = user_ref.collection("cultivations").document(cultivation_id).get()
    if not cultivation_snapshot.exists:
        timing.set_result("failed", error_code="INTERNAL")
        write_if_current(
            state["uid"], state["record_id"], state["run"],
            state["record_instance_id"], state["mode"],
            failure_updates(state["mode"], "INTERNAL"),
        )
        return {"active": False}
    cultivation = cultivation_snapshot.to_dict() or {}
    if cultivation.get("status") == "ended":
        return {"active": False}
    template = _template_for(cultivation.get("kit_id", ""))
    if not template:
        timing.set_result("failed", error_code="INTERNAL")
        write_if_current(
            state["uid"], state["record_id"], state["run"],
            state["record_instance_id"], state["mode"],
            failure_updates(state["mode"], "INTERNAL"),
        )
        return {"active": False}

    # Historical text may contain names that were replaced in the current profile.
    # Do not send it to Gemini until we have a trustworthy redacted source.
    recent: list[str] = []
    record["record_id"] = state["record_id"]
    photos = list(record.get("photos", []))
    analysis = dict(record.get("analysis") or {})
    analysis.pop("care_note", None)
    stored_change = analysis.get("change")
    if (
        stored_change is not None
        and float(stored_change.get("confidence", 0))
        < quality_thresholds()["CHANGE_CONF_MIN"]
    ):
        analysis.pop("change", None)
    # 단계 판단이 보류돼 화면용 이유가 저장되지 않았으면(보이는 단계와 어긋나므로) 분석의 이유도 초안에 쓰지 않는다.
    # 반대로 단계 판단은 채택됐는데(stage_source가 "ai") 이유가 길어서 화면용 값만 생략된 경우에는 분석의 이유를 유지해,
    # 첫 초안과 [다시 쓰기]가 같은 관찰 근거를 참고하게 한다.
    if not record.get("stage_reason") and record.get("stage_source") != "ai":
        analysis.pop("stage_reason", None)
    record["analysis"] = analysis
    history = _redraft_history(user_ref, record, cultivation) if state["mode"] == "redraft" else {}
    if not _progress(state, "writing" if state["mode"] == "redraft" else "checking"):
        return {"active": False}
    return {
        **history,
        "active": True,
        "record": record,
        "cultivation": cultivation,
        "user": user,
        "template": template,
        "photos": photos,
        "recent_diaries": recent,
        "plant_name": template.get("plant_name", "등록한 식물"),
        "analysis": analysis,
        "step": record.get("step", "plant"),
        "stage_source": record.get("stage_source", "date"),
    }


def check_quality(state: AgentState) -> dict:
    if not _progress(state, "checking"):
        return {"active": False}
    bucket = get_storage_bucket()
    with timing.span("vision_client"):
        client = vision.ImageAnnotatorClient()
    thresholds = quality_thresholds()
    assessed = []
    images: dict[int, bytes] = {}
    timing.set_attr(photo_count=len(state.get("photos", [])))
    for index, photo in enumerate(state.get("photos", [])):
        with timing.span("photo", index=index):
            generation = photo.get("generation") or object_generation(photo["path"])
            if not generation:
                raise RuntimeError("Photo object is missing")
            photo = {**photo, "generation": str(generation)}
            with timing.span("photo_download"):
                downloaded = bucket.blob(
                    photo["path"], generation=int(generation)
                ).download_as_bytes()
                timing.annotate(image_bytes=len(downloaded))
            with timing.span("image_sanitize"):
                image_bytes = sanitize_image(downloaded, photo["path"])
            reason, sharpness, brightness = assess_photo_quality(client, image_bytes, thresholds)
            timing.annotate(usable=reason is None, retake_reason=reason)
        item = {
            **photo,
            "index": index,
            "usable": reason is None,
            "sharpness": round(sharpness, 4),
            "brightness": round(brightness, 4),
        }
        if reason:
            item["reason"] = reason
        assessed.append(item)
        if reason is None:
            images[index] = image_bytes
    comparison_image_bytes = None
    comparison_photo = None
    if images and state["mode"] == "full" and state.get("record", {}).get("kind", "roadmap") == "roadmap":
        try:
            user_ref = get_firestore_client().collection("users").document(state["uid"])
            with timing.span("comparison_query"):
                comparison_photo = _comparison_photo(user_ref, state["record"])
        except Exception:
            comparison_photo = None
    if comparison_photo is not None:
        generation = comparison_photo.get("generation")
        if generation is not None:
            try:
                with timing.span("prev_photo"):
                    with timing.span("prev_photo_download"):
                        previous_bytes = bucket.blob(
                            comparison_photo["path"], generation=int(generation)
                        ).download_as_bytes()
                        timing.annotate(image_bytes=len(previous_bytes))
                    with timing.span("image_sanitize"):
                        sanitized_previous = sanitize_image(
                            previous_bytes, comparison_photo["path"]
                        )
                    if not assess_safe_search(client, sanitized_previous):
                        comparison_image_bytes = sanitized_previous
                    else:
                        comparison_photo = None
            except Exception:
                comparison_photo = None
        else:
            comparison_photo = None
    timing.set_attr(comparison=comparison_photo is not None)
    with timing.span("photos_tx"):
        photos_saved = write_if_current(
            state["uid"],
            state["record_id"],
            state["run"],
            state["record_instance_id"],
            state["mode"],
            {"photos": assessed},
        )
    if not photos_saved:
        return {"active": False}
    return {
        "photos": assessed,
        "image_bytes": images,
        "comparison_photo": comparison_photo,
        "comparison_image_bytes": comparison_image_bytes,
    }


def understand_photos_node(state: AgentState) -> dict:
    if not _progress(state, "reading"):
        return {"active": False}
    usable = [photo for photo in state.get("photos", []) if photo.get("usable")]
    if not usable:
        return {"usable_photos": [], "retake_reason": "BLURRY"}
    image_bytes = state.get("image_bytes", {})
    comparison_photo = state.get("comparison_photo")
    comparison_image_bytes = state.get("comparison_image_bytes")
    try:
        with timing.span("gemini_understand", call="initial"):
            analysis_model = understand_photos(
                photos=usable,
                plant_name=state["plant_name"],
                image_bytes=image_bytes,
                comparison_photo=comparison_photo,
                comparison_image_bytes=comparison_image_bytes,
            )
    except SafetyBlockedError:
        if comparison_photo is None or comparison_image_bytes is None:
            raise
        comparison_photo = None
        comparison_image_bytes = None
        with timing.span("gemini_understand", call="safety_retry"):
            analysis_model = understand_photos(
                photos=usable,
                plant_name=state["plant_name"],
                image_bytes=image_bytes,
            )
    analysis = analysis_model.model_dump(mode="json", exclude_none=True)
    care_note = analysis.pop("care_note", None)
    thresholds = quality_thresholds()
    if (
        care_note is not None
        and float(care_note["confidence"]) < thresholds["CARE_NOTE_CONF_MIN"]
    ):
        care_note = None
    change = analysis.get("change")
    if (
        change is not None
        and float(change["confidence"]) < thresholds["CHANGE_CONF_MIN"]
    ):
        analysis.pop("change", None)
    if state.get("record", {}).get("kind") == "free" or state["mode"] == "free":
        analysis.pop("change", None)
        analysis.pop("stage_reason", None)
        care_note = None
    if comparison_photo is None:
        analysis.pop("change", None)
    by_index = {item.index: item.model_dump(mode="json") for item in analysis_model.photos}
    photos = []
    with timing.span("vision_client"):
        client = vision.ImageAnnotatorClient()
    for photo in state["photos"]:
        item = dict(photo)
        observation = by_index.get(photo["index"])
        if observation:
            item.update(observation)
            emotion = None
            if observation["subject"] in {"child", "both"}:
                try:
                    emotion = detect_emotion(client, image_bytes[photo["index"]])
                except Exception:
                    logger.warning("Cloud Vision face detection failed.")
            if emotion:
                item["child_emotion"] = emotion
        photos.append(item)
    relevant_any = any(item.get("relevant") for item in photos if item.get("usable"))
    activities = [item.value if hasattr(item, "value") else item for item in analysis.get("activities", [])]
    analysis["activities"] = activities
    analysis["relevant_any"] = relevant_any
    analysis["photos"] = [
        {key: value for key, value in item.items() if key in {
            "index", "relevant", "subject", "plant_closeup", "description", "child_emotion", "sharpness", "brightness"
        }}
        for item in photos
    ]
    emotions = {item.get("child_emotion") for item in photos}
    analysis["mood"] = ", ".join(item for item in ("joy", "surprise") if item in emotions)
    return {
        "analysis": analysis,
        "care_note": care_note,
        "photos": photos,
        "comparison_photo": comparison_photo,
        "comparison_image_bytes": comparison_image_bytes,
    }


STAGE_JUMP_DAYS = 7  # 마지막 기록에서 이만큼 지날 때마다 한 칸 더 건너뛰는 것을 허용한다


def _max_stage_jump(last_record_date: str, record_date: str) -> int:
    """한 번에 앞으로 갈 수 있는 칸 수. 기본 1칸, 마지막 기록에서 7일이 지날 때마다 1칸씩 더."""
    try:
        gap = (date.fromisoformat(record_date) - date.fromisoformat(last_record_date)).days
    except ValueError:
        return 1
    return 1 + max(gap, 0) // STAGE_JUMP_DAYS


def stage_history(records: Iterable[dict], record_date: str, planted_at: str) -> tuple[str, str, str | None]:
    """저장된 기록으로 (기준 단계, 허용 칸 수를 셀 날짜, 지난 기록 날짜)를 정한다. 평가 스크립트도 같이 쓴다.

    - 삭제 중(`delete_pending`)인 기록과 이 기록보다 뒤 날짜의 기록은 모두 뺀다. 같은 날 기록은 넣는다.
    - 기준 단계와 허용 칸 수는 성장 기록(`kind` roadmap)만 본다. `plant`·`wait`처럼 순위가 같은 단계는 묶어서
      그중 가장 늦은 기록일을 쓴다(조회 순서와 상관없이 같은 결과). 순위 0이면 기준 단계는 `wait`다.
      성장 기록이 없으면 `planted_at`부터 센다.
    - 지난 기록 날짜는 자유 기록을 포함한 가장 최근 저장 기록일이다(05-agent.md `last_record_date`).
      첫 기록이면 None이다(Phase 4부터 일기 사실값 "지난 기록 뒤 일수"는 넘기지 않는다).
    """
    previous_record_date: str | None = None
    step_dates: dict[str, str] = {}
    for record in records:
        if record.get("delete_pending") is True:
            continue
        record_day = str(record.get("record_date", ""))[:10]
        if not record_day or record_day > record_date:
            continue
        previous_record_date = max(previous_record_date or record_day, record_day)
        if record.get("kind", "roadmap") != "roadmap":
            continue
        step = record.get("step") or STAGE_TO_STEP.get(record.get("stage"))
        if step in STEP_RANK:
            step_dates[step] = max(step_dates.get(step, record_day), record_day)
    if not step_dates:
        return "wait", planted_at, previous_record_date
    top_rank = max(STEP_RANK[step] for step in step_dates)
    tied = sorted(step for step in step_dates if STEP_RANK[step] == top_rank)
    base_date = max(step_dates[step] for step in tied)
    # 심은 날이 아닌 기록은 적어도 '싹 기다리기'다. 판단을 보류해도 '씨앗 심기'로 되돌리지 않는다.
    base_step = "wait" if top_rank == 0 else tied[0]
    return base_step, base_date, previous_record_date


def previous_observation(records: Iterable[dict], record_date: str) -> dict | None:
    """이 기록 전 가장 최근 성장 기록의 날짜와 화면용 단계 근거(stage_reason). 평가 스크립트도 같이 쓴다.

    일기 초안이 "그때 → 지금"을 쓰는 근거다(draft_facts). 지난 일기 글이 아니라 사진 분석 근거를 쓰는 이유:
    저장된 일기는 부모가 고친 글(아이가 한 말 등)이나 지어낸 내용을 담을 수 있어 다음 일기로 옮겨 갈 수 있다.
    stage_reason은 단계를 믿을 때만 저장되므로(_display_stage_reason) 근거가 없는 기록은 건너뛴다.
    화면용 값은 40자가 넘으면 저장하지 않으므로, AI 단계를 채택한 기록(stage_source="ai")은 저장된 분석의 근거를 쓴다.
    그렇지 않으면 근거가 긴 기록을 건너뛰고 더 예전 기록과 견주게 된다(2026-12-16 시연 장면 11·12).

    Phase 3.1: 식물 모습은 재배 기억과 같은 past_look으로 고른다(보호자가 AI와 다른 단계를 고른 기록, 사람·경로가 나오는
    근거는 쓰지 않는다). 같은 날 기록은 이 기록보다 먼저인지 알 수 없어 쓰지 않는다. 첫 초안과 [다시 쓰기]가 같은 기준이다.
    단계 판정(stage_history)은 이 함수를 쓰지 않으므로 바뀌지 않는다."""
    latest: dict | None = None
    for record in records:
        if record.get("delete_pending") is True or record.get("kind", "roadmap") != "roadmap":
            continue
        record_day = str(record.get("record_date", ""))[:10]
        if not record_day or record_day >= record_date:
            continue
        reason = past_look(record)
        if reason is None:
            continue
        if latest is None or record_day > latest["record_date"]:
            latest = {"record_date": record_day, "stage_reason": reason}
    return latest


# ---- 재배 기억 (2026-12-17 Phase 3) ----
# 같은 재배의 앞선 저장 기록에서 일기에 이어 쓸 과거 근거를 고른다. stage_gate가 이미 읽은 저장 기록을 다시 쓰므로
# 보통 분석의 Firestore 조회는 늘지 않는다. 일기에 넘기는 것은 두 가지뿐이다.
# (1) 단계를 믿은 기록의 식물 모습 한 줄(stage_reason. 지금도 "지난 기록 모습"으로 넘기는 값)
# (2) 사진 설명에서 주어가 아이인 끝낸 동작을 아래 고정 문구로 바꾼 것
# 지난 일기 글(부모가 고친 글·지어낸 내용이 섞일 수 있음), 사진 설명 원문, 사진 경로는 넘기지 않는다. 저장하는 값도 없다.
# Phase 4: 한 일기에 과거 연결은 하나까지다("지난 기록 모습" 포함, 처음 수확한 날도 같다). 둘·셋을 넘기면
# "심은 날엔 …, 싹이 처음 보인 날엔 …"처럼 날짜를 늘어놓는 보고서가 됐다(P3.2 실제 결과)
MEMORY_MAX = 1
# 과거 식물 모습 한 줄(지난 기록 모습·recent 참고·재배 기억이 모두 이 값을 쓴다)에 사람·이름 자리표시·경로가 나오면 쓰지 않는다.
# 단계 근거는 식물만 말해야 하는 값이라, 사람 말이 섞이면 그 줄 전체를 버린다(고쳐 쓰지 않는다. Phase 3.1)
PAST_LOOK_UNSAFE = re.compile(r"아이|\{|\}|손|어른|엄마|아빠|사람|보호자|가족|://|/|\.(?:jpe?g|png|heic|webp)", re.IGNORECASE)
# 사진 설명의 한 절이 '있었던 일'이 아닌 경우: 부정·미완료·하려는 모습·바람·준비·기다림·흉내(Phase 3.1).
# 낱말 하나만 보고 판단하므로 넓게 잡는다. 잘못 걸리면 기억을 하나 덜 쓸 뿐이고, 놓치면 하지 않은 일을 쓰게 된다.
# Phase 3.2: "아직"만으로는 부정이 아니다("아직 봉오리도 있고 핀 꽃도 있어요"). 부정은 않·안·못·없이 맡는다
NOT_DONE = re.compile(
    r"않|(?<![가-힣])안\s|못\s|못하|없|기\s*전|전에|(?:으)?려(?:고|는|\s*하|\s*해|\s*했)|싶|준비|기다리|곧\s|척|시늉|흉내"
)
AUX_NOT_DONE = re.compile(r"^\s*(?:싶|않|못)")  # "먹고 싶어", "따고 않"처럼 절을 나누면 다음 절로 넘어가는 보조 용언
# 다른 사람의 동작을 보는 절("엄마가 물 주는 모습을 보고")은 아이의 동작이 아니다
WATCHING = re.compile(r"모습을|장면을|것을\s*(?:보|지켜|바라)|지켜보|바라보|구경")
# Phase 3.2: 도구가 있거나 도구를 썼다는 것과 그 도구로 한 행동은 다르다. 측정·들여다보기는 그 행동 말이 있어야 하고,
# 일기에 넘기는 문구에는 사진 설명에 있는 도구·대상만 넣는다(없는 자·높이를 더하지 않는다)
MEASURE_ACT = re.compile(r"(?<![가-힣])재(?:고|는|요|어|며|서|\s*보|\s*봤|\s*봐)|(?<![가-힣])쟀|(?<![가-힣])잰\s|측정")
MEASURE_QUANTITY = re.compile(r"(높이|키|길이|크기)(?:를|을)")
MEASURE_PART = re.compile(r"(잎|줄기|새싹|싹|꽃|열매)(?:을|를)")
RULER = re.compile(r"(?<![가-힣])자(?:로|를)\s")
MAGNIFIER = re.compile(r"돋보기(?:로|를)")
LOOK_ACT = re.compile(r"들여다|살펴|관찰|보고|보는|봤|봐요|비추")
# 도구를 대거나 쓰는 절("자를 대고", "돋보기를 이용해"). 절이 나뉘어도 다음 절의 동작과 같은 동작으로 본다(도구만으로는 동작이 아니다)
TOOL_CLAUSE = re.compile(r"(?:(?<![가-힣])자|돋보기)를\s*(?:이용|사용|써|대|댔)")


def _measure_phrase(clause: str) -> str | None:
    if not MEASURE_ACT.search(clause):
        return None
    target = MEASURE_QUANTITY.search(clause) or MEASURE_PART.search(clause)
    noun = target.group(1) if target else ""
    obj = f"{noun}{'을' if noun in {'잎', '싹', '새싹', '꽃'} else '를'} " if noun else ""
    return f"{'자로 ' if RULER.search(clause) else ''}{obj}재 봤어요"


def _fixed(pattern: re.Pattern, phrase: str):
    return lambda clause: phrase if pattern.search(clause) else None


# 과거 기록에서 아이가 한 일: 코드 → 절에서 문구를 만드는 함수. 물건이 있다는 말(돋보기를 들고, 자를 들고)만으로는 동작이 아니다.
# 문구는 고정 문구이거나(아래 _fixed) 사진 설명에 있는 도구·대상만 넣은 문구다(측정). 사진 설명 원문은 넘기지 않는다
MEMORY_ACTIONS: dict[str, Callable[[str], str | None]] = {
    "plant_kit": _fixed(re.compile(r"씨앗 키트를\s*(?:[가-힣]+\s+)?(?:넣|끼우|꽂)"), "씨앗 키트를 넣었어요"),
    "sow": _fixed(re.compile(r"씨앗을\s*(?:[가-힣]+\s+)?(?:심|뿌리|뿌려)"), "씨앗을 심었어요"),
    "water": _fixed(re.compile(r"물을\s*(?:[가-힣]+\s+)?(?:붓|부어|부었|주고|주는|줬|주었|뿌리고|뿌려)"), "물을 줬어요"),
    "measure": _measure_phrase,
    "magnifier": lambda clause: "돋보기로 들여다봤어요" if MAGNIFIER.search(clause) and LOOK_ACT.search(clause) else None,
    "drawing": _fixed(re.compile(r"그림을\s*그리|그림을\s*그려|그림을\s*그렸"), "식물을 보며 그림을 그렸어요"),
    "smell": _fixed(re.compile(r"(?:향|향기|냄새)(?:를|을)?\s*맡"), "향을 맡아 봤어요"),
    "taste": _fixed(re.compile(r"맛보|맛을\s*보|먹고|먹는|먹었|먹어"), "맛보았어요"),
}
# 수확·맛보기를 한 근거. "수확할 만큼", "먹음직스러운", "아직 수확하지 않았어요"는 수확한 근거가 아니다(Phase 3.1).
# Phase 3.2: 자르는 일은 솎아주기(thinning, 작은 새싹·어린 잎)와 수확(harvest_taste)이 같은 말을 쓴다. 둘을 가르는 것은
# 1차 분석의 활동 코드다(understand.txt). 그래서 자른 말만으로는 오늘 수확한 근거로 보지 않는다
HARVEST_DONE = re.compile(
    r"땄|따서|따고|따는|딴\s|수확한|수확했|수확하고|수확하는|수확된|맛보|맛을\s*보|먹고|먹는|먹었|먹어|먹은"
)
HARVEST_CUT = re.compile(r"잘린|잘라|자르고|자르는|자른")
# understand.txt의 thinning 대상: 작은 새싹·어린 잎
THINNING_OBJECT = re.compile(r"싹|떡잎|어린\s*잎")
BUD = re.compile(r"봉오리")


CONTRAST = re.compile(r"(지만|[는은]데)\s+")


def _affirmed_clauses(texts: Iterable[str]) -> list[tuple[str, str | None]]:
    """글을 절로 나눠 있었던 일·있는 모습을 말하는 절만 남긴다(부정·미완료·하려는 모습·바람 절은 뺀다).
    "~고 싶어요"는 "~고"에서 절이 나뉘므로 다음 절이 보조 용언(싶·않·못)으로 시작하면 앞 절도 뺀다.
    "~지만·~는데"도 절 경계로 본다("봉오리가 맺혔지만 아직 피지 않았어요" → 봉오리는 있고 꽃은 없다). 이 경계는 여기서만 쓴다."""
    kept: list[tuple[str, str | None]] = []
    for text in texts:
        clauses = _description_clauses(CONTRAST.sub(r"\1, ", str(text or "")))
        for index, (clause, subject) in enumerate(clauses):
            following = clauses[index + 1][0] if index + 1 < len(clauses) else ""
            if NOT_DONE.search(clause) or AUX_NOT_DONE.search(following):
                continue
            kept.append((clause, subject))
    return kept


def _affirmed(texts: Iterable[str], pattern: re.Pattern) -> bool:
    """부정·미완료가 아닌 절에 pattern이 있는지. 꽃이 핀 근거·꽃봉오리 근거·수확 근거가 같은 기준을 쓴다(Phase 3.2).
    꽃이 핀 근거는 _bloom_seen을 쓴다(짐작·앞으로의 일도 뺀다)."""
    return any(pattern.search(clause) for clause, _subject in _affirmed_clauses(texts))


def _bloom_seen(texts: Iterable[str]) -> bool:
    """글에 지금 꽃이 핀 모습이 있는지(Phase 4.1). 부정·미완료·바람 절(_affirmed_clauses)과 짐작·앞으로의 일 절은 뺀다.
    재배 기억·처음 달성 표현·작성 안내·check_draft가 모두 이 함수와 같은 글(_bloom_texts)을 쓴다."""
    return any(
        BLOOM_EVIDENCE.search(clause) and not BLOOM_UNSURE.search(clause)
        for clause, _subject in _affirmed_clauses(texts)
    )


def _done_clauses(descriptions: Iterable[str]) -> list[tuple[str, str | None]]:
    """아이 동작 찾기용: 있었던 일 가운데 다른 사람의 동작을 보기만 한 절도 뺀다."""
    return [(clause, subject) for clause, subject in _affirmed_clauses(descriptions) if not WATCHING.search(clause)]


def _child_actions(descriptions: Iterable[str]) -> list[tuple[str, str]]:
    """사진 설명에서 아이 혼자 주어인 절의 끝낸 동작 → (코드, 일기에 넘길 문구). 코드마다 처음 찾은 문구 하나.
    다른 사람이 함께 나오는 절(누가 했는지 가를 수 없음), 물건만 든 절, 하려는·하지 않은 절은 뺀다."""
    found: dict[str, str] = {}
    tool = ""  # 바로 앞 절이 도구를 대는 절이면 이어 붙여 본다
    for clause, subject in _done_clauses(descriptions):
        if subject != "child" or DESC_OTHER_SUBJECT.search(clause):
            tool = ""
            continue
        joined = f"{tool} {clause}" if tool else clause
        tool = clause if TOOL_CLAUSE.search(clause) else ""
        for code, phrase_of in MEMORY_ACTIONS.items():
            phrase = phrase_of(joined) if code not in found else None
            if phrase:
                found[code] = phrase
    return list(found.items())


def _child_action_codes(descriptions: Iterable[str]) -> list[str]:
    return [code for code, _phrase in _child_actions(descriptions)]


def _harvest_evidence(descriptions: Iterable[str], activities: Iterable[str] = ()) -> bool:
    """수확·맛보기를 한 날인지(수확 단계 기록에만 쓴다). 누가 했는지는 보지 않는다. 오늘 기록과 앞선 기록이 같은 규칙을 쓴다.
    - 활동 코드 harvest_taste가 있으면 수확, 따거나 먹은 절이 있으면 수확
    - 자른 말은 솎아주기와 겹친다. understand.txt의 thinning 뜻(작은 새싹·어린 잎을 잘라 내기)을 따라
      thinning 코드가 있거나 자른 것이 새싹·어린 잎이면 수확으로 보지 않는다(Phase 3.2)"""
    acts = set(activities or ())
    if "harvest_taste" in acts:
        return True
    for clause, _subject in _affirmed_clauses(descriptions):
        if HARVEST_DONE.search(clause):
            return True
        if HARVEST_CUT.search(clause) and "thinning" not in acts and not THINNING_OBJECT.search(clause):
            return True
    return False


def past_look(record: dict) -> str | None:
    """과거 기록의 식물 모습 한 줄. "지난 기록 모습"·recent 참고·재배 기억이 모두 이 함수를 쓴다(Phase 3.1에서 통일).
    - 단계를 믿을 수 있는 기록만: AI 단계를 채택한 기록(ai), 심은 날(date+plant),
      보호자가 고른 단계가 AI가 본 모습과 같은 기록(parent). 보호자가 다른 단계를 고른 기록의 AI 근거는 고른 단계와 어긋난다
    - 화면용 값(40자 이내)이 없으면 저장된 분석의 근거를 쓴다(단계를 믿은 기록에만 남아 있다)
    - 사람·이름 자리표시·경로가 나오면 버린다(PAST_LOOK_UNSAFE). 등록된 이름은 일기를 쓸 때 한 번 더 본다(_safe_past_text)"""
    step, source = record.get("step"), record.get("stage_source")
    stored = record.get("stage_reason")
    stored = stored.strip() if isinstance(stored, str) else ""
    trusted = (
        source == "ai"
        or (source == "date" and step == "plant")
        or (source == "parent" and STAGE_TO_STEP.get(record.get("stage")) == step)
        # 단계 출처가 없는 예전 기록은 화면용 값이 있을 때만 믿는다(화면용 값은 단계를 믿을 때만 저장된다)
        or (source is None and bool(stored))
    )
    if not trusted:
        return None
    reason = stored
    if not reason and source is not None:
        reason = (record.get("analysis") or {}).get("stage_reason")
    if not isinstance(reason, str):
        return None
    reason = reason.strip()
    if not reason or PAST_LOOK_UNSAFE.search(reason):
        return None
    return reason


def _safe_past_text(text: str, state: AgentState) -> bool:
    """과거 기록에서 온 글을 프롬프트에 넣기 직전 검사. 사람 말·경로(PAST_LOOK_UNSAFE)와 등록된 이름·호칭이 없어야 한다.
    이름이 있으면 가리지 않고 그 줄을 쓰지 않는다(과거 근거는 빼도 일기를 쓸 수 있다)."""
    if not text or PAST_LOOK_UNSAFE.search(text):
        return False
    user = state.get("user") or {}
    return mask_child_name(text, user.get("call_name", ""), user.get("child_name", "")) == text


def memory_candidates(records: Iterable[dict], record: dict) -> list[dict]:
    """저장 기록을 재배 기억 후보로 줄인다(날짜순). 같은 재배·저장됨·삭제 중 아님·성장 기록·이 기록보다 앞선 날만.
    같은 날 기록은 이 기록과 어느 쪽이 먼저인지 알 수 없어 뺀다. 사진 설명은 여기서 신호로만 바꾸고 남기지 않는다."""
    record_date = str(record.get("record_date", ""))[:10]
    cultivation_id = record.get("cultivation_id")
    items = []
    for item in records:
        if (
            not cultivation_id
            or item.get("cultivation_id") != cultivation_id
            or item.get("status", "saved") != "saved"
            or item.get("delete_pending") is True
            or item.get("kind", "roadmap") != "roadmap"
        ):
            continue
        day = str(item.get("record_date", ""))[:10]
        step = item.get("step")
        if not day or not record_date or day >= record_date or step not in STEP_RANK:
            continue
        analysis = item.get("analysis") or {}
        photos = item.get("photos") or analysis.get("photos") or []
        descriptions = [str(photo.get("description") or "") for photo in photos if isinstance(photo, dict)]
        look = past_look(item)
        change = item.get("change") if isinstance(item.get("change"), dict) else analysis.get("change")
        signs = [*descriptions, look or "", str((change or {}).get("text") or "") if isinstance(change, dict) else ""]
        actions = _child_actions(descriptions)
        items.append({
            "record_date": day,
            "step": step,
            "stage_source": item.get("stage_source"),
            "look": look,
            "child_actions": [code for code, _phrase in actions],
            "action_phrases": dict(actions),
            "bud": _affirmed(signs, BUD),
            "bloom": _bloom_seen(signs),
            # 앞선 수확 기록이 있으면 오늘은 처음 수확한 날이 아니다. 잘못 빠뜨리면 첫 수확 기억을 반복하게 되므로
            # 과거 쪽은 넓게 본다(솎아주기 코드가 없으면 자른 기록도 수확으로 센다)
            "harvest": step == "harvest" and _harvest_evidence(descriptions, item.get("activities") or []),
        })
    return sorted(items, key=lambda item: (item["record_date"], item["look"] or ""))


def stage_gate(state: AgentState) -> dict:
    record = state["record"]
    record_date = str(record.get("record_date", ""))[:10]
    planted_at = str(state["cultivation"].get("planted_at", ""))[:10]
    if record_date == planted_at:
        return {
            "candidate_step": "plant",
            "base_step": "plant",
            "step": "plant",
            "stage_trusted": True,
        }

    user_ref = get_firestore_client().collection("users").document(state["uid"])
    with timing.span("records_query"):
        snapshots = list(
            user_ref.collection("records")
            .where("cultivation_id", "==", state["record"]["cultivation_id"])
            .where("status", "==", "saved")
            .stream()
        )
        timing.annotate(records_count=len(snapshots))
    saved_records = [snapshot.to_dict() or {} for snapshot in snapshots]
    base_step, base_date, _previous_record_date = stage_history(saved_records, record_date, planted_at)
    candidate = STAGE_TO_STEP.get(state["analysis"].get("growth_stage"), base_step)
    confidence = float(state["analysis"].get("stage_confidence", 0))
    delta = STEP_RANK[candidate] - STEP_RANK[base_step]
    trusted = (
        confidence >= float(os.getenv("STAGE_CONF_MIN", "0.7"))
        and delta >= 0
        and delta <= _max_stage_jump(base_date, record_date)
    )
    analysis = dict(state["analysis"])
    if not trusted:
        analysis.pop("stage_reason", None)
    return {
        "analysis": analysis,
        "candidate_step": candidate,
        "base_step": base_step,
        "step": candidate if trusted else base_step,
        "stage_trusted": trusted,
        # 일기용 과거 근거(지난 기록 날짜·모습, 재배 기억 후보). 위에서 읽은 저장 기록을 그대로 쓰고 단계 판단에는 쓰지 않는다.
        # [다시 쓰기]도 같은 함수를 써서 첫 초안과 같은 근거를 받는다(Phase 3.1)
        **diary_history(saved_records, record, planted_at),
    }


def match_roadmap(state: AgentState) -> dict:
    planted_at = str(state["cultivation"].get("planted_at", ""))[:10]
    record_date = str(state["record"].get("record_date", ""))[:10]
    step = "plant" if record_date == planted_at else state.get("step", "plant")
    return {
        "step": step,
        "stage_source": "date" if record_date == planted_at else "ai" if state.get("stage_trusted") else "date",
    }


def _newly_reached(state: AgentState, step: str, record_date: str) -> bool:
    """이 기록이 그 단계를 처음 달성한 날인지. 첫 초안은 stage_gate 결과로 판단한다.
    [다시 쓰기]는 stage_gate를 거치지 않으므로, 기록의 단계 출처와 재배 문서의 달성일(저장된 그 단계 기록 중
    가장 이른 record_date, 03-data-model.md)로 판단한다. 그래야 첫 수확 날 일기를 다시 써도 같은 사실값을 받는다.
    [다시 쓰기]는 저장 전(draft) 기록에만 되므로 이 기록은 달성일에 아직 들어가 있지 않다(PR #73 리뷰).
    그래서 달성일이 없거나 이 기록보다 뒤면 처음 달성한 날이다. 같은 날 저장된 기록이 이미 그 단계면
    stage_gate처럼(같은 날 기록을 기준에 넣는다) 처음이 아니다."""
    if step not in {"sprout", "leaf", "harvest"}:
        return False
    if state.get("mode") == "redraft":
        done_at = (state.get("cultivation") or {}).get("step_done_at") or {}
        existing = str(done_at.get(step) or "")[:10]
        return state.get("stage_source") == "ai" and (not existing or existing > record_date)
    base_step = state.get("base_step")
    return bool(state.get("stage_trusted") and base_step in STEP_RANK and STEP_RANK[step] > STEP_RANK[base_step])


def _sends_stage_reason(state: AgentState, newly_reached: bool) -> bool:
    """일기 초안에 그날 단계 근거(stage_reason)를 넘기는지. draft_facts·draft_request·check_draft가 같은 기준을 쓴다.
    수확 단계에 들어선 뒤에는 식물 크기가 거의 그대로라 근거가 매번 "키트를 덮을 만큼 풍성"이 되고,
    첫 줄이 앞 일기와 같은 내용이 됐다(2026-12-16 시연 장면 11·12, 5회 중 4~5회). 그래서 처음 수확한 날이 아닌
    수확 단계 기록에는 넘기지 않고 그날 사진 설명(수확·맛보기 장면)으로 쓰게 한다."""
    if not (state.get("analysis") or {}).get("stage_reason"):
        return False
    return not (state.get("step") == "harvest" and not newly_reached)


def draft_facts(state: AgentState, with_memory: bool = True) -> dict[str, str]:
    """일기 초안에 넘길 사실값 (05-agent.md "일기 초안 구조"). 코드가 계산하므로 AI가 날짜를 지어내지 않는다.
    자유 기록이나 심은 날이 없으면 빈 값이다. with_memory=False는 재배 기억을 더하기 전 값이다(memory_report)."""
    record = state.get("record", {})
    if state.get("mode") == "free" or record.get("kind") == "free":
        return {}
    record_date = str(record.get("record_date", ""))[:10]
    cultivation = dict(state.get("cultivation") or {})
    planted_at = str(cultivation.get("planted_at", ""))[:10]
    try:
        day = (date.fromisoformat(record_date) - date.fromisoformat(planted_at)).days + 1
    except ValueError:
        return {}
    step = state.get("step", "plant")
    # 일기에는 등록용 이름("메리골드(주황색)") 대신 일기용 이름("주황색 메리골드")을 넘긴다. 저장 값은 그대로다(2026-12-17 Phase 2)
    facts = {"식물 이름": diary_plant_name(str(cultivation.get("plant_name", "")))}
    # Phase 4: 날 수는 일기에 넘기지 않는다. 날짜는 기록 화면에 따로 보이고, 앱에는 "그때와 지금" 비교가 따로 있다.
    # - 심은 지 며칠째: 심은 날("심은 날")에만 넘긴다. 단계를 처음 달성한 날에도 넘기던 값은 "심은 지 15일째가 되니"처럼
    #   첫머리 반복이 됐다(V2 16장면 중 8편, P3.2 6편)
    # - 지난 기록 뒤 일수: 넘기지 않는다. "3일 만에 싹이 났어요"처럼 기록한 간격을 자란 시간으로 썼다(같은 결과 9·13편).
    #   간격은 자란 시간이 아니다. 초안의 날짜 말은 코드가 고치지 않는다(Phase 4.2, 프롬프트·작성 안내가 맡음)
    if day == 1:
        facts["심은 지 며칠째"] = "심은 날"
    newly_reached = _newly_reached(state, step, record_date)
    if newly_reached:
        # 키 이름은 그대로 두고 값만 일기에 쓸 수 있는 말로 넘긴다(Phase 2.3). 꽃 키트는 근거에 맞춰 꽃봉오리·꽃을 가른다
        facts["처음 달성한 단계"] = _first_reached_label(state, step)
    # 지난 기록 모습: 단계를 처음 달성한 날(변화가 분명한 날)에만, 날 수 없이 그때 모습만 넘긴다(Phase 4).
    # 예전에는 일주일 넘게 지난 보통 날에도 "N일 전 기록: …"으로 넘겨 "7일 전에는 ~였는데"가 반복됐다.
    # 오늘 단계 근거를 넘기지 않는 날(단계를 믿지 못한 날·수확 단계의 보통 날)에는 견줄 '지금 모습'이 없어 넘기지 않는다.
    # 넘기면 "3일 만에 더 자라 풍성해졌어요"처럼 변화를 지어냈다(2026-12-16 시연 장면 12).
    observation = state.get("previous_observation")
    has_reason_today = _sends_stage_reason(state, newly_reached)
    # Phase 3.1: 과거 기록에서 온 글은 넣기 직전에 사람 말·경로·등록된 이름을 한 번 더 본다(_safe_past_text).
    # 같은 날 기록은 previous_observation이 고르지 않는다. 날짜를 한 번 더 비교해 같은 날·뒤 날을 막는다
    if (
        newly_reached
        and has_reason_today
        and isinstance(observation, dict)
        and str(observation.get("record_date") or "")[:10] < record_date
        and _safe_past_text(str(observation.get("stage_reason") or ""), state)
    ):
        facts["지난 기록 모습"] = str(observation["stage_reason"])
    # 그날 할 일·관리 안내(솎아주기 확인·수확 예정일·영양제 날)는 홈 가이드가 매일 보여 준다.
    # 일기에 넘기면 매번 같은 안내로 끝나거나 "다음에는 ~해 봐요" 문장을 지어내 부모가 지우고 저장했다
    # (2026-12-16 팀 QA·시연 사진 점검). 심은 날 기록에만 다음에 올 일("싹이 트기를 기다리기")을 넘긴다.
    # Phase 2.3: "싹 기다리기 단계"처럼 앱 단계 이름을 넘기면 일기에 "싹 기다리기 단계를 시작해요"가 나와 말로 바꿨다.
    if step == "plant":
        next_event = _next_event_label(cultivation, step)
        if next_event:
            facts["다음에 올 일"] = next_event
    if not with_memory:
        return facts
    items, _notes, drop_previous = cultivation_memory(state, facts)
    if drop_previous:
        facts.pop("지난 기록 모습", None)
    if items:
        facts["재배 기억"] = " / ".join(f"{label}: {text}" for _kind, label, text in items)
    return facts


def _milestone(facts: dict[str, str]) -> bool:
    """심은 날이거나 단계를 처음 달성한 날. 아이 표정('웃으며')·'소중한 추억' 같은 표현을 이런 날에만 남긴다.
    Phase 4 전에는 두 날 모두 사실값에 "심은 지 며칠째"가 있어 그 키로 판단했다. 이제 며칠째는 심은 날에만 넘기므로 따로 본다"""
    return "심은 지 며칠째" in facts or "처음 달성한 단계" in facts


def _shows_child_today(state: AgentState) -> bool:
    shows = _photos_show_child(state)
    if shows is None:
        photos = (state.get("analysis") or {}).get("photos") or []
        shows = any(isinstance(p, dict) and DESC_CHILD_SUBJECT.search(str(p.get("description") or "")) for p in photos)
    return bool(shows)


def cultivation_memory(state: AgentState, facts: dict[str, str]) -> tuple[list[tuple[str, str, str]], list[str], bool]:
    """재배 기억 고르기(Phase 3, Phase 4에서 줄임). (종류, 이름표, 내용) 목록, 고르지 않은 이유, "지난 기록 모습"을 뺄지를 돌려준다.
    facts는 재배 기억을 더하기 전 사실값이다. 과거 근거는 "지난 기록 모습"을 포함해 하나까지다(MEMORY_MAX).
    과거 근거는 쓰지 않아도 되는 참고다. 일기에 꼭 쓰게 하지 않고, 없다고 다시 쓰게 하지도 않는다(Phase 4).
    - 심은 날·자유 기록: 쓰지 않는다
    - 첫 새싹(처음 달성 sprout): 싹이 나기 전 가장 이른 기록의 모습(심은 날이면 "심은 날 기록"). 이때 "지난 기록 모습"은 뺀다
    - 첫 잎 자람: "지난 기록 모습"(직전 관찰)을 쓰고, 그것이 없을 때만 싹을 처음 확인한 기록
    - 꽃 키트: 오늘 꽃이 피어 있고 앞선 기록에 핀 꽃이 없으면 꽃봉오리가 보였던 가장 최근 기록. 꽃봉오리 날은 "지난 기록 모습"으로 충분하다
    - 처음 수확한 날(꽃이 아닌 키트, 수확 단계이고 오늘 사진에 수확·맛보기 근거가 있고 앞선 수확 기록이 없음):
      가장 이른 기록 모습(그날 아이가 한 일이 있으면 함께). 그것이 없을 때만 싹을 처음 확인한 기록. 이때 "지난 기록 모습"은 뺀다
    - 가족 활동: 오늘 단계를 처음 달성했거나 처음 수확한 날(의미 있는 변화가 있는 날)이고 자리가 남을 때만,
      오늘 아이가 한 동작과 같은 동작을 한 가장 최근 기록 하나. 물 주기·자로 재기 같은 반복 활동만으로는 잇지 않는다
    - 그 밖의 날(보통 관찰·관리·맛보기)은 잇지 않는다. 기억의 날짜는 이름표로만 넘기고 날 수는 넘기지 않는다"""
    record = state.get("record") or {}
    record_date = str(record.get("record_date", ""))[:10]
    planted_at = str((state.get("cultivation") or {}).get("planted_at", ""))[:10]
    step = state.get("step", "plant")
    if not facts or step == "plant" or record_date == planted_at:
        return [], ["심은 날·자유 기록: 과거 기록을 쓰지 않음"], False
    # 저장 기록에서 온 식물 모습은 넣기 전에 등록된 이름·사람 말을 한 번 더 본다(Phase 3.1). 걸리면 모습이 없는 기록으로 다룬다.
    # 아이가 한 일은 고정 문구라 검사하지 않는다
    records = [
        {**item, "look": item.get("look") if _safe_past_text(str(item.get("look") or ""), state) else None}
        for item in state.get("memory_records") or [] if isinstance(item, dict) and item.get("record_date")
    ]
    if not records:
        return [], ["앞선 저장 기록을 읽지 못함" if _past_records_unknown(state) else "앞선 저장 기록 없음"], False
    analysis = state.get("analysis") or {}
    descriptions = [str(p.get("description") or "") for p in analysis.get("photos") or [] if isinstance(p, dict)]
    flower = _is_flower(state)
    first = facts.get("처음 달성한 단계")
    shows_child = _shows_child_today(state)
    harvest_today = not flower and step == "harvest" and _harvest_evidence(descriptions, analysis.get("activities") or [])
    first_harvest = harvest_today and not any(item.get("harvest") for item in records)
    cap = MEMORY_MAX
    notes: list[str] = []
    drop_previous = False
    previous_date = (state.get("previous_observation") or {}).get("record_date") if "지난 기록 모습" in facts else None
    chosen: list[tuple[str, str, str]] = []
    used: set[str] = set()

    def room() -> bool:
        return len(chosen) + (1 if previous_date and not drop_previous else 0) < cap

    def add(kind: str, label: str, item: dict, text: str) -> None:
        # "지난 기록 모습"은 그날 식물 모습만 넘기므로, 같은 기록이어도 그날 아이가 한 일(activity)은 다른 내용이라 뺄 이유가 없다(Phase 3.2).
        # 바로 앞 기록에서 같은 활동을 한 가장 흔한 경우가 이 조건 때문에 빠지고 있었다
        same_as_previous = item["record_date"] == previous_date and not drop_previous and kind != "activity"
        if item["record_date"] in used or same_as_previous:
            notes.append(f"{kind}: 이미 고른 기록과 같아 뺌")
        elif not room():
            notes.append(f"{kind}: 최대 {cap}개라 뺌")
        else:
            chosen.append((kind, label, text))
            used.add(item["record_date"])

    earliest = records[0]
    before_sprout = next((item for item in records if item["look"] and item["step"] in {"plant", "wait"}), None)

    def early_label(item: dict) -> str:
        if item is earliest and item["record_date"] == planted_at and item["step"] == "plant":
            return "심은 날"
        return "맨 처음 모습" if item is earliest else "싹이 나기 전"

    first_sprout = next((item for item in records if item["step"] == "sprout"), None)
    if first_sprout and not (first_sprout["look"] and first_sprout["stage_source"] in {"ai", "parent"}):
        notes.append("첫 새싹 기록: 단계를 믿을 수 없거나 모습이 없어 뺌")
        first_sprout = None
    if first and step == "sprout":
        if before_sprout:
            drop_previous = previous_date is not None
            if drop_previous:
                notes.append("첫 새싹: 지난 기록 모습 대신 가장 이른 기록을 씀")
            add("planting", early_label(before_sprout), before_sprout, before_sprout["look"])
        else:
            notes.append("첫 새싹: 싹이 나기 전 모습이 있는 기록 없음")
    elif first and step == "leaf":
        if previous_date:
            notes.append("첫 잎: 직전 관찰(지난 기록 모습)을 씀")
        elif first_sprout:
            add("first_sprout", "싹이 처음 보였을 때", first_sprout, first_sprout["look"])
    elif flower and step == "harvest":
        today_bloom = _bloom_seen(_bloom_texts(state))
        if today_bloom and not any(item["bloom"] for item in records):
            bud = next((item for item in reversed(records) if item["bud"] and item["look"]), None)
            if bud:
                add("bud", "꽃봉오리가 보였을 때", bud, bud["look"])
            else:
                notes.append("첫 꽃: 꽃봉오리가 보인 기록 없음")
        else:
            notes.append("꽃 키트: 새로 이을 기록 없음(꽃봉오리 날은 지난 기록 모습)")
    elif first_harvest:
        # Phase 4: 하나만 고른다. 가장 이른 기록(심은 날)이 있으면 그것, 없으면 싹을 처음 확인한 기록
        early = before_sprout or first_sprout
        if early:
            drop_previous = previous_date is not None
            if drop_previous:
                notes.append("첫 수확: 지난 기록 모습 대신 이른 기록을 씀")
        if before_sprout:
            text = before_sprout["look"]
            if shows_child and before_sprout is earliest and earliest["child_actions"]:
                text += f" (그날 아이가 한 일: {earliest['action_phrases'][earliest['child_actions'][0]]})"
            add("planting", early_label(before_sprout), before_sprout, text)
        if first_sprout:
            add("first_sprout", "싹이 처음 보였을 때", first_sprout, first_sprout["look"])
    elif harvest_today:
        notes.append("수확: 앞선 수확 기록이 있어 처음 수확한 날이 아님")
    meaningful_change = bool(first) or first_harvest
    if shows_child and not meaningful_change:
        if _child_action_codes(descriptions):
            notes.append("가족 활동: 오늘 의미 있는 변화가 없어 반복 활동을 잇지 않음")
    elif shows_child:
        today_codes = _child_action_codes(descriptions)
        for code in today_codes:
            past = next((item for item in reversed(records) if code in item["child_actions"]), None)
            if past:
                add("activity", "아이가 예전에 같은 일을 한 날", past, past["action_phrases"][code])
                break
        else:
            if today_codes:
                notes.append("가족 활동: 앞선 기록에 같은 동작 없음")
    elif any(item["child_actions"] for item in records):
        notes.append("가족 활동: 오늘 사진에 아이가 없어 과거 행동을 넘기지 않음")
    if not chosen and not notes:
        notes.append("보통 날: 과거 기록을 억지로 잇지 않음")
    return chosen, notes, drop_previous


def memory_report(state: AgentState) -> dict[str, Any]:
    """평가·dry-run용 요약(본문 없음): 고른 기억 종류, 개수, 고르지 않은 이유."""
    base = draft_facts(state, with_memory=False)
    items, notes, drop_previous = cultivation_memory(state, base)
    return {
        "kinds": [kind for kind, _label, _text in items],
        "labels": [label for _kind, label, _text in items],
        "count": len(items) + (1 if "지난 기록 모습" in base and not drop_previous else 0),
        "previous_observation": "지난 기록 모습" in base and not drop_previous,
        "dropped_previous": drop_previous,
        "notes": notes,
    }


def _is_flower(state: AgentState) -> bool:
    return (state.get("cultivation") or {}).get("plant_type") == "flower"


def _bloom_texts(state: AgentState) -> list[str]:
    """꽃봉오리·꽃 근거를 찾을 글: 일기 작성 모델에 넘기는 사진 설명·단계 근거·change(_writer_analysis)와 보호자 메모.
    Phase 4.1: 예전에는 저장된 분석 전체를 봐서, 넘기지 않는 단계 근거에만 핀 꽃이 있는 날에 재배 기억은 "첫 꽃"으로
    꽃봉오리 기록을 잇고 작성 안내는 "피었다는 말 금지"를 넣었다. 이제 쓸 수 있는 근거 하나로 판단한다."""
    analysis = _writer_analysis(state)
    texts = [str(photo.get("description") or "") for photo in analysis.get("photos") or [] if isinstance(photo, dict)]
    texts.append(str(analysis.get("stage_reason") or ""))
    change = analysis.get("change")
    if isinstance(change, dict):
        texts.append(str(change.get("text") or ""))
    texts.append(str(state.get("parent_context") or ""))
    return texts


def _past_records_unknown(state: AgentState) -> bool:
    """[다시 쓰기]에서 저장 기록 조회가 실패해 앞선 기록을 모르는지. 빈 목록(읽었는데 없음)과 구분한다.
    모를 때는 앞선 수확·꽃이 없다고 보지 않는다(처음 수확·첫 꽃 근거로 쓰지 않음). 보호자 메모의 '처음'은 따로 둔다."""
    return state.get("memory_records", []) is None


def _first_harvest_today(state: AgentState) -> bool:
    """오늘이 기록에 처음 남은 수확인지: 꽃이 아닌 키트, 수확 단계, 오늘 사진에 수확·맛보기 근거, 앞선 저장 기록에 수확 없음.
    작성 안내(장면 E 3~4문장)·재배 기억·'처음으로' 확인이 같은 기준을 쓴다."""
    if _is_free_record(state) or _is_flower(state) or state.get("step") != "harvest" or _past_records_unknown(state):
        return False
    analysis = state.get("analysis") or {}
    descriptions = [str(p.get("description") or "") for p in analysis.get("photos") or [] if isinstance(p, dict)]
    return _harvest_evidence(descriptions, analysis.get("activities") or []) and not any(
        isinstance(item, dict) and item.get("harvest") for item in state.get("memory_records") or []
    )


def _first_bloom_today(state: AgentState) -> bool:
    """오늘이 기록에 처음 보인 핀 꽃인지: 꽃 키트, 수확 단계, 오늘 쓸 수 있는 근거에 핀 꽃, 앞선 저장 기록에 핀 꽃 없음."""
    if _is_free_record(state) or not _is_flower(state) or state.get("step") != "harvest" or _past_records_unknown(state):
        return False
    return _bloom_seen(_bloom_texts(state)) and not any(
        isinstance(item, dict) and item.get("bloom") for item in state.get("memory_records") or []
    )


def _first_reached_label(state: AgentState, step: str) -> str:
    if step == "harvest" and _is_flower(state):
        # Phase 3.2: "꽃봉오리가 아직 피어 있지 않아요"는 꽃이 핀 근거가 아니다(부정·미완료 절은 뺀다)
        texts = _bloom_texts(state)
        if _bloom_seen(texts):
            return FIRST_BLOOM_LABEL
        if _affirmed(texts, BUD):
            return FIRST_BUD_LABEL
        return FIRST_BUD_OR_BLOOM_LABEL
    if step == "harvest":
        # Phase 4: 수확 단계에 들어선 것과 수확한 일은 다르다(초록 열매, 장면 N4-05). 오늘 사진에 수확·맛보기 근거가 있을 때만 수확 말로 넘긴다
        analysis = state.get("analysis") or {}
        descriptions = [str(p.get("description") or "") for p in analysis.get("photos") or [] if isinstance(p, dict)]
        if _harvest_evidence(descriptions, analysis.get("activities") or []):
            return FIRST_HARVEST_LABEL
    return FIRST_REACHED_LABELS.get(step, STEP_TITLES.get(step, ""))


def _diary_step_period(state: AgentState) -> str:
    step = state.get("step", "plant")
    if step == "harvest" and _is_flower(state):
        return FLOWER_HARVEST_PERIOD
    return DIARY_STEP_PERIODS.get(step, "재배 중")


# ---- 일기용 식물 이름 (2026-12-17 Phase 2) ----
# 키트 17종 중 8종은 등록 이름에 괄호로 색을 붙인다("메리골드(주황색)"). 그대로 일기에 쓰면 상품 목록처럼 읽혀
# held-out 100편 중 31편에 "메리골드(주황색)"가 남았다. 일기에만 "주황색 메리골드"로 바꾸고, 색(품종 구분)은 지우지 않는다.
# plant_name·kit_id·1차 분석 프롬프트(understand.txt)는 그대로 쓴다.
PRODUCT_NAME = re.compile(r"^\s*(?P<base>[^()]+?)\s*\((?P<variant>[^()]+)\)\s*$")
VARIANT_WORDS = {"혼합색": "여러 색"}


def diary_plant_name(plant_name: str) -> str:
    name = str(plant_name or "").strip()
    match = PRODUCT_NAME.match(name)
    if not match:
        return name
    variant = match.group("variant").strip()
    if not variant.endswith("색"):
        return name  # 색이 아닌 구분은 아직 없다. 생기면 규칙을 정한다
    return f"{VARIANT_WORDS.get(variant, variant)} {match.group('base').strip()}"


def _has_batchim(word: str) -> bool:
    code = ord(word[-1]) - 0xAC00 if word else -1
    return 0 <= code < 11172 and code % 28 != 0


def _particle_for(word: str, particle: str) -> str:
    """이름이 바뀌면 받침이 달라진다("메리골드(주황색)을" → "주황색 메리골드를"). 바뀐 이름에 맞는 조사로 고친다."""
    batchim = _has_batchim(word)
    rieul = batchim and (ord(word[-1]) - 0xAC00) % 28 == 8
    for with_batchim, without in (("이에요", "예요"), ("이었", "였"), ("이랑", "랑"), ("과", "와"), ("은", "는"), ("을", "를"), ("이", "가")):
        if particle in (with_batchim, without):
            return with_batchim if batchim else without
    if particle in ("으로", "로"):
        return "으로" if batchim and not rieul else "로"
    return particle


PARTICLE_AFTER_NAME = r"(이에요|예요|이었|였|이랑|랑|으로|로|과|와|은|는|을|를|이|가)?"


def normalize_plant_name(text: str, plant_name: str) -> str:
    """초안·사진 설명에 남은 등록 이름을 일기용 이름으로 바꾸고 뒤 조사를 맞춘다(코드 정규화, 다시 쓰지 않는다)."""
    diary_name = diary_plant_name(plant_name)
    if not text or not plant_name or diary_name == plant_name or plant_name not in text:
        return text
    pattern = re.compile(re.escape(plant_name) + PARTICLE_AFTER_NAME)
    return pattern.sub(lambda m: diary_name + _particle_for(diary_name, m.group(1) or ""), text)


# ---- 날 수·기간 (2026-12-17 Phase 2, Phase 4.2에서 줄임) ----
# Phase 4.2: 날짜와 경과 일수는 앱 화면이 보여 준다. 일기에는 날 수를 넘기지 않고(사실값은 심은 날의 "심은 날"뿐),
# 프롬프트와 작성 안내가 날짜·기간을 쓰지 말라고 한다. 초안에 날짜 말이 나와도 코드가 고치거나 지우지 않고
# Gemini를 다시 부르지 않는다. 보호자 메모의 날짜·기간은 그대로 쓸 수 있다.
# Phase 4·4.1의 후처리("N일 전" → "지난번", 기간 말 지우기, 날 수 다시 계산·고치기)는 "3일 동안의 변화" → "의 변화"처럼
# 문장을 깨거나, 반례마다 규칙이 늘어 없앴다. 남은 것은 Phase 2.1부터 있던 두 가지뿐이다:
# 심은 날의 "(심은 지) 0일째·1일째(예요)" → "심은 날(이에요)"(뒤에 말이 붙으면 그대로), 그 밖의 "0일째"(있을 수 없는 날) 줄 빼기.
PLANTING_DAY_COUNT = re.compile(r"(?:심은\s*지\s*)?(?<!\d)[01]\s*일\s*째(?P<end>이에요|예요|입니다)?(?![가-힣])")
ZERO_DAY = re.compile(r"(?<!\d)0\s*일\s*째")
ZERO_DAY_FEEDBACK = (
    "'0일째'는 쓰지 마세요. 날짜나 기간 없이 사진에 보이는 모습으로 다시 작성하세요."
)


# '처음'(Phase 4, Phase 4.2 다시 봄): 사실값이 가리키는 처음 일에만 쓴다. 근거와 그 일을 말하는 낱말은 아래 표 하나로 정한다.
# - 처음 달성한 단계: 값(이름표)마다 그 일. 수확 근거가 없는 수확 단계("수확한 일은 아님")는 열매만(수확·맛보기는 아님)
# - 처음 수확한 날·처음 핀 꽃 날: 수확·꽃
# - 심은 날: 심기·씨앗(그 밖의 행동이 아이에게 처음인지는 모른다)
# - 보호자 메모의 '처음': 보호자가 쓴 사실이라 그대로 둔다
# '처음(으로)'·'첫'이 든 문장이 그 일을 말하지 않으면 부사 '처음(으로)'·관형사 '첫'만 지운다(문장은 그대로다).
# Phase 4.1은 심은 날을 모두 허용하고, 처음 달성한 단계를 앱 단계(step)로 봐서 수확 근거 없는 수확 단계에도
# "처음으로 맛봤어요"를 허용했고, '꽃|피'가 "살펴"·"살폈"에도 걸렸다(Phase 4.1 독립 리뷰).
FIRST_WORD = re.compile(r"(?<![가-힣])(?:처음(?:으로)?|첫)\s+(?!번째)")
FIRST_TOPICS = {
    FIRST_REACHED_LABELS["sprout"]: "싹|떡잎",
    FIRST_REACHED_LABELS["leaf"]: "잎",
    FIRST_REACHED_LABELS["harvest"]: "열매",  # 수확한 일은 아니다. 수확·맛보기의 '처음'은 근거가 없다
    FIRST_HARVEST_LABEL: "수확|땄|따서|따고|맛|먹",
    FIRST_BLOOM_LABEL: "꽃(?!봉오리)",
    FIRST_BUD_LABEL: "봉오리",
    FIRST_BUD_OR_BLOOM_LABEL: "봉오리",
    "심은 날": "심|씨앗",
}


def _first_topics(state: AgentState, facts: dict[str, str]) -> re.Pattern | None:
    """오늘 근거가 있는 '처음' 일을 말하는 낱말. None이면 모두 둔다(보호자 메모의 '처음')."""
    if re.search(r"처음|첫", str(state.get("parent_context") or "")):
        return None
    keys = [facts.get("처음 달성한 단계"), facts.get("심은 지 며칠째")]
    if _first_harvest_today(state):
        keys.append(FIRST_HARVEST_LABEL)
    if _first_bloom_today(state):
        keys.append(FIRST_BLOOM_LABEL)
    topics = [FIRST_TOPICS[key] for key in keys if key in FIRST_TOPICS]
    return re.compile("|".join(topics)) if topics else re.compile(r"(?!)")


def _normalize_first_word(text: str, state: AgentState, facts: dict[str, str]) -> str:
    if not facts:
        return text  # 자유 기록: 사실값이 없어 프롬프트에 맡긴다
    topics = _first_topics(state, facts)
    if topics is None:
        return text

    def fix(m: re.Match) -> str:
        # '처음'이 든 문장 전체를 본다. 그 일은 앞에 올 수도 있다("본잎이 돋아난 모습을 처음으로 확인했어요")
        start = max(text.rfind(mark, 0, m.start()) for mark in ".!?\n") + 1
        ends = [index for index in (text.find(mark, m.end()) for mark in ".!?\n") if index != -1]
        sentence = text[start:min(ends) if ends else len(text)]
        return m.group(0) if topics.search(sentence) else ""

    return FIRST_WORD.sub(fix, text)


def _drop_zero_day_lines(text: str) -> str:
    """고친 뒤에도 남은 "0일째"(어느 날로 고칠지 모름)는 그 줄을 뺀다. 모든 줄이 빠지면 빈 글을 돌려주고
    check_draft가 다시 쓰게 한다(예전에는 원문을 돌려줘 자유 기록의 "오늘은 0일째예요."가 그대로 통과했다)."""
    return "\n".join(line for line in text.split("\n") if not ZERO_DAY.search(line))


SENTENCE_END = re.compile(r"(?:[.!?…~]|[요다죠])[\"'”’)\]]*\s*$")


def _join_broken_lines(text: str) -> str:
    """한 문장을 여러 줄로 쪼갠 응답(줄 쪼개기)을 문장 단위로 다시 잇는다. 마지막 줄은 그대로 둔다."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    merged: list[str] = []
    for line in lines:
        if merged and not SENTENCE_END.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {line}"
        else:
            merged.append(line)
    return "\n".join(merged)


def normalize_draft(text: str, state: AgentState) -> str:
    """유형 1(코드로 고치는 단순 오류): 줄 쪼개기, 등록 이름,
    (Phase 2.3) 아이 자리·조사, '다른 사람의 손이', 근거 없는 태도 부사, (Phase 4.2) 근거 없는 '처음', (V2.2) 근거 없는 '어른'.
    날짜·기간은 고치지 않는다(Phase 4.2, "0일째" 줄만 뺀다). Gemini를 다시 부르지 않는다."""
    text = _join_broken_lines(text)
    plant_name = str((state.get("cultivation") or {}).get("plant_name", ""))
    text = normalize_plant_name(text, plant_name)
    facts = draft_facts(state)
    if facts.get("심은 지 며칠째") == "심은 날":
        text = PLANTING_DAY_COUNT.sub(
            lambda m: "심은 날" + {"입니다": "입니다", None: ""}.get(m.group("end"), "이에요"), text
        )
    text = _normalize_first_word(text, state, facts)
    text = _normalize_child_placeholder(text, state)
    text = OTHER_HAND.sub("부모님이 ", text)
    text = _plain_parent(_adult_to_parent(text))
    text = _diary_endings(text)
    text = _drop_unsupported_manner(text, state)
    return _drop_zero_day_lines(text)


# ---- 아이 자리·다른 사람·태도 부사 (2026-12-17 Phase 2.3, 유형 1) ----
# 보호자 시점 일기는 아이를 {아이}로 쓴다. 파일럿 12편 중 2편(A08·A10)이 "아이가"로 써서 저장 일기에 호칭 대신
# "아이가"가 남았다. 낱말 첫머리의 "아이+조사"만 {아이}로 바꾼다. "다른 아이", "친구 아이", "아이들", "어린아이"처럼
# 다른 아이나 일반 명사로 쓴 말은 바꾸지 않는다. 아이 시점(나·내가) 일기는 바꾸지 않는다.
CHILD_NOUN = re.compile(r"(?<![가-힣{])아이(?P<particle>가|는|를|와|랑|의|도|에게|한테|하고)(?![가-힣])")
OTHER_CHILD_BEFORE = re.compile(
    r"(?:다른|옆|옆집|친구|친구네|어떤|여러|모든|남의|이웃|이웃집|동네|또래|많은|어느|그런|이런|어린|작은)\s*$"
)
# call_name은 받침 없는 호칭이다(03-data-model.md: 하윤 → 하윤이). {아이} 뒤에는 받침 없는 조사가 맞다.
PLACEHOLDER_PARTICLE = re.compile(r"\{아이\}이?(?P<particle>은|을|과|이랑|가|는|를|와|랑|의|도)(?![가-힣])")
PLACEHOLDER_PARTICLE_FIX = {"은": "는", "을": "를", "과": "와", "이랑": "랑"}
# 1차 분석은 화면 밖 손을 "다른 사람의 손이"로 쓴다(understand.txt). 일기에 그대로 옮기면 어색해 바꾼다.
# 2026-12-20(사용자 결정): 가족 앨범 일기라 손만 보여도 "부모님이"로 쓴다(예전: "누군가"). 엄마·아빠로 정하지 않는다
OTHER_HAND = re.compile(r"다른 사람(?:의 손)?(?:이|가)\s+")
# 2026-12-20: 일기에서는 다른 사람('어른', 손만 보이는 사람)을 '부모님'으로 쓴다(사용자 결정. 예전 V2.2는 근거에 '어른'이
# 없으면 "누군가"·"함께"로 바꿨다). 엄마·아빠는 지금처럼 DETAIL_CHECKS가 근거를 본다. 프롬프트·작성 안내가 먼저 '부모'로 쓰게 하고,
# 모델이 설명을 그대로 옮겨 '어른'이 남은 경우만 받침에 맞는 조사와 함께 바꾼다. '어른스럽다'처럼 조사가 아닌 말이
# 붙은 낱말은 바꾸지 않는다
ADULT_WORD = re.compile(r"(?<![가-힣])어른(?=[^가-힣]|이|은|을|과|의|도|에게|한테|하고|만|$)")
# 모델이 '부모'로 쓴 경우 '부모님'으로 높이고 받침에 맞게 조사를 고친다("부모가"→"부모님이", "부모와"→"부모님과")
PARENT_WORD = re.compile(r"(?<![가-힣])부모(?!님)(?P<particle>가|는|를|와|랑|의|도|에게|한테|하고|만)?(?![가-힣])")
PARENT_PARTICLE_FIX = {"가": "이", "는": "은", "를": "을", "와": "과", "랑": "이랑"}


# 2026-12-20(사용자 결정): 보호자가 자기 일을 쓰는 일기라 '부모님'을 높이지 않는다. 프롬프트가 먼저 막고,
# 남은 '께서'·'~셨'만 '부모님'이 든 줄에서 고친다
PARENT_KESEO = re.compile(r"부모님께서(?P<particle>도|는)?")
HONORIFIC_PAST = (("하셨", "했"), ("주셨", "줬"), ("보셨", "봤"), ("오셨", "왔"), ("으셨", "었"), ("셨", "었"))
# 보호자가 직접 남기는 일기라 옆에서 구경하는 '~네요'는 쓰지 않는다(프롬프트). 남은 것 가운데 바꿔도 뜻이 같은
# 끝만 고친다: 받침 ㅆ인 글자(있·었·왔·졌…) + 네요 → 어요, 하네요 → 해요, 보네요 → 봐요. 그 밖의 '~네요'는 그대로 둔다
NEYO = re.compile(r"(?P<before>[가-힣])네요")


def _has_ss_final(char: str) -> bool:
    return (ord(char) - 0xAC00) % 28 == 20  # 한글 음절의 받침 번호 20 = ㅆ


def _plain_parent(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        if "부모님" in line:
            line = PARENT_KESEO.sub(lambda m: "부모님" + {"도": "도", "는": "은"}.get(m.group("particle") or "", "이"), line)
            for honor, plain in HONORIFIC_PAST:
                line = line.replace(honor, plain)
        lines.append(line)
    return "\n".join(lines)


def _diary_endings(text: str) -> str:
    text = NEYO.sub(lambda m: m.group("before") + ("어요" if _has_ss_final(m.group("before")) else "네요"), text)
    return text.replace("하네요", "해요").replace("보네요", "봐요")


def _adult_to_parent(text: str) -> str:
    """'어른'·'부모' → '부모님'. 어른과 부모님은 둘 다 받침으로 끝나 '어른'의 조사는 그대로 맞는다."""
    text = ADULT_WORD.sub("부모님", text)
    return PARENT_WORD.sub(lambda m: "부모님" + PARENT_PARTICLE_FIX.get(m.group("particle") or "", m.group("particle") or ""), text)
# 사진만으로 알 수 없는 태도 부사. 사진 설명·보호자 메모에 같은 말(어간)이 없으면 그 낱말만 지운다(파일럿 A02·B01 "조심스럽게").
# 금지 표현(draft_banned_phrases.json)에 있는 말("정성껏", "꼼꼼히 살펴보")은 지금처럼 다시 쓰게 하려고 넣지 않는다.
MANNER_WORDS = {
    "조심스럽게": "조심", "조심스레": "조심", "조심조심": "조심", "신중하게": "신중", "정성스럽게": "정성", "정성스레": "정성",
    "열심히": "열심", "신나게": "신나|신난|신이", "즐겁게": "즐겁|즐거", "행복하게": "행복", "꼼꼼하게": "꼼꼼",
}
MANNER = re.compile(r"(?<![가-힣])(" + "|".join(MANNER_WORDS) + r")\s+")


def _normalize_child_placeholder(text: str, state: AgentState) -> str:
    if not _child_tone(state):
        def to_placeholder(match: re.Match) -> str:
            if OTHER_CHILD_BEFORE.search(text[:match.start()]):
                return match.group(0)
            return "{아이}" + match.group("particle")

        text = CHILD_NOUN.sub(to_placeholder, text)
    return PLACEHOLDER_PARTICLE.sub(
        lambda m: "{아이}" + PLACEHOLDER_PARTICLE_FIX.get(m.group("particle"), m.group("particle")), text
    )


def _description_text(state: AgentState) -> str:
    photos = (state.get("analysis") or {}).get("photos") or []
    return " ".join(str(photo.get("description") or "") for photo in photos if isinstance(photo, dict))


def _drop_unsupported_manner(text: str, state: AgentState) -> str:
    evidence = _description_text(state) + " " + str(state.get("parent_context") or "")
    return MANNER.sub(lambda m: m.group(0) if re.search(MANNER_WORDS[m.group(1)], evidence) else "", text)


def _next_event_label(cultivation: dict[str, Any], step: str) -> str | None:
    """재배 일정에서 다음 성장 단계를 찾아 일기에 쓸 말로 돌려준다. 모르는 단계면 일정 제목을 그대로 쓴다."""
    schedule = [item for item in cultivation.get("schedule", []) if isinstance(item, dict) and item.get("kind") == "growth"]
    steps = [item.get("step") for item in schedule]
    if step in steps and steps.index(step) + 1 < len(schedule):
        following = schedule[steps.index(step) + 1]
        return NEXT_EVENT_LABELS.get(str(following.get("step"))) or following.get("title")
    return None


@lru_cache(maxsize=1)
def banned_phrases() -> tuple[str, ...]:
    path = Path(__file__).resolve().parents[1] / "config" / "draft_banned_phrases.json"
    return tuple(json.loads(path.read_text(encoding="utf-8"))["phrases"])


# ---- 장면별 작성 안내 (2026-12-17 Phase 2) ----
# 새 필드·상태 없이 이미 있는 값(단계·사실값·활동 코드·사진 subject·설명·보호자 메모)으로 코드가 장면을 고르고,
# 그 장면의 시작 칸·문장 수·쓸 수 있는 근거를 프롬프트 {guide}로 넘긴다. 저장하지 않는다.
EVENT_CHANGE_KINDS = {"sprouted", "flowered", "more_leaves"}
SCENE_STRATEGIES = {  # Phase 2.3: 프롬프트의 장면별 설명을 없애고 여기 한 줄로 합쳤다
    "A": ("성장 발견형", "오늘 눈에 띄는 식물 모습으로 시작합니다."),
    "B": ("아이 중심형", "아이가 한 구체적인 행동으로 시작합니다."),
    # Phase 4: "C 식물 비교형"(지난 기록과 달라진 점으로 시작)은 없앴다. 비교로 시작하는 일기가 "3일 전에는 ~"의 반복이 됐다.
    # 지난 기록은 오늘 장면 뒤에 붙일 수 있는 선택 정보다(draft_guide). 장면 기호는 바꾸지 않는다
    "D": ("가족 활동형", "누가 무엇을 했는지로 시작하고, 아이와 다른 사람이 한 일을 나눠 씁니다."),
    "E": ("수확 회상형", "수확하거나 맛본 순간으로 시작합니다."),
}
# 사진 설명의 아이 동작(현재형). 보기만 하는 말(살펴보·바라보·지켜보)과 결과만 보이는 말(담긴·심어진)은 넣지 않는다
DESC_ACTION = re.compile(
    r"붓|부어|넣|가리키|가리켜|만지|맛보|먹|재고|재 |재는|대고|자르|잘라|따고|따서|따 |따는|담고|담아|담는|들고|맡|냄새"
    r"|돋보기|그림|그려|그리는|세고|세어|심고|심는|심어 주|뿌리고|뿌려|분무|잡고|쓰다듬|손뼉|박수|옮기|꽂|씻|건네|들어 올"
    r"|물을 주|물뿌리개|다듬|올려|올리|이용해|이용하여|사용해|사용하여|(?<![가-힣])자(?:로|를) "
)
DESC_OTHER_SUBJECT = re.compile(r"어른|엄마|아빠|보호자|가족|다른 사람|손이")
DESC_CHILD_SUBJECT = re.compile(r"아이(?:가|는|도)")
DESC_CHILD_WORD = re.compile(r"아이(?![콘템디])")
JOINT_WORD = re.compile(r"함께|같이")
# 함께 한 동작의 열쇠를 아이 동작과 맞추려고 '어른과 함께'·'어른이 아이와 같이' 같은 말을 걷어 낸다
JOINT_PHRASE = re.compile(
    r"(?:아이|어른|엄마|아빠|보호자|가족|다른 사람(?:의 손)?)(?:이|가|은|는|와|과|이랑|랑|하고)?\s*(?:함께|같이)?\s*"
)
DESC_PLANT = re.compile(r"잎|싹|꽃|봉오리|줄기|열매|토마토|키트|구멍")


def _description_clauses(description: str) -> list[tuple[str, str | None]]:
    """설명을 절로 나누고 절마다 주어(child/other/None)를 붙인다. 주어가 없는 절은 앞 절의 주어를 잇는다.
    1차 분석은 아이 손을 "아이가", 화면 밖 손을 "다른 사람의 손이"로 쓴다(understand.txt). 두 주어가 한 절에 있으면 앞의 것을 쓴다."""
    text = re.sub(r"아이(?:의)? 손이", "아이가", description)
    result: list[tuple[str, str | None]] = []
    subject: str | None = None
    for clause in re.split(r"[,.]\s*|(?<=고)\s+|(?<=며)\s+|(?<=서)\s+", text):
        if not clause.strip():
            continue
        child, other = DESC_CHILD_SUBJECT.search(clause), DESC_OTHER_SUBJECT.search(clause)
        if child and (not other or child.start() < other.start()):
            subject = "child"
        elif other:
            subject = "other"
        result.append((clause, subject))
    return result


# V2.2(2026-12-19): 아이가 하는 일이 '보기'뿐인 사진. 설명의 보는 동작과 같은 갈래의 말만 일기에 남긴다
# (설명 "살펴보고" → 일기 "살펴봤어요"는 남기고 "바라봤어요"는 뺀다). 다른 동작이 있으면 보기만 한 줄은 지금처럼 뺀다
LOOK_FAMILIES = {
    "살펴": re.compile(r"살펴|살폈"),
    "들여다": re.compile(r"들여다"),
    "관찰": re.compile(r"관찰"),
    "바라": re.compile(r"바라보|바라봤"),
}
# 아이 표정 낱말. '갸웃'처럼 낱말 가운데의 '웃'과 '웃지 않고'·'안 웃고' 같은 부정은 표정이 아니다(V2.2 독립 리뷰)
SMILE_WORD = re.compile(r"(?<![가-힣])(?<!안\s)(?:웃(?!지\s*(?:는|도)?\s*(?:않|못|말))|미소)")
SURPRISE_WORD = re.compile(r"(?<![가-힣])(?<!안\s)놀(?:라|란|랐)(?!지\s*(?:는|도)?\s*(?:않|못))")


def _child_look_families(analysis: dict[str, Any]) -> set[str]:
    """사진 설명에서 주어가 아이인 보는 동작의 갈래. 아이의 다른 동작(DESC_ACTION)이 하나라도 있으면 빈 집합이다."""
    families: set[str] = set()
    for photo in analysis.get("photos") or []:
        if not isinstance(photo, dict):
            continue
        for clause, subject in _description_clauses(str(photo.get("description") or "")):
            if subject != "child":
                continue
            if DESC_ACTION.search(clause):
                return set()
            families |= {name for name, pattern in LOOK_FAMILIES.items() if pattern.search(clause)}
    return families


def _child_clause_has(text: str, word: re.Pattern, memo: bool = False) -> bool:
    """주어가 아이인 절(_description_clauses)에 그 낱말이 있는지. 다른 사람의 표정은 아이의 근거가 아니다.
    보호자 메모는 주어를 흔히 빼므로 주어가 없는 절도 아이의 것으로 본다(memo=True)."""
    return any(
        word.search(clause) and (subject == "child" or (memo and subject is None))
        for clause, subject in _description_clauses(text)
    )


def _child_expression(analysis: dict[str, Any], parent_context: str = "") -> str | None:
    """근거가 있는 아이 표정: "smile" | "surprise" | None. parent_context는 이름을 {아이}로 가린 메모다.
    근거: 사진 설명·메모에서 주어가 아이인 절의 표정 낱말, 또는 child_emotion. child_emotion은 Cloud Vision이
    child·both 사진의 '어느 얼굴'에서든 기쁨·놀람 가능성을 본 값이라(understand_photos_node) 아이 얼굴인지 모른다.
    그래서 사진 설명에 다른 사람이 없을 때만 근거로 쓴다. 웃음이 놀람보다 먼저다."""
    memo = parent_context.replace("{아이}", "아이")
    photos = [photo for photo in analysis.get("photos") or [] if isinstance(photo, dict)]
    for kind, word, emotion in (("smile", SMILE_WORD, "joy"), ("surprise", SURPRISE_WORD, "surprise")):
        if _child_clause_has(memo, word, memo=True):
            return kind
        for photo in photos:
            description = str(photo.get("description") or "")
            if _child_clause_has(description, word):
                return kind
            others = DESC_OTHER_SUBJECT.search(re.sub(r"아이(?:의)? 손이", "아이가", description))
            if photo.get("child_emotion") == emotion and not others:
                return kind
    return None


# 식물 부위 갈래. 근거에 서로 다른 부위가 둘 이상 보이면(잎과 열매처럼) 식물 모습을 한 문장 더 쓸 수 있다(선택)
PLANT_PARTS = (re.compile(r"잎|싹"), re.compile(r"줄기|꽃대"), re.compile(r"봉오리"), re.compile(r"꽃(?!봉오리|대)"), re.compile(r"열매"))


def _plant_part_count(analysis: dict[str, Any]) -> int:
    texts = [str(photo.get("description") or "") for photo in analysis.get("photos") or [] if isinstance(photo, dict)]
    texts.append(str(analysis.get("stage_reason") or ""))
    joined = " ".join(texts)
    return sum(1 for pattern in PLANT_PARTS if pattern.search(joined))


ACTION_AUX = re.compile(r"^(?:있|하고|해|주|보)")
HOLD_KEY = {"들고", "쥐고", "잡고", "들어"}


def _action_key(clause: str) -> str:
    """같은 동작인지 가르는 열쇠: 고정 동작 코드(물 주기·자로 재기 등)가 있으면 코드, 없으면 마지막 동사의 앞 두 글자."""
    codes = _child_action_codes([clause if DESC_CHILD_SUBJECT.search(clause) else "아이가 " + clause])
    if codes:
        return codes[0]
    words = [w for w in re.findall(r"[가-힣]+", clause) if not ACTION_AUX.match(w)]
    return words[-1][:2] if words else clause


def scene_evidence(state: AgentState, analysis: dict[str, Any]) -> dict[str, Any]:
    """사진 설명에서 아이 행동·다른 사람의 행동·식물 모습이 있는지 찾는다. 장면 고르기와 근거 칸 수에 쓴다."""
    photos = [photo for photo in analysis.get("photos") or [] if isinstance(photo, dict)]
    descriptions = [str(photo.get("description") or "") for photo in photos]
    shows_child = _photos_show_child({"analysis": analysis})
    if shows_child is None:
        shows_child = any(DESC_CHILD_SUBJECT.search(text) for text in descriptions)
    plant_base = PRODUCT_NAME.sub(lambda m: m.group("base"), str((state.get("cultivation") or {}).get("plant_name", ""))).strip()
    plant_words = re.compile(DESC_PLANT.pattern + (f"|{re.escape(plant_base)}" if plant_base else ""))
    child_actions, other_actions, joint_actions = [], [], []
    for text in descriptions:
        keys = []
        for clause, subject in _description_clauses(text):
            if not DESC_ACTION.search(clause):
                continue
            # 2026-12-20: 아이와 다른 사람이 '함께' 한 동작은 한 칸이다. 아이 칸과 다른 사람 칸에 나눠 넣으면
            # "아이가 부모님과 함께 넣었어요. / 부모님도 아이와 함께 넣었어요."처럼 같은 일을 주어만 바꿔 두 번 썼다(에뮬 심기 사진)
            if shows_child and JOINT_WORD.search(clause) and DESC_OTHER_SUBJECT.search(clause) and DESC_CHILD_WORD.search(text):
                key = _action_key("아이가 " + JOINT_PHRASE.sub("", clause))
                if key not in joint_actions:
                    joint_actions.append(key)
            elif subject == "child":
                keys.append(_action_key(clause))
            elif subject == "other":
                other_actions.append(clause)
        # 2026-12-20: 사진 두 장에 같은 동작(물 붓기 두 번)이면 칸 하나. 칸이 둘이면 같은 행동을 두 문장으로 썼다.
        # "물병을 들고 물을 붓고"의 들고는 뒤 동작의 준비라 같은 사진에 다른 동작이 있으면 세지 않는다
        if any(key not in HOLD_KEY for key in keys):
            keys = [key for key in keys if key not in HOLD_KEY]
        child_actions.extend(key for key in keys if key not in child_actions)
    # 함께 한 동작과 같은 아이 동작(같은 사진이든 다른 사진이든)은 함께 칸 하나로 쓴다
    child_actions = [key for key in child_actions if key not in joint_actions]
    return {
        "shows_child": bool(shows_child),
        "child_actions": len(child_actions) if shows_child else 0,
        "other_action": bool(other_actions),
        "joint_action": bool(joint_actions),
        "plant_views": sum(1 for text in descriptions if plant_words.search(text)),
        "tasting": "harvest_taste" in (analysis.get("activities") or [])
        or any(re.search(r"맛보|먹", text) for text in descriptions),
        "child_looks": bool(shows_child) and bool(_child_look_families(analysis)),
        "plant_parts": _plant_part_count(analysis),
    }


def draft_guide(
    state: AgentState, analysis: dict[str, Any], facts: dict[str, str], parent_context: str, is_free_record: bool
) -> dict[str, Any]:
    """장면·쓰는 순서·문장 수·쓸 수 있는 정보·쓰지 않을 것(Phase 4 경험 중심).
    우선순위: 오늘 사진 속 아이의 구체적 행동 → 오늘 식물의 눈에 띄는 모습 → 오늘 실제로 본 특별한 경험 →
    (필요할 때만) 지난 기록 하나. 모두 쓰게 하지 않는다. 첫 관찰은 그날의 경험으로 담고 비교는 선택 사항이다."""
    evidence = scene_evidence(state, analysis)
    step = state.get("step", "plant")
    first = facts.get("처음 달성한 단계")
    planting = facts.get("심은 지 며칠째") == "심은 날"
    past = "지난 기록 모습" in facts or "재배 기억" in facts or "change" in analysis
    joint = evidence["joint_action"]
    child_action = evidence["child_actions"] > 0
    child_look = not child_action and not joint and evidence["child_looks"]
    expression = _child_expression(analysis, parent_context) if evidence["shows_child"] else None
    family = (evidence["other_action"] or joint) and evidence["shows_child"]
    flower = _is_flower(state)
    descriptions = [str(p.get("description") or "") for p in analysis.get("photos") or [] if isinstance(p, dict)]
    # 수확 단계 ≠ 수확한 일(Phase 4). 수확 회상형은 오늘 사진에 수확·맛보기 근거가 있을 때만 고른다.
    # 예전에는 수확 단계를 처음 달성한 날이면 따지 않은 날(초록 열매)에도 수확 회상형이 됐다(장면 N4-05)
    harvest_done = not flower and _harvest_evidence(descriptions, analysis.get("activities") or [])
    # 앞선 기록을 모르면(다시 쓰기 조회 실패) 처음 수확으로 보지 않는다
    first_harvest = harvest_done and not _past_records_unknown(state) and not any(
        isinstance(item, dict) and item.get("harvest") for item in state.get("memory_records") or []
    )
    # V2 분량 정책. 비교는 분량 하한에 포함하지 않는다.
    if not is_free_record and step == "harvest" and harvest_done:
        scene, (low, high) = "E", ((4, 4) if first_harvest else (3, 3))
    elif planting or first:
        scene, (low, high) = ("D" if family and planting else "B" if child_action else "A"), (3, 4)
    elif family:
        scene, (low, high) = "D", (3, 4)
    elif child_action:
        scene, (low, high) = "B", (3, 4)
    else:
        # V2.2: 식물만 있는 날도 선택 칸(마무리·다른 부위)이 있으면 3문장까지 쓸 수 있다. 하한은 그대로 칸 수다
        scene, (low, high) = "A", (2, 3)
    # 쓸 수 있는 정보를 칸으로 센다. 칸 하나에 문장 하나이고, 문장 수는 칸 수를 넘지 않는다(Phase 2.3).
    # 식물 모습은 근거가 몇 개든 한 칸이다(V2.2: 서로 다른 부위가 보이면 선택 칸 하나를 더한다).
    # 순서는 우선순위대로다(아이 행동 → 표정 → 식물 → 경험 → 메모·날짜 → 선택 칸)
    units: list[str] = []
    optional = attached = 0
    if joint:
        units.append("아이와 부모님이 함께 한 일(한 문장에 '{아이}가 부모님과 함께 …'처럼 쓰고, 같은 일을 주어만 바꿔 다시 쓰지 않음)")
    if child_action:
        units.extend(["아이의 행동(사진 설명에서 주어가 아이인 동작, 적힌 단계까지만)"] * min(evidence["child_actions"], 2))
    elif child_look:
        # V2.2: 아이가 보기만 하는 사진에서 그 모습을 지우면 아이가 일기에서 사라진다(개발 12장면 A01·A07)
        units.append("아이가 보는 모습(사진 설명의 보는 동작 그대로, 무엇을 보는지 넣어서)")
    if expression:
        # V2.2: 표정은 근거가 있으면 날과 상관없이 쓸 수 있다(예전에는 심은 날·처음 달성한 날만, 개발 12장면 B08).
        # 독립 리뷰: 선택 칸이다. 하한에 넣지 않아 표정을 매번 쓰게 하거나 행동보다 앞세우지 않는다
        # 2026-12-20: 표정은 행동 문장에 붙이는 말이라 문장 칸으로 세지 않는다. 세면 남는 칸에 같은 보기·물 붓기를
        # 한 번 더 썼다(시연 재배 합성 재현 12/7·12/17)
        attached += 1
        units.append("선택: 아이의 표정(" + ("웃는 얼굴" if expression == "smile" else "놀란 얼굴")
                     + ". 행동 문장에 짧게 붙이고, 쓰지 않아도 됨)")
    if evidence["other_action"]:
        units.append("다른 사람의 행동(아이와 다른 문장에. 어른이든 손만 보이든 '부모님'으로, 높이지 않고)")
    if analysis.get("stage_reason") or evidence["plant_views"]:
        units.append("오늘 식물 모습(사진 설명과 stage_reason을 합쳐 한 번만, stage_reason 문장을 그대로 옮기지 않음"
                     + (", 오늘 처음 보인 모습이 있으면 그것)" if first else ")"))
        if evidence["plant_parts"] >= 2:
            optional += 1
            units.append("선택: 앞 문장과 다른 부위의 식물 모습(잎 다음 열매처럼, 같은 모습을 바꿔 쓰지 않음)")
    if evidence["tasting"] and step == "harvest" and not child_action:
        units.append("수확하거나 맛본 장면(사진 설명에 있는 만큼만)")
    if parent_context.strip():
        units.append("보호자 메모")
    if planting:
        units.append("심은 날이라는 것(한 번만)")
    if "다음에 올 일" in facts:
        units.append("다음에 올 일(마지막에 짧게)")
    # 지난 기록은 선택 정보다(Phase 4). 칸 수(최소 문장 수)에 넣지 않고, 쓰지 않았다고 다시 쓰게 하지 않는다
    if past:
        optional += 1
        units.append("선택: 지난 모습 하나와 오늘 모습 잇기(자연스럽게 이어질 때만 한 문장, 날짜·기록 이야기 없이)")
    if first:
        units.append(f"처음 눈에 띈 모습이나 경험({first}). 오늘 모습과 겹치면 한 문장에 합칩니다.")
    # V2.2: 보호자의 가벼운 궁금함·기대 한 문장(선택). "다음에 올 일"이 마무리를 맡는 날과 자유 기록에는 두지 않는다.
    # 2026-12-20: 보통 날에도 두면 연속 기록 10편 중 6편이 "…궁금해요"로 끝났다(시연 재배 합성 재현). 새 단계를 처음
    # 맞은 날과 첫 수확 날에만 둔다. 지난 일기 본문은 넘기지 않으므로(load_context) 날로만 가른다
    if not is_free_record and "다음에 올 일" not in facts and (first or first_harvest):
        optional += 1
        units.append("선택 마무리: 지금 보이는 모습에 대한 보호자의 가벼운 궁금함이나 기대 한 문장(쓰지 않아도 됨)")
    required_units = len(units) - optional - attached
    high = max(1, min(high, required_units + optional))
    low = max(1, min(low, required_units, high))
    avoid = []
    if not evidence["shows_child"]:
        avoid.append("아이의 행동이나 표정: 사진에 아이가 없습니다")
    elif not child_action and not child_look:
        avoid.append("'살펴봤어요'·'관찰했어요'처럼 아이가 보기만 한 문장")
    if evidence["shows_child"] and not expression:
        avoid.append("아이의 표정('웃으며', '미소', '놀란 얼굴'): 사진 설명에 아이의 표정이 없습니다")
    elif expression == "surprise":
        avoid.append("'웃으며'·'미소': 근거에 있는 표정은 놀란 얼굴입니다")
    if not past:
        avoid.append("지난 모습과의 비교('지난번엔', '더 자라'): 견줄 근거가 없습니다")
    # Phase 4.2: 날짜·기간은 앱이 보여 준다. 심은 날에도 "심은 지 N일째"는 쓰지 않는다("심은 날"은 정보 칸에 있음)
    avoid.append("날짜와 기간('심은 지 N일째', 'N일 전', 'N일 만에')과 기록 이야기('지난 기록과 비교하면', '이전 기록에서는')")
    if not is_free_record and not flower and step == "harvest" and not harvest_done:
        avoid.append("수확했다·땄다·맛봤다는 말과 수확 권유: 오늘 사진에는 수확한 모습이 없습니다")
    if flower and step == "harvest":
        avoid.append("'수확'이라는 말: 꽃 키트는 꽃을 보는 시기입니다")
        if not _bloom_seen(_bloom_texts(state)):
            avoid.append("꽃이 피었다는 말: 오늘 근거에는 꽃봉오리까지만 있습니다")
    name, order = SCENE_STRATEGIES[scene]
    # 재배 시작 장면(아이가 씨앗 키트를 넣는 첫 기록)만 작성 안내를 바꾼다. 그 밖의 장면은 V2.2 그대로다
    start = _kit_start(state, analysis, facts, is_free_record, descriptions)
    if start:
        return _kit_start_guide(scene, name, start, expression, parent_context, first, avoid)
    return {
        "장면": f"{scene} {name}",
        "쓰는 순서": order,
        "문장 수": f"{low}문장" if low == high else f"{low}~{high}문장",
        "길이": "90~130자 안팎(근거가 모자라면 더 짧게)" if low >= 3 else "근거만큼(길이를 채우려고 늘이지 않음)",
        **({"꼭 쓸 것": [f"오늘 눈에 띈 모습이나 경험({first}). 시점은 단정하지 않습니다."]} if first else {}),
        "쓸 수 있는 정보": units,
        "쓰지 않을 것": avoid,
    }


# 재배 시작 장면(2026-12-19). 실제 앱의 청치마상추 키트 설치 일기가 "{아이}가 어른과 함께 … 넣었어요. {아이}가 … 붓고 있어요.
# 키트의 모든 구멍이 비어 있고 아직 싹은 보이지 않아요."처럼 분석 결과를 늘어놓았다. 이 장면만 "재배 시작 → 아이가 한 일 →
# 가벼운 기대" 순서로 쓰게 한다. 판단은 이미 있는 값(사실값의 심은 날, 성장 단계, 앞선 기록, 사진 설명의 아이 절)만 쓴다.
# 씨앗 키트를 넣는 동작(아이 혼자 또는 아이가 다른 사람과 함께 주어인 끝낸 절). MEMORY_ACTIONS의 plant_kit은 "씨앗 키트를 틔운 미니 기기에 넣고"처럼
# 사이 낱말이 많으면 놓치지만, 재배 기억에 쓰는 값이라 바꾸지 않고 이 장면 판단에만 넓게 본다
# 키트 자체가 목적어일 때만(키트를/키트도 … 넣다). "키트 구멍에 씨앗을 넣다"처럼 다른 목적어가 끼면 키트 설치가 아니다
KIT_PUT = re.compile(r"키트(?:를|도)\s(?:(?![을를]\s).)*?(?:넣|끼우|끼워|꽂)")
# 아이가 다른 사람과 함께 넣은 공동 행동(재배 시작 분기 안에서만 쓴다. 공통 아이 행동 추출은 그대로)
KIT_TOGETHER = re.compile(
    r"(?:아이(?:가|는)\s+(?:어른|엄마|아빠|보호자|가족|다른 사람)(?:과|와|이랑|랑|하고)"
    r"|아이(?:와|랑|하고)\s+(?:어른|엄마|아빠|보호자|가족|다른 사람)(?:이|가))\s+(?:함께|같이)"
)
# 교체·다시 넣기 근거가 적혀 있으면 심은 날·첫 기록이어도 시작 장면으로 보지 않는다
KIT_REDO = re.compile(r"다시|교체|바꾸|바꿔|바꿨|기존|원래|재설치")


def _kit_start(
    state: AgentState, analysis: dict[str, Any], facts: dict[str, str], is_free_record: bool, descriptions: list[str]
) -> dict[str, bool] | None:
    """재배를 시작하는 장면인지. 모두 맞을 때만 값을 돌려준다(아니면 None → V2.2 작성 안내 그대로).
    - 보호자 시점, 성장 기록(자유 기록 아님), 단계가 씨앗 심기·싹 기다리기(성장 단계 판정은 그대로 쓴다)
    - 사진 설명에 아이가 씨앗 키트 자체를 기기에 넣는 끝낸 동작. 아이 혼자(alone) 또는 아이가 다른 사람과 '함께'(together)만
      인정한다. 다른 사람만 넣었거나 아이가 지켜본 절, 키트 구멍에 씨앗을 넣는 절, 교체·다시 넣기 근거가 있으면 뺀다
    - 시작 근거: 심은 날이거나, 이 재배에 앞선 기록이 없다(앞선 기록을 모르면 시작으로 보지 않는다).
      앞선 기록이 있으면 키트 교체·다시 넣기일 수 있어 뺀다. 날짜 단정("오늘부터")은 심은 날에만 허용한다"""
    if is_free_record or (state.get("user") or {}).get("tone") == "child" or state.get("step") not in ("plant", "wait"):
        return None
    clauses = [(clause, subject) for clause, subject in _done_clauses(descriptions) if KIT_PUT.search(clause)]
    alone = any(subject == "child" and not DESC_OTHER_SUBJECT.search(clause) for clause, subject in clauses)
    together = any(KIT_TOGETHER.search(clause) for clause, _subject in clauses)
    if not (alone or together):
        return None
    memo = str(state.get("parent_context") or "")
    if any(KIT_REDO.search(clause) for clause, _subject in clauses) or ("키트" in memo and KIT_REDO.search(memo)):
        return None
    planting = facts.get("심은 지 며칠째") == "심은 날"
    first_record = not _past_records_unknown(state) and not state.get("memory_records") and not state.get("previous_record_date")
    if not (planting or first_record):
        return None
    texts = descriptions + [str(analysis.get("stage_reason") or "")]
    return {
        "planting": planting,
        "together": not alone,
        "water": "water" in _child_action_codes(descriptions),
        "sprout_seen": _affirmed(texts, re.compile(r"싹|떡잎")),
    }


def _kit_start_guide(
    scene: str, name: str, start: dict[str, bool], expression: str | None, parent_context: str, first: str | None,
    avoid: list[str],
) -> dict[str, Any]:
    """재배 시작 장면의 작성 안내. 장면 기호는 V2.2 값 그대로 두고 쓰는 순서·칸·예시만 바꾼다.
    빈 구멍·싹 없음·놓인 키트는 단계 판단 근거로만 쓰고(분석·검증은 그대로) 일기 칸에는 넣지 않는다."""
    when = ("오늘부터 {아이}와 무엇을 키우기 시작했는지(심은 날)" if start["planting"]
            else "{아이}와 무엇을 키우기 시작했는지('오늘부터'·날짜 없이. 오늘 시작했다고 단정하지 않음)")
    units = [f"재배의 시작: {when}. 한 문장",
             ("아이가 한 일: 키트는 다른 사람과 '함께' 넣었다고 쓰고 아이 혼자 넣었다고 쓰지 않음. 누구와 함께인지는 쓰지 않음("
              if start["together"] else "아이가 직접 한 일: 사진 설명에서 주어가 아이인 동작만(")
             + "키트 넣기" + ("·물 붓기" if start["water"] else "")
             + "). 여러 동작은 한 문장에 자연스럽게 잇고 아이 이름은 한 번만, 과거형으로"]
    optional = 0
    if expression:
        optional += 1
        units.append("선택: 아이의 표정(" + ("웃는 얼굴" if expression == "smile" else "놀란 얼굴") + ". 행동 문장에 짧게 붙이고, 쓰지 않아도 됨)")
    if parent_context.strip():
        units.append("보호자 메모")
    units.append("마무리: 앞으로에 대한 보호자의 가벼운 기대 한 문장"
                 + ("(이미 싹이 보이니 새싹을 기다린다는 말은 쓰지 않음)" if start["sprout_seen"]
                    else "(\"다음에 올 일\"이 있으면 이 문장 하나로 함께 씁니다)"))
    count = len(units) - optional
    put = "씨앗 키트를 함께 " if start["together"] else "직접 씨앗 키트를 "
    action = put + ("넣고 물도 부어 봤어요" if start["water"] else "기기에 넣어 봤어요")
    example = (("오늘부터 " if start["planting"] else "") + "{아이}와 바질을 키우기 시작했어요. {아이}가 " + action + ". "
               + ("작은 잎이 어떻게 자라날지 기대돼요." if start["sprout_seen"] else "작은 새싹이 올라오는 날이 벌써 기다려져요."))
    return {
        "장면": f"{scene} {name}",
        "쓰는 순서": "아이와 이 식물을 키우기 시작한 일로 시작하고, 아이가 직접 한 일, 가벼운 기대 순서로 씁니다.",
        "문장 수": f"{count}문장" if count == 3 else f"3~{count}문장",
        "길이": "60~110자 안팎",
        **({"꼭 쓸 것": [f"오늘 눈에 띈 모습이나 경험({first}). 시점은 단정하지 않습니다."]} if first else {}),
        "쓸 수 있는 정보": units,
        "문체 예시(다른 식물. 낱말을 옮기지 말고 사진에 있는 동작만)": example,
        "쓰지 않을 것": avoid + [
            "키트·구멍 설명('구멍이 비어 있어요', '아직 싹이 보이지 않아요', '키트가 놓여 있어요', '설치되어 있어요', '발아 전')",
            "다른 사람의 행동과 '어른과 함께'·'누군가'(사진만으로는 누구인지 모릅니다). 보호자가 키트를 넣거나 물을 부었다는 말",
            "싹이 나는 날짜 예측, 잘 자랄 거라는 보장, 아이의 마음·생각, 하지 않은 대화·약속·계획, 관리 방법, 동화 같은 말",
        ],
    }


def _is_free_record(state: AgentState) -> bool:
    return state.get("mode") == "free" or (state.get("record") or {}).get("kind") == "free"


def _writer_analysis(state: AgentState) -> dict[str, Any]:
    """일기 작성 모델에 넘기는 분석(draft_request의 "analysis"). 꽃이 핀 근거처럼 '쓸 수 있는가'를 가르는 판단은
    모두 이 값(+보호자 메모)으로 한다(Phase 4.1). 예전에는 재배 기억·처음 달성 표현은 저장된 분석 전체(넘기지 않는
    단계 근거·change 포함)를, 작성 안내는 이 값을 봐서 N3-05에서 "꽃봉오리 기록과 잇기"와 "피었다는 말 금지"가 함께 나왔다.
    사실값(draft_facts)에 기대지 않는다(사실값의 처음 달성 표현이 이 값을 쓰므로). 처음 달성 여부는 _newly_reached로 직접 본다."""
    analysis = state.get("analysis") or (state.get("record") or {}).get("analysis") or {}
    # change(지난 사진과의 비교)는 일기에 넘기지 않는다. 대부분 "지난 기록보다 더 풍성해졌어요"처럼 어느 날에나 맞는
    # 말이라 매 일기에 같은 문장이 됐다. 비교는 변화가 큰 날에만 사실값 "지난 기록 모습"으로 넘긴다(2026-12-16).
    draft_analysis = {key: value for key, value in analysis.items() if key not in {"care_note", "change"}}
    is_free_record = _is_free_record(state)
    # 사진 설명·근거에 남은 등록 이름도 일기용 이름으로 넘긴다(저장된 분석은 그대로). 화질 점수는 글쓰기에 쓰지 않아 뺀다
    plant_name = str((state.get("cultivation") or {}).get("plant_name", ""))
    if isinstance(draft_analysis.get("photos"), list):
        draft_analysis["photos"] = [
            {
                key: (normalize_plant_name(value, plant_name) if key == "description" and isinstance(value, str) else value)
                for key, value in photo.items() if key not in {"sharpness", "brightness"}
            } if isinstance(photo, dict) else photo
            for photo in draft_analysis["photos"]
        ]
    if isinstance(draft_analysis.get("stage_reason"), str):
        draft_analysis["stage_reason"] = normalize_plant_name(draft_analysis["stage_reason"], plant_name)
    # 이 기록의 단계가 수확이 아닌데 활동이 수확(harvest_taste)이면 분석과 단계가 충돌한다.
    # 솎아주기 같은 관리를 수확으로 쓰지 않도록 일기에는 그 활동 코드를 넘기지 않는다(저장된 분석 결과는 그대로).
    activities = draft_analysis.get("activities")
    if not is_free_record and state.get("step") != "harvest" and isinstance(activities, list) and "harvest_taste" in activities:
        draft_analysis["activities"] = [code for code in activities if code != "harvest_taste"]
    # 수확 단계의 보통 날은 단계 근거를 넘기지 않는다(_sends_stage_reason). 근거 없는 '자랐어요'는 check_draft가 막는다.
    # 처음 달성 여부는 사실값의 "처음 달성한 단계"와 같은 기준이다(자유 기록·날짜를 알 수 없는 기록은 처음 달성이 아니다)
    record_date = str((state.get("record") or {}).get("record_date", ""))[:10]
    newly_reached = (
        not is_free_record
        and bool(record_date)
        and _valid_day(state)
        and _newly_reached(state, state.get("step", "plant"), record_date)
    )
    if not is_free_record and not _sends_stage_reason(state, newly_reached):
        draft_analysis.pop("stage_reason", None)
    # change는 사건형(싹이 텄다·꽃이 폈다·잎이 늘었다)이고 단계 근거를 넘기는 날(단계를 믿는 날)에만 넘긴다.
    # held-out 90건 중 grew 42·similar 34는 어느 날에나 맞는 말이라 계속 뺀다(2026-12-17 Phase 2, 00-audit-and-plan.md 6절 C)
    # Phase 2.3: 꽃 키트의 수확 단계 보통 날(단계 근거를 넘기지 않는 날)에도 flowered(꽃이 새로 핌)는 넘긴다.
    # 첫 꽃봉오리 날이 이미 '처음 달성한 날'이 되어 꽃이 핀 날에는 지난 기록과 달라진 점이 일기에 들어가지 못했다(파일럿 B08).
    # 잎이 늘었다(more_leaves) 같은 성장 변화는 그대로 넘기지 않는다(수확 단계의 반복 문제, 2026-12-16).
    change = analysis.get("change")
    flowered_today = (
        _is_flower(state) and state.get("step") == "harvest" and isinstance(change, dict) and change.get("kind") == "flowered"
    )
    if (
        not is_free_record
        and (draft_analysis.get("stage_reason") or flowered_today)
        and isinstance(change, dict)
        and change.get("kind") in EVENT_CHANGE_KINDS
        and isinstance(change.get("text"), str)
    ):
        draft_analysis["change"] = {"kind": change["kind"], "text": normalize_plant_name(change["text"], plant_name)}
    return draft_analysis


def _valid_day(state: AgentState) -> bool:
    """심은 날과 기록 날짜를 둘 다 읽을 수 있는지(draft_facts가 빈 값을 돌려주는 조건과 같다)."""
    try:
        date.fromisoformat(str((state.get("record") or {}).get("record_date", ""))[:10])
        date.fromisoformat(str((state.get("cultivation") or {}).get("planted_at", ""))[:10])
    except ValueError:
        return False
    return True


def draft_request(state: AgentState) -> dict[str, Any]:
    """write_draft가 draft_diary에 넘기는 값. Firestore를 건드리지 않아서 평가 스크립트(eval/run_demo_sequence.py)도 그대로 쓴다."""
    draft_analysis = _writer_analysis(state)
    is_free_record = _is_free_record(state)
    plant_name = str((state.get("cultivation") or {}).get("plant_name", ""))
    step = "자유 기록" if is_free_record else _diary_step_period(state)
    facts = draft_facts(state)
    # 지난 일기 본문은 예전 이름이 섞일 수 있어 넘기지 않는다(load_context). 대신 지난 기록의 단계 근거(AI가 쓴 한 줄,
    # 이름 없음)를 "겹치지 않게" 참고로 넘긴다. 사흘 간격 기록은 사진도 근거도 비슷해 첫 줄이 매번
    # "키트를 덮을 만큼 풍성하게"가 됐다(2026-12-16 시연 장면 10~12). 견주어 쓰는 날("지난 기록 모습")에는 넘기지 않는다.
    # Phase 4: 견주는 근거가 아니라 같은 표현을 피하는 참고다(프롬프트에 적음). 수확 단계 보통 날에도 사진 설명이
    # "키트를 덮을 만큼 풍성"을 되풀이하므로 그대로 넘긴다
    recent = list(state.get("recent_diaries", []))
    observation = state.get("previous_observation")
    if (
        not is_free_record
        and isinstance(observation, dict)
        and _safe_past_text(str(observation.get("stage_reason") or ""), state)  # 지난 기록 모습과 같은 검사(Phase 3.1)
        and "지난 기록 모습" not in facts
        and "재배 기억" not in facts  # 재배 기억을 잇는 날에는 겹치지 않게 하는 참고를 따로 넣지 않는다(Phase 3)
    ):
        recent.append(f"최근 식물 모습: {normalize_plant_name(observation['stage_reason'], plant_name)}")
    parent_context = mask_child_name(
        state.get("parent_context", ""),
        state.get("user", {}).get("call_name", ""),
        state.get("user", {}).get("child_name", ""),
    )
    return {
        "analysis": draft_analysis,
        "tone": state.get("user", {}).get("tone", "parent"),
        "step": step,
        "parent_context": parent_context,
        "recent_diaries": recent,
        "retry_feedback": state.get("draft_feedback", ""),
        "facts": facts,
        "guide": draft_guide(state, draft_analysis, facts, parent_context, is_free_record),
    }


def write_draft(state: AgentState) -> dict:
    if not _progress(state, "writing"):
        return {"active": False}
    attempt = state.get("draft_attempt", 0) + 1
    with timing.span("draft_request"):
        request = draft_request(state)
    if attempt > 1:
        call = "auto_rewrite"
        timing.increment("auto_rewrites")
    else:
        call = "user_redraft" if state.get("mode") == "redraft" else "initial"
    timing.set_attr(draft_attempts=attempt)
    with timing.span(
        "gemini_draft",
        call=call,
        attempt=attempt,
        retry_reason_code=draft_retry_reason(state.get("draft_feedback", "")) if attempt > 1 else None,
    ):
        candidate = draft_diary(**request)
    return {"draft_candidate": candidate, "draft_attempt": attempt}


MAX_DRAFT_CHARS = 1200
STAGE_REASON_MAX_CHARS = 40  # 화면 한 줄("AI 판단 · …")에 들어가는 길이. docs/05-agent.md도 40자 이내


def _display_stage_reason(state: AgentState):
    """기록에 저장해 화면에 보여 줄 stage_reason. 단계를 믿을 때만, 화면 한 줄에 들어가는 길이일 때만 저장한다.
    분석 결과(analysis)의 이유는 줄이지 않는다: 일기 초안(write_draft)이 그 관찰 내용을 참고한다.
    저장 값이 없으면 null이 아니라 필드를 지운다."""
    reason = state["analysis"].get("stage_reason")
    if (
        state.get("stage_trusted")
        and isinstance(reason, str)
        and reason.strip()
        and len(reason.strip()) <= STAGE_REASON_MAX_CHARS
    ):
        return reason.strip()
    return firestore.DELETE_FIELD


# 아이가 주어인 문장: "{아이}가 …", "{아이}는 …". "{아이}와 함께 세어 봐요" 같은 계획 문장은 남긴다.
CHILD_AS_SUBJECT = re.compile(r"\{아이\}(?:가|는)")
# 아이 시점(tone=child) 일기는 아이를 "내가", "나는"으로 쓴다. 이 말도 아이가 주어인 문장으로 본다(2026-12-17 Phase 2).
# Phase 2.1: 예전 정규식은 줄 첫머리(앞 낱말 하나까지)만 봐서 "오늘 아침 내가 물을 줬어요"를 놓치고,
# 동사 "나다"의 "잎이 나는 모습이에요"를 1인칭으로 잡았다(독립 리뷰). 이제 위치와 상관없이 찾되 "나는"만 따로 가린다.
# "내가·제가·저는"은 대명사로만 쓰여 낱말 단위로 어디서든 찾는다.
FIRST_PERSON = re.compile(r"(?:^|(?<=[\s,\"'“‘(]))(?:내가|제가|저는)(?=[\s,.!?]|$)")
NANEUN = re.compile(r"(?:^|(?<=[\s,\"'“‘(]))나는(?=[\s,.!?]|$)")
# "나는"이 동사(싹이 나는·새로 나는)인 경우: 바로 앞이 식물 부위+이/가이거나 "새로"·"계속" 같은 꾸밈말,
# 또는 바로 뒤가 꾸밈을 받는 말(모습·중·자리…). "냄새·향·소리"는 "꽃에서 나는 냄새"처럼 앞이 "~에서"일 때만 동사로 본다.
NANEUN_VERB_BEFORE = re.compile(
    r"(?:(?:잎|싹|새싹|떡잎|본잎|줄기|꽃|꽃봉오리|봉오리|뿌리|열매|순|새순|가지|움)(?:이|가)|새로|계속|자꾸|쑥쑥|하나둘)\s*$"
)
NANEUN_VERB_AFTER = re.compile(r"^\s*(?:모습|중|자리|곳|것|게|걸|데|순간|때|쪽|부분)")
NANEUN_SENSE_AFTER = re.compile(r"^\s*(?:냄새|향|소리)")


def _first_person(line: str) -> bool:
    """아이 시점 문장에 아이를 가리키는 1인칭 주어가 있는지. 문법을 다 알 수는 없어 정한 꼴만 본다(02-draft-quality.md 13절)."""
    if FIRST_PERSON.search(line):
        return True
    for match in NANEUN.finditer(line):
        before, after = line[:match.start()], line[match.end():]
        if NANEUN_VERB_BEFORE.search(before) or NANEUN_VERB_AFTER.search(after):
            continue
        if NANEUN_SENSE_AFTER.search(after) and re.search(r"에서\s*$", before):
            continue
        return True
    return False


def _child_tone(state: AgentState) -> bool:
    return (state.get("user") or {}).get("tone") == "child"


def _child_is_subject(check: str, state: AgentState) -> bool:
    return bool(CHILD_AS_SUBJECT.search(check) or (_child_tone(state) and _first_person(check)))


def _mentions_child(check: str, state: AgentState) -> bool:
    return "{아이}" in check or (_child_tone(state) and _first_person(check))


def _photos_show_child(state: AgentState) -> bool | None:
    """1차 분석의 사진 분류로 아이가 보이는지. 분류가 없으면 None(모름)."""
    photos = (state.get("analysis") or {}).get("photos") or []
    subjects = [photo.get("subject") for photo in photos if isinstance(photo, dict) and photo.get("subject")]
    if not subjects:
        return None
    return any(subject in {"child", "both"} for subject in subjects)


def _drop_absent_child_lines(text: str, state: AgentState) -> str:
    """사진에 아이가 없는데(모든 사진이 plant) 아이가 무엇을 했다고 쓴 줄은 뺀다. 지어낸 행동이기 때문이다.
    분류는 plant인데 사진 설명에 아이가 적혀 있으면(분류와 설명이 어긋남) 지우지 않는다. 실제 행동을 지우지 않기 위해서다."""
    if _photos_show_child(state) is not False:
        return text
    photos = (state.get("analysis") or {}).get("photos") or []
    if any(isinstance(photo, dict) and DESC_CHILD_SUBJECT.search(str(photo.get("description") or "")) for photo in photos):
        return text
    user = state.get("user", {})
    masked = mask_child_name(text, user.get("call_name", ""), user.get("child_name", ""))
    lines, masked_lines = text.split("\n"), masked.split("\n")
    if len(lines) != len(masked_lines):
        return text
    return "\n".join(line for line, check in zip(lines, masked_lines) if not _child_is_subject(check, state))


# 아이가 보기만 한 줄: "{아이}가 가까이에서 살펴봤어요". 가리키기·만지기·지켜보기 등 다른 동작이 있으면 남긴다.
LOOK_ONLY = re.compile(r"살펴보|살펴봤|살펴 봤|살폈|바라보|바라봤|들여다|관찰했|관찰하|관찰해")  # 관찰: Phase 2.3(파일럿 A07)
# 한 글자 어간("담", "따", "넣")은 "따뜻한"처럼 다른 낱말에도 들어 있어 동사 꼴로만 찾는다.
OTHER_ACTION = re.compile(
    r"가리키|가리켰|부었|붓|재 |재고|재어|재 봤|만지|만졌|맛보|맛봤|담았|담고|담아|담는|넣었|넣고|넣어|넣는|솎|지켜|들고|들어"
    r"|따서|따고|땄|따 |따는|따요|따 봤"
    # 2026-12-17 Phase 2: 향 맡기·돋보기 관찰·그림 그리기·손뼉 등 held-out·시연 장면에 나온 동작(00-audit-and-plan.md 6절 I)
    r"|맡|냄새|코를 대|돋보기|손뼉|박수|그림|그렸|그리며|그리는|세어|세 봤|셌|물을 주|물을 줬|심었|심고|뿌렸|뿌려"
    r"|쓰다듬|잡았|잡고|꽂|옮겨|옮겼|씻|먹었|먹어|먹고|다듬|올려|(?<![가-힣])자(?:로|를) "
)


def _drop_look_only_lines(text: str, state: AgentState) -> str:
    """프롬프트로 막아도 가끔 남는 '보기만 한' 아이 줄을 뺀다(2026-12-16 시연 사진 점검).
    V2.2: 사진 설명에서 아이가 한 일이 보기뿐이면(_child_look_families) 그 보는 동작과 같은 갈래의 줄은 남긴다.
    그 줄을 빼면 아이가 일기에서 사라졌다(개발 12장면 A01). 금지 표현("식물을 살펴봤어요")이 든 줄은 지금처럼 뺀다."""
    user = state.get("user", {})
    masked = mask_child_name(text, user.get("call_name", ""), user.get("child_name", ""))
    lines, masked_lines = text.split("\n"), masked.split("\n")
    if len(lines) != len(masked_lines):
        return text
    analysis = state.get("analysis") or {}
    families = _child_look_families(analysis) if _photos_show_child(state) is not False else set()
    # 독립 리뷰: 보는 동작 갈래만 맞으면 사진에 없는 대상("꽃봉오리를 살펴봤어요")도 남던 것을 막는다.
    # 줄에 든 식물 부위(PLANT_PARTS)는 사진 설명·단계 근거에도 있어야 한다. 도구는 DETAIL_CHECKS가 본다
    look_evidence = _description_text(state) + " " + str(analysis.get("stage_reason") or "")

    def grounded_look(check: str) -> bool:
        return (
            any(LOOK_FAMILIES[name].search(check) for name in families)
            and not any(phrase in check for phrase in banned_phrases())
            and not any(part.search(check) and not part.search(look_evidence) for part in PLANT_PARTS)
        )

    kept = [
        line for line, check in zip(lines, masked_lines)
        if not (
            _mentions_child(check, state)
            and LOOK_ONLY.search(check)
            and not OTHER_ACTION.search(check)
            and not grounded_look(check)
        )
    ]
    return "\n".join(kept) if kept else text


# 행동 앞에 붙은 웃음 꾸밈말("활짝 웃으며 ", "미소를 지으며 ", "웃는 얼굴로 "). 근거가 없으면 이것만 지우고 행동은 남긴다.
# 꾸밈말을 지운 뒤에도 표정 낱말(SMILE_WORD)이 남는 줄("활짝 웃었어요", "얼굴에 미소가 번졌어요")은 표정만 쓴 줄이라 뺀다
SMILE_MODIFIER = re.compile(
    r"(?<![가-힣])(?:(?:활짝|환하게|밝게|방긋|빙그레)\s*)?"
    r"(?:웃으며|웃으면서|웃는\s*얼굴로|미소를\s*(?:지으며|지으면서|띠며|띤\s*채로?)|미소\s*띤\s*얼굴로)\s+"
)


def _drop_unsupported_smile(text: str, state: AgentState) -> str:
    """아이의 웃음은 근거(_child_expression == "smile")가 있을 때만 남긴다(V2.2).
    예전에는 근거와 상관없이 심은 날·처음 달성한 날에만 '웃으며'를 남겨, 설명에 '웃으며'가 있는 보통 날의 표정을
    지우고(개발 12장면 B08) 근거 없는 날의 표정은 남겼다. 근거가 없으면 행동 앞의 웃음 꾸밈말만 지우고 행동은 남기며,
    표정만 쓴 줄은 뺀다."""
    user = state.get("user") or {}
    memo = mask_child_name(str(state.get("parent_context") or ""), user.get("call_name", ""), user.get("child_name", ""))
    if _child_expression(state.get("analysis") or {}, memo) == "smile":
        return text
    return _drop_lines(SMILE_MODIFIER.sub("", text), lambda line: bool(SMILE_WORD.search(line)))


# 자란 정도·변화를 말하는 표현과, 표현마다 사진 설명에서 찾을 근거. 단계 근거(stage_reason)가 없는 날에는
# 근거 없이 지어낸 말이다. 사진 설명에서 찾을 근거는 설명은 "풍성한", "무성하게", "커다란"처럼 꼴이 달라 어간으로 찾는다.
# 낱말별로 본다: 설명의 "잎이 풍성한"은 "풍성해요"의 근거지만 "키트를 덮을 만큼 자랐어요"의 근거는 아니다.
GROWTH_SUPPORT = (
    # "자라 있어요"는 지금 모습을 말하는 상태 표현이라 변화 주장으로 보지 않는다(2026-12-17 Phase 2)
    (re.compile(r"자랐|더 자라|자라서|자라 (?!있)"), re.compile(r"자라|자랐")),
    (re.compile(r"풍성해|무성해"), re.compile(r"풍성|무성")),  # 뜻이 같은 말끼리는 서로 근거가 된다
    (re.compile(r"커졌|더 커"), re.compile(r"커졌|커진|커다란")),
    # 수확한 날 "그릇에 담긴 잎이 줄어들었어요"처럼 지어낸 변화(2026-12-17 실제 모델 확인, 5회 중 1회)
    (re.compile(r"줄어들|줄었"), re.compile(r"줄어|줄었")),
)
GROWTH_FEEDBACK = (
    "오늘은 단계 근거(stage_reason)가 없어요. '자랐어요', '더 자라', '풍성해졌어요', '커졌어요', '줄어들었어요'처럼 "
    "자란 정도나 변화를 쓰지 말고, 사진 설명에 보이는 식물이나 잎의 모습만 써서 다시 작성하세요. "
    "예: '그릇에 비타민 잎이 담겨 있었어요.'"
)


def _unsupported_growth_line(line: str, descriptions: str) -> bool:
    return any(claim.search(line) and not support.search(descriptions) for claim, support in GROWTH_SUPPORT)


def _growth_check_descriptions(state: AgentState) -> str | None:
    """성장 표현을 검사할 날이면 사진 설명을 이어 붙여 돌려준다. 검사하지 않는 날은 None."""
    if not draft_facts(state):
        return None
    if draft_request(state)["analysis"].get("stage_reason"):  # 초안에 넘긴 근거가 있으면 성장 표현을 쓸 수 있다
        return None
    photos = (state.get("analysis") or {}).get("photos") or []
    return " ".join(str(photo.get("description", "")) for photo in photos if isinstance(photo, dict))


def _unsupported_growth(text: str, state: AgentState) -> bool:
    """단계 근거가 없는 날(단계를 믿지 못한 날·수확 단계의 보통 날)에 초안이 자란 정도나 변화를 쓴 경우.
    근거가 없으니 모델이 "3일 만에 더 자라 풍성해졌어요", "그릇에 가득 담길 만큼 자랐어요"처럼 지어냈다
    (2026-12-16 시연 장면 12, 5회 중 3회). 사진 설명에 같은 낱말이 있으면 근거가 있는 것으로 본다."""
    descriptions = _growth_check_descriptions(state)
    if descriptions is None:
        return False
    return any(_unsupported_growth_line(line, descriptions) for line in text.split("\n"))


def _drop_growth_lines(text: str, state: AgentState) -> str:
    """마지막 시도에도 남은 근거 없는 '자랐어요' 줄을 뺀다.
    식물만 찍은 날은 그 줄이 초안의 전부일 수 있다. 빈 초안으로 분석이 실패하지 않게 사실만 담은 한 줄로 바꾼다."""
    descriptions = _growth_check_descriptions(state)
    if descriptions is None:
        return text
    kept = "\n".join(line for line in text.split("\n") if not _unsupported_growth_line(line, descriptions))
    if kept == text or kept.strip():
        return kept
    plant = draft_facts(state).get("식물 이름") or "식물"
    return f"오늘도 {plant}의 모습을 사진에 담았어요."


@lru_cache(maxsize=1)
def context_limited_phrases() -> tuple[dict[str, str], ...]:
    """문맥이 맞을 때 한 번만 쓰는 표현(draft_banned_phrases.json "context_limited"). 조건이 안 맞으면 그 줄만 뺀다."""
    path = Path(__file__).resolve().parents[1] / "config" / "draft_banned_phrases.json"
    return tuple(json.loads(path.read_text(encoding="utf-8")).get("context_limited", []))


def _context_allows(condition: str, state: AgentState) -> bool:
    facts = draft_facts(state)
    if condition == "next_step":
        return "다음에 올 일" in facts
    if condition == "milestone":  # 심은 날·단계를 처음 달성한 날
        return _milestone(facts)
    if condition == "surprise":
        photos = [p for p in (state.get("analysis") or {}).get("photos") or [] if isinstance(p, dict)]
        return any(p.get("child_emotion") == "surprise" or re.search(r"놀라|놀란|신기", str(p.get("description") or "")) for p in photos)
    return False


def _drop_context_phrases(text: str, state: AgentState) -> str:
    """유형 2(그 문장만 뺌): 조건이 맞지 않는 표현, 또는 한 초안에 두 번째로 나온 표현이 든 줄을 뺀다."""
    rules = context_limited_phrases()
    if not rules:
        return text
    kept, used = [], 0
    for line in text.split("\n"):
        matched = [rule for rule in rules if rule.get("phrase") and rule["phrase"] in line]
        if matched:
            if used >= 1 or not all(_context_allows(rule.get("allow_when", ""), state) for rule in matched):
                continue
            used += 1
        kept.append(line)
    return "\n".join(kept) if any(line.strip() for line in kept) else text


# ---- 단계 이름·보호자 감정·같은 문장 (2026-12-17 Phase 2.3, 유형 2: 그 줄만 뺌) ----
# 앱 단계 이름이 드러난 줄("싹 기다리기 단계를 시작해요", "수확 단계에 도달했어요", "다음 단계로 넘어가요")
STAGE_NAME_LINE = re.compile(
    r"(?:씨앗 심기|싹 기다리기|새싹 만나기|잎이 자라요|수확|다음|새로운|새)\s*단계"
    r"|단계(?:에|로|를|가)\s*(?:처음(?:으로)?\s*)?(?:도달|들어|접어|넘어|진입|시작|올라)"
)
# 사진으로 알 수 없는 보호자의 감정. 보호자 메모에 같은 말이 있을 때만 남긴다(파일럿 B07 "대견하게 느껴져요")
PARENT_FEELING = re.compile(r"대견|기특|흐뭇|감격|벅차|벅찼|감동|행복해요|행복했어요|행복해했|행복한 마음")
DUPLICATE_MIN_CHARS = 8  # 이보다 짧은 줄은 다른 줄에 들어 있어도 같은 문장으로 보지 않는다


def _drop_lines(text: str, drop: Callable[[str], bool]) -> str:
    """조건에 맞는 줄을 뺀다. 모든 줄이 빠지면 원문을 돌려준다(빈 일기를 만들지 않음)."""
    kept = [line for line in text.split("\n") if not drop(line)]
    return "\n".join(kept) if any(line.strip() for line in kept) else text


def _sentence_key(line: str) -> str:
    return re.sub(r"[\s.,!?~…'\"“”‘’()]", "", line)


def _drop_duplicate_lines(text: str) -> str:
    """완전히 같은 줄(띄어쓰기·문장부호만 다른 줄)은 뒤의 것을, 다른 줄에 그대로 들어 있는 줄은 짧은 쪽을 뺀다.
    낱말이 비슷할 뿐 내용이 다른 줄(뜻이 같은지 코드가 알 수 없음)은 빼지 않는다. 바꿔 쓴 반복은 프롬프트가 맡는다."""
    lines = text.split("\n")
    keys = [_sentence_key(line) for line in lines]

    def duplicate(index: int) -> bool:
        key = keys[index]
        if not key:
            return False
        for other, other_key in enumerate(keys):
            if other == index or not other_key:
                continue
            if other_key == key and other < index:
                return True
            if len(key) >= DUPLICATE_MIN_CHARS and len(other_key) > len(key) and key in other_key:
                return True
        return False

    kept = [line for index, line in enumerate(lines) if not duplicate(index)]
    return "\n".join(kept) if kept else text


def _drop_style_lines(text: str, state: AgentState) -> str:
    """금지 표현 검사 뒤에 하는 유형 2: 단계 이름, 꽃 키트의 '수확', 수확하지 않은 날의 '수확'(Phase 4),
    메모에 없는 보호자 감정, 같은 문장."""
    memo = str(state.get("parent_context") or "")
    evidence = _description_text(state) + " " + memo
    flower_harvest_word = _is_flower(state) and "수확" not in evidence
    # Phase 4: 꽃이 아닌 키트도 오늘 수확·맛보기 근거(_harvest_evidence)가 없으면 '수확' 줄을 뺀다(수확했다·수확해도 돼요·
    # 곧 수확). 수확 단계 ≠ 수확한 일(초록 열매). 설명의 "수확할 만큼"은 근거가 아니다. 보호자 메모에 '수확'이 있으면 둔다
    analysis = state.get("analysis") or {}
    descriptions = [str(p.get("description") or "") for p in analysis.get("photos") or [] if isinstance(p, dict)]
    activities = list(analysis.get("activities") or [])
    is_free_record = state.get("mode") == "free" or (state.get("record") or {}).get("kind") == "free"
    if not is_free_record and state.get("step") != "harvest":  # draft_request와 같게 단계와 어긋난 수확 코드는 근거로 보지 않는다
        activities = [code for code in activities if code != "harvest_taste"]
    harvest_word = not _is_flower(state) and "수확" not in memo and bool(descriptions) and not _harvest_evidence(
        descriptions, activities
    )
    text = _drop_lines(
        text,
        lambda line: bool(STAGE_NAME_LINE.search(line)) or ((flower_harvest_word or harvest_word) and "수확" in line),
    )
    if not PARENT_FEELING.search(memo):
        text = _drop_lines(text, lambda line: bool(PARENT_FEELING.search(line)))
    return _drop_duplicate_lines(text)


# ---- 사진 설명에 없는 행동·장소·자세·개화 (2026-12-17 Phase 2.3, 유형 3: 다시 쓰게 하고 마지막엔 그 줄을 뺌) ----
# (이름, 초안의 표현, 근거 낱말). 초안에 표현이 있는데 사진 설명·단계 근거·change·보호자 메모에 근거 낱말이 없으면 지어낸 것이다.
# 근거 낱말이 "~(으)려" 꼴로만 있으면 하려는 모습이지 한 일이 아니다(먹으려 한다 ≠ 먹었다, 파일럿 A10).
# 들고 있다 ≠ 부었다(A01), 자를 대고 있다 ≠ 가져왔다(A05), 사진 설명에 없는 자세(B06 "앉아")·장소(A10 "식탁")·향 맡기(A07).
DETAIL_CHECKS: tuple[tuple[str, re.Pattern, re.Pattern], ...] = (
    # 물 주기(Phase 2.3 독립 리뷰 수정): 초안은 "물을 (낱말 하나) 줬·부었·뿌렸·채웠" 또는 "부었"일 때만 본다
    # ("빈칸을 채웠어요", "잎이 키트를 채웠어요"는 물 주기가 아님). 근거는 동작 자체만 인정한다.
    # 물뿌리개·물통 같은 도구나 "물이 채워진" 같은 결과는 근거가 아니다. "물을 주려고"는 하려는 모습이다
    ("물을 주거나 부은 일",
     re.compile(r"물을\s*(?:[가-힣]+\s+)?(?:줬|주었|부었|부어\s*(?:줬|주었)|뿌렸|뿌려\s*(?:줬|주었)|채웠|채워\s*(?:줬|주었))"
                r"|부었|부어\s*(?:줬|주었)"),
     re.compile(r"물을\s*(?:[가-힣]+\s+)?(?:주|줘|줬|붓|부어|부었|부으|뿌리|뿌려|채우|채워)|붓고|붓는|부어|부었|부으|분무하|분무해")),
    ("먹거나 맛본 일", re.compile(r"먹었|맛보았|맛봤|맛을 봤|맛을 보았|먹어 봤|먹어봤|먹어 보았"),
     re.compile(r"먹|맛보|맛봤|맛을 보")),
    ("자르거나 딴 일", re.compile(r"잘랐|잘라 냈|잘라냈|잘라 주었|잘라 줬|땄어|땄고|따 냈|수확했"),
     re.compile(r"자르|잘라|잘랐|다듬|따(?=고|서|는|려)|땄|수확하|수확한|수확을")),
    ("향을 맡은 일", re.compile(r"맡았|맡아 보|맡아보|맡고|냄새를 맡|향을 맡|향기를 맡|코를 대"), re.compile(r"맡|냄새|코를")),
    ("가져온 일", re.compile(r"가져와|가져왔|가져다|가지고 와|가지고 왔|챙겨 와|챙겨왔|꺼내 왔|꺼내왔"),
     re.compile(r"가져오|가져와|가져온|가지고 오|가지고 온|챙겨|꺼내")),
    ("앉은 자세", re.compile(r"앉아|앉았|앉은|앉고"), re.compile(r"앉")),
    ("장소", re.compile(r"식탁|식당|거실|부엌|주방|베란다|창가|놀이터|유치원|학교"),
     re.compile(r"식탁|식당|거실|부엌|주방|베란다|창가|놀이터|유치원|학교")),
    # 어른의 손·다른 사람 ≠ 엄마·아빠(파일럿 A08). 보호자 메모나 사진 설명에 그 호칭이 있을 때만 쓴다
    ("가족 호칭", re.compile(r"엄마|아빠|어머니|아버지|할머니|할아버지"), re.compile(r"엄마|아빠|어머니|아버지|할머니|할아버지")),
    ("꽃이 핀 모습", BLOOM_CLAIM, BLOOM_EVIDENCE),
    # 독립 리뷰(V2.2): 사진에 없는 도구. 돋보기·자는 아이 행동으로 보는 말(OTHER_ACTION)이라 보기만 한 줄 검사를 비켜 갔다.
    # V2.1부터 있던 빈틈이다. 근거는 사진 설명·메모에 같은 도구가 있는지만 본다(쓴 방식은 보지 않음)
    ("돋보기를 쓴 일", MAGNIFIER, re.compile(r"돋보기")),
    ("자를 쓴 일", RULER, re.compile(r"(?<![가-힣])자(?:로|를|\s)")),
)
WORD_CHECKS = {"장소", "가족 호칭"}  # 낱말마다 근거에 같은 낱말이 있어야 한다
INTENT_AFTER = re.compile(r"^(?:으)?려")
# 지난 일을 말하는 줄(Phase 3). 이런 줄만 재배 기억도 근거로 본다. 오늘 한 일처럼 쓴 줄은 오늘 근거만 본다
PAST_MARKER = re.compile(r"심은 날|그날|그때|지난|전에|처음|예전|며칠 전|일 전")
FIRST_BLOOM_CLAIM = re.compile(r"첫\s*꽃(?!봉오리)|처음[^.!?\n]{0,8}" + BLOOM_START + r"(?:피었|피어|폈|피웠|핀 |개화)")
DETAIL_FEEDBACK = "사진 설명에 없는 내용을 썼어요."


def _detail_texts(state: AgentState) -> tuple[list[str], dict[str, Any]]:
    """초안에 넘긴 근거(사진 설명·단계 근거·change)와 보호자 메모. 넘기지 않은 근거는 쓰지 않는다."""
    request_analysis = draft_request(state)["analysis"] if state.get("analysis") or state.get("record") else {}
    texts = [str(photo.get("description") or "") for photo in request_analysis.get("photos") or [] if isinstance(photo, dict)]
    texts.append(str(request_analysis.get("stage_reason") or ""))
    change = request_analysis.get("change")
    if isinstance(change, dict):
        texts.append(str(change.get("text") or ""))
    texts.append(str(state.get("parent_context") or ""))
    return texts, request_analysis


def _detail_problems(line: str, evidence: str, first_bloom_ok: bool, bloom_ok: bool | None = None) -> list[tuple[str, bool]]:
    """줄에서 근거 없는 내용을 찾는다. (이름, 하려는 모습인지) 목록.
    bloom_ok: 근거에 꽃이 '핀' 절이 있는지(부정·미완료 절 제외, Phase 3.2). None이면 예전처럼 낱말로 본다."""
    problems = []
    for label, claim, support in DETAIL_CHECKS:
        if not claim.search(line):
            continue
        if label == "꽃이 핀 모습" and bloom_ok is not None:
            if not bloom_ok:
                problems.append((label, False))
            continue
        if label in WORD_CHECKS:
            missing = [word for word in claim.findall(line) if word not in evidence]
            if missing:
                problems.append((label, False))
            continue
        matches = list(support.finditer(evidence))
        if not matches:
            problems.append((label, False))
        elif all(INTENT_AFTER.search(evidence[match.end():]) for match in matches):
            problems.append((label, True))
    if FIRST_BLOOM_CLAIM.search(line) and not first_bloom_ok:
        problems.append(("처음 핀 꽃", False))
    return problems


def _unsupported_details(text: str, state: AgentState) -> dict[int, list[tuple[str, bool]]]:
    """줄 번호 → 근거 없는 내용. 자유 기록도 같은 기준이다(사진 설명에 없는 일을 쓰지 않는다).
    사진 설명이 하나도 없으면(무엇이 찍혔는지 모름) 판단하지 않는다."""
    if not _description_text(state).strip():
        return {}
    texts, request_analysis = _detail_texts(state)
    evidence = " ".join(texts)
    change = request_analysis.get("change")
    first_bloom_ok = (isinstance(change, dict) and change.get("kind") == "flowered") or draft_facts(state).get(
        "처음 달성한 단계"
    ) == FIRST_BLOOM_LABEL
    memory = draft_facts(state).get("재배 기억", "")
    found = {}
    for index, line in enumerate(text.split("\n")):
        past_line = bool(memory and PAST_MARKER.search(line))
        line_evidence = f"{evidence} {memory}" if past_line else evidence
        # 핀 꽃은 오늘 근거로만 본다(Phase 4.1). 지난 꽃봉오리 기록(재배 기억)만으로 오늘 핀 꽃을 인정하지 않는다
        bloom_ok = _bloom_seen(texts)
        problems = _detail_problems(line, line_evidence, first_bloom_ok, bloom_ok)
        if problems:
            found[index] = problems
    return found


def _detail_feedback(found: dict[int, list[tuple[str, bool]]]) -> str:
    intents = sorted({label for problems in found.values() for label, intent in problems if intent})
    missing = sorted({label for problems in found.values() for label, intent in problems if not intent})
    parts = [DETAIL_FEEDBACK]
    if intents:
        parts.append(f"{', '.join(intents)}: 사진 설명에는 하려는 모습까지만 있어요. 이미 한 일로 쓰지 말고 하려는 모습으로 쓰세요.")
    if missing:
        parts.append(f"{', '.join(missing)}: 사진 설명에 없어요. 빼고, 설명에 적힌 동작과 모습까지만 다시 작성하세요.")
    return " ".join(parts)


def _drop_detail_lines(text: str, state: AgentState) -> str:
    """마지막 시도에도 남은 근거 없는 내용의 줄을 뺀다. 모든 줄이 빠지면 근거 없는 성장 줄과 같게(_drop_growth_lines)
    사실만 담은 한 줄로 바꾼다. 하려는 모습을 끝낸 일로 쓴 줄 하나 때문에 기록 전체를 실패로 끝내지 않는다."""
    found = _unsupported_details(text, state)
    if not found:
        return text
    kept = "\n".join(line for index, line in enumerate(text.split("\n")) if index not in found)
    if kept.strip():
        return kept
    plant = draft_facts(state).get("식물 이름") or diary_plant_name(str((state.get("cultivation") or {}).get("plant_name", ""))) or "식물"
    return f"오늘도 {plant}의 모습을 사진에 담았어요."


def drop_unsupported_lines(text: str, state: AgentState) -> str:
    """유형 2 중 금지 표현 검사 전에 하는 것: 사진에 없는 아이 행동, 아이가 보기만 한 줄.
    어차피 빠질 줄에 든 금지 표현("{아이}가 식물을 살펴봤어요") 때문에 Gemini를 다시 부르지 않게 먼저 뺀다."""
    return _drop_look_only_lines(_drop_absent_child_lines(text, state), state)


def _final_cleanup(text: str, state: AgentState) -> str:
    """마지막 시도(다시 쓰게 할 수 없을 때)에 적용하는 모든 후처리. 금지 표현 경로와 보통 경로가 같은 규칙을 쓴다."""
    text = _drop_context_phrases(_drop_unsupported_smile(drop_unsupported_lines(text, state), state), state)
    text = _drop_style_lines(text, state)
    return _drop_detail_lines(_drop_growth_lines(text, state), state)


def draft_retry_reason(feedback: str) -> str:
    """check_draft가 돌려준 피드백 문구를 계측용 짧은 코드로 바꾼다 (문구 원문은 로그에 남기지 않는다)."""
    if not isinstance(feedback, str) or not feedback:
        return "none"
    if feedback == ZERO_DAY_FEEDBACK:
        return "day_count"
    if feedback == GROWTH_FEEDBACK:
        return "growth"
    for prefix, code in (
        ("초안이 비어", "empty"),
        ("초안이 너무 깁니다", "too_long"),
        ("다음 표현은 쓰지 말고", "banned"),
        ("사진에 아이가 보이지 않아요", "absent_child"),
        (DETAIL_FEEDBACK, "unsupported_detail"),
    ):
        if feedback.startswith(prefix):
            return code
    return "other"


def _annotate_draft_check(_state: AgentState, result: dict) -> None:
    if result.get("draft_valid"):
        timing.annotate(result="valid")
    elif result.get("error_code"):
        timing.annotate(result="fail", error_code=result.get("error_code"))
    else:
        timing.annotate(result="retry", retry_reason_code=draft_retry_reason(result.get("draft_feedback", "")))


def check_draft(state: AgentState) -> dict:
    candidate = state.get("draft_candidate", "")
    user = state.get("user", {})
    child_name = user.get("child_name", "")
    call_name = user.get("call_name", "")
    rendered = restore_child_name(
        mask_child_name(candidate, call_name, child_name), call_name
    )
    feedback = None
    if not candidate.strip():
        feedback = "초안이 비어 있습니다. 사진 분석과 보호자 메모에 근거해 내용을 다시 작성하세요."
    elif len(rendered) > MAX_DRAFT_CHARS:
        feedback = f"초안이 너무 깁니다. 호칭 치환과 줄바꿈을 포함해 {MAX_DRAFT_CHARS}자 이내로, 작성 안내의 문장 수에 맞춰 다시 작성하세요."
    else:
        # 유형 1(코드로 고침) → 유형 2 일부(그 문장만 뺌) 뒤에 금지 표현을 본다(2026-12-17 Phase 2)
        normalized = normalize_draft(candidate, state)
        if not normalized.strip():
            # "0일째"만 있던 초안: 고칠 날짜를 모르니 다시 쓰게 하고, 마지막 시도면 실패로 끝낸다(대체 문구를 만들지 않음)
            if state.get("draft_attempt", 0) < 3:
                return {"draft_valid": False, "draft_feedback": ZERO_DAY_FEEDBACK}
            return {"draft_valid": False, "error_code": "AI_ERROR"}
        candidate = drop_unsupported_lines(normalized, state)
        hits = [phrase for phrase in banned_phrases() if phrase in candidate]
        if hits:
            if state.get("draft_attempt", 0) < 3:
                return {
                    "draft_valid": False,
                    "draft_feedback": "다음 표현은 쓰지 말고, 사진에 보이는 구체적인 모습으로 바꿔 다시 작성하세요: "
                    + ", ".join(hits),
                }
            # 세 번째에도 남으면 그 줄만 빼고, 남는 줄이 없으면 실패로 끝낸다
            kept = [line for line in candidate.split("\n") if not any(phrase in line for phrase in hits)]
            kept_text = _final_cleanup("\n".join(kept), state)
            if not kept_text.strip():
                return {"draft_valid": False, "error_code": "AI_ERROR"}
            return {"draft_valid": True, "draft_text": kept_text}
    if feedback is not None:
        if state.get("draft_attempt", 0) < 3:
            return {
                "draft_valid": False,
                "draft_feedback": feedback,
            }
        return {
            "draft_valid": False,
            "error_code": "AI_ERROR",
        }
    text = _drop_style_lines(_drop_context_phrases(_drop_unsupported_smile(candidate, state), state), state)
    # 날 수·기간이 있다는 이유로는 다시 쓰게 하지 않는다(Phase 4.1부터. Phase 4.2는 고치지도 않는다)
    if _unsupported_growth(text, state):
        if state.get("draft_attempt", 0) < 3:
            return {"draft_valid": False, "draft_feedback": GROWTH_FEEDBACK}
        text = _drop_growth_lines(text, state)
    # 사진 설명에 없는 행동·장소·자세·개화(Phase 2.3): 다시 쓰게 하고, 마지막 시도면 그 줄을 뺀다
    details = _unsupported_details(text, state)
    if details:
        if state.get("draft_attempt", 0) < 3:
            return {"draft_valid": False, "draft_feedback": _detail_feedback(details)}
        text = _drop_detail_lines(text, state)
    if not text.strip():
        # 아이 문장밖에 없던 초안: 식물 모습으로 다시 쓰게 한다
        if state.get("draft_attempt", 0) < 3:
            return {
                "draft_valid": False,
                "draft_feedback": "사진에 아이가 보이지 않아요. 아이의 행동은 쓰지 말고 사진에 보이는 식물의 모습으로 다시 작성하세요.",
            }
        return {"draft_valid": False, "error_code": "AI_ERROR"}
    return {
        "draft_valid": True,
        "draft_text": text,
    }


def select_cover(state: AgentState) -> dict:
    weights_path = Path(__file__).resolve().parents[1] / "config" / "cover_weights.json"
    weights = json.loads(weights_path.read_text(encoding="utf-8"))
    # docs/04-api.md 계약대로 cover_index는 usable 사진만 남긴 배열 기준이다.
    usable_photos = [photo for photo in state.get("photos", []) if photo.get("usable")]
    scores = []
    for photo in usable_photos:
        score = weights.get(photo.get("subject"), 0) + photo.get("sharpness", 0)
        if photo.get("child_emotion") in {"joy", "surprise"}:
            score += weights["positive_emotion_bonus"]
        scores.append(float(score))
    index = max(range(len(scores)), key=lambda item: scores[item]) if scores else 0
    return {"cover_index": index}


def save_result(state: AgentState) -> dict:
    photos = [
        {key: value for key, value in photo.items() if key != "image_bytes"}
        for photo in state.get("photos", [])
    ]
    child_name = state.get("user", {}).get("child_name", "")
    call_name = state.get("user", {}).get("call_name", "")
    draft_text = restore_child_name(
        mask_child_name(state["draft_text"], call_name, child_name), call_name
    )
    updates: dict[str, Any] = {
        "status": "draft",
        "progress": firestore.DELETE_FIELD,
        "draft_text": draft_text,
        "cover_index": state.get("cover_index", 0),
        "photos": photos,
        "analysis": state.get("analysis", state["record"].get("analysis", {})),
        "error": firestore.DELETE_FIELD,
        "retake_reason": firestore.DELETE_FIELD,
        "retake_tip": firestore.DELETE_FIELD,
    }
    is_free_record = state["mode"] == "free" or state.get("record", {}).get("kind") == "free"
    is_redraft = state["mode"] == "redraft"
    if not is_redraft:
        if is_free_record:
            updates.update({
                "change": firestore.DELETE_FIELD,
                "stage_reason": firestore.DELETE_FIELD,
                "care_note": firestore.DELETE_FIELD,
            })
        else:
            updates["stage_reason"] = _display_stage_reason(state)
            comparison = state.get("comparison_photo")
            current_photos = [photo for photo in photos if photo.get("usable")]
            current_comparison = _comparison_candidate(current_photos)
            if current_comparison is None:
                cover_index = state.get("cover_index", 0)
                if 0 <= cover_index < len(current_photos):
                    current_comparison = current_photos[cover_index]
            change = state["analysis"].get("change")
            if comparison is not None and current_comparison is not None:
                change_values: dict[str, Any] = {
                    "prev_record_id": comparison["record_id"],
                    "prev_record_date": comparison["record_date"],
                    "prev_photo_path": comparison["path"],
                    "photo_index": current_comparison["index"],
                }
                if (
                    change is not None
                    and float(change.get("confidence", 0))
                    >= quality_thresholds()["CHANGE_CONF_MIN"]
                ):
                    change_values.update(change)
                updates["change"] = change_values
            else:
                updates["change"] = firestore.DELETE_FIELD

            care_note = state.get("care_note")
            if (
                care_note is not None
                and float(care_note.get("confidence", 0))
                >= quality_thresholds()["CARE_NOTE_CONF_MIN"]
            ):
                updates["care_note"] = care_note
            else:
                updates["care_note"] = firestore.DELETE_FIELD

    if is_free_record:
        updates.update({
            "kind": "free",
            "stage": firestore.DELETE_FIELD,
            "stage_confidence": firestore.DELETE_FIELD,
            "stage_source": firestore.DELETE_FIELD,
            "step": firestore.DELETE_FIELD,
        })
    else:
        updates.update({
            "stage": state["analysis"]["growth_stage"],
            "stage_confidence": state["analysis"]["stage_confidence"],
            "stage_source": state.get("stage_source", "date"),
            "step": state.get("step", "plant"),
            "activities": state["analysis"].get("activities", []),
            "mood": state["analysis"].get("mood", ""),
        })
    if is_redraft:
        updates["redraft_count"] = int(state["record"].get("redraft_count", 0)) + 1
    with timing.span("save_tx"):
        saved = write_if_current(
            state["uid"], state["record_id"], state["run"],
            state["record_instance_id"], state["mode"], updates,
        )
    return {"active": saved}


def save_failed(state: AgentState) -> dict:
    photos = [
        {key: value for key, value in photo.items() if key != "image_bytes"}
        for photo in state.get("photos", [])
    ]
    updates: dict[str, Any] = failure_updates(state["mode"], state.get("error_code", "AI_ERROR"))
    if photos and state["mode"] != "redraft":
        updates["photos"] = photos
    saved = write_if_current(
        state["uid"], state["record_id"], state["run"],
        state["record_instance_id"], state["mode"], updates,
    )
    return {"active": saved}


def request_retake(state: AgentState) -> dict:
    photos = state.get("photos", [])
    reason = state.get("retake_reason")
    if not reason:
        reasons = [item.get("reason") for item in photos if item.get("reason")]
        reason = reasons[0] if reasons else "IRRELEVANT"
    timing.set_attr(retake_reason=reason)
    updates: dict[str, Any] = {
        "status": "needs_retake",
        "progress": firestore.DELETE_FIELD,
        "retake_reason": reason,
        "retake_tip": RETAKE_TIPS.get(reason, RETAKE_TIPS["IRRELEVANT"]),
        "photos": [{key: value for key, value in item.items() if key != "image_bytes"} for item in photos],
        "error": firestore.DELETE_FIELD,
    }
    if state.get("analysis"):
        analysis = dict(state["analysis"])
        analysis.pop("care_note", None)
        analysis.pop("stage_reason", None)
        change = analysis.get("change")
        if (
            change is not None
            and float(change.get("confidence", 0))
            < quality_thresholds()["CHANGE_CONF_MIN"]
        ):
            analysis.pop("change", None)
        updates["analysis"] = analysis
    saved = write_if_current(
        state["uid"], state["record_id"], state["run"],
        state["record_instance_id"], state["mode"], updates,
    )
    return {"active": saved}


def _after_load(state: AgentState) -> str:
    if not state.get("active"):
        return "end"
    if state.get("mode") == "redraft":
        return "draft"
    return "quality"


def _after_quality(state: AgentState) -> str:
    if not state.get("active"):
        return "end"
    if not any(photo.get("usable") for photo in state.get("photos", [])):
        return "retake"
    return "understand"


def _after_understand(state: AgentState) -> str:
    if not state.get("active"):
        return "end"
    if state.get("mode") == "full" and not state.get("analysis", {}).get("relevant_any"):
        return "retake"
    return "draft" if state.get("mode") == "free" else "stage"


def _after_stage(state: AgentState) -> str:
    return "match" if state.get("stage_trusted") else "draft"


def _after_write(state: AgentState) -> str:
    return "end" if not state.get("active") else "check"


def _after_check(state: AgentState) -> str:
    if state.get("error_code"):
        return "fail"
    return "draft" if not state.get("draft_valid") else "cover"


# 계측: 노드마다 span 하나. 종료 노드는 최종 결과를 남긴다. 노드 함수 자체와 반환값은 그대로다.
_TERMINAL_RESULTS = {"save_result": "draft", "save_failed": "failed", "request_retake": "needs_retake"}


def _timed(
    name: str,
    fn: Callable[[AgentState], dict],
    after: Callable[[AgentState, dict], None] | None = None,
) -> Callable[[AgentState], dict]:
    @wraps(fn)
    def node(state: AgentState) -> dict:
        with timing.span(name):
            result = fn(state)
            try:
                if after is not None:
                    after(state, result)
                if name in _TERMINAL_RESULTS:
                    if result.get("active"):
                        extra = {"error_code": state.get("error_code", "AI_ERROR")} if name == "save_failed" else {}
                        timing.set_result(_TERMINAL_RESULTS[name], **extra)
                    else:
                        timing.set_result("cancelled")
            except Exception:
                pass
            return result

    return node


_builder = StateGraph(AgentState)
_builder.add_node("load_context", _timed("load_context", load_context))
_builder.add_node("check_quality", _timed("check_quality", check_quality))
_builder.add_node("understand_photos", _timed("understand_photos", understand_photos_node))
_builder.add_node("stage_gate", _timed(
    "stage_gate", stage_gate, after=lambda _state, result: timing.annotate(stage_trusted=result.get("stage_trusted"))
))
_builder.add_node("match_roadmap", _timed("match_roadmap", match_roadmap))
_builder.add_node("write_draft", _timed("write_draft", write_draft))
_builder.add_node("check_draft", _timed("check_draft", check_draft, after=_annotate_draft_check))
_builder.add_node("select_cover", _timed("select_cover", select_cover))
_builder.add_node("save_result", _timed("save_result", save_result))
_builder.add_node("save_failed", _timed("save_failed", save_failed))
_builder.add_node("request_retake", _timed("request_retake", request_retake))
_builder.set_entry_point("load_context")
_builder.add_conditional_edges("load_context", _after_load, {"end": END, "quality": "check_quality", "draft": "write_draft"})
_builder.add_conditional_edges("check_quality", _after_quality, {"end": END, "retake": "request_retake", "understand": "understand_photos"})
_builder.add_conditional_edges("understand_photos", _after_understand, {"end": END, "retake": "request_retake", "stage": "stage_gate", "draft": "write_draft"})
_builder.add_conditional_edges("stage_gate", _after_stage, {"match": "match_roadmap", "draft": "write_draft"})
_builder.add_edge("match_roadmap", "write_draft")
_builder.add_conditional_edges("write_draft", _after_write, {"end": END, "check": "check_draft"})
_builder.add_conditional_edges("check_draft", _after_check, {"draft": "write_draft", "cover": "select_cover", "fail": "save_failed"})
_builder.add_edge("select_cover", "save_result")
_builder.add_edge("save_result", END)
_builder.add_edge("save_failed", END)
_builder.add_edge("request_retake", END)

diary_graph = _builder.compile()
