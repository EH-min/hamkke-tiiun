from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from agent.cultivation_help_graph import cultivation_help_graph
from agent.privacy import mask_child_name
from app.auth import require_user
from app.firestore import get_firestore_client
from app.models import CultivationHelpRequest, CultivationHelpResponse


router = APIRouter(tags=["cultivation help"])


@router.post("/cultivation-help", response_model=CultivationHelpResponse)
def answer_cultivation_help(
    request: CultivationHelpRequest,
    user: Annotated[dict[str, Any], Depends(require_user)],
) -> CultivationHelpResponse:
    user_ref = get_firestore_client().collection("users").document(user["uid"])
    profile = user_ref.get().to_dict() or {}
    if not profile.get("consent_at"):
        raise HTTPException(
            status_code=403,
            detail={"code": "CONSENT_REQUIRED", "message": "보호자 동의가 필요해요."},
        )
    cultivation_id = profile.get("active_cultivation_id")
    cultivation = (
        user_ref.collection("cultivations").document(cultivation_id).get().to_dict() or {}
        if cultivation_id else {}
    )
    question = mask_child_name(
        request.question, profile.get("call_name") or "", profile.get("child_name") or "",
        address_variants=True,
    )
    result = cultivation_help_graph.invoke({
        "question": question,
        "use_model": False,
        "tomato_kit": (
            cultivation.get("status") == "active"
            and cultivation.get("kit_id") in {"cherry_tomato", "yellow_cherry_tomato"}
        ),
    })
    return result["result"]
