"""일기 생성 경로 성능 계측 (research/diary-v2/01-instrumentation.md).

- 기본은 꺼져 있다. 환경 변수 DIARY_TIMING_LOG=true 일 때만 켜진다.
- 요청 하나(API 기록 생성, 워커 분석 1회 시도)마다 JSON 한 줄을 stdout에 남긴다.
  Cloud Run은 stdout의 JSON 한 줄을 구조화 로그(jsonPayload)로 저장한다.
- 요청별 상태는 ContextVar에만 둔다. 모듈 전역에는 요청 상태를 두지 않는다.
- 시간은 time.perf_counter_ns()(단조 시계)로 같은 프로세스 안에서만 잰다.
  started_at_ms(벽시계)는 서로 다른 프로세스 로그를 대략 맞춰 볼 때만 쓴다.
- 값은 허용한 키와 안전한 형태(숫자, 불리언, 짧은 영문 코드)만 남긴다.
  사진 경로, 일기 본문, 아이 이름, uid, record_id, 프롬프트, Gemini 응답, 예외 메시지는 남기지 않는다.
- 계측 코드에서 나는 오류는 삼킨다. 계측 때문에 분석이 실패하지 않게 한다.
  원래 코드에서 난 예외는 그대로 다시 올린다.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import time
from contextvars import ContextVar
from typing import Any

from app.settings import get_setting


SCHEMA_VERSION = 1
EVENT = "diary_timing"
MAX_SPANS = 200

ALLOWED_KEYS = frozenset({
    "mode", "attempt", "call", "photo_count", "image_count", "image_bytes", "image_bytes_total",
    "index", "input_tokens", "output_tokens", "thought_tokens", "total_tokens", "usage_missing",
    "result", "retry_reason_code", "error_code", "error_type", "retake_reason", "task_retry_count",
    "draft_attempts", "auto_rewrites", "stage_trusted", "records_count", "comparison", "usable",
    "outcome", "http_status", "process_age_s",
})
_SAFE_TEXT = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

# 프로세스(Cloud Run 인스턴스)가 이 모듈을 처음 불러온 시각. 바뀌지 않는 값이라 요청 상태가 아니다.
# trace마다 process_age_s로 남겨, 인스턴스가 막 뜬 직후(콜드 스타트 근처) 요청을 구분하는 데 쓴다.
_PROCESS_STARTED_NS = time.perf_counter_ns()

_current_trace: ContextVar["_Trace | None"] = ContextVar("diary_timing_trace", default=None)
_current_span: ContextVar["_Span | None"] = ContextVar("diary_timing_span", default=None)


def enabled() -> bool:
    try:
        return get_setting("DIARY_TIMING_LOG").lower() in {"1", "true"}
    except Exception:
        return False


def _write(line: str) -> None:
    """테스트에서 바꿔 끼울 수 있도록 출력은 이 함수 하나로만 한다."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def trace_id_for(record_instance_id: Any, run: Any, mode: Any) -> str | None:
    """API와 워커가 같은 값으로 각자 계산하는 불투명 추적 id (sha256 앞 16자리).

    record_instance_id는 기록마다 새로 만드는 임의 값이고, 원문은 로그에 남기지 않는다.
    """
    try:
        if not record_instance_id:
            return None
        identity = f"diary-timing\0{record_instance_id}\0{int(run)}\0{mode}".encode("utf-8")
        return hashlib.sha256(identity).hexdigest()[:16]
    except Exception:
        return None


def _clean(attrs: dict[str, Any], target: dict[str, Any]) -> int:
    dropped = 0
    for key, value in attrs.items():
        if key not in ALLOWED_KEYS or value is None:
            dropped += value is not None
            continue
        if isinstance(value, bool):
            target[key] = value
        elif isinstance(value, int):
            target[key] = value
        elif isinstance(value, float):
            target[key] = round(value, 3)
        elif isinstance(value, str) and _SAFE_TEXT.match(value):
            target[key] = value
        else:
            dropped += 1
    return dropped


class _Span:
    __slots__ = ("stage", "path", "depth", "start_ns", "attrs")

    def __init__(self, stage: str, path: str, depth: int, start_ns: int) -> None:
        self.stage = stage
        self.path = path
        self.depth = depth
        self.start_ns = start_ns
        self.attrs: dict[str, Any] = {}


