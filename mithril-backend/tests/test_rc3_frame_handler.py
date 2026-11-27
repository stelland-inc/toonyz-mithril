"""#982 step 4 — RC3 frame handler: references → Gemini image → S3 → frame doc."""

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.core import rc3_direction
from app.models.job import JobStatus, JobType
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_frame_generation as handler

KEY = "rc3/proj-1/run-1/storyboard/sb-1/frames/SH1/frame-1.png"


def _png(width=16, height=9):
    out = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


def _sources():
    return rc3_direction.build_assets(
        [
            {
                "id": "d1",
                "name": "P1",
                "category": "character",
                "description": "hero",
                "designSheetImageRef": "https://cdn/p1.png",
            }
        ],
        [
            {
                "id": "b1",
                "name": "Alley",
                "matchedLocationId": "L1",
                "partIndex": 0,
                "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}],
            }
        ],
    )["assetSources"]


class FakeCredits:
    """#1014: records ledger rows; ``raises`` simulates a ledger outage."""

    def __init__(self):
        self.rows = []
        self.raises = False

    async def record_credit(self, **kwargs):
        if self.raises:
            raise RuntimeError("ledger down")
        self.rows.append(kwargs)


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeRuns:
    def __init__(self):
        self.run = {"views": {"scriptDigest": "d0"}}
        self.direction = {"assetSources": _sources(), "scriptDigest": "d0"}
        self.storyboard = {
            "status": "ready",
            "storyboard": {
                "frames": [
                    {
                        "shot_id": "SH1",
                        "asset_ids": ["CHAR:P1", "BG:L1"],
                        "start_state": "Start.",
                        "visual_instruction": "Draw it.",
                    }
                ]
            },
            "imageSettings": {"stylePrompt": "ink", "aspectRatio": "16:9"},
        }
        self.frame = {"order": 0, "status": "queued", "missing": [], "approval": {"imageKey": "x"}}
        self.writes = []
        self.props = []
        self.backgrounds = []

    async def list_character_props(self, project_id):
        return self.props

    async def list_object_props(self, project_id):
        return []

    async def list_backgrounds(self, project_id):
        return self.backgrounds

    async def get_run(self, *ids):
        return self.run

    async def get_direction(self, *ids):
        return self.direction

    async def get_storyboard(self, *ids):
        return self.storyboard

    async def get_frame(self, *ids):
        return self.frame

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        assert "approval" not in fields
        self.writes.append(fields)
        self.frame.update(fields)


class FakeImageProvider:
    def __init__(self):
        self.requests = []
        self.error = None

    def validate_request(self, request):
        return None

    async def generate_image(self, request, api_key):
        self.requests.append((request, api_key))
        if self.error:
            raise self.error
        return _png()


@pytest.fixture
def env(monkeypatch):
    uploads = {}
    downloads = []

    async def fake_upload(image_bytes, key, content_type="image/png"):
        uploads[key] = image_bytes
        return f"https://cdn/{key}"

    state = SimpleNamespace(downloads=downloads, fail_download=None)

    async def fake_download(url):
        downloads.append(url)
        if state.fail_download and state.fail_download in url:
            raise RuntimeError("404")
        return _png()

    job = SimpleNamespace(
        id="frame-1",
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        rc3_storyboard_id="sb-1",
        rc3_shot_id="SH1",
        user_id="u1",
        type=JobType.RC3_FRAME,
        status=JobStatus.PENDING,
    )
    state.credits = FakeCredits()
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: state.credits)
    state.job, state.queue, state.runs = job, FakeQueue(job), FakeRuns()
    state.provider, state.uploads = FakeImageProvider(), uploads

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: state.queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: state.runs)
    monkeypatch.setattr(handler, "gemini_image_provider", state.provider)
    monkeypatch.setattr(handler, "download_image", fake_download)
    monkeypatch.setattr(handler, "upload_image", fake_upload)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    return state


