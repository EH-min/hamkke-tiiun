"""Phase 2 일기 품질 개선 회귀 테스트 (research/diary-v2/02-draft-quality.md 8절).

Gemini는 부르지 않는다. 초안 문장은 (1) held-out 실측 최종 일기(fixtures/heldout_name_day_regressions.json, 실제 Gemini 결과)
(2) 규칙을 확인하려고 사람이 쓴 모의 응답 두 가지다. 테스트 이름에 어느 쪽인지 남긴다.
"""
import json
from datetime import date, timedelta
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent import graph, vision
from app.services import timing
from app.services.kits import build_cultivation_schedule, get_kit

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "heldout_name_day_regressions.json"
TEMPLATES = Path(__file__).resolve().parents[1] / "config" / "roadmap_templates.json"


def make_state(
    kit_id="vitamin_greens", planted="2026-11-12", record_date="2026-11-12", step="plant", base_step="plant",
    trusted=True, photos=(), stage_reason="씨앗 키트의 구멍이 비어 있어요", activities=("observe",), tone="parent",
    previous=None, observation=None, change=None, parent_context="", user=None, mode="roadmap", **extra,
):
    kit = get_kit(kit_id)
    analysis = {"activities": list(activities), "photos": [dict(photo) for photo in photos]}
    if stage_reason and trusted:
        analysis["stage_reason"] = stage_reason
    if change:
        analysis["change"] = change
    state = {
        "mode": mode,
        "record": {"record_date": record_date, "kind": "roadmap"},
        "user": {"tone": tone, **(user or {})},
        "cultivation": {
            "kit_id": kit_id, "plant_name": kit["plant_name"], "plant_type": kit["plant_type"], "planted_at": planted,
            "current_step": base_step, "step_done_at": {}, "schedule": build_cultivation_schedule(kit),
        },
        "step": step, "base_step": base_step, "stage_trusted": trusted, "previous_record_date": previous,
        "previous_observation": observation, "analysis": analysis, "parent_context": parent_context, "recent_diaries": [],
    }
    state.update(extra)
    return state


def photo(description, subject="both", **extra):
    return {"index": 0, "relevant": True, "subject": subject, "plant_closeup": subject == "plant", "description": description, **extra}


def check(state, draft, attempt=1):
    return graph.check_draft({**state, "draft_candidate": draft, "draft_attempt": attempt})


class ZeroDayTests(unittest.TestCase):
    """1. 0일째 방지. held-out B01 실측 3건(실제 Gemini 결과)과 모의 응답."""

    def test_heldout_zero_day_drafts_become_planting_day(self):
        cases = [case for case in json.loads(FIXTURES.read_text(encoding="utf-8"))["cases"] if "zero_day" in case["kinds"]]
        self.assertEqual(len(cases), 3)
        for case in cases:
            with self.subTest(source=case["source"]):
                state = make_state(kit_id=case["kit_id"], planted=case["planted_at"], record_date=case["record_date"])
                self.assertEqual(graph.draft_facts(state)["심은 지 며칠째"], "심은 날")
                result = check(state, case["draft"])
                self.assertTrue(result["draft_valid"])
                self.assertNotIn("0일째", result["draft_text"])
                self.assertIn("심은 날", result["draft_text"])

    def test_mock_other_planting_day_forms(self):
        state = make_state()
        for draft, expected in {
            "비타민을 심은 지 1일째, 키트가 비어 있어요.": "비타민을 심은 날, 키트가 비어 있어요.",
            "오늘은 비타민을 심은 지 0일째예요.": "오늘은 비타민을 심은 날이에요.",
        }.items():
            with self.subTest(draft=draft):
                self.assertEqual(check(state, draft)["draft_text"], expected)
        # 심은 날에는 "0일째"가 심은 날로 분명하다(Phase 2.1부터 지우지 않고 고친다)
        result = check(state, "키트가 비어 있어요.\n오늘이 바로 0일째예요.")
        self.assertEqual(result["draft_text"], "키트가 비어 있어요.\n오늘이 바로 심은 날이에요.")
        # 심은 날이 아닌 날의 "0일째"(있을 수 없는 날)는 그 줄만 뺀다(Phase 2.1~4와 같음. Phase 4.1은 일차를 계산해 고쳤다)
        ordinary = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        result = check(ordinary, "잎이 초록빛이에요.\n오늘이 바로 0일째예요.")
        self.assertEqual(result["draft_text"], "잎이 초록빛이에요.")
        # 심은 날에도 뒤에 말이 붙으면 바꾸지 않는다(문장이 깨지지 않게). "1일째가 되는 날"은 틀린 날이 아니다
        self.assertEqual(check(state, "비타민을 심은 지 1일째가 되는 날이에요.")["draft_text"], "비타민을 심은 지 1일째가 되는 날이에요.")

    def test_mock_day_numbers_are_left_as_written(self):
        # 처음 새싹(심은 지 14일째, 지난 기록 뒤 4일). Phase 4부터 이 날에도 날 수를 사실값으로 넘기지 않는다.
        # 기대값 변화: P3.2까지는 사실값으로 고침 → Phase 4는 지우거나 다시 쓰기(day_count) → Phase 4.1은 기록 날짜로 계산해
        # 숫자를 고침 → Phase 4.2: 날짜를 쓰지 않게 하는 일은 프롬프트가 맡고, 초안의 날짜 말은 고치지도 지우지도 않는다
        state = make_state(record_date="2026-11-25", step="sprout", base_step="wait", previous="2026-11-21",
                           stage_reason="몇 칸에서 떡잎이 올라왔어요")
        facts = graph.draft_facts(state)
        self.assertNotIn("심은 지 며칠째", facts)
        self.assertNotIn("지난 기록 뒤 일수", facts)
        for draft in ("비타민을 심은 지 13일째, 떡잎이 올라왔어요.", "6일 만에 보니 떡잎이 올라왔어요.",
                      "심은 지 10일 만에 떡잎이 올라왔어요.\n떡잎이 연두색이에요."):
            with self.subTest(draft=draft):
                self.assertEqual(check(state, draft), {"draft_valid": True, "draft_text": draft})


