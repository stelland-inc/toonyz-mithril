"""U-2 option D (owner decision 2026-11-18): a verified repair may change a prop's description without a finding
authorizing that field, when the brief already authorizes a change to the prop, the scene did not inherit it (its
payload's ``initial_state`` does not list it) and the text goes from non-empty to non-empty. Everything else stays as
U-2 decided. Offline and $0; synthetic replies of the REF scenes only (``tests/rc4_repair_cases``)."""

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests import rc4_repair_cases as cases
from tests.rc4_e1_support import HOST
from tests.rc4_repair_cases import BAG, M02, PHONE, fixed, prop
from tests.test_rc3_staging_v4_chain import ROOMS, Calls, _direction, _script

NEW_TEXT = "a phone with a cracked screen"


def describe(g, pid=PHONE, text=NEW_TEXT):
    prop(g, pid)["description"] = text


def verify(first, second, inherited=frozenset(), paragraphs=cases.PARAS):
    brief, findings = cases.brief_of(first)
    return v2.verify_repair(first, second, brief, s.room(), s.beats(M02), findings=findings, paragraphs=paragraphs,
                            inherited=inherited)


def run7_shaped():
    """As E1d Run 7's S02 repair: the phone moved to the bed (authorized by its reach finding) and redescribed."""
    return cases.f_phone_nightstand(), fixed(cases.f_phone_nightstand, cases.phone_to_bed, describe)


TOLERATED = [{"entity": PHONE, "field": "description"}]


def test_a_new_prop_s_description_may_change_with_its_authorized_location():
    verdict = verify(*run7_shaped())
    assert verdict["ok"], verdict["reasons"]
    assert verdict["tolerated"] == TOLERATED


def test_the_description_alone_needs_no_paragraph_c2():
    first = cases.f_phone_nightstand()
    verdict = verify(first, fixed(cases.f_phone_nightstand, describe), paragraphs=cases.PARAS_NONE)
    assert verdict["ok"], verdict["reasons"]
    assert verdict["tolerated"] == TOLERATED


def test_a_location_change_still_needs_its_paragraph_u8():
    verdict = verify(*run7_shaped(), paragraphs=cases.PARAS_NONE)
    assert not verdict["ok"]
    assert verdict["reasons"] == [f"entry {PHONE} changed but no paragraph of this scene names it: stage it in a shot"]


@pytest.mark.parametrize("inherited", [None, {PHONE}, [PHONE], frozenset({PHONE, BAG})])
def test_an_inherited_prop_or_no_inherited_list_tolerates_nothing_c1_c4(inherited):
    verdict = verify(*run7_shaped(), inherited=inherited)
    assert not verdict["ok"]
    assert verdict["reasons"] == [f"entry {PHONE} description changed but no violation authorizes it"]
    assert verdict["tolerated"] == []


def test_the_engine_s_own_initial_state_lists_every_inherited_prop_c1():
    r02 = v2.evaluate_scene(s.scene_input(s.ref_s02(), M02, release="all"), None)
    for release in ("none", "positions"):
        ids = v2.initial_state_prop_ids(v2.initial_state_v2(r02["effectiveExit"], release, s.bible_room()))
        assert PHONE in ids, release
        assert not verify(*run7_shaped(), inherited=ids)["ok"], release
    assert v2.initial_state_prop_ids(v2.initial_state_v2(r02["effectiveExit"], "all", s.bible_room())) == set()


def test_initial_state_prop_ids_reads_objects_and_carried_items():
    state = {"release": "none",
             "characters": [{"entity_id": HOST, "carrying": [{"prop_id": "p_kept", "carry": "pocket"}, {}]},
                            {"entity_id": "C_OTHER"}, "not a character"],
             "objects": [{"object_id": "obj_door", "state": "closed"}, {"object_id": "p_shelf", "zone": "z_bed"},
                         {"zone": "z_bed"}, None]}
    assert v2.initial_state_prop_ids(state) == {"p_kept", "obj_door", "p_shelf"}
    assert v2.initial_state_prop_ids(None) == set() and v2.initial_state_prop_ids({}) == set()


def test_a_prop_the_brief_does_not_authorize_stays_strict():
    first = cases.f_phone_nightstand()
    verdict = verify(first, fixed(cases.f_phone_nightstand, cases.phone_to_bed, lambda g: describe(g, BAG)))
    assert not verdict["ok"]
    assert verdict["reasons"] == [f"entry {BAG} description changed but no violation authorizes it"]
    assert verdict["tolerated"] == []


@pytest.mark.parametrize(("before", "after"), [("the host's phone", ""), ("the host's phone", "   "),
                                               ("", NEW_TEXT), (None, NEW_TEXT)])
def test_emptying_or_adding_a_description_stays_strict_c6(before, after):
    first = cases.f_phone_nightstand()
    prop(first, PHONE)["description"] = before
    second = fixed(cases.f_phone_nightstand, cases.phone_to_bed, lambda g: describe(g, PHONE, after))
    prop(second, PHONE)["description"] = after
    verdict = verify(first, second)
    assert not verdict["ok"]
    assert verdict["reasons"] == [f"entry {PHONE} description changed but no violation authorizes it"]


