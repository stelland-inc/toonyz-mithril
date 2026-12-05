"""C-12 (S3-202): the look a character sheet is drawn from, from the script ID's approved Step 3 record version only.

The packages are real (A-19): built from the Step 3 store of the A-19 tests (QA-S1 episode 1, records changed and
approved through the store), as C-06's tests build them. The route is ``tests/test_rc4_sheet_looks_route.py``; the page's
draws (the new template function, the fallback, the off-identity against the base) are
``src/components/Mithril/Rc3Script/hooks/useRc3Sheets.c12Off.test.ts`` and ``sheetFromRecord.test.ts``. Offline and $0.
"""

from __future__ import annotations

import ast
import concurrent.futures
import copy
import json
import logging
from pathlib import Path

import pytest

from app.config import Settings, get_settings
from app.core import rc3_identity
from app.core import rc3_step3_package as K
from app.core import rc4_approved_look as L
from app.core import rc4_sheet_from_record as S
from app.services import rc4_render_pins as pins_svc
from app.services import rc4_sheet_from_record as svc
from tests.test_rc3_step3_package import add_rule
from tests.test_rc4_render_c06_approved_look import PARAGRAPHS, both, design, moment, script

APP = Path(__file__).resolve().parents[1] / "app"

# 하윤's approved look in English, in the card line's words (C-06's ``body``), costume included.
HAYUN = "hair black, long, tied back; eyes dark brown; build slim; a thin scar on the chin; wearing school uniform."
HAYUN_NO_FACE = "hair black, long, tied back; build slim; wearing school uniform."


# --- episodes: QA-S1 records, made through the store once each (its store runs its own event loop: in a thread) --------

_EPISODES: dict = {}


def episode(name):
    """``approved``: 하윤 approved with shared hair, eyes and a mark, and her age state's build and outfit; then, for
    ``noise``, a behaviour fact and a suggestion in the approved version, an outfit state applied by paragraphs (a scene
    moment), and a change after the approval that waits (pending); ``veiled``: a face rule for every scene;
    ``veiled_moments``: a face rule tied to paragraphs; ``face_only``: only face facts, with a face rule for every scene;
    ``ko_only``: a fact with no English form; ``none``: nothing approved."""
    if name not in _EPISODES:
        from tests.test_rc3_step3_package import Episode

        def make():
            e = Episode()
            age = e.age("C_HAYUN")
            if name == "ko_only":
                e.change("C_HAYUN", design("shared.build", "큰 키"))
            elif name == "face_only":
                e.change("C_HAYUN", design("shared.eyes", "검은 눈", "dark brown"))
            elif name != "none":
                e.change("C_HAYUN", design("shared.hairColour", "흑발", "black"),
                         design("shared.hairStyle", "긴 머리", "long, tied back"),
                         design("shared.eyes", "검은 눈", "dark brown"),
                         design("shared.marks[+]", "턱의 흉터", "a thin scar on the chin"),
                         design(f"states.{age}.build", "마른 체형", "slim"),
                         design(f"states.{age}.outfit", "교복", "school uniform"))
            if name == "noise":
                e.change("C_HAYUN", design("behaviour.personality[+]", "밝다", "cheerful and bookish"),
                         {"op": "suggest", "where": "shared.skin", "text": both("창백하다", "pale")},
                         {"op": "addState", "stateKey": "st_rain", "kind": "outfit", "label": both("비옷"),
                          "ageCategory": None, "modifies": age, "appearance": {}, "appliesTo": "moments",
                          "sheet": None},
                         design("states.st_rain.outfit", "노란 비옷", "a yellow raincoat"))
            if name in ("veiled", "face_only"):
                e.change("C_HAYUN", {**add_rule("vis_face", scope="always"), "text": both("얼굴이 보이지 않는다")})
            if name == "veiled_moments":
                e.change("C_HAYUN", add_rule("vis_face", scope="moments"))
            if name == "blind":  # CD-71: a condition applied by ID, on top of the age state it modifies
                e.change("C_HAYUN", {"op": "addState", "stateKey": "st_blind", "kind": "condition",
                                     "label": both("실명"), "ageCategory": None, "modifies": age, "appearance": {},
                                     "appliesTo": "ids", "sheet": None},
                         design("states.st_blind.marks[+]", "흐린 눈", "clouded eyes"),
                         design("states.st_blind.outfit", "환자복", "a hospital gown"))
            if name != "none":
                e.approve("C_HAYUN")
            if name == "noise":
                e.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
                e.change("C_HAYUN", design("shared.hairColour", "적발", "red"))  # pending: never approved
            if name == "veiled_moments":
                e.put_link("C_HAYUN", visibilityMoments={"vis_face": [moment(2)]})
            if name == "blind":  # a second script ID for the condition, in the link and in the episode's guard
                from app.core import rc3_step3_link_plan as LP
                from tests.test_rc3_step3_store_plan import PROJECT

                ids = e.link("C_HAYUN")["ids"]
                e.put_link("C_HAYUN", ids=[*ids, {**ids[0], "id": "C_HAYUN_BLIND", "stateKey": "st_blind"}])
                guard = e.client.docs[LP.guard_path(PROJECT)]
                e.client.docs[LP.guard_path(PROJECT)] = {**guard, "doc": {
                    **guard["doc"], "ids": {**guard["doc"]["ids"], "C_HAYUN_BLIND": e.key("C_HAYUN")}}}
            return e

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            _EPISODES[name] = pool.submit(make).result()
    return _EPISODES[name]


