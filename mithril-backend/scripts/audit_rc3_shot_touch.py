#!/usr/bin/env python
"""
Read-only audit for #1027 (spec section 7, plan step 1): how much does one upstream change touch?

No writes, no provider calls, no spend. Walks every RC3 run:

  projects/{p}/rc3Runs/{r}                          script, edits (#995 beat edits)
  .../directions/{d}                                direction.shots, assetSources, edits (#996)
  .../directions/{d}/storyboards/{s}                storyboard.frames[], frames/{shot} docs
  .../storyboards/{s}/videoPlans/{plan}             plan.jobs[], generation.jobs[]

Reports:
  (a) shots touched per edit type, as a share of the direction's shots
      - a #995 beat edit: shots whose primary_beat_ids hold the beat
      - a #996 shot edit: the shot, plus its neighbours when entry_state / exit_state changed
      - a sheet redraw: frames whose recorded references hold the asset
  (b) how often a later storyboard / plan in the same run has a byte-identical frame / prompt
      for a shot (frame: prompt + references + stylePrompt + aspectRatio;
      clip: provider prompt + duration)
  (c) the S8 echo shares, word rule from audit_rc3_prompt_frame_echo.py (>= 0.5 = echo)
      - S3: content words of a shot's beat text found in its direction text
      - S5: content words of a direction shot's text found in its frame text
      with the language of each side, so a cross-language pair is visible.

S8: an echo share of 30% of shots or fewer means the note only warns; above 30% it blocks.

Usage:
    python scripts/audit_rc3_shot_touch.py --env-file sandbox/.env
    python scripts/audit_rc3_shot_touch.py --env-file sandbox/.env --verbose
    python scripts/audit_rc3_shot_touch.py --env-file sandbox/.env --sample 20
"""

import argparse
import asyncio
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from audit_rc3_prompt_frame_echo import ECHO_THRESHOLD, echo_share, language  # noqa: E402

BLOCK_AT = 30.0
DIRECTION_TEXT_FIELDS = (
    "purpose", "entry_state", "exit_state", "camera_movement", "focus", "composition", "audio_intent",
)
STATE_FIELDS = {"entry_state", "exit_state"}


def beat_map(script: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        b.get("beat_id"): b
        for scene in (script or {}).get("scenes") or []
        for b in scene.get("beats") or []
    }


def beat_text(beats: dict[str, dict[str, Any]], shot: dict[str, Any]) -> str:
    """Beat prose only: IDs and speaker refs are not words the direction should echo."""
    return "\n".join(
        str((beats.get(beat_id) or {}).get("text", "")) for beat_id in shot.get("primary_beat_ids") or []
    )


def shot_text(shot: dict[str, Any]) -> str:
    parts = [str(shot.get(f) or "") for f in DIRECTION_TEXT_FIELDS]
    parts += [str(a.get("instruction") or "") for a in shot.get("acting") or []]
    return "\n".join(parts)


def frame_text(frame: dict[str, Any]) -> str:
    return f"{frame.get('start_state', '')}\n\n{frame.get('visual_instruction', '')}"


def pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def refs_key(refs: Any) -> tuple:
    return tuple((r.get("assetId"), r.get("imageRef")) for r in refs or [])


class Stats:
    def __init__(self) -> None:
        self.beat_edits = 0
        self.beat_touch: list[float] = []
        self.shot_edits = 0
        self.shot_touch: list[float] = []
        self.sheet_assets = 0
        self.sheet_touch: list[float] = []
        self.frame_pairs = self.frame_same = 0
        self.clip_pairs = self.clip_same = 0
        self.s3 = Counter()
        self.s5 = Counter()
        self.s3_langs: Counter = Counter()
        self.s5_langs: Counter = Counter()
        self.s3_pairs: list[tuple[str, str, str, float]] = []
        self.s5_pairs: list[tuple[str, str, str, float]] = []


def mean(xs: list[float]) -> str:
    return f"{100 * sum(xs) / len(xs):.1f}%" if xs else "n/a"


