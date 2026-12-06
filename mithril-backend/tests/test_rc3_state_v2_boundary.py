"""PV12b-F1 / F2 / F3: ``rc3_state_v2.boundary_state``, what a scene inherits across a scene boundary on the Step 3
planning path (``V4Staging.boundary``), and the engine's reading of what it leaves (``elsewhere``, ``knownHere``).

- F1: at a place change, a prop no one holds (with what is inside it) stays at the place left (``elsewhere[from]``);
  on a return the place's props are known again (``knownHere``): listed in ``initial_state``, never demanded.
- F2: a person staged under another of their script IDs (PV12-F2's same-person map) takes the old ID's presence and
  held items; the old ID is no longer present.
- F3: at a place change, a held prop that is not one of the script's items (acting colour such as a dishcloth) is put
  down off-screen at the place left, unless a script item is inside it. Script items are never released.
Nothing changes when none applies. Hand-written states; offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import char, graph, shot

A, B, C = "C_HOST_SIGHTED", "C_HOST_BLIND", "C_GUEST"
PEOPLE = {A: "chr_host#age:adult", B: "chr_host#age:adult"}
HOME, FOREST = "L_HOME", "L_FOREST"
SWORD, RING, CLOTH, TABLE, BOWL, BAG, LETTER = "I_SWORD", "I_RING", "cloth", "table", "bowl", "bag", "I_LETTER"
ITEMS = [LETTER, RING, SWORD]
INJURED = {"text": "injured", "kind": "physical", "source": {"shot": "S02_SH1", "source_refs": ["P0010"]}}


def person(**over):
    base = {"name": "", "present": True, "zone": "z_door", "posture": "standing", "movement": "stationary",
            "facing": "", "interaction": None, "outfit": "", "outfitChanged": False, "conditions": [],
            "appearance": None}
    return {**base, **over}


def prop(**over):
    base = {"description": "", "holder": None, "carry": None, "contained_in": None, "zone": "z_bed", "condition": ""}
    return {**base, **over}


def state(characters, props, **extra):
    return {"characters": copy.deepcopy(characters), "props": copy.deepcopy(props), "openings": {},
            "place": {"condition": ""}, "prov": {}, **copy.deepcopy(extra)}


def kitchen():
    """The kitchen's exit: A holds acting colour (cloth) and a script item (ring); C holds the sword; a table, and a
    bowl on it, are loose."""
    return state({A: person(outfit="apron", conditions=[INJURED]), C: person(present=False)},
                 {CLOTH: prop(description="a damp cloth", holder=A, carry="hand", zone=None),
                  RING: prop(description="a silver ring", holder=A, carry="worn", zone=None),
                  SWORD: prop(description="a sword", holder=C, carry="hand", zone=None),
                  TABLE: prop(description="a wooden table"),
                  BOWL: prop(description="a bowl", contained_in=TABLE, zone=None)})


def cross(st, frm=HOME, to=FOREST, cast=(A,), items=ITEMS, people=None):
    return v2.boundary_state(st, {"from": frm, "to": to, "cast": list(cast), "items": list(items)}, people)


EMPTY = {"left": [], "released": [], "renamed": {}, "known": []}


# --- F1 / F3: a place change ----------------------------------------------------------------------------------------


def test_at_a_place_change_loose_props_and_incidental_held_props_stay_at_the_place_left():
    before = kitchen()
    out, report = cross(before)
    assert sorted(out["props"]) == [RING, SWORD]  # held script items travel with their holders
    assert out["props"][RING] == before["props"][RING] and out["props"][SWORD] == before["props"][SWORD]
    assert out["elsewhere"] == {HOME: {
        CLOTH: prop(description="a damp cloth", holder=None, carry=None, zone=None),  # put down off-screen
        TABLE: prop(description="a wooden table"), BOWL: prop(description="a bowl", contained_in=TABLE, zone=None)}}
    assert "knownHere" not in out
    assert report == {"left": [BOWL, CLOTH, TABLE], "released": [CLOTH], "renamed": {}, "known": []}
    assert out["characters"] == before["characters"]
    assert before == kitchen()  # the input is never changed


def test_a_script_item_held_by_someone_absent_travels_with_them():
    out, _ = cross(kitchen())
    assert out["props"][SWORD]["holder"] == C and out["characters"][C]["present"] is False


def test_an_incidental_container_holding_a_script_item_travels_with_its_contents():
    st = state({A: person()}, {BAG: prop(holder=A, carry="worn", zone=None),
                               LETTER: prop(contained_in=BAG, zone=None), CLOTH: prop(contained_in=BAG, zone=None)})
    out, report = cross(st)
    assert out["props"] == st["props"] and report == EMPTY and "elsewhere" not in out


def test_an_incidental_container_without_script_items_is_released_with_what_is_inside():
    st = state({A: person()}, {BAG: prop(holder=A, carry="worn", zone=None), CLOTH: prop(contained_in=BAG, zone=None)})
    out, report = cross(st)
    assert out["props"] == {}
    assert out["elsewhere"][HOME] == {BAG: prop(holder=None, carry=None, zone=None),
                                      CLOTH: prop(contained_in=BAG, zone=None)}
    assert report["released"] == [BAG] and report["left"] == [BAG, CLOTH]


def test_a_prop_inside_a_held_prop_travels_with_it():
    st = state({A: person()}, {RING: prop(holder=A, carry="hand", zone=None),
                               CLOTH: prop(contained_in=RING, zone=None)})
    out, report = cross(st)
    assert out["props"] == st["props"] and report == EMPTY


def test_without_script_items_no_held_prop_is_released():
    out, report = cross(kitchen(), items=())
    assert sorted(out["props"]) == sorted([CLOTH, RING, SWORD]) and out["props"][CLOTH]["holder"] == A
    assert report["released"] == [] and report["left"] == [BOWL, TABLE]


def test_a_script_item_held_in_the_kitchen_is_never_released():
    st = state({A: person()}, {SWORD: prop(holder=A, carry="hand", zone=None)})
    out, report = cross(st)
    assert out == st and report == EMPTY


@pytest.mark.parametrize("frm, to", [(HOME, HOME), (None, FOREST), (HOME, None), ("", FOREST), (HOME, ""),
                                     (None, None), (1, FOREST)],
                         ids=["same", "from_none", "to_none", "from_empty", "to_empty", "both_none", "from_int"])
def test_no_place_change_or_an_unknown_place_moves_nothing(frm, to):
    before = kitchen()
    out, report = cross(before, frm, to)
    assert out == before and report == EMPTY


def test_a_return_knows_the_places_props_again():
    out, _ = cross(kitchen())
    back, report = cross(out, FOREST, HOME)
    assert back["knownHere"] == out["elsewhere"][HOME]
    assert "elsewhere" not in back  # the forest left nothing
    assert sorted(back["props"]) == [RING, SWORD]
    assert report == {"left": [], "released": [], "renamed": {}, "known": [BOWL, CLOTH, TABLE]}


def test_leaving_again_puts_the_unstaged_known_props_back_with_the_places_own():
    st = state({A: person()}, {"stone": prop()}, knownHere={TABLE: prop()}, elsewhere={FOREST: {"log": prop()}})
    out, report = cross(st, HOME, FOREST)
    assert out["elsewhere"] == {HOME: {TABLE: prop(), "stone": prop()}}
    assert out["knownHere"] == {"log": prop()}
    assert out["props"] == {}
    assert report == {"left": ["stone", TABLE], "released": [], "renamed": {}, "known": ["log"]}


def test_a_remembered_place_keeps_what_it_held_when_left_again():
    st = state({A: person()}, {"stone": prop()}, elsewhere={HOME: {TABLE: prop()}, "L_SEA": {"shell": prop()}})
    out, _ = cross(st, FOREST, "L_SEA")
    assert out["elsewhere"] == {HOME: {TABLE: prop()}, FOREST: {"stone": prop()}}
    assert out["knownHere"] == {"shell": prop()}


def test_a_known_prop_that_travelled_in_is_not_known_twice():
    st = state({A: person()}, {SWORD: prop(holder=A, carry="hand", zone=None)},
               elsewhere={HOME: {SWORD: prop(), TABLE: prop()}})
    out, report = cross(st, FOREST, HOME)
    assert out["knownHere"] == {TABLE: prop()} and report["known"] == [TABLE]
    assert out["props"] == st["props"]


# --- F2: the same person under another ID ------------------------------------------------------------------------------


def test_a_person_staged_under_another_id_takes_the_old_ids_presence_and_held_items():
    st = state({A: person(outfit="apron", conditions=[INJURED])},
               {RING: prop(holder=A, carry="worn", zone=None), TABLE: prop()})
    out, report = cross(st, HOME, HOME, cast=[B], people=PEOPLE)
    assert out["characters"][B] == st["characters"][A]  # the same person's last verified entry
    assert out["characters"][A] == {**st["characters"][A], "present": False}  # its conditions stay (F2/F2b)
    assert out["props"] == {RING: prop(holder=B, carry="worn", zone=None), TABLE: prop()}
    assert report == {**EMPTY, "renamed": {A: B}}


def test_an_existing_absent_id_keeps_its_own_entry_and_takes_the_old_ids_place():
    st = state({A: person(zone="z_door", posture="sitting", facing="obj_door", movement="walking",
                          interaction={"with": C}),
                B: person(present=False, zone=None, posture="lying", outfit="gown", conditions=[INJURED])},
               {RING: prop(holder=A, carry="worn", zone=None)})
    out, report = cross(st, HOME, HOME, cast=[B], people=PEOPLE)
    assert out["characters"][B] == {**st["characters"][B], "present": True, "zone": "z_door", "posture": "sitting",
                                    "facing": "obj_door", "movement": "walking", "interaction": {"with": C}}
    assert out["characters"][A]["present"] is False
    assert out["props"][RING]["holder"] == B and report["renamed"] == {A: B}


def test_held_items_move_to_the_new_id_before_the_place_rules():
    out, report = cross(kitchen(), cast=[B, C], people=PEOPLE)
    assert out["props"][RING]["holder"] == B and CLOTH not in out["props"]
    assert report["renamed"] == {A: B} and report["released"] == [CLOTH]
    assert out["elsewhere"][HOME][CLOTH]["holder"] is None


@pytest.mark.parametrize("case", ["both_in_cast", "new_present", "old_absent", "two_old_present", "not_in_map",
                                  "no_map", "other_person"])
def test_nothing_moves_when_the_person_is_ambiguous_or_unknown(case):
    third = "C_HOST_OLD"
    people = dict(PEOPLE)
    chars = {A: person(), B: person(present=False)}
    cast = [B]
    if case == "both_in_cast":
        cast = [A, B]
    elif case == "new_present":
        chars[B] = person()
    elif case == "old_absent":
        chars[A] = person(present=False)
    elif case == "two_old_present":
        people[third] = PEOPLE[A]
        chars[third] = person()
    elif case == "not_in_map":
        people = {C: "chr_c", "C_X": "chr_c"}
    elif case == "no_map":
        people = None
    elif case == "other_person":
        people = {A: "chr_host#age:adult", B: "chr_host#age:old"}
    st = state(chars, {RING: prop(holder=A, carry="worn", zone=None)})
    out, report = cross(st, HOME, HOME, cast=cast, people=people)
    assert out == st and report == EMPTY


def test_a_cast_entry_that_is_not_an_id_is_ignored():
    st = state({A: person()}, {})
    mark = {"from": HOME, "to": HOME, "cast": [None, 3, {"x": 1}, B], "items": []}
    out, report = v2.boundary_state(st, mark, PEOPLE)
    assert report["renamed"] == {A: B}


def test_an_items_entry_that_is_not_an_id_is_ignored():
    out, report = cross(kitchen(), items=[*ITEMS, None, 3, {"x": 1}])
    assert (out, report) == cross(kitchen())


@pytest.mark.parametrize("bad", [None, {}, {"characters": {}}, {"characters": {}, "props": {}, "openings": {}}],
                         ids=["none", "empty", "chars_only", "no_prov"])
def test_a_state_that_is_not_v2_is_returned_as_it_is(bad):
    out, report = cross(copy.deepcopy(bad), cast=[B], people=PEOPLE)
    assert out == bad and report == EMPTY


def test_the_report_lists_renamed_ids_sorted():
    people = {**PEOPLE, C: "chr_g", "C_GUEST_OLD": "chr_g"}
    st = state({A: person(), "C_GUEST_OLD": person()}, {})
    _, report = cross(st, HOME, HOME, cast=[C, B], people=people)
    assert list(report["renamed"]) == sorted(report["renamed"]) == ["C_GUEST_OLD", A]


# --- the request: initial_state lists what a place is known to hold ----------------------------------------------------


@pytest.mark.parametrize("release", ["none", "positions"])
def test_initial_state_lists_the_known_props_last_by_id_and_description(release):
    st = state({A: person()}, {SWORD: prop(holder=A, carry="hand", zone=None, description="a sword")},
               knownHere={TABLE: prop(description="a wooden table"), BOWL: prop(contained_in=TABLE, description=" ")},
               elsewhere={FOREST: {"log": prop(description="a log")}})
    plain = state({A: person()}, {SWORD: prop(holder=A, carry="hand", zone=None, description="a sword")})
    got = v2.initial_state_v2(st, release, None)
    want = v2.initial_state_v2(plain, release, None)
    assert got["characters"] == want["characters"]
    assert got["objects"] == [*want["objects"], {"object_id": BOWL}, {"object_id": TABLE,
                                                                       "description": "a wooden table"}]


def test_initial_state_without_the_keys_is_todays():
    st = kitchen()
    assert v2.initial_state_v2(st, "positions", None) == v2.initial_state_v2(
        {k: v for k, v in st.items() if k not in ("knownHere", "elsewhere")}, "positions", None)


# --- the engine reads what was left ------------------------------------------------------------------------------------

ROOM = s.room()


def _scene(reply, release):
    return {"sceneId": "S03", "graph": reply, "room": ROOM, "beats": None, "release": release,
            "decisionContinuous": release == "none"}


def _reply(props, chars=None):
    return graph("S03", chars or [char(A, "z_door")], [shot("S03_SH1", kind="scene_change")], props=props)


def _known_state():
    return state({A: person(present=True, zone="z_door")}, {RING: prop(holder=A, carry="worn", zone=None)},
                 knownHere={TABLE: prop(description="a wooden table", zone="z_bed"),
                            BOWL: prop(description="a bowl", zone="z_bed")},
                 elsewhere={FOREST: {"log": prop(description="a log", zone=None)}})


def _ring():
    return {"prop_id": RING, "description": "", "holder": A, "carry": "worn", "zone": None, "condition": ""}


@pytest.mark.parametrize("release", ["none", "positions"])
def test_a_known_prop_left_out_is_not_a_departure_and_stays_known(release):
    result = v2.evaluate_scene(_scene(_reply([_ring()]), release), _known_state())
    assert [f["rule"] for f in result["findings"]] == []
    assert result["effectiveExit"]["knownHere"] == _known_state()["knownHere"]
    assert result["effectiveExit"]["elsewhere"] == _known_state()["elsewhere"]
    assert result["reader"]["entry"]["knownHere"] == _known_state()["knownHere"]


@pytest.mark.parametrize("release", ["none", "positions"])
def test_a_known_prop_staged_again_is_an_ordinary_prop_and_not_new(release):
    table = {"prop_id": TABLE, "description": "a wooden table", "holder": None, "zone": "z_bed", "condition": ""}
    result = v2.evaluate_scene(_scene(_reply([_ring(), table]), release), _known_state())
    assert [f["rule"] for f in result["findings"]] == []
    assert TABLE in result["effectiveExit"]["props"]
    assert result["effectiveExit"]["knownHere"] == {BOWL: _known_state()["knownHere"][BOWL]}


def test_a_prop_that_is_neither_inherited_nor_known_is_still_new_at_release_none():
    stone = {"prop_id": "stone", "description": "", "holder": None, "zone": "z_bed", "condition": ""}
    result = v2.evaluate_scene(_scene(_reply([_ring(), stone]), "none"), _known_state())
    assert [f["rule"] for f in result["findings"]] == ["NEW_PROP_IN_CONTINUOUS_ENTRY"]


def test_when_every_known_prop_is_staged_the_key_is_gone():
    props = [_ring(), *({"prop_id": p, "description": "", "holder": None, "zone": "z_bed", "condition": ""}
                        for p in (TABLE, BOWL))]
    result = v2.evaluate_scene(_scene(_reply(props), "positions"), _known_state())
    assert "knownHere" not in result["effectiveExit"]


@pytest.mark.parametrize("release", ["none", "positions"])
def test_a_script_item_that_vanishes_from_its_holder_is_still_found_after_a_crossing(release):
    crossed, _ = cross(kitchen())
    result = v2.evaluate_scene(_scene(_reply([]), release), crossed)
    found = sorted((f["rule"], f["entity"]) for f in result["findings"] if f.get("entity") in (RING, SWORD))
    assert found == [("CT25", RING), ("CT25", SWORD), ("ENTRY_DEPARTURE", RING), ("ENTRY_DEPARTURE", SWORD)]


def test_without_the_keys_the_exit_has_none():
    st = state({A: person()}, {RING: prop(holder=A, carry="worn", zone=None)})
    result = v2.evaluate_scene(_scene(_reply([_ring()]), "positions"), st)
    assert "knownHere" not in result["effectiveExit"] and "elsewhere" not in result["effectiveExit"]


def test_the_keys_end_at_a_released_start():
    result = v2.evaluate_scene({**_scene(_reply([_ring()]), "all")}, _known_state())
    assert "knownHere" not in result["effectiveExit"] and "elsewhere" not in result["effectiveExit"]


# --- CD-99 M-1: an existing ID of the person keeps every condition the old ID held ------------------------------------


def _part(text, kind="physical", **source):
    return {"text": text, "kind": kind, **({"source": source} if source else {})}


def test_an_existing_id_gains_the_old_ids_conditions_with_their_sources_once():
    own = _part("Injured ", shot="S01_SH9", source_refs=["P0001"])  # the same part by _part_key: its own is kept
    st = state({A: person(conditions=[INJURED, _part("scar", "permanent"), _part("scar", "permanent")]),
                B: person(present=False, conditions=[own])}, {})
    out, _ = cross(st, HOME, HOME, cast=[B], people=PEOPLE)
    assert out["characters"][B]["conditions"] == [own, _part("scar", "permanent")]
    assert out["characters"][A]["conditions"] == st["characters"][A]["conditions"]  # the old ID keeps its own


def _probe(b_conditions, release="none"):
    """The review's probe: A present and injured, B known but absent; the scene stages B (same place)."""
    st = state({A: person(conditions=[INJURED]), B: person(present=False)}, {})
    crossed, report = cross(st, HOME, HOME, cast=[B], people=PEOPLE)
    assert report["renamed"] == {A: B}
    reply = _reply([], chars=[char(B, "z_door", conditions=b_conditions)])
    return v2.evaluate_scene(_scene(reply, release), crossed, people=PEOPLE)