def package(name, *refs):
    e = episode(name)
    paragraphs = [{"id": f"P{i + 1:04d}", "text": t} for i, t in enumerate(PARAGRAPHS)]
    return K.build(e.read(), episode="p1", script=script(*refs), paragraphs=paragraphs)


# --- the look of one sheet ----------------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_an_approved_version_gives_its_look_fields_in_english_in_the_card_line_s_words():
    built = package("approved")
    look, source = S.look_of(built, "C_HAYUN")
    assert look == {"text": HAYUN}
    item = built["lookup"]["C_HAYUN"]
    entry = built["entries"][item["recordKey"]]
    assert source == {"id": "C_HAYUN", "recordKey": item["recordKey"], "stateKey": item["stateKey"],
                      "version": entry["version"], "digest": entry["digest"], "faceHiddenBy": []}


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_nothing_but_approved_look_fields_behaviour_suggestions_pending_and_scene_moments_never_reach_it():
    built = package("noise", "P0002")  # the scene cites the paragraph the raincoat applies in
    look, source = S.look_of(built, "C_HAYUN")
    assert look == {"text": HAYUN}
    for word in ("cheerful", "bookish", "pale", "raincoat", "red", "밝다", "창백", "비옷", "적발", "흑발"):
        assert word not in look["text"], word
    # The pending change is the store's newer version; the package and the sheet carry the approved one.
    entry = built["entries"][source["recordKey"]]
    assert source["version"] == entry["version"]
    assert episode("noise").history(source["recordKey"])["head"]["pendingVersion"] not in (None, entry["version"])
    # C-06 layers the raincoat in the scene that cites it; the sheet never does.
    c06, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert "raincoat" in L.body(c06)


def test_a_sheet_says_the_same_words_as_its_keyframes_and_clips_in_a_scene_with_no_moment():
    built = package("approved")
    c06, _ = L.look_of(built, "C_HAYUN", "SC1")
    look, _ = S.look_of(built, "C_HAYUN")
    assert look["text"] == f"{L.body(c06, costume=True)}."
    assert L.line("하윤", c06) == f"하윤: {look['text']}"


