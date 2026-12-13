import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from agent import activity_graph
from agent import graph
from app.services.growth_situation import growth_situation, situation_copy


def snapshot(values, exists=True, id="r"):
    return SimpleNamespace(exists=exists, to_dict=lambda: values, id=id)


THINNING = {"kind": "management", "management_type": "thinning"}


class StageJumpTests(unittest.TestCase):
    def test_one_step_by_default_and_more_after_long_gaps(self):
        self.assertEqual(graph._max_stage_jump("2026-12-10", "2026-12-12"), 1)
        self.assertEqual(graph._max_stage_jump("2026-12-05", "2026-12-12"), 2)
        self.assertEqual(graph._max_stage_jump("2026-11-03", "2026-12-11"), 6)
        self.assertEqual(graph._max_stage_jump("", "2026-12-11"), 1)

    def _gate(self, analysis, records, record_date="2026-12-11"):
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = [snapshot(values) for values in records]
        user_ref = MagicMock()
        user_ref.collection.return_value = query
        client = MagicMock()
        client.collection.return_value.document.return_value = user_ref
        state = {
            "uid": "u",
            "record": {"record_date": record_date, "cultivation_id": "c"},
            "cultivation": {"planted_at": "2026-11-03"},
            "analysis": analysis,
        }
        with patch.object(graph, "get_firestore_client", return_value=client):
            return graph.stage_gate(state)

    def test_leaf_photo_after_long_gap_is_trusted(self):
        result = self._gate(
            {"growth_stage": "leaf_growth", "stage_confidence": 0.95, "stage_reason": "잎이 자랐어요"},
            [{"record_date": "2026-11-03", "step": "plant"}],
        )
        self.assertTrue(result["stage_trusted"])
        self.assertEqual(result["step"], "leaf")
        self.assertEqual(result["analysis"]["stage_reason"], "잎이 자랐어요")

    def test_big_jump_soon_after_last_record_is_held_without_going_back_to_plant(self):
        result = self._gate(
            {"growth_stage": "leaf_growth", "stage_confidence": 0.95, "stage_reason": "잎이 자랐어요"},
            [{"record_date": "2026-12-10", "step": "plant"}],
        )
        self.assertFalse(result["stage_trusted"])
        self.assertEqual(result["step"], "wait")
        self.assertNotIn("stage_reason", result["analysis"])

    def test_lower_stage_record_after_base_does_not_shorten_allowance(self):
        # 11/15 sprout 저장 → 11/30 기록을 부모가 wait로 고침 → 12/2 harvest 사진(sprout에서 2칸).
        # 허용 칸 수는 기준 단계(sprout)를 정한 11/15부터 센다: 1 + 17//7 = 3칸 → 통과.
        result = self._gate(
            {"growth_stage": "harvest_bloom", "stage_confidence": 0.95, "stage_reason": "다 자랐어요"},
            [
                {"record_date": "2026-11-15", "step": "sprout"},
                {"record_date": "2026-11-30", "step": "wait"},
            ],
            record_date="2026-12-02",
        )
        self.assertTrue(result["stage_trusted"])
        self.assertEqual(result["step"], "harvest")
        # 일기 사실값의 "지난 기록 뒤 일수"는 그대로 마지막 저장 기록일(11/30) 기준
        self.assertEqual(result["previous_record_date"], "2026-11-30")

    def test_never_goes_backwards(self):
        result = self._gate(
            {"growth_stage": "sprout", "stage_confidence": 0.95, "stage_reason": "떡잎이 보여요"},
            [{"record_date": "2026-11-20", "step": "leaf"}],
        )
        self.assertFalse(result["stage_trusted"])
        self.assertEqual(result["step"], "leaf")

    def test_plant_and_wait_tie_does_not_depend_on_query_order(self):
        # 11/3 심기, 12/10 싹 기다리기 저장 뒤 12/11 잎 사진. 순위가 같은 두 단계 중 늦은 12/10부터 세어
        # 허용 1칸 → 잎(2칸)은 보류. 조회 순서가 바뀌어도 결과가 같아야 한다.
        analysis = {"growth_stage": "leaf_growth", "stage_confidence": 0.95, "stage_reason": "잎이 자랐어요"}
        plant = {"record_date": "2026-11-03", "step": "plant"}
        wait = {"record_date": "2026-12-10", "step": "wait"}
        first = self._gate(dict(analysis), [plant, wait])
        second = self._gate(dict(analysis), [wait, plant])
        for result in (first, second):
            self.assertFalse(result["stage_trusted"])
            self.assertEqual(result["base_step"], "wait")
            self.assertEqual(result["step"], "wait")
            self.assertEqual(result["previous_record_date"], "2026-12-10")

    def test_free_record_counts_for_elapsed_days_but_not_for_stage(self):
        # 11/21 새싹 기록, 11/24 자유 기록, 11/25 새 성장 기록 → 지난 기록은 11/24(1일 만), 기준 단계는 sprout
        result = self._gate(
            {"growth_stage": "sprout", "stage_confidence": 0.95},
            [
                {"record_date": "2026-11-21", "step": "sprout"},
                {"record_date": "2026-11-24", "kind": "free"},
            ],
            record_date="2026-11-25",
        )
        self.assertEqual(result["base_step"], "sprout")
        self.assertEqual(result["previous_record_date"], "2026-11-24")
        facts = graph.draft_facts(DraftFactsTests().state("2026-11-25", "sprout", "sprout", previous="2026-11-24"))
        self.assertEqual(facts["지난 기록 뒤 일수"], "1일 만")

    def test_only_free_records_keep_planting_clock(self):
        # 성장 기록 없이 자유 기록만 있으면 기준 단계는 wait, 허용 칸 수는 심은 날(11/3)부터: 1 + 38//7 = 6칸
        result = self._gate(
            {"growth_stage": "leaf_growth", "stage_confidence": 0.95},
            [{"record_date": "2026-12-10", "kind": "free"}],
        )
        self.assertTrue(result["stage_trusted"])
        self.assertEqual(result["step"], "leaf")
        self.assertEqual(result["previous_record_date"], "2026-12-10")

    def test_first_record_has_no_elapsed_days_and_future_records_are_ignored(self):
        result = self._gate(
            {"growth_stage": "sprout", "stage_confidence": 0.95},
            [
                {"record_date": "2026-12-20", "step": "harvest"},
                {"record_date": "2026-12-15", "kind": "free"},
            ],
        )
        self.assertIsNone(result["previous_record_date"])
        self.assertEqual(result["base_step"], "wait")
        self.assertEqual(result["step"], "sprout")

    def test_same_day_record_suppresses_elapsed_days(self):
        # 같은 날 먼저 저장한 기록이 있으면 지난 기록은 그날이고, 일기에는 경과일을 넣지 않는다
        result = self._gate(
            {"growth_stage": "sprout", "stage_confidence": 0.95},
            [{"record_date": "2026-11-21", "step": "sprout"}, {"record_date": "2026-11-25", "kind": "free"}],
            record_date="2026-11-25",
        )
        self.assertEqual(result["previous_record_date"], "2026-11-25")
        facts = graph.draft_facts(DraftFactsTests().state("2026-11-25", "sprout", "sprout", previous="2026-11-25"))
        self.assertNotIn("지난 기록 뒤 일수", facts)

    def test_delete_pending_record_is_ignored(self):
        # 11/21 새싹 저장, 11/24 수확 기록은 삭제 진행 중 → 11/25 잎 사진은 새싹 기준으로 판단한다
        result = self._gate(
            {"growth_stage": "leaf_growth", "stage_confidence": 0.95},
            [
                {"record_date": "2026-11-21", "step": "sprout"},
                {"record_date": "2026-11-24", "step": "harvest", "delete_pending": True},
            ],
            record_date="2026-11-25",
        )
        self.assertEqual(result["base_step"], "sprout")
        self.assertTrue(result["stage_trusted"])
        self.assertEqual(result["step"], "leaf")
        self.assertEqual(result["previous_record_date"], "2026-11-21")


