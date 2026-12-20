"""V2.2 일기 문체 회귀 테스트 (research/diary-v2/14-v22-diary-style.md).

Gemini는 부르지 않는다. 사진 설명과 초안은 모두 규칙을 확인하려고 사람이 쓴 모의 값이다.
청치마상추 키트 설치 장면(KitInstallSceneTests)은 실제 운영 사례를 본뜬 **합성 fixture**다. 실제 분석 원본은 쓰지 않았다.
"""
import unittest

from agent import graph
from tests.test_draft_quality import check, make_state, photo, render_prompt
from tests.test_redraft_history_failure import HARVESTED_BEFORE, harvest_redraft

EMPTY_KIT = "씨앗 키트의 모든 구멍이 비어 있고 싹이 보이지 않아요."


def guide(state):
    return graph.draft_request(state)["guide"]


def units(state):
    return guide(state)["쓸 수 있는 정보"]


def has_unit(state, prefix):
    return any(unit.startswith(prefix) for unit in units(state))


def leaf_day(*photos, **kwargs):
    kwargs.setdefault("stage_reason", "본잎이 여러 장 올라왔어요")
    return make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=list(photos), **kwargs)


class KitInstallSceneTests(unittest.TestCase):
    """합성 fixture: 청치마상추 씨앗 키트를 기기에 넣는 날(웃는 아이, 싹 없음). 운영에서 2문장 초안이 나온 장면을 본떴다."""

    DESCRIPTION = "아이가 웃으며 두 손으로 청치마상추 씨앗 키트를 틔운 미니 기기에 넣고 있어요."

    def state(self, description=DESCRIPTION, **kwargs):
        kwargs.setdefault("record_date", "2026-12-03")  # 심은 날(12/1) 뒤의 싹 기다리기 날: 처음 달성한 단계 아님
        kwargs.setdefault("step", "wait")
        kwargs.setdefault("base_step", "wait")
        return make_state(kit_id="cheongchima_lettuce", planted="2026-12-01",
                          stage_reason=EMPTY_KIT, activities=("plant",), photos=[photo(description)], **kwargs)

    def test_guide_allows_four_with_optional_smile_and_closing(self):
        # 재배 시작 장면(2026-12-19): 앞선 기록이 없는 설치 장면은 재배 시작 안내를 쓴다(test_kit_start_scene.py).
        # 여기서는 앞선 기록이 있는 같은 사진(키트 다시 넣기 → V2.2 안내 그대로)으로 V2.2 칸 규칙을 본다
        result = guide(self.state(previous="2026-12-02"))
        # V2.1은 아이 행동·식물 모습 2칸이라 "2문장"이었다(14-v22 보고서 8절).
        # 독립 리뷰 뒤: 표정은 선택 칸이라 하한은 필수 2칸 그대로, 상한만 4(첫 후보는 표정을 필수 칸으로 세어 3~4문장)
        # 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있고, 표정은 행동 문장에 붙여 문장 칸으로 세지 않아 2문장
        self.assertEqual((result["장면"][0], result["문장 수"]), ("B", "2문장"))
        self.assertTrue(any(unit.startswith("선택: 아이의 표정(웃는 얼굴") for unit in result["쓸 수 있는 정보"]))
        self.assertFalse(any(unit.startswith("선택 마무리:") for unit in result["쓸 수 있는 정보"]))
        plant_unit = next(unit for unit in result["쓸 수 있는 정보"] if unit.startswith("오늘 식물 모습"))
        self.assertIn("stage_reason 문장을 그대로 옮기지 않음", plant_unit)
        self.assertFalse(any("표정" in item for item in result["쓰지 않을 것"]))

    def test_smile_kept_and_unsupported_adult_softened(self):
        draft = "{아이}가 웃으면서 어른과 함께 청치마상추 씨앗 키트를 기기에 넣었어요.\n아직 새싹은 보이지 않아요."
        self.assertEqual(check(self.state(), draft)["draft_text"],
                         "{아이}가 웃으면서 부모님과 함께 청치마상추 씨앗 키트를 기기에 넣었어요.\n아직 새싹은 보이지 않아요.")  # 2026-12-20
        adult = self.state(description="아이가 어른과 함께 청치마상추 씨앗 키트를 기기에 넣고 있어요.")
        kept = "{아이}가 어른과 함께 청치마상추 씨앗 키트를 기기에 넣었어요."
        # 설명에 '어른'이 있으면 지우지 않고, 2026-12-20부터 일기에서는 '부모님'으로 쓴다
        self.assertEqual(check(adult, kept)["draft_text"], "{아이}가 부모님과 함께 청치마상추 씨앗 키트를 기기에 넣었어요.")

    def test_without_smile_evidence_no_expression(self):
        plain = self.state(description="아이가 청치마상추 씨앗 키트를 틔운 미니 기기에 넣고 있어요.", previous="2026-12-02")
        result = guide(plain)
        self.assertEqual(result["문장 수"], "2문장")  # 표정 칸이 없고 보통 날이라 마무리 칸도 없다(2026-12-20)
        self.assertTrue(any("아이의 표정" in item for item in result["쓰지 않을 것"]))
        draft = "{아이}가 웃으면서 청치마상추 씨앗 키트를 기기에 넣었어요.\n키트를 내려다보는 {아이}의 얼굴에 미소가 번졌어요."
        self.assertEqual(check(plain, draft)["draft_text"], "{아이}가 청치마상추 씨앗 키트를 기기에 넣었어요.")

    def test_planting_day_keeps_next_event_as_closing(self):
        planting = self.state(record_date="2026-12-01", step="plant", base_step="plant")
        result = guide(planting)
        # 재배 시작 장면(2026-12-19): 심은 날 아이가 키트를 넣으면 "다음에 올 일"은 마무리 한 문장에 함께 쓴다(마무리는 하나만)
        self.assertEqual(result["문장 수"], "3문장")
        closings = [unit for unit in result["쓸 수 있는 정보"] if unit.startswith(("마무리:", "선택 마무리:", "다음에 올 일"))]
        self.assertEqual(len(closings), 1)
        self.assertIn("다음에 올 일", closings[0])


