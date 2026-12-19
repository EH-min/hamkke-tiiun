import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from agent import activity_graph
from agent import graph
from app.services.growth_situation import growth_situation, situation_copy
from app.services.kits import build_cultivation_schedule, get_kit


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

    def test_gate_reports_latest_saved_stage_reason(self):
        result = self._gate(
            {"growth_stage": "leaf_growth", "stage_confidence": 0.95, "stage_reason": "잎이 자랐어요"},
            [
                {"record_date": "2026-11-20", "step": "sprout", "stage_reason": "몇 칸에서 떡잎이 올라왔어요"},
                {"record_date": "2026-11-27", "step": "sprout"},  # 근거가 저장되지 않은 기록은 건너뛴다
                {"record_date": "2026-11-28", "kind": "free", "stage_reason": "자유 기록"},
                {"record_date": "2026-11-29", "step": "sprout", "stage_reason": "삭제 중", "delete_pending": True},
            ],
        )
        self.assertEqual(result["previous_observation"], {"record_date": "2026-11-20", "stage_reason": "몇 칸에서 떡잎이 올라왔어요"})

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
        # Phase 4: 지난 기록 날짜(자유 기록 포함)는 단계 판정에만 쓰고 일기 사실값("지난 기록 뒤 일수")으로 넘기지 않는다
        # (예전 기대: "1일 만" → 지금: 키 없음)
        facts = graph.draft_facts(DraftFactsTests().state("2026-11-25", "sprout", "sprout", previous="2026-11-24"))
        self.assertNotIn("지난 기록 뒤 일수", facts)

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
            # 단계를 믿는 날에는 1차 분석의 단계 근거가 남아 있다(stage_gate)
            "analysis": {"stage_reason": "본잎이 여러 장 올라왔어요"} if trusted else {},
        }

    def test_first_sprout_facts(self):
        facts = graph.draft_facts(self.state("2026-11-25", "sprout", "wait", previous="2026-11-21"))
        # Phase 4: 처음 달성한 날에도 날 수를 넘기지 않는다(예전 기대: "14일째"·"4일 만")
        self.assertNotIn("심은 지 며칠째", facts)
        self.assertNotIn("지난 기록 뒤 일수", facts)
        # Phase 2.3: 앱 단계 이름 대신 일기에 쓸 말. Phase 4: "기록에 처음 보인 것"(예전 값 "싹이 처음 보인 날")
        self.assertEqual(facts["처음 달성한 단계"], "처음 눈에 띈 싹")
        self.assertNotIn("그날 할 일", facts)  # 할 일·관리 안내는 홈 가이드가 맡는다
        self.assertNotIn("다음에 올 일", facts)

    def test_leaf_day_and_free_record(self):
        facts = graph.draft_facts(self.state("2026-12-04", "leaf", "leaf", previous="2026-12-01"))
        self.assertNotIn("처음 달성한 단계", facts)
        self.assertEqual(set(facts), {"식물 이름"})  # Phase 4: 며칠째는 심은 날에만, 간격은 넘기지 않음(예전: + "지난 기록 뒤 일수")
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


