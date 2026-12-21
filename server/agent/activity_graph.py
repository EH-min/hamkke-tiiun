import hashlib
import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, TypedDict, get_args
from zoneinfo import ZoneInfo

from google.cloud import firestore
from google.genai import types
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from agent.care_graph import activity_basis
from app.firestore import get_firestore_client
from app.models import ActivityRecommendationType
from app.services.gemini import get_gemini_client, get_gemini_model
from app.services.growth_situation import growth_situation, situation_copy


logger = logging.getLogger(__name__)
SEOUL = ZoneInfo("Asia/Seoul")
DEFAULT_ACTIVITY_CADENCE_DAYS = 5
# 최근 추천 3개의 유형·제목을 프롬프트에 넘긴다. 다시 만들기는 바로 앞 추천과 유형·상황이 모두 같을 때 한 번만 (05-agent.md "반복 막기")
RECENT_RECOMMENDATION_LIMIT = 3
# 활동 문구 규칙이 바뀌면 올린다. 같은 상황이라도 예전 규칙으로 저장한 추천을 다시 쓰지 않고 새로 만든다 (05-agent.md)
ACTIVITY_COPY_VERSION = "2026-12-21"
STEP_TITLES = {"plant": "씨앗 심기", "wait": "싹 기다리기", "sprout": "새싹 만나기", "leaf": "잎이 자라요", "harvest": "수확"}
# 단계마다 아직 일어나지 않은 일을 활동에 넣지 않게 하는 사실 한 줄 (프롬프트용)
STEP_FACTS = {
    "plant": "Seeds were just planted today. Nothing has sprouted.",
    "wait": "No sprout is visible yet. There are no leaves to look at.",
    "sprout": "Small first sprouts have appeared. True leaves are only beginning.",
    "leaf": "Leaves are growing and getting bigger.",
    "harvest": "The plant has grown enough to harvest.",
}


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
    situation: str
    situation_note: str
    latest_change: str
    days_since_record: int
    state_key: str
    child_age: str
    record_activities: list[str]
    recent_recommendations: list[dict[str, str]]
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

    saved_records = list(
        user_ref.collection("records")
        .where("cultivation_id", "==", state["cultivation_id"])
        .where("status", "==", "saved")
        .stream()
    )
    record_values = [snapshot.to_dict() or {} for snapshot in saved_records]
    # 삭제 중인(delete_pending) 기록은 상태와 Gemini 요청에 넣지 않는다
    record_values = [values for values in record_values if not values.get("delete_pending")]
    record_values.sort(key=lambda values: str(values.get("record_date", "")), reverse=True)
    last_record_date = str(record_values[0].get("record_date", ""))[:10] if record_values else None
    situation = growth_situation(cultivation, today, last_record_date)
    # 관리 기준 = 오늘의 유효한 관리 계획(읽기만). 완료·미룬 관리는 활동으로 권하지 않는다 (05-agent.md "관리 계획 연동")
    plan_snapshot = cultivation_ref.collection("care_plans").document("current").get()
    plan = plan_snapshot.to_dict() if plan_snapshot.exists else None
    activity_situation, care_basis = activity_basis(plan, cultivation, today.isoformat())
    situation = {**situation, "code": None if activity_situation == "none" else activity_situation}
    # 같은 회차라도 단계·활동 상황·마지막 기록일·오늘 할 일이 바뀌면 새 추천을 만든다
    state_key = f"{situation['step']}.{activity_situation}.{last_record_date or '-'}.{care_basis}"
    key_hash = hashlib.sha1(f"{ACTIVITY_COPY_VERSION}:{state_key}".encode()).hexdigest()[:8]
    activity_id = f"slot-{cadence_slot}-{key_hash}"
    activity_ref = cultivation_ref.collection("activity_recommendations").document(activity_id)
    existing = activity_ref.get()
    if existing.exists:
        return {"status": "suggested", "recommendation": {**(existing.to_dict() or {}), "activity_id": activity_id}}

    record_activities = []
    for values in record_values:
        record_activities.extend(str(item) for item in values.get("activities", []))
    record_activities = list(dict.fromkeys(record_activities))[:12]
    # 가장 최근 저장 기록의 change.text만 쓴다(05-agent.md). 그 기록에 문장이 없으면(비교 신뢰도가 낮거나 자유 기록)
    # 더 오래된 기록의 변화를 "최근 변화"로 끌어오지 않고 비워 둔다. 지난 기록 뒤 일수와 같은 기록을 가리키게 하기 위해서다.
    latest = record_values[0] if record_values else {}
    latest_change_values = latest.get("change") if latest.get("kind", "roadmap") == "roadmap" else None
    latest_change = (
        str(latest_change_values["text"])
        if isinstance(latest_change_values, dict) and latest_change_values.get("text")
        else ""
    )
    copy = situation_copy(situation)
    previous_suggestions = [
        item.to_dict() or {}
        for item in cultivation_ref.collection("activity_recommendations").stream()
    ]
    previous_suggestions.sort(
        key=lambda item: (int(item.get("cadence_slot", 0)), str(item.get("created_at", ""))), reverse=True
    )
    recent_recommendations = [
        {
            "activity_type": str(item["activity_type"]),
            "title": str(item.get("title", "")),
            "situation": str(item.get("situation") or "none"),
        }
        for item in previous_suggestions
        if "activity_type" in item
    ][:RECENT_RECOMMENDATION_LIMIT]

    return {
        "status": "ready",
        "user": user,
        "cultivation": cultivation,
        "plant_name": cultivation.get("plant_name", "식물"),
        "stage": situation["step"],
        "situation": situation["code"] or "",
        "situation_note": (
            f"Today's task: {copy['headline']} - {copy['guide']}"
            + (f" / Coming next: {copy['next']}" if copy.get("next") else "")
        ) if copy else "",
        "latest_change": latest_change,
        "days_since_record": int(situation["days_since_record"]),
        "state_key": state_key,
        "child_age": str(user.get("child_age", "알 수 없음")),
        "record_activities": record_activities,
        "recent_recommendations": recent_recommendations,
        "cadence_slot": cadence_slot,
        "scheduled_date": today.isoformat(),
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
    recent = state.get("recent_recommendations") or []
    situation = state.get("situation") or "none"
    prompt = prompt_path.read_text(encoding="utf-8").format(
        plant_name=state["plant_name"],
        stage=f"{STEP_TITLES.get(state['stage'], state['stage'])} ({state['stage']}). {STEP_FACTS.get(state['stage'], '')}",
        situation_code=situation,
        situation=state.get("situation_note") or "none",
        latest_change=state.get("latest_change") or "none",
        days_since_record=state.get("days_since_record", "unknown"),
        child_age=state["child_age"],
        record_activities=json.dumps(state["record_activities"], ensure_ascii=False),
        recent_recommendations=json.dumps(
            [{"activity_type": item["activity_type"], "title": item["title"]} for item in recent], ensure_ascii=False
        ),
    )
    idea = _request_idea(prompt)
    previous = recent[0] if recent else None
    if previous and idea["activity_type"] == previous["activity_type"] and previous["situation"] == situation:
        # 바로 앞 추천과 유형도 상황도 같으면 저장하기 전에 한 번만 다시 만든다. 다시 겹쳐도 더 재시도하지 않고 그대로 쓴다.
        allowed = [kind for kind in get_args(ActivityRecommendationType) if kind != previous["activity_type"]]
        logger.warning("Family activity repeated the previous type in the same situation; regenerating once.")
        retry_prompt = (
            f"{prompt}\n\nYour previous answer repeated the type of the family's previous recommendation in the same situation. "
            f"Choose activity_type from: {json.dumps(allowed, ensure_ascii=False)}."
        )
        try:
            retried = _request_idea(retry_prompt)
        except Exception as exc:
            # 재시도 응답이 비었거나 호출이 실패해도 이미 받은 유효한 첫 추천은 버리지 않고 저장한다. 내용은 로그에 남기지 않는다.
            logger.warning("Family activity retry failed (%s); saving the first idea.", type(exc).__name__)
        else:
            idea = retried
            if idea["activity_type"] == previous["activity_type"]:
                logger.warning("Family activity still repeats the previous type after one retry; saving it as is.")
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
        "state_key": state["state_key"],
        "situation": state["situation"] or None,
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
            return {"status": "suggested", "recommendation": {**(snapshot.to_dict() or {}), "activity_id": reference.id}}
        tx.create(reference, {key: value for key, value in recommendation.items() if value is not None})
        return {"status": "suggested", "recommendation": {**recommendation, "activity_id": reference.id}}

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
