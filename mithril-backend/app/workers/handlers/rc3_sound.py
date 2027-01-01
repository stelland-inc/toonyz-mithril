"""Batch 7 (intent rc3-episodes-are-silent-between-lines): render and cache the sound bed.

Ambience beds come from ElevenLabs sound generation (one 20 s seamless loop per prompt, looped
to length in the mix); music cues from ElevenLabs music (instrumental, the cue's length).
Every file is cached per project by kind, prompt and length, so a re-cut pays nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import subprocess
from typing import Any

import httpx

from app.config import get_settings
from app.core import rc4_music_sections, rc4_music_theme, rc4_own_voice, rc4_story_music, video_cut
from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit
from app.services import cost_ledger, s3
from app.workers.handlers.rc3_calls import book_rc3_cost, ledger_scope

logger = logging.getLogger(__name__)

ELEVENLABS_API = "https://api.elevenlabs.io/v1"
def sound_model() -> str:
    """Audio V0: a setting; eleven_text_to_sound_v2 is removed on 2027-03-01."""
    return get_settings().rc3_sound_model
MUSIC_MODEL = rc4_story_music.MODEL  # music_v1 is removed on 2027-01-31
BED_SEC = 20.0
FOLEY_SEC = 2.0
MUSIC_MIN_SEC = 3
MUSIC_MAX_SEC = 600
TIMEOUT_SEC = 300.0


def cache_key(project_id: str, kind: str, prompt: str, length_sec: float) -> str:
    # The sound model is part of the key: a model change renders each sound once more.
    model = {"music": MUSIC_MODEL, "score": rc4_story_music.MODEL}.get(kind) or sound_model()
    digest = hashlib.sha256(json.dumps([kind, prompt, round(length_sec, 1), model]).encode()).hexdigest()[:24]
    return f"rc3/{project_id}/sound/{kind}-{digest}.mp3"


def music_length(length_sec: float) -> int:
    """Whole seconds the music model is asked for: the cue's length, within its limits."""
    return max(MUSIC_MIN_SEC, min(MUSIC_MAX_SEC, math.ceil(length_sec)))


class ProviderRefusedError(RuntimeError):
    """An answer of the provider that is not the sound asked for."""

    def __init__(self, path: str, status: int, text: str) -> None:
        super().__init__(f"ElevenLabs {path} answered {status}: {text[:200]}")
        self.status, self.text = status, text


async def _post(path: str, body: dict[str, Any], api_key: str) -> bytes:
    return (await _answer(path, body, api_key)).content


async def _answer(path: str, body: dict[str, Any], api_key: str) -> httpx.Response:
    # Audio V0: the shared ElevenLabs slot (the account's concurrency cap) and retries.
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TIMEOUT_SEC) as client:
            response = await send_with_retries(
                lambda: client.post(
                    f"{ELEVENLABS_API}{path}",
                    params={"output_format": "mp3_44100_128"},
                    headers={"xi-api-key": api_key, "Content-Type": "application/json"},
                    json=body,
                ),
                f"ElevenLabs {path}",
            )
    if response.status_code != 200:
        raise ProviderRefusedError(path, response.status_code, response.text)
    return response


async def render_bed(prompt: str, api_key: str) -> bytes:
    return await _post(
        "/sound-generation",
        {"text": prompt, "duration_seconds": BED_SEC, "loop": True, "prompt_influence": 0.5, "model_id": sound_model()},
        api_key,
    )


async def render_foley(prompt: str, api_key: str, seconds: float = FOLEY_SEC) -> bytes:
    """Batch 17: one short, non-looping effect for a timed event."""
    return await _post(
        "/sound-generation",
        {"text": prompt, "duration_seconds": seconds, "loop": False, "prompt_influence": 0.6, "model_id": sound_model()},
        api_key,
    )


async def render_music(prompt: str, length_sec: int, api_key: str) -> bytes:
    return await _post(
        "/music",
        {"prompt": prompt, "music_length_ms": length_sec * 1000, "force_instrumental": True, "model_id": MUSIC_MODEL},
        api_key,
    )


async def render_score(composition_plan: dict[str, Any], api_key: str) -> bytes:
    """One piece from its parts, each with its styles and exact length (``rc4_story_music.composition``)."""
    return await _post("/music", {"composition_plan": composition_plan, "model_id": rc4_story_music.MODEL}, api_key)


