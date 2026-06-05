"""Seed a minimal production template for manually testing the per-slot
validation gate (issue #190).

Writes a small template to production_templates/{genre} so the template-driven
storyboard path activates without needing the full dataset builder.

Usage:
    python -m scripts.seed_test_template                 # genre="test", 3 slots
    python -m scripts.seed_test_template --genre fantasy
    python -m scripts.seed_test_template --strict        # target_hook_strength=5 (forces regen)
"""

import argparse
import asyncio

from app.services.firestore import get_db, normalize_genre


def build_doc(genre: str, strict: bool) -> dict:
    floor = 5 if strict else 4
    return {
        "genre": genre,
        "version": 1,
        "updatedBy": "manual_test",
        "slots": [
            {
                "order": 0,
                "structure_slot": "cold_open",
                "mg_id": "MG_I01",
                "hook_id": "H01",
                "target_hook_strength": floor,
                "shot_type": "medium",
                "angle": "front",
                "movement": "slow push-in",
                "technique": "",
                "color_hex": "#101010",
                "notes": "Open on the strongest hook beat.",
            },
            {
                "order": 1,
                "structure_slot": "rising_action",
                "mg_id": "MG_I02",
                "hook_id": "H02",
                "target_hook_strength": floor,
                "shot_type": "wide",
                "angle": "front",
                "movement": "tracking shot",
                "technique": "",
                "color_hex": "#1a1a1a",
                "notes": "Escalate tension.",
            },
            {
                "order": 2,
                "structure_slot": "cliffhanger",
                "mg_id": "MG_I03",
                "hook_id": "H03",
                "target_hook_strength": floor,
                "shot_type": "close",
                "angle": "front",
                "movement": "fixed, locked-off",
                "technique": "",
                "color_hex": "#0d0d0d",
                "notes": "End on an unresolved question.",
            },
        ],
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--genre", default="test")
    parser.add_argument("--strict", action="store_true",
                        help="Set target_hook_strength=5 to force validation failures + regen")
    args = parser.parse_args()

    genre = normalize_genre(args.genre)  # canonical doc id; matches lookup-time normalization
    db = get_db()
    doc = build_doc(genre, args.strict)
    await db.collection("production_templates").document(genre).set(doc)
    print(
        f"Seeded production_templates/{genre} "
        f"({len(doc['slots'])} slots, floor={doc['slots'][0]['target_hook_strength']})"
    )


if __name__ == "__main__":
    asyncio.run(main())
