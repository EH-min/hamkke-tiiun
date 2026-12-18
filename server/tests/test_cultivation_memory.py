"""Phase 3 재배 기억 회귀 테스트 (research/diary-v2/06-cultivation-memory.md).

Gemini는 부르지 않는다. 저장 기록과 초안은 규칙을 확인하려고 사람이 쓴 가짜 값이다(이름도 가짜).
여기서 통과하는 것은 "코드가 고르는 근거와 후처리"뿐이다. 모델이 재배 기억을 자연스럽게 잇는지는 실제 호출 평가로만 알 수 있다.
"""
import json
import unittest
from unittest.mock import MagicMock, patch

from agent import graph
from tests import fake_firestore
from tests.test_draft_quality import check, make_state, photo, render_prompt
from tests.test_timing import GraphHarness, spans

CID = "c1"
PLANTED = "2026-11-12"
EMPTY = "씨앗 키트의 구멍이 모두 비어 있어요."
SPROUT = "여러 구멍에서 작은 떡잎이 올라왔어요."
LEAF = "잎이 여러 장 돋아 조명 절반까지 자랐어요."


def rec(day, step, reason=None, source="ai", descriptions=(), cid=CID, **extra):
    """저장된 기록(서비스와 같은 필드 이름). 사진 경로는 프롬프트에 새지 않는지 보려고 넣는다."""
    item = {
        "record_date": day, "step": step, "stage_source": source, "status": "saved", "kind": "roadmap",
        "cultivation_id": cid,
        "photos": [{"index": i, "subject": "both", "description": text, "path": f"users/u/records/{day}/p{i}.jpg"}
                   for i, text in enumerate(descriptions)],
    }
    if reason:
        item["stage_reason"] = reason
    item.update(extra)
    return item


def with_memory(records, **kwargs):
    state = make_state(**kwargs)
    state["record"]["cultivation_id"] = CID
    state["memory_records"] = graph.memory_candidates(records, state["record"])
    return state


def planting():
    return rec(PLANTED, "plant", EMPTY, source="date", descriptions=("아이가 기기에 씨앗 키트를 넣고 있어요.",))


def first_sprout_state(records, **kwargs):
    kwargs.setdefault("photos", [photo("아이가 돋보기를 들고 싹을 보고 있어요.")])
    return with_memory(
        records, record_date="2026-11-21", step="sprout", base_step="wait", stage_reason=SPROUT,
        previous="2026-11-17", observation={"record_date": "2026-11-17", "stage_reason": "아직 구멍이 비어 있어요."}, **kwargs,
    )