async def audit(verbose: bool, sample: int) -> None:
    from app.services.firestore import get_db

    db = get_db()
    st = Stats()
    runs = directions = 0

    async for run_snap in db.collection_group("rc3Runs").stream():
        run = run_snap.to_dict() or {}
        script = run.get("script") or {}
        beats = beat_map(script)
        runs += 1

        beat_edit_ids = {
            e.get("beatId") for e in run.get("edits") or [] if e.get("kind") == "edit" and e.get("beatId")
        }

        # frames per storyboard across the run, in creation order, for (b)
        frames_by_shot: dict[str, list[tuple[Any, tuple]]] = {}
        clips_by_shot: dict[str, list[tuple[Any, tuple]]] = {}

        async for dir_snap in run_snap.reference.collection("directions").stream():
            ddoc = dir_snap.to_dict() or {}
            direction = ddoc.get("direction") or {}
            shots = direction.get("shots") or []
            if not shots:
                continue
            directions += 1
            n = len(shots)

            # (a) beat edits
            for beat_id in beat_edit_ids:
                touched = sum(1 for s in shots if beat_id in (s.get("primary_beat_ids") or []))
                st.beat_edits += 1
                st.beat_touch.append(touched / n)

            # (a) direction shot edits: group records per shot, neighbours when a state moved
            by_shot: dict[str, set[str]] = {}
            for e in ddoc.get("edits") or []:
                if e.get("kind") == "edit" and e.get("shotId"):
                    by_shot.setdefault(e["shotId"], set()).add(e.get("field"))
            order = [s.get("shot_id") for s in shots]
            for shot_id, fields in by_shot.items():
                touched = {shot_id}
                if fields & STATE_FIELDS and shot_id in order:
                    i = order.index(shot_id)
                    if "entry_state" in fields and i > 0:
                        touched.add(order[i - 1])
                    if "exit_state" in fields and i < n - 1:
                        touched.add(order[i + 1])
                st.shot_edits += 1
                st.shot_touch.append(len(touched) / n)

            # (c) S3: beat text vs direction text, per shot
            for shot in shots:
                bt, dt = beat_text(beats, shot), shot_text(shot)
                share = echo_share(bt, dt)
                if share is None:
                    continue
                key = (language(bt), language(dt))
                st.s3_langs[key] += 1
                st.s3["total"] += 1
                if share >= ECHO_THRESHOLD:
                    st.s3["echo"] += 1
                st.s3_pairs.append((dir_snap.reference.path, shot.get("shot_id"), bt, share))
                if verbose:
                    print(f"  S3 {dir_snap.reference.path} {shot.get('shot_id')}: {share:.2f} {key}")

            shot_by_id = {s.get("shot_id"): s for s in shots}

            async for sb_snap in dir_snap.reference.collection("storyboards").stream():
                frame_docs = {
                    f.id: f.to_dict() or {} async for f in sb_snap.reference.collection("frames").stream()
                }
                sb_doc = sb_snap.to_dict() or {}
                created = sb_doc.get("createdAt")
                sb_frames = {
                    f.get("shot_id"): f for f in (sb_doc.get("storyboard") or {}).get("frames") or []
                }

                # (a) sheet redraw: share of this storyboard's frames per asset used
                asset_use: Counter = Counter()
                for fd in frame_docs.values():
                    for r in fd.get("references") or []:
                        asset_use[r.get("assetId")] += 1
                if frame_docs:
                    for asset_id, uses in asset_use.items():
                        st.sheet_assets += 1
                        st.sheet_touch.append(uses / len(frame_docs))

                for shot_id, fd in frame_docs.items():
                    frame = sb_frames.get(shot_id) or {}
                    # (b) frame identity across storyboards
                    key = (
                        fd.get("prompt"), refs_key(fd.get("references")),
                        fd.get("stylePrompt"), fd.get("aspectRatio"),
                    )
                    if fd.get("prompt"):
                        frames_by_shot.setdefault(shot_id, []).append((created, key))
                    # (c) S5: direction shot text vs frame text
                    shot = shot_by_id.get(shot_id)
                    if shot and frame:
                        dt, ft = shot_text(shot), frame_text(frame)
                        share = echo_share(dt, ft)
                        if share is not None:
                            lk = (language(dt), language(ft))
                            st.s5_langs[lk] += 1
                            st.s5["total"] += 1
                            if share >= ECHO_THRESHOLD:
                                st.s5["echo"] += 1
                            st.s5_pairs.append((sb_snap.reference.path, shot_id, dt + "\n--- FRAME ---\n" + ft, share))
                            if verbose:
                                print(f"  S5 {sb_snap.reference.path} {shot_id}: {share:.2f} {lk}")

                async for plan_snap in sb_snap.reference.collection("videoPlans").stream():
                    pdoc = plan_snap.to_dict() or {}
                    pcreated = pdoc.get("createdAt")
                    durations = {
                        j["shot_ids"][0]: j.get("duration_sec") or j.get("durationSec")
                        for j in (pdoc.get("plan") or {}).get("jobs") or []
                        if j.get("shot_ids")
                    }
                    prompts = {
                        j.get("job_id"): j.get("provider_prompt") or ""
                        for j in (pdoc.get("generation") or {}).get("jobs") or []
                    }
                    for j in (pdoc.get("plan") or {}).get("jobs") or []:
                        if not j.get("shot_ids") or not prompts.get(j.get("job_id")):
                            continue
                        sid = j["shot_ids"][0]
                        clips_by_shot.setdefault(sid, []).append(
                            (pcreated, (prompts[j["job_id"]], durations.get(sid)))
                        )

        # (b) compare each later doc with the one before it, per shot
        for series, same_counter in ((frames_by_shot, "frame"), (clips_by_shot, "clip")):
            for entries in series.values():
                entries.sort(key=lambda x: str(x[0]))
                for prev, cur in zip(entries, entries[1:]):
                    if same_counter == "frame":
                        st.frame_pairs += 1
                        st.frame_same += prev[1] == cur[1]
                    else:
                        st.clip_pairs += 1
                        st.clip_same += prev[1] == cur[1]

    print(f"\nruns: {runs}, directions with shots: {directions}")
    print("\n(a) shots touched per edit (share of the direction's shots, mean)")
    print(f"  #995 beat edits:        {st.beat_edits:4d}  mean {mean(st.beat_touch)}")
    print(f"  #996 direction edits:   {st.shot_edits:4d}  mean {mean(st.shot_touch)}")
    print(f"  sheet redraws (assets): {st.sheet_assets:4d}  mean {mean(st.sheet_touch)} of frames use one")
    print("  baseline today: 100% of shots stale on any of these")

    print("\n(b) byte-identical re-runs (later vs previous, same shot, same run)")
    print(f"  frames: {st.frame_same}/{st.frame_pairs} ({pct(st.frame_same, st.frame_pairs)})")
    print(f"  clips:  {st.clip_same}/{st.clip_pairs} ({pct(st.clip_same, st.clip_pairs)})")

    for name, counter, langs, label in (
        ("S3", st.s3, st.s3_langs, "beat text found in direction text"),
        ("S5", st.s5, st.s5_langs, "direction text found in frame text"),
    ):
        total, echo = counter["total"], counter["echo"]
        share = (100 * echo / total) if total else 0.0
        print(f"\n(c) {name}: {label} (share >= {ECHO_THRESHOLD})")
        print(f"  shots measured {total}, echoing {echo} ({pct(echo, total)})")
        for (a, b), k in sorted(langs.items()):
            print(f"  {a} -> {b}: {k}")
        mismatch = sum(k for (a, b), k in langs.items() if a != b)
        print(f"  cross-language pairs (overlap unreliable): {mismatch}")
        if total:
            print(f"  threshold {BLOCK_AT:.0f}% -> {'BLOCK' if share > BLOCK_AT else 'WARN only'}")
            if mismatch > total / 2:
                print("  most pairs cross-language: hand-read the sample instead of trusting the number")

    if sample:
        random.seed(1027)
        for name, pairs in (("S3", st.s3_pairs), ("S5", st.s5_pairs)):
            if not pairs:
                continue
            print(f"\n--- {name}: {min(sample, len(pairs))} random pairs for hand-marking ---")
            for path, shot_id, text, share in random.sample(pairs, min(sample, len(pairs))):
                print(f"\n{path} {shot_id} (share {share:.2f})\nSOURCE: {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 per-shot touch audit (read-only).")
    parser.add_argument("--verbose", action="store_true", help="Print every measured shot")
    parser.add_argument("--sample", type=int, default=0, help="Print N random pairs per echo check")
    parser.add_argument("--env-file", default=None, help="Read Firestore settings from this dotenv")
    args = parser.parse_args()

    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.verbose, args.sample))


if __name__ == "__main__":
    main()
