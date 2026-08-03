"""Prompt lockfile CLI (#715).

Usage:
    python -m scripts.prompts lock    # regenerate prompts.lock.json from the current registry
    python -m scripts.prompts check   # verify prompts.lock.json matches the registry (what CI runs)

Regeneration is always explicit — never run automatically as part of a build or test.
Bumping a template's `version` and running `lock` is the conscious act that says
"yes, I meant to change this prompt."
"""

import json
import sys
from pathlib import Path

from app.prompts.registry import ALL_PROMPT_TEMPLATES

LOCKFILE_PATH = Path(__file__).resolve().parent.parent / "prompts.lock.json"


def build_lock() -> dict:
    return {
        t.id: {"version": t.version, "hash": t.content_hash}
        for t in ALL_PROMPT_TEMPLATES
    }


def cmd_lock() -> int:
    lock = build_lock()
    LOCKFILE_PATH.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {LOCKFILE_PATH} ({len(lock)} templates)")
    return 0


def cmd_check() -> int:
    if not LOCKFILE_PATH.exists():
        print(f"{LOCKFILE_PATH} does not exist. Run: python -m scripts.prompts lock")
        return 1

    recorded = json.loads(LOCKFILE_PATH.read_text())
    current = build_lock()
    failures = []

    for template_id, entry in current.items():
        locked = recorded.get(template_id)
        if locked is None:
            failures.append(
                f"'{template_id}' is registered but missing from prompts.lock.json. "
                f"Run: python -m scripts.prompts lock"
            )
            continue
        if locked["hash"] != entry["hash"] and locked["version"] == entry["version"]:
            failures.append(
                f"'{template_id}' prompt text changed but version is still "
                f"'{entry['version']}'. Either bump the version, or if this is "
                f"intentional and versioned separately, run: python -m scripts.prompts lock"
            )
        elif locked["version"] != entry["version"] or locked["hash"] != entry["hash"]:
            failures.append(
                f"'{template_id}' lockfile entry is stale (version/hash changed). "
                f"Run: python -m scripts.prompts lock"
            )

    missing_ids = set(recorded) - set(current)
    for template_id in missing_ids:
        failures.append(
            f"'{template_id}' is in prompts.lock.json but no longer registered. "
            f"Run: python -m scripts.prompts lock"
        )

    if failures:
        print("Prompt lockfile check FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1

    print(f"Prompt lockfile OK ({len(current)} templates)")
    return 0


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("lock", "check"):
        print(__doc__)
        return 1
    return cmd_lock() if sys.argv[1] == "lock" else cmd_check()


if __name__ == "__main__":
    sys.exit(main())
