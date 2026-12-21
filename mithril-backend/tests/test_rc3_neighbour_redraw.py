"""Owner decisions R-1 and R-2 (2026-11-18): a redrawn keyframe is sent its scene neighbours, and the PD cannot
redraw a shot while a neighbour is being drawn. Offline, $0: fakes for Firestore and the image model; ffmpeg runs for
real on a tiny generated clip."""

from __future__ import annotations

import asyncio
import copy
import io
import os
import subprocess
import tempfile
from datetime import UTC, datetime

import pytest

from app.api.routes import rc3_approvals
from app.core import provider_text, rc3_storyboard
from app.models.reference_roles import REFERENCE_ROLES
from app.prompts import image as image_prompts
from app.services import rc3_neighbours as nb
from app.services.firestore import Rc3StoryboardRefused
from app.workers.handlers import rc3_frame_generation as handler
from tests import test_rc3_storyboard_route as route_tests
from tests.test_rc3_frame_handler import FakeRuns, env  # noqa: F401

IDS = ("p", "r", "d", "s")


def _sb(shot_id):
    return {"shot_id": shot_id, "asset_ids": ["CHAR:P1", "BG:L1"],
            "start_state": f"Start {shot_id}.", "visual_instruction": f"Draw {shot_id}."}


def _storyboard(*shots):
    return {"storyboard": {"frames": [_sb(s) for s in shots]}}


def _done(shot_id, key=None, approved=True, qa=None, url=None):
    key = key or f"k-{shot_id}"
    frame = {"status": "done", "imageUrl": url or f"https://cdn/{shot_id}.png", "imageKey": key,
             "prompt": rc3_storyboard.frame_prompt(_sb(shot_id))}
    if approved:
        frame["approval"] = {"imageKey": key}
    if qa:
        frame["visualQa"] = {"level": qa}
    return frame


def _direction(*shots, scene="S1"):
    return {"direction": {"shots": [{"shot_id": s, "scene_id": scene} for s in shots]}}


class Runs:
    def __init__(self, frames=None, plans=None, clips=None):
        self.frames = frames or {}
        self.plans = plans or []
        self.clips = clips or {}

    async def get_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id):
        return self.frames.get(shot_id)

    async def list_video_plans(self, project_id, run_id, direction_id, storyboard_id):
        return list(self.plans)

    async def get_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id):
        return self.clips.get((plan_id, shot_id))


def _plan(plan_id, shots, created, prompts=None):
    prompts = prompts or {s: f"P-{s}" for s in shots}
    return {"id": plan_id, "createdAt": created, "framePrompts": {s: "x" for s in shots},
            "plan": {"jobs": [{"job_id": f"J-{s}", "shot_ids": [s]} for s in shots]},
            "generation": {"jobs": [{"job_id": f"J-{s}", "provider_prompt": prompts[s]} for s in shots]}}


def _clip(shot_id, key=None, prompt=None, last=True, video=True):
    clip = {"shotId": shot_id, "status": "done", "frameImageKey": key or f"k-{shot_id}",
            "providerPrompt": prompt or f"P-{shot_id}"}
    if last:
        clip["lastFrameUrl"] = f"https://cdn/{shot_id}.last.jpg"
    if video:
        clip["videoUrl"] = f"https://cdn/{shot_id}.mp4"
    return clip


class Downloads:
    def __init__(self, fail=()):
        self.urls, self.fail = [], set(fail)

    async def __call__(self, url):
        self.urls.append(url)
        if url in self.fail:
            raise RuntimeError("404")
        return f"bytes:{url}".encode()


SHOTS = ("SH0", "SH1", "SH2")
T0, T1 = datetime(2026, 11, 18, 1, tzinfo=UTC), datetime(2026, 11, 18, 2, tzinfo=UTC)


async def _gather(runs, shot="SH1", room=10, download=None, direction=None, storyboard=None):
    return await nb.gather(runs, IDS, direction or _direction(*SHOTS), storyboard or _storyboard(*SHOTS), shot,
                           download=download or Downloads(), room=room)


