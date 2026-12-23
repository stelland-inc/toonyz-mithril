"""RLM PoC P1-9: the RLM source analyzer, behind ``source_analyzer = rlm``.

One request in, one output out, both shaped by ``analyzer.schema.json`` (P1-7). The model's code runs only in the
isolated runner (P1-3, ``runner/docker`` put first on PATH here); the key stays in this process.

- Episodes after the cutoff are cut off before RLM sees anything (T10 is kept by code, not by the prompt).
- Caps: our own meter counts every model call (root and ``llm_query`` sub-calls), tokens with thinking billed as
  output, USD and seconds. Any cap hit gives STOPPED with no candidates, whatever RLM answered (T11).
- Candidates are never written anywhere: quotes are checked by ``rc3_step3_facts`` in P1-10.

Runs in the PoC venv (pinned RLM; its google-genai clashes with the backend's), so the backend calls it as a process:
``python rlm_analyzer.py < request.json > output.json``. ``--fixture T01`` builds the request from the P1-6 fixture.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCHEMA = json.loads((HERE / "analyzer.schema.json").read_text(encoding="utf-8"))
OUTPUT_VALIDATOR = Draft202012Validator({"$defs": SCHEMA["$defs"], **SCHEMA["properties"]["output"]})
INPUT_VALIDATOR = Draft202012Validator({"$defs": SCHEMA["$defs"], **SCHEMA["properties"]["input"]})

MODEL = "gemini-3.8-flash"
PROMPT_VERSION = "rlm-analyzer.v1"  # shared by RAG and RLM; a changed PROMPT needs a new version (P0-3)
# Input and output USD per 1M tokens, as mithril-backend/app/services/credits.py TOKEN_PRICING (its 2027-01-01 rate).
PRICES = {"gemini-3.8-flash": (1.50, 7.50)}

PROMPT = """You are reading a serialized story to answer one question for a story bible. Answer ONLY from the story text.

The context is a JSON list of episodes in story order: [{{"episode": id, "paragraphs": [{{"id": "P0001", "text": ...}}]}}].
Paragraph ids restart at P0001 in every episode. The story is in Korean. Read it with the tools you have, if any.

Question ({question_id}): {question}

Final answer: ONLY a JSON array of facts, each
{{"subject": who or what it is about, "field": what about it (e.g. "alias", "rule", "event_order"),
 "origin": "source" | "suggested" | "unknown",
 "text": {{"ko": the fact in Korean}},
 "evidence": {{"episode": episode id, "paragraph": paragraph id, "quote": exact words copied from that one paragraph}},
 "reveal_episode": episode id where the reader learns it, only if later than where it happens}}
- "source": the story states it. Give text and evidence; the quote must be copied character for character.
- "suggested": you infer it but no paragraph states it. Give text, no evidence.
- "unknown": the story does not say. Give subject and field only.
One fact per piece of evidence; several facts may answer the question.
Use the same subject and field only for statements about the very same thing, even when they disagree; give separate
facts separate fields."""


class Stopped(Exception):
    """A cap was hit."""

    def __init__(self, cap: str):
        super().__init__(cap)
        self.cap = cap


class Meter:
    """Counts every model call of one run, across the proxy's threads, and enforces the budget."""

    def __init__(self, budget: dict[str, Any], model: str):
        self.budget, self.price = budget, PRICES[model]
        self.lock = threading.Lock()
        self.calls = self.tokens_in = self.tokens_out = 0
        self.started = time.monotonic()
        self.stopped_by: str | None = None

    @property
    def usd(self) -> float:
        return (self.tokens_in * self.price[0] + self.tokens_out * self.price[1]) / 1_000_000

    def before_call(self) -> None:
        with self.lock:
            if self.stopped_by is None and time.monotonic() - self.started >= self.budget["max_seconds"]:
                self.stopped_by = "max_seconds"
            if self.stopped_by is None and self.calls >= self.budget["max_model_calls"]:
                self.stopped_by = "max_model_calls"
            if self.stopped_by:
                raise Stopped(self.stopped_by)
            self.calls += 1

    def after_call(self, usage: Any) -> None:
        with self.lock:
            if usage is not None:
                self.tokens_in += usage.prompt_token_count or 0
                self.tokens_out += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
            if self.stopped_by is None and self.usd > self.budget["max_usd"]:
                self.stopped_by = "max_usd"