class LookOnlyTests(unittest.TestCase):
    """아이가 식물을 살펴보기만 하는 경우(개발 12장면 A01·A07)."""

    LOOK = "아이가 딜을 살펴보고 있어요."

    def test_grounded_look_line_is_kept(self):
        state = leaf_day(photo(self.LOOK))
        self.assertTrue(has_unit(state, "아이가 보는 모습"))
        self.assertFalse(any("보기만 한 문장" in item for item in guide(state)["쓰지 않을 것"]))
        draft = "{아이}가 딜 잎을 가까이 살펴봤어요.\n본잎이 여러 장 펼쳐져 있어요."
        self.assertEqual(check(state, draft)["draft_text"], draft)

    def test_different_look_verb_or_generic_phrase_is_dropped(self):
        state = leaf_day(photo(self.LOOK))
        # 설명은 '살펴보고'인데 '바라봤어요'(다른 갈래)는 지금처럼 뺀다
        self.assertEqual(check(state, "본잎이 여러 장 펼쳐져 있어요.\n{아이}가 잎을 가만히 바라봤어요.")["draft_text"],
                         "본잎이 여러 장 펼쳐져 있어요.")
        # 금지 표현("식물을 살펴봤어요")이 든 줄은 다시 쓰게 하지 않고 뺀다(Gemini 재호출 없음)
        self.assertEqual(check(state, "본잎이 여러 장 펼쳐져 있어요.\n{아이}가 식물을 살펴봤어요."),
                         {"draft_valid": True, "draft_text": "본잎이 여러 장 펼쳐져 있어요."})

    def test_look_only_line_still_dropped_when_child_did_something_else(self):
        state = leaf_day(photo("아이가 딜을 살펴보고 있으며 손으로 잎을 만지고 있어요."))
        self.assertFalse(has_unit(state, "아이가 보는 모습"))
        draft = "{아이}가 손으로 딜 잎을 만졌어요.\n{아이}가 딜을 살펴봤어요."
        self.assertEqual(check(state, draft)["draft_text"], "{아이}가 손으로 딜 잎을 만졌어요.")

    def test_plant_only_photo_drops_child_look(self):
        state = leaf_day(photo("딜 잎이 키트 위로 뻗어 있어요.", "plant"))
        self.assertEqual(check(state, "딜 잎이 길게 뻗어 있어요.\n{아이}가 딜을 살펴봤어요.")["draft_text"], "딜 잎이 길게 뻗어 있어요.")