# --- the rules ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("frame, expected", [
    ({"status": "drawing"}, True),
    ({"status": "queued", "jobId": "j"}, True),
    ({"status": "queued", "waitingFor": "previous_shot"}, False),
    ({"status": "done", "jobId": "j"}, False),
    ({"status": "failed"}, False),
    (None, False),
])
def test_busy_is_the_pages_own_rule(frame, expected):
    assert nb.busy(frame) is expected


def test_a_neighbour_counts_only_when_done_current_and_not_failed_hard():
    sb = _storyboard(*SHOTS)
    assert nb.usable(_done("SH0"), "SH0", sb)
    assert nb.usable(_done("SH0", approved=False), "SH0", sb)  # unapproved but not failed hard
    assert nb.usable(_done("SH0", qa="hard"), "SH0", sb)  # approved wins over the check
    assert not nb.usable(_done("SH0", approved=False, qa="hard"), "SH0", sb)
    assert not nb.usable({**_done("SH0"), "prompt": "older text"}, "SH0", sb)  # drawn from text since edited
    assert not nb.usable({**_done("SH0"), "imageUrl": None}, "SH0", sb)
    assert not nb.usable({**_done("SH0"), "status": "drawing"}, "SH0", sb)
    assert not nb.usable(None, "SH0", sb)


def test_neighbours_stay_in_their_scene():
    direction = {"direction": {"shots": [{"shot_id": "SH0", "scene_id": "A"}, {"shot_id": "SH1", "scene_id": "B"},
                                         {"shot_id": "SH2", "scene_id": "B"}]}}
    assert nb.neighbours(direction, "SH1") == (None, "SH2")
    assert nb.neighbours(direction, "SH2") == ("SH1", None)
    assert nb.neighbours(direction, "SH9") == (None, None)


def test_the_text_says_what_happens_just_before_and_after_and_is_kept_short():
    text = nb.neighbour_text(_storyboard(*SHOTS), "SH0", "SH2")
    assert text.splitlines() == [nb.TEXT_HEAD, "- Just before this shot: Start SH0. Draw SH0.",
                                 "- Just after this shot: Start SH2."]
    assert nb.neighbour_text(_storyboard(*SHOTS), None, None) is None
    long = {"storyboard": {"frames": [{"shot_id": "SH0", "start_state": "x " * 500, "visual_instruction": ""}]}}
    line = nb.neighbour_text(long, "SH0", None).splitlines()[1]
    assert len(line) <= len("- Just before this shot: ") + nb.TEXT_MAX and line.endswith("…")


# --- gather ---------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_clips_the_neighbours_are_the_frames_before_and_after():
    downloads = Downloads()
    out = await _gather(Runs({"SH0": _done("SH0"), "SH2": _done("SH2")}), download=downloads)
    assert out["labels"] == [nb.LABEL_PREVIOUS, nb.LABEL_NEXT]
    assert out["roles"] == ["continuity", "next_shot"]
    assert downloads.urls == ["https://cdn/SH0.png", "https://cdn/SH2.png"]
    assert out["record"] == {"before": {"shotId": "SH0", "source": "frame", "imageKey": "k-SH0"},
                             "after": {"shotId": "SH2", "imageKey": "k-SH2"}}
    assert out["text"].startswith(nb.TEXT_HEAD)


@pytest.mark.asyncio
async def test_a_current_clip_gives_its_stored_last_frame():
    plans = [_plan("old", SHOTS, T0), _plan("new", SHOTS, T1)]
    clips = {("new", "SH0"): _clip("SH0"), ("old", "SH0"): _clip("SH0", last=False)}
    downloads = Downloads()
    out = await _gather(Runs({"SH0": _done("SH0"), "SH2": _done("SH2")}, plans, clips), download=downloads)
    assert out["labels"][0] == nb.LABEL_CLIP_END and out["record"]["before"]["source"] == "clip_last_frame"
    assert downloads.urls[0] == "https://cdn/SH0.last.jpg"  # the newest plan's clip


