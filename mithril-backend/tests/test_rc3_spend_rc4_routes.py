"""#1057 stage 7 follow-up: rc4's paid calls under #1053's spend gate and ledger.

- In-request image draws and voice calls are refused by ``enforce_spend`` before the provider.
- Review /continue on a storyboard is gated for the frames it queues.
- Calls that were never booked now are: the scene-text read, STT with no language, the people
  check after a background view draw; place reads book under their own label.
"""

import ast
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api import rc3_spend
from app.api.routes import rc3_bible, rc3_review, rc3_voice_bible, rc3_world
from app.core import credit_limit
from app.services.credits import get_tts_cost
from app.services.rc3_identity_assets import ledger_job
from app.workers.handlers import rc3_scene_text_check


# --- estimates -------------------------------------------------------------------------------


def test_an_image_draw_is_estimated_at_a_frame():
    assert credit_limit.estimate_usd("rc3_image_draw") == pytest.approx(credit_limit.FRAME_USD)


def test_voice_design_is_estimated_at_the_given_flat_price():
    assert credit_limit.estimate_usd("rc3_voice_design", {"usd": 0.25}) == pytest.approx(0.25)
    assert credit_limit.estimate_usd("rc3_voice_design") == 0.0


def test_a_reference_sample_is_estimated_by_its_characters():
    assert credit_limit.estimate_usd("rc3_voice_reference", {"dialogue_chars": 120}) == pytest.approx(get_tts_cost(120))


# --- the gate runs before the provider call --------------------------------------------------


def _calls_in_order(fn, first: str, then: str) -> bool:
    """True when ``fn``'s source awaits ``first`` before it reaches ``then``."""
    source = inspect.getsource(fn)
    return first in source and then in source and source.index(first) < source.index(then)


@pytest.mark.parametrize(
    ("fn", "provider"),
    [
        (rc3_bible.post_view_draw, "_paid("),
        (rc3_world.state_sheets, "_draw_state_sheet("),
        (rc3_world.abilities, "_draw_effect("),
        (rc3_world.background_views, "views.draw_view("),
        (rc3_voice_bible.design_voice, "design_previews("),
        (rc3_voice_bible.make_reference, "synthesize_dialogue("),
        (rc3_review.continue_rc3_review, "continue_review("),
    ],
)
def test_each_paid_route_checks_the_balance_before_it_pays(fn, provider):
    assert _calls_in_order(fn, "await enforce_spend(", provider)


def test_the_cheap_vision_checks_stay_ungated():
    # Bible check/read cost cents and are booked; refusing them would only get in the PD's way.
    for fn in (rc3_bible.post_view_check, rc3_bible.post_view_read):
        assert "enforce_spend" not in inspect.getsource(fn)


@pytest.mark.asyncio
async def test_frames_ctx_counts_the_direction_shots():
    runs = MagicMock()
    runs.get_direction = AsyncMock(return_value={"direction": {"shots": [{}, {}, {}]}})
    request = SimpleNamespace(project_id="p", run_id="r", direction_id="d")
    with patch.object(rc3_spend, "get_rc3_run_service", return_value=runs):
        ctx = await rc3_spend.frames_ctx(request)()
    assert ctx == {"count": 3}
    assert credit_limit.estimate_usd("rc3_frame", ctx) == pytest.approx(3 * credit_limit.FRAME_USD)


# --- calls that are now booked ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_clip_hands_the_booking_to_the_default_reader(monkeypatch):
    seen = {}

    async def fake_read(frames, api_key, book=None):
        seen["book"] = book
        return [[] for _ in frames]

    monkeypatch.setattr(rc3_scene_text_check, "read_frames", fake_read)
    monkeypatch.setattr(rc3_scene_text_check, "extract_frames", lambda path, stamps: [b"x" for _ in stamps])
    media = SimpleNamespace(video_duration=AsyncMock(return_value=5.0))
    book = AsyncMock()

    await rc3_scene_text_check.check_clip("clip.mp4", media, ["OPEN"], "key", book=book)

    assert seen["book"] is book


def test_place_reads_book_under_their_own_label():
    assert ledger_job("j", "u", "p").type.value == "rc3_identity_crop"
    assert ledger_job("j", "u", "p", "rc3_place_read").type.value == "rc3_place_read"


def test_the_background_view_people_check_is_given_a_payer():
    from app.services import rc3_background_views

    tree = ast.parse(inspect.getsource(rc3_background_views.draw_view))
    calls = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "people_check"
    ]
    assert calls, "draw_view no longer runs the people check"
    job_arg = calls[0].args[1]
    assert not (isinstance(job_arg, ast.Constant) and job_arg.value is None)


@pytest.mark.asyncio
async def test_stt_without_a_language_is_booked(monkeypatch):
    from app.workers.handlers import rc3_lipsync

    words = [{"word": "hi", "start": 0.0, "end": 1.5}]
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", AsyncMock(return_value=words))
    mux = rc3_lipsync.dialogue_mux
    monkeypatch.setattr(mux, "get_tts_v3_cache", AsyncMock(return_value=b"audio"), raising=False)
    monkeypatch.setattr(mux, "get_tts_v3_transcript", AsyncMock(return_value=None), raising=False)
    monkeypatch.setattr(mux, "put_tts_v3_transcript", AsyncMock(), raising=False)
    on_stt = AsyncMock()

    await rc3_lipsync.v3_line("p", "hi", "voice", "", "key", None, on_stt=on_stt)

    on_stt.assert_awaited_once_with(1.5)
