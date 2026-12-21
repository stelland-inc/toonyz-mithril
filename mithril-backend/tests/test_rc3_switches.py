"""#1078 S3: ScriptSwitches, and the coverage test that stops a handler switch being forgotten."""

import ast
from pathlib import Path

import pytest

from app.config import Settings
from app.core import rc3_env_config, rc3_script
from app.core.rc3_switches import SETTING_OF, ScriptSwitches, handler_side

HANDLER = Path(__file__).resolve().parents[1] / "app" / "workers" / "handlers" / "rc3_script_generation.py"


def handler_settings_reads(source: str) -> set[str]:
    """Every ``rc3_*`` / ``rc4_*`` attribute read off ``settings`` or ``get_settings()``."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Attribute) and node.attr.startswith(("rc3_", "rc4_"))):
            continue
        base = node.value
        if isinstance(base, ast.Name) and base.id == "settings":
            found.add(node.attr)
        elif isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == "get_settings":
            found.add(node.attr)
    return found


def test_every_handler_setting_is_a_switch_or_handler_side():
    reads = handler_settings_reads(HANDLER.read_text(encoding="utf-8"))
    assert reads, "the scan found nothing: the test is broken"
    unknown = reads - set(SETTING_OF.values()) - handler_side()
    assert not unknown, f"add to ScriptSwitches or HANDLER_SIDE: {sorted(unknown)}"


@pytest.mark.parametrize("fake", ["settings.rc3_new_thing", "settings.rc4_new_thing",
                                  "get_settings().rc4_new_thing"])
def test_coverage_fails_on_a_new_read(fake):
    source = HANDLER.read_text(encoding="utf-8") + f"\n_x = {fake}\n"
    reads = handler_settings_reads(source)
    assert reads - set(SETTING_OF.values()) - handler_side() == {fake.rsplit(".", 1)[1]}


def test_each_switch_setting_exists_on_settings():
    for name in [*SETTING_OF.values(), *handler_side()]:
        assert name in Settings.model_fields, name


def test_from_settings_reads_each_field():
    s = Settings(_env_file=None, rc3_voiceover_enabled=True, rc4_adaptation_rules_enabled=True)
    sw = ScriptSwitches.from_settings(s)
    assert sw.voiceover and sw.adaptation_rules and not sw.span_tagging


def test_from_env_config_round_trips_a_real_record():
    s = Settings(_env_file=None, rc3_span_tagging_enabled=True, rc3_source_checks_enabled=True)
    assert ScriptSwitches.from_env_config(rc3_env_config.record(s)) == ScriptSwitches.from_settings(s)


def test_from_env_config_names_the_missing_key():
    rec = rc3_env_config.record(Settings(_env_file=None))
    del rec["switches"]["rc4_adaptation_rules_enabled"]
    with pytest.raises(ValueError, match="rc4_adaptation_rules_enabled"):
        ScriptSwitches.from_env_config(rec)
    with pytest.raises(ValueError, match="switches"):
        ScriptSwitches.from_env_config({})


def test_from_profile_uses_profile_then_field_default():
    legacy = ScriptSwitches.from_profile("legacy")
    assert legacy == ScriptSwitches.from_settings(Settings(_env_file=None, rc3_quality_profile="legacy"))
    v1 = ScriptSwitches.from_profile("rc3.v1")
    assert v1.line_paragraphs and not v1.series_assets
    assert ScriptSwitches.from_profile("rc3.v3").series_assets
    with pytest.raises(ValueError):
        ScriptSwitches.from_profile("nope")


def test_the_record_holds_the_adaptation_rules_switch():
    assert "rc4_adaptation_rules_enabled" in rc3_env_config.recorded_keys(Settings(_env_file=None))


# --- S4: the core helpers take the switch -------------------------------------------------


def _boom(*a, **k):
    raise AssertionError("settings read")


def test_explicit_voiceover_switch_beats_settings(monkeypatch):
    monkeypatch.setattr("app.config.get_settings", _boom)
    asking = {"allow_voiceover": True}
    assert rc3_script.voiceover_allowed(asking, True) is True
    assert rc3_script.voiceover_allowed(asking, False) is False
    assert rc3_script.voiceover_allowed({}, True) is False
    assert rc3_script.voiceover_allowed(None, True) is False


def test_none_still_reads_settings(monkeypatch):
    class S:
        rc3_voiceover_enabled = True

    monkeypatch.setattr("app.config.get_settings", lambda: S())
    assert rc3_script.voiceover_allowed({"allow_voiceover": True}) is True


def test_check_helpers_pass_the_switch_down(monkeypatch):
    monkeypatch.setattr("app.config.get_settings", _boom)
    script = {"scenes": [{"scene_id": "S01", "location_ref": "L1", "beats": [
        {"beat_id": "S01_B01", "kind": "dialogue", "delivery": "voiceover", "actor_refs": ["C_A"],
         "source_refs": [], "event_refs": []}]}]}
    pack = {"entities": [{"entity_id": "C_A"}], "locations": [{"location_id": "L1"}], "events": []}
    brief = {"allow_voiceover": True}
    on = rc3_script.run_check_error_refs(script, pack, [], brief, voiceover_enabled=True)
    off = rc3_script.run_check_error_refs(script, pack, [], brief, voiceover_enabled=False)
    assert "VOICEOVER_DISABLED" not in on
    assert "VOICEOVER_DISABLED" in off

    # run_check_script validates the schema first, so it needs a real script: the replay fixture's, with one
    # dialogue beat made a voice-over.
    import json

    fixture = HANDLER.parents[3] / "tests" / "fixtures" / "rc3_replay" / "narin_ep01" / "fixture.json"
    fx = json.loads(fixture.read_text(encoding="utf-8"))
    real = fx["replies"]["rc3_adaptation_script"]["response"]["payload"]
    real_pack = fx["replies"]["rc3_story_understanding"]["response"]["payload"]
    paragraphs = rc3_script.split_paragraphs(fx["text"], rc3_script.PARAGRAPH_SPLIT_BLANK)
    next(b for s in real["scenes"] for b in s["beats"] if b.get("kind") == "dialogue")["delivery"] = "voiceover"
    assert rc3_script.run_check_script(real, paragraphs, real_pack, brief, voiceover_enabled=True) == []
    assert rc3_script.run_check_script(real, paragraphs, real_pack, brief,
                                       voiceover_enabled=False) == ["VOICEOVER_DISABLED"]
