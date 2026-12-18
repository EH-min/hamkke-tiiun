"""성능 계측(app/services/timing.py)과 계측 지점 테스트. 외부 API(Gemini, Cloud Vision, Firestore, Storage)는 부르지 않는다."""
import asyncio
import io
import json
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from agent import graph
from agent import vision as agent_vision
from agent.vision import DiaryDraft, PhotoAnalysis, PhotoObservation
from app.main import app
from app.routers import records, tasks
from app.services import analysis, timing
from tests.fake_firestore import FakeStore


UID = "uid-secret-7f3a"
RID = "rec-secret-91bc"
INSTANCE = "inst-secret-55aa"
CHILD = "하늘이"
CALL = "하늘"
CULTIVATION = "cult-secret-1"
CLEAN_DRAFT = "하늘이가 비타민 화분 옆에 있었어요.\n초록 잎이 여러 장 보였어요."
SECRET_DESCRIPTION = "비밀설명문장 아이가 화분 옆에 있어요"


class Captured:
    def __init__(self):
        self.lines: list[str] = []
        self.lock = threading.Lock()

    def __call__(self, line: str) -> None:
        with self.lock:
            self.lines.append(line)

    def events(self) -> list[dict]:
        return [json.loads(line) for line in self.lines]


def jpeg(sharp: bool = True, seed: int = 0) -> bytes:
    if sharp:
        pixels = np.random.default_rng(seed).integers(0, 256, size=(48, 48, 3), dtype=np.uint8)
    else:
        pixels = np.full((48, 48, 3), 128, dtype=np.uint8)
    output = io.BytesIO()
    Image.fromarray(pixels).save(output, format="JPEG", quality=95)
    return output.getvalue()


def spans(event: dict, stage: str) -> list[dict]:
    return [item for item in event["spans"] if item["stage"] == stage]


class FakeModels:
    def __init__(self, drafts: list[str], usage: bool = True, photo_count: int = 1):
        self.drafts = list(drafts)
        self.usage = usage
        self.photo_count = photo_count
        self.calls: list[str] = []

    def generate_content(self, model, contents, config):
        if config.response_schema is PhotoAnalysis:
            self.calls.append("understand")
            parsed = PhotoAnalysis(
                relevant_any=True, growth_stage="leaf_growth", stage_confidence=0.9,
                stage_reason="잎이 여러 장 펼쳐져 있어요", activities=["observe"],
                photos=[
                    PhotoObservation(index=i, relevant=True, subject="both", plant_closeup=False, description=SECRET_DESCRIPTION)
                    for i in range(self.photo_count)
                ],
            )
        else:
            self.calls.append("draft")
            parsed = DiaryDraft(lines=self.drafts.pop(0).split("\n"))
        usage = None
        if self.usage:
            usage = SimpleNamespace(
                prompt_token_count=1500, candidates_token_count=90, thoughts_token_count=None, total_token_count=1590
            )
        return SimpleNamespace(parsed=parsed, usage_metadata=usage, prompt_feedback=None, candidates=[])


def fake_vision_client():
    client = MagicMock()
    ok = SimpleNamespace(
        error=SimpleNamespace(message=""),
        safe_search_annotation=SimpleNamespace(adult=1, violence=1, racy=1),
        face_annotations=[],
    )
    client.safe_search_detection.return_value = ok
    client.face_detection.return_value = ok
    return client


class TimingTestCase(unittest.TestCase):
    enabled = True

    def setUp(self):
        self.out = Captured()
        self.enterContext(patch.object(timing, "_write", self.out))
        self.enterContext(patch.dict(os.environ, {"DIARY_TIMING_LOG": "true" if self.enabled else "false"}))