class SmileGuideTests(unittest.TestCase):
    """웃는 표정이 분석에 있는 경우와 없는 경우(개발 12장면 B08). 체크 쪽은 test_growth_state에 있다."""

    def test_smile_unit_only_with_evidence(self):
        smiling = leaf_day(photo("아이가 웃으며 잎을 가리키고 있어요."))
        self.assertTrue(has_unit(smiling, "선택: 아이의 표정"))
        joy = leaf_day(photo("아이가 잎을 가리키고 있어요.", child_emotion="joy"))
        self.assertTrue(has_unit(joy, "선택: 아이의 표정"))
        neutral = leaf_day(photo("아이가 잎을 가리키고 있어요.", child_emotion="neutral"))
        self.assertFalse(has_unit(neutral, "선택: 아이의 표정"))
        self.assertTrue(any("아이의 표정" in item for item in guide(neutral)["쓰지 않을 것"]))

    def test_feelings_are_still_dropped_with_smile(self):
        state = leaf_day(photo("아이가 웃으며 잎을 가리키고 있어요."))
        self.assertEqual(check(state, "{아이}가 행복하게 웃으며 잎을 가리켰어요.")["draft_text"], "{아이}가 웃으며 잎을 가리켰어요.")
        draft = "{아이}가 웃으며 잎을 가리켰어요.\n그 모습이 무척 대견해요."
        self.assertEqual(check(state, draft)["draft_text"], "{아이}가 웃으며 잎을 가리켰어요.")


