"""RC3 final-cut handler (#1017).

Orchestration only; the pure logic is `app/core/video_cut.py`. One job cuts one video plan's
clips into a single captioned file: it checks every clip key against the clip docs (D14), downloads
the files by key, probes them, runs one ffmpeg graph, uploads
`projects/{projectId}/rc3/{runId}/cuts/{jobId}.{ext}`, writes the cut doc
`.../videoPlans/{planId}/cuts/{jobId}` and the project's `finalVideoUrl` (D17).

With a music track (#1044) the handler checks the track doc first (D10),
downloads its audio, runs an audio-only loudnorm measure pass, then renders with the readings (D12).

The browser sends ids and keys, never URLs. A `video_key` is accepted only if it is that clip's
current `videoKey` or one of its `history[].videoKey`; anything else fails the job with
`invalid_request` before a file is read. Free: no provider call and no credit booking (D19);
`latencyMs` and `renderSec` go to the cut doc and the log.
"""

import asyncio
import dataclasses
import json
import logging
import math
import os
import re
import shutil
import tempfile
import time
from typing import Any

from app.config import get_settings
from app.core import (
    clip_checks,
    loudness,
    rc3_audio_qa,
    rc3_episode_state,
    rc3_export_check,
    rc3_jl_cuts,
    rc3_ledger,
    rc3_native_audio,
    rc3_scene_graph,
    rc3_sound_plan,
    rc3_visual_qa,
    rc4_clip_sounds,
    rc4_cut_joins,
    rc4_final_mix,
    rc4_first_frame_voice,
    rc4_line_acting,
    rc4_music_sections,
    rc4_music_theme,
    rc4_sound_plan,
    rc4_story_music,
    story_position,
    video_cut,
)
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.runtime.errors import STATE_UNAVAILABLE
from app.services import s3
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.handlers import rc3_sound

logger = logging.getLogger(__name__)

RENDER_TIMEOUT_SEC = 900
# How often the render's progress is written (the page shows a bar from it).
PROGRESS_WRITE_EVERY_SEC = 2.0
# The last picture of a clip is read this far before it ends, so there is always one.
SEAM_BACK_SEC = 0.1
# RC4 SA-P4 P4-C-4 (owner decision QPC4-4): the sound of a cut whose verified scene state cannot be read.
STATE_UNAVAILABLE_MESSAGE = "The verified scene state of this episode could not be read, so the sound was not mixed"
# Set by ``_lay_sound`` on its report when the verified scene state could not be read; the worker pops it before
# the report is stored, so it is never a field of the cut doc.
_STATE_UNAVAILABLE_MARK = "_stateUnavailable"
# RC4 SA-P4 P4-C-5 (owner decision QPC5-2): the end state of a cut whose verified scene state cannot be read.
END_STATE_UNAVAILABLE_MESSAGE = (
    "The verified scene state of this episode could not be read, so its end state was not kept for the next episode"
)