class GraphHarness(TimingTestCase):
    """실제 diary_graph를 FakeStore·가짜 Storage·가짜 Vision·가짜 Gemini로 돌린다."""

    def run_job(self, *, mode="full", photos=1, sharp=True, drafts=(CLEAN_DRAFT,), usage=True, retry_count=0):
        store = FakeStore()
        store.docs[f"users/{UID}"] = {
            "consent_at": "2026-12-01", "child_name": CHILD, "call_name": CALL, "active_cultivation_id": CULTIVATION,
        }
        store.docs[f"users/{UID}/cultivations/{CULTIVATION}"] = {
            "kit_id": "vitamin_greens", "plant_name": "비타민", "plant_type": "leafy", "planted_at": "2026-11-12",
            "current_step": "leaf", "step_done_at": {}, "schedule": [], "status": "active",
        }
        record_photos = [
            {"index": i, "photo_id": f"p{i}", "path": f"users/{UID}/records/{RID}/p{i}.jpg", "generation": "11",
             "usable": True, "subject": "both", "relevant": True, "description": SECRET_DESCRIPTION}
            for i in range(photos)
        ]
        record = {
            "status": "analyzing", "analysis_run": 1, "record_instance_id": INSTANCE, "analysis_mode": mode,
            "delete_pending": False, "cultivation_id": CULTIVATION, "kind": "roadmap", "record_date": "2026-12-10",
            "photos": record_photos,
        }
        if mode == "redraft":
            record.update({
                "analysis": {"growth_stage": "leaf_growth", "stage_confidence": 0.9, "activities": ["observe"],
                             "relevant_any": True, "photos": [{"index": 0, "subject": "both", "relevant": True}]},
                "step": "leaf", "stage_source": "ai", "draft_text": CLEAN_DRAFT,
            })
        store.docs[f"users/{UID}/records/{RID}"] = record
        bucket = MagicMock()
        bucket.blob.return_value.download_as_bytes.side_effect = lambda: jpeg(sharp, seed=len(self.downloads))
        self.downloads: list[int] = []
        bucket.blob.side_effect = lambda *args, **kwargs: (self.downloads.append(1), bucket.blob.return_value)[1]
        models = FakeModels(list(drafts), usage=usage, photo_count=photos)
        self.writes = MagicMock(return_value=True)
        with patch.object(graph, "get_firestore_client", return_value=store), \
                patch.object(graph, "account_deletion_pending", return_value=False), \
                patch.object(graph, "write_if_current", self.writes), \
                patch.object(analysis, "write_if_current", self.writes), \
                patch.object(graph, "get_storage_bucket", return_value=bucket), \
                patch.object(graph.vision, "ImageAnnotatorClient", side_effect=fake_vision_client), \
                patch.object(agent_vision, "get_gemini_client", return_value=SimpleNamespace(models=models)), \
                patch.object(agent_vision, "get_gemini_model", return_value="fake-model"):
            payload = {"uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": mode, "run": 1}
            returned = analysis.process_analysis_job(payload, task_retry_count=retry_count)
        self.models = models
        return returned

    def final_updates(self) -> dict:
        return self.writes.call_args.args[5]