async def render_theme(composition_plan: dict[str, Any], api_key: str) -> tuple[bytes, str | None]:
    """``render_score``, kept by the provider so songs can listen to it: the file and its song id."""
    response = await _answer("/music", {"composition_plan": composition_plan, "model_id": rc4_story_music.MODEL, "store_for_inpainting": True},
                             api_key)
    return response.content, response.headers.get("song-id")


async def send_song(path: str, api_key: str) -> str:
    """A finished song sent back to the provider to be listened to; it costs what making it does. Its song id."""
    data = await asyncio.to_thread(_read, path)
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TIMEOUT_SEC) as client:
            response = await send_with_retries(
                lambda: client.post(f"{ELEVENLABS_API}/music/upload", headers={"xi-api-key": api_key},
                                    files={"file": ("theme.mp3", data, "audio/mpeg")}), "ElevenLabs /music/upload")
    if response.status_code != 200:
        raise ProviderRefusedError("/music/upload", response.status_code, response.text)
    return response.json()["song_id"]


async def _cached(key: str) -> bytes | None:
    try:
        return await s3.download_binary_object(key)
    except Exception:
        return None


async def lay_sound(
    *,
    job: Any,
    project_id: str,
    plan: dict[str, Any] | None,
    shot_ids: list[str],
    durations: list[float],
    tmpdir: str,
    event_times: dict[str, float] | None = None,
    trims_in: list[float] | None = None,
    rates: list[float] | None = None,
    music: bool = True,
    own_effects: frozenset[str] = frozenset(),
    bed_lead: float = 0.0,
    pieces: list[dict[str, Any]] | None = None,
    silent: list[dict[str, Any]] | None = None,
    shared: list[str] | None = None,
    places: dict[str, str] | None = None,
    effects: list[dict[str, Any]] | None = None,
) -> tuple[list[video_cut.SoundLayer], dict[str, Any]]:
    """Render (or reuse) every bed and cue the plan lays on this cut.

    ``music=False``: the #1044 music bed owns the cut's music (#1057), so no music cue is rendered, paid or laid.
    ``pieces``: the music read from the story (``rc4_story_music``), in place of the plan's cues. ``silent``: where the
    story says the sound stops: the pieces stop there, and the ambience too where the whole background does. ``shared``:
    the pieces are sections of the story (``rc4_music_sections``), and this is what they have in common. ``places``: what a
    place is asked for by its bed's key, and ``effects``: the sounds to make (``rc4_sound_plan.made``), in place of the Foley cues.

    Returns the layers for ``video_cut.sound_mix_args`` and the report stored on the cut:
    beds, music cues, how many files were rendered or reused, and the estimated cost.
    """
    from app.core import rc3_sound_plan

    settings = get_settings()
    api_key = settings.elevenlabs_api_key or ""
    laid = rc3_sound_plan.segments(plan, shot_ids, durations, event_times, trims_in, rates,
                                    own_effects=own_effects, bed_lead=bed_lead)
    if effects is not None:
        laid = {**laid, "foley": [], "beds": [{**bed, "prompt": (places or {}).get(bed["key"], bed["prompt"])} for bed in laid["beds"]]}
    skipped_music = 0
    if pieces is not None:
        laid = {**laid, "music": pieces}
    if not music:
        skipped_music = len(laid["music"])
        laid = {**laid, "music": []}
    files: dict[str, str] = {}
    report: dict[str, Any] = {
        "beds": len(laid["beds"]),
        "music": len(laid["music"]),
        "foley": len(laid["foley"]),
        "rendered": 0,
        "reused": 0,
        "costUsd": 0.0,
    }
    if skipped_music:
        report["musicSkipped"] = {"cues": skipped_music, "reason": "music_bed"}

    async def fetch(kind: str, prompt: str, length: float, make: Any = None) -> str:
        key = cache_key(project_id, kind, prompt, length)
        if key in files:
            return files[key]
        data = await _cached(key)
        if data is None:
            if not api_key:
                raise RuntimeError("no ElevenLabs API key configured")
            if make is not None:
                data = await make()
                cost = length * settings.rc3_music_usd_per_sec
            elif kind == "bed":
                data = await render_bed(prompt, api_key)
                cost = BED_SEC * settings.rc3_sound_effect_usd_per_sec
            elif kind == "effect":
                data = await render_foley(prompt, api_key, length)
                cost = length * settings.rc3_sound_effect_usd_per_sec
            elif kind == "foley":
                data = await render_foley(prompt, api_key)
                cost = FOLEY_SEC * settings.rc3_sound_effect_usd_per_sec
            elif kind == "score":
                data = await render_score(json.loads(prompt), api_key)
                cost = length * settings.rc3_music_usd_per_sec
            else:
                data = await render_music(prompt, int(length), api_key)
                cost = length * settings.rc3_music_usd_per_sec
            try:
                await s3.upload_binary_object(key, data, content_type="audio/mpeg")
            except Exception:
                if kind != "effect":
                    raise
                logger.warning("[RC3-SOUND] a made sound was not kept; this film has it", exc_info=True)  # paid: laid and booked
            seconds = BED_SEC if kind == "bed" else FOLEY_SEC if kind == "foley" else length
            with ledger_scope(cost_ledger.job_record(
                    job, provider="elevenlabs", model=None, task=f"sound_{kind}", cost_usd=cost, estimated=True,
                    seconds=seconds, source="rc3_sound")):
                await book_rc3_cost(job, "elevenlabs", cost, estimated=True)
            report["rendered"] += 1
            report["costUsd"] = round(report["costUsd"] + cost, 4)
        else:
            report["reused"] += 1
        path = os.path.join(tmpdir, f"sound_{len(files)}.mp3")
        await asyncio.to_thread(_write, path, data)
        files[key] = path
        return path

    theme = _Theme(project_id, api_key, job, fetch, report)
    layers = []
    told = rc4_story_music if shared is None else rc4_music_sections
    for bed in laid["beds"]:
        path = await fetch("bed", bed["prompt"], BED_SEC)
        stops = [gap for gap in silent or [] if gap["all"]] if shared is None else rc4_music_sections.quiet_place(silent or [])
        for span in told.spans(bed, stops) if stops else [None]:
            if span is None:
                layers.append(video_cut.SoundLayer(path, bed["start"], bed["length"], video_cut.BED_VOLUME, loop=True))
            else:
                layers.append(video_cut.SoundLayer(path, span["start"], span["length"], video_cut.BED_VOLUME, loop=True,
                                                   fade=span["fade"], fade_out=span.get("fade_out"), source_start=span["from"]))
        if stops and shared is not None and settings.rc4_final_mix_enabled:
            # The last mix keeps a little of the room in a silence (rc4_final_mix.ROOM_TONE), from the same file.
            for gap in stops:
                since, until = max(bed["start"], gap["start"] - gap["out"]), min(bed["start"] + bed["length"], gap["end"] + gap["in"])
                if until - since > 0.1:
                    layers.append(video_cut.SoundLayer(path, since, until - since, video_cut.BED_VOLUME, loop=True, fade=gap["out"],
                                                       fade_out=gap["in"], source_start=since - bed["start"], kind="room"))
    home = next((p for p in pieces or [] if (p.get("theme") or {}).get("home")), None) if laid["music"] else None
    if home is not None:  # first: the songs listen to it
        await theme.write(home.get("identity") or shared or [])
    for piece in laid["music"] if pieces is not None else []:
        spans = told.spans(piece, silent or [])
        if not spans:
            continue  # silent from its start to its end: nothing is bought
        score = rc4_story_music.composition(piece, **({"clip": True} if get_settings().rc4_music_per_clip_enabled else {})) \
            if shared is None else rc4_music_sections.composition(piece, piece.get("identity") or shared)
        if theme.path and piece.get("theme"):
            path = await theme.song(score, piece["theme"])
        else:
            path = await fetch("score", json.dumps(score, sort_keys=True), rc4_story_music.length_sec(score))
        layers.extend(
            video_cut.SoundLayer(path, span["start"], span["length"], video_cut.MUSIC_VOLUME, music=True,
                                 fade=span["fade"], fade_out=span.get("fade_out"), source_start=span["from"])
            for span in spans)
    for cue in laid["music"] if pieces is None else []:
        path = await fetch("music", cue["prompt"], music_length(cue["length"]))
        layers.append(video_cut.SoundLayer(path, cue["start"], cue["length"], video_cut.MUSIC_VOLUME, music=True))
    total = sum(durations)
    for cue in laid["foley"]:
        path = await fetch("foley", cue["prompt"], FOLEY_SEC)
        length = min(FOLEY_SEC, max(0.1, total - cue["start"]))
        layers.append(
            video_cut.SoundLayer(path, cue["start"], length, video_cut.FOLEY_VOLUME, fade=video_cut.FOLEY_FADE_SEC, kind="effect")
        )
    for cue in effects or []:
        try:
            path = await fetch("effect", cue["prompt"], cue["seconds"])
        except Exception as exc:  # one sound that cannot be made never costs the film its others
            report.setdefault("effectErrors", []).append({"kind": cue["kind"], "error": str(exc)[:200]})
            continue
        layers.append(video_cut.SoundLayer(path, cue["start"], min(cue["length"], max(0.1, total - cue["start"])), video_cut.FOLEY_VOLUME,
                                           fade=cue["fade"], fade_out=cue["fade_out"], kind="made", level=cue["level"]))
    if effects is not None:
        report["effects"] = sum(x.kind == "made" for x in layers)
    return layers, report