class DayNumberPhase21Tests(unittest.TestCase):
    """Phase 2.1 독립 리뷰 재현: 재배 일차·재배 경과일·직전 기록 경과일을 섞어 고치던 오류 (모의 응답)."""

    # Phase 4.2: 재배 일차·재배 경과일·기록 간격을 고치던 규칙(_normalize_day_numbers → Phase 4.1 _normalize_dates)을 없앴다.
    # Phase 2.1 반례(공백 수에 따라 재배 경과일이 직전 기록 경과일로 바뀌던 일)는 이제 어느 숫자도 바꾸지 않으므로 생기지 않는다
    STATE = make_state(record_date="2026-11-25", step="sprout", base_step="wait", previous="2026-11-21",
                       observation={"record_date": "2026-11-21", "stage_reason": "구멍이 비어 있어요"},
                       stage_reason="몇 칸에서 떡잎이 올라왔어요")

    def test_day_numbers_are_never_rewritten(self):
        for text in ("심은 지 13일 만에 떡잎이 보여요.", "심은 지  10일 만에 떡잎이 보여요.", "심은지 9일이 지났어요.",
                     "심은 지 12일째예요.\n심은 지  6일이 지났어요.\n6일 만에 다시 봤어요."):
            with self.subTest(text=text):
                self.assertEqual(graph.normalize_draft(text, self.STATE), text)

    def test_free_record_zero_day_is_not_accepted(self):
        free = {"mode": "free", "record": {"kind": "free", "record_date": "2026-12-01"}, "user": {"tone": "parent"},
                "analysis": {"photos": [photo("상추 잎이 보여요.", "plant")]}}
        first = graph.check_draft({**free, "draft_candidate": "오늘은 0일째예요.", "draft_attempt": 1})
        self.assertFalse(first["draft_valid"])
        self.assertEqual(graph.draft_retry_reason(first["draft_feedback"]), "day_count")
        last = graph.check_draft({**free, "draft_candidate": "오늘은 0일째예요.", "draft_attempt": 3})
        self.assertEqual(last, {"draft_valid": False, "error_code": "AI_ERROR"})
        kept = graph.check_draft({**free, "draft_candidate": "상추 잎이 초록빛이에요.\n오늘은 0일째예요.", "draft_attempt": 1})
        self.assertEqual(kept, {"draft_valid": True, "draft_text": "상추 잎이 초록빛이에요."})

    def test_normal_ordinals_are_not_zero_day(self):
        for n in (1, 10, 20, 30, 100):
            with self.subTest(n=n):
                text = f"심은 지 {n}일째예요."
                self.assertFalse(graph.ZERO_DAY.search(text))
                self.assertEqual(graph._drop_zero_day_lines(text), text)
                # 심은 날(1일째)만 "심은 날"로 바꾸고, 다른 날은 그대로 둔다
                day_state = make_state(record_date=(date(2026, 11, 12) + timedelta(days=n - 1)).isoformat(), step="leaf", base_step="leaf")
                expected = text if n != 1 else "심은 날이에요."
                self.assertEqual(graph.normalize_draft(text, day_state), expected)

    def test_kst_facts_unchanged(self):
        # 날짜 계산은 그대로 record_date − planted_at + 1 (기록 날짜는 KST 날짜 문자열). Phase 4: 일기에는 심은 날만 넘긴다
        # (예전 기대: 처음 새싹 날 "14일째"·"4일 만" → 지금: 두 값 모두 넘기지 않음)
        planting_day = make_state(record_date="2026-11-12", step="plant", base_step="plant")
        self.assertEqual(graph.draft_facts(planting_day)["심은 지 며칠째"], "심은 날")
        state = make_state(record_date="2026-11-25", step="sprout", base_step="wait", previous="2026-11-21")
        self.assertNotIn("심은 지 며칠째", graph.draft_facts(state))
        self.assertNotIn("지난 기록 뒤 일수", graph.draft_facts(state))