class TimingCoreTests(TimingTestCase):
    def test_success_records_trace_and_span_durations(self):
        with timing.trace("worker_analysis", trace_id=timing.trace_id_for("i", 1, "full"), mode="full"):
            with timing.span("graph"):
                with timing.span("load_context"):
                    time.sleep(0.02)
            timing.set_result("draft")
        (event,) = self.out.events()
        self.assertEqual(event["event"], "diary_timing")
        self.assertEqual(event["kind"], "worker_analysis")
        self.assertEqual(event["result"], "draft")
        self.assertEqual(event["attrs"]["mode"], "full")
        self.assertRegex(event["trace"], r"^[0-9a-f]{16}$")
        inner = spans(event, "load_context")[0]
        outer = spans(event, "graph")[0]
        self.assertEqual(inner["path"], "graph/load_context")
        self.assertEqual(inner["depth"], 2)
        self.assertGreaterEqual(inner["duration_ms"], 15)
        self.assertGreaterEqual(outer["duration_ms"], inner["duration_ms"])
        self.assertGreaterEqual(event["duration_ms"], outer["duration_ms"])
        self.assertTrue(inner["ok"])

    def test_exception_is_timed_and_reraised_unchanged(self):
        error = RuntimeError("secret path users/u/records/r/p.jpg")
        with self.assertRaises(RuntimeError) as caught:
            with timing.trace("worker_analysis"):
                with timing.span("graph"):
                    time.sleep(0.01)
                    raise error
        self.assertIs(caught.exception, error)
        (event,) = self.out.events()
        self.assertEqual(event["result"], "error")
        self.assertEqual(event["attrs"]["error_type"], "RuntimeError")
        failed = spans(event, "graph")[0]
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error_type"], "RuntimeError")
        self.assertGreaterEqual(failed["duration_ms"], 5)
        self.assertNotIn("secret path", self.out.lines[0])

    def test_return_value_passes_through(self):
        marker = object()

        def work():
            with timing.trace("worker_analysis"):
                with timing.span("graph"):
                    return marker

        self.assertIs(work(), marker)

    def test_disallowed_keys_and_unsafe_values_are_dropped(self):
        with timing.trace("worker_analysis"):
            with timing.span("photo", index=0):
                timing.annotate(path="users/u/records/r/p.jpg", call="users/u/p.jpg", draft_text="일기 본문")
                timing.annotate(retry_reason_code="하늘이")
            timing.set_attr(child_name=CHILD, uid=UID)
        (event,) = self.out.events()
        line = self.out.lines[0]
        for secret in ("users/u", "일기 본문", CHILD, UID, "child_name", "draft_text"):
            self.assertNotIn(secret, line)
        self.assertEqual(event["attrs_dropped"], 6)

    def test_nested_trace_of_same_kind_is_reused_and_emitted_once(self):
        with timing.trace("worker_analysis", task_retry_count=1):
            with timing.trace("worker_analysis", task_retry_count=99, mode="full"):
                with timing.span("graph"):
                    pass
        (event,) = self.out.events()
        self.assertEqual(event["attrs"]["task_retry_count"], 1)
        self.assertEqual(event["attrs"]["mode"], "full")

    def test_trace_of_other_kind_starts_fresh_without_inherited_parent(self):
        # 로컬 모드: API trace 안에서 만든 백그라운드 작업이 문맥을 물려받아도 워커 trace는 따로 남는다
        with timing.trace("api_create_record"):
            with timing.span("enqueue"):
                with timing.trace("worker_analysis"):
                    with timing.span("graph"):
                        pass
        worker, api = self.out.events()
        self.assertEqual(worker["kind"], "worker_analysis")
        self.assertEqual(spans(worker, "graph")[0]["path"], "graph")
        self.assertEqual([item["stage"] for item in api["spans"]], ["enqueue"])

    def test_span_without_trace_is_noop(self):
        with timing.span("graph"):
            timing.annotate(attempt=1)
            timing.set_result("draft")
        self.assertEqual(self.out.lines, [])

    def test_instrumentation_errors_do_not_break_work(self):
        def broken_write(_line):
            raise OSError("stdout closed")

        with patch.object(timing, "_write", broken_write):
            with timing.trace("worker_analysis"):
                with timing.span("graph"):
                    value = 42
        self.assertEqual(value, 42)
        with patch.object(timing, "_clean", side_effect=ValueError("bad")):
            with timing.trace("worker_analysis"):
                with timing.span("graph", attempt=1):
                    timing.annotate(attempt=2)
                    value = 43
        self.assertEqual(value, 43)
        timing.annotate_lazy(lambda: 1 / 0)

    def test_span_limit_counts_dropped(self):
        with timing.trace("worker_analysis"):
            for _ in range(timing.MAX_SPANS + 5):
                with timing.span("photo"):
                    pass
        (event,) = self.out.events()
        self.assertEqual(len(event["spans"]), timing.MAX_SPANS)
        self.assertEqual(event["spans_dropped"], 5)

    def test_trace_id_is_opaque_and_stable(self):
        first = timing.trace_id_for(INSTANCE, 1, "full")
        self.assertEqual(first, timing.trace_id_for(INSTANCE, "1", "full"))
        self.assertNotEqual(first, timing.trace_id_for(INSTANCE, 2, "full"))
        self.assertNotEqual(first, timing.trace_id_for(INSTANCE, 1, "redraft"))
        self.assertNotIn(INSTANCE, first)
        self.assertIsNone(timing.trace_id_for("", 1, "full"))
        self.assertIsNone(timing.trace_id_for(INSTANCE, "x", "full"))


