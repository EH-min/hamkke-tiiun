import json
from collections import Counter
from typing import Any, TypedDict, get_args

from google.auth.exceptions import GoogleAuthError
from google.genai import errors, types
from httpx import TransportError as HttpxTransportError
from httpx2 import TransportError as Httpx2TransportError
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from app.firestore import get_firestore_client
from app.models import Activity, KitRecommendationRequest, KitRecommendationResponse, RecommendedKit, RoadmapStep
from app.services.account_deletion import account_deletion_pending
from app.services.gemini import get_gemini_client, get_gemini_model
from app.services.kits import get_kit, get_roadmap_templates


class RecommendationAccountDeleting(Exception):
    """The account began deletion after recommendation admission."""


class RecommendationState(TypedDict, total=False):
    uid: str
    active_id: str | None
    answers: KitRecommendationRequest
    history: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    result: KitRecommendationResponse


def load_history(state: RecommendationState) -> dict[str, Any]:
    user = get_firestore_client().collection("users").document(state["uid"])
    cultivations = user.collection("cultivations")
    # The completion transaction sets harvested_at only on completed cultivations.
    completed = cultivations.order_by("harvested_at", direction="DESCENDING").limit(3).stream()
    recent = [(snapshot.id, snapshot.to_dict() or {}) for snapshot in completed]
    active_id = state["active_id"]
    if active_id:
        active = cultivations.document(active_id).get().to_dict() or {}
        if active.get("status") == "active":
            recent.insert(0, (active_id, active))

    history = []
    for cid, cultivation in recent:
        kit = get_kit(cultivation.get("kit_id"))
        if kit is None:
            continue
        stages: Counter[str] = Counter()
        activities: Counter[str] = Counter()
        records = (
            user.collection("records")
            .where("cultivation_id", "==", cid)
            .where("status", "==", "saved")
            .order_by("record_date", direction="DESCENDING")
            .order_by("created_at", direction="DESCENDING")
            .limit(20)
        )
        for snapshot in records.select(["delete_pending", "step", "activities"]).stream():
            record = snapshot.to_dict() or {}
            if record.get("delete_pending"):
                continue
            step = record.get("step")
            if step in get_args(RoadmapStep):
                stages[step] += 1
            activities.update(value for value in (record.get("activities") or []) if value in get_args(Activity))
        history.append({
            "kit_id": kit["kit_id"],
            "plant_name": kit["plant_name"],
            "status": cultivation["status"],
            "recorded_steps": dict(stages),
            "recorded_activities": dict(activities),
        })
    return {"history": history}


def select_candidates(state: RecommendationState) -> dict[str, Any]:
    answers = state["answers"]
    kits = get_roadmap_templates()["kits"]
    if answers.support == "simple":
        kits = [kit for kit in kits if kit["support_required"] is False]
    grown = {entry["kit_id"] for entry in state["history"]}
    activity_types = {
        "taste": {"leafy", "herb", "fruiting"},
        "smell": {"herb"},
        "photograph": {"flower", "fruiting"},
    }
    candidates = sorted(
        kits,
        key=lambda kit: (
            answers.plant_type != "any" and kit["plant_type"] != answers.plant_type,
            kit["plant_type"] not in activity_types[answers.activity],
            kit["kit_id"] in grown,
        ),
    )
    matching = [kit for kit in candidates if kit["plant_type"] == answers.plant_type]
    if answers.plant_type != "any":
        candidates = matching if len(matching) >= 3 else candidates[:3]
    return {"candidates": candidates}


def _fallback_reason(plant_name: str) -> str:
    base_name = plant_name.rsplit("(", 1)[0].rstrip() if plant_name.endswith(")") else plant_name
    last = base_name[-1:]
    has_batchim = "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0
    particle = "을" if has_batchim else "를"
    return f"재배 조건과 해 보고 싶은 활동을 참고해 {plant_name}{particle} 골랐어요."


def recommend(state: RecommendationState) -> dict[str, Any]:
    candidates = state["candidates"]
    limit = min(3, len(candidates))
    candidate_ids = {kit["kit_id"] for kit in candidates}
    prompt = {
        "answers": state["answers"].model_dump(),
        "history": state["history"],
        "candidates": candidates,
        "recommendation_count": limit,
    }
    if account_deletion_pending(state["uid"]):
        raise RecommendationAccountDeleting

    try:
        response = get_gemini_client().models.generate_content(
            model=get_gemini_model(),
            contents=json.dumps(prompt, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=(
                    "틔운 미니의 다음 작물을 추천하세요. 후보에서 recommendation_count개를 중복 없이 고르고, "
                    "설문 답변과 재배 기록의 단계·활동에 잘 맞는 순서로 정렬하세요. "
                    "작물마다 한국어 한 문장으로 이유를 설명하세요. "
                    "기록 빈도를 선호나 재배 성공의 증거로 단정하지 마세요. "
                    "후보 정보에 없는 재배 기간, 난이도, 식용 여부를 단정하지 마세요."
                ),
                response_mime_type="application/json",
                response_schema=KitRecommendationResponse,
            ),
        )
        result = KitRecommendationResponse.model_validate_json(response.text or "")
        chosen_ids = {item.kit_id for item in result.recommendations}
        if (
            len(result.recommendations) == len(chosen_ids) == limit
            and chosen_ids <= candidate_ids
            and all(item.reason.strip() for item in result.recommendations)
        ):
            return {"result": result}
    except (
        errors.APIError,
        GoogleAuthError,
        HttpxTransportError,
        Httpx2TransportError,
        OSError,
        RuntimeError,
        ValidationError,
    ):
        pass

    return {"result": KitRecommendationResponse(recommendations=[
        RecommendedKit(
            kit_id=kit["kit_id"],
            reason=_fallback_reason(kit["plant_name"]),
        )
        for kit in candidates[:limit]
    ])}


builder = StateGraph(RecommendationState)
builder.add_node("load_history", load_history)
builder.add_node("select_candidates", select_candidates)
builder.add_node("recommend", recommend)
builder.add_edge(START, "load_history")
builder.add_edge("load_history", "select_candidates")
builder.add_edge("select_candidates", "recommend")
builder.add_edge("recommend", END)
kit_recommendation_graph = builder.compile()