class ChildToneFirstPersonTests(unittest.TestCase):
    """Phase 2.1 독립 리뷰 재현: tone=child·자유 기록·식물만 사진·설명에 아이 없음 (모의 응답)."""

    def state(self):
        return {"mode": "free", "record": {"kind": "free", "record_date": "2026-12-01"}, "user": {"tone": "child"},
                "analysis": {"photos": [photo("상추 잎이 키트 위에 보여요.", "plant")]}}

    def test_first_person_actions_are_blocked(self):
        for line in ("내가 상추를 만졌어요.", "오늘 아침 내가 물을 줬어요.", "오늘 집에서 나는 상추를 만졌어요.",
                     "어제보다 큰 잎을 내가 만졌어요.", "저는 오늘 물을 부었어요."):
            with self.subTest(line=line):
                self.assertTrue(graph._first_person(line))
                result = check(self.state(), "상추 잎이 초록빛이에요.\n" + line)
                self.assertEqual(result["draft_text"], "상추 잎이 초록빛이에요.")

    def test_plant_sentences_with_verb_naneun_are_kept(self):
        for line in ("잎이 나는 모습이에요.", "새싹이 나는 모습을 볼 수 있어요.", "작은 잎이 나는 중이에요.",
                     "줄기에서 새 잎이 나는 모습이에요.", "꽃에서 나는 향이 좋아요.", "새로 나는 잎이 보여요."):
            with self.subTest(line=line):
                self.assertFalse(graph._first_person(line))
                self.assertEqual(check(self.state(), line), {"draft_valid": True, "draft_text": line})

    def test_parent_tone_does_not_use_first_person_rule(self):
        parent = {**self.state(), "user": {"tone": "parent"}}
        # Phase 2.3 리뷰 수정 뒤 "물을 줬어요"는 설명에 물 주기가 없으면 다시 쓰기 대상이라, 검사 목록 밖 동작으로 바꿨다
        self.assertEqual(check(parent, "잎이 초록빛이에요.\n오늘 아침 내가 잎을 만졌어요.")["draft_text"],
                         "잎이 초록빛이에요.\n오늘 아침 내가 잎을 만졌어요.")


class LengthPolicyTests(unittest.TestCase):
    """Phase 2.1 분량 정책: 주요 장면별 목표 우선, 근거 칸 수가 상한.
    Phase 2.3: 지금 식물 모습은 stage_reason·사진 설명이 몇 개든 한 칸, 날짜(며칠째)는 한 칸으로 센다(같은 모습 반복 방지)."""

    def test_major_growth_stage_is_three_to_four(self):
        first_leaf = make_state(record_date="2026-12-04", step="leaf", base_step="sprout", previous="2026-12-01",
                                photos=[photo("아이가 손가락으로 잎을 가리키고 있어요."), photo("본잎이 여러 장 났어요.", "plant")],
                                stage_reason="본잎이 여러 장 올라왔어요")
        # Phase 4: 주요 성장 단계도 2~3문장(권장)이고 날짜 칸이 없었다(2칸 → 2문장, 메모까지 2~3문장).
        # V2.1(2026-12-18 최종 후보): V2 분량(3~4문장)으로 돌아가고 처음 눈에 띈 모습 칸이 더해진다.
        # 아이 행동·식물 모습·처음 모습 3칸 → 3문장, 메모까지 3~4문장. 날짜 칸은 여전히 없다
        # V2.2(2026-12-19): 선택 마무리 칸이 더해져 상한이 하나 늘었다(3문장 → 3~4문장). 하한(필수 3칸)은 그대로다
        guide = graph.draft_request(first_leaf)["guide"]
        self.assertEqual(guide["문장 수"], "3~4문장")
        self.assertEqual(guide["길이"], "90~130자 안팎(근거가 모자라면 더 짧게)")
        self.assertTrue(any(unit.startswith("선택 마무리:") for unit in guide["쓸 수 있는 정보"]))
        self.assertFalse(any("며칠째" in unit or "날짜" in unit for unit in guide["쓸 수 있는 정보"]))
        with_memo = {**first_leaf, "parent_context": "할머니께 사진을 보냈어요"}
        self.assertEqual(graph.draft_request(with_memo)["guide"]["문장 수"], "3~4문장")

    def test_plant_only_with_comparison_is_three_and_without_is_short(self):
        observation = {"record_date": "2026-11-20", "stage_reason": "떡잎만 보여요"}
        compared = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", previous="2026-11-20",
                              observation=observation, photos=[photo("본잎이 키트 위로 퍼져 있어요.", "plant")],
                              stage_reason="본잎이 키트를 덮어요")
        request = graph.draft_request(compared)
        guide = request["guide"]
        # Phase 4: 단계를 처음 달성하지 않은 보통 관찰 날에는 일주일 넘게 지나도 지난 기록 모습을 넘기지 않는다(기본 생략).
        # 예전 기대: 식물 비교형(C) 2문장 + 꼭 쓸 것 "지난 기록과 달라진 점" → 지금: 성장 발견형(A) 1문장, 꼭 쓸 것 없음
        self.assertNotIn("지난 기록 모습", request["facts"])
        # V2.2(2026-12-19): 필수 칸은 식물 모습 하나 그대로이고 선택 마무리 칸이 더해져 1문장 → 1~2문장. 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 1문장
        self.assertEqual((guide["장면"][0], guide["문장 수"]), ("A", "1문장"))
        self.assertNotIn("꼭 쓸 것", guide)
        plain = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", trusted=False,
                           photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(graph.draft_request(plain)["guide"]["문장 수"], "1문장")  # 필수 정보가 하나면 한 문장(보통 날은 마무리 칸 없음, 2026-12-20)


