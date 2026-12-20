"""Phase 4 경험 중심 일기 회귀 테스트 (research/diary-v2/09-experience-first-diary.md).

Gemini·Vision·Firestore를 부르지 않는다. 저장 기록·사진 설명·초안은 규칙을 확인하려고 사람이 쓴 가짜 값이다(이름도 가짜).
여기서 통과하는 것은 코드가 넘기는 근거(사실값·작성 안내)와 후처리뿐이다. 모델이 실제로 덜 반복하는지는 실제 호출 평가로만 안다.
"""
import json
import re
import unittest

from agent import graph
from tests.test_cultivation_memory import CID, EMPTY, LEAF, PLANTED, SPROUT, planting, rec
from tests.test_draft_quality import check, make_state, photo, render_prompt

PAST_FACTS = {"지난 기록 모습", "재배 기억"}
NUMERIC_SPAN = re.compile(r"\d+\s*일|일주일|열흘|사흘|나흘|이틀")


def history_state(records, **kwargs):
    """stage_gate와 같은 diary_history로 과거 근거를 채운 상태(첫 초안)."""
    state = make_state(**kwargs)
    state["record"]["cultivation_id"] = CID
    state.update(graph.diary_history(records, state["record"], state["cultivation"]["planted_at"]))
    return state


def as_redraft(state, step_done_at):
    """[다시 쓰기]: stage_gate를 거치지 않고 재배 문서의 달성일로 처음 달성을 판단한다."""
    redraft = {**state, "mode": "redraft", "stage_source": "ai",
               "cultivation": {**state["cultivation"], "step_done_at": step_done_at}}
    for key in ("base_step", "stage_trusted", "previous_record_date"):
        redraft.pop(key, None)
    return redraft


HISTORY = [
    planting(),
    rec("2026-11-21", "sprout", SPROUT, descriptions=("아이가 키트에 물을 붓고 있어요.",)),
    rec("2026-11-28", "sprout", SPROUT, descriptions=("아이가 자를 대고 높이를 재고 있어요.",)),
    rec("2026-12-03", "leaf", LEAF, descriptions=("아이가 돋보기로 잎을 들여다보고 있어요.",)),
]


class GeneralActivityTests(unittest.TestCase):
    """물·영양제·돋보기·자 측정·일반 관찰: 과거 연결과 날 수를 기본 생략하고, 꼭 쓸 것이 없다."""

    CASES = {
        "water": ("아이가 물뿌리개로 키트에 물을 붓고 있어요.", ("water_nutrient",)),
        "nutrient": ("아이가 영양제를 키트에 넣고 있어요.", ("water_nutrient",)),
        "magnifier": ("아이가 돋보기로 잎을 들여다보고 있어요.", ("observe",)),
        "ruler": ("아이가 자를 대고 잎의 높이를 재고 있어요.", ("observe",)),
        "observe": ("잎이 키트 위로 퍼져 있어요.", ("observe",)),
    }

    def state(self, description, activities):
        subject = "plant" if description.startswith("잎이") else "both"
        return history_state(HISTORY, record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                             photos=[photo(description, subject)], activities=activities)

    def test_no_past_link_or_day_count_or_must(self):
        for name, (description, activities) in self.CASES.items():
            with self.subTest(name=name):
                state = self.state(description, activities)
                request = graph.draft_request(state)
                facts, guide = request["facts"], request["guide"]
                self.assertIsNotNone(state["previous_observation"])  # 과거 기록은 충분하다
                self.assertFalse(PAST_FACTS & set(facts), facts)
                self.assertNotIn("심은 지 며칠째", facts)
                self.assertNotIn("지난 기록 뒤 일수", facts)
                self.assertNotIn("꼭 쓸 것", guide)
                self.assertFalse(any(unit.startswith("선택:") for unit in guide["쓸 수 있는 정보"]))
                self.assertFalse(NUMERIC_SPAN.search(json.dumps(facts, ensure_ascii=False)))
                self.assertFalse(guide["장면"].startswith("C"))
                self.assertEqual(graph.memory_report(state)["count"], 0)

    def test_sentence_ranges(self):
        plain = graph.draft_request(self.state(*self.CASES["observe"]))["guide"]
        # V2.2(2026-12-19): 단순한 장면의 하한은 1문장 그대로, 선택 마무리 칸으로 상한만 2(1문장 → 1~2문장)
        # 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 1문장
        self.assertEqual(plain["문장 수"], "1문장")
        child = graph.draft_request(self.state(*self.CASES["ruler"]))["guide"]
        # Phase 4: 아이 장면 2~3문장, "90~130자" 목표 없음. V2.1(2026-12-18 최종 후보): V2 분량(3~4문장)으로 돌아가되
        # 칸 수(아이 행동 2절·식물 모습 = 3칸)가 상한이라 3문장, 3문장 이상일 때만 90~130자 안팎을 권한다.
        # V2.2(2026-12-19): 필수 3칸은 그대로이고 선택 마무리 칸으로 상한만 4(3문장 → 3~4문장)
        # 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 3문장
        self.assertEqual(child["문장 수"], "3문장")
        self.assertEqual(child["길이"], "90~130자 안팎(근거가 모자라면 더 짧게)")
        # V2.2(2026-12-19): '짧게'를 뺐다(분량 목표 없음은 그대로)
        self.assertEqual(plain["길이"], "근거만큼(길이를 채우려고 늘이지 않음)")

    def test_draft_without_comparison_is_accepted_without_rewrite(self):
        state = self.state(*self.CASES["ruler"])
        draft = "{아이}가 자를 대고 잎의 높이를 재 봤어요.\n잎이 조명 절반까지 올라와 있어요."
        self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})


