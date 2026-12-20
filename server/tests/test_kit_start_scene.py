"""재배 시작 장면(아이가 씨앗 키트를 넣는 첫 기록) 회귀 테스트 (research/diary-v2/19-v22-kit-start-scene.md).

Gemini는 부르지 않는다. 사진 설명과 초안은 모두 규칙을 확인하려고 사람이 쓴 모의 값(합성)이다.
목표 문체(A안): "오늘부터 {아이}와 청치마상추를 키우기 시작했어요. / {아이}가 직접 씨앗 키트를 넣고 물도 부어 봤어요. /
작은 새싹이 올라오는 날이 벌써 기다려져요." 이 문장을 그대로 넣지 않고 장면에 맞는 작성 안내·예시로만 이끈다.
"""
import unittest

from agent import graph
from tests.test_draft_quality import check, make_state, photo, render_prompt

EMPTY_KIT = "씨앗 키트의 모든 구멍이 비어 있고 싹이 보이지 않아요."
EXAMPLE = "문체 예시(다른 식물. 낱말을 옮기지 말고 사진에 있는 동작만)"
PUT_AND_WATER = "아이가 씨앗 키트를 기기에 넣고 물을 붓고 있어요."
PUT_ONLY = "아이가 웃으며 두 손으로 청치마상추 씨앗 키트를 틔운 미니 기기에 넣고 있어요."
WAIT = dict(record_date="2026-12-03", step="wait", base_step="wait")


def scene(*descriptions, **kwargs):
    """심은 날(12/1) 청치마상추. 사진 설명은 문자열(아이·식물 함께) 또는 photo()."""
    kwargs.setdefault("record_date", "2026-12-01")
    kwargs.setdefault("step", "plant")
    kwargs.setdefault("base_step", "plant")
    kwargs.setdefault("activities", ("plant",))
    photos = [photo(d) if isinstance(d, str) else d for d in descriptions]
    return make_state(kit_id="cheongchima_lettuce", planted="2026-12-01", stage_reason=EMPTY_KIT, photos=photos, **kwargs)


def guide(state):
    return graph.draft_request(state)["guide"]


def is_start(state):
    return EXAMPLE in guide(state)


class AppliesTests(unittest.TestCase):
    def test_1_child_installs_and_pours_water_core_case(self):
        result = guide(scene(PUT_AND_WATER, activities=("plant", "water_nutrient")))
        self.assertEqual(result["문장 수"], "3문장")
        self.assertTrue(result["쓰는 순서"].startswith("아이와 이 식물을 키우기 시작한 일로 시작하고"))
        units = result["쓸 수 있는 정보"]
        self.assertTrue(units[0].startswith("재배의 시작: 오늘부터 {아이}와"))
        self.assertIn("키트 넣기·물 붓기", units[1])
        self.assertIn("아이 이름은 한 번만, 과거형으로", units[1])
        self.assertTrue(units[-1].startswith("마무리: 앞으로에 대한 보호자의 가벼운 기대 한 문장"))
        # 빈 구멍·싹 없음은 일기 칸에 넣지 않는다(분석·단계 판단 근거에는 그대로 있다)
        self.assertFalse(any(unit.startswith("오늘 식물 모습") for unit in units))
        self.assertEqual(graph.draft_request(scene(PUT_AND_WATER))["analysis"]["stage_reason"], EMPTY_KIT)
        avoid = " ".join(result["쓰지 않을 것"])
        for text in ("구멍이 비어 있어요", "아직 싹이 보이지 않아요", "키트가 놓여 있어요", "발아 전", "어른과 함께", "누군가",
                     "보호자가 키트를 넣거나 물을 부었다는 말", "싹이 나는 날짜 예측"):
            self.assertIn(text, avoid)
        self.assertEqual(result[EXAMPLE], "오늘부터 {아이}와 바질을 키우기 시작했어요. {아이}가 직접 씨앗 키트를 넣고 물도 부어 봤어요. "
                                          "작은 새싹이 올라오는 날이 벌써 기다려져요.")

    def test_2_child_installs_only(self):
        result = guide(scene(PUT_ONLY))
        self.assertNotIn("물 붓기", result["쓸 수 있는 정보"][1])
        self.assertNotIn("물", result[EXAMPLE])  # 사진에 없는 물 붓기를 예시로 끌어오지 않는다
        self.assertNotIn("두 손", result[EXAMPLE])
        self.assertTrue(any(unit.startswith("선택: 아이의 표정(웃는 얼굴") for unit in result["쓸 수 있는 정보"]))

    def test_3_child_installs_other_person_pours(self):
        result = guide(scene("아이가 씨앗 키트를 기기에 넣고 있고 다른 사람의 손이 물을 붓고 있어요."))
        self.assertTrue(EXAMPLE in result)
        self.assertNotIn("물 붓기", result["쓸 수 있는 정보"][1])  # 물은 다른 사람이 부었다
        self.assertFalse(any(unit.startswith("다른 사람의 행동") for unit in result["쓸 수 있는 정보"]))

    def test_8_wait_stage_first_record_install_does_not_claim_today(self):
        result = guide(scene(PUT_ONLY, **WAIT))
        self.assertTrue(EXAMPLE in result)
        self.assertIn("'오늘부터'·날짜 없이", result["쓸 수 있는 정보"][0])
        self.assertFalse(result[EXAMPLE].startswith("오늘부터"))

    def test_11_parent_memo_is_kept_as_unit(self):
        result = guide(scene(PUT_AND_WATER, parent_context="할머니가 사 주신 키트예요"))
        self.assertIn("보호자 메모", result["쓸 수 있는 정보"])
        self.assertEqual(result["문장 수"], "3~4문장")

    def test_12_redraft_uses_same_guide(self):
        state = scene(PUT_AND_WATER)
        self.assertEqual(guide(state), guide({**state, "draft_feedback": "다시 써 주세요.", "mode": "redraft"}))

    def test_sprout_already_seen_no_waiting_for_sprout(self):
        state = make_state(kit_id="cheongchima_lettuce", planted="2026-12-01", record_date="2026-12-01", activities=("plant",),
                           stage_reason="작은 싹이 올라와 있어요.", photos=[photo("아이가 씨앗 키트를 기기에 넣고 있어요.")])
        result = guide(state)
        self.assertIn("새싹을 기다린다는 말은 쓰지 않음", result["쓸 수 있는 정보"][-1])
        self.assertNotIn("새싹", result[EXAMPLE])


