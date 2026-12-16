"""Run RC3 eval cases locally, from the worker's own code (#1078 S9-S12, L1-L5).

    python -m scripts.rc3_eval.run --local [--profile NAME | --switches-from RUN_DIR] [--candidate NAME] [--no-cache]
    python -m scripts.rc3_eval.local cache clear

The script step is ``app.core.rc3_script_step`` (``prepare``, ``understand``, ``adapt``), the code the worker runs.
Only the I/O around it is the eval's: the inputs come from the case files, the model is called on the eval's own
Gemini key (``RC3_EVAL_GEMINI_API_KEY``) through ``rc3_calls.ask_stage``, and the "run doc" is kept in memory, in
the shape the worker writes, so ``score.py`` and ``report.py`` read it as they read a sandbox run. No sandbox project,
priming, Firestore write or polling. 07 doesn't run.

Where local differs from a sandbox job, by design:

- The fidelity contract is the case's, cleaned and stamped as the sandbox's ``PUT /rc3-fidelity`` would store it, and
  applied directly (there is no run to stamp it against offline).
- Later chapters take ``previous_state`` and ``series_canon`` from ``context/inputs.json`` (#1076 S3), the 01
  request's own values, instead of the reads the handler makes. Without that file both are empty, as for chapter 1.
- No place remap inputs: eval projects have no sheets (#1076), so the remap does nothing there either.

The 01 cache (S10) keeps 01 replies per machine under ``.rc3_eval/cache/01/``. Its key hashes the exact 01 request
(the rendered system text, template ID and version, provider, model and the user payload, which holds the brief after
the voice-over override, the source bundle cut by ``line_paragraphs`` and tagged by ``span_tagging``, the glossary,
``previous_state`` and the canon rows) together with the case digest and S10's three switches (``line_paragraphs``,
``span_tagging``, ``series_assets``). So it covers everything the spec's key lists, and misses on any change that would
change the request. Only replies that are not blocked are kept.

``run_local`` is the in-process API the optimizer (#1079) calls: templates are arguments, never registered, locked or
written.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts._sandbox import BACKEND_ROOT, EVAL_KEY_ENV
from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits

STATE_DIR = BACKEND_ROOT / ".rc3_eval"
CACHE_DIR = STATE_DIR / "cache" / "01"
CACHE_SCHEMA = 1
CACHE_SWITCHES = ("line_paragraphs", "span_tagging", "series_assets")
DEFAULT_CONCURRENCY = 8
FIDELITY_SETTING = "rc3_fidelity_contract_enabled"
LOCAL = "local"


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# --- what a case runs with ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """A later chapter's context (#1076 S3): the 01 request's ``previous_state`` and ``series_canon``."""

    previous_state: dict[str, Any] | None = None
    series_canon: list[dict[str, Any]] = field(default_factory=list)
    digest: str = ""


def load_context(case: Any) -> Context:
    """``context/inputs.json`` of the case, if it has one. Its values sit at the top level or under ``user``."""
    path = Path(case.directory or ".") / "context" / "inputs.json"
    if not path.is_file():
        return Context()
    raw = json.loads(path.read_text(encoding="utf-8")) or {}
    values = raw.get("user") if isinstance(raw.get("user"), dict) else raw
    return Context(
        previous_state=values.get("previous_state") or None,
        series_canon=list(values.get("series_canon") or []),
        digest=hashlib.sha256(path.read_bytes()).hexdigest(),
    )


def contract_for(case: Any) -> dict[str, Any]:
    """The case's contract as the sandbox stores it after priming: cleaned against the case's paragraphs and stamped
    with the story of its text (no source revision, as an eval run has none)."""
    from app.core import rc3_fidelity
    from scripts.rc3_eval.sandbox_client import EDITOR_NAME, contract_payload

    contract = rc3_fidelity.clean_contract(contract_payload(case), {p["id"] for p in case.paragraphs})
    story = rc3_fidelity.run_story({"source": {}}, case.source_text)
    return {
        **contract,
        **rc3_fidelity.stamp(story),
        "version": 1,
        "partIndex": 0,
        "updatedBy": {"id": None, "name": EDITOR_NAME},
    }


@dataclass(frozen=True)
class Templates:
    """The 01 and 02 templates a run uses.

    Each of ``story`` and ``script`` is ``None`` (the registry's, picked as the handler picks: the canon variant when the
    run has canon rows, the must-have variant of 02 when its contract has points), a ``PromptTemplate``, or ``{canon: PromptTemplate}`` (as the optimizer's ``to_templates``
    gives). ``candidate`` names a registered #1077 candidate for 02, as ``--candidate`` does on sandbox.
    """

    story: Any = None
    script: Any = None
    candidate: str | None = None

    def pick(self, canon: bool, must_have: bool = False) -> tuple[Any, Any, dict[str, Any] | None]:
        """``(01 template, 02 template, the run doc's candidate field or None)``."""
        from app.prompts.rc3_templates import (
            ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
            ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
            adaptation_script_template,
        )

        def one(value: Any) -> Any:
            return value.get(canon) if isinstance(value, Mapping) else value

        story = one(self.story) or (
            ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT if canon else ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT
        )
        candidate: dict[str, Any] | None = None
        if self.script is not None:
            script = one(self.script)
            if script is None:
                raise ValueError(f"no 02 template given for canon={canon}")
        elif self.candidate:
            from app.prompts.rc3_candidates import CANDIDATES, candidate_template

            if self.candidate not in CANDIDATES:
                raise ValueError(f"No candidate named {self.candidate!r} is registered.")
            script = candidate_template(self.candidate, canon)
            candidate = {"name": self.candidate, "version": CANDIDATES[self.candidate].version}
        else:
            script = adaptation_script_template(canon, must_have)
        return story, script, candidate


@dataclass(frozen=True)
class CaseSetup:
    """The switches a case runs with, and where they came from (a profile, or a sandbox run's ``envConfig``)."""

    switches: Any  # ScriptSwitches
    fidelity_contract: bool = True
    source: str = ""
    model: str | None = None  # the script model of the reference sandbox run, when there is one


def inputs_for(
    case: Any, setup: CaseSetup, templates: Templates, provider_id: str, model: str, context: Context | None = None
) -> tuple[Any, dict[str, Any] | None]:
    """``(ScriptInputs, candidate field)`` for one case, as the handler would build them for its sandbox job."""
    from app.core import rc3_fidelity
    from app.core.rc3_script_step import ScriptInputs

    context = context if context is not None else load_context(case)
    canon = context.series_canon
    contract = contract_for(case) if setup.fidelity_contract else None
    story, script, candidate = templates.pick(bool(canon), rc3_fidelity.has_must_have_points(contract))
    inputs = ScriptInputs(
        text=case.source_text,
        s3_key=None,
        brief=case.full_brief(),
        glossary=case.glossary,
        fidelity_contract=contract,
        fidelity_skipped=None,
        canon=canon,
        previous_state=context.previous_state,
        place=None,
        story_template=story,
        script_template=script,
        provider_id=provider_id,
        model=model,
        switches=setup.switches,
    )
    return inputs, candidate


# --- the 01 cache (S10) ---------------------------------------------------------------------------------------------


@dataclass
class Cache:
    directory: Path = CACHE_DIR
    read: bool = True
    write: bool = True

    def key(self, case_digest: str, template: Any, provider_id: str, model: str, payload: dict[str, Any],
            switches: Any) -> str:
        return _sha({
            "schema": CACHE_SCHEMA,
            "case_digest": case_digest,
            "template": {"id": template.id, "version": template.version, "system": _sha(template.render())},
            "provider": provider_id,
            "model": model,
            # S10's switches, named even where the payload already shows them.
            "switches": {name: getattr(switches, name) for name in CACHE_SWITCHES},
            "payload": payload,
        })

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.read:
            return None
        path = self.directory / f"{key}.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, key: str, entry: dict[str, Any]) -> None:
        if not self.write:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f".{key}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps(entry, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
        tmp.replace(self.directory / f"{key}.json")

    def clear(self) -> int:
        if not self.directory.is_dir():
            return 0
        removed = 0
        for path in self.directory.glob("*.json"):
            path.unlink()
            removed += 1
        return removed


# --- the eval's ask -------------------------------------------------------------------------------------------------


def price(model: str, usage: dict[str, int] | None) -> float:
    from app.services.credits import get_text_cost

    if not usage:
        return 0.0
    return get_text_cost(model, usage.get("inputTokens", 0), usage.get("outputTokens", 0),
                         usage.get("thinkingTokens", 0))


@dataclass
class Env:
    """What every run of one experiment shares."""

    provider: Any
    api_key: str
    model: str
    judge_model: str
    limits: Limits
    budget: Budget
    cache: Cache
    provider_id: str = "gemini"
    price: Callable[[str, dict[str, int] | None], float] = price


class RunAsk:
    """The ``ask`` of one local run: ``ask_stage`` on the eval key, through the limits; each call kept in memory
    (``calls``, as the run doc's ``calls[]``); ``RunStoppedError`` on failure, as the worker's ``call_stage`` raises.
    The 01 call is read from and written to the cache."""

    def __init__(self, env: Env, case_digest: str):
        self.env = env
        self.case_digest = case_digest
        self.calls: list[dict[str, Any]] = []
        self.cached_01: bool | None = None  # None: 01 never asked
        self.switches: Any = None

    async def __call__(self, template: Any, stage: str, schema_name: str, file_name: str,
                       payload: dict[str, Any]) -> dict[str, Any]:
        from app.core.rc3_script_step import STORY_STAGE
        from app.workers.handlers.rc3_calls import RunStoppedError, ask_stage

        env = self.env
        key = None
        if stage == STORY_STAGE[0]:
            key = env.cache.key(self.case_digest, template, env.provider_id, env.model, payload, self.switches)
            hit = env.cache.get(key)
            self.cached_01 = hit is not None
            if hit is not None:
                self.calls.append({
                    "stage": stage, "fileName": file_name, "promptId": template.id,
                    "promptVersion": template.version, "model": env.model, "usage": None, "latencyMs": 0,
                    "costUsd": 0.0, "status": "ok", "cached": True,
                })
                return hit["reply"]

        call = await env.limits.call(
            lambda: ask_stage(
                provider=env.provider, provider_id=env.provider_id, model=env.model, api_key=env.api_key,
                template=template, stage=stage, schema_name=schema_name, payload=payload,
            ),
            lambda c: c.error,
        )
        cost = env.price(env.model, call.usage) if call.usage else 0.0
        env.budget.spend(cost)
        self.calls.append({
            "stage": stage, "fileName": file_name, "promptId": template.id, "promptVersion": template.version,
            "model": env.model, "usage": call.usage, "latencyMs": call.latency_ms, "costUsd": cost,
            "status": "failed" if call.error else "ok", **({"error": call.error} if call.error else {}),
        })
        if call.error:
            raise RunStoppedError(call.error)
        if key is not None and call.reply.get("status") != "blocked":
            env.cache.put(key, {
                "key": key, "created_at": datetime.now(UTC).isoformat(), "case_digest": self.case_digest,
                "template": {"id": template.id, "version": template.version}, "model": env.model,
                "usage": call.usage, "reply": call.reply,
            })
        return call.reply


def judge(env: Env, spent: list[float]) -> Callable[..., Any]:
    """The judge's Gemini call for ``score.score_run``: on the eval key, through the limits, its cost counted."""
    from scripts.rc3_eval import score

    async def gemini(model: str, prompt: str, schema: dict[str, Any], stage: str, version: str) -> dict[str, Any]:
        reply, usage = await env.limits.call(
            lambda: score.judge_call(model, prompt, schema, stage, version, api_key=env.api_key)
        )
        usage_dict = {
            "inputTokens": usage.input_tokens, "outputTokens": usage.output_tokens,
            "thinkingTokens": getattr(usage, "thinking_tokens", 0),
        } if usage is not None else None
        cost = env.price(model, usage_dict)
        env.budget.spend(cost)
        spent.append(cost)
        return reply

    return gemini


# --- one run --------------------------------------------------------------------------------------------------------


def apply_fields(doc: dict[str, Any], fields: dict[str, Any]) -> None:
    """An ``update_run`` on the in-memory doc: dotted keys (``source.s3Key``) set nested fields, as Firestore does."""
    for key, value in fields.items():
        parts = key.split(".")
        target = doc
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value


def _blocked_reason(issues: Any, label: str) -> str:
    return f"blocked: {label} issues: {issues}"


async def run_doc(case: Any, setup: CaseSetup, templates: Templates, env: Env,
                  context: Context | None = None) -> tuple[dict[str, Any], RunAsk]:
    """The step's three functions on one case. Returns the in-memory run doc and the run's ``ask`` (its calls)."""
    from app.core import rc3_script_step
    from app.workers.handlers.rc3_calls import RunStoppedError
    from scripts.rc3_eval.case import case_digest

    inputs, candidate = inputs_for(case, setup, templates, env.provider_id, env.model, context)
    ask = RunAsk(env, case_digest(case.directory))
    ask.switches = setup.switches
    prepared = rc3_script_step.prepare(inputs)
    doc: dict[str, Any] = {"status": "running"}
    if inputs.canon:
        apply_fields(doc, {"seriesCanon": {"characters": len(inputs.canon), "ids": [r["id"] for r in inputs.canon]}})
    apply_fields(doc, {
        "model": {"provider": env.provider_id, "model": env.model},
        **prepared.brief_fields,
        **({"candidate": candidate} if candidate else {}),
        **prepared.fields,
    })
    try:
        understood = await rc3_script_step.understand(inputs, prepared, ask)
        apply_fields(doc, understood.fields)
        if not understood.blocked:
            apply_fields(doc, understood.remap_fields)
            adapted = await rc3_script_step.adapt(inputs, prepared, understood, ask)
            apply_fields(doc, adapted.fields)
    except RunStoppedError as stop:
        apply_fields(doc, {"status": "failed", "error": {"stage": None, "message": str(stop)}})
    doc["calls"] = ask.calls
    return doc, ask


async def run_one(case: Any, repeat: int, setup: CaseSetup, templates: Templates, env: Env,
                  out_dir: Path | None = None, say: Callable[[str], None] = _say) -> dict[str, Any]:
    """One local run, scored: a record in the shape ``run.py`` writes for a sandbox run, plus the local fields."""
    from app.core.rc3_script import entity_names
    from scripts.rc3_eval import score
    from scripts.rc3_eval.case import case_digest
    from scripts.rc3_eval.run import run_inputs
    from scripts.rc3_eval.sandbox_client import input_mismatch

    started = time.monotonic()
    run_id = f"local-{uuid.uuid4().hex[:12]}"
    record: dict[str, Any] = {
        "case_id": case.case_id, "genre": case.genre, "draft": case.draft, "repeat": repeat,
        "project_id": None, "run_id": run_id, "status": "failed", "reason": None,
        "case_digest": case_digest(case.directory), "mode": LOCAL,
        "switches": asdict(setup.switches), "fidelity_contract": setup.fidelity_contract,
        "switches_from": setup.source,
    }
    judge_spent: list[float] = []

    def finish(run_ask: RunAsk | None) -> dict[str, Any]:
        calls = run_ask.calls if run_ask else []
        record["cached_01"] = run_ask.cached_01 if run_ask else None
        record["calls"] = sum(1 for c in calls if not c.get("cached")) + len(judge_spent)
        record["cost_usd"] = round(sum(c["costUsd"] for c in calls) + sum(judge_spent), 6)
        record["time_s"] = round(time.monotonic() - started, 2)
        return record

    try:
        run, ask = await run_doc(case, setup, templates, env)
    except Exception as err:  # noqa: BLE001 - one bad run must not stop the others; it is reported, not scored
        record["reason"] = f"{type(err).__name__}: {err}"
        say(f"  {case.case_id} #{repeat}: failed ({record['reason']})")
        return finish(None)

    record["inputs"] = run_inputs(run)
    record["inputs"]["templates"] = {
        c["stage"]: {"id": c["promptId"], "version": c["promptVersion"]} for c in run["calls"]
    }
    status = run.get("status")
    if status != "ready":
        if status == "blocked":
            issues = run.get("scriptIssues") if "scriptIssues" in run else run.get("storyIssues")
            record["reason"] = _blocked_reason(issues, "script" if "scriptIssues" in run else "story")
        else:
            record["reason"] = f"failed: {(run.get('error') or {}).get('message') or status}"
        say(f"  {case.case_id} #{repeat}: failed ({record['reason'][:200]})")
        return finish(ask)

    record["script_digest"] = (run.get("views") or {}).get("scriptDigest")
    record["entity_names"] = entity_names(run.get("storyPack") or {})  # #1079 G2 reads variant names from here
    differs = input_mismatch(case, run, templates.candidate)
    if differs:
        record["status"], record["reason"] = "input_mismatch", ", ".join(differs)
        say(f"  {case.case_id} #{repeat}: input_mismatch ({record['reason']})")
        return finish(ask)
    if out_dir is not None:
        beats_file = out_dir / "beats" / f"{case.case_id}-{repeat}.txt"
        beats_file.parent.mkdir(parents=True, exist_ok=True)
        beats_file.write_text("\n".join(score.beat_lines(run)) + "\n", encoding="utf-8")
    try:
        record["scores"] = await score.score_run(case, run, env.judge_model, judge(env, judge_spent))
    except Exception as err:  # noqa: BLE001 - a judge call that fails leaves the run unscored, not zero
        record["status"], record["reason"] = "score_error", f"{type(err).__name__}: {err}"
        say(f"  {case.case_id} #{repeat}: score_error ({record['reason']})")
        return finish(ask)
    record["status"] = "scored"
    finish(ask)
    say(f"  {case.case_id} #{repeat}: scored (questions {record['scores']['questions']['score']:.2f}"
        f"{', 01 cached' if record['cached_01'] else ''}, ${record['cost_usd']:.3f}, {record['time_s']:.0f}s)")
    return record


# --- many runs ------------------------------------------------------------------------------------------------------


def cached_label(runs: list[dict[str, Any]]) -> str:
    """``all``, ``none`` or ``some``: whether the runs that reached 01 used a cached reply."""
    seen = {r["cached_01"] for r in runs if r.get("cached_01") is not None}
    if seen == {True}:
        return "all"
    if seen <= {False}:
        return "none"
    return "some"


async def run_local(
    cases: list[Any],
    templates: Templates | None = None,
    switches: Any = None,
    repeats: int = 1,
    budget: Budget | None = None,
    cache: bool = True,
    *,
    model: str,
    judge_model: str | None = None,
    api_key: str | None = None,
    provider: Any = None,
    concurrency: int = DEFAULT_CONCURRENCY,
    max_concurrency: int | None = None,
    limits: Limits | None = None,
    cache_dir: Path = CACHE_DIR,
    out_dir: Path | None = None,
    say: Callable[[str], None] = _say,
    price_fn: Callable[[str, dict[str, int] | None], float] = price,
) -> dict[str, Any]:
    """Run ``cases`` × ``repeats`` locally and score them (L5). The same code path as ``run.py --local``.

    ``switches`` is a ``CaseSetup``, a ``ScriptSwitches`` (fidelity contract on), or ``{case_id: CaseSetup}``.
    ``templates`` are used as given and never registered, locked or written. ``budget`` stops new runs when the next
    would cross it; finished runs are returned either way. ``cache=False`` skips cache reads (replies are still
    stored). Returns ``{runs, not_started, limits, budget, cached_01, time_s, cost_usd, started_at, finished_at}``.
    """
    from app.core.rc3_switches import ScriptSwitches

    templates = templates or Templates()
    api_key = api_key if api_key is not None else os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise ValueError(f"{EVAL_KEY_ENV} is not set; local runs only call Gemini on the eval's own key")
    if provider is None:
        from app.providers.llm import get_llm_provider

        provider = get_llm_provider("gemini")
    setups: dict[str, CaseSetup] = {}
    for case in cases:
        value = switches.get(case.case_id) if isinstance(switches, Mapping) else switches
        if isinstance(value, ScriptSwitches):
            value = CaseSetup(switches=value, source="given")
        if not isinstance(value, CaseSetup):
            raise ValueError(f"no switches for case {case.case_id!r}")
        setups[case.case_id] = value
    limits = limits or Limits(AdaptiveLimiter(concurrency, ceiling=max_concurrency or concurrency * 2))
    budget = budget or Budget()
    env = Env(provider=provider, api_key=api_key, model=model, judge_model=judge_model or model, limits=limits,
              budget=budget, cache=Cache(cache_dir, read=cache), price=price_fn)

    # Repeat-major, so a budget stop leaves every case with about as many runs as the others.
    queue = [(case, n) for n in range(1, repeats + 1) for case in cases]
    runs: list[dict[str, Any]] = []
    not_started: list[dict[str, Any]] = []
    gate = asyncio.Condition()
    started_at = datetime.now(UTC)
    clock = time.monotonic()

    async def worker() -> None:
        while True:
            async with gate:
                while True:
                    if not queue:  # also after a wait: another worker may have taken the last run
                        return
                    if budget.start_run():
                        break
                    if budget.stopped:
                        not_started.extend({"case_id": c.case_id, "repeat": n} for c, n in queue)
                        queue.clear()
                        return
                    await gate.wait()  # the first run's numbers are not in yet
                case, n = queue.pop(0)
            record: dict[str, Any] | None = None
            try:
                record = await run_one(case, n, setups[case.case_id], templates, env, out_dir, say)
            finally:
                async with gate:
                    if record is not None and record.get("calls"):
                        budget.finish_run(record["cost_usd"], record["calls"])
                    else:
                        budget.abandon_run()
                    gate.notify_all()
            if record is not None:
                runs.append(record)

    workers = max(1, limits.limiter.ceiling)
    await asyncio.gather(*(worker() for _ in range(min(workers, len(queue)) or 1)))
    runs.sort(key=lambda r: ([c.case_id for c in cases].index(r["case_id"]), r["repeat"]))
    if not_started:
        say(f"stopped by budget: {len(runs)} run(s) finished, {len(not_started)} not started")
    return {
        "runs": runs,
        "not_started": not_started,
        "limits": limits.record(),
        "budget": budget.record(),
        "cached_01": cached_label(runs),
        "time_s": round(time.monotonic() - clock, 2),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in runs), 6),
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
    }