class ProductNameTests(unittest.TestCase):
    """2. 상품명 표기. held-out 실측 31건(실제 Gemini 결과)."""

    def test_heldout_product_name_drafts_are_normalized(self):
        cases = [case for case in json.loads(FIXTURES.read_text(encoding="utf-8"))["cases"] if "product_name" in case["kinds"]]
        self.assertEqual(len(cases), 31)
        for case in cases:
            with self.subTest(source=case["source"]):
                state = make_state(kit_id=case["kit_id"], planted=case["planted_at"], record_date=case["record_date"],
                                   step="leaf", base_step="leaf", trusted=False)
                text = graph.normalize_draft(case["draft"], state)
                self.assertNotIn("메리골드(주황색)", text)
                self.assertIn("주황색 메리골드", text)
                for wrong in ("주황색 메리골드이 ", "주황색 메리골드을 ", "주황색 메리골드은 ", "주황색 메리골드과 "):
                    self.assertNotIn(wrong, text)

    def test_particles_follow_new_name(self):
        name = "메리골드(주황색)"
        for before, after in {
            "메리골드(주황색)이 피었어요.": "주황색 메리골드가 피었어요.",
            "메리골드(주황색)을 심었어요.": "주황색 메리골드를 심었어요.",
            "메리골드(주황색)은 키가 커요.": "주황색 메리골드는 키가 커요.",
            "메리골드(주황색)에 꽃봉오리가 생겼어요.": "주황색 메리골드에 꽃봉오리가 생겼어요.",
        }.items():
            with self.subTest(before=before):
                self.assertEqual(graph.normalize_plant_name(before, name), after)
        self.assertEqual(graph.normalize_plant_name("천수국(혼합색)으로 채웠어요.", "천수국(혼합색)"), "여러 색 천수국으로 채웠어요.")
        self.assertEqual(graph.normalize_plant_name("방울토마토(노란색)과 함께", "방울토마토(노란색)"), "노란색 방울토마토와 함께")


class KitNameTests(unittest.TestCase):
    """3. 17종 식별·저장 이름 유지."""

    def test_all_kits(self):
        kits = json.loads(TEMPLATES.read_text(encoding="utf-8"))["kits"]
        self.assertEqual(len(kits), 17)
        names = {}
        for template in kits:
            kit = get_kit(template["kit_id"])
            raw = kit["plant_name"]
            diary = graph.diary_plant_name(raw)
            names[template["kit_id"]] = diary
            self.assertNotIn("(", diary)
            if "(" in raw:
                color = raw[raw.index("(") + 1:-1]
                self.assertIn("여러 색" if color == "혼합색" else color, diary)  # 품종 구분을 지우지 않는다
                self.assertIn(raw[:raw.index("(")], diary)
            else:
                self.assertEqual(diary, raw)
        self.assertEqual(len(set(names.values())), 17)  # 서로 다른 이름 그대로
        self.assertEqual(names["marigold_orange"], "주황색 메리골드")
        self.assertEqual(names["yellow_cherry_tomato"], "노란색 방울토마토")

    def test_stored_values_are_not_changed(self):
        state = make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-11-11", step="leaf", base_step="leaf",
                           photos=[photo("메리골드(주황색) 잎이 자라고 있어요.", "plant")], stage_reason="메리골드(주황색) 잎이 여러 장이에요")
        before = json.dumps(state, ensure_ascii=False, sort_keys=True)
        request = graph.draft_request(state)
        check(state, "메리골드(주황색) 잎이 여러 장이에요.")
        self.assertEqual(json.dumps(state, ensure_ascii=False, sort_keys=True), before)  # 저장될 분석·재배 값은 그대로
        self.assertEqual(state["cultivation"]["plant_name"], "메리골드(주황색)")
        self.assertEqual(state["cultivation"]["kit_id"], "marigold_orange")
        self.assertEqual(request["facts"]["식물 이름"], "주황색 메리골드")
        self.assertEqual(request["analysis"]["photos"][0]["description"], "주황색 메리골드 잎이 자라고 있어요.")
        self.assertEqual(request["analysis"]["stage_reason"], "주황색 메리골드 잎이 여러 장이에요")