@pytest.mark.parametrize(("change", "field"), [
    (lambda g: prop(g, PHONE).update(condition="wet"), "condition"),
    (lambda g: cases.char(g, HOST).update(name="someone else"), "name"),
    (lambda g: cases.char(g, HOST).update(outfit="a raincoat"), "outfit"),
])
def test_text_that_carries_state_or_identity_stays_strict(change, field):
    first = cases.f_phone_nightstand()
    verdict = verify(first, fixed(cases.f_phone_nightstand, cases.phone_to_bed, describe, change))
    assert not verdict["ok"]
    entity = HOST if field in ("name", "outfit") else PHONE
    assert verdict["reasons"] == [f"entry {entity} {field} changed but no violation authorizes it"]
    if entity == HOST:
        assert verdict["tolerated"] == TOLERATED  # the phone's text alone would pass; the host's field does not


def test_a_prop_s_condition_text_stays_strict_even_from_non_empty_to_non_empty():
    first = cases.f_phone_nightstand()
    prop(first, PHONE)["condition"] = "dry"
    second = fixed(cases.f_phone_nightstand, cases.phone_to_bed, describe,
                   lambda g: prop(g, PHONE).update(condition="soaked"))
    verdict = verify(first, second)
    assert not verdict["ok"]
    assert verdict["reasons"] == [f"entry {PHONE} condition changed but no violation authorizes it"]
    assert verdict["tolerated"] == TOLERATED


def test_the_refusal_names_only_the_untolerated_field():
    first = cases.f_phone_nightstand()
    second = fixed(cases.f_phone_nightstand, cases.phone_to_bed, describe,
                   lambda g: prop(g, PHONE).update(condition="cracked"))
    assert verify(first, second)["reasons"] == [f"entry {PHONE} condition changed but no violation authorizes it"]


def test_a_finding_that_authorizes_every_field_needs_no_tolerance():
    assert v2._tolerated_text(PHONE, {"description", "zone"}, {"*"}, {PHONE: {"description": "a"}},
                              {PHONE: {"description": "b"}}, set()) == set()
    assert v2._tolerated_text(PHONE, {"description"}, {"description"}, {PHONE: {"description": "a"}},
                              {PHONE: {"description": "b"}}, set()) == set()
    assert v2._tolerated_text(HOST, {"description"}, {"zone"}, {}, {}, set()) == set()


def test_unchanged_text_is_never_listed():
    verdict = verify(cases.f_phone_nightstand(), fixed(cases.f_phone_nightstand, cases.phone_to_bed))
    assert verdict["ok"] and verdict["tolerated"] == []


# --- staging: the inherited list is the payload's, and the accepted repair records what it tolerated (C-3) -----------


async def _stage_s02(second, paragraphs=cases.PARAS):
    first = cases.f_phone_nightstand()
    calls = Calls({"S02_MEETING": [first, second]})
    graphs = await rc3_staging.stage_scenes(script=_script("S02_MEETING"), direction=_direction(S02_MEETING=s.ref_s02()),
                                            assets=[], paragraphs=paragraphs, call_pass=calls, with_time=True,
                                            v4=rc3_staging.V4Staging(rooms=ROOMS))
    assert calls.attempts() == [("S02_MEETING", 1), ("S02_MEETING", 2)]
    return graphs["S02_MEETING"], calls


@pytest.mark.asyncio
async def test_staging_keeps_a_run7_shaped_repair_and_records_the_tolerated_text():
    second = run7_shaped()[1]
    record, calls = await _stage_s02(second)
    assert calls.payload("S02_MEETING", 2)["initial_state"]["objects"] == []  # S02 starts released ("all")
    assert record["stateValidation"]["repairs"] == {"model": {"attempted": True, "accepted": True, "rejectedFor": None,
                                                              "tolerated": TOLERATED}}
    assert sg._scene(record["graph"])["entry"]["props"] == second["scene"]["entry"]["props"]


@pytest.mark.asyncio
async def test_staging_passes_the_payload_s_inherited_ids_to_the_verifier(monkeypatch):
    seen = []

    def listed(initial_state):
        seen.append(initial_state)
        return {PHONE}

    monkeypatch.setattr(v2, "initial_state_prop_ids", listed)
    first = cases.f_phone_nightstand()
    record, calls = await _stage_s02(run7_shaped()[1])
    assert seen == [calls.payload("S02_MEETING", 2)["initial_state"]]
    repair = record["stateValidation"]["repairs"]["model"]
    assert repair == {"attempted": True, "accepted": False,
                      "rejectedFor": [f"entry {PHONE} description changed but no violation authorizes it"]}
    assert sg._scene(record["graph"])["entry"]["props"] == first["scene"]["entry"]["props"]


@pytest.mark.asyncio
async def test_staging_records_no_tolerated_key_when_nothing_was_tolerated():
    record, _calls = await _stage_s02(fixed(cases.f_phone_nightstand, cases.phone_to_bed))
    assert record["stateValidation"]["repairs"] == {"model": {"attempted": True, "accepted": True, "rejectedFor": None}}
