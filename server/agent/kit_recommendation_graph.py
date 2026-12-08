import json
import logging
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


logger = logging.getLogger(__name__)
ACTIVITY_LABELS = {"taste": "같이 맛보기", "smell": "향 맡아 보기", "photograph": "사진 찍기"}
PLANT_TYPE_LABELS = {"leafy": "잎채소", "herb": "허브", "flower": "꽃", "fruiting": "열매채소"}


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
    # Each terminal transition writes its own date field. The top three from
    # each query cover the combined top three without scanning older history.
    past = []
    for date_field, terminal_status in (("harvested_at", "done"), ("ended_at", "ended")):
        snapshots = cultivations.order_by(date_field, direction="DESCENDING").limit(3).stream()
        for snapshot in snapshots:
            cultivation = snapshot.to_dict() or {}
            if cultivation.get("status") == terminal_status and isinstance(cultivation.get(date_field), str):
                past.append((cultivation[date_field], snapshot.id, cultivation))
    past.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    recent = [(cid, cultivation) for _, cid, cultivation in past[:3]]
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
        record_count = 0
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
            record_count += 1
            step = record.get("step")
            if step in get_args(RoadmapStep):
                stages[step] += 1
            activities.update(value for value in (record.get("activities") or []) if value in get_args(Activity))
        history.append({
            "kit_id": kit["kit_id"],
            "plant_name": kit["plant_name"],
            "status": cultivation["status"],
            "record_count": record_count,
            "recorded_steps": dict(stages),
            "recorded_activities": dict(activities),
        })
    return {"history": history}


def _base_plant_name(name: str) -> str:
    if name.endswith(")"):
        return name.rsplit("(", 1)[0].rstrip()
    return name


def select_candidates(state: RecommendationState) -> dict[str, Any]:
    answers = state["answers"]
    kits = get_roadmap_templates()["kits"]
    if answers.support == "simple":
        kits = [kit for kit in kits if kit["support_required"] is False]
    grown = {_base_plant_name(entry["plant_name"]) for entry in state["history"]}
    activity_types = {
        "taste": {"leafy", "herb", "fruiting"},
        "smell": {"herb"},
        "photograph": {"flower", "fruiting"},
    }
    ranked = sorted(
        kits,
        key=lambda kit: (
            answers.plant_type != "any" and kit["plant_type"] != answers.plant_type,
            kit["plant_type"] not in activity_types[answers.activity],
            _base_plant_name(kit["plant_name"]) in grown,
        ),
    )
    unique: dict[str, dict[str, Any]] = {}
    for kit in ranked:
        unique.setdefault(_base_plant_name(kit["plant_name"]), kit)
    candidates = list(unique.values())
    matching = [kit for kit in candidates if kit["plant_type"] == answers.plant_type]
    if answers.plant_type != "any":
        candidates = matching if len(matching) >= 3 else candidates[:3]
    return {"candidates": candidates}


def _fallback_reason(kit: dict[str, Any], answers: KitRecommendationRequest) -> str:
    plant_name = kit["plant_name"]
    base_name = _base_plant_name(plant_name)
    last = base_name[-1:]
    has_batchim = "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0
    particle = "을" if has_batchim else "를"
    plant_type = PLANT_TYPE_LABELS[kit["plant_type"]]
    if answers.plant_type not in {"any", kit["plant_type"]}:
        activity = ACTIVITY_LABELS[answers.activity]
        reason = f"‘{activity}’ 답변을 참고해 다른 종류의 후보인 {plant_type} {plant_name}{particle} 골랐어요."
    else:
        reason = f"{plant_type} 키트인 {plant_name}{particle} 골랐어요."
    if answers.support == "simple":
        reason += " 지지대가 필요 없어요."
    return reason


def _history_fact(history: list[dict[str, Any]]) -> str:
    for entry in history:
        if entry["record_count"]:
            return f"{entry['plant_name']} 재배의 저장 기록 {entry['record_count']}개를 참고했어요."
    entry = history[0]
    return f"{entry['plant_name']} 재배 이력이 있어요. 참고할 저장 기록은 없어요."


def recommend(state: RecommendationState) -> dict[str, Any]:
    candidates = state["candidates"]
    answers = state["answers"]
    history = state["history"]
    history_fact = _history_fact(history) if history else None
    limit = min(3, len(candidates))
    candidate_by_id = {kit["kit_id"]: kit for kit in candidates}
    prompt = {
        "answers": answers.model_dump(),
        "activity_answer_label": ACTIVITY_LABELS[answers.activity],
        "history": history,
        "history_fact": history_fact,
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
                    "보호자에게 말하듯 해요체를 쓰고, 주체 높임 선어말 어미 '-시-'는 쓰지 마세요. "
                    "선택한 종류와 다른 후보에는 activity_answer_label을 직접 인용해 어떤 답변을 참고했는지 밝히세요. "
                    "설문 답변, 후보의 작물 종류·솎아주기·지지대 필요 여부와 기록 요약만 근거로 쓰세요. "
                    "간편하다, 예쁘다, 분위기가 밝다는 등 평가를 쓰거나 재배 기간·식용 여부를 추측하지 마세요. "
                    "support가 simple이면 '지지대가 필요 없어요.'라고 표현하세요. "
                    "history_fact가 있으면 적어도 한 이유에 그대로 넣으세요. "
                    "종료 이유나 재배의 성패를 추정하지 마세요. 기록 빈도를 선호나 성패의 근거로 해석하지 마세요. "
                    "이유는 후보당 160자 이내로 쓰세요."
                ),
                response_mime_type="application/json",
                response_schema=KitRecommendationResponse,
            ),
        )
        result = KitRecommendationResponse.model_validate_json(response.text or "")
        chosen_ids = {item.kit_id for item in result.recommendations}
        if (
            len(result.recommendations) == len(chosen_ids) == limit
            and chosen_ids <= candidate_by_id.keys()
            and all(
                item.reason.strip()
                and (
                    answers.plant_type in {"any", candidate_by_id[item.kit_id]["plant_type"]}
                    or ACTIVITY_LABELS[answers.activity] in item.reason
                )
                and (answers.support != "simple" or "지지대가 필요 없어요" in item.reason)
                for item in result.recommendations
            )
            and (not history_fact or any(history_fact in item.reason for item in result.recommendations))
        ):
            return {"result": result}
        logger.warning("Kit recommendation used ranked fallback: invalid model selections")
    except (
        errors.APIError,
        GoogleAuthError,
        HttpxTransportError,
        Httpx2TransportError,
        OSError,
        RuntimeError,
        ValidationError,
    ) as exc:
        logger.warning("Kit recommendation used ranked fallback: %s", type(exc).__name__)

    return {"result": KitRecommendationResponse(recommendations=[
        RecommendedKit(
            kit_id=kit["kit_id"],
            reason=" ".join(filter(None, (history_fact if index == 0 else None, _fallback_reason(kit, answers)))),
        )
        for index, kit in enumerate(candidates[:limit])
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
