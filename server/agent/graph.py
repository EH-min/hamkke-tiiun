import json
import logging
import os
from collections.abc import Iterable
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, TypedDict
from zoneinfo import ZoneInfo

from google.cloud import firestore
from google.cloud import vision
from langgraph.graph import END, StateGraph

from app.firestore import get_firestore_client
from app.services.account_deletion import account_deletion_pending
from app.services.firestore import failure_updates, write_if_current
from app.services.growth_situation import growth_situation, situation_copy
from app.services.photo_guides import PhotoObservationCode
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
    photo_guide_observation: PhotoObservationCode | None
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


def load_context(state: AgentState) -> dict:
    if account_deletion_pending(state["uid"]):
        return {"active": False}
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
    user_snapshot = user_ref.get()
    user = user_snapshot.to_dict() or {} if user_snapshot.exists else {}
    if not user.get("consent_at"):
        write_if_current(
            state["uid"], state["record_id"], state["run"],
            state["record_instance_id"], state["mode"],
            failure_updates(state["mode"], "CONSENT_REQUIRED"),
        )
        return {"active": False}
    cultivation_id = record.get("cultivation_id")
    cultivation_snapshot = user_ref.collection("cultivations").document(cultivation_id).get()
    if not cultivation_snapshot.exists:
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
    analysis.pop("photo_guide", None)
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
    if not _progress(state, "writing" if state["mode"] == "redraft" else "checking"):
        return {"active": False}
    return {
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
    client = vision.ImageAnnotatorClient()
    thresholds = quality_thresholds()
    assessed = []
    images: dict[int, bytes] = {}
    for index, photo in enumerate(state.get("photos", [])):
        generation = photo.get("generation") or object_generation(photo["path"])
        if not generation:
            raise RuntimeError("Photo object is missing")
        photo = {**photo, "generation": str(generation)}
        downloaded = bucket.blob(
            photo["path"], generation=int(generation)
        ).download_as_bytes()
        image_bytes = sanitize_image(downloaded, photo["path"])
        reason, sharpness, brightness = assess_photo_quality(client, image_bytes, thresholds)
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
            comparison_photo = _comparison_photo(user_ref, state["record"])
        except Exception:
            comparison_photo = None
    if comparison_photo is not None:
        generation = comparison_photo.get("generation")
        if generation is not None:
            try:
                previous_bytes = bucket.blob(
                    comparison_photo["path"], generation=int(generation)
                ).download_as_bytes()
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
    if not write_if_current(
        state["uid"],
        state["record_id"],
        state["run"],
        state["record_instance_id"],
        state["mode"],
        {"photos": assessed},
    ):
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
    guide_kit = None
    if state["mode"] == "full" and state["record"].get("kind", "roadmap") == "roadmap":
        template = state["template"]
        guide_kit = {
            "thinning_required": template.get("thinning_required") is True,
            "support_required": (
                template.get("support_required") is True and template.get("crop_id") == "cherry_tomato"
            ),
        }
    try:
        analysis_model = understand_photos(
            photos=usable,
            plant_name=state["plant_name"],
            image_bytes=image_bytes,
            comparison_photo=comparison_photo,
            comparison_image_bytes=comparison_image_bytes,
            guide_kit=guide_kit,
        )
    except SafetyBlockedError:
        if comparison_photo is None or comparison_image_bytes is None:
            raise
        comparison_photo = None
        comparison_image_bytes = None
        analysis_model = understand_photos(
            photos=usable,
            plant_name=state["plant_name"],
            image_bytes=image_bytes,
            guide_kit=guide_kit,
        )
    analysis = analysis_model.model_dump(mode="json", exclude_none=True)
    guidance = analysis.pop("photo_guidance", None)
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
    photo_guide_observation = None
    if guide_kit is not None and guidance and any(
        photo["index"] == guidance["photo_index"]
        and photo.get("usable")
        and photo.get("relevant")
        and photo.get("subject") in {"plant", "both"}
        for photo in photos
    ):
        photo_guide_observation = guidance["observation"]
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
        "photo_guide_observation": photo_guide_observation,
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
      첫 기록이면 None이라 일기에 "지난 기록 뒤 일수"를 넣지 않는다.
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
    snapshots = list(
        user_ref.collection("records")
        .where("cultivation_id", "==", state["record"]["cultivation_id"])
        .where("status", "==", "saved")
        .stream()
    )
    base_step, base_date, previous_record_date = stage_history(
        (snapshot.to_dict() or {} for snapshot in snapshots), record_date, planted_at
    )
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
        "previous_record_date": previous_record_date,
    }


def match_roadmap(state: AgentState) -> dict:
    planted_at = str(state["cultivation"].get("planted_at", ""))[:10]
    record_date = str(state["record"].get("record_date", ""))[:10]
    step = "plant" if record_date == planted_at else state.get("step", "plant")
    return {
        "step": step,
        "stage_source": "date" if record_date == planted_at else "ai" if state.get("stage_trusted") else "date",
    }


