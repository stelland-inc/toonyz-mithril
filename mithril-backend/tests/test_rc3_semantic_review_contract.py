"""#1059 step 2 - the semantic review's settings, job type, price and lock key."""

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core import credit_limit, rc3_auto_start
from app.core.rc3_profiles import PROFILES
from app.models.job import JobType
from app.services import rc3_inflight


def test_the_review_has_no_switch_and_its_own_model():
    """Always on since intent/1080-rc3-switches-are-too-many-to-set."""
    s = Settings(_env_file=None)
    assert "rc3_semantic_review_enabled" not in Settings.model_fields
    assert (s.rc3_semantic_review_llm_provider, s.rc3_semantic_review_llm_model) == ("gemini", "gemini-3.8-flash")
    assert all("rc3_semantic_review_enabled" not in switches for switches in PROFILES.values())


def test_the_job_type_is_priced():
    assert JobType.RC3_SEMANTIC_REVIEW.value == "rc3_semantic_review"
    assert credit_limit.estimate_usd("rc3_semantic_review") == 0.10
    assert "rc3_semantic_review" not in credit_limit.UNCHECKED_JOB_TYPES


@pytest.mark.asyncio
async def test_an_unfinished_review_is_held_against_the_balance(monkeypatch):
    async def stream():
        yield SimpleNamespace(id="r1", to_dict=lambda: {"type": "rc3_semantic_review", "status": "generating"})

    class Query:
        def collection(self, *_):
            return self

        def where(self, *_):
            return self

        def stream(self):
            return stream()

    monkeypatch.setattr(rc3_inflight, "get_db", lambda: Query())
    assert await rc3_inflight.committed_usd("u1") == 0.10


def test_the_lock_is_per_run_and_digest():
    key = rc3_auto_start.lock_key("semantic_review", "run-1", "d1")
    assert key == rc3_auto_start.lock_key("semantic_review", "run-1", "d1")
    others = {
        rc3_auto_start.lock_key("semantic_review", "run-1", "d2"),
        rc3_auto_start.lock_key("semantic_review", "run-2", "d1"),
        rc3_auto_start.lock_key("direction", "run-1", "d1"),
    }
    assert key not in others and len(others) == 3