@pytest.mark.asyncio
async def test_draw_records_prompt_references_image_cost_and_latency(env):
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"
    frame = env.runs.frame
    assert frame["status"] == "done" and frame["error"] is None
    assert frame["imageKey"] == KEY and frame["imageUrl"] == f"https://cdn/{KEY}"
    assert frame["prompt"] == "Start.\n\nDraw it."
    assert (frame["stylePrompt"], frame["aspectRatio"]) == ("ink", "16:9")
    assert [r["assetId"] for r in frame["references"]] == ["CHAR:P1", "BG:L1"]
    assert frame["costUsd"] == pytest.approx(0.134) and frame["latencyMs"] >= 0
    assert frame["history"] == []
    assert KEY in env.uploads
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_image_request_has_references_labels_roles_and_exact_prompt(env):
    await handler.process_rc3_frame("frame-1")

    request, api_key = env.provider.requests[0]
    assert api_key == "key"
    assert request.prompt == "Start.\n\nDraw it." and request.style_prompt == "ink"
    assert len(request.reference_images) == 2
    assert request.reference_labels == ["P1", "Alley"]
    assert request.reference_roles == ["sheet", "background"]
    assert request.aspect_ratio == "16:9"
    assert env.downloads == ["https://cdn/p1.png", "https://cdn/a.png"]


@pytest.mark.asyncio
async def test_redraw_pushes_old_image_to_history_and_writes_new_key(env):
    env.runs.frame.update(
        {
            "status": "done",
            "imageKey": "old/key.png",
            "imageUrl": "https://cdn/old/key.png",
            "drawnAt": "2026-10-29T00:00:00+00:00",
            "prompt": "Old text.",
            "costUsd": 0.04,
            "history": [{"imageKey": "older.png"}],
        }
    )

    await handler.process_rc3_frame("frame-1")

    frame = env.runs.frame
    assert frame["imageKey"] == KEY
    assert frame["history"] == [
        {"imageKey": "older.png"},
        {
            "imageKey": "old/key.png",
            "imageUrl": "https://cdn/old/key.png",
            "drawnAt": "2026-10-29T00:00:00+00:00",
            "prompt": "Old text.",
            "costUsd": 0.04,
        },
    ]
    # the page-written approval is untouched (pinned to the old imageKey)
    assert frame["approval"] == {"imageKey": "x"}


@pytest.mark.asyncio
async def test_final_write_sets_image_prompt(env):
    await handler.process_rc3_frame("frame-1")
    assert env.runs.frame["imagePrompt"] == "Start.\n\nDraw it."


@pytest.mark.asyncio
async def test_redraw_after_failed_draw_gives_history_entry_null_prompt(env):
    env.runs.frame.update(
        {"status": "failed", "imageKey": "old/key.png", "imageUrl": "u", "prompt": "Never drawn."}
    )
    await handler.process_rc3_frame("frame-1")
    assert env.runs.frame["history"][-1]["imageKey"] == "old/key.png"
    assert env.runs.frame["history"][-1]["prompt"] is None


@pytest.mark.asyncio
async def test_failed_redraw_keeps_snapshot_so_the_old_image_stays_restorable(env):
    env.runs.frame.update(
        {"status": "done", "imageKey": "old/key.png", "imageUrl": "u", "prompt": "Old text."}
    )
    env.provider.error = RuntimeError("400 invalid")
    await handler.process_rc3_frame("frame-1")
    frame = env.runs.frame
    assert frame["status"] == "failed" and frame["imagePrompt"] == "Old text."
    assert frame["prompt"] == "Start.\n\nDraw it."


@pytest.mark.asyncio
async def test_redraw_keeps_an_existing_image_prompt_as_the_entry_text(env):
    env.runs.frame.update(
        {"status": "done", "imageKey": "old/key.png", "imageUrl": "u",
         "prompt": "Old text.", "imagePrompt": "Old text."}
    )
    await handler.process_rc3_frame("frame-1")
    assert env.runs.frame["history"][-1]["prompt"] == "Old text."
    assert env.runs.frame["imagePrompt"] == "Start.\n\nDraw it."


@pytest.mark.asyncio
async def test_reference_fetch_failure_fails_frame_naming_the_asset(env):
    env.fail_download = "a.png"
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert env.runs.frame["status"] == "failed"
    assert "BG:L1" in env.runs.frame["error"]
    assert env.provider.requests == [] and env.uploads == {}
    assert env.queue.failures[0][0] == "provider_error"


@pytest.mark.asyncio
async def test_shot_without_sheet_is_drawn_without_it(env):
    env.runs.direction = {"assetSources": {}}
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"
    assert env.runs.frame["references"] == []
    assert env.provider.requests[0][0].reference_images == []
    assert env.downloads == []


