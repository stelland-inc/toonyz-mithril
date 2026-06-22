"""Build and seed genre-level production templates into Firestore.

Usage:
    python -m scripts.build_templates /path/to/DEV_JASON/
    python -m scripts.build_templates /path/to/DEV_JASON/ --genre fantasy
"""

import argparse
import asyncio
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from app.services.datasets.taxonomy import HOOK_TAXONOMY, MG_TAXONOMY
from app.services.firestore import get_db, normalize_genre


# ---------------------------------------------------------------------------
# ID extraction from visual_focus
# ---------------------------------------------------------------------------

def _extract_ids(visual_focus: str) -> tuple[str, str]:
    """Return (mg_id, hook_id) extracted from a visual_focus string.

    Only returns IDs that are valid keys in their respective taxonomies.
    Returns empty strings when a match is absent or unknown.
    """
    mg_id = ""
    hook_id = ""
    if not visual_focus:
        return mg_id, hook_id

    mg_match = re.search(r"MG_\w+", visual_focus)
    if mg_match and mg_match.group() in MG_TAXONOMY:
        mg_id = mg_match.group()

    hook_match = re.search(r"hook:(H\w+)", visual_focus)
    if hook_match and hook_match.group(1) in HOOK_TAXONOMY:
        hook_id = hook_match.group(1)

    return mg_id, hook_id


# ---------------------------------------------------------------------------
# Per-file extraction
# ---------------------------------------------------------------------------

def _parse_hook_strength(reason: str) -> int:
    """Return 5 or 4 from a reason_for_selection string, or 0 if absent."""
    if "hook_strength=5/5" in reason:
        return 5
    if "hook_strength=4/5" in reason:
        return 4
    return 0


def _load_heldout_ids(split_path: str | Path) -> frozenset[str]:
    raw = json.loads(Path(split_path).read_text(encoding="utf-8"))
    return frozenset(raw.get("heldout_project_ids", []))


def extract_rows(json_path: Path) -> list[dict]:
    """Read one dataset JSON file and return quality-filtered row dicts.

    Each returned dict contains:
        genre, structure_slot, hook_strength,
        clip_index, arc_position,
        mg_id, hook_id,
        shot_type, angle, movement, technique, color_hex

    clip_index is the row's raw position within the source file's video
    structure map; arc_position is that index normalized to 0.0-1.0 so the
    narrative position is comparable across files of different lengths.
    """
    data = json.loads(json_path.read_text(encoding="utf-8"))
    genre = data.get("genre", "general")
    tabs = data.get("tabs", {})

    vmap_key = next((k for k in tabs if "10_VIDEO_STRUCTURE_MAP" in k), None)
    if not vmap_key:
        return []

    rows = tabs[vmap_key].get("data", [])
    denom = max(1, len(rows) - 1)

    results = []
    for clip_index, row in enumerate(rows):
        reason = row.get("reason_for_selection", "")
        if "adaptation_priority=high" not in reason:
            continue
        strength = _parse_hook_strength(reason)
        if strength == 0:
            continue

        structure_slot = row.get("structure_slot", "").upper().strip()
        if not structure_slot:
            continue

        vf = row.get("visual_focus", "")
        mg_id, hook_id = _extract_ids(vf)

        arc_position = clip_index / denom

        results.append({
            "genre": genre,
            "structure_slot": structure_slot,
            "hook_strength": strength,
            "clip_index": clip_index,
            "arc_position": arc_position,
            "mg_id": mg_id,
            "hook_id": hook_id,
            "shot_type": row.get("shot_type", ""),
            "angle": row.get("angle", ""),
            "movement": row.get("movement", ""),
            "technique": row.get("technique", ""),
            "color_hex": row.get("color_hex", ""),
        })

    return results


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------

def _modal_value(values: list[str]) -> str:
    """Return the most frequent non-empty value, or empty string."""
    counts = Counter(v for v in values if v)
    if not counts:
        return ""
    return counts.most_common(1)[0][0]


def _weighted_modal_id(entries: list[tuple[str, int]], valid_keys: set) -> str:
    """Return the ID with the highest weighted vote count.

    Each (id, weight) pair contributes `weight` votes.
    Only IDs in `valid_keys` are considered; unknowns are ignored.
    Returns empty string if no valid IDs are present.
    """
    votes: dict[str, int] = defaultdict(int)
    for id_val, weight in entries:
        if id_val and id_val in valid_keys:
            votes[id_val] += weight
    if not votes:
        return ""
    return max(votes, key=lambda k: votes[k])


def _slot_order(genre_rows: list[dict]) -> list[str]:
    """Return the ordered list of unique structure_slots for a genre.

    Slots are ordered by ascending median normalized arc position
    (``arc_position``, the fraction of the way through each source file at
    which the slot appears). Early narrative beats therefore sort first.
    Ties (equal median positions) preserve first-seen order via Python's
    stable sort, giving a deterministic result.
    """

    seen_order: list[str] = []
    seen_set: set[str] = set()
    slot_positions: dict[str, list[float]] = defaultdict(list)

    for row in genre_rows:
        slot = row["structure_slot"]
        slot_positions[slot].append(row["arc_position"])
        if slot not in seen_set:
            seen_set.add(slot)
            seen_order.append(slot)

    seen_order.sort(key=lambda s: statistics.median(slot_positions[s]))
    return seen_order


# ---------------------------------------------------------------------------
# Build template for one genre
# ---------------------------------------------------------------------------

