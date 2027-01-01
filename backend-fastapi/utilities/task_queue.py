"""Queues PDF ingestion: Cloud Tasks when CLOUD_TASKS_QUEUE is set (Cloud Run), Celery otherwise."""

import json
import os


def enqueue_ingestion(document_id: str, task_id: str, domain: str = "sci_2025") -> None:
    """Queue one ingestion job under task_id; raises if the queue rejects it."""
    queue = os.getenv("CLOUD_TASKS_QUEUE")  # projects/<project>/locations/<region>/queues/<name>
    if not queue:
        from celery_app import celery_app

        celery_app.send_task("tasks.process_pdf_ingestion", args=[document_id, domain], task_id=task_id)
        return

    from google.cloud import tasks_v2

    # Cloud Tasks calls this service back at /internal/ingest, signed with the LMS API key.
    tasks_v2.CloudTasksClient().create_task(
        parent=queue,
        task={
            "name": f"{queue}/tasks/{task_id}",
            "dispatch_deadline": {"seconds": 1800},
            "http_request": {
                "http_method": tasks_v2.HttpMethod.POST,
                "url": f"{os.environ['SERVICE_URL'].rstrip('/')}/internal/ingest",
                "headers": {
                    "Content-Type": "application/json",
                    "X-API-Key": os.environ["LMS_INGEST_API_KEY"],
                },
                "body": json.dumps({"document_id": document_id, "domain": domain}).encode(),
            },
        },
    )