class AbsentChildTests(unittest.TestCase):
    """4. 사진에 없는 아이 행동 방지, 8. 식물 단독 사진에 아이 행동 미생성 (모의 응답)."""

    def plant_only(self, **kwargs):
        return make_state(record_date="2026-12-01", step="leaf", base_step="leaf",
                          photos=[photo("잎이 키트 위로 자라 있어요.", "plant")], stage_reason="잎이 키트를 덮어요", **kwargs)

    def test_parent_tone_child_action_dropped(self):
        result = check(self.plant_only(), "비타민 잎이 키트 위로 자라 있어요.\n{아이}가 물을 부었어요.")
        self.assertEqual(result["draft_text"], "비타민 잎이 키트 위로 자라 있어요.")

    def test_child_tone_first_person_dropped(self):
        result = check(self.plant_only(tone="child"), "비타민 잎이 키트 위로 자라 있어요.\n오늘은 내가 물을 줬어요.")
        self.assertEqual(result["draft_text"], "비타민 잎이 키트 위로 자라 있어요.")

    def test_plant_only_guide(self):
        guide = graph.draft_request(self.plant_only())["guide"]
        self.assertTrue(guide["장면"].startswith("A"))
        # Phase 2.3: 식물 모습 한 칸뿐(Phase 2.2까지 2문장, 둘째 문장이 반복). V2.2(2026-12-19): 식물 모습은 여전히 한 칸이고
        # 둘째 문장은 선택 마무리 칸만 될 수 있어 1문장 → 1~2문장. 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 1문장
        self.assertEqual(guide["문장 수"], "1문장")
        self.assertEqual(sum(1 for unit in guide["쓸 수 있는 정보"] if unit.startswith("오늘 식물 모습")), 1)
        self.assertTrue(any("사진에 아이가 없습니다" in item for item in guide["쓰지 않을 것"]))
        self.assertFalse(any("아이의 행동" in item for item in guide["쓸 수 있는 정보"]))

    def test_description_conflicting_with_subject_keeps_action(self):
        # 분류는 plant인데 설명에 아이 행동이 있으면 실제 행동일 수 있어 지우지 않는다
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf",
                           photos=[photo("아이가 잎에 물을 뿌리고 있어요.", "plant")])
        self.assertIn("{아이}가 잎에 물을 뿌렸어요.", check(state, "잎이 초록빛이에요.\n{아이}가 잎에 물을 뿌렸어요.")["draft_text"])


class SubjectTests(unittest.TestCase):
    """5. 아이·부모 주체 구분."""

    def test_description_clauses(self):
        clauses = graph._description_clauses("다른 사람의 손이 새싹을 자르고 아이가 옆에서 지켜보고 있어요.")
        self.assertEqual([subject for _, subject in clauses][:2], ["other", "child"])
        self.assertEqual(graph._description_clauses("아이의 손이 물을 붓고 있어요.")[0][1], "child")

    def test_other_person_action_is_not_child_action(self):
        state = make_state(record_date="2026-11-28", step="sprout", base_step="sprout",
                           photos=[photo("다른 사람의 손이 가위로 새싹을 자르고 아이가 옆에서 지켜보고 있어요.")],
                           activities=("thinning",))
        evidence = graph.scene_evidence(state, graph.draft_request(state)["analysis"])
        self.assertEqual(evidence["child_actions"], 0)
        self.assertTrue(evidence["other_action"])
        guide = graph.draft_request(state)["guide"]
        self.assertTrue(guide["장면"].startswith("D"))
        # Phase 3: 손만 보이면 "누군가"로 옮기지 않고 주어 없이 쓰도록 안내 문구를 바꿨다(사진 설명체 줄이기)
        self.assertTrue(any(item.startswith("다른 사람의 행동(아이와 다른 문장에") for item in guide["쓸 수 있는 정보"]))