class NoPastAndAbsentChildTests(unittest.TestCase):
    def test_no_past_records(self):
        state = history_state([], record_date="2026-11-20", step="wait", base_step="wait", stage_reason="구멍이 비어 있어요",
                              photos=[photo("아이가 키트를 손가락으로 가리키고 있어요.")])
        facts = graph.draft_facts(state)
        self.assertEqual(set(facts), {"식물 이름"})
        guide = graph.draft_request(state)["guide"]
        self.assertIn("지난 모습과의 비교('지난번엔', '더 자라'): 견줄 근거가 없습니다", guide["쓰지 않을 것"])
        self.assertTrue(any(item.startswith("날짜와 기간") for item in guide["쓰지 않을 것"]))

    def test_child_absent_gets_no_child_and_no_activity_link(self):
        state = history_state(HISTORY, record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                              photos=[photo("잎이 키트 위로 퍼져 있어요.", "plant")])
        facts = graph.draft_facts(state)
        self.assertNotIn("재배 기억", facts)
        guide = graph.draft_request(state)["guide"]
        self.assertIn("아이의 행동이나 표정: 사진에 아이가 없습니다", guide["쓰지 않을 것"])
        self.assertEqual(guide["장면"], "A 성장 발견형")
        result = check(state, "잎이 키트 위로 퍼져 있어요.\n{아이}가 잎을 만졌어요.")
        self.assertEqual(result["draft_text"], "잎이 키트 위로 퍼져 있어요.")


class ExcludedRecordsTests(unittest.TestCase):
    """같은 날 기록·삭제 중 기록·다른 재배 기록은 처음 달성한 날에도 쓰지 않는다(Phase 3.1 보호 유지)."""

    def test_same_day_pending_delete_and_other_cultivation(self):
        # 다른 재배 기록은 저장 기록 조회(cultivation_id ==)에서 빠지고, 재배 기억 후보에서도 한 번 더 뺀다
        other = rec("2026-11-18", "wait", "다른 재배의 비어 있는 구멍이에요.", cid="other")
        self.assertEqual(graph.memory_candidates([other], {"record_date": "2026-11-21", "cultivation_id": CID}), [])
        records = [
            rec(PLANTED, "plant", EMPTY, source="date", delete_pending=True),
            rec("2026-11-21", "sprout", "같은 날 먼저 찍은 떡잎이에요."),
        ]
        state = history_state(records, record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
                              photos=[photo("아이가 떡잎을 가리키고 있어요.")])
        self.assertIsNone(state["previous_observation"])
        self.assertEqual(state["memory_records"], [])
        facts = graph.draft_facts(state)
        self.assertEqual(facts["처음 달성한 단계"], "처음 눈에 띈 싹")
        self.assertFalse(PAST_FACTS & set(facts))
        prompt, _ = render_prompt(graph.draft_request(state))
        for text in ("같은 날 먼저", "다른 재배", EMPTY):
            self.assertNotIn(text, prompt)


