"""#787: per-provider health metrics via the registry proxy.

Covers the acceptance bar directly:
* forcing one provider to fail moves only that provider's success rate
* retries are counted once, not once per attempt (no internal retry loop
  inside a single wrapped call, and job-level retries are legitimately
  separate attempts)
* polling providers report submit-to-complete latency separately from
  per-call request latency
"""

from unittest.mock import AsyncMock, patch

import pytest

from app.core.errors import VideoJobError
from app.models.provider import VideoStatusResult, VideoSubmitResult
from app.observability import bind_job_context, job_context_var
from app.services import provider_metrics
from app.services.provider_metrics import ProviderMetricsProxy


class FakeRedis:
    """In-memory stand-in for the redis.asyncio calls provider_metrics makes."""

    def __init__(self):
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}

    def pipeline(self, transaction=False):
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis: FakeRedis):
        self._redis = redis
        self._ops = []

    def hgetall(self, key):
        self._ops.append(("hgetall", key))
        return self

    def lrange(self, key, start, end):
        self._ops.append(("lrange", key))
        return self

    def hincrby(self, key, field, amount):
        self._redis.hashes.setdefault(key, {})
        self._redis.hashes[key][field] = str(
            int(self._redis.hashes[key].get(field, 0)) + amount
        )
        return self

    def lpush(self, key, value):
        self._redis.lists.setdefault(key, [])
        self._redis.lists[key].insert(0, str(value))
        return self

    def ltrim(self, key, lo, hi):
        return self

    def expire(self, key, seconds):
        return self

    async def execute(self):
        results = []
        for kind, key in self._ops:
            if kind == "hgetall":
                results.append(self._redis.hashes.get(key, {}))
            elif kind == "lrange":
                results.append(self._redis.lists.get(key, []))
        self._ops = []
        return results


class StubProvider:
    """Minimal VideoProvider stand-in — only what the proxy touches."""

    def __init__(self, provider_id: str):
        self.id = provider_id
        self.submit_result: VideoSubmitResult | None = None
        self.submit_error: Exception | None = None
        self.status_results: list[VideoStatusResult] = []
        self.status_error: Exception | None = None
        self.download_bytes: bytes | None = None
        self.download_error: Exception | None = None

    async def submit_job(self, request, api_key):
        if self.submit_error:
            raise self.submit_error
        return self.submit_result

    async def check_status(self, job_id, api_key):
        if self.status_error:
            raise self.status_error
        return self.status_results.pop(0)

    async def download_video(self, job_id, api_key):
        if self.download_error:
            raise self.download_error
        return self.download_bytes


@pytest.fixture(autouse=True)
def _reset_job_context():
    token = job_context_var.set(None)
    yield
    job_context_var.reset(token)


@pytest.fixture(autouse=True)
def _fake_redis():
    fake = FakeRedis()
    with patch.object(provider_metrics, "_get_redis", return_value=fake):
        yield fake


@pytest.mark.asyncio
async def test_full_attempt_success_records_submit_and_completion(sample_job_document):
    bind_job_context(sample_job_document)

    stub = StubProvider("sora")
    stub.submit_result = VideoSubmitResult(job_id="prov-1")
    stub.status_results = [VideoStatusResult(job_id="prov-1", status="completed")]
    stub.download_bytes = b"video"

    proxy = ProviderMetricsProxy(stub)
    await proxy.submit_job(object(), "key")
    await proxy.check_status("prov-1", "key")
    await proxy.download_video("prov-1", "key")

    result = await provider_metrics.get_provider_metrics(60)
    sora = result["sora"]
    assert sora["submit_count"] == 1
    assert sora["success_count"] == 1
    assert sora["failure_count"] == 0
    assert sora["success_rate"] == 1.0
    assert sora["submit_to_complete_p50_seconds"] is not None
    assert sora["calls"]["submit"]["success"] == 1
    assert sora["calls"]["poll"]["success"] == 1
    assert sora["calls"]["download"]["success"] == 1


