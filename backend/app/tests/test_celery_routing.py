"""A job sent to a queue nobody reads is silently lost (the README warns about it). This checks the wiring, with no services running."""
import pathlib
import re

from app.workers import celery_app as celery_module  # noqa: F401
from app.workers import email_tasks, meeting_tasks, reminder_tasks, task_escalation_tasks, room_tasks, voice_tasks  # noqa: F401  (registers the tasks)
from app.workers.celery_app import celery_app

COMPOSE = pathlib.Path(__file__).resolve().parents[2] / "docker-compose.yml"


def worker_queues() -> set[str]:
    match = re.search(r"celery .* worker .*-Q ([\w,]+)", COMPOSE.read_text())
    assert match, "the worker service in docker-compose.yml has no -Q option"
    return set(match.group(1).split(","))


def test_every_task_is_routed_to_a_queue_the_worker_reads():
    queues = worker_queues()
    names = [n for n in celery_app.tasks if not n.startswith("celery.")]
    assert names, "no application tasks are registered"
    for name in names:
        routed = celery_app.amqp.router.route({}, name)
        queue = routed["queue"].name if routed.get("queue") else celery_app.conf.task_default_queue
        assert queue in queues, f"{name} goes to queue '{queue}' but the worker reads only {sorted(queues)}"


def test_pipeline_and_email_jobs_use_their_own_queues():
    router = celery_app.amqp.router
    assert router.route({}, "meeting.run_pipeline")["queue"].name == "pipeline"
    assert router.route({}, "email.dispatch_task")["queue"].name == "email"
    assert router.route({}, "escalation.scan")["queue"].name == "email"
