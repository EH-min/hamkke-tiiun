"""eval/care_scenarios.json (재배 시나리오 38개)을 그대로 읽어 재배 관리 그래프를 확인한다. 기대값은 파일에만 있다."""
import json
import unittest
from pathlib import Path

from agent.care_graph import activity_basis, run_care_graph
from app.models import CarePlan
from app.services.kits import build_cultivation_schedule, get_kit

SCENARIOS = json.loads((Path(__file__).resolve().parents[2] / "eval" / "care_scenarios.json").read_text("utf-8"))


def cultivation_from(data: dict) -> dict:
    kit = get_kit(data["kit_id"])
    return {
        "kit_id": data["kit_id"], "crop_id": kit["crop_id"], "plant_name": kit["plant_name"],
        "plant_type": kit["plant_type"], "planted_at": data["planted_at"], "status": data["status"],
        "current_step": data["current_step"], "step_done_at": data["step_done_at"], "guide_index": 0,
        "schedule": build_cultivation_schedule(kit),
    }


def plan_for(data: dict) -> dict:
    if data["status"] != "active":
        return {"error": "CULTIVATION_ENDED"}  # 서비스가 그래프를 실행하기 전에 409로 막는다 (care.py _require_active)
    inputs = {
        "today": data["today"], "cultivation": cultivation_from(data),
        "logs": {log["entry_key"]: log for log in data["care_logs"]},
        "records": sorted(data["records"], key=lambda r: r["record_date"])[-2:],
        "inputs_ok": not data.get("inputs_unavailable"),
    }
    return run_care_graph(inputs)


def mismatches(scenario: dict) -> list[str]:
    data, expect = scenario["input"], scenario["expect"]
    plan = plan_for(data)
    if "error" in expect:
        return [] if plan.get("error") == expect["error"] else [f"error {plan.get('error')}"]
    errors = []
    CarePlan.model_validate({**plan, "computed_at": "2026-12-14T09:00:00+09:00"}, strict=False)
    today = plan["today"]
    keys = [today["task_key"]] + [u["task_key"] for u in plan["upcoming"]]

    def check(name, got, want):
        if got != want:
            errors.append(f"{name}: got {got!r} want {want!r}")

    if "source" in expect:
        check("source", plan["source"], expect["source"])
    for field, want in expect.get("today", {}).items():
        if field == "has_push":
            check("today.has_push", "push" in today, want)
        elif field == "guide_contains":
            check("today.guide_contains", want in today["guide"], True)
        elif field == "situation":
            check("situation", plan.get("situation"), want)
        else:
            check(f"today.{field}", today.get(field), want)
    if "upcoming_keys" in expect:
        check("upcoming_keys", [u["task_key"] for u in plan["upcoming"]], expect["upcoming_keys"])
    if "upcoming_snoozed" in expect:
        check("upcoming_snoozed", [u["task_key"] for u in plan["upcoming"] if u.get("snoozed")],
              expect["upcoming_snoozed"])
    for key in expect.get("not_in_plan", []):
        check(f"not_in_plan {key}", key in keys, False)
    if expect.get("no_question"):
        check("question", plan.get("question"), None)
    if expect.get("no_check"):
        check("check", plan.get("check"), None)
    if "question" in expect:
        got = plan.get("question") or {}
        check("question", {k: got.get(k) for k in expect["question"]}, expect["question"])
    if "check_type" in expect:
        check("check_type", (plan.get("check") or {}).get("check_type"), expect["check_type"])
    items = (plan.get("check") or {}).get("items", [])
    if "check_first_fact" in expect:
        check("check_first_fact", items[0]["fact_id"] if items else None, expect["check_first_fact"])
    if "check_done_facts" in expect:
        check("check_done_facts", [i["fact_id"] for i in items if i["state"] == "done"], expect["check_done_facts"])
    if "reason_contains" in expect:
        check("reason_contains", expect["reason_contains"] in today.get("reason", ""), True)
    if "reason_not_contains" in expect:
        check("reason_not_contains", expect["reason_not_contains"] in today.get("reason", ""), False)
    for want in expect.get("status_lines", []):
        got = next((line for line in plan["status_lines"] if line["log_type"] == want["log_type"]), {})
        check(f"status_line {want['log_type']}", {k: got.get(k) for k in want}, want)
    for log_type in expect.get("status_log_types_exclude", []):
        check(f"status exclude {log_type}", log_type in [l["log_type"] for l in plan["status_lines"]], False)
    if "activity" in expect:
        situation, basis = activity_basis(plan, cultivation_from(data), data["today"])
        check("activity", {"activity_situation": situation, "care_basis": basis}, expect["activity"])
    return errors


class CareScenarioTests(unittest.TestCase):
    def test_scenarios(self):
        for scenario in SCENARIOS["scenarios"]:
            with self.subTest(scenario["id"]):
                self.assertEqual(mismatches(scenario), [], scenario["title"])


if __name__ == "__main__":
    failed = {s["id"]: m for s in SCENARIOS["scenarios"] if (m := mismatches(s))}
    print(f"{len(SCENARIOS['scenarios']) - len(failed)}/{len(SCENARIOS['scenarios'])} passed")
    for key, problems in failed.items():
        print(key, problems)