class ComparisonPhotoTests(unittest.TestCase):
    def test_prefers_closeup_then_plant_then_both(self):
        both = {"usable": True, "relevant": True, "subject": "both", "path": "both"}
        plant = {"usable": True, "relevant": True, "subject": "plant", "path": "plant"}
        closeup = {**plant, "plant_closeup": True, "path": "closeup"}
        self.assertEqual(graph._comparison_candidate([both, plant, closeup])["path"], "closeup")
        self.assertEqual(graph._comparison_candidate([both, plant])["path"], "plant")
        self.assertEqual(graph._comparison_candidate([both])["path"], "both")
        self.assertIsNone(graph._comparison_candidate([{**both, "subject": "child"}]))
        self.assertIsNone(graph._comparison_candidate([{**both, "usable": False}]))

    def test_child_only_photo_is_never_compared_even_if_marked_closeup(self):
        # 분류가 모순된 경우(아이만 나왔는데 plant_closeup=true)에도 비교에 쓰지 않는다.
        child_closeup = {
            "path": "child", "usable": True, "relevant": True,
            "subject": "child", "plant_closeup": True,
        }
        self.assertIsNone(graph._comparison_candidate([child_closeup]))
        unknown_closeup = {**child_closeup, "path": "unknown", "subject": None}
        self.assertIsNone(graph._comparison_candidate([unknown_closeup]))
        both = {**child_closeup, "path": "both", "subject": "both", "plant_closeup": False}
        self.assertEqual(graph._comparison_candidate([child_closeup, both])["path"], "both")
        both_closeup = {**both, "path": "both_closeup", "plant_closeup": True}
        self.assertEqual(
            graph._comparison_candidate([child_closeup, both, both_closeup])["path"], "both_closeup"
        )

    def test_searches_back_past_records_without_plant_photos(self):
        records = [
            snapshot({"record_date": "2026-12-01", "photos": [
                {"usable": True, "relevant": True, "subject": "both", "path": "old", "generation": "1"}
            ]}, id="older"),
            snapshot({"record_date": "2026-12-05", "photos": [
                {"usable": True, "relevant": True, "subject": "child", "path": "kid", "generation": "2"}
            ]}, id="latest"),
        ]
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = records
        user_ref = MagicMock()
        user_ref.collection.return_value = query
        result = graph._comparison_photo(user_ref, {"record_date": "2026-12-11", "cultivation_id": "c"})
        self.assertEqual(result["record_id"], "older")
        self.assertEqual(result["path"], "old")