@pytest.mark.parametrize("release", ["none", "positions"])
def test_the_new_id_dropping_the_old_ids_injury_is_a_departure_and_the_injury_stays(release):
    result = _probe([], release)
    assert [(f["rule"], f["entity"], f["attribute"]) for f in result["findings"]] == [
        ("ENTRY_DEPARTURE", B, "condition")]
    assert [p["text"] for p in result["effectiveExit"]["characters"][B]["conditions"]] == ["injured"]
    assert result["effectiveExit"]["characters"][B]["present"] is True


def test_the_new_id_keeping_the_injury_is_clean():
    result = _probe([{"text": "injured", "kind": "physical", "until": None}])
    assert result["findings"] == []
    assert result["effectiveExit"]["characters"][B]["conditions"] == [INJURED]


def test_back_and_forth_sighted_blind_sighted_never_loses_the_injury():
    """A (sighted) is injured; S2 stages B (blind) at release positions; S3 stages A again at release none."""
    s1 = state({A: person(conditions=[INJURED])}, {})
    s2_in, _ = cross(s1, HOME, HOME, cast=[B], people=PEOPLE)
    s2 = v2.evaluate_scene(_scene(_reply([], chars=[
        char(B, "z_door", conditions=[{"text": "injured", "kind": "physical", "until": None},
                                      {"text": "dazed", "kind": "temporary", "until": "action"}]),
        char(A, None, present=False, conditions=[{"text": "injured", "kind": "physical", "until": None}])]),
        "positions"), s2_in, people=PEOPLE)
    assert s2["findings"] == []
    s3_in, report = cross(s2["effectiveExit"], HOME, HOME, cast=[A], people=PEOPLE)
    assert report["renamed"] == {B: A}
    assert [p["text"] for p in s3_in["characters"][A]["conditions"]] == ["injured", "dazed"]
    dropped = v2.evaluate_scene(_scene(_reply([], chars=[char(A, "z_door")]), "none"), s3_in, people=PEOPLE)
    assert ("ENTRY_DEPARTURE", A, "integrity") in [(f["rule"], f["entity"], f["level"]) for f in dropped["findings"]]
    assert "injured" in [p["text"] for p in dropped["effectiveExit"]["characters"][A]["conditions"]]
    kept = v2.evaluate_scene(_scene(_reply([], chars=[char(A, "z_door", conditions=[
        {"text": "injured", "kind": "physical", "until": None},
        {"text": "dazed", "kind": "temporary", "until": "action"}])]), "none"), s3_in, people=PEOPLE)
    assert [f for f in kept["findings"] if f["level"] == "integrity"] == []
    assert [p["text"] for p in kept["effectiveExit"]["characters"][A]["conditions"]] == ["injured", "dazed"]


