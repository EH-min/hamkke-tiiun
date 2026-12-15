"""eval/care_action_scenarios.json (관리 기록 시나리오 14개) + 서비스 경계(권한·날짜·동시성·불필요한 쓰기)."""
import json
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.models import CareActionResponse, CarePlanResponse
from app.services import care
from tests.fake_firestore import FakeStore
from tests.test_care_scenarios import cultivation_from

SCENARIOS = json.loads((Path(__file__).resolve().parents[2] / "eval" / "care_action_scenarios.json").read_text("utf-8"))
UID, CID = "uid_a", "cul_a"
NOW = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)


def setup_store(scenario: dict) -> FakeStore:
    store = FakeStore()
    base = f"users/{UID}/cultivations/{CID}"
    store.docs[base] = {**cultivation_from(scenario["input"]["cultivation"]), "created_at": NOW}
    for log in scenario["input"]["care_logs"]:
        store.docs[f"{base}/care_logs/{log['entry_key']}"] = {**log, "created_at": NOW, "updated_at": NOW}
    for record in scenario["input"]["records"]:
        fields = {k: v for k, v in record.items() if k != "record_id"}
        store.docs[f"users/{UID}/records/{record['record_id']}"] = {
            **fields, "cultivation_id": CID, "status": "saved", "kind": "roadmap"}
    return store


class StoreCase(unittest.TestCase):
    def use(self, store: FakeStore):
        self.store = store
        self.enterContext(patch.object(care, "get_firestore_client", return_value=store))
        self.enterContext(patch.object(care, "_transact", side_effect=store.run))

    def act(self, request, today, uid=UID, refresh=care.refresh_plan):
        body = {k: v for k, v in request.items() if v is not None}
        return care.record_action(uid, CID, body, today=today, refresh=refresh)

    def log(self, key):
        return self.store.docs.get(f"users/{UID}/cultivations/{CID}/care_logs/{key}")


def failing_refresh(*_args, **_kwargs):
    raise care.CareError("CARE_PLAN_UNAVAILABLE", 503, "x")


class CareActionScenarioTests(StoreCase):
    def test_scenarios(self):
        for replay in (False, True):
            for scenario in SCENARIOS["scenarios"]:
                with self.subTest(scenario["id"], replay=replay):
                    self.run_scenario(scenario, replay)

    def run_scenario(self, scenario, replay):
        self.use(setup_store(scenario))
        self.store.replay = replay
        today = scenario["input"]["today"]
        plan_error = "plan_error" in json.dumps(scenario["expect"].get("responses", []))
        refresh = failing_refresh if plan_error else care.refresh_plan
        responses = [self.act(r, today, refresh=refresh) for r in scenario["requests"]]
        for got, want in zip(responses, scenario["expect"].get("responses", [])):
            CareActionResponse.model_validate(json.loads(json.dumps(got, default=str)), strict=False)
            for field, value in want.items():
                if field in ("changed", "replayed", "plan_error"):
                    self.assertEqual(got.get(field), value, field)
                elif field == "has_plan":
                    self.assertEqual("plan" in got, value)
                else:
                    self.assertEqual(got["entry"].get(field), value, field)
        final = scenario["expect"].get("final", {})
        key = scenario["requests"][0]["entry_key"]
        doc = self.log(key)
        for field, value in final.items():
            if field == "exists":
                self.assertEqual(doc is not None, value)
            elif field == "thinning":
                self.assertEqual({k: self.log("thinning").get(k) for k in value}, value)
            elif field == "answer_request_ids":
                self.assertEqual(doc["request_ids"], value)
            elif field == "request_ids_len":
                self.assertEqual(len(doc["request_ids"]), value)
            elif field == "request_ids_first":
                self.assertEqual(doc["request_ids"][0], value)
            elif field == "request_ids_last":
                self.assertEqual(doc["request_ids"][-1], value)
            else:
                self.assertEqual(doc.get(field), value, field)


def base_scenario(**cultivation):
    """경계 테스트 전용 입력 (시나리오 파일과 별개). 확인 질문 근거 기록 rT1을 함께 둔다."""
    return {"input": {"cultivation": {"kit_id": "cheongchima_lettuce", "planted_at": "2026-11-30", "status": "active",
                                      "current_step": "sprout",
                                      "step_done_at": {"plant": "2026-11-30", "sprout": "2026-12-10"}, **cultivation},
                      "care_logs": [],
                      "records": [{"record_id": "rT1", "record_date": "2026-12-13", "stage": "sprout",
                                   "activities": ["thinning"]}]}}


