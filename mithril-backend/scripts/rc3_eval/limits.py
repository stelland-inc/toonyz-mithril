"""Throughput and budget for local eval runs (#1078 S12, L4).

No ``app`` imports, so the arithmetic is testable on its own; the cost of a call is priced by the caller.

- ``AdaptiveLimiter``: how many model calls run at once. Halves on a rate-limit error, adds one after
  ``RECOVER_AFTER`` calls without one, and stays between its floor and ceiling.
- ``Limits.call``: one model call through the limiter, retried up to ``MAX_RETRIES`` times with exponential backoff and
  jitter, on rate-limit and transient errors only. Counts calls, retries and rate-limit errors per experiment.
- ``Budget``: dollars and calls. A run starts only when the running mean per finished run says it would not cross a
  limit, counting the runs still in flight; once one is refused, none start again.

The Gemini provider retries transient errors itself before it gives up; these retries come after that, so a run that
reaches its last retry has had a long quiet spell to recover in.
"""

from __future__ import annotations

import asyncio
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

T = TypeVar("T")

RECOVER_AFTER = 20
MAX_RETRIES = 5
BASE_DELAY_S = 2.0
MAX_DELAY_S = 60.0

RATE_LIMIT = "rate_limit"
TRANSIENT = "transient"

# A reply that failed the schema check was a billed, complete call: asking again is not a retry worth paying for.
SCHEMA_FAILURE = "Reply does not match the schema"

# Status codes as whole numbers, words as whole words, so a JSON path or a quoted reply ("max 500", "quota field")
# isn't taken for a provider error.
_RATE_LIMIT = re.compile(r"\b429\b|resource[_ ]exhausted|rate[ -]?limit|\bquota\b", re.IGNORECASE)
_TRANSIENT = re.compile(
    r"\b50[0234]\b|bad gateway|overloaded|\bunavailable\b|deadline[_ ]exceeded|timed out|timeout"
    r"|internal error|server error|connection reset|connecterror|readerror|remoteprotocolerror",
    re.IGNORECASE,
)


def classify(error: str | None) -> str | None:
    """``rate_limit``, ``transient`` or ``None`` (not worth retrying: a schema failure, a refused prompt, a bug)."""
    if not error or SCHEMA_FAILURE in error:
        return None
    if _RATE_LIMIT.search(error):
        return RATE_LIMIT
    if _TRANSIENT.search(error):
        return TRANSIENT
    return None


