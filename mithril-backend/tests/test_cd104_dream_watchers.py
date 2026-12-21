"""CD-104: in a dream, memory or vision watched as a spectator, the watcher is off-frame unless the script places them
in that shot (cd104-2026-12-08/01-design.md).

The demo run's scene 1: present Mina (the demo's adult heroine, renamed) watches her younger self and a boy in a dream.
Three code rules put her into frames the script never placed her in: the SC-2c presence check (a witness of the boy's
and the child's acts, alone the cause of S01_SH01), the take rule's REACTION_UNSEEN (a reaction beat's actor must be in
``faces_seen``) and the faces sent to v4 staging. The fixture ``fixtures/cd104_dream_watcher_scene.json`` has the
structure of that scene (ids renamed, every free text replaced: no story text, P6).

Offline and $0: every model call is a fake."""

from __future__ import annotations

import copy
import dataclasses
import importlib
import json
import logging
import types
from pathlib import Path

import pytest

from app.core import rc3_direction_editor as editor
from app.core import rc3_direction_reading as reading_core
from app.core import rc3_presence as pr
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from app.prompts import rc3_templates as templates
from app.prompts.rc3_direction_craft import RC3_DIRECTION_CRAFT_RULES
from app.prompts.rc3_direction_reading import (
    RC3_DIRECTION_READING_RULES,
    RC3_TAKE_RULES,
    READING_VERSION,
)
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc3_direction_v4 import Job

F = json.loads((Path(__file__).parent / "fixtures" / "cd104_dream_watcher_scene.json").read_text(encoding="utf-8"))
NOW, CHILD, BOY = "C_MINA_PRESENT", "C_MINA_CHILD", "C_DREAM_BOY"
DREAM = {"SCENE_01": {"timeline": "dream", "source": "text", "cue": "dream"}}
TIMELINE_GATES = ("rc3_story_timeline_enabled", "rc3_timeline_state_enabled")


def _w():
    """The new module, imported where it is used (it does not exist on the base commit)."""
    return importlib.import_module("app.core.rc3_watchers")


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # restored after each test: other tests need none registered
    v2.register_readers()


@pytest.fixture(autouse=True)
def no_ledger(monkeypatch):
    """The job's cost bookings are kept here: no Firestore or cloud credential is reached for."""
    async def book(job, provider, cost):
        return None

    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book)


def _script(scene=None):
    return {"scenes": [copy.deepcopy(scene or F["scene"])]}


def _beat(beat_id, kind, *actors, delivery=None):
    beat = {"beat_id": beat_id, "kind": kind, "actor_refs": list(actors), "text": f"TEXT-{beat_id}", "source_refs": []}
    if delivery is not None:
        beat["delivery"] = delivery
    return beat


def _scene(*beats, scene_id="SCENE_01"):
    return {"scene_id": scene_id, "time_context": "dream", "beats": list(beats)}


def _beats():
    return {b["beat_id"]: b for b in F["scene"]["beats"]}


def _shot(shot_id):
    return next(x for x in F["shots"] if x["shot_id"] == shot_id)


def _found(script=None, timelines=DREAM, thoughts=frozenset()):
    return _w().find(script or _script(), timelines, thoughts)


def _reach_out():
    """CD104R-Medium-1: the demo scene where she reaches out at the end (her action beat B010 in S01_SH04)."""
    scene, shots = copy.deepcopy(F["scene"]), copy.deepcopy(F["shots"])
    scene["beats"].append(copy.deepcopy(F["reach_out"]["beat"]))
    next(x for x in shots if x["shot_id"] == F["reach_out"]["shot_id"])["primary_beat_ids"].append("B010")
    return scene, shots


# The general voice-over line of the craft rules, word for word as on the base 082ace45b (CD104R-Medium-4).
BASE_VOICEOVER_LINE = ("- audio_intent에는 지금 들리는 소리, 사라지는 소리, 다음 샷으로 넘어가는 소리를 쓴다. 장면 안에서 나는 목소리(안내 "
                       "방송, 전화)는 소리로 들려준다. 장면 밖 해설은 brief.allow_voiceover가 false이면 목소리로도 글자로도 만들지 않고 "
                       "그림으로 보여준다.")


# --- who watches --------------------------------------------------------------------------------------------------------


def test_the_demo_dream_has_one_watcher_the_present_self():
    found = _found()
    assert dict(found.by_scene) == {"SCENE_01": (NOW,)}
    assert found.of("SCENE_01") == (NOW,) and found.of("SCENE_02") == () and bool(found)


@pytest.mark.parametrize("timeline", ["flashback", "imagined"])
def test_a_memory_or_a_vision_is_watched_too(timeline):
    assert dict(_found(timelines={"SCENE_01": {"timeline": timeline}}).by_scene) == {"SCENE_01": (NOW,)}


@pytest.mark.parametrize("timelines", [None, {}, {"SCENE_01": {"timeline": "main"}}, {"SCENE_01": {"timeline": "alternate"}},
                                       {"SCENE_01": {}}, {"SCENE_01": None}, {"OTHER": {"timeline": "dream"}}])
def test_a_main_or_alternate_scene_or_no_timelines_has_no_watcher(timelines):
    found = _found(timelines=timelines)
    assert dict(found.by_scene) == {} and not found


def test_an_action_beat_places_the_watcher_in_its_own_shot_only():
    """CD104R-Medium-1: she reaches out at the end. She stays a watcher: away in S01_SH01 to S01_SH03, placed in S01_SH04."""
    scene, shots = _reach_out()
    found = _found(_script(scene))
    assert found.of("SCENE_01") == (NOW,)
    beats = {b["beat_id"]: b for b in scene["beats"]}
    assert {x["shot_id"]: found.away("SCENE_01", beats, x) for x in shots} == {
        "S01_SH01": frozenset({NOW}), "S01_SH02": frozenset({NOW}), "S01_SH03": frozenset({NOW}), "S01_SH04": frozenset()}
    assert found.placed_in("SCENE_01", beats, shots) == ((NOW, ("S01_SH04",)),)


