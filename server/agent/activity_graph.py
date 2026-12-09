import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypedDict, get_args
from zoneinfo import ZoneInfo

from google.cloud import firestore
from google.genai import types
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from app.firestore import get_firestore_client
from app.models import ActivityRecommendationType
from app.services.gemini import get_gemini_client, get_gemini_model


logger = logging.getLogger(__name__)
SEOUL = ZoneInfo("Asia/Seoul")
DEFAULT_ACTIVITY_CADENCE_DAYS = 5
RECENT_RECOMMENDATION_LIMIT = 4


class ActivityIdea(BaseModel):
    activity_type: ActivityRecommendationType
    title: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=5, max_length=300)
    child_question: str = Field(min_length=2, max_length=120)


class ActivityState(TypedDict, total=False):
    uid: str
    cultivation_id: str
    status: str
    user: dict[str, Any]
    cultivation: dict[str, Any]
    plant_name: str
    stage: str
    child_age: str
    record_activities: list[str]
    previous_recommendation_types: list[str]
    cadence_slot: int
    scheduled_date: str
    activity_ref: Any
    idea: dict[str, Any]
    recommendation: dict[str, Any]


def _refs(uid: str, cultivation_id: str):
    user_ref = get_firestore_client().collection("users").document(uid)
    cultivation_ref = user_ref.collection("cultivations").document(cultivation_id)
    return user_ref, cultivation_ref


def load_context(state: ActivityState) -> dict:
    user_ref, cultivation_ref = _refs(state["uid"], state["cultivation_id"])
    user_snapshot = user_ref.get()
    cultivation_snapshot = cultivation_ref.get()
    if not cultivation_snapshot.exists:
        return {"status": "not_found"}
    cultivation = cultivation_snapshot.to_dict() or {}
    if cultivation.get("status") != "active":
        return {"status": "cultivation_ended"}
    user = user_snapshot.to_dict() or {}
    if not user.get("consent_at"):
        return {"status": "consent_required"}

    today = datetime.now(SEOUL).date()
    planted_at = date.fromisoformat(str(cultivation["planted_at"])[:10])
    days_grown = (today - planted_at).days
    if days_grown < 0:
        return {"status": "not_due", "scheduled_date": planted_at.isoformat()}

    cadence_days = DEFAULT_ACTIVITY_CADENCE_DAYS
    cadence_slot = days_grown // cadence_days

    activity_id = f"slot-{cadence_slot}"
    activity_ref = cultivation_ref.collection("activity_recommendations").document(activity_id)
    existing = activity_ref.get()
    if existing.exists:
        return {"status": "suggested", "recommendation": existing.to_dict() or {}}

    saved_records = list(
        user_ref.collection("records")
        .where("cultivation_id", "==", state["cultivation_id"])
        .where("status", "==", "saved")
        .stream()
    )
    saved_records.sort(key=lambda item: str((item.to_dict() or {}).get("record_date", "")), reverse=True)
    record_activities = []
    for snapshot in saved_records:
        values = snapshot.to_dict() or {}
        if values.get("delete_pending"):
            continue  # 삭제 중인 일기의 활동은 Gemini 요청에 넣지 않는다
        record_activities.extend(str(item) for item in values.get("activities", []))
    record_activities = list(dict.fromkeys(record_activities))[:12]
    previous_suggestions = [
        item.to_dict() or {}
        for item in cultivation_ref.collection("activity_recommendations").stream()
    ]
    previous_suggestions.sort(key=lambda item: int(item.get("cadence_slot", 0)), reverse=True)
    previous_recommendation_types = list(dict.fromkeys(
        item["activity_type"]
        for item in previous_suggestions[:RECENT_RECOMMENDATION_LIMIT]
        if "activity_type" in item
    ))

    return {
        "status": "ready",
        "user": user,
        "cultivation": cultivation,
        "plant_name": cultivation.get("plant_name", "식물"),
        "stage": cultivation.get("current_step", "plant"),
        "child_age": str(user.get("child_age", "알 수 없음")),
        "record_activities": record_activities,
        "previous_recommendation_types": previous_recommendation_types,
        "cadence_slot": cadence_slot,
        "scheduled_date": max(planted_at + timedelta(days=cadence_slot * cadence_days), today).isoformat(),
        "activity_ref": activity_ref,
    }


