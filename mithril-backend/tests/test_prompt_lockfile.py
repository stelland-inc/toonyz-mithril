"""#715 — every registered PromptTemplate's version must match its content hash.

If this test fails, a prompt builder's source changed without its version being
bumped (or a template was added/removed without regenerating the lockfile).
Fix: bump the template's `version`, then regenerate with:

    python -m scripts.prompts lock
"""

import json
from pathlib import Path

import pytest

from app.prompts.registry import ALL_PROMPT_TEMPLATES

LOCKFILE_PATH = Path(__file__).resolve().parent.parent / "prompts.lock.json"


def _load_lockfile() -> dict:
    assert LOCKFILE_PATH.exists(), (
        f"{LOCKFILE_PATH} is missing. Run: python -m scripts.prompts lock"
    )
    return json.loads(LOCKFILE_PATH.read_text())


def test_every_registered_template_is_locked():
    lock = _load_lockfile()
    registered_ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    missing = registered_ids - set(lock)
    assert not missing, (
        f"Templates registered but missing from prompts.lock.json: {sorted(missing)}. "
        f"Run: python -m scripts.prompts lock"
    )


def test_no_orphaned_lockfile_entries():
    lock = _load_lockfile()
    registered_ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    orphaned = set(lock) - registered_ids
    assert not orphaned, (
        f"prompts.lock.json has entries for templates no longer registered: "
        f"{sorted(orphaned)}. Run: python -m scripts.prompts lock"
    )


@pytest.mark.parametrize(
    "template", ALL_PROMPT_TEMPLATES, ids=lambda t: t.id
)
def test_template_matches_lockfile(template):
    lock = _load_lockfile()
    entry = lock.get(template.id)
    assert entry is not None, (
        f"'{template.id}' is not in prompts.lock.json. "
        f"Run: python -m scripts.prompts lock"
    )

    version_matches = entry["version"] == template.version
    hash_matches = entry["hash"] == template.content_hash

    if version_matches and not hash_matches:
        pytest.fail(
            f"Prompt '{template.id}' source changed but version is still "
            f"'{template.version}'. Either bump the version to reflect the change, "
            f"or if the version is intentionally unchanged, regenerate the lockfile: "
            f"python -m scripts.prompts lock"
        )

    assert hash_matches and version_matches, (
        f"'{template.id}' lockfile entry is stale (recorded version="
        f"'{entry['version']}' hash='{entry['hash']}', current version="
        f"'{template.version}' hash='{template.content_hash}'). "
        f"Run: python -m scripts.prompts lock"
    )