class CutFailedError(Exception):
    """A cut that cannot be made; ``code`` is the job's error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CutCancelledError(Exception):
    pass


# --- Seams the tests replace ----------------------------------------------------------


async def _probe(path: str) -> tuple[float, bool]:
    """``(duration seconds, has audio)`` of a local file via ffprobe."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
        "-of", "json", path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffprobe failed: {err.decode(errors='replace')[-300:]}")
    data = json.loads(out or b"{}")
    duration = float((data.get("format") or {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams") or [])
    return duration, has_audio


async def _run_ffmpeg(args: list[str], total_sec: float, on_progress: Any) -> None:
    """Run ffmpeg; ``on_progress(0..1)`` is called as the render advances."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )

    async def read_progress() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            match = re.match(r"out_time_(?:us|ms)=(\d+)", raw.decode(errors="replace"))
            if match and total_sec > 0:
                await on_progress(min(1.0, int(match.group(1)) / 1_000_000 / total_sec))

    async def run() -> bytes:
        assert proc.stderr is not None
        _, err = await asyncio.gather(read_progress(), proc.stderr.read())
        await proc.wait()
        return err

    try:
        err = await asyncio.wait_for(run(), timeout=RENDER_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        raise CutFailedError("timeout", f"The render took longer than {RENDER_TIMEOUT_SEC} s") from None
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffmpeg failed: {err.decode(errors='replace')[-500:]}")


async def _ignore_progress(fraction: float) -> None:
    return None


async def _measure_loudnorm(args: list[str]) -> video_cut.LoudnormMeasure:
    """Pass 1 of the two-pass loudnorm (D12): run the audio-only graph, read its JSON."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=RENDER_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        raise CutFailedError("timeout", f"The loudness pass took longer than {RENDER_TIMEOUT_SEC} s") from None
    text = err.decode(errors="replace")
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffmpeg failed: {text[-500:]}")
    try:
        return video_cut.parse_loudnorm_json(text)
    except ValueError as exc:
        raise CutFailedError("internal_error", str(exc)) from exc


# --- The job --------------------------------------------------------------------------


def _check_clip_keys(requested: list[dict], clips_by_shot: dict[str, dict]) -> None:
    """D14: every ``video_key`` must be that clip's current draw or one of its history."""
    for item in requested:
        shot_id = item["shot_id"]
        doc = clips_by_shot.get(shot_id)
        if not doc:
            raise CutFailedError("invalid_request", f"Shot {shot_id} has no clip in this plan")
        allowed = {doc.get("videoKey")} | {h.get("videoKey") for h in doc.get("history") or []}
        allowed.discard(None)
        if item["video_key"] not in allowed:
            raise CutFailedError("invalid_request", f"The video for shot {shot_id} is not one of its draws")


async def _check_music_track(runs: Any, ids: tuple[str, ...], plan_id: str, track_id: str) -> dict:
    """D10: the track must be a completed doc under this plan; returns the doc."""
    track = await runs.get_music_track(*ids, plan_id, track_id)
    if not track or track.get("status") != "completed" or not track.get("audioKey"):
        raise CutFailedError("invalid_request", f"Music track {track_id} is not a finished track of this plan")
    return track


def _to_cut_clip(item: dict, path: str, duration: float, has_audio: bool) -> video_cut.CutClip:
    return video_cut.CutClip(
        path=path,
        source_duration=duration,
        has_audio=has_audio,
        trim_in=item.get("trim_in"),
        trim_out=item.get("trim_out"),
        playback_rate=item.get("playback_rate"),
        volume=item.get("volume"),
        fade_in=item.get("fade_in"),
        fade_out=item.get("fade_out"),
        caption=item.get("caption"),
        cues=[
            video_cut.CaptionCue(c["start_sec"], c["end_sec"], c["text"])
            for c in item.get("caption_cues") or []
        ],
    )


async def process_rc3_cut(job_id: str) -> dict:
    """Cut one plan's clips into a single video and upload it."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-CUT] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    ids = (
        job.project_id,
        job.rc3_run_id or "",
        job.rc3_direction_id or "",
        job.rc3_storyboard_id or "",
    )
    plan_id = job.rc3_plan_id or ""
    started = time.monotonic()

    async def update_cut(fields: dict[str, Any]) -> None:
        await runs.update_cut(*ids, plan_id, job_id, fields)

    async def check_cancelled() -> None:
        current = await job_queue_service.get_job(job_id)
        if current and current.cancellation_requested:
            raise CutCancelledError()

    state = JobStateMachine(job.id, job.status)
    tmpdir = tempfile.mkdtemp(prefix=f"rc3cut_{job_id}_")
    try:
        state.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job.id, JobStatus.PREPARING)
        await update_cut({"status": "running", "progress": 0.0})

        requested = job.rc3_cut_clips or []
        plan_doc = await runs.get_video_plan(*ids, plan_id) or {}
        plan_shots = [j["shot_ids"][0] for j in (plan_doc.get("plan") or {}).get("jobs", [])]
        clips_by_shot = {c["shotId"]: c for c in await runs.list_clips(*ids, plan_id)}
        _check_clip_keys(requested, clips_by_shot)
        # CC-13: a first-frame render still waiting for its approved voice is not cut in (the job's code is one of its
        # error codes; the message opens with CUT_PENDING).
        pending = rc4_first_frame_voice.cut_refusal(requested, clips_by_shot)
        if pending:
            raise CutFailedError("invalid_request", pending)
        from app.services import rc4_fact_sync

        if rc4_fact_sync.enabled():
            # Slice 6 (S6-2): a take made before an approved fact changed (or one whose record of what it was made from
            # is missing) is not cut in; nothing is read or rendered (the job's message opens with FACT_SYNC_STALE).
            stale = await rc4_fact_sync.cut_refusal(runs, ids, plan_id, requested, clips_by_shot)
            if stale:
                raise CutFailedError("invalid_request", stale)
        dialogue_check: dict[str, Any] | None = None
        if get_settings().rc3_dialogue_director_enabled and plan_doc.get("dialogueRecord"):
            # Audio V6 (test 7): each line of the record against what its clip voiced.
            from app.core import rc3_dialogue_record

            dialogue_check = {
                "issues": rc3_dialogue_record.attribution(
                    plan_doc["dialogueRecord"], list(clips_by_shot.values()),
                    bible=get_settings().rc3_voice_bible_enabled,
                ),
                "lines": len(plan_doc["dialogueRecord"].get("lines") or []),
            }
        music_request = job.rc3_cut_music
        track: dict = {}
        if music_request:  # D10: refused before any file is read
            track = await _check_music_track(runs, ids, plan_id, music_request["track_id"])
        left_out = [s for s in plan_shots if s not in {r["shot_id"] for r in requested}]

        options = video_cut.normalize_options(job.rc3_cut_options)
        font_path = get_settings().rc3_cut_font_path
        if job.rc3_cut_captions_enabled and not os.path.isfile(font_path):
            raise CutFailedError("internal_error", "The caption font is missing on the worker")

        cut_clips: list[video_cut.CutClip] = []
        # A shot may be in the cut more than once (a split clip's halves, a copy), always with one draw: each draw is
        # downloaded and probed once, and every entry of it reads the same file with its own trim.
        keys = list(dict.fromkeys(item["video_key"] for item in requested))
        fetched: dict[str, bytes] = {}
        if get_settings().rc3_throughput_enabled:
            # Audit P2.1 (PERF-15): the clips are fetched four at a time, not one after another.
            gate = asyncio.Semaphore(4)

            async def fetch(key: str) -> None:
                async with gate:
                    fetched[key] = await s3.download_binary_object(key)

            await check_cancelled()
            await asyncio.gather(*(fetch(key) for key in keys))
        local_files: dict[str, tuple[str, float, bool]] = {}
        inner_trims: list[dict[str, Any]] = []
        for item in requested:
            await check_cancelled()
            key = item["video_key"]
            if key not in local_files:
                local = os.path.join(tmpdir, f"clip_{len(local_files)}.mp4")
                data = fetched.pop(key) if key in fetched else await s3.download_binary_object(key)
                await asyncio.to_thread(_write_file, local, data)
                duration, has_audio = await _probe(local)
                if duration <= 0:
                    raise CutFailedError("invalid_request", f"The video for shot {item['shot_id']} has no length")
                local_files[key] = (local, duration, has_audio)
            if get_settings().rc4_inner_cut_trim_enabled:
                # Owner review 2026-12-20: a cut the video model made inside the clip never reaches the film.
                trim = _inner_cut_trim(item, clips_by_shot.get(item["shot_id"]), local_files[key][1])
                if trim:
                    item = {**item, "trim_in": trim[0], "trim_out": trim[1]}
                    inner_trims.append({"shotId": item["shot_id"], "trimIn": trim[0], "trimOut": trim[1]})
            cut_clips.append(_to_cut_clip(item, *local_files[key]))

        join_fields: dict[str, Any] = {}  # Steps 6-7 audit: how the clips meet, for the cut's doc
        if inner_trims:
            join_fields["innerCutTrims"] = inner_trims
        audio_joins = get_settings().rc4_cut_audio_joins_enabled
        final_mix = get_settings().rc4_final_mix_enabled
        if final_mix:
            # Owner, 2026-12-31: every line at one level, before a J or L cut lays part of one clip's sound over another.
            cut_clips, join_fields["audioLevels"] = await _level_lines(
                requested, clips_by_shot, cut_clips, await _asked_loudness(runs, ids, plan_doc, requested, clips_by_shot))
        elif audio_joins:
            # Every voice at one level, before a J or L cut lays part of one clip's sound over another.
            cut_clips, join_fields["audioLevels"] = await _match_levels(requested, clips_by_shot, cut_clips)
        if get_settings().rc3_transitions_enabled and get_settings().rc3_scene_graph_enabled:
            # Batch 5: dip through black into time skips and dream exits.
            direction_doc = await runs.get_direction(*ids[:3]) or {}
            if get_settings().rc4_scene_joins_enabled:
                # Steps 6-7 audit: two scenes meet by where and when they play.
                run_doc = await _run_doc(runs, ids)
                dips = rc4_cut_joins.scene_dips([r["shot_id"] for r in requested], direction_doc, run_doc.get("script"),
                                                run_doc.get("sceneTimelineOverrides"))
                cut_clips = rc4_cut_joins.with_scene_dips(cut_clips, dips)
                join_fields["sceneJoins"] = [
                    {"after": requested[i - 1]["shot_id"], "before": requested[i]["shot_id"], "dipSec": sec}
                    for i, sec in sorted(dips.items())]
            else:
                cut_clips = video_cut.with_dips(
                    cut_clips,
                    [r["shot_id"] for r in requested],
                    rc3_scene_graph.dip_boundaries(direction_doc, scene_changes=get_settings().rc3_assembly_enabled),
                )
        jl_layers: list[video_cut.SoundLayer] = []
        jl_report: dict[str, Any] | None = None
        if (
            get_settings().rc3_jl_cuts_enabled
            and get_settings().rc3_transitions_enabled
            and get_settings().rc3_scene_graph_enabled
        ):
            # Batch 18: J and L cuts at dialogue boundaries.
            cut_clips, jl_layers, jl_report = await _jl_cuts(runs, ids, requested, clips_by_shot, cut_clips)
            if final_mix:
                jl_layers = rc4_final_mix.carried(jl_layers, cut_clips)
        if audio_joins:
            cut_clips = rc4_cut_joins.with_edge_fades(
                cut_clips, [r["shot_id"] for r in requested], (jl_report or {}).get("overlaps") or [])
        if get_settings().rc3_clip_checks_enabled and get_settings().rc3_transitions_enabled and (
                get_settings().rc3_scene_graph_enabled):
            join_fields["seams"] = await _seams(runs, ids, requested, cut_clips)
        vocal_on = get_settings().rc3_vocal_layer_enabled and get_settings().rc3_scene_graph_enabled
        if vocal_on:
            # Audio V7: each clip's dialogue in its speaker's room and on their side of the screen.
            cut_clips = await _with_space(runs, ids, requested, clips_by_shot, cut_clips)
        caption_report: list[dict[str, Any]] = []
        if get_settings().rc3_assembly_enabled:
            # Audit P2.4 (DUR-09): every cue is held long enough to read; DUR-12: the clips' frame rate.
            cut_clips, caption_report = _fit_captions(cut_clips)
            fps = await _probe_fps(cut_clips[0].path) if cut_clips else None
            if fps:
                options = dataclasses.replace(options, fps=fps)

        heard = await _heard(await runs.get_direction(*ids[:3]), requested, cut_clips, clips_by_shot) if _sections_on() else None
        music: video_cut.MusicBed | None = None
        music_doc: dict | None = None
        if music_request:
            await check_cancelled()
            bed_path = os.path.join(tmpdir, "bed.mp3")
            await asyncio.to_thread(_write_file, bed_path, await s3.download_binary_object(track["audioKey"]))
            bed_duration, _ = await _probe(bed_path)
            if bed_duration <= 0:
                raise CutFailedError("invalid_request", "The music track has no length")
            muted_ids = set(music_request.get("muted_shot_ids") or [])
            music = video_cut.MusicBed(
                path=bed_path,
                duration_sec=bed_duration,
                muted=[item["shot_id"] in muted_ids for item in requested],
            )
            if get_settings().rc4_music_per_clip_enabled or _sections_on():
                music = dataclasses.replace(music, duck_gain=video_cut.CLIP_DUCK_GAIN)
            told = _sections(await runs.get_direction(*ids[:3]), await _run_doc(runs, ids), requested, cut_clips, clips_by_shot,
                             job.project_id, heard) if _sections_on() else None
            if told:
                music = dataclasses.replace(music, silent=[(g["start"], g["end"], g["out"], g["in"]) for g in told["silent"]])
            elif get_settings().rc4_story_music_enabled:
                # Step 6 story audit, part 3: the track stops where the approved sound notes say it does.
                music = dataclasses.replace(music, silent=[
                    (gap["start"], gap["end"]) for gap in _silences(await runs.get_direction(*ids[:3]), requested, cut_clips)])
            music_doc = {
                "trackId": music_request["track_id"],
                "mutedShotIds": sorted(muted_ids),
            }

        output_path = os.path.join(tmpdir, f"cut.{options.extension}")
        bed_on = get_settings().rc3_sound_bed_enabled and get_settings().rc3_scene_graph_enabled
        if audio_joins and bed_on:
            # A shared scene sound carries the scene, so each clip's own background steps back under it.
            cut_clips = [_low_background(r, clips_by_shot.get(r["shot_id"]), c)
                         for r, c in zip(requested, cut_clips, strict=True)]
        sound_plan: dict[str, Any] | None = None
        if _plan_on():
            await check_cancelled()
            sound_plan = await _sound_plan(runs, ids, requested, cut_clips, clips_by_shot, heard, job.project_id, music)
            if sound_plan:
                cut_clips = _lifted(sound_plan, requested, cut_clips, clips_by_shot)
                join_fields["soundPlan"] = rc4_sound_plan.report(sound_plan)
        post_sound = bool(bed_on or jl_layers or vocal_on or final_mix)
        # Owner decision (2026-11-24, #1057): #1044 owns the music and the cut's last loudness step. When rc4 mixes
        # layers after the render (sound bed, J/L, vocal), the bed is laid after that mix, not in the render graph.
        in_graph_music = music if not post_sound else None

        def build(bed: video_cut.MusicBed | None) -> video_cut.CutRender:
            try:
                return video_cut.build_cut_render(
                    cut_clips,
                    output_path,
                    options,
                    font_path=font_path,
                    captions_enabled=job.rc3_cut_captions_enabled,
                    work_dir=tmpdir,
                    music=bed,
                )
            except video_cut.CutLimitError as exc:
                raise CutFailedError("invalid_request", str(exc)) from exc

        render = build(in_graph_music)
        if in_graph_music is not None and render.joined_path is None:
            # One graph (#1044 D12): measure the mix from the clips, then render with the readings.
            try:
                measure_plan = video_cut.build_cut_plan(
                    cut_clips,
                    output_path,
                    options,
                    font_path=font_path,
                    captions_enabled=job.rc3_cut_captions_enabled,
                    work_dir=tmpdir,
                    music=music,
                    measure_only=True,
                )
            except video_cut.CutLimitError as exc:
                raise CutFailedError("invalid_request", str(exc)) from exc
            await check_cancelled()
            in_graph_music = dataclasses.replace(music, measured=await _measure_loudnorm(measure_plan.args))
            render = build(in_graph_music)
        for path, text in render.text_files.items():
            await asyncio.to_thread(_write_file, path, text.encode("utf-8"))

        await check_cancelled()
        state.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)
        last_write = 0.0

        async def on_progress(fraction: float) -> None:
            nonlocal last_write
            now = time.monotonic()
            if now - last_write < PROGRESS_WRITE_EVERY_SEC:
                return
            last_write = now
            await update_cut({"progress": round(fraction, 3)})
            await job_queue_service.update_job(job.id, progress=round(fraction, 3))

        async def lay_music(source: str) -> None:
            """The #1044 bed over a rendered file into ``output_path``: measured first (D12), the video copied."""
            await check_cancelled()
            measured = await _measure_loudnorm(
                video_cut.music_mix_args(
                    source, output_path, cut_clips, music, output_format=options.format, measure_only=True
                )
            )
            await check_cancelled()
            await _run_ffmpeg(
                video_cut.music_mix_args(
                    source, output_path, cut_clips, dataclasses.replace(music, measured=measured),
                    output_format=options.format,
                ),
                render.total_sec,
                _ignore_progress,
            )

        render_started = time.monotonic()
        done_sec = 0.0
        for segment in render.segments:
            await check_cancelled()

            async def segment_progress(
                fraction: float, base: float = done_sec, span: float = segment.total_sec
            ) -> None:
                if render.total_sec > 0:
                    await on_progress((base + fraction * span) / render.total_sec)

            await _run_ffmpeg(segment.args, segment.total_sec, segment_progress)
            done_sec += segment.total_sec
        if render.concat_args:
            # Stream copy of the segments: seconds, no progress worth reporting.
            await _run_ffmpeg(render.concat_args, render.total_sec, _ignore_progress)
        if in_graph_music is not None and render.joined_path is not None:
            # Several graphs (merge of #1044 into rc4): the bed goes over the joined cut in one pass.
            await lay_music(render.joined_path)
        render_sec = round(time.monotonic() - render_started, 2)

        sound_fields: dict[str, Any] = {**join_fields}
        if dialogue_check is not None:
            sound_fields["dialogueCheck"] = dialogue_check
        # RC4 SA-P4 P4-C-4: the message when the verified scene state could not be read for the sound.
        state_unavailable: str | None = None
        to_mix: list[video_cut.SoundLayer] | None = [] if final_mix else None
        mastered: dict[str, Any] | None = None
        if bed_on or jl_layers or vocal_on:
            # Batch 7: ambience and music under the picture; batch 18: the J/L overlaps; audio V7:
            # the vocal layer. Fail-open.
            await check_cancelled()
            mixed = await _lay_sound(
                job, ids, runs, requested, cut_clips, output_path, tmpdir, render.total_sec,
                _event_times(requested, clips_by_shot) if (get_settings().rc3_foley_enabled or vocal_on) else {},
                extra_layers=jl_layers,
                bed=bed_on,
                vocal=vocal_on,
                music_bed=music is not None,
                clips_by_shot=clips_by_shot,
                **({"collect": to_mix} if to_mix is not None else {}),
                **({"heard": heard} if heard else {}),
                **({"sound_plan": sound_plan} if sound_plan else {}),
            )
            state_unavailable = mixed.pop(_STATE_UNAVAILABLE_MARK, None)
            if vocal_on:
                vocal_report = mixed.pop("vocal", None) or {"cues": 0, "laid": [], "errors": []}
                sound_fields["vocalLayer"] = {**vocal_report, "mixed": mixed.get("mixed", False),
                                              "error": mixed.get("error")}
            if bed_on:
                sound_fields["soundBed"] = mixed
            if jl_report is not None:
                jl_report.update({"mixed": mixed.get("mixed", False), "error": mixed.get("error")})
        if jl_report is not None:
            sound_fields["jlCuts"] = jl_report
        if to_mix is not None:
            await check_cancelled()
            mastered = await _final_mix(
                output_path, tmpdir, render.total_sec, to_mix, music, requested, cut_clips, clips_by_shot,
                _sections(await runs.get_direction(*ids[:3]), await _run_doc(runs, ids), requested, cut_clips, clips_by_shot,
                          job.project_id, heard) if _sections_on() else None, join_fields.get("audioLevels"),
                **({"blows": rc4_sound_plan.blows(sound_plan)} if sound_plan else {}))
            if mastered["error"] and to_mix:
                # The older mix, so no sound is lost.
                mixed_path = os.path.join(tmpdir, "mixed" + os.path.splitext(output_path)[1])
                try:
                    await _run_ffmpeg(video_cut.sound_mix_args(
                        output_path, [x for x in to_mix if x.kind != "room"], mixed_path, loudnorm=music is None),
                                      render.total_sec, _ignore_progress)
                    os.replace(mixed_path, output_path)
                except CutFailedError:
                    logger.warning(f"[RC3-CUT] {job.id}: the sound layers could not be laid", exc_info=True)
        if music is not None and post_sound and (mastered is None or mastered["error"]):
            # #1057 owner decision: the #1044 bed and its loudness are the cut's last audio step.
            premix = os.path.join(tmpdir, "premusic" + os.path.splitext(output_path)[1])
            os.replace(output_path, premix)
            await lay_music(premix)
        if get_settings().rc3_assembly_enabled:
            # Audit P2.4: the frame rate used, and the caption cues that still cannot be read in time.
            sound_fields["assembly"] = {
                "fps": options.fps,
                "captionsTooShort": caption_report[:50],
                "captionsTooShortCount": len(caption_report),
            }
        if mastered is not None and (not mastered["error"] or music is not None or not get_settings().rc3_master_loudness_enabled):
            sound_fields["loudness"] = mastered
        elif get_settings().rc3_master_loudness_enabled and music is not None:
            # #1057 owner decision: one normalisation per cut; the #1044 music pass already set it.
            sound_fields["loudness"] = {"skipped": "music_bed", "error": None}
        elif get_settings().rc3_master_loudness_enabled:
            # Audio V0: every cut at one measured loudness and true-peak target; fail-open.
            await check_cancelled()
            sound_fields["loudness"] = await _master(output_path, tmpdir)
        if get_settings().rc3_audio_qa_enabled:
            # Audio V5 (warn-only): the exported cut, measured against the master target.
            await check_cancelled()
            sound_fields["audioQa"] = await _cut_audio_qa(output_path, sound_fields.get("loudness"))

        manifest_doc: dict[str, Any] | None = None
        if get_settings().rc3_export_contract_enabled:
            # Audit P0.4: measure the export and check it before it can be the final video.
            await check_cancelled()
            manifest_doc = await _export_manifest(
                runs, ids, plan_doc, requested, cut_clips, clips_by_shot, output_path,
                state_unavailable=state_unavailable is not None,
            )

        await check_cancelled()
        state.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        key = f"projects/{job.project_id}/rc3/{ids[1]}/cuts/{job.id}.{options.extension}"
        body = await asyncio.to_thread(_read_file, output_path)
        url = await s3.upload_binary_object(key, body, content_type=options.content_type)

        latency_ms = int((time.monotonic() - started) * 1000)
        completed: dict[str, Any] = {
            "status": "completed",
            "progress": 1.0,
            "videoKey": key,
            "videoUrl": url,
            "downloadFileName": f"rc3-cut-{job.id[:8]}.{options.extension}",
            "durationSec": (
                manifest_doc["measured"]["durationSec"]
                if manifest_doc and manifest_doc["measured"].get("durationSec") is not None
                else round(render.total_sec, 2)
            ),
            "leftOut": left_out,
            "latencyMs": latency_ms,
            "renderSec": render_sec,
            # RC4 SA-P4 P4-C-4 (QPC4-1 b, QPC4-2 as amended): without the export contract, the cut doc's own
            # error says why this completed cut is not the final video, in this same write. With the contract,
            # the manifest's blocking code says it and the manifest alone decides (QPC4-1 c).
            "error": (
                {"code": STATE_UNAVAILABLE, "message": state_unavailable[:500]}
                if state_unavailable is not None and manifest_doc is None
                else None
            ),
            **sound_fields,
            **({"manifest": manifest_doc} if manifest_doc else {}),
        }
        if music_doc:
            completed["music"] = music_doc
        if get_settings().rc4_first_viewer_enabled:
            # Step 6 story audit, part 4: where each shot is in the film, for what the first viewer says of it.
            completed["timeline"] = [{"shotId": r["shot_id"], "sec": round(video_cut.effective_duration(c), 3)}
                                     for r, c in zip(requested, cut_clips, strict=True)]
        await update_cut(completed)
        # #1105 R2: a finished cut no longer writes the project's finalVideoUrl; only a final approval does.
        if get_settings().rc3_carry_forward_enabled and get_settings().rc3_scene_graph_enabled:
            # Batch 8: what the next episode's 01 receives as previous_state.
            await _keep_end_state(job, ids, runs)
        await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED, progress=1.0)
        logger.info(
            f"[RC3-CUT] {job.id} done: {len(requested)} clips in {len(render.segments)} render(s), "
            f"{render.total_sec:.1f}s, "
            f"left out {left_out}, renderSec={render_sec}, latencyMs={latency_ms}"
        )
        return {"job_id": job.id, "status": "completed", "video_key": key}
    except CutCancelledError:
        await update_cut({"status": "cancelled", "error": None})
        await job_queue_service.update_job_status(job.id, JobStatus.CANCELLED)
        return {"job_id": job.id, "status": "cancelled"}
    except CutFailedError as exc:
        return await _fail(job_queue_service, update_cut, job.id, exc.code, str(exc))
    except Exception as exc:  # noqa: BLE001 - every failure must reach the cut doc
        logger.exception(f"[RC3-CUT] {job.id} failed")
        return await _fail(
            job_queue_service, update_cut, job.id, "internal_error", f"{type(exc).__name__}: {exc}"
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _measure_export(path: str) -> dict[str, Any]:
    """Audit P0.4: what the export is, from ffprobe (not from the plan's arithmetic)."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,r_frame_rate", "-of", "json", path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    data = json.loads(out or b"{}") if proc.returncode == 0 else {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    rate = str(video.get("r_frame_rate") or "0/1").split("/")
    fps = round(float(rate[0]) / float(rate[1]), 3) if len(rate) == 2 and float(rate[1] or 0) else None
    duration = (data.get("format") or {}).get("duration")
    return {
        "durationSec": round(float(duration), 2) if duration else None,
        "fps": fps,
        "width": video.get("width"),
        "height": video.get("height"),
        "hasAudio": any(s.get("codec_type") == "audio" for s in streams),
        "source": "ffprobe",
    }


async def _span_volume(path: str, start_sec: float, end_sec: float) -> float | None:
    """Mean volume (dB) of the export's audio over [start, end], or None without audio."""
    try:
        stderr = await _ffmpeg_stderr([
            "-hide_banner", "-nostats", "-ss", f"{max(0.0, start_sec):.3f}",
            "-t", f"{max(0.05, end_sec - start_sec):.3f}", "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-",
        ])
    except Exception:
        # Unmeasured is not audible: the line cannot be shown to be in the export.
        logger.warning("[RC3-CUT] could not measure a dialogue span", exc_info=True)
        return None
    match = re.search(r"mean_volume:\s*(-?[0-9.]+|-inf) dB", stderr)
    if not match:
        return None
    return -120.0 if match.group(1) == "-inf" else float(match.group(1))


async def _export_manifest(
    runs: Any,
    ids: tuple,
    plan_doc: dict[str, Any],
    requested: list[dict[str, Any]],
    cut_clips: list[video_cut.CutClip],
    clips_by_shot: dict[str, dict[str, Any]],
    output_path: str,
    *,
    state_unavailable: bool = False,
) -> dict[str, Any]:
    """The export manifest (``rc3_export_check.manifest``) from the measured export.

    ``state_unavailable``: the sound was not mixed because the verified scene state could not be read (P4-C-4)."""
    run = await _run_doc(runs, ids)
    script = run.get("script") or {}
    direction = (await runs.get_direction(*ids[:3]) or {}).get("direction") or {}
    shot_ids = [r["shot_id"] for r in requested]
    timings = [_dialogue_timing(r, clips_by_shot.get(r["shot_id"])) for r in requested]
    measured = await _measure_export(output_path)

    shots = {s.get("shot_id"): s for s in direction.get("shots") or []}
    kinds = {b.get("beat_id"): b.get("kind") for sc in script.get("scenes") or [] for b in sc.get("beats") or []}
    beat_shots: dict[str, str] = {}
    for plan_job in (plan_doc.get("plan") or {}).get("jobs") or []:
        clip_shot = plan_job["shot_ids"][0]
        if clip_shot not in shot_ids:
            continue
        for shot_id in plan_job["shot_ids"]:
            for beat_id in (shots.get(shot_id) or {}).get("primary_beat_ids") or []:
                if kinds.get(beat_id) == "dialogue":
                    beat_shots.setdefault(beat_id, clip_shot)
    for shot_id, lines in zip(shot_ids, timings, strict=True):
        for line in lines:
            if line.get("beatId"):
                beat_shots.setdefault(line["beatId"], shot_id)

    timeline, _, _, placements = rc3_export_check.timeline(
        shot_ids, cut_clips, timings, (plan_doc.get("plan") or {}).get("script_hash")
    )
    volumes: dict[str, float | None] = {}
    for placed in placements:
        volumes[placed.beat_id] = (
            await _span_volume(output_path, placed.start_sec, placed.end_sec) if measured["hasAudio"] else None
        )
    # A voiced clip without line timing (voice laid without lip-sync): its lines are measured over the
    # clip's span in the export.
    # A shot in the cut more than once (split, copy) is measured over its first span.
    spans: dict[str, tuple[float, float]] = {}
    for c in timeline["clips"]:
        fps = rc3_export_check.FPS
        spans.setdefault(c["media_id"], (c["start_frame"] / fps, c["end_frame"] / fps))
    for beat_id, shot_id in beat_shots.items():
        if beat_id in volumes or not measured["hasAudio"] or shot_id not in spans:
            continue
        if (clips_by_shot.get(shot_id) or {}).get("dialogueAudio") == "voice":
            volumes[beat_id] = await _span_volume(output_path, *spans[shot_id])
    return rc3_export_check.manifest(
        script=script,
        script_hash=(plan_doc.get("plan") or {}).get("script_hash"),
        shot_ids=shot_ids,
        cut_clips=cut_clips,
        timings=timings,
        beat_shots=beat_shots,
        clip_audio={s: (clips_by_shot.get(s) or {}).get("dialogueAudio") for s in shot_ids},
        span_volumes=volumes,
        measured=measured,
        target_sec=plan_doc.get("targetSec"),
        audio_mode=plan_doc.get("audioMode"),
        state_unavailable=state_unavailable,
    )


def _event_times(requested: list[dict[str, Any]], clips_by_shot: dict[str, dict[str, Any]]) -> dict[str, float]:
    """Batch 17: the events each clip's vision check timed, for the draw the cut uses.

    A PD pick of an older draw has no check of its own, so its events are not timed.
    """
    out: dict[str, float] = {}
    for item in requested:
        clip = clips_by_shot.get(item["shot_id"]) or {}
        if item.get("video_key") and item["video_key"] != clip.get("videoKey"):
            continue
        out.update(rc3_visual_qa.event_times(clip.get("visualQa")))
    return out


def _dialogue_timing(item: dict[str, Any], clip: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Batch 18: the line timing of the draw the cut uses (the current draw or a picked one)."""
    clip = clip or {}
    key = item.get("video_key")
    if not key or key == clip.get("videoKey"):
        return list(clip.get("dialogueTiming") or [])
    entry = next((h for h in clip.get("history") or [] if h.get("videoKey") == key), {})
    return list(entry.get("dialogueTiming") or [])


def _line_spans(item: dict[str, Any], clip: dict[str, Any] | None) -> list[tuple[float, float]]:
    return [(float(t["startSec"]), float(t["endSec"])) for t in _dialogue_timing(item, clip)
            if t.get("startSec") is not None and t.get("endSec") is not None]


def _inner_cut_trim(item: dict[str, Any], clip: dict[str, Any] | None, duration: float) -> tuple[float, float] | None:
    """Owner review 2026-12-20: the part of the current draw to keep when the video model cut inside it
    (``clip_checks.keep_span``). Never for a trim the person set, nor for a draw from the history (its checks are not
    stored)."""
    clip = clip or {}
    if item.get("trim_in") is not None or item.get("trim_out") is not None:
        return None
    if item.get("video_key") and item["video_key"] != clip.get("videoKey"):
        return None
    cuts = (clip.get("clipChecks") or {}).get("cuts") or []
    return clip_checks.keep_span([float(c) for c in cuts], duration, _line_spans(item, clip)) if cuts else None


def _speaks(item: dict[str, Any], clip: dict[str, Any] | None) -> bool:
    """Someone speaks in the clip, whether or not its lines are timed."""
    return bool(_line_spans(item, clip) or (clip or {}).get("spokenLine") or (clip or {}).get("lipsyncStatus"))


async def _match_levels(
    requested: list[dict[str, Any]], clips_by_shot: dict[str, dict[str, Any]], cut_clips: list[video_cut.CutClip],
) -> tuple[list[video_cut.CutClip], list[dict[str, Any]]]:
    """Every speaking clip at the same loudness (``rc4_cut_joins.gains_db``), from a measure of each file. A file that
    cannot be measured keeps its level."""
    levels: dict[str, float | None] = {}
    for clip in cut_clips:
        if clip.path in levels or not clip.has_audio:
            continue
        try:
            lufs = (await rc3_audio_qa.run_measure(clip.path)).get("lufs")
            levels[clip.path] = lufs if lufs is not None and lufs > -70 else None  # -70: silence, not a level
        except Exception:
            logger.warning("[RC3-CUT] could not measure a clip's loudness", exc_info=True)
            levels[clip.path] = None
    speaks = [_speaks(r, clips_by_shot.get(r["shot_id"])) for r in requested]
    gains = rc4_cut_joins.gains_db([levels.get(c.path) for c in cut_clips], speaks)
    report = [{"shotId": r["shot_id"], "lufs": levels.get(c.path), "gainDb": g}
              for r, c, g in zip(requested, cut_clips, gains, strict=True)]
    return rc4_cut_joins.with_levels(cut_clips, gains), report


async def _loudness_rows(path: str) -> list[tuple[float, float]]:
    return rc4_final_mix.parse_rows(await _ffmpeg_stderr(rc4_final_mix.measure_args(path)))


async def _asked_loudness(runs: Any, ids: tuple, plan_doc: dict[str, Any], requested: list[dict[str, Any]],
                          clips_by_shot: dict[str, dict[str, Any]]) -> dict[tuple[str, str], str | None]:
    """How loud each line of the cut is to be (``rc4_line_acting.asked_loudness``), by shot and beat: what the person set for it,
    else the approved Direction. What cannot be read is left out: that line keeps how it was played."""
    out: dict[tuple[str, str], str | None] = {}
    try:
        direction_doc, run_doc = await runs.get_direction(*ids[:3]) or {}, await _run_doc(runs, ids)
    except Exception:
        logger.warning("[RC3-CUT] could not read how loud the lines are said", exc_info=True)
        return out
    speakers = {b.get("beat_id"): str((b.get("actor_refs") or [""])[0]) for scene in (run_doc.get("script") or {}).get("scenes") or []
                for b in scene.get("beats") or [] if b.get("kind") == "dialogue"}
    shots = {s.get("shot_id"): s for s in (direction_doc.get("direction") or {}).get("shots") or []}
    for item in requested:
        shot_id = item["shot_id"]
        shot = shots.get(shot_id) or {}
        beats = shot.get("primary_beat_ids") or []
        for line in _dialogue_timing(item, clips_by_shot.get(shot_id)):
            beat = str(line.get("beatId") or "")
            if beat not in speakers or beat not in beats:
                continue
            try:
                own = ((plan_doc.get("lineDirection") or {}).get(beat) or {}).get("loudness")
                out[shot_id, beat] = rc4_line_acting.asked_loudness(
                    direction_doc, shot, beat, speakers[beat], own, sum(speakers.get(b) == speakers[beat] for b in beats) == 1)
            except Exception:
                logger.warning("[RC3-CUT] could not read how loud %s is said", beat, exc_info=True)
    return out


async def _level_lines(
    requested: list[dict[str, Any]], clips_by_shot: dict[str, dict[str, Any]], cut_clips: list[video_cut.CutClip],
    asked: dict[tuple[str, str], str | None] | None = None,
) -> tuple[list[video_cut.CutClip], list[dict[str, Any]]]:
    """Every line at the film's loudness (``rc4_final_mix.clip_steps``), measured where it is spoken. A clip that speaks at a
    time nobody knows is one line; a file that cannot be measured keeps its level."""
    rows: dict[str, list[tuple[float, float]]] = {}
    for path in dict.fromkeys(c.path for c in cut_clips if c.has_audio):
        try:
            rows[path] = await _loudness_rows(path)
        except Exception:
            logger.warning("[RC3-CUT] could not measure a clip's loudness", exc_info=True)
    heard: list[rc4_final_mix.Heard | None] = []
    for item, clip in zip(requested, cut_clips, strict=True):
        kept = video_cut.clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
        lines = _line_spans(item, clips_by_shot.get(item["shot_id"])) or (
            [kept] if _speaks(item, clips_by_shot.get(item["shot_id"])) else [])
        said_how = tuple((asked or {}).get((item["shot_id"], str(t.get("beatId") or "")))
                         for t in _dialogue_timing(item, clips_by_shot.get(item["shot_id"]))
                         if t.get("startSec") is not None and t.get("endSec") is not None)
        heard.append(rc4_final_mix.Heard(rows[clip.path], kept, lines, said_how) if rows.get(clip.path) else None)
    steps, said = rc4_final_mix.clip_steps(heard, get_settings().rc3_master_lufs)
    report = []
    for item, own, lines in zip(requested, steps, said, strict=True):
        measured = [x["lufs"] for x in lines if x["lufs"] is not None]
        report.append({"shotId": item["shot_id"], "lufs": round(sum(measured) / len(measured), 1) if measured else None,
                       "gainDb": lines[0]["gainDb"] if lines else own[0][1] if own else 0.0, "lines": lines})
    return [dataclasses.replace(c, level_steps=own) for c, own in zip(cut_clips, steps, strict=True)], report


async def _final_mix(
    output_path: str, tmpdir: str, total_sec: float, layers: list[video_cut.SoundLayer], music: video_cut.MusicBed | None,
    requested: list[dict[str, Any]], cut_clips: list[video_cut.CutClip], clips_by_shot: dict[str, dict[str, Any]],
    sections: dict[str, Any] | None, audio_levels: list[dict[str, Any]] | None = None,
    blows: list[tuple[float, float, float]] | None = None,
) -> dict[str, Any]:
    """The cut's last mix, in place (``rc4_final_mix``): every layer measured and laid under the voices, then the whole at its
    target. Never raises: on a failure the file is as it was and the report says why. ``blows``: where the music steps back for a
    sound as it does for a line (``rc4_sound_plan.blows``)."""
    settings = get_settings()
    target, peak = settings.rc3_master_lufs, settings.rc3_master_true_peak
    try:
        at, speech, muted = 0.0, [], []
        for i, (item, clip) in enumerate(zip(requested, cut_clips, strict=True)):
            length = video_cut.effective_duration(clip)
            shown = clips_by_shot.get(item["shot_id"])
            rate = video_cut.clamp_rate(clip.playback_rate)
            lines = rc4_music_sections.line_times(_dialogue_timing(item, shown), clip.trim_in or 0.0, rate)
            lines = lines or ([(0.0, length)] if _speaks(item, shown) else [])
            measured = (audio_levels[i] if i < len(audio_levels or []) else {}).get("lines") or []
            if clip.volume != 0:
                # How each line is played: what it measures once it has its gain, from the film's loudness.
                speech += [(at + a, at + min(b, length), rc4_final_mix.played(
                    measured, (a * rate + (clip.trim_in or 0.0), b * rate + (clip.trim_in or 0.0)), target)) for a, b in lines if a < length]
            if music is not None and i < len(music.muted) and music.muted[i]:
                muted.append((at, at + length))
            at += length
        speech += [(x.start, x.start + x.length) for x in layers if x.kind == "line"]
        rows = {path: await _loudness_rows(path) for path in dict.fromkeys(
            [x.path for x in layers if x.kind != "line"] + ([music.path] if music is not None else []))}
        parts = rc4_final_mix.section_levels((sections or {}).get("pieces"))
        said = tuple(rc4_final_mix.bridged(speech))
        speech += blows or []
        laid, levels = [], []
        for layer in layers:
            if layer.music:
                span = (layer.start, layer.start + layer.length)
                steps = rc4_final_mix.music_steps(rows[layer.path], span, layer.start - layer.source_start, target, speech, parts, [])
                laid.append(rc4_final_mix.Laid(layer, steps, [], said))
            elif layer.kind == "line":
                laid.append(rc4_final_mix.Laid(layer, [], []))
            else:
                gain = rc4_final_mix.layer_gain(layer, rows[layer.path], target)
                laid.append(rc4_final_mix.Laid(layer if gain is None else dataclasses.replace(
                    layer, volume=rc4_final_mix.db(gain)), [], []))
        if music is not None:
            length = min(total_sec, music.duration_sec)
            silent = [*music.silent, *muted]
            bed = video_cut.SoundLayer(music.path, 0.0, length, video_cut.BED_GAIN, music=True, fade=video_cut.FADE_IN_SEC,
                                       fade_out=video_cut.FADE_OUT_SEC)
            laid.append(rc4_final_mix.Laid(bed, rc4_final_mix.music_steps(
                rows[music.path], (0.0, length), 0.0, target, speech, parts, [(gap[0], gap[1]) for gap in silent]), silent, said))
        levels = [{"kind": "music" if x.layer.music else x.layer.kind or ("place" if x.layer.loop else "effect"),
                   "startSec": round(x.layer.start, 2),
                   "gainDb": [g for _, g in x.steps] or [round(20 * math.log10(max(x.layer.volume, 1e-4)), 2)]} for x in laid]

        async def measure(args: list[str]) -> dict[str, Any]:
            return rc3_audio_qa.parse(await _ffmpeg_stderr(args))

        before = await measure(rc4_final_mix.mix_args(output_path, laid, None))
        gain = rc4_final_mix.final_gain(before["lufs"], target)
        mixed = os.path.join(tmpdir, "final_mix" + os.path.splitext(output_path)[1])
        ceiling = peak
        for again in (True, True, False):
            await _run_ffmpeg(rc4_final_mix.mix_args(output_path, laid, mixed, gain_db=gain, peak=ceiling), total_sec, _ignore_progress)
            after = await measure(rc4_final_mix.mix_args(mixed, [], None))
            off, over = rc4_final_mix.final_gain(after["lufs"], target), _finite(after["truePeak"])
            over = max(over - peak, 0.0) if over is not None else 0.0
            if not again or (abs(off) <= 0.5 and over <= 0.1):
                break
            if abs(off) > 0.5:
                gain = max(-20.0, min(20.0, gain + off))  # the limiter took some of it
            if over > 0.1:
                ceiling -= over  # the encoder went over the limit by more than its margin
        os.replace(mixed, output_path)
        return {"target": {"lufs": target, "truePeak": peak, "lra": settings.rc3_master_lra},
                "before": {"lufs": _finite(before["lufs"]), "truePeak": _finite(before["truePeak"])},
                "lufs": _finite(after["lufs"]), "truePeak": _finite(after["truePeak"]), "lra": _finite(after["lra"]),
                "mode": rc4_final_mix.VERSION, "gainDb": round(gain, 2), "layers": levels[:60], "error": None}
    except Exception as exc:
        logger.warning(f"[RC3-CUT] final mix failed: {exc}", exc_info=True)
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


def _finite(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _low_background(item: dict[str, Any], clip: dict[str, Any] | None, cut_clip: video_cut.CutClip) -> video_cut.CutClip:
    """The video model's own background a step lower. A clip that speaks at a moment nobody knows is left alone, so its
    voice never steps back."""
    if (clip or {}).get("audioSource") != rc3_native_audio.SOURCE_NATIVE:
        return cut_clip
    lines = _line_spans(item, clip)
    if not lines and _speaks(item, clip):
        return cut_clip
    return rc4_cut_joins.with_low_background(cut_clip, lines)


async def _seams(
    runs: Any, ids: tuple, requested: list[dict[str, Any]], cut_clips: list[video_cut.CutClip]
) -> list[dict[str, Any]]:
    """Gap 11 (warn only): where a shot goes straight on from the one before, how alike the two pictures at the cut are.
    ``similarity`` None: it could not be measured. Never raises."""
    try:
        direction_doc = await runs.get_direction(*ids[:3]) or {}
        shot_ids = [r["shot_id"] for r in requested]
        out = []
        for i in rc4_cut_joins.seams(shot_ids, direction_doc):
            a, b = cut_clips[i], cut_clips[i + 1]
            end = video_cut.clamp_trim(a.trim_in, a.trim_out, a.source_duration)[1]
            try:
                similarity = clip_checks.parse_similarity(await _ffmpeg_stderr(
                    clip_checks.seam_args(a.path, end - SEAM_BACK_SEC, b.path, b.trim_in or 0.0)))
            except Exception:
                logger.warning(f"[RC3-CUT] could not compare {shot_ids[i]} with {shot_ids[i + 1]}", exc_info=True)
                similarity = None
            out.append({"after": shot_ids[i], "before": shot_ids[i + 1], "kind": "continuous", "similarity": similarity,
                        "weak": similarity is not None and similarity < clip_checks.OPENING_MIN_SIMILARITY})
        return out
    except Exception:
        logger.warning("[RC3-CUT] the joins were not compared", exc_info=True)
        return []


def _fit_captions(clips: list[video_cut.CutClip]) -> tuple[list[video_cut.CutClip], list[dict[str, Any]]]:
    """Audit P2.4 (DUR-09): each clip's cues held long enough to read; what still is not, reported."""
    from app.core import rc3_captions

    out, report = [], []
    for index, clip in enumerate(clips):
        if not clip.cues:
            out.append(clip)
            continue
        start, end = video_cut.clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
        cues, short = rc3_captions.fit(list(clip.cues), start, end)
        out.append(dataclasses.replace(clip, cues=cues))
        report.extend({"clip": index, **item} for item in short)
    return out, report


async def _probe_fps(path: str) -> int | None:
    """The first video stream's frame rate, rounded (Seedance renders 24); None if unknown."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
            "-of", "json", path, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await proc.communicate()
        rate = ((json.loads(out or b"{}").get("streams") or [{}])[0].get("r_frame_rate")) or ""
        num, _, den = rate.partition("/")
        value = float(num) / float(den or 1)
        return int(round(value)) if 10 <= value <= 120 else None
    except Exception:
        logger.warning("[RC3-CUT] could not read the clips' frame rate", exc_info=True)
        return None


async def _jl_cuts(
    runs: Any,
    ids: tuple,
    requested: list[dict[str, Any]],
    clips_by_shot: dict[str, dict[str, Any]],
    cut_clips: list[video_cut.CutClip],
) -> tuple[list[video_cut.CutClip], list[video_cut.SoundLayer], dict[str, Any]]:
    """Batch 18: plan and apply the J/L overlaps; fail-open (the clips unchanged)."""
    try:
        direction_doc = await runs.get_direction(*ids[:3])
        shot_ids = [r["shot_id"] for r in requested]
        kinds = {s: (rc3_scene_graph.transition_into(direction_doc, s) or {}).get("kind") for s in shot_ids}
        lines = [
            [
                (float(t["startSec"]), float(t["endSec"]))
                for t in _dialogue_timing(item, clips_by_shot.get(item["shot_id"]))
                if t.get("startSec") is not None and t.get("endSec") is not None
            ]
            for item in requested
        ]
        overlaps = rc3_jl_cuts.plan_overlaps(
            shot_ids, kinds, lines, cut_clips, fixes=get_settings().rc3_assembly_enabled
        )
        clips, layers = rc3_jl_cuts.apply_overlaps(cut_clips, shot_ids, overlaps)
        return clips, layers, {"overlaps": overlaps, "mixed": False, "error": None}
    except Exception as exc:
        logger.warning("[RC3-CUT] J/L cuts skipped", exc_info=True)
        return cut_clips, [], {"overlaps": [], "mixed": False, "error": f"{type(exc).__name__}: {exc}"[:300]}


async def _ffmpeg_stderr(args: list[str]) -> str:
    """Run ffmpeg and return what it printed on stderr (loudnorm reports there)."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, err = await asyncio.wait_for(proc.communicate(), timeout=RENDER_TIMEOUT_SEC)
    text = err.decode("utf-8", "replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg exited {proc.returncode}: {text[-300:]}")
    return text


async def _cut_audio_qa(path: str, loudness: dict | None) -> dict:
    """Audio V5: the cut's audio QA record; loudness is judged against the master target when the
    master pass ran. A measurement error is recorded, never raised."""
    from datetime import UTC, datetime

    at = datetime.now(UTC).isoformat()
    try:
        measured = await rc3_audio_qa.run_measure(path)
        target = ((loudness or {}).get("target") or {}).get("lufs") if loudness and not loudness.get("error") else None
        return rc3_audio_qa.record(rc3_audio_qa.cut_checks(measured, target), at)
    except Exception as exc:
        logger.warning("[RC3-CUT] audio QA failed", exc_info=True)
        return rc3_audio_qa.record([], at, error=str(exc)[:300])


async def _master(output_path: str, tmpdir: str) -> dict[str, Any]:
    """Audio V0: two-pass loudness normalisation of the cut, in place. Never raises: on any
    failure the cut keeps its audio and the report says why."""
    settings = get_settings()
    target = loudness.Target(settings.rc3_master_lufs, settings.rc3_master_true_peak, settings.rc3_master_lra)
    try:
        measured = loudness.parse_report(await _ffmpeg_stderr(loudness.measure_args(output_path, target)))
        mastered = os.path.join(tmpdir, "mastered" + os.path.splitext(output_path)[1])
        applied = loudness.parse_report(
            await _ffmpeg_stderr(loudness.normalize_args(output_path, mastered, measured, target))
        )
        os.replace(mastered, output_path)
        return {**loudness.summary(measured, applied, target), "error": None}
    except Exception as exc:
        logger.warning(f"[RC3-CUT] master loudness skipped: {exc}", exc_info=True)
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


async def _run_doc(runs: Any, ids: tuple) -> dict[str, Any]:
    """W0/W1: the run doc (its script and timeline overrides) for the end state; fail-open ({})."""
    try:
        return (await runs.get_run(*ids[:2])) or {}
    except Exception:
        logger.warning(f"[RC3-CUT] could not read run {ids[1]}", exc_info=True)
        return {}


async def _keep_end_state(job: Any, ids: tuple, runs: Any) -> None:
    """Batch 8: store the episode's end state on the project; batch 14: propose the ledger
    entries its scene graphs imply. Fail-open (logged). SA-P4 P4-C-5: a stamped end state that
    cannot be read clears the stored one; the proposals are attempted either way."""
    try:
        direction_doc = await runs.get_direction(*ids[:3])
        settings = get_settings()
        fixes, timeline = settings.rc3_continuity_fixes_enabled, settings.rc3_story_timeline_enabled
        world = settings.rc3_world_state_enabled
        run = await _run_doc(runs, ids) if (fixes or timeline or world) else {}
        script = run.get("script") if fixes else None
        # W1: dreams and flashbacks change no lasting state.
        skip = (
            story_position.non_main(
                story_position.scene_timelines(
                    run.get("script"), (direction_doc or {}).get("sceneGraphs"), run.get("sceneTimelineOverrides")
                )
            )
            if timeline
            else frozenset()
        )
        try:
            state = rc3_episode_state.episode_end_state(direction_doc, script, skip)
        except rc3_scene_graph.StampedGraphError as exc:
            # RC4 SA-P4 P4-C-5 (QPC5-1, QPC5-2): the episode's verified end state cannot be read (no v2 reader, an
            # unreadable, malformed or tampered stamp). An earlier cut's end state is never left for the next episode
            # to read as this one's: the project's is cleared (null), never rebuilt from v1 or any other fallback.
            state = None
            logger.error(f"[RC3-CUT] {job.id}: {END_STATE_UNAVAILABLE_MESSAGE}: {exc}", exc_info=True)
            try:
                await runs.set_project_rc3_end_state(job.project_id, None)
            except Exception:
                # QPC5-3: the ledger proposals below are still attempted.
                logger.error(f"[RC3-CUT] {job.id} could not clear the episode end state", exc_info=True)
        if state:
            await runs.set_project_rc3_end_state(
                job.project_id, {**state, "runId": ids[1], "directionId": ids[2], "cutJobId": job.id}
            )
        if rc3_scene_graph.graph_is_current(direction_doc):
            try:
                proposals = rc3_ledger.proposals_from_graphs(
                    direction_doc.get("direction"),
                    direction_doc.get("sceneGraphs"),
                    {"projectId": job.project_id, "runId": ids[1], "directionId": ids[2]},
                    skip,
                    # W3: v2 entries and world facts; a place is the scene's location_ref.
                    **(
                        {
                            "world": True,
                            "locations": {
                                s.get("scene_id"): s.get("location_ref")
                                for s in (run.get("script") or {}).get("scenes") or []
                            },
                        }
                        if world
                        else {}
                    ),
                )
            except rc3_scene_graph.StampedGraphError as exc:
                # RC4 SA-P4 P4-C-5 (QPC5-3): a scene whose verified state cannot be read fails the episode's proposals
                # closed (QF3-3); the end state above stands on its own.
                proposals = []
                logger.error(
                    f"[RC3-CUT] {job.id}: the verified scene state of this episode could not be read, "
                    f"so no ledger proposals were made: {exc}",
                    exc_info=True,
                )
            if proposals:
                if world:
                    # RC4 SA-P4 N2-1a-2 (Q7-f D1, D4; N2-1a D-A, D-D): stored with condition facet keys, the whole list
                    # before the first write; proposals_from_graphs and its in-memory readers (W4, W5) keep the legacy
                    # key. Not to run where the world gate is on until N2-1a-3, W4/W5 healing, D8 and D-L land (D-1).
                    proposals = rc3_ledger.storable_proposals(proposals)
                await runs.add_ledger_proposals(job.project_id, proposals)
    except Exception:
        logger.warning(f"[RC3-CUT] {job.id} could not keep the episode end state", exc_info=True)


async def _lay_sound(
    job: Any,
    ids: tuple,
    runs: Any,
    requested: list[dict[str, Any]],
    cut_clips: list[video_cut.CutClip],
    output_path: str,
    tmpdir: str,
    total_sec: float,
    event_times: dict[str, float] | None = None,
    extra_layers: list[video_cut.SoundLayer] | None = None,
    bed: bool = True,
    vocal: bool = False,
    music_bed: bool = False,
    clips_by_shot: dict[str, dict[str, Any]] | None = None,
    collect: list[video_cut.SoundLayer] | None = None,
    heard: list[dict[str, Any]] | None = None,
    sound_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Batch 7: mix the sound plan (and batch 18's overlaps) under the rendered cut, in place.
    Never raises: on any failure the cut ships unmixed and the report says why.

    ``music_bed``: the #1044 bed follows (owner decision 2026-11-24, #1057), so no music cue is made or laid and
    this mix leaves the loudness to the bed's pass. ``collect``: the layers go there, and ``_final_mix`` lays them."""
    # A clip the video model gave its own sound already has its door and its footsteps, and the breaths of whoever
    # speaks in it: nothing is laid over them a second time.
    native = {s: c for s, c in (clips_by_shot or {}).items() if c.get("audioSource") == rc3_native_audio.SOURCE_NATIVE}
    spoken = frozenset(s for s, c in native.items() if c.get("spokenLine") or c.get("lipsyncStatus"))
    story_music = bed and get_settings().rc4_story_music_enabled
    try:
        layers: list[video_cut.SoundLayer] = []
        report: dict[str, Any] = {}
        direction_doc = await runs.get_direction(*ids[:3]) if (bed or vocal) else None
        plan = rc3_sound_plan.sound_plan(direction_doc) if (bed or vocal) else None
        told: dict[str, Any] = {}
        run_doc: dict[str, Any] = {}
        if story_music:
            # Step 6 story audit, part 3: the music and its silences from the approved Direction.
            run_doc = await _run_doc(runs, ids)
            felt = None
            if not music_bed and _sections_on() and get_settings().rc4_music_songs_enabled and get_settings().rc4_music_feelings_enabled:
                from app.services import rc4_music_feelings

                felt = await rc4_music_feelings.read(job, job.project_id, direction_doc, run_doc.get("script"))
            sections = _sections(direction_doc, run_doc, requested, cut_clips, clips_by_shot, job.project_id, heard,
                                 **({"feelings": felt} if felt else {})) if _sections_on() else None
            told = {"silent": sections["silent"], "pieces": sections["pieces"], "shared": sections["identity"]} if sections else {
                "silent": _silences(direction_doc, requested, cut_clips), "pieces": rc4_story_music.pieces(
                    direction_doc, run_doc.get("script"), run_doc.get("sceneTimelineOverrides"),
                    [r["shot_id"] for r in requested], [video_cut.effective_duration(c) for c in cut_clips],
                    **_per_clip())}
        if vocal and plan:
            from app.core import rc3_vocal_plan

            english = rc3_vocal_plan.spoken_in_english((run_doc or await _run_doc(runs, ids)).get("script"))
            vocal_layers, vocal_report = await rc3_sound.lay_vocals(
                job=job,
                project_id=job.project_id,
                plan=plan,
                shot_ids=[r["shot_id"] for r in requested],
                durations=[video_cut.effective_duration(c) for c in cut_clips],
                tmpdir=tmpdir,
                event_times=event_times,
                trims_in=[c.trim_in or 0.0 for c in cut_clips],
                rates=[video_cut.clamp_rate(c.playback_rate) for c in cut_clips],
                own_voices=spoken,
                **({"english": english} if english else {}),
            )
            layers.extend(vocal_layers)
            report["vocal"] = vocal_report
        if bed:
            if not plan and not extra_layers and not layers and not told.get("pieces"):
                return {"mixed": False, "error": "no current scene graphs"}
            if plan or told.get("pieces"):
                bed_layers, bed_report = await rc3_sound.lay_sound(
                    job=job,
                    project_id=job.project_id,
                    plan=plan,
                    shot_ids=[r["shot_id"] for r in requested],
                    durations=[video_cut.effective_duration(c) for c in cut_clips],
                    tmpdir=tmpdir,
                    event_times=event_times,
                    trims_in=[c.trim_in or 0.0 for c in cut_clips],
                    rates=[video_cut.clamp_rate(c.playback_rate) for c in cut_clips],
                    music=not music_bed,
                    own_effects=frozenset(native),
                    **({"bed_lead": rc3_sound_plan.BED_LEAD_SEC} if get_settings().rc4_scene_joins_enabled else {}),
                    **told,
                    **({"effects": rc4_sound_plan.to_make(sound_plan),
                        "places": rc4_sound_plan.places_of(direction_doc, (plan or {}).get("scenes") or [])} if sound_plan else {}),
                )
                if sound_plan:
                    bed_layers = [await _from_its_beginning(x) if x.kind == "made" else x for x in await _steady_places(bed_layers, tmpdir)]
                layers.extend(bed_layers)
                report.update(bed_report)
                if told.get("pieces") is not None and not music_bed:
                    report["story"] = rc4_music_sections.report(sections) if sections else rc4_story_music.report(
                        told["pieces"], told["silent"])
        layers = [*layers, *(extra_layers or [])]
        if not layers:
            return {**report, "mixed": False, "error": None}
        if collect is not None:
            collect += layers
            return {**report, "mixed": True, "error": None}
        mixed = os.path.join(tmpdir, "mixed" + os.path.splitext(output_path)[1])
        await _run_ffmpeg(
            video_cut.sound_mix_args(output_path, layers, mixed, loudnorm=not music_bed), total_sec, _ignore_progress
        )
        os.replace(mixed, output_path)
        return {**report, "mixed": True, "error": None}
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-4: the verified scene state of the episode cannot be read (no v2 reader, an unwalked
        # scene, a tampered stamp). The sound plan is read before any ElevenLabs call, so nothing is paid; nothing
        # is mixed, the J/L overlaps neither (QPC4-5); the cut is never handed over as final (QPC4-1).
        message = f"{STATE_UNAVAILABLE_MESSAGE}: {exc}"
        logger.error(f"[RC3-CUT] {job.id}: {message}", exc_info=True)
        return {"mixed": False, "error": message[:300], _STATE_UNAVAILABLE_MARK: message}
    except Exception as exc:
        logger.warning(f"[RC3-CUT] {job.id} sound bed skipped: {exc}", exc_info=True)
        return {"mixed": False, "error": f"{type(exc).__name__}: {exc}"[:300]}


def _per_clip() -> dict[str, bool]:
    """Owner review 2026-12-21: the music read per clip (``rc4_music_per_clip_enabled``); {} when off."""
    return {"clip": True} if get_settings().rc4_music_per_clip_enabled else {}


def _sections_on() -> bool:
    """Owner, 2026-12-31: the music by sections of the story (``rc4_music_sections_enabled``), in place of per clip."""
    return get_settings().rc4_story_music_enabled and get_settings().rc4_music_sections_enabled


def _sections(direction_doc: dict[str, Any] | None, run_doc: dict[str, Any], requested: list[dict[str, Any]],
              cut_clips: list[video_cut.CutClip], clips_by_shot: dict[str, dict[str, Any]] | None,
              project_id: str, heard: list[dict[str, Any]] | None = None,
              feelings: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The music of this cut and where it is silent, with each clip's lines and what is heard in it at their times in the cut."""
    lines = [rc4_music_sections.line_times(_dialogue_timing(item, (clips_by_shot or {}).get(item["shot_id"])),
                                           clip.trim_in or 0.0, video_cut.clamp_rate(clip.playback_rate))
             for item, clip in zip(requested, cut_clips, strict=True)]
    found = rc4_music_sections.score(direction_doc, run_doc.get("script"), run_doc.get("sceneTimelineOverrides"),
                                     [r["shot_id"] for r in requested], [video_cut.effective_duration(c) for c in cut_clips],
                                     lines, project_id=project_id, heard=heard,
                                     **({"feelings": feelings} if feelings else {}),
                                     **({"songs": True} if get_settings().rc4_music_songs_enabled else {}),
                                     **({"longest": rc4_music_sections.LONGEST_QUIET_SEC} if _plan_on() else {}))
    if found and get_settings().rc4_music_theme_enabled and get_settings().rc4_music_songs_enabled:
        found = {**found, "pieces": rc4_music_theme.linked(found["pieces"], found["silent"])}
    return found


def _plan_on() -> bool:
    """Owner, 2026-12-31: one plan of what is heard (``rc4_sound_plan``); it is laid by the sound bed and the last mix."""
    settings = get_settings()
    return (settings.rc4_sound_plan_enabled and settings.rc4_final_mix_enabled and _sections_on()
            and settings.rc3_sound_bed_enabled and settings.rc3_scene_graph_enabled)


async def _as_played(item: dict[str, Any], clip: video_cut.CutClip, shown: dict[str, Any] | None,
                     foley: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """What is heard and what moves in one clip as the film plays it, in its seconds on screen (``rc4_sound_plan.plan``). A clip a
    person muted, or whose sound cannot be read, gets no sound of the plan: nobody can say what it has."""
    if clip.volume == 0:
        return {"muted": True}
    since, rate, length = clip.trim_in or 0.0, video_cut.clamp_rate(clip.playback_rate), video_cut.effective_duration(clip)
    out: dict[str, Any] = {}

    def at(second: float) -> float:
        return round((second - since) / rate, 3)

    if clip.has_audio:
        try:
            raw = rc4_clip_sounds.parse_levels(await _ffmpeg_stderr(rc4_clip_sounds.measure_args(clip.path)))
        except Exception:
            logger.warning("[RC3-CUT] could not read what sounds in a clip", exc_info=True)
            return {"muted": True}
        out["sounds"] = [(at(t), rise) for t, rise in rc4_clip_sounds.sudden(raw)]
        levels = []
        for k in range(int(length / rc4_sound_plan.LEVEL_STEP_SEC)):
            t = k * rc4_sound_plan.LEVEL_STEP_SEC
            own = t * rate + since
            gain = rc4_final_mix.gain_at(clip.level_steps, own) + 20 * math.log10(max(1.0 if clip.volume is None else clip.volume, 1e-4))
            if clip.background_gain != 1.0 and not any(a <= t <= b for a, b in clip.speech):
                gain += 20 * math.log10(max(clip.background_gain, 1e-4))
            i = int(own / rc4_clip_sounds.STEP_SEC)
            levels.append(raw[i] + gain if i < len(raw) else -120.0)
        out["levels"] = levels
    try:
        moved = rc4_clip_sounds.parse_motion(await _ffmpeg_stderr(rc4_clip_sounds.motion_args(clip.path)))
        steps = [int((k * rc4_sound_plan.STEP_SEC * rate + since) / rc4_clip_sounds.MOTION_STEP_SEC) for k in range(int(length / rc4_sound_plan.STEP_SEC))]
        out["motion"] = [moved[i] if i < len(moved) else 0.0 for i in steps] if moved else []
    except Exception:
        logger.warning("[RC3-CUT] could not read what moves in a clip", exc_info=True)
    out["happened"] = [{"verb": foley[event]["verb"], "prompt": foley[event]["prompt"], "at": at(t)}
                     for event, t in _event_times([item], {item["shot_id"]: shown or {}}).items() if event in foley]
    if not item.get("video_key") or item["video_key"] == (shown or {}).get("videoKey"):
        out["asked"] = {event.partition("~")[2]: at(t) for event, t in rc3_visual_qa.event_times((shown or {}).get("visualQa"), "sound").items()}
    return out


async def _sound_plan(runs: Any, ids: tuple, requested: list[dict[str, Any]], cut_clips: list[video_cut.CutClip],
                      clips_by_shot: dict[str, dict[str, Any]], heard: list[dict[str, Any]] | None, project_id: str,
                      track: video_cut.MusicBed | None) -> dict[str, Any] | None:
    """The sound plan of this cut (``rc4_sound_plan``); None, and the sounds as they were before it, when it cannot be read."""
    try:
        direction_doc, run_doc = await runs.get_direction(*ids[:3]), await _run_doc(runs, ids)
        foley = {c["event"]: c for scene in (rc3_sound_plan.sound_plan(direction_doc) or {}).get("scenes") or [] for c in scene["foley"]}
        own = [await _as_played(item, clip, clips_by_shot.get(item["shot_id"]), foley)
               for item, clip in zip(requested, cut_clips, strict=True)]
        told = _sections(direction_doc, run_doc, requested, cut_clips, clips_by_shot, project_id, heard) or {"pieces": [], "silent": []}
        durations = [video_cut.effective_duration(c) for c in cut_clips]
        pieces = told["pieces"] if track is None else [{"start": 0.0, "length": min(track.duration_sec, sum(durations))}]
        lines = [rc4_music_sections.line_times(_dialogue_timing(item, clips_by_shot.get(item["shot_id"])), clip.trim_in or 0.0,
                                               video_cut.clamp_rate(clip.playback_rate))
                 # A voice at a moment nobody knows may be anywhere in its clip, and must not pass for a door.
                 or ([(0.0, video_cut.effective_duration(clip))] if _speaks(item, clips_by_shot.get(item["shot_id"])) else [])
                 for item, clip in zip(requested, cut_clips, strict=True)]
        return rc4_sound_plan.plan(direction_doc, run_doc.get("script"), [r["shot_id"] for r in requested], durations, lines, own,
                                   [(s["start"], s["start"] + s["length"]) for p in pieces for s in rc4_music_sections.spans(p, told["silent"])])
    except Exception:
        logger.warning("[RC3-CUT] no sound plan", exc_info=True)
        return None


def _lifted(plan: dict[str, Any], requested: list[dict[str, Any]], cut_clips: list[video_cut.CutClip],
            clips_by_shot: dict[str, dict[str, Any]]) -> list[video_cut.CutClip]:
    """The clips with the sounds the plan finds in them made clear, never over a line."""
    out, t = [], 0.0
    for item, clip in zip(requested, cut_clips, strict=True):
        since, rate, length = clip.trim_in or 0.0, video_cut.clamp_rate(clip.playback_rate), video_cut.effective_duration(clip)
        windows = [((c["start"] - t) * rate + since, (c["end"] - t) * rate + since, c["liftDb"]) for c in plan["cues"]
                   if c["do"] == "lift" and c["liftDb"] > 0 and c["start"] < t + length and c["end"] > t]
        out.append(dataclasses.replace(clip, level_steps=rc4_final_mix.lifted(
            clip.level_steps, windows, _line_spans(item, clips_by_shot.get(item["shot_id"])), since + length * rate)) if windows else clip)
        t += length
    return out


async def _steady_places(layers: list[video_cut.SoundLayer], tmpdir: str) -> list[video_cut.SoundLayer]:
    """The sound of a place without a bang the model put in it (``rc4_clip_sounds.steady``). A file that cannot be read stays."""
    files: dict[str, str] = {}
    for path in dict.fromkeys(x.path for x in layers if x.loop):
        try:
            parts = rc4_clip_sounds.steady(rc4_clip_sounds.parse_levels(await _ffmpeg_stderr(rc4_clip_sounds.measure_args(path))))
            if parts:
                out = os.path.join(tmpdir, f"steady_{len(files)}.wav")
                await _ffmpeg_stderr(["-hide_banner", "-nostats", *rc4_clip_sounds.steady_args(path, parts, out)])
                files[path] = out
        except Exception:
            logger.warning("[RC3-CUT] could not read the sound of a place", exc_info=True)
    return [dataclasses.replace(x, path=files[x.path]) if x.loop and x.path in files else x for x in layers]


async def _from_its_beginning(layer: video_cut.SoundLayer) -> video_cut.SoundLayer:
    """A made sound without the stillness its file begins with, so it is heard on the moment."""
    try:
        since = rc4_clip_sounds.onset(rc4_clip_sounds.parse_levels(await _ffmpeg_stderr(rc4_clip_sounds.measure_args(layer.path))))
        length = (await _probe(layer.path))[0] - since
        return dataclasses.replace(layer, source_start=since, length=min(layer.length, length)) if length > 0.1 else layer
    except Exception:
        logger.warning("[RC3-CUT] could not read where a sound begins", exc_info=True)
        return layer


async def _heard(direction_doc: dict[str, Any] | None, requested: list[dict[str, Any]], cut_clips: list[video_cut.CutClip],
                 clips_by_shot: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """When something happens and sounds in each clip, in its seconds on screen: the seconds its check gave, and the jumps in its
    own sound where the music waits for one (``rc4_clip_sounds``). A clip that cannot be measured has none."""
    notes = {s.get("shot_id"): s.get("audio_intent") or "" for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
             if isinstance(s, dict)}
    out = []
    for item, clip in zip(requested, cut_clips, strict=True):
        since, rate = clip.trim_in or 0.0, video_cut.clamp_rate(clip.playback_rate)
        sounds: list[rc4_clip_sounds.Sound] = []
        if clip.has_audio and rc4_music_sections.hangs_on_a_sound(notes.get(item["shot_id"], "")):
            try:
                sounds = rc4_clip_sounds.sudden(rc4_clip_sounds.parse_levels(await _ffmpeg_stderr(rc4_clip_sounds.measure_args(clip.path))))
            except Exception:
                logger.warning("[RC3-CUT] could not read when a clip sounds", exc_info=True)
        out.append({"moments": [(t - since) / rate for t in _event_times([item], clips_by_shot).values()],
                    "sounds": [((t - since) / rate, rise) for t, rise in sounds]})
    return out


def _silences(direction_doc: dict[str, Any] | None, requested: list[dict[str, Any]],
              cut_clips: list[video_cut.CutClip]) -> list[dict[str, Any]]:
    """Where the approved sound notes say the music stops, in the cut's seconds."""
    return rc4_story_music.silences(rc4_story_music.notes(direction_doc, **_per_clip()), [r["shot_id"] for r in requested],
                                    [video_cut.effective_duration(c) for c in cut_clips])


async def _with_space(
    runs: Any,
    ids: tuple,
    requested: list[dict[str, Any]],
    clips_by_shot: dict[str, dict[str, Any]],
    cut_clips: list[video_cut.CutClip],
) -> list[video_cut.CutClip]:
    """Audio V7: each clip with its speaker's room and screen side; a clip that cannot be placed keeps its sound, and the
    others are placed all the same. A clip several people speak in has no one side, so it gets the room only."""
    from app.core import rc3_vocal_plan

    try:
        direction_doc = await runs.get_direction(*ids[:3])
    except Exception:
        logger.warning("[RC3-CUT] could not place the dialogue in its room", exc_info=True)
        return cut_clips
    out = []
    for item, clip in zip(requested, cut_clips, strict=True):
        try:
            room = rc3_vocal_plan.space(direction_doc, item["shot_id"], _speaker_of(clips_by_shot.get(item["shot_id"])))
            out.append(dataclasses.replace(clip, reverb=room["reverb"], pan=room["pan"]))
        except Exception:
            logger.warning(f"[RC3-CUT] could not place the dialogue of {item['shot_id']} in its room", exc_info=True)
            out.append(clip)
    return out


def _speaker_of(clip: dict[str, Any] | None) -> str | None:
    """The clip's one speaker; None for none or several (``lipsyncVoice`` is a list for a clip with voice samples)."""
    voice = (clip or {}).get("lipsyncVoice") or {}
    speakers = {v.get("speaker") for v in (voice if isinstance(voice, list) else [voice])} - {None}
    speakers |= {p.get("speaker") for p in ((clip or {}).get("dialogueLayers") or {}).get("placed") or []} - {None}
    return next(iter(speakers)) if len(speakers) == 1 else None


async def _fail(service: Any, update_cut: Any, job_id: str, code: str, message: str) -> dict:
    await update_cut({"status": "failed", "error": {"code": code, "message": message}})
    await service.fail_job(job_id, code, message, retryable=False)
    return {"job_id": job_id, "status": "failed", "error": message}


def _write_file(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


def _read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()