class DraftRepetitionTests(unittest.TestCase):
    """팀 QA(2026-12-16): 일기마다 같은 관리 안내(영양제·솎아주기·수확 예정일)가 되풀이되던 문제."""

    def state(self, record_date, step, base_step):
        return DraftFactsTests().state(record_date, step, base_step, previous="2026-11-20")

    def test_nutrient_day_is_not_passed_to_draft(self):
        # 심은 지 14일째(11/26)는 nutrient_day지만, 달력 기준 영양제 일정은 일기에 넣지 않는다
        self.assertEqual(growth_situation(
            self.state("2026-11-26", "sprout", "sprout")["cultivation"] | {"current_step": "sprout", "step_done_at": {"sprout": "2026-11-20"}},
            date(2026, 11, 26), None,
        )["code"], "nutrient_day")
        facts = graph.draft_facts(self.state("2026-11-26", "sprout", "sprout"))
        self.assertFalse(any("영양제" in value for value in facts.values()), facts)
        self.assertNotIn("다음에 올 일", facts)

    def test_next_guide_only_on_planting_record(self):
        planting = DraftFactsTests().state("2026-11-12", "plant", "plant")
        planting["cultivation"]["schedule"] = build_cultivation_schedule(get_kit("vitamin_greens"))
        self.assertEqual(graph.draft_facts(planting)["다음에 올 일"], "싹이 트기를 기다리기")  # Phase 2.3: "~ 단계" 대신
        self.assertEqual(graph.draft_facts(planting)["심은 지 며칠째"], "심은 날")
        first_leaf = graph.draft_facts(self.state("2026-12-04", "leaf", "sprout"))
        self.assertEqual(first_leaf["처음 달성한 단계"], "처음 눈에 띈 자란 잎")  # 예전: "잎이 자라는 모습을 처음 확인한 날"
        self.assertNotIn("다음에 올 일", first_leaf)  # 수확 예정일("12월 17일쯤")은 홈 가이드에만
        self.assertNotIn("그날 할 일", first_leaf)
        # Phase 4: 처음 달성한 날에도 며칠째를 넘기지 않는다(예전 기대: "23일째"). "심은 지 N일째가 되니" 반복의 원인
        self.assertNotIn("심은 지 며칠째", first_leaf)


class PreviousObservationFactsTests(unittest.TestCase):
    """지난 기록의 단계 근거는 단계를 처음 달성한 날에만, 날 수 없이 일기에 넘긴다(Phase 4).
    예전에는 일주일 넘게 지난 날에도 넘기고 값 앞에 "N일 전 기록:"을 붙였다."""

    OBSERVATION = {"record_date": "2026-11-21", "stage_reason": "키트 구멍이 모두 비어 있어요"}

    def facts(self, record_date, step, base_step, observation=OBSERVATION):
        state = DraftFactsTests().state(record_date, step, base_step, previous=observation["record_date"] if observation else None)
        state["previous_observation"] = observation
        return graph.draft_facts(state)

    def test_milestone_day_gets_then_and_now(self):
        facts = self.facts("2026-11-25", "sprout", "wait")
        self.assertEqual(facts["지난 기록 모습"], "키트 구멍이 모두 비어 있어요")  # 예전: "4일 전 기록: …"

    def test_ordinary_day_does_not(self):
        self.assertNotIn("지난 기록 모습", self.facts("2026-11-25", "wait", "wait"))

    def test_long_gap_alone_does_not_get_then_and_now(self):
        # 예전 기대: 일주일(7일) 넘게 지나면 넘김 → Phase 4: 보통 관찰 날은 간격과 상관없이 기본 생략
        self.assertNotIn("지난 기록 모습", self.facts("2026-11-28", "wait", "wait"))

    def test_no_saved_reason(self):
        self.assertNotIn("지난 기록 모습", self.facts("2026-11-25", "sprout", "wait", observation=None))

    def test_no_reason_today_means_nothing_to_compare(self):
        # 오늘 단계를 믿지 못해 근거가 없으면 '지금 모습'이 없어 견줄 수 없다(2026-12-16 시연 장면 12)
        state = DraftFactsTests().state("2026-11-28", "wait", "wait", previous="2026-11-21", trusted=False)
        state["previous_observation"] = self.OBSERVATION
        self.assertNotIn("지난 기록 모습", graph.draft_facts(state))


