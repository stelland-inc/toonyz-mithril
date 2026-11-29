"""Stream C, C-02: reference roles for RC3 keyframes only (fixes the "draw exactly" neighbour redraws).

Today an RC3 keyframe gets the role legend (#967, ``image_reference_roles`` v5) only with keyframe consistency on, or
with the global ``IMAGE_REFERENCE_ROLES_ENABLED``, which also changes the Bible views, the zone views and Pipeline A's
frames. Without either, a neighbour redraw (R-2) sends its neighbour frames under the "NAMED REFERENCE IMAGES" header,
which says to draw every named reference "exactly as its reference image shows it" — the neighbours' pose, framing
and place included. ``RC4_RC3_REFERENCE_ROLES_ENABLED`` turns the per-request opt-in (``reference_roles_always``) on
for RC3 keyframes only. Off: every request is byte-identical. Other image routes never read the switch. Offline, $0.
"""

from __future__ import annotations

import asyncio
import pathlib

import pytest

from app.prompts.image import CONTINUITY_NOTE, NEXT_SHOT_NOTE, REFERENCE_ROLES_HEADER
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import role_references
from app.workers.handlers import rc3_frame_generation as handler
from tests.test_image_reference_roles import capture_parts, texts
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_neighbour_redraw import NeighbourRuns

SWITCH = "rc4_rc3_reference_roles_enabled"
NAMED = "NAMED REFERENCE IMAGES"


async def _draw(env, monkeypatch, *, on: bool, redraw: bool, neighbours: bool = True,  # noqa: F811
                consistency: bool = False) -> ImageGenerateRequest:
    env.runs = NeighbourRuns(redraw=redraw)
    env.provider.requests.clear()

    async def card_for(*args, **kwargs):  # the consistency card read (a vision call); offline it gives no card
        return None
    monkeypatch.setattr(handler.rc3_sheet_cards_service, "card_for", card_for)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", neighbours)
    monkeypatch.setattr(handler.settings, "rc3_keyframe_consistency_enabled", consistency)
    monkeypatch.setattr(handler.settings, SWITCH, on)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    (request, _key), = env.provider.requests
    return request


def test_the_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields[SWITCH].default is False


@pytest.mark.asyncio
async def test_off_every_rc3_keyframe_request_is_byte_identical(env, monkeypatch):  # noqa: F811
    for redraw in (False, True):
        for neighbours in (False, True):
            base = await _draw(env, monkeypatch, on=False, redraw=redraw, neighbours=neighbours)
            assert base.reference_roles_always is False
            again = await _draw(env, monkeypatch, on=False, redraw=redraw, neighbours=neighbours)
            assert again.model_dump() == base.model_dump()


@pytest.mark.asyncio
async def test_on_changes_only_the_opt_in_flag_of_the_request(env, monkeypatch):  # noqa: F811
    for redraw in (False, True):
        off = await _draw(env, monkeypatch, on=False, redraw=redraw)
        on = await _draw(env, monkeypatch, on=True, redraw=redraw)
        assert on.reference_roles_always is True
        assert {**on.model_dump(), "reference_roles_always": False} == off.model_dump()


@pytest.mark.asyncio
async def test_with_consistency_on_the_request_is_unchanged_by_the_switch(env, monkeypatch):  # noqa: F811
    off = await _draw(env, monkeypatch, on=False, redraw=True, consistency=True)
    on = await _draw(env, monkeypatch, on=True, redraw=True, consistency=True)
    assert off.model_dump() == on.model_dump() and on.reference_roles_always is True


def test_a_neighbour_redraw_off_says_draw_exactly_and_on_names_the_roles(env, monkeypatch):  # noqa: F811
    """The bug and its fix, in the text Gemini receives (the global gate off)."""
    off = asyncio.run(_draw(env, monkeypatch, on=False, redraw=True))
    on = asyncio.run(_draw(env, monkeypatch, on=True, redraw=True))
    assert off.reference_roles[-2:] == on.reference_roles[-2:] == ["continuity", "next_shot"]
    t_off = texts(capture_parts(monkeypatch, off, gate=False))
    t_on = texts(capture_parts(monkeypatch, on, gate=False))
    assert any(t.startswith(NAMED) and "exactly as its reference image shows it" in t for t in t_off)
    assert not any(t.startswith(NAMED) for t in t_on)
    assert REFERENCE_ROLES_HEADER in t_on
    assert any(CONTINUITY_NOTE in t for t in t_on) and any(NEXT_SHOT_NOTE in t for t in t_on)
    assert t_on[-1] == "Draw the scene from the prompt above."


def test_on_matches_what_the_global_gate_would_send_for_this_request(env, monkeypatch):  # noqa: F811
    """The switch changes no wording: the RC3 request gets exactly the #967 v5 text the global gate gives it."""
    off = asyncio.run(_draw(env, monkeypatch, on=False, redraw=True))
    on = asyncio.run(_draw(env, monkeypatch, on=True, redraw=True))
    assert [repr(p) for p in capture_parts(monkeypatch, on, gate=False)] == \
        [repr(p) for p in capture_parts(monkeypatch, off, gate=True)]


def test_other_image_requests_are_untouched():
    """Bible views, zone views and Pipeline A never set the opt-in, so only the global gate still decides for them."""
    req = ImageGenerateRequest(prompt="p", reference_images=[b"x"], reference_labels=["a"], reference_roles=["background"])
    assert req.reference_roles_always is False
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    readers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if SWITCH in p.read_text())
    # core/rc3_env_config.py only records the value in runConfig (review M-4); it changes no request.
    assert readers == ["config.py", "core/rc3_env_config.py", "workers/handlers/rc3_frame_generation.py"]
    setters = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if "reference_roles_always=" in p.read_text())
    assert setters == ["workers/handlers/rc3_frame_generation.py"]


def test_the_opt_in_still_needs_a_role_for_every_image_and_a_non_character_subject():
    base = dict(prompt="p", reference_images=[b"x", b"y"], reference_labels=["a", "b"],
                reference_roles=["sheet", "continuity"], reference_roles_always=True)
    assert role_references(ImageGenerateRequest(**base))
    assert not role_references(ImageGenerateRequest(**{**base, "reference_roles": ["sheet"]}))
    assert not role_references(ImageGenerateRequest(**{**base, "subject_is_character": True}))
