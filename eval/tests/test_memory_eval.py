"""memory_eval.py 검증(Phase 3.2). 가짜 분석(tests/fixtures)과 가짜 모델 응답으로 끝까지 돈다. Gemini·Vision·Firestore를 부르지 않는다.
사진 설명·일기는 규칙을 확인하려고 사람이 쓴 가짜 문장이다."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

EVAL = Path(__file__).resolve().parents[1]
ROOT = EVAL.parent
sys.path.insert(0, str(EVAL))
import memory_eval as me  # noqa: E402

SCENARIO = EVAL / "scenarios" / "phase32_unseen.json"
FIXTURES = EVAL / "tests" / "fixtures"
SERVER_TESTS = os.environ.get("DIARY_EVAL_SERVER_TESTS", "1") == "1"
# 동결 평가 버전(저장소 밖 phase32-final-eval/, 2026-12-17)과 이 저장소 테스트의 차이.
# 얼린 시나리오(phase32_unseen.json)는 Phase 3.2 재배 기억 정책을 기대값으로 담고 있다. Phase 4부터(V2.1 포함) 기억 정책을
# 일부러 바꿨다: 반복 활동은 기본 생략, 과거 근거는 하나까지. 그래서 아래 세 장면만 시나리오의 필수 기억 종류 일부가 빠진다.
# 시나리오·평가 엔진·채택 기준은 그대로 두고, 이 테스트는 "정확히 이 세 장면에서, 필수 종류가 빠지기만 했다"를 확인한다
# (판정 규칙: 실제 평가 전 고정한 phase4_memory_policy_rules.md. research/diary-v2/10-experience-first-hardening.md).
POLICY_CHANGED_SCENES = {"N1-05", "N1-06", "N1-06R"}


def tool(*args, env=None):
    environment = {**os.environ, "GCP_PROJECT": "", "GEMINI_LOCATION": "", "GEMINI_MODEL": "", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    environment.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    return subprocess.run([sys.executable, str(EVAL / "memory_eval.py"), *map(str, args)], capture_output=True, text=True, cwd=ROOT, env=environment)


class ScenarioTests(unittest.TestCase):
    def test_scenario_counts_and_specs(self):
        scenario = me.load_scenario(SCENARIO)
        records = [r for s in scenario["sets"] for r in s["records"]]
        self.assertEqual(sum("redraft_of" not in r for r in records), 23)  # 사진 분석 23회
        evaluated = [r for r in records if r.get("evaluate")]
        self.assertEqual(len(evaluated), 16)
        self.assertEqual(sum("redraft_of" in r for r in evaluated), 2)
        for record in evaluated:
            self.assertIn(record["expect"].get("memory"), {"required", "forbidden", "optional"})
            self.assertTrue(record.get("purpose"))
        policies = {r["id"]: r["expect"]["memory"] for r in evaluated}
        self.assertEqual(policies["N1-05"], "required")  # 반복 가족 활동
        self.assertEqual(policies["N4-04"], "forbidden")  # 억지 연결 없음
        kits = {s["kit_id"] for s in scenario["sets"]}
        self.assertFalse(kits & {"dill", "marigold_orange"})  # 개발에 쓴 키트는 쓰지 않는다
        flags = {r["id"]: r.get("history") for r in records if r.get("history")}
        self.assertEqual(flags, {"N2-00": {"deleted": "pending"}, "N3-03": {"parent_step": "leaf"}})
        dates = [r["record_date"] for r in records if r["id"] in {"N2-03", "N2-03b"}]
        self.assertEqual(len(set(dates)), 1)  # 같은 날 두 기록

    def test_scenario_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = json.loads(SCENARIO.read_text(encoding="utf-8"))
            bad["sets"][0]["records"].insert(0, {"id": "X-R", "redraft_of": "N1-06", "evaluate": True, "expect": {}})
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(me.EvalError):
                me.load_scenario(path)


class FakeFirestoreTests(unittest.TestCase):
    def test_query_and_get(self):
        store = me.FakeFirestore({"user": {"tone": "parent"}, "cultivation_id": "c", "cultivation": {"kit_id": "k"},
                                  "records": [{"record_id": "a", "cultivation_id": "c", "status": "saved"},
                                              {"record_id": "b", "cultivation_id": "c", "status": "analyzing"}]})
        user = store.collection("users").document(me.UID)
        self.assertEqual(user.get().to_dict(), {"tone": "parent"})
        self.assertEqual(user.collection("cultivations").document("c").get().to_dict()["kit_id"], "k")
        saved = user.collection("records").where("cultivation_id", "==", "c").where("status", "==", "saved").stream()
        self.assertEqual([s.id for s in saved], ["a"])
        self.assertFalse(user.collection("records").document("zz").get().exists)
        self.assertEqual(store.queries, 1)
        with self.assertRaises(me.EvalError):
            user.collection("records").document("a").set({})


@unittest.skipUnless(SERVER_TESTS, "서버 의존성이 없는 환경")
class PipelineTests(unittest.TestCase):
    """가짜 분석 → 얼리기 → 같은 서버로 두 번 실행(baseline·candidate) → 블라인드 표 → 평가표 판정."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        d = cls.dir
        steps = [
            ("analyze", "--scenario", SCENARIO, "--fake-understand", FIXTURES / "phase32_fake_understand.json", "--server", ROOT / "server", "--out", d / "analyses.json"),
            ("freeze", "--scenario", SCENARIO, "--analyses", d / "analyses.json", "--server", ROOT / "server", "--out", d / "source.json"),
            ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "a", "--mode", "mock", "--mock-drafts", FIXTURES / "phase32_mock_drafts.json", "--out", d / "a.json"),
            ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "b", "--mode", "mock", "--mock-drafts", FIXTURES / "phase32_mock_drafts.json", "--out", d / "b.json"),
            ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "dry", "--out", d / "dry.json"),
        ]
        for step in steps:
            completed = tool(*step)
            if completed.returncode != 0:
                raise AssertionError(completed.stderr)
        cls.source = json.loads((d / "source.json").read_text(encoding="utf-8"))
        cls.rows = {r["id"]: r for r in json.loads((d / "b.json").read_text(encoding="utf-8"))}
        cls.dry = {r["id"]: r for r in json.loads((d / "dry.json").read_text(encoding="utf-8"))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_freeze_history_rules(self):
        items = {i["id"]: i["source_input"] for i in self.source["items"]}
        self.assertEqual(len(items), 16)
        n201 = items["N2-01"]["store"]["records"]
        self.assertTrue(n201[0]["delete_pending"])  # 삭제 중 기록은 저장소에 남아 있다(서비스와 같음)
        n304 = {d["record_id"]: d for d in items["N3-04"]["store"]["records"]}
        self.assertEqual((n304["N3-03"]["step"], n304["N3-03"]["stage_source"]), ("leaf", "parent"))
        self.assertEqual(n304["N3-03"]["stage"], "sprout")  # AI가 본 단계는 그대로
        same_day = [d["record_id"] for d in items["N2-03b"]["store"]["records"]]
        self.assertIn("N2-03", same_day)
        redraft = items["N1-06R"]
        self.assertEqual(redraft["kind"], "redraft")
        self.assertEqual([d["record_id"] for d in redraft["store"]["records"][:-1]],
                         [d["record_id"] for d in items["N1-06"]["store"]["records"][:-1]])  # 다시 쓰기도 같은 앞선 기록
        self.assertEqual(redraft["store"]["records"][-1]["analysis_mode"], "redraft")
        for item in self.source["items"]:
            self.assertEqual(item["source_digest"], me.digest(item["source_input"]))

    def test_service_path_and_derived(self):
        rows = self.dry
        self.assertTrue(all(r["draft"] is None and len(r["prompt_chars"]) == 1 for r in rows.values()))
        self.assertTrue(all(r["derived"]["records_queries"] == 1 for r in rows.values() if r["record_date"] != "2026-11-03"))
        # V2.1(Phase 4 정책): 반복 가족 활동은 기억으로 잇지 않는다(동결 Phase 3.2 기대값: ["activity"])
        self.assertEqual(rows["N1-05"]["memory"]["kinds"], [])
        # V2.1: 처음 수확한 날의 과거 근거는 가장 이른 기록 하나(동결 Phase 3.2 기대값: ["planting", "first_sprout"])
        self.assertEqual(rows["N1-06"]["memory"]["kinds"], ["planting"])
        # 다시 쓰기(N1-06R)는 첫 초안(N1-06)과 같은 근거
        self.assertEqual(rows["N1-06R"]["memory"]["kinds"], rows["N1-06"]["memory"]["kinds"])
        self.assertEqual(rows["N1-06R"]["derived"]["draft_facts"], rows["N1-06"]["derived"]["draft_facts"])
        self.assertEqual(rows["N1-06R"]["derived"]["memory_records"], rows["N1-06"]["derived"]["memory_records"])
        # 시나리오 기억 기대값과 다른 장면은 정확히 세 장면이고, 그 장면들도 필수 종류가 빠지기만 했다(다른 종류를 더하지 않음)
        expects = {r["id"]: r["expect"] for s in me.load_scenario(SCENARIO)["sets"] for r in s["records"] if r.get("evaluate")}
        self.assertEqual(set(expects), set(rows))
        differs = {sid for sid, e in expects.items() if not set(e.get("memory_kinds") or []) <= set(rows[sid]["memory"]["kinds"])}
        self.assertEqual(differs, POLICY_CHANGED_SCENES)
        for sid in POLICY_CHANGED_SCENES:
            self.assertEqual(expects[sid]["memory"], "required", sid)
            self.assertLess(set(rows[sid]["memory"]["kinds"]), set(expects[sid]["memory_kinds"]), sid)
        for sid, e in expects.items():
            kinds = set(rows[sid]["memory"]["kinds"])
            self.assertFalse(kinds & set(e.get("memory_kinds_forbidden") or []), sid)  # 쓰면 안 되는 종류는 어느 장면에도 없다
            if e["memory"] == "forbidden":
                self.assertEqual(kinds, set(), sid)
        self.assertEqual(rows["N3-05"]["memory"]["kinds"], ["bud"])
        self.assertEqual(rows["N2-03b"]["derived"]["previous_observation"]["record_date"], "2026-11-20")  # 같은 날 기록은 지난 기록이 아님
        self.assertEqual(rows["N3-04"]["derived"]["previous_observation"]["record_date"], "2026-11-08")  # 보호자가 바꾼 기록은 건너뜀
        self.assertIsNone(rows["N2-01"]["derived"]["previous_observation"])  # 삭제 중 기록은 쓰지 않음
        for row in rows.values():
            self.assertFalse(any(row["prompt_flags"].values()), row["id"])  # 이름·경로·저장 일기 글이 프롬프트에 없다

    def test_runs_have_same_source(self):
        a = {r["id"]: r for r in json.loads((self.dir / "a.json").read_text(encoding="utf-8"))}
        self.assertEqual({k: r["source_digest"] for k, r in a.items()}, {k: r["source_digest"] for k, r in self.rows.items()})
        self.assertEqual({k: r["source_digest"] for k, r in a.items()}, {k: r["source_digest"] for k, r in self.dry.items()})

    def test_compare_blind_key_and_score(self):
        d = self.dir
        out, key = d / "raters", d / "key"
        result = me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(d / "a.json"), "--candidate", str(d / "b.json"),
                          "--baseline-name", "V2", "--candidate-name", "NEW", "--out-dir", str(out), "--key-dir", str(key), "--seed", "3"])
        self.assertEqual(result, 0)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["blind.csv", "blind.html", "rater_guide.md"])
        self.assertEqual(sorted(p.name for p in key.iterdir()), ["answer_key.json", "auto_metrics.json", "compare.html", "input_check.json"])
        blind = (out / "blind.csv").read_text(encoding="utf-8") + (out / "blind.html").read_text(encoding="utf-8")
        for word in ("V2", "NEW", "baseline", "candidate"):
            self.assertNotIn(word, blind)
        self.assertIn("MOCK", blind)
        self.assertIn("삭제 중", blind)  # 앞선 기록 요약에 삭제 상태 표시
        metrics = json.loads((key / "auto_metrics.json").read_text(encoding="utf-8"))
        cand = metrics["candidate"]
        # V2.1: 기억 정책이 바뀐 세 장면만 memory_ok가 거짓이다(동결 Phase 3.2 기대값: 16/16)
        self.assertEqual(cand["memory_checked"], 16)
        self.assertEqual(cand["memory_ok"], 13)
        per = cand["per_scene"]
        self.assertEqual({sid for sid, c in per.items() if c["memory_ok"] is False}, POLICY_CHANGED_SCENES)
        for sid, c in per.items():
            with self.subTest(sid=sid):
                # 금지 기록 사용·지어낸 과거·개인정보 자동 검사는 모든 장면에서 그대로 걸리지 않아야 한다
                self.assertFalse(c["forbidden_record_used"])
                self.assertFalse(c["invented_past"])
                self.assertFalse(c["privacy_auto"])
                # 잘못된 과거 자동 판정은 정책이 바뀐 세 장면에서만, memory_ok 하나 때문에 켜진다
                self.assertEqual(c["wrong_past_auto"], sid in POLICY_CHANGED_SCENES)
                self.assertIs(c["memory_ok"], sid not in POLICY_CHANGED_SCENES)
        self.assertEqual(cand["forbidden_record_used"], 0)
        self.assertEqual(cand["invented_past"], 0)
        self.assertEqual(cand["privacy_auto"], 0)
        self.assertEqual(cand["same_evidence"], {"N1-06R": True, "N3-05R": True})
        self.assertEqual(cand["per_scene"]["N4-06"]["must_not_hits"], ["다른 사람의 동작을 아이 일로 씀"])  # 가짜 응답의 일부러 넣은 위반
        answer = json.loads((key / "answer_key.json").read_text(encoding="utf-8"))
        self.assertFalse(answer["completeness"]["formal"])  # mock·같은 서버 → 개발용
        self.assertIn("개발용", (out / "blind.html").read_text(encoding="utf-8"))
        r1 = self.rating(out, answer, d / "m1.csv", "R1", override=self.better_candidate)
        r2 = self.rating(out, answer, d / "m2.csv", "R2", override=self.better_candidate, nat=5)
        self.assertEqual(me.main(["score", "--key-dir", str(key), "--ratings", str(r1), str(r2), "--out", str(d / "m.json")]), 0)
        verdict = json.loads((d / "m.json").read_text(encoding="utf-8"))
        self.assertEqual(verdict["status"], "not_formal")  # mock 결과로는 채택 판정을 내지 않는다
        self.assertEqual(verdict["evaluation"], "not_formal")
        self.assertTrue(any("mode=mock" in p for p in verdict["formal_problems"]))

    # ---------------------------------------------------------------- 정식 평가 경로(실제 결과 모양의 가짜 행)
    @staticmethod
    def rating(out, answer, path, rater, factual=0, privacy="X", past="X", nat=4, per=4, pref="같음", override=None):
        with (out / "blind.csv").open(encoding="utf-8") as file:
            rows = list(csv.reader(file))
        filled = [rows[0]]
        for row in rows[1:]:
            row = list(row)
            row[8:20] = [str(factual), privacy, past, str(nat), str(per), "", str(factual), privacy, past, "4", str(per), ""]
            row[-2], row[-1] = pref, rater
            if override:
                override(row, answer["scenes"][row[0]])
            filled.append(row)
        with path.open("w", encoding="utf-8", newline="") as file:
            csv.writer(file).writerows(filled)
        return path

    @staticmethod
    def better_candidate(row, scene):
        n = "1" if scene["글 1"] == "candidate" else "2"
        offset = 8 if n == "1" else 14
        row[offset + 3], row[offset + 4] = "5", "5"
        row[-2] = n

    def live_like(self, name, fingerprint, change=None):
        rows = json.loads((self.dir / "b.json").read_text(encoding="utf-8"))
        for row in rows:
            row.update(mode="live", model="gemini-test", server_verified_manifest="manifest.json", server_fingerprint=fingerprint)
        if change:
            rows = change(rows)
        path = self.dir / name
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return path

    def formal_key(self, tag, base_change=None, cand_change=None):
        d = self.dir
        base, cand = self.live_like(f"{tag}_base.json", "fp-v2", base_change), self.live_like(f"{tag}_cand.json", "fp-new", cand_change)
        out, key = d / f"{tag}_raters", d / f"{tag}_key"
        code = me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(base), "--candidate", str(cand),
                        "--out-dir", str(out), "--key-dir", str(key), "--seed", "3"])
        answer = json.loads((key / "answer_key.json").read_text(encoding="utf-8")) if code == 0 else None
        return code, out, key, answer

    def adjudicate(self, verdict, path):
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["장면", "글", "항목", "최종"])
            for item in verdict["adjudication_needed"]:
                writer.writerow([item["장면"], item["글"], {"factual": "사실", "privacy": "개인정보", "past": "과거"}[item["항목"]], 0])
        return path

    def score(self, key, *ratings, adjudication=None, name="v.json"):
        args = ["score", "--key-dir", str(key), "--ratings", *map(str, ratings), "--out", str(self.dir / name)]
        if adjudication:
            args += ["--adjudication", str(adjudication)]
        code = me.main(args)
        return code, (json.loads((self.dir / name).read_text(encoding="utf-8")) if code == 0 else None)

    def test_formal_score_paths(self):
        d = self.dir
        code, out, key, answer = self.formal_key("f")
        self.assertEqual(code, 0)
        self.assertTrue(answer["completeness"]["formal"], answer["completeness"]["problems"])
        r1 = self.rating(out, answer, d / "f1.csv", "R1", override=self.better_candidate)
        r2 = self.rating(out, answer, d / "f2.csv", "R2", override=self.better_candidate, nat=5)
        # 자동 표시(가짜 응답에 일부러 넣은 위반) 때문에 판정표 전에는 fail
        _, verdict = self.score(key, r1, r2, name="f_v1.json")
        self.assertEqual((verdict["evaluation"], verdict["status"]), ("formal", "fail"))
        self.assertFalse(verdict["checks"]["major_factual_errors"])
        self.assertEqual(verdict["preference_scenes"]["candidate"], 16)
        adjudication = self.adjudicate(verdict, d / "f_adj.csv")
        _, verdict = self.score(key, r1, r2, adjudication=adjudication, name="f_v2.json")
        self.assertEqual(verdict["status"], "pass", verdict["checks"])
        # 평가자 한 명이 개인정보 O → 오류(판정표 전)
        r3 = self.rating(out, answer, d / "f3.csv", "R3", privacy="O", override=self.better_candidate)
        _, verdict = self.score(key, r1, r3, adjudication=adjudication, name="f_v3.json")
        self.assertFalse(verdict["checks"]["privacy_exposures"])
        # 평가자 한 명 → 정식 판정 아님
        _, verdict = self.score(key, r1, adjudication=adjudication, name="f_v4.json")
        self.assertEqual(verdict["status"], "not_formal")
        self.assertFalse(verdict["checks"]["raters"])
        # 빈 칸·같은 파일 두 번·내용이 같은 파일·같은 평가자 ID·같은 장면 두 줄 → 오류(종료 코드 2)
        empty = self.rating(out, answer, d / "f5.csv", "R5", override=lambda row, scene: row.__setitem__(11, ""))
        self.assertEqual(self.score(key, r1, empty)[0], 2)
        self.assertEqual(self.score(key, r1, r1)[0], 2)
        copy = self.rating(out, answer, d / "f6.csv", "R6", override=self.better_candidate)  # r1과 점수가 같고 ID만 다름
        self.assertEqual(self.score(key, r1, copy)[0], 2)
        same_id = self.rating(out, answer, d / "f7.csv", "R1", override=self.better_candidate, nat=3)
        self.assertEqual(self.score(key, r1, same_id)[0], 2)
        with r2.open(encoding="utf-8") as file:
            rows = list(csv.reader(file))
        doubled = d / "f8.csv"
        with doubled.open("w", encoding="utf-8", newline="") as file:
            csv.writer(file).writerows([*rows, rows[1]])
        self.assertEqual(self.score(key, r1, doubled)[0], 2)
        # 평가자 ID가 없는 평가표 → 정식 판정 아님
        anonymous = self.rating(out, answer, d / "f9.csv", "", override=self.better_candidate, nat=5, per=3)
        _, verdict = self.score(key, r1, anonymous, adjudication=adjudication, name="f_v9.json")
        self.assertEqual(verdict["status"], "not_formal")
        self.assertIn("평가자 ID가 없는 평가표가 있어요", verdict["formal_problems"])

    def test_incomplete_evaluations_are_not_formal(self):
        d = self.dir
        # 장면 누락(개발용 일부 장면) → 비교는 되지만 정식 아님
        code, out, key, answer = self.formal_key("p", base_change=lambda rows: rows[:5], cand_change=lambda rows: rows[:5])
        self.assertEqual(code, 0)
        self.assertFalse(answer["completeness"]["formal"])
        self.assertEqual(len(answer["completeness"]["missing"]), 11)
        r1 = self.rating(out, answer, d / "p1.csv", "R1", override=self.better_candidate)
        r2 = self.rating(out, answer, d / "p2.csv", "R2", override=self.better_candidate, nat=5)
        _, verdict = self.score(key, r1, r2, name="p_v.json")
        self.assertEqual(verdict["status"], "not_formal")  # 1~5장면만으로는 채택 pass가 나지 않는다
        self.assertIn(verdict["reference_status"], {"pass", "fail", "pending"})
        # 생성 실패(빈 일기)
        def fail_one(rows):
            rows[3] = {**rows[3], "draft": None, "error": "AI_ERROR"}
            return rows
        code, _, _, answer = self.formal_key("g", cand_change=fail_one)
        self.assertEqual(code, 0)
        self.assertFalse(answer["completeness"]["formal"])
        self.assertEqual(answer["completeness"]["failures"], {"candidate": [json.loads((d / "b.json").read_text())[3]["id"]]})
        # 예외 행이 남은 결과
        code, _, _, answer = self.formal_key("e", base_change=lambda rows: [{**rows[0], "exception": "ServerError:503"}, *rows[1:]])
        self.assertFalse(answer["completeness"]["formal"])
        # 같은 장면 두 번 → 비교하지 않음
        code, *_ = self.formal_key("dup", cand_change=lambda rows: [*rows, rows[0]])
        self.assertEqual(code, 2)
        # 시나리오에 없는 장면 → 비교하지 않음
        code, *_ = self.formal_key("unk", base_change=lambda rows: [{**rows[0], "id": "ZZ"}, *rows[1:]],
                                   cand_change=lambda rows: [{**rows[0], "id": "ZZ"}, *rows[1:]])
        self.assertEqual(code, 2)
        # 두 버전 서버가 같거나 manifest 확인이 없으면 정식 아님
        same = self.live_like("same_base.json", "fp-new")
        code = me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(same), "--candidate", str(self.live_like("same_cand.json", "fp-new")),
                        "--out-dir", str(d / "s_raters"), "--key-dir", str(d / "s_key")])
        self.assertEqual(code, 0)
        problems = json.loads((d / "s_key" / "answer_key.json").read_text(encoding="utf-8"))["completeness"]["problems"]
        self.assertIn("두 버전의 서버 코드가 같아요", problems)

    def test_compare_refuses_mismatch_and_repo(self):
        d = self.dir
        rows = json.loads((d / "a.json").read_text(encoding="utf-8"))
        rows[0]["source_input"] = {**rows[0]["source_input"], "tone": "child"}
        rows[0]["source_digest"] = me.digest(rows[0]["source_input"])
        bad = d / "bad.json"
        bad.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(bad), "--candidate", str(d / "b.json"),
                                  "--out-dir", str(d / "x1"), "--key-dir", str(d / "k1")]), 2)
        self.assertFalse((d / "x1").exists())
        with self.assertRaises(SystemExit):
            me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(d / "a.json"), "--candidate", str(d / "b.json"),
                     "--out-dir", str(ROOT / "eval" / "results" / "never"), "--key-dir", str(d / "k2")])
        with self.assertRaises(SystemExit):  # 정답표를 평가자 폴더 안에 두지 않는다
            me.main(["compare", "--scenario", str(SCENARIO), "--baseline", str(d / "a.json"), "--candidate", str(d / "b.json"),
                     "--out-dir", str(d / "x3"), "--key-dir", str(d / "x3" / "key")])
        self.assertFalse((ROOT / "eval" / "results" / "never").exists())

    def test_guards_and_resume(self):
        d = self.dir
        live = tool("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "x", "--mode", "live", "--out", d / "live.json",
                    env={"GCP_PROJECT": "x", "GEMINI_LOCATION": "x", "GEMINI_MODEL": "x"})
        self.assertNotEqual(live.returncode, 0)
        self.assertIn("--confirm-paid-gemini", live.stderr)
        no_cap = tool("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "x", "--mode", "live", "--confirm-paid-gemini",
                      "--out", d / "live.json", env={"GCP_PROJECT": "x", "GEMINI_LOCATION": "x", "GEMINI_MODEL": "x"})
        self.assertIn("--max-calls", no_cap.stderr)
        analyze_live = tool("analyze", "--scenario", SCENARIO, "--server", ROOT / "server", "--mode", "live", "--out", d / "an_live.json")
        self.assertIn("--confirm-paid-gemini", analyze_live.stderr)
        images = d / "images_partial"  # 사진이 하나라도 없으면 유료 호출 전에 멈춘다
        images.mkdir()
        (images / "N1-01_p0.jpg").write_bytes(b"x")
        no_photo = tool("analyze", "--scenario", SCENARIO, "--server", ROOT / "server", "--mode", "live", "--confirm-paid-gemini",
                        "--max-calls", 23, "--images", images, "--out", d / "an_live.json",
                        env={"GCP_PROJECT": "x", "GEMINI_LOCATION": "x", "GEMINI_MODEL": "x"})
        self.assertEqual(no_photo.returncode, 2)
        self.assertIn("파일이 없어요", no_photo.stderr)
        self.assertFalse((d / "an_live.json").exists())
        self.assertFalse((d / "an_live.json.partial.jsonl").exists())
        inside = tool("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "x", "--out", ROOT / "eval" / "results" / "never.json")
        self.assertNotEqual(inside.returncode, 0)
        self.assertFalse((ROOT / "eval" / "results" / "never.json").exists())
        common = ("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "b", "--mode", "mock",
                  "--mock-drafts", FIXTURES / "phase32_mock_drafts.json", "--out", d / "resume.json")
        stopped = tool(*common, "--max-calls", 5)
        self.assertEqual(stopped.returncode, 4)
        self.assertTrue((d / "resume.json.partial.jsonl").exists())
        again = tool(*common, "--max-calls", 5)
        self.assertNotEqual(again.returncode, 0)  # partial이 있으면 --resume 없이는 멈춘다
        self.assertEqual(tool(*common, "--max-calls", 5, "--resume").returncode, 4)  # 같은 상한이면 다시 멈춘다(호출 0회)
        raised = tool(*common, "--max-calls", 60, "--resume")
        self.assertNotEqual(raised.returncode, 0)  # 상한을 바꾸려면 추가 승인 표시가 있어야 한다
        self.assertIn("--approve-max-calls-change", raised.stderr)
        self.assertEqual(tool(*common, "--max-calls", 60, "--resume", "--approve-max-calls-change").returncode, 0)
        info = json.loads((d / "resume.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["max_calls_history"][0]["from"], 5)
        self.assertEqual((info["status"], info["max_calls"], info["calls_used"]), ("complete", 60, 20))
        resumed = json.loads((d / "resume.json").read_text(encoding="utf-8"))
        strip = lambda r: {k: v for k, v in r.items() if k != "call_ms"}  # noqa: E731
        self.assertEqual([strip(r) for r in resumed], [strip(r) for r in self.rows.values()])
        self.assertFalse((d / "resume.json.partial.jsonl").exists())
        changed = json.loads((d / "source.json").read_text(encoding="utf-8"))
        changed["items"][0]["source_input"]["tone"] = "child"
        (d / "tampered.json").write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        tampered = tool("run", "--source", d / "tampered.json", "--server", ROOT / "server", "--label", "x", "--out", d / "t.json")
        self.assertIn("source_digest", tampered.stderr)

    def test_resume_refuses_different_conditions(self):
        d = self.dir
        child = json.loads((d / "source.json").read_text(encoding="utf-8"))
        for item in child["items"]:
            item["source_input"]["tone"] = "child"
            item["source_digest"] = me.digest(item["source_input"])
        (d / "source_child.json").write_text(json.dumps(child, ensure_ascii=False), encoding="utf-8")
        base = ("run", "--server", ROOT / "server", "--label", "c", "--mode", "mock", "--mock-drafts", FIXTURES / "phase32_mock_drafts.json",
                "--max-calls", 5, "--out", d / "cond.json")
        self.assertEqual(tool(base[0], "--source", d / "source.json", *base[1:]).returncode, 4)
        other_source = tool(base[0], "--source", d / "source_child.json", *base[1:], "--resume")
        self.assertNotEqual(other_source.returncode, 0)
        self.assertIn("source_digest", other_source.stderr)
        other_label = tool("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "zz", "--mode", "mock",
                           "--mock-drafts", FIXTURES / "phase32_mock_drafts.json", "--max-calls", 5, "--out", d / "cond.json", "--resume")
        self.assertIn("label", other_label.stderr)
        other_mode = tool("run", "--source", d / "source.json", "--server", ROOT / "server", "--label", "c", "--max-calls", 5,
                          "--out", d / "cond.json", "--resume")
        self.assertIn("mode", other_mode.stderr)
        self.assertFalse((d / "cond.json").exists())

    def test_exception_then_resume_counts_failed_calls(self):
        d = self.dir
        original = me.rh.FakeModels.generate_content
        seen = {"n": 0}
        first_calls = self.rows[self.source["items"][0]["id"]]["attempts"]

        def flaky(models, *args, **kwargs):
            seen["n"] += 1
            if seen["n"] == first_calls + 1:  # 두 번째 장면의 첫 호출이 실패(프롬프트는 이미 보냄)
                models.prompts.append(kwargs.get("contents", ""))
                raise RuntimeError("fake 503")
            return original(models, *args, **kwargs)

        common = ["run", "--source", str(d / "source.json"), "--server", str(ROOT / "server"), "--label", "x", "--mode", "mock",
                  "--mock-drafts", str(FIXTURES / "phase32_mock_drafts.json"), "--max-calls", "60", "--out", str(d / "exc.json")]
        with mock.patch.object(me.rh.FakeModels, "generate_content", flaky):
            self.assertEqual(me.main(common), 3)
        info = json.loads((d / "exc.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual((info["status"], info["calls_used"], info["error_scenes"]), ("stopped_exception", first_calls + 1, 1))
        self.assertEqual(me.main([*common, "--resume"]), 0)
        rows = json.loads((d / "exc.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 16)
        self.assertFalse(any(row["exception"] for row in rows))  # 예외 장면은 다시 돌아 정상 행만 남는다
        failed_id = self.source["items"][1]["id"]
        self.assertEqual(next(r for r in rows if r["id"] == failed_id)["draft"], self.rows[failed_id]["draft"])
        info = json.loads((d / "exc.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["calls_used"], 21)  # 정상 20회 + 실패 1회

    def test_analyze_exception_counts_failed_call(self):
        d = self.dir
        original = me.FakeUnderstand.generate_content

        def boom(models, *args, **kwargs):
            if models.current == "N1-03":
                models.prompts.append("x")
                raise RuntimeError("fake 500")
            return original(models, *args, **kwargs)

        common = ["analyze", "--scenario", str(SCENARIO), "--fake-understand", str(FIXTURES / "phase32_fake_understand.json"),
                  "--server", str(ROOT / "server"), "--max-calls", "30", "--out", str(d / "an_exc.json")]
        with mock.patch.object(me.FakeUnderstand, "generate_content", boom):
            self.assertEqual(me.main(common), 3)
        info = json.loads((d / "an_exc.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["calls_used"], 3)  # 성공 2 + 실패 1
        self.assertEqual(me.main([*common, "--resume"]), 0)
        info = json.loads((d / "an_exc.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["calls_used"], 24)  # 23 + 실패 1
        result = json.loads((d / "an_exc.json").read_text(encoding="utf-8"))
        self.assertEqual(result["records"], json.loads((d / "analyses.json").read_text(encoding="utf-8"))["records"])


class PreferenceAndLogTests(unittest.TestCase):
    SCENE = {"글 1": "candidate", "글 2": "baseline"}

    def test_preference_majority_boundaries(self):
        win = lambda *choices: me.preference_winner(list(choices), self.SCENE)  # noqa: E731
        self.assertEqual(win("1", "같음"), "tie")  # 후보 1 · 같음 1 → 동률
        self.assertEqual(win("같음", "같음", "2"), "tie")  # 같음 최다 → 무승부
        self.assertEqual(win("1", "2"), "tie")
        self.assertEqual(win("1", "1"), "candidate")
        self.assertEqual(win("1", "1", "2"), "candidate")
        self.assertEqual(win("1", "1", "같음"), "candidate")
        self.assertEqual(win("2", "2", "1"), "baseline")
        self.assertEqual(win("1", "2", "같음"), "tie")
        self.assertEqual(win("1", "1", "2", "2"), "tie")
        self.assertEqual(win("1", "1", "같음", "같음", "2"), "tie")
        self.assertEqual(win("같음", "같음"), "tie")

    def test_score_uses_three_way_majority(self):
        answer = {"scenes": {"S01": {"id": "A", "글 1": "candidate", "글 2": "baseline"}}}
        metrics = {v: {"per_scene": {"A": {"factual_auto": False, "privacy_auto": False, "wrong_past_auto": False}}, "rewrite_rate": 0.0}
                   for v in ("baseline", "candidate")}
        text = {"factual": 0, "privacy": False, "past": False, "natural": 4, "personal": 4}
        ratings = [{"S01": {"texts": {"1": text, "2": text}, "preference": p}} for p in ("같음", "같음", "2")]
        verdict = me.score(answer, metrics, ratings, {})
        self.assertEqual(verdict["preference_scenes"], {"baseline": 0, "candidate": 0, "tie": 1})
        self.assertEqual(verdict["status"], "not_formal")  # 완전성 정보 없는 정답표·1장면은 정식 판정이 아니다

    def test_run_log_counts_orphans_and_locks_conditions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.json"
            log = me.run_log.RunLog.open(out, {"mode": "live", "source": "a"}, 10, False, False, reserve=3)
            log.start("s1")
            log.done("s1", {"id": "s1"}, 2, 2)
            log.start("s2")
            log.error("s2", "ServerError:503", 1, 1)
            log.start("s3")  # 프로세스가 여기서 죽음
            state = log.state()
            self.assertEqual((state["used"], state["errors"], state["orphans"]), (2 + 1 + 3, 1, 1))
            self.assertEqual(list(state["done"]), ["s1"])
            self.assertTrue(log.can_start())  # 6 + 3 ≤ 10
            log.start("s4")  # 이것도 끝나지 않음 → 9
            self.assertFalse(log.can_start())  # 9 + 3 > 10
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.json"
            log = me.run_log.RunLog.open(out, {"mode": "live"}, 10, False, False, reserve=3)
            log.start("a")
            log.done("a", {}, 1, 3)  # HTTP 3회(숨은 재시도) → 3회로 센다
            self.assertEqual(log.used(), 3)
            self.assertIn("숨은 재시도", me.run_log.check_http(1, 3))
            self.assertIsNone(me.run_log.check_http(1, 1))
            with self.assertRaises(SystemExit):
                me.run_log.RunLog.open(out, {"mode": "mock"}, 10, True, False, reserve=3)
            with self.assertRaises(SystemExit):
                me.run_log.RunLog.open(out, {"mode": "live"}, 12, True, False, reserve=3)
            with self.assertRaises(SystemExit):
                me.run_log.RunLog.open(out, {"mode": "live"}, 10, False, False, reserve=3)  # --resume 없이
            again = me.run_log.RunLog.open(out, {"mode": "live"}, 10, True, False, reserve=3)
            self.assertEqual(again.used(), 3)

    def test_sdk_retry_guard(self):
        from types import SimpleNamespace
        me.run_log.check_sdk_retry(SimpleNamespace(retry_options=None))
        me.run_log.check_sdk_retry(SimpleNamespace(retry_options=SimpleNamespace(attempts=1)))
        with self.assertRaises(SystemExit):
            me.run_log.check_sdk_retry(SimpleNamespace(retry_options=SimpleNamespace(attempts=None)))
        with self.assertRaises(SystemExit):
            me.run_log.check_sdk_retry(SimpleNamespace(retry_options=SimpleNamespace(attempts=5)))


if __name__ == "__main__":
    unittest.main()
