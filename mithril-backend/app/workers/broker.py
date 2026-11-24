"""Taskiq broker configuration with Redis."""

import os

from taskiq import TaskiqEvents
from taskiq_redis import RedisAsyncResultBackend, ListQueueBroker

from app.config import get_settings
from app.observability import init_sentry, install_correlation_log_factory
from app.workers.worker_startup import register_state_v2_readers

settings = get_settings()

# The worker process never imports app.main (its lifespan hook never runs for it),
# so it needs its own copy of this fix. See config.py's firestore_emulator_host
# docstring: google-cloud-firestore reads os.environ directly at client-construction
# time, not through Settings. Safe here because every handler constructs its own
# Firestore client lazily on first use, always after this module finishes importing.
if settings.firestore_emulator_host:
    os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firestore_emulator_host

# The worker process never imports app.main, so it needs its own Sentry init —
# without this, every handler exception (i.e. most real failures) goes
# unreported. Tagged `service=worker` in the shared Sentry project.
install_correlation_log_factory()
init_sentry("worker")

# Redis broker for task queue
broker = ListQueueBroker(
    url=settings.redis_url,
    queue_name="mithril_jobs",
).with_result_backend(
    RedisAsyncResultBackend(
        redis_url=settings.redis_url,
        result_ex_time=3600,  # Results expire after 1 hour
    )
)

# RC4 SA-P4 P4-C-1: every worker process registers the RC4 v2 scene-state readers at startup, before it
# fetches a task, when `rc3_state_v2_readers_enabled` is on (off by default: the hook returns at once).
# Worker startup only: the API imports this module to enqueue but never runs it. The sandbox worker
# re-exports this same broker object, so it runs the same hook. (SA-P4 P4-D-4d: the API's own lifespan
# calls the same hook function directly, never through this broker; see app.main.)
broker.add_event_handler(TaskiqEvents.WORKER_STARTUP, register_state_v2_readers)
