"""#971 N1/N2/R7: the gate is OFF and the defaults are the spec's."""

from app.config import Settings


def test_hard_scene_defaults():
    s = Settings(_env_file=None)
    assert s.hard_scene_tagging_enabled is False
    assert s.hard_scene_llm_provider == "gemini"
    assert s.hard_scene_llm_model == "gemini-3.5-flash-lite"
    assert s.hard_scene_max_clips_per_call == 10
    assert s.hard_scene_policy_version == "0.1-m1"
    assert s.hard_scene_disabled_codes_csv == ""
