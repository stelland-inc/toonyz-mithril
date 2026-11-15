#!/usr/bin/env python
"""
RC4 E1d: re-stage one stored direction with constrained staging on (design §6.5, D6), and compare it with the
stored staging. **Paid** (the staging calls only: no direction call, no images). The stored run is not changed:

- every Firestore write in this process is refused (the run, the direction, the Bible stay as they are);
- the calls' requests and replies go to local files (``--out``), not to S3, and nothing is booked on the
  credits ledger (no job); the cost is computed from the same price table;
- a hard cap (``--max-usd``) is checked before every call; once reached, the remaining scenes are not called.

``--dry`` makes no call: it builds every scene's payload and prompt and prints the estimated cost.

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


class CapReachedError(RuntimeError):
    pass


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

        async def capped_call_stage(rec, **kw):
            spent = _cost(model, recorder.calls)
            if spent >= args.max_usd:
                raise CapReachedError(f"cost cap reached: ${spent} of ${args.max_usd}")
            payloads.append({"file": kw["file_name"], "template": kw["template"].id, "payload": kw["payload"]})
            if args.dry:
                system = kw["template"].render()
                est_in = (len(system) + len(json.dumps(kw["payload"], ensure_ascii=False))) // 3
                raise CapReachedError(f"dry: est. ${get_text_cost(model, est_in, OUTPUT_TOKENS_PER_SCENE):.4f} "
                                      f"({est_in} in / {OUTPUT_TOKENS_PER_SCENE} out tokens)")
            return await real_call_stage(rec, **kw)

        handler.call_stage = capped_call_stage
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        staged = await handler._stage(recorder, **inputs)
        new_graphs = staged.get("sceneGraphs") or {}
        old_summary, _ = handler._scene_state(run_doc, stored["direction"], stored, rooms)
        new_summary, new_docs = handler._scene_state(run_doc, stored["direction"], staged, rooms)
    finally:
        remove_guard()
    result = {
        "at": at, "dry": bool(args.dry), "project": args.project, "run": args.run, "direction": args.direction,
        "provider": provider_id, "model": model, "maxUsd": args.max_usd,
        "calls": recorder.calls, "costUsd": _cost(model, recorder.calls),
        "templates": sorted({p["template"] for p in payloads}),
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
    print(json.dumps({k: result[k] for k in ("dry", "model", "costUsd", "templates", "errors", "walkErrors")}, ensure_ascii=False, indent=1))
    print(json.dumps(result["comparison"]["findings"], ensure_ascii=False))
    print(json.dumps(result["comparison"]["transitions"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
