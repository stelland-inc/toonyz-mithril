#!/usr/bin/env python
"""
RC4 E1d: re-stage one stored direction with constrained staging on (design §6.5, D6), and compare it with the
stored staging. **Paid** (the staging calls only: no direction call, no images). The stored run is not changed:

- every Firestore write in this process is refused (the run, the direction, the Bible stay as they are);
- the calls' requests and replies go to local files (``--out``), not to S3, and nothing is booked on the
  credits ledger (no job); the cost is computed from the same price table;
- **the hard cap (``--max-usd``) holds for the whole run, for every provider attempt** (the owner's rule for
  run 2): each attempt, including the provider's own retries (empty reply, JSON it cannot repair, transient
  errors), is admitted only if what is spent, plus what is reserved for attempts in flight, plus this attempt's
  worst case stays within the cap. An attempt's worst case is its input bound plus the output ceiling
  (``ATTEMPT_OUTPUT_CEILING``, thinking included), which every attempt is sent with. After the attempt, its
  real usage is booked; an attempt that reports no usage (an error, a timeout) is booked at its worst case. An
  attempt whose output exceeds the ceiling breaks the guarantee, so no further attempt is admitted.

``--dry`` sends nothing: every provider attempt is refused, and each scene's call returns that scene's stored
staging instead, so every scene's payload is built exactly as in a real run (S03's ``initial_state`` comes
from the stand-in S02). It prints the expected and the maximum cost.

Usage (inside the backend container):
    python scripts/rc3_e1d_restage.py --project P --run R --direction D --out /tmp/e1d [--max-usd 0.5] [--dry]

RC4 P5 (E1d run 3), opt-in ``--v4``: the same re-staging on the verified v4 path, as the direction job runs it, and
evaluated (``scripts/rc3_e1d_evaluation.py``). Without ``--v4`` everything above is unchanged (run 2 stays
reproducible). With it:

- refused before any read unless ``--env-file`` names ``--confirm-project`` as its ``FIREBASE_PROJECT_ID``, that project
  is the sandbox's, and the Firestore client and service account are for it too (R3-10). No credential is printed;
- in this process only, the four v4 prerequisites and v4 itself are on, and the v2 readers are registered with no gap
  (R3-2); every setting and the reader registry are restored afterwards. Every other gate stays as the environment has
  it and is recorded;
- the inputs are the job's own: the Bible room read with its unavailable places, the enforcement snapshot read once
  (R3-3), the episode opening when carry-forward is on (R3-4), then ``_stage`` exactly as the job calls it;
- the S0 monitor (``_scene_state``) is never called on the stamped graphs. The records are read with
  ``rc3_state_review`` (chain, self-check, codes, summary) and ``rc3_state_v2.effective_states``, then evaluated into
  ``evaluation.json`` and ``evaluation.md`` beside ``e1d_result.json``;
- the Firestore write guard, the local call records and the cost guard are the same as above; ``--dry`` sends nothing;
- ``--attempt-ceiling N`` (``--v4`` only; owner decision H-1 B, 2026-11-18) sends and reserves every attempt with N
  output tokens, thinking included, instead of ``ATTEMPT_OUTPUT_CEILING`` (the default, unchanged). N is from that
  default to ``ATTEMPT_CEILING_MAX`` (production's RC3 limit); anything else is refused before any read.

    python scripts/rc3_e1d_restage.py --v4 --env-file F --confirm-project toonyz-mithril-sandbox --project P --run R
        --direction D --out /tmp/e1d_run3 [--max-usd 0.65] [--dry]
"""

import argparse
import asyncio
import contextlib
import copy
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

# Billed output per scene, thinking included (E1d run 1: about 2,850 output + 6,700 thinking tokens per call).
OUTPUT_TOKENS_PER_SCENE = 9500
# Output tokens per provider attempt, thinking included (gemini-2.5), in this process only. Run 1's largest
# attempt used 12,396; production asks for 65,536, which would let one attempt cost about $0.66.
ATTEMPT_OUTPUT_CEILING = 24576
# The most ``--attempt-ceiling`` may ask for: production's RC3 limit (``rc3_calls.MAX_OUTPUT_TOKENS``). Owner decision
# H-1 B (2026-11-18): 3.8 Flash at MEDIUM used 87% of the default on Run 7's S03.
ATTEMPT_CEILING_MAX = 65536