# --- the switches a case runs with (S9) -----------------------------------------------------------------------------

def env_config_switches(env_config: dict[str, Any] | None) -> dict[str, Any] | None:
    """The part of a run's ``envConfig`` a local run needs: the seven script switches and the fidelity contract's."""
    from app.core.rc3_switches import SETTING_OF

    if not isinstance(env_config, dict) or not isinstance(env_config.get("switches"), dict):
        return None
    values = env_config["switches"]
    keys = (*SETTING_OF.values(), FIDELITY_SETTING)
    return {
        "switches": {k: values[k] for k in keys if k in values},
        "profile": env_config.get("profile"),
        "digest": env_config.get("digest"),
    }


def setup_from_env_config(record: dict[str, Any], source: str, model: str | None = None) -> CaseSetup:
    from app.core.rc3_switches import ScriptSwitches

    switches = ScriptSwitches.from_env_config(record)
    values = record.get("switches") or {}
    if FIDELITY_SETTING not in values:
        raise ValueError(f"envConfig lacks {FIDELITY_SETTING}")
    return CaseSetup(switches=switches, fidelity_contract=bool(values[FIDELITY_SETTING]), source=source, model=model)


def setup_from_profile(name: str) -> CaseSetup:
    from app.config import Settings
    from app.core.rc3_profiles import PROFILES
    from app.core.rc3_switches import ScriptSwitches

    switches = ScriptSwitches.from_profile(name)
    profile = PROFILES[name]
    fidelity = profile[FIDELITY_SETTING] if FIDELITY_SETTING in profile else Settings.model_fields[
        FIDELITY_SETTING].default
    return CaseSetup(switches=switches, fidelity_contract=bool(fidelity), source=f"profile:{name}")


