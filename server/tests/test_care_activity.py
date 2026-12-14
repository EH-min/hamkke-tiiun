"""가족 활동 추천의 관리 계획 연동 (05-agent.md "관리 계획 연동")."""
import unittest
from datetime import datetime
from unittest.mock import patch

from agent import activity_graph as graph
from app.services import care
from tests.test_care_actions import CID, NOW, UID, base_scenario, setup_store


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 14, 12, 0, tzinfo=tz)


class CareActivityTests(unittest.TestCase):
    def setUp(self):
        # 심은 지 14일, 새싹 4일째 → 오늘 할 일은 주간 관리(due). 솎아주기는 그 뒤
        self.store = setup_store(base_scenario())
        self.store.docs[f"users/{UID}"] = {"consent_at": NOW, "child_age": 5}
        for target in (care, graph):
            self.enterContext(patch.object(target, "get_firestore_client", return_value=self.store))
        self.enterContext(patch.object(care, "_transact", side_effect=self.store.run))
        self.enterContext(patch.object(graph, "datetime", FixedDatetime))

    def load(self):
        return graph.load_context({"uid": UID, "cultivation_id": CID})

    def test_follows_valid_plan_and_changes_after_done(self):
        care.refresh_plan(UID, CID, "home", "2026-12-14")
        first = self.load()
        self.assertEqual(first["state_key"], "sprout.nutrient_day.2026-12-13.weekly_care-2026-12-14")
        self.assertEqual(first["situation"], "nutrient_day")
        care.record_action(UID, CID, {"request_id": "req-act-1", "action": "done",
                                      "entry_key": "weekly_care-2026-12-14"}, today="2026-12-14")
        second = self.load()
        self.assertEqual(second["state_key"], "sprout.thinning_check.2026-12-13.thinning")
        care.record_action(UID, CID, {"request_id": "req-act-2", "action": "done", "entry_key": "thinning"},
                           today="2026-12-14")
        third = self.load()
        self.assertEqual(third["state_key"], "sprout.none.2026-12-13.observe")  # 완료한 솎아주기를 다시 권하지 않는다
        self.assertEqual(third["situation"], "")

    def test_without_valid_plan_uses_safe_codes(self):
        self.assertEqual(self.load()["state_key"], "sprout.none.2026-12-13.fallback")  # nutrient_day → none

    def test_existing_recommendation_skips_gemini(self):
        care.refresh_plan(UID, CID, "home", "2026-12-14")
        key = self.load()["activity_ref"].path
        self.store.docs[key] = {"activity_type": "observe", "title": "t"}
        with patch.object(graph, "get_gemini_client") as gemini:
            result = graph.activity_graph.invoke({"uid": UID, "cultivation_id": CID})
        gemini.assert_not_called()
        self.assertEqual(result["status"], "suggested")