@pytest.mark.asyncio
async def test_a_clip_without_a_stored_last_frame_is_read_with_ffmpeg(monkeypatch):
    seen = []

    async def last(video):
        seen.append(video)
        return b"PNG-LAST"

    monkeypatch.setattr(nb, "ffmpeg_last_frame", last)
    clips = {("new", "SH0"): _clip("SH0", last=False)}
    downloads = Downloads()
    out = await _gather(Runs({"SH0": _done("SH0")}, [_plan("new", SHOTS, T1)], clips), download=downloads)
    assert out["images"][0] == b"PNG-LAST" and seen == [b"bytes:https://cdn/SH0.mp4"]
    assert out["record"]["before"]["source"] == "clip_last_frame"


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["stale prompt", "redrawn frame", "unapproved frame", "not done", "plan not current"])
async def test_a_clip_that_is_not_current_falls_back_to_the_frame(why):
    frame, plan, clip = _done("SH0"), _plan("new", SHOTS, T1), _clip("SH0")
    if why == "stale prompt":
        clip["providerPrompt"] = "an older prompt"
    elif why == "redrawn frame":
        clip["frameImageKey"] = "k-before-redraw"
    elif why == "unapproved frame":
        frame = _done("SH0", approved=False)
    elif why == "not done":
        clip["status"] = "generating"
    else:
        plan = {**plan, "framePrompts": {"SH0": "x"}}  # no longer fits the storyboard's shots
    out = await _gather(Runs({"SH0": frame}, [plan], {("new", "SH0"): clip}))
    assert out["labels"] == [nb.LABEL_PREVIOUS] and out["record"]["before"]["source"] == "frame"


@pytest.mark.asyncio
async def test_a_clip_that_cannot_be_read_falls_back_to_the_frame():
    clips = {("new", "SH0"): _clip("SH0")}
    downloads = Downloads(fail={"https://cdn/SH0.last.jpg"})
    out = await _gather(Runs({"SH0": _done("SH0")}, [_plan("new", SHOTS, T1)], clips), download=downloads)
    assert out["labels"] == [nb.LABEL_PREVIOUS] and out["record"]["before"]["source"] == "frame"


@pytest.mark.asyncio
async def test_unusable_or_unreadable_neighbours_are_left_out_and_nothing_raises():
    frames = {"SH0": _done("SH0", approved=False, qa="hard"), "SH2": _done("SH2")}
    out = await _gather(Runs(frames), download=Downloads(fail={"https://cdn/SH2.png"}))
    assert out["images"] == [] and out["record"] == {"before": None, "after": None}
    assert out["text"] is not None  # the story text still says what happens around the shot


@pytest.mark.asyncio
async def test_the_room_left_under_the_reference_limit_is_respected():
    frames = {"SH0": _done("SH0"), "SH2": _done("SH2")}
    assert (await _gather(Runs(frames), room=1))["labels"] == [nb.LABEL_PREVIOUS]
    assert (await _gather(Runs(frames), room=0))["images"] == []


@pytest.mark.asyncio
async def test_the_first_and_last_shots_have_one_neighbour():
    frames = {s: _done(s) for s in SHOTS}
    assert (await _gather(Runs(frames), shot="SH0"))["labels"] == [nb.LABEL_NEXT]
    assert (await _gather(Runs(frames), shot="SH2"))["labels"] == [nb.LABEL_PREVIOUS]


