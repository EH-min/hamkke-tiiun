"""replay_heldout.py·draft_metrics.py·pilot_compare.py 검증. 입력은 손으로 만든 작은 held-out 모양 자료다(실제 결과가 아니다).
Gemini는 부르지 않는다(dry-run·mock)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

EVAL = Path(__file__).resolve().parents[1]
ROOT = EVAL.parent
sys.path.insert(0, str(EVAL))
import draft_metrics as dm  # noqa: E402
import pilot_compare as pc  # noqa: E402
import replay_heldout as rh  # noqa: E402


def heldout_row(name, record_date, day, saved_step, draft, photos, trusted=True, stage_reason="잎이 보여요", facts=None):
    return {
        "name": name, "photo_count": len(photos), "record_date": record_date, "day": day, "expected_step": saved_step,
        "ai_stage": "leaf_growth", "conf": 0.9, "saved_step": saved_step, "trusted": trusted,
        "reason": stage_reason if trusted else None, "compared_with": None, "change": None, "care": None,
        "activities": ["observe"], "photos": photos, "child_emotions": [None] * len(photos),
        "stage_reason": stage_reason if trusted else None, "facts": facts or {}, "draft_attempts": 1,
        "draft_feedbacks": [], "draft_before": None, "draft": draft, "draft_error": None,
    }


class MetricsTests(unittest.TestCase):
    def test_sentence_and_char_counts(self):
        row = {"draft": "주황색 메리골드 잎이 났어요.\n{아이}가 물을 부었어요.", "facts": {}, "descriptions": ["아이가 물을 붓고 있어요."]}
        m = dm.row_metrics(row)
        self.assertEqual((m["sentences"], m["display_lines"]), (2, 2))
        self.assertEqual(m["chars"], len("주황색 메리골드 잎이 났어요.아이가 물을 부었어요."))
        self.assertTrue(m["child_action_expected"] and m["child_action_written"])
        # 한 줄에 두 문장이면 논리 문장 2, 표시 줄 1
        two_in_one = dm.row_metrics({"draft": "잎이 났어요. 물을 부었어요.", "facts": {}})
        self.assertEqual((two_in_one["sentences"], two_in_one["display_lines"]), (2, 1))

    def test_errors(self):
        self.assertTrue(dm.row_metrics({"draft": "메리골드(주황색)가 폈어요.", "facts": {}})["product_name_error"])
        self.assertTrue(dm.row_metrics({"draft": "심은 지 0일째예요.", "facts": {"심은 지 며칠째": "심은 날"}})["day_error"])
        self.assertTrue(dm.row_metrics({"draft": "심은 지 13일째예요.", "facts": {"심은 지 며칠째": "14일째"}})["day_error"])
        self.assertFalse(dm.row_metrics({"draft": "심은 지 14일째예요.", "facts": {"심은 지 며칠째": "14일째"}})["day_error"])
        self.assertTrue(dm.row_metrics({"draft": "심은 지 5일째예요.", "facts": {"식물 이름": "딜"}})["day_error"])

    def test_summary_rates_and_failures(self):
        rows = [
            {"label": "x", "run": 1, "draft": "잎이 났어요.", "facts": {}, "attempts": 1},
            {"label": "x", "run": 1, "draft": "잎이 났어요.\n물을 부었어요.\n키트가 하얘요.", "facts": {}, "attempts": 2},
            {"label": "x", "run": 1, "draft": None, "facts": {}, "attempts": 3, "error": "AI_ERROR"},
        ]
        summary = dm.summarize(rows)
        self.assertEqual(summary["failure_rate"], round(1 / 3, 3))
        self.assertEqual(summary["sentences_mean"], 2.0)
        self.assertEqual(summary["sentence_share"]["1"], 0.5)
        self.assertEqual(summary["rewrite_rate"], round(2 / 3, 3))
        self.assertEqual(summary["same_opening_dups"], 1)

    def test_review_csv_has_no_names(self):
        rows = [{"label": "after", "run": 1, "name": "A01", "descriptions": ["아이가 물을 붓고 있어요."], "draft": "{아이}가 물을 부었어요."}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.csv"
            dm.write_review_csv(rows, path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("{아이}가 물을 부었어요.", text)
        self.assertIn("사진과 맞음", text)


class HeldoutFixture(unittest.TestCase):
    """작은 held-out 모양 폴더(테스트 자료). 테스트는 아래 하위 클래스에 있다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "out").mkdir()
        scenes = {"A": {"cast": "", "scenes": [{"name": "A01_심기", "photos": ["child planting"]},
                                               {"name": "A02_식물만", "photos": ["only the planter. No people."]}]},
                  "B": {"cast": "", "scenes": [{"name": "B01_심기", "photos": ["child planting"]}]}}
        (root / "scenes.json").write_text(json.dumps(scenes), encoding="utf-8")
        a = [heldout_row("A01_심기", "2026-11-10", 0, "plant", "딜을 심은 지 0일째, 키트를 넣었어요.", ["아이가 키트를 넣고 있어요."],
                         facts={"식물 이름": "딜", "심은 지 며칠째": "심은 날", "다음에 올 일": "싹 기다리기 단계"}),
             heldout_row("A02_식물만", "2026-11-15", 5, "wait", "{아이}가 물을 부었어요.\n딜 키트가 하얘요.", ["키트 구멍이 비어 있어요."],
                         trusted=False, facts={"식물 이름": "딜", "지난 기록 뒤 일수": "5일 만"})]
        b = [heldout_row("B01_심기", "2026-11-01", 0, "plant", "메리골드(주황색)를 심었어요.", ["아이가 키트를 넣고 있어요."],
                         facts={"식물 이름": "메리골드(주황색)", "심은 지 며칠째": "심은 날", "다음에 올 일": "싹 기다리기 단계"})]
        (root / "out" / "after_A_run1.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        (root / "out" / "after_B_run1.json").write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        self.root = root
        self.out_tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.out_tmp.name)

    def tearDown(self):
        self.tmp.cleanup()
        self.out_tmp.cleanup()

    def run_replay(self, mode, out_name):
        out = self.out_dir / out_name
        env = {**os.environ, "GCP_PROJECT": "", "GEMINI_LOCATION": "", "GEMINI_MODEL": ""}
        env.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
        completed = subprocess.run(
            [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
             "--label", "after", "--scenes", "all", "--mode", mode, "--out", str(out)],
            capture_output=True, text=True, env=env, cwd=ROOT,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(out.read_text(encoding="utf-8"))


@unittest.skipUnless(os.environ.get("DIARY_EVAL_SERVER_TESTS", "1") == "1", "서버 의존성이 없는 환경")
class ReplayTests(HeldoutFixture):
    """작은 held-out 모양 폴더로 replay_heldout.py를 끝까지 돌린다(dry-run·mock)."""

    def test_dry_run_and_mock(self):
        dry = self.run_replay("dry-run", "dry.json")
        self.assertEqual([r["name"] for r in dry], ["A01_심기", "A02_식물만", "B01_심기"])
        self.assertTrue(all(r["draft"] is None and len(r["prompt_chars"]) == 1 for r in dry))
        self.assertEqual(dry[2]["facts"]["식물 이름"], "주황색 메리골드")
        self.assertEqual(dry[1]["subjects"], ["plant"])
        mock = self.run_replay("mock", "mock.json")
        by_name = {r["name"]: r for r in mock}
        self.assertEqual(by_name["A01_심기"]["draft"], "딜을 심은 날, 키트를 넣었어요.")
        self.assertEqual(by_name["A02_식물만"]["draft"], "딜 키트가 하얘요.")  # 식물만 사진의 아이 줄은 빠진다
        self.assertEqual(by_name["B01_심기"]["draft"], "주황색 메리골드를 심었어요.")
        # 같은 이름으로 다시 쓰지 않는다
        out = self.out_dir / "mock.json"
        again = subprocess.run([sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server",
                                str(ROOT / "server"), "--label", "after", "--out", str(out)], capture_output=True, text=True, cwd=ROOT)
        self.assertNotEqual(again.returncode, 0)

    def test_memory_report_has_no_text(self):
        # Phase 3: 행마다 고른 재배 기억 요약을 남기되, 사진 설명·식물 모습 같은 본문은 넣지 않는다
        dry = self.run_replay("dry-run", "dry.json")
        for row in dry:
            self.assertEqual(set(row["memory"]), {"kinds", "labels", "count", "previous_observation", "dropped_previous", "notes"})
        self.assertEqual(dry[0]["memory"]["count"], 0)  # 심은 날
        text = json.dumps([row["memory"] for row in dry], ensure_ascii=False)
        for leaked in ("키트를 넣고", "구멍이 비어"):
            self.assertNotIn(leaked, text)

    def test_live_requires_confirmation(self):
        completed = subprocess.run(
            [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
             "--label", "after", "--mode", "live", "--out", str(self.out_dir / "live.json")],
            capture_output=True, text=True, cwd=ROOT, env={**os.environ, "GEMINI_MODEL": "x", "GCP_PROJECT": "x", "GEMINI_LOCATION": "x"},
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("--confirm-paid-gemini", completed.stderr)
        self.assertFalse((self.out_dir / "live.json").exists())

    def test_refuses_output_inside_repo_or_heldout(self):
        for out in (ROOT / "eval" / "results" / "never.json", self.root / "never.json"):
            completed = subprocess.run(
                [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
                 "--label", "after", "--out", str(out)], capture_output=True, text=True, cwd=ROOT,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertFalse(out.exists())

    def test_input_state_digest_and_provenance(self):
        dry = self.run_replay("dry-run", "dry.json")
        mock = self.run_replay("mock", "mock.json")
        # 같은 코드·같은 재구성 입력이면 모드가 달라도 입력 digest가 같다
        self.assertEqual([r["input_digest"] for r in dry], [r["input_digest"] for r in mock])
        row = dry[1]
        self.assertEqual(row["input_digest"], rh.digest(row["input_state"]))
        self.assertEqual(row["input_state"]["subjects"], ["plant"])
        self.assertIn("subjects", row["input_provenance"]["estimated"])
        self.assertIn("previous_observation", row["input_provenance"]["reconstructed"])
        self.assertIn("stage_reason", row["input_provenance"]["stored"])
        self.assertIsNone(row["server_verified_commit"])
        self.assertEqual(len(row["server_fingerprint"]), 64)


    def test_source_and_derived_are_separated(self):
        # Phase 3.2: 원본 입력(source)과 버전이 계산한 값(derived)을 나눠 남긴다. 예전 input_state·input_digest는 그대로 둔다
        dry = self.run_replay("dry-run", "dry.json")
        mock = self.run_replay("mock", "mock.json")
        self.assertEqual([r["source_digest"] for r in dry], [r["source_digest"] for r in mock])
        row = dry[1]
        self.assertEqual(row["source_digest"], rh.digest(row["source_input"]))
        self.assertEqual(row["derived_digest"], rh.digest(row["derived"]))
        for name in rh.DERIVED_INPUT_FIELDS:
            self.assertNotIn(name, row["source_input"])
            self.assertIn(name, row["input_state"])  # 예전 형식은 그대로
        self.assertEqual([h["name"] for h in row["source_input"]["history"]], ["A01_심기"])  # 앞선 기록의 원본 행
        self.assertEqual(dry[0]["source_input"]["history"], [])
        self.assertEqual(set(row["derived"]), {"base_step", "previous_record_date", "previous_observation", "memory_records",
                                               "draft_facts", "draft_guide", "prompt_sha256"})
        self.assertEqual(len(row["derived"]["prompt_sha256"]), 1)


@unittest.skipUnless(os.environ.get("DIARY_EVAL_SERVER_TESTS", "1") == "1", "서버 의존성이 없는 환경")
class SnapshotAndMockSourceTests(HeldoutFixture):
    """Phase 2.3: 작업 트리 스냅샷 manifest 확인, 이전 결과의 일기를 mock 응답으로 쓰기."""

    def replay(self, *extra, out="snap.json", mode="mock"):
        env = {**os.environ, "GCP_PROJECT": "", "GEMINI_LOCATION": "", "GEMINI_MODEL": ""}
        env.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
        return subprocess.run(
            [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
             "--label", "after", "--scenes", "all", "--mode", mode, "--out", str(self.out_dir / out), *extra],
            capture_output=True, text=True, env=env, cwd=ROOT,
        )

    def test_verify_manifest(self):
        files = rh.server_files(ROOT / "server")
        good = self.out_dir / "manifest.json"
        good.write_text(json.dumps({"server_files": files}), encoding="utf-8")
        self.assertEqual(rh.verify_server_manifest(ROOT / "server", good), [])
        changed = dict(files)
        name = sorted(changed)[0]
        changed[name] = "0" * 40
        changed["없는파일.py"] = "1" * 40
        bad = self.out_dir / "bad.json"
        bad.write_text(json.dumps({"server_files": changed}), encoding="utf-8")
        problems = rh.verify_server_manifest(ROOT / "server", bad)
        self.assertIn(f"다름: {name}", problems)
        self.assertIn("없음: 없는파일.py", problems)
        refused = self.replay("--verify-manifest", str(bad), mode="dry-run")
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse((self.out_dir / "snap.json").exists())
        accepted = self.replay("--verify-manifest", str(good), mode="dry-run", out="ok.json")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual({row["server_verified_manifest"] for row in json.loads((self.out_dir / "ok.json").read_text())}, {str(good)})

    def test_mock_source_uses_previous_final_drafts(self):
        source = [{"set": "A", "name": "A01_심기", "run": 1, "draft": "아이가 키트를 넣었어요."},
                  {"set": "A", "name": "A02_식물만", "run": 1, "draft": "딜 키트가 하얘요."},
                  {"set": "B", "name": "B01_심기", "run": 1, "draft": None}]
        path = self.out_dir / "source.json"
        path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
        completed = self.replay("--mock-source", str(path))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows = {row["name"]: row for row in json.loads((self.out_dir / "snap.json").read_text())}
        self.assertEqual(rows["A01_심기"]["draft"], "{아이}가 키트를 넣었어요.")  # 새 후처리(아이 자리)가 적용됨
        self.assertEqual(rows["B01_심기"]["error"], "AI_ERROR")  # 이전에 실패한 장면은 빈 응답
        self.assertNotIn("키트를 넣었", completed.stderr)  # 콘솔에는 개수만
        self.assertNotEqual(self.replay("--mock-source", str(path), mode="dry-run", out="x.json").returncode, 0)


@unittest.skipUnless(os.environ.get("DIARY_EVAL_SERVER_TESTS", "1") == "1", "서버 의존성이 없는 환경")
class CheckpointTests(HeldoutFixture):
    """Phase 2.2: 장면별 중간 저장·이어 하기·호출 상한·예외 처리."""

    def replay(self, *extra, out="cp.json"):
        env = {**os.environ, "GCP_PROJECT": "", "GEMINI_LOCATION": "", "GEMINI_MODEL": ""}
        env.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
        return subprocess.run(
            [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
             "--label", "after", "--scenes", "all", "--mode", "mock", "--out", str(self.out_dir / out), *extra],
            capture_output=True, text=True, env=env, cwd=ROOT,
        )

    def test_max_calls_partial_and_resume(self):
        first = self.replay("--max-calls", "3")  # 첫 장면(1회) 뒤 1+3 > 3 이라 멈춘다
        self.assertEqual(first.returncode, 4, first.stderr)
        partial = self.out_dir / "cp.json.partial.jsonl"
        events = [json.loads(line)["event"] for line in partial.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events, ["start", "done"])  # 장면 하나 완료
        self.assertFalse((self.out_dir / "cp.json").exists())
        self.assertNotEqual(self.replay("--max-calls", "3").returncode, 0)  # --resume 없이 다시 돌리지 않는다
        raised = self.replay("--resume", "--max-calls", "20")
        self.assertNotEqual(raised.returncode, 0)  # 상한 변경은 추가 승인 표시가 있어야 한다
        other = self.replay("--resume", "--max-calls", "3", "--tone", "child")
        self.assertIn("tone", other.stderr)  # 실행 조건이 다르면 이어 하지 않는다
        done = self.replay("--resume", "--max-calls", "20", "--approve-max-calls-change")
        self.assertEqual(done.returncode, 0, done.stderr)
        info = json.loads((self.out_dir / "cp.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual((info["status"], info["max_calls_history"][0]["to"]), ("complete", 20))
        rows = json.loads((self.out_dir / "cp.json").read_text(encoding="utf-8"))
        self.assertEqual([r["name"] for r in rows], ["A01_심기", "A02_식물만", "B01_심기"])
        self.assertFalse(partial.exists())

    def test_exception_scene_is_rerun_and_counted(self):
        original = rh.FakeModels.generate_content
        seen = {"n": 0}

        def flaky(models, *args, **kwargs):
            seen["n"] += 1
            if seen["n"] == 2:  # 두 번째 장면의 첫 호출 실패(프롬프트는 보냄)
                models.prompts.append(kwargs.get("contents", ""))
                raise RuntimeError("fake 503")
            return original(models, *args, **kwargs)

        args = ["--heldout", str(self.root), "--server", str(ROOT / "server"), "--label", "after", "--scenes", "all",
                "--mode", "mock", "--max-calls", "20", "--out", str(self.out_dir / "ex.json")]
        with mock.patch.object(rh.FakeModels, "generate_content", flaky):
            self.assertEqual(rh.main(args), 3)
        info = json.loads((self.out_dir / "ex.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual((info["calls_used"], info["error_scenes"]), (2, 1))
        self.assertEqual(rh.main([*args, "--resume"]), 0)
        rows = json.loads((self.out_dir / "ex.json").read_text(encoding="utf-8"))
        self.assertEqual([r["name"] for r in rows], ["A01_심기", "A02_식물만", "B01_심기"])
        self.assertFalse(any(r["exception"] for r in rows))  # 예외 장면은 다시 돌았다(예전에는 건너뜀)
        info = json.loads((self.out_dir / "ex.json.run.json").read_text(encoding="utf-8"))
        self.assertEqual(info["calls_used"], 4)  # 정상 3회 + 실패 1회

    def test_live_requires_max_calls(self):
        completed = subprocess.run(
            [sys.executable, str(EVAL / "replay_heldout.py"), "--heldout", str(self.root), "--server", str(ROOT / "server"),
             "--label", "after", "--mode", "live", "--confirm-paid-gemini", "--out", str(self.out_dir / "live.json")],
            capture_output=True, text=True, cwd=ROOT, env={**os.environ, "GEMINI_MODEL": "x", "GCP_PROJECT": "x", "GEMINI_LOCATION": "x"},
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("--max-calls", completed.stderr)


class FakeApiError(Exception):
    code = 429


class LiveWrapperTests(unittest.TestCase):
    def test_http_counter_and_recording(self):
        sent = []
        api = SimpleNamespace(_request_once=lambda *a, **k: sent.append(a) or "ok", _http_options=SimpleNamespace(retry_options=None))
        client = SimpleNamespace(_api_client=api)
        counter = rh.HttpCounter(client)
        api._request_once("req")
        api._request_once("req")
        self.assertEqual((counter.count, len(sent), counter.retry_options), (2, 2, None))

        usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=None, total_token_count=15)
        inner = SimpleNamespace(generate_content=lambda **k: SimpleNamespace(usage_metadata=usage))
        models = rh.RecordingModels(inner)
        models.generate_content(model="m", contents="프롬프트", config=SimpleNamespace(temperature=0.3, response_mime_type="application/json"))
        self.assertEqual(models.usage, [{"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}])
        self.assertEqual(models.settings[0]["temperature"], 0.3)
        self.assertEqual(len(models.call_ms), 1)

        def boom(**kwargs):
            raise FakeApiError("rate")
        failing = rh.RecordingModels(SimpleNamespace(generate_content=boom))
        with self.assertRaises(FakeApiError):
            failing.generate_content(model="m", contents="p", config=None)
        self.assertEqual((len(failing.prompts), len(failing.call_ms)), (1, 1))  # 실패한 호출도 센다


class SnapshotTests(unittest.TestCase):
    """변경 전 스냅샷 확인(verify_server_commit). HEAD의 server/를 git archive로 꺼내 대조한다."""

    def test_blob_sha_matches_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.txt"
            path.write_bytes("잎이 났어요\n".encode("utf-8"))
            expected = subprocess.run(["git", "hash-object", str(path)], capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(rh.git_blob_sha(path.read_bytes()), expected)

    def test_verify_server_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", "server"], capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", tmp], input=archive, check=True)
            server = Path(tmp) / "server"
            (server / "agent" / "__pycache__").mkdir(exist_ok=True)
            (server / "agent" / "__pycache__" / "x.pyc").write_bytes(b"cache")  # 캐시는 보지 않는다
            self.assertEqual(rh.verify_server_commit(server, "HEAD"), [])
            (server / "agent" / "prompts" / "write_draft.txt").write_text("바뀜", encoding="utf-8")
            (server / "extra.py").write_text("", encoding="utf-8")
            problems = rh.verify_server_commit(server, "HEAD")
            self.assertIn("다름: agent/prompts/write_draft.txt", problems)
            self.assertIn("추가: extra.py", problems)


def replay_row(label, name, draft, mode="mock", state=None, **extra):
    state = state or {"name": name, "descriptions": ["아이가 물을 붓고 있어요."], "stage_reason": "잎이 보여요"}
    return {
        "label": label, "set": "A", "name": name, "run": 1, "mode": mode, "draft": draft, "error": None,
        "facts": {"지난 기록 모습": "떡잎"}, "guide": {"문장 수": "3~4문장"} if label == "after" else None,
        "stage_reason_sent": True, "change_sent": False, "descriptions": state["descriptions"], "subjects": ["both"],
        "attempts": 1, "retry_reasons": [], "prompt_chars": [5000], "usage": [], "elapsed_ms": None,
        "input_state": state, "input_digest": rh.digest(state), "input_provenance": rh.INPUT_PROVENANCE,
        "server_fingerprint": label, "server_verified_commit": "333506a" if label == "before" else None, **extra,
    }


class PilotCompareTests(unittest.TestCase):
    def write(self, folder, label, rows):
        path = Path(folder) / f"{label}.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return path

    def test_check_inputs(self):
        before = {pc.key_of(r): r for r in [replay_row("before", "A01", "가.")]}
        after = {pc.key_of(r): r for r in [replay_row("after", "A01", "나.")]}
        self.assertTrue(pc.check_inputs(before, after)["ok"])
        changed = replay_row("after", "A01", "나.", state={"name": "A01", "descriptions": ["아이가 물을 붓고 있어요."], "stage_reason": "다름"})
        result = pc.check_inputs(before, {pc.key_of(changed): changed})
        self.assertFalse(result["ok"])
        self.assertEqual(result["scenes"][0]["different_fields"], ["stage_reason"])
        self.assertNotIn("다름", json.dumps(result["problems"], ensure_ascii=False))  # 값은 쓰지 않고 이름만
        live = replay_row("after", "A01", "나.", mode="live")
        self.assertFalse(pc.check_inputs(before, {pc.key_of(live): live})["ok"])

    def test_source_basis_keeps_scene_when_only_derived_differs(self):
        # 원본 입력이 같고 버전의 과거 근거 규칙만 달라 previous_observation이 다르면: 예전 기준은 장면을 뺐지만 새 기준은 비교한다
        source = {"name": "A01", "descriptions": ["아이가 물을 붓고 있어요."], "history": [{"name": "A00", "stage_reason": "잎"}]}
        def row(label, observation):
            state = {**{k: v for k, v in source.items() if k != "history"}, "previous_observation": observation}
            derived = {"previous_observation": observation, "draft_facts": {"지난 기록 모습": observation}}
            return replay_row(label, "A01", "가.", state=state, source_input=source, source_digest=rh.digest(source),
                              derived=derived, derived_digest=rh.digest(derived))
        before = {pc.key_of(r): r for r in [row("before", "떡잎이 보여요")]}
        after = {pc.key_of(r): r for r in [row("after", None)]}
        result = pc.check_inputs(before, after)
        self.assertTrue(result["ok"])
        self.assertEqual(result["basis"], "source")
        self.assertEqual(result["legacy_input_excluded"], 1)
        self.assertEqual(result["scenes"][0]["derived_different_fields"], ["draft_facts", "previous_observation"])
        # 원본 입력(앞선 기록)이 다르면 멈춘다
        other = {**source, "history": [{"name": "A00", "stage_reason": "다른 잎"}]}
        changed = replay_row("after", "A01", "나.", state=after[pc.key_of(row("after", None))]["input_state"],
                             source_input=other, source_digest=rh.digest(other), derived={}, derived_digest="x")
        bad = pc.check_inputs(before, {pc.key_of(changed): changed})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["scenes"][0]["different_fields"], ["history"])
        # 한쪽이라도 source가 없으면(예전 결과) 예전 기준
        legacy = replay_row("after", "A01", "나.", state=before[pc.key_of(row("before", "떡잎이 보여요"))]["input_state"])
        self.assertEqual(pc.check_inputs(before, {pc.key_of(legacy): legacy})["basis"], "input_state")

    def test_outputs_blind_and_answer_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            names = [f"A0{i}" for i in range(1, 7)]
            before = self.write(tmp, "before", [replay_row("before", n, f"{n} 이전 <b>글</b>이에요.") for n in names])
            after = self.write(tmp, "after", [replay_row("after", n, f"{n} 새 글이에요.\n두 번째 줄이에요.") for n in names])
            out = Path(tmp) / "review"
            self.assertEqual(pc.main(["--before", str(before), "--after", str(after), "--out-dir", str(out), "--seed", "7"]), 0)
            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["answer_key.json", "blind.csv", "blind.html", "compare.html", "input_check.json", "summary.json"])
            blind = (out / "blind.html").read_text(encoding="utf-8")
            csv_text = (out / "blind.csv").read_text(encoding="utf-8")
            answer = json.loads((out / "answer_key.json").read_text(encoding="utf-8"))
            for text in (blind, csv_text):
                self.assertNotIn("before", text)
                self.assertNotIn("after", text)
            self.assertIn("&lt;b&gt;", blind)  # 일기 글자는 escape한다
            self.assertIn("MOCK", blind)
            orders = {v["글 1"] for v in answer["scenes"].values()}
            self.assertEqual(orders, {"before", "after"})  # seed 7에서 두 순서가 모두 나온다
            # 정답표와 블라인드 표가 맞는다
            for label, item in answer["scenes"].items():
                row = next(line for line in csv_text.splitlines() if line.startswith(label + ","))
                first_text = "이전" if item["글 1"] == "before" else "새 글"
                self.assertLess(row.index(first_text), row.index("이전" if first_text == "새 글" else "새 글"))
            compare = (out / "compare.html").read_text(encoding="utf-8")
            self.assertIn("3~4문장", compare)
            # 같은 seed면 순서가 같다
            out2 = Path(tmp) / "review2"
            pc.main(["--before", str(before), "--after", str(after), "--out-dir", str(out2), "--seed", "7"])
            self.assertEqual(json.loads((out2 / "answer_key.json").read_text(encoding="utf-8")), answer)

    def test_refuses_repo_dir_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = self.write(tmp, "before", [replay_row("before", "A01", "가.")])
            other = replay_row("after", "A01", "나.", state={"name": "A01", "descriptions": ["다른 설명"], "stage_reason": "잎이 보여요"})
            after = self.write(tmp, "after", [other])
            with self.assertRaises(SystemExit):
                pc.main(["--before", str(before), "--after", str(after), "--out-dir", str(ROOT / "eval" / "results" / "never")])
            self.assertFalse((ROOT / "eval" / "results" / "never").exists())
            self.assertEqual(pc.main(["--before", str(before), "--after", str(after), "--out-dir", str(Path(tmp) / "r")]), 2)
            self.assertFalse((Path(tmp) / "r").exists())

    def test_review_csv_refuses_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self.write(tmp, "after", [replay_row("after", "A01", "가.")])
            with self.assertRaises(SystemExit):
                dm.main([str(src), "--review-csv", str(ROOT / "eval" / "never.csv")])
            self.assertFalse((ROOT / "eval" / "never.csv").exists())


if __name__ == "__main__":
    unittest.main()
