from typing import Any, Literal

from app.services.kits import get_kit


PhotoObservationCode = Literal[
    "multiple_seedlings_in_one_hole",
    "leaves_near_light",
    "yellow_tomato_blossom",
]

_CHECKS = {
    "multiple_seedlings_in_one_hole": ("sprout", "한 구멍에 여러 싹이 났는지 확인해 보세요."),
    "leaves_near_light": ("leaf", "식물 높이를 재서 연장 막대 설치 기준에 닿았는지 확인해 보세요."),
    "yellow_tomato_blossom": ("leaf", "줄기에 노란 꽃이 피었는지 보고 지지대를 세울 시기인지 확인해 보세요."),
}


def photo_guide_owner_ref(client: Any, uid: str) -> Any:
    return client.collection("photo_guides").document(uid)


def photo_guide_ref(client: Any, uid: str, record_id: str) -> Any:
    return photo_guide_owner_ref(client, uid).collection("records").document(record_id)


def photo_guide_text(observation: str, kit_id: str, step: str) -> str | None:
    check = _CHECKS.get(observation)
    kit = get_kit(kit_id)
    if check is None or kit is None or step != check[0]:
        return None
    if observation == "multiple_seedlings_in_one_hole" and kit.get("thinning_required") is not True:
        return None
    if observation == "yellow_tomato_blossom" and (
        kit.get("support_required") is not True or kit.get("crop_id") != "cherry_tomato"
    ):
        return None
    return check[1]