def test_the_reach_out_ending_keeps_her_out_of_the_watching_shots_and_asks_for_her_where_she_acts():
    scene, shots = _reach_out()
    reply = copy.deepcopy(F["first_reply"])
    for i in (1, 3):  # out of SH02 (her reaction B004) and of SH04 (her reach B010)
        x = reply["scene"]["shots"][i]
        x["in_frame"] = [c for c in x["in_frame"] if c["entity_id"] != NOW]
        x["performances"] = [c for c in x["performances"] if c["entity_id"] != NOW]
    plain = [(f["shot"], f["entity"], f["reason"]) for f in pr.check(scene, shots, reply, _states(4))["findings"]]
    assert ("S01_SH02", NOW, "acts") in plain and ("S01_SH04", NOW, "acts") in plain
    spared = pr.check(scene, shots, reply, _states(4), watchers=_found(_script(scene)))["findings"]
    assert [(f["shot"], f["entity"], f["reason"], f["beats"]) for f in spared] == [("S01_SH04", NOW, "acts", "both")]


@pytest.mark.asyncio
async def test_the_reach_out_ending_is_staged_with_the_watcher_placed_in_sh04_only():
    scene, shots = _reach_out()
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append((attempt, copy.deepcopy(payload)))
        if attempt == 1:
            return copy.deepcopy(F["first_reply"])
        raise RuntimeError("no repair reply")

    record = (await rc3_staging.stage_scenes(
        script=_script(scene), direction={"shots": shots}, assets=[], paragraphs=[], call_pass=call_pass, with_time=True,
        v4=rc3_staging.V4Staging(rooms={}), timelines=DREAM, presence=True, watchers=_found(_script(scene)),
        faces={n["shot_id"]: list(n["take"]["faces_seen"]) for n in F["takes"]}))["SCENE_01"]
    first = made[0][1]
    assert first["scene"]["timeline"]["watchers"] == [{"entity_id": NOW, "placed_in": ["S01_SH04"]}]
    assert {x["shot_id"]: x.get("faces_seen") for x in first["shots"]} == {
        "S01_SH01": [CHILD], "S01_SH02": None, "S01_SH03": [CHILD], "S01_SH04": [NOW]}
    assert record["stateValidation"]["repairs"]["presence"]["found"] == []


def test_without_a_younger_self_in_the_scene_nobody_is_a_watcher():
    scene = _scene(_beat("B1", "action", BOY), _beat("B2", "reaction", NOW), _beat("B3", "action", "C_EUNHO_CHILD"))
    assert dict(_found(_script(scene)).by_scene) == {}


def test_the_younger_self_is_never_the_watcher():
    scene = _scene(_beat("B1", "action", BOY), _beat("B2", "reaction", CHILD), _beat("B3", "action", NOW))
    assert dict(_found(_script(scene)).by_scene) == {"SCENE_01": (NOW,)}  # per shot: acting places, never unmakes
    both = _scene(_beat("B1", "action", BOY), _beat("B2", "reaction", CHILD), _beat("B3", "reaction", NOW))
    assert dict(_found(_script(both)).by_scene) == {"SCENE_01": (NOW,)}


@pytest.mark.parametrize("older", ["C_MINA", "C_MINA_ADULT", "C_MINA_AFTER", "C_MINA_ELDER"])
@pytest.mark.parametrize("younger", ["C_MINA_CHILD", "C_MINA_TEEN", "C_MINA_YOUNG", "C_MINA_PAST", "C_MINA_BEFORE",
                                     "C_MINA_PRETEEN"])
def test_any_later_form_watches_any_younger_form_of_the_same_person(older, younger):
    scene = _scene(_beat("B1", "action", younger), _beat("B2", "reaction", older))
    assert dict(_found(_script(scene)).by_scene) == {"SCENE_01": (older,)}


@pytest.mark.parametrize("older, younger, paired", [
    ("C_HAN", "C_HAN_CHILD", True),
    ("C_HAN", "C_HAN_YOUNG", True),  # the #984 convention; a person whose own name ends in YOUNG is a recorded residual
    ("C_HAN", "C_HANA_CHILD", False),
    ("C_HANA", "C_HAN_CHILD", False),
    ("C_HAN_PRESENT", "C_HANA_CHILD", False),
    ("C_HAN", "C_HAN_CHILD_2", False),  # not the exact suffix form
])
def test_a_younger_self_pairs_only_by_the_exact_suffix_on_the_same_base_id(older, younger, paired):
    """CD104R-Low-7: C_HAN and C_HANA never pair; only <base>_<younger suffix> of the same base does."""
    scene = _scene(_beat("B1", "action", younger), _beat("B2", "reaction", older))
    assert dict(_found(_script(scene)).by_scene) == ({"SCENE_01": (older,)} if paired else {})


def test_ids_that_are_not_characters_are_ignored_and_order_follows_the_script():
    scene = _scene(_beat("B1", "action", CHILD, "I_PHONE", None, 3), _beat("B2", "reaction", "C_", "C_SORA_PRESENT"),
                   _beat("B3", "action", "C_SORA_CHILD"), _beat("B4", "dialogue", NOW))
    assert _found(_script(scene)).of("SCENE_01") == ("C_SORA_PRESENT", NOW)


def test_only_character_ids_with_a_name_count():
    """An ID without ``C_`` (an item, a malformed ref) is never a watcher, even one that reads as a later form."""
    scene = _scene(_beat("B1", "action", CHILD), _beat("B2", "reaction", "MINA_PRESENT", "C_", "I_MINA_ADULT"))
    assert dict(_found(_script(scene)).by_scene) == {}


