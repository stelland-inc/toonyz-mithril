"""One theme through the songs of a film (``app/core/rc4_music_theme.py``; owner, 2026-12-31). Offline, $0."""

from __future__ import annotations

import contextlib
import json

import httpx
import pytest

from app.core import rc4_music_sections as m
from app.core import rc4_music_theme as t
from app.workers.handlers import rc3_sound


def _piece(kind, start, *lengths, rest=()):
    parts, at = [], 0.0
    for i, length in enumerate(lengths):
        parts.append({"start": at, "length": length, "tension": 2, "moods": [], "dynamics": None, "rest": i in rest, "speech": False})
        at += length
    return {"kind": kind, "start": start, "length": at, "identity": ["in C major"], "parts": parts}


FILM = [_piece("bright", 0.0, 9.0), _piece("tender", 9.0, 12.0, 11.0, 8.0, rest=(1,)), _piece("tense", 40.0, 6.0, 7.0, 6.0, rest=(1,)),
        _piece("still", 60.0, 15.0), _piece("tender", 80.0, 10.0)]


def _plans(pieces):
    return [m.composition(p, p["identity"]) for p in pieces]


def test_the_theme_is_born_where_there_is_a_melody_and_comes_back_as_the_story_feels():
    out = [p["theme"] for p in t.linked(FILM, [])]
    assert out[1] == {"home": True, "says": t.FIRST, "strength": "high"}
    assert [(x.get("strength"), x.get("says")) for x in (out[0], *out[2:])] == [
        ("medium", t.RETURNS["bright"]), ("medium", t.RETURNS["tense"]), ("low", t.RETURNS["still"]), ("high", t.AGAIN)]


def test_a_song_nobody_hears_is_no_home_and_one_song_has_nothing_to_share():
    gone = [{"shot": "x", "start": 9.0, "end": 40.0, "all": False, "in": 0.1, "out": 0.1}]
    out = t.linked(FILM, gone)
    assert "theme" not in out[1] and out[4]["theme"]["home"] is True
    assert t.linked(FILM[:1], []) == FILM[:1]
    only_dark = t.linked([FILM[2], FILM[3]], [{**gone[0], "start": 46.0, "end": 53.0}])
    assert only_dark[1]["theme"]["home"] is True and only_dark[0]["theme"]["says"] == t.RETURNS["tense"]


def test_every_kind_of_song_has_its_part_in_the_theme():
    assert set(t.RETURNS) == set(m.SONGS) == {k for kinds in t.HOMES for k in kinds} | {"tense", "still"}


def _tones(seconds, *notes, rate=16000, decay=0.6):
    """Struck or held notes: ``(start, length, midi)``."""
    import numpy as np

    out = np.zeros(int(seconds * rate))
    for start, length, midi in notes:
        x = np.arange(int(length * rate)) / rate
        tone = sum(np.sin(2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * h * x) / h ** 1.5 for h in (1, 2, 3))
        tone *= np.minimum(x / 0.01, 1) * np.exp(-x / decay) * np.minimum((length - x) / 0.15, 1)  # let go, not cut off: a cut is a click
        out[int(start * rate) :][: len(tone)] += 0.2 * tone[: len(out) - int(start * rate)]
    return out


def test_a_melody_is_told_from_held_chords():
    pytest.importorskip("numpy")
    tune = [(0.4 + 0.9 * i, 0.9, m_) for i, m_ in enumerate([64, 67, 69, 67, 72, 71, 67, 64, 65, 69, 67, 62, 64, 60, 64])]
    found = t.notes(_tones(14, *tune), 16000)
    assert [p for _, p in found] == [n for _, _, n in tune] and t.is_melody(found, 14)
    held = [(start, 3.6, note) for start, chord in ((0, (60, 64, 67)), (3.6, (59, 62, 67)), (7.2, (57, 60, 64)), (10.8, (60, 65, 69))) for note in chord]
    assert not t.is_melody(t.notes(_tones(14, *held, decay=9), 16000), 14)
    again = [(0.5 * i, 0.5, m_) for i, m_ in enumerate([64, 64, 64, 72, 69, 69, 69, 69, 71, 67, 67, 64, 72, 72, 72, 64])]
    found = t.notes(_tones(14, *again, decay=2), 16000)  # the demo's theme: a note played again is a note
    assert [p for _, p in found] == [n for _, _, n in again] and t.is_melody(found, 14)
    trill = [(0.45 * i, 0.45, 60 + 2 * (i % 2)) for i in range(30)]
    assert not t.is_melody(t.notes(_tones(14, *trill), 16000), 14)  # moves, but on two notes
    assert t.notes([0.0] * 100, 16000) == [] and not t.is_melody([], 0)