class ReviewCounterexampleTests(unittest.TestCase):
    """V2.2 독립 리뷰 반례(2026-12-19). 수정 전 V2.2 후보에서 모두 재현했다."""

    MEASURE = "아이가 자로 잎의 길이를 재고 있어요."

    def test_smile_evidence_counterexamples(self):
        for description in ("아이가 고개를 갸웃하며 잎을 살펴보고 있어요.", "아이가 웃지 않고 자로 잎의 길이를 재고 있어요.",
                            "엄마가 웃으며 아이가 자로 잎의 길이를 재고 있어요.", "아이가 안 웃고 자로 잎의 길이를 재고 있어요."):
            with self.subTest(description=description):
                self.assertIsNone(graph._child_expression(leaf_day(photo(description))["analysis"]))
        for description in ("아이가 웃으며 잎을 가리키고 있어요.", "아이가 활짝 웃으며 꽃을 가리키고 있어요.",
                            "아이의 손이 잎을 만지고 있고 아이가 웃고 있어요."):
            with self.subTest(description=description):
                self.assertEqual(graph._child_expression(leaf_day(photo(description))["analysis"]), "smile")

    def test_memo_smile_follows_the_same_rules(self):
        analysis = leaf_day(photo("아이가 잎을 가리키고 있어요."))["analysis"]
        self.assertIsNone(graph._child_expression(analysis, "{아이}는 웃지 않았어요"))
        self.assertIsNone(graph._child_expression(analysis, "엄마가 웃었어요"))
        self.assertEqual(graph._child_expression(analysis, "{아이}가 계속 웃었어요"), "smile")
        self.assertEqual(graph._child_expression(analysis, "물 주면서 계속 웃었어요"), "smile")  # 주어 없는 메모는 아이로 본다

    def test_child_emotion_only_when_no_other_person(self):
        joy_alone = leaf_day(photo("아이가 잎을 가리키고 있어요.", child_emotion="joy"))
        self.assertEqual(graph._child_expression(joy_alone["analysis"]), "smile")
        # Cloud Vision은 어느 얼굴의 기쁨인지 모른다. 다른 사람이 함께 찍힌 사진의 joy는 아이 근거로 쓰지 않는다
        joy_with_other = leaf_day(photo("아이가 잎을 가리키고 있고 다른 사람의 손이 물을 붓고 있어요.", child_emotion="joy"))
        self.assertIsNone(graph._child_expression(joy_with_other["analysis"]))

    def test_surprise_is_not_smile(self):
        state = leaf_day(photo("아이가 놀란 얼굴로 새싹을 가리키고 있어요.", child_emotion="surprise"))
        result = guide(state)
        self.assertTrue(any(unit.startswith("선택: 아이의 표정(놀란 얼굴") for unit in result["쓸 수 있는 정보"]))
        self.assertTrue(any("'웃으며'·'미소'" in item for item in result["쓰지 않을 것"]))
        self.assertEqual(check(state, "{아이}가 웃으며 새싹을 가리켰어요.")["draft_text"], "{아이}가 새싹을 가리켰어요.")

    def test_unsupported_smile_modifier_keeps_the_action(self):
        state = leaf_day(photo(self.MEASURE))
        for modifier in ("미소를 지으며 ", "웃으며 ", "웃는 얼굴로 ", "활짝 웃으며 ", "환하게 웃으면서 "):
            with self.subTest(modifier=modifier):
                draft = "{아이}가 " + modifier + "자로 잎의 길이를 쟀어요.\n본잎이 여러 장 나왔어요."
                self.assertEqual(check(state, draft), {"draft_valid": True,
                                                       "draft_text": "{아이}가 자로 잎의 길이를 쟀어요.\n본잎이 여러 장 나왔어요."})

    def test_unsupported_smile_only_lines_are_dropped(self):
        state = leaf_day(photo(self.MEASURE))
        for line in ("{아이}가 활짝 웃어요.", "{아이}가 환하게 웃었어요.", "{아이}가 웃고 있어요.", "{아이}의 얼굴에 미소가 번졌어요."):
            with self.subTest(line=line):
                draft = "{아이}가 자로 잎의 길이를 쟀어요.\n" + line
                self.assertEqual(check(state, draft)["draft_text"], "{아이}가 자로 잎의 길이를 쟀어요.")

    def test_supported_smile_is_untouched(self):
        state = leaf_day(photo("아이가 웃으며 자로 잎의 길이를 재고 있어요."))
        for draft in ("{아이}가 활짝 웃으며 자로 잎의 길이를 쟀어요.", "{아이}가 자로 잎의 길이를 쟀어요.\n{아이}의 얼굴에 미소가 번졌어요."):
            with self.subTest(draft=draft):
                self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})

    def test_expression_is_optional_not_required(self):
        smiling = guide(leaf_day(photo("아이가 웃으며 잎을 가리키고 있어요.")))
        plain = guide(leaf_day(photo("아이가 잎을 가리키고 있어요.")))
        self.assertEqual(smiling["문장 수"].split("~")[0].rstrip("문장"), plain["문장 수"].split("~")[0].rstrip("문장"))  # 하한이 같다
        self.assertNotIn("꼭 쓸 것", smiling)

    def test_look_line_cannot_add_object_or_tool(self):
        state = leaf_day(photo("아이가 본잎을 살펴보고 있어요."))
        # 사진에 없는 대상: 보는 줄 남기기(V2.2) 대상이 아니므로 지금처럼 그 줄만 뺀다(V2.2 회귀 수정)
        self.assertEqual(check(state, "본잎이 여러 장 나왔어요.\n{아이}가 꽃봉오리를 살펴봤어요.")["draft_text"], "본잎이 여러 장 나왔어요.")
        kept = "본잎이 여러 장 나왔어요.\n{아이}가 본잎을 살펴봤어요."
        self.assertEqual(check(state, kept)["draft_text"], kept)
        # 사진에 없는 도구: V2.1부터 통과하던 빈틈. 다시 쓰게 하고 마지막 시도에는 그 줄을 뺀다
        tool = "본잎이 여러 장 나왔어요.\n{아이}가 돋보기로 본잎을 살펴봤어요."
        first = check(state, tool)
        self.assertFalse(first["draft_valid"])
        self.assertEqual(graph.draft_retry_reason(first["draft_feedback"]), "unsupported_detail")
        self.assertEqual(check(state, tool, attempt=3)["draft_text"], "본잎이 여러 장 나왔어요.")
        self.assertFalse(check(state, "{아이}가 자로 본잎의 높이를 쟀어요.")["draft_valid"])

    def test_real_tools_still_pass(self):
        for description, line in (("아이가 돋보기로 잎을 들여다보고 있어요.", "{아이}가 돋보기로 잎을 들여다봤어요."),
                                  ("아이가 자를 이용해 식물의 높이를 재고 있어요.", "{아이}가 자로 비타민의 높이를 재 봤어요."),
                                  ("아이가 자를 대고 잎의 높이를 재고 있어요.", "{아이}가 자를 대고 잎의 높이를 재 봤어요.")):
            with self.subTest(line=line):
                self.assertEqual(check(leaf_day(photo(description)), line)["draft_text"], line)

    def test_other_person_fallback_keeps_the_actor(self):
        state = leaf_day(photo("아이가 옆에서 지켜보는 가운데 다른 사람의 손이 물병으로 기기에 물을 붓고 있어요."))
        # 주어를 지우면 앞의 아이가 물을 부은 것처럼 읽힌다. 2026-12-20부터 다른 사람은 '부모'로 쓴다
        draft = "{아이}가 옆에서 지켜보는 가운데 어른이 물병으로 기기에 물을 부었어요."
        self.assertEqual(check(state, draft)["draft_text"], "{아이}가 옆에서 지켜보는 가운데 부모님이 물병으로 기기에 물을 부었어요.")
        prompt, _ = render_prompt(graph.draft_request(state))
        self.assertIn("어른·엄마·아빠·누군가 금지", prompt)  # 기본 표현은 프롬프트에서 막는다
        self.assertNotIn("누군가의 손\" 금지", prompt)