class GrowthSituationTests(unittest.TestCase):
    """05-agent.md "지금 상태" 우선순위와 경계값. 앱 situation.ts와 같은 기대값이어야 한다."""

    def situation(self, today, last=None, **values):
        cultivation = {
            "kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": "leafy",
            "planted_at": "2026-11-12", "current_step": "plant", "step_done_at": {}, "schedule": [THINNING],
        }
        cultivation.update(values)
        return growth_situation(cultivation, date.fromisoformat(today), last)

    def code(self, today, **values):
        return self.situation(today, **values)["code"]

    def test_wait_boundaries(self):
        self.assertIsNone(self.code("2026-11-12"))  # 심은 날은 단계 가이드
        self.assertEqual(self.code("2026-11-18"), "waiting_early")  # d=6
        self.assertEqual(self.code("2026-11-19"), "nutrient_day")  # d=7
        self.assertEqual(self.code("2026-11-21"), "waiting_early")  # d=9
        self.assertEqual(self.code("2026-11-22"), "waiting")  # d=10
        self.assertEqual(self.code("2026-12-09"), "waiting")  # d=27
        self.assertEqual(self.code("2026-12-10"), "nutrient_day")  # d=28: 영양제 날이 기다림 안내보다 먼저
        self.assertEqual(self.code("2026-12-11"), "waiting_long")  # d=29
        self.assertEqual(self.code("2026-12-17"), "waiting_long")  # d=35: 발아 지연이 영양제보다 먼저

    def test_sprout_boundaries(self):
        sprout = {"current_step": "sprout", "step_done_at": {"sprout": "2026-11-25"}}
        self.assertEqual(self.code("2026-11-28", **sprout), "just_sprouted")  # 새싹 3일째
        self.assertEqual(self.code("2026-11-29", **sprout), "thinning_check")  # 4일째
        self.assertIsNone(self.code("2026-11-29", schedule=[], **sprout))  # 솎아주기 없는 키트는 단계 가이드
        self.assertEqual(self.code("2026-11-26", **sprout), "nutrient_day")  # d=14

    def test_leaf_and_harvest(self):
        leaf = {"current_step": "leaf", "step_done_at": {"leaf": "2026-12-01"}}
        self.assertEqual(self.code("2026-12-09", **leaf), "leaf_growing")  # d=27
        self.assertEqual(self.code("2026-12-10", **leaf), "nutrient_day")  # d=28
        self.assertEqual(self.code("2026-12-11", **leaf), "harvest_check")  # d=29 (엽채류 28일 이후)
        herb = dict(leaf, plant_type="herb", kit_id="dill")
        self.assertEqual(self.code("2026-12-11", **herb), "leaf_growing")  # 허브는 42일부터
        self.assertEqual(self.code("2026-12-25", **herb), "harvest_check")  # d=43
        flower = dict(leaf, plant_type="flower", kit_id="marigold_orange")
        self.assertEqual(self.code("2027-01-30", **flower), "leaf_growing")  # 화훼는 수확 확인 없음
        self.assertIsNone(self.code("2026-12-22", current_step="harvest"))  # d=40, ⑤ 단계 가이드

    def test_record_gap_no_longer_changes_the_guide(self):
        leaf = {"current_step": "leaf", "step_done_at": {"leaf": "2026-12-01"}}
        result = self.situation("2026-12-08", "2026-11-25", **leaf)
        self.assertEqual(result["code"], "leaf_growing")
        self.assertEqual(result["days_since_record"], 13)

    def test_demo_scenario_matches_docs(self):
        # 05-agent.md "시연 시나리오별 기대 결과" (그날 저장한 단계 기준)
        done = {"plant": "2026-11-12", "sprout": "2026-11-25", "leaf": "2026-12-01", "harvest": "2026-12-19"}
        scenes = [
            ("2026-11-12", "plant", None), ("2026-11-17", "wait", "waiting_early"),
            ("2026-11-21", "wait", "waiting_early"), ("2026-11-25", "sprout", "just_sprouted"),
            ("2026-11-28", "sprout", "just_sprouted"), ("2026-12-01", "leaf", "leaf_growing"),
            ("2026-12-04", "leaf", "leaf_growing"), ("2026-12-07", "leaf", "leaf_growing"),
            ("2026-12-11", "leaf", "harvest_check"), ("2026-12-15", "leaf", "harvest_check"),
            ("2026-12-19", "harvest", None), ("2026-12-22", "harvest", None),
        ]
        for today, step, expected in scenes:
            with self.subTest(today=today):
                self.assertEqual(self.code(today, current_step=step, step_done_at=done), expected)

    def test_demo_accounts_on_target_day(self):
        target = date(2026, 12, 22)
        def on(days_ago):
            return (target - timedelta(days=days_ago)).isoformat()
        b = self.situation(target.isoformat(), planted_at=on(17), current_step="sprout", step_done_at={"sprout": on(4)})
        c = self.situation(target.isoformat(), planted_at=on(14), current_step="sprout", step_done_at={"sprout": on(1)})
        d = self.situation(target.isoformat(), planted_at=on(4))
        self.assertEqual((b["code"], c["code"], d["code"]), ("thinning_check", "nutrient_day", "waiting_early"))

    def test_copy_fills_values(self):
        sprout = {"current_step": "sprout", "step_done_at": {"sprout": "2026-11-25"}}
        just = situation_copy(self.situation("2026-11-27", **sprout))
        self.assertIn("비타민 씨앗 키트의 발아율은 약 70%", just["guide"])
        self.assertIn("솎아주기", just["next"])
        self.assertNotIn("next_alt", just)
        plain = situation_copy(self.situation("2026-11-27", schedule=[], **sprout))
        self.assertEqual(plain["next"], "잎이 늘어나는지 살펴봐요")
        nutrient = situation_copy(self.situation("2026-12-22", planted_at="2026-12-08"))
        self.assertEqual(nutrient["next"], "다음 영양제 확인은 12월 29일이에요")
        leaf = {"current_step": "leaf", "step_done_at": {"leaf": "2026-12-01"}}
        self.assertIn("12월 17일쯤", situation_copy(self.situation("2026-12-04", **leaf))["next"])
        tomato = dict(leaf, kit_id="cherry_tomato", plant_type="fruiting")
        self.assertIn("제 색으로 익으면", situation_copy(self.situation("2026-12-04", **tomato))["next"])
        harvest = situation_copy(self.situation("2026-12-11", **leaf))
        self.assertIn("4주", harvest["guide"])
        self.assertIn("비타민", harvest["push"])