class RecentPlantLineTests(unittest.TestCase):
    """사흘 간격 기록의 첫 줄이 매번 "키트를 덮을 만큼 풍성하게"가 되던 문제(2026-12-16 시연 장면 10~12).
    지난 기록의 단계 근거를 겹치지 않게 참고로 넘긴다. 견주어 쓰는 날에는 사실값으로만 넘긴다."""

    OBSERVATION = {"record_date": "2026-12-15", "stage_reason": "잎이 키트를 거의 덮을 만큼 풍성해요"}

    def request(self, record_date, step, base_step, observation=OBSERVATION, kind="roadmap"):
        state = DraftFactsTests().state(record_date, step, base_step, previous="2026-12-15", kind=kind)
        state["previous_observation"] = observation
        return graph.draft_request(state)

    def test_ordinary_day_gets_previous_plant_line_to_avoid(self):
        request = self.request("2026-12-18", "harvest", "harvest")
        self.assertEqual(request["recent_diaries"], ["최근 식물 모습: 잎이 키트를 거의 덮을 만큼 풍성해요"])
        self.assertNotIn("지난 기록 모습", request["facts"])

    def test_comparison_day_uses_facts_only(self):
        request = self.request("2026-12-18", "harvest", "leaf")  # 수확을 처음 달성한 날
        self.assertIn("지난 기록 모습", request["facts"])
        self.assertEqual(request["recent_diaries"], [])

    def test_no_observation_or_free_record(self):
        self.assertEqual(self.request("2026-12-18", "harvest", "harvest", observation=None)["recent_diaries"], [])
        self.assertEqual(self.request("2026-12-18", "harvest", "harvest", kind="free")["recent_diaries"], [])


class LongStageReasonTests(unittest.TestCase):
    """화면용 근거는 40자가 넘으면 저장하지 않는다. AI 단계를 채택한 기록은 저장된 분석의 근거를 지난 모습으로 쓴다."""

    LONG = "잎이 기기 조명 가까이까지 자라 키트를 거의 덮을 만큼 풍성하고 진한 초록빛이에요"

    def test_long_reason_of_ai_record_is_used(self):
        records = [
            {"record_date": "2026-12-15", "kind": "roadmap", "stage_reason": "잎이 키트를 덮어요", "stage_source": "ai"},
            {"record_date": "2026-12-19", "kind": "roadmap", "stage_source": "ai", "analysis": {"stage_reason": self.LONG}},
        ]
        self.assertEqual(graph.previous_observation(records, "2026-12-22"), {"record_date": "2026-12-19", "stage_reason": self.LONG})

    def test_date_record_without_display_reason_is_skipped(self):
        records = [
            {"record_date": "2026-12-15", "kind": "roadmap", "stage_reason": "잎이 키트를 덮어요", "stage_source": "ai"},
            {"record_date": "2026-12-19", "kind": "roadmap", "stage_source": "date", "analysis": {"stage_reason": self.LONG}},
        ]
        self.assertEqual(graph.previous_observation(records, "2026-12-22")["record_date"], "2026-12-15")