def build_genre_template(genre: str, rows: list[dict]) -> list[dict]:
    """Aggregate rows for one genre into an ordered list of slot dicts."""
    # Group rows by structure_slot
    by_slot: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_slot[row["structure_slot"]].append(row)

    # Determine slot order
    ordered_slots = _slot_order(rows)

    mg_valid = set(MG_TAXONOMY.keys())
    hook_valid = set(HOOK_TAXONOMY.keys())

    slots = []
    for order, slot_name in enumerate(ordered_slots):
        slot_rows = by_slot[slot_name]

        # Weighted mg_id / hook_id
        mg_entries = [(r["mg_id"], r["hook_strength"]) for r in slot_rows]
        hook_entries = [(r["hook_id"], r["hook_strength"]) for r in slot_rows]
        mg_id = _weighted_modal_id(mg_entries, mg_valid)
        hook_id = _weighted_modal_id(hook_entries, hook_valid)

        # target_hook_strength: median, floored, minimum 3
        strengths = [r["hook_strength"] for r in slot_rows]
        target_strength = max(3, int(statistics.median(strengths)))

        # Camera fields: plain modal
        shot_type = _modal_value([r["shot_type"] for r in slot_rows])
        angle = _modal_value([r["angle"] for r in slot_rows])
        movement = _modal_value([r["movement"] for r in slot_rows])
        technique = _modal_value([r["technique"] for r in slot_rows])
        color_hex = _modal_value([r["color_hex"] for r in slot_rows])

        slots.append({
            "order": order,
            "structure_slot": slot_name,
            "mg_id": mg_id,
            "hook_id": hook_id,
            "target_hook_strength": target_strength,
            "shot_type": shot_type,
            "angle": angle,
            "movement": movement,
            "technique": technique,
            "color_hex": color_hex,
            "notes": "",
        })

    return slots


# ---------------------------------------------------------------------------
# Firestore write (async)
# ---------------------------------------------------------------------------

async def _get_current_version(genre: str) -> int:
    """Read the current version of a production_templates doc, or 0 if absent."""
    db = get_db()
    doc = await db.collection("production_templates").document(genre).get()
    if not doc.exists:
        return 0
    data = doc.to_dict() or {}
    return int(data.get("version", 0))


async def _write_template(genre: str, slots: list[dict], version: int) -> None:
    db = get_db()
    payload = {
        "genre": genre,
        "version": version,
        "updatedBy": "seed_import",
        "slots": slots,
    }
    await db.collection("production_templates").document(genre).set(payload)


async def seed_genre(genre: str, slots: list[dict]) -> int:
    """Write the template to Firestore (idempotent). Returns new version."""
    genre = normalize_genre(genre)  # canonical doc id; matches lookup-time normalization
    current = await _get_current_version(genre)
    new_version = current + 1
    await _write_template(genre, slots, new_version)
    return new_version


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def collect_rows(
    path: Path,
    genre_filter: str | None,
    heldout: frozenset[str] | None = None,
) -> dict[str, list[dict]]:
    """Read all dataset files and return rows grouped by genre.

    Files whose top-level project_id is in *heldout* are skipped entirely
    so held-out titles never contribute to production templates.
    """
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]

    by_genre: dict[str, list[dict]] = defaultdict(list)
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            project_id: str = data.get("project_id", "")
            if heldout and project_id and project_id in heldout:
                print(f"  SKIP (held-out): {f.name} [{project_id}]")
                continue
            rows = extract_rows(f)
        except Exception as exc:
            print(f"  WARNING: failed to parse {f.name}: {exc}")
            continue
        for row in rows:
            g = row["genre"]
            if genre_filter and g != genre_filter:
                continue
            by_genre[g].append(row)

    return by_genre


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aggregate DEV_JASON dataset into Firestore production_templates."
    )
    parser.add_argument(
        "dataset_path",
        help="Path to the DEV_JASON folder (or a single .json file).",
    )
    parser.add_argument(
        "--genre",
        default=None,
        help="Seed only this genre (optional).",
    )
    parser.add_argument(
        "--heldout-split",
        default=None,
        metavar="SPLIT_JSON",
        help="Path to heldout_split.json; files whose project_id is held-out are excluded.",
    )
    args = parser.parse_args()

    path = Path(args.dataset_path)
    if not path.exists():
        parser.error(f"Path does not exist: {path}")

    heldout: frozenset[str] | None = None
    if args.heldout_split:
        heldout = _load_heldout_ids(args.heldout_split)
        if heldout:
            print(f"Held-out filter active: {sorted(heldout)}")

    by_genre = collect_rows(path, args.genre, heldout=heldout)

    if not by_genre:
        print("No qualifying rows found. Nothing to seed.")
        return

    async def _run() -> None:
        summary_parts: list[str] = []
        for genre, rows in sorted(by_genre.items()):
            slots = build_genre_template(genre, rows)
            slot_names = [s["structure_slot"] for s in slots]
            version = await seed_genre(genre, slots)
            print(
                f"{genre}: {len(slots)} slots → "
                f"[{', '.join(slot_names)}]  (version={version})"
            )
            summary_parts.append(f"{genre}={len(slots)} slots")

        print(
            f"\nDone: {len(by_genre)} genre{'s' if len(by_genre) != 1 else ''} seeded "
            f"({', '.join(summary_parts)})"
        )

    asyncio.run(_run())


if __name__ == "__main__":
    main()