def test_the_watchers_cannot_be_changed_once_found():
    """CD104R-Low-5: every attribute, and what it holds, is read-only; the caller's own mapping is copied."""
    given = {"SCENE_01": [NOW]}
    found = _w().Watchers(given, {"B9"})
    given["SCENE_01"].append(CHILD)
    given["SCENE_02"] = (BOY,)
    assert dict(found.by_scene) == {"SCENE_01": (NOW,)} and found.thoughts == frozenset({"B9"})
    assert isinstance(found.by_scene, types.MappingProxyType) and isinstance(found.thoughts, frozenset)
    assert all(isinstance(v, tuple) for v in found.by_scene.values())
    with pytest.raises(dataclasses.FrozenInstanceError):
        found.thoughts = frozenset({"B004"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        found.by_scene = {}
    with pytest.raises(TypeError):
        found.by_scene["SCENE_01"] = (CHILD,)
    with pytest.raises(TypeError):
        del found.by_scene["SCENE_01"]
    with pytest.raises(AttributeError):
        found.thoughts.add("B1")
    assert isinstance(_found().by_scene, types.MappingProxyType)


def test_scenes_without_an_id_or_beats_are_skipped():
    script = {"scenes": [{"beats": [_beat("B1", "reaction", NOW)]}, {"scene_id": "S2"}, F["scene"]]}
    assert dict(_w().find(script, {**DREAM, "S2": {"timeline": "dream"}}).by_scene) == {"SCENE_01": (NOW,)}
    assert dict(_w().find(None, DREAM).by_scene) == {}


def test_the_thought_beats_are_the_voice_over_lines_the_script_step_made_spoken():
    run = {"voiceoverRepairs": [{"beatId": "B7", "from": "voiceover", "to": "spoken"},
                                {"beatId": "B8", "from": "voiceover", "to": "action"}, {"to": "spoken"}, "junk"]}
    assert _w().thought_beats(run) == frozenset({"B7"})
    assert _w().thought_beats({}) == frozenset() and _w().thought_beats(None) == frozenset()


# --- placed in a shot ------------------------------------------------------------------------------------------------------


def test_the_watcher_is_placed_only_where_they_speak_aloud():
    found = _found()
    away = {x["shot_id"]: found.away("SCENE_01", _beats(), x) for x in F["shots"]}
    assert away == {"S01_SH01": frozenset({NOW}), "S01_SH02": frozenset({NOW}), "S01_SH03": frozenset({NOW}),
                    "S01_SH04": frozenset()}  # SH04: B009, spoken


@pytest.mark.parametrize("beat, placed", [
    (_beat("B9", "dialogue", NOW), True),  # no delivery: spoken
    (_beat("B9", "dialogue", NOW, delivery="spoken"), True),
    (_beat("B9", "dialogue", NOW, delivery="voiceover"), False),
    (_beat("B9", "reaction", NOW), False),
    (_beat("B9", "action", BOY), False),  # someone else's action never places her
    (_beat("B9", "dialogue", BOY), False),
    (_beat("B9", "dialogue", BOY, NOW), True),
])
def test_what_places_a_watcher(beat, placed):
    found = _found()
    shot = {"shot_id": "X", "scene_id": "SCENE_01", "primary_beat_ids": ["B9"]}
    assert (NOW not in found.away("SCENE_01", {"B9": beat}, shot)) is placed


@pytest.mark.parametrize("beat, placed", [
    (_beat("B9", "action", NOW), True),
    (_beat("B9", "action", BOY, NOW), True),
])
def test_an_own_action_beat_places_the_watcher(beat, placed):
    """CD104R-Medium-1: her own action places her in its shot, as a line said aloud does."""
    found = _found()
    shot = {"shot_id": "X", "scene_id": "SCENE_01", "primary_beat_ids": ["B9"]}
    assert (NOW not in found.away("SCENE_01", {"B9": beat}, shot)) is placed


def test_a_thought_made_spoken_never_places_and_a_beat_outside_the_shot_never_counts():
    beat = _beat("B9", "dialogue", NOW, delivery="spoken")
    shot = {"shot_id": "X", "primary_beat_ids": ["B9"]}
    assert NOW in _found(thoughts=frozenset({"B9"})).away("SCENE_01", {"B9": beat}, shot)
    assert NOW in _found().away("SCENE_01", {"B9": beat}, {"shot_id": "X", "primary_beat_ids": ["B1"]})
    assert NOW in _found().away("SCENE_01", {"B9": beat}, {"shot_id": "X"})
    assert _found().away("OTHER", {"B9": beat}, shot) == frozenset()


# --- the SC-2c presence check ------------------------------------------------------------------------------------------------


def _states(n):
    return {"states": [{"characters": {x: {"present": True} for x in (NOW, CHILD, BOY)}} for _ in range(n)],
            "effectiveExit": {"characters": {x: {"present": True} for x in (NOW, CHILD, BOY)}}}


def test_without_watchers_the_check_still_asks_for_the_dreamer_as_a_witness_of_sh01():
    found = pr.check(F["scene"], F["shots"], F["first_reply"], _states(4))["findings"]
    assert [(f["shot"], f["entity"], f["reason"]) for f in found] == [("S01_SH01", NOW, "witness")]


def test_an_unplaced_watcher_is_never_required():
    found = pr.check(F["scene"], F["shots"], F["first_reply"], _states(4), watchers=_found())
    assert found == {"skipped": None, "findings": []}


def test_a_reaction_beat_of_an_unplaced_watcher_does_not_require_them():
    reply = copy.deepcopy(F["first_reply"])
    sh2 = reply["scene"]["shots"][1]
    sh2["in_frame"], sh2["performances"] = [], []
    plain = pr.check(F["scene"], F["shots"], reply, _states(4))["findings"]
    assert ("S01_SH02", NOW, "acts") in [(f["shot"], f["entity"], f["reason"]) for f in plain]
    assert pr.check(F["scene"], F["shots"], reply, _states(4), watchers=_found())["findings"] == []


def test_where_the_script_places_the_watcher_the_rules_apply_unchanged():
    reply = copy.deepcopy(F["first_reply"])
    sh4 = reply["scene"]["shots"][3]
    sh4["in_frame"] = [x for x in sh4["in_frame"] if x["entity_id"] != NOW]
    sh4["performances"] = [x for x in sh4["performances"] if x["entity_id"] != NOW]
    for watchers in (None, _found()):
        found = pr.check(F["scene"], F["shots"], reply, _states(4), watchers=watchers)["findings"]
        assert [(f["shot"], f["entity"], f["reason"], f["beats"]) for f in found if f["shot"] == "S01_SH04"] == [
            ("S01_SH04", NOW, "acts", "reaction")]


def test_an_unplaced_watcher_s_reaction_does_not_count_as_someone_acting_in_the_shot():
    """The boy acts and the dreamer only reacts (unplaced): one person acts there, so nobody is a witness of it."""
    scene = copy.deepcopy(F["scene"])
    shots = copy.deepcopy(F["shots"])
    for x in shots:
        x["primary_beat_ids"] = [b for b in x["primary_beat_ids"] if b != "B004"]
    shots[0]["primary_beat_ids"] = ["B001", "B004"]
    reply = copy.deepcopy(F["first_reply"])
    sh1, sh2 = reply["scene"]["shots"][:2]
    sh1["in_frame"] = [x for x in sh1["in_frame"] if x["entity_id"] == BOY]
    sh1["performances"] = [x for x in sh1["performances"] if x["entity_id"] == BOY]
    sh2["in_frame"].append({"entity_id": CHILD, "depth": "back", "screen": "left"})  # framed next door: the bound holds
    plain = pr.check(scene, shots, reply, _states(4))["findings"]
    assert [(f["shot"], f["entity"], f["reason"]) for f in plain if f["shot"] == "S01_SH01"] == [
        ("S01_SH01", NOW, "acts"), ("S01_SH01", CHILD, "witness")]
    assert [f for f in pr.check(scene, shots, reply, _states(4), watchers=_found())["findings"]
            if f["shot"] == "S01_SH01"] == []


def test_watchers_of_another_scene_change_nothing():
    other = _w().Watchers({"SCENE_09": (NOW,)})
    assert pr.check(F["scene"], F["shots"], F["first_reply"], _states(4), watchers=other) == \
        pr.check(F["scene"], F["shots"], F["first_reply"], _states(4))


# --- the take rule's code facts and advice -------------------------------------------------------------------------------------


def _notes(**faces):
    notes = copy.deepcopy(F["takes"])
    for note in notes:
        if note["shot_id"] in faces:
            note["take"]["faces_seen"] = faces[note["shot_id"]]
    return notes


def _direction():
    return {"shots": copy.deepcopy(F["shots"])}


def _facts(notes, watchers=None, **kw):
    extra = {"watchers": watchers} if watchers is not None else {}
    return [(f["shot_id"], f["code"]) for f in editor.code_facts(_direction(), _script(), {"text_policy": {}}, None, notes,
                                                                  **extra, **kw)
            if f["code"] in ("WATCHER_SEEN", "REACTION_UNSEEN")]


def test_the_demo_takes_show_the_watcher_where_the_script_does_not_place_her():
    assert _facts(_notes(), _found()) == [("S01_SH02", "WATCHER_SEEN"), ("S01_SH03", "WATCHER_SEEN")]


def test_without_watchers_the_take_rule_asks_for_the_watcher_s_face():
    assert _facts(_notes()) == []
    assert _facts(_notes(S01_SH02=[])) == [("S01_SH02", "REACTION_UNSEEN")]


def test_a_point_of_view_take_has_no_fact_and_a_placed_reaction_is_still_measured():
    pov = _notes(S01_SH02=[], S01_SH03=[CHILD])
    assert _facts(pov, _found()) == []
    assert _facts(_notes(S01_SH02=[], S01_SH03=[CHILD], S01_SH04=[]), _found()) == [("S01_SH04", "REACTION_UNSEEN")]


def test_a_face_named_twice_is_one_fact_and_shots_without_a_take_are_not_judged():
    notes = _notes(S01_SH02=[NOW, NOW])
    notes = [n for n in notes if n["shot_id"] != "S01_SH03"]
    assert _w().seen(notes, _direction(), _script(), _found()) == [("S01_SH02", NOW)]
    assert _w().seen(notes, _direction(), _script(), None) == [] and _w().seen(notes, None, _script(), _found()) == []


def test_faces_without_leaves_other_scenes_and_unnamed_shots_alone():
    found, beats = _found(), _beats()
    faces = {"S01_SH02": [NOW, CHILD], "S01_SH04": [NOW], "OTHER": [NOW]}
    assert _w().faces_without(faces, "SCENE_01", F["shots"], beats, found) == {
        "S01_SH02": [CHILD], "S01_SH04": [NOW], "OTHER": [NOW]}
    assert faces == {"S01_SH02": [NOW, CHILD], "S01_SH04": [NOW], "OTHER": [NOW]}  # the input is not changed
    assert _w().faces_without(faces, "SCENE_09", F["shots"], beats, found) is faces
    assert _w().faces_without(None, "SCENE_01", F["shots"], beats, found) is None
    assert _w().faces_without(faces, "SCENE_01", F["shots"], beats, None) is faces
    assert _w().faces_without({}, "SCENE_01", F["shots"], beats, found) == {}


def test_the_fact_says_what_to_do_in_words_the_editor_can_act_on():
    facts = [f for f in editor.code_facts(_direction(), _script(), {}, None, _notes(), watchers=_found())
             if f["code"] == "WATCHER_SEEN"]
    assert facts[0]["detail"] == (
        f"{NOW}는 꿈·기억·상상 속 자기의 어린 시절이나 과거 모습을 바깥에서 지켜보는 인물인데 이 샷의 faces_seen에 있다. "
        f"이 샷의 대본에서 {NOW}는 직접 움직이지도(kind가 action인 beat) 소리 내어 말하지도 않는다. "
        f"{NOW}를 faces_seen과 화면에서 빼고 카메라를 {NOW}가 보는 시점에 둔다. "
        "반응은 소리로 전한다(목소리가 허용되지 않으면 말이 아닌 숨소리나 음악).")
    assert all(set(f) == {"shot_id", "code", "detail"} for f in facts)


def test_reactions_unseen_and_the_reading_advice_spare_an_unplaced_watcher():
    pov = _notes(S01_SH02=[], S01_SH03=[CHILD])
    assert reading_core.reactions_unseen(pov, _direction(), _script()) == [("S01_SH02", "B004", NOW)]
    assert reading_core.reactions_unseen(pov, _direction(), _script(), watchers=_found()) == []
    split = reading_core.SplitReply({"status": "ready", "payload": _direction()}, None, pov)
    _r, plain = reading_core.build_reading(split, _direction(), _script())
    _r, spared = reading_core.build_reading(split, _direction(), _script(), watchers=_found())
    assert [a for a in plain if a["code"] == "REACTION_UNSEEN"] and not [a for a in spared if a["code"] == "REACTION_UNSEEN"]


# --- v4 staging: the payload and the presence check, through the real pass ------------------------------------------------------


async def _stage(*, watchers, timelines=DREAM, presence=True, first=None, faces=True):
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append((attempt, copy.deepcopy(payload)))
        if attempt == 1:
            return copy.deepcopy(first or F["first_reply"])
        raise RuntimeError("no repair reply")

    extra = {"watchers": watchers} if watchers is not None else {}
    records = await rc3_staging.stage_scenes(
        script=_script(), direction={"shots": copy.deepcopy(F["shots"])}, assets=[], paragraphs=[], call_pass=call_pass,
        with_time=True, v4=rc3_staging.V4Staging(rooms={}), timelines=timelines, presence=presence,
        faces={n["shot_id"]: list(n["take"]["faces_seen"]) for n in F["takes"]} if faces else None, **extra)
    return records["SCENE_01"], made


@pytest.mark.asyncio
async def test_off_the_demo_scene_is_staged_as_it_was():
    record, made = await _stage(watchers=None)
    found = record["stateValidation"]["repairs"]["presence"]["found"]
    assert [(f["shot"], f["entity"], f["reason"]) for f in found] == [("S01_SH01", NOW, "witness")]
    assert [a for a, _p in made] == [1, 2]
    first = made[0][1]
    assert first["scene"]["timeline"] == {"timeline": "dream", "asOf": None, "note": rc3_staging._TIMELINE_NOTES["dream"]}
    assert {x["shot_id"]: x.get("faces_seen") for x in first["shots"]} == {
        "S01_SH01": [CHILD], "S01_SH02": [NOW], "S01_SH03": [CHILD, NOW], "S01_SH04": [NOW]}


@pytest.mark.asyncio
async def test_with_watchers_the_dreamer_is_not_put_into_sh01_and_no_repair_is_asked():
    record, made = await _stage(watchers=_found())
    presence = record["stateValidation"]["repairs"]["presence"]
    assert presence["status"] == "ok" and presence["found"] == [] and presence["sent"] == 0
    assert [a for a, _p in made] == [1]  # nothing else asked for a repair: no repair call at all
    framed = {x["shot_id"]: [c["entity_id"] for c in x["in_frame"]] for x in sg._scene(record["graph"])["shots"]}
    assert NOW not in framed["S01_SH01"]


@pytest.mark.asyncio
async def test_with_watchers_the_payload_names_them_and_leaves_out_their_unplaced_faces():
    _record, made = await _stage(watchers=_found())
    first = made[0][1]
    timeline = first["scene"]["timeline"]
    assert timeline["timeline"] == "dream" and timeline["asOf"] is None
    assert timeline["watchers"] == [{"entity_id": NOW, "placed_in": ["S01_SH04"]}]
    assert timeline["note"] == rc3_staging._TIMELINE_NOTES["dream"] + " " + NOTE_PLACED
    assert {x["shot_id"]: x.get("faces_seen") for x in first["shots"]} == {
        "S01_SH01": [CHILD], "S01_SH02": None, "S01_SH03": [CHILD], "S01_SH04": [NOW]}


# CD104R-Medium-2 / Low-8: the note, word for word: one sentence group per watcher, naming the rules it overrides for
# them and the shots where the script places them.
NOTE_PLACED = (
    f"{NOW} watches this scene from outside it, as a spectator; the camera is at {NOW}'s point of view. For {NOW} this "
    "note overrides every staging rule that keeps a present character who acts, reacts or witnesses in the frame (In the "
    f"frame, Faces, Witnesses, and never leaving a reaction out): keep {NOW} out of in_frame and performances in every "
    f"shot except S01_SH04, in no zone the camera can see; {NOW}'s reactions there are only heard (breath, a sound, "
    f"music), never shown in that shot, nor in the next one unless this note places {NOW} there. In S01_SH04 the script "
    f"has {NOW} act or speak aloud there: stage {NOW} there as any other character.")
NOTE_NEVER = (
    "C_X watches this scene from outside it, as a spectator; the camera is at C_X's point of view. For C_X this note "
    "overrides every staging rule that keeps a present character who acts, reacts or witnesses in the frame (In the "
    "frame, Faces, Witnesses, and never leaving a reaction out): keep C_X out of in_frame and performances in every shot "
    "of this scene, in no zone the camera can see; C_X's reactions there are only heard (breath, a sound, music), never "
    "shown in that shot, nor in the next one unless this note places C_X there.")


def test_the_staging_note_names_the_rules_it_overrides_and_where_the_watcher_is_placed():
    assert _w().watcher_note(NOW, ("S01_SH04",)) == NOTE_PLACED
    assert _w().watcher_note("C_X", ()) == NOTE_NEVER
    two = _w().watcher_note("C_X", ("S1", "S2"))
    assert "in every shot except S1, S2," in two and two.endswith("In S1, S2 the script has C_X act or speak aloud there: "
                                                                    "stage C_X there as any other character.")


@pytest.mark.asyncio
async def test_two_watchers_are_named_in_script_order():
    scene = _scene(_beat("B1", "action", "C_SORA_CHILD", CHILD), _beat("B2", "reaction", "C_SORA_PRESENT"),
                   _beat("B3", "reaction", NOW))
    found = _w().find(_script(scene), DREAM)
    beats = {b["beat_id"]: b for b in scene["beats"]}
    shots = [{"shot_id": "X1", "primary_beat_ids": ["B1", "B2"]}, {"shot_id": "X2", "primary_beat_ids": ["B3"]}]
    placements = found.placed_in("SCENE_01", beats, shots)
    assert placements == (("C_SORA_PRESENT", ()), (NOW, ()))
    info = _w().staging_timeline({"timeline": "dream", "asOf": None, "note": "N."}, placements)
    assert info == {"timeline": "dream", "asOf": None,
                    "note": "N. " + _w().watcher_note("C_SORA_PRESENT", ()) + " " + _w().watcher_note(NOW, ()),
                    "watchers": [{"entity_id": "C_SORA_PRESENT", "placed_in": []}, {"entity_id": NOW, "placed_in": []}]}
    assert _w().staging_timeline({"timeline": "dream", "note": None}, (("C_X", ()),))["note"] == NOTE_NEVER
    same = {"timeline": "dream", "asOf": None, "note": "N."}
    assert _w().staging_timeline(same, ()) is same


@pytest.mark.asyncio
async def test_watchers_without_timelines_change_nothing():
    plain, made_plain = await _stage(watchers=None, timelines=None)
    given, made_given = await _stage(watchers=_found(), timelines=None)
    assert made_given == made_plain
    assert given["stateValidation"]["repairs"] == plain["stateValidation"]["repairs"]


@pytest.mark.asyncio
async def test_a_scene_with_no_watchers_gets_exactly_the_payload_it_got_before():
    _r, made_plain = await _stage(watchers=None)
    _r, made_empty = await _stage(watchers=_w().Watchers({}))
    _r, made_other = await _stage(watchers=_w().Watchers({"SCENE_09": (NOW,)}))
    assert made_empty == made_plain and made_other == made_plain


@pytest.mark.asyncio
async def test_off_the_v4_path_no_faces_are_sent_even_with_watchers():
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append(copy.deepcopy(payload))
        raise RuntimeError("stop after the first request")

    await rc3_staging.stage_scenes(
        script=_script(), direction={"shots": copy.deepcopy(F["shots"])}, assets=[], paragraphs=[], call_pass=call_pass,
        timelines=DREAM, watchers=_found(), faces={n["shot_id"]: list(n["take"]["faces_seen"]) for n in F["takes"]})
    assert made and not any("faces_seen" in x for x in made[0]["shots"])
    assert made[0]["scene"]["timeline"]["watchers"] == [{"entity_id": NOW, "placed_in": ["S01_SH04"]}]


@pytest.mark.asyncio
async def test_without_faces_the_payload_still_names_the_watchers():
    _r, made = await _stage(watchers=_found(), faces=False)
    first = made[0][1]
    assert first["scene"]["timeline"]["watchers"] == [{"entity_id": NOW, "placed_in": ["S01_SH04"]}]
    assert not any("faces_seen" in x for x in first["shots"])


@pytest.mark.asyncio
async def test_a_repair_is_judged_with_the_same_watchers():
    """An engine violation asks for a repair (the boy's disappearance cites no paragraph of the scene once B007's are
    gone); the repair's own presence check is given the same watchers, and the dreamer is asked for in neither."""
    calls = []
    real = pr.check

    def check(*args, **kwargs):
        calls.append(kwargs.get("watchers"))
        return real(*args, **kwargs)

    scene = copy.deepcopy(F["scene"])
    next(b for b in scene["beats"] if b["beat_id"] == "B007")["source_refs"] = []
    found = _found()
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append((attempt, copy.deepcopy(payload)))
        return copy.deepcopy(F["first_reply"])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rc3_staging.rc3_presence, "check", check)
        records = await rc3_staging.stage_scenes(
            script=_script(scene), direction={"shots": copy.deepcopy(F["shots"])}, assets=[], paragraphs=[],
            call_pass=call_pass, with_time=True, v4=rc3_staging.V4Staging(rooms={}), timelines=DREAM, presence=True,
            watchers=found)
    assert [a for a, _p in made] == [1, 2] and len(calls) == 2 and all(c is found for c in calls)
    assert [v["code"] for v in made[1][1]["violations"]] == ["CHANGE_WITHOUT_SOURCE"]
    assert records["SCENE_01"]["stateValidation"]["repairs"]["presence"]["found"] == []


# --- the direction job ---------------------------------------------------------------------------------------------------------


class _Seen:
    def __init__(self):
        self.calls = []


@pytest.mark.asyncio
@pytest.mark.parametrize("gates", [TIMELINE_GATES, ()])
async def test_the_job_finds_the_watchers_once_with_the_timelines_on_and_passes_them_to_staging(env, monkeypatch, gates):  # noqa: F811
    seen = _Seen()
    sentinel = _w().Watchers({"S02_MEETING": (s.HOST,)}, frozenset({"B7"}))

    def find(script, timelines, thoughts=frozenset()):
        seen.calls.append((script, timelines, thoughts))
        return sentinel

    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=gates)
    env.runs.run["voiceoverRepairs"] = [{"beatId": "B7", "from": "voiceover", "to": "spoken"}]
    env.runs.run["sceneTimelineOverrides"] = {"S03_WARNING": "dream"}  # the PD's own timeline is the one used
    monkeypatch.setattr(handler.rc3_watchers, "find", find)
    assert (await job.run())["status"] == "completed"
    if gates:
        assert len(seen.calls) == 1
        script, timelines, thoughts = seen.calls[0]
        assert script == env.runs.run["script"] and thoughts == frozenset({"B7"})
        assert {k: v["timeline"] for k, v in timelines.items()} == {"S02_MEETING": "main", "S03_WARNING": "dream"}
        assert job.stage_kwargs[0]["watchers"] is sentinel
    else:
        assert seen.calls == [] and "watchers" not in job.stage_kwargs[0]