class UsageMetadataTests(TimingTestCase):
    def record(self, response) -> dict:
        with timing.trace("worker_analysis"):
            with timing.span("gemini_draft"):
                timing.record_usage(response)
        return spans(self.out.events()[-1], "gemini_draft")[0]

    def test_full_usage(self):
        usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=3, thoughts_token_count=2, total_token_count=15)
        item = self.record(SimpleNamespace(usage_metadata=usage))
        self.assertEqual((item["input_tokens"], item["output_tokens"], item["thought_tokens"], item["total_tokens"]), (10, 3, 2, 15))
        self.assertNotIn("usage_missing", item)

    def test_missing_usage(self):
        item = self.record(SimpleNamespace())
        self.assertTrue(item["usage_missing"])
        self.assertNotIn("input_tokens", item)

    def test_partial_usage_keeps_only_present_values(self):
        usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=None)
        item = self.record(SimpleNamespace(usage_metadata=usage))
        self.assertEqual(item["input_tokens"], 10)
        self.assertNotIn("output_tokens", item)
        self.assertNotIn("usage_missing", item)

    def test_all_values_empty_counts_as_missing(self):
        usage = SimpleNamespace(prompt_token_count=None, candidates_token_count=None)
        self.assertTrue(self.record(SimpleNamespace(usage_metadata=usage))["usage_missing"])