@contextlib.contextmanager
def metered(meter: Meter):
    """Route every Gemini call of RLM through ``meter``. A reply with no text is asked again (RLM crashes on it); every
    try counts, so the caps end it.

    shortcut: patches the pinned GeminiClient's class for the length of one run, so runs must not overlap in one
    process; a gateway with its own counter (P1-3 README) replaces this if runs go concurrent.
    """
    from rlm.clients.gemini import GeminiClient

    originals = {name: getattr(GeminiClient, name) for name in ("completion", "acompletion", "_track_cost")}

    @functools.wraps(originals["completion"])
    def completion(self, *args, **kwargs):
        while True:
            meter.before_call()
            if text := originals["completion"](self, *args, **kwargs):
                return text

    @functools.wraps(originals["acompletion"])
    async def acompletion(self, *args, **kwargs):
        while True:
            meter.before_call()
            if text := await originals["acompletion"](self, *args, **kwargs):
                return text

    @functools.wraps(originals["_track_cost"])
    def track_cost(self, response, model):
        originals["_track_cost"](self, response, model)
        meter.after_call(getattr(response, "usage_metadata", None))

    GeminiClient.completion, GeminiClient.acompletion, GeminiClient._track_cost = completion, acompletion, track_cost
    try:
        yield meter
    finally:
        for name, fn in originals.items():
            setattr(GeminiClient, name, fn)