@pytest.mark.asyncio
async def test_the_watchers_are_found_before_the_paid_direction_call(env, monkeypatch):  # noqa: F811
    """CD104R-Low-6: found from the script before 03 is paid for."""
    order = []
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=TIMELINE_GATES)
    faked = handler.call_stage

    async def call_stage(recorder, **kwargs):
        order.append(kwargs["stage"])
        return await faked(recorder, **kwargs)

    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(handler.rc3_watchers, "find",
                        lambda script, timelines, thoughts=frozenset(): order.append("find") or _w().Watchers({}))
    assert (await job.run())["status"] == "completed"
    assert order[:2] == ["find", "rc3_direction"]


@pytest.mark.asyncio
async def test_a_failed_watcher_lookup_is_logged_and_never_fails_the_job(env, monkeypatch, caplog):  # noqa: F811
    """CD104R-Low-6: an error in the lookup is no watchers, with a warning naming the job only."""
    def boom(script, timelines, thoughts=frozenset()):
        raise ValueError("an unexpected script shape")

    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=TIMELINE_GATES)
    monkeypatch.setattr(handler.rc3_watchers, "find", boom)
    with caplog.at_level(logging.WARNING, logger=handler.logger.name):
        assert (await job.run())["status"] == "completed"
    assert "watchers" not in job.stage_kwargs[0]
    warned = [r for r in caplog.records if "watchers" in r.getMessage()]
    assert [r.getMessage() for r in warned] == [
        "[RC3-DIRECTION] dir-1: the watchers of the dream, memory and vision scenes could not be found; directed and "
        "staged without them"]
    assert warned[0].exc_info and warned[0].exc_info[0] is ValueError  # the traceback is logged