def _sandbox_results(directory: Path) -> dict[str, Any] | None:
    path = directory / "results.json"
    if not path.is_file():
        return None
    try:
        results = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return None if (results.get("inputs") or {}).get("mode") == LOCAL else results


def setup_from_results(case_id: str, results: dict[str, Any], label: str) -> CaseSetup | None:
    """The case's switches from a sandbox eval's ``results.json``: its first run that recorded an ``env_config``."""
    for run in results.get("runs") or []:
        if run.get("case_id") == case_id and run.get("env_config"):
            return setup_from_env_config(run["env_config"], f"{label}:{run.get('run_id')}",
                                         (run.get("inputs") or {}).get("model"))
    return None


async def setup_from_sandbox(case_id: str) -> CaseSetup | None:
    """The latest run's ``envConfig`` in the case's sandbox eval project (read-only), when the runner made one.

    The project is found by its ``rc3EvalCase`` field and the eval user (#1086 P4), so this needs
    ``RC3_EVAL_USER_ID``; without it there is no project to look in."""
    from app.services.firestore import get_db, get_rc3_run_service
    from scripts._sandbox import eval_user_id
    from scripts.rc3_eval.sandbox_client import find_project

    user_id = eval_user_id()
    if not user_id:
        _say(f"{case_id}: RC3_EVAL_USER_ID is not set, so its sandbox project can't be looked up")
        return None
    project_id = await find_project(get_db(), user_id, case_id)
    if not project_id:
        return None
    for run in await get_rc3_run_service().list_recent_runs(project_id, limit=10):
        record = env_config_switches(run.get("envConfig"))
        if record:
            return setup_from_env_config(record, f"sandbox:{project_id}/{run['runId']}",
                                         (run.get("model") or {}).get("model"))
    return None


