"""Phase 4(경험 중심 일기) 기대 동작을 얼린 16장면 시나리오로 확인한다. 평가 도구(memory_eval.py)와 시나리오는 고치지 않고
그대로 쓴다. 가짜 분석(tests/fixtures)·가짜 모델 응답만 쓰고 Gemini·Vision·Firestore를 부르지 않는다.

test_memory_eval.py의 동결 원본(저장소 밖 phase32-final-eval/)은 Phase 3.2 재배 기억 정책(N1-05 같은 활동 잇기, N1-06 과거 근거 두 개)을
기대값으로 얼려 두었다. Phase 4는 그 정책을 일부러 바꿨으므로(과거 연결은 하나까지, 반복 활동은 기본 생략) 여기서 Phase 4 기대값을 따로 본다.
저장소의 test_memory_eval.py는 V2.1에서 그 차이(N1-05·N1-06·N1-06R)만 반영하도록 갱신했다.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1]
ROOT = EVAL.parent
sys.path.insert(0, str(EVAL))
import phase4_metrics as pm  # noqa: E402

SCENARIO = EVAL / "scenarios" / "phase32_unseen.json"
FIXTURES = EVAL / "tests" / "fixtures"
SERVER_TESTS = os.environ.get("DIARY_EVAL_SERVER_TESTS", "1") == "1"
NUMERIC = re.compile(r"\d+\s*일")


def tool(*args):
    environment = {**os.environ, "GCP_PROJECT": "", "GEMINI_LOCATION": "", "GEMINI_MODEL": "", "PYTHONDONTWRITEBYTECODE": "1"}
    environment.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    return subprocess.run([sys.executable, str(EVAL / "memory_eval.py"), *map(str, args)], capture_output=True, text=True, cwd=ROOT, env=environment)


@unittest.skipUnless(SERVER_TESTS, "서버 의존성이 없는 환경")
class Phase4ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        steps = [
            ("analyze", "--scenario", SCENARIO, "--fake-understand", FIXTURES / "phase32_fake_understand.json", "--server", ROOT / "server", "--out", d / "analyses.json"),
            ("freeze", "--scenario", SCENARIO, "--analyses", d / "analyses.json", "--server", ROOT / "server", "--out", d / "source.json"),
            ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "p4", "--out", d / "dry.json"),
            ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "p4", "--mode", "mock", "--mock-drafts", FIXTURES / "phase32_mock_drafts.json", "--out", d / "mock.json"),
        ]
        for step in steps:
            completed = tool(*step)
            if completed.returncode != 0:
                raise AssertionError(completed.stderr)
        cls.dry = {r["id"]: r for r in json.loads((d / "dry.json").read_text(encoding="utf-8"))}
        cls.mock = {r["id"]: r for r in json.loads((d / "mock.json").read_text(encoding="utf-8"))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_past_links_at_most_one_and_no_numbers(self):
        for rid, row in self.dry.items():
            with self.subTest(rid=rid):
                self.assertLessEqual(row["memory"]["count"], 1)
                self.assertNotIn("지난 기록 뒤 일수", row["facts"])
                self.assertFalse(NUMERIC.search(json.dumps(row["facts"], ensure_ascii=False)))
                # V2.1(최종 후보): 꼭 쓸 것은 처음 달성한 날에만, 오늘 모습 한 줄. 날 수·지난 기록 말은 넣지 않는다
                first = row["facts"].get("처음 달성한 단계")
                if first:
                    self.assertEqual(row["guide"]["꼭 쓸 것"], [f"오늘 눈에 띈 모습이나 경험({first}). 시점은 단정하지 않습니다."])
                    self.assertFalse(NUMERIC.search(json.dumps(row["guide"]["꼭 쓸 것"], ensure_ascii=False)))
                else:
                    self.assertNotIn("꼭 쓸 것", row["guide"])
                self.assertFalse(row["guide"]["장면"].startswith("C"))
                self.assertFalse(any(row["prompt_flags"].values()))  # 이름·경로·저장 일기 글이 프롬프트에 없다
                if row["facts"].get("심은 지 며칠째"):
                    self.assertEqual(row["facts"]["심은 지 며칠째"], "심은 날")

    def test_scene_policy(self):
        kinds = {rid: row["memory"]["kinds"] for rid, row in self.dry.items()}
        self.assertEqual(kinds["N1-03"], ["planting"])  # 첫 새싹: 심은 날 기록 하나
        self.assertEqual(kinds["N1-05"], [])  # 반복 가족 활동(자로 재기): 기본 생략(Phase 3.2는 activity)
        self.assertEqual(kinds["N1-06"], ["planting"])  # 첫 수확: 이른 기록 하나(Phase 3.2는 planting·first_sprout)
        self.assertEqual(kinds["N3-05"], ["bud"])  # 첫 꽃: 꽃봉오리 기록
        self.assertEqual(kinds["N4-04"], [])  # 보통 관찰
        # 반복 활동·도구·하려는 동작·같은 날·보통 관찰·다른 사람·맛보기: 과거 연결 없음
        for rid in ("N1-05", "N1-07", "N2-03", "N2-03b", "N4-04", "N4-06"):
            self.assertFalse({"지난 기록 모습", "재배 기억"} & set(self.dry[rid]["facts"]), rid)
        # 과거 연결은 의미 있는 변화가 있는 날에만: 지난 기록 모습 → 처음 달성한 날, 재배 기억 → 첫 새싹·첫 수확·첫 꽃
        for rid, row in self.dry.items():
            if "지난 기록 모습" in row["facts"]:
                self.assertIn("처음 달성한 단계", row["facts"], rid)
            self.assertLessEqual(set(row["memory"]["kinds"]), {"planting", "first_sprout", "bud"}, rid)
        n405 = self.dry["N4-05"]["guide"]  # 수확 단계지만 따지 않은 날
        self.assertFalse(n405["장면"].startswith("E"))
        self.assertTrue(any(item.startswith("수확했다·땄다·맛봤다는 말") for item in n405["쓰지 않을 것"]))
        self.assertTrue(self.dry["N1-06"]["guide"]["장면"].startswith("E"))

    def test_redraft_same_evidence(self):
        for first, redraft in (("N1-06", "N1-06R"), ("N3-05", "N3-05R")):
            self.assertEqual(self.dry[redraft]["facts"], self.dry[first]["facts"])
            self.assertEqual(self.dry[redraft]["memory"]["kinds"], self.dry[first]["memory"]["kinds"])

    def test_previous_record_rules_unchanged(self):
        derived = {rid: row["derived"] for rid, row in self.dry.items()}
        self.assertEqual(derived["N2-03b"]["previous_observation"]["record_date"], "2026-11-20")  # 같은 날 기록은 지난 기록이 아님
        self.assertEqual(derived["N3-04"]["previous_observation"]["record_date"], "2026-11-08")  # 보호자가 바꾼 기록은 건너뜀
        self.assertIsNone(derived["N2-01"]["previous_observation"])  # 삭제 중 기록은 쓰지 않음

    def test_mock_drafts_pass_without_extra_calls(self):
        # 가짜 응답(사람이 쓴 문장)으로 끝까지: 다시 쓰기 상한(3)을 넘지 않고, 실패 없이 끝난다
        for rid, row in self.mock.items():
            with self.subTest(rid=rid):
                self.assertLessEqual(row["attempts"], 3)
                self.assertIsNotNone(row["draft"])
        metrics = pm.run_metrics(list(self.mock.values()))
        self.assertEqual(metrics["facts_gap_days_rate"], 0.0)
        # V2.1(최종 후보): 꼭 쓸 것은 처음 달성한 날의 비율과 정확히 같아야 한다(Phase 4.2는 0.0)
        first_rate = pm._rate(sum("처음 달성한 단계" in row["facts"] for row in self.mock.values()), len(self.mock))
        self.assertEqual(metrics["guide_must_rate"], first_rate)
        self.assertEqual(metrics["guide_must_rate"], 0.5)
        # Phase 4.1: 날 수가 있다는 이유만으로 다시 쓰지 않는다
        self.assertNotIn("day_count", metrics["retry_reasons"])

    def test_policy_review_separates_policy_misses(self):
        # 얼린 시나리오의 Phase 3.2 기대값과 Phase 4 정책 차이(N1-05·N1-06·N1-06R)만 따로 표시하고 자동 판정은 그대로 둔다
        scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
        review = {item["id"]: item for item in pm.policy_review(list(self.dry.values()), scenario)}
        for rid in ("N1-05", "N1-06", "N1-06R"):
            self.assertTrue(review[rid]["auto_wrong_past"], rid)  # 얼린 자동 판정 그대로
            self.assertTrue(review[rid]["policy_only_memory_miss"], rid)
            self.assertTrue(review[rid]["needs_human_past_check"], rid)
        self.assertEqual(review["N1-05"]["missing_required_kinds"], ["activity"])
        self.assertEqual(review["N1-06"]["missing_required_kinds"], ["first_sprout"])
        # 정책 밖 원인은 정책 차이로 보지 않는다(다른 종류 누락, 금지 기록·없는 과거)
        fake = {**self.dry["N3-05"], "memory": {**self.dry["N3-05"]["memory"], "kinds": []}}
        self.assertFalse(pm.policy_review([fake], scenario)[0]["policy_only_memory_miss"])
        wrong_kind = {**self.dry["N1-06"], "memory": {**self.dry["N1-06"]["memory"], "kinds": ["first_sprout"]}}
        self.assertFalse(pm.policy_review([wrong_kind], scenario)[0]["policy_only_memory_miss"])

    def test_n3_05_bloom_is_consistent(self):
        # 가짜 분석의 N3-05도 핀 꽃 근거를 일기에 넘기는 글로 판단한다: 기억과 '피었다는 말 금지'가 함께 나오지 않는다
        for rid in ("N3-05", "N3-05R"):
            row = self.dry[rid]
            banned = any("꽃이 피었다는 말" in item for item in row["guide"]["쓰지 않을 것"])
            self.assertFalse("bud" in row["memory"]["kinds"] and banned, rid)


class MetricsTests(unittest.TestCase):
    """phase4_metrics.py: 가짜 행(사람이 쓴 문장)으로 지표 계산을 확인한다."""

    ROWS = [
        {"draft": "{아이}가 물을 부었어요.\n잎이 초록빛이에요.", "attempts": 1, "prompt_chars": [3800], "plant_name": "비타민",
         "facts": {"식물 이름": "비타민"}, "guide": {"장면": "B 아이 중심형", "쓸 수 있는 정보": ["아이의 행동(…)", "오늘 식물 모습(…)"]}},
        {"draft": "비타민을 심은 지 15일째가 되니 떡잎이 났어요.\n3일 전에는 비어 있었어요.\n지난번보다 잎이 많아요.", "attempts": 2,
         "retry_reasons": ["day_count"], "prompt_chars": [4300, 4400], "plant_name": "비타민",
         "facts": {"식물 이름": "비타민", "지난 기록 뒤 일수": "3일 만", "심은 지 며칠째": "15일째"},
         "guide": {"장면": "C 식물 비교형", "꼭 쓸 것": ["지난 기록과 달라진 점"], "쓸 수 있는 정보": ["오늘 식물 모습(…)"]}},
        {"draft": None, "attempts": 3, "prompt_chars": [3900, 3900, 3900], "facts": {}, "guide": {}},
    ]

    def test_rates(self):
        m = pm.run_metrics(self.ROWS)
        self.assertEqual((m["scenes"], m["drafts"], m["failed"]), (3, 2, 1))
        self.assertEqual(m["numeric_past_date_rate"], 0.5)
        self.assertEqual(m["planted_day_count_rate"], 0.5)
        self.assertEqual(m["multi_date_expression_rate"], 0.5)
        self.assertEqual(m["past_comparison_rate"], 0.5)
        self.assertEqual(m["multi_past_link_rate"], 0.5)
        self.assertEqual(m["avg_sentences"], 2.5)
        self.assertEqual((m["child_action_scenes"], m["child_first_sentence_rate"]), (1, 1.0))
        self.assertEqual((m["rewrite_rate"], m["draft_calls"]), (round(2 / 3, 4), 6))
        self.assertEqual(m["retry_reasons"], {"day_count": 1})
        self.assertEqual(m["avg_first_prompt_chars"], 4000.0)
        self.assertEqual((m["facts_gap_days_rate"], m["facts_day_count_rate"], m["guide_must_rate"]),
                         (round(1 / 3, 4), round(1 / 3, 4), round(1 / 3, 4)))

    def test_phase41_metrics(self):
        rows = [
            {"draft": "{아이}가 물을 부었어요.\n잎이 초록빛이에요.", "attempts": 1, "descriptions": ["아이가 물뿌리개로 물을 붓고 있어요."],
             "guide": {"장면": "B 아이 중심형", "쓸 수 있는 정보": ["아이의 행동(…)"]}},
            {"draft": "지난번보다 잎이 많아요.\n이제 수확해도 될 것 같아요.", "attempts": 1, "descriptions": ["잎이 많아요."],
             "guide": {"장면": "A 성장 발견형", "쓸 수 있는 정보": []}},
            {"draft": "의 변화가 보여요.\n잎이 초록빛이에요.", "attempts": 1, "descriptions": [], "guide": {"장면": "E 수확 회상형"}},
        ]
        m = pm.run_metrics(rows)
        self.assertEqual(m["relative_time_rate"], round(1 / 3, 4))
        self.assertEqual(m["no_past_rate"], round(2 / 3, 4))
        self.assertEqual(m["past_sentence_rate"], round(1 / 6, 4))
        self.assertEqual(m["closing_repeat_count"], 2)  # "초록빛이에요"로 끝나는 일기 둘
        self.assertEqual((m["harvest_advice_in_observation"], m["observation_drafts"]), (1, 2))  # E 장면은 세지 않는다
        self.assertEqual(m["postproc_damage_suspect_lines"], 1)
        self.assertEqual(m["child_action_reflected_rate"], 1.0)
        self.assertEqual(m["emotion_word_rate"], 0.0)

    def test_planted_elapsed_is_not_past_date(self):
        self.assertFalse(pm.PAST_DATE.search("심은 지 13일 만에 떡잎이 났어요."))
        self.assertTrue(pm.PLANTED_DAY.search("심은 지 13일 만에 떡잎이 났어요."))
        self.assertTrue(pm.PAST_DATE.search("일주일 사이에 자랐어요."))

    def test_output_never_inside_repo_and_has_no_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = Path(tmp) / "rows.json"
            rows.write_text(json.dumps(self.ROWS, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(pm.main(["--run", f"x={rows}", "--out", str(ROOT / "eval" / "x.json")]), 2)
            self.assertFalse((ROOT / "eval" / "x.json").exists())
            out = Path(tmp) / "m" / "metrics.json"
            self.assertEqual(pm.main(["--run", f"x={rows}", "--out", str(out)]), 0)
            written = out.read_text(encoding="utf-8") + out.with_suffix(".md").read_text(encoding="utf-8")
            for text in ("물을 부었어요", "떡잎이 났어요", "비타민"):
                self.assertNotIn(text, written)
            self.assertEqual(pm.main(["--run", f"x={rows}", "--out", str(out)]), 2)  # 이미 있으면 멈춤


if __name__ == "__main__":
    unittest.main()