@pytest.mark.asyncio
async def test_the_job_gives_the_editor_and_the_reading_the_watchers(env, monkeypatch):  # noqa: F811
    from tests.test_rc3_direction_editor import _edited
    from tests.test_rc3_direction_handler import _process
    from tests.test_rc3_direction_reading import _fixture_extended

    sentinel = _w().Watchers({"SC1": ("P2",)})  # P2's face is in the take of SH1, where P2 says nothing
    for name in TIMELINE_GATES:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.rc3_watchers, "find", lambda script, timelines, thoughts=frozenset(): sentinel)
    facts_kwargs, reading_kwargs = [], []
    real_facts, real_reading = editor.code_facts, reading_core.build_reading

    def code_facts(*args, **kwargs):
        facts_kwargs.append(kwargs.get("watchers"))
        return real_facts(*args, **kwargs)

    def build_reading(*args, **kwargs):
        reading_kwargs.append(kwargs.get("watchers"))
        return real_reading(*args, **kwargs)

    monkeypatch.setattr(handler.rc3_direction_editor, "code_facts", code_facts)
    monkeypatch.setattr(handler.rc3_direction_reading, "build_reading", build_reading)
    env.runs.doc.update({"directionEditor": editor.EDITOR_VERSION, "directionReading": READING_VERSION})
    await _process(env, [_fixture_extended(), _edited(takes=True)])
    assert facts_kwargs == [sentinel, sentinel] and reading_kwargs and all(r is sentinel for r in reading_kwargs)
    assert ("S01_SH01", "WATCHER_SEEN") in [(f["shot_id"], f["code"]) for f in env.runs.doc["editorPass"]["facts"]]