def test_the_theme_is_written_alone_in_the_key_and_tempo_of_its_home():
    (chunk,) = t.written(["in C major", "about 66 BPM throughout", "led by strings"], "a solo piano")["chunks"]
    said = chunk["positive_styles"]
    assert said[0].startswith("a solo piano alone") and "in C major" in said and "about 66 BPM throughout" in said and "led by strings" not in said
    assert 3000 <= chunk["duration_ms"] <= 30000 and "vocals" in chunk["negative_styles"]


def test_a_song_with_the_theme_is_never_asked_for_a_few_long_notes_but_where_only_its_first_are_heard():
    piece = _piece("tender", 0, 12.0)
    piece["parts"][0]["dynamics"] = m.FAINT
    plan = m.composition(piece, ["x"])
    assert plan["chunks"][0]["text"] == "[Faint]" and m.SAID[m.FAINT] in plan["chunks"][0]["positive_styles"]
    for says, few in ((t.FIRST, False), (t.RETURNS["tense"], False), (t.RETURNS["still"], True)):
        chunk = t.said(plan, says)["chunks"][0]
        assert (m.SAID[m.FAINT] in chunk["positive_styles"], chunk["text"] == "[Faint]") == (few, few)


def test_a_song_listens_where_its_music_comes_in_and_no_earlier_request_is_touched():
    plan = _plans(FILM)[2]
    before = json.dumps(plan)
    asked = t.listening(t.said(plan, "SAYS"), "song", "medium")
    on = [i for i, c in enumerate(asked["chunks"]) if "conditioning_ref" in c]
    assert on == [0, 2] and [asked["chunks"][i]["positive_styles"][0] for i in on] == ["SAYS", "SAYS"]
    assert asked["chunks"][0]["conditioning_ref"] == {"song_id": "song", "range": {"start_ms": 0, "end_ms": 14000}}
    assert asked["chunks"][0]["condition_strength"] == "medium" and "opens the score" not in json.dumps(asked)
    assert json.dumps(plan) == before


class Provider:
    """What the provider and the store hold; every request is written down."""

    def __init__(self):
        self.melody = [[(float(i), 60 + i % 7) for i in range(12)]]  # what each written theme measures as; the last one stays
        self.stored, self.themes, self.songs, self.sent, self.booked = {}, [], [], 0, []
        self.known = set()
        self.fail = None

    async def cached(self, key):
        return self.stored.get(key)

    async def upload(self, key, data, **kw):
        self.stored[key] = data

    async def theme(self, plan, key):
        self.themes.append(plan)
        self.known.add(f"id-{len(self.themes)}")
        return b"THEME", f"id-{len(self.themes)}"

    def notes(self, path):
        return self.melody.pop(0) if len(self.melody) > 1 else self.melody[0]

    async def score(self, plan, key):
        refs = {c["conditioning_ref"]["song_id"] for c in plan["chunks"] if "conditioning_ref" in c}
        if refs and self.fail:
            raise self.fail
        if refs - self.known:
            raise rc3_sound.ProviderRefusedError("/music", 404, "no such song")
        self.songs.append(plan)
        return b"SONG"

    async def send(self, path, key):
        self.sent += 1
        self.known.add("id-new")
        return "id-new"

    async def book(self, job, provider, cost, **kw):
        self.booked.append(round(cost, 4))