class UnsupportedGrowthTests(unittest.TestCase):
    """단계 근거가 없는 날 '3일 만에 더 자라 풍성해졌어요'처럼 자란 정도를 지어내던 문제(2026-12-16 시연 장면 12)."""

    def state(self, draft, attempt, trusted=False, descriptions=("아이가 웃으며 잎을 먹고 있고 앞에 그릇에 담긴 잎이 있어요.",)):
        state = DraftFactsTests().state("2026-12-21", "harvest", "harvest", previous="2026-12-18", trusted=trusted)
        state["analysis"] = {**state["analysis"], "photos": [{"subject": "both", "description": d} for d in descriptions]}
        return {**state, "draft_candidate": draft, "draft_attempt": attempt, "user": {}}

    DRAFT = "비타민 잎이 3일 만에 더 자라 그릇에 담길 만큼 풍성해졌어요.\n{아이}가 비타민 잎을 한입 맛봤어요."

    def test_growth_claim_without_reason_asks_for_rewrite(self):
        result = graph.check_draft(self.state(self.DRAFT, 1))
        self.assertFalse(result["draft_valid"])
        self.assertIn("stage_reason", result["draft_feedback"])

    def test_last_attempt_drops_growth_line(self):
        result = graph.check_draft(self.state(self.DRAFT, 3))
        self.assertEqual(result, {"draft_valid": True, "draft_text": "{아이}가 비타민 잎을 한입 맛봤어요."})

    def test_plain_description_passes(self):
        draft = "그릇에 비타민 잎이 담겨 있었어요.\n{아이}가 비타민 잎을 한입 맛봤어요."
        self.assertEqual(graph.check_draft(self.state(draft, 1)), {"draft_valid": True, "draft_text": draft})

    def test_ordinary_harvest_day_drops_size_reason(self):
        # 수확 단계의 보통 날: 근거를 넘기지 않으니 '풍성하게 자랐어요'도 근거 없는 말이 된다
        state = self.state("비타민 잎이 키트를 덮을 만큼 풍성하게 자랐어요.\n{아이}가 잎을 한입 맛봤어요.", 1, trusted=True)
        self.assertNotIn("stage_reason", graph.draft_request(state)["analysis"])
        self.assertFalse(graph.check_draft(state)["draft_valid"])
        first = DraftFactsTests().state("2026-12-19", "harvest", "leaf")  # 처음 수확한 날은 근거를 쓴다
        self.assertIn("stage_reason", graph.draft_request(first)["analysis"])

    def test_growth_claim_allowed_with_reason_or_description(self):
        leaf_day = DraftFactsTests().state("2026-12-10", "leaf", "leaf", previous="2026-12-07")
        leaf_day = {**leaf_day, "draft_candidate": "잎이 키트 위로 풍성하게 자랐어요.", "draft_attempt": 1, "user": {}}
        self.assertTrue(graph.check_draft(leaf_day)["draft_valid"])
        # Phase 2.3: 맛본 일도 사진 설명에 있어야 한다(설명에 없는 행동은 다시 쓰게 함)
        described = self.state(self.DRAFT, 1, descriptions=("잎이 무성하게 자라 키트를 덮고 있고 아이가 잎을 맛보고 있어요.",))
        self.assertTrue(graph.check_draft(described)["draft_valid"])


    def test_plant_only_harvest_day_never_ends_empty(self):
        # 식물만 찍은 수확 단계 보통 날: 근거 없는 줄이 전부여도 마지막 시도에 AI_ERROR가 아니라 사실 한 줄로 끝난다
        state = self.state("비타민 잎이 키트를 가득 채울 만큼 풍성해요.", 3, trusted=True,
                           descriptions=("잎이 가득한 키트가 놓여 있어요.",))
        state["analysis"]["photos"] = [{"subject": "plant", "description": "잎이 가득한 키트가 놓여 있어요."}]
        self.assertEqual(graph.check_draft(state), {"draft_valid": True, "draft_text": "오늘도 비타민의 모습을 사진에 담았어요."})

    def test_ordinary_harvest_day_gets_no_comparison_fact(self):
        # 수확 단계 보통 날에 8일 만에 기록해도, 단계 근거를 넘기지 않으니 "지난 기록 모습"도 넘기지 않는다
        state = self.state(self.DRAFT, 1, trusted=True)
        state["previous_observation"] = {"record_date": "2026-12-13", "stage_reason": "잎이 키트를 덮어요"}
        self.assertNotIn("지난 기록 모습", graph.draft_facts(state))
        leaf = DraftFactsTests().state("2026-12-21", "leaf", "leaf", previous="2026-12-13")
        leaf["previous_observation"] = state["previous_observation"]
        # 예전 기대: 다른 단계의 8일 간격 날에는 넘김 → Phase 4: 보통 날은 단계와 상관없이 넘기지 않고, 처음 달성한 날에만 넘긴다
        self.assertNotIn("지난 기록 모습", graph.draft_facts(leaf))
        first_leaf = DraftFactsTests().state("2026-12-21", "leaf", "sprout", previous="2026-12-13")
        first_leaf["previous_observation"] = state["previous_observation"]
        self.assertIn("지난 기록 모습", graph.draft_facts(first_leaf))

    def test_redraft_of_first_harvest_keeps_reason(self):
        # [다시 쓰기]는 stage_gate를 거치지 않는다. 달성일로 첫 수확 날을 알아내 근거와 기념 사실값을 유지한다.
        # 저장 전 기록이라 첫 수확이면 달성일에 수확이 아직 없다
        base = DraftFactsTests().state("2026-12-19", "harvest", "harvest")
        redraft = {**base, "mode": "redraft", "stage_source": "ai"}
        for key in ("base_step", "stage_trusted", "previous_record_date"):
            redraft.pop(key)
        # Phase 4: 사진에 수확 근거가 없으므로 수확 말이 아닌 값(예전: "수확 시기를 처음 맞은 날"). 첫 초안과 같은 값이다
        first_draft = DraftFactsTests().state("2026-12-19", "harvest", "leaf")
        self.assertEqual(graph.draft_facts(redraft)["처음 달성한 단계"], graph.FIRST_REACHED_LABELS["harvest"])
        self.assertEqual(graph.draft_facts(redraft), graph.draft_facts(first_draft))
        self.assertIn("stage_reason", graph.draft_request(redraft)["analysis"])
        # 12/19 첫 수확 기록이 저장된 뒤 12/22 기록을 다시 쓰면 보통 수확 날이다
        later = {**redraft, "record": {"record_date": "2026-12-22", "kind": "roadmap"},
                 "cultivation": {**base["cultivation"], "step_done_at": {"harvest": "2026-12-19"}}}
        self.assertNotIn("stage_reason", graph.draft_request(later)["analysis"])

    def test_description_stem_counts_as_support(self):
        # 사진 설명은 "풍성한"처럼 꼴이 달라도 근거로 본다
        state = self.state("비타민 잎이 풍성해요.\n{아이}가 잎을 한입 맛봤어요.", 1,
                           descriptions=("잎이 풍성한 키트 옆에서 아이가 잎을 먹고 있어요.",))
        self.assertTrue(graph.check_draft(state)["draft_valid"])
        # 같은 낱말만 근거가 된다: "풍성한"은 "자랐어요"의 근거가 아니다(2026-12-16 시연 장면 12)
        grown = self.state("비타민 잎이 키트를 덮을 정도로 자라 수확할 시기가 됐어요.", 1,
                           descriptions=("옆에는 잎이 풍성한 틔운 미니가 있어요.",))
        self.assertFalse(graph.check_draft(grown)["draft_valid"])

    def test_made_up_decrease_asks_for_rewrite(self):
        state = self.state("비타민 잎을 수확하여 그릇에 담긴 잎이 줄어들었어요.\n{아이}가 잎을 한입 맛봤어요.", 1)
        self.assertFalse(graph.check_draft(state)["draft_valid"])

    def test_redraft_before_first_harvest_is_saved(self):
        # 실제 [다시 쓰기]는 저장 전 기록에만 된다. 첫 수확이면 달성일이 아직 없다(PR #73 리뷰)
        base = DraftFactsTests().state("2026-12-19", "harvest", "leaf")
        redraft = {**base, "mode": "redraft", "stage_source": "ai"}
        for key in ("base_step", "stage_trusted", "previous_record_date"):
            redraft.pop(key)
        redraft["cultivation"] = {**base["cultivation"], "step_done_at": {"leaf": "2026-12-04"}}
        self.assertEqual(graph.draft_facts(redraft)["처음 달성한 단계"], graph.FIRST_REACHED_LABELS["harvest"])  # 예전: "수확 시기를 처음 맞은 날"
        self.assertIn("stage_reason", graph.draft_request(redraft)["analysis"])
        # 더 늦은 날짜에 이미 수확 기록이 저장돼 있어도(소급 기록) 이 날이 처음이다
        later_saved = {**redraft, "cultivation": {**base["cultivation"], "step_done_at": {"harvest": "2026-12-22"}}}
        self.assertIn("처음 달성한 단계", graph.draft_facts(later_saved))
        # 같은 날이나 그 전에 이미 수확 기록이 저장돼 있으면 보통 수확 날이다
        for done in ("2026-12-19", "2026-12-15"):
            saved = {**redraft, "cultivation": {**base["cultivation"], "step_done_at": {"harvest": done}}}
            self.assertNotIn("처음 달성한 단계", graph.draft_facts(saved))
        # AI 단계를 채택하지 않은 기록은 처음 달성으로 보지 않는다
        self.assertNotIn("처음 달성한 단계", graph.draft_facts({**redraft, "stage_source": "date"}))

    def test_banned_phrase_last_attempt_uses_same_cleanup(self):
        # 3회차 금지 표현 경로도 보기만 한 줄·'웃으며'를 보통 경로처럼 지운다(PR #73 리뷰)
        state = DraftFactsTests().state("2026-12-10", "leaf", "leaf", previous="2026-12-07")
        state["analysis"]["photos"] = [{"subject": "both", "description": "아이가 잎을 가리키고 있어요."}]
        banned = graph.banned_phrases()[0]
        draft = f"잎이 여러 장으로 늘었어요.\n{{아이}}가 웃으며 잎을 가리켰어요.\n{{아이}}가 잎을 살펴봤어요.\n{banned}"
        result = graph.check_draft({**state, "draft_candidate": draft, "draft_attempt": 3, "user": {}})
        self.assertEqual(result, {"draft_valid": True, "draft_text": "잎이 여러 장으로 늘었어요.\n{아이}가 잎을 가리켰어요."})

    def test_check_draft_without_mode(self):
        state = self.state(self.DRAFT, 3)
        state.pop("mode")
        self.assertTrue(graph.check_draft(state)["draft_valid"])