# --- CD-71 (review C12-R-M1): a state applied by ID that modifies an age state is drawn on top of that age state ------


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_a_condition_applied_by_id_is_drawn_on_top_of_the_age_state_it_modifies():
    """Real store: 하윤's blind ID keeps her age state's look and adds (or replaces) only what the condition states: her
    marks gain the clouded eyes and her outfit is the condition's."""
    built = package("blind")
    item = built["lookup"]["C_HAYUN_BLIND"]
    assert item["approved"] is True and item["stateKey"] == "st_blind"
    look, source = S.look_of(built, "C_HAYUN_BLIND")
    assert look == {"text": "hair black, long, tied back; eyes dark brown; build slim; clouded eyes; "
                            "wearing a hospital gown."}
    assert source["stateKey"] == "st_blind" and source["recordKey"] == item["recordKey"]
    # The age ID is unchanged.
    assert S.look_of(built, "C_HAYUN")[0] == {"text": HAYUN}


def _jun_package():
    """The review's probe P1 (``review/probes/p1_condition_by_ids.py``), as the package carries it."""
    def en(t):
        return {"en": t}

    entry = {
        "recordKey": "rk_jun", "kind": "person", "version": 3, "digest": "d" * 64,
        "facts": {"shared.eyes": en("brown"), "states.st_adult.hairStyle": en("short, swept back"),
                  "states.st_adult.build": en("tall, lean"), "states.st_adult.outfit": en("grey coat"),
                  "states.st_blind.marks[0]": en("clouded eyes")},
        "omitted": [],
        "states": {"st_adult": {"kind": "age", "appliesTo": "ids", "modifies": None},
                   "st_blind": {"kind": "condition", "appliesTo": "ids", "modifies": "st_adult"}},
        "visibility": {},
    }
    return {"lookup": {"C_JUN": {"recordKey": "rk_jun", "stateKey": "st_adult", "approved": True},
                       "C_JUN_BLIND": {"recordKey": "rk_jun", "stateKey": "st_blind", "approved": True}},
            "entries": {"rk_jun": entry}, "undecidedRules": {}}


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_p1_condition_by_ids_the_blind_id_shows_the_same_person():
    built = _jun_package()
    assert S.look_of(built, "C_JUN")[0] == {"text": "hair short, swept back; eyes brown; build tall, lean; "
                                                     "wearing grey coat."}
    assert S.look_of(built, "C_JUN_BLIND")[0] == {"text": "hair short, swept back; eyes brown; build tall, lean; "
                                                           "clouded eyes; wearing grey coat."}


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_the_by_id_state_wins_over_the_age_state_field_by_field_and_the_age_state_over_shared():
    built = _jun_package()
    facts = built["entries"]["rk_jun"]["facts"]
    facts["shared.hairStyle"] = {"en": "long"}  # the age state's own wins over shared
    facts["states.st_blind.outfit"] = {"en": "a dark robe"}  # the condition's own wins over the age state's
    assert S.look_of(built, "C_JUN_BLIND")[0] == {"text": "hair short, swept back; eyes brown; build tall, lean; "
                                                           "clouded eyes; wearing a dark robe."}


@pytest.mark.parametrize("modifies", ["st_missing", "st_blind"])
def test_a_state_that_modifies_a_state_the_version_does_not_have_or_itself_draws_as_today(modifies):
    built = _jun_package()
    built["entries"]["rk_jun"]["states"]["st_blind"]["modifies"] = modifies
    assert S.look_of(built, "C_JUN_BLIND") == (None, {"id": "C_JUN_BLIND", "reason": S.NO_BASE_STATE})
    assert S.look_of(built, "C_JUN")[0] is not None


