"""Second Taskiq broker, on its own Redis queue, for GPU evaluator jobs (#868, WP2).

The evaluator must not know AWS exists: this is just a `ListQueueBroker` pointed at a
different queue name on the same Redis instance `broker.py` already uses. Scaling the
consumer side (how many GPU containers, which instance type) is an infra concern decided
by whatever starts copies of the worker container — never a code concern here.
"""

from taskiq_redis import RedisAsyncResultBackend, ListQueueBroker

from app.config import get_settings
from app.observability import init_sentry, install_correlation_log_factory

settings = get_settings()

# The GPU worker process never imports app.main, so it needs its own Sentry init —
# same reasoning as broker.py. Tagged `service=gpu-worker` to separate it in Sentry
# from the CPU worker.
install_correlation_log_factory()
init_sentry("gpu-worker")

gpu_broker = ListQueueBroker(
    url=settings.redis_url,
    queue_name="mithril_eval_gpu",
).with_result_backend(
    RedisAsyncResultBackend(
        redis_url=settings.redis_url,
        result_ex_time=3600,
    )
)