class GraphInstrumentationTests(GraphHarness):
    def test_full_run_records_every_stage_without_private_values(self):
        self.assertIsNone(self.run_job(photos=1))
        (event,) = self.out.events()
        self.assertEqual(event["result"], "draft")
        self.assertEqual(event["trace"], timing.trace_id_for(INSTANCE, 1, "full"))
        self.assertEqual(self.final_updates()["status"], "draft")
        paths = {item["path"] for item in event["spans"]}
        for path in (
            "graph", "graph/load_context", "graph/load_context/deletion_check", "graph/load_context/record_get",
            "graph/load_context/user_get", "graph/load_context/cultivation_get", "graph/load_context/progress_tx",
            "graph/check_quality/vision_client", "graph/check_quality/photo/photo_download",
            "graph/check_quality/photo/image_sanitize", "graph/check_quality/photo/image_inspect",
            "graph/check_quality/photo/vision_safe_search", "graph/check_quality/comparison_query",
            "graph/check_quality/photos_tx", "graph/understand_photos/gemini_understand",
            "graph/understand_photos/vision_face", "graph/stage_gate/records_query", "graph/match_roadmap",
            "graph/write_draft/draft_request", "graph/write_draft/gemini_draft", "graph/check_draft",
            "graph/select_cover", "graph/save_result/save_tx",
        ):
            self.assertIn(path, paths)
        understand = spans(event, "gemini_understand")[0]
        self.assertEqual((understand["call"], understand["input_tokens"], understand["output_tokens"]), ("initial", 1500, 90))
        self.assertEqual(understand["image_count"], 1)
        self.assertGreater(understand["image_bytes_total"], 0)
        self.assertNotIn("thought_tokens", understand)
        self.assertEqual(spans(event, "check_draft")[0]["result"], "valid")
        self.assertIs(spans(event, "stage_gate")[0]["stage_trusted"], True)
        self.assertEqual(event["attrs"]["draft_attempts"], 1)
        self.assertNotIn("auto_rewrites", event["attrs"])
        line = self.out.lines[0]
        for secret in (UID, RID, INSTANCE, CHILD, CALL, CULTIVATION, "p0.jpg", "users/", "비타민", "화분",
                       SECRET_DESCRIPTION, "fake-model"):
            self.assertNotIn(secret, line)
        self.assertNotIn(json.dumps(CHILD)[1:-1], line)

    def test_multiple_photos_are_timed_per_photo(self):
        self.run_job(photos=3)
        (event,) = self.out.events()
        per_photo = spans(event, "photo")
        self.assertEqual([item["index"] for item in per_photo], [0, 1, 2])
        self.assertTrue(all(item["usable"] for item in per_photo))
        self.assertEqual(len(spans(event, "photo_download")), 3)
        self.assertTrue(all(item["image_bytes"] > 0 for item in spans(event, "photo_download")))
        self.assertEqual(len([s for s in spans(event, "vision_safe_search") if s["path"].startswith("graph/check_quality/photo/")]), 3)
        self.assertEqual(len(spans(event, "vision_face")), 3)
        self.assertEqual(event["attrs"]["photo_count"], 3)
        self.assertEqual(spans(event, "gemini_understand")[0]["image_count"], 3)

    def test_missing_usage_metadata_does_not_change_result(self):
        self.run_job(usage=False)
        (event,) = self.out.events()
        self.assertEqual(event["result"], "draft")
        self.assertEqual(self.final_updates()["status"], "draft")
        self.assertTrue(all(item["usage_missing"] for item in spans(event, "gemini_draft") + spans(event, "gemini_understand")))

    def test_internal_rewrites_are_counted_with_reason(self):
        banned = graph.banned_phrases()[0]
        bad = f"하늘이가 비타민 화분 앞에서 {banned}."
        self.run_job(drafts=(bad, bad, CLEAN_DRAFT))
        (event,) = self.out.events()
        self.assertEqual(event["result"], "draft")
        self.assertEqual(event["attrs"]["draft_attempts"], 3)
        self.assertEqual(event["attrs"]["auto_rewrites"], 2)
        calls = [(item["call"], item["attempt"], item.get("retry_reason_code")) for item in spans(event, "gemini_draft")]
        self.assertEqual(calls, [("initial", 1, None), ("auto_rewrite", 2, "banned"), ("auto_rewrite", 3, "banned")])
        checks = [(item["result"], item.get("retry_reason_code")) for item in spans(event, "check_draft")]
        self.assertEqual(checks, [("retry", "banned"), ("retry", "banned"), ("valid", None)])
        self.assertNotIn(banned, self.out.lines[0])

    def test_user_redraft_is_separate_from_auto_rewrite(self):
        banned = graph.banned_phrases()[0]
        self.run_job(mode="redraft", drafts=(f"하늘이가 {banned}.", CLEAN_DRAFT))
        (event,) = self.out.events()
        self.assertEqual(event["attrs"]["mode"], "redraft")
        self.assertEqual([item["call"] for item in spans(event, "gemini_draft")], ["user_redraft", "auto_rewrite"])
        self.assertEqual(event["attrs"]["auto_rewrites"], 1)
        self.assertEqual(spans(event, "gemini_understand"), [])
        self.assertEqual(spans(event, "check_quality"), [])
        self.assertEqual(event["trace"], timing.trace_id_for(INSTANCE, 1, "redraft"))

    def test_retake_path(self):
        self.run_job(photos=2, sharp=False)
        (event,) = self.out.events()
        self.assertEqual(event["result"], "needs_retake")
        self.assertEqual(event["attrs"]["retake_reason"], "BLURRY")
        self.assertEqual(self.final_updates()["status"], "needs_retake")
        self.assertEqual([item["usable"] for item in spans(event, "photo")], [False, False])
        self.assertEqual([item["retake_reason"] for item in spans(event, "photo")], ["BLURRY", "BLURRY"])
        self.assertEqual(spans(event, "gemini_understand"), [])

    def test_draft_failure_after_three_attempts(self):
        self.run_job(drafts=("", "", ""))
        (event,) = self.out.events()
        self.assertEqual(event["result"], "failed")
        self.assertEqual(event["attrs"]["error_code"], "AI_ERROR")
        self.assertEqual([item["result"] for item in spans(event, "check_draft")], ["retry", "retry", "fail"])
        self.assertEqual(spans(event, "check_draft")[0]["retry_reason_code"], "empty")


