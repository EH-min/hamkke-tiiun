"""관리 API: 인증·상태 코드·오류 본문, 응답이 Mock과 같은 모양인지."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.auth import require_user
from app.main import app
from app.services import care
from tests.test_care_actions import CID, UID, base_scenario, setup_store
from tests.test_care_scenarios import SCENARIOS, plan_for

MOCKS = Path(__file__).resolve().parents[2] / "app" / "src" / "mocks" / "care"
IGNORED = {"computed_at", "input_hash", "trigger"}


class CareApiTests(unittest.TestCase):
    def setUp(self):
        self.store = setup_store(base_scenario())
        self.enterContext(patch.object(care, "get_firestore_client", return_value=self.store))
        self.enterContext(patch.object(care, "_transact", side_effect=self.store.run))
        self.enterContext(patch.object(care, "kst_today", return_value="2026-12-14"))
        self.enterContext(patch("app.main.get_firebase_app"))
        app.dependency_overrides[require_user] = lambda: {"uid": UID}
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def post(self, path, body):
        return self.client.post(f"/cultivations/{CID}/{path}", json=body)

    def test_plan_and_action(self):
        plan = self.post("care-plan", {})
        self.assertEqual(plan.status_code, 200)
        self.assertEqual(plan.json()["plan"]["plan_date"], "2026-12-14")
        self.assertIsInstance(plan.json()["plan"]["computed_at"], str)
        done = self.post("care-actions", {"request_id": "req-api-1", "action": "done", "entry_key": "thinning"})
        self.assertEqual(done.status_code, 200)
        self.assertEqual(set(done.json()), {"entry", "changed", "replayed", "plan"})
        again = self.post("care-actions", {"request_id": "req-api-1", "action": "done", "entry_key": "thinning"})
        self.assertTrue(again.json()["replayed"])

    def test_errors(self):
        bad = self.post("care-actions", {"request_id": "short", "action": "done", "entry_key": "thinning"})
        self.assertEqual((bad.status_code, bad.json()["error"]["code"]), (422, "INVALID_REQUEST"))
        bad = self.post("care-actions", {"request_id": "req-api-2", "action": "done", "entry_key": "thinning",
                                         "answer": "yes"})
        self.assertEqual(bad.json()["error"]["code"], "INVALID_REQUEST")
        key = self.post("care-actions", {"request_id": "req-api-3", "action": "done", "entry_key": "nope"})
        self.assertEqual((key.status_code, key.json()["error"]["code"]), (422, "INVALID_ENTRY_KEY"))
        missing = self.client.post("/cultivations/nope/care-plan", json={})
        self.assertEqual((missing.status_code, missing.json()["error"]["code"]), (404, "CULTIVATION_NOT_FOUND"))
        self.store.fail_reads = True
        down = self.post("care-plan", {})
        self.assertEqual((down.status_code, down.json()["error"]["code"]), (503, "CARE_PLAN_UNAVAILABLE"))
        self.store.fail_reads = False
        self.store.docs[f"users/{UID}/cultivations/{CID}"]["status"] = "done"
        ended = self.post("care-plan", {})
        self.assertEqual((ended.status_code, ended.json()["error"]["code"]), (409, "CULTIVATION_ENDED"))

    def test_requires_token(self):
        app.dependency_overrides.clear()
        self.assertEqual(self.post("care-plan", {}).json()["error"]["code"], "UNAUTHENTICATED")


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in IGNORED}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


class MockCompatibilityTests(unittest.TestCase):
    """같은 상황의 재배 시나리오로 만든 실제 계획이 Mock 계획과 값까지 같은지.
    시각·해시·trigger와 기록 문서 id(시나리오 rT1 ↔ Mock 임의 id)만 뺀다."""

    PAIRS = {"plan_user_a_thinning_due": "C01", "plan_user_b_waiting": "C02", "plan_user_a_after_done": "C03",
             "plan_weekly_due": "C07", "plan_germination_delay": "C15", "plan_question_confirm_thinning": "C17",
             "plan_question_extension_height": "C21", "plan_extension_pole_due": "C22",
             "plan_check_growth_stall": "C26", "plan_harvest_check": "C28"}

    def test_mock_values(self):
        scenarios = {s["id"]: s for s in SCENARIOS["scenarios"]}
        for mock_name, scenario_id in self.PAIRS.items():
            with self.subTest(mock_name):
                mock = strip(json.loads((MOCKS / f"{mock_name}.json").read_text("utf-8"))["plan"])
                plan = strip(plan_for(scenarios[scenario_id]["input"]))
                for item in (mock, plan):
                    if item.get("question", {}).get("record_id"):
                        item["question"].pop("record_id")
                        item["question"]["question_key"] = item["question"]["question_key"].split("-")[0]
                self.assertEqual(plan, mock)