class KeptActionTests(unittest.TestCase):
    """6. 손가락 가리키기 보존, 7. 돋보기 관찰 보존 (모의 응답). 향 맡기·자 대기도 보존한다."""

    def state(self, description):
        return make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo(description)])

    def test_pointing_is_kept(self):
        draft = "새 잎이 났어요.\n{아이}가 손가락으로 새 잎을 가리키며 살펴봤어요."
        self.assertEqual(check(self.state("아이가 손가락으로 잎을 가리키고 있어요."), draft)["draft_text"], draft)

    def test_magnifier_and_other_looking_actions_are_kept(self):
        for description, line in (
            ("아이가 돋보기로 잎을 들여다보고 있어요.", "{아이}가 돋보기로 잎을 가까이 들여다봤어요."),
            ("아이가 잎에 코를 대고 냄새를 맡고 있어요.", "{아이}가 잎에 코를 대고 냄새를 맡으며 살펴봤어요."),
            ("아이가 자를 대고 높이를 보고 있어요.", "{아이}가 자로 딜의 높이를 살펴봤어요."),
        ):
            with self.subTest(line=line):
                draft = "잎이 초록빛이에요.\n" + line
                self.assertEqual(check(self.state(description), draft)["draft_text"], draft)
                guide = graph.draft_request(self.state(description))["guide"]
                self.assertTrue(guide["장면"].startswith("B"), guide)

    def test_look_only_still_dropped(self):
        draft = "잎이 초록빛이에요.\n{아이}가 잎을 가만히 바라봤어요."
        self.assertEqual(check(self.state("아이가 식물을 살펴보고 있어요."), draft)["draft_text"], "잎이 초록빛이에요.")


class UnsupportedChangeTests(unittest.TestCase):
    """9. 과거 근거 없는 변화 방지."""

    def test_change_only_event_kinds_on_trusted_days(self):
        sprouted = {"kind": "sprouted", "text": "빈 칸이던 자리에 싹이 텄어요.", "confidence": 0.9}
        trusted = make_state(record_date="2026-11-25", step="sprout", base_step="wait", change=sprouted)
        self.assertEqual(graph.draft_request(trusted)["analysis"]["change"], {"kind": "sprouted", "text": "빈 칸이던 자리에 싹이 텄어요."})
        untrusted = make_state(record_date="2026-11-25", step="wait", base_step="wait", trusted=False, change=sprouted)
        self.assertNotIn("change", graph.draft_request(untrusted)["analysis"])
        for kind in ("grew", "similar"):
            grew = make_state(record_date="2026-11-25", step="sprout", base_step="wait",
                              change={"kind": kind, "text": "더 자랐어요.", "confidence": 0.9})
            self.assertNotIn("change", graph.draft_request(grew)["analysis"])

    def test_no_comparison_basis_is_in_guide(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        guide = graph.draft_request(state)["guide"]
        self.assertTrue(any("견줄 근거가 없습니다" in item for item in guide["쓰지 않을 것"]))

    def test_state_expression_is_not_growth_claim_but_change_is(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", trusted=False,
                           photos=[photo("잎이 키트 위에 있어요.", "plant")])
        self.assertTrue(check(state, "비타민 잎이 키트 위로 자라 있어요.")["draft_valid"])
        result = check(state, "비타민 잎이 지난번보다 더 자랐어요.")
        self.assertFalse(result["draft_valid"])
        self.assertEqual(graph.draft_retry_reason(result["draft_feedback"]), "growth")


class HarvestThinningTests(unittest.TestCase):
    """10. 수확·솎아주기 판단 유지."""

    def test_thinning_before_harvest_is_not_harvest_scene(self):
        state = make_state(record_date="2026-11-28", step="sprout", base_step="sprout",
                           photos=[photo("아이가 가위로 작은 새싹을 자르고 있어요.")], activities=("thinning", "harvest_taste"))
        request = graph.draft_request(state)
        self.assertNotIn("harvest_taste", request["analysis"]["activities"])
        self.assertFalse(request["guide"]["장면"].startswith("E"))

    def test_first_harvest_and_flower_kits(self):
        harvest = make_state(record_date="2026-12-19", step="harvest", base_step="leaf",
                             photos=[photo("아이가 잎을 맛보고 있어요."), photo("잎이 가득한 키트가 있어요.", "plant")],
                             activities=("harvest_taste",), stage_reason="잎이 키트를 덮어요")
        guide = graph.draft_request(harvest)["guide"]
        self.assertTrue(guide["장면"].startswith("E"))
        # Phase 4: 처음 수확은 쓸 수 있는 정보(아이 행동·식물 모습) 2칸까지만 썼다(2문장, 메모가 있으면 3문장).
        # V2.1(2026-12-18 최종 후보): 처음 수확은 4문장 목표이고 처음 눈에 띈 모습 칸이 더해진다.
        # 3칸 → 3문장, 메모까지 4문장. 꼭 쓸 것은 수확한 모습 하나이고 시점은 단정하지 않는다
        # V2.2(2026-12-19): 선택 마무리 칸으로 상한만 하나 늘었다(3문장 → 3~4문장). 처음 수확의 장면 상한 4는 그대로다
        self.assertEqual(guide["문장 수"], "3~4문장")
        self.assertEqual(guide["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 사진에 남긴 수확). 시점은 단정하지 않습니다."])
        self.assertEqual(graph.draft_request({**harvest, "parent_context": "할머니와 나눠 먹었어요"})["guide"]["문장 수"], "4문장")
        flower = make_state(kit_id="marigold_orange", planted="2026-11-01", record_date="2026-12-06", step="harvest",
                            base_step="leaf", photos=[photo("주황색 꽃이 피어 있어요.", "plant")], stage_reason="꽃이 피었어요")
        self.assertTrue(graph.draft_request(flower)["guide"]["장면"].startswith("A"))  # 꽃 키트는 맛보기가 없으면 수확 회상형이 아니다


class FakeModels:
    def __init__(self, lines):
        self.lines = lines
        self.prompts = []

    def generate_content(self, model, contents, config=None):
        self.prompts.append(contents)
        return SimpleNamespace(parsed=SimpleNamespace(lines=self.lines), prompt_feedback=None, candidates=[], usage_metadata=None)


def render_prompt(request, lines=("잎이 초록빛이에요.",)):
    models = FakeModels(list(lines))
    with patch.object(vision, "get_gemini_client", return_value=SimpleNamespace(models=models)), \
            patch.object(vision, "get_gemini_model", return_value="test-model"):
        text = vision.draft_diary(**request)
    return models.prompts[0], text


class PrivacyTests(unittest.TestCase):
    """11. 호칭·이름 마스킹 유지."""

    def test_names_never_reach_prompt_or_guide(self):
        user = {"call_name": "하린이", "child_name": "김하린"}
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", user=user,
                           photos=[photo("아이가 물을 붓고 있어요.")], parent_context="하린이가 오늘 물을 줬어요")
        request = graph.draft_request(state)
        prompt, _ = render_prompt(request)
        for name in ("하린", "김하린"):
            self.assertNotIn(name, prompt)
            self.assertNotIn(name, json.dumps(request["guide"], ensure_ascii=False))
        self.assertIn("{아이}가 오늘 물을 줬어요", prompt)

    def test_real_name_in_draft_still_caught_on_plant_only_day(self):
        user = {"call_name": "하린이", "child_name": "김하린"}
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", user=user,
                           photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(state, "잎이 초록빛이에요.\n하린이가 물을 부었어요.")["draft_text"], "잎이 초록빛이에요.")