class ActivityFollowsStateTests(unittest.TestCase):
    def _load(self, records, cultivation):
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = [snapshot(values) for values in records]
        recommendations = MagicMock()
        recommendations.document.side_effect = lambda doc_id: SimpleNamespace(
            id=doc_id, get=lambda: snapshot({}, exists=False)
        )
        recommendations.stream.return_value = []
        user_ref = MagicMock()
        user_ref.get.return_value = snapshot({"consent_at": "2040-01-01", "child_age": "5"})
        user_ref.collection.return_value = query
        cultivation_ref = MagicMock()
        cultivation_ref.get.return_value = snapshot({"status": "active", **cultivation})
        cultivation_ref.collection.return_value = recommendations
        with patch.object(activity_graph, "_refs", return_value=(user_ref, cultivation_ref)):
            return activity_graph.load_context({"uid": "u", "cultivation_id": "c"})

    def test_new_record_changes_the_recommendation_key(self):
        cultivation = {"planted_at": "2026-11-03", "current_step": "plant", "plant_name": "비타민"}
        with patch.object(activity_graph, "datetime") as clock:
            clock.now.return_value.date.return_value = date(2026, 11, 8)
            before = self._load([{"record_date": "2026-11-03"}], cultivation)
            after = self._load([{"record_date": "2026-11-08"}, {"record_date": "2026-11-03"}], cultivation)
        self.assertEqual(before["stage"], "wait")
        self.assertEqual(before["situation"], "waiting_early")
        self.assertNotEqual(before["activity_ref"].id, after["activity_ref"].id)
        self.assertTrue(before["activity_ref"].id.startswith("slot-1-"))

    def test_latest_change_comes_only_from_the_latest_record(self):
        cultivation = {"planted_at": "2026-11-03", "current_step": "sprout", "plant_name": "비타민"}
        older = {"record_date": "2026-12-10", "change": {"text": "떡잎이 두 장 더 늘었어요"}}
        with patch.object(activity_graph, "datetime") as clock:
            clock.now.return_value.date.return_value = date(2026, 12, 13)
            no_text = self._load([{"record_date": "2026-12-13", "change": {"prev_record_id": "x"}}, older], cultivation)
            with_text = self._load([{"record_date": "2026-12-13", "change": {"text": "잎이 커졌어요"}}, older], cultivation)
            free_latest = self._load([{"record_date": "2026-12-13", "kind": "free"}, older], cultivation)
        self.assertEqual(no_text["latest_change"], "")
        self.assertEqual(with_text["latest_change"], "잎이 커졌어요")
        self.assertEqual(free_latest["latest_change"], "")

    def test_prompt_describes_stage_in_words(self):
        state = {
            "plant_name": "비타민", "stage": "wait", "situation_note": "아직 싹을 기다리는 중이에요",
            "latest_change": "", "child_age": "5", "record_activities": [], "recent_recommendations": [],
        }
        generate = MagicMock(return_value=SimpleNamespace(parsed=activity_graph.ActivityIdea(
            activity_type="imagine", title="싹 색깔 상상하기", description="싹이 나오면 무슨 색일지 함께 상상해 봐요.",
            child_question="싹은 무슨 색으로 나올까?",
        )))
        with patch.object(activity_graph, "get_gemini_client", return_value=SimpleNamespace(
            models=SimpleNamespace(generate_content=generate)
        )), patch.object(activity_graph, "get_gemini_model", return_value="m"):
            activity_graph.generate_activity(state)
        prompt = generate.call_args.kwargs["contents"]
        self.assertIn("싹 기다리기", prompt)
        self.assertIn("No sprout is visible yet", prompt)
        self.assertIn("아직 싹을 기다리는 중이에요", prompt)