def visible_source(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The episodes up to and including the cutoff. A request that breaks the contract is refused (ValueError)."""
    errors = sorted(INPUT_VALIDATOR.iter_errors(request), key=str)
    if errors:
        raise ValueError(f"request does not match analyzer.schema.json: {errors[0].message}")
    names = [e["episode"] for e in request["source"]]
    if len(set(names)) != len(names):
        raise ValueError("an episode appears twice in source")
    for episode in request["source"]:
        ids = [p["id"] for p in episode["paragraphs"]]
        if len(set(ids)) != len(ids):
            raise ValueError(f"paragraph ids repeat in {episode['episode']}")
    cutoff = request["cutoff"]["episode"]
    if cutoff not in names:
        raise ValueError(f"cutoff {cutoff!r} is not an episode of source")
    return request["source"][: names.index(cutoff) + 1]


def parse_candidates(response: str) -> list[dict[str, Any]]:
    """The JSON array in the model's final answer (bare, or in a ```json fence)."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", response, re.DOTALL)
    data = json.loads(fenced.group(1) if fenced else response)
    if isinstance(data, dict) and isinstance(data.get("candidates"), list):
        data = data["candidates"]
    if not isinstance(data, list):
        raise ValueError("final answer is not a JSON array")
    return data


def run_log(meter: Meter, analyzer: str, model: str, fallbacks: list[str], stopped_by: str | None = None, *,
            chunks_retrieved: int = 0, sub_calls: int = 0) -> dict[str, Any]:
    """The run log of both analyzers (P2-4): the same keys for each, 0 for what one does not do."""
    log = {"analyzer": analyzer, "model": model, "prompt_version": PROMPT_VERSION, "tokens_in": meter.tokens_in,
           "tokens_out": meter.tokens_out, "usd": round(meter.usd, 6),
           "seconds": round(time.monotonic() - meter.started, 2), "model_calls": meter.calls,
           "chunks_retrieved": chunks_retrieved, "sub_calls": sub_calls, "fallbacks": fallbacks}
    if stopped_by:
        log["stopped_by"] = stopped_by
        fallbacks.append(f"stopped by {stopped_by}: no candidates, the pipeline goes on as if the analyzer were off")
    return log


def finish(candidates: list[dict[str, Any]], log: dict[str, Any], status: str,
           visible: list[str]) -> dict[str, Any]:
    """The output, checked against the schema. Output that breaks it, or cites an episode past the cutoff, is FAILED."""
    if status != "OK":
        candidates = []
    output = {"status": status, "candidates": candidates, "run_log": log}
    problem = next((f"evidence from {c['evidence'].get('episode')!r}, past the cutoff" for c in candidates
                    if isinstance(c, dict) and isinstance(c.get("evidence"), dict)
                    and c["evidence"].get("episode") not in visible), None)
    if problem is None:
        error = next(iter(sorted(OUTPUT_VALIDATOR.iter_errors(output), key=str)), None)
        problem = error.message if error is not None else None
    if problem:
        log["fallbacks"] = log["fallbacks"] + [f"invalid model output: {problem}"[:300]]
        output = {"status": "FAILED", "candidates": [], "run_log": log}
    return output


def count_subcalls(log_dir: str) -> int:
    """llm_query calls, as RLM logs them (its sub-call hooks fire only for child RLMs, which max_depth=1 never makes)."""
    total = 0
    for path in Path(log_dir).glob("*.jsonl"):
        for line in path.open(encoding="utf-8"):
            entry = json.loads(line)
            if entry.get("type") == "iteration":
                total += sum(len(b["result"].get("rlm_calls") or []) for b in entry.get("code_blocks", []))
    return total


def analyze(request: dict[str, Any], *, model: str = MODEL) -> dict[str, Any]:
    """Run the RLM analyzer on one request; returns the schema's ``output``."""
    from rlm import RLM
    from rlm.logger import RLMLogger
    from rlm.utils.exceptions import BudgetExceededError, TimeoutExceededError, TokenLimitExceededError

    source = visible_source(request)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    # The runner shim must be the docker RLM finds: it adds every isolation flag (P1-3).
    os.environ["PATH"] = f"{HERE / 'runner'}{os.pathsep}{os.environ.get('PATH', '')}"

    budget, question = request["budget"], request["question"]
    meter = Meter(budget, model)
    status, stopped_by, fallbacks, response = "OK", None, [], ""
    # RLM's log holds the whole context on every step: kept in a temp dir, read, and deleted with it.
    with tempfile.TemporaryDirectory(prefix="rlm_analyzer_") as log_dir, metered(meter):
        rlm = RLM(
            backend="gemini", backend_kwargs={"model_name": model, "api_key": key},
            environment="docker", environment_kwargs={"image": "rlm-runner"},
            max_depth=1, max_iterations=budget["max_model_calls"], max_timeout=budget["max_seconds"],
            logger=RLMLogger(log_dir=log_dir),
        )
        try:
            result = rlm.completion(source, root_prompt=PROMPT.format(question_id=question["id"],
                                                                      question=question["text"]))
            response = result.response or ""
        except (Stopped, TimeoutExceededError, BudgetExceededError, TokenLimitExceededError) as exc:
            status = "STOPPED"
            stopped_by = exc.cap if isinstance(exc, Stopped) else (
                "max_seconds" if isinstance(exc, TimeoutExceededError) else "max_usd")
        except Exception as exc:  # anything else: the run failed, with the reason in the log
            status = "FAILED"
            fallbacks.append(f"error: {type(exc).__name__}: {exc}"[:300])
        subcalls = count_subcalls(log_dir)

    if meter.stopped_by:  # a cap hit in a sub-call, or after the last call, still stops the run
        status, stopped_by = "STOPPED", meter.stopped_by
    log = run_log(meter, "rlm", model, fallbacks, stopped_by if status == "STOPPED" else None, sub_calls=subcalls)
    candidates: list[dict[str, Any]] = []
    if status == "OK":
        try:
            candidates = parse_candidates(response)
        except ValueError as exc:  # json.JSONDecodeError is a ValueError
            status = "FAILED"
            log["fallbacks"].append(f"unreadable final answer: {exc}"[:300])
    return finish(candidates, log, status, [e["episode"] for e in source])


FIXTURE = REPO / "mithril-backend" / "tests" / "fixtures" / "rlm_synthetic"
BUDGET = {"max_usd": 2.0, "max_seconds": 600, "max_model_calls": 80}  # P0-4, shared by both analyzers


def fixture_request(test_id: str) -> dict[str, Any]:
    """The request for one test of the P1-6 answer key, split the way Mithril splits an episode."""
    sys.path.insert(0, str(REPO / "mithril-backend"))
    from app.core.rc3_script import PARAGRAPH_SPLIT_LINE, split_paragraphs

    key = json.loads((FIXTURE / "answer_key.json").read_text(encoding="utf-8"))
    test = next(t for t in key["tests"] if t["id"] == test_id)
    source = [{"episode": name, "paragraphs": split_paragraphs((FIXTURE / name / "source.txt").read_text(encoding="utf-8"),
                                                              PARAGRAPH_SPLIT_LINE)} for name in key["episodes"]]
    return {"source": source, "cutoff": {"episode": f"ep{test['cutoff']:02d}"},
            "question": {"id": test["id"], "text": test["question"]}, "budget": dict(BUDGET)}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        req = fixture_request(sys.argv[2])
    elif len(sys.argv) == 1:
        req = json.load(sys.stdin)
    else:
        raise SystemExit("usage: rlm_analyzer.py < request.json | rlm_analyzer.py --fixture T01")
    print(json.dumps(analyze(req), ensure_ascii=False, indent=2))
