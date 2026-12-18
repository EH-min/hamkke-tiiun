"""일기 생성 성능 로그(diary_timing) 집계. Cloud Logging에 접근하지 않고 내려받은 로컬 파일만 읽는다.

입력: .json(목록 또는 객체 하나) / .jsonl(한 줄에 하나). 각 항목은 서버가 남긴 diary_timing 한 줄 그대로이거나,
Cloud Logging 내보내기 형식(jsonPayload 안에 diary_timing)이어도 된다. 다른 로그는 세기만 하고 건너뛴다.

    python eval/perf_report.py logs.jsonl [more.json ...] [--json eval/results/perf-YYYYMMDD.json]

백분위수: nearest-rank. 정렬한 값 n개 중 ceil(p/100 × n)번째 값(1부터 셈). 보간하지 않으므로 표본이 적으면
P90·P95가 최댓값과 같을 수 있다. 표본 수(n)를 항상 함께 적는다.

중복 합산 방지: 단계 표는 같은 깊이(depth)끼리만 비교한다. 노드 표(graph 바로 아래)와 세부 표(경로별)는 따로 보고,
상위 구간에서 하위 구간 합을 뺀 나머지는 "unaccounted"로 따로 적는다.

입력 파일이 모의 데이터면 결과도 모의 값이다. 실제 성능으로 보고하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Iterable, Sequence

EVENT = "diary_timing"
SUPPORTED_SCHEMA = 1
API_KIND = "api_create_record"
WORKER_KIND = "worker_analysis"
COLD_AGE_S = 60


# ---------- 통계 ----------

def _rank(ordered: Sequence[float], p: float) -> float:
    return ordered[max(1, math.ceil(p / 100 * len(ordered))) - 1]


def percentile(values: Sequence[float], p: float) -> float | None:
    """nearest-rank 백분위수. 빈 목록이면 None."""
    return _rank(sorted(values), p) if values else None


def stats(values: Iterable[float]) -> dict[str, Any]:
    items = sorted(float(value) for value in values)
    if not items:
        return {"n": 0}
    return {
        "n": len(items),
        "mean": round(mean(items), 1),
        "median": round(_rank(items, 50), 1),
        "p90": round(_rank(items, 90), 1),
        "p95": round(_rank(items, 95), 1),
        "min": round(min(items), 1),
        "max": round(max(items), 1),
    }


# ---------- 읽기 ----------

def _unwrap(item: Any) -> dict | None:
    if not isinstance(item, dict):
        return None
    payload = item.get("jsonPayload", item)
    if isinstance(payload, dict) and payload.get("event") == EVENT:
        return payload
    return None


def _valid(event: dict) -> bool:
    return (
        event.get("kind") in {API_KIND, WORKER_KIND}
        and isinstance(event.get("duration_ms"), (int, float))
        and isinstance(event.get("spans", []), list)
        and isinstance(event.get("attrs", {}), dict)
    )


def load_events(paths: list[Path]) -> tuple[list[dict], dict[str, int]]:
    counts = Counter()
    events: list[dict] = []
    seen: set[tuple] = set()

    def take(item: Any) -> None:
        event = _unwrap(item)
        if event is None:
            counts["ignored_other_logs"] += 1
            return
        if event.get("schema") != SUPPORTED_SCHEMA or not _valid(event):
            counts["malformed"] += 1
            return
        key = (event.get("kind"), event.get("trace"), event.get("started_at_ms"), event.get("duration_ms"),
               (event.get("attrs") or {}).get("task_retry_count"))
        if key in seen:
            counts["duplicates"] += 1
            return
        seen.add(key)
        events.append(event)

    for path in paths:
        counts["files"] += 1
        text = Path(path).read_text(encoding="utf-8")
        stripped = text.lstrip()
        if Path(path).suffix != ".jsonl" and stripped[:1] in {"[", "{"}:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                counts["parse_errors"] += 1
                continue
            items = data if isinstance(data, list) else data.get("entries", [data]) if isinstance(data, dict) else []
            for item in items:
                take(item)
            continue
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                take(json.loads(line))
            except json.JSONDecodeError:
                counts["parse_errors"] += 1
    counts["events"] = len(events)
    return events, dict(counts)


# ---------- 도우미 ----------

def _spans(event: dict) -> list[dict]:
    return [item for item in event.get("spans", []) if isinstance(item, dict) and isinstance(item.get("duration_ms"), (int, float))]


def _sum_by(event: dict, key: str, depth: int | None = None, prefix: str | None = None) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for item in _spans(event):
        if depth is not None and item.get("depth") != depth:
            continue
        if prefix is not None and not str(item.get("path", "")).startswith(prefix):
            continue
        totals[str(item.get(key))] += float(item["duration_ms"])
    return dict(totals)


def _stage_table(events: list[dict], key: str, depth: int | None = None, prefix: str | None = None) -> dict[str, Any]:
    """trace마다 같은 이름 구간의 합을 구한 뒤 trace 사이 분포를 낸다. 해당 구간이 없는 trace는 n에서 빠진다."""
    per_stage: dict[str, list[float]] = defaultdict(list)
    for event in events:
        for stage, total in _sum_by(event, key, depth, prefix).items():
            per_stage[stage].append(total)
    return {stage: stats(values) for stage, values in sorted(per_stage.items())}


def _group(events: list[dict], label) -> dict[str, Any]:
    groups: dict[str, list[float]] = defaultdict(list)
    for event in events:
        groups[str(label(event))].append(float(event["duration_ms"]))
    return {name: stats(values) for name, values in sorted(groups.items())}


def _photo_bucket(event: dict) -> str:
    count = (event.get("attrs") or {}).get("photo_count")
    if not isinstance(count, int):
        return "unknown"
    return "3+" if count >= 3 else str(count)


def _history(event: dict) -> str:
    for item in _spans(event):
        if item.get("stage") == "records_query" and isinstance(item.get("records_count"), int):
            return "has_saved_records" if item["records_count"] > 0 else "no_saved_records"
    return "unknown"


def _attempt_kind(event: dict) -> str:
    attrs = event.get("attrs") or {}
    age = attrs.get("process_age_s")
    if not isinstance(age, int):
        return "unknown"
    return "near_cold_start" if age < COLD_AGE_S else "warm"


# ---------- 집계 ----------

def summarize_api(events: list[dict]) -> dict[str, Any]:
    results = Counter((event.get("result") or "unset", (event.get("attrs") or {}).get("error_code")) for event in events)
    unaccounted = [
        float(event["duration_ms"]) - sum(_sum_by(event, "stage", depth=1).values()) for event in events
    ]
    return {
        "count": len(events),
        "results": {f"{result}:{code}" if code else result: n for (result, code), n in sorted(results.items(), key=str)},
        "outcomes": dict(Counter(str((event.get("attrs") or {}).get("outcome")) for event in events)),
        "duration_ms_all": stats(event["duration_ms"] for event in events),
        "duration_ms_accepted": stats(event["duration_ms"] for event in events if event.get("result") == "accepted"),
        "by_photo_count": _group(events, _photo_bucket),
        "stages_depth1": _stage_table(events, "stage", depth=1),
        "storage_metadata_per_request": _stage_table(events, "stage", prefix="validate_photos").get("storage_metadata", {"n": 0}),
        "unaccounted_ms": stats(unaccounted),
        "missing_pre_route": sum(1 for event in events if "pre_route" not in _sum_by(event, "stage", depth=1)),
    }


def summarize_worker(events: list[dict]) -> dict[str, Any]:
    results = Counter((event.get("result") or "unset", (event.get("attrs") or {}).get("error_code")) for event in events)
    graph_unaccounted = []
    route_unaccounted = []
    for event in events:
        top = _sum_by(event, "stage", depth=1)
        nodes = _sum_by(event, "path", depth=2, prefix="graph/")
        if "graph" in top:
            graph_unaccounted.append(top["graph"] - sum(nodes.values()))
            route_unaccounted.append(float(event["duration_ms"]) - sum(top.values()))
    drafted = [event for event in events if event.get("result") == "draft"]
    with_rewrite = [event for event in drafted if (event.get("attrs") or {}).get("auto_rewrites", 0) > 0]
    without_rewrite = [event for event in drafted if (event.get("attrs") or {}).get("auto_rewrites", 0) == 0]
    reasons = Counter()
    for event in events:
        for item in _spans(event):
            if item.get("stage") == "check_draft" and item.get("result") == "retry":
                reasons[str(item.get("retry_reason_code"))] += 1
    return {
        "attempts": len(events),
        "results": {f"{result}:{code}" if code else result: n for (result, code), n in sorted(results.items(), key=str)},
        "task_retry_count": dict(sorted(Counter(str((event.get("attrs") or {}).get("task_retry_count")) for event in events).items())),
        "by_mode": _group(events, lambda event: (event.get("attrs") or {}).get("mode")),
        "duration_ms_by_result": _group(events, lambda event: event.get("result") or "unset"),
        "duration_ms_draft_by_photo_count": _group(drafted, _photo_bucket),
        "duration_ms_draft_by_history": _group(drafted, _history),
        "duration_ms_draft_by_comparison": _group(drafted, lambda event: (event.get("attrs") or {}).get("comparison")),
        "duration_ms_by_process_age": _group(events, _attempt_kind),
        "rewrite": {
            "draft_attempts_with_auto_rewrite": len(with_rewrite),
            "draft_attempts_total": len(drafted),
            "rate": round(len(with_rewrite) / len(drafted), 4) if drafted else None,
            "duration_ms_with_rewrite": stats(event["duration_ms"] for event in with_rewrite),
            "duration_ms_without_rewrite": stats(event["duration_ms"] for event in without_rewrite),
            "retry_reasons": dict(reasons.most_common()),
        },
        "stages_top": _stage_table(events, "stage", depth=1),
        "nodes": _stage_table(events, "path", depth=2, prefix="graph/"),
        "paths": _stage_table(events, "path"),
        "graph_unaccounted_ms": stats(graph_unaccounted),
        "route_unaccounted_ms": stats(route_unaccounted),
    }


def summarize_gemini(events: list[dict]) -> dict[str, Any]:
    calls: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        for item in _spans(event):
            if item.get("stage") in {"gemini_understand", "gemini_draft"}:
                calls[f"{item['stage']}:{item.get('call', 'unknown')}"].append(item)
    table = {}
    for label, items in sorted(calls.items()):
        row: dict[str, Any] = {
            "calls": len(items),
            "failed": sum(1 for item in items if item.get("ok") is False),
            "duration_ms": stats(item["duration_ms"] for item in items),
            "usage_missing": sum(1 for item in items if item.get("usage_missing")),
        }
        for key in ("input_tokens", "output_tokens", "thought_tokens", "total_tokens"):
            values = [item[key] for item in items if isinstance(item.get(key), int)]
            row[key] = {"n": len(values), "sum": sum(values), "mean": round(mean(values), 1) if values else None}
        table[label] = row
    total_calls = sum(row["calls"] for row in table.values())
    return {
        "by_call": table,
        "total_calls": total_calls,
        "calls_per_attempt": round(total_calls / len(events), 3) if events else None,
    }


# 요청 최종 상태 분류.
# - 완료(terminal): 워커가 기록에 결과를 실제로 저장한 시도. 같은 요청에서 한 번 나오면 그 뒤 중복 작업이 덮지 못한다.
# - 비완료: 아무것도 저장하지 않았거나(cancelled) 다시 시도될 예외(error_retryable, error)로 끝난 시도.
TERMINAL_RESULTS = ("draft", "needs_retake", "failed")
CATEGORY = {
    "draft": "success",
    "needs_retake": "retake",
    "failed": "failure",
    "error": "failure",
    "api_error": "failure",
    "cancelled": "cancelled",
    "incomplete:no_worker_log": "incomplete",
    "incomplete:retry_pending_or_lost": "incomplete",
    "incomplete:result_unset": "incomplete",
    "anomaly:conflicting_terminal": "anomaly",
    "anomaly:api_accepted_without_trace": "anomaly",
    "anomaly:worker_without_trace": "anomaly",
    "excluded:api_no_new_analysis": "excluded",
}
STATUS_NOTES = {
    "draft": "초안 저장",
    "needs_retake": "재촬영 요청 저장",
    "failed": "실패 상태 저장(AI_ERROR·TIMEOUT·AI_BLOCKED 등)",
    "error": "워커가 결과 라벨 없이 예외로 끝났고 이후 완료 시도가 없음",
    "api_error": "API가 오류로 응답(분석 작업이 시작되지 않았거나 등록 실패)",
    "cancelled": "기록이 바뀌었거나 지워져 아무것도 저장하지 않음(완료 시도 없음)",
    "incomplete:no_worker_log": "API는 작업을 등록했지만 워커 로그가 없음",
    "incomplete:retry_pending_or_lost": "마지막 시도가 재시도 대기(error_retryable)로 끝남",
    "incomplete:result_unset": "워커 시도에 결과 라벨이 없음",
    "anomaly:conflicting_terminal": "한 요청에서 서로 다른 완료 결과(draft·needs_retake·failed)가 함께 나옴",
    "anomaly:api_accepted_without_trace": "API가 분석을 등록했다고 했지만 추적 id가 없음",
    "anomaly:worker_without_trace": "워커 시도에 추적 id가 없어 요청에 묶을 수 없음",
    "excluded:api_no_new_analysis": "API 성공이지만 새 분석이 없음(already_exists 등). 비율 분모에서 뺀다",
}
ENQUEUE_OUTCOMES = {"created", "resume", "enqueue_existing"}


def _ms(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _final_status(attempts: list[dict]) -> tuple[str, int | None]:
    """(최종 상태, 완료 시도의 위치). 완료 시도가 없으면 위치는 None.

    1) 완료 결과(draft·needs_retake·failed)가 있으면 첫 완료 결과가 최종이다. 뒤의 중복 시도는 덮지 못한다.
       서로 다른 완료 결과가 섞이면 anomaly:conflicting_terminal.
    2) 완료 결과가 없으면 마지막 시도로 정한다: cancelled → cancelled, error → error,
       error_retryable → incomplete:retry_pending_or_lost, 라벨 없음·모르는 값 → incomplete:result_unset.
    """
    terminal = [(index, event.get("result")) for index, event in enumerate(attempts) if event.get("result") in TERMINAL_RESULTS]
    if terminal:
        if len({result for _, result in terminal}) > 1:
            return "anomaly:conflicting_terminal", None
        return str(terminal[0][1]), terminal[0][0]
    last = attempts[-1].get("result")
    if last == "cancelled":
        return "cancelled", None
    if last == "error":
        return "error", None
    if last == "error_retryable":
        return "incomplete:retry_pending_or_lost", None
    return "incomplete:result_unset", None


def summarize_requests(api_events: list[dict], worker_events: list[dict]) -> dict[str, Any]:
    """요청 단위 집계.

    - trace id가 같은 API 로그와 워커 시도를 한 요청으로 묶는다(Cloud Tasks 재시도·중복 실행 포함).
    - 한 번 저장된 완료 결과(draft·needs_retake·failed)는 그 뒤의 cancelled·error_retryable이 덮지 못한다.
      서로 다른 완료 결과가 함께 나오면 anomaly로 따로 센다.
    - trace 없는 API 로그와 워커 로그도 요청으로 세고(분모에 포함), 상태로 구분한다.
    - 시간은 서로 다른 프로세스의 벽시계(started_at_ms) 차이라서 approx_*로만 낸다.
    """
    api_by_trace: dict[str, list[dict]] = defaultdict(list)
    worker_by_trace: dict[str, list[dict]] = defaultdict(list)
    final = Counter()
    coverage = Counter()
    duplicates_after_terminal = 0
    worker_total: dict[str, list[float]] = defaultdict(list)
    end_to_end: dict[str, list[float]] = defaultdict(list)
    gaps: list[float] = []

    for event in api_events:
        if event.get("trace"):
            api_by_trace[event["trace"]].append(event)
            continue
        outcome = (event.get("attrs") or {}).get("outcome")
        if event.get("result") == "error":
            final["api_error"] += 1
        elif outcome in ENQUEUE_OUTCOMES:
            final["anomaly:api_accepted_without_trace"] += 1
        else:
            final["excluded:api_no_new_analysis"] += 1
        coverage["api_only_without_trace"] += 1
    for event in worker_events:
        if event.get("trace"):
            worker_by_trace[event["trace"]].append(event)
        else:
            final["anomaly:worker_without_trace"] += 1
            coverage["worker_only_without_trace"] += 1

    for trace_id in sorted(set(api_by_trace) | set(worker_by_trace)):
        attempts = sorted(worker_by_trace.get(trace_id, []), key=lambda event: event.get("started_at_ms") or 0)
        apis = sorted(api_by_trace.get(trace_id, []), key=lambda event: event.get("started_at_ms") or 0)
        coverage["api_and_worker" if apis and attempts else "api_only" if apis else "worker_only"] += 1
        if not attempts:
            # 등록 실패(TASK_ENQUEUE_FAILED 등)로 API가 오류를 냈다면 api_error, 아니면 워커 로그 누락
            final["api_error" if all(api.get("result") == "error" for api in apis) else "incomplete:no_worker_log"] += 1
            continue
        status, done_index = _final_status(attempts)
        final[status] += 1
        counted = attempts if done_index is None else attempts[: done_index + 1]
        if done_index is not None:
            duplicates_after_terminal += len(attempts) - done_index - 1
        worker_total[status].append(sum(float(event["duration_ms"]) for event in counted))
        if not apis:
            continue
        api = apis[0]
        api_start, api_duration = _ms(api.get("started_at_ms")), _ms(api.get("duration_ms"))
        first_start = _ms(attempts[0].get("started_at_ms"))
        last = counted[-1]
        last_start, last_duration = _ms(last.get("started_at_ms")), _ms(last.get("duration_ms"))
        if api_start is not None and last_start is not None and last_duration is not None:
            end_to_end[status].append(last_start + last_duration - api_start)
        if api_start is not None and api_duration is not None and first_start is not None:
            gaps.append(first_start - (api_start + api_duration))

    total = sum(final.values())
    by_category = Counter()
    for status, n in final.items():
        by_category[CATEGORY.get(status, "anomaly")] += n
    denominator = total - by_category.get("excluded", 0)
    rate = lambda n: round(n / denominator, 4) if denominator else None  # noqa: E731
    nonnegative = [gap for gap in gaps if gap >= 0]
    return {
        "requests_total": total,
        "rate_denominator": denominator,
        "rate_denominator_note": "requests_total에서 excluded(새 분석 없음)를 뺀 수",
        "final_status": dict(sorted(final.items())),
        "final_status_notes": {status: STATUS_NOTES[status] for status in sorted(final) if status in STATUS_NOTES},
        "by_category": dict(sorted(by_category.items())),
        "success_rate": rate(by_category.get("success", 0)),
        "retake_rate": rate(by_category.get("retake", 0)),
        "failure_rate": rate(by_category.get("failure", 0)),
        "cancelled_rate": rate(by_category.get("cancelled", 0)),
        "incomplete_rate": rate(by_category.get("incomplete", 0)),
        "anomaly_rate": rate(by_category.get("anomaly", 0)),
        "log_coverage": dict(sorted(coverage.items())),
        "duplicate_attempts_after_terminal": duplicates_after_terminal,
        "worker_total_ms_by_status": {status: stats(values) for status, values in sorted(worker_total.items())},
        "approx_api_start_to_worker_end_ms_by_status": {status: stats(values) for status, values in sorted(end_to_end.items())},
        "approx_api_end_to_worker_start_ms": {
            "definition": "API trace 끝(started_at_ms + duration_ms)에서 첫 워커 trace 시작(started_at_ms)까지의 벽시계 차이. "
                          "실제 Cloud Tasks 큐 대기 시간이 아니다(작업 생성 시각을 알 수 없고, 인스턴스 시계 차이와 "
                          "워커 pre_route 이전 수신 시간이 섞인다).",
            "pairs": len(gaps),
            "negative_count": len(gaps) - len(nonnegative),
            "nonnegative": stats(nonnegative),
            "all_including_negative": stats(gaps),
        },
        "note": "approx_* 값은 서로 다른 프로세스의 벽시계 차이다. 단조 시계 실측이 아니다. "
                "완료 결과 이후의 중복 시도는 시간 합계에서 뺀다(duplicate_attempts_after_terminal).",
    }


def summarize_missing(api_events: list[dict], worker_events: list[dict]) -> dict[str, int]:
    worker_traces = {event.get("trace") for event in worker_events}
    api_traces = {event.get("trace") for event in api_events}
    missing = Counter()
    for event in api_events:
        if event.get("result") == "accepted" and (event.get("attrs") or {}).get("outcome") in {"created", "resume", "enqueue_existing"}:
            if not event.get("trace"):
                missing["api_accepted_without_trace"] += 1
            elif event["trace"] not in worker_traces:
                missing["api_accepted_without_worker_log"] += 1
    for event in worker_events:
        stages = {item.get("stage") for item in _spans(event)}
        mode = (event.get("attrs") or {}).get("mode")
        if not event.get("trace"):
            missing["worker_without_trace"] += 1
        elif event["trace"] not in api_traces and mode == "full":
            missing["worker_full_without_api_log"] += 1
        if "graph" not in stages:
            missing["worker_without_graph_span"] += 1
        if "pre_route" not in stages:
            missing["worker_without_pre_route"] += 1
        if event.get("result") == "draft" and "gemini_draft" not in stages:
            missing["draft_without_gemini_draft_span"] += 1
        if event.get("result") == "draft" and mode != "redraft" and "gemini_understand" not in stages:
            missing["draft_without_gemini_understand_span"] += 1
        if not event.get("result"):
            missing["worker_result_unset"] += 1
    for event in api_events + worker_events:
        if event.get("spans_dropped"):
            missing["events_with_spans_dropped"] += 1
        if event.get("attrs_dropped"):
            missing["events_with_attrs_dropped"] += 1
    return dict(sorted(missing.items()))


def build_report(events: list[dict], counts: dict[str, int]) -> dict[str, Any]:
    api_events = [event for event in events if event["kind"] == API_KIND]
    worker_events = [event for event in events if event["kind"] == WORKER_KIND]
    return {
        "input": counts,
        "percentile_method": "nearest-rank: sorted values, rank = ceil(p/100 * n), 1-based, no interpolation",
        "api": summarize_api(api_events),
        "worker": summarize_worker(worker_events),
        "gemini": summarize_gemini(worker_events),
        "requests": summarize_requests(api_events, worker_events),
        "missing": summarize_missing(api_events, worker_events),
    }


# ---------- 출력 ----------

def _fmt(row: dict[str, Any]) -> str:
    if not row or row.get("n", 0) == 0:
        return "n=0"
    return "n={n} mean={mean} median={median} p90={p90} p95={p95} min={min} max={max}".format(**row)


def print_report(report: dict[str, Any], out=None) -> None:
    out = out or sys.stdout
    w = lambda text="": print(text, file=out)  # noqa: E731
    w("# diary_timing 집계 (단위 ms, 백분위수 nearest-rank)")
    w(f"입력: {json.dumps(report['input'], ensure_ascii=False)}")
    api, worker, gemini, requests = report["api"], report["worker"], report["gemini"], report["requests"]
    w()
    w(f"## API 기록 생성 ({api['count']}건)")
    w(f"결과: {api['results']}  outcome: {api['outcomes']}")
    w(f"전체: {_fmt(api['duration_ms_all'])}")
    w(f"accepted: {_fmt(api['duration_ms_accepted'])}")
    for stage, row in api["stages_depth1"].items():
        w(f"  {stage}: {_fmt(row)}")
    w(f"  unaccounted: {_fmt(api['unaccounted_ms'])}")
    w()
    w(f"## 워커 시도 ({worker['attempts']}건)")
    w(f"결과: {worker['results']}  retry_count: {worker['task_retry_count']}")
    for name, row in worker["duration_ms_by_result"].items():
        w(f"  result={name}: {_fmt(row)}")
    for title, key in (("사진 수(draft)", "duration_ms_draft_by_photo_count"), ("이전 기록(draft)", "duration_ms_draft_by_history"),
                       ("비교 사진(draft)", "duration_ms_draft_by_comparison"), ("프로세스 나이", "duration_ms_by_process_age"),
                       ("mode", "by_mode")):
        for name, row in worker[key].items():
            w(f"  {title} {name}: {_fmt(row)}")
    rewrite = worker["rewrite"]
    w(f"내부 재작성: {rewrite['draft_attempts_with_auto_rewrite']}/{rewrite['draft_attempts_total']} (rate={rewrite['rate']}) 사유={rewrite['retry_reasons']}")
    w(f"  재작성 있음: {_fmt(rewrite['duration_ms_with_rewrite'])}")
    w(f"  재작성 없음: {_fmt(rewrite['duration_ms_without_rewrite'])}")
    w("노드 (graph 바로 아래, trace별 합):")
    for path, row in worker["nodes"].items():
        w(f"  {path}: {_fmt(row)}")
    w(f"  graph unaccounted: {_fmt(worker['graph_unaccounted_ms'])}")
    w(f"  route unaccounted: {_fmt(worker['route_unaccounted_ms'])}")
    w()
    w(f"## Gemini (호출 {gemini['total_calls']}회, 시도당 {gemini['calls_per_attempt']})")
    for label, row in gemini["by_call"].items():
        w(f"  {label}: calls={row['calls']} failed={row['failed']} usage_missing={row['usage_missing']} "
          f"in={row['input_tokens']['mean']} out={row['output_tokens']['mean']} {_fmt(row['duration_ms'])}")
    w()
    w(f"## 요청 단위 (전체 {requests['requests_total']}건, 비율 분모 {requests['rate_denominator']}건)")
    w(f"최종 상태: {requests['final_status']}")
    w(f"분류: {requests['by_category']}  로그 범위: {requests['log_coverage']}")
    w(f"성공률={requests['success_rate']} 재촬영률={requests['retake_rate']} 실패율={requests['failure_rate']} "
      f"취소율={requests['cancelled_rate']} 미완료율={requests['incomplete_rate']} 이상률={requests['anomaly_rate']}")
    w(f"완료 뒤 중복 시도: {requests['duplicate_attempts_after_terminal']}")
    for status, row in requests["worker_total_ms_by_status"].items():
        w(f"  워커 합계 {status}: {_fmt(row)}")
    for status, row in requests["approx_api_start_to_worker_end_ms_by_status"].items():
        w(f"  (근사) API 시작→워커 끝 {status}: {_fmt(row)}")
    gap = requests["approx_api_end_to_worker_start_ms"]
    w(f"  (근사, 큐 대기 아님) API 끝→워커 시작: 쌍 {gap['pairs']}, 음수 {gap['negative_count']}건")
    w(f"    0 이상만: {_fmt(gap['nonnegative'])}")
    w(f"    음수 포함 전체: {_fmt(gap['all_including_negative'])}")
    w()
    w(f"## 누락된 측정: {report['missing'] or '없음'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="diary_timing 로그 집계 (로컬 파일만)")
    parser.add_argument("inputs", nargs="+", type=Path, help=".json 또는 .jsonl")
    parser.add_argument("--json", type=Path, help="집계 결과를 새 JSON 파일로 저장 (있는 파일은 덮어쓰지 않음)")
    args = parser.parse_args(argv)
    events, counts = load_events(args.inputs)
    report = build_report(events, counts)
    print_report(report)
    if args.json:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from result_files import write_result_keeping_existing

        written = write_result_keeping_existing(args.json, report)
        print(f"\n저장: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