class CareActionBoundaryTests(StoreCase):
    def setUp(self):
        self.use(setup_store(base_scenario()))

    def error(self, request, today="2026-12-14", **kwargs):
        with self.assertRaises(care.CareError) as raised:
            self.act({"request_id": "req-0001", **request}, today, **kwargs)
        return raised.exception.code

    def test_entry_key_rules(self):
        self.assertEqual(self.error({"action": "done", "entry_key": "weekly_care-2026-13-40"}), "INVALID_ENTRY_KEY")
        self.assertEqual(self.error({"action": "done", "entry_key": "harvest_check"}), "INVALID_ENTRY_KEY")
        self.assertEqual(self.error({"action": "snooze", "entry_key": "water_refill-2026-12-14"}), "INVALID_ENTRY_KEY")
        self.assertEqual(self.error({"action": "answer", "entry_key": "thinning", "answer": "yes"}), "INVALID_ENTRY_KEY")
        self.assertEqual(self.error({"action": "answer", "entry_key": "confirm_thinning-nope", "answer": "yes"}),
                         "INVALID_ENTRY_KEY")

    def test_dill_has_no_thinning(self):
        self.use(setup_store(base_scenario(kit_id="dill")))
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning"}), "INVALID_ENTRY_KEY")

    def test_record_of_other_cultivation_is_rejected(self):
        self.store.docs[f"users/{UID}/records/rT1"]["cultivation_id"] = "cul_other"
        self.assertEqual(self.error({"action": "answer", "entry_key": "confirm_thinning-rT1", "answer": "yes"}),
                         "INVALID_ENTRY_KEY")

    def test_dates(self):
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning", "performed_date": "2026-12-15"}),
                         "INVALID_CARE_DATE")
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning", "performed_date": "2026-11-29"}),
                         "INVALID_CARE_DATE")
        self.assertEqual(self.error({"action": "snooze", "entry_key": "thinning", "snooze_until": "2026-12-18"}),
                         "INVALID_CARE_DATE")
        ok = self.act({"request_id": "req-0002", "action": "done", "entry_key": "thinning",
                       "performed_date": "2026-11-30"}, "2026-12-14")
        self.assertEqual(ok["entry"]["performed_date"], "2026-11-30")

    def test_ended_and_other_user(self):
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning"}, uid="someone_else"),
                         "CULTIVATION_NOT_FOUND")
        self.store.docs[f"users/{UID}/cultivations/{CID}"]["status"] = "ended"
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning"}), "CULTIVATION_ENDED")
        with self.assertRaises(care.CareError) as raised:
            care.refresh_plan(UID, CID, "home", "2026-12-14")
        self.assertEqual(raised.exception.code, "CULTIVATION_ENDED")
        self.assertIsNone(self.log("thinning"))

    def test_log_failure_changes_nothing(self):
        self.store.fail_reads = True
        self.assertEqual(self.error({"action": "done", "entry_key": "thinning"}), "CARE_LOG_UNAVAILABLE")
        self.store.fail_reads = False
        self.assertIsNone(self.log("thinning"))

    def test_saved_log_with_failed_plan_reports_plan_error(self):
        result = self.act({"request_id": "req-0003", "action": "done", "entry_key": "thinning"}, "2026-12-14",
                          refresh=failing_refresh)
        self.assertEqual(result["plan_error"], "CARE_PLAN_UNAVAILABLE")
        self.assertEqual(self.log("thinning")["state"], "done")

    def test_concurrent_requests_keep_one_document(self):
        requests = [{"request_id": f"req-con-{i}", "action": "done" if i % 2 else "snooze", "entry_key": "thinning"}
                    for i in range(10)]
        threads = [threading.Thread(target=self.act, args=(r, "2026-12-14")) for r in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        doc = self.log("thinning")
        self.assertEqual(sorted(doc["request_ids"]), sorted(r["request_id"] for r in requests))
        self.assertEqual(doc["state"], "done")  # 완료 뒤 미루기는 완료를 되돌리지 않는다

    def test_plan_is_not_rewritten_for_same_input(self):
        first = care.refresh_plan(UID, CID, "home", "2026-12-14")
        writes = self.store.writes
        second = care.refresh_plan(UID, CID, "home", "2026-12-14")
        self.assertEqual(self.store.writes, writes)
        self.assertEqual(first, second)
        CarePlanResponse.model_validate({"plan": care.plan_view(second)}, strict=False)

    def test_stale_day_does_not_overwrite_newer_plan(self):
        care.refresh_plan(UID, CID, "home", "2026-12-15")
        old = care.refresh_plan(UID, CID, "home", "2026-12-14")
        self.assertEqual(old["plan_date"], "2026-12-15")

    def test_done_updates_plan_and_undo_restores(self):
        # 되돌리기는 KST 당일만 가능하므로 updated_at도 시나리오 날짜로 고정한다.
        class ScenarioClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(NOW.timestamp(), tz)

        self.enterContext(patch.object(care, "datetime", ScenarioClock))
        self.store.docs[f"users/{UID}/cultivations/{CID}/care_logs/weekly_care-2026-12-07"] = {
            "entry_key": "weekly_care-2026-12-07", "entry_type": "task", "log_type": "weekly_care", "state": "done",
            "performed_date": "2026-12-13", "source": "user", "request_ids": ["req-w"], "updated_at": NOW}
        done = self.act({"request_id": "req-0004", "action": "done", "entry_key": "thinning"}, "2026-12-14")
        self.assertEqual(done["plan"]["today"]["task_type"], "observe")
        line = next(l for l in done["plan"]["status_lines"] if l["log_type"] == "thinning")
        self.assertTrue(line["can_undo"])
        undo = self.act({"request_id": "req-0005", "action": "undo", "entry_key": line["entry_key"]}, "2026-12-14")
        self.assertEqual(undo["plan"]["today"]["task_key"], "thinning")

    def test_best_effort_refresh_never_raises(self):
        with patch.object(care, "refresh_plan", side_effect=RuntimeError("down")):
            care.refresh_plan_best_effort(UID, CID, "record_saved")
        with patch.object(care, "refresh_plan", side_effect=care.CareError(*care.ENDED)):
            care.refresh_plan_best_effort(UID, CID, "record_deleted")
        care.refresh_plan_best_effort(UID, None, "record_deleted")

    def test_record_saved_trigger_writes_plan(self):
        care.refresh_plan_best_effort(UID, CID, "record_saved")
        plan = self.store.docs[f"users/{UID}/cultivations/{CID}/care_plans/current"]
        self.assertEqual((plan["trigger"], plan["source"]), ("record_saved", "care_graph"))