def _attempt_ceiling(value: str) -> int:
    """``--attempt-ceiling``'s type: a whole number from ``ATTEMPT_OUTPUT_CEILING`` to ``ATTEMPT_CEILING_MAX``."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"not a whole number: {value!r}") from None
    if not ATTEMPT_OUTPUT_CEILING <= n <= ATTEMPT_CEILING_MAX:
        raise argparse.ArgumentTypeError(f"must be from {ATTEMPT_OUTPUT_CEILING} to {ATTEMPT_CEILING_MAX}, not {n}")
    return n


def _ceiling_of(args: argparse.Namespace) -> int:
    """The attempt limit a ``--v4`` run uses: ``args.attempt_ceiling`` when given (checked again, for callers that
    build their own arguments), else the default."""
    value = getattr(args, "attempt_ceiling", ATTEMPT_OUTPUT_CEILING)
    if not isinstance(value, int) or not ATTEMPT_OUTPUT_CEILING <= value <= ATTEMPT_CEILING_MAX:  # True/False: 1/0
        raise ValueError(f"attempt_ceiling must be a whole number from {ATTEMPT_OUTPUT_CEILING} to "
                         f"{ATTEMPT_CEILING_MAX}, not {value!r}")
    return value


class CapReachedError(RuntimeError):
    """A refused provider attempt. Its message carries no numbers: the provider retries errors whose text
    contains "429", "503" and the like, and a refusal must not look transient (the amounts are in
    ``CostGuard.refusals``)."""


def _input_bound(contents: Any, config: Any) -> int:
    """An upper bound on an attempt's input tokens: the request's UTF-8 bytes (no tokenizer gives more tokens
    than bytes), the system instruction included."""
    system = getattr(config, "system_instruction", None) if not isinstance(config, dict) else config.get("system_instruction")
    return len(str(contents).encode("utf-8")) + len(str(system or "").encode("utf-8"))


class CostGuard:
    """The run's cap over every provider attempt: admitted before it is sent, booked after (see the module doc)."""

    def __init__(self, model: str, max_usd: float, ceiling: int = ATTEMPT_OUTPUT_CEILING):
        self.model, self.max_usd, self.ceiling = model, max_usd, ceiling
        self.attempts: list[dict[str, Any]] = []
        self.refusals: list[dict[str, Any]] = []
        self.reserved = 0.0
        self.label = None  # which staging call the next attempts belong to
        self.broken: str | None = None

    @property
    def spent(self) -> float:
        return round(sum(a["costUsd"] for a in self.attempts), 6)

    def worst_case(self, input_bound: int) -> float:
        from app.services.credits import get_text_cost

        return get_text_cost(self.model, input_bound, self.ceiling)

    def admit(self, input_bound: int) -> float:
        worst = self.worst_case(input_bound)
        refusal = {"label": self.label, "spentUsd": self.spent, "reservedUsd": round(self.reserved, 6),
                   "worstCaseUsd": round(worst, 6), "maxUsd": self.max_usd}
        if self.broken:
            self.refusals.append({**refusal, "reason": self.broken})
            raise CapReachedError("E1d cost guard: stopped after an attempt went over the output ceiling")
        if self.spent + self.reserved + worst > self.max_usd + 1e-12:
            self.refusals.append({**refusal, "reason": "spent + in flight + this attempt's worst case > cap"})
            raise CapReachedError("E1d cost cap: this attempt could take the run over its cap, so it is not sent")
        self.reserved += worst
        return worst

    def book(self, worst: float, usage: Any = None, error: str | None = None, finish: str | None = None) -> dict[str, Any]:
        from app.services.credits import get_text_cost

        self.reserved = max(0.0, self.reserved - worst)
        entry: dict[str, Any] = {"label": self.label, "n": len(self.attempts) + 1, "worstCaseUsd": round(worst, 6),
                                 "error": error, "finishReason": finish}
        if usage is None:
            entry.update(booked="worst_case", costUsd=round(worst, 6))
        else:
            inp = getattr(usage, "prompt_token_count", None) or 0
            out = getattr(usage, "candidates_token_count", None) or 0
            total = getattr(usage, "total_token_count", None) or 0
            thoughts = getattr(usage, "thoughts_token_count", None)
            thoughts = thoughts if thoughts is not None else max(0, total - inp - out)
            entry.update(booked="usage", inputTokens=inp, outputTokens=out, thinkingTokens=thoughts, totalTokens=total,
                         costUsd=round(get_text_cost(self.model, inp, out, thoughts), 6))
            if out + thoughts > self.ceiling:
                self.broken = f"attempt {entry['n']} used {out + thoughts} output tokens, over the {self.ceiling} ceiling"
        self.attempts.append(entry)
        return entry


