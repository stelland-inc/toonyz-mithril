"""Coverage persistence + single retry in the Story Adaptation attempt loop (#909, epic #906)."""

import pytest

from app.core import story_adaptation_coverage as coverage
from app.workers.handlers.story_adaptation_generation import (
    _coverage_retry_enabled,
    _run_generation_attempts,
)

N_EPISODES = 10


@pytest.fixture(autouse=True)
def _mechanics_thresholds(monkeypatch):
    # 10-episode source: one missing episode is ~10%, so pin the pre-#908 thresholds.
    monkeypatch.setattr(coverage, "HEAD_MAX_RATIO", 0.15)
    monkeypatch.setattr(coverage, "TAIL_MAX_RATIO", 0.15)
    monkeypatch.setattr(coverage, "INTERNAL_GAP_MAX_RATIO", 0.25)


def _episode(n: int) -> str:
    return (
        f"{n}화 시작. 주인공은 {n}번째 아침에 낯선 편지를 받았다. "
        f"편지에는 {n}번 항구에서 만나자는 말만 적혀 있었다. "
        f"그는 {n}시간 동안 고민하다가 결국 길을 나섰다. "
        f"항구에는 {n}척의 배가 정박해 있었고 안개가 짙게 깔려 있었다. "
        f"{n}화 끝, 그는 돌아오지 않았다."
    )


SOURCE = "\n\n".join(_episode(n) for n in range(1, N_EPISODES + 1))


def _excerpt(n: int) -> str:
    return (
        f"주인공은 {n}번째 아침에 낯선 편지를 받았다. "
        f"편지에는 {n}번 항구에서 만나자는 말만 적혀 있었다."
    )


def _result(episodes: range, action: str = "keep") -> dict:
    scenes = [{"sourceExcerpt": _excerpt(n), "adaptationAction": action} for n in episodes]
    return {"adaptedScenes": scenes}