@pytest.mark.asyncio
async def test_with_the_timelines_off_the_editor_and_the_reading_get_no_watchers(env, monkeypatch):  # noqa: F811
    from tests.test_rc3_direction_editor import _edited
    from tests.test_rc3_direction_handler import _process
    from tests.test_rc3_direction_reading import _fixture_extended

    for name in TIMELINE_GATES:
        monkeypatch.setattr(handler.settings, name, False)
    facts_kwargs, reading_kwargs = [], []
    real_facts, real_reading = editor.code_facts, reading_core.build_reading
    monkeypatch.setattr(handler.rc3_direction_editor, "code_facts",
                        lambda *a, **k: facts_kwargs.append(k) or real_facts(*a, **k))
    monkeypatch.setattr(handler.rc3_direction_reading, "build_reading",
                        lambda *a, **k: reading_kwargs.append(k) or real_reading(*a, **k))
    env.runs.doc.update({"directionEditor": editor.EDITOR_VERSION, "directionReading": READING_VERSION})
    await _process(env, [_fixture_extended(), _edited(takes=True)])
    assert facts_kwargs and all("watchers" not in k for k in facts_kwargs)  # off: no new argument at all
    assert reading_kwargs and all("watchers" not in k for k in reading_kwargs)


# --- the prompt rules -------------------------------------------------------------------------------------------------------------


