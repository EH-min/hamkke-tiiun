"""Phase 2.3 일기 문체·사실성 회귀 테스트 (research/diary-v2/04-style-grounding.md).

Gemini는 부르지 않는다. 초안은 모두 규칙을 확인하려고 사람이 쓴 모의 응답이다(파일럿 문장을 바꿔 쓴 것, 원문 아님).
여기서 통과하는 것은 "코드가 보장하는 동작"뿐이다. 모델이 새 프롬프트를 따르는지는 실제 호출 평가로만 알 수 있다.
테스트의 이름은 모두 가짜다(문서 예시 '하윤').
"""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent import graph, vision
from agent.privacy import mask_child_name, restore_child_name
from app.services import timing
from tests.test_draft_quality import check, make_state, photo, render_prompt

PROMPT = Path(__file__).resolve().parents[1] / "agent" / "prompts" / "write_draft.txt"


def marigold(**kwargs):
    kwargs.setdefault("planted", "2026-11-01")
    return make_state(kit_id="marigold_orange", **kwargs)


class ActionStageTests(unittest.TestCase):
    """하려는 모습·들고 있는 모습을 끝낸 일로 쓰지 않는다(유형 3: 다시 쓰게 하고 마지막엔 그 줄을 뺌)."""

    def state(self, description, **kwargs):
        kwargs.setdefault("record_date", "2026-12-01")
        kwargs.setdefault("step", "leaf")
        kwargs.setdefault("base_step", "leaf")
        return make_state(photos=[photo(description)], **kwargs)

    def test_about_to_eat_is_not_ate(self):
        state = self.state("아이가 웃으며 잎이 올라간 음식을 숟가락으로 먹으려 하고 있어요.", step="harvest", base_step="harvest")
        result = check(state, "{아이}가 비타민 잎을 올린 음식을 맛보았어요.")
        self.assertFalse(result["draft_valid"])
        self.assertEqual(graph.draft_retry_reason(result["draft_feedback"]), "unsupported_detail")
        self.assertIn("하려는 모습", result["draft_feedback"])
        ok = "{아이}가 비타민 잎을 올린 음식을 먹으려 하고 있어요."
        self.assertEqual(check(state, ok), {"draft_valid": True, "draft_text": ok})
        last = check(state, "잎이 그릇에 담겨 있어요.\n{아이}가 비타민 잎을 맛보았어요.", attempt=3)
        self.assertEqual(last, {"draft_valid": True, "draft_text": "잎이 그릇에 담겨 있어요."})
        only = check(state, "{아이}가 비타민 잎을 맛보았어요.\n식탁 뒤편으로 틔운 미니가 보여요.", attempt=3)
        self.assertEqual(only, {"draft_valid": True, "draft_text": "오늘도 비타민의 모습을 사진에 담았어요."})  # 실패로 끝내지 않음

    def test_holding_bucket_is_not_pouring(self):
        state = self.state("아이가 식물을 살펴보고 있고 다른 사람의 손이 물통을 들고 있어요.", record_date="2026-11-12",
                           step="plant", base_step="plant")
        for line in ("어른이 물통을 들고 키트에 물을 채워 주었어요.", "누군가 물통으로 물을 부었어요."):
            with self.subTest(line=line):
                self.assertEqual(graph.draft_retry_reason(check(state, line)["draft_feedback"]), "unsupported_detail")
        held = "누군가 물통을 들고 있었어요."
        self.assertEqual(check(state, held)["draft_text"], held)

    def test_pouring_in_progress_may_be_written_as_done(self):
        state = self.state("아이가 키트에 물을 붓고 있어요.")
        self.assertEqual(check(state, "{아이}가 키트에 물을 부었어요.")["draft_text"], "{아이}가 키트에 물을 부었어요.")

    def test_watering_tool_or_intent_is_not_watering(self):
        """Phase 2.3 독립 리뷰 재현: 도구가 보이거나 하려는 모습이면 물을 준 것이 아니다."""
        blocked = (
            ("아이가 물뿌리개를 들고 있어요.", "{아이}가 물을 부었어요."),
            ("아이가 물통을 들고 있어요.", "{아이}가 물을 줬어요."),
            ("아이가 물통을 들고 있어요.", "{아이}가 물을 주었어요."),
            ("아이가 물을 주려고 물뿌리개를 들고 있어요.", "{아이}가 물을 부었어요."),
        )
        for description, line in blocked:
            with self.subTest(line=line, description=description):
                result = check(self.state(description), line)
                self.assertEqual(graph.draft_retry_reason(result["draft_feedback"]), "unsupported_detail")
        self.assertIn("하려는 모습", check(self.state(blocked[3][0]), blocked[3][1])["draft_feedback"])
        allowed = (
            ("아이가 물을 붓고 있어요.", "{아이}가 물을 부었어요."),
            ("아이가 물뿌리개로 물을 주고 있어요.", "{아이}가 물뿌리개로 물을 줬어요."),
            ("아이가 잎에 물을 뿌리고 있어요.", "{아이}가 잎에 물을 뿌렸어요."),
            ("아이가 키트에 물을 붓고 있어요.", "{아이}가 키트에 물을 듬뿍 부었어요."),
        )
        for description, line in allowed:
            with self.subTest(line=line):
                self.assertEqual(check(self.state(description), line), {"draft_valid": True, "draft_text": line})

    def test_filling_without_water_is_not_watering(self):
        """'채웠어요'는 물과 함께일 때만 물 주기로 본다(독립 리뷰의 오탐 사례)."""
        cases = (
            ("아이가 그림의 빈칸을 색연필로 칠하고 있어요.", "{아이}가 그림의 빈칸을 색연필로 채웠어요."),
            ("아이가 잎을 가리키고 있어요.", "상추 잎이 키트를 가득 채웠어요."),
            ("아이가 잎을 가리키고 있어요.", "초록색 잎들이 빈 공간을 채웠어요."),
            ("아이가 그림을 그리고 있어요.", "{아이}가 그림으로 종이를 가득 채웠어요."),
        )
        for description, line in cases:
            with self.subTest(line=line):
                self.assertEqual(check(self.state(description), line), {"draft_valid": True, "draft_text": line})
        self.assertFalse(check(self.state("아이가 물통을 들고 있어요."), "{아이}가 키트에 물을 채워 주었어요.")["draft_valid"])

    def test_ruler_held_is_not_brought(self):
        state = self.state("아이가 자를 이용해 딜의 높이를 관찰하고 있어요.")
        self.assertFalse(check(state, "{아이}가 자를 가져와 높이를 재어 보았어요.")["draft_valid"])
        self.assertTrue(check(state, "{아이}가 자를 대고 높이를 재어 보았어요.")["draft_valid"])

    def test_scissors_held_or_harvest_visible_is_not_cut(self):
        holding = self.state("아이가 가위를 들고 있고 그릇에 잎이 담겨 있어요.")
        self.assertFalse(check(holding, "{아이}가 가위로 잎을 잘랐어요.")["draft_valid"])
        result_only = self.state("그릇에 잘린 잎이 담겨 있고 아이가 그릇을 들고 있어요.")
        self.assertFalse(check(result_only, "{아이}가 잎을 직접 잘랐어요.")["draft_valid"])
        trimming = self.state("아이가 가위를 사용하여 딜을 다듬고 있어요.")
        self.assertTrue(check(trimming, "{아이}가 가위로 딜을 잘랐어요.")["draft_valid"])

    def test_smiling_is_not_happy_and_no_parent_feelings(self):
        state = self.state("아이가 웃으며 잎을 가리키고 있어요.")
        self.assertEqual(check(state, "{아이}가 행복하게 잎을 가리켰어요.")["draft_text"], "{아이}가 잎을 가리켰어요.")
        draft = "새 잎이 났어요.\n{아이}가 잎을 가리켰어요.\n그 모습이 무척 대견하게 느껴져요."
        self.assertEqual(check(state, draft)["draft_text"], "새 잎이 났어요.\n{아이}가 잎을 가리켰어요.")
        with_memo = {**state, "parent_context": "스스로 물을 챙겨서 대견했어요"}
        self.assertEqual(check(with_memo, draft)["draft_text"], draft)  # 보호자 메모에 있으면 남긴다

    def test_unsupported_posture_place_and_smell(self):
        state = self.state("아이가 옆에서 식물을 보며 그림을 그리고 있어요.")
        for line in ("{아이}가 옆에 앉아 그림을 그렸어요.", "식탁 뒤편에서 {아이}가 그림을 그렸어요.", "{아이}가 잎 향을 맡았어요."):
            with self.subTest(line=line):
                self.assertFalse(check(state, line)["draft_valid"])
        self.assertTrue(check(self.state("아이가 식탁에 앉아 그림을 그리고 있어요."), "{아이}가 식탁에 앉아 그림을 그렸어요.")["draft_valid"])

    def test_adult_hand_is_not_mom_or_dad(self):
        state = self.state("아이가 가위로 잎을 다듬고 있고, 다른 사람의 손이 잎을 잡고 있어요.")
        self.assertFalse(check(state, "엄마가 잎을 잡아 주었어요.")["draft_valid"])
        self.assertEqual(check(state, "다른 사람의 손이 잎을 잡아 주었어요.")["draft_text"], "부모님이 잎을 잡아 주었어요.")  # 2026-12-20: 누군가 → 부모님
        memo = {**state, "parent_context": "엄마랑 같이 다듬었어요"}
        self.assertTrue(check(memo, "엄마가 잎을 잡아 주었어요.")["draft_valid"])

    def test_child_and_other_subjects_stay_separate(self):
        state = self.state("아이가 가위로 잎을 다듬고 있고, 다른 사람의 손이 잎을 잡고 있어요.")
        draft = "{아이}가 가위로 잎을 다듬었어요.\n다른 사람의 손이 잎을 잡아 주었어요."
        self.assertEqual(check(state, draft)["draft_text"], "{아이}가 가위로 잎을 다듬었어요.\n부모님이 잎을 잡아 주었어요.")

    def test_manner_adverb_removed_only_without_evidence(self):
        state = self.state("아이가 키트에 물을 붓고 있어요.")
        self.assertEqual(check(state, "{아이}가 물을 조심스럽게 부었어요.")["draft_text"], "{아이}가 물을 부었어요.")
        careful = self.state("아이가 조심스럽게 물을 붓고 있어요.")
        self.assertEqual(check(careful, "{아이}가 물을 조심스럽게 부었어요.")["draft_text"], "{아이}가 물을 조심스럽게 부었어요.")
        # 금지 표현(정성껏)은 지우지 않고 지금처럼 다시 쓰게 한다
        self.assertEqual(graph.draft_retry_reason(check(state, "{아이}가 정성껏 물을 부었어요.")["draft_feedback"]), "banned")

    def test_no_descriptions_means_no_detail_judgement(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf")
        self.assertTrue(check(state, "{아이}가 물을 부었어요.")["draft_valid"])

    def test_feedback_has_no_draft_or_description_text(self):
        state = self.state("아이가 비밀설명 먹으려 하고 있어요.")
        feedback = check(state, "{아이}가 비밀초안 잎을 맛보았어요.")["draft_feedback"]
        for secret in ("비밀설명", "비밀초안", "{아이}"):
            self.assertNotIn(secret, feedback)


class ChildPlaceholderTests(unittest.TestCase):
    """보호자 시점의 아이 자리는 {아이}. 조사·마스킹·말투별 회귀."""

    def state(self, tone="parent", user=None, description="아이가 잎을 가리키고 있어요."):
        return make_state(record_date="2026-12-01", step="leaf", base_step="leaf", tone=tone, user=user, photos=[photo(description)])

    def test_literal_child_noun_becomes_placeholder(self):
        cases = {
            "아이가 잎을 가리켰어요.": "{아이}가 잎을 가리켰어요.",
            "오늘 아이는 잎을 가리켰어요.": "오늘 {아이}는 잎을 가리켰어요.",
            "아이와 함께 잎을 셌어요.": "{아이}와 함께 잎을 셌어요.",
            "잎이 아이의 손바닥만 해요.": "잎이 {아이}의 손바닥만 해요.",
            "아이도 잎을 가리켰어요.": "{아이}도 잎을 가리켰어요.",
        }
        for before, after in cases.items():
            with self.subTest(before=before):
                self.assertEqual(graph.normalize_draft(before, self.state()), after)

    def test_generic_or_other_children_are_not_replaced(self):
        for text in ("다른 아이가 잎을 가리켰어요.", "옆집 아이와 같이 봤어요.", "아이들이 좋아하는 비타민이에요.",
                     "어린아이가 키우기 쉬운 식물이에요.", "친구 아이도 놀러 왔어요.", "아이디어가 떠올랐어요."):
            with self.subTest(text=text):
                self.assertEqual(graph.normalize_draft(text, self.state()), text)

    def test_placeholder_particles_fit_call_name(self):
        cases = {
            "{아이}은 잎을 가리켰어요.": "{아이}는 잎을 가리켰어요.",
            "{아이}을 보고 웃었어요.": "{아이}를 보고 웃었어요.",
            "{아이}과 함께 봤어요.": "{아이}와 함께 봤어요.",
            "{아이}이가 잎을 가리켰어요.": "{아이}가 잎을 가리켰어요.",
            "{아이}이랑 잎을 셌어요.": "{아이}랑 잎을 셌어요.",
        }
        for before, after in cases.items():
            with self.subTest(before=before):
                self.assertEqual(graph.normalize_draft(before, self.state()), after)
        # call_name은 받침 없는 호칭(하윤 → 하윤이)이라 받침 없는 조사가 맞다
        self.assertEqual(restore_child_name("{아이}는 잎을 가리켰어요.", "하윤이"), "하윤이는 잎을 가리켰어요.")

    def test_masking_still_applies_and_names_are_restored(self):
        user = {"call_name": "하윤이", "child_name": "김하윤"}
        # V2.2(2026-12-19): 근거 없는 표정 줄은 빠지므로(_drop_unsupported_smile) 사진 설명에 웃는 모습을 넣었다.
        # 이 테스트가 보는 이름 가리기·되돌리기는 그대로다. 표정 근거가 없는 경우는 test_growth_state에서 본다
        state = self.state(user=user, description="아이가 웃으며 잎을 가리키고 있어요.")
        result = check(state, "하윤이가 잎을 가리켰어요.\n아이는 웃었어요.")
        self.assertEqual(result["draft_text"], "하윤이가 잎을 가리켰어요.\n{아이}는 웃었어요.")
        rendered = restore_child_name(mask_child_name(result["draft_text"], "하윤이", "김하윤"), "하윤이")
        self.assertEqual(rendered, "하윤이가 잎을 가리켰어요.\n하윤이는 웃었어요.")
        prompt, _ = render_prompt(graph.draft_request({**state, "parent_context": "김하윤이 물을 줬어요"}))
        self.assertNotIn("하윤", prompt)

    def test_literal_child_on_plant_only_day_is_dropped_like_placeholder(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(state, "잎이 초록빛이에요.\n아이가 물을 부었어요.")["draft_text"], "잎이 초록빛이에요.")

    def test_child_tone_is_not_rewritten(self):
        state = self.state(tone="child", description="아이가 잎을 가리키고 있어요.")
        self.assertEqual(graph.normalize_draft("옆에 있던 아이가 웃었어요.", state), "옆에 있던 아이가 웃었어요.")
        self.assertEqual(check(state, "잎이 초록빛이에요.\n내가 잎을 가리켰어요.")["draft_text"], "잎이 초록빛이에요.\n내가 잎을 가리켰어요.")
        plant_only = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", tone="child", photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(plant_only, "잎이 초록빛이에요.\n내가 물을 줬어요.")["draft_text"], "잎이 초록빛이에요.")


class FlowerKitTests(unittest.TestCase):
    """꽃 키트: 내부 단계(harvest)와 저장 값은 그대로, 일기에는 '수확 단계'·근거 없는 개화를 쓰지 않는다."""

    def bud_day(self, **kwargs):
        return marigold(record_date="2026-12-06", step="harvest", base_step="leaf", previous="2026-11-29",
                        photos=[photo("메리골드가 자라고 있으며 꽃봉오리가 보입니다.", "plant")],
                        stage_reason="식물이 조명 가까이까지 자랐고 꽃봉오리가 맺혀 있어요", **kwargs)

    def test_labels_for_bud_and_bloom(self):
        request = graph.draft_request(self.bud_day())
        self.assertEqual(request["step"], "꽃봉오리나 꽃이 보이는 시기")
        self.assertEqual(request["facts"]["처음 달성한 단계"], "처음 눈에 띈 꽃봉오리")  # 예전: "꽃봉오리를 처음 확인한 날"
        self.assertTrue(any("꽃이 피었다는 말" in item for item in request["guide"]["쓰지 않을 것"]))
        self.assertTrue(any("'수확'" in item for item in request["guide"]["쓰지 않을 것"]))
        bloom = marigold(record_date="2026-12-06", step="harvest", base_step="leaf", photos=[photo("주황색 꽃이 피어 있어요.", "plant")],
                         stage_reason="주황색 꽃이 활짝 피었어요")
        self.assertEqual(graph.draft_facts(bloom)["처음 달성한 단계"], graph.FIRST_BLOOM_LABEL)  # 예전: "꽃이 핀 모습을 처음 확인한 날"
        smile = marigold(record_date="2026-12-06", step="harvest", base_step="leaf", photos=[photo("아이가 활짝 웃으며 꽃봉오리를 가리켜요.")],
                         stage_reason="꽃봉오리가 맺혀 있어요")
        self.assertEqual(graph.draft_facts(smile)["처음 달성한 단계"], "처음 눈에 띈 꽃봉오리")  # '활짝 웃으며'는 개화가 아니다

    def test_internal_step_and_stored_values_unchanged(self):
        state = self.bud_day()
        before = json.dumps(state, ensure_ascii=False, sort_keys=True)
        graph.draft_request(state)
        check(state, "꽃봉오리가 맺혔어요.")
        self.assertEqual(json.dumps(state, ensure_ascii=False, sort_keys=True), before)
        self.assertEqual(state["step"], "harvest")
        self.assertEqual(graph.STAGE_TO_STEP["harvest_bloom"], "harvest")
        self.assertEqual(graph.STEP_TITLES["harvest"], "수확")  # 앱 단계 이름(화면)은 그대로

    def test_harvest_stage_line_dropped_and_bloom_from_bud_retried(self):
        state = self.bud_day()
        draft = "꽃봉오리가 맺힌 모습이 눈에 띄어요.\n수확 단계에 처음으로 도달한 오늘이에요."
        self.assertEqual(check(state, draft)["draft_text"], "꽃봉오리가 맺힌 모습이 눈에 띄어요.")
        self.assertEqual(check(state, "꽃봉오리가 맺혔어요.\n꽃을 수확할 날이 왔어요.")["draft_text"], "꽃봉오리가 맺혔어요.")
        bloom = check(state, "주황색 메리골드 꽃이 활짝 피었어요.")
        self.assertEqual(graph.draft_retry_reason(bloom["draft_feedback"]), "unsupported_detail")
        self.assertTrue(check(state, "주황색 메리골드에 꽃봉오리가 맺혔어요.")["draft_valid"])

    def test_flowered_change_is_used_on_ordinary_harvest_day(self):
        flowered = {"kind": "flowered", "text": "지난 기록 사진에는 없던 주황색 꽃이 새로 피어났어요.", "confidence": 1.0}
        state = marigold(record_date="2026-12-14", step="harvest", base_step="harvest", previous="2026-12-06",
                         photos=[photo("아이가 웃으며 기기 속 꽃을 손가락으로 가리키고 있어요."), photo("주황색 꽃이 피어 있어요.", "plant")],
                         stage_reason="주황색 꽃이 활짝 피었어요", change=flowered)
        request = graph.draft_request(state)
        self.assertNotIn("stage_reason", request["analysis"])  # 수확 단계의 보통 날 기준은 그대로
        self.assertEqual(request["analysis"]["change"]["kind"], "flowered")
        # Phase 4: 달라진 점은 선택 정보(예전 기대: "꼭 쓸 것"에 "지난 기록과 달라진 점")
        self.assertNotIn("꼭 쓸 것", request["guide"])
        self.assertTrue(any(unit.startswith("선택: 지난 모습 하나") for unit in request["guide"]["쓸 수 있는 정보"]))
        self.assertTrue(check(state, "지난 기록에는 없던 주황색 첫 꽃이 피었어요.\n{아이}가 꽃을 손가락으로 가리켰어요.")["draft_valid"])
        grew = {**state, "analysis": {**state["analysis"], "change": {"kind": "more_leaves", "text": "잎이 늘었어요.", "confidence": 1.0}}}
        self.assertNotIn("change", graph.draft_request(grew)["analysis"])
        herb = make_state(kit_id="dill", planted="2026-11-10", record_date="2026-12-14", step="harvest", base_step="harvest",
                          photos=[photo("딜 꽃이 피어 있어요.", "plant")], change=flowered)
        self.assertNotIn("change", graph.draft_request(herb)["analysis"])  # 꽃 키트에만

    def test_first_bloom_needs_evidence(self):
        state = marigold(record_date="2026-12-14", step="harvest", base_step="harvest", previous="2026-12-06",
                         photos=[photo("주황색 꽃이 피어 있어요.", "plant")])
        self.assertTrue(check(state, "주황색 꽃이 피어 있어요.")["draft_valid"])
        self.assertFalse(check(state, "드디어 첫 꽃이 피었어요.")["draft_valid"])  # 처음인지 근거(change·처음 달성)가 없다


class StageNameAndLabelTests(unittest.TestCase):
    """앱 단계 이름을 일기에 드러내지 않는다. 사실값의 키 이름은 그대로, 값만 일기에 쓸 말로."""

    def test_stage_name_lines_dropped(self):
        state = make_state(photos=[photo("아이가 키트를 넣고 있어요.")])
        for line in ("이제 싹 기다리기 단계를 시작해요.", "다음 단계로 넘어가요.", "새싹 만나기 단계에 도달했어요."):
            with self.subTest(line=line):
                self.assertEqual(check(state, "{아이}가 키트를 넣었어요.\n" + line)["draft_text"], "{아이}가 키트를 넣었어요.")

    def test_fact_values_and_step_period(self):
        planting = make_state(photos=[photo("아이가 키트를 넣고 있어요.")])
        request = graph.draft_request(planting)
        self.assertEqual(request["facts"]["다음에 올 일"], "싹이 트기를 기다리기")
        self.assertEqual(request["step"], "씨앗을 심는 시기")
        self.assertNotIn("단계", json.dumps(request["facts"], ensure_ascii=False).replace("처음 달성한 단계", ""))
        sprout = make_state(record_date="2026-11-25", step="sprout", base_step="wait", previous="2026-11-21")
        # Phase 3: V2 live에서 사실값 문구("~을 처음 확인한 날")를 그대로 옮긴 문장이 나왔다. Phase 4: 값을 '날'이 없는
        # 명사구("처음 눈에 띈 싹")로 바꾸고, 꼭 쓸 것("오늘 처음 보인 모습(…)")을 없앴다. 식물 모습 칸이 그 모습을 가리킨다
        self.assertEqual(graph.draft_facts(sprout)["처음 달성한 단계"], "처음 눈에 띈 싹")  # 예전: "싹이 처음 보인 날"
        guide = graph.draft_request(sprout)["guide"]
        # V2.1(2026-12-18 최종 후보): 꼭 쓸 것이 돌아오지만 "날"·확인 같은 사실값 문구가 아니라 처음 눈에 띈 모습 하나다
        self.assertEqual(guide["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertFalse(any("처음 확인한 날" in item for item in guide["꼭 쓸 것"]))
        self.assertNotIn("날", graph.draft_facts(sprout)["처음 달성한 단계"])

    def test_product_name_conversion_kept(self):
        state = marigold(record_date="2026-11-01", photos=[photo("아이가 메리골드(주황색) 키트를 넣고 있어요.")])
        request = graph.draft_request(state)
        prompt, _ = render_prompt(request)
        self.assertNotIn("메리골드(주황색)", prompt)
        self.assertIn("주황색 메리골드", prompt)
        self.assertEqual(check(state, "{아이}가 메리골드(주황색)을 심었어요.")["draft_text"], "{아이}가 주황색 메리골드를 심었어요.")


class DuplicateSentenceTests(unittest.TestCase):
    """같은 문장은 코드로 빼고, 낱말만 비슷한 다른 문장은 남긴다."""

    def state(self):
        return make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("딜 잎이 키트 위로 뻗어 있어요.", "plant")])

    def test_identical_and_contained_lines_dropped(self):
        self.assertEqual(check(self.state(), "딜 잎이 키트 위로 뻗어 있어요.\n딜 잎이 키트 위로 뻗어 있어요!")["draft_text"],
                         "딜 잎이 키트 위로 뻗어 있어요.")
        self.assertEqual(check(self.state(), "딜 잎이 키트 위로 뻗어 있어요.\n오늘 보니 딜 잎이 키트 위로 뻗어 있어요.")["draft_text"],
                         "오늘 보니 딜 잎이 키트 위로 뻗어 있어요.")

    def test_distinct_lines_kept(self):
        draft = "딜 잎이 키트 위로 뻗어 있어요.\n딜 잎 끝이 가늘고 길어요.\n잎이 많아요."
        self.assertEqual(check(self.state(), draft)["draft_text"], draft)
        short = "잎이 많아요.\n오늘은 잎이 많아요."  # 8자보다 짧은 줄은 들어 있어도 같은 문장으로 보지 않는다
        self.assertEqual(graph._drop_duplicate_lines(short), short)


class GuideUnitTests(unittest.TestCase):
    """정보 칸: 지금 식물 모습은 한 칸, 정보가 하나면 한 문장. Phase 4: 비교는 선택(예전: 비교가 있으면 꼭 쓰기)."""

    def test_single_unit_is_one_sentence(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", previous="2026-11-27",
                           photos=[photo("딜이 심긴 키트가 기기 안에서 자라고 있어요.", "plant")], stage_reason="딜 잎이 키트 위로 뻗어 있어요")
        guide = graph.draft_request(state)["guide"]
        # V2.2(2026-12-19): 필수 칸은 식물 모습 하나 그대로, 선택 마무리 칸이 더해져 1문장 → 1~2문장
        # 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 1문장(칸도 식물 모습 하나)
        self.assertEqual(guide["문장 수"], "1문장")
        self.assertEqual(len(guide["쓸 수 있는 정보"]), 1)
        self.assertFalse(any(unit.startswith("선택 마무리:") for unit in guide["쓸 수 있는 정보"]))

    def test_first_reached_comparison_is_optional(self):
        observation = {"record_date": "2026-11-21", "stage_reason": "키트의 모든 구멍이 비어 있어요"}
        state = make_state(record_date="2026-11-25", step="sprout", base_step="wait", previous="2026-11-21", observation=observation,
                           photos=[photo("아이가 돋보기를 들고 싹을 보고 있어요.")], stage_reason="키트의 여러 구멍에서 떡잎이 올라왔어요")
        request = graph.draft_request(state)
        guide = request["guide"]
        # 예전 기대: 꼭 쓸 것 "지난 기록과 달라진 점", 3~4문장(식물 모습·달라진 점·아이 행동·날짜)
        # Phase 4: 지난 기록 모습은 날 수 없이 넘기고 선택 칸으로만. 날짜 칸 없음. 아이 행동·식물 모습 2칸 + 선택 1 → 2~3문장
        # V2.1(2026-12-18 최종 후보): 비교는 여전히 선택 칸이고, 꼭 쓸 것은 처음 눈에 띈 모습 하나뿐(지난 기록과의 차이 아님).
        # 처음 모습 칸이 더해지고 V2 분량으로 돌아가 3~4문장
        self.assertEqual(request["facts"]["지난 기록 모습"], "키트의 모든 구멍이 비어 있어요")
        self.assertEqual(guide["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertTrue(any(unit.startswith("선택: 지난 모습 하나") for unit in guide["쓸 수 있는 정보"]))
        self.assertEqual(guide["문장 수"], "3~4문장")


class PromptTests(unittest.TestCase):
    """프롬프트 길이와 자리표시자. Phase 2.2 템플릿은 4,985자였다."""

    def test_template_is_shorter_and_has_all_slots(self):
        template = PROMPT.read_text(encoding="utf-8")
        self.assertLess(len(template), 4985)
        for slot in ("{guide}", "{analysis}", "{step}", "{facts}", "{parent_context}", "{recent_diaries}", "{retry_feedback}", "{tone}"):
            self.assertIn(slot, template)
        self.assertNotIn("장면 유형별 쓰는 방법", template)  # 장면별 설명은 작성 안내 한 줄로 합쳤다
        prompt, _ = render_prompt(graph.draft_request(make_state()))
        self.assertIn("반드시 `{아이}`로", prompt)


class InstrumentationTests(unittest.TestCase):
    """새 다시 쓰기 이유도 계측 코드로만 남는다."""

    def test_retry_code_logged_without_text(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("아이가 먹으려 하고 있어요.")])
        feedback = check(state, "{아이}가 잎을 맛보았어요.")["draft_feedback"]
        lines = []
        models = SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(
            parsed=SimpleNamespace(lines=["잎이 초록빛이에요."]), prompt_feedback=None, candidates=[], usage_metadata=None))
        with patch.object(vision, "get_gemini_client", return_value=SimpleNamespace(models=models)), \
                patch.object(vision, "get_gemini_model", return_value="test-model"), \
                patch.object(graph, "_progress", return_value=True), \
                patch.object(timing, "_write", lines.append), \
                patch.dict(os.environ, {"DIARY_TIMING_LOG": "true"}):
            with timing.trace("worker_analysis", mode="roadmap"):
                graph.write_draft({**state, "draft_attempt": 1, "draft_feedback": feedback})
        event = json.loads(lines[-1])
        span = [s for s in event["spans"] if s["stage"] == "gemini_draft"][0]
        self.assertEqual((span["call"], span["retry_reason_code"]), ("auto_rewrite", "unsupported_detail"))
        self.assertNotIn("하려는 모습", json.dumps(event, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
