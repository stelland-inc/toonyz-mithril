"""#977 FR8: with the common-rules gate OFF every in-scope template renders as it did
before the change. Goldens were captured from the pre-#977 code in child 1.

`UPDATE_GOLDEN=1 pytest tests/test_common_rules_golden.py` rewrites them. Only do that
when a prompt is meant to change with the gate OFF, with a version bump.
"""

import os
from pathlib import Path

import pytest

from tests.common_rules_fixtures import RENDERS

GOLDEN_DIR = Path(__file__).parent / "golden" / "common_rules"


@pytest.mark.parametrize("name", sorted(RENDERS))
def test_gate_off_render_matches_golden(name):
    rendered = RENDERS[name]().encode("utf-8")
    path = GOLDEN_DIR / f"{name}.txt"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.write_bytes(rendered)
    assert path.exists(), f"missing golden {path.name}; run with UPDATE_GOLDEN=1"
    assert rendered == path.read_bytes()


def test_every_golden_has_a_render():
    on_disk = {p.stem for p in GOLDEN_DIR.glob("*.txt")}
    assert on_disk == set(RENDERS)
