"""Phase 3.2 추가 반례 회귀 테스트 (research/diary-v2/08-evaluation-readiness.md §1).

Gemini는 부르지 않는다. 사진 설명은 규칙을 확인하려고 사람이 쓴 가짜 문장이다.
고친 원인은 세 가지다: 도구를 쓴 것과 재는 동작을 같은 것으로 봤다 / 솎아주기와 수확을 자른 말 하나로 봤다 /
꽃이 핀 근거를 부정·미완료 절에서도 찾았다. 단계 판정과 1차 사진 분석 프롬프트는 바꾸지 않았다.
"""
import unittest

from agent import graph
from tests.test_cultivation_memory import CID, planting, rec, with_memory
from tests.test_draft_quality import check, make_state, photo

NOT_BLOOMED = "꽃봉오리가 아직 피어 있지 않아요."


class MeasureToolTests(unittest.TestCase):
    def test_pointing_with_a_tool_is_not_measuring_or_looking(self):
        for text in ("아이가 자로 잎을 가리키고 있어요.", "아이가 돋보기로 잎을 가리키고 있어요."):
            with self.subTest(text=text):
                self.assertEqual(graph._child_actions([text]), [])

    def test_measure_phrase_keeps_only_tool_and_target_in_the_description(self):
        cases = {
            "아이가 잎의 길이를 재고 있어요.": "길이를 재 봤어요",  # 자도 높이도 없다
            "아이가 자로 키를 쟀어요.": "자로 키를 재 봤어요",
            "아이가 자를 대고 높이를 재고 있어요.": "자로 높이를 재 봤어요",  # 도구를 대는 절이 따로 나뉘어도 같은 동작
            "아이가 열매를 재고 있어요.": "열매를 재 봤어요",
        }
        for text, phrase in cases.items():
            with self.subTest(text=text):
                self.assertEqual(dict(graph._child_actions([text])).get("measure"), phrase)

    def test_tool_clause_does_not_carry_over_to_another_person(self):
        self.assertEqual(graph._child_actions(["아이가 자를 대고, 엄마가 높이를 재고 있어요."]), [])

    def test_magnifier_needs_a_looking_act(self):
        self.assertEqual(graph._child_action_codes(["아이가 돋보기를 대고 잎을 봐요."]), ["magnifier"])
        self.assertEqual(graph._child_action_codes(["아이가 돋보기를 들고 싹을 관찰하고 있어요."]), [])


class HarvestCutTests(unittest.TestCase):
    CUT = "아이가 작은 새싹을 자르고 있어요."

    def test_cutting_sprouts_or_thinning_is_not_harvest(self):
        self.assertFalse(graph._harvest_evidence([self.CUT]))  # 자른 것이 새싹 → 솎아주기 뜻
        self.assertFalse(graph._harvest_evidence(["아이가 어린 잎을 가위로 잘라 냈어요."]))
        self.assertFalse(graph._harvest_evidence(["아이가 가위로 잎을 자르고 있어요."], ["thinning"]))

    def test_cutting_grown_leaves_is_harvest_unless_thinning(self):
        # 수확 단계 기록에만 쓴다(호출하는 쪽이 step == "harvest"를 본다). 오늘·앞선 기록이 같은 규칙
        self.assertTrue(graph._harvest_evidence(["도마 위에 잘린 딜 잎이 놓여 있어요."], ["observe"]))
        self.assertTrue(graph._harvest_evidence(["아이가 가위로 잎을 자르고 있어요."], ["harvest_taste"]))
        self.assertTrue(graph._harvest_evidence(["아이가 잎을 따서 그릇에 담고 있어요."], ["thinning"]))  # 딴 절은 수확

    def test_thinning_on_a_harvest_step_record_is_not_a_first_harvest_memory(self):
        record = {"record_date": "2026-12-12", "cultivation_id": CID}
        thinned = rec("2026-12-01", "harvest", "잎이 무성해요.", descriptions=(self.CUT,), activities=["thinning"])
        self.assertFalse(any(item["harvest"] for item in graph.memory_candidates([planting(), thinned], record)))
        picked = rec("2026-12-01", "harvest", "잎이 무성해요.", descriptions=("아이가 잎을 따서 그릇에 담고 있어요.",), activities=["thinning"])
        self.assertTrue(any(item["harvest"] for item in graph.memory_candidates([planting(), picked], record)))