class MilestoneTests(unittest.TestCase):
    def test_first_sprout_links_planting_day_only_once_without_days(self):
        records = [planting(), rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.")]
        state = history_state(records, record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
                              photos=[photo("아이가 떡잎을 가리키고 있어요.")])
        facts = graph.draft_facts(state)
        self.assertEqual(facts["재배 기억"], f"심은 날: {EMPTY}")
        self.assertNotIn("지난 기록 모습", facts)
        self.assertNotIn("심은 지 며칠째", facts)
        self.assertFalse(NUMERIC_SPAN.search(json.dumps(facts, ensure_ascii=False)))
        guide = graph.draft_request(state)["guide"]
        # Phase 4: 아이 행동·식물 모습 + 선택 1 → 2~3문장. V2.1(2026-12-18 최종 후보): 처음 눈에 띈 모습 칸이 더해지고
        # V2 분량(3~4문장)으로 돌아간다. 심은 날 잇기는 여전히 선택이고 날 수는 없다
        self.assertEqual(guide["문장 수"], "3~4문장")
        self.assertEqual(guide["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertTrue(any(unit.startswith("선택: 지난 모습 하나") for unit in guide["쓸 수 있는 정보"]))
        self.assertFalse(NUMERIC_SPAN.search(json.dumps(guide, ensure_ascii=False).replace("'N일 전', 'N일 만에'", "")))

    def test_bud_then_first_bloom(self):
        bud = rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True)
        records = [rec("2026-11-02", "plant", EMPTY, source="date"), rec("2026-11-18", "leaf", "잎이 무성해요."), bud]
        state = history_state(records, kit_id="snapdragon_pink", planted="2026-11-02", record_date="2026-12-08", step="harvest",
                              base_step="harvest", stage_reason="분홍색 꽃이 피어 있어요",
                              photos=[photo("분홍색 꽃이 피어 있어요.", "plant")])
        report = graph.memory_report(state)
        self.assertEqual((report["kinds"], report["count"]), (["bud"], 1))
        facts = graph.draft_facts(state)
        self.assertIn("꽃봉오리가 보였을 때", facts["재배 기억"])
        # 지난 꽃봉오리와 잇는 문장(날 수 없음)은 다시 쓰지 않고 통과
        draft = "지난번에 보았던 꽃봉오리가 오늘은 분홍색 꽃으로 피어 있어요."
        self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})
        # 2026-12-20: 구경하는 말투 '~네요'는 같은 뜻의 '~어요'로 고친다(다시 쓰지 않음)
        self.assertEqual(check(state, draft.replace("있어요", "있네요"))["draft_text"], draft)
        # 날짜 말은 코드가 고치거나 지우지 않는다(Phase 4.2. 쓰지 않게 하는 일은 프롬프트·작성 안내). 다시 쓰기도 없다
        self.assertEqual(check(state, "7일 만에 분홍색 꽃이 피었어요."), {"draft_valid": True, "draft_text": "7일 만에 분홍색 꽃이 피었어요."})