def install_attempt_guard(guard: CostGuard, dry: bool):
    """Route every Gemini attempt in this process through ``guard``; returns the function that restores the
    client. With ``dry`` no attempt is sent at all."""
    from google.genai import models as genai_models

    async_models, sync_models = genai_models.AsyncModels, genai_models.Models
    saved = {(cls, name): getattr(cls, name) for cls in (async_models, sync_models)
             for name in ("generate_content", "generate_content_stream")}
    original = saved[(async_models, "generate_content")]

    async def guarded(self, **kwargs):
        if dry:
            raise CapReachedError("E1d dry run: no provider attempt is sent")
        config = kwargs.get("config")
        if isinstance(config, dict):
            config = {**config, "max_output_tokens": min(config.get("max_output_tokens") or guard.ceiling, guard.ceiling)}
        elif config is not None:
            config = config.model_copy(update={"max_output_tokens": min(config.max_output_tokens or guard.ceiling, guard.ceiling)})
        kwargs["config"] = config
        worst = guard.admit(_input_bound(kwargs.get("contents"), config))
        try:
            response = await original(self, **kwargs)
        except BaseException as exc:
            guard.book(worst, None, error=f"{type(exc).__name__}: {exc}"[:300])
            raise
        candidates = getattr(response, "candidates", None) or []
        finish = str(getattr(candidates[0], "finish_reason", None)) if candidates else None
        guard.book(worst, getattr(response, "usage_metadata", None), finish=finish)
        return response

    def refused(*args, **kwargs):
        raise CapReachedError("E1d: only the guarded async generate_content may reach the model")

    async_models.generate_content = guarded
    async_models.generate_content_stream = refused
    sync_models.generate_content = refused
    sync_models.generate_content_stream = refused

    def restore() -> None:
        for (cls, name), fn in saved.items():
            setattr(cls, name, fn)

    return restore


def _cost(model: str, calls: list[dict[str, Any]]) -> float:
    """The real cost, thinking included: Gemini bills thinking tokens at the output rate and reports them only
    inside ``totalTokens`` (E1d found the price table's input+output cost at about a third of the real one)."""
    from app.services.credits import get_text_cost

    total = 0.0
    for c in calls:
        u = c.get("usage") or {}
        inp, out = u.get("inputTokens") or 0, u.get("outputTokens") or 0
        billed_out = max(out, (u.get("totalTokens") or 0) - inp)  # output + thinking
        total += get_text_cost(model, inp, billed_out)
    return round(total, 4)