class _Trace:
    def __init__(self, kind: str, start_ns: int, trace_id: str | None) -> None:
        self.kind = kind
        self.start_ns = start_ns
        self.wall_start_ms = time.time_ns() // 1_000_000 - (time.perf_counter_ns() - start_ns) // 1_000_000
        self.trace_id = trace_id
        self.attrs: dict[str, Any] = {"process_age_s": max(0, (start_ns - _PROCESS_STARTED_NS) // 1_000_000_000)}
        self.spans: list[dict[str, Any]] = []
        self.spans_dropped = 0
        self.attrs_dropped = 0
        self.closed = False
        self.lock = threading.Lock()

    def set(self, attrs: dict[str, Any], only_if_unset: bool = False) -> None:
        with self.lock:
            if only_if_unset:
                attrs = {key: value for key, value in attrs.items() if key not in self.attrs}
            self.attrs_dropped += _clean(attrs, self.attrs)

    def add_span(self, record: dict[str, Any]) -> None:
        with self.lock:
            if self.closed or len(self.spans) >= MAX_SPANS:
                self.spans_dropped += 1
                return
            self.spans.append(record)

    def summary(self, end_ns: int) -> dict[str, Any]:
        with self.lock:
            self.closed = True
            return {
                "severity": "INFO",
                "message": EVENT,
                "event": EVENT,
                "schema": SCHEMA_VERSION,
                "kind": self.kind,
                "trace": self.trace_id,
                "started_at_ms": self.wall_start_ms,
                "duration_ms": round((end_ns - self.start_ns) / 1_000_000, 3),
                "result": self.attrs.get("result"),
                "attrs": {key: value for key, value in self.attrs.items() if key != "result"},
                "spans": list(self.spans),
                "spans_dropped": self.spans_dropped,
                "attrs_dropped": self.attrs_dropped,
            }


def _error_code(exc: BaseException) -> str | None:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict):
        code = detail.get("code")
        if isinstance(code, str) and _SAFE_TEXT.match(code):
            return code
    return None


class trace:
    """요청 하나를 잰다. 이미 같은 종류의 열린 trace가 있으면 그것을 이어 쓰고, 끝날 때 내보내지 않는다.

    started_ns: FastAPI 의존성(request_started)이 잰 시작 시각. 주면 그 시각부터
    trace를 연 시각까지를 "pre_route" 구간(인증 의존성 + 요청 검증)으로 남긴다.
    """

    def __init__(self, kind: str, *, trace_id: str | None = None, started_ns: int | None = None, **attrs: Any) -> None:
        self.kind = kind
        self.trace_id = trace_id
        self.started_ns = started_ns
        self.attrs = attrs
        self.trace: _Trace | None = None
        self.owner = False
        self.token = None
        self.span_token = None

    def __enter__(self) -> "trace":
        try:
            existing = _current_trace.get()
            if existing is not None and not existing.closed and existing.kind == self.kind:
                self.trace = existing
                if self.trace_id and not existing.trace_id:
                    existing.trace_id = self.trace_id
                existing.set(self.attrs, only_if_unset=True)
                return self
            if not enabled():
                return self
            now = time.perf_counter_ns()
            start = self.started_ns if isinstance(self.started_ns, int) and self.started_ns <= now else now
            self.trace = _Trace(self.kind, start, self.trace_id)
            self.trace.set(self.attrs)
            if start != now:
                self.trace.add_span({
                    "stage": "pre_route", "path": "pre_route", "depth": 1,
                    "start_ms": 0.0, "duration_ms": round((now - start) / 1_000_000, 3), "ok": True,
                })
            self.owner = True
            self.token = _current_trace.set(self.trace)
            # 다른 trace에서 물려받은 span이 부모로 잡히지 않게 비운다 (로컬 모드의 백그라운드 작업 등)
            self.span_token = _current_span.set(None)
        except Exception:
            self.trace = None
            self.owner = False
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if not self.owner or self.trace is None:
            return False
        try:
            if exc is not None:
                attrs: dict[str, Any] = {"result": "error", "error_type": exc_type.__name__}
                code = _error_code(exc)
                if code:
                    attrs["error_code"] = code
                status = getattr(exc, "status_code", None)
                if isinstance(status, int):
                    attrs["http_status"] = status
                self.trace.set(attrs, only_if_unset=True)
            summary = self.trace.summary(time.perf_counter_ns())
            _write(json.dumps(summary, ensure_ascii=True, separators=(",", ":")))
        except Exception:
            pass
        finally:
            try:
                if self.span_token is not None:
                    _current_span.reset(self.span_token)
            except Exception:
                pass
            try:
                if self.token is not None:
                    _current_trace.reset(self.token)
            except Exception:
                pass
        return False


class span:
    """trace 안에서 한 구간을 잰다. trace가 없으면 아무것도 하지 않는다."""

    __slots__ = ("stage", "attrs", "record", "trace", "token")

    def __init__(self, stage: str, **attrs: Any) -> None:
        self.stage = stage
        self.attrs = attrs
        self.record: _Span | None = None
        self.trace: _Trace | None = None
        self.token = None

    def __enter__(self) -> "span":
        try:
            current = _current_trace.get()
            if current is None or current.closed:
                return self
            parent = _current_span.get()
            path = f"{parent.path}/{self.stage}" if parent is not None else self.stage
            depth = parent.depth + 1 if parent is not None else 1
            self.trace = current
            self.record = _Span(self.stage, path, depth, time.perf_counter_ns())
            _clean(self.attrs, self.record.attrs)
            self.token = _current_span.set(self.record)
        except Exception:
            self.record = None
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self.record is None or self.trace is None:
            return False
        try:
            end = time.perf_counter_ns()
            record = self.record
            item: dict[str, Any] = {
                "stage": record.stage,
                "path": record.path,
                "depth": record.depth,
                "start_ms": round((record.start_ns - self.trace.start_ns) / 1_000_000, 3),
                "duration_ms": round((end - record.start_ns) / 1_000_000, 3),
                "ok": exc is None,
            }
            if exc_type is not None:
                item["error_type"] = exc_type.__name__
            for key, value in record.attrs.items():
                item.setdefault(key, value)
            self.trace.add_span(item)
        except Exception:
            pass
        finally:
            if self.token is not None:
                try:
                    _current_span.reset(self.token)
                except Exception:
                    pass
        return False


def annotate(**attrs: Any) -> None:
    """가장 안쪽에 열린 span에 값을 붙인다. 열린 span이 없으면 아무것도 하지 않는다."""
    try:
        current = _current_span.get()
        if current is not None:
            trace_ = _current_trace.get()
            dropped = _clean(attrs, current.attrs)
            if dropped and trace_ is not None:
                with trace_.lock:
                    trace_.attrs_dropped += dropped
    except Exception:
        pass


def annotate_lazy(build: Any) -> None:
    """계측이 켜져 있고 열린 span이 있을 때만 build()로 값을 만들어 붙인다. build에서 난 오류는 삼킨다."""
    try:
        if _current_span.get() is not None:
            annotate(**build())
    except Exception:
        pass


def set_attr(**attrs: Any) -> None:
    """요청 전체(trace)에 값을 붙인다."""
    try:
        current = _current_trace.get()
        if current is not None:
            current.set(attrs)
    except Exception:
        pass


def set_trace_id(trace_id: str | None) -> None:
    """아직 추적 id가 없는 trace에 trace_id_for()로 만든 값을 붙인다."""
    try:
        current = _current_trace.get()
        if current is not None and trace_id and current.trace_id is None and re.fullmatch(r"[0-9a-f]{16}", trace_id):
            current.trace_id = trace_id
    except Exception:
        pass


def set_result(result: str, *, only_if_unset: bool = False, **attrs: Any) -> None:
    try:
        current = _current_trace.get()
        if current is not None:
            current.set({"result": result, **attrs}, only_if_unset=only_if_unset)
    except Exception:
        pass


def increment(key: str, amount: int = 1) -> None:
    try:
        current = _current_trace.get()
        if current is not None and key in ALLOWED_KEYS:
            with current.lock:
                value = current.attrs.get(key, 0)
                current.attrs[key] = (value if isinstance(value, int) else 0) + amount
    except Exception:
        pass


def record_usage(response: Any) -> None:
    """Gemini 응답의 usage_metadata에서 토큰 수만 꺼내 가장 안쪽 span에 붙인다. 없으면 usage_missing."""
    try:
        if _current_span.get() is None:
            return
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            annotate(usage_missing=True)
            return
        values = {
            "input_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "thought_tokens": getattr(usage, "thoughts_token_count", None),
            "total_tokens": getattr(usage, "total_token_count", None),
        }
        present = {key: value for key, value in values.items() if isinstance(value, int) and not isinstance(value, bool)}
        if not present:
            annotate(usage_missing=True)
            return
        annotate(**present)
    except Exception:
        pass


async def request_started() -> int | None:
    """FastAPI 의존성. 인증 의존성보다 먼저 선언해, 라우트 함수 진입 전 구간(pre_route)을 잰다.

    async 함수라 스레드 풀을 쓰지 않고, 계측이 꺼져 있으면 None을 돌려준다.
    """
    try:
        return time.perf_counter_ns() if enabled() else None
    except Exception:
        return None
