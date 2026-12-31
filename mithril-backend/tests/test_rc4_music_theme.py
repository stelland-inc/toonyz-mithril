"""One theme through the songs of a film (``app/core/rc4_music_theme.py``; owner, 2026-12-31). Offline, $0."""

from __future__ import annotations

import contextlib
import json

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
    assert out[1] == {"home": True}
    assert [(x.get("strength"), x.get("says")) for x in (out[0], *out[2:])] == [
        ("medium", t.RETURNS["bright"]), ("medium", t.RETURNS["tense"]), ("low", t.RETURNS["still"]), ("high", t.AGAIN)]


def test_a_song_nobody_hears_is_no_home_and_one_song_has_nothing_to_share():
    gone = [{"shot": "x", "start": 9.0, "end": 40.0, "all": False, "in": 0.1, "out": 0.1}]
    out = t.linked(FILM, gone)
    assert "theme" not in out[1] and out[4]["theme"] == {"home": True}
    assert t.linked(FILM[:1], []) == FILM[:1]
    only_dark = t.linked([FILM[2], FILM[3]], [{**gone[0], "start": 46.0, "end": 53.0}])
    assert only_dark[1]["theme"] == {"home": True} and only_dark[0]["theme"]["says"] == t.RETURNS["tense"]


def test_every_kind_of_song_has_its_part_in_the_theme():
    assert set(t.RETURNS) == set(m.SONGS) == {k for kinds in t.HOMES for k in kinds} | {"tense", "still"}


def test_the_piece_to_listen_to_is_music_and_no_longer_than_the_provider_takes():
    home = _plans(FILM)[1]
    assert t.home_range(home) == {"start_ms": 0, "end_ms": 12000}
    assert t.home_range(m.composition(_piece("tender", 0, 5.0, 20.0, 60.0, rest=(1,)), ["x"])) == {"start_ms": 25000, "end_ms": 55000}


def test_a_song_listens_where_its_music_comes_in_and_no_earlier_request_is_touched():
    plan = _plans(FILM)[2]
    before = json.dumps(plan)
    asked = t.listening(t.said(plan, "SAYS"), "song", {"start_ms": 0, "end_ms": 9000}, "medium")
    on = [i for i, c in enumerate(asked["chunks"]) if "conditioning_ref" in c]
    assert on == [0, 2] and [asked["chunks"][i]["positive_styles"][0] for i in on] == ["SAYS", "SAYS"]
    assert asked["chunks"][0]["conditioning_ref"] == {"song_id": "song", "range": {"start_ms": 0, "end_ms": 9000}}
    assert asked["chunks"][0]["condition_strength"] == "medium" and "opens the score" not in json.dumps(asked)
    assert json.dumps(plan) == before


class Provider:
    """What the provider and the store hold; every request is written down."""

    def __init__(self):
        self.stored, self.homes, self.songs, self.sent, self.booked = {}, [], [], 0, []
        self.known = set()
        self.fail = None

    async def cached(self, key):
        return self.stored.get(key)

    async def upload(self, key, data, **kw):
        self.stored[key] = data

    async def home(self, plan, key):
        self.homes.append(plan)
        self.known.add("id-1")
        return b"HOME", "id-1"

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
        self.known.add("id-2")
        return "id-2"

    async def book(self, job, provider, cost, **kw):
        self.booked.append(round(cost, 4))


@pytest.fixture
def provider(monkeypatch, tmp_path):
    p = Provider()
    monkeypatch.setattr(rc3_sound, "_cached", p.cached)
    monkeypatch.setattr(rc3_sound.s3, "upload_binary_object", p.upload)
    monkeypatch.setattr(rc3_sound, "render_home", p.home)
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
async def test_the_home_is_made_first_and_the_others_listen_to_it_and_nothing_is_bought_twice(provider):
    layers, report = await provider.lay(t.linked(FILM, []))
    assert len(provider.homes) == 1 and _refs(provider.songs) == [{"id-1"}] * 4 and provider.sent == 0
    assert report["theme"] == {"linked": 4, "alone": 0, "sent": False} and report["rendered"] == 5
    assert [x.start for x in layers if x.music] == [0.0, 9.0, 40.0, 60.0, 80.0]
    _, again = await provider.lay(t.linked(FILM, []))
    assert (again["rendered"], again["reused"], again["costUsd"]) == (0, 5, 0.0) and len(provider.songs) == 4


@pytest.mark.asyncio
async def test_the_home_song_is_asked_to_state_the_theme_in_the_piece_the_others_listen_to(provider):
    await provider.lay(t.linked(FILM, []))
    (asked,), plain = provider.homes, _plans(FILM)[1]
    assert "one can hum" in asked["chunks"][0]["positive_styles"][0] and "no melody" in asked["chunks"][0]["negative_styles"]
    assert asked["chunks"][1:] == plain["chunks"][1:] and t.home_range(asked) == t.home_range(plain)
    late = m.composition(_piece("tender", 0, 5.0, 20.0, rest=()), ["led by a solo cello"])
    said = [c["positive_styles"][0] for c in t.stated(late, ["led by a solo cello"])["chunks"]]
    assert said[1].endswith("by a solo cello") and "hum" not in said[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("kept", [None, "id-old"])
async def test_a_home_made_before_or_no_longer_kept_is_sent_once_and_paid_once(provider, kept):
    key = rc3_sound.cache_key("P", "score", json.dumps(t.stated(_plans(FILM)[1], FILM[1]["identity"]), sort_keys=True), 36.0)
    provider.stored[key] = b"HOME"
    if kept:
        provider.stored[f"{key}.song.json"] = json.dumps({"song_id": kept}).encode()
    _, report = await provider.lay(t.linked(FILM, []))
    assert provider.sent == 1 and provider.homes == [] and _refs(provider.songs) == [{"id-2"}] * 4
    assert report["theme"] == {"linked": 4, "alone": 0, "sent": True} and provider.booked.count(0.09) == 1
    assert report["costUsd"] == round(sum(provider.booked), 4) and json.loads(provider.stored[f"{key}.song.json"]) == {"song_id": "id-2"}


@pytest.mark.asyncio
async def test_a_song_the_provider_will_not_link_is_made_alone_and_the_cut_says_so(provider):
    provider.fail = rc3_sound.ProviderRefusedError("/music", 422, "conditioning is not available")
    _, report = await provider.lay(t.linked(FILM, []))
    assert _refs(provider.songs) == [set()] * 4 and provider.sent == 0  # not the id's fault: nothing is sent and paid
    assert report["theme"]["alone"] == 4 and "conditioning" in report["theme"]["error"]
    assert provider.songs[1]["chunks"][0]["positive_styles"][0] == t.RETURNS["tense"]  # and keeps the words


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
    assert await rc3_sound.render_home({"chunks": []}, "k") == (b"mp3", "s1")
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