@pytest.mark.asyncio
async def test_submit_failure_moves_only_that_providers_success_rate(sample_job_document):
    bind_job_context(sample_job_document)

    failing = StubProvider("wan")
    failing.submit_error = VideoJobError.provider_error("boom")
    proxy = ProviderMetricsProxy(failing)

    with pytest.raises(VideoJobError):
        await proxy.submit_job(object(), "key")

    healthy = StubProvider("veo3")
    healthy.submit_result = VideoSubmitResult(job_id="prov-2")
    healthy.status_results = [VideoStatusResult(job_id="prov-2", status="completed")]
    healthy.download_bytes = b"video"
    healthy_proxy = ProviderMetricsProxy(healthy)
    await healthy_proxy.submit_job(object(), "key")
    await healthy_proxy.check_status("prov-2", "key")
    await healthy_proxy.download_video("prov-2", "key")

    result = await provider_metrics.get_provider_metrics(60)
    assert result["wan"]["success_rate"] == 0.0
    assert result["wan"]["errors"] == {"provider_error": 1}
    assert result["veo3"]["success_rate"] == 1.0  # untouched by wan's failure


@pytest.mark.asyncio
async def test_check_status_failed_records_one_failed_attempt_not_per_poll(sample_job_document):
    """Two non-terminal polls followed by one terminal 'failed' status must
    record exactly one attempt failure — polling ticks are not attempts."""
    bind_job_context(sample_job_document)

    stub = StubProvider("seedance")
    stub.submit_result = VideoSubmitResult(job_id="prov-3")
    stub.status_results = [
        VideoStatusResult(job_id="prov-3", status="running"),
        VideoStatusResult(job_id="prov-3", status="running"),
        VideoStatusResult(job_id="prov-3", status="failed", error="provider blew up"),
    ]
    proxy = ProviderMetricsProxy(stub)

    await proxy.submit_job(object(), "key")
    await proxy.check_status("prov-3", "key")  # running
    await proxy.check_status("prov-3", "key")  # running
    await proxy.check_status("prov-3", "key")  # failed

    result = await provider_metrics.get_provider_metrics(60)
    seedance = result["seedance"]
    assert seedance["submit_count"] == 1  # one attempt, not one per poll
    assert seedance["failure_count"] == 1
    assert seedance["calls"]["poll"]["count"] == 3  # every poll still gets a call record


@pytest.mark.asyncio
async def test_job_level_retry_counts_as_a_second_attempt(sample_job_document):
    """A job-level retry is a brand-new task calling submit_job again — a
    distinct wire request, correctly counted as its own attempt (not
    suppressed as a 'retry')."""
    bind_job_context(sample_job_document)

    stub = StubProvider("xai_video")
    stub.submit_error = VideoJobError.rate_limit("try later")
    proxy = ProviderMetricsProxy(stub)
    with pytest.raises(VideoJobError):
        await proxy.submit_job(object(), "key")

    # Simulate the retry: a fresh task, fresh job context, second submit succeeds.
    job_context_var.set(None)
    bind_job_context(sample_job_document)
    stub.submit_error = None
    stub.submit_result = VideoSubmitResult(job_id="prov-4")
    stub.status_results = [VideoStatusResult(job_id="prov-4", status="completed")]
    stub.download_bytes = b"video"
    await proxy.submit_job(object(), "key")
    await proxy.check_status("prov-4", "key")
    await proxy.download_video("prov-4", "key")

    result = await provider_metrics.get_provider_metrics(60)
    xai = result["xai_video"]
    assert xai["submit_count"] == 2  # both attempts counted
    assert xai["success_count"] == 1
    assert xai["failure_count"] == 1


@pytest.mark.asyncio
async def test_download_failure_not_attributed_to_attempt_outcome(sample_job_document):
    """The provider already reported 'completed' by the time download runs —
    a download failure is our infrastructure, not the provider's success."""
    bind_job_context(sample_job_document)

    stub = StubProvider("gemini")
    stub.submit_result = VideoSubmitResult(job_id="prov-5")
    stub.status_results = [VideoStatusResult(job_id="prov-5", status="completed")]
    stub.download_error = VideoJobError.provider_error("s3 hiccup")
    proxy = ProviderMetricsProxy(stub)

    await proxy.submit_job(object(), "key")
    await proxy.check_status("prov-5", "key")
    with pytest.raises(VideoJobError):
        await proxy.download_video("prov-5", "key")

    result = await provider_metrics.get_provider_metrics(60)
    gemini = result["gemini"]
    assert gemini["success_count"] == 1  # attempt already resolved as success at check_status
    assert gemini["failure_count"] == 0
    assert gemini["calls"]["download"]["failure"] == 1  # but the call itself is recorded as failed


@pytest.mark.asyncio
async def test_getattr_delegates_to_inner_provider():
    stub = StubProvider("sora")
    stub.model_name = "sora-2"
    proxy = ProviderMetricsProxy(stub)
    assert proxy.model_name == "sora-2"