class PeopleTests(unittest.TestCase):
    """다른 사람의 손만 있는 경우, 도구를 들고만 있는 경우, 보호자가 물을 주고 아이는 바라보는 경우."""

    def test_hand_only_is_not_an_adult(self):
        state = leaf_day(photo("아이가 잎을 가리키고 있고 다른 사람의 손이 물병으로 물을 붓고 있어요."))
        self.assertTrue(has_unit(state, "다른 사람의 행동"))
        result = check(state, "{아이}가 잎을 가리켰어요.\n어른이 물병으로 물을 부었어요.")
        self.assertEqual(result["draft_text"], "{아이}가 잎을 가리켰어요.\n부모님이 물병으로 물을 부었어요.")  # 2026-12-20
        memo = {**state, "parent_context": "어른이 물을 줬어요"}
        self.assertEqual(check(memo, "어른이 물병으로 물을 부었어요.")["draft_text"], "부모님이 물병으로 물을 부었어요.")
        # 손만 보여도 '부모님'으로 쓴다(2026-12-20 사용자 결정). 모델이 '부모가'로 쓰면 '부모님이'로 높인다
        self.assertEqual(check(state, "부모가 물병으로 물을 부었어요.")["draft_text"], "부모님이 물병으로 물을 부었어요.")
        self.assertEqual(check(state, "다른 사람의 손이 물을 부었어요.")["draft_text"], "부모님이 물을 부었어요.")

    def test_holding_a_tool_is_not_using_it(self):
        state = leaf_day(photo("아이가 물뿌리개를 들고 있어요."))
        self.assertFalse(check(state, "{아이}가 물뿌리개로 물을 줬어요.")["draft_valid"])
        self.assertTrue(check(state, "{아이}가 물뿌리개를 들었어요.")["draft_valid"])

    def test_parent_waters_child_watches(self):
        state = leaf_day(photo("아이가 옆에서 지켜보는 가운데 다른 사람의 손이 물병으로 기기에 물을 붓고 있어요."))
        draft = "{아이}가 옆에서 물 주는 모습을 지켜봤어요.\n어른이 물병으로 기기에 물을 부었어요."
        self.assertEqual(check(state, draft)["draft_text"],
                         "{아이}가 옆에서 물 주는 모습을 지켜봤어요.\n부모님이 물병으로 기기에 물을 부었어요.")