def _compare(old: dict[str, Any], new: dict[str, Any], old_graphs: dict, new_graphs: dict) -> dict[str, Any]:
    """What constrained staging changed, scene by scene and at the boundaries."""
    from app.core import rc3_scene_graph as sg

    scenes = {}
    for sid in sorted(set(old_graphs) | set(new_graphs)):
        o, n = (old_graphs.get(sid) or {}), (new_graphs.get(sid) or {})
        o_graph, n_graph = o.get("graph"), n.get("graph")
        verbs = [e.get("verb") for s in sg._scene(n_graph).get("shots") or [] for e in s.get("events") or []]
        scenes[sid] = {
            "old": {"error": o.get("error"), "repaired": o.get("repaired"), "violations": sorted({v["code"] for v in o.get("violations") or []}),
                    "zones": sorted(sg._zones(sg._scene(o_graph))), "shots": len(sg._scene(o_graph).get("shots") or [])},
            "new": {"error": n.get("error"), "repaired": n.get("repaired"), "violations": sorted({v["code"] for v in n.get("violations") or []}),
                    "zones": sorted(sg._zones(sg._scene(n_graph))), "shots": len(sg._scene(n_graph).get("shots") or []),
                    "reblocks": [{"shot": s.get("shot_id"), "reason": e.get("reason"), "characters": e.get("characters")}
                                 for s in sg._scene(n_graph).get("shots") or [] for e in s.get("events") or [] if e.get("verb") == "reblock"],
                    "crosses": verbs.count("cross"),
                    "interactions": {c.get("entity_id"): c.get("interaction")
                                     for c in (sg._scene(n_graph).get("entry") or {}).get("characters") or [] if c.get("interaction")},
                    "firstKind": ((sg._scene(n_graph).get("shots") or [{}])[0].get("transition_in") or {}).get("kind")},
        }
    def rules(summary):
        return sorted(f"{f['rule']} {f['sceneId']} {f.get('entityId') or ''}".strip() for f in summary.get("findings") or [])
    return {
        "scenes": scenes,
        "findings": {"old": rules(old), "new": rules(new)},
        "transitions": {"old": [(t["to"], t["decision"], t.get("findings")) for t in old.get("sceneTransitions") or []],
                        "new": [(t["to"], t["decision"], t.get("findings")) for t in new.get("sceneTransitions") or []]},
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    from app.core import rc3_scene_graph as sg
    from app.services.credits import get_text_cost
    from app.services.firestore import get_rc3_run_service
    from app.services.rc3_background_bible import install_bible_guard
    from app.workers.handlers import rc3_calls
    from app.workers.handlers import rc3_direction_generation as handler

    out_dir = Path(args.out)
    (out_dir / "calls").mkdir(parents=True, exist_ok=True)
    remove_guard = install_bible_guard([])  # no Firestore write of any kind
    restore_client = lambda: None  # noqa: E731

    async def local_upload(key: str, data: Any) -> None:
        (out_dir / "calls" / Path(key).name).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))

    rc3_calls.upload_json_object = local_upload
    try:
        runs = get_rc3_run_service()
        run_doc = await runs.get_run(args.project, args.run)
        stored = await runs.get_direction(args.project, args.run, args.direction)
        if not run_doc or not stored or not stored.get("sceneGraphs"):
            raise SystemExit("run or direction not found, or it has no stored staging")
        provider_id, model = (run_doc.get("model") or {}).get("provider"), (run_doc.get("model") or {}).get("model")
        if provider_id != "gemini":
            raise SystemExit(f"the attempt guard covers Gemini only, not {provider_id!r}")
        guard = CostGuard(model, args.max_usd)
        restore_client = install_attempt_guard(guard, dry=args.dry)
        settings = handler.settings
        settings.rc3_constrained_staging_enabled = True  # this process only
        world = await handler._world_state(args.project)
        timelines, scene_world = await handler._timeline_state(args.project, run_doc, world)
        rooms = await handler._bible_rooms(args.project)
        inputs = dict(run=run_doc, direction=stored["direction"], assets=stored.get("assets") or [], provider_id=provider_id,
                      model=model, api_key=settings.gemini_api_key or "", opening_state=await handler._opening_state(args.project),
                      world_state=world, timelines=timelines, scene_world=scene_world,
                      abilities=await handler._ability_inputs(args.project), relations=await handler._relation_inputs(args.project),
                      rooms=rooms)
        recorder = rc3_calls.CallRecorder(f"e1d/{args.project}/{args.run}", lambda fields: asyncio.sleep(0), job=None)
        real_call_stage = handler.call_stage
        payloads: list[dict[str, Any]] = []
        stored_graphs = stored.get("sceneGraphs") or {}

        async def capped_call_stage(rec, **kw):
            template = kw["template"]
            system = template.render()
            bound = len(system.encode("utf-8")) + len(json.dumps(kw["payload"], ensure_ascii=False).encode("utf-8"))
            payloads.append({"file": kw["file_name"], "template": template.id, "templateVersion": template.version,
                             "templateHash": template.content_hash, "system": system, "payload": kw["payload"],
                             "inputBound": bound, "worstCaseUsd": round(guard.worst_case(bound), 6),
                             "expectedUsd": round(get_text_cost(model, bound // 3, OUTPUT_TOKENS_PER_SCENE), 6)})
            guard.label = kw["file_name"]
            if args.dry:
                # The stored staging stands in for the reply, so the next scene's payload is built as in a real run.
                scene_id = kw["file_name"].removeprefix("03s_staging_").rsplit("_a", 1)[0]
                standin = (stored_graphs.get(scene_id) or {}).get("graph")
                if standin is None:
                    raise CapReachedError(f"dry: no stored staging of {scene_id} to stand in")
                return standin
            return await real_call_stage(rec, **kw)

        handler.call_stage = capped_call_stage
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        staged = await handler._stage(recorder, **inputs)
        new_graphs = staged.get("sceneGraphs") or {}
        old_summary, _ = handler._scene_state(run_doc, stored["direction"], stored, rooms)
        new_summary, new_docs = handler._scene_state(run_doc, stored["direction"], staged, rooms)
    finally:
        restore_client()
        remove_guard()
    result = {
        "at": at, "dry": bool(args.dry), "project": args.project, "run": args.run, "direction": args.direction,
        "provider": provider_id, "model": model, "maxUsd": args.max_usd, "attemptOutputCeiling": guard.ceiling,
        # The authoritative cost: every provider attempt, thinking included, from the attempt guard.
        "attempts": guard.attempts, "refusals": guard.refusals, "costUsd": guard.spent, "guardStopped": guard.broken,
        "calls": recorder.calls, "costUsdFromCallRecords": _cost(model, recorder.calls),
        "rooms": {place: {k: room.get(k) for k in ("envId", "roomId", "layoutVersion", "approval", "zones")}
                  for place, room in rooms.items()},
        "templates": sorted({(p["template"], p["templateVersion"]) for p in payloads}),
        "payloads": payloads,
        "errors": {sid: g.get("error") for sid, g in new_graphs.items() if g.get("error")},
        "comparison": _compare(old_summary, new_summary, stored.get("sceneGraphs") or {}, new_graphs),
        "newSceneState": {"summary": new_summary, "docs": new_docs},
        "newGraphs": new_graphs,
        "walkErrors": {sid: sorted({v["code"] for v in sg.errors(g.get("violations") or [])}) for sid, g in new_graphs.items()},
    }
    (out_dir / "e1d_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return result


# --- RC4 P5, E1d run 3: the opt-in v4 path (--v4) ---------------------------------------------------------------------

V4_JOB = "e1d-run3"  # the job label the job's own readers log under
RUN3_PROJECTS = frozenset({"toonyz-mithril-sandbox"})  # R3-10: the only project a v4 run may read


class RefusedError(RuntimeError):
    """A ``--v4`` run refused before anything was read or sent (R3-10). The message never carries a credential."""


def load_env(path: str | None, confirm: str | None) -> None:
    """R3-10, before any app module reads its settings (``rc4_continuity_calibrate``'s guard): ``--confirm-project`` is
    the sandbox's, the env file exists and its ``FIREBASE_PROJECT_ID`` is ``--confirm-project``; it is then loaded over
    the process environment. Nothing from it but the project ID is ever printed."""
    from dotenv import dotenv_values, load_dotenv

    if not path or not confirm:
        raise RefusedError("--v4 needs --env-file and --confirm-project")
    if confirm not in RUN3_PROJECTS:
        raise RefusedError(f"--confirm-project {confirm} is not the sandbox project: run 3 reads only the sandbox")
    file = Path(path)
    if not file.is_file():
        raise RefusedError(f"--env-file {path}: not found")
    project = (dotenv_values(file).get("FIREBASE_PROJECT_ID") or "").strip()
    if not project:
        raise RefusedError(f"--env-file {path} names no FIREBASE_PROJECT_ID")
    if project != confirm:
        raise RefusedError(f"--confirm-project {confirm} is not the env file's project ({project})")
    load_dotenv(file, override=True)


def check_client(confirm: str) -> None:
    """R3-10: the project the Firestore client would be built for and the configured service account's project must be
    ``--confirm-project`` too. The credentials are never printed."""
    from app.services import firestore as fs

    configured = fs.settings.firebase_project_id
    if configured != confirm:
        raise RefusedError(f"the Firestore client is configured for {configured or '(no project)'}, not {confirm}")
    account = fs.settings.firebase_service_account_json
    if account:
        try:
            info = fs._parse_service_account(account)  # the parser get_db uses
        except Exception:
            raise RefusedError("the configured service account cannot be read") from None
        if not isinstance(info, dict) or info.get("project_id") != confirm:
            raise RefusedError(f"the configured service account is not for project {confirm}")


def settings_snapshot(settings: Any) -> dict[str, Any]:
    """R3-2: every RC3 gate as this process runs it (booleans, and the identity registry mode); never a key."""
    out = {}
    for name in sorted(type(settings).model_fields):
        value = getattr(settings, name, None)
        if name.startswith("rc3_") and (isinstance(value, bool) or name == "rc3_entity_registry_mode"):
            out[name] = value
    return out


@contextlib.contextmanager
def v4_process(settings: Any):
    """R3-2: the four v4 prerequisites and v4 on, checked with the settings' own rule, and the v2 readers registered with
    no gap, as worker startup does. Everything is restored on the way out, however it ends."""
    from app.config import V4_STAGING_PREREQUISITES, _refuse_v4_staging_without_its_prerequisites
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    pinned = (*V4_STAGING_PREREQUISITES, "rc3_constrained_staging_v4_enabled")
    saved = {name: getattr(settings, name) for name in pinned}
    registry = dict(sg._V2_READERS)
    try:
        for name in pinned:
            setattr(settings, name, True)
        _refuse_v4_staging_without_its_prerequisites(settings)
        readers = v2.register_readers()
        gaps = v2.registry_gaps()
        if gaps:
            raise RefusedError(f"the v2 reader registry is incomplete: {gaps}")
        yield {"pinned": list(pinned), "before": dict(saved), "readers": readers}
    finally:
        for name, value in saved.items():
            setattr(settings, name, value)
        sg._V2_READERS.clear()
        sg._V2_READERS.update(registry)


def _sha(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _v4_call_stage(real: Any, guard: CostGuard, payloads: list[dict[str, Any]], stored_graphs: dict[str, Any],
                   dry: bool, model: str) -> Any:
    """The staging call of a v4 run: each payload recorded (template, its hash, the input bound, the worst and expected
    cost), and with ``dry`` the scene's stored staging stands in for the reply (nothing is sent)."""
    from app.services.credits import get_text_cost

    async def call(rec, **kw):
        template = kw["template"]
        system = template.render()
        bound = len(system.encode("utf-8")) + len(json.dumps(kw["payload"], ensure_ascii=False).encode("utf-8"))
        payloads.append({"file": kw["file_name"], "template": template.id, "templateVersion": template.version,
                         "templateHash": template.content_hash, "system": system, "payload": kw["payload"],
                         "inputBound": bound, "worstCaseUsd": round(guard.worst_case(bound), 6),
                         "expectedUsd": round(get_text_cost(model, bound // 3, OUTPUT_TOKENS_PER_SCENE), 6),
                         "payloadSha256": _sha(kw["payload"]), "standIn": bool(dry)})
        guard.label = kw["file_name"]
        if dry:
            scene_id = kw["file_name"].removeprefix("03s_staging_").rsplit("_a", 1)[0]
            standin = (stored_graphs.get(scene_id) or {}).get("graph")
            if standin is None:
                raise CapReachedError(f"dry: no stored staging of {scene_id} to stand in")
            return copy.deepcopy(standin)
        return await real(rec, **kw)

    return call


def effective_states(records: dict[str, Any]) -> dict[str, Any]:
    """``{sceneId: {states, exit}}`` of every stamped record (``rc3_state_v2.effective_states``), or ``{error}``: an
    unstamped record, a scene the engine did not walk, or a stamp that cannot be read. Never the S0 monitor."""
    from app.core import rc3_state_v2 as v2

    out: dict[str, Any] = {}
    for sid in sorted(records):
        graph = (records[sid] or {}).get("graph")
        if not v2.is_stamped(graph):
            out[sid] = {"error": "no stamped graph"}
            continue
        try:
            states, exit_state = v2.effective_states(graph)
        except Exception as exc:  # noqa: BLE001 - recorded; the evaluation reports the scene as not walked
            out[sid] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            continue
        out[sid] = {"states": states, "exit": exit_state}
    return out


async def run_v4(args: argparse.Namespace, *, service: Any = None) -> dict[str, Any]:
    """One v4 re-staging of the stored direction, evaluated (see the module doc). ``service`` stands in for the run
    service (tests)."""
    ceiling = _ceiling_of(args)  # H-1 B: checked before anything is read
    from app.core import rc3_state_review as rs
    from app.services.rc3_background_bible import install_bible_guard
    from app.workers.handlers import rc3_calls
    from app.workers.handlers import rc3_direction_generation as handler
    from scripts import rc3_e1d_evaluation as evaluation

    out_dir = Path(args.out)
    (out_dir / "calls").mkdir(parents=True, exist_ok=True)
    remove_guard = install_bible_guard([])  # no Firestore write of any kind
    restore_client = lambda: None  # noqa: E731
    saved_upload, saved_call_stage = rc3_calls.upload_json_object, handler.call_stage

    async def local_upload(key: str, data: Any) -> None:
        (out_dir / "calls" / Path(key).name).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))

    rc3_calls.upload_json_object = local_upload
    try:
        if service is None:
            from app.services.firestore import get_rc3_run_service

            service = get_rc3_run_service()
        runs = service
        run_doc = await runs.get_run(args.project, args.run)
        stored = await runs.get_direction(args.project, args.run, args.direction)
        if not run_doc or not stored or not stored.get("sceneGraphs"):
            raise SystemExit("run or direction not found, or it has no stored staging")
        provider_id, model = (run_doc.get("model") or {}).get("provider"), (run_doc.get("model") or {}).get("model")
        if provider_id != "gemini":
            raise SystemExit(f"the attempt guard covers Gemini only, not {provider_id!r}")
        guard = CostGuard(model, args.max_usd, ceiling)
        restore_client = install_attempt_guard(guard, dry=args.dry)
        settings = handler.settings
        with v4_process(settings) as pins:
            gates = settings_snapshot(settings)
            script = run_doc["script"]
            # The job's order (process_rc3_direction): the opening's reads first, when v4 and carry-forward are on.
            opening_inputs = None
            if settings.rc3_carry_forward_enabled:
                try:
                    opening_inputs = await handler._opening_inputs(V4_JOB, args.project, runs)
                except handler._OpeningUnavailableError as unavailable:
                    raise RefusedError(f"the episode opening is unavailable ({unavailable.status}): the job fails "
                                       "here, before any paid call") from None
            world = await handler._world_state(args.project)
            timelines, scene_world = await handler._timeline_state(args.project, run_doc, world)
            rooms, room_read_failed = await handler._bible_room_read(args.project)
            enforcement, stages = await handler._staging_enforcement(V4_JOB, runs)
            opening_record, opening_part = (handler._episode_opening(opening_inputs, script, stored["direction"],
                                                                     timelines)
                                            if opening_inputs is not None else (None, None))
            abilities = await handler._ability_inputs(args.project)
            relations = await handler._relation_inputs(args.project)
            inputs = dict(run=run_doc, direction=stored["direction"], assets=stored.get("assets") or [],
                          provider_id=provider_id, model=model, api_key=settings.gemini_api_key or "",
                          opening_state=None, world_state=world, timelines=timelines, scene_world=scene_world,
                          abilities=abilities, relations=relations, rooms=rooms,
                          rooms_unavailable=handler._unavailable_places(script, room_read_failed),
                          enforcement=stages, opening=opening_record)
            recorder = rc3_calls.CallRecorder(f"e1d/{args.project}/{args.run}", lambda fields: asyncio.sleep(0), job=None)
            payloads: list[dict[str, Any]] = []
            handler.call_stage = _v4_call_stage(saved_call_stage, guard, payloads, stored.get("sceneGraphs") or {},
                                                args.dry, model)
            at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            staged = await handler._stage(recorder, **inputs)
            unavailable = staged.pop(handler._STATE_UNAVAILABLE_MARK, [])
            records = staged.get("sceneGraphs") or {}
            codes = rs.state_codes(records)
            summary = rs.summary(records, [], enforcement, opening_part)
            chain = rs.state_chain(script, records, timelines)
            problems = rs.self_check(records, chain, rs.script_beats(script), stages, opening_record)
            states = effective_states(records)
            result_eval = evaluation.evaluate(script=script, direction=stored["direction"], records=records,
                                              rooms=rooms, states=states, payloads=payloads, chain=chain,
                                              self_check=problems, codes=codes, summary=summary)
    finally:
        handler.call_stage = saved_call_stage
        rc3_calls.upload_json_object = saved_upload
        restore_client()
        remove_guard()
    hashes = evaluation.write(out_dir, result_eval)
    result = {
        "at": at, "mode": "v4", "dry": bool(args.dry), "project": args.project, "run": args.run,
        "direction": args.direction, "provider": provider_id, "model": model, "maxUsd": args.max_usd,
        "attemptOutputCeiling": guard.ceiling,
        "attempts": guard.attempts, "refusals": guard.refusals, "costUsd": guard.spent, "guardStopped": guard.broken,
        "calls": recorder.calls, "costUsdFromCallRecords": _cost(model, recorder.calls),
        "settings": gates, "pins": pins,
        "rooms": {place: {k: room.get(k) for k in ("envId", "roomId", "layoutVersion", "approval", "zones")}
                  for place, room in rooms.items()},
        "roomReadFailed": room_read_failed,
        "digests": {"rooms": _sha(rooms), "storedDirection": _sha(stored["direction"]),
                    "enforcementSnapshot": rs.snapshot_digest(enforcement),
                    "payloads": {p["file"]: p["payloadSha256"] for p in payloads}, "evaluation": hashes},
        "enforcement": enforcement, "opening": opening_part, "openingCarried": opening_record is not None,
        "templates": sorted({(p["template"], p["templateVersion"], p["templateHash"]) for p in payloads}),
        "payloads": payloads,
        "errors": {sid: g.get("error") for sid, g in records.items() if g.get("error")},
        "unavailable": unavailable, "codes": codes, "summary": summary, "chain": chain, "selfCheck": problems,
        "newGraphs": records,
        "evaluationTotals": result_eval["totals"],
    }
    (out_dir / "e1d_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return result


def main_v4(args: argparse.Namespace) -> int:
    """``--v4``: the guards first (R3-10), then the run. 1 means refused, with nothing read or sent."""
    try:
        load_env(args.env_file, args.confirm_project)
        check_client(args.confirm_project)
        limit = getattr(args, "attempt_ceiling", ATTEMPT_OUTPUT_CEILING)
        print(f"rc3_e1d_restage --v4: project {args.confirm_project} (confirmed), "
              f"{'dry run, no provider call' if args.dry else f'paid, cap ${args.max_usd}'}, attempt limit {limit}")
        result = asyncio.run(run_v4(args))
    except RefusedError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({k: result[k] for k in ("dry", "model", "maxUsd", "attemptOutputCeiling", "costUsd",
                                             "guardStopped", "templates", "errors", "selfCheck", "codes",
                                             "evaluationTotals")}, ensure_ascii=False, indent=1, default=str))
    for p in result["payloads"]:
        print(f"  {p['file']}: {p['template']} {p['templateVersion']}, input bound {p['inputBound']} tokens, "
              f"worst case ${p['worstCaseUsd']:.4f}, expected ${p['expectedUsd']:.4f}")
    for a in result["attempts"]:
        print(f"  attempt {a['n']} ({a['label']}): ${a['costUsd']:.4f} booked by {a['booked']}"
              f"{', ' + a['error'] if a.get('error') else ''}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="RC4 E1d: one constrained re-staging, compared with the stored staging.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--direction", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-usd", type=float, default=0.5)
    parser.add_argument("--dry", action="store_true", help="build payloads and estimate the cost; no provider call")
    parser.add_argument("--v4", action="store_true", help="RC4 P5 run 3: the verified v4 path, evaluated (opt-in)")
    parser.add_argument("--env-file", help="--v4 only: the sandbox env file (R3-10)")
    parser.add_argument("--confirm-project", help="--v4 only: the env file's FIREBASE_PROJECT_ID (the sandbox's)")
    parser.add_argument("--attempt-ceiling", type=_attempt_ceiling, default=ATTEMPT_OUTPUT_CEILING,
                        help=f"--v4 only: output tokens per attempt, thinking included ({ATTEMPT_OUTPUT_CEILING} to "
                             f"{ATTEMPT_CEILING_MAX}; default {ATTEMPT_OUTPUT_CEILING}; owner decision H-1 B)")
    args = parser.parse_args()
    if not args.v4 and args.attempt_ceiling != ATTEMPT_OUTPUT_CEILING:
        parser.error("--attempt-ceiling is --v4 only")
    if args.v4:
        return main_v4(args)
    result = asyncio.run(run(args))
    print(json.dumps({k: result[k] for k in ("dry", "model", "maxUsd", "attemptOutputCeiling", "costUsd", "guardStopped",
                                             "templates", "errors", "walkErrors")}, ensure_ascii=False, indent=1, default=str))
    for p in result["payloads"]:
        print(f"  {p['file']}: {p['template']} {p['templateVersion']}, input bound {p['inputBound']} tokens, "
              f"worst case ${p['worstCaseUsd']:.4f}, expected ${p['expectedUsd']:.4f}")
    for a in result["attempts"]:
        print(f"  attempt {a['n']} ({a['label']}): ${a['costUsd']:.4f} booked by {a['booked']}"
              f"{', ' + a['error'] if a.get('error') else ''}")
    print(json.dumps(result["comparison"]["findings"], ensure_ascii=False))
    print(json.dumps(result["comparison"]["transitions"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
