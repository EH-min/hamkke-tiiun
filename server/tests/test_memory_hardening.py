"""Phase 3.1 재배 기억 보강 회귀 테스트 (research/diary-v2/07-memory-hardening.md).

Gemini는 부르지 않는다. 사진 설명·저장 기록·이름은 규칙을 확인하려고 사람이 쓴 가짜 값이다.
개인정보 검사는 graph가 만든 값이 아니라 vision.draft_diary가 실제로 만든 최종 프롬프트 글자로 확인한다.
"""
import unittest
from unittest.mock import MagicMock, patch

from agent import graph
from tests.test_cultivation_memory import CID, EMPTY, LEAF, PLANTED, SPROUT, planting, rec, with_memory
from tests.test_draft_quality import make_state, photo, render_prompt

USER = {"call_name": "하린이", "child_name": "김하린"}


class ActionExtractionTests(unittest.TestCase):
    """과거 행동 추출: 물건이 있다는 말과 한 동작을 가르고, 하려는·하지 않은·다른 사람의 동작은 빼는지."""

    def test_done_actions_are_found(self):
        cases = {
            "아이가 돋보기로 잎을 살펴보고 있어요.": ["magnifier"],
            "아이가 돋보기를 대고 잎을 봐요.": ["magnifier"],
            "아이가 자를 대고 높이를 재고 있어요.": ["measure"],
            "아이가 자로 키를 쟀어요.": ["measure"],
            "아이가 씨앗 키트를 기기에 넣고 있어요.": ["plant_kit"],
            "아이가 씨앗을 심었어요.": ["sow"],
            "아이가 물통으로 물을 붓고 있어요.": ["water"],
            "아이가 그림을 그리고 있어요.": ["drawing"],
            "아이가 잎의 향을 맡고 있어요.": ["smell"],
            "아이가 딴 잎을 맛보고 있어요.": ["taste"],
            "아이의 손이 물을 붓고 있어요.": ["water"],
        }
        for text, codes in cases.items():
            with self.subTest(text=text):
                self.assertEqual(graph._child_action_codes([text]), codes)

    def test_object_intent_negation_and_other_people_are_not_actions(self):
        cases = [
            "아이가 돋보기를 들고 있어요.",  # 물건을 들었을 뿐
            "아이가 자를 들고 있어요.",
            "아이가 돋보기를 들고 싹을 관찰하고 있어요.",  # 돋보기를 썼는지 알 수 없음 → 빼는 쪽
            "아이가 물을 주려고 물뿌리개를 들고 있어요.",  # 하려는 모습
            "아이가 자를 대려고 해요.",
            "아이가 잎을 먹고 싶어 해요.",  # 바람
            "아이가 잎을 먹지 않았어요.",  # 부정
            "아이가 아직 물을 주지 못했어요.",
            "아이가 맛보기 전에 잎을 씻어요.",  # 준비
            "아이가 엄마가 물을 주는 모습을 보고 있어요.",  # 다른 사람의 동작을 봄
            "아이와 엄마가 함께 물을 붓고 있어요.",  # 누가 했는지 가를 수 없음
            "다른 사람의 손이 물을 붓고 있어요.",
            "어른이 자로 높이를 재고 있어요.",
            # Phase 3.2: 도구를 쓴 것과 재는 동작을 가른다(3.1에서는 measure로 봤다. 재는 말이 없으면 측정이 아니다)
            "아이가 자를 이용해 딜의 높이를 관찰하고 있어요.",
            "아이가 자로 잎을 가리키고 있어요.",
            "아이가 돋보기로 잎을 가리키고 있어요.",
            "물뿌리개가 키트 옆에 놓여 있어요.",  # 주어 없음
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(graph._child_action_codes([text]), [])

    def test_seed_sowing_is_not_rewritten_as_kit_insertion(self):
        planted = rec(PLANTED, "plant", EMPTY, source="date", descriptions=("아이가 씨앗을 심었어요.",))
        candidates = graph.memory_candidates([planted], {"record_date": "2026-12-12", "cultivation_id": CID})
        self.assertEqual(candidates[0]["child_actions"], ["sow"])
        # Phase 3.2: MEMORY_ACTIONS 값이 (정규식, 문구)에서 절 → 문구 함수로 바뀌었다(측정 문구에 설명에 있는 도구·대상만 넣으려고)
        self.assertEqual(graph.MEMORY_ACTIONS["sow"]("아이가 씨앗을 심었어요."), "씨앗을 심었어요")
        kit = graph.MEMORY_ACTIONS["plant_kit"]("아이가 씨앗 키트를 기기에 넣고 있어요.")
        self.assertTrue(kit)
        self.assertNotIn("기기", kit)  # 사진 설명에 없는 물건·장소를 더하지 않는다


class HarvestEvidenceTests(unittest.TestCase):
    def test_harvest_needs_a_done_harvest_clause(self):
        # Phase 3.2: 자른 말은 thinning 코드가 있거나 자른 것이 새싹·어린 잎이면 수확이 아니다(test_phase32_counterexamples.HarvestCutTests)
        positive = ["아이가 잎을 따서 그릇에 담고 있어요.", "잘린 잎이 도마 위에 있어요.", "아이가 가위로 잎을 자르고 있어요.",
                    "아이가 딴 잎을 맛보고 있어요.", "수확한 잎이 접시에 담겨 있어요."]
        negative = ["아직 수확하지 않았어요.", "잎이 수확할 만큼 자랐어요.", "먹음직스러운 잎이 풍성해요.",
                    "수확을 기다리는 잎이 무성해요.", "아이가 잎을 먹으려 하고 있어요.", "아이가 잎을 먹고 싶어 해요."]
        for text in positive:
            with self.subTest(text=text):
                self.assertTrue(graph._harvest_evidence([text]))
        for text in negative:
            with self.subTest(text=text):
                self.assertFalse(graph._harvest_evidence([text]))

    def test_not_yet_harvested_day_does_not_get_first_harvest_memory(self):
        records = [planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-12-05", "leaf", LEAF)]
        state = with_memory(records, record_date="2026-12-12", step="harvest", base_step="leaf", stage_reason="잎이 조명까지 자랐어요.",
                            photos=[photo("잎이 수확할 만큼 자랐지만 아직 수확하지 않았어요.", "plant")])
        self.assertNotIn("planting", graph.memory_report(state)["kinds"])
        # 과거 기록도 같은 기준: 수확하지 않은 수확 단계 기록은 앞선 수확으로 세지 않는다
        waiting = rec("2026-12-09", "harvest", "잎이 풍성해요.", descriptions=("아직 수확하지 않았어요.",))
        self.assertFalse(graph.memory_candidates([waiting], {"record_date": "2026-12-12", "cultivation_id": CID})[0]["harvest"])


def _prompt(observation, *, newly=True, memory_records=None):
    """지난 기록 모습(newly=True, 9일 전) 또는 recent 참고(newly=False, 3일 전) 경로로 실제 최종 프롬프트를 만든다."""
    state = make_state(
        record_date="2026-11-30", step="leaf", base_step="sprout" if newly else "leaf", stage_reason=SPROUT if newly else LEAF,
        user=USER, previous=observation["record_date"], observation=observation,
        photos=[photo("잎이 여러 장 보여요.", subject="plant")],
    )
    state["record"]["cultivation_id"] = CID
    if memory_records is not None:
        state["memory_records"] = memory_records
    request = graph.draft_request(state)
    prompt, _ = render_prompt(request)
    return request, prompt


class PastEvidencePrivacyTests(unittest.TestCase):
    """과거 기록이 프롬프트로 가는 세 경로(지난 기록 모습, recent 참고, 재배 기억)가 같은 검사를 거치는지."""

    UNSAFE = {
        "사람 말": "아이 손바닥만큼 자란 떡잎이 보여요.",
        "호칭": "하린이 키만큼 자란 떡잎이 보여요.",
        "이름": "김하린 이름표 옆 떡잎이 보여요.",
        "자리표시": "{아이} 옆 떡잎이 보여요.",
        "경로": "users/u/records/r/p0.jpg 사진의 떡잎",
        "어른": "엄마가 받친 떡잎이 보여요.",
    }

    def test_clean_past_look_still_reaches_both_paths(self):
        clean = "몇 칸에서 떡잎이 올라왔어요."
        request, prompt = _prompt({"record_date": "2026-11-21", "stage_reason": clean})
        self.assertIn("지난 기록 모습", request["facts"])
        self.assertIn(clean, prompt)
        request, prompt = _prompt({"record_date": "2026-11-27", "stage_reason": clean}, newly=False)
        self.assertIn(f"최근 식물 모습: {clean}", request["recent_diaries"])
        self.assertIn(clean, prompt)

    def test_unsafe_past_look_never_reaches_final_prompt(self):
        for label, text in self.UNSAFE.items():
            for newly, day in ((True, "2026-11-21"), (False, "2026-11-27")):
                with self.subTest(label=label, path="지난 기록 모습" if newly else "recent"):
                    request, prompt = _prompt({"record_date": day, "stage_reason": text}, newly=newly)
                    self.assertNotIn(text, prompt)
                    self.assertNotIn("하린", prompt)
                    self.assertNotIn("users/", prompt)
                    self.assertNotIn("지난 기록 모습", request["facts"])

    def test_selection_skips_unsafe_and_untrusted_records(self):
        records = [
            rec("2026-11-17", "wait", "아직 구멍이 비어 있어요."),
            rec("2026-11-20", "sprout", "아이 손 옆으로 떡잎이 보여요."),  # 사람 말 → 건너뛰고 더 앞선 기록
        ]
        self.assertEqual(graph.previous_observation(records, "2026-11-30")["record_date"], "2026-11-17")
        # 보호자가 AI와 다른 단계를 고른 기록: AI 근거는 고른 단계와 어긋나 지난 기록 모습·재배 기억 모두 쓰지 않는다
        override = rec("2026-11-21", "wait", "떡잎이 여러 장 올라왔어요.", source="parent", stage="sprout")
        self.assertIsNone(graph.previous_observation([override], "2026-11-30"))
        self.assertIsNone(graph.past_look(override))
        same = rec("2026-11-21", "sprout", "떡잎이 여러 장 올라왔어요.", source="parent", stage="sprout")
        self.assertEqual(graph.previous_observation([same], "2026-11-30")["record_date"], "2026-11-21")
        # 단계를 믿지 못한 기록(date)의 분석 근거는 쓰지 않는다
        untrusted = rec("2026-11-21", "wait", None, source="date", analysis={"stage_reason": "떡잎이 보여요."})
        self.assertIsNone(graph.previous_observation([untrusted], "2026-11-30"))

    def test_legacy_record_without_stage_source(self):
        # 단계 출처가 없는 예전 기록: 화면용 값(단계를 믿을 때만 저장)은 쓰고, 분석 원본만 있으면 쓰지 않는다
        legacy = {"record_date": "2026-11-20", "step": "sprout", "stage_reason": "몇 칸에서 떡잎이 올라왔어요"}
        self.assertEqual(graph.previous_observation([legacy], "2026-11-30")["stage_reason"], "몇 칸에서 떡잎이 올라왔어요")
        raw_only = {"record_date": "2026-11-20", "step": "sprout", "analysis": {"stage_reason": "떡잎이 보여요"}}
        self.assertIsNone(graph.previous_observation([raw_only], "2026-11-30"))

    def test_memory_look_with_registered_name_is_dropped_but_fixed_phrase_kept(self):
        named = rec(PLANTED, "plant", "하린이 이름표가 붙은 키트의 구멍이 비어 있어요.", source="date",
                    descriptions=("아이가 씨앗 키트를 넣고 있어요.",))
        candidates = graph.memory_candidates([named, rec("2026-11-21", "sprout", SPROUT)],
                                             {"record_date": "2026-12-12", "cultivation_id": CID})
        self.assertEqual(candidates[0]["look"], named["stage_reason"])  # 일반 검사로는 등록 이름을 모른다
        state = with_memory([named, rec("2026-11-21", "sprout", SPROUT)], record_date="2026-12-12", step="harvest",
                            base_step="leaf", stage_reason="잎이 조명까지 자랐어요.", user=USER,
                            photos=[photo("아이가 가위로 잎을 자르고 있어요.")], activities=("harvest_taste",))
        prompt, _ = render_prompt(graph.draft_request(state))
        self.assertNotIn("하린", prompt)
        self.assertIn(f"싹이 처음 보였을 때: {SPROUT}", graph.draft_facts(state)["재배 기억"])
        self.assertNotIn("심은 날:", graph.draft_facts(state)["재배 기억"])  # 모습이 없으면 그 기억은 쓰지 않는다


class SameDayConsistencyTests(unittest.TestCase):
    """첫 초안(stage_gate)과 다시 쓰기(_redraft_history)가 같은 과거 근거를 받는지. 단계 판정은 그대로인지."""

    def setUp(self):
        self.records = [
            planting(),
            rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.", descriptions=("아이가 자를 대고 높이를 재고 있어요.",)),
            rec("2026-11-21", "sprout", "같은 날 저장한 기록의 떡잎이에요."),
            rec("2026-11-21", "free", None, kind="free"),
        ]

    def _query(self):
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = [MagicMock(to_dict=MagicMock(return_value=item)) for item in self.records]
        user_ref = MagicMock()
        user_ref.collection.return_value = query
        return user_ref

    def test_first_draft_and_redraft_get_identical_history(self):
        record = {"record_date": "2026-11-21", "cultivation_id": CID, "kind": "roadmap"}
        user_ref = self._query()
        client = MagicMock()
        client.collection.return_value.document.return_value = user_ref
        state = {"uid": "u", "record": record, "cultivation": {"planted_at": PLANTED},
                 "analysis": {"growth_stage": "sprout", "stage_confidence": 0.9, "stage_reason": SPROUT}}
        with patch.object(graph, "get_firestore_client", return_value=client):
            gate = graph.stage_gate(state)
        history = graph._redraft_history(user_ref, record, {"planted_at": PLANTED})
        for key in ("previous_record_date", "previous_observation", "memory_records"):
            self.assertEqual(history[key], gate[key], key)
        self.assertEqual(gate["previous_observation"]["record_date"], "2026-11-17")  # 같은 날 기록은 쓰지 않는다
        self.assertNotIn("2026-11-21", [item["record_date"] for item in gate["memory_records"]])
        # 단계 판정은 같은 날 기록을 그대로 기준에 넣는다(바꾸지 않음)
        self.assertEqual((gate["base_step"], gate["step"], gate["stage_trusted"]), ("sprout", "sprout", True))

    def test_same_day_prompt_inputs_match_between_paths(self):
        history = graph._redraft_history(self._query(), {"record_date": "2026-11-21", "cultivation_id": CID, "kind": "roadmap"},
                                         {"planted_at": PLANTED})
        first = make_state(record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
                           photos=[photo("아이가 자를 대고 높이를 재고 있어요.")], **history)
        first["record"]["cultivation_id"] = CID
        redraft = {**first, "mode": "redraft", "stage_source": "ai"}
        for key in ("base_step", "stage_trusted"):
            redraft.pop(key)
        a, b = graph.draft_request(first), graph.draft_request(redraft)
        self.assertEqual(a["facts"], b["facts"])
        self.assertEqual(a["recent_diaries"], b["recent_diaries"])
        self.assertEqual(a["guide"], b["guide"])
        self.assertNotIn("지난 기록 뒤 일수", a["facts"])  # 같은 날 기록이 있으면 간격을 말하지 않는다
        self.assertNotIn("같은 날", " ".join(a["facts"].values()))


if __name__ == "__main__":
    unittest.main()
