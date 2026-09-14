"""#875 (WP3): guard the probe's copies of pipeline constants.

The probe duplicates VALID_SHOT_TYPES so it can run in the GPU image without
importing the app package. A duplicate that drifts makes every timing it reports
answer a question the evaluator will not ask -- prompt length drives latency, and a
shot-type list of the wrong size changes it.
"""

from app.core.shot_camera import VALID_SHOT_TYPES
from scripts.probe_vlm_candidates import CANDIDATES, PROMPT
from scripts.probe_vlm_candidates import VALID_SHOT_TYPES as PROBE_SHOT_TYPES


def test_shot_type_enum_matches_the_pipeline():
    assert PROBE_SHOT_TYPES == VALID_SHOT_TYPES


def test_prompt_names_every_shot_type():
    for shot_type in VALID_SHOT_TYPES:
        assert shot_type in PROMPT


def test_candidates_are_well_formed():
    for key, spec in CANDIDATES.items():
        assert "/" in spec["repo"], f"{key}: repo must be an org/name HF id"
        assert isinstance(spec["params_b"], int) and spec["params_b"] > 0
        assert isinstance(spec.get("trust_remote_code", False), bool)