class ToneTests(unittest.TestCase):
    """12. 아이 시점·부모 시점 호환 (모의 응답)."""

    def test_both_tones_render_and_pass(self):
        for tone, label in (("parent", "보호자 시점"), ("child", "아이 시점")):
            with self.subTest(tone=tone):
                state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", tone=tone,
                                   photos=[photo("아이가 물을 붓고 있어요.")])
                prompt, _ = render_prompt(graph.draft_request(state))
                self.assertIn(f"말투는 {label}입니다", prompt)
                self.assertNotIn("{tone}", prompt)

    def test_child_tone_look_only_dropped_but_verb_nanun_kept(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", tone="child",
                           photos=[photo("아이가 식물을 살펴보고 있어요.")])
        result = check(state, "새 잎이 나는 자리가 보여요.\n나는 잎을 가만히 바라봤어요.")
        self.assertEqual(result["draft_text"], "새 잎이 나는 자리가 보여요.")
        parent = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(parent, "새 잎이 나는 자리가 보여요.")["draft_text"], "새 잎이 나는 자리가 보여요.")


class NoRetryForLengthTests(unittest.TestCase):
    """13. 짧다는 이유로 재호출하지 않음. 그리고 금지 표현이 어차피 빠질 줄에만 있으면 다시 쓰지 않는다."""

    def test_one_sentence_on_major_scene_is_accepted(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf",
                           photos=[photo("아이가 물을 붓고 있어요."), photo("잎이 무성해요.", "plant")])
        # V2.2(2026-12-19): 선택 마무리 칸으로 2문장 → 2~3문장. 2026-12-20: 선택 마무리는 처음 달성한 날·첫 수확 날에만 있어 보통 날은 다시 2문장. 안내보다 짧아도 다시 쓰지 않는 것은 그대로다
        self.assertEqual(graph.draft_request(state)["guide"]["문장 수"], "2문장")
        self.assertEqual(check(state, "{아이}가 물을 부었어요."), {"draft_valid": True, "draft_text": "{아이}가 물을 부었어요."})

    def test_banned_phrase_in_droppable_line_does_not_retry(self):
        # held-out 재작성 5건의 원인("식물을 살펴봤어요")은 보기만 한 아이 줄에 있었다
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("아이가 식물을 살펴보고 있어요.")])
        result = check(state, "잎이 초록빛이에요.\n{아이}가 웃으며 식물을 살펴봤어요.")
        self.assertEqual(result, {"draft_valid": True, "draft_text": "잎이 초록빛이에요."})
        kept = check(state, "잎이 초록빛이에요.\n{아이}가 물을 주며 식물을 살펴봤어요.")
        self.assertFalse(kept["draft_valid"])  # 남는 줄에 있으면 지금처럼 다시 쓴다
        self.assertEqual(graph.draft_retry_reason(kept["draft_feedback"]), "banned")

    def test_broken_lines_are_joined(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(state, "비타민 잎이 조명\n가까이까지 올라왔어요.")["draft_text"], "비타민 잎이 조명 가까이까지 올라왔어요.")

    def test_context_limited_phrases(self):
        planting = make_state(photos=[photo("아이가 키트를 넣고 있어요.")])
        draft = "키트를 넣었어요.\n이제 싹이 나오기를 같이 기다려 봐요."
        self.assertEqual(check(planting, draft)["draft_text"], draft)  # 심은 날에는 남긴다
        ordinary = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("잎이 보여요.", "plant")])
        self.assertEqual(check(ordinary, "잎이 초록빛이에요.\n앞으로 어떻게 될지 같이 기다려 봐요.")["draft_text"], "잎이 초록빛이에요.")
        twice = "키트를 넣었어요.\n소중한 추억이 생겼어요.\n행복한 시간이었어요."
        self.assertEqual(check(planting, twice)["draft_text"], "키트를 넣었어요.\n소중한 추억이 생겼어요.")  # 한 번만