class DraftFactsTests(unittest.TestCase):
    """05-agent.md "일기 초안 구조": 코드가 계산하는 사실값과 금지 표현 검사."""

    def state(self, record_date, step, base_step, previous=None, trusted=True, kind="roadmap"):
        return {
            "mode": "roadmap",
            "record": {"record_date": record_date, "kind": kind},
            "cultivation": {
                "kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": "leafy",
                "planted_at": "2026-11-12", "current_step": base_step, "step_done_at": {}, "schedule": [THINNING],
            },
            "step": step, "base_step": base_step, "stage_trusted": trusted, "previous_record_date": previous,
        }

    def test_first_sprout_facts(self):
        facts = graph.draft_facts(self.state("2026-11-25", "sprout", "wait", previous="2026-11-21"))
        self.assertEqual(facts["심은 지 며칠째"], "14일째")
        self.assertEqual(facts["지난 기록 뒤 일수"], "4일 만")
        self.assertEqual(facts["처음 달성한 단계"], "새싹 만나기")
        self.assertEqual(facts["그날 할 일"], "첫 새싹이 나왔어요")
        self.assertIn("솎아주기", facts["다음에 올 일"])

    def test_leaf_day_and_free_record(self):
        facts = graph.draft_facts(self.state("2026-12-04", "leaf", "leaf", previous="2026-12-01"))
        self.assertNotIn("처음 달성한 단계", facts)
        self.assertIn("12월 17일쯤", facts["다음에 올 일"])
        self.assertEqual(graph.draft_facts(self.state("2026-12-04", "leaf", "leaf", kind="free")), {})

    def test_banned_phrase_triggers_rewrite_then_drops_line(self):
        draft = "17일째, 새싹이 올라왔어요.\n{아이}가 설레는 마음으로 봤어요.\n다음엔 같이 세어 봐요."
        first = graph.check_draft({"draft_candidate": draft, "draft_attempt": 1, "user": {}})
        self.assertFalse(first["draft_valid"])
        self.assertIn("설레는 마음", first["draft_feedback"])
        last = graph.check_draft({"draft_candidate": draft, "draft_attempt": 3, "user": {}})
        self.assertTrue(last["draft_valid"])
        self.assertNotIn("설레는", last["draft_text"])
        self.assertEqual(len(last["draft_text"].split("\n")), 2)


