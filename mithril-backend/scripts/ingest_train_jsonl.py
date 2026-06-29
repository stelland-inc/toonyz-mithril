"""Ingest the hand-labeled storyboard train.jsonl as an L3 *style-supplement* layer
into the mithril_examples ChromaDB collection.

This does NOT replace the D1/D2 records produced by the pipeline. Each shot becomes a
PD-approved RAG exemplar that the storyboard / direction prompts already retrieve and
inject as a "참고용" (for-reference) block on top of the D1/D2-driven base generation —
i.e. it nudges output toward the desired style (보완), it does not filter or override.

train.jsonl schema (one scene per line):
    scene_id, work, split
    story: { input (raw prose), output (synopsis) }
    shots: [ { shot_id, input{...}, output{...} } ]   # input == output

Usage:
    python -m scripts.ingest_train_jsonl /path/to/train.jsonl
    python -m scripts.ingest_train_jsonl train.jsonl --no-classify   # skip Gemini taxonomy
    python -m scripts.ingest_train_jsonl train.jsonl --limit 20 --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.config import get_settings
from app.services.examples import add_example, classify_shot

settings = get_settings()

# --- Genre map (provided by PD) ----------------------------------------------
# Keyed by the *normalized* work prefix; resolve_genre() matches by longest prefix
# so suffixes like "_001-010", "1-10", "_20260601" don't need separate entries.
GENRE_MAP: dict[str, str] = {
    "anicenter": "romance fantasy",
    "aren": "fantasy",
    "devilhunt": "martial arts",
    "dirtysign": "romance",
    "forest": "fantasy",
    "galatea": "romance",
    "geomma": "martial arts",
    "great": "fantasy",
    "grf": "martial arts",
    "guest": "romance",
    "life": "romance fantasy",
    "nanggunnim": "romance",
    "oyl": "BL",
    "quest": "fantasy",
    "saintofsword": "fantasy",
    # extras for future data not present in this file
    "see_ghost": "fantasy",
    "suwan15": "romance",
    "unnie": "romance",
    "youhateme": "romance fantasy",
}


def resolve_genre(work: str) -> str:
    """Match a work string (e.g. 'geomma1_01-10') to a GENRE_MAP key by longest prefix."""
    candidates = [k for k in GENRE_MAP if work.startswith(k)]
    if not candidates:
        return ""
    return GENRE_MAP[max(candidates, key=len)]


# --- Vocab normalization (train.jsonl enums -> readable labels) ---------------
SHOT_SIZE_MAP: dict[str, str] = {
    "extreme_wide": "Extreme wide shot",
    "wide": "Wide shot",
    "full": "Full shot",
    "medium": "Medium shot",
    "closeup": "Close-up",
    "extreme_closeup": "Extreme close-up",
}

CAMERA_ANGLE_MAP: dict[str, str] = {
    "eye_level": "eye level",
    "low_angle": "low angle (aori)",
    "high_angle": "high angle",
    "overhead": "overhead (bird's eye)",
    "dutch_angle": "dutch angle",
}

CAMERA_MOVEMENT_MAP: dict[str, str] = {
    "static": "static",
    "zoom_in": "zoom in",
    "zoom_out": "zoom out",
    "dolly_in": "dolly in",
    "dolly_out": "dolly out",
    "pan": "pan",
    "tilt": "tilt",
    "handheld": "handheld",
}


def _map(table: dict[str, str], value: str) -> str:
    return table.get(value, value or "")


# Placeholder values the labelers used for "no character / no expression" shots.
# Treated as empty so they don't pollute key_pose (e.g. "none — none / 표정: none").
_NONE_VALUES = {"none", "n/a", "na", "null", "없음", "해당없음", "-"}


def _clean(value) -> str:
    """Strip a field and drop labeler placeholders like 'none'/'없음'."""
    s = (value or "").strip()
    return "" if s.lower() in _NONE_VALUES else s


def compose_key_pose(shot: dict) -> str:
    """Fold train.jsonl's rich descriptive fields into a single key_pose string.

    This is the part D1 flattens — character action + expression + background — and the
    descriptive richness we most want surfaced as style guidance.
    """
    parts: list[str] = []
    character = _clean(shot.get("character"))
    action = _clean(shot.get("character_action"))
    expr = _clean(shot.get("facial_expression"))
    bg = _clean(shot.get("background"))
    if character or action:
        parts.append(" — ".join(p for p in (character, action) if p))
    if expr:
        parts.append(f"표정: {expr}")
    if bg:
        parts.append(f"배경: {bg}")
    return " / ".join(parts)


def ingest_file(
    path: Path,
    *,
    classify: bool,
    limit: int | None,
    dry_run: bool,
) -> tuple[int, int]:
    api_key = settings.gemini_api_key
    if not api_key and (classify or not dry_run):
        raise SystemExit(
            "GEMINI_API_KEY is required (embeddings + classify). Set it in mithril-backend/.env"
        )

    imported = skipped = 0

    # Pre-parse so we know the totals up front (for the progress bar).
    scenes = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    total_shots = sum(len(s.get("shots", [])) for s in scenes)
    target = min(total_shots, limit) if limit else total_shots

    mode = "DRY-RUN" if dry_run else ("classify+embed" if classify else "embed-only")
    eta_note = "  (classify makes each shot a Gemini call — expect ~1-2s/shot)" if classify and not dry_run else ""
    print(f"Ingesting {target} of {total_shots} shots from {len(scenes)} scenes "
          f"[mode: {mode}]{eta_note}", flush=True)
    start = time.monotonic()
    seen = set()  # warn once per work missing a genre

    def progress() -> None:
        done = imported + skipped
        elapsed = time.monotonic() - start
        rate = done / elapsed if elapsed > 0 else 0
        remaining = (target - done) / rate if rate > 0 else 0
        pct = (done / target * 100) if target else 100
        sys.stdout.write(
            f"\r  [{done}/{target}] {pct:5.1f}% | ok={imported} skip={skipped} "
            f"| {elapsed:5.0f}s elapsed | ETA {remaining:5.0f}s   "
        )
        sys.stdout.flush()

    for scene in scenes:
        work = scene.get("work", "")
        scene_id = scene.get("scene_id", "")
        genre = resolve_genre(work)
        scene_summary = (scene.get("story", {}).get("output") or "").strip()

        if not genre and work not in seen:
            seen.add(work)
            print(f"\n  ! no genre for work '{work}' — ingesting genre-agnostic", flush=True)

        for shot in scene.get("shots", []):
            shot_id = shot.get("shot_id", "")
            spec = shot.get("input", {}) or shot.get("output", {})  # input == output
            if not spec:
                skipped += 1
                continue

            key_line = _clean(spec.get("dialogue_or_subtitle"))
            shot_type = _map(SHOT_SIZE_MAP, spec.get("shot_size", ""))
            angle = _map(CAMERA_ANGLE_MAP, spec.get("camera_angle", ""))
            movement = _map(CAMERA_MOVEMENT_MAP, spec.get("camera_movement", ""))
            key_pose = compose_key_pose(spec)
            sound = _clean(spec.get("sound_direction"))

            taxonomy: dict = {}
            hook_strength = 3
            if classify:
                taxonomy = classify_shot(
                    scene_summary=scene_summary,
                    key_line=key_line,
                    transition_note="",
                    structure_slot="",
                    api_key=api_key,
                )
                hook_strength = taxonomy.get("hook_strength") or 3

            structure_slot = taxonomy.get("hook_type_en") or "shot"
            example_id = f"train_{work}_{shot_id}"

            if dry_run:
                print(
                    f"  [dry] {example_id} | {genre} | {structure_slot} | "
                    f"{shot_type}/{angle}/{movement} | hook={hook_strength}",
                    flush=True,
                )
                imported += 1
            else:
                try:
                    add_example(
                        example_id=example_id,
                        genre=genre,
                        project_id=work,
                        structure_slot=structure_slot,
                        adaptation_action="visualize",
                        scene_summary=scene_summary,
                        key_line=key_line,
                        transition_note="",
                        hook_strength=hook_strength,
                        approved_by="train_jsonl_import",
                        api_key=api_key,
                        mg_scene_type=taxonomy.get("mg_scene_type", ""),
                        mg_direction=taxonomy.get("mg_direction", ""),
                        hook_type_en=taxonomy.get("hook_type_en", ""),
                        hook_definition=taxonomy.get("hook_definition", ""),
                        shot_type=shot_type,
                        angle=angle,
                        movement=movement,
                        key_pose=key_pose,
                        sound=sound,
                    )
                    imported += 1
                except Exception as exc:  # never let one bad shot abort the run
                    print(f"\n  ! failed {example_id}: {exc}", flush=True)
                    skipped += 1

            if not dry_run and (imported + skipped) % 5 == 0:
                progress()

            if limit is not None and imported >= limit:
                if not dry_run:
                    progress()
                    print(flush=True)
                return imported, skipped

    if not dry_run:
        progress()
        print(flush=True)
    return imported, skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Ingest train.jsonl storyboard labels into the mithril_examples RAG store (L3 style supplement)."
    )
    parser.add_argument("path", help="Path to train.jsonl")
    parser.add_argument(
        "--no-classify",
        action="store_true",
        help="Skip Gemini classify_shot (no mg/hook taxonomy; faster/free, slot-filtered retrieval falls back).",
    )
    parser.add_argument("--limit", type=int, default=None, help="Stop after N shots (for testing).")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be ingested without writing.")
    args = parser.parse_args()

    t0 = time.monotonic()
    imp, skp = ingest_file(
        Path(args.path),
        classify=not args.no_classify,
        limit=args.limit,
        dry_run=args.dry_run,
    )
    print(f"✓ Done: {imp} ingested, {skp} skipped in {time.monotonic() - t0:.0f}s.", flush=True)