@pytest.mark.asyncio
async def test_busy_neighbours_names_the_neighbours_being_drawn():
    runs = Runs({"SH0": {"status": "drawing"}, "SH2": {"status": "queued", "jobId": "j"}, "SH3": {"status": "drawing"}})
    direction = _direction("SH0", "SH1", "SH2", "SH3")

    async def live(job_id):
        return job_id != "gone"

    async def gone(_job_id):
        return False

    assert await nb.busy_neighbours(runs, IDS, direction, "SH1", live=live) == ["SH0", "SH2"]
    assert await nb.busy_neighbours(runs, IDS, direction, "SH1", live=gone) == ["SH0"]  # a lost job draws nothing
    assert await nb.busy_neighbours(Runs({"SH0": _done("SH0")}), IDS, direction, "SH1", live=live) == []


def test_ffmpeg_reads_the_clips_last_frame_for_real():
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        clip = os.path.join(tmp, "clip.mp4")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=64x36:d=0.6:r=10",
             "-f", "lavfi", "-i", "color=c=blue:s=64x36:d=0.6:r=10", "-filter_complex", "[0][1]concat=n=2:v=1:a=0",
             "-pix_fmt", "yuv420p", clip], check=True)
        with open(clip, "rb") as handle:
            video = handle.read()
    png = asyncio.run(nb.ffmpeg_last_frame(video))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    red, green, blue = Image.open(io.BytesIO(png)).convert("RGB").getpixel((32, 18))
    assert blue > 150 and red < 80  # the last colour of the clip, not its first
    assert asyncio.run(nb.ffmpeg_last_frame(b"not a video")) is None


# --- the keyframe job (env: the frame-handler fakes) --------------------------------------------------------------------


class NeighbourRuns(FakeRuns):
    """The handler fakes with a three-shot scene; SH1 is the shot the job draws."""

    def __init__(self, redraw=True):
        super().__init__()
        own = self.storyboard["storyboard"]["frames"][0]
        self.storyboard["storyboard"]["frames"] = [_sb("SH0"), own, _sb("SH2")]
        self.direction["direction"] = {"shots": [{"shot_id": s, "scene_id": "S1"} for s in SHOTS]}
        if redraw:
            self.frame["imageKey"] = "k-SH1-old"
        self.others = {"SH0": _done("SH0"), "SH2": _done("SH2")}

    async def get_frame(self, *ids):
        return self.frame if ids[-1] == "SH1" else self.others.get(ids[-1])

    async def list_video_plans(self, *ids):
        return []


def _request(state):
    (request, _key), = state.provider.requests
    return request.model_dump()


async def _draw(env, monkeypatch, *, on, redraw):  # noqa: F811
    env.runs = NeighbourRuns(redraw=redraw)
    env.provider.requests.clear()
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", on)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    return _request(env), env.runs.frame


@pytest.mark.asyncio
async def test_a_redraw_is_sent_its_neighbours_and_says_what_happens_around_it(env, monkeypatch):  # noqa: F811
    request, frame = await _draw(env, monkeypatch, on=True, redraw=True)
    assert request["reference_labels"][-2:] == [nb.LABEL_PREVIOUS, nb.LABEL_NEXT]
    assert request["reference_roles"][-2:] == ["continuity", "next_shot"]
    assert "https://cdn/SH0.png" in env.downloads and "https://cdn/SH2.png" in env.downloads
    assert nb.TEXT_HEAD in request["prompt"] and "Just after this shot: Start SH2." in request["prompt"]
    assert frame["neighbours"] == {"before": {"shotId": "SH0", "source": "frame", "imageKey": "k-SH0"},
                                   "after": {"shotId": "SH2", "imageKey": "k-SH2"}}


@pytest.mark.asyncio
async def test_a_first_draw_and_the_setting_off_send_exactly_what_they_sent_before(env, monkeypatch):  # noqa: F811
    baseline, frame_off = await _draw(env, monkeypatch, on=False, redraw=True)
    first_draw, frame_first = await _draw(env, monkeypatch, on=True, redraw=False)
    off_first, _ = await _draw(env, monkeypatch, on=False, redraw=False)
    assert first_draw == off_first == baseline  # neighbours only on a redraw, only with the setting on
    assert nb.TEXT_HEAD not in baseline["prompt"]
    assert "neighbours" not in frame_off and "neighbours" not in frame_first