def draft_facts(state: AgentState) -> dict[str, str]:
    """일기 초안에 넘길 사실값 (05-agent.md "일기 초안 구조"). 코드가 계산하므로 AI가 날짜를 지어내지 않는다.
    자유 기록이나 심은 날이 없으면 빈 값이다."""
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
    facts = {"식물 이름": str(cultivation.get("plant_name", "")), "심은 지 며칠째": "심은 날" if day == 1 else f"{day}일째"}
    previous = state.get("previous_record_date")
    if previous and previous < record_date:
        facts["지난 기록 뒤 일수"] = f"{(date.fromisoformat(record_date) - date.fromisoformat(previous)).days}일 만"
    base_step = state.get("base_step")
    newly_reached = (
        state.get("stage_trusted")
        and step in {"sprout", "leaf", "harvest"}
        and base_step in STEP_RANK
        and STEP_RANK[step] > STEP_RANK[base_step]
    )
    if newly_reached:
        facts["처음 달성한 단계"] = STEP_TITLES[step]
    # 그날 할 일·다음에 올 일: 기록 날짜와 이 기록의 단계로 지금 상태를 다시 계산한다
    step_done_at = dict(cultivation.get("step_done_at") or {})
    if newly_reached or step not in step_done_at:
        step_done_at[step] = record_date
    cultivation.update({"current_step": step, "step_done_at": step_done_at})
    situation = growth_situation(cultivation, date.fromisoformat(record_date), previous)
    copy = situation_copy(situation)
    if copy:
        facts["그날 할 일"] = copy["headline"]
        # 앱 버튼 안내("[수확했어요]를 눌러…")는 일기 문장이 아니라서 넘기지 않는다
        if copy.get("next") and "[" not in copy["next"]:
            facts["다음에 올 일"] = copy["next"]
    else:
        next_title = _next_schedule_title(cultivation, step)
        if next_title:
            facts["다음에 올 일"] = f"{next_title} 단계"
    return facts


def _next_schedule_title(cultivation: dict[str, Any], step: str) -> str | None:
    schedule = [item for item in cultivation.get("schedule", []) if isinstance(item, dict) and item.get("kind") == "growth"]
    steps = [item.get("step") for item in schedule]
    if step in steps and steps.index(step) + 1 < len(schedule):
        return schedule[steps.index(step) + 1].get("title")
    return None


@lru_cache(maxsize=1)
def banned_phrases() -> tuple[str, ...]:
    path = Path(__file__).resolve().parents[1] / "config" / "draft_banned_phrases.json"
    return tuple(json.loads(path.read_text(encoding="utf-8"))["phrases"])


def draft_request(state: AgentState) -> dict[str, Any]:
    """write_draft가 draft_diary에 넘기는 값. Firestore를 건드리지 않아서 평가 스크립트(eval/run_demo_sequence.py)도 그대로 쓴다."""
    analysis = state.get("analysis") or state["record"].get("analysis") or {}
    draft_analysis = {
        key: value for key, value in analysis.items() if key not in {"care_note", "photo_guide"}
    }
    change = draft_analysis.get("change")
    if (
        change is not None
        and float(change.get("confidence", 0))
        < quality_thresholds()["CHANGE_CONF_MIN"]
    ):
        draft_analysis.pop("change", None)
    is_free_record = state["mode"] == "free" or state.get("record", {}).get("kind") == "free"
    step = "자유 기록" if is_free_record else STEP_TITLES.get(state.get("step", "plant"), "재배")
    # 이 기록의 단계가 수확이 아닌데 활동이 수확(harvest_taste)이면 분석과 단계가 충돌한다.
    # 솎아주기 같은 관리를 수확으로 쓰지 않도록 일기에는 그 활동 코드를 넘기지 않는다(저장된 분석 결과는 그대로).
    activities = draft_analysis.get("activities")
    if not is_free_record and state.get("step") != "harvest" and isinstance(activities, list) and "harvest_taste" in activities:
        draft_analysis["activities"] = [code for code in activities if code != "harvest_taste"]
    return {
        "analysis": draft_analysis,
        "tone": state.get("user", {}).get("tone", "parent"),
        "step": step,
        "parent_context": mask_child_name(
            state.get("parent_context", ""),
            state.get("user", {}).get("call_name", ""),
            state.get("user", {}).get("child_name", ""),
        ),
        "recent_diaries": state.get("recent_diaries", []),
        "retry_feedback": state.get("draft_feedback", ""),
        "facts": draft_facts(state),
    }


def write_draft(state: AgentState) -> dict:
    if not _progress(state, "writing"):
        return {"active": False}
    attempt = state.get("draft_attempt", 0) + 1
    candidate = draft_diary(**draft_request(state))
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
        feedback = f"초안이 너무 깁니다. 호칭 치환과 줄바꿈을 포함해 {MAX_DRAFT_CHARS}자 이내의 짧은 2~3줄로 다시 작성하세요."
    else:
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
            if not "".join(kept).strip():
                return {"draft_valid": False, "error_code": "AI_ERROR"}
            return {"draft_valid": True, "draft_text": "\n".join(kept)}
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
    return {
        "draft_valid": True,
        "draft_text": candidate,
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
    analysis = dict(state.get("analysis", state["record"].get("analysis", {})))
    analysis.pop("photo_guide", None)
    updates: dict[str, Any] = {
        "status": "draft",
        "progress": firestore.DELETE_FIELD,
        "draft_text": draft_text,
        "cover_index": state.get("cover_index", 0),
        "photos": photos,
        "analysis": analysis,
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
    guide_observation = (
        state.get("photo_guide_observation")
        if state["mode"] == "full" and not is_free_record and state.get("stage_source") == "ai"
        else None
    )
    saved = write_if_current(
        state["uid"], state["record_id"], state["run"],
        state["record_instance_id"], state["mode"], updates,
        photo_guide_observation=guide_observation,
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


_builder = StateGraph(AgentState)
_builder.add_node("load_context", load_context)
_builder.add_node("check_quality", check_quality)
_builder.add_node("understand_photos", understand_photos_node)
_builder.add_node("stage_gate", stage_gate)
_builder.add_node("match_roadmap", match_roadmap)
_builder.add_node("write_draft", write_draft)
_builder.add_node("check_draft", check_draft)
_builder.add_node("select_cover", select_cover)
_builder.add_node("save_result", save_result)
_builder.add_node("save_failed", save_failed)
_builder.add_node("request_retake", request_retake)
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