def test_an_age_id_layers_no_other_state_even_one_keyed_none():
    """An age state modifies nothing: no second layer, even when the record has a state whose key reads "None"."""
    built = _jun_package()
    entry = built["entries"]["rk_jun"]
    entry["states"]["None"] = {"kind": "outfit", "appliesTo": "ids", "modifies": "st_adult"}
    entry["facts"]["states.None.skin"] = {"en": "painted blue"}  # a field the age state does not state
    assert S.look_of(built, "C_JUN")[0] == {"text": "hair short, swept back; eyes brown; build tall, lean; "
                                                     "wearing grey coat."}


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_an_age_state_and_a_state_with_no_modifies_layer_nothing_more():
    built = _jun_package()
    built["entries"]["rk_jun"]["states"]["st_blind"] = "not a map"  # read as modifying nothing
    assert S.look_of(built, "C_JUN_BLIND")[0] == {"text": "eyes brown; clouded eyes."}
    assert S.NO_BASE_STATE == "no_base_state"


def test_a_face_rule_for_every_scene_leaves_out_every_face_word_as_c06_does_in_every_scene():
    built = package("veiled")
    look, source = S.look_of(built, "C_HAYUN")
    assert look == {"text": HAYUN_NO_FACE}
    assert source["faceHiddenBy"] == ["rule"]
    c06, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert c06["faceHidden"] is True and f"{L.body(c06)}." == look["text"]


@pytest.mark.parametrize("scope,hidden", [("always", True), ("until_reveal", True),
                                          pytest.param("moments", False, marks=pytest.mark.xfail(strict=True, reason="PV12-F3")),
                                          pytest.param("later", False, marks=pytest.mark.xfail(strict=True, reason="PV12-F3"))])
def test_only_a_rule_for_every_scene_hides_the_face_until_reveal_included(scope, hidden):
    """The package lists a rule of scope ``always`` or ``until_reveal`` in every scene's cast (M11 decides reveals)."""
    built = package("veiled")
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    changed = copy.deepcopy(built)
    changed["entries"][key]["visibility"]["vis_face"]["scope"] = scope
    look, source = S.look_of(changed, "C_HAYUN")
    assert look == {"text": HAYUN_NO_FACE if hidden else HAYUN}
    assert source["faceHiddenBy"] == (["rule"] if hidden else [])
    assert S.EVERY_SCENE == ("always", "until_reveal")


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_a_face_rule_tied_to_paragraphs_hides_the_face_only_in_those_scenes_so_the_sheet_keeps_it():
    built = package("veiled_moments", "P0002")
    look, source = S.look_of(built, "C_HAYUN")
    assert look == {"text": HAYUN} and source["faceHiddenBy"] == []
    c06, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert c06["faceHidden"] is True  # in the scene that cites the moment, C-06 hides it


def test_the_source_s_face_hidden_constraint_leaves_out_every_face_word():
    look, source = S.look_of(package("approved"), "C_HAYUN", face_hidden=True)
    assert look == {"text": HAYUN_NO_FACE} and source["faceHiddenBy"] == ["source"]


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_an_undecided_visibility_rule_leaves_out_every_face_word():
    built = package("approved")
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    undecided = {**copy.deepcopy(built), "undecidedRules": {key: ["vis_face"]}}
    look, source = S.look_of(undecided, "C_HAYUN")
    assert look == {"text": HAYUN_NO_FACE} and source["faceHiddenBy"] == ["undecided"]
    # Another record's undecided rule changes nothing here.
    other = {**copy.deepcopy(built), "undecidedRules": {"someone_else": ["vis_face"]}}
    assert S.look_of(other, "C_HAYUN")[0] == {"text": HAYUN}


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_a_package_without_the_undecided_map_reads_a_rule_that_does_not_count_as_undecided():
    built = package("approved")
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    older = copy.deepcopy(built)
    del older["undecidedRules"]
    assert S.look_of(older, "C_HAYUN")[0] == {"text": HAYUN}
    older["entries"][key]["omitted"] = [*older["entries"][key]["omitted"], "visibility.vis_face"]
    assert S.look_of(older, "C_HAYUN") == ({"text": HAYUN_NO_FACE}, {**S.look_of(built, "C_HAYUN")[1],
                                                                       "faceHiddenBy": ["undecided"]})
    older["entries"][key]["omitted"] = ["shared.skin"]  # an omitted look fact is no rule
    assert S.look_of(older, "C_HAYUN")[0] == {"text": HAYUN}


