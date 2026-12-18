import asyncio
import hashlib
import json
import logging
from datetime import datetime
from functools import lru_cache

from google.api_core.exceptions import AlreadyExists
from google.cloud import tasks_v2

from app.services.timing import trace_id_for
from app.settings import get_setting, is_local, use_fake_analysis

logger = logging.getLogger(__name__)
_local_tasks: set[asyncio.Task[None]] = set()


def analysis_task_name(
    uid: str, record_id: str, record_instance_id: str, run: int, mode: str
) -> str:
    identity = f"{uid}\0{record_id}\0{record_instance_id}\0{run}\0{mode}".encode("utf-8")
    return f"rec-{hashlib.sha256(identity).hexdigest()[:40]}"


@lru_cache(maxsize=1)
def _get_cloud_tasks_client() -> tasks_v2.CloudTasksClient:
    return tasks_v2.CloudTasksClient()


def close_cloud_tasks_client() -> None:
    if _get_cloud_tasks_client.cache_info().currsize:
        _get_cloud_tasks_client().transport.close()
        _get_cloud_tasks_client.cache_clear()


def _track_local_task(task: asyncio.Task[None], label: str) -> None:
    _local_tasks.add(task)

    def finished(done: asyncio.Task[None]) -> None:
        _local_tasks.discard(done)
        if done.cancelled():
            return
        error = done.exception()
        if error is not None:
            logger.error(
                "Local background task failed for %s (%s)",
                label,
                type(error).__name__,
            )

    task.add_done_callback(finished)


def _create_cloud_task(
    payload: dict[str, object], name: str | None, endpoint: str,
    project: str, location: str, queue: str, service_account: str, worker_url: str,
    schedule_time: datetime | None = None,
) -> None:
    client = _get_cloud_tasks_client()
    parent = client.queue_path(project, location, queue)
    task = {
        "http_request": {
            "http_method": tasks_v2.HttpMethod.POST,
            "url": f"{worker_url}{endpoint}",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload).encode("utf-8"),
            "oidc_token": {
                "service_account_email": service_account,
                "audience": worker_url,
            },
        },
    }
    if name is not None:
        task["name"] = client.task_path(project, location, queue, name)
    if schedule_time is not None:
        task["schedule_time"] = schedule_time
    client.create_task(request={"parent": parent, "task": task})


async def _enqueue_cloud_task(
    payload: dict[str, object], *, name: str | None, endpoint: str,
    queue_name: str | None = None, schedule_time: datetime | None = None,
) -> None:
    project = get_setting("GCP_PROJECT") or get_setting("GOOGLE_CLOUD_PROJECT")
    location = get_setting("GCP_REGION", default="asia-northeast3")
    queue = queue_name or get_setting("TASKS_QUEUE", default="analyze")
    service_account = get_setting("TASKS_SA_EMAIL")
    worker_url = get_setting("WORKER_URL").rstrip("/")
    if not all((project, location, queue, service_account, worker_url)):
        raise RuntimeError("Cloud Tasks configuration is incomplete")

    await asyncio.to_thread(
        _create_cloud_task,
        payload,
        name,
        endpoint,
        project,
        location,
        queue,
        service_account,
        worker_url,
        schedule_time,
    )


async def enqueue_analyze_record(payload: dict[str, object], *, name: str) -> None:
    if is_local():
        if use_fake_analysis():
            from app.services.fake_worker import run_fake_analysis

            task = asyncio.create_task(asyncio.to_thread(run_fake_analysis, payload))
        else:
            from app.services.analysis import run_local_analysis

            task = asyncio.create_task(run_local_analysis(payload))
        # 기록 id 원문 대신 계측과 같은 불투명 추적 id를 남긴다
        trace_id = trace_id_for(payload.get("record_instance_id"), payload.get("run"), payload.get("mode"))
        _track_local_task(task, f"analysis trace {trace_id or 'unknown'}")
        return

    try:
        await _enqueue_cloud_task(payload, name=name, endpoint="/tasks/analyze-record")
    except AlreadyExists:
        return


async def enqueue_build_album(payload: dict[str, object], *, name: str) -> None:
    if is_local():
        from app.services.albums import run_local_album

        task = asyncio.create_task(run_local_album(payload))
        _track_local_task(task, str(payload.get("cultivation_id", "unknown")))
        return

    try:
        await _enqueue_cloud_task(
            payload,
            name=name,
            endpoint="/tasks/build-album",
            queue_name=get_setting("TASKS_ALBUM_QUEUE", default="album"),
        )
    except AlreadyExists:
        return


async def enqueue_account_deletion(
    payload: dict[str, object], *, name: str, schedule_time: datetime
) -> None:
    # Unlike local analysis/album jobs, account cleanup must survive process
    # restarts and therefore always uses a durable Cloud Tasks schedule.
    try:
        await _enqueue_cloud_task(
            payload,
            name=name,
            endpoint="/tasks/delete-account",
            schedule_time=schedule_time,
        )
    except AlreadyExists:
        return


def validate_account_deletion_queue() -> None:
    project = get_setting("GCP_PROJECT") or get_setting("GOOGLE_CLOUD_PROJECT")
    location = get_setting("GCP_REGION", default="asia-northeast3")
    queue = get_setting("TASKS_QUEUE", default="analyze")
    service_account = get_setting("TASKS_SA_EMAIL")
    worker_url = get_setting("WORKER_URL").rstrip("/")
    if not all((project, location, queue, service_account, worker_url)):
        raise RuntimeError(
            "DELETE /me requires Cloud Tasks settings, including when LOCAL=true"
        )