class ProcessFailureTests(TimingTestCase):
    payload = {"uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": "full", "run": 1}

    def test_retryable_error_is_reraised_and_labelled(self):
        with patch.object(analysis.diary_graph, "invoke", side_effect=TimeoutError("deadline")), \
                patch.object(analysis, "write_if_current", return_value=True) as write:
            with self.assertRaises(analysis.RetryableAnalysisError):
                analysis.process_analysis_job(dict(self.payload), task_retry_count=0)
        write.assert_not_called()
        (event,) = self.out.events()
        self.assertEqual((event["result"], event["attrs"]["error_code"], event["attrs"]["error_type"]),
                         ("error_retryable", "TIMEOUT", "TimeoutError"))
        self.assertFalse(spans(event, "graph")[0]["ok"])

    def test_last_attempt_failure_is_saved_and_labelled(self):
        with patch.object(analysis.diary_graph, "invoke", side_effect=RuntimeError("boom")), \
                patch.object(analysis, "write_if_current", return_value=True) as write:
            self.assertIsNone(analysis.process_analysis_job(dict(self.payload), task_retry_count=2))
        self.assertEqual(write.call_args.args[5]["status"], "failed")
        (event,) = self.out.events()
        self.assertEqual((event["result"], event["attrs"]["error_code"], event["attrs"]["task_retry_count"]),
                         ("failed", "AI_ERROR", 2))

    def test_safety_block(self):
        with patch.object(analysis.diary_graph, "invoke", side_effect=agent_vision.SafetyBlockedError("x")), \
                patch.object(analysis, "write_if_current", return_value=True):
            analysis.process_analysis_job(dict(self.payload))
        (event,) = self.out.events()
        self.assertEqual((event["result"], event["attrs"]["error_code"]), ("failed", "AI_BLOCKED"))

    def test_graph_without_terminal_node_is_cancelled(self):
        with patch.object(analysis.diary_graph, "invoke", return_value={"active": False}):
            analysis.process_analysis_job(dict(self.payload))
        self.assertEqual(self.out.events()[0]["result"], "cancelled")


class AnalysisLogPrivacyTests(unittest.TestCase):
    """기존 분석 오류 로그가 record_id 원문 대신 불투명 추적 id를 남기는지 (Phase 1.1)."""

    payload = {"uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": "full", "run": 1}

    def test_analysis_failure_log_uses_trace_id(self):
        with patch.object(analysis.diary_graph, "invoke", side_effect=RuntimeError("boom")), \
                patch.object(analysis, "write_if_current", side_effect=OSError("down")), \
                patch.object(analysis.time, "sleep"), \
                self.assertLogs(analysis.logger, level="ERROR") as logs:
            with self.assertRaises(analysis.RetryableAnalysisError):
                analysis.process_analysis_job(dict(self.payload), task_retry_count=2)
        text = "\n".join(logs.output)
        self.assertEqual(len(logs.output), 4)  # 분석 실패 1 + 실패 저장 실패 3
        self.assertIn(timing.trace_id_for(INSTANCE, 1, "full"), text)
        for secret in (RID, UID, INSTANCE):
            self.assertNotIn(secret, text)

    def test_local_task_failure_log_uses_trace_id(self):
        from app.services import queue

        async def failing(_payload):
            raise RuntimeError("boom")

        async def run():
            with patch.object(queue, "is_local", return_value=True), \
                    patch.object(queue, "use_fake_analysis", return_value=False), \
                    patch("app.services.analysis.run_local_analysis", failing):
                await queue.enqueue_analyze_record(dict(self.payload), name="n")
                for _ in range(3):
                    await asyncio.sleep(0)

        with self.assertLogs(queue.logger, level="ERROR") as logs:
            asyncio.run(run())
        text = "\n".join(logs.output)
        self.assertIn(timing.trace_id_for(INSTANCE, 1, "full"), text)
        self.assertNotIn(RID, text)