class ExcludedTests(unittest.TestCase):
    """재배 시작 근거가 모자라면 V2.2 작성 안내를 그대로 쓴다."""

    def test_excluded_scenes_keep_v22_guide(self):
        cases = {
            "4 다른 사람이 넣고 아이는 지켜봄": scene("다른 사람의 손이 씨앗 키트를 기기에 넣고 있고 아이가 지켜보고 있어요."),
            "5 빈 키트만": scene(photo("틔운 미니 기기 안에 씨앗 키트가 놓여 있어요.", subject="plant")),
            "6 설치된 키트 일반 관찰": scene("아이가 기기 안의 씨앗 키트를 살펴보고 있어요.", activities=("observe",), previous="2026-12-01", **WAIT),
            "7 물 보충": scene("아이가 틔운 미니 키트에 물을 붓고 있어요.", activities=("water_nutrient",), previous="2026-12-01", **WAIT),
            "9 키트 교체·다시 넣기(앞선 기록 있음)": scene("아이가 씨앗 키트를 기기에 넣고 있어요.", previous="2026-12-02", **WAIT),
            "10 아이 없음": scene(photo("씨앗 키트를 기기에 넣는 모습이에요.", subject="plant")),
            "12 아이 시점": scene(PUT_AND_WATER, tone="child"),
            "앞선 기록을 모름(다시 쓰기 조회 실패)": scene(PUT_ONLY, memory_records=None, **WAIT),
            "자유 기록": scene(PUT_AND_WATER, mode="free"),
            "자란 식물": make_state(record_date="2026-12-01", step="leaf", base_step="leaf", stage_reason="본잎이 여러 장 올라왔어요",
                                photos=[photo("아이가 씨앗 키트를 기기에 넣고 있어요.")]),
        }
        for name, state in cases.items():
            with self.subTest(name=name):
                self.assertFalse(is_start(state))

    def test_child_tone_prompt_unchanged_by_start_scene(self):
        prompt, _ = render_prompt(graph.draft_request(scene(PUT_AND_WATER, tone="child")))
        self.assertNotIn("재배의 시작", prompt)
        self.assertNotIn("바질", prompt)


