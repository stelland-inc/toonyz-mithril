"""The D2 run card a paid benchmark pass needs, as a template (D2 conditions 1 to 10).

This writes the card with what the slice already fixes (material, scenes, shot count) and leaves every field the
author and the owner must fill empty. It never fills a cost estimate, a cap or an approval, and nothing reads a card
to start a run: a paid pass starts only after the owner approves its own card (D2 condition 2).
"""

from __future__ import annotations

from typing import Any

from . import slice as bslice

TODO = "TO FILL (author)"
OWNER = "NOT GIVEN (owner only)"


def card(pass_id: str = "<pass ID>", purpose: str = TODO) -> str:
    d: dict[str, Any] = bslice.definition()
    scenes = "; ".join(f"{s['key']} ({s['place']}, {s['timeOfDay']}, {s['first']}–{s['last']})" for s in d["scenes"])
    shots = d["expectedShots"]
    rows = [
        ("Pass", pass_id),
        ("Purpose and the acceptance criterion measured (D2 c.1)", purpose),
        ("Measures scored", "scripts/rc3_benchmark/measures.py (C, B measurable; S partly; gaps listed, never scored)"),
        ("Authorized test material (D2 c.3, P6)", f"{d['material']} only: {scenes}"),
        ("Material digests", ", ".join(f"{k} {v[:12]}…" for k, v in d["fixture"].items())),
        ("Must-stay list", "scripts/rc3_benchmark/inputs/kitchen_must_stay.draft.json: DRAFT unless the owner approved "
                           "it (D11 c.3); a draft list blocks B-MUST-STAY"),
        ("Standalone, explicitly opted-in project (D11 c.4)", TODO + ": project ID, no series membership, opt-in record"),
        ("Creating the copy / changing the sandbox Firestore (D11 c.4)", "separate authorization: " + OWNER),
        ("Switch set and code commit", TODO + ": the exact switch set and commit the pass runs on"),
        ("Models per step", TODO + ": text stages, image (keyframes, sheets), video (clips), vision check, TTS"),
        ("Steps run", TODO + ": e.g. sheets, keyframes, clips"),
        ("Number of calls", TODO + f": per step; the slice is about {shots} shots"),
        ("Images", TODO + f": sheets + about {shots} keyframes + redraws allowed"),
        ("Video duration", TODO + ": seconds across about " + str(shots) + " clips"),
        ("Estimated cost and its price basis", TODO + ": per-unit prices with their source and date"),
        ("Hard spending cap (D2 c.1)", OWNER),
        ("Stop rule (D2 c.4)", "the run stops and asks if scope, model, call count or estimated cost would change "
                               "beyond this card or reach the cap"),
        ("Expected evidence and where it is stored", TODO + ": exported frames.json / clips.json / manifest.json "
                                                            "folder, then `python -m scripts.rc3_benchmark dry-run`"),
        ("Reconciliation after the run (D2 c.5)", "actual provider costs reported against the credits ledger"),
        ("Repeat after a failed check (D2 c.6)", "a new run card and a new approval"),
        ("Owner approval of this card (D2 c.2)", OWNER),
        ("Approved on", OWNER),
    ]
    out = [f"# Paid benchmark run card: {pass_id}", "",
           "> **Template. Not approved. Authorizes nothing.** No paid run starts until the owner approves this "
           "specific card (D2). Filling it is not an approval.", "",
           "| Field | Value |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in rows]
    return "\n".join(out) + "\n"