class RedraftFailureTests(unittest.TestCase):
    """다시 쓰기가 실패해도 이전 초안을 계속 편집·저장할 수 있다 (03-data-model.md 상태 전이)."""

    def test_redraft_failure_returns_to_draft_and_counts_attempt(self):
        from google.cloud import firestore as gfs
        from app.services.firestore import failure_updates

        updates = failure_updates("redraft", "AI_ERROR")
        self.assertEqual(updates["status"], "draft")
        self.assertEqual(updates["error"], "AI_ERROR")
        self.assertIsInstance(updates["redraft_count"], gfs.Increment)
        self.assertNotIn("draft_text", updates)  # 이전 초안을 지우지 않는다

    def test_first_analysis_failure_stays_failed(self):
        from app.services.firestore import failure_updates

        for mode in ("full", "free"):
            updates = failure_updates(mode, "AI_ERROR")
            self.assertEqual(updates["status"], "failed")
            self.assertNotIn("redraft_count", updates)

    def test_save_failed_after_banned_phrase_redraft_keeps_draft(self):
        state = {
            "uid": "u", "record_id": "r", "run": 2, "record_instance_id": "i",
            "mode": "redraft", "error_code": "AI_ERROR",
            "photos": [{"path": "p", "usable": True}],
        }
        with patch.object(graph, "write_if_current", return_value=True) as write:
            graph.save_failed(state)
        updates = write.call_args.args[5]
        self.assertEqual(updates["status"], "draft")
        self.assertNotIn("photos", updates)
        self.assertNotIn("draft_text", updates)

    def test_gemini_exception_during_redraft_keeps_draft(self):
        from app.services import analysis

        payload = {"uid": "u", "record_id": "r", "record_instance_id": "i", "mode": "redraft", "run": 2}
        with patch.object(analysis.diary_graph, "invoke", side_effect=RuntimeError("boom")), \
                patch.object(analysis, "write_if_current", return_value=True) as write:
            analysis.process_analysis_job(payload, task_retry_count=2)
        self.assertEqual(write.call_args.args[5]["status"], "draft")
        payload["mode"] = "full"
        with patch.object(analysis.diary_graph, "invoke", side_effect=RuntimeError("boom")), \
                patch.object(analysis, "write_if_current", return_value=True) as write:
            analysis.process_analysis_job(payload, task_retry_count=2)
        self.assertEqual(write.call_args.args[5]["status"], "failed")


class DraftRequestTests(unittest.TestCase):
    """graph.draft_request: 단계와 충돌하는 수확 활동은 일기에 넘기지 않는다."""

    def request(self, step, activities, kind="roadmap"):
        analysis = {"activities": activities, "photos": [], "care_note": {"sign": "yellowing"}}
        return graph.draft_request({
            "mode": "roadmap", "step": step, "analysis": analysis,
            "record": {"record_date": "2026-12-01", "kind": kind},
            "cultivation": {"kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": "leafy",
                            "planted_at": "2026-11-12", "current_step": step, "step_done_at": {}, "schedule": [THINNING]},
        })

    def test_harvest_activity_dropped_before_harvest_step(self):
        request = self.request("leaf", ["observe", "harvest_taste"])
        self.assertEqual(request["analysis"]["activities"], ["observe"])
        self.assertNotIn("care_note", request["analysis"])

    def test_harvest_activity_kept_on_harvest_step_and_free_record(self):
        self.assertIn("harvest_taste", self.request("harvest", ["harvest_taste"])["analysis"]["activities"])
        self.assertIn("harvest_taste", self.request("leaf", ["harvest_taste"], kind="free")["analysis"]["activities"])


if __name__ == "__main__":
    unittest.main()
