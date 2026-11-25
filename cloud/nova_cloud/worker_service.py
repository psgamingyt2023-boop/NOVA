"""Persistent process entrypoint for the NOVA Cloud task queue.

Run this as a separate, always-on service beside the API. It only dispatches
registered typed workspace handlers; the current handler creates project
starter files and never runs generated code or arbitrary shell commands.
"""
import logging
import os
import signal
import socket
import threading

from nova_cloud.worker_queue import (
    QueueConflict,
    acknowledge_cancellation,
    claim_next_task,
    finish_task,
    heartbeat_task,
)
from nova_cloud.worker_runtime import execute_claimed_step

logger = logging.getLogger("nova_cloud.worker")


def process_task(worker_id: str, task: dict) -> dict:
    task_id = task["task_id"]
    plan = task["plan"]
    steps = plan["steps"]
    if not isinstance(steps, list) or not steps:
        raise ValueError("Claimed task has no executable typed steps.")

    summaries = []
    for index, step in enumerate(steps, start=1):
        starting_progress = max(0, min(99, int(task.get("progress", 0))))
        before_progress = max(starting_progress, int((index - 1) * 90 / len(steps)))
        heartbeat = heartbeat_task(
            worker_id,
            task_id,
            before_progress,
            f"Preparing approved step {index} of {len(steps)}.",
        )
        if heartbeat["cancellation_requested"]:
            return acknowledge_cancellation(worker_id, task_id)

        result = execute_claimed_step(worker_id, task_id, step["id"])
        if result["cancellation_requested"]:
            return acknowledge_cancellation(worker_id, task_id)

        tool_result = result["result"]
        summaries.append(
            f"{step['tool']}: {tool_result.get('project_name', 'completed')}"
        )
        after_progress = max(starting_progress, int(index * 90 / len(steps)))
        heartbeat = heartbeat_task(
            worker_id,
            task_id,
            after_progress,
            f"Completed approved step {index} of {len(steps)}.",
        )
        if heartbeat["cancellation_requested"]:
            return acknowledge_cancellation(worker_id, task_id)

    summary = "Completed approved workspace steps: " + "; ".join(summaries)
    return finish_task(worker_id, task_id, summary[:1000])


def run_once(worker_id: str) -> bool:
    """Claim and process at most one task; return False when the queue is idle."""
    task = claim_next_task(worker_id, lease_seconds=90)
    if task is None:
        return False
    logger.info("Claimed task %s (attempt %s)", task["task_id"], task["attempt"])
    try:
        result = process_task(worker_id, task)
        logger.info(
            "Task %s reached state %s",
            task["task_id"],
            result.get("state", "unknown"),
        )
    except (QueueConflict, ValueError):
        # Do not falsely mark work complete. The bounded lease/retry policy
        # returns abandoned tasks to the queue or fails them after MAX_ATTEMPTS.
        logger.exception("Task %s stopped before verified completion", task["task_id"])
    except Exception:
        logger.exception("Unexpected worker failure for task %s", task["task_id"])
    return True


def run_forever(worker_id: str, poll_seconds: float = 3.0, stop_event=None):
    if not isinstance(poll_seconds, (int, float)) or not 1 <= poll_seconds <= 60:
        raise ValueError("Worker poll interval must be between 1 and 60 seconds.")
    stop_event = stop_event or threading.Event()
    logger.info("NOVA cloud worker %s started", worker_id)
    while not stop_event.is_set():
        worked = run_once(worker_id)
        if not worked:
            stop_event.wait(poll_seconds)
    logger.info("NOVA cloud worker %s stopped", worker_id)


def main():
    logging.basicConfig(
        level=os.getenv("NOVA_WORKER_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    worker_id = os.getenv("NOVA_WORKER_ID", "").strip()
    if not worker_id:
        worker_id = "nova-worker-" + socket.gethostname()
    worker_id = worker_id[:100]
    try:
        poll_seconds = float(os.getenv("NOVA_WORKER_POLL_SECONDS", "3"))
    except ValueError as error:
        raise SystemExit("NOVA_WORKER_POLL_SECONDS must be a number.") from error

    stop_event = threading.Event()

    def request_stop(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)
    run_forever(worker_id, poll_seconds, stop_event)


if __name__ == "__main__":
    main()
