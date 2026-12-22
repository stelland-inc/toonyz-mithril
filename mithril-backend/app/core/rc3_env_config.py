"""R0.1 of the room audit (owner 2026-11-19: "Approve all, build R0"): the effective configuration a stage ran with.

``qualityProfile`` (``rc3_profiles.profile_record``) lists only the switches some profile names, so the room switches
(the camera solver, room rules, constrained staging, neighbour redraw, image roles, …) were in no record and a run could
not be told apart from another made with them off. This record holds every scalar ``rc3_*`` setting and the few render
switches without that prefix, each with where its value came from:

- ``env``: the environment set it explicitly (``Settings.model_fields_set``; an explicit value always wins);
- ``profile``: the active quality profile set it (``rc3_profiles.apply_profile`` writes past ``model_fields_set``);
- ``default``: neither did, so the field's own default holds.

Stage docs (run, direction, storyboard, video plan, cut) store the whole record as ``envConfig`` when created
(decision D8: always, additive, no provider call). A job and each keyframe or clip draw store ``runConfig``: the digest
of the configuration of the process that did the work and its difference from the stage doc's record (decision D11), so
a draw made after the environment changed says so.

Values only, never a credential: a field whose name looks like one is never recorded, whatever its prefix.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

SCHEMA = 1
CREATOR, JOB = "creator", "job"
# Records written before intent/1080-rc3-switches-are-too-many-to-set may also say "sandbox": a Sandbox default, now gone.
DEFAULT, PROFILE, ENV = "default", "profile", "env"
# Render switches that predate the rc3_ prefix and change what a keyframe or clip is sent, and Stream C's wave-0
# switches (rc4_ prefix; review M-4, integrator's decision 2026-11-29), so runConfig shows which of C-01..C-04 a draw ran with.
EXTRA_KEYS = ("image_reference_roles_enabled", "place_registry_enabled",
              "rc4_hidden_face_rules_enabled", "rc4_rc3_reference_roles_enabled", "rc4_clip_keyframe_refs_enabled",
              "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled", "rc4_approved_room_text_enabled",
              "rc4_render_pins_enabled", "rc4_approved_look_text_enabled", "rc4_sheet_from_record_enabled",
              # #1078: the script step's source-check rules; ScriptSwitches.from_env_config needs it in the record.
              "rc4_adaptation_rules_enabled",
              # RLM PoC (P1-8): which source analyzer a run used, so its arm can be told from the record.
              "source_analyzer")
# Whole name parts only: ``rc3_keyframe_fixes_enabled`` is a switch, ``*_api_key`` is a credential.
_SECRET = re.compile(r"(?:^|_)(?:keys?|secrets?|tokens?|passwords?|credentials?|dsn)(?:_|$)", re.IGNORECASE)


def recorded_keys(settings: Any) -> tuple[str, ...]:
    """Every scalar ``rc3_*`` setting plus ``EXTRA_KEYS``, sorted; computed, so a new switch is recorded unasked."""
    out = []
    for name in type(settings).model_fields:
        if not (name.startswith("rc3_") or name in EXTRA_KEYS) or _SECRET.search(name):
            continue
        if isinstance(getattr(settings, name, None), bool | int | float | str):
            out.append(name)
    return tuple(sorted(out))


def source_of(settings: Any, key: str) -> str:
    """Where ``key``'s value came from: ``env``, ``profile`` or ``default``."""
    from app.core.rc3_profiles import PROFILES

    if key in settings.model_fields_set:
        return ENV
    profile = PROFILES.get(getattr(settings, "rc3_quality_profile", ""), {})
    if key in profile:
        return PROFILE
    return DEFAULT


class _BibleGates(BaseSettings):
    """The two Background Bible gates, read from the same environment variables as the Bible review's own settings
    (whose module only the Bible route and the RC3 gate may use, E2 Q1). Booleans only: never the allowlist."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    rc3_bible_review_enabled: bool = False
    rc3_bible_views_enabled: bool = False


def _bible(bible: Any) -> dict[str, bool]:
    if bible is None:
        try:
            bible = _BibleGates()
        except Exception:  # noqa: BLE001 - a record never fails its stage
            return {"reviewEnabled": None, "viewsEnabled": None}
    return {"reviewEnabled": bool(getattr(bible, "rc3_bible_review_enabled", False)),
            "viewsEnabled": bool(getattr(bible, "rc3_bible_views_enabled", False))}


def digest(record_: dict[str, Any] | None) -> str | None:
    """The digest of what a configuration is (profile, values, sources, Bible gates, build), not of who wrote it."""
    if not record_:
        return None
    body = {k: record_.get(k) for k in ("profile", "switches", "sources", "bible", "build")}
    text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def record(settings: Any = None, *, process: str = CREATOR, bible: Any = None) -> dict[str, Any]:
    """The ``envConfig`` of the running process."""
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    keys = recorded_keys(settings)
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "profile": getattr(settings, "rc3_quality_profile", None),
        "process": process,
        "switches": {k: getattr(settings, k) for k in keys},
        "sources": {k: source_of(settings, k) for k in keys},
        "bible": _bible(bible),
        "build": getattr(settings, "app_build_sha", "") or None,
    }
    out["digest"] = digest(out)
    return out


def diff(current: dict[str, Any], parent: dict[str, Any] | None) -> dict[str, Any]:
    """``{key: {value, source}}`` for every switch whose value or source differs from ``parent`` (all of them when
    there is no parent record, e.g. a stage doc made before R0), plus ``profile``/``bible``/``build`` when they differ."""
    if not parent:
        return {k: {"value": v, "source": current["sources"].get(k)} for k, v in current["switches"].items()}
    out: dict[str, Any] = {}
    p_switches, p_sources = parent.get("switches") or {}, parent.get("sources") or {}
    for k, v in current["switches"].items():
        if k not in p_switches or p_switches[k] != v or p_sources.get(k) != current["sources"].get(k):
            out[k] = {"value": v, "source": current["sources"].get(k)}
    for k in p_switches:
        if k not in current["switches"]:
            out[k] = {"value": None, "source": None}
    for k in ("profile", "bible", "build"):
        if parent.get(k) != current.get(k):
            out[k] = current.get(k)
    return out


def run_record(parent: dict[str, Any] | None, settings: Any = None, *, bible: Any = None) -> dict[str, Any]:
    """The ``runConfig`` a job or a draw stores: its configuration's digest and its difference from ``parent`` (the
    stage doc's ``envConfig``). Never raises: a failure is recorded as such."""
    try:
        current = record(settings, process=JOB, bible=bible)
        return {"schema": SCHEMA, "process": JOB, "digest": current["digest"],
                "sameAsStage": bool(parent) and parent.get("digest") == current["digest"],
                "diff": {} if parent and parent.get("digest") == current["digest"] else diff(current, parent)}
    except Exception as exc:  # noqa: BLE001 - a record never fails its stage
        return {"schema": SCHEMA, "process": JOB, "error": f"{type(exc).__name__}: {exc}"[:300]}
