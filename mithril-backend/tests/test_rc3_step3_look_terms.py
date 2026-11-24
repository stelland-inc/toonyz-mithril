"""Step 3 M0: the live backend word lists are unchanged by M0.

``character_facts_lint.find_transient_state_terms`` feeds the Step 1 glossary check and
``rc3_scene_graph.identity_text`` the keyframe LOOK filter, staging and the visual check. The Step 3 page used to copy
them; after the M0 review it reads its own lists (``app/core/rc3_step3_look_terms.json``, test_rc3_step3_look.py),
because the review found substring and mixed-script defects in these. Fixing these lists changes Step 1 and live
image requests, which waits for the owner's decision, so this test pins what they answer today
(``fixtures/rc3_look_terms_cases.json``, written by these functions), defects included.
"""

import json
from pathlib import Path

import pytest

from app.core.character_facts_lint import find_transient_state_terms
from app.core.rc3_scene_graph import identity_text

CASES = json.loads((Path(__file__).parent / "fixtures" / "rc3_look_terms_cases.json").read_text(encoding="utf-8"))["cases"]


def test_the_pinned_cases_load():
    assert len(CASES) >= 43


@pytest.mark.parametrize("case", CASES, ids=[repr(c["text"])[:50] for c in CASES])
def test_the_live_lists_answer_as_before_m0(case):
    assert find_transient_state_terms(case["text"]) == case["transient"]
    assert identity_text(case["text"]) == case["identity"]
