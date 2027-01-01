"""The music by what the viewer should feel (``app/core/rc4_music_feelings.py``; owner, 2027-01-01). Offline, $0."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core import rc4_music_feelings as f
from app.core import rc4_music_sections as m
from app.core import rc4_music_theme as t
from app.prompts import rc4_music_feelings as prompts
from app.services import rc4_music_feelings as service


def _doc(shots, tension=5):
    """``shots``: (id, scene, sound note)."""
    return {"direction": {"shots": [{"shot_id": s, "scene_id": scene, "audio_intent": note, "purpose": f"purpose of {s}",
                                     "primary_beat_ids": [f"b_{s}"], "acting": [{"instruction": f"{s} 손을 떤다"}]} for s, scene, note in shots]},
            "reading": {"scenes": [{"scene_id": z, "tension": tension, "turn": f"{z} 평온에서 이별로"} for z in dict.fromkeys(x[1] for x in shots)],
                        "must_land": [{"beat_id": "b_a", "effect": "돌아오지 않는 사람"}]}}


SCRIPT = {"scenes": [{"scene_id": "1", "beats": [{"beat_id": "b_a", "text": "문이 닫힌다."}]}]}


def _pieces(feelings, seconds=12.0, notes=None, tension=5, scenes=None):
    ids = [f"s{i}" for i in range(len(feelings))]
    doc = _doc([(s, (scenes or ["1"] * len(ids))[i], (notes or {}).get(i, "바람 소리.")) for i, s in enumerate(ids)], tension)
    doc["reading"]["must_land"] = []
    read = {s: {"feeling": x, "words": "x"} for s, x in zip(ids, feelings, strict=True) if x}
    return m.score(doc, {}, None, ids, [seconds] * len(ids), songs=True, project_id="p", feelings=read)["pieces"]


def _asked(piece):
    return m.composition(piece, piece["identity"])["chunks"]


# --- the feelings themselves --------------------------------------------------------------------------------------------


def test_the_same_height_is_another_music_for_every_feeling():
    asked = {}
    for feeling in f.FEELINGS:
        piece = _pieces([feeling])[0]
        first = _asked(piece)[0]
        asked[feeling] = (first["text"], *first["positive_styles"])
        assert piece["kind"] == feeling and f.FEELINGS[feeling].tempo in first["positive_styles"]
        assert not {x.lower() for x in first["positive_styles"]} & {x.lower() for x in first["negative_styles"]}
        assert "vocals" in first["negative_styles"] and f.FEELINGS[feeling].height in first["positive_styles"]
    assert len(set(asked.values())) == len(f.FEELINGS)


def test_what_the_owner_wants_told_apart_is_told_apart():
    own = f.FEELINGS
    assert "drums" in " ".join(own["battle"].said) and not any("drum" in x for x in own["battle"].never)
    for quiet in ("fear", "suspense", "shock", "loss"):  # never a march
        assert {"drums", "marching rhythm", "battle music"} <= set(own[quiet].never)
    assert own["loss"].mode == "minor" and own["moved"].mode == "major"
    assert "swelling strings" in own["loss"].never and "warm strings join one by one" in own["moved"].said
    assert not f.near("loss", "moved") and not f.near("battle", "fear") and not f.near("battle", "anger") and f.near("fear", "suspense")


def test_the_tension_says_how_much_and_not_what_kind():
    low, high = (_pieces(["loss"], tension=x)[0] for x in (2, 5))
    assert low["identity"] == high["identity"] and low["kind"] == high["kind"] == "loss"
    assert f.AMOUNT[2] in _asked(low)[0]["positive_styles"] and "becomes emptier, not louder" in _asked(high)[0]["positive_styles"]


def test_an_approved_note_wins_over_the_feeling():
    chunk = _asked(_pieces(["suspense"], notes={0: "긴박한 북소리가 울린다."})[0])[0]
    assert "percussion" in chunk["positive_styles"] and not any("drum" in x or "percussion" in x or "march" in x for x in chunk["negative_styles"])
    assert "brass" in chunk["negative_styles"]
    piano = _pieces(["battle"], notes={0: "피아노 선율이 흐른다."})[0]
    assert "led by a solo piano" in piano["identity"] and "gentle piano" not in _asked(piano)[0]["negative_styles"]


# --- the songs ----------------------------------------------------------------------------------------------------------


def test_a_song_goes_through_near_feelings_and_a_far_one_begins_another():
    assert [p["kind"] for p in _pieces(["suspense", "fear", "fear"])] == ["fear"]  # the one it is in the longest
    pieces = _pieces(["fear", "moved"])
    assert [(p["kind"], p["start"], p.get("over")) for p in pieces] == [("fear", 0.0, m.OVER_SEC), ("moved", 12.0, None)]
    assert [c["text"] for c in _asked(_pieces(["suspense", "fear"])[0])][:2] == ["[Quiet suspense]", "[Dread]"]


def test_a_feeling_too_short_to_be_heard_makes_no_song_of_its_own():
    assert [p["kind"] for p in _pieces(["fear", "comic", "fear"], seconds=7.0)] == ["fear"]
    assert len(_pieces(["fear", "comic", "fear"], seconds=9.0)) == 3


def test_after_a_pause_a_far_feeling_begins_at_once_and_a_near_one_goes_on():
    quiet = {1: "음악이 완전히 멎고 정적이 흐른다."}
    assert [p["kind"] for p in _pieces(["battle", "loss", "loss"], notes=quiet)] == ["battle", "loss"]
    assert [p["kind"] for p in _pieces(["battle", "chase", "chase", "chase"], notes=quiet)] == ["chase"]
    assert len(_pieces(["battle", "loss"], seconds=7.0)) == 1  # nothing between them, and too short
    assert [p["kind"] for p in _pieces(["battle", "loss"], seconds=7.0, scenes=["1", "2"])] == ["battle", "loss"]


def test_a_shock_is_a_moment_and_leads_no_song_that_has_another_feeling():
    assert [p["kind"] for p in _pieces(["shock", "shock", "fear"])] == ["fear"] and _pieces(["shock"])[0]["kind"] == "shock"


def test_a_short_section_joins_the_near_feeling():
    joined = [{"start": a, "end": b, "tension": 3, "moods": [], "dynamics": None, "rest": False, "fresh": False, "jump": False, "asked": False,
               "speech": False, "shot": "x", "feeling": x} for a, b, x in ((0.0, 7.0, "comic"), (7.0, 11.0, "fear"), (11.0, 20.0, "suspense"))]
    assert [(p["end"], p["feeling"]) for p in m._sections(joined, [])] == [(7.0, "comic"), (20.0, "suspense")]


def test_silence_and_what_is_covered_do_not_depend_on_the_feelings():
    doc = _doc([("a", "1", "음악이 뚝 끊긴다."), ("b", "1", "바람 소리."), ("c", "2", "피아노 선율.")])
    read = {s: {"feeling": x, "words": ""} for s, x in (("a", "battle"), ("b", "loss"), ("c", "moved"))}
    old, new = (m.score(doc, SCRIPT, None, ["a", "b", "c"], [10.0] * 3, songs=True, project_id="p", **kw) for kw in ({}, {"feelings": read}))
    assert old["silent"] == new["silent"]
    covered = [round(sum(p["length"] for p in x["pieces"]), 6) for x in (old, new)]
    assert covered[0] == covered[1]
    alone = [m.score(doc, SCRIPT, None, ["a", "b", "c"], [10.0] * 3, project_id="p", **kw) for kw in ({}, {"feelings": read})]
    assert alone[0] == alone[1]  # one piece over the whole film: not without the songs


def test_a_scene_without_a_feeling_is_made_as_before():
    pieces = _pieces(["loss", None], seconds=12.0, scenes=["1", "2"], tension=2)
    assert [p["kind"] for p in pieces] == ["loss", "tender"] and "feeling" not in pieces[1]
    assert _asked(pieces[1])[0]["text"] == "[Light]" and pieces[1]["identity"][0].endswith("major")


def test_only_the_warm_songs_listen_to_the_theme():
    pieces = t.linked(_pieces(["longing", "suspense", "moved", "loss", "calm"]), [])
    assert [(p["kind"], (p.get("theme") or {}).get("home")) for p in pieces] == [
        ("longing", True), ("suspense", None), ("moved", False), ("loss", None), ("calm", False)]
    dark = _pieces(["battle", "loss"])
    assert t.linked(dark, []) == dark


def test_the_cut_records_the_feelings():
    doc = _doc([("a", "1", "바람 소리.")])
    found = m.score(doc, {}, None, ["a"], [12.0], songs=True, project_id="p", feelings={"a": {"feeling": "awe", "words": ""}})
    assert m.report(found)["pieces"][0]["parts"][0]["feeling"] == "awe"


# --- the reading --------------------------------------------------------------------------------------------------------

STORY = _doc([("a", "1", "바람 소리."), ("b", "1", "새 소리."), ("c", "2", "문 소리.")])


def _reply(*rows):
    return {"shots": [{"shot_id": s, "feeling": x, "words": w} for s, x, w in rows]}


def test_the_reader_is_sent_the_approved_story_in_its_order():
    sent = f.payload(STORY, SCRIPT)
    assert [[s["shot_id"] for s in z["shots"]] for z in sent["scenes"]] == [["a", "b"], ["c"]]
    assert sent["scenes"][0]["shots"][0] == {
        "shot_id": "a", "happens": ["문이 닫힌다."], "purpose": "purpose of a", "acting": ["a 손을 떤다"],
        "viewer_should_feel": ["돌아오지 않는 사람"], "sound": "바람 소리."}
    assert f.payload({}, SCRIPT) is None and f.payload({**STORY, "reading": {}}, SCRIPT) is None


def test_an_answer_must_hold_every_shot_once_with_a_known_feeling():
    sent = f.payload(STORY, SCRIPT)
    good = _reply(("a", "loss", "돌아오지 않는"), ("b", "loss", "x"), ("c", "calm", "x"))
    assert f.errors(good, sent) == []
    assert f.errors({"shots": good["shots"][:2]}, sent) and f.errors({"shots": good["shots"][::-1]}, sent) and f.errors("no", sent)
    assert f.errors(_reply(("a", "sad", "x"), ("b", "loss", "x"), ("c", "calm", "x")), sent) == ["a: 'sad' is not in the list"]


def test_a_feeling_counts_only_with_the_storys_own_words():
    sent = f.payload(STORY, SCRIPT)
    read = f.taken(_reply(("a", "loss", "“돌아오지 않는 사람”"), ("b", "joy", "모두가 웃는다"), ("c", "moved", "평온에서 이별로")), sent)
    assert {k: v["feeling"] for k, v in read.items()} == {"a": "loss", "b": "loss", "c": "moved"} and read["b"]["words"] == ""
    # the first of a scene without words goes with the one after it, and a scene never with another
    read = f.taken(_reply(("a", "joy", "지어낸 말"), ("b", "loss", "새 소리"), ("c", "moved", "문 소리")), sent)
    assert read["a"]["feeling"] == "loss"
    assert "c" not in f.taken(_reply(("a", "loss", "바람 소리"), ("b", "loss", "새 소리"), ("c", "joy", "지어낸 말")), sent)
    assert f.taken(_reply(("a", "joy", "지어낸 말"), ("b", "joy", "."), ("c", "moved", "문 소리")), sent) is None


def test_the_prompt_tells_every_feeling():
    assert all(f"`{key}`: {x.means}" in prompts.SYSTEM for key, x in f.FEELINGS.items()) and "{feelings}" not in prompts.SYSTEM
    assert prompts.schema()["properties"]["shots"]["items"]["properties"]["feeling"]["enum"] == list(f.FEELINGS)


@pytest.fixture
def shelf(monkeypatch):
    """The store, and the one paid call."""
    from app.services import s3
    from app.workers.handlers import rc3_calls

    kept, calls = {}, []
    shelf = SimpleNamespace(kept=kept, calls=calls, fails=False)

    async def get(key):
        return kept[key]

    async def put(key, data, content_type):
        kept[key] = data

    async def call(recorder, **kw):
        calls.append(kw)
        if shelf.fails:
            raise RuntimeError("down")
        reply = _reply(("a", "loss", "문이 닫힌다"), ("b", "loss", "새 소리"), ("c", "calm", "문 소리"))
        assert kw["validator"](reply) == []
        return reply

    monkeypatch.setattr(s3, "download_binary_object", get)
    monkeypatch.setattr(s3, "upload_binary_object", put)
    monkeypatch.setattr(rc3_calls, "call_stage", call)
    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(gemini_api_key="k"))
    monkeypatch.setattr("app.core.model_routing.fixed_route", lambda task: SimpleNamespace(provider="gemini", model="neon"))
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda name: name)
    return shelf


@pytest.mark.asyncio
async def test_a_story_is_read_once_and_again_when_it_changes(shelf):
    job = SimpleNamespace(id="j")
    first = await service.read(job, "p", STORY, SCRIPT)
    assert {k: v["feeling"] for k, v in first.items()} == {"a": "loss", "b": "loss", "c": "calm"}
    assert await service.read(job, "p", STORY, SCRIPT) == first and len(shelf.calls) == 1
    await service.read(job, "p", STORY, {"scenes": [{"beats": [{"beat_id": "b_a", "text": "문이 닫힌다, 천천히."}]}]})
    assert len(shelf.calls) == 2
    shelf.kept.update({k: b"broken" for k in shelf.kept})
    await service.read(job, "p", STORY, SCRIPT)
    assert len(shelf.calls) == 3


@pytest.mark.asyncio
async def test_a_story_that_cannot_be_read_never_stops_the_film(shelf):
    shelf.fails = True
    assert await service.read(SimpleNamespace(id="j"), "p", STORY, SCRIPT) is None and not shelf.kept
    assert await service.read(SimpleNamespace(id="j"), "p", {}, SCRIPT) is None and len(shelf.calls) == 1


def test_the_switch_is_off_and_the_cut_hands_the_feelings_on(monkeypatch):
    from app.workers.handlers import rc3_cut_generation as cut

    assert Settings.model_fields["rc4_music_feelings_enabled"].default is False
    seen = {}
    monkeypatch.setattr(cut.rc4_music_sections, "score", lambda *a, **kw: seen.update(kw))
    for given in ({}, {"feelings": {"a": {"feeling": "loss"}}}):
        seen.clear()
        cut._sections(STORY, {}, [], [], {}, "p", **given)
        assert seen.get("feelings") == given.get("feelings") and ("feelings" in seen) == bool(given)


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "songs", "own_track", "read"), [(True, True, False, True), (False, True, False, False), (True, False, False, False), (True, True, True, False)])
async def test_the_cut_reads_the_feelings_only_where_its_own_songs_need_them(monkeypatch, tmp_path, on, songs, own_track, read):
    from app.workers.handlers import rc3_cut_generation as cut

    for name in ("rc4_story_music_enabled", "rc4_music_sections_enabled"):
        monkeypatch.setattr(cut.get_settings(), name, True)
    monkeypatch.setattr(cut.get_settings(), "rc4_music_songs_enabled", songs)
    monkeypatch.setattr(cut.get_settings(), "rc4_music_feelings_enabled", on)
    asked, laid = [], []

    async def story(*a):
        asked.append(a)
        return {"a": {"feeling": "moved", "words": ""}}

    async def lay(**kw):
        laid.append(kw)
        return [], {}

    async def get(*ids):
        return STORY

    async def get_run(*ids):
        return {"script": SCRIPT}

    monkeypatch.setattr(service, "read", story)
    monkeypatch.setattr(cut.rc3_sound, "lay_sound", lay)
    clip = cut.video_cut.CutClip(path="x.mp4", source_duration=12.0, has_audio=False)
    await cut._lay_sound(SimpleNamespace(id="j", project_id="p"), ("p", "r", "d"), SimpleNamespace(get_direction=get, get_run=get_run),
                         [{"shot_id": "a"}], [clip], str(tmp_path / "o.mp4"), str(tmp_path), 12.0, music_bed=own_track)
    assert bool(asked) == read
    assert (laid[0]["pieces"][0].get("kind") == "moved") == read


@pytest.mark.parametrize("tension", [1, 3, 4, 5])
def test_a_note_that_wants_it_barely_there_is_not_asked_for_as_intense_too(tension):
    def asked(dynamics):
        part = {"start": 0.0, "end": 9.0, "length": 9.0, "tension": tension, "moods": [], "dynamics": dynamics, "rest": False, "speech": False, "feeling": "loss"}
        return m.composition({"start": 0.0, "length": 9.0, "kind": "loss", "feeling": True, "parts": [part]}, [])["chunks"][0]["positive_styles"]

    amounts = {*f.AMOUNT.values(), f.FEELINGS["loss"].height}
    assert not amounts & set(asked(m.FAINT)) and m.SAID[m.FAINT] in asked(m.FAINT)
    assert amounts & set(asked(None))


@pytest.mark.parametrize("feeling", sorted(f.FEELINGS))
def test_a_feeling_without_a_melody_is_not_asked_for_a_theme(feeling):
    part = {"start": 0.0, "end": 9.0, "length": 9.0, "tension": 4, "moods": [], "dynamics": None, "rest": False, "speech": False, "feeling": feeling}
    for chunk in m.composition({"start": 0.0, "length": 9.0, "kind": feeling, "feeling": True, "parts": [part]}, [])["chunks"]:
        recurring = any("recurring theme" in x for x in chunk["positive_styles"])
        assert recurring != ("melody" in chunk["negative_styles"])


@pytest.mark.parametrize("kinds,seconds", [
    (["shock", "mystery"], 12.0), (["loss", "shock"], 12.0), (["battle", "chase"], 12.0),
    (["battle"] * 4 + ["shock"] + ["battle"] * 4, 6.0), (["joy"] * 3 + ["suspense"], 6.0), (["suspense"] * 3 + ["joy"], 6.0)])
def test_a_feeling_without_a_beat_is_asked_for_none_and_takes_none_from_the_song_around_it(kinds, seconds):
    # Review 2027-01-01, H1: six seconds of shock took the beat from the whole battle.
    (piece,) = _pieces(kinds, seconds)
    seen = set()
    for chunk in m.composition(piece, piece["identity"])["chunks"]:
        own = next(x for x in f.FEELINGS.values() if x.name == chunk["text"].strip("[]"))
        still = own.tempo == f.STILL
        seen.add(own.name)
        assert (f.STILL in chunk["positive_styles"]) == still == ("steady pulse" in chunk["negative_styles"])
        assert sum("BPM" in x or x == f.STILL for x in chunk["positive_styles"]) == 1
    assert seen == {f.FEELINGS[k].name for k in kinds}


def test_near_feelings_with_a_beat_keep_one_tempo():
    (piece,) = _pieces(["battle", "chase"])
    assert all("about 144 BPM, driving" in c["positive_styles"] or "about 132 BPM, always pushing on" in c["positive_styles"]
               for c in m.composition(piece, piece["identity"])["chunks"])
    assert len({x for c in m.composition(piece, piece["identity"])["chunks"] for x in c["positive_styles"] if "BPM" in x}) == 1


def test_a_note_that_asks_for_a_drone_does_not_get_it_forbidden():
    assert "dark drone" in f.never("hurt", []) and "dark drone" not in f.never("hurt", ["very low sustained drone"])


@pytest.mark.parametrize("tension", [None, 0, "3"])
def test_nothing_is_asked_of_a_story_whose_music_cannot_use_it(tension):
    assert f.payload(_doc([("a", "1", "")], tension=3), {}) is not None
    assert f.payload(_doc([("a", "1", "")], tension=tension), {}) is None


def test_a_moment_neither_ends_a_song_nor_carries_it_into_another():
    assert [p["kind"] for p in _pieces(["battle"] * 4 + ["shock"] + ["battle"] * 4, 6.0)] == ["battle"]
    assert [p["kind"] for p in _pieces(["suspense", "suspense", "shock", "loss", "loss"], 6.0)] == ["suspense", "loss"]


def test_a_second_or_two_before_a_silence_makes_no_song_of_its_own():
    # Review 2027-01-01, M1: a song of 1.7 s was made as long as the provider's least and played over the next.
    pieces = _pieces(["longing", "longing", "loss"], 10.0, {2: "음악이 멎는다."}, scenes=["1", "1", "2"])
    assert [p["kind"] for p in pieces] == ["longing"]
    parts = [{"start": 0.0, "end": 20.0, "rest": False, "feeling": "longing", "tension": 3}, {"start": 20.0, "end": 21.5, "rest": False, "feeling": "loss", "tension": 3},
             {"start": 21.5, "end": 30.0, "rest": True, "tension": 3}, {"start": 30.0, "end": 45.0, "rest": False, "feeling": "loss", "tension": 3}]
    song = {"kind": "longing", "parts": parts[:1]}
    assert not m._new_song(song, parts, 1, True) and m._new_song({**song, "parts": parts[:2]}, parts, 3, True)