class _NotLinkedError(RuntimeError):
    """The provider made no song with the theme to listen to."""


class _Theme:
    """The songs of a cut that share one theme (``rc4_music_theme``): the theme is written and kept first, and the songs listen to
    it. A song is cached by what it listens to, not by the provider's id of it, so a theme sent again buys nothing again."""

    def __init__(self, project_id: str, api_key: str, job: Any, fetch: Any, report: dict[str, Any]) -> None:
        self.project_id, self.api_key, self.job, self.fetch, self.report = project_id, api_key, job, fetch, report
        self.song_id: str | None = None
        self.path: str | None = None
        self.sent = False

    async def write(self, identity: list[str]) -> None:
        """The theme, or none (``path``): no player of it gave a melody, or the provider could not."""
        said = self.report["theme"] = {"linked": 0, "alone": 0, "sent": False}
        self.length = float(rc4_music_theme.THEME_SEC)
        for player in rc4_music_theme.PLAYERS:
            plan = rc4_music_theme.written(identity, player)
            prompt = json.dumps(plan, sort_keys=True)
            self.key, self.song_id = cache_key(self.project_id, "score", prompt, self.length), None

            async def make(plan: dict[str, Any] = plan) -> bytes:
                data, self.song_id = await render_theme(plan, self.api_key)
                await self._keep()
                return data

            try:
                path = await self.fetch("score", prompt, self.length, make)
            except (ProviderRefusedError, httpx.TransportError) as exc:
                logger.warning("[RC3-SOUND] the theme was not made", exc_info=True)
                said["error"] = (str(exc) or type(exc).__name__)[:200]
                return
            found = await asyncio.to_thread(_notes, path)
            said.setdefault("tries", []).append({"player": player, **(
                {"measured": False} if found is None else {"notes": len(found), "pitches": len({p for _, p in found})})})
            if found is None or rc4_music_theme.is_melody(found, self.length):
                self.path = path
                return
        said["error"] = "no melody"

    async def _keep(self) -> None:
        if self.song_id:
            try:
                await s3.upload_binary_object(f"{self.key}.song.json", json.dumps({"song_id": self.song_id}).encode(), content_type="application/json")
            except Exception:
                logger.warning("[RC3-SOUND] the id of the theme's song was not kept", exc_info=True)

    async def _id(self) -> str:
        if self.song_id is None and not self.sent:
            kept = await _cached(f"{self.key}.song.json")
            self.song_id = json.loads(kept).get("song_id") if kept else None
        return self.song_id or await self._send()

    async def _send(self) -> str:
        """Once in a cut at most: it is paid."""
        if self.sent:
            raise RuntimeError("the provider does not keep the theme's song")
        self.sent = self.report["theme"]["sent"] = True
        self.song_id = await send_song(self.path, self.api_key)
        cost = self.length * get_settings().rc3_music_usd_per_sec
        with ledger_scope(cost_ledger.job_record(self.job, provider="elevenlabs", model=None, task="sound_theme", cost_usd=cost,
                                                 estimated=True, seconds=self.length, source="rc3_sound")):
            await book_rc3_cost(self.job, "elevenlabs", cost, estimated=True)
        self.report["costUsd"] = round(self.report["costUsd"] + cost, 4)
        await self._keep()
        return self.song_id

    async def song(self, plain: dict[str, Any], theme: dict[str, Any]) -> str:
        plan, length = rc4_music_theme.said(plain, theme["says"]), rc4_story_music.length_sec(plain)

        async def make() -> bytes:
            def asked(song_id: str) -> dict[str, Any]:
                return rc4_music_theme.listening(plan, song_id, theme["strength"])

            try:
                try:
                    return await render_score(asked(await self._id()), self.api_key)
                except ProviderRefusedError as exc:
                    if self.sent or not (exc.status == 404 or exc.status in (400, 422) and "song" in exc.text.lower()):
                        raise
                    return await render_score(asked(await self._send()), self.api_key)  # it no longer keeps the theme
            except Exception as exc:
                raise _NotLinkedError(str(exc)) from exc

        listens = json.dumps({"plan": plan, "to": [self.key, theme["strength"]]}, sort_keys=True)
        try:
            path = await self.fetch("score", listens, length, make)
            self.report["theme"]["linked"] += 1
            return path
        except _NotLinkedError as exc:  # nothing was made; a file that was made and not stored is not bought twice
            logger.warning("[RC3-SOUND] a song is made without the theme to listen to", exc_info=True)
            self.report["theme"]["alone"] += 1
            self.report["theme"]["error"] = str(exc)[:200]
            return await self.fetch("score", json.dumps(plain, sort_keys=True), length)