class SceneRangeTests(unittest.TestCase):
    """식물만 있는 날, 첫 새싹, 일반 잎 성장, 반복 측정, 수확, 초록 열매, 꽃봉오리·개화."""

    def test_plant_only_day(self):
        state = leaf_day(photo("본잎이 키트 위로 퍼져 있어요.", "plant"))
        result = guide(state)
        self.assertEqual((result["장면"][0], result["문장 수"]), ("A", "1문장"))  # 보통 날은 마무리 칸 없음(2026-12-20)
        self.assertTrue(any("사진에 아이가 없습니다" in item for item in result["쓰지 않을 것"]))
        self.assertFalse(any("아이" in unit for unit in result["쓸 수 있는 정보"]))

    def test_plant_only_with_two_parts_allows_one_more_plant_sentence(self):
        tomato = make_state(kit_id="cherry_tomato", record_date="2026-12-20", step="harvest", base_step="harvest",
                            photos=[photo("줄기가 굵어지고 넓은 잎 사이로 초록색 열매가 달려 있어요.", "plant")],
                            stage_reason="열매가 여러 개 달려 있어요")
        result = guide(tomato)
        self.assertTrue(any(unit.startswith("선택: 앞 문장과 다른 부위") for unit in result["쓸 수 있는 정보"]))
        self.assertTrue(any("수확했다" in item for item in result["쓰지 않을 것"]))  # 초록 열매만 있고 수확하지 않음
        self.assertEqual(check(tomato, "초록색 열매가 달려 있어요.\n곧 수확할 수 있겠어요.")["draft_text"], "초록색 열매가 달려 있어요.")

    def test_first_sprout(self):
        state = make_state(record_date="2026-11-20", step="sprout", base_step="wait",
                           photos=[photo("키트 몇 칸에서 떡잎이 올라와 있어요.", "plant")], stage_reason="몇 칸에서 떡잎이 올라왔어요")
        result = guide(state)
        self.assertEqual(result["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertTrue(any(unit.startswith("선택 마무리:") for unit in result["쓸 수 있는 정보"]))

    def test_measuring_again_is_a_child_scene_without_dates(self):
        state = leaf_day(photo("아이가 자를 대고 잎의 높이를 재고 있어요."))
        result = guide(state)
        self.assertEqual((result["장면"][0], result["문장 수"]), ("B", "3문장"))  # 자 대기·재기 2칸 + 식물 1칸(보통 날은 마무리 칸 없음, 2026-12-20)
        self.assertFalse(any("며칠째" in unit or "날짜" in unit for unit in result["쓸 수 있는 정보"]))
        draft = "{아이}가 자를 대고 잎의 높이를 재 봤어요."
        self.assertEqual(check(state, draft)["draft_text"], draft)

    def test_first_and_repeat_harvest(self):
        first, _, _ = harvest_redraft(records=[])
        repeat, _, _ = harvest_redraft(records=HARVESTED_BEFORE)
        self.assertEqual(guide(first)["문장 수"], "3~4문장")  # 처음 수확: 필수 3칸 + 선택(마무리)
        self.assertEqual(guide(repeat)["문장 수"], "3문장")  # 반복 수확: 장면 상한 3 그대로(필수 3칸이라 마무리 자리 없음)
        self.assertNotIn("꼭 쓸 것", guide(repeat))

    def test_bud_is_not_bloom(self):
        bud = make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-12-06", step="harvest",
                         base_step="harvest", photos=[photo("꽃봉오리가 맺혀 있어요.", "plant")], stage_reason="꽃봉오리가 맺혀 있어요")
        self.assertTrue(any("꽃이 피었다는 말" in item for item in guide(bud)["쓰지 않을 것"]))
        self.assertFalse(check(bud, "주황색 꽃이 활짝 피었어요.")["draft_valid"])
        bloom = make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-12-06", step="harvest",
                           base_step="harvest", photos=[photo("주황색 꽃이 피어 있어요.", "plant")], stage_reason="꽃이 피었어요")
        self.assertTrue(check(bloom, "주황색 꽃이 피어 있어요.")["draft_valid"])


class HistoryMemoRedraftTests(unittest.TestCase):
    """저장 기록 조회 실패, 보호자 메모, 다시 쓰기."""

    def test_history_failure_is_not_first_harvest(self):
        failed, history, _ = harvest_redraft(fail=True)
        self.assertIsNone(history["memory_records"])
        self.assertEqual(guide(failed)["문장 수"], "3문장")  # 처음 수확 분량(3~4문장)으로 늘리지 않는다
        self.assertEqual(check(failed, "{아이}가 처음으로 비타민 잎을 수확했어요.")["draft_text"], "{아이}가 비타민 잎을 수확했어요.")

    def test_parent_memo_is_kept_with_its_date(self):
        memo = "3일 동안 물을 못 줘서 걱정했어요"
        state = leaf_day(photo("아이가 잎을 가리키고 있어요."), parent_context=memo)
        self.assertTrue(has_unit(state, "보호자 메모"))
        draft = "{아이}가 잎을 가리켰어요.\n3일 동안 물을 못 줘서 걱정했어요."
        self.assertEqual(check(state, draft)["draft_text"], draft)

    def test_redraft_uses_the_same_guide(self):
        initial = leaf_day(photo("아이가 웃으며 잎을 가리키고 있어요."))
        redraft = {**initial, "mode": "redraft"}
        self.assertEqual(guide(initial), guide(redraft))