class LookOnlyActionTests(unittest.TestCase):
    def test_single_syllable_in_other_word_is_not_action(self):
        text = "잎이 초록빛이에요.\n{아이}가 따뜻한 조명 아래에서 잎을 살펴봤어요."
        self.assertEqual(graph._drop_look_only_lines(text, {"user": {}}), "잎이 초록빛이에요.")

    def test_real_action_is_kept(self):
        text = "잎이 초록빛이에요.\n{아이}가 잎을 따서 살펴봤어요."
        self.assertEqual(graph._drop_look_only_lines(text, {"user": {}}), text)


class DayCountOpeningTests(unittest.TestCase):
    """며칠째 사실값은 심은 날에만 넘긴다(Phase 4). 초안에 쓴 날 수·기간은 코드가 고치거나 지우지 않는다(Phase 4.2).

    기대값 변화: P3.2까지는 사실값에 며칠째가 없으면 쉼표 첫머리를 지우고 나머지는 다시 쓰게 했고(day_count), Phase 4는
    쉼표 없는 첫머리까지 지웠고, Phase 4.1은 심은 날·기록 날짜로 계산해 숫자를 고쳤다. Phase 4.2부터 날짜를 쓰지 않게 하는
    일은 프롬프트·작성 안내가 맡고, 날짜 말이 있다는 이유로 고치거나 지우거나 Gemini를 다시 부르지 않는다."""

    def state(self, draft, attempt, step="leaf", base_step="leaf"):
        state = DraftFactsTests().state("2026-12-08", step, base_step, previous="2026-12-04")
        return {**state, "draft_candidate": draft, "draft_attempt": attempt, "user": {}}

    def test_day_count_is_left_without_rewrite(self):
        # 27일째(심은 날 11/12)인 날의 틀린 날 수도 그대로 둔다(첫 시도·마지막 시도 모두, 다시 쓰기 없음)
        for opening in ("비타민을 심은 지 5일 만인데, ", "비타민을 심은 지 6일째가 되었지만, ", "비타민을 심은 지 3일 만에, ",
                        "비타민을 심은 지 4일 만에 보니 ", "비타민을 심은 지 27일째, "):
            for attempt in (1, 3):
                with self.subTest(opening=opening, attempt=attempt):
                    draft = opening + "잎이 여러 장 보여요.\n{아이}가 물을 부었어요."
                    self.assertEqual(graph.check_draft(self.state(draft, attempt)), {"draft_valid": True, "draft_text": draft})

    def test_smile_needs_evidence_not_milestone(self):
        # V2.2(2026-12-19) 기대값 변경: 예전(test_smile_only_on_milestone_days)에는 근거와 상관없이 심은 날·처음 달성한 날에만
        # '웃으며'를 남겼다. 그래서 설명에 '웃으며'가 있는 보통 날의 표정을 지웠고(개발 12장면 B08), 근거 없는 처음 달성한 날의
        # 표정은 남겼다. 이제 날과 상관없이 사진 설명·메모의 '웃'이나 child_emotion joy가 있을 때만 남긴다
        draft = "본잎이 올라왔어요.\n{아이}가 웃으면서 물을 부었어요."
        stripped = "본잎이 올라왔어요.\n{아이}가 물을 부었어요."
        self.assertEqual(graph.check_draft(self.state(draft, 1))["draft_text"], stripped)  # 근거 없음, 보통 날: 전과 같음
        milestone = graph.check_draft(self.state(draft, 1, step="leaf", base_step="sprout"))
        self.assertEqual(milestone["draft_text"], stripped)  # 근거 없음, 처음 달성한 날: 예전에는 남김
        for photo in ({"subject": "both", "description": "아이가 웃으며 물을 붓고 있어요."},
                      {"subject": "both", "description": "아이가 물을 붓고 있어요.", "child_emotion": "joy"}):
            with self.subTest(photo=photo):
                state = self.state(draft, 1)
                state["analysis"] = {**state["analysis"], "photos": [photo]}
                self.assertEqual(graph.check_draft(state)["draft_text"], draft)  # 근거 있음, 보통 날: 예전에는 지움
        memo = {**self.state(draft, 1), "parent_context": "물 주면서 계속 웃었어요"}
        self.assertEqual(graph.check_draft(memo)["draft_text"], draft)
        # 표정만 쓴 줄은 근거가 없으면 뺀다(V2.2에서 더한 보호). 감정 낱말은 지금처럼 다른 검사가 맡는다
        only_face = "본잎이 올라왔어요.\n{아이}의 얼굴에 미소가 번졌어요."
        self.assertEqual(graph.check_draft(self.state(only_face, 1))["draft_text"], "본잎이 올라왔어요.")

    def test_look_only_child_line_is_dropped(self):
        draft = "본잎이 올라왔어요.\n여러 칸의 잎들을 {아이}가 가까이에서 살펴보았어요."
        self.assertEqual(graph.check_draft(self.state(draft, 1))["draft_text"], "본잎이 올라왔어요.")
        for kept in ("{아이}가 손가락으로 잎을 가리키며 살펴봤어요.", "{아이}가 솎아 주는 모습을 곁에서 지켜봤어요."):
            with self.subTest(kept=kept):
                draft = "본잎이 올라왔어요.\n" + kept
                self.assertEqual(graph.check_draft(self.state(draft, 1))["draft_text"], draft)