def _request_idea(prompt: str) -> dict:
    model = get_gemini_model()
    response = get_gemini_client().models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.5,
            response_mime_type="application/json",
            response_schema=ActivityIdea,
        ),
    )
    if response.parsed is None:
        raise ValueError("Gemini returned no structured family activity.")
    return response.parsed.model_dump(mode="json")


def generate_activity(state: ActivityState) -> dict:
    # TODO(docs): Define a shared generation and retry budget before reserving work for this slot.
    prompt_path = Path(__file__).resolve().parent / "prompts" / "activity_recommendation.txt"
    recent_types = state["previous_recommendation_types"]
    prompt = prompt_path.read_text(encoding="utf-8").format(
        plant_name=state["plant_name"],
        stage=state["stage"],
        child_age=state["child_age"],
        record_activities=json.dumps(state["record_activities"], ensure_ascii=False),
        previous_recommendation_types=json.dumps(recent_types, ensure_ascii=False),
    )
    idea = _request_idea(prompt)
    if idea["activity_type"] in recent_types:
        # 최근 추천과 같은 유형이면 저장하기 전에 한 번만 다시 만든다. 다시 겹쳐도 더 재시도하지 않고 그대로 쓴다.
        allowed = [kind for kind in get_args(ActivityRecommendationType) if kind not in recent_types]
        logger.warning("Family activity repeated a recent type; regenerating once.")
        retry_prompt = (
            f"{prompt}\n\nYour previous answer repeated a recent family recommendation type. "
            f"Choose activity_type from: {json.dumps(allowed, ensure_ascii=False)}."
        )
        try:
            retried = _request_idea(retry_prompt)
        except Exception as exc:
            # 재시도 응답이 비었거나 호출이 실패해도 이미 받은 유효한 첫 추천은 버리지 않고 저장한다. 내용은 로그에 남기지 않는다.
            logger.warning("Family activity retry failed (%s); saving the first idea.", type(exc).__name__)
        else:
            idea = retried
            if idea["activity_type"] in recent_types:
                logger.warning("Family activity still repeats a recent type after one retry; saving it as is.")
    return {"idea": idea}


def save_activity(state: ActivityState) -> dict:
    reference = state["activity_ref"]
    transaction = get_firestore_client().transaction()
    idea = state["idea"]
    now = datetime.now(timezone.utc)
    recommendation = {
        "status": "suggested",
        "source": "gemini",
        "cadence_slot": state["cadence_slot"],
        "scheduled_date": state["scheduled_date"],
        **idea,
        "created_at": now,
    }

    @firestore.transactional
    def create_once(tx):
        cultivation_snapshot = reference.parent.parent.get(transaction=tx)
        if not cultivation_snapshot.exists:
            return {"status": "not_found"}
        if (cultivation_snapshot.to_dict() or {}).get("status") != "active":
            return {"status": "cultivation_ended"}

        snapshot = reference.get(transaction=tx)
        if snapshot.exists:
            return {"status": "suggested", "recommendation": snapshot.to_dict() or {}}
        tx.create(reference, recommendation)
        return {"status": "suggested", "recommendation": recommendation}

    return create_once(transaction)


def _after_load(state: ActivityState) -> str:
    return "generate" if state.get("status") == "ready" else "end"


_builder = StateGraph(ActivityState)
_builder.add_node("load_context", load_context)
_builder.add_node("generate_activity", generate_activity)
_builder.add_node("save_activity", save_activity)
_builder.set_entry_point("load_context")
_builder.add_conditional_edges("load_context", _after_load, {"generate": "generate_activity", "end": END})
_builder.add_edge("generate_activity", "save_activity")
_builder.add_edge("save_activity", END)
activity_graph = _builder.compile()