class PromptTests(unittest.TestCase):
    def test_rendered_prompt_has_v22_rules_and_keeps_date_rule(self):
        prompt, _ = render_prompt(graph.draft_request(KitInstallSceneTests().state()))
        for text in ("과거형으로 씁니다", "AI 판단", "마무리", "어느새", "날짜와 경과 기간은 앱이 따로 보여 줍니다",
                     "보호자 메모에 적힌 날짜·기간은 그대로 씁니다"):
            with self.subTest(text=text):
                self.assertIn(text, prompt)
        self.assertNotIn("보기만 한 문장(\"살펴봤어요\"", prompt)


if __name__ == "__main__":
    unittest.main()


class ClosingAndParentWordTests(unittest.TestCase):
    """2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만, 일기의 '어른'은 '부모'로."""

    def test_closing_only_on_milestone_days(self):
        ordinary = guide(leaf_day(photo("아이가 물병으로 키트에 물을 붓고 있어요.")))
        self.assertFalse(any(unit.startswith("선택 마무리:") for unit in ordinary["쓸 수 있는 정보"]))
        first = make_state(record_date="2026-11-20", step="sprout", base_step="wait",
                           photos=[photo("키트 몇 칸에서 떡잎이 올라와 있어요.", "plant")], stage_reason="몇 칸에서 떡잎이 올라왔어요")
        self.assertTrue(any(unit.startswith("선택 마무리:") for unit in guide(first)["쓸 수 있는 정보"]))

    def test_adult_word_becomes_parent_with_particles(self):
        cases = {"어른이 가위로 잎을 다듬었어요.": "부모님이 가위로 잎을 다듬었어요.",
                 "어른도 {아이}와 함께 키트를 넣었어요.": "부모님도 {아이}와 함께 키트를 넣었어요.",
                 "{아이}가 어른을 도왔어요.": "{아이}가 부모님을 도왔어요.",
                 "어른의 손이 물을 부었어요.": "부모님의 손이 물을 부었어요.",
                 "부모가 가위로 잎을 다듬었어요.": "부모님이 가위로 잎을 다듬었어요.",
                 "{아이}가 부모와 함께 물을 부었어요.": "{아이}가 부모님과 함께 물을 부었어요.",
                 "부모님이 물을 부어 주셨어요.": "부모님이 물을 부어 주셨어요.",
                 "{아이}가 어른들과 물을 부었어요.": "{아이}가 어른들과 물을 부었어요.",
                 "{아이}가 어른스럽게 물을 부었어요.": "{아이}가 어른스럽게 물을 부었어요."}
        for draft, expected in cases.items():
            with self.subTest(draft=draft):
                self.assertEqual(graph._adult_to_parent(draft), expected)

    def test_guide_asks_for_parent(self):
        state = leaf_day(photo("아이가 잎을 바라보고 있고, 어른이 가위로 새싹을 다듬고 있어요."))
        unit = next(u for u in guide(state)["쓸 수 있는 정보"] if u.startswith("다른 사람의 행동"))
        self.assertIn("'부모님'으로", unit)


class ContentRefinementTests(unittest.TestCase):
    """2026-12-20: 같은 동작은 칸 하나, 표정은 문장 칸이 아님, 보호자의 '신기해요'는 이정표 날만."""

    def test_same_action_in_two_photos_is_one_unit(self):
        state = leaf_day(photo("아이가 웃으며 물병을 들고 키트에 물을 붓고 있어요."), photo("아이가 물병으로 기기에 물을 붓고 있어요."))
        units = guide(state)["쓸 수 있는 정보"]
        self.assertEqual(sum(1 for unit in units if unit.startswith("아이의 행동")), 1)
        different = leaf_day(photo("아이가 손가락으로 키트를 가리키고 있어요."), photo("아이가 물병으로 물을 붓고 있어요."))
        self.assertEqual(sum(1 for unit in guide(different)["쓸 수 있는 정보"] if unit.startswith("아이의 행동")), 2)

    def test_expression_does_not_add_a_sentence(self):
        smiling = guide(leaf_day(photo("아이가 웃으며 잎을 가리키고 있어요.")))
        plain = guide(leaf_day(photo("아이가 잎을 가리키고 있어요.")))
        self.assertEqual(smiling["문장 수"], plain["문장 수"])

    def test_parent_wonder_only_on_milestone(self):
        line = "본잎이 더 많이 자라난 모습이 신기해요."
        ordinary = leaf_day(photo("본잎이 키트 위로 퍼져 있어요.", "plant"))
        self.assertEqual(check(ordinary, "본잎이 여러 장 올라왔어요.\n" + line)["draft_text"], "본잎이 여러 장 올라왔어요.")
        first = make_state(record_date="2026-11-20", step="leaf", base_step="sprout",
                           photos=[photo("본잎이 키트 위로 퍼져 있어요.", "plant")], stage_reason="본잎이 올라왔어요")
        self.assertIn(line, check(first, "본잎이 여러 장 올라왔어요.\n" + line)["draft_text"])
        child = "{아이}가 새싹을 신기해했어요."
        self.assertNotIn("신기해했", check(first, "본잎이 여러 장 올라왔어요.\n" + child)["draft_text"])


