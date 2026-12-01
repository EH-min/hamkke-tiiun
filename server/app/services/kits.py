import json
from functools import lru_cache
from pathlib import Path
from typing import Any


@lru_cache(maxsize=1)
def get_roadmap_templates() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / "config" / "roadmap_templates.json"
    with path.open(encoding="utf-8") as template_file:
        return json.load(template_file)


def get_kit(kit_id: str) -> dict[str, Any] | None:
    for kit in get_roadmap_templates().get("kits", []):
        if kit.get("kit_id") == kit_id:
            return kit
    return None


def _render_template(value: Any, plant_name: str) -> Any:
    if isinstance(value, str):
        return value.replace("{plant_name}", plant_name)
    if isinstance(value, list):
        return [_render_template(item, plant_name) for item in value]
    if isinstance(value, dict):
        return {
            key: _render_template(item, plant_name)
            for key, item in value.items()
        }
    return value


def build_cultivation_schedule(kit: dict[str, Any]) -> list[dict[str, Any]]:
    common = get_roadmap_templates()["common_template"]
    plant_name = kit["plant_name"]
    schedule: list[dict[str, Any]] = []

    for entry in common["schedule_order"]:
        kind = entry["kind"]
        key = entry["key"]

        if kind == "growth":
            template = common["growth_steps"][key]
            item = {"kind": "growth", "step": key}
        elif kind == "management":
            required_field = common["conditional_management"][key]
            if kit.get(required_field) is not True:
                continue
            template = common["management_schedules"][key]
            item = {"kind": "management", "management_type": key}
        else:
            raise ValueError(f"Unsupported schedule kind: {kind}")

        item.update(_render_template(template, plant_name))
        schedule.append(item)

    return schedule
