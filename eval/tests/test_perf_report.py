"""perf_report.py 집계 검증. 입력은 모두 손으로 만든 모의 로그다(실제 성능 값이 아니다)."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import perf_report as pr  # noqa: E402


def span(stage, path, duration, depth=None, **extra):
    return {"stage": stage, "path": path, "depth": depth or path.count("/") + 1, "start_ms": 0,
            "duration_ms": duration, "ok": True, **extra}


def worker(trace="t1", result="draft", duration=9000.0, started=1_000_000, retry=0, photo_count=1, mode="full",
           auto_rewrites=0, extra_spans=(), **attrs):
    spans = [
        span("pre_route", "pre_route", 20),
        span("graph", "graph", duration - 100),
        span("load_context", "graph/load_context", 300),
        span("progress_tx", "graph/load_context/progress_tx", 100),
        span("check_quality", "graph/check_quality", 1500),
        span("understand_photos", "graph/understand_photos", 3000),
        span("gemini_understand", "graph/understand_photos/gemini_understand", 2800, call="initial",
             input_tokens=1500, output_tokens=200),
        span("write_draft", "graph/write_draft", 2000),
        span("gemini_draft", "graph/write_draft/gemini_draft", 1900, call="user_redraft" if mode == "redraft" else "initial",
             attempt=1, input_tokens=900, output_tokens=60),
        *extra_spans,
    ]
    attrs = {"mode": mode, "task_retry_count": retry, "photo_count": photo_count, "process_age_s": 500,
             "draft_attempts": 1 + auto_rewrites, **attrs}
    if auto_rewrites:
        attrs["auto_rewrites"] = auto_rewrites
    return {"event": "diary_timing", "schema": 1, "kind": "worker_analysis", "trace": trace, "started_at_ms": started,
            "duration_ms": duration, "result": result, "attrs": attrs, "spans": spans, "spans_dropped": 0, "attrs_dropped": 0}


def api(trace="t1", duration=1000.0, started=999_000, result="accepted", outcome="created", **attrs):
    spans = [span("pre_route", "pre_route", 300), span("consent", "consent", 100), span("create_tx", "create_tx", 200),
             span("enqueue", "enqueue", 150)]
    return {"event": "diary_timing", "schema": 1, "kind": "api_create_record", "trace": trace, "started_at_ms": started,
            "duration_ms": duration, "result": result, "attrs": {"outcome": outcome, "photo_count": 1, **attrs},
            "spans": spans, "spans_dropped": 0, "attrs_dropped": 0}


class PercentileTests(unittest.TestCase):
    def test_nearest_rank(self):
        values = list(range(1, 11))
        self.assertEqual(pr.percentile(values, 50), 5)
        self.assertEqual(pr.percentile(values, 90), 9)
        self.assertEqual(pr.percentile(values, 95), 10)
        self.assertEqual(pr.percentile([7], 90), 7)
        self.assertIsNone(pr.percentile([], 50))
        self.assertEqual(pr.percentile([3, 1, 2], 50), 2)

    def test_stats(self):
        row = pr.stats([1000, 2000, 3000, 4000])
        self.assertEqual(row, {"n": 4, "mean": 2500.0, "median": 2000.0, "p90": 4000.0, "p95": 4000.0, "min": 1000.0, "max": 4000.0})
        self.assertEqual(pr.stats([]), {"n": 0})

    def test_known_qa_sample(self):
        # Phase 0 QA 16회 값(초)으로 nearest-rank P90이 문서 값 16.79와 같은지 확인
        values = [9.18, 9.4, 9.7, 10.1, 10.4, 10.7, 10.9, 11.0, 11.27, 11.5, 12.0, 12.4, 13.1, 14.6, 16.79, 27.92]
        self.assertEqual(pr.percentile(values, 90), 16.79)


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_jsonl_and_json_with_cloud_logging_wrapping(self):
        jsonl = self.dir / "a.jsonl"
        jsonl.write_text("\n".join([
            json.dumps(api()),
            "{broken",
            json.dumps({"jsonPayload": worker()}),
            json.dumps({"textPayload": "other log"}),
            "",
            json.dumps({"event": "diary_timing", "schema": 1, "kind": "worker_analysis"}),
            json.dumps(api()),
        ]), encoding="utf-8")
        listing = self.dir / "b.json"
        listing.write_text(json.dumps([{"jsonPayload": worker(trace="t2")}, {"severity": "INFO"}]), encoding="utf-8")
        single = self.dir / "c.json"
        single.write_text(json.dumps(worker(trace="t3")), encoding="utf-8")
        events, counts = pr.load_events([jsonl, listing, single])
        self.assertEqual(len(events), 4)
        self.assertEqual(counts, {"files": 3, "parse_errors": 1, "ignored_other_logs": 2, "malformed": 1,
                                  "duplicates": 1, "events": 4})

    def test_unsupported_schema_is_malformed(self):
        path = self.dir / "a.jsonl"
        event = worker()
        event["schema"] = 2
        path.write_text(json.dumps(event), encoding="utf-8")
        events, counts = pr.load_events([path])
        self.assertEqual((events, counts["malformed"]), ([], 1))


class ReportTests(unittest.TestCase):
    def report(self, events):
        return pr.build_report(events, {"events": len(events)})

    def test_failures_and_incomplete_are_counted_not_dropped(self):
        events = [
            api("t1"), worker("t1", "error_retryable", 5000, started=1_000_000), worker("t1", "draft", 9000, started=1_010_000, retry=1),
            api("t2"), worker("t2", "failed", 4000, error_code="AI_ERROR"),
            api("t3"),                                              # 워커 로그 없음
            api("t4"), worker("t4", "error_retryable", 3000),       # 재시도 결과 없음
            api("t5"), worker("t5", "needs_retake", 2500),
        ]
        requests = self.report(events)["requests"]
        self.assertEqual((requests["requests_total"], requests["rate_denominator"]), (5, 5))
        self.assertEqual(requests["final_status"], {
            "draft": 1, "failed": 1, "incomplete:no_worker_log": 1, "incomplete:retry_pending_or_lost": 1, "needs_retake": 1,
        })
        self.assertEqual(requests["failure_rate"], 0.2)
        self.assertEqual(requests["incomplete_rate"], 0.4)
        # 재시도한 요청은 두 시도 시간을 더한다
        self.assertEqual(requests["worker_total_ms_by_status"]["draft"]["mean"], 14000.0)
        self.assertEqual(requests["worker_total_ms_by_status"]["failed"]["n"], 1)
        # 근사 종단 시간: 마지막 시도 끝(1_010_000 + 9000) - API 시작(999_000)
        self.assertEqual(requests["approx_api_start_to_worker_end_ms_by_status"]["draft"]["mean"], 20000.0)
        self.assertEqual(requests["approx_api_end_to_worker_start_ms"]["pairs"], 4)
        worker_summary = self.report(events)["worker"]
        self.assertEqual(worker_summary["results"], {"draft": 1, "error_retryable": 2, "failed:AI_ERROR": 1, "needs_retake": 1})
        self.assertEqual(worker_summary["duration_ms_by_result"]["failed"]["n"], 1)

    def test_stage_tables_do_not_double_count(self):
        report = self.report([worker(duration=9000)])
        nodes = report["worker"]["nodes"]
        self.assertEqual(set(nodes), {"graph/load_context", "graph/check_quality", "graph/understand_photos", "graph/write_draft"})
        self.assertNotIn("graph/load_context/progress_tx", nodes)
        # graph 8900 - 노드 합 6800
        self.assertEqual(report["worker"]["graph_unaccounted_ms"]["mean"], 2100.0)
        # 시도 9000 - (pre_route 20 + graph 8900)
        self.assertEqual(report["worker"]["route_unaccounted_ms"]["mean"], 80.0)
        self.assertEqual(report["api"]["unaccounted_ms"]["n"], 0)
        api_report = self.report([api(duration=1000)])["api"]
        self.assertEqual(api_report["unaccounted_ms"]["mean"], 250.0)

    def test_repeated_stage_is_summed_per_trace(self):
        photos = [span("photo", "graph/check_quality/photo", 400, index=i) for i in range(3)]
        report = self.report([worker(extra_spans=photos, photo_count=3)])
        self.assertEqual(report["worker"]["paths"]["graph/check_quality/photo"], pr.stats([1200]))
        self.assertIn("3+", report["worker"]["duration_ms_draft_by_photo_count"])

    def test_rewrite_comparison_and_reasons(self):
        rewrite = [
            span("gemini_draft", "graph/write_draft/gemini_draft", 1800, call="auto_rewrite", attempt=2, retry_reason_code="growth"),
            span("check_draft", "graph/check_draft", 5, result="retry", retry_reason_code="growth"),
            span("check_draft", "graph/check_draft", 5, result="valid"),
        ]
        events = [worker(f"t{i}", duration=8000) for i in range(9)] + [worker("t9", duration=11000, auto_rewrites=1, extra_spans=rewrite)]
        report = self.report(events)
        rewrite_summary = report["worker"]["rewrite"]
        self.assertEqual((rewrite_summary["draft_attempts_with_auto_rewrite"], rewrite_summary["draft_attempts_total"]), (1, 10))
        self.assertEqual(rewrite_summary["rate"], 0.1)
        self.assertEqual(rewrite_summary["duration_ms_with_rewrite"]["mean"], 11000.0)
        self.assertEqual(rewrite_summary["duration_ms_without_rewrite"]["n"], 9)
        self.assertEqual(rewrite_summary["retry_reasons"], {"growth": 1})
        gemini = report["gemini"]["by_call"]
        self.assertEqual(gemini["gemini_draft:initial"]["calls"], 10)
        self.assertEqual(gemini["gemini_draft:auto_rewrite"]["calls"], 1)
        self.assertEqual(gemini["gemini_draft:auto_rewrite"]["input_tokens"]["n"], 0)
        self.assertEqual(gemini["gemini_understand:initial"]["input_tokens"], {"n": 10, "sum": 15000, "mean": 1500.0})
        self.assertEqual(report["gemini"]["total_calls"], 21)

    def test_user_redraft_counted_separately(self):
        report = self.report([worker("r1", mode="redraft")])
        self.assertIn("gemini_draft:user_redraft", report["gemini"]["by_call"])
        self.assertNotIn("worker_full_without_api_log", report["missing"])

    def test_missing_measurements(self):
        broken = worker("t2")
        broken["spans"] = [item for item in broken["spans"] if item["stage"] not in {"pre_route", "gemini_draft"}]
        broken["spans_dropped"] = 3
        unset = worker("t3", result=None)
        events = [api("t1"), api(None, outcome="created"), worker("t9"), broken, unset]
        missing = self.report(events)["missing"]
        self.assertEqual(missing, {
            "api_accepted_without_trace": 1,
            "api_accepted_without_worker_log": 1,
            "draft_without_gemini_draft_span": 1,
            "events_with_spans_dropped": 1,
            "worker_full_without_api_log": 3,
            "worker_result_unset": 1,
            "worker_without_pre_route": 1,
        })

    def test_history_and_cold_start_breakdown(self):
        has = worker("a", extra_spans=[span("records_query", "graph/stage_gate/records_query", 80, records_count=4)])
        none = worker("b", extra_spans=[span("records_query", "graph/stage_gate/records_query", 60, records_count=0)])
        cold = worker("c", process_age_s=5)
        report = self.report([has, none, cold])["worker"]
        self.assertEqual(set(report["duration_ms_draft_by_history"]), {"has_saved_records", "no_saved_records", "unknown"})
        self.assertEqual(report["duration_ms_by_process_age"]["near_cold_start"]["n"], 1)
        self.assertEqual(report["duration_ms_by_process_age"]["warm"]["n"], 2)


class RequestStatusRegressionTests(unittest.TestCase):
    """Phase 1 리뷰에서 재현된 요청 상태 집계 오류 회귀 테스트."""

    def requests(self, events):
        return pr.build_report(events, {"events": len(events)})["requests"]

    def test_worker_error_alone_counts_as_failure(self):
        requests = self.requests([api("t1"), worker("t1", "error", 3000, error_type="CancelledError")])
        self.assertEqual(requests["final_status"], {"error": 1})
        self.assertEqual((requests["failure_rate"], requests["incomplete_rate"]), (1.0, 0.0))

    def test_api_error_without_trace_is_in_denominator(self):
        requests = self.requests([api(None, result="error", outcome=None, error_code="CONSENT_REQUIRED"), api("t1"), worker("t1")])
        self.assertEqual(requests["final_status"], {"api_error": 1, "draft": 1})
        self.assertEqual(requests["rate_denominator"], 2)
        self.assertEqual(requests["failure_rate"], 0.5)

    def test_enqueue_failure_with_trace_is_api_error(self):
        requests = self.requests([api("t1", result="error", outcome="created", error_code="TASK_ENQUEUE_FAILED")])
        self.assertEqual(requests["final_status"], {"api_error": 1})
        self.assertEqual(requests["failure_rate"], 1.0)

    def test_draft_then_duplicate_cancelled_stays_draft(self):
        events = [api("t1"), worker("t1", "draft", 9000, started=1_000_000),
                  worker("t1", "cancelled", 400, started=1_020_000, retry=1)]
        requests = self.requests(events)
        self.assertEqual(requests["final_status"], {"draft": 1})
        self.assertEqual(requests["success_rate"], 1.0)
        self.assertEqual(requests["duplicate_attempts_after_terminal"], 1)
        # 완료 뒤 중복 시도 시간은 빼고, 종단 근사도 완료 시도 끝까지만 잰다
        self.assertEqual(requests["worker_total_ms_by_status"]["draft"]["mean"], 9000.0)
        self.assertEqual(requests["approx_api_start_to_worker_end_ms_by_status"]["draft"]["mean"], 10000.0)

    def test_failed_then_cancelled_stays_failed(self):
        events = [api("t1"), worker("t1", "failed", 5000, started=1_000_000, retry=2, error_code="AI_ERROR"),
                  worker("t1", "cancelled", 300, started=1_010_000)]
        requests = self.requests(events)
        self.assertEqual(requests["final_status"], {"failed": 1})
        self.assertEqual(requests["failure_rate"], 1.0)
        self.assertEqual(requests["cancelled_rate"], 0.0)

    def test_retryable_then_draft_is_success(self):
        events = [api("t1"), worker("t1", "error_retryable", 4000, started=1_000_000),
                  worker("t1", "draft", 8000, started=1_010_000, retry=1)]
        requests = self.requests(events)
        self.assertEqual(requests["final_status"], {"draft": 1})
        self.assertEqual(requests["worker_total_ms_by_status"]["draft"]["mean"], 12000.0)
        self.assertEqual(requests["duplicate_attempts_after_terminal"], 0)

    def test_cancelled_only_is_cancelled(self):
        requests = self.requests([api("t1"), worker("t1", "cancelled", 200)])
        self.assertEqual((requests["final_status"], requests["cancelled_rate"]), ({"cancelled": 1}, 1.0))

    def test_conflicting_terminal_results_are_flagged_not_overwritten(self):
        events = [api("t1"), worker("t1", "draft", 9000, started=1_000_000),
                  worker("t1", "failed", 3000, started=1_020_000, error_code="AI_ERROR")]
        requests = self.requests(events)
        self.assertEqual(requests["final_status"], {"anomaly:conflicting_terminal": 1})
        self.assertEqual((requests["success_rate"], requests["failure_rate"], requests["anomaly_rate"]), (0.0, 0.0, 1.0))
        self.assertIn("anomaly:conflicting_terminal", requests["final_status_notes"])

    def test_negative_gap_is_counted_not_clamped(self):
        events = [api("t1", started=999_000, duration=1000), worker("t1", started=999_500),   # 워커가 API 끝보다 500ms 먼저
                  api("t2", started=2_000_000, duration=1000), worker("t2", started=2_001_300)]
        gap = self.requests(events)["approx_api_end_to_worker_start_ms"]
        self.assertEqual((gap["pairs"], gap["negative_count"]), (2, 1))
        self.assertEqual(gap["nonnegative"]["n"], 1)
        self.assertEqual(gap["nonnegative"]["min"], 300.0)
        self.assertEqual(gap["all_including_negative"]["min"], -500.0)
        self.assertIn("큐 대기 시간이 아니다", gap["definition"])

    def test_missing_trace_cases(self):
        events = [api(None, outcome="created"), api(None, outcome="already_exists"), worker(None), worker("w1")]
        requests = self.requests(events)
        self.assertEqual(requests["final_status"], {
            "anomaly:api_accepted_without_trace": 1, "anomaly:worker_without_trace": 1,
            "draft": 1, "excluded:api_no_new_analysis": 1,
        })
        self.assertEqual((requests["requests_total"], requests["rate_denominator"]), (4, 3))
        self.assertEqual(requests["log_coverage"], {"api_only_without_trace": 2, "worker_only": 1, "worker_only_without_trace": 1})
        self.assertEqual(requests["anomaly_rate"], round(2 / 3, 4))

    def test_report_contains_no_private_values(self):
        # 서버가 남긴 로그에 없어야 할 값이 입력에 섞여 있어도 집계 결과로 옮겨지지 않는다
        leaked = worker("t1")
        leaked["attrs"]["uid"] = "uid-secret"
        leaked["spans"].append(span("photo", "graph/check_quality/photo", 10, path_note="users/uid-secret/p.jpg"))
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "logs.jsonl"
            source.write_text("\n".join(json.dumps(item) for item in (api("t1"), leaked)), encoding="utf-8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                pr.main([str(source), "--json", str(Path(tmp) / "out.json")])
            written = (Path(tmp) / "out.json").read_text(encoding="utf-8")
        for text in (buffer.getvalue(), written):
            self.assertNotIn("uid-secret", text)
            self.assertNotIn("users/", text)


class MainTests(unittest.TestCase):
    def test_main_prints_and_keeps_existing_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "logs.jsonl"
            source.write_text("\n".join(json.dumps(item) for item in (api("t1"), worker("t1"))), encoding="utf-8")
            target = Path(tmp) / "perf.json"
            target.write_text("기존 결과", encoding="utf-8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                self.assertEqual(pr.main([str(source), "--json", str(target)]), 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "기존 결과")
            written = [path for path in Path(tmp).glob("perf-*.json")]
            self.assertEqual(len(written), 1)
            self.assertEqual(json.loads(written[0].read_text(encoding="utf-8"))["requests"]["final_status"], {"draft": 1})
            self.assertIn("nearest-rank", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
