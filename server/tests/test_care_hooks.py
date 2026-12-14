"""재배 생성·기록 저장·기록 삭제 엔드포인트가 관리 계획을 다시 계산하는지, 실패해도 원래 요청은 성공하는지."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.auth import require_user
from app.main import app
from app.routers import cultivations, records
from app.services import care
from tests.test_care_actions import CID, UID, base_scenario, setup_store

PLAN = f"users/{UID}/cultivations/{CID}/care_plans/current"


def broken_refresh(*_args, **_kwargs):
    raise RuntimeError("firestore down")


class CarePlanHookTests(unittest.TestCase):
    def setUp(self):
        self.store = setup_store(base_scenario())
        for target in (care, cultivations, records):
            self.enterContext(patch.object(target, "get_firestore_client", return_value=self.store))
        self.enterContext(patch.object(care, "_transact", side_effect=self.store.run))
        self.enterContext(patch.object(care, "kst_today", return_value="2026-12-14"))
        self.enterContext(patch("app.main.get_firebase_app"))
        app.dependency_overrides[require_user] = lambda: {"uid": UID}
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def transactional(self, outcome=None):
        """라우터의 @firestore.transactional. outcome을 주면 기존 저장 트랜잭션 대신 그 결과를 돌려준다."""
        fake = (lambda fn: lambda _tx: outcome) if outcome else (lambda fn: lambda _tx: self.store.run(fn))
        return patch("google.cloud.firestore.transactional", fake)

    def test_create_cultivation_writes_plan(self):
        self.store.docs[f"users/{UID}"] = {}
        with self.transactional():
            res = self.client.post("/cultivations", json={"kit_id": "cheongchima_lettuce", "planted_at": "2026-12-14"})
        self.assertEqual(res.status_code, 201)
        plan = self.store.docs[f"users/{UID}/cultivations/{res.json()['cultivation_id']}/care_plans/current"]
        self.assertEqual((plan["trigger"], plan["plan_date"]), ("cultivation_created", "2026-12-14"))

    def test_create_cultivation_survives_plan_failure(self):
        self.store.docs[f"users/{UID}"] = {}
        with self.transactional(), patch.object(care, "refresh_plan", broken_refresh):
            res = self.client.post("/cultivations", json={"kit_id": "cheongchima_lettuce", "planted_at": "2026-12-14"})
        self.assertEqual(res.status_code, 201)

    def test_record_saved_refreshes_plan(self):
        self.store.docs[f"users/{UID}/records/r1"] = {
            "cultivation_id": CID, "status": "draft", "kind": "roadmap", "record_instance_id": "inst-1",
            "photos": [{"usable": True}]}
        with self.transactional("saved"):
            res = self.client.patch("/records/r1", json={"final_text": "x", "cover_index": 0})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.store.docs[PLAN]["trigger"], "record_saved")
        with self.transactional("saved"), patch.object(care, "refresh_plan", broken_refresh):
            self.assertEqual(self.client.patch("/records/r1", json={"final_text": "x", "cover_index": 0}).status_code, 200)

    def test_record_save_rejected_does_not_refresh(self):
        self.store.docs[f"users/{UID}/records/r1"] = {
            "cultivation_id": CID, "status": "draft", "kind": "roadmap", "record_instance_id": "inst-1",
            "photos": [{"usable": True}]}
        with self.transactional("record_changed"):
            res = self.client.patch("/records/r1", json={"final_text": "x", "cover_index": 0})
        self.assertEqual(res.status_code, 409)
        self.assertNotIn(PLAN, self.store.docs)

    def test_record_deleted_refreshes_plan(self):
        with patch.object(records, "_delete_record", return_value=CID):
            self.assertEqual(self.client.delete("/records/r1").status_code, 204)
            self.assertEqual(self.store.docs[PLAN]["trigger"], "record_deleted")
            with patch.object(care, "refresh_plan", broken_refresh):
                self.assertEqual(self.client.delete("/records/r1").status_code, 204)

    def test_ended_cultivation_is_not_planned(self):
        self.store.docs[f"users/{UID}/cultivations/{CID}"]["status"] = "done"
        with patch.object(records, "_delete_record", return_value=CID):
            self.assertEqual(self.client.delete("/records/r1").status_code, 204)
        self.assertNotIn(PLAN, self.store.docs)


if __name__ == "__main__":
    unittest.main()
