"""#1078 S3: the switches that change what the RC3 script step computes, as one typed object.

``ScriptSwitches`` is passed into the step's functions so they never read ``settings`` themselves. Three constructors:

- ``from_settings(settings)``: the worker, from the process settings;
- ``from_env_config(record)``: a run doc's ``envConfig`` (``rc3_env_config.record``), so a local eval run uses the
  switches of the sandbox run it is compared with;
- ``from_profile(name)``: a named quality profile, with the field's own default for a key the profile doesn't set.

``HANDLER_SIDE`` lists the settings the handler reads itself: they decide what it reads or writes, and their result is
already in the step's inputs. ``tests/test_rc3_switches.py`` fails when the handler reads a setting that is in neither.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any

# Field name -> setting name. The only place the pairing is written.
SETTING_OF: dict[str, str] = {
    "line_paragraphs": "rc3_line_paragraphs_enabled",
    "span_tagging": "rc3_span_tagging_enabled",
    "series_assets": "rc3_series_assets_enabled",
    "voiceover": "rc3_voiceover_enabled",
    "duration_planner": "rc3_duration_planner_enabled",
    "source_checks": "rc3_source_checks_enabled",
    "adaptation_rules": "rc4_adaptation_rules_enabled",
}


@dataclass(frozen=True)
class ScriptSwitches:
    line_paragraphs: bool = False
    span_tagging: bool = False
    series_assets: bool = False
    voiceover: bool = False
    duration_planner: bool = False
    source_checks: bool = False
    adaptation_rules: bool = False

    @classmethod
    def from_settings(cls, settings: Any) -> ScriptSwitches:
        return cls(**{f: bool(getattr(settings, name)) for f, name in SETTING_OF.items()})

    @classmethod
    def from_env_config(cls, record: dict[str, Any]) -> ScriptSwitches:
        """From a run's ``envConfig``. Refuses a record that lacks one of the seven, naming it (a run made before
        ``rc4_adaptation_rules_enabled`` was recorded cannot say what it ran with)."""
        values = record.get("switches") if isinstance(record, dict) else None
        if not isinstance(values, dict):
            raise ValueError("envConfig has no 'switches'")
        missing = [name for name in SETTING_OF.values() if name not in values]
        if missing:
            raise ValueError(f"envConfig lacks {', '.join(missing)}")
        return cls(**{f: bool(values[name]) for f, name in SETTING_OF.items()})

    @classmethod
    def from_profile(cls, name: str) -> ScriptSwitches:
        from app.config import Settings
        from app.core.rc3_profiles import PROFILES

        if name not in PROFILES:
            raise ValueError(f"unknown profile {name!r}")
        profile = PROFILES[name]
        out = {}
        for f, setting in SETTING_OF.items():
            out[f] = bool(profile[setting] if setting in profile else Settings.model_fields[setting].default)
        return cls(**out)


assert tuple(f.name for f in fields(ScriptSwitches)) == tuple(SETTING_OF)

# Settings the handler reads for what it reads or writes (not inside the step's functions).
HANDLER_SIDE: tuple[str, ...] = (
    "rc3_fidelity_contract_enabled",
    "rc3_candidates_enabled",
    "rc3_series_canon_enabled",
    "rc3_source_binding_enabled",
    "rc3_carry_forward_enabled",
    "rc3_scene_graph_enabled",
    "rc3_story_timeline_enabled",
    "rc3_continuity_fixes_enabled",
    "rc3_entity_registry_mode",
    # Stream B: the handler runs the narrative analysis and passes the plan in ``ScriptInputs.narrative_plan``.
    "rc4_narrative_plan_enabled",
    # The handler adds the scene rules to the 01 and 02 templates it chose.
    "rc4_script_scene_rules_enabled",
)


def handler_side() -> frozenset[str]:
    """``HANDLER_SIDE`` plus every setting ``rc3_derived`` reads by name through ``flags_from``."""
    from app.core import rc3_derived

    return frozenset(HANDLER_SIDE) | frozenset(rc3_derived.FLAGS)