class AdaptiveLimiter:
    """A semaphore whose size moves: halved on a rate-limit error, plus one after ``RECOVER_AFTER`` clean calls."""

    def __init__(self, start: int, floor: int = 1, ceiling: int | None = None, recover_after: int = RECOVER_AFTER):
        if start < 1 or floor < 1:
            raise ValueError("start and floor must be at least 1")
        self.floor = floor
        self.ceiling = max(ceiling if ceiling is not None else start, start)
        self.limit = max(floor, min(start, self.ceiling))
        self.recover_after = recover_after
        self.in_use = 0
        self.clean = 0
        self.lowest = self.limit
        self.highest = self.limit
        self._cond = asyncio.Condition()

    async def acquire(self) -> None:
        async with self._cond:
            await self._cond.wait_for(lambda: self.in_use < self.limit)
            self.in_use += 1

    async def release(self) -> None:
        async with self._cond:
            self.in_use -= 1
            self._cond.notify_all()

    async def rate_limited(self) -> None:
        async with self._cond:
            self.limit = max(self.floor, self.limit // 2)
            self.lowest = min(self.lowest, self.limit)
            self.clean = 0

    async def succeeded(self) -> None:
        async with self._cond:
            self.clean += 1
            if self.clean >= self.recover_after:
                self.clean = 0
                if self.limit < self.ceiling:
                    self.limit += 1
                    self.highest = max(self.highest, self.limit)
                    self._cond.notify_all()


def backoff(attempt: int, rng: random.Random | None = None) -> float:
    """Seconds before retry ``attempt`` (from 1): exponential, capped, with full jitter over its upper half."""
    ceiling = min(MAX_DELAY_S, BASE_DELAY_S * (2 ** (attempt - 1)))
    return ceiling / 2 + (rng or random).random() * ceiling / 2


@dataclass
class Limits:
    """Every model call of one experiment goes through ``call``."""

    limiter: AdaptiveLimiter
    max_retries: int = MAX_RETRIES
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep
    rng: random.Random = field(default_factory=random.Random)
    calls: int = 0
    retries: int = 0
    rate_limit_errors: int = 0

    async def call(
        self, fn: Callable[[], Awaitable[T]], error_of: Callable[[T], str | None] = lambda _: None
    ) -> T:
        """``fn()`` under the limiter, retried on rate-limit and transient errors.

        ``fn`` may raise or return a result whose ``error_of`` is the error. After the last retry the last result is
        returned, or the last exception raised, as ``fn`` gave it.
        """
        attempt = 0
        while True:
            await self.limiter.acquire()
            self.calls += 1
            raised: BaseException | None = None
            result: Any = None
            try:
                result = await fn()
                error = error_of(result)
            except Exception as exc:  # noqa: BLE001 - classified below; re-raised when not retried
                raised, error = exc, f"{type(exc).__name__}: {exc}"
            finally:
                await self.limiter.release()
            kind = classify(error)
            if kind == RATE_LIMIT:
                self.rate_limit_errors += 1
                await self.limiter.rate_limited()
            elif error is None:
                await self.limiter.succeeded()
            if kind is None or attempt >= self.max_retries:
                if raised is not None:
                    raise raised
                return result
            attempt += 1
            self.retries += 1
            await self.sleep(backoff(attempt, self.rng))

    def record(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "retries": self.retries,
            "rate_limit_errors": self.rate_limit_errors,
            "concurrency": {
                "final": self.limiter.limit,
                "lowest": self.limiter.lowest,
                "highest": self.limiter.highest,
                "ceiling": self.limiter.ceiling,
            },
        }


@dataclass
class Budget:
    """Dollars and calls for one experiment. ``None`` is no limit.

    ``start_run`` asks whether one more run fits: spent so far, plus the running mean per finished run for each run in
    flight and for the new one. Before any run has finished there is no mean, so only one run is let in at a time until
    the first finishes. Once a run is refused the budget is ``stopped`` and refuses every later one.
    """

    usd: float | None = None
    calls: int | None = None
    spent_usd: float = 0.0
    spent_calls: int = 0
    finished: int = 0
    in_flight: int = 0
    stopped: bool = False
    _run_usd: list[float] = field(default_factory=list)
    _run_calls: list[int] = field(default_factory=list)

    @property
    def limited(self) -> bool:
        return self.usd is not None or self.calls is not None

    def mean_run(self) -> tuple[float, float] | None:
        if not self._run_usd:
            return None
        return sum(self._run_usd) / len(self._run_usd), sum(self._run_calls) / len(self._run_calls)

    def would_exceed(self, runs: int = 1) -> bool:
        """Whether ``runs`` more runs, on top of those in flight, would cross a limit by the running mean."""
        if not self.limited:
            return False
        mean = self.mean_run()
        if mean is None:
            return self.in_flight > 0 or (self.usd is not None and self.usd <= 0) or (
                self.calls is not None and self.calls <= 0
            )
        usd, calls = mean
        ahead = self.in_flight + runs
        if self.usd is not None and self.spent_usd + ahead * usd > self.usd:
            return True
        return self.calls is not None and self.spent_calls + ahead * calls > self.calls

    def start_run(self) -> bool:
        if self.stopped:
            return False
        if self.would_exceed():
            if self.mean_run() is None and self.in_flight > 0:
                return False  # wait for the first run's numbers; not a stop
            self.stopped = True
            return False
        self.in_flight += 1
        return True

    def spend(self, usd: float, calls: int = 1) -> None:
        self.spent_usd += usd
        self.spent_calls += calls

    def finish_run(self, usd: float, calls: int) -> None:
        self.in_flight -= 1
        self.finished += 1
        self._run_usd.append(usd)
        self._run_calls.append(calls)

    def abandon_run(self) -> None:
        """A run that ended without numbers worth averaging (it failed before any call)."""
        self.in_flight -= 1

    def record(self) -> dict[str, Any]:
        mean = self.mean_run()
        return {
            "usd": self.usd,
            "calls": self.calls,
            "spent_usd": round(self.spent_usd, 6),
            "spent_calls": self.spent_calls,
            "runs_finished": self.finished,
            "mean_run_usd": round(mean[0], 6) if mean else None,
            "stopped": self.stopped,
        }