class SelectionTests(unittest.TestCase):
    def test_01_planting_day_uses_no_past_record(self):
        state = with_memory([planting()], record_date=PLANTED, photos=[photo("아이가 씨앗 키트를 넣고 있어요.")])
        self.assertNotIn("재배 기억", graph.draft_facts(state))
        self.assertEqual(graph.memory_report(state)["count"], 0)

    def test_02_04_first_sprout_links_planting_day(self):
        records = [planting(), rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.")]
        state = first_sprout_state(records)
        facts = graph.draft_facts(state)
        self.assertEqual(facts["재배 기억"], f"심은 날: {EMPTY}")
        self.assertNotIn("지난 기록 모습", facts)  # 최초 기록을 우선하고 같은 '비어 있음'을 두 번 넘기지 않는다
        report = graph.memory_report(state)
        self.assertEqual((report["kinds"], report["count"], report["dropped_previous"]), (["planting"], 1, True))
        guide = graph.draft_request(state)["guide"]
        # Phase 4: 재배 기억은 선택 정보다(예전 기대: "꼭 쓸 것"에 "재배 기억과 오늘 모습 잇기").
        # V2.1(2026-12-18 최종 후보): 꼭 쓸 것은 오늘 처음 눈에 띈 모습 하나뿐이고, 재배 기억 잇기는 여전히 선택이다
        self.assertEqual(guide["꼭 쓸 것"], ["오늘 눈에 띈 모습이나 경험(처음 눈에 띈 싹). 시점은 단정하지 않습니다."])
        self.assertTrue(any(unit.startswith("선택: 지난 모습 하나") for unit in guide["쓸 수 있는 정보"]))
        self.assertNotIn("지난 모습과의 비교('지난번엔', '더 자라'): 견줄 근거가 없습니다", guide["쓰지 않을 것"])
        prompt, _ = render_prompt(graph.draft_request(state))
        self.assertIn("심은 날: ", prompt)

    def test_03_first_record_after_planting_day_is_not_called_planting_day(self):
        state = first_sprout_state([rec("2026-11-15", "wait", "아직 구멍이 비어 있어요.")])
        self.assertEqual(graph.draft_facts(state)["재배 기억"], "맨 처음 모습: 아직 구멍이 비어 있어요.")
        self.assertNotIn("심은 날", graph.draft_facts(state)["재배 기억"])

    def test_05_first_harvest_links_first_records(self):
        records = [planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-12-05", "leaf", LEAF)]
        state = with_memory(
            records, record_date="2026-12-12", step="harvest", base_step="leaf", stage_reason="잎이 조명까지 자랐어요.",
            photos=[photo("아이가 가위로 잎을 자르고 있어요.")], activities=("harvest_taste",),
            previous="2026-12-05", observation={"record_date": "2026-12-05", "stage_reason": LEAF},
        )
        report = graph.memory_report(state)
        # Phase 4: 과거 연결은 하나까지. 가장 이른 기록(심은 날)을 고르고 지난 기록 모습은 뺀다
        # (예전 기대: kinds ["planting", "first_sprout"], count 3 = 지난 기록 모습 + 2)
        self.assertEqual(report["kinds"], ["planting"])
        self.assertEqual((report["count"], report["dropped_previous"]), (1, True))
        facts = graph.draft_facts(state)
        memory = facts["재배 기억"]
        self.assertEqual(memory, f"심은 날: {EMPTY} (그날 아이가 한 일: 씨앗 키트를 넣었어요)")
        self.assertNotIn("지난 기록 모습", facts)
        # 심은 날 기록이 없으면 싹을 처음 확인한 기록 하나
        no_planting = with_memory(records[1:], record_date="2026-12-12", step="harvest", base_step="leaf",
                                  stage_reason="잎이 조명까지 자랐어요.", photos=[photo("아이가 가위로 잎을 자르고 있어요.")],
                                  activities=("harvest_taste",))
        self.assertEqual(graph.memory_report(no_planting)["kinds"], ["first_sprout"])
        # 앞서 수확한 기록이 있으면 처음 수확한 날이 아니다
        again = with_memory(records + [rec("2026-12-09", "harvest", "잎이 풍성해요.", activities=["harvest_taste"])],
                            record_date="2026-12-12", step="harvest", base_step="harvest",
                            photos=[photo("아이가 가위로 잎을 자르고 있어요.")], activities=("harvest_taste",))
        self.assertNotIn("재배 기억", graph.draft_facts(again))
        # 오늘 사진에 수확 근거가 없으면 첫 수확 기억을 넘기지 않는다
        no_evidence = with_memory(records, record_date="2026-12-12", step="harvest", base_step="leaf",
                                  stage_reason="잎이 조명까지 자랐어요.", photos=[photo("잎이 풍성해요.", "plant")])
        self.assertNotIn("planting", graph.memory_report(no_evidence)["kinds"])

    def test_06_ordinary_day_does_not_repeat_the_first_day(self):
        records = [planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-12-05", "leaf", LEAF)]
        for gap_date in ("2026-12-08", "2026-12-14"):
            with self.subTest(record_date=gap_date):
                state = with_memory(records, record_date=gap_date, step="leaf", base_step="leaf", stage_reason=LEAF,
                                    previous="2026-12-05", observation={"record_date": "2026-12-05", "stage_reason": LEAF},
                                    photos=[photo("잎이 여러 장 보여요.", "plant")])
                facts = graph.draft_facts(state)
                self.assertNotIn("재배 기억", facts)
                self.assertNotIn("심은 날", json.dumps(facts, ensure_ascii=False))

    def test_first_leaf_prefers_previous_observation(self):
        records = [planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-11-25", "sprout", "떡잎이 조금 커졌어요.")]
        state = with_memory(records, record_date="2026-11-29", step="leaf", base_step="sprout", stage_reason=LEAF,
                            previous="2026-11-25", observation={"record_date": "2026-11-25", "stage_reason": "떡잎이 조금 커졌어요."},
                            photos=[photo("잎이 여러 장 보여요.", "plant")])
        self.assertNotIn("재배 기억", graph.draft_facts(state))
        self.assertIn("지난 기록 모습", graph.draft_facts(state))
        # 직전 관찰이 없으면 싹을 처음 확인한 기록을 쓴다
        without = {**state, "previous_observation": None}
        self.assertEqual(graph.draft_facts(without)["재배 기억"], f"싹이 처음 보였을 때: {SPROUT}")


class FilteringTests(unittest.TestCase):
    def test_07_deleted_first_record_is_excluded(self):
        state = first_sprout_state([{**planting(), "delete_pending": True}, rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.")])
        memory = graph.draft_facts(state)["재배 기억"]
        self.assertNotIn(EMPTY, memory)
        self.assertTrue(memory.startswith("맨 처음 모습"))

    def test_08_future_and_same_day_records_are_excluded(self):
        candidates = graph.memory_candidates(
            [planting(), rec("2026-11-21", "sprout", "같은 날 다른 기록"), rec("2026-11-30", "leaf", "미래 기록")],
            {"record_date": "2026-11-21", "cultivation_id": CID},
        )
        self.assertEqual([item["record_date"] for item in candidates], [PLANTED])

    def test_09_same_date_duplicates_become_one_memory(self):
        twins = [planting(), rec(PLANTED, "plant", "구멍마다 아무것도 없어요.", source="date")]
        state = first_sprout_state(twins)
        memory = graph.draft_facts(state)["재배 기억"]
        self.assertEqual(memory.count("심은 날:"), 1)
        self.assertEqual(graph.memory_report(state)["count"], 1)
        self.assertEqual(graph.draft_facts(first_sprout_state(list(reversed(twins))))["재배 기억"], memory)  # 순서와 상관없음

    def test_10_other_cultivation_unsaved_and_free_records_are_excluded(self):
        records = [
            rec(PLANTED, "plant", EMPTY, source="date", cid="other"),
            rec("2026-11-13", "wait", "다른 상태", status="draft"),
            rec("2026-11-14", "wait", "자유 기록", kind="free"),
        ]
        self.assertEqual(graph.memory_candidates(records, {"record_date": "2026-11-21", "cultivation_id": CID}), [])
        self.assertEqual(graph.memory_candidates([planting()], {"record_date": "2026-11-21"}), [])  # 재배를 모르면 쓰지 않음

    def test_untrusted_ai_stage_look_is_not_used(self):
        records = [
            rec("2026-11-15", "wait", "잎이 무성해요.", source="date"),  # 단계를 믿지 못한 기록
            rec("2026-11-16", "leaf", "잎이 무성해요.", source="parent", stage="no_sprout"),  # 보호자가 AI와 다르게 고름
        ]
        candidates = graph.memory_candidates(records, {"record_date": "2026-11-21", "cultivation_id": CID})
        self.assertEqual([item["look"] for item in candidates], [None, None])
        self.assertNotIn("재배 기억", graph.draft_facts(first_sprout_state(records)))


class PeopleAndPrivacyTests(unittest.TestCase):
    def test_11_no_past_action_when_child_is_not_in_todays_photo(self):
        records = [planting(), rec("2026-11-25", "sprout", SPROUT, descriptions=("아이가 키트에 물을 붓고 있어요.",))]
        state = with_memory(records, record_date="2026-11-28", step="sprout", base_step="sprout", stage_reason=SPROUT,
                            photos=[photo("키트에 물이 담겨 있어요.", "plant")])
        self.assertNotIn("재배 기억", graph.draft_facts(state))
        self.assertIn("오늘 사진에 아이가 없어", " ".join(graph.memory_report(state)["notes"]))

    def test_12_past_action_is_not_today_action(self):
        records = [rec(PLANTED, "plant", EMPTY, source="date", descriptions=("아이가 키트에 물을 붓고 있어요.",)),
                   rec("2026-11-21", "sprout", SPROUT)]
        state = with_memory(records, record_date="2026-12-12", step="harvest", base_step="leaf", stage_reason="잎이 조명까지 자랐어요.",
                            photos=[photo("아이가 가위로 잎을 자르고 있어요.")], activities=("harvest_taste",))
        self.assertIn("그날 아이가 한 일: 물을 줬어요", graph.draft_facts(state)["재배 기억"])
        # 오늘 한 일처럼 쓴 줄은 오늘 사진 근거만 본다 → 다시 쓰기
        today = check(state, "{아이}가 가위로 잎을 잘랐어요.\n{아이}가 키트에 물을 줬어요.")
        self.assertEqual(graph.draft_retry_reason(today["draft_feedback"]), "unsupported_detail")
        # 때를 밝힌 줄은 재배 기억도 근거로 본다
        past = "{아이}가 가위로 잎을 잘랐어요.\n심은 날 {아이}가 물을 줬던 키트예요."
        self.assertEqual(check(state, past), {"draft_valid": True, "draft_text": past})

    def test_same_activity_links_only_with_past_evidence(self):
        # Phase 4: 같은 활동은 의미 있는 변화가 있는 날(단계를 처음 달성한 날)에만 잇는다. 그래서 처음 달성한 잎 날(앞선 새싹
        # 기록 없음)로 본다. 보통 날에 잇는지는 test_repeated_activity_on_ordinary_day_is_not_linked가 본다
        records = [planting(), rec("2026-11-25", "wait", EMPTY, descriptions=("아이가 자를 대고 높이를 재고 있어요.",)),
                   rec("2026-11-28", "wait", EMPTY, descriptions=("다른 사람의 손이 자를 대고 있어요.",))]
        state = with_memory(records, record_date="2026-12-03", step="leaf", base_step="sprout", stage_reason=LEAF,
                            photos=[photo("아이가 자를 이용해 높이를 재고 있어요.")])
        self.assertEqual(graph.draft_facts(state)["재배 기억"], "아이가 예전에 같은 일을 한 날: 자로 높이를 재 봤어요")
        # Phase 3.2: 문구를 고정 문구("자를 대고 높이를 재 봤어요")가 아니라 설명에 있는 도구·대상으로 만든다
        # 하려는 모습만 있던 기록, 다른 사람이 한 기록은 아이의 과거 활동이 아니다
        intent = [planting(), rec("2026-11-25", "wait", EMPTY, descriptions=("아이가 자를 대려고 하고 있어요.",))]
        self.assertNotIn("재배 기억", graph.draft_facts(with_memory(intent, record_date="2026-12-03", step="leaf", base_step="sprout",
                                                                     stage_reason=LEAF, photos=[photo("아이가 자를 이용해 높이를 재고 있어요.")])))
        other = [planting(), rec("2026-11-28", "wait", EMPTY, descriptions=("다른 사람의 손이 자를 대고 있어요.",))]
        self.assertNotIn("재배 기억", graph.draft_facts(with_memory(other, record_date="2026-12-03", step="leaf", base_step="sprout",
                                                                    stage_reason=LEAF, photos=[photo("아이가 자를 이용해 높이를 재고 있어요.")])))

    def test_repeated_activity_on_ordinary_day_is_not_linked(self):
        # Phase 4(예전 기대: 보통 날에도 "앞선 기록에서 아이가 같은 일을 한 날"을 넘김): 물 주기·자로 재기 같은 반복 활동은 기본 생략
        records = [planting(), rec("2026-11-25", "sprout", SPROUT, descriptions=("아이가 자를 대고 높이를 재고 있어요.",))]
        state = with_memory(records, record_date="2026-12-03", step="leaf", base_step="leaf", stage_reason=LEAF,
                            photos=[photo("아이가 자를 이용해 높이를 재고 있어요.")])
        self.assertNotIn("재배 기억", graph.draft_facts(state))
        self.assertIn("의미 있는 변화가 없어", " ".join(graph.memory_report(state)["notes"]))

    def test_13_14_past_text_names_and_paths_never_reach_prompt(self):
        secret = "하린이가 '예쁘다'고 말했어요"
        records = [
            {**planting(), "final_text": f"{secret}. 김하린 최고", "draft_text": "하린이가 씨앗을 심었어요.",
             "photos": [{"description": f"아이가 기기에 씨앗 키트를 넣고 있어요. {secret}", "subject": "both",
                         "path": "users/u/records/r1/p0.jpg"}]},
            rec("2026-11-17", "wait", "하린이 옆의 구멍이 비어 있어요."),  # 사람이 나오는 모습 한 줄은 쓰지 않음
        ]
        state = first_sprout_state(records, user={"call_name": "하린이", "child_name": "김하린"})
        prompt, _ = render_prompt(graph.draft_request(state))
        for leaked in ("하린", "예쁘다", "users/u/records", ".jpg", "최고", "씨앗을 심었어요"):
            self.assertNotIn(leaked, prompt)
        self.assertIn(EMPTY, prompt)  # 넘기는 것은 단계를 믿은 기록의 식물 모습 한 줄뿐
        candidate = graph.memory_candidates(records, state["record"])[0]
        self.assertEqual(set(candidate), {"record_date", "step", "stage_source", "look", "child_actions", "action_phrases",
                                          "bud", "bloom", "harvest"})
        # Phase 3.2: action_phrases는 고정 문구 + 정해진 도구·대상 낱말로만 만든 문구다(설명 원문을 넘기지 않는다)
        self.assertNotIn("하린", " ".join(candidate["action_phrases"].values()))

    def test_16_child_tone_gets_the_same_memory(self):
        records = [planting(), rec("2026-11-17", "wait", "아직 구멍이 비어 있어요.")]
        parent = graph.draft_facts(first_sprout_state(records))
        child = graph.draft_facts(first_sprout_state(records, tone="child"))
        self.assertEqual(parent["재배 기억"], child["재배 기억"])
        self.assertNotIn("{아이}", child["재배 기억"])
        prompt, _ = render_prompt(graph.draft_request(first_sprout_state(records, tone="child")))
        self.assertIn("아이 시점", prompt)


class FlowerTests(unittest.TestCase):
    def flower(self, records, description, **kwargs):
        kwargs.setdefault("record_date", "2026-12-14")
        kwargs.setdefault("step", "harvest")
        kwargs.setdefault("base_step", "harvest")
        return with_memory(records, kit_id="marigold_orange", planted="2026-11-01",
                           photos=[photo(description)], **kwargs)

    def test_15_bloom_links_bud_record_and_bud_day_uses_previous_observation(self):
        bud = rec("2026-12-06", "harvest", "조명 가까이 자랐고 꽃봉오리가 맺혀 있어요.")
        records = [rec("2026-11-29", "leaf", "잎이 무성해요."), bud]
        bloom = self.flower(records, "아이가 주황색 꽃이 피어 있는 식물을 가리키고 있어요.")
        self.assertEqual(graph.draft_facts(bloom)["재배 기억"], "꽃봉오리가 보였을 때: 조명 가까이 자랐고 꽃봉오리가 맺혀 있어요.")
        # 꽃봉오리만 보이는 날은 새로 잇지 않는다(처음 달성한 날의 "지난 기록 모습"이 맡는다)
        bud_day = self.flower(records[:1], "꽃봉오리가 보여요.", record_date="2026-12-06", base_step="leaf",
                              stage_reason="꽃봉오리가 맺혀 있어요.", previous="2026-11-29",
                              observation={"record_date": "2026-11-29", "stage_reason": "잎이 무성해요."})
        facts = graph.draft_facts(bud_day)
        self.assertNotIn("재배 기억", facts)
        self.assertIn("지난 기록 모습", facts)
        self.assertIn("꽃이 피었다는 말: 오늘 근거에는 꽃봉오리까지만 있습니다", graph.draft_request(bud_day)["guide"]["쓰지 않을 것"])
        # 앞선 기록에 이미 핀 꽃이 있으면 첫 꽃이 아니다
        later = self.flower(records + [rec("2026-12-10", "harvest", "꽃이 피어 있어요.")], "꽃이 활짝 피어 있어요.")
        self.assertNotIn("재배 기억", graph.draft_facts(later))


class StagePathTests(unittest.TestCase):
    def gate(self, records, analysis, record_date="2026-11-21"):
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = [MagicMock(to_dict=MagicMock(return_value=item)) for item in records]
        user_ref = MagicMock()
        user_ref.collection.return_value = query
        client = MagicMock()
        client.collection.return_value.document.return_value = user_ref
        state = {"uid": "u", "record": {"record_date": record_date, "cultivation_id": CID},
                 "cultivation": {"planted_at": PLANTED}, "analysis": analysis}
        with patch.object(graph, "get_firestore_client", return_value=client):
            return graph.stage_gate(state), query

    def test_18_stage_decision_is_unchanged(self):
        analysis = {"growth_stage": "sprout", "stage_confidence": 0.9, "stage_reason": SPROUT}
        plain = [{"record_date": PLANTED, "step": "plant"}, {"record_date": "2026-11-17", "step": "wait"}]
        rich = [{**planting(), "final_text": "글"}, rec("2026-11-17", "wait", "아직 비어 있어요.",
                                                     descriptions=("아이가 물을 붓고 있어요.",))]
        decided = []
        for records in (plain, rich):
            result, query = self.gate(records, analysis)
            decided.append({key: result[key] for key in ("candidate_step", "base_step", "step", "stage_trusted", "previous_record_date")})
            self.assertEqual(query.stream.call_count, 1)  # 저장 기록 조회는 그대로 한 번
        self.assertEqual(decided[0], decided[1])
        self.assertEqual(decided[0]["step"], "sprout")
        self.assertEqual([item["record_date"] for item in result["memory_records"]], [PLANTED, "2026-11-17"])

    def test_17_redraft_reads_history_once_and_matches_first_draft(self):
        records = [planting(), rec("2026-11-17", "wait", "아직 구멍이 비어 있어요."), rec("2026-11-21", "sprout", "같은 날")]
        query = MagicMock()
        query.where.return_value = query
        query.stream.return_value = [MagicMock(to_dict=MagicMock(return_value=item)) for item in records]
        user_ref = MagicMock()
        user_ref.collection.return_value = query
        record = {"record_date": "2026-11-21", "cultivation_id": CID, "kind": "roadmap"}
        history = graph._redraft_history(user_ref, record, {"planted_at": PLANTED})
        self.assertEqual(query.stream.call_count, 1)
        # Phase 3.1: 첫 초안(stage_gate)과 같은 diary_history를 쓴다. 같은 날 저장 기록이 있으면 지난 기록 날짜는 오늘이라
        # "지난 기록 뒤 일수"를 넣지 않고, 같은 날 기록의 모습은 앞뒤를 몰라 쓰지 않는다
        self.assertEqual(history["previous_record_date"], "2026-11-21")
        self.assertEqual(history["previous_observation"]["record_date"], "2026-11-17")
        gate, _query = self.gate(records, {"growth_stage": "sprout", "stage_confidence": 0.9, "stage_reason": SPROUT})
        for key in ("previous_record_date", "previous_observation", "memory_records"):
            self.assertEqual(history[key], gate[key])
        first = first_sprout_state(records)
        redraft = {**first, **history, "mode": "redraft", "stage_source": "ai"}
        for key in ("base_step", "stage_trusted"):
            redraft.pop(key)
        self.assertEqual(graph.draft_facts(redraft)["재배 기억"], graph.draft_facts(first)["재배 기억"])
        self.assertEqual(graph.draft_facts(redraft)["처음 달성한 단계"], graph.draft_facts(first)["처음 달성한 단계"])
        # 심은 날·자유 기록은 조회하지 않는다
        for skipped in ({**record, "record_date": PLANTED}, {**record, "kind": "free"}):
            self.assertEqual(graph._redraft_history(user_ref, skipped, {"planted_at": PLANTED}), {})
        self.assertEqual(query.stream.call_count, 1)

    def test_21_incomplete_saved_records_are_safe(self):
        broken = [
            {}, {"record_date": None}, {"record_date": "2026-11-13"}, {"record_date": "2026-11-14", "step": "unknown"},
            {"record_date": "2026-11-15", "step": "wait", "cultivation_id": CID, "analysis": None, "photos": None,
             "stage_reason": 3, "stage_source": "ai", "change": "글", "activities": None},
            {"record_date": "2026-11-16", "step": "wait", "cultivation_id": CID, "photos": ["문자열"], "stage_source": "parent"},
        ]
        candidates = graph.memory_candidates(broken, {"record_date": "2026-11-21", "cultivation_id": CID})
        self.assertEqual([item["look"] for item in candidates], [None, None])
        state = first_sprout_state(broken)
        state["memory_records"] = candidates + [{"record_date": ""}, "문자열"]
        self.assertNotIn("재배 기억", graph.draft_facts(state))
        self.assertTrue(graph.draft_request(state)["guide"])


class CountingStore:
    """records 컬렉션 조회(stream) 수를 센다."""

    def __enter__(self):
        self.count = 0
        original = fake_firestore.Collection.stream

        def counted(collection, *args, **kwargs):
            if collection.path.endswith("/records"):
                self.count += 1
            return original(collection, *args, **kwargs)

        self.patch = patch.object(fake_firestore.Collection, "stream", counted)
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()


class FirestoreAndTimingTests(GraphHarness):
    def test_20_query_counts(self):
        # 보통 분석: 비교 사진 조회 + stage_gate 조회, Phase 2.4와 같은 2회. 다시 쓰기: 0 → 1회(재배 기억)
        with CountingStore() as full:
            self.run_job()
        with CountingStore() as redraft:
            self.run_job(mode="redraft")
        self.assertEqual((full.count, redraft.count), (2, 1))

    def test_22_redraft_query_is_timed_and_failure_keeps_old_behaviour(self):
        self.run_job(mode="redraft")
        event = self.out.events()[-1]
        self.assertEqual(event["result"], "draft")
        self.assertEqual([item["path"] for item in spans(event, "records_query")], ["graph/load_context/records_query"])

        def broken(collection, *args, **kwargs):
            raise RuntimeError("secret users/u/records/r/p.jpg")

        with patch.object(fake_firestore.Collection, "stream", broken), self.assertLogs("agent.graph", "WARNING") as logs:
            self.run_job(mode="redraft")
        event = self.out.events()[-1]
        self.assertEqual(event["result"], "draft")
        self.assertEqual(self.final_updates()["status"], "draft")  # 과거 근거 없이 예전처럼 초안을 저장한다
        self.assertNotIn("users/", " ".join(logs.output))


if __name__ == "__main__":
    unittest.main()