@pytest.mark.asyncio
async def test_provider_error_marks_failed_with_prompt_length_and_keeps_old_image(env):
    env.runs.frame.update({"imageKey": "old/key.png", "status": "done"})
    env.provider.error = RuntimeError("400 invalid")
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    frame = env.runs.frame
    assert frame["status"] == "failed" and "400 invalid" in frame["error"]
    assert "prompt length 16" in frame["error"]
    assert frame["imageKey"] == "old/key.png"
    assert env.uploads == {}


@pytest.mark.asyncio
async def test_unknown_shot_and_missing_docs_fail(env):
    env.job.rc3_shot_id = "NOPE"
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "failed"

    env.job.rc3_shot_id = "SH1"
    env.runs.storyboard = None
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "failed"
    assert env.provider.requests == []


@pytest.mark.asyncio
async def test_missing_gemini_key_fails(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "gemini_api_key", "")
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert "Gemini API key" in env.queue.failures[0][1]


@pytest.mark.asyncio
async def test_script_edited_mid_job_fails_the_frame_and_keeps_the_old_image(env):
    env.runs.run["views"] = {"scriptDigest": "d1"}  # a PD edit landed while the image drew
    env.runs.frame.update({"imageKey": "old/key.png", "status": "done"})

    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    frame = env.runs.frame
    assert frame["status"] == "failed" and "script_changed" in frame["error"]
    assert frame["imageKey"] == "old/key.png"  # no new image recorded
    assert env.queue.failures and env.queue.statuses == [JobStatus.GENERATING]


@pytest.mark.asyncio
async def test_direction_edited_mid_job_fails_the_frame_and_keeps_the_old_image(env):
    env.runs.direction["directionDigest"] = "new"  # a PD direction edit landed mid-draw
    env.runs.storyboard["directionDigest"] = "old"
    env.runs.frame.update({"imageKey": "old/key.png", "status": "done"})

    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    frame = env.runs.frame
    assert frame["status"] == "failed" and "direction_changed" in frame["error"]
    assert frame["imageKey"] == "old/key.png"


@pytest.mark.asyncio
async def test_frame_records_provider_text_check_on_the_sent_prompt(env):
    await handler.process_rc3_frame("frame-1")

    # The prompt is English: share 0, not flagged (#1010 D5).
    assert env.runs.frame["providerTextCheck"] == {"hangulShare": 0.0, "flagged": False}


@pytest.mark.asyncio
async def test_frame_with_korean_text_is_flagged_but_still_drawn(env, monkeypatch):
    monkeypatch.setattr(
        handler.rc3_storyboard,
        "frame_request",
        lambda frame, sources: {"prompt": "병실에서 기사가 검을 든다", "references": []},
    )

    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"  # warn-only: never blocks
    assert env.runs.frame["providerTextCheck"] == {"hangulShare": 1.0, "flagged": True}