def test_every_reason_for_the_face_is_recorded_in_order():
    built = package("veiled")
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    both_ways = {**copy.deepcopy(built), "undecidedRules": {key: ["vis_other"]}}
    assert S.look_of(both_ways, "C_HAYUN", face_hidden=True)[1]["faceHiddenBy"] == ["source", "rule", "undecided"]


def test_a_look_of_face_words_only_with_a_hidden_face_is_empty():
    assert S.look_of(package("face_only"), "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.EMPTY})
    assert S.look_of(package("approved"), "C_HAYUN", face_hidden=False)[0] is not None


@pytest.mark.parametrize("name,script_id,reason", [
    ("ko_only", "C_HAYUN", S.NO_LANGUAGE),
    ("none", "C_HAYUN", S.NOT_APPROVED),
    ("approved", "C_MIRA", S.NOT_APPROVED),
    ("approved", "C_NOBODY", S.NO_RECORD),
])
def test_an_id_with_no_usable_approved_look_says_why(name, script_id, reason):
    assert S.look_of(package(name), script_id) == (None, {"id": script_id, "reason": reason})


def test_a_record_with_no_states_or_a_state_it_does_not_have_is_not_a_person():
    built = package("approved")
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    group = copy.deepcopy(built)
    group["entries"][key]["kind"] = "group"
    assert S.look_of(group, "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.NOT_A_PERSON})
    lost = copy.deepcopy(built)
    lost["lookup"]["C_HAYUN"]["stateKey"] = "st_missing"
    assert S.look_of(lost, "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.NOT_A_PERSON})
    unapproved = copy.deepcopy(built)
    unapproved["lookup"]["C_HAYUN"]["approved"] = "yes"  # only True counts
    assert S.look_of(unapproved, "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.NOT_APPROVED})
    gone = copy.deepcopy(built)
    del gone["entries"][key]
    assert S.look_of(gone, "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.NOT_APPROVED})
    for item in (None, {}, {"recordKey": ""}, "C_HAYUN"):
        odd = {**copy.deepcopy(built), "lookup": {"C_HAYUN": item}}
        assert S.look_of(odd, "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.NO_RECORD})


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_every_id_of_the_links_is_answered_once_sorted_with_a_look_or_its_reason():
    built = package("approved")
    found, fallback = S.looks_of(built, {"C_MIRA"})
    assert list(found) == ["C_HAYUN"]
    assert found["C_HAYUN"] == {"text": HAYUN, "source": S.look_of(built, "C_HAYUN")[1]}
    ids = sorted(built["lookup"])
    assert [f["id"] for f in fallback] == [i for i in ids if i != "C_HAYUN"]
    assert all(f["reason"] == S.NOT_APPROVED for f in fallback)
    hidden, _ = S.looks_of(built, {"C_HAYUN"})
    assert hidden["C_HAYUN"]["text"] == HAYUN_NO_FACE and hidden["C_HAYUN"]["source"]["faceHiddenBy"] == ["source"]
    assert S.looks_of({"lookup": {"": {}, 3: {}}}) == ({}, [])


def test_the_same_package_gives_the_same_answer_byte_for_byte():
    one = json.dumps(S.answer(found=S.looks_of(package("approved"))[0]), sort_keys=True)
    two = json.dumps(S.answer(found=S.looks_of(package("approved"))[0]), sort_keys=True)
    assert one == two


def test_the_answer_has_every_key_and_shares_nothing_given():
    found, fallback = {"A": {"text": "x."}}, [{"id": "B", "reason": "no_record"}]
    out = S.answer(found=found, fallback=fallback)
    assert tuple(out) == S.ANSWER_KEYS
    assert out == {"schema": "rc4.sheet_from_record.v1", "language": "en", "refused": None, "looks": found,
                   "fallback": fallback}
    assert out["looks"] is not found and out["fallback"] is not fallback
    assert S.answer(refused="OFF") == {"schema": S.SCHEMA, "language": "en", "refused": "OFF", "looks": {},
                                       "fallback": []}


def test_the_language_is_c06_s_one_named_choice():
    assert S.answer()["language"] == L.LOOK_LANGUAGE == "en"


def test_c06_s_parts_are_unchanged_by_their_move_into_parts_of():
    assert L.parts_of({"hairColour": {"en": "black"}, "marks": [{"en": "a"}, {"en": " b "}]}) == (
        {"hairColour": "black", "marks": "a, b"}, None)
    assert L.parts_of({"hairColour": {"ko": "흑발"}}) == (None, L.NO_LANGUAGE)
    assert L.parts_of({"marks": [{"en": "a"}, {"ko": "b"}]}) == (None, L.NO_LANGUAGE)
    assert L.parts_of({}) == (None, L.EMPTY)


# --- the reads (the service) --------------------------------------------------------------------------------------------


class Runs:
    """The run service the route hands the reads: the run (for C-07's reader) and the identity records."""

    def __init__(self, hidden=(), broken=False):
        self.run = {"script": script(), "source": {"s3Key": "texts/run-1.txt"}, "paragraphSplit": "blank"}
        self.hidden, self.broken, self.calls = set(hidden), broken, []

    async def get_run(self, project_id, run_id):
        self.calls.append(("run", project_id, run_id))
        return copy.deepcopy(self.run)

    async def list_identity_records(self, project_id):
        self.calls.append(("identity", project_id))
        if self.broken:
            raise RuntimeError("down")
        return {h: {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]} for h in self.hidden}


def open_gate(monkeypatch, name="approved", *, records_on=True, projects="p1", fault=None):
    """The Step 3 gate as given, the run's text readable, the package built from episode ``name``'s store."""
    from tests.test_rc4_render_c07_pins import StoreAt

    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", projects)
    seen = {"texts": []}

    async def download(key):
        seen["texts"].append(key)
        return "\n\n".join(PARAGRAPHS)

    monkeypatch.setattr(pins_svc, "download_text_object", download)
    monkeypatch.setattr(pins_svc, "_store", lambda: StoreAt(episode(name).store, seen, broken=fault == "store"))
    return seen


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
@pytest.mark.asyncio
async def test_the_reads_answer_each_approved_look_through_c07_s_gated_reader(monkeypatch):
    seen = open_gate(monkeypatch)
    runs = Runs()
    out = await svc.sheet_looks(runs, "p1", "run-1")
    assert out["refused"] is None and out["looks"]["C_HAYUN"]["text"] == HAYUN
    ids = [f["id"] for f in out["fallback"]]
    assert ids == sorted(ids) and ids and "C_HAYUN" not in ids
    assert runs.calls == [("run", "p1", "run-1"), ("identity", "p1")]
    assert seen["texts"] == ["texts/run-1.txt"] and len(seen["roots"]) == 1


@pytest.mark.asyncio
async def test_the_source_s_hidden_face_reaches_the_answer(monkeypatch):
    open_gate(monkeypatch)
    out = await svc.sheet_looks(Runs(hidden={"C_HAYUN"}), "p1", "run-1")
    assert out["looks"]["C_HAYUN"]["text"] == HAYUN_NO_FACE
    assert out["looks"]["C_HAYUN"]["source"]["faceHiddenBy"] == ["source"]


@pytest.mark.asyncio
@pytest.mark.parametrize("records_on,projects,refused", [
    (False, "p1", K.OFF),
    (True, "other", K.NOT_OPTED_IN),
    (True, "IvPqLgt2BOLTYtxQHMAu", K.NOT_OPTED_IN),
])
async def test_the_step3_gate_refuses_before_anything_is_read(monkeypatch, records_on, projects, refused):
    project = "IvPqLgt2BOLTYtxQHMAu" if "Iv" in projects else "p1"
    seen = open_gate(monkeypatch, records_on=records_on, projects=projects)
    runs = Runs()
    assert await svc.sheet_looks(runs, project, "run-1") == S.answer(refused=refused)
    assert runs.calls == [] and seen["texts"] == [] and "roots" not in seen


@pytest.mark.asyncio
async def test_a_package_read_that_fails_answers_no_look(monkeypatch):
    open_gate(monkeypatch, fault="store")
    out = await svc.sheet_looks(Runs(), "p1", "run-1")
    assert out == S.answer(refused=pins_svc.pins.READ_FAILED)


@pytest.mark.asyncio
async def test_identity_records_that_cannot_be_read_answer_no_look(monkeypatch, caplog):
    open_gate(monkeypatch)
    with caplog.at_level(logging.WARNING):
        out = await svc.sheet_looks(Runs(broken=True), "p1", "run-1")
    assert out == S.answer(refused=S.IDENTITY_UNREADABLE)
    assert "[RC4-SHEET] the identity records of run run-1 could not be read" in caplog.text
    assert [bool(r.exc_info) for r in caplog.records if r.name == svc.__name__] == [True]


@pytest.mark.asyncio
async def test_looks_that_cannot_be_made_answer_no_look(monkeypatch, caplog):
    open_gate(monkeypatch)

    def broken(*args, **kwargs):
        raise KeyError("lookup")

    monkeypatch.setattr(S, "looks_of", broken)
    with caplog.at_level(logging.WARNING):
        out = await svc.sheet_looks(Runs(), "p1", "run-1")
    assert out == S.answer(refused=S.BUILD_FAILED)
    assert "[RC4-SHEET] the sheet looks of run run-1 could not be made" in caplog.text
    assert [bool(r.exc_info) for r in caplog.records if r.name == svc.__name__] == [True]
    assert "하윤" not in caplog.text and "black" not in caplog.text


# --- where it may read from -------------------------------------------------------------------------------------------


def test_the_looks_read_the_package_only_through_c07_s_gated_reader():
    """A19-D7 / RR1-I1 / RR1-I2: no store, no package import and no read of the store's own in C-12's modules."""
    for rel in ("core/rc4_sheet_from_record.py", "services/rc4_sheet_from_record.py", "api/routes/rc4_sheet_looks.py"):
        text = (APP / rel).read_text(encoding="utf-8")
        tree = ast.parse(text)
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names} | {
            n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert not imported & {"rc3_step3_store", "rc3_step3_package", "app.services.rc3_step3_store",
                               "app.core.rc3_step3_package", "firestore"}, rel
        assert "read_for_package" not in text and "build_for_episode" not in text, rel
    service = (APP / "services/rc4_sheet_from_record.py").read_text(encoding="utf-8")
    assert "rc4_render_pins.package_for(runs, project_id, run_id)" in service
    core = ast.parse((APP / "core/rc4_sheet_from_record.py").read_text(encoding="utf-8"))
    assert {n.module for n in ast.walk(core) if isinstance(n, ast.ImportFrom)} <= {"__future__", "typing", "app.core"}


def test_the_switch_is_off_by_default_in_no_profile_and_recorded():
    from app.core import rc3_env_config as env
    from tests.contracts.switch_matrix.registry import NOT_REACHED, SWITCHES

    assert Settings.model_fields["rc4_sheet_from_record_enabled"].default is False
    assert Settings(_env_file=None).rc4_sheet_from_record_enabled is False
    assert "rc4_sheet_from_record_enabled" in env.EXTRA_KEYS
    line = next(s for s in SWITCHES if s.name == "rc4_sheet_from_record_enabled")
    assert line.stream == "C" and set(line.needs) == {"rc3_step3_foundation_enabled", "rc3_step3_records_enabled"}
    assert "rc4_sheet_from_record_enabled" in NOT_REACHED
    from app.core.rc3_profiles import PROFILE_KEYS

    assert "rc4_sheet_from_record_enabled" not in PROFILE_KEYS
