"""CC-5 (character consistency audit 2026-12-11, section 6.1 and section 7 CC-5; gaps G-07, G-16, G-17; owner decision
D-CC-1, 2026-12-14): trait classes, the two-line look, server-side readiness and outfits added from the page.

Offline and $0: no model, picture, video, embedding or voice call. Switches: ``rc4_trait_classes_enabled`` and
``rc4_step3_outfit_states_enabled``, both off by default and in no profile.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import json
from pathlib import Path

import pytest

from app.api.routes import rc3_approvals
from app.api.routes import rc3_step3_records as route
from app.config import Settings, get_settings
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_readiness as readiness
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc4_approved_look as L  # noqa: N812 - the module under test
from app.core.rc3_profiles import PROFILES
from tests.test_rc3_step3_records_routes import (  # noqa: F401 - pytest fixtures
    OWNER_USER,
    PROJECT_ID,
    approve_body,
    change_body,
    decides,
    on,
    proxied,
    status_of,
)
from tests.test_rc3_step3_store_plan import KEY, OWNER, design

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "mithril-backend" / "app"
SWITCHES = ("rc4_trait_classes_enabled", "rc4_step3_outfit_states_enabled")
AT = "2026-12-14T10:00:00Z"


def run(coroutine):
    return asyncio.run(coroutine)


# --- the switches ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", SWITCHES)
def test_each_switch_is_off_by_default_and_in_no_profile(name):
    assert Settings.model_fields[name].default is False
    assert getattr(Settings(_env_file=None), name) is False
    assert all(name not in profile for profile in PROFILES.values())


# --- trait classes ----------------------------------------------------------------------------------------------------


def test_every_look_field_is_in_exactly_one_class_and_a_shot_field_is_never_a_record_field():
    classes = [L.ANCHOR, L.STATE_ANCHOR, L.COSTUME, L.SHOT]
    every = [f for fields in classes for f in fields]
    assert len(every) == len(set(every))  # the classes do not overlap
    record_fields = {*records.APPEARANCE, *records.APPEARANCE_LISTS, *records.IDENTITY}
    assert record_fields == set(L.ANCHOR) | set(L.STATE_ANCHOR) | set(L.COSTUME)
    assert not set(L.SHOT) & (record_fields | set(records.BEHAVIOUR))
    assert set(L.FIELDS) | set(L.LISTS) <= record_fields


def test_the_tables_are_the_audits():
    assert L.ANCHOR == ("gender", "eyes", "face", "skin", "hairColour", "build", "marks", "height")
    assert L.STATE_ANCHOR == ("apparentAge", "hairStyle")
    assert L.COSTUME == ("outfit", "accessories")
    assert L.SHOT == ("expression", "pose", "gaze", "camera", "lighting", "position")
    assert list(L.TRAIT_CLASSES) == ["anchor", "stateAnchor", "costume", "shot"]


@pytest.mark.parametrize("field, name", [("eyes", "anchor"), ("height", "anchor"), ("marks", "anchor"),
                                         ("apparentAge", "stateAnchor"), ("hairStyle", "stateAnchor"),
                                         ("accessories", "costume"), ("pose", "shot"), ("voice", None), ("", None)])
def test_a_field_has_its_class(field, name):
    assert L.trait_class(field) == name


# --- the look text --------------------------------------------------------------------------------------------------

FULL = {"parts": {"gender": "female", "apparentAge": "early 20s", "hairColour": "black", "hairStyle": "long, tied back",
                  "eyes": "dark brown", "face": "oval", "skin": "fair", "build": "slim",
                  "marks": "a thin scar on the chin", "outfit": "school uniform",
                  "accessories": "a ring, carries a silver sword"}, "faceHidden": False}

# Golden (switch off): the words C-06 sent before CC-5, byte for byte (checked against the base commit's module, and
# 5,000 random looks gave the same body, line and sent IDs there and here).
GOLDEN = {
    (False, True): "female; age early 20s; hair black, long, tied back; eyes dark brown; face oval; skin fair; "
                   "build slim; a thin scar on the chin; wearing school uniform; accessories a ring; carries a silver "
                   "sword",
    (False, False): "female; age early 20s; hair black, long, tied back; eyes dark brown; face oval; skin fair; "
                    "build slim; a thin scar on the chin",
    (True, True): "female; age early 20s; hair black, long, tied back; skin fair; build slim; wearing school uniform; "
                  "accessories a ring; carries a silver sword",
    (True, False): "female; age early 20s; hair black, long, tied back; skin fair; build slim",
}


@pytest.mark.parametrize("hidden, costume", list(GOLDEN))
def test_an_unmarked_look_is_said_exactly_as_before(hidden, costume):
    look = {**FULL, "faceHidden": hidden}
    assert L.body(look, costume) == GOLDEN[(hidden, costume)]
    assert L.line("Hayun", look, costume) == f"Hayun: {GOLDEN[(hidden, costume)]}."


def test_a_classed_look_is_two_lines_identity_then_wearing():
    said = L.body(L.classed(FULL))
    assert said == ("female; hair colour black; eyes dark brown; face oval; skin fair; build slim; a thin scar on the "
                    "chin; age early 20s; hairstyle long, tied back\n"
                    "wearing school uniform; accessories a ring; carries a silver sword")
    assert L.line("Hayun", L.classed(FULL)) == f"Hayun: {said}."


def test_a_classed_look_says_the_same_words_as_before_only_ordered():
    def words(text):
        return sorted(w.strip(" .") for w in text.replace("\n", "; ").replace("hair colour ", "hair ")
                      .replace("hairstyle ", "hair ").split(";"))
    before = L.body(FULL).replace("hair black, long, tied back", "hair black; hair long, tied back")
    assert words(L.body(L.classed(FULL))) == words(before)


def test_a_classed_look_keeps_the_hidden_face_and_costume_rules():
    hidden = L.classed({**FULL, "faceHidden": True})
    assert L.body(hidden) == ("female; hair colour black; skin fair; build slim; age early 20s; hairstyle long, tied back"
                              "\nwearing school uniform; accessories a ring; carries a silver sword")
    assert L.body(L.classed(FULL), costume=False).count("\n") == 0 and "wearing" not in L.body(L.classed(FULL), False)
    only_costume = L.classed({"parts": {"outfit": "coat"}, "faceHidden": False})
    assert L.body(only_costume) == "wearing coat"
    assert L.body(L.classed({"parts": {}, "faceHidden": False})) == ""


def test_marking_a_look_changes_nothing_else():
    look = copy.deepcopy(FULL)
    marked = L.classed(look)
    assert look == FULL and marked["parts"] is look["parts"] and marked[L.CLASSED] is True


@pytest.mark.parametrize("classed", [False, True])
def test_the_ids_whose_words_were_sent_are_found_in_either_form(classed):
    look = L.classed(FULL) if classed else FULL
    looks = {"C_HAYUN": look}
    for costume in (True, False):
        block = "LOOK:\n" + L.line("Hayun", look, costume) + "\nMira: short grey hair."
        assert L.sent_ids(block, looks) == ["C_HAYUN"]
    # PV12-F1: staging took the sword; the line without the carried clause is still these words
    dropped = L.follow_staging(looks, {"characters": {"C_HAYUN": {"holding": []}}, "props": {"I_SILVER_SWORD": {}}})
    block = "LOOK:\n" + L.line("Hayun", dropped["C_HAYUN"])
    assert "sword" not in block and L.sent_ids(block, looks) == ["C_HAYUN"]
    # the other form's words are not these
    other = L.line("Hayun", FULL if classed else L.classed(FULL))
    assert L.sent_ids(other, looks) == []


# --- the reader marks the looks only with the switch ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("switch", [False, True])
async def test_the_reader_marks_the_looks_only_with_the_switch(monkeypatch, switch):
    from app.core import rc3_scene_graph
    from app.services import rc4_approved_look as svc
    from app.services import rc4_identity_records, rc4_render_pins

    async def package_for(runs, project_id, run_id):
        return {"built": True}, None

    async def identity(runs, project_id):
        return {}
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(rc4_identity_records, "read", identity)
    monkeypatch.setattr(rc3_scene_graph, "names_for_shot", lambda doc, shot: ["C_HAYUN"])
    monkeypatch.setattr(L, "looks_of", lambda *a: ({"C_HAYUN": copy.deepcopy(FULL)}, [{"id": "C_HAYUN"}], []))
    monkeypatch.setattr(get_settings(), "rc4_trait_classes_enabled", switch)
    found, record = await svc.looks_for_shot(object(), "p1", "run-1", {}, "SH1", job_id="j")
    assert (L.CLASSED in found["C_HAYUN"]) is switch
    assert found["C_HAYUN"]["parts"] == FULL["parts"] and record["looks"] == [{"id": "C_HAYUN"}]


# --- the keyframe and clip, end to end on C-06's real package ------------------------------------------------------

CLASSED_HAYUN = ("Hayun: hair colour black; eyes dark brown; build slim; a thin scar on the chin; hairstyle long, tied back"
                 "\nwearing school uniform.")


@pytest.mark.asyncio
async def test_with_the_switch_the_keyframe_and_clip_say_the_approved_look_in_two_lines(monkeypatch):
    from tests import test_rc4_render_c06_approved_look as c06

    monkeypatch.setattr(get_settings(), "rc4_trait_classes_enabled", True)
    kf = await c06.keyframe(monkeypatch)
    cl = await c06.clip(monkeypatch)
    assert c06._look_block(kf.prompt) == f"{c06.HEADER}\n{CLASSED_HAYUN}\n{c06.TODAY_MIRA}"
    assert c06._look_block(cl.prompt) == f"{c06.HEADER}\n{CLASSED_HAYUN}"
    assert kf.record["sent"] == ["C_HAYUN"] == cl.record["sent"]
    monkeypatch.setattr(get_settings(), "rc4_trait_classes_enabled", False)
    off = await c06.keyframe(monkeypatch)
    assert kf.prompt.replace(CLASSED_HAYUN, c06.APPROVED_HAYUN) == off.prompt  # only Hayun's line differs


@pytest.mark.asyncio
async def test_without_the_approved_look_text_the_switch_changes_nothing(monkeypatch):
    from tests import test_rc4_render_c06_approved_look as c06

    off = await c06.keyframe(monkeypatch, on=False)
    monkeypatch.setattr(get_settings(), "rc4_trait_classes_enabled", True)
    still = await c06.keyframe(monkeypatch, on=False)
    assert still.prompt == off.prompt and still.record is None


# --- the required fields: one list --------------------------------------------------------------------------------


def test_the_required_fields_are_one_file_read_by_the_server():
    """The page imports the same file (``step3Records.test.ts`` checks it, with no second copy on the page)."""
    listed = json.loads((APP / "core" / "rc3_step3_required_fields.json").read_text(encoding="utf-8"))["required"]
    assert readiness.REQUIRED == tuple(listed) == ("apparentAge", "hairColour", "hairStyle", "eyes", "build", "outfit")
    assert set(readiness.REQUIRED) <= set(records.APPEARANCE)


# --- readiness, as the page reads it -------------------------------------------------------------------------------


def fact(origin, text="x", **more):
    made = {"origin": origin, "text": {"ko": text, "en": text}, "evidence": None, "by": OWNER, "at": AT,
            "suggestedBy": None, "unverified": None, "override": None, "others": [], **more}
    if origin == facts.SOURCE:
        made["evidence"] = {"episode": "ep1", "paragraph": "P0001", "fingerprint": "0" * 64, "quote": text}
    if origin == facts.UNKNOWN:
        made.update(text=None, by=None, at=None)
    return made


def conflicted():
    other = {"kind": facts.DISAGREES, "value": fact(facts.SOURCE, "y"), "by": OWNER, "at": AT, "reason": "",
             "settled": False, "earlier": []}
    return fact(facts.SOURCE, "x", others=[other])


def person_with(adult=None, shared=None, outfit=None):
    record = records.new_record("person", KEY, {"ko": "나린"})
    record["states"] = [resolver.age_state("st_adult", "young_adult", "나린")]
    record["states"][0]["appearance"] = dict(adult or {})
    record["shared"] = dict(shared or {})
    if outfit is not None:
        state = readiness.outfit_state("out_school", "st_adult", {"ko": "교복"})
        state["appearance"] = dict(outfit)
        record["states"].append(state)
    return record


ALL = {f: fact(facts.DESIGN) for f in readiness.REQUIRED}


def test_a_version_with_every_required_field_may_be_approved():
    assert readiness.missing_for_approval(person_with(ALL), "st_adult") == []


def test_a_version_lacks_what_nothing_counts_for_in_the_lists_order():
    record = person_with({"outfit": fact(facts.DESIGN), "build": fact(facts.SOURCE)})
    assert readiness.missing_for_approval(record, "st_adult") == ["apparentAge", "hairColour", "hairStyle", "eyes"]


@pytest.mark.parametrize("own, counts", [(fact(facts.DESIGN), True), (fact(facts.SOURCE), True),
                                         (fact(facts.SUGGESTED), False), (conflicted(), False),
                                         ({**conflicted(), "override": {"text": {"ko": "z"}, "by": OWNER, "at": AT,
                                                                        "reason": "r"}}, True)])
def test_a_versions_own_fact_counts_as_the_page_counts_it(own, counts):
    record = person_with({**ALL, "eyes": own})
    assert readiness.missing_for_approval(record, "st_adult") == ([] if counts else ["eyes"])


@pytest.mark.parametrize("shared, counts", [(fact(facts.DESIGN), True), (fact(facts.SOURCE), True),
                                            (fact(facts.SUGGESTED), False), (conflicted(), False),
                                            (fact(facts.UNKNOWN), False)])
def test_a_shared_trait_counts_only_as_a_story_fact_or_design_with_no_disagreement(shared, counts):
    adult = {k: v for k, v in ALL.items() if k != "hairColour"}
    assert readiness.missing_for_approval(person_with(adult, {"hairColour": shared}), "st_adult") == (
        [] if counts else ["hairColour"])


def test_a_not_known_fact_of_the_version_reads_the_shared_trait_and_a_suggestion_does_not():
    adult = {**ALL, "eyes": fact(facts.UNKNOWN)}
    assert readiness.missing_for_approval(person_with(adult, {"eyes": fact(facts.DESIGN)}), "st_adult") == []
    adult = {**ALL, "eyes": fact(facts.SUGGESTED)}
    assert readiness.missing_for_approval(person_with(adult, {"eyes": fact(facts.DESIGN)}), "st_adult") == ["eyes"]


def test_an_outfit_takes_what_it_does_not_say_from_its_age_then_the_shared_traits():
    adult = {k: v for k, v in ALL.items() if k != "eyes"}
    record = person_with(adult, {"eyes": fact(facts.DESIGN)}, outfit={"outfit": fact(facts.DESIGN, "교복")})
    assert readiness.missing_for_approval(record, "out_school") == []
    # its age's suggestion does not count, and the shared trait is not read past it (as the age's own row reads)
    record = person_with({**adult, "eyes": fact(facts.SUGGESTED)}, {"eyes": fact(facts.DESIGN)},
                         outfit={"outfit": fact(facts.DESIGN)})
    assert readiness.missing_for_approval(record, "out_school") == ["eyes"]
    # an age's story fact that disagrees with itself does not count for its outfit either
    record = person_with({**adult, "eyes": conflicted()}, outfit={"outfit": fact(facts.DESIGN)})
    assert readiness.missing_for_approval(record, "out_school") == ["eyes"]
    # its own suggestion of an outfit does not count, whatever its age says
    record = person_with(ALL, outfit={"outfit": fact(facts.SUGGESTED)})
    assert readiness.missing_for_approval(record, "out_school") == ["outfit"]
    assert readiness.missing_for_approval(person_with(ALL, outfit={}), "out_school") == []


def test_an_age_never_reads_another_state():
    record = person_with({}, outfit=ALL)
    assert readiness.missing_for_approval(record, "st_adult") == list(readiness.REQUIRED)


@pytest.mark.parametrize("record, key", [(person_with(ALL), "st_none"), (records.new_record("prop", "itm_1", {"ko": "칼"}),
                                                                         "st_adult"), (None, "st_adult"), ([], "x")])
def test_no_such_version_of_a_person_is_none(record, key):
    assert readiness.missing_for_approval(record, key) is None


def test_a_broken_fact_counts_for_nothing():
    broken = {"origin": facts.SOURCE}  # no override, no others: a shape the Store never writes
    assert readiness.missing_for_approval(person_with({**ALL, "eyes": broken}), "st_adult") == ["eyes"]
    assert readiness.missing_for_approval(person_with({k: v for k, v in ALL.items() if k != "eyes"},
                                                    {"eyes": broken}), "st_adult") == ["eyes"]


# --- an outfit state -------------------------------------------------------------------------------------------------


def test_an_outfit_of_an_age_is_a_valid_state_and_several_may_modify_one_age():
    record = person_with(ALL)
    record["states"] += [readiness.outfit_state("out_a", "st_adult", {"ko": "교복"}),
                         readiness.outfit_state("out_b", "st_adult", {"en": "pyjamas"})]
    assert records.record_errors(record) == []
    state = record["states"][1]
    assert state == {"stateKey": "out_a", "kind": "outfit", "label": {"ko": "교복"}, "ageCategory": None,
                     "modifies": "st_adult", "appearance": {}, "appliesTo": "ids", "sheet": None}


@pytest.mark.parametrize("modifies", ["out_a", "st_none"])
def test_an_outfit_modifies_an_age_and_nothing_else(modifies):
    record = person_with(ALL)
    record["states"] += [readiness.outfit_state("out_a", "st_adult", {"ko": "교복"}),
                         readiness.outfit_state("out_b", modifies, {"ko": "x"})]
    assert records.record_errors(record) == ["MODIFIES:$.states[2].modifies"]


# --- the route: an outfit from the page ---------------------------------------------------------------------------


def outfit_op(**more):
    return {"op": "addState", "kind": "outfit", "modifies": "st_adult", "label": {"ko": "교복"}, **more}


@pytest.fixture
def outfits(on, monkeypatch):  # noqa: F811 - the routes' fixture
    monkeypatch.setattr(get_settings(), "rc4_step3_outfit_states_enabled", True)
    return on


def test_off_the_page_cannot_add_an_outfit(on):  # noqa: F811
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    assert status_of(route.change_record(change_body(db, outfit_op()), OWNER_USER)) == (422, "operation")
    assert db.docs == before


def test_with_the_switch_the_page_adds_an_outfit_the_server_names_with_what_is_worn(outfits, monkeypatch):
    db = outfits
    db.create()
    monkeypatch.setattr(route, "new_outfit_key", lambda *_: "out_0123456789ab")
    body = change_body(db, outfit_op(outfit={"ko": "교복", "en": "school uniform"}))
    assert run(route.change_record(body, OWNER_USER))["outcome"] == "written"
    content = db.content()
    state = content["states"][-1]
    assert {k: state[k] for k in ("stateKey", "kind", "modifies", "appliesTo", "sheet", "ageCategory", "label")} == {
        "stateKey": "out_0123456789ab", "kind": "outfit", "modifies": "st_adult", "appliesTo": "ids", "sheet": None,
        "ageCategory": None, "label": {"ko": "교복"}}
    worn = state["appearance"]["outfit"]
    assert (worn["origin"], worn["text"], worn["by"]) == ("design", {"ko": "교복", "en": "school uniform"}, OWNER)
    head = db.history()["head"]
    assert head["approvedVersion"] is None  # nothing is approved by adding it
    ops = db.history()["decisions"][-1]["detail"]["ops"]
    assert [o["op"] for o in ops] == ["addState", "design"]


def test_two_outfits_of_one_age_each_wait_for_their_own_approval(outfits, monkeypatch):
    db = outfits
    db.create()
    keys = iter(["out_aaaaaaaaaaaa", "out_bbbbbbbbbbbb"])
    monkeypatch.setattr(route, "new_outfit_key", lambda *_: next(keys))
    run(route.change_record(change_body(db, outfit_op()), OWNER_USER))
    run(route.change_record(change_body(db, outfit_op(label={"en": "pyjamas"}), request_id="page_request_2"),
                            OWNER_USER))
    from app.core import rc3_step3_versions as versions

    waiting = versions.waiting(db.history())
    assert {"state_out_aaaaaaaaaaaa", "state_out_bbbbbbbbbbbb"} <= set(waiting)
    assert [s["modifies"] for s in db.content()["states"] if s["kind"] == "outfit"] == ["st_adult", "st_adult"]


def test_a_new_outfit_key_is_a_plain_word_one_per_request():
    keys = {route.new_outfit_key("chr_a", f"page_request_{n}") for n in range(50)}
    assert len(keys) == 50
    assert all(k.startswith(readiness.OUTFIT_PREFIX) and len(k) == 16 and records._is_key(k) for k in keys)
    # review I-1: a repeat of one request makes the same key; another record does not
    assert route.new_outfit_key("chr_a", "page_request_1") == route.new_outfit_key("chr_a", "page_request_1")
    assert route.new_outfit_key("chr_b", "page_request_1") != route.new_outfit_key("chr_a", "page_request_1")


def test_review_i1_a_repeated_outfit_request_gets_the_earlier_answer(outfits):
    db = outfits
    db.create()
    body = change_body(db, outfit_op())
    first = run(route.change_record(body, OWNER_USER))
    again = run(route.change_record(body, OWNER_USER))
    assert first["outcome"] == "written" and again["outcome"] == "repeat" and again["answer"] == first["answer"]
    assert len([s for s in db.content()["states"] if s["kind"] == "outfit"]) == 1


@pytest.mark.parametrize("op", [outfit_op(kind="age"), outfit_op(kind="mood"), outfit_op(look={"shoes": {"en": "x"}}),
                                outfit_op(look={"hairStyle": "bob"}), outfit_op(outfit={"en": "x"}, look={}), outfit_op(stateKey="st_x"),
                                outfit_op(appliesTo="moments"), outfit_op(appearance={}), outfit_op(sheet=None),
                                outfit_op(label="교복"), outfit_op(label={}), outfit_op(outfit="교복"),
                                outfit_op(modifies=None), outfit_op(modifies="st adult"),
                                {k: v for k, v in outfit_op().items() if k != "label"},
                                {k: v for k, v in outfit_op().items() if k != "modifies"}])
def test_only_an_outfit_of_an_age_with_its_name_is_taken(outfits, op):
    db = outfits
    db.create()
    before = copy.deepcopy(db.docs)
    body = route.Step3ChangeRequest.model_construct(project_id=PROJECT_ID, record_key=KEY, request_id="page_request_9",
                                                    decisions=1, ops=[op], reason="x")
    assert status_of(route.change_record(body, OWNER_USER)) == (422, "operation")
    assert db.docs == before


def test_one_outfit_per_change(outfits):
    db = outfits
    db.create()
    before = copy.deepcopy(db.docs)
    assert status_of(route.change_record(change_body(db, outfit_op(), outfit_op()), OWNER_USER)) == (422, "operation")
    assert db.docs == before


def test_an_outfit_of_a_state_that_is_no_age_is_refused_by_the_record(outfits):
    db = outfits
    db.create()
    before = copy.deepcopy(db.docs)
    assert status_of(route.change_record(change_body(db, outfit_op(modifies="st_none")), OWNER_USER)) == (409, "content")
    assert db.docs == before


def test_other_page_operations_still_go_with_the_switch(outfits):
    db = outfits
    db.create()
    assert run(route.change_record(change_body(db, design("states.st_adult.outfit", "교복")), OWNER_USER))[
        "outcome"] == "written"
    assert status_of(route.change_record(change_body(db, {"op": "addRule", "ruleKey": "r"}), OWNER_USER)) == (
        422, "operation")


# --- the route: approval asks for the required fields ---------------------------------------------------------------


def ready_ops(state="st_adult"):
    return [design(f"states.{state}.{field}", "값") for field in readiness.REQUIRED]


def approval(db, named, request_id="page_request_2"):
    head = db.history()["head"]
    return approve_body(decisions=head["decisions"], version=head["pendingVersion"], named=named, reason="",
                        request_id=request_id)


@pytest.fixture
def deciding_outfits(decides, monkeypatch):  # noqa: F811 - the routes' fixture
    monkeypatch.setattr(get_settings(), "rc4_step3_outfit_states_enabled", True)
    return decides


def test_off_an_incomplete_version_is_approved_as_before(decides):  # noqa: F811
    db = decides
    db.create()
    assert run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))[
        "outcome"] == "written"


def test_with_the_switch_an_incomplete_version_is_refused_and_says_what_it_lacks(deciding_outfits):
    db = deciding_outfits
    db.create()
    db.change(design("states.st_adult.eyes", "갈색 눈"), design("states.st_adult.outfit", "교복"))
    before = copy.deepcopy(db.docs)
    with pytest.raises(route.HTTPException) as caught:
        run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))
    assert caught.value.status_code == 409
    assert caught.value.detail == {"code": "not_ready",
                                   "message": "This version still needs information before it can be approved",
                                   "missing": {"state_st_adult": ["apparentAge", "hairColour", "hairStyle", "build"]}}
    assert db.docs == before


def test_with_the_switch_a_complete_version_and_the_persons_own_part_are_approved(deciding_outfits):
    db = deciding_outfits
    db.create()
    db.change(*ready_ops())
    assert run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))[
        "outcome"] == "written"
    assert db.history()["head"]["approvedVersion"] == 1


def test_an_outfit_is_approved_on_its_own_after_its_age(deciding_outfits, monkeypatch):
    from app.core import rc3_step3_versions as versions

    db = deciding_outfits
    db.create()
    db.change(*[design(f"states.st_adult.{f}", "값") for f in readiness.REQUIRED if f != "outfit"])
    monkeypatch.setattr(route, "new_outfit_key", lambda *_: "out_0123456789ab")
    run(route.change_record(change_body(db, outfit_op(outfit={"en": "school uniform"})), OWNER_USER))
    # the age has no outfit of its own: it may not be approved yet; its outfit holds everything a drawing needs
    with pytest.raises(route.HTTPException) as caught:
        run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))
    assert caught.value.detail["missing"] == {"state_st_adult": ["outfit"]}
    # an outfit is never approved before its age (an approved version holds no outfit of an age it does not hold)
    assert status_of(route.approve_record(approval(db, ["record", "state_out_0123456789ab"]), OWNER_USER,
                                          proxied())) == (409, "content")
    pending = db.history()["head"]["pendingVersion"]  # mutation recheck: refused here as no content, left to the Store
    assert readiness.approval_content(db.history(), pending, ["record", "state_out_0123456789ab"]) is None
    db.change(design("states.st_adult.outfit", "평상복"))
    assert run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))[
        "outcome"] == "written"
    assert "state_out_0123456789ab" in versions.waiting(db.history())  # the outfit still waits: never approved with it
    assert run(route.approve_record(approval(db, ["state_out_0123456789ab"], "page_request_7"), OWNER_USER, proxied()))[
        "outcome"] == "written"
    assert "state_out_0123456789ab" in versions.approved(db.history(), 2)["parts"]


def test_review_h1_an_outfit_is_checked_on_what_its_approval_writes_never_on_the_ages_pending_edits(
        deciding_outfits, monkeypatch):
    """The age was approved incomplete before the switch; its missing fields are typed but not approved. An approval of
    the outfit alone keeps the age as approved, so it is refused, naming what the outfit takes from that age."""
    db = deciding_outfits
    db.create()
    monkeypatch.setattr(get_settings(), "rc4_step3_outfit_states_enabled", False)
    assert run(route.approve_record(approval(db, ["record", "state_st_adult"]), OWNER_USER, proxied()))[
        "outcome"] == "written"
    monkeypatch.setattr(get_settings(), "rc4_step3_outfit_states_enabled", True)
    monkeypatch.setattr(route, "new_outfit_key", lambda *_: "out_0123456789ab")
    run(route.change_record(change_body(db, outfit_op(outfit={"en": "school uniform"})), OWNER_USER))
    db.change(*ready_ops())
    before = copy.deepcopy(db.docs)
    with pytest.raises(route.HTTPException) as caught:
        run(route.approve_record(approval(db, ["state_out_0123456789ab"], "page_request_5"), OWNER_USER, proxied()))
    assert caught.value.status_code == 409 and caught.value.detail["missing"] == {
        "state_out_0123456789ab": ["apparentAge", "hairColour", "hairStyle", "eyes", "build"]}
    assert db.docs == before
    # with its age in the same approval, everything a drawing needs is there
    assert run(route.approve_record(approval(db, ["state_st_adult", "state_out_0123456789ab"], "page_request_6"),
                                    OWNER_USER, proxied()))["outcome"] == "written"


@pytest.mark.parametrize("version,named", [(99, ["state_st_adult"]), (1, ["state_nope"]), (1, "state_st_adult"),
                                           (True, ["state_st_adult"]), (1, [3])])
def test_review_h1_an_approval_the_store_refuses_anyway_is_left_to_it(deciding_outfits, version, named):
    db = deciding_outfits
    db.create()
    assert readiness.approval_content(db.history(), version, named) is None
    assert readiness.approval_content({"head": {}}, 1, ["record"]) is None


def test_an_approval_from_an_older_reading_is_the_stores_stale_never_not_ready(deciding_outfits):
    db = deciding_outfits
    db.create()
    old = approval(db, ["record", "state_st_adult"])
    db.change(design("states.st_adult.eyes", "갈색 눈"))
    assert status_of(route.approve_record(old, OWNER_USER, proxied())) == (409, "stale")


def test_only_state_parts_are_asked_about(deciding_outfits):
    db = deciding_outfits
    db.create()
    assert run(route.approve_record(approval(db, ["record"]), OWNER_USER, proxied()))["outcome"] == "written"


def test_a_record_the_store_cannot_read_is_left_to_the_store(deciding_outfits, monkeypatch):
    from app.services import rc3_step3_store as S  # noqa: N812

    db = deciding_outfits
    db.create()

    class Unreadable:
        history, stored_errors, seal_errors = None, ["X"], []

    async def unread(root, key):
        return Unreadable()
    monkeypatch.setattr(route, "read_for_page", unread)
    asked = []

    class Store:
        async def submit(self, raw, **kwargs):
            asked.append(json.loads(raw))
            return S.StoreResult(S.WRITTEN, answer={"n": 1})
    monkeypatch.setattr(route, "get_store", lambda: Store())
    assert run(route.approve_record(approval(db, ["state_st_adult"]), OWNER_USER, proxied()))["outcome"] == S.WRITTEN
    assert [a["kind"] for a in asked] == ["approve"]


# --- the config -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("foundation, records_on, switch, said", [(True, True, True, True), (True, True, False, False),
                                                                   (False, True, True, False),
                                                                   (True, False, True, False)])
def test_the_config_says_outfits_only_where_the_records_page_shows(monkeypatch, foundation, records_on, switch, said):
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    monkeypatch.setattr(settings, "rc4_step3_outfit_states_enabled", switch)
    answer = run(rc3_approvals.rc3_config(OWNER_USER))
    assert ("outfitStates" in answer) is said and (not said or answer["outfitStates"] is True)


# --- nothing here calls a model ------------------------------------------------------------------------------------


def test_the_cc5_code_calls_no_model_and_reads_no_picture():
    for path in (APP / "core" / "rc3_step3_records.py", APP / "core" / "rc4_approved_look.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
            n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not {m for m in imported if any(w in m for w in ("provider", "gemini", "openai", "seedance", "http"))}


# --- downstream: an ID that stands for an outfit gets it, and the rest of its age ----------------------------------


def both(ko, en):
    return {"ko": ko, "en": en}


def outfit_package():
    """QA-S1's 하윤 (the A-19 package tests' episode) with an approved age (school uniform, a ring) and an outfit added
    as the page adds it (a raincoat), approved on its own, which a second script ID stands for (an owner's answer links
    it). Scene S1 casts the age's ID, S2 the outfit's."""
    from tests.test_rc3_step3_package import PARAGRAPHS, Episode, scene

    e = Episode()
    age = e.age("C_HAYUN")
    e.change("C_HAYUN", {"op": "design", "where": "shared.hairColour", "text": both("흑발", "black")},
             {"op": "design", "where": f"states.{age}.outfit", "text": both("교복", "school uniform")},
             {"op": "design", "where": f"states.{age}.accessories[+]", "text": both("반지", "a ring")})
    e.approve("C_HAYUN")
    e.change("C_HAYUN", {"op": "addState", **readiness.outfit_state("out_rain", age, {"ko": "비옷"})},
             {"op": "design", "where": "states.out_rain.outfit", "text": both("노란 비옷", "a yellow raincoat")})
    e.approve("C_HAYUN")
    link = e.link("C_HAYUN")
    e.put_link("C_HAYUN", ids=[*link["ids"], {"id": "C_HAYUN_RAIN", "stateKey": "out_rain", "from": "step3",
                                              "by": OWNER}])
    # what an owner's answer writes beside the link: the episode's guard holds the new ID too
    from app.core import rc3_step3_link_plan as LP  # noqa: N812
    from app.core import rc3_step3_store_plan as SP  # noqa: N812
    from tests.test_rc3_step3_store_plan import PROJECT

    guard_path = LP.guard_path(PROJECT)
    guard = SP.unwrap(e.client.docs[guard_path])
    e.client.docs[guard_path] = SP.wrap({**guard, "ids": {**guard["ids"], "C_HAYUN_RAIN": e.key("C_HAYUN")}})
    script = {"scenes": [scene("S1", "C_HAYUN", refs=["P0001"]), scene("S2", "C_HAYUN_RAIN", refs=["P0001"])]}
    return e.package(script=script, paragraphs=PARAGRAPHS)


def test_an_id_of_an_outfit_is_drawn_in_it_with_everything_else_of_its_age():
    from app.core import rc3_step3_planning as planning
    from app.core import rc4_cast_context as cast

    package = outfit_package()
    assert package["lookup"]["C_HAYUN_RAIN"]["approved"] is True
    rain, source = L.look_of(package, "C_HAYUN_RAIN", "S2")
    assert rain["parts"] == {"hairColour": "black", "outfit": "a yellow raincoat", "accessories": "a ring"}
    assert source["states"][-1] == "out_rain" and len(source["states"]) == 2  # its age, then the outfit
    plain, _ = L.look_of(package, "C_HAYUN", "S1")
    assert plain["parts"] == {"hairColour": "black", "outfit": "school uniform", "accessories": "a ring"}
    # staging's entry outfit and the cast context read the same state
    assert planning.outfit_of(package, "C_HAYUN_RAIN", "S2")[0] == {"outfit": "a yellow raincoat",
                                                                     "accessories": "a ring"}
    person = cast.project(package, ["C_HAYUN_RAIN"], "S2", "storyboard")["people"]["C_HAYUN_RAIN"]
    assert person["stateKey"] == "out_rain" and person["costumeLine"] == "wearing a yellow raincoat; accessories a ring"
