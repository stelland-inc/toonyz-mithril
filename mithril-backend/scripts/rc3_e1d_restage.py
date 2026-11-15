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
"""

import argparse
import asyncio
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


def main() -> int:
    parser = argparse.ArgumentParser(description="RC4 E1d: one constrained re-staging, compared with the stored staging.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--direction", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-usd", type=float, default=0.5)
    parser.add_argument("--dry", action="store_true", help="build payloads and estimate the cost; no provider call")
    args = parser.parse_args()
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
