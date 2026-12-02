import asyncio
import json

from google.api_core.exceptions import AlreadyExists
from google.cloud import tasks_v2

from app.settings import get_setting, is_local


async def enqueue_analyze_record(payload: dict[str, object], *, name: str) -> None:
    if is_local():
        from app.services.fake_worker import run_fake_analysis

        asyncio.create_task(asyncio.to_thread(run_fake_analysis, payload))
        return

    project = get_setting("GCP_PROJECT") or get_setting("GOOGLE_CLOUD_PROJECT")
    location = get_setting("GCP_REGION", default="asia-northeast3")
    queue = get_setting("TASKS_QUEUE", default="analyze")
    service_account = get_setting("TASKS_SA_EMAIL")
    worker_url = get_setting("WORKER_URL").rstrip("/")
    if not all((project, location, queue, service_account, worker_url)):
        raise RuntimeError("Cloud Tasks configuration is incomplete")

    client = tasks_v2.CloudTasksClient()
    parent = client.queue_path(project, location, queue)
    task_name = client.task_path(project, location, queue, name)
    task = {
        "name": task_name,
        "http_request": {
            "http_method": tasks_v2.HttpMethod.POST,
            "url": f"{worker_url}/tasks/analyze-record",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload).encode("utf-8"),
            "oidc_token": {
                "service_account_email": service_account,
                "audience": worker_url,
            },
        },
    }
    try:
        await asyncio.to_thread(client.create_task, request={"parent": parent, "task": task})
    except AlreadyExists:
        return