class HarvestTests(unittest.TestCase):
    RECORDS = [planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-12-05", "leaf", LEAF)]

    def test_first_harvest_one_early_link_and_long_range(self):
        state = history_state(self.RECORDS, record_date="2026-12-12", step="harvest", base_step="leaf",
                              stage_reason="잎이 조명까지 자랐어요.", photos=[photo("아이가 가위로 잎을 자르고 있어요.")],
                              activities=("harvest_taste",), parent_context="저녁에 샐러드로 먹었어요")
        facts = graph.draft_facts(state)
        self.assertEqual(facts["처음 달성한 단계"], graph.FIRST_HARVEST_LABEL)
        self.assertTrue(facts["재배 기억"].startswith("심은 날:"))
        self.assertNotIn("지난 기록 모습", facts)
        self.assertEqual(graph.memory_report(state)["count"], 1)
        guide = graph.draft_request(state)["guide"]
        self.assertTrue(guide["장면"].startswith("E"))
        # Phase 4: 특별한 장면 3~4문장. V2.1(2026-12-18 최종 후보): 처음 수확은 V2처럼 4문장 목표(칸 5개라 그대로 4문장)
        self.assertEqual(guide["문장 수"], "4문장")
        self.assertEqual(guide["꼭 쓸 것"], [f"오늘 눈에 띈 모습이나 경험({graph.FIRST_HARVEST_LABEL}). 시점은 단정하지 않습니다."])

    def test_repeat_harvest_no_memory_short_range(self):
        records = self.RECORDS + [rec("2026-12-12", "harvest", "잎이 풍성해요.", activities=["harvest_taste"])]
        state = history_state(records, record_date="2026-12-15", step="harvest", base_step="harvest",
                              photos=[photo("아이가 잎을 따서 그릇에 담고 있어요.")], activities=("harvest_taste",))
        facts = graph.draft_facts(state)
        self.assertFalse(PAST_FACTS & set(facts))
        self.assertNotIn("처음 달성한 단계", facts)
        guide = graph.draft_request(state)["guide"]
        self.assertTrue(guide["장면"].startswith("E"))
        # Phase 4: 처음 수확이 아니면 보통 범위 2~3문장. V2.1(2026-12-18 최종 후보): V2처럼 3문장. 처음 수확이 아니므로 꼭 쓸 것은 없다
        self.assertEqual(guide["문장 수"], "3문장")
        self.assertNotIn("꼭 쓸 것", guide)

    def test_harvest_stage_without_harvest_action(self):
        # 수확 단계에 처음 들어선 날이지만 열매는 초록색이고 아무도 따지 않았다(장면 N4-05와 같은 꼴)
        records = [rec("2026-11-01", "plant", EMPTY, source="date"), rec("2026-11-23", "leaf", "잎이 무성해요.")]
        state = history_state(records, kit_id="cherry_tomato", planted="2026-11-01", record_date="2026-12-10", step="harvest",
                              base_step="leaf", stage_reason="초록색 열매가 여러 개 달려 있어요",
                              photos=[photo("아이가 초록색 열매를 손가락으로 가리키고 있어요.")])
        facts = graph.draft_facts(state)
        self.assertEqual(facts["처음 달성한 단계"], graph.FIRST_REACHED_LABELS["harvest"])
        self.assertNotIn("수확 시기", facts["처음 달성한 단계"])
        self.assertNotIn("재배 기억", facts)  # 첫 수확 기억 없음
        guide = graph.draft_request(state)["guide"]
        self.assertFalse(guide["장면"].startswith("E"))  # 수확 회상형이 아니다
        self.assertTrue(any(item.startswith("수확했다·땄다·맛봤다는 말과 수확 권유") for item in guide["쓰지 않을 것"]))
        result = check(state, "{아이}가 초록색 열매를 손가락으로 가리켰어요.\n이제 곧 수확해도 될 것 같아요.")
        self.assertEqual(result, {"draft_valid": True, "draft_text": "{아이}가 초록색 열매를 손가락으로 가리켰어요."})
        # 보호자 메모에 수확 이야기가 있으면 그 줄을 지우지 않는다
        memo = {**state, "parent_context": "다음 주에 수확하기로 했어요"}
        self.assertIn("수확", check(memo, "{아이}가 초록색 열매를 손가락으로 가리켰어요.\n다음 주에 수확하기로 했어요.")["draft_text"])


class ToolAndPersonTests(unittest.TestCase):
    def test_tool_held_is_not_tool_used(self):
        state = history_state(HISTORY, record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                              photos=[photo("아이가 물뿌리개를 들고 서 있어요.")])
        first = check(state, "{아이}가 물뿌리개로 물을 줬어요.")
        self.assertEqual(graph.draft_retry_reason(first["draft_feedback"]), "unsupported_detail")
        self.assertEqual(graph._child_action_codes(["아이가 돋보기를 들고 있어요."]), [])

    def test_other_person_action_is_not_child_action(self):
        state = history_state(HISTORY, record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                              photos=[photo("다른 사람의 손이 물을 붓고 아이는 옆에서 지켜보고 있어요.")])
        guide = graph.draft_request(state)["guide"]
        self.assertTrue(any(unit.startswith("다른 사람의 행동") for unit in guide["쓸 수 있는 정보"]))
        self.assertFalse(any(unit.startswith("아이의 행동") for unit in guide["쓸 수 있는 정보"]))


class RedraftConsistencyTests(unittest.TestCase):
    """첫 초안과 [다시 쓰기]가 같은 사실값·작성 안내를 받는다."""

    def assert_same(self, first, step_done_at):
        redraft = as_redraft(first, step_done_at)
        self.assertEqual(graph.draft_facts(redraft), graph.draft_facts(first))
        self.assertEqual(graph.draft_request(redraft)["guide"], graph.draft_request(first)["guide"])
        self.assertEqual(graph.memory_report(redraft), graph.memory_report(first))

    def test_first_sprout(self):
        records = [planting(), rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.")]
        first = history_state(records, record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
                              photos=[photo("아이가 떡잎을 가리키고 있어요.")])
        self.assert_same(first, {"wait": "2026-11-17"})

    def test_first_harvest_and_green_fruit(self):
        first = history_state(HarvestTests.RECORDS, record_date="2026-12-12", step="harvest", base_step="leaf",
                              stage_reason="잎이 조명까지 자랐어요.", photos=[photo("아이가 가위로 잎을 자르고 있어요.")],
                              activities=("harvest_taste",))
        self.assert_same(first, {"sprout": "2026-11-21", "leaf": "2026-12-05"})
        green = history_state([rec("2026-11-01", "plant", EMPTY, source="date"), rec("2026-11-23", "leaf", "잎이 무성해요.")],
                              kit_id="cherry_tomato", planted="2026-11-01", record_date="2026-12-10", step="harvest", base_step="leaf",
                              stage_reason="초록색 열매가 여러 개 달려 있어요", photos=[photo("초록색 열매가 달려 있어요.", "plant")])
        self.assert_same(green, {"leaf": "2026-11-23"})


class NormalizationTests(unittest.TestCase):
    """유형 1(코드로 고침, Gemini를 다시 부르지 않음): 근거 없는 '처음'. 날짜·기간은 고치지 않는다.

    기대값 변경: Phase 4는 기간 말을 지우거나 "지난번"으로 바꿨고("3일 동안의 변화" → "의 변화", "3일 만에 본 잎은" →
    "본 잎은"), Phase 4.1은 심은 날·기록 날짜로 숫자를 고치고 일이 일어난 때를 단정하는 부사어만 지웠다.
    Phase 4.2는 날짜를 쓰지 않게 하는 일을 사실값(날 수 없음)·프롬프트·작성 안내에 맡기고, 초안의 날짜 말은 그대로 둔다."""

    # 29일째(심은 날 11/12), 직전 관찰 12/05(5일 전). 첫 잎 날이라 사실값 "지난 기록 모습"이 그 관찰을 가리킨다
    def state(self, **extra):
        values = dict(record_date="2026-12-10", step="leaf", base_step="sprout", stage_reason=LEAF,
                      photos=[photo("본잎이 났어요.", "plant")], previous="2026-12-05",
                      observation={"record_date": "2026-12-05", "stage_reason": SPROUT})
        values.update(extra)
        return make_state(**values)

    DATE_DRAFTS = (
        # Phase 4.1 독립 리뷰 반례(Phase 4는 "의 변화가 보여요."·"본 잎은 커졌어요."로 깨뜨렸다)
        "3일 동안의 변화가 보여요.", "3일 만에 본 잎은 커졌어요.", "열흘 전부터 잎이 자랐어요.",
        "5일 전에는 떡잎만 있었는데 오늘은 본잎이 났어요.", "6일 만에 보니 잎이 늘었어요.", "3일 만에 싹이 났어요.",
        "7일 만에, 본잎이 났어요.", "한 달 전부터 키웠어요.", "며칠 사이에 잎이 늘었어요.",
        "심은 지 13일째예요.", "비타민을 심은 지 29일째가 되니 본잎이 났어요.", "본잎이 났어요.\n오늘이 13일째예요.",
    )

    def test_date_expressions_are_left_as_written(self):
        state = self.state()
        self.assertIn("지난 기록 모습", graph.draft_facts(state))
        self.assertFalse(NUMERIC_SPAN.search(json.dumps(graph.draft_facts(state), ensure_ascii=False)))
        for draft in self.DATE_DRAFTS:
            for attempt in (1, 3):
                with self.subTest(draft=draft, attempt=attempt):
                    self.assertEqual(check(state, draft, attempt), {"draft_valid": True, "draft_text": draft})
        # 보호자 메모의 날짜·기간도 그대로다
        memo = self.state(parent_context="일주일 만에 집에 왔어요")
        self.assertEqual(graph.normalize_draft("일주일 만에 집에 와서 봤어요.", memo), "일주일 만에 집에 와서 봤어요.")
        free = self.state(mode="free")
        self.assertEqual(graph.normalize_draft("3일 전에는 잎이 작았어요.", free), "3일 전에는 잎이 작았어요.")

    def test_date_rule_is_in_prompt_and_guide(self):
        # 날짜는 입력에서 막는다: 사실값에 날 수가 없고, 작성 안내와 프롬프트가 날짜·기록 이야기를 쓰지 말라고 한다
        for state in (self.state(), make_state(photos=[photo("아이가 씨앗 키트를 넣고 있어요.")])):
            avoid = graph.draft_request(state)["guide"]["쓰지 않을 것"]
            self.assertTrue(any(item.startswith("날짜와 기간") and "이전 기록에서는" in item for item in avoid))
            # V2.1(2026-12-18 최종 후보): 템플릿에서 기록 이야기 예시 문구를 뺐다. 같은 금지는 작성 안내로 프롬프트에 그대로 들어간다
            prompt, _ = render_prompt(graph.draft_request(state))
            self.assertIn("이전 기록에서는", prompt)
            self.assertIn("지난 기록과 비교하면", prompt)
        template = (graph.Path(graph.__file__).resolve().parent / "prompts" / "write_draft.txt").read_text(encoding="utf-8")
        for phrase in ("N일 전", "N일 만에", "심은 지 N일째", "보호자 메모에 적힌 날짜·기간은 그대로"):
            self.assertIn(phrase, template)

    def test_first_word_needs_record_evidence(self):
        ordinary = make_state(record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                              photos=[photo("아이가 잎을 만지고 있어요.")])
        self.assertEqual(check(ordinary, "{아이}가 처음으로 잎을 만졌어요.")["draft_text"], "{아이}가 잎을 만졌어요.")
        first_leaf = make_state(record_date="2026-12-10", step="leaf", base_step="sprout", stage_reason=LEAF,
                                photos=[photo("아이가 잎을 만지고 있어요.")])
        self.assertEqual(check(first_leaf, "오늘 처음으로 본잎을 발견했어요.")["draft_text"], "오늘 처음으로 본잎을 발견했어요.")
        # 문장 단위로 본다: 그 일(잎)이 같은 문장에 있으면 다른 행동에 붙은 '처음으로'도 남는다(잔여 위험, 보고서 10·11)
        self.assertEqual(check(first_leaf, "{아이}가 처음으로 잎을 만졌어요.")["draft_text"], "{아이}가 처음으로 잎을 만졌어요.")
        watering = make_state(record_date="2026-12-10", step="leaf", base_step="sprout", stage_reason=LEAF,
                              photos=[photo("아이가 물뿌리개로 키트에 물을 붓고 있어요.")], activities=("water_nutrient",))
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 물을 줬어요.", watering), "{아이}가 물을 줬어요.")
        # 심은 날과 보호자 메모의 '처음'은 그대로 둔다
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 씨앗 키트를 넣었어요.", make_state(photos=[photo("아이가 씨앗 키트를 넣고 있어요.")])),
                         "{아이}가 처음으로 씨앗 키트를 넣었어요.")
        memo = make_state(record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                          photos=[photo("아이가 물뿌리개로 키트에 물을 붓고 있어요.")], parent_context="처음으로 혼자 물을 줬어요")
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 물을 줬어요.", memo), "{아이}가 처음으로 물을 줬어요.")

    def test_first_without_record_evidence_phase42(self):
        # Phase 4.1 독립 리뷰: 근거 없는 '처음'이 남던 경우
        # (1) 수확 단계에 처음 들어선 날이지만 수확 근거가 없다(초록 열매, N4-05 꼴): 수확·맛보기의 '처음'은 지우고 열매는 둔다
        green = history_state([rec("2026-11-01", "plant", EMPTY, source="date"), rec("2026-11-23", "leaf", "잎이 무성해요.")],
                              kit_id="cherry_tomato", planted="2026-11-01", record_date="2026-12-10", step="harvest", base_step="leaf",
                              stage_reason="초록색 열매가 여러 개 달려 있어요", photos=[photo("아이가 초록색 열매를 가리키고 있어요.")])
        self.assertEqual(graph.draft_facts(green)["처음 달성한 단계"], graph.FIRST_REACHED_LABELS["harvest"])
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 토마토를 맛봤어요.", green), "{아이}가 토마토를 맛봤어요.")
        self.assertEqual(graph.normalize_draft("처음으로 초록색 열매가 보였어요.", green), "처음으로 초록색 열매가 보였어요.")
        # (2) 심은 날: 심기·씨앗만. 다른 행동이 아이에게 처음인지는 모른다
        planting_day = make_state(photos=[photo("아이가 물뿌리개로 키트에 물을 붓고 있어요.")])
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 물을 부었어요.", planting_day), "{아이}가 물을 부었어요.")
        # (3) '첫'·'처음'(으로 없이)도 같다. '첫 번째'·'처음엔'은 건드리지 않는다
        repeat = history_state(HarvestTests.RECORDS + [rec("2026-12-12", "harvest", "잎이 풍성해요.", activities=["harvest_taste"])],
                               record_date="2026-12-15", step="harvest", base_step="harvest",
                               photos=[photo("아이가 잎을 따서 그릇에 담고 있어요.")], activities=("harvest_taste",))
        self.assertEqual(graph.normalize_draft("오늘 첫 수확을 했어요.", repeat), "오늘 수확을 했어요.")
        self.assertEqual(graph.normalize_draft("{아이}가 처음 맛봤어요.", repeat), "{아이}가 맛봤어요.")
        for kept in ("첫 번째 잎을 땄어요.", "처음엔 떡잎뿐이었어요."):
            with self.subTest(kept=kept):
                self.assertEqual(graph.normalize_draft(kept, repeat), kept)
        # (4) 첫 꽃 날의 '처음'은 핀 꽃에만. 꽃봉오리를 살핀 일은 아니다
        bud = rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True)
        bloom = history_state([planting(), bud], kit_id="snapdragon_pink", planted=PLANTED, record_date="2026-12-08",
                              step="harvest", base_step="harvest", stage_reason="꽃대가 보여요",
                              photos=[photo("분홍색 꽃이 피어 있어요.", "plant")])
        self.assertTrue(graph._first_bloom_today(bloom))
        self.assertEqual(graph.normalize_draft("처음으로 꽃봉오리 옆을 봤어요.", bloom), "꽃봉오리 옆을 봤어요.")

    def test_memory_alone_does_not_allow_first(self):
        # 재배 기억(꽃봉오리 기록)이 있는 첫 꽃 날: 꽃에 붙은 '처음으로'만 남고 다른 행동의 '처음으로'는 지운다
        bud = rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True)
        state = history_state([planting(), bud], kit_id="snapdragon_pink", planted=PLANTED, record_date="2026-12-08",
                              step="harvest", base_step="harvest", stage_reason="꽃대가 보여요",
                              photos=[photo("아이가 돋보기로 분홍색 꽃을 들여다보고 있어요. 분홍색 꽃이 피어 있어요.")])
        self.assertIn("재배 기억", graph.draft_facts(state))
        self.assertEqual(graph.normalize_draft("처음으로 분홍색 꽃이 피어 있어요.", state), "처음으로 분홍색 꽃이 피어 있어요.")
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 돋보기를 들었어요.", state), "{아이}가 돋보기를 들었어요.")
        # 같은 활동을 한 기록(activity)만 있는 날에는 '처음'의 근거가 없다(오히려 처음이 아니다)
        activity_day = history_state(HISTORY, record_date="2026-12-10", step="leaf", base_step="leaf", stage_reason=LEAF,
                                     photos=[photo("아이가 물뿌리개로 키트에 물을 붓고 있어요.")], activities=("water_nutrient",))
        self.assertEqual(graph.normalize_draft("{아이}가 처음으로 물을 줬어요.", activity_day), "{아이}가 물을 줬어요.")

    def test_planting_day_keeps_planting_day(self):
        state = make_state(photos=[photo("아이가 씨앗 키트를 넣고 있어요.")])
        draft = "심은 날, {아이}가 씨앗 키트를 넣었어요."
        self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})
        self.assertEqual(check(state, "오늘은 비타민을 심은 지 0일째예요.")["draft_text"], "오늘은 비타민을 심은 날이에요.")
        self.assertEqual(graph.normalize_draft("오늘은 1일째예요.", state), "오늘은 심은 날이에요.")