class ActivityRightAfterTests(unittest.TestCase):
    def test_same_activity_on_the_previous_record_is_linked(self):
        # Phase 3.2: 바로 앞 기록(= 지난 기록 모습)에서 같은 활동을 했어도 같은 기록이라는 이유로 활동을 빼지 않는다.
        # Phase 4(예전 기대: 보통 날에 지난 기록 모습 + 같은 활동 2개): 보통 날은 둘 다 넘기지 않고,
        # 처음 달성한 날은 과거 연결 하나(지난 기록 모습)만 넘긴다. 같은 기록이라 활동이 빠지는 일은 여전히 없다(자리가 없어 빠짐)
        records = [planting(), rec("2026-11-25", "sprout", "작은 떡잎이 여러 개 보여요.", descriptions=("아이가 자로 잎의 높이를 재고 있어요.",))]
        kwargs = dict(record_date="2026-12-02", step="leaf", stage_reason="잎이 더 촘촘해졌어요.",
                      photos=[photo("아이가 자로 잎의 높이를 재고 있어요.")], previous="2026-11-25",
                      observation={"record_date": "2026-11-25", "stage_reason": "작은 떡잎이 여러 개 보여요."})
        ordinary = with_memory(records, base_step="leaf", **kwargs)
        self.assertNotIn("지난 기록 모습", graph.draft_facts(ordinary))
        self.assertNotIn("재배 기억", graph.draft_facts(ordinary))
        first_leaf = with_memory(records, base_step="sprout", **kwargs)
        facts = graph.draft_facts(first_leaf)
        self.assertIn("지난 기록 모습", facts)
        self.assertNotIn("재배 기억", facts)
        report = graph.memory_report(first_leaf)
        self.assertEqual(report["count"], 1)
        self.assertIn("activity: 최대 1개라 뺌", report["notes"])
        self.assertNotIn("activity: 이미 고른 기록과 같아 뺌", report["notes"])


class BloomNegationTests(unittest.TestCase):
    def state(self):
        return make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-12-10", step="harvest",
                          base_step="leaf", stage_reason="꽃봉오리가 맺혔어요.", photos=[photo(NOT_BLOOMED, "plant")])

    def test_negated_bloom_is_not_bloom_evidence(self):
        self.assertFalse(graph._affirmed([NOT_BLOOMED], graph.BLOOM_EVIDENCE))
        self.assertTrue(graph._affirmed(["주황색 꽃이 피어 있어요."], graph.BLOOM_EVIDENCE))
        # 대조 연결("~지만")은 절 경계: 봉오리는 있고 꽃은 없다
        contrast = "꽃봉오리가 맺혔지만 아직 피지 않았어요."
        self.assertTrue(graph._affirmed([contrast], graph.BUD))
        self.assertFalse(graph._affirmed([contrast], graph.BLOOM_EVIDENCE))
        # 한 절 안의 부정은 봉오리 근거도 빼는 쪽(보수적). 이 장면은 단계 근거의 "꽃봉오리가 맺혔어요"로 봉오리를 안다
        self.assertFalse(graph._affirmed([NOT_BLOOMED], graph.BUD))
        self.assertFalse(graph._affirmed(["아직 꽃봉오리는 없어요."], graph.BUD))

    def test_first_reached_label_is_bud_not_bloom(self):
        self.assertEqual(graph.draft_facts(self.state()).get("처음 달성한 단계"), "처음 눈에 띈 꽃봉오리")  # 예전: "꽃봉오리를 처음 확인한 날"

    def test_check_draft_rejects_bloom_claim_on_negated_evidence(self):
        result = check(self.state(), "꽃봉오리가 맺혔어요.\n주황색 꽃이 활짝 피었어요.")
        self.assertNotIn("피었", result.get("draft_text") or "")

    def test_check_draft_keeps_bloom_claim_with_affirmed_evidence(self):
        state = make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-12-10", step="harvest",
                           base_step="harvest", stage_reason="주황색 꽃이 피었어요.", photos=[photo("주황색 꽃이 피어 있어요.", "plant")])
        text = "주황색 꽃이 활짝 피었어요."
        self.assertEqual(check(state, text), {"draft_valid": True, "draft_text": text})


if __name__ == "__main__":
    unittest.main()