class JointAndRedoTests(unittest.TestCase):
    """독립 리뷰 반례(2026-12-19): 공동 설치는 적용하되 '함께'로, 키트 구멍에 씨앗 넣기·다시 넣기는 V2.2 그대로."""

    def test_joint_install_applies_and_says_together(self):
        for text in ("아이가 어른과 함께 청치마상추 키트를 기기에 넣고 있어요.",
                     "아이와 다른 사람이 함께 씨앗 키트를 기기에 넣고 있어요."):
            with self.subTest(text=text):
                result = guide(scene(text))
                self.assertIn(EXAMPLE, result)
                self.assertIn("'함께' 넣었다고 쓰고 아이 혼자 넣었다고 쓰지 않음", result["쓸 수 있는 정보"][1])
                self.assertIn("씨앗 키트를 함께 기기에 넣어 봤어요", result[EXAMPLE])
                self.assertNotIn("직접", result[EXAMPLE])

    def test_joint_install_with_child_pouring_water(self):
        result = guide(scene("아이가 어른과 함께 청치마상추 씨앗 키트를 틔운 미니 기기에 넣었어요. "
                             "아이가 물병으로 물탱크에 물을 붓고 있어요.", activities=("plant", "water_nutrient")))
        self.assertIn("키트 넣기·물 붓기", result["쓸 수 있는 정보"][1])
        self.assertEqual(result[EXAMPLE], "오늘부터 {아이}와 바질을 키우기 시작했어요. {아이}가 씨앗 키트를 함께 넣고 물도 부어 봤어요. "
                                          "작은 새싹이 올라오는 날이 벌써 기다려져요.")

    def test_solo_install_still_says_directly(self):
        self.assertIn("직접 씨앗 키트를", guide(scene(PUT_AND_WATER))[EXAMPLE])

    def test_not_applied(self):
        cases = {
            "어른이 넣고 아이는 지켜봄": "어른이 씨앗 키트를 기기에 넣고 아이가 지켜보고 있어요.",
            "다른 사람의 손만": "다른 사람의 손이 씨앗 키트를 기기에 넣고 있어요.",
            "아이는 물만, 어른이 키트": "아이가 물을 붓고 있고, 어른이 씨앗 키트를 기기에 넣고 있어요.",
            "키트 구멍에 씨앗": "아이가 키트 구멍에 씨앗을 넣고 있어요.",
            "기존 키트 다시 넣기": "아이가 기존 키트를 다시 기기에 넣고 있어요.",
            "키트 교체": "아이가 새 씨앗 키트로 교체해 키트를 기기에 넣고 있어요.",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertFalse(is_start(scene(text)))

    def test_redo_in_parent_memo_keeps_v22(self):
        self.assertFalse(is_start(scene(PUT_AND_WATER, parent_context="싹이 안 나서 키트를 바꿨어요")))
        self.assertTrue(is_start(scene(PUT_AND_WATER, parent_context="할머니가 사 주신 키트예요")))


class PostprocessTests(unittest.TestCase):
    """A안 문체의 초안을 기존 후처리가 그대로 둔다(새 정규식·후처리 없음)."""

    def test_target_style_drafts_pass_unchanged(self):
        cases = [
            (scene(PUT_AND_WATER, activities=("plant", "water_nutrient")),
             "오늘부터 {아이}와 청치마상추를 키우기 시작했어요.\n{아이}가 직접 씨앗 키트를 넣고 물도 부어 봤어요.\n"
             "작은 새싹이 올라오는 날이 벌써 기다려져요."),
            (scene(PUT_ONLY, **WAIT),
             "{아이}와 청치마상추를 키우기 시작했어요.\n{아이}가 웃으며 두 손으로 씨앗 키트를 기기에 넣어 봤어요.\n초록빛 새싹을 만날 날이 기다려져요."),
            (scene("아이가 기기에 씨앗 키트를 넣고 있고 어른이 옆에서 함께 기기를 살펴보고 있어요."),
             "오늘부터 우리 집에서 청치마상추 키우기를 시작했어요.\n{아이}가 기기에 씨앗 키트를 직접 넣어 봤어요.\n"
             "어떤 모습으로 자라날지 기대돼요."),
        ]
        for state, draft in cases:
            with self.subTest(draft=draft[:20]):
                self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})

    def test_existing_protection_still_applies(self):
        # 설명에 없는 표정은 지금처럼 뺀다(아이 표정 보호 그대로)
        state = scene(PUT_AND_WATER)
        draft = "오늘부터 {아이}와 청치마상추를 키우기 시작했어요.\n{아이}가 웃으면서 씨앗 키트를 넣고 물도 부어 봤어요."
        self.assertNotIn("웃으면서", check(state, draft)["draft_text"])


if __name__ == "__main__":
    unittest.main()