class BloomEvidenceTests(unittest.TestCase):
    """꽃이 핀 근거(Phase 4.1). 재배 기억·처음 달성 표현·작성 안내·check_draft가 같은 근거(일기에 넘기는 글)로 판단한다."""

    PHRASES = {
        "분홍색 꽃을 피운 상태로 자라 있어요": True,
        "꽃이 피어 있어요": True,
        "꽃이 피었어요": True,
        "꽃잎이 펼쳐져 있어요": True,
        "꽃이 피기 시작했어요": True,
        "꽃봉오리만 있어요": False,
        "아직 피지 않았어요": False,
        "꽃봉오리가 아직 피어 있지 않아요": False,
        "곧 피어날 것 같아요": False,
        "꽃이 피어날 것 같아요": False,
        "꽃이 피기를 기다리고 있어요": False,
        "개화 직전이에요": False,
        "활짝 웃고 있어요": False,
        "아이가 활짝 웃으며 꽃봉오리를 가리키고 있어요": False,
        # Phase 4.1 독립 리뷰: '살피다'의 "폈·피었"은 개화가 아니다
        "아이가 돋보기로 꽃봉오리를 살폈어요": False,
        "꽃봉오리를 살피었어요": False,
    }

    def test_looking_is_not_bloom_claim(self):
        for line in ("{아이}가 꽃봉오리를 살폈어요.", "처음으로 꽃봉오리를 살폈어요.", "꽃잎을 살피었어요."):
            with self.subTest(line=line):
                self.assertIsNone(graph.BLOOM_CLAIM.search(line))
                self.assertIsNone(graph.FIRST_BLOOM_CLAIM.search(line))
        for line in ("꽃이 활짝 폈어요.", "꽃피었어요.", "분홍색 꽃을 피웠어요."):
            with self.subTest(line=line):
                self.assertIsNotNone(graph.BLOOM_CLAIM.search(line))
        # 꽃봉오리 날: 살펴본 줄은 개화로 다시 쓰게 하지 않는다(보기만 한 줄이라 빼고, 다른 동작이 있으면 남긴다)
        state = self.flower_day("아이가 꽃봉오리를 손가락으로 가리키고 있어요. 꽃봉오리가 맺혀 있어요.")
        result = check(state, "꽃봉오리가 맺혀 있어요.\n{아이}가 꽃봉오리를 살폈어요.")
        self.assertEqual(result, {"draft_valid": True, "draft_text": "꽃봉오리가 맺혀 있어요."})
        pointing = "꽃봉오리가 맺혀 있어요.\n{아이}가 손가락으로 꽃봉오리를 가리키며 살폈어요."
        self.assertEqual(check(state, pointing), {"draft_valid": True, "draft_text": pointing})

    def test_phrases(self):
        for text, expected in self.PHRASES.items():
            with self.subTest(text=text):
                self.assertEqual(graph._bloom_seen([text]), expected)

    BUD = rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True)

    def flower_day(self, description, stage_reason="꽃대가 올라와 있어요", **extra):
        # 꽃 키트의 수확 단계 보통 날(N3-05 꼴): 단계 근거는 일기에 넘기지 않는다(_sends_stage_reason)
        return history_state([planting(), self.BUD], kit_id="snapdragon_pink", planted=PLANTED, record_date="2026-12-08",
                             step="harvest", base_step="harvest", stage_reason=stage_reason,
                             photos=[photo(description, "plant")], **extra)

    def test_n3_05_shape_is_consistent(self):
        # 실제 N3-05 분석 꼴: "~꽃을 피운 상태로 자라 있어요". 예전에는 기억은 첫 꽃으로 잇고 안내는 '피었다는 말 금지'였다
        state = self.flower_day("틔운 미니 기기 안의 금어초들이 꽃대를 올리고 분홍색 꽃을 피운 상태로 자라 있어요.")
        request = graph.draft_request(state)
        self.assertNotIn("stage_reason", request["analysis"])
        self.assertEqual(graph.memory_report(state)["kinds"], ["bud"])
        self.assertFalse(any("꽃이 피었다는 말" in item for item in request["guide"]["쓰지 않을 것"]))
        draft = "분홍색 꽃이 활짝 피어 있어요."
        self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})
        self.assertTrue(graph._first_bloom_today(state))
        # 같은 근거로 [다시 쓰기]
        redraft = as_redraft(state, {"sprout": "2026-11-20", "leaf": "2026-11-26", "harvest": "2026-12-01"})
        self.assertEqual(graph.draft_facts(redraft), graph.draft_facts(state))
        self.assertEqual(graph.draft_request(redraft)["guide"]["쓰지 않을 것"], request["guide"]["쓰지 않을 것"])

    def test_bloom_only_in_unsent_stage_reason_is_not_used(self):
        # 넘기지 않는 단계 근거에만 핀 꽃이 있으면 기억·안내·검사가 모두 '피지 않음'으로 맞춘다(불확실하면 단정하지 않는다)
        state = self.flower_day("꽃봉오리가 여러 개 맺혀 있어요.", stage_reason="분홍색 꽃이 피었어요")
        request = graph.draft_request(state)
        self.assertEqual(graph.memory_report(state)["kinds"], [])
        self.assertTrue(any("꽃이 피었다는 말" in item for item in request["guide"]["쓰지 않을 것"]))
        result = check(state, "분홍색 꽃이 피었어요.")
        self.assertFalse(result["draft_valid"])
        self.assertIn("꽃이 핀 모습", result["draft_feedback"])

    def test_future_or_waiting_is_not_bloom(self):
        for description in ("꽃봉오리가 곧 피어날 것 같아요.", "개화 직전의 꽃봉오리가 보여요.", "꽃이 피기를 기다리고 있어요."):
            with self.subTest(description=description):
                state = self.flower_day(description)
                self.assertEqual(graph.memory_report(state)["kinds"], [])
                self.assertFalse(check(state, "꽃이 피었어요.")["draft_valid"])

    def test_past_bud_record_alone_does_not_allow_bloom_today(self):
        # 지난 꽃봉오리 기록(재배 기억)이 있어도 오늘 근거에 핀 꽃이 없으면 지난 일을 말하는 줄이라도 개화를 인정하지 않는다
        state = self.flower_day("꽃봉오리가 맺혀 있어요.")
        state["memory_records"] = [*state["memory_records"], {**state["memory_records"][-1], "look": "꽃봉오리가 곧 피어날 것 같아요"}]
        self.assertFalse(check(state, "지난번 꽃봉오리가 오늘은 피었어요.")["draft_valid"])

    def test_parent_memo_is_trusted(self):
        state = self.flower_day("꽃봉오리가 맺혀 있어요.", parent_context="저녁에 보니 꽃이 피었어요")
        self.assertEqual(check(state, "꽃이 피었어요.")["draft_valid"], True)


