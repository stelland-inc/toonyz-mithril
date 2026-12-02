"""Small items after batch 9: the provider preflight and the no-lettering rule (V-04)."""

from types import SimpleNamespace

import pytest

from app.prompts.rc3_shot_rules import NO_LETTERING
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from scripts import rc3_preflight
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_frame_handler import env  # noqa: F401

# --- preflight -----------------------------------------------------------------------------


def test_preflight_verdicts():
    assert rc3_preflight.verdict(200) == "ok"
    assert rc3_preflight.verdict(401) == rc3_preflight.verdict(403) == "refused"
    assert rc3_preflight.verdict(404, missing_ok=True) == "ok"  # Ark: no such task, key accepted
    assert rc3_preflight.verdict(404) == "error" and rc3_preflight.verdict(None) == "error"


@pytest.mark.asyncio
async def test_preflight_checks_each_key_without_sending_it_in_the_wrong_place(monkeypatch):
    seen = []
    answers = {"generativelanguage": 200, "ark.": 404, "elevenlabs": 401}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, timeout, params=None, headers=None):
            seen.append((url, params, headers))
            return SimpleNamespace(
                status_code=next(v for k, v in answers.items() if k in url),
                json=lambda: {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}},
            )

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    settings = SimpleNamespace(gemini_api_key="g", ark_api_key="a", elevenlabs_api_key="e")
    assert await rc3_preflight.check(settings) == {
        "gemini": "ok", "ark": "ok", "elevenlabs": "refused (invalid_api_key)",
    }
    assert seen[0][1] == {"key": "g"} and seen[1][2] == {"Authorization": "Bearer a"}
    assert seen[2][2] == {"xi-api-key": "e"}

    missing = SimpleNamespace(gemini_api_key="", ark_api_key=None, elevenlabs_api_key="")
    assert set((await rc3_preflight.check(missing)).values()) == {"missing"}


# --- no lettering --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_keyframes_are_told_to_draw_no_lettering_only_with_the_gate(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_no_lettering_enabled", True)
    await frame_handler.process_rc3_frame("frame-1")
    assert env.provider.requests[-1][0].prompt.endswith(f"\n{NO_LETTERING}")
    assert env.runs.frame["prompt"] == "Start.\n\nDraw it."  # the stored text is unchanged

    monkeypatch.setattr(frame_handler.settings, "rc3_no_lettering_enabled", False)
    await frame_handler.process_rc3_frame("frame-1")
    assert NO_LETTERING not in env.provider.requests[-1][0].prompt


@pytest.mark.asyncio
async def test_clips_are_told_to_draw_no_lettering_only_with_the_gate(monkeypatch):
    clip_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_no_lettering_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert f"\n{NO_LETTERING}" in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt  # native audio's line follows

    monkeypatch.setattr(clip_handler.settings, "rc3_no_lettering_enabled", False)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert NO_LETTERING not in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
