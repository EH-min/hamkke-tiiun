"""[다시 쓰기]에서 저장 기록 조회가 실패했을 때 처음 수확·첫 꽃으로 오판하지 않는지(V2.1 독립 리뷰 반례).

조회 실패(과거를 모름)와 조회 성공 뒤 앞선 기록이 없음(빈 목록)을 구분한다. 실패를 처음 경험의 근거로 쓰지 않고,
보호자 메모의 '처음'과 재배 문서(step_done_at)로 정한 처음 달성은 그대로 둔다. 다시 쓰기는 그대로 진행되고
추가 Firestore 조회·Gemini 호출은 없다. 실제 graph.py 함수만 쓰고 외부 서비스는 부르지 않는다.
"""
import unittest
from unittest.mock import MagicMock

from agent import graph
from tests.test_cultivation_memory import CID, LEAF, PLANTED, SPROUT, planting, rec
from tests.test_draft_quality import check, make_state, photo

HARVEST_PHOTO = photo("아이가 비타민 잎을 따서 그릇에 담고 있어요.")
HARVESTED_BEFORE = [
    planting(), rec("2026-11-21", "sprout", SPROUT), rec("2026-12-05", "leaf", LEAF),
    rec("2026-12-12", "harvest", "잎이 풍성해요.", activities=["harvest_taste"]),
]
BLOOMED_BEFORE = [
    planting(), rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True),
    rec("2026-12-05", "harvest", "분홍색 꽃이 피어 있어요.", descriptions=("분홍색 꽃이 피어 있어요.",)),
]
BUD_ONLY = [planting(), rec("2026-12-01", "harvest", "꽃봉오리가 맺혀 있어요.", bud=True)]
REVIEW_DRAFT = "{아이}가 처음으로 비타민 잎을 수확했어요."


def query_for(records=None, fail=False):
    query = MagicMock()
    query.where.return_value = query
    if fail:
        query.stream.side_effect = RuntimeError("secret users/u/records/r/p.jpg")
    else:
        query.stream.return_value = [MagicMock(to_dict=MagicMock(return_value=item)) for item in records or []]
    user_ref = MagicMock()
    user_ref.collection.return_value = query
    return user_ref, query


def redraft_state(records=None, fail=False, step_done_at=None, **kwargs):
    """load_context의 [다시 쓰기] 경로처럼 _redraft_history 결과를 상태에 합친다(stage_gate를 거치지 않음)."""
    state = make_state(mode="redraft", **kwargs)
    state["record"]["cultivation_id"] = CID
    user_ref, query = query_for(records, fail)
    history = graph._redraft_history(user_ref, state["record"], state["cultivation"])
    state.update(history)
    state["stage_source"] = "ai"
    state["cultivation"] = {**state["cultivation"], "step_done_at": step_done_at or {}}
    for key in ("base_step", "stage_trusted", "previous_record_date"):
        state.pop(key, None)
    return state, history, query


def harvest_redraft(records=None, fail=False, step_done_at=None, **kwargs):
    kwargs.setdefault("photos", [HARVEST_PHOTO])
    return redraft_state(
        records, fail, step_done_at or {"sprout": "2026-11-21", "leaf": "2026-12-05", "harvest": "2026-12-12"},
        record_date="2026-12-15", step="harvest", stage_reason="잎이 풍성해요.", activities=("harvest_taste",), **kwargs,
    )


def bloom_redraft(records=None, fail=False, **kwargs):
    return redraft_state(
        records, fail, {"sprout": "2026-11-20", "leaf": "2026-11-26", "harvest": "2026-12-01"},
        kit_id="snapdragon_pink", planted=PLANTED, record_date="2026-12-08", step="harvest", stage_reason="꽃대가 보여요",
        photos=[photo("분홍색 꽃이 피어 있어요.", "plant")], **kwargs,
    )


class RedraftHistoryTests(unittest.TestCase):
    def test_failure_is_unknown_not_empty(self):
        _state, ok, ok_query = harvest_redraft(HARVESTED_BEFORE)
        self.assertTrue(any(item.get("harvest") for item in ok["memory_records"]))
        _state, empty, empty_query = harvest_redraft([])
        self.assertEqual(empty["memory_records"], [])  # 읽었는데 앞선 기록이 없음
        with self.assertLogs("agent.graph", "WARNING") as logs:
            _state, failed, failed_query = harvest_redraft(HARVESTED_BEFORE, fail=True)
        self.assertEqual(failed, {"memory_records": None})  # 모름
        self.assertNotIn("users/", " ".join(logs.output))
        # 조회는 경우마다 한 번뿐이다(다시 시도하지 않음)
        self.assertEqual([q.stream.call_count for q in (ok_query, empty_query, failed_query)], [1, 1, 1])
        # 심은 날·자유 기록은 조회하지 않고 빈 dict(과거가 필요 없는 날)
        user_ref, query = query_for(fail=True)
        for skipped in ({"record_date": PLANTED, "kind": "roadmap"}, {"record_date": "2026-12-15", "kind": "free"}):
            self.assertEqual(graph._redraft_history(user_ref, skipped, {"planted_at": PLANTED}), {})
        self.assertEqual(query.stream.call_count, 0)