@pytest.fixture
def provider(monkeypatch, tmp_path):
    p = Provider()
    monkeypatch.setattr(rc3_sound, "_cached", p.cached)
    monkeypatch.setattr(rc3_sound.s3, "upload_binary_object", p.upload)
    monkeypatch.setattr(rc3_sound, "render_theme", p.theme)
    monkeypatch.setattr(rc3_sound, "_notes", p.notes)
    monkeypatch.setattr(rc3_sound, "render_score", p.score)
    monkeypatch.setattr(rc3_sound, "send_song", p.send)
    monkeypatch.setattr(rc3_sound, "book_rc3_cost", p.book)
    monkeypatch.setattr(rc3_sound.cost_ledger, "job_record", lambda *a, **k: None)
    monkeypatch.setattr(rc3_sound, "ledger_scope", lambda record: contextlib.nullcontext())
    monkeypatch.setattr(rc3_sound.get_settings(), "elevenlabs_api_key", "test")

    async def lay(pieces):
        return await rc3_sound.lay_sound(job=None, project_id="P", plan=None, shot_ids=["A"], durations=[90.0], tmpdir=str(tmp_path),
                                         pieces=pieces, silent=[], shared=["in C major"])

    p.lay = lay
    return p


def _refs(plans):
    return [{c["conditioning_ref"]["song_id"] for c in p["chunks"] if "conditioning_ref" in c} for p in plans]


@pytest.mark.asyncio
async def test_the_theme_is_written_first_and_every_song_listens_to_it_and_nothing_is_bought_twice(provider):
    layers, report = await provider.lay(t.linked(FILM, []))
    assert provider.themes == [t.written(FILM[1]["identity"], t.PLAYERS[0])] and _refs(provider.songs) == [{"id-1"}] * 5 and provider.sent == 0
    assert report["theme"] == {"linked": 5, "alone": 0, "sent": False, "tries": [{"player": "a solo piano", "notes": 12, "pitches": 7}]}
    assert report["rendered"] == 6 and [x.start for x in layers if x.music] == [0.0, 9.0, 40.0, 60.0, 80.0]
    _, again = await provider.lay(t.linked(FILM, []))
    assert (again["rendered"], again["reused"], again["costUsd"]) == (0, 6, 0.0) and len(provider.songs) == 5


@pytest.mark.asyncio
async def test_a_theme_without_a_melody_is_written_once_more_before_any_song_is_bought(provider):
    held = [(0.0, 60), (7.0, 57)]
    provider.melody = [held, provider.melody[0]]
    _, report = await provider.lay(t.linked(FILM, []))
    assert len(provider.themes) == 2 and _refs(provider.songs) == [{"id-2"}] * 5 and report["theme"]["tries"][0]["notes"] == 2
    json.dumps(report)


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["no melody", "refused", "timed out"])
async def test_without_a_theme_the_songs_are_those_of_the_switch_off(provider, monkeypatch, why):
    if why == "refused":
        async def refuse(plan, key):
            raise rc3_sound.ProviderRefusedError("/music", 422, "refused")
        monkeypatch.setattr(rc3_sound, "render_theme", refuse)
    if why == "timed out":  # review 2027-01-01, M3: the film lost all its sound
        async def fail(plan, key):
            raise httpx.ReadTimeout("timed out")
        monkeypatch.setattr(rc3_sound, "render_theme", fail)
    provider.melody = [[(0.0, 60)]]
    _, report = await provider.lay(t.linked(FILM, []))
    assert provider.songs == _plans(FILM) and why in report["theme"]["error"] and report["theme"]["linked"] == 0
    _, off = await provider.lay(FILM)
    assert off["rendered"] == 0 and "theme" not in off  # the same files


@pytest.mark.asyncio
async def test_a_theme_that_cannot_be_measured_is_used(provider):
    provider.melody = [None]
    _, report = await provider.lay(t.linked(FILM, []))
    assert report["theme"]["linked"] == 5 and report["theme"]["tries"] == [{"player": "a solo piano", "measured": False}]


