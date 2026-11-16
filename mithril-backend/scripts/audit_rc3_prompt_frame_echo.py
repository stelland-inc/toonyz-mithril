#!/usr/bin/env python
"""
Read-only baseline: does an RC3 clip's `provider_prompt` echo its frame's text? (#1026 S9, plan step 1)

No writes, no provider calls, no spend. Walks every video plan that has a `generation`:

  projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/videoPlans/{plan}   plan + generation
  .../storyboards/{s}  `storyboard.frames[]`                                  start_state, visual_instruction

For each plan job (its first shot is "the shot"), takes the content words of the frame text
(`start_state` + `visual_instruction`, words of 3+ characters, lowercased) and measures the share
found in that job's `provider_prompt`. A shot "echoes" when the share is >= 0.5 (spec S9).
Prints per-plan and overall echo share, plus the language (hangul / latin) of each text so a
cross-language mismatch, where word overlap is meaningless, is visible.

Decision (intent D2): echo share <= 30% of shots -> a frame-text change only warns;
> 30% -> a re-render is refused until the PD saves or keeps the prompt.

Usage:
    python scripts/audit_rc3_prompt_frame_echo.py --env-file sandbox/.env
    python scripts/audit_rc3_prompt_frame_echo.py --env-file sandbox/.env --verbose
    python scripts/audit_rc3_prompt_frame_echo.py --env-file sandbox/.env --sample 20
"""

import argparse
import asyncio
import random
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

ECHO_THRESHOLD = 0.5
_WORD = re.compile(r"\w{3,}", re.UNICODE)
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")


def words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text or "")}


def language(text: str) -> str:
    h = len(_HANGUL.findall(text or ""))
    l = len(_LATIN.findall(text or ""))
    if h == 0 and l == 0:
        return "none"
    return "ko" if h >= l else "en"


def echo_share(frame_text: str, prompt: str) -> float | None:
    """Share of the frame's content words that appear in the prompt; None when the frame has none."""
    frame_words = words(frame_text)
    if not frame_words:
        return None
    return len(frame_words & words(prompt)) / len(frame_words)


async def audit(verbose: bool, sample: int) -> None:
    from app.services.firestore import get_db

    db = get_db()
    frames_cache: dict[str, dict[str, dict[str, Any]]] = {}

    plans = shots_total = shots_echo = no_text = 0
    lang_pairs: dict[tuple[str, str], int] = {}
    pairs: list[tuple[str, str, str, float | None]] = []

    async for plan_snap in db.collection_group("videoPlans").stream():
        doc = plan_snap.to_dict() or {}
        generation = doc.get("generation") or {}
        plan = doc.get("plan") or {}
        if not generation.get("jobs") or not plan.get("jobs"):
            continue
        plans += 1
        sb_ref = plan_snap.reference.parent.parent
        if sb_ref.path not in frames_cache:
            sb_doc = (await sb_ref.get()).to_dict() or {}
            frames_cache[sb_ref.path] = {
                f.get("shot_id"): f for f in (sb_doc.get("storyboard") or {}).get("frames") or []
            }
        frames = frames_cache[sb_ref.path]
        prompts = {j.get("job_id"): j.get("provider_prompt") or "" for j in generation["jobs"]}

        plan_shots = plan_echo = 0
        for job in plan["jobs"]:
            shot_id = job["shot_ids"][0]
            frame = frames.get(shot_id)
            prompt = prompts.get(job["job_id"], "")
            if not frame or not prompt:
                no_text += 1
                continue
            text = f"{frame.get('start_state', '')}\n\n{frame.get('visual_instruction', '')}"
            share = echo_share(text, prompt)
            if share is None:
                no_text += 1
                continue
            plan_shots += 1
            key = (language(text), language(prompt))
            lang_pairs[key] = lang_pairs.get(key, 0) + 1
            pairs.append((plan_snap.reference.path, shot_id, text, share))
            if share >= ECHO_THRESHOLD:
                plan_echo += 1
            if verbose:
                print(f"  {plan_snap.reference.path} {shot_id}: share {share:.2f} frame={key[0]} prompt={key[1]}")
        shots_total += plan_shots
        shots_echo += plan_echo
        pct = (100 * plan_echo / plan_shots) if plan_shots else 0
        print(f"{plan_snap.reference.path}: {plan_echo}/{plan_shots} shots echo ({pct:.0f}%)")

    print(f"\nplans with generation: {plans}")
    print(f"shots measured: {shots_total} (skipped, no frame/prompt/words: {no_text})")
    overall = (100 * shots_echo / shots_total) if shots_total else 0
    print(f"shots echoing frame text (share >= {ECHO_THRESHOLD}): {shots_echo} ({overall:.1f}%)")
    print("language (frame text, provider_prompt) -> shots:")
    for (fl, pl), n in sorted(lang_pairs.items()):
        print(f"  {fl} -> {pl}: {n}")
    mismatch = sum(n for (fl, pl), n in lang_pairs.items() if fl != pl)
    print(f"cross-language pairs (word overlap unreliable): {mismatch}")
    if shots_total:
        branch = "BLOCK (refuse re-render until prompt saved/kept)" if overall > 30 else "WARN only"
        print(f"\nthreshold 30% -> {branch}")
        if mismatch > shots_total / 2:
            print("most pairs cross-language: hand-mark a sample below instead of trusting the number")
    if sample and pairs:
        random.seed(1026)
        print(f"\n--- {min(sample, len(pairs))} random pairs for hand-marking ---")
        for path, shot_id, text, share in random.sample(pairs, min(sample, len(pairs))):
            print(f"\n{path} {shot_id} (share {share:.2f})\nFRAME: {text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 prompt/frame echo baseline (read-only).")
    parser.add_argument("--verbose", action="store_true", help="Print every shot")
    parser.add_argument("--sample", type=int, default=0, help="Print N random frame texts for hand-marking")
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