class AbsentChildDraftTests(unittest.TestCase):
    """팀 QA(2026-12-16): 식물만 찍힌 사진인데 일기에 아이가 '바라봤어요'라고 나온 문제."""

    DRAFT = "잎이 조명 가까이까지 자랐어요.\n{아이}가 손가락으로 잎을 가리켰어요.\n다음에는 {아이}와 함께 잎을 세어 봐요."

    def check(self, subjects, draft=DRAFT, attempt=1, user=None):
        photos = [{"index": i, "subject": subject} for i, subject in enumerate(subjects)]
        return graph.check_draft({
            "draft_candidate": draft, "draft_attempt": attempt, "user": user or {}, "analysis": {"photos": photos},
        })

    def test_plant_only_photos_drop_child_action_line(self):
        result = self.check(["plant", "plant"])
        self.assertTrue(result["draft_valid"])
        self.assertEqual(result["draft_text"], "잎이 조명 가까이까지 자랐어요.\n다음에는 {아이}와 함께 잎을 세어 봐요.")

    def test_child_in_photo_or_unknown_keeps_draft(self):
        self.assertEqual(self.check(["plant", "both"])["draft_text"], self.DRAFT)
        self.assertEqual(self.check([None])["draft_text"], self.DRAFT)  # 분류가 없으면 건드리지 않는다

    def test_real_name_is_also_caught(self):
        draft = "잎이 무성해졌어요.\n지성이가 가까이에서 살펴보고 있어요."
        result = self.check(["plant"], draft=draft, user={"call_name": "지성이", "child_name": "지성"})
        self.assertEqual(result["draft_text"], "잎이 무성해졌어요.")

    def test_only_child_lines_ask_for_rewrite(self):
        result = self.check(["plant"], draft="{아이}가 가만히 바라봤어요.")
        self.assertFalse(result["draft_valid"])
        self.assertIn("아이가 보이지 않아요", result["draft_feedback"])
        self.assertEqual(self.check(["plant"], draft="{아이}가 가만히 바라봤어요.", attempt=3)["error_code"], "AI_ERROR")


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