@pytest.mark.asyncio
@pytest.mark.parametrize("kept", [None, "id-old"])
async def test_a_theme_no_longer_kept_is_sent_once_and_paid_once(provider, kept):
    key = rc3_sound.cache_key("P", "score", json.dumps(t.written(FILM[1]["identity"], t.PLAYERS[0]), sort_keys=True), 14.0)
    provider.stored[key] = b"THEME"
    if kept:
        provider.stored[f"{key}.song.json"] = json.dumps({"song_id": kept}).encode()
    _, report = await provider.lay(t.linked(FILM, []))
    assert provider.sent == 1 and provider.themes == [] and _refs(provider.songs) == [{"id-new"}] * 5
    assert report["theme"]["sent"] is True and provider.booked[0] == 0.035
    assert report["costUsd"] == round(sum(provider.booked), 4) and json.loads(provider.stored[f"{key}.song.json"]) == {"song_id": "id-new"}


@pytest.mark.asyncio
async def test_a_song_the_provider_will_not_link_is_made_as_without_the_theme_and_the_cut_says_so(provider):
    provider.fail = rc3_sound.ProviderRefusedError("/music", 422, "conditioning is not available")
    _, report = await provider.lay(t.linked(FILM, []))
    assert provider.songs == _plans(FILM) and provider.sent == 0  # not the id's fault: nothing is sent and paid
    assert report["theme"]["alone"] == 5 and "conditioning" in report["theme"]["error"]


@pytest.mark.asyncio
async def test_a_song_that_was_made_but_not_stored_is_not_bought_again(provider, monkeypatch):
    store = provider.upload

    async def upload(key, data, **kw):
        if data == b"SONG":
            raise OSError("store")
        await store(key, data)

    monkeypatch.setattr(rc3_sound.s3, "upload_binary_object", upload)
    with pytest.raises(OSError):
        await provider.lay(t.linked(FILM, []))
    assert len(provider.songs) == 1


@pytest.mark.asyncio
async def test_the_requests_to_the_provider(monkeypatch, tmp_path):
    import httpx

    asked, real = [], httpx.AsyncClient

    def answer(request):
        asked.append((request.url.path, request.content))
        return httpx.Response(200, json={"song_id": "u1"}) if "upload" in request.url.path else httpx.Response(200, content=b"mp3", headers={"song-id": "s1"})

    monkeypatch.setattr(rc3_sound.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(rc3_sound, "distributed_rate_limit", lambda name: _slot())
    assert await rc3_sound.render_theme({"chunks": []}, "k") == (b"mp3", "s1")
    assert await rc3_sound.render_score({"chunks": []}, "k") == b"mp3"
    (tmp_path / "a.mp3").write_bytes(b"THE SONG")
    assert await rc3_sound.send_song(str(tmp_path / "a.mp3"), "k") == "u1"
    assert json.loads(asked[0][1])["store_for_inpainting"] is True and "store_for_inpainting" not in json.loads(asked[1][1])
    assert asked[2][0] == "/v1/music/upload" and b"THE SONG" in asked[2][1]


@contextlib.asynccontextmanager
async def _slot():
    yield


@pytest.mark.parametrize(("songs", "on"), [(True, True), (True, False), (False, True)])
def test_the_cut_links_its_songs_only_with_the_switch(monkeypatch, songs, on):
    from app.workers.handlers import rc3_cut_generation as handler

    monkeypatch.setattr(handler.get_settings(), "rc4_music_songs_enabled", songs)
    monkeypatch.setattr(handler.get_settings(), "rc4_music_theme_enabled", on)
    monkeypatch.setattr(m, "score", lambda *a, **k: {"pieces": FILM, "silent": [], "identity": []})
    found = handler._sections(None, {}, [], [], {}, "P")
    assert any("theme" in p for p in found["pieces"]) == (songs and on)
    said = m.report(found)
    assert ([p.get("theme") for p in said["pieces"]][1] == "home") == (songs and on)


def test_a_film_only_partly_told_by_its_feelings_still_has_its_theme():
    # Review 2027-01-01, M2: such a song is called by a feeling, and the film lost all its sound.
    pieces = [{**p, "kind": kind} for p, kind in zip(FILM, ("battle", "tender", "joy", "loss", "shock"), strict=True)]
    says = [p["theme"]["says"] for p in t.linked(pieces, [])]
    assert says[1] == t.FIRST and says[0] == t.RETURNS["tense"] and says[2] == t.RETURNS["plain"]