WATCHER_RULE = (
    "- 꿈·기억·상상 속에서 자기의 어린 시절이나 과거 모습을 바깥에서 관객처럼 지켜보기만 하는 사람은 그 장면의 화면에 그리지 않는다. "
    "카메라가 그 사람의 시점에 서서 그 사람이 보는 것을 보여주고, 그 사람의 생각과 반응은 소리로 전한다(목소리가 허용되지 않으면 말이 "
    "아닌 숨소리나 음악). 그 사람은 그 샷의 beat가 그 사람의 행동(kind가 action)이거나 그 사람이 그 장면의 누군가에게 소리 내어 하는 "
    "말일 때만 그 샷에 그린다. 속마음이나 해설 한 줄은 그 사람을 그릴 이유가 아니다. 꿈이나 기억 속에서 지켜보는 대신 그 장면에 "
    "참여해 움직이는 사람과 그 사람의 어린 시절·과거 모습은 장면 속 인물이므로 그대로 그린다.")


def test_the_craft_rule_is_for_a_spectator_of_their_own_younger_self_and_placed_per_shot():
    """CD104R-Medium-3, Medium-1, Low-1: word for word, under 연기, right after the listener's rule."""
    lines = RC3_DIRECTION_CRAFT_RULES.splitlines()
    assert WATCHER_RULE in lines
    assert lines[lines.index(WATCHER_RULE) - 1].startswith("- 듣거나 지켜보는 인물의 반응은")
    assert "꿈꾸는 사람" not in RC3_DIRECTION_CRAFT_RULES and "떠올리는 사람" not in RC3_DIRECTION_CRAFT_RULES


