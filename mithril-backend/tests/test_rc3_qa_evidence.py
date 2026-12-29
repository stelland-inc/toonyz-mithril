"""Intent rc3-qa-evidence-can-mislead (master QA plan G-IMG-1, G-VID-1, G-OPS-2): evidence belongs to
the draw it describes, a frame says which model drew it, and an unpriced model is not booked silently."""

import logging

import pytest

from app.core import rc3_storyboard as core
from app.core import rc3_video
from app.providers.image import gemini as gemini_module
from app.services import credits
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_clip_handler import env as clip_env  # noqa: F401 - pytest fixture
from tests.test_rc3_frame_handler import env  # noqa: F401 - pytest fixture

# --- frames (G-IMG-1) ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_frame_records_the_whole_prompt_and_the_model_that_drew_it(env, monkeypatch):  # noqa: F811
    async def imagen_fallback(request, api_key):
        env.provider.requests.append((request, api_key))
        gemini_module.IMAGE_MODEL_USED.set("imagen-3.0-generate-001")
        from tests.test_rc3_frame_handler import _png

        return _png()

    monkeypatch.setattr(env.provider, "generate_image", imagen_fallback)
    monkeypatch.setattr(frame_handler.settings, "rc3_no_lettering_enabled", True)
    await frame_handler.process_rc3_frame("frame-1")
    frame = env.runs.frame
    sent = env.provider.requests[-1][0].prompt
    assert frame["sentPrompt"] == sent and sent.startswith(frame["imagePrompt"]) and sent != frame["imagePrompt"]
    assert frame["imageModel"] == "imagen-3.0-generate-001"


@pytest.mark.asyncio
async def test_a_redraw_clears_the_previous_draws_checks_only_with_the_gate(env, monkeypatch):  # noqa: F811
    env.runs.frame.update({"status": "done", "imageKey": "old.png", "visualQa": {"level": "hard"}})
    await frame_handler.process_rc3_frame("frame-1")
    assert env.runs.frame["visualQa"] == {"level": "hard"}  # gate off: unchanged behaviour
    monkeypatch.setattr(frame_handler.settings, "rc3_evidence_fixes_enabled", True)
    env.runs.frame.update({"visualQa": {"level": "hard"}})
    await frame_handler.process_rc3_frame("frame-1")
    assert env.runs.frame["visualQa"] is None
    assert env.runs.frame["history"][-1]["visualQa"] == {"level": "hard"}  # it went with its draw


def test_history_carries_a_draws_evidence_and_a_restore_brings_back_its_own():
    frame = {"status": "done", "imageKey": "cur", "imageUrl": "u2", "drawnAt": "t2", "prompt": "T", "imagePrompt": "T",
             "imageModel": "gemini-3-pro-image-preview", "sentPrompt": "T + blocks", "visualQa": {"level": "soft"},
             "history": [{"imageKey": "old", "imageUrl": "u1", "drawnAt": "t1", "prompt": "T", "costUsd": 0.04}]}
    entry = core.history_entry(frame)
    assert (entry["imageModel"], entry["sentPrompt"], entry["visualQa"]) == (
        "gemini-3-pro-image-preview", "T + blocks", {"level": "soft"})
    assert "imageModel" not in core.history_entry({"imageKey": "k", "prompt": "p", "status": "done"})
    fields = core.restore_frame(frame, "old", "T", evidence=True)
    assert (fields["imageModel"], fields["sentPrompt"], fields["visualQa"]) == (None, None, None)  # old had none
    assert fields["history"][-1]["visualQa"] == {"level": "soft"}
    off = core.restore_frame(frame, "old", "T")
    assert "visualQa" not in off  # gate off: unchanged
    assert off["imageModel"] is None  # #1200: shown on the page, so never the outgoing picture's


# --- clips (G-VID-1) -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_clip_draw_does_not_keep_the_last_draws_evidence(clip_env, monkeypatch):  # noqa: F811
    stale = {"status": "done", "videoKey": "old.mp4", "clipChecks": {"flags": ["IN_CLIP_CUT"]},
             "audioQa": {"level": "fail"}, "lastFrameUrl": "https://old/last.jpg", "dialogueTiming": [{"beatId": "B1"}],
             "lipsyncStatus": "applied", "visualQa": {"level": "hard"}, "reusedFrom": {"runId": "r0"}}
    clip_env.runs.clips["SH1"].update(stale)
    await clip_handler.process_rc3_clip("clip-SH1")
    kept = clip_env.runs.clips["SH1"]
    assert kept["clipChecks"] == stale["clipChecks"] and kept["lastFrameUrl"] == stale["lastFrameUrl"]  # gate off

    monkeypatch.setattr(clip_handler.settings, "rc3_evidence_fixes_enabled", True)
    clip_env.runs.clips["SH1"].update(stale)
    await clip_handler.process_rc3_clip("clip-SH1")
    fresh = clip_env.runs.clips["SH1"]
    assert fresh["status"] == "done" and fresh["videoKey"] != "old.mp4"
    for field in ("clipChecks", "audioQa", "lastFrameUrl", "dialogueTiming", "lipsyncStatus", "visualQa", "reusedFrom"):
        assert fresh[field] is None, field
    assert set(rc3_video.CLIP_DRAW_EVIDENCE) >= {"clipChecks", "audioQa", "lastFrameUrl", "visualQa"}


# --- the $0.01 fallback (G-OPS-2) --------------------------------------------------------------------------


def test_an_unpriced_model_is_booked_at_the_fallback_and_logged_once(caplog):
    credits._UNPRICED.clear()
    with caplog.at_level(logging.WARNING, logger=credits.__name__):
        assert credits.get_text_cost("gemini-9-ultra", 1000, 1000) == credits.DEFAULT_COST_USD
        assert credits.get_text_cost("gemini-9-ultra", 5, 5) == credits.DEFAULT_COST_USD
        assert credits.get_credit_cost("image", "nobody") == credits.DEFAULT_COST_USD
        assert credits.get_video_cost("nobody", 5) == pytest.approx(5 * credits.DEFAULT_COST_USD)
    warned = [r.getMessage() for r in caplog.records if "fallback" in r.getMessage()]
    assert len(warned) == 3 and "gemini-9-ultra" in warned[0]
    assert credits.get_credit_cost("image", "gemini") == pytest.approx(0.039)  # priced: unchanged
