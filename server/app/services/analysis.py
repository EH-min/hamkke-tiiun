import logging
from typing import Any

from google.cloud import firestore

from app.services.firestore import write_if_current
from agent.graph import diary_graph
from agent.vision import SafetyBlockedError


logger = logging.getLogger(__name__)


def _mark_failed(uid: str, record_id: str, run: int, code: str) -> None:
    write_if_current(
        uid,
        record_id,
        run,
        {
            "status": "failed",
            "progress": firestore.DELETE_FIELD,
            "error": code,
        },
    )


def process_analysis_job(
    payload: dict[str, Any], task_retry_count: int = 0
) -> None:
    uid = str(payload["uid"])
    record_id = str(payload["record_id"])
    run = int(payload["run"])
    try:
        diary_graph.invoke(
            {
                "uid": uid,
                "record_id": record_id,
                "mode": payload.get("mode", "full"),
                "run": run,
                "active": True,
            }
        )
    except SafetyBlockedError:
        _mark_failed(uid, record_id, run, "AI_BLOCKED")
    except Exception as exc:
        logger.error(
            "Record analysis failed for record %s, run %s (%s)",
            record_id,
            run,
            type(exc).__name__,
        )
        exception_name = type(exc).__name__.lower()
        code = "TIMEOUT" if "timeout" in exception_name or "deadline" in exception_name else "AI_ERROR"
        if task_retry_count < 2:
            raise RetryableAnalysisError("Record analysis failed and should be retried.") from exc
        _mark_failed(uid, record_id, run, code)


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
