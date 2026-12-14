"""Firestore 에뮬레이터에서 실제 트랜잭션(경합·재시도)으로 관리 기록·계획을 확인한다.
FIRESTORE_EMULATOR_HOST가 없으면 건너뛴다. 운영 Firestore에는 붙지 않는다(가짜 프로젝트 id).

    java -jar cloud-firestore-emulator-*.jar --host=127.0.0.1 --port=8765
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8765 python -m pytest tests/test_care_emulator.py
"""
import os
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import patch

from app.services import care
from tests.test_care_scenarios import cultivation_from

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST")
PROJECT = "demo-care-emulator"
UID, CID = "uid_emu", "cul_emu"


@unittest.skipUnless(HOST, "FIRESTORE_EMULATOR_HOST가 없어 에뮬레이터 테스트를 건너뜀")
class CareEmulatorTests(unittest.TestCase):
    def setUp(self):
        from google.cloud import firestore
        urllib.request.urlopen(urllib.request.Request(
            f"http://{HOST}/emulator/v1/projects/{PROJECT}/databases/(default)/documents", method="DELETE"))
        self.db = firestore.Client(project=PROJECT)
        self.enterContext(patch.object(care, "get_firestore_client", return_value=self.db))
        self.enterContext(patch.object(care, "kst_today", return_value="2026-12-14"))
        self.cultivation = self.db.document(f"users/{UID}/cultivations/{CID}")
        self.cultivation.set({**cultivation_from({
            "kit_id": "cheongchima_lettuce", "planted_at": "2026-11-30", "status": "active", "current_step": "sprout",
            "step_done_at": {"plant": "2026-11-30", "sprout": "2026-12-10"}}),
            "created_at": datetime(2026, 11, 30, tzinfo=timezone.utc)})

    def act(self, request_id, action, key="thinning"):
        return care.record_action(UID, CID, {"request_id": request_id, "action": action, "entry_key": key})

    def log(self, key="thinning"):
        return self.cultivation.collection("care_logs").document(key).get().to_dict()

    def parallel(self, calls):
        with ThreadPoolExecutor(len(calls)) as pool:
            futures = [pool.submit(call) for call in calls]
        return [f.result() for f in futures]

    def outcome(self, request_id):
        try:
            return self.act(request_id, "done")
        except care.CareError as exc:
            return exc.code

    def test_two_devices_at_once_both_succeed(self):
        results = self.parallel([lambda: self.act("req-dev-0001", "done"), lambda: self.act("req-dev-0002", "done")])
        self.assertEqual(sorted(r["changed"] for r in results), [False, True])
        self.assertEqual(sorted(self.log()["request_ids"]), ["req-dev-0001", "req-dev-0002"])

    def test_heavy_contention_fails_safely_and_retry_applies(self):
        """같은 기록에 8개가 한꺼번에 오면 일부는 재시도 한도(5회)를 넘겨 503이 된다(에뮬레이터 실측).
        실패한 요청은 아무것도 쓰지 않고, 앱이 같은 request_id로 다시 보내면 반영된다."""
        ids = [f"req-par-{i:02d}" for i in range(8)]
        results = dict(zip(ids, self.parallel([lambda i=i: self.outcome(i) for i in ids])))
        failed = [i for i, r in results.items() if not isinstance(r, dict)]
        self.assertEqual({results[i] for i in failed} or {"CARE_LOG_UNAVAILABLE"}, {"CARE_LOG_UNAVAILABLE"})
        self.assertEqual(sorted(self.log()["request_ids"]), sorted(set(ids) - set(failed)))  # 성공한 것은 하나도 안 빠짐
        for request_id in failed:
            self.assertFalse(self.act(request_id, "done")["changed"])
        self.assertEqual(sorted(self.log()["request_ids"]), ids)
        self.assertEqual(sum(r["changed"] for r in results.values() if isinstance(r, dict)), 1)
        self.assertEqual(self.log()["state"], "done")

    def test_same_request_twice_at_once_applies_once(self):
        results = self.parallel([lambda: self.act("req-dup-01", "done")] * 4)
        self.assertEqual(sorted(r["replayed"] for r in results), [False, True, True, True])
        self.assertEqual(self.log()["request_ids"], ["req-dup-01"])

    def test_late_done_after_undo_keeps_undo(self):
        self.act("req-a-0001", "done")
        self.act("req-b-0001", "undo")
        late = self.act("req-a-0001", "done")
        self.assertTrue(late["replayed"])
        self.assertEqual(self.log()["state"], "canceled")

    def test_concurrent_refresh_keeps_one_consistent_plan(self):
        self.act("req-th-0001", "done")
        plans = self.parallel([lambda: care.refresh_plan(UID, CID, "home") for _ in range(6)])
        stored = self.cultivation.collection("care_plans").document("current").get().to_dict()
        self.assertEqual({p["input_hash"] for p in plans}, {stored["input_hash"]})
        self.assertNotEqual(stored["today"]["task_key"], "thinning")


if __name__ == "__main__":
    unittest.main()