class ParentVoiceTests(unittest.TestCase):
    """2026-12-20: 보호자가 쓰는 일기라 '부모님'을 높이지 않고 구경하는 '~네요'를 쓰지 않는다."""

    def test_parent_is_not_honored(self):
        cases = {"부모님께서도 {아이}와 함께 키트를 옮겨 주셨어요.": "부모님도 {아이}와 함께 키트를 옮겨 줬어요.",
                 "부모님께서 가위로 새싹을 다듬으셨어요.": "부모님이 가위로 새싹을 다듬었어요.",
                 "부모님께서는 물을 부으셨어요.": "부모님은 물을 부었어요.",
                 "부모님이 솎아주기를 하셨어요.": "부모님이 솎아주기를 했어요.",
                 "{아이}가 할머니께 보여 주셨어요.": "{아이}가 할머니께 보여 주셨어요."}
        for draft, expected in cases.items():
            with self.subTest(draft=draft):
                self.assertEqual(graph._plain_parent(draft), expected)

    def test_onlooker_endings_become_diary_endings(self):
        cases = {"작은 떡잎이 올라왔네요.": "작은 떡잎이 올라왔어요.",
                 "그릇 옆에 서 있네요.": "그릇 옆에 서 있어요.",
                 "어느 칸이 먼저 자랄지 궁금하네요.": "어느 칸이 먼저 자랄지 궁금해요.",
                 "{아이}가 잎을 자세히 바라보네요.": "{아이}가 잎을 자세히 바라봐요.",
                 "잎이 정말 크네요.": "잎이 정말 크네요."}
        for draft, expected in cases.items():
            with self.subTest(draft=draft):
                self.assertEqual(graph._diary_endings(draft), expected)


class JointActionTests(unittest.TestCase):
    """2026-12-20: 아이와 부모님이 '함께' 한 일은 칸 하나다. 아이 칸과 다른 사람 칸으로 나누면 같은 일을 주어만 바꿔 두 번 썼다."""

    def count(self, state, prefix):
        return sum(1 for unit in guide(state)["쓸 수 있는 정보"] if unit.startswith(prefix))

    def test_joint_action_is_one_shared_unit(self):
        for text in ("아이가 웃으며 어른과 함께 씨앗 키트를 기기에 넣고 있어요.",
                     "어른이 아이와 함께 씨앗 키트를 기기에 넣고 있어요.",
                     "다른 사람의 손이 아이와 같이 물을 붓고 있어요."):
            state = leaf_day(photo(text, "both"))
            self.assertEqual(self.count(state, "아이와 부모님이 함께 한 일"), 1, text)
            self.assertEqual(self.count(state, "다른 사람의 행동"), 0, text)
            self.assertEqual(self.count(state, "아이의 행동"), 0, text)

    def test_same_action_in_another_photo_folds_into_joint_unit(self):
        state = leaf_day(photo("아이가 어른과 함께 씨앗 키트를 넣고 있어요.", "both"), photo("아이가 씨앗 키트를 넣고 있어요."))
        self.assertEqual(self.count(state, "아이와 부모님이 함께 한 일"), 1)
        self.assertEqual(self.count(state, "아이의 행동"), 0)

    def test_separate_actions_keep_separate_units(self):
        state = leaf_day(photo("아이가 물을 붓고 있고, 어른이 키트를 잡고 있어요.", "both"))
        self.assertEqual(self.count(state, "아이와 부모님이 함께 한 일"), 0)
        self.assertEqual(self.count(state, "아이의 행동"), 1)
        self.assertEqual(self.count(state, "다른 사람의 행동"), 1)
        hands = leaf_day(photo("다른 사람의 손이 가위로 새싹을 다듬고 있어요.", "plant"))
        self.assertEqual(self.count(hands, "아이와 부모님이 함께 한 일"), 0)