@pytest.mark.asyncio
async def test_unexpected_crash_fails_job_and_doc_instead_of_hanging(env, monkeypatch):
    # The task wrapper only logs; an uncaught crash used to leave the job GENERATING and
    # the doc in progress, so the stage loaded forever.
    def boom(*args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(handler.rc3_storyboard, "frame_request", boom)
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert env.runs.frame["status"] == "failed"
    assert "IndexError" in env.runs.frame["error"]
    assert env.queue.failures == [("internal_error", "IndexError: list index out of range")]


@pytest.mark.asyncio
async def test_draw_books_one_frame_image_row(env):
    await handler.process_rc3_frame("frame-1")

    assert len(env.credits.rows) == 1
    row = env.credits.rows[0]
    assert (row["job_type"], row["provider_id"]) == ("rc3_frame", "gemini")
    assert row["cost_usd"] == pytest.approx(0.134)
    assert (row["user_id"], row["project_id"], row["job_id"]) == ("u1", "proj-1", "frame-1")


@pytest.mark.asyncio
async def test_upload_failure_after_the_image_returned_is_still_booked(env, monkeypatch):
    async def broken_upload(image_bytes, key, content_type="image/png"):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(handler, "upload_image", broken_upload)
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert len(env.credits.rows) == 1


@pytest.mark.asyncio
async def test_provider_raise_books_nothing(env):
    env.provider.error = RuntimeError("400 invalid")
    await handler.process_rc3_frame("frame-1")

    assert env.credits.rows == []


@pytest.mark.asyncio
async def test_ledger_outage_does_not_change_the_frame_result(env):
    env.credits.raises = True
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"
    assert env.runs.frame["status"] == "done" and env.credits.rows == []


# --- #1027 S9: the draw reads the sheets as they are now -------------------------------------


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_draw_uses_a_redrawn_sheet_without_a_new_direction(env):
    props = [
        {"id": "d1", "name": "P1", "category": "character", "description": "hero",
         "designSheetImageRef": "https://cdn/p1.png"}
    ]
    backgrounds = [
        {"id": "b1", "name": "Alley", "matchedLocationId": "L1", "partIndex": 0,
         "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}]}
    ]
    built = rc3_direction.build_assets(props, backgrounds)
    env.runs.direction = {
        "assetSources": built["assetSources"],
        "sheetPin": built["sheetPin"],
        "scriptDigest": "d0",
    }
    # The PD redraws the character sheet after the direction was made: same description.
    env.runs.props = [{**props[0], "designSheetImageRef": "https://cdn/p1-redrawn.png", "sheetDrawnAt": 9}]
    env.runs.backgrounds = backgrounds

    await handler.process_rc3_frame("frame-1")

    assert env.downloads == ["https://cdn/p1-redrawn.png", "https://cdn/a.png"]
    sent = [w for w in env.runs.writes if "references" in w][0]["references"]
    assert [(r["assetId"], r["imageRef"]) for r in sent] == [
        ("CHAR:P1", "https://cdn/p1-redrawn.png"),
        ("BG:L1", "https://cdn/a.png"),
    ]


# --- #1027 S13 / R6: only this frame's own inputs can void its draw --------------------------


def _per_shot(env):
    """A storyboard made after #1027: it pins shotDirections, so a direction shot edit keeps it current."""
    env.runs.storyboard["shotDirections"] = {"SH1": "pinned"}
    env.runs.storyboard["directionDigest"] = "old"
    env.runs.direction["directionDigest"] = "new"  # another shot was edited since the storyboard


def _during_the_draw(env, change):
    """Run ``change`` after the provider returned the image, before the final check."""
    original = env.provider.generate_image

    async def generate_image(request, api_key):
        image = await original(request, api_key)
        change()
        return image

    env.provider.generate_image = generate_image


@pytest.mark.asyncio
async def test_a_direction_shot_edit_elsewhere_does_not_throw_the_draw_away(env):
    _per_shot(env)

    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"
    assert env.runs.frame["status"] == "done" and env.runs.frame["imageKey"]


@pytest.mark.asyncio
async def test_the_frames_own_text_edited_mid_draw_fails_and_keeps_the_old_image(env):
    _per_shot(env)
    env.runs.frame.update({"imageKey": "old/key.png", "status": "done"})

    def edit():
        env.runs.storyboard["storyboard"]["frames"][0]["start_state"] = "Edited while it drew."

    _during_the_draw(env, edit)
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert "shot_input_changed" in env.runs.frame["error"]
    assert env.runs.frame["imageKey"] == "old/key.png"


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_a_sheet_the_frame_used_redrawn_mid_draw_fails_the_draw(env):
    _per_shot(env)
    props = [
        {"id": "d1", "name": "P1", "category": "character", "description": "hero",
         "designSheetImageRef": "https://cdn/p1.png"}
    ]
    backgrounds = [
        {"id": "b1", "name": "Alley", "matchedLocationId": "L1", "partIndex": 0,
         "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}]}
    ]
    built = rc3_direction.build_assets(props, backgrounds)
    env.runs.direction.update({"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]})
    env.runs.props, env.runs.backgrounds = props, backgrounds

    def redraw():
        env.runs.props = [{**props[0], "designSheetImageRef": "https://cdn/p1-new.png"}]

    _during_the_draw(env, redraw)
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed" and "shot_input_changed" in env.runs.frame["error"]


@pytest.mark.asyncio
async def test_a_sheet_the_frame_does_not_use_redrawn_mid_draw_does_not_matter(env):
    _per_shot(env)
    props = [
        {"id": "d1", "name": "P1", "category": "character", "description": "hero",
         "designSheetImageRef": "https://cdn/p1.png"},
        {"id": "d2", "name": "P2", "category": "character", "description": "other",
         "designSheetImageRef": "https://cdn/p2.png"},
    ]
    backgrounds = [
        {"id": "b1", "name": "Alley", "matchedLocationId": "L1", "partIndex": 0,
         "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}]}
    ]
    built = rc3_direction.build_assets(props, backgrounds)
    env.runs.direction.update({"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]})
    env.runs.props, env.runs.backgrounds = props, backgrounds  # SH1 uses CHAR:P1 and BG:L1 only

    def redraw_p2():
        env.runs.props = [props[0], {**props[1], "designSheetImageRef": "https://cdn/p2-new.png"}]

    _during_the_draw(env, redraw_p2)
    result = await handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"


# --- #1037 D7: the text card in the frame request ------------------------------------------

SCENE_SCRIPT = {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "actor_refs": [], "text": "x"}]}]}
SCENE_ENTRIES = [{"id": "ST1", "beatId": "B1", "itemId": "I_NOTE", "text": "가자", "source": "auto"}]


def _with_scene_text(env, monkeypatch, enabled=True):
    env.runs.run.update({"script": SCENE_SCRIPT, "sceneText": SCENE_ENTRIES})
    env.runs.direction["direction"] = {"shots": [{"shot_id": "SH1", "primary_beat_ids": ["B1"]}]}
    monkeypatch.setattr(handler.settings, "rc3_scene_text_enabled", enabled)

    async def fake_cards(project_id, texts):
        return [{"itemId": i, "text": t, "imageRef": "https://cdn/card.png"} for i, t in texts.items()]

    monkeypatch.setattr(handler, "upload_scene_cards", fake_cards)


@pytest.mark.asyncio
async def test_gate_off_frame_request_and_doc_are_unchanged_even_for_a_text_shot(env, monkeypatch):
    _with_scene_text(env, monkeypatch, enabled=False)

    await handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert request.prompt == "Start.\n\nDraw it."
    assert request.reference_labels == ["P1", "Alley"]
    assert env.downloads == ["https://cdn/p1.png", "https://cdn/a.png"]
    assert not {"sceneText", "sceneTextRefs", "sceneTextNoRoom"} & set(env.runs.frame)


@pytest.mark.asyncio
async def test_gate_on_text_shot_sends_the_card_last_and_records_the_text(env, monkeypatch):
    _with_scene_text(env, monkeypatch)

    await handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert len(request.reference_images) == 3 and env.downloads[-1] == "https://cdn/card.png"
    assert request.reference_roles == ["sheet", "background", "sheet"]
    assert request.reference_labels[-1] == "the words written on the item (show exactly '가자')"
    assert request.prompt == (
        "Start.\n\nDraw it.\n\nThe words written on the paper note read exactly '가자'; no other writing on it."
    )
    frame = env.runs.frame
    assert frame["prompt"] == "Start.\n\nDraw it."  # the stored text is unchanged: currency compares it
    assert [r["assetId"] for r in frame["references"]] == ["CHAR:P1", "BG:L1"]  # card never in references
    assert frame["sceneText"] == {"I_NOTE": "가자"} and frame["sceneTextNoRoom"] is False
    assert frame["sceneTextRefs"][0]["imageRef"] == "https://cdn/card.png"


@pytest.mark.asyncio
async def test_gate_on_shot_without_text_sends_no_card_and_records_empty_text(env, monkeypatch):
    _with_scene_text(env, monkeypatch)
    env.runs.run["sceneText"] = []

    await handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert request.prompt == "Start.\n\nDraw it." and len(request.reference_images) == 2
    assert env.runs.frame["sceneText"] == {} and env.runs.frame["sceneTextRefs"] == []


@pytest.mark.asyncio
async def test_gate_on_frame_is_current_after_its_own_draw(env, monkeypatch):
    from app.core import rc3_video

    _with_scene_text(env, monkeypatch)
    await handler.process_rc3_frame("frame-1")

    frame = {**env.runs.frame, "shotId": "SH1"}
    assert rc3_video.frame_image_current(frame, env.runs.storyboard, None, {"SH1": {"I_NOTE": "가자"}}) is True
    assert rc3_video.frame_image_current(frame, env.runs.storyboard, None, {"SH1": {"I_NOTE": "가자!"}}) is False