# --- the neighbour lock (job creation) ----------------------------------------------------------------------------------


class LockRuns(route_tests._FakeRuns):
    def __init__(self, frames):
        direction = copy.deepcopy(route_tests.DIRECTION)
        shot = direction["shots"][0]
        direction["shots"] = [{**shot, "shot_id": "SH0"}, shot, {**shot, "shot_id": "SH2"}]
        storyboard = route_tests._storyboard_doc(storyboard={"frames": [{"shot_id": s} for s in SHOTS]})
        super().__init__(direction=route_tests._direction_doc(direction=direction), storyboard=storyboard)
        self.by_shot = frames

    async def get_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id):
        return self.by_shot.get(shot_id)


def _lock(frames, **request):
    from app.models.job import Rc3FrameJobSubmitRequest

    runs = LockRuns(frames)
    return runs, Rc3FrameJobSubmitRequest(**{**route_tests.FRAME_REQUEST.model_dump(), **request})


@pytest.mark.asyncio
@pytest.mark.parametrize("neighbour", [{"status": "drawing"}, {"status": "queued", "jobId": "j0"}])
async def test_a_redraw_waits_while_a_neighbour_is_being_drawn(monkeypatch, neighbour):
    monkeypatch.setattr(route_tests.fs.settings, "rc3_neighbour_redraw_enabled", True)
    runs, request = _lock({"SH0": neighbour, "SH1": _done("SH1"), "SH2": _done("SH2")})
    service, ref = route_tests._service(monkeypatch, runs)

    async def live(job_id):
        return job_id == "j0"

    monkeypatch.setattr(service, "frame_job_is_live", live)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(request, "u1")
    assert exc.value.reason == "neighbour_drawing" and "SH0" in str(exc.value)
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["setting off", "first draw", "storyboard queue", "redraw chain", "check's redraw",
                                  "neighbours done", "waiting, no job"])
async def test_the_lock_holds_only_the_pds_own_redraw(monkeypatch, case):
    monkeypatch.setattr(route_tests.fs.settings, "rc3_neighbour_redraw_enabled", case != "setting off")
    own = {"status": "queued"} if case == "first draw" else _done("SH1")
    neighbour = {"status": "drawing"}
    if case == "neighbours done":
        neighbour = _done("SH0")
    elif case == "waiting, no job":
        neighbour = {"status": "queued", "waitingFor": "previous_shot"}
    runs, request = _lock({"SH0": neighbour, "SH1": own, "SH2": _done("SH2")},
                          chain=case == "storyboard queue", redraw_following=case == "redraw chain")
    service, _ref = route_tests._service(monkeypatch, runs)
    auto = {"of": "x", "corrections": []} if case == "check's redraw" else None
    job = await service.create_rc3_frame_job(request, "u1", auto_redraw=auto)
    assert job.rc3_shot_id == "SH1"


# --- the switches, the role and its words -------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("sequential, neighbour", [(True, False), (False, True)])
async def test_the_page_reads_both_switches_from_the_server(monkeypatch, sequential, neighbour):
    settings = rc3_approvals.get_settings()
    monkeypatch.setattr(settings, "rc3_sequential_keyframes_enabled", sequential)
    monkeypatch.setattr(settings, "rc3_neighbour_redraw_enabled", neighbour)
    config = await rc3_approvals.rc3_config(route_tests.USER)
    assert (config["sequentialKeyframes"], config["neighbourRedraw"]) == (sequential, neighbour)


def test_the_next_shot_role_has_its_own_words_and_never_says_previous():
    assert "next_shot" in REFERENCE_ROLES
    intro = image_prompts.ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(part="intro", index=1, label="the next shot",
                                                                     role="next_shot")
    assert intro == f"Reference 2 — the next shot (next shot: {image_prompts.NEXT_SHOT_NOTE}):"
    assert "previous" not in intro
    assert provider_text.label("", {}, None, "next_shot") == "next shot"