class CallLabelTests(unittest.TestCase):
    """14. 자동 재작성과 사용자 다시 쓰기 구분, 15. 계측 정상(로그에 일기·설명·작성 안내 원문 없음)."""

    def run_write(self, state, attempt):
        lines = []
        models = FakeModels(["잎이 초록빛이에요."])
        with patch.object(vision, "get_gemini_client", return_value=SimpleNamespace(models=models)), \
                patch.object(vision, "get_gemini_model", return_value="test-model"), \
                patch.object(graph, "_progress", return_value=True), \
                patch.object(timing, "_write", lines.append), \
                patch.dict(os.environ, {"DIARY_TIMING_LOG": "true"}):
            with timing.trace("worker_analysis", mode=state.get("mode")):
                graph.write_draft({**state, "draft_attempt": attempt - 1})
        return json.loads(lines[-1])

    def test_labels_and_privacy(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf",
                           photos=[photo("아이가 물을 붓고 있어요.")], user={"call_name": "하린이"}, parent_context="하린이 메모")
        spans = {span["stage"]: span for span in self.run_write(state, 1)["spans"]}
        self.assertEqual(spans["gemini_draft"]["call"], "initial")
        auto = {span["stage"]: span for span in self.run_write({**state, "draft_feedback": graph.GROWTH_FEEDBACK}, 2)["spans"]}
        self.assertEqual((auto["gemini_draft"]["call"], auto["gemini_draft"]["retry_reason_code"]), ("auto_rewrite", "growth"))
        redraft = {**state, "mode": "redraft", "stage_source": "ai"}
        for key in ("base_step", "stage_trusted", "previous_record_date"):
            redraft.pop(key)
        logged = self.run_write(redraft, 1)
        self.assertEqual({s["stage"]: s for s in logged["spans"]}["gemini_draft"]["call"], "user_redraft")
        dumped = json.dumps(logged, ensure_ascii=False)
        for secret in ("하린", "물을 붓고", "잎이 초록빛", "장면", "아이 중심형"):
            self.assertNotIn(secret, dumped)


class StorageCompatibilityTests(unittest.TestCase):
    """16. 앨범·일기 저장 데이터 호환: 돌려주는 키와 draft_text 모양이 그대로다."""

    def test_check_draft_result_shape(self):
        state = make_state(record_date="2026-12-01", step="leaf", base_step="leaf", photos=[photo("아이가 물을 붓고 있어요.")])
        result = check(state, "잎이 초록빛이에요.\n{아이}가 물을 부었어요.\n잎 끝이 동그래요.")
        self.assertEqual(set(result), {"draft_valid", "draft_text"})
        self.assertIsInstance(result["draft_text"], str)
        self.assertEqual(result["draft_text"].split("\n"), ["잎이 초록빛이에요.", "{아이}가 물을 부었어요.", "잎 끝이 동그래요."])
        retry = check(state, "")
        self.assertEqual(set(retry), {"draft_valid", "draft_feedback"})

    def test_request_keys_and_schema(self):
        request = graph.draft_request(make_state())
        self.assertEqual(set(request), {"analysis", "tone", "step", "parent_context", "recent_diaries", "retry_feedback", "facts", "guide"})
        self.assertEqual(list(vision.DiaryDraft.model_fields), ["lines"])
        _, text = render_prompt(request, lines=("한 줄이에요.", "두 줄이에요."))
        self.assertEqual(text, "한 줄이에요.\n두 줄이에요.")


if __name__ == "__main__":
    unittest.main()