class _Generator:
    """Scripted LLM stand-in: returns the queued results in order and records prompts."""

    def __init__(self, *results: dict):
        self._results = list(results)
        self.prompts: list[str] = []

    async def __call__(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        return self._results[min(len(self.prompts), len(self._results)) - 1]


async def _never_cancelled() -> bool:
    return False


async def _run(generator, *, coverage_retry: bool, threshold: float = 0.0, gate_attempts: int = 2):
    return await _run_generation_attempts(
        generate=generator,
        base_prompt="BASE",
        source_text=SOURCE,
        job_id="job-1",
        share_threshold=threshold,
        gate_max_attempts=gate_attempts,
        coverage_retry=coverage_retry,
        is_cancelled=_never_cancelled,
    )


@pytest.mark.asyncio
async def test_tail_dropped_then_full_retries_once_and_keeps_full():
    tail_dropped = _result(range(1, 9))
    full = _result(range(1, 11))
    gen = _Generator(tail_dropped, full)

    result, report = await _run(gen, coverage_retry=True)

    assert len(gen.prompts) == 2
    assert result is full
    assert report.status == "full"
    assert gen.prompts[0] == "BASE"
    assert gen.prompts[1].startswith("BASE")
    assert "[재각색 피드백]" in gen.prompts[1]


@pytest.mark.asyncio
async def test_retry_flag_off_makes_one_call_and_still_reports_partial():
    gen = _Generator(_result(range(1, 9)), _result(range(1, 11)))

    result, report = await _run(gen, coverage_retry=False)

    assert len(gen.prompts) == 1
    assert report.status == "partial"
    assert report.gaps
    assert result is not None


@pytest.mark.parametrize(
    ("flag", "mode", "expected"),
    [
        (True, "animation", True),
        (True, None, True),  # missing mode defaults to animation, as in the prompt builder
        (True, "", True),
        (True, "trailer", False),  # trailer: report only, never retried
        (False, "animation", False),
        (False, "trailer", False),
    ],
)
def test_coverage_retry_runs_for_animation_mode_only(flag, mode, expected):
    assert _coverage_retry_enabled(flag, mode) is expected


@pytest.mark.asyncio
async def test_trailer_mode_is_report_only():
    # What the handler passes for a trailer job even with the flag on.
    gen = _Generator(_result(range(1, 9)), _result(range(1, 11)))

    _, report = await _run(gen, coverage_retry=_coverage_retry_enabled(True, "trailer"))

    assert len(gen.prompts) == 1
    assert report.status == "partial"


@pytest.mark.asyncio
async def test_still_partial_after_retry_keeps_higher_coverage_attempt():
    worse = _result(range(1, 7))
    better = _result(range(1, 9))
    gen = _Generator(worse, better)

    result, report = await _run(gen, coverage_retry=True)

    assert len(gen.prompts) == 2
    assert result is better
    assert report.status == "partial"


@pytest.mark.asyncio
async def test_retry_that_covers_less_is_discarded():
    first = _result(range(1, 9))
    second = _result(range(1, 6))
    gen = _Generator(first, second)

    result, _ = await _run(gen, coverage_retry=True)

    assert result is first


@pytest.mark.asyncio
async def test_coverage_tie_goes_to_first_attempt():
    first = _result(range(1, 9))
    second = _result(range(1, 9))
    gen = _Generator(first, second)

    result, _ = await _run(gen, coverage_retry=True)

    assert result is first


@pytest.mark.asyncio
async def test_gate_and_coverage_share_one_budget():
    # Gate on and unreachable (share stays 0), coverage never fixed: still max(gate, 2) calls.
    gen = _Generator(_result(range(1, 9)))

    await _run(gen, coverage_retry=True, threshold=0.9, gate_attempts=2)
    assert len(gen.prompts) == 2

    gen = _Generator(_result(range(1, 9)))
    await _run(gen, coverage_retry=True, threshold=0.9, gate_attempts=3)
    assert len(gen.prompts) == 3


@pytest.mark.asyncio
async def test_coverage_feedback_wins_over_share_feedback():
    gen = _Generator(_result(range(1, 9)), _result(range(1, 11)))

    await _run(gen, coverage_retry=True, threshold=0.9, gate_attempts=2)

    # Same marker heading either way; the gap text distinguishes coverage feedback.
    assert "구간" in gen.prompts[1]
    assert "reorder+visualize" not in gen.prompts[1]


@pytest.mark.asyncio
async def test_full_first_pass_makes_one_call_and_reports_full():
    gen = _Generator(_result(range(1, 11)))

    _, report = await _run(gen, coverage_retry=True)

    assert len(gen.prompts) == 1
    assert report.status == "full"


@pytest.mark.asyncio
async def test_gate_only_ranking_is_unchanged_when_retry_off():
    low = _result(range(1, 11), action="keep")
    high = _result(range(1, 9), action="reorder")  # higher share, worse coverage
    gen = _Generator(low, high)

    result, _ = await _run(gen, coverage_retry=False, threshold=0.9, gate_attempts=2)

    assert len(gen.prompts) == 2
    assert result is high


@pytest.mark.asyncio
async def test_cancellation_between_attempts_returns_none():
    gen = _Generator(_result(range(1, 9)), _result(range(1, 11)))
    calls = {"n": 0}

    async def cancel_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    outcome = await _run_generation_attempts(
        generate=gen,
        base_prompt="BASE",
        source_text=SOURCE,
        job_id="job-1",
        share_threshold=0.0,
        gate_max_attempts=2,
        coverage_retry=True,
        is_cancelled=cancel_after_first,
    )

    assert outcome is None
    assert len(gen.prompts) == 1


@pytest.mark.asyncio
async def test_coverage_check_failure_is_fail_open(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        "app.workers.handlers.story_adaptation_generation.evaluate_source_coverage", boom
    )
    gen = _Generator(_result(range(1, 9)))

    result, report = await _run(gen, coverage_retry=True)

    assert result is not None
    assert report is None
    assert len(gen.prompts) == 1