def _notes(path: str) -> list[tuple[float, int]] | None:
    """The notes of a sound file (``rc4_music_theme.notes``), None where they cannot be measured (no numpy, no ffmpeg)."""
    try:
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(rc4_own_voice.RATE), "-f", "s16le", "-"],
                             capture_output=True, check=True, timeout=60)
        return rc4_music_theme.notes(rc4_own_voice.samples_of(out.stdout), rc4_own_voice.RATE)
    except Exception:
        logger.warning("[RC3-SOUND] the theme was not measured", exc_info=True)
        return None


VOCAL_SEC = 1.6
VOCAL_VOLUME = 0.9


async def lay_vocals(
    *,
    job: Any,
    project_id: str,
    plan: dict[str, Any],
    shot_ids: list[str],
    durations: list[float],
    tmpdir: str,
    event_times: dict[str, float] | None = None,
    trims_in: list[float] | None = None,
    rates: list[float] | None = None,
    own_voices: frozenset[str] = frozenset(),
    english: frozenset[str] = frozenset(),
) -> tuple[list[video_cut.SoundLayer], dict[str, Any]]:
    """Audio V7: each vocal cue the plan lays on this cut, voiced in its character's voice. ``english``: who speaks
    English only (``rc3_vocal_plan.spoken_in_english``).

    A cue that cannot be voiced is reported and left out; the rest still play.
    """
    from app.core import rc3_sound_plan
    from app.core.dialogue_mux import record_tts_credit
    from app.workers.handlers import rc3_lipsync

    laid = rc3_sound_plan.segments(plan, shot_ids, durations, event_times, trims_in, rates,
                                    own_voices=own_voices)["vocal"]
    total = sum(durations)

    async def book(characters: int) -> None:
        await record_tts_credit(job, characters)

    layers: list[video_cut.SoundLayer] = []
    report: dict[str, Any] = {"cues": len(laid), "laid": [], "errors": []}
    for index, cue in enumerate(laid):
        try:
            data = await rc3_lipsync.voice_vocal(project_id, cue["entity_id"], cue["kind"], on_tts=book,
                                                  **({"english": True} if cue["entity_id"] in english else {}))
        except Exception as exc:
            report["errors"].append({"entityId": cue["entity_id"], "kind": cue["kind"], "error": str(exc)[:200]})
            continue
        path = os.path.join(tmpdir, f"vocal_{index}.mp3")
        await asyncio.to_thread(_write, path, data)
        length = min(VOCAL_SEC, max(0.1, total - cue["start"]))
        layers.append(video_cut.SoundLayer(path, cue["start"], length, VOCAL_VOLUME, fade=video_cut.FOLEY_FADE_SEC,
                                           pan=cue.get("pan", 0.0), kind="effect"))
        report["laid"].append({"entityId": cue["entity_id"], "kind": cue["kind"], "event": cue.get("event"),
                               "startSec": cue["start"], "pan": cue.get("pan", 0.0)})
    return layers, report

def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