# --- CD-99 M-2: a held prop is released only when it is clearly acting colour -----------------------------------------

SILVER = [*ITEMS, "I_SILVER_SWORD"]


@pytest.mark.parametrize("pid, description", [
    ("silver_sword", "a slender silver blade"),  # the item's last word, in the ID
    ("blade", "a silver sword"),                 # the item's last word, in the description
    ("blade", "a silver blade"),                 # another word of the item's ID
    ("swords", "two blades"),                    # a plural
    ("I_SILVER_SWORD", ""),                      # the item itself
], ids=["id_names_it", "description_names_it", "id_word", "plural", "the_item"])
def test_a_held_prop_that_may_be_a_script_item_travels(pid, description):
    st = state({A: person()}, {pid: prop(holder=A, carry="hand", zone=None, description=description)})
    out, report = cross(st, items=SILVER)
    assert out["props"] == st["props"] and report["released"] == []


def test_a_script_item_under_another_id_left_out_is_still_found():
    st = state({A: person()}, {"silver_sword": prop(holder=A, carry="hand", zone=None, description="a silver sword")})
    crossed, _ = cross(st, items=SILVER)
    result = v2.evaluate_scene(_scene(_reply([]), "positions"), crossed)
    assert sorted((f["rule"], f["entity"]) for f in result["findings"]) == [
        ("CT25", "silver_sword"), ("ENTRY_DEPARTURE", "silver_sword")]


