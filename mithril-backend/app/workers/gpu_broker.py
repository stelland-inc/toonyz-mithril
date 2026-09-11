"""GPU evaluator brokers, on their own Redis queues (#868, WP2; residency split #868 amendment).

The evaluator must not know AWS exists: these are just `ListQueueBroker`s pointed at
queue names on `settings.gpu_eval_redis_url` (falls back to the same Redis `broker.py`
uses — the single-box local `docker compose` path). Scaling the consumer side (how many
GPU containers, which instance type, which queue each one pins to) is an infra concern
decided by whatever starts copies of the worker container — never a code concern here.

Two brokers, not one: a 32B-class VLM checkpoint can't be loaded/unloaded per job, so a
heavy VLM evaluator and a small identity/appearance evaluator must never share a consumer
(#868 amendment, one 4-GPU box). `gpu_broker_vlm` is GPU 0-2's queue, `gpu_broker_light`
is GPU 3's — see `docker-compose.gpu.yml` for the actual pinning via `CUDA_VISIBLE_DEVICES`.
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

_gpu_redis_url = settings.gpu_eval_redis_url or settings.redis_url


def _make_broker(queue_name: str) -> ListQueueBroker:
    return ListQueueBroker(
        url=_gpu_redis_url,
        queue_name=queue_name,
    ).with_result_backend(
        RedisAsyncResultBackend(
            redis_url=_gpu_redis_url,
            result_ex_time=3600,
        )
    )


gpu_broker_vlm = _make_broker(settings.gpu_eval_queue_vlm)
gpu_broker_light = _make_broker(settings.gpu_eval_queue_light)

# Back-compat alias: everything written against #868 WP2 before the residency split
# (gpu_eval_jobs.py's docstring, existing tests) refers to a single `gpu_broker`. The
# VLM queue is the default residency (see `EVALUATOR_QUEUE` in
# `handlers/gpu_eval_generation.py`) so this alias keeps meaning "the queue you get if
# you don't ask for a specific residency."
gpu_broker = gpu_broker_vlm
