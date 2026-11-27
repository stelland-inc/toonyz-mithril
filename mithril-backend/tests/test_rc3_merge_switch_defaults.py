"""Merge of integration/rc4-redesign into sandbox (owner decisions 2026-11-24): sandbox's #1027 per-shot currency and
#1030 dialogue path are each behind a switch that is off by default, so integration/rc4-redesign's rules hold unless
a switch is turned on. The PD's #1033 voice pick is honoured; without one, the starting voice is our pool's."""

import pytest

from app.config import Settings, get_settings
from app.core import rc3_voices
from app.core.voice_assignment import voice_for_speaker
from app.services import firestore
from app.workers.handlers import rc3_lipsync


def test_both_switches_are_off_by_default():
    defaults = Settings.model_fields
    assert defaults["rc3_per_shot_currency_enabled"].default is False
    assert defaults["rc3_dialogue_1030_enabled"].default is False


@pytest.mark.parametrize(
    ("switch_1030", "voice_delivery", "rc4_path"),
    [(False, False, True), (True, False, False), (True, True, True)],
)
def test_the_rc4_dialogue_path_is_the_default(monkeypatch, switch_1030, voice_delivery, rc4_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_dialogue_1030_enabled", switch_1030)
    monkeypatch.setattr(settings, "rc3_voice_delivery_enabled", voice_delivery)
    monkeypatch.setattr(settings, "rc3_audio_fixes_enabled", False)
    monkeypatch.setattr(settings, "rc3_dialogue_director_enabled", False)
    assert rc3_lipsync.rc4_audio() is rc4_path


@pytest.mark.asyncio
async def test_the_starting_voice_is_the_pds_pick_else_our_pool(monkeypatch):
    listed = rc3_voices.character_voices("female")[0]["id"]

    async def context(project_id):
        return {"C_A": "female", "C_B": "female"}, {}, {"C_A": listed, "C_B": "not-a-listed-voice"}

    monkeypatch.setattr(rc3_lipsync, "read_voice_context", context)
    assert await rc3_lipsync.listed_voice("p1", "C_A") == listed
    # A pick that is not a listed voice is ignored, as #1033 ignores it; then our pool, as before the merge.
    assert await rc3_lipsync.listed_voice("p1", "C_B") == voice_for_speaker("C_B", gender="female")
    assert await rc3_lipsync.listed_voice("p1", "C_C") == voice_for_speaker("C_C", gender=None)


class _Runs:
    def __init__(self):
        self.reads = 0

    async def list_character_props(self, project_id):
        self.reads += 1
        return [{"id": "d1", "description": "x", "designSheetImageRef": "new.png"}]

    async def list_object_props(self, project_id):
        return []

    async def list_backgrounds(self, project_id):
        return []


DIRECTION = {
    "assetSources": {"CHAR:A": {"sheetType": "prop", "docId": "d1", "imageRef": "old.png"}},
    "sheetPin": {"CHAR:A": {"description": "x", "drawnAt": None}},
}


@pytest.mark.asyncio
async def test_with_1027_off_frames_and_clips_read_the_direction_snapshot(monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_per_shot_currency_enabled", False)
    runs = _Runs()
    assert await firestore.live_asset_sources(runs, "p1", DIRECTION) == DIRECTION["assetSources"]
    assert runs.reads == 0


@pytest.mark.asyncio
@pytest.mark.per_shot_currency
async def test_with_1027_on_frames_and_clips_read_the_sheet_now():
    runs = _Runs()
    live = await firestore.live_asset_sources(runs, "p1", DIRECTION)
    assert live["CHAR:A"]["imageRef"] == "new.png" and runs.reads == 1
