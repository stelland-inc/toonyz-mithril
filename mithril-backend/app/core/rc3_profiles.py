"""RC3 quality profiles: one named, tested set of switches instead of about 60 loose gates.

Audit RC-15 / roadmap P0.6 (`docs/audit/MITHRIL_SOLUTION_ARCHITECTURE.md` §3.13). A deployment picks a
profile with ``RC3_QUALITY_PROFILE``. The profile sets each of its switches unless the environment
sets that switch explicitly: an explicit value always wins, and the run records it as an override.

- ``legacy`` sets nothing. Every switch keeps its own default, so nothing changes for a
  deployment that does not opt in.
- ``rc3.v1`` holds the fixes that were seen working at runtime on the 2026-11-13/14 sandbox runs
  (text stages and keyframes) plus the Phase 0 safety contracts. Clip, audio and series layers
  are not in it: they have no runtime evidence yet (the paid QA plan is pending).

The switches are still read from the process settings, as before. The run and every stage doc
record the profile and its switch values at creation, so a mismatch between stages is visible.
"""

from __future__ import annotations

from typing import Any

LEGACY = "legacy"
RC3_V1 = "rc3.v1"

PROFILES: dict[str, dict[str, Any]] = {
    LEGACY: {},
    RC3_V1: {
        # Text stages: seen working on the 2026-11-13 and 2026-11-14 runs.
        "rc3_line_paragraphs_enabled": True,
        "rc3_shot_budget_enabled": True,
        "rc3_scene_graph_enabled": True,
        "rc3_one_framing_enabled": True,
        "rc3_neighbour_context_enabled": True,
        "rc3_evidence_fixes_enabled": True,
        "rc3_continuity_fixes_enabled": True,
        # Keyframes: the 2026-11-14 Q2 rounds.
        "rc3_sheet_look_enabled": True,
        "rc3_keyframe_fixes_enabled": True,
        "rc3_zone_views_enabled": True,
        "rc3_sequential_keyframes_enabled": True,
        "rc3_no_lettering_enabled": True,
        "rc3_visual_qa_enabled": True,
        # The checks warn only until each kind is calibrated (roadmap P2.3).
        "rc3_visual_qa_redraw_kinds": "",
        # Locks every room shot to the background's wide composition (VIS-15) until place sets land (P1.4).
        "rc3_keyframe_consistency_enabled": False,
        # Phase 0 safety contracts.
        "rc3_provider_readiness_enabled": True,
        "rc3_export_contract_enabled": True,
        "rc3_workflow_contract_enabled": True,
        "rc3_durable_runtime_enabled": True,
        # With the role check of the workflow contract (UX-07).
        "rc3_review_override_enabled": True,
    },
}

# rc3.v2: rc3.v1 plus the Phase 1 foundations (audit roadmap §4). No runtime evidence yet: the paid
# validation of Phase 1 runs on this profile.
PROFILES["rc3.v2"] = {
    **PROFILES[RC3_V1],
    "rc3_fidelity_contract_enabled": True,
    "rc3_shot_spec_enabled": True,
    "rc3_identity_assets_enabled": True,
    "rc3_place_sets_enabled": True,
    "rc3_duration_planner_enabled": True,
    "rc3_voice_bible_enabled": True,
    "rc3_voice_identity_enabled": True,
    "rc3_revoice_enabled": True,
}
RC3_V2 = "rc3.v2"

# Phase 2 of the audit roadmap: rc3.v2 plus throughput, progress, calibration, assembly and series.
PROFILES["rc3.v3"] = {
    **PROFILES[RC3_V2],
    "rc3_progress_enabled": True,
    "rc3_throughput_enabled": True,
    # Three lanes per plan within the account-wide Seedance limit; the paid probe sets the real value.
    "rc3_clip_lanes": 3,
    "rc3_assembly_enabled": True,
    "rc3_transitions_enabled": True,
    "rc3_jl_cuts_enabled": True,
    "rc3_mouth_rules_enabled": True,
    "rc3_qa_calibration_enabled": True,
    "rc3_series_assets_enabled": True,
    # W2's identity report and decisions; carried state still by ID until the join rate is measured.
    "rc3_entity_registry_mode": "shadow",
}
RC3_V3 = "rc3.v3"

# Phase 3 of the audit roadmap: rc3.v3 plus emotional voice delivery and series canon.
PROFILES["rc3.v4"] = {
    **PROFILES[RC3_V3],
    "rc3_voice_delivery_enabled": True,
    "rc3_voice_performance_enabled": True,
    "rc3_performance_enabled": True,
    "rc3_series_canon_enabled": True,
}
RC3_V4 = "rc3.v4"

# Every switch any profile sets, in a stable order: the record lists all of them for every profile,
# so two runs on different profiles can be compared key by key.
PROFILE_KEYS: tuple[str, ...] = tuple(dict.fromkeys(k for p in PROFILES.values() for k in p))


def apply_profile(settings: Any) -> None:
    """Set the profile's switches on ``settings`` where the environment did not set them.

    Called once from ``Settings``' validator. Writes through ``__dict__`` so the switch does not
    join ``model_fields_set``: that set keeps meaning "set explicitly", which the record reads.
    """
    profile = PROFILES[settings.rc3_quality_profile]
    explicit = settings.model_fields_set
    for key, value in profile.items():
        if key not in explicit:
            settings.__dict__[key] = value


def profile_record(settings: Any) -> dict[str, Any]:
    """What a run or stage doc stores as ``qualityProfile``."""
    name = settings.rc3_quality_profile
    profile = PROFILES[name]
    switches = {key: getattr(settings, key) for key in PROFILE_KEYS}
    overrides = sorted(
        key for key, value in profile.items()
        if key in settings.model_fields_set and switches[key] != value
    )
    return {"name": name, "switches": switches, "overrides": overrides}
