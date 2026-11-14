"""RC3 quality profiles (audit P0.6, intent rc3-fixes-ship-as-loose-gates).

About 60 default-off gates meant a default deployment ran almost none of the fixes, and the sandbox
ran combinations nobody had tested together (four "keep the place" signals locked every room shot to
the background's wide view). A profile is one named set of switches: the environment picks it, an
explicit switch still wins and is recorded as an override, and every run and stage doc records it.
The matrix runs the keyframe draw under every pair of the switches that write the keyframe prompt.
"""

import itertools
import re
from pathlib import Path

import pytest

from app.config import Settings
from app.core import rc3_profiles
from app.core.rc3_profiles import LEGACY, PROFILE_KEYS, PROFILES, RC3_V1, profile_record
from app.services import firestore
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import doc

BACKEND = Path(__file__).resolve().parents[1]


def _settings(**kw):
    return Settings(_env_file=None, **kw)


def test_legacy_sets_nothing():
    s = _settings()
    assert s.rc3_quality_profile == LEGACY
    for key in PROFILE_KEYS:
        assert getattr(s, key) == Settings.model_fields[key].default
    assert profile_record(s) == {"name": LEGACY, "switches": {k: getattr(s, k) for k in PROFILE_KEYS},
                                 "overrides": []}


def test_rc3_v1_sets_its_switches():
    s = _settings(rc3_quality_profile=RC3_V1)
    for key, value in PROFILES[RC3_V1].items():
        assert getattr(s, key) == value
    assert s.rc3_line_paragraphs_enabled is True
    assert s.rc3_keyframe_consistency_enabled is False


def test_an_explicit_switch_wins_and_is_recorded_as_an_override(monkeypatch):
    monkeypatch.setenv("RC3_QUALITY_PROFILE", RC3_V1)
    monkeypatch.setenv("RC3_ZONE_VIEWS_ENABLED", "false")
    monkeypatch.setenv("RC3_SHEET_LOOK_ENABLED", "true")  # same as the profile: not an override
    s = _settings()
    assert s.rc3_zone_views_enabled is False
    assert profile_record(s)["overrides"] == ["rc3_zone_views_enabled"]


def test_every_profile_switch_is_a_setting_of_the_right_type():
    for name, profile in PROFILES.items():
        for key, value in profile.items():
            assert key in Settings.model_fields, (name, key)
            assert isinstance(value, type(Settings.model_fields[key].default)), (name, key)
    assert set(PROFILES) == {"legacy", "rc3.v1", "rc3.v2", "rc3.v3", "rc3.v4"} == set(
        Settings.model_fields["rc3_quality_profile"].annotation.__args__
    )
    assert set(PROFILES["rc3.v1"].items()) <= set(PROFILES["rc3.v2"].items())  # v2 builds on v1
    assert set(PROFILES["rc3.v2"].items()) <= set(PROFILES["rc3.v3"].items())  # v3 builds on v2
    assert set(PROFILES["rc3.v3"].items()) <= set(PROFILES["rc3.v4"].items())  # v4 builds on v3


def test_rc3_v1_keeps_out_what_has_no_runtime_evidence_or_breaks_combinations():
    v1 = PROFILES[RC3_V1]
    assert v1["rc3_keyframe_consistency_enabled"] is False  # composition lock, VIS-15
    assert v1["rc3_visual_qa_redraw_kinds"] == ""  # not calibrated, VIS-19
    for unproven in ("rc3_dialogue_lipsync_enabled", "rc3_clip_lanes", "rc3_voice_bible_enabled",
                     "rc3_voice_performance_enabled", "rc3_nuance_path_enabled", "rc3_carry_forward_enabled"):
        assert unproven not in v1


def test_stage_docs_are_stamped_once(monkeypatch):
    monkeypatch.setattr(firestore, "get_settings", lambda: _settings(rc3_quality_profile=RC3_V1))
    stamped = firestore._with_profile({"status": "running"})
    assert stamped["qualityProfile"]["name"] == RC3_V1 and stamped["status"] == "running"
    kept = {"qualityProfile": {"name": "legacy"}}
    assert firestore._with_profile(kept) is kept


def test_apply_profile_leaves_the_explicit_set_alone():
    s = _settings(rc3_quality_profile=RC3_V1)
    assert "rc3_line_paragraphs_enabled" not in s.model_fields_set
    rc3_profiles.apply_profile(s)  # idempotent
    assert s.rc3_line_paragraphs_enabled is True


# --- the gate-combination matrix for the keyframe prompt -------------------------------------------

KEYFRAME_SWITCHES = (
    "rc3_scene_graph_enabled",
    "rc3_sheet_look_enabled",
    "rc3_keyframe_fixes_enabled",
    "rc3_zone_views_enabled",
    "rc3_no_lettering_enabled",
    "rc3_keyframe_consistency_enabled",
)


async def _draw(env, monkeypatch, on):  # noqa: F811
    async def card_for(runs, job, project_id, kind, name, notes, image_ref, image):
        if kind == "character":
            return {"hair": "long black hair", "eyes": "brown", "face": "", "build": "",
                    "costume": "grey hoodie", "accessories": "none"}
        return {"door": "grey door", "windows": "one window", "furniture": "bed", "walls_floor": "white",
                "layout": "bed left"}

    monkeypatch.setattr(frame_handler.rc3_sheet_cards_service, "card_for", card_for)
    for key in KEYFRAME_SWITCHES:
        monkeypatch.setattr(frame_handler.settings, key, key in on)
    before = len(env.provider.requests)
    await frame_handler.process_rc3_frame("frame-1")
    assert len(env.provider.requests) == before + 1, on
    return env.provider.requests[-1][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("pair", list(itertools.combinations(KEYFRAME_SWITCHES, 2)))
async def test_every_pair_of_keyframe_switches_draws(env, monkeypatch, pair):  # noqa: F811
    env.runs.direction.update(doc())
    request = await _draw(env, monkeypatch, set(pair))
    assert "Draw it." in request.prompt  # the storyboard instruction always reaches the model
    assert len(request.prompt) < 6000


@pytest.mark.asyncio
async def test_the_rc3_v1_keyframe_switches_draw_together(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    on = {k for k in KEYFRAME_SWITCHES if PROFILES[RC3_V1].get(k)}
    request = await _draw(env, monkeypatch, on)
    assert "Draw it." in request.prompt
    assert not request.prompt.startswith("LOOK (keep exactly")  # consistency mode is out of rc3.v1


# --- the google-genai pin (blocker 1, STY-13) ------------------------------------------------------

def test_google_genai_is_pinned_to_the_installed_version():
    import importlib.metadata

    line = next(ln for ln in (BACKEND / "requirements.txt").read_text().splitlines()
                if ln.startswith("google-genai"))
    pinned = re.match(r"google-genai==([0-9.]+)", line)
    assert pinned, line
    assert importlib.metadata.version("google-genai") == pinned.group(1)


def test_structured_gemini_calls_use_v1beta():
    # The real API client: other tests replace `genai.Client` with a mock.
    from google.genai._api_client import BaseApiClient

    import app  # noqa: F401  (selects the API version before any client exists)

    client = BaseApiClient(api_key="test-not-a-key")
    request = client._build_request("post", "models/gemini-2.5-flash:generateContent", {}, None)
    assert "/v1beta/" in request.url