MAX_REMOTE_PULLS = 5  # #1086 R2: per resolve_setups call, across its cases


async def _remote_run_ids(runs_dir: Path) -> list[str]:
    """Sandbox run IDs in the shared store and not on disk, newest first; ``[]`` when the store can't be listed."""
    from scripts.rc3_eval import store

    try:
        ids = await store.remote_run_ids()
    except Exception as err:  # noqa: BLE001 - offline or no listing permission: fall back as before #1086
        _say(f"shared store not listed ({type(err).__name__}: {err}); using local runs and the sandbox project")
        return []
    have = {p.name for p in store.local_runs(runs_dir)}
    return [run_id for run_id in reversed(ids) if run_id not in have and not run_id.endswith("-local")]


async def resolve_setups(cases: list[Any], profile: str | None, switches_from: Path | None,
                         runs_dir: Path = STATE_DIR / "runs") -> dict[str, CaseSetup]:
    """S9: a profile; else a given sandbox results folder; else the latest sandbox results that recorded the case's
    switches (local folders first, then up to ``MAX_REMOTE_PULLS`` runs pulled from the shared store, #1086 R2), then
    the case's sandbox project. Refuses a case whose switches it can't find."""
    from scripts.rc3_eval import store

    if profile:
        setup = setup_from_profile(profile)
        return {case.case_id: setup for case in cases}
    out: dict[str, CaseSetup] = {}
    if switches_from is not None:
        results = _sandbox_results(switches_from)
        if results is None:
            raise SystemExit(f"{switches_from}: no sandbox results.json there")
        for case in cases:
            setup = setup_from_results(case.case_id, results, switches_from.name)
            if setup is None:
                raise SystemExit(f"{switches_from}: no run of {case.case_id} recorded its switches")
            out[case.case_id] = setup
        return out
    folders = sorted(store.local_runs(runs_dir), reverse=True)
    remote: list[str] | None = None  # listed once, when a case first needs it
    pulls = 0

    def from_folder(case_id: str, folder: Path) -> CaseSetup | None:
        results = _sandbox_results(folder)
        return setup_from_results(case_id, results, folder.name) if results else None

    for case in cases:
        setup = next((s for folder in folders if (s := from_folder(case.case_id, folder))), None)
        if setup is None and pulls < MAX_REMOTE_PULLS:
            if remote is None:
                remote = await _remote_run_ids(runs_dir)
            while setup is None and remote and pulls < MAX_REMOTE_PULLS:
                run_id = remote.pop(0)
                pulls += 1
                try:
                    folder = await store.pull_run(run_id, runs_dir)
                except Exception as err:  # noqa: BLE001 - one bad remote run doesn't stop the search
                    _say(f"{run_id}: not pulled ({type(err).__name__}: {err})")
                    continue
                _say(f"{run_id}: pulled from the shared store")
                folders = sorted([*folders, folder], reverse=True)
                setup = from_folder(case.case_id, folder)
        setup = setup or await setup_from_sandbox(case.case_id)
        if setup is None:
            raise SystemExit(
                f"no sandbox run of {case.case_id} with recorded switches; run it on sandbox once, or pass --profile"
            )
        out[case.case_id] = setup
    return out


# --- parity (L6) ----------------------------------------------------------------------------------------------------


def parity_status(path: Path | None = None) -> dict[str, Any] | None:
    """``eval/data/rc3/study/parity.json`` when it exists: the last local-against-sandbox check."""
    from scripts.rc3_eval import study

    path = path or study.STUDY_DIR / "parity.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


# --- CLI ------------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="The local eval's 01 cache.")
    sub = parser.add_subparsers(dest="what", required=True)
    cache = sub.add_parser("cache")
    cache.add_argument("action", choices=["clear", "count"])
    args = parser.parse_args(argv)
    store = Cache()
    if args.action == "clear":
        print(f"removed {store.clear()} cached 01 replies from {store.directory}")
    else:
        count = len(list(store.directory.glob("*.json"))) if store.directory.is_dir() else 0
        print(f"{count} cached 01 replies in {store.directory}")


if __name__ == "__main__":
    main()