def test_acting_colour_is_still_released_beside_a_script_item():
    st = state({A: person()}, {"dishcloth": prop(holder=A, carry="hand", zone=None, description="a damp dishcloth"),
                               "silver_sword": prop(holder=A, carry="hand", zone=None, description="a sword")})
    out, report = cross(st, items=SILVER)
    assert report["released"] == ["dishcloth"] and sorted(out["props"]) == ["silver_sword"]


def test_an_incidental_container_holding_what_may_be_a_script_item_travels():
    st = state({A: person()}, {BAG: prop(holder=A, carry="worn", zone=None, description="a cloth bag"),
                               "blade": prop(contained_in=BAG, zone=None, description="a silver blade")})
    out, report = cross(st, items=SILVER)
    assert out["props"] == st["props"] and report["released"] == []


def test_a_character_ids_word_also_keeps_a_prop():
    st = state({A: person()}, {"host_cup": prop(holder=A, carry="hand", zone=None, description="a cup")})
    out, report = cross(st, items=[*ITEMS, A])
    assert report["released"] == [] and "host_cup" in out["props"]


def test_a_script_item_whose_id_has_no_word_to_match_still_travels():
    """``I_K9``: its last word is not only letters and it has no other word, so only the ID list keeps it."""
    st = state({A: person()}, {"I_K9": prop(holder=A, carry="hand", zone=None, description="a robot dog")})
    out, report = cross(st, items=[*ITEMS, "I_K9"])
    assert out["props"] == st["props"] and report["released"] == []