class PromptPrivacyAndShapeTests(unittest.TestCase):
    def test_prompt_has_no_names_paths_or_day_numbers(self):
        user = {"call_name": "하린이", "child_name": "김하린"}
        records = [planting(), rec("2026-11-17", "wait", "하린이 키트가 비어 있어요."),
                   rec("2026-11-19", "wait", "아직 구멍이 비어 있어요.")]
        state = history_state(records, record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
                              photos=[photo("아이가 떡잎을 가리키고 있어요.")], user=user,
                              parent_context="김하린이 좋아했어요")
        request = graph.draft_request(state)
        prompt, _ = render_prompt(request)
        for text in ("하린", "users/", ".jpg"):
            self.assertNotIn(text, prompt)
        facts_and_guide = json.dumps([request["facts"], request["guide"]], ensure_ascii=False)
        self.assertFalse(NUMERIC_SPAN.search(facts_and_guide.replace("'N일 전', 'N일 만에'", "")))
        # V2.1(2026-12-18 최종 후보): 처음 눈에 띈 날은 "꼭 쓸 것"(처음 달성 값 하나)과 V2 길이 안내(90~130자)가 돌아온다.
        # 이름·경로·날 수가 없는지는 위에서 그대로 본다
        self.assertEqual(request["guide"]["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertEqual(request["guide"]["길이"], "90~130자 안팎(근거가 모자라면 더 짧게)")
        self.assertNotIn("일 전 기록:", prompt)

    def test_template_did_not_grow(self):
        template = (graph.Path(graph.__file__).resolve().parent / "prompts" / "write_draft.txt").read_text(encoding="utf-8")
        self.assertLess(len(template), 3587)  # Phase 3.2 템플릿 길이
        # V2.1(2026-12-18 최종 후보): 작성 안내에 "꼭 쓸 것"이 다시 생겨 템플릿이 한 번 가리킨다(빠뜨리지 말라는 규칙 한 줄)
        self.assertEqual(template.count("꼭 쓸 것"), 1)
        self.assertNotIn("한 문장으로 잇습니다", template)


if __name__ == "__main__":
    unittest.main()