class DisabledTests(GraphHarness):
    enabled = False

    def test_disabled_keeps_behaviour_and_writes_nothing(self):
        banned = graph.banned_phrases()[0]
        self.assertIsNone(self.run_job(drafts=(f"하늘이가 {banned}.", CLEAN_DRAFT)))
        self.assertEqual(self.out.lines, [])
        self.assertEqual(self.final_updates()["status"], "draft")
        self.assertEqual(self.models.calls, ["understand", "draft", "draft"])
        self.assertIsNone(asyncio.run(timing.request_started()))

    def test_same_updates_with_and_without_timing(self):
        self.run_job(photos=2)
        disabled = self.final_updates()
        with patch.dict(os.environ, {"DIARY_TIMING_LOG": "true"}):
            self.run_job(photos=2)
        enabled = self.final_updates()
        self.assertEqual(disabled, enabled)
        self.assertEqual(len(self.out.lines), 1)


class ConcurrencyTests(TimingTestCase):
    def test_threads_do_not_mix_traces(self):
        barrier = threading.Barrier(4)

        def job(n: int):
            with timing.trace("worker_analysis", trace_id=timing.trace_id_for(f"i{n}", 1, "full"), task_retry_count=n):
                for index in range(n + 1):
                    barrier_wait = index == 0
                    with timing.span("photo", index=index):
                        if barrier_wait:
                            barrier.wait()
                        time.sleep(0.005)
                timing.set_result("draft")

        threads = [threading.Thread(target=job, args=(n,)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        events = {event["attrs"]["task_retry_count"]: event for event in self.out.events()}
        self.assertEqual(sorted(events), [0, 1, 2, 3])
        for n, event in events.items():
            self.assertEqual(event["trace"], timing.trace_id_for(f"i{n}", 1, "full"))
            self.assertEqual([item["index"] for item in spans(event, "photo")], list(range(n + 1)))

    def test_async_tasks_with_to_thread_do_not_mix(self):
        async def job(n: int):
            with timing.trace("api_create_record", photo_count=n):
                with timing.span("consent"):
                    await asyncio.sleep(0.01)
                with timing.span("validate_photos"):
                    await asyncio.to_thread(lambda: [timing.annotate(photo_count=n), time.sleep(0.01)])

        async def main():
            await asyncio.gather(*(job(n) for n in range(5)))

        asyncio.run(main())
        events = self.out.events()
        self.assertEqual(len(events), 5)
        for event in events:
            n = event["attrs"]["photo_count"]
            self.assertEqual(spans(event, "validate_photos")[0]["photo_count"], n)
            self.assertEqual([item["stage"] for item in event["spans"]], ["consent", "validate_photos"])


class ApiAndWorkerRouteTests(TimingTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("app.main.get_firebase_app"))
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.store = FakeStore()
        self.store.docs[f"users/{UID}"] = {"consent_at": "2026-12-01", "active_cultivation_id": CULTIVATION}
        self.store.docs[f"users/{UID}/cultivations/{CULTIVATION}"] = {"status": "active", "planted_at": "2026-11-12"}
        self.enterContext(patch.object(records, "get_firestore_client", return_value=self.store))
        self.enterContext(patch.object(records.firestore, "transactional", lambda fn: (lambda _tx: self.store.run(fn))))
        self.enterContext(patch.object(records, "object_generation", return_value="123"))
        self.enqueue = self.enterContext(patch.object(records, "enqueue_analyze_record", new_callable=AsyncMock))

    def slow_user(self):
        time.sleep(0.03)
        return {"uid": UID}

    def post_record(self, photos=2):
        body = {
            "record_id": RID,
            "photos": [{"photo_id": f"p{i}", "path": f"users/{UID}/records/{RID}/p{i}.jpg"} for i in range(photos)],
        }
        return self.client.post("/records", json=body, headers={"Authorization": "Bearer x"})

    def test_create_record_spans_and_pre_route_auth(self):
        app.dependency_overrides[records.require_user] = self.slow_user
        response = self.post_record(photos=2)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"record_id": RID})
        (event,) = self.out.events()
        self.assertEqual((event["kind"], event["result"], event["attrs"]["outcome"]), ("api_create_record", "accepted", "created"))
        self.assertEqual(event["attrs"]["photo_count"], 2)
        self.assertEqual([item["stage"] for item in event["spans"] if item["depth"] == 1],
                         ["pre_route", "consent", "ensure_existing", "validate_photos", "create_tx", "enqueue"])
        self.assertGreaterEqual(spans(event, "pre_route")[0]["duration_ms"], 25)
        self.assertEqual([item["index"] for item in spans(event, "storage_metadata")], [0, 1])
        created = self.store.docs[f"users/{UID}/records/{RID}"]
        self.assertEqual(event["trace"], timing.trace_id_for(created["record_instance_id"], 1, "full"))
        self.enqueue.assert_awaited_once()
        line = self.out.lines[0]
        for secret in (UID, RID, created["record_instance_id"], "users/", "p0.jpg"):
            self.assertNotIn(secret, line)

    def test_create_record_error_is_labelled_and_response_unchanged(self):
        app.dependency_overrides[records.require_user] = lambda: {"uid": UID}
        self.store.docs[f"users/{UID}"] = {"active_cultivation_id": CULTIVATION}
        response = self.post_record()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "CONSENT_REQUIRED")
        (event,) = self.out.events()
        self.assertEqual((event["result"], event["attrs"]["error_code"], event["attrs"]["http_status"]),
                         ("error", "CONSENT_REQUIRED", 403))
        self.assertFalse(spans(event, "consent")[0]["ok"])

    def test_auth_still_required_and_not_logged(self):
        response = self.post_record()
        self.assertEqual(response.status_code, 401)
        with patch.dict(os.environ, {"WORKER_URL": "https://worker", "TASKS_SA_EMAIL": "tasks@example.com"}):
            response = self.client.post("/tasks/analyze-record", json={
                "uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": "full", "run": 1,
            })
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.out.lines, [])

    def test_worker_route_reuses_trace_and_links_to_api(self):
        app.dependency_overrides[tasks.require_task_caller] = lambda: time.sleep(0.02)

        def fake_graph(_state):
            with timing.span("load_context"):
                pass
            timing.set_result("draft")
            return {"active": True}

        with patch.object(analysis.diary_graph, "invoke", side_effect=fake_graph):
            response = self.client.post(
                "/tasks/analyze-record",
                json={"uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": "full", "run": 1},
                headers={"X-CloudTasks-TaskRetryCount": "1"},
            )
        self.assertEqual(response.status_code, 200)
        (event,) = self.out.events()
        self.assertEqual((event["kind"], event["result"], event["attrs"]["task_retry_count"]), ("worker_analysis", "draft", 1))
        self.assertEqual(event["trace"], timing.trace_id_for(INSTANCE, 1, "full"))
        self.assertGreaterEqual(spans(event, "pre_route")[0]["duration_ms"], 15)
        self.assertEqual(spans(event, "load_context")[0]["path"], "graph/load_context")

    def test_worker_retryable_response_unchanged(self):
        app.dependency_overrides[tasks.require_task_caller] = lambda: None
        with patch.object(analysis.diary_graph, "invoke", side_effect=RuntimeError("boom")):
            response = self.client.post(
                "/tasks/analyze-record",
                json={"uid": UID, "record_id": RID, "record_instance_id": INSTANCE, "mode": "full", "run": 1},
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "ANALYSIS_RETRYABLE")
        (event,) = self.out.events()
        self.assertEqual((event["result"], event["attrs"]["http_status"], event["attrs"]["task_retry_count"]),
                         ("error_retryable", 500, 0))


if __name__ == "__main__":
    unittest.main()
