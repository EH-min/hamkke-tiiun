"""관리 API: 인증·상태 코드·오류 본문, 응답이 Mock과 같은 모양인지."""
import json
import re
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.auth import require_user
from app.main import app
from app.services import care
from tests.fake_firestore import FakeStore
from tests.test_care_actions import CID, NOW, UID, base_scenario, setup_store
from tests.test_care_actions import SCENARIOS as ACTION_SCENARIOS
from tests.test_care_scenarios import SCENARIOS, cultivation_from, plan_for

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


def nulls(value, path="$"):
    if value is None:
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in nulls(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in nulls(v, f"{path}[{i}]")]
    return []


def store_for(data: dict) -> FakeStore:
    """재배 시나리오 입력을 Firestore 문서 모양으로 넣는다 (API 경로 전체를 거치게)."""
    store = FakeStore()
    base = f"users/{UID}/cultivations/{CID}"
    store.docs[base] = {**cultivation_from(data), "created_at": NOW}
    for log in data["care_logs"]:
        day = date.fromisoformat(log.get("updated_date") or log.get("performed_date") or log.get("answered_date")
                                 or data["today"])
        stamp = datetime(day.year, day.month, day.day, 3, tzinfo=timezone.utc)  # KST 12:00
        store.docs[f"{base}/care_logs/{log['entry_key']}"] = {
            **{k: v for k, v in log.items() if k != "updated_date"}, "request_ids": [], "created_at": stamp,
            "updated_at": stamp}
    for record in data["records"]:
        doc = {"cultivation_id": CID, "status": "saved", "kind": "roadmap", "record_date": record["record_date"],
               "stage": record["stage"], "activities": record["activities"]}
        if record.get("change_kind"):
            doc["change"] = {"kind": record["change_kind"]}
        if record.get("care_note_sign"):
            doc["care_note"] = {"sign": record["care_note_sign"]}
        store.docs[f"users/{UID}/records/{record['record_id']}"] = doc
    return store


class ResponseContractTests(unittest.TestCase):
    """실제 FastAPI 응답(JSON)이 앱 타입(app/src/types/care.ts)과 맞는지: null 없음(선택 필드는 빠짐),
    날짜는 YYYY-MM-DD, computed_at은 시간대가 있는 ISO 8601, 오류는 {error:{code,message}}."""

    DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def setUp(self):
        self.enterContext(patch("app.main.get_firebase_app"))
        app.dependency_overrides[require_user] = lambda: {"uid": UID}
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def serve(self, store, today):
        self.enterContext(patch.object(care, "get_firestore_client", return_value=store))
        self.enterContext(patch.object(care, "_transact", side_effect=store.run))
        self.enterContext(patch.object(care, "kst_today", return_value=today))

    def assert_dates(self, value, path="$"):
        if isinstance(value, dict):
            for k, v in value.items():
                if k.endswith("_date") or k in ("snooze_until",):
                    self.assertRegex(v, self.DATE, f"{path}.{k}")
                self.assert_dates(v, f"{path}.{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                self.assert_dates(v, f"{path}[{i}]")

    def test_plan_json_matches_graph_for_every_scenario(self):
        for scenario in SCENARIOS["scenarios"]:
            data = scenario["input"]
            if data["status"] != "active" or data.get("inputs_unavailable"):
                continue
            with self.subTest(scenario["id"]):
                self.serve(store_for(data), data["today"])
                res = self.client.post(f"/cultivations/{CID}/care-plan", json={})
                self.assertEqual(res.status_code, 200)
                body = res.json()
                self.assertEqual(nulls(body), [])
                self.assert_dates(body)
                computed = datetime.fromisoformat(body["plan"]["computed_at"])
                self.assertIsNotNone(computed.tzinfo)
                self.assertEqual(strip(body["plan"]), strip(plan_for(data)))

    def test_action_json_has_no_nulls(self):
        for scenario in ACTION_SCENARIOS["scenarios"]:
            with self.subTest(scenario["id"]):
                store = setup_store(scenario)
                self.serve(store, scenario["input"]["today"])
                for request in scenario["requests"]:
                    res = self.client.post(f"/cultivations/{CID}/care-actions",
                                           json={k: v for k, v in request.items() if v is not None})
                    body = res.json()
                    self.assertEqual(nulls(body), [], request)
                    self.assert_dates(body)
                    if res.status_code == 200:
                        self.assertTrue({"entry", "changed", "replayed"} <= set(body))
                        self.assertEqual(len({"plan", "plan_error"} & set(body)), 1)
                    else:
                        self.assertEqual(set(body), {"error"})
                        self.assertEqual(set(body["error"]), {"code", "message"})

    def test_plan_error_body_matches_mock(self):
        store = setup_store(base_scenario())
        self.serve(store, "2026-12-14")
        with patch.object(care, "run_care_graph", side_effect=RuntimeError("graph down")):
            res = self.client.post(f"/cultivations/{CID}/care-actions",
                                   json={"request_id": "req-contract-1", "action": "done", "entry_key": "thinning"})
        mock = json.loads((MOCKS / "action_plan_error.json").read_text("utf-8"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(set(res.json()), set(mock))
        self.assertEqual(set(res.json()["entry"]), set(mock["entry"]))

    def test_error_bodies_match_mock(self):
        """errors.json의 상태 코드·본문과 같은지. INVALID_REQUEST 문구만 공통 검증 처리기 문구라 code만 본다."""
        mock = json.loads((MOCKS / "errors.json").read_text("utf-8"))
        store = setup_store(base_scenario())
        self.serve(store, "2026-12-14")
        plan, act = f"/cultivations/{CID}/care-plan", f"/cultivations/{CID}/care-actions"
        req = {"request_id": "req-contract-2", "action": "done", "entry_key": "thinning"}
        cases = {
            ("care_plan", "CULTIVATION_NOT_FOUND"): lambda: self.client.post("/cultivations/nope/care-plan", json={}),
            ("care_actions", "CULTIVATION_NOT_FOUND"): lambda: self.client.post("/cultivations/nope/care-actions", json=req),
            ("care_actions", "INVALID_REQUEST"): lambda: self.client.post(act, json={**req, "performed_date": None}),
            ("care_actions", "INVALID_ENTRY_KEY"): lambda: self.client.post(act, json={**req, "entry_key": "nope"}),
            ("care_actions", "INVALID_CARE_DATE"): lambda: self.client.post(act, json={**req, "performed_date": "2026-12-15"}),
        }
        for (group, code), call in cases.items():
            with self.subTest(code=code, group=group):
                self.check(call(), mock[group][code], code)
        store.fail_reads = True
        self.check(self.client.post(plan, json={}), mock["care_plan"]["CARE_PLAN_UNAVAILABLE"], "CARE_PLAN_UNAVAILABLE")
        self.check(self.client.post(act, json=req), mock["care_actions"]["CARE_LOG_UNAVAILABLE"], "CARE_LOG_UNAVAILABLE")
        store.fail_reads = False
        store.docs[f"users/{UID}/cultivations/{CID}"]["status"] = "done"
        self.check(self.client.post(plan, json={}), mock["care_plan"]["CULTIVATION_ENDED"], "CULTIVATION_ENDED")
        self.check(self.client.post(act, json=req), mock["care_actions"]["CULTIVATION_ENDED"], "CULTIVATION_ENDED")

    def check(self, res, want, code):
        self.assertEqual(res.status_code, want["status"], code)
        if code == "INVALID_REQUEST":
            self.assertEqual(res.json()["error"]["code"], code)
        else:
            self.assertEqual(res.json(), want["body"], code)