class FirstHarvestTests(unittest.TestCase):
    def test_review_counterexample(self):
        # 독립 리뷰 재현: 이미 수확한 기록이 있는 재배의 [다시 쓰기]. 조회 성공과 실패가 같은 결과여야 한다
        ok, _h, _q = harvest_redraft(HARVESTED_BEFORE)
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = harvest_redraft(HARVESTED_BEFORE, fail=True)
        expected = {"draft_valid": True, "draft_text": "{아이}가 비타민 잎을 수확했어요."}
        self.assertEqual(check(ok, REVIEW_DRAFT), expected)
        self.assertEqual(check(failed, REVIEW_DRAFT), expected)  # 예전: '처음으로'가 남았다
        self.assertFalse(graph._first_harvest_today(ok))
        self.assertFalse(graph._first_harvest_today(failed))
        self.assertNotIn("처음 달성한 단계", graph.draft_facts(failed))

    def test_empty_successful_query_keeps_first_harvest(self):
        # 조회는 됐고 앞선 기록이 없다: 지금 동작 그대로 처음 수확으로 본다(실패와 다르다)
        empty, _h, _q = harvest_redraft([])
        self.assertTrue(graph._first_harvest_today(empty))
        self.assertEqual(check(empty, REVIEW_DRAFT), {"draft_valid": True, "draft_text": REVIEW_DRAFT})

    def test_guide_length_does_not_use_unknown_past(self):
        def guide(state):
            return graph.draft_request(state)["guide"]

        memo = "저녁에 샐러드로 먹었어요"  # 칸 수가 문장 수를 줄이지 않게 근거를 하나 더한다
        ok, _h, _q = harvest_redraft(HARVESTED_BEFORE, parent_context=memo)
        empty, _h, _q = harvest_redraft([], parent_context=memo)
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = harvest_redraft(HARVESTED_BEFORE, fail=True, parent_context=memo)
        self.assertTrue(guide(failed)["장면"].startswith("E"))
        self.assertEqual(guide(ok)["문장 수"], "3문장")  # 반복 수확
        self.assertEqual(guide(empty)["문장 수"], "4문장")  # 앞선 기록이 없으면 처음 수확
        self.assertEqual(guide(failed)["문장 수"], "3문장")  # 모르면 처음 수확 분량으로 늘리지 않는다
        self.assertEqual(graph.memory_report(failed)["notes"], ["앞선 저장 기록을 읽지 못함"])
        self.assertEqual(graph.memory_report(empty)["notes"], ["앞선 저장 기록 없음"])
        self.assertEqual(graph.memory_report(failed)["count"], 0)

    def test_parent_memo_first_is_kept_on_failure(self):
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = harvest_redraft(HARVESTED_BEFORE, fail=True, parent_context="오늘 처음 수확했어요")
        self.assertEqual(check(failed, REVIEW_DRAFT), {"draft_valid": True, "draft_text": REVIEW_DRAFT})

    def test_first_reached_from_cultivation_document_is_kept_on_failure(self):
        # 재배 문서(step_done_at)에 수확 달성일이 없으면 오늘이 수확 단계를 처음 달성한 날이다. 이 근거는 저장 기록 조회와 따로다
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = harvest_redraft(HARVESTED_BEFORE[:3], fail=True,
                                             step_done_at={"sprout": "2026-11-21", "leaf": "2026-12-05"})
        self.assertEqual(graph.draft_facts(failed)["처음 달성한 단계"], graph.FIRST_HARVEST_LABEL)
        self.assertEqual(check(failed, REVIEW_DRAFT), {"draft_valid": True, "draft_text": REVIEW_DRAFT})


class FirstBloomTests(unittest.TestCase):
    DRAFT = "처음으로 분홍색 꽃이 피어 있어요."

    def test_bloom_history(self):
        bud_only, _h, _q = bloom_redraft(BUD_ONLY)
        bloomed, _h, _q = bloom_redraft(BLOOMED_BEFORE)
        empty, _h, _q = bloom_redraft([])
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = bloom_redraft(BLOOMED_BEFORE, fail=True)
        self.assertEqual([graph._first_bloom_today(s) for s in (bud_only, bloomed, empty, failed)], [True, False, True, False])
        kept = {"draft_valid": True, "draft_text": self.DRAFT}
        dropped = {"draft_valid": True, "draft_text": "분홍색 꽃이 피어 있어요."}
        self.assertEqual(check(bud_only, self.DRAFT), kept)
        self.assertEqual(check(empty, self.DRAFT), kept)
        self.assertEqual(check(bloomed, self.DRAFT), dropped)
        self.assertEqual(check(failed, self.DRAFT), dropped)  # 예전: 조회 실패면 '처음으로'가 남았다

    def test_parent_memo_first_bloom_is_kept_on_failure(self):
        with self.assertLogs("agent.graph", "WARNING"):
            failed, _h, _q = bloom_redraft(BLOOMED_BEFORE, fail=True, parent_context="꽃이 처음 피었어요")
        self.assertEqual(check(failed, self.DRAFT), {"draft_valid": True, "draft_text": self.DRAFT})


if __name__ == "__main__":
    unittest.main()