def test_the_general_voice_over_line_is_the_base_s_word_for_word():
    """CD104R-Medium-4: normal scenes read the line they read before; only the watcher rule was added."""
    assert [x for x in RC3_DIRECTION_CRAFT_RULES.splitlines() if "allow_voiceover" in x] == [BASE_VOICEOVER_LINE]
    assert "생각하는 사람" not in RC3_DIRECTION_CRAFT_RULES


def test_the_take_rule_spares_the_watcher_s_face_and_the_reading_block_stays_short():
    assert RC3_TAKE_RULES.endswith(
        "대본에서 kind가 reaction인 beat의 인물은 그 beat가 있는 샷의 faces_seen에 있어야 한다. 꿈·기억·상상 속 자기의 어린 시절이나 "
        "과거 모습을 바깥에서 지켜보는 사람은 예외다: 그 샷의 beat가 그 사람의 행동(action)이거나 소리 내어 하는 말이 아니면 "
        "faces_seen에 넣지 않는다. faces_seen에 없는 인물의 연기는 몸(어깨, 손, 걸음)이나 목소리로만 쓴다. path는 주어진 영어 값 중 "
        "하나를 그대로 쓴다.")
    assert RC3_TAKE_RULES in RC3_DIRECTION_READING_RULES
    assert len(RC3_DIRECTION_READING_RULES) < 900


def test_the_three_templates_that_carry_the_rules_are_bumped():
    assert templates.ACTIVE_RC3_DIRECTION_READING_PROMPT.version == "v5"
    assert templates.ACTIVE_RC3_DIRECTION_EDITOR_PROMPT.version == "v3"
    assert templates.ACTIVE_RC3_DIRECTION_EDITOR_TAKES_PROMPT.version == "v3"
    assert WATCHER_RULE in templates.ACTIVE_RC3_DIRECTION_EDITOR_TAKES_PROMPT.render()





# --- only the eyes of the dream (owner, 2026-12-20): nowhere drawn, only their own hand ---------------------------------


def _eyes(scene):
    return _w().find(_script(scene), DREAM, frozenset(), eyes=True)


def test_a_watcher_nobody_touches_or_answers_is_nowhere_drawn_not_even_where_she_reaches():
    scene, shots = _reach_out()
    found, beats = _eyes(scene), {b["beat_id"]: b for b in scene["beats"]}
    assert all(found.away("SCENE_01", beats, x) == {NOW} for x in shots)
    assert found.placed_in("SCENE_01", beats, shots) == ((NOW, ()),)
    assert found.acts_in("SCENE_01", beats, shots, NOW) == ("S01_SH04",)
    note = _w().eyes_note(NOW, ("S01_SH04",))
    assert "hand and forearm" in note and "S01_SH04" in note and "not in in_frame" in note
    assert _w().eyes_note(NOW, ()) == _w().watcher_note(NOW, ())
    told = _w().staging_timeline({"timeline": "dream"}, found.placed_in("SCENE_01", beats, shots), {NOW: ("S01_SH04",)})
    assert note in str(told)
    assert _w().find(_script(scene), DREAM).eyes == frozenset()  # off: the per-shot rule, as before


@pytest.mark.parametrize("more", [
    [_beat("B020", "action", NOW, CHILD)],  # somebody in the dream does something with her
    [_beat("B020", "dialogue", NOW), _beat("B021", "dialogue", CHILD)],  # ... or answers her
])
def test_a_watcher_who_takes_part_is_placed_as_before(more):
    scene = copy.deepcopy(F["scene"])
    scene["beats"] += more
    assert _eyes(scene).eyes == frozenset()


def test_a_call_nobody_answers_is_no_part_in_it():
    scene = copy.deepcopy(F["scene"])
    scene["beats"] += [_beat("B020", "dialogue", NOW), _beat("B021", "action", CHILD)]
    assert _eyes(scene).eyes == {("SCENE_01", NOW)}


@pytest.mark.parametrize("english,said", [(False, "카메라를"), (True, "the camera is their eyes")])
def test_the_editor_is_told_to_take_her_out_everywhere(english, said):
    facts = [f for f in editor.code_facts(_direction(), _script(), {}, None, _notes(), watchers=_eyes(F["scene"]),
                                          **({"english": True} if english else {})) if f["code"] == "WATCHER_SEEN"]
    assert facts and all(said in f["detail"] and NOW in f["detail"] for f in facts)
    assert editor.shows_a_watcher([], facts) and not editor.shows_a_watcher(facts, facts) and not editor.shows_a_watcher(facts, [])


def test_the_story_review_is_told_who_is_rightly_out_of_sight():
    from app.prompts.rc4_story_reasoning import ACTIVE_RC4_STORY_REASONING_PROMPT as base, WATCHER_RULES, with_watchers

    scene, shots = _reach_out()
    told = _w().for_review({"shots": shots}, _script(scene), _eyes(scene))
    assert told == [{"scene_id": "SCENE_01", "person": NOW, "off_screen_in": [x["shot_id"] for x in shots]}]
    assert _w().for_review({"shots": shots}, _script(scene), None) == []
    made = with_watchers(base)
    assert made.render() == base.render() + "\n\n" + WATCHER_RULES and made.content_hash != base.content_hash
    assert with_watchers(base) is made
