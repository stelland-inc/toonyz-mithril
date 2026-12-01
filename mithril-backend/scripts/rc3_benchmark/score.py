"""Dry-run scoring of one recorded pass: read the exported documents, write the scoring sheet. Files only.

A recorded pass is a folder:

- ``manifest.json``: ``schema`` (``mithril-benchmark-pass/v1``), ``pass`` (an ID), ``material`` (must be ``QA-S1``),
  ``sourceDigest`` (the SHA-256 of the source text the run was made from; must be ``tests/fixtures/qa_s1/e1.txt``'s),
  ``slice`` (must be ``D11-QA-S1-v1``), ``synthetic`` (true for an offline pass with fake pictures), ``sceneMap`` (the
  run's scene ID -> the slice key, e.g. ``"E1_S01": "E1 S01"``) and ``cast`` (the run's entity ID -> the QA-S1 name);
- ``frames.json`` and ``clips.json``: the stored frame and clip documents, each with its ``shotId``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

from . import SCHEMA
from . import slice as bslice
from .measures import GAPS, MEASURES

MUST_STAY = Path(__file__).parent / "inputs" / "kitchen_must_stay.draft.json"
COLUMNS = ["pass", "measure", "outcome", "measurable", "kind", "scene", "shot", "subject", "value", "detail",
           "modelAnswer", "ownerScore", "evidence"]
PASS, FAIL, NOT_RECORDED, OWNER, BLOCKED, GAP = "pass", "fail", "not recorded", "", "blocked", "not measurable"


class PassRefused(ValueError):
    """The pass cannot be scored here (wrong material, wrong slice, or a malformed folder)."""


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PassRefused(f"{path.name}: {exc}") from exc


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_pass(folder: Path) -> dict[str, Any]:
    folder = Path(folder)
    manifest = _read(folder / "manifest.json")
    if manifest.get("schema") != SCHEMA:
        raise PassRefused(f"manifest schema {manifest.get('schema')!r}, expected {SCHEMA!r}")
    if manifest.get("material") != bslice.MATERIAL:
        raise PassRefused(f"material {manifest.get('material')!r}: only {bslice.MATERIAL} is authorized (P6, D11)")
    # Review L-2: the label alone is not evidence. The pass names the SHA-256 of the source text its run was made
    # from, and it must be QA-S1's episode 1 as committed.
    if manifest.get("sourceDigest") != bslice.definition()["fixture"]["e1.txt"]:
        raise PassRefused("sourceDigest is not the SHA-256 of tests/fixtures/qa_s1/e1.txt: the pass is not bound to "
                          "the authorized QA-S1 text")
    if manifest.get("slice") != bslice.SLICE_ID:
        raise PassRefused(f"slice {manifest.get('slice')!r}, expected {bslice.SLICE_ID!r}")
    keys = {s["key"] for s in bslice.definition()["scenes"]}
    scene_map = manifest.get("sceneMap") or {}
    if not scene_map or not set(scene_map.values()) <= keys:
        raise PassRefused(f"sceneMap must map the run's scenes onto {sorted(keys)}")
    if not isinstance(manifest.get("pass"), str) or not manifest["pass"]:
        raise PassRefused("the manifest has no pass ID")
    frames, clips = _read(folder / "frames.json"), _read(folder / "clips.json")
    if not isinstance(frames, list) or not isinstance(clips, list):
        raise PassRefused("frames.json and clips.json must be lists of documents")
    inputs = {name: _digest(folder / name) for name in ("manifest.json", "frames.json", "clips.json")}
    return {"manifest": manifest, "frames": frames, "clips": clips, "inputs": inputs}


def must_stay_list(path: Path = MUST_STAY) -> dict[str, Any]:
    """The must-stay input, with ``approved`` True only for an owner-approved list (never for the draft)."""
    data = _read(path)
    approved = data.get("status") == "approved" and bool(data.get("approvedBy")) and bool(data.get("approvedAt"))
    return {**data, "approved": approved, "sha256": _digest(path)}


# --- reading the documents -----------------------------------------------------------------------------------------


def _scene(doc: dict[str, Any], scene_map: dict[str, str]) -> str | None:
    staging = ((doc.get("envTrace") or {}).get("staging") or {})
    return scene_map.get(staging.get("sceneId"))


def _cast(doc: dict[str, Any]) -> list[str]:
    """The characters whose sheets went with the request (CHAR: references), in order, once each."""
    out: list[str] = []
    for ref in doc.get("references") or []:
        asset = str(ref.get("assetId") or "")
        if asset.startswith("CHAR:") and asset[5:] not in out:
            out.append(asset[5:])
    return out


def _ref_pairs(refs: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(str(r.get("assetId") or ""), str(r.get("imageRef") or "")) for r in refs if r.get("assetId")}


def _clip_sent(clip: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None] | None:
    sent = (((clip.get("envTrace") or {}).get("references") or {}).get("sent"))
    if not isinstance(sent, list):
        return None
    start = next((s.get("imageRef") for s in sent if s.get("kind") == "start"), None)
    return [s for s in sent if s.get("kind") != "start"], start


def _look_block(prompt: str) -> str:
    lines = prompt.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("LOOK"):
            block = []
            for rest in lines[i + 1:]:
                if not rest.strip():
                    break
                block.append(rest)
            return "\n".join(block)
    return ""


# Review M-1: the word "scar" or "scars" on its own, or 흉터; never a word that only contains the letters (scare,
# scared, scarf, scarlet), since the performance block can say "Not a jump scare."
_SCAR = re.compile(r"(?<![a-z])scars?(?![a-z])|흉터", re.IGNORECASE)


def mentions_scar(text: str) -> bool:
    return bool(_SCAR.search(text))


def _model_answer(doc: dict[str, Any]) -> str:
    qa = doc.get("visualQa") or {}
    if not qa:
        return ""
    if qa.get("error"):
        return f"check error: {str(qa['error'])[:80]}"
    kinds = sorted({f.get("kind") for f in qa.get("findings") or [] if f.get("kind")})
    return f"uncalibrated model: level={qa.get('level')}" + (f"; findings: {', '.join(kinds)}" if kinds else "")


# --- the rows -------------------------------------------------------------------------------------------------------


def rows_for(data: dict[str, Any], must_stay: dict[str, Any]) -> list[dict[str, str]]:
    manifest = data["manifest"]
    pass_id, scene_map, cast_names = manifest["pass"], manifest["sceneMap"], manifest.get("cast") or {}
    definition = bslice.definition()
    scarred = {e for e, n in cast_names.items() if n == definition["scarred"]["name"]}
    kitchen_scenes = [s["key"] for s in definition["scenes"] if s["place"] == definition["kitchen"]]
    synthetic = bool(manifest.get("synthetic"))
    by_id = {m["id"]: m for m in (*MEASURES, *GAPS)}
    rows: list[dict[str, str]] = []

    def add(measure: str, value: str, *, scene: str = "", shot: str = "", subject: str = "", detail: str = "",
            model: str = "", evidence: str = "") -> None:
        m = by_id[measure]
        if m["kind"] == "owner" and synthetic:
            value, detail = NOT_RECORDED, "synthetic pass: the pictures are placeholders; nothing to look at"
        rows.append({"pass": pass_id, "measure": measure, "outcome": m["outcome"], "measurable": m["measurable"],
                     "kind": m["kind"], "scene": scene, "shot": shot, "subject": subject, "value": value,
                     "detail": detail, "modelAnswer": model, "ownerScore": "", "evidence": evidence})

    frames = sorted((f for f in data["frames"] if _scene(f, scene_map)), key=lambda f: str(f.get("shotId")))
    clips = {c.get("shotId"): c for c in data["clips"] if _scene(c, scene_map)}
    name = lambda e: cast_names.get(e, e)  # noqa: E731

    for frame in frames:
        shot, scene = str(frame.get("shotId")), _scene(frame, scene_map) or ""
        cast = _cast(frame)
        prompt = str(frame.get("sentPrompt") or "")
        trace = frame.get("envTrace") or {}
        # C-REF: the clip against its keyframe.
        clip = clips.get(shot)
        sent = _clip_sent(clip) if clip else None
        if clip is None or sent is None or not frame.get("references"):
            add("C-REF", NOT_RECORDED, scene=scene, shot=shot, detail="no clip, or no recorded references",
                evidence="frames.references, clips.envTrace.references.sent")
        else:
            refs, start = sent
            want, got = _ref_pairs(frame["references"]), _ref_pairs(refs)
            problems = []
            if want != got:
                problems.append(f"keyframe only: {sorted(a for a, _ in want - got)}; clip only: "
                                f"{sorted(a for a, _ in got - want)}")
            if start != frame.get("imageUrl"):
                problems.append("the clip did not start from the keyframe")
            add("C-REF", FAIL if problems else PASS, scene=scene, shot=shot, detail="; ".join(problems),
                evidence="frames.references vs clips.envTrace.references.sent")
        # C-SCAR-REQ / C-SCAR-IMG.
        for entity in (e for e in cast if e in scarred):
            for media, doc in (("keyframe", frame), ("clip", clip)):
                if doc is None:
                    continue
                ok = mentions_scar(str(doc.get("sentPrompt") or ""))
                add("C-SCAR-REQ", PASS if ok else FAIL, scene=scene, shot=shot, subject=f"{name(entity)} ({media})",
                    detail="" if ok else "the request does not mention the scar", evidence=f"{media}.sentPrompt")
                add("C-SCAR-IMG", OWNER, scene=scene, shot=shot, subject=f"{name(entity)} ({media})",
                    model=_model_answer(doc), evidence=f"{media}.imageUrl / videoUrl")
        # C-LOOK-REQ / C-HAIR-IMG / C-OUTFIT-IMG.
        look = _look_block(prompt)
        for entity in cast:
            ok = name(entity) in look
            add("C-LOOK-REQ", PASS if ok else FAIL, scene=scene, shot=shot, subject=name(entity),
                detail="" if ok else "no LOOK line names this character", evidence="frames.sentPrompt (LOOK)")
            add("C-HAIR-IMG", OWNER, scene=scene, shot=shot, subject=name(entity), model=_model_answer(frame),
                evidence="frames.imageUrl")
            add("C-OUTFIT-IMG", OWNER, scene=scene, shot=shot, subject=name(entity), model=_model_answer(frame),
                evidence="frames.imageUrl")
        # B-BIND / B-WALL.
        binding = trace.get("binding") or {}
        if not binding:
            add("B-BIND", NOT_RECORDED, scene=scene, shot=shot, evidence="frames.envTrace.binding")
        else:
            add("B-BIND", PASS if binding.get("status") == "ok" else FAIL, scene=scene, shot=shot,
                detail="" if binding.get("status") == "ok" else f"{binding.get('status')}: {binding.get('code')}",
                evidence="frames.envTrace.binding")
        faced = (frame.get("roomSet") or {}).get("faced")
        views = [((b.get("picture") or {}).get("view")) for b in trace.get("backgrounds") or []]
        if not faced or not any(views):
            add("B-WALL", NOT_RECORDED, scene=scene, shot=shot,
                detail="no solved wall (roomSet.faced) or no recorded view", evidence="frames.roomSet, envTrace")
        else:
            ok = faced in views
            add("B-WALL", PASS if ok else FAIL, scene=scene, shot=shot, subject=str(faced),
                detail="" if ok else f"faces {faced}; pictures sent: {views}", evidence="frames.roomSet, envTrace")
        # S-STAGING.
        for media, doc in (("keyframe", frame), ("clip", clip)):
            if doc is None:
                continue
            status = ((doc.get("envTrace") or {}).get("staging") or {}).get("status")
            if status is None:
                add("S-STAGING", NOT_RECORDED, scene=scene, shot=shot, subject=media, evidence=f"{media}.envTrace")
            else:
                add("S-STAGING", PASS if status == "sent" else FAIL, scene=scene, shot=shot, subject=media,
                    detail="" if status == "sent" else f"staging {status}", evidence=f"{media}.envTrace.staging")
        # S-CLIP-CHECKS.
        if clip is not None:
            checks = clip.get("clipChecks")
            if not isinstance(checks, dict) or "flags" not in checks:
                add("S-CLIP-CHECKS", NOT_RECORDED, scene=scene, shot=shot, detail="clip checks were not run (D3: off)",
                    evidence="clips.clipChecks")
            else:
                flags = checks.get("flags") or []
                add("S-CLIP-CHECKS", FAIL if flags else PASS, scene=scene, shot=shot, detail=", ".join(flags),
                    evidence="clips.clipChecks")

    # B-KITCHEN-SAME / B-KITCHEN-IMG: one row for the morning / night pair.
    backgrounds: dict[str, set[tuple[str, str]]] = {k: set() for k in kitchen_scenes}
    for frame in frames:
        scene = _scene(frame, scene_map)
        if scene in backgrounds:
            for b in (frame.get("envTrace") or {}).get("backgrounds") or []:
                backgrounds[scene].add((str(b.get("assetId")), str((b.get("picture") or {}).get("imageRef"))))
    pair = " / ".join(kitchen_scenes)
    if not all(backgrounds.values()):
        add("B-KITCHEN-SAME", NOT_RECORDED, scene=pair, detail="a kitchen scene has no recorded background",
            evidence="frames.envTrace.backgrounds")
    else:
        assets = [{a for a, _ in backgrounds[k]} for k in kitchen_scenes]
        same = len(set.union(*assets)) == 1 and all(assets)
        pictures = sorted({p for k in kitchen_scenes for _, p in backgrounds[k]})
        add("B-KITCHEN-SAME", PASS if same else FAIL, scene=pair,
            detail=f"backgrounds {sorted(set.union(*assets))}; {len(pictures)} picture(s)",
            evidence="frames.envTrace.backgrounds")
    add("B-KITCHEN-IMG", OWNER, scene=pair, evidence="frames.imageUrl of both scenes")

    # B-MUST-STAY: only from an approved list.
    if not must_stay["approved"]:
        add("B-MUST-STAY", BLOCKED, scene=pair, detail=(
            f"the kitchen must-stay list is {must_stay.get('status')!r}, not approved by the owner (D11 condition 3): "
            "not used as an oracle"), evidence="scripts/rc3_benchmark/inputs/kitchen_must_stay.draft.json")
    else:
        for frame in frames:
            if _scene(frame, scene_map) in kitchen_scenes:
                for obj in must_stay.get("objects") or []:
                    rows.append({**{c: "" for c in COLUMNS}, "pass": pass_id, "measure": "B-MUST-STAY",
                                 "outcome": "B", "measurable": "yes", "kind": "owner",
                                 "scene": _scene(frame, scene_map) or "", "shot": str(frame.get("shotId")),
                                 "subject": f"{obj['id']} {obj['name']}", "evidence": "frames.imageUrl"})

    for key in sorted({s["key"] for s in definition["scenes"]}):
        add("S-FLOW-IMG", OWNER, scene=key, evidence="clips.videoUrl, in shot order")
    for gap in GAPS:
        add(gap["id"], GAP, detail="no suitable authorized material yet (D11 condition 2)")
    return rows


def summarize(data: dict[str, Any], rows: list[dict[str, str]], must_stay: dict[str, Any]) -> dict[str, Any]:
    measures: dict[str, dict[str, Any]] = {}
    for m in (*MEASURES, *GAPS):
        mine = [r for r in rows if r["measure"] == m["id"]]
        counts: dict[str, int] = {}
        for r in mine:
            label = r["value"] or "to score"
            counts[label] = counts.get(label, 0) + 1
        measures[m["id"]] = {"outcome": m["outcome"], "measurable": m["measurable"], "kind": m["kind"],
                             "rows": len(mine), "values": dict(sorted(counts.items()))}
    manifest = data["manifest"]
    return {
        "schema": "mithril-benchmark-score/v1", "pass": manifest["pass"], "material": manifest["material"],
        "slice": bslice.definition(), "synthetic": bool(manifest.get("synthetic")), "inputs": data["inputs"],
        "mustStay": {"status": must_stay.get("status"), "approved": must_stay["approved"],
                     "sha256": must_stay["sha256"]},
        "frames": len([f for f in data["frames"] if _scene(f, manifest["sceneMap"])]),
        "clips": len([c for c in data["clips"] if _scene(c, manifest["sceneMap"])]),
        "outsideSlice": len(data["frames"]) + len(data["clips"])
        - len([d for d in (*data["frames"], *data["clips"]) if _scene(d, manifest["sceneMap"])]),
        "measures": measures,
    }


def sheet_csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def report_md(summary: dict[str, Any]) -> str:
    lines = [f"# Benchmark pass {summary['pass']} (dry run, no provider call)", "",
             f"- Material: {summary['material']}; slice {summary['slice']['id']}; "
             f"{summary['frames']} keyframes, {summary['clips']} clips in the slice; {summary['outsideSlice']} "
             "documents outside it were left out.",
             f"- Synthetic pass: {'yes (placeholder pictures; owner rows cannot be scored)' if summary['synthetic'] else 'no'}.",
             f"- Kitchen must-stay list: **{summary['mustStay']['status']}**"
             + ("" if summary["mustStay"]["approved"] else ", not approved: B-MUST-STAY is blocked, not scored."),
             "", "| Measure | Outcome | Measurable | Kind | Rows | Values |", "|---|---|---|---|---|---|"]
    for mid, m in summary["measures"].items():
        values = ", ".join(f"{k}: {v}" for k, v in m["values"].items())
        lines.append(f"| {mid} | {m['outcome']} | {m['measurable']} | {m['kind']} | {m['rows']} | {values} |")
    lines += ["", "`auto` rows are computed from the recorded documents. `owner` rows wait for the owner's score in "
              "`ownerScore`; `modelAnswer` is an uncalibrated vision model's answer, never a score. `gap` rows are "
              "not measurable on QA-S1 (D11 condition 2).", ""]
    return "\n".join(lines)


def dry_run(folder: Path, out: Path, must_stay_path: Path = MUST_STAY) -> dict[str, Any]:
    data = load_pass(folder)
    must_stay = must_stay_list(must_stay_path)
    rows = rows_for(data, must_stay)
    summary = summarize(data, rows, must_stay)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scoring_sheet.csv").write_text(sheet_csv(rows), encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                      encoding="utf-8")
    (out / "REPORT.md").write_text(report_md(summary), encoding="utf-8")
    return summary


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Two scored passes of the same slice, measure by measure."""
    if a["slice"]["id"] != b["slice"]["id"]:
        raise PassRefused("the passes score different slices")
    out = {}
    for mid in sorted(set(a["measures"]) | set(b["measures"])):
        va, vb = (a["measures"].get(mid) or {}).get("values"), (b["measures"].get(mid) or {}).get("values")
        if va != vb:
            out[mid] = {a["pass"]: va, b["pass"]: vb}
    return {"slice": a["slice"]["id"], "passes": [a["pass"], b["pass"]], "differences": out}
