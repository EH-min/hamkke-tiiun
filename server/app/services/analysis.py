import logging
import time
from typing import Any

from app.services import timing
from app.services.firestore import failure_updates, write_if_current
from agent.graph import diary_graph
from agent.vision import SafetyBlockedError


logger = logging.getLogger(__name__)


def _mark_failed(
    uid: str,
    record_id: str,
    record_instance_id: str,
    run: int,
    mode: str,
    code: str,
) -> None:
    write_if_current(
        uid,
        record_id,
        run,
        record_instance_id,
        mode,
        failure_updates(mode, code),
    )


def _persist_failure(
    uid: str,
    record_id: str,
    record_instance_id: str,
    run: int,
    mode: str,
    code: str,
) -> None:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            _mark_failed(uid, record_id, record_instance_id, run, mode, code)
            return
        except Exception as exc:
            last_error = exc
            # 기록 id 원문 대신 계측과 같은 불투명 추적 id를 남긴다 (research/diary-v2/01-instrumentation.md 4.5)
            logger.error(
                "Record failure state write failed (trace %s, run %s, %s)",
                timing.trace_id_for(record_instance_id, run, mode),
                run,
                type(exc).__name__,
            )
            if attempt < 2:
                time.sleep(0.2 * (attempt + 1))
    raise RetryableAnalysisError("Failure state could not be saved.") from last_error


def process_analysis_job(
    payload: dict[str, Any], task_retry_count: int = 0
) -> None:
    # 워커 라우트가 이미 연 trace가 있으면 이어 쓰고, 로컬 실행처럼 없으면 여기서 연다.
    with timing.trace(
        "worker_analysis",
        trace_id=timing.trace_id_for(
            payload.get("record_instance_id"), payload.get("run"), payload.get("mode")
        ),
        mode=payload.get("mode"),
        task_retry_count=task_retry_count,
    ):
        return _process_analysis_job(payload, task_retry_count)


def _process_analysis_job(
    payload: dict[str, Any], task_retry_count: int = 0
) -> None:
    uid = str(payload["uid"])
    record_id = str(payload["record_id"])
    record_instance_id = str(payload["record_instance_id"])
    mode = str(payload["mode"])
    run = int(payload["run"])
    try:
        with timing.span("graph"):
            diary_graph.invoke(
                {
                    "uid": uid,
                    "record_id": record_id,
                    "record_instance_id": record_instance_id,
                    "mode": mode,
                    "run": run,
                    "active": True,
                }
            )
        # 종료 노드(save_result·save_failed·request_retake)를 거치지 않고 끝난 실행: 기록이 바뀌었거나 지워짐
        timing.set_result("cancelled", only_if_unset=True)
    except SafetyBlockedError:
        timing.set_result("failed", error_code="AI_BLOCKED")
        _persist_failure(uid, record_id, record_instance_id, run, mode, "AI_BLOCKED")
    except Exception as exc:
        logger.error(
            "Record analysis failed (trace %s, run %s, %s)",
            timing.trace_id_for(record_instance_id, run, mode),
            run,
            type(exc).__name__,
        )
        exception_name = type(exc).__name__.lower()
        code = "TIMEOUT" if "timeout" in exception_name or "deadline" in exception_name else "AI_ERROR"
        timing.set_attr(error_type=type(exc).__name__)
        if task_retry_count < 2:
            timing.set_result("error_retryable", error_code=code)
            raise RetryableAnalysisError("Record analysis failed and should be retried.") from exc
        timing.set_result("failed", error_code=code)
        _persist_failure(uid, record_id, record_instance_id, run, mode, code)


class RetryableAnalysisError(Exception):
    """Raised so Cloud Tasks retries a transient analysis failure."""


async def run_local_analysis(payload: dict[str, Any]) -> None:
    import asyncio

    for retry_count in range(3):
        try:
            await asyncio.to_thread(process_analysis_job, payload, retry_count)
            return
        except RetryableAnalysisError:
            if retry_count == 2:
                raise
            await asyncio.sleep(retry_count + 1)
