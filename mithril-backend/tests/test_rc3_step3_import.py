"""Step 3 M1-5 (S3-109): records from what exists, planned (``app/core/rc3_step3_import.py``).

The plan is ``docs/audit/M1_5_IMPORT_PLAN_2026-11-26.md``, approved by the owner on 2026-11-26. Its criteria:

- A7: no existing card or background record is modified, shown by a before-and-after comparison;
- a second run plans nothing;
- every fact is a suggestion, and none is approved;
- the plan uses M1-4's resolver, so it asks a question instead of matching on a loose name.

The glossaries are the two stored runs of one episode (``fixtures/rc3_source_checks``) and the rows of the 2026-11-20 run.
The 2026-11-20 run also gives the recorded cards (``fixtures/rc3_step3_regression``). All of them are read only. Nothing
recorded holds a sheet link or an identity record. Those below are **hand-made**, written before the code, as M1-4's
``REPLAYS`` were. So are the expected outcomes ``S1`` to ``S6`` (the plan's section 5).
"""

from __future__ import annotations

import ast
import copy
import functools
import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core import rc3_direction
from app.core import rc3_step3_import as imp
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as store
from app.core import rc3_step3_versions as versions

APP = Path(__file__).resolve().parents[1] / "app"
FIXTURES = Path(__file__).parent / "fixtures"
PROJECT = "proj1"
FROZEN = "IvPqLgt2BOLTYtxQHMAu"


def _glossary_of(name):
    return json.loads((FIXTURES / "rc3_source_checks" / name).read_text(encoding="utf-8"))["glossary"]


RECORDED = json.loads((FIXTURES / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8"))
A = _glossary_of("sabangsin_paid_check.json")
B = _glossary_of("sabangsin_runtime_444b36b9.json")


def _rows(run):
    """The 2026-11-20 rows as a glossary: rows of one name and type are one entity. No age and no role was recorded."""
    out = []
    for row in RECORDED[run]["glossaryRowsAsSent"]:
        if not out or (out[-1]["name"], out[-1]["type"]) != (row["name"], row["type"]):
            out.append({"name": row["name"], "type": row["type"], "variants": []})
        out[-1]["variants"].append({"id": row["id"]})
    return out


NOV20 = _rows("run1")


def recorded_cards():
    """The 8 recorded cards as the documents Step 3 keeps (``useRc3Sheets.ts`` 384-398): 5 props and 3 backgrounds, each
    drawn once, with the document IDs ``tests/test_rc3_step3_regression.py`` gives them."""
    props, backgrounds = [], []
    for n, card in enumerate(RECORDED["cards"]):
        image = f"https://example.invalid/sheets/{card['id']}.png"
        if card["kind"] == "background":
            backgrounds.append({"id": f"bg{n}", "name": card["label"], "description": card["description"],
                                "matchedLocationId": card["id"], "angles": [{"angle": "medium", "imageRef": image}]})
        else:
            props.append({"id": f"p{n}", "name": card["id"], "category": "object" if card["kind"] == "item" else "character",
                          "description": card["description"], "descriptionKo": "", "appearingClips": [],
                          "designSheetImageRef": image, "sheetDrawnAt": 1000 + n})
    return props, backgrounds


def cards_for(glossary, prefix="c", drawn=True):
    """One card for each ID of a glossary, as the page makes them: props for characters and items, backgrounds for places."""
    props, backgrounds = [], []
    for entity in glossary:
        for variant in entity["variants"]:
            image = f"https://example.invalid/{variant['id']}.png" if drawn else ""
            if entity["type"] == "LOCATION":
                backgrounds.append({"id": f"{prefix}_{variant['id']}", "name": entity["name"], "description": "",
                                    "matchedLocationId": variant["id"], "angles": []})
            else:
                props.append({"id": f"{prefix}_{variant['id']}", "name": variant["id"],
                              "category": "character" if entity["type"] == "CHARACTER" else "object",
                              "description": variant.get("description", ""), "descriptionKo": "", "appearingClips": [],
                              "designSheetImageRef": image})
    return props, backgrounds


def code(call, *args, **kwargs):
    with pytest.raises(imp.ImportRefused) as caught:
        call(*args, **kwargs)
    return caught.value.code


def run(glossary=(), **given):
    return imp.plan(given.pop("project", PROJECT), glossary=list(glossary), **given)


def mutable_ids(value, out=None):
    """The ``id`` of every dict and list inside ``value``."""
    out = set() if out is None else out
    if isinstance(value, dict):
        out.add(id(value))
        for v in value.values():
            mutable_ids(v, out)
    elif isinstance(value, list):
        out.add(id(value))
        for v in value:
            mutable_ids(v, out)
    return out


# --- 5.1: refusals, reading copies, digests, purity ----------------------------------------------


@pytest.mark.parametrize("project", [None, 5, "", " proj1", "a/b", "x" * 129, "__proj__", "프로젝트"])
def test_a_project_is_named_by_its_id(project):
    assert code(imp.plan, project, glossary=A) == "PROJECT"


def test_the_frozen_evidence_project_is_never_imported_whatever_it_is_given():
    assert imp.FROZEN == frozenset({FROZEN})
    props, backgrounds = cards_for(A)
    for given in ({"glossary": A}, {"glossary": [], "cards": props, "backgrounds": backgrounds}, {"glossary": None}):
        assert code(imp.plan, FROZEN, **given) == "FROZEN"


def test_an_empty_project_plans_nothing_and_says_what_it_read():
    plan = run([])
    assert plan == {"schema": imp.SCHEMA, "project": PROJECT, "by": imp.IMPORTER, "read": plan["read"], "requests": [],
                    "links": [], "placed": [], "sheets": [], "questions": [], "heldBack": [], "skipped": [], "unread": [],
                    "notes": []}
    assert set(plan["read"]) == set(imp.INPUTS)
    assert plan["read"]["glossary"] == hashlib.sha256(b"[]").hexdigest()


def test_the_digest_of_a_copy_is_its_canonical_json():
    value = {"b": [1, "나린"], "a": {"y": None, "x": 1.5}}
    text = '{"a":{"x":1.5,"y":null},"b":[1,"나린"]}'
    assert imp.digest(value) == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert imp.digest({"a": {"x": 1.5, "y": None}, "b": [1, "나린"]}) == imp.digest(value)  # the order of keys is nothing
    when = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
    assert imp.digest({"at": when}) == imp.digest({"at": {"isoformat": when.isoformat()}})
    assert imp.digest({"raw": b"\x01"}) == imp.digest({"raw": {"bytes": "01"}})
    assert imp.digest({"x": object()}) is None
    assert imp.digest({1: "a", "b": 2}) is None  # keys of two kinds cannot be sorted
    assert imp.digest("\ud800") is not None  # a lone surrogate is still a copy that was read


def test_a_copy_that_is_no_json_is_named_and_still_read_as_far_as_it_is_one():
    props, _ = cards_for(A)
    props[0]["createdAt"] = object()
    plan = run(A, cards=props)
    assert plan["read"]["cards"] is None
    assert {"source": "cards", "at": "", "why": "NOT_JSON"} in plan["unread"]


@pytest.mark.parametrize("glossary, unread", [
    ("x", [{"source": "glossary", "at": "", "why": "NOT_A_LIST"}]),
    (None, [{"source": "glossary", "at": "", "why": "NOT_A_LIST"}]),
    ([5], [{"source": "glossary", "at": "0", "why": "NOT_AN_OBJECT"}]),
    ([{"name": "나린", "type": "CHARACTER"}], [{"source": "glossary", "at": "0", "why": "NO_VARIANTS"}]),
    ([{"name": "나린", "type": "CHARACTER", "variants": [{"id": " "}, 3, {"id": "C_A"}]}],
     [{"source": "glossary", "at": "0.0", "why": "NO_ID"}, {"source": "glossary", "at": "0.1", "why": "NO_ID"}]),
])
def test_a_glossary_that_is_not_one_is_named_where_it_is_not(glossary, unread):
    plan = imp.plan(PROJECT, glossary=glossary)
    assert [u for u in plan["unread"] if u["source"] == "glossary"] == unread


def test_the_previous_glossary_is_named_where_it_is_not_one_and_may_be_absent():
    assert run(A, previous=None)["unread"] == []
    assert run(A, previous="x")["unread"] == [{"source": "previous", "at": "", "why": "NOT_A_LIST"}]
    assert run(A, previous=[{"variants": [{}]}])["unread"] == [{"source": "previous", "at": "0.0", "why": "NO_ID"}]


def test_a_card_that_is_not_one_is_named_and_used_for_nothing():
    good = {"id": "ok", "name": "C_A", "category": "character", "designSheetImageRef": "x"}
    junk = [
        ("not an object", 7, "NOT_AN_OBJECT"),
        ("no id", {"name": "C_B", "category": "character"}, "NO_ID"),
        ("blank id", {"id": " ", "name": "C_B", "category": "character"}, "NO_ID"),
        ("padded id", {"id": " p1", "name": "C_B", "category": "character"}, "NO_ID"),
        ("links not a list", {"id": "p2", "name": "C_B", "category": "character", "rc3Aliases": "C_C"}, "ALIASES"),
        ("no category", {"id": "p3", "name": "C_B"}, "CATEGORY"),
        ("other category", {"id": "p4", "name": "C_B", "category": "creature"}, "CATEGORY"),
        ("no key", {"id": "p5", "name": " ", "category": "object", "rc3Aliases": ["", 3]}, "NO_KEY"),
    ]
    for _, card, why in junk:
        plan = run([], cards=[good, card])
        assert [u["why"] for u in plan["unread"]] == [why]
        if why not in ("NOT_AN_OBJECT", "NO_ID"):
            assert plan["unread"][0]["at"] == card["id"]
    twice = run([], cards=[good, {**good, "name": "C_Z"}])
    assert twice["unread"] == [{"source": "card", "at": "ok", "why": "ID_TWICE"}]
    assert run([], cards="x")["unread"] == [{"source": "card", "at": "", "why": "NOT_A_LIST"}]


def test_an_unreadable_card_with_no_id_is_named_by_what_it_holds_not_by_where_it_stands():
    bad = [{"name": "C_B", "category": "character"}, 7]
    one, two = run([], cards=bad), run([], cards=bad[::-1])
    assert one["unread"] != [] and sorted(map(str, one["unread"])) == sorted(map(str, two["unread"]))
    assert all(u["at"].startswith("#") for u in one["unread"])


def test_a_background_needs_only_an_id_to_be_read():
    plan = run([], backgrounds=[{"id": "b1"}, {"name": "x"}, {"id": "b2", "rc3Aliases": "L_A"}])
    assert [(u["source"], u["why"]) for u in plan["unread"]] == [("background", "NO_ID"), ("background", "ALIASES")]


@pytest.mark.parametrize("record, why", [
    ([], "NOT_AN_OBJECT"),
    ({"inheritsFrom": 5}, "FIELDS"),
    ({"ageNote": 8}, "FIELDS"),
    ({"constraints": "face_hidden"}, "FIELDS"),
    ({"constraints": [{"kind": "face_shown"}]}, "FIELDS"),
    ({"constraints": [{"kind": "face_hidden", "note": 3}]}, "FIELDS"),
    ({"constraints": ["face_hidden"]}, "FIELDS"),
])
def test_an_identity_record_that_is_not_one_in_any_field_is_used_for_nothing(record, why):
    plan = run([], identity={"C_A": record, "C_B": {"ageNote": "8살"}})
    assert plan["unread"] == [{"source": "identity", "at": "C_A", "why": why}]


def test_identity_records_are_read_by_their_id_in_one_form():
    plan = run([], identity={" ": {}, "C_A": {}, "C_A ": {}, 5: {}})
    # Keys of two kinds are no JSON, so the copy has no digest; it is still read as far as it can be.
    assert sorted((u["at"][:1] if u["why"] == "NO_ID" else u["at"], u["why"]) for u in plan["unread"]) == [
        ("", "NOT_JSON"), ("#", "NO_ID"), ("#", "NO_ID"), ("C_A", "ID_TWICE")]
    assert run([], identity=["C_A"])["unread"] == [{"source": "identity", "at": "", "why": "NOT_AN_OBJECT"}]


def test_what_step3_holds_must_be_records_and_links_or_nothing_is_planned():
    record, link = resolver.record_from_entry(resolver.entries(A)[0], project_id=PROJECT, taken=())
    good = {"record": record, "link": link}
    plan = run(A, known=[good])
    # 나린 is held. Since a person is known, another name is asked, not made (M1-4); the prop is the first of its kind.
    assert {p["id"] for p in plan["placed"] if p["how"] == "held"} == {"C_NARIN_PRESENT", "C_NARIN_CHILD"}
    assert [r["content"]["kind"] for r in plan["requests"]] == ["prop"]
    broken_record = copy.deepcopy(good)
    broken_record["record"]["kind"] = "ghost"
    broken_link = copy.deepcopy(good)
    broken_link["link"]["ids"][0]["by"] = "model:step1"
    series = copy.deepcopy(good)
    series["link"]["seriesRecord"] = {"confirmedVersion": 1, "by": "owner:u1", "at": "2026-11-26T00:00:00Z"}
    for known in ([broken_record], [broken_link], [series], [good, good], [{"record": record}], "x", [5]):
        assert code(run, A, known=known) == "KNOWN"


@pytest.mark.parametrize("taken", ["chr_1", b"chr_1", 5, [5]])
def test_every_key_ever_used_is_a_list_of_keys(taken):
    assert code(run, A, taken=taken) == "TAKEN"


@pytest.mark.parametrize("answers", ["x", 5])
def test_the_answer_log_is_a_list(answers):
    assert code(run, A, answers=answers) == "LOG"


def test_nothing_given_is_changed_and_nothing_handed_out_is_given():
    props, backgrounds = cards_for(A)
    given = {"glossary": A, "previous": B, "cards": props, "backgrounds": backgrounds,
             "identity": {"C_NARIN_CHILD": {"ageNote": "8살", "constraints": [{"kind": "face_hidden"}]}}}
    before = copy.deepcopy(given)
    plan = imp.plan(PROJECT, **given)
    assert given == before
    assert not mutable_ids(plan) & mutable_ids(given)


def test_the_module_reads_only_the_pure_modules_and_nothing_reads_it():
    tree = ast.parse((APP / "core" / "rc3_step3_import.py").read_text(encoding="utf-8"))
    imported = {f"{n.module}.{a.name}" if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(tree)
                if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert imported == {
        "__future__.annotations", "copy", "hashlib", "json", "re", "unicodedata", "collections.abc.Iterable",
        "collections.abc.Mapping", "typing.Any", "app.core.rc3_step3_facts", "app.core.rc3_step3_records",
        "app.core.rc3_step3_resolver", "app.core.rc3_step3_records.RecordError"}
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree)
              if isinstance(n, ast.Call)}
    assert not called & {"open", "now", "utcnow", "today", "time", "getenv", "print", "input", "exec", "eval", "urlopen",
                         "random", "uuid4", "sleep"}
    private = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr.startswith("_")
               and getattr(n.value, "id", "") in ("facts", "records", "resolver")}
    assert private == set()  # only the public functions of M1-1 to M1-4
    sources = {p.relative_to(APP).as_posix(): p.read_text(encoding="utf-8") for p in APP.rglob("*.py")}
    assert "core/rc3_step3_import.py" in sources
    # First records (M1V-D1, CD-79) is the one reader: it plans with ``plan`` and meets M1-7's conditions C1-C10.
    assert {place for place, text in sources.items() if "rc3_step3_import" in text} <= {
        "core/rc3_step3_import.py", "services/rc3_step3_first_records.py"}


# --- 5.2: phase 1, the current glossary; cards; sheet links ------------------------------------------


def created(plan):
    """The records a plan creates, by their name and kind: ``{(name, kind): content}``."""
    return {(r["content"]["names"]["display"]["ko"], r["content"]["kind"]): r["content"]
            for r in plan["requests"] if r["kind"] == "create"}


def sheet_of(plan, script_id):
    """The card a planned record names as the sheet of the state (or prop) an ID stands for, or None."""
    (placed,) = [p for p in plan["placed"] if p["id"] == script_id]
    content = next(r["content"] for r in plan["requests"] if r["kind"] == "create" and r["recordKey"] == placed["recordKey"])
    if placed["stateKey"] is None:
        return (content["sheet"] or {}).get("cardId")
    state = next(s for s in content["states"] if s["stateKey"] == placed["stateKey"])
    return (state["sheet"] or {}).get("cardId")


def codes(plan):
    return [n["code"] for n in plan["notes"]]


def card(card_id, name, *aliases, category="character", drawn=True):
    out = {"id": card_id, "name": name, "category": category, "designSheetImageRef": "https://example.invalid/x.png" if drawn else ""}
    return {**out, "rc3Aliases": list(aliases)} if aliases else out


def test_s1_glossary_a_with_its_own_cards():
    props, backgrounds = cards_for(A)
    plan = run(A, cards=props, backgrounds=backgrounds)
    made = created(plan)
    assert sorted(made) == [("나린", "person"), ("나린의 핸드폰", "prop"), ("남자아이의 형", "person"), ("백은호", "person")]
    assert [len(made[(n, "person")]["states"]) for n in ("나린", "백은호", "남자아이의 형")] == [2, 2, 1]
    assert len(plan["sheets"]) == 6 and plan["questions"] == []
    for entity in A:
        if entity["type"] != "LOCATION":
            for variant in entity["variants"]:
                assert sheet_of(plan, variant["id"]) == f"c_{variant['id']}"
    assert sorted((s["what"], s["id"], s["cardId"] or "") for s in plan["skipped"]) == [
        ("place", "L_DREAM_OUTDOORS", ""), ("place", "L_DREAM_OUTDOORS", "c_L_DREAM_OUTDOORS"),
        ("place", "L_NARIN_STUDIO_APARTMENT", ""), ("place", "L_NARIN_STUDIO_APARTMENT", "c_L_NARIN_STUDIO_APARTMENT")]
    assert all(s["why"] == "D-2" for s in plan["skipped"])
    assert len(plan["links"]) == 4 and {p["how"] for p in plan["placed"]} == {"new"}
    assert [r["kind"] for r in plan["requests"]] == ["create"] * 4
    assert plan["heldBack"] == [] and plan["unread"] == [] and plan["notes"] == []


def test_s4_the_rows_of_20_november_with_the_eight_recorded_cards():
    props, backgrounds = recorded_cards()
    plan = run(NOV20, cards=props, backgrounds=backgrounds)
    made = created(plan)
    assert sorted(made) == [("나린", "person"), ("나린의 핸드폰", "prop"), ("백은호", "person")]
    # No age was recorded: two states each, labelled by the name and numbered, of no age.
    assert [(s["label"], s["ageCategory"]) for s in made[("나린", "person")]["states"]] == [
        ({"ko": "나린"}, None), ({"ko": "나린 (2)"}, None)]
    assert len(plan["sheets"]) == 5 and plan["questions"] == []
    assert {sheet_of(plan, i) for i in ("C_NARIN_CHILD", "C_NARIN_PRESENT", "C_EUNHO_CHILD", "C_EUNHO_PRESENT",
                                        "I_NARIN_HANDPHONE")} == {"p0", "p1", "p2", "p3", "p7"}
    assert sorted((s["id"], s["cardId"] or "") for s in plan["skipped"]) == [
        ("L_NARIN_ROOM", ""), ("L_NARIN_ROOM", "bg5"), ("L_NEW_DREAMSCAPE_PAST", "bg4"),
        ("L_NEW_HALLWAY_NARIN_APARTMENT", "bg6")]


def test_phase_1_places_exactly_what_m1_4_says_and_nothing_else():
    for glossary in (A, B, NOV20):
        props, _ = cards_for(glossary)
        plan = run(glossary, cards=props)
        said = resolver.resolve(resolver.entries(glossary), [])
        assert [p for p in plan["placed"] if p["how"] != "new"] == []
        new_ids = [v["id"] for entry in said["new"] for v in entry["ids"]]
        assert [p["id"] for p in plan["placed"]] == new_ids
        assert [q["question"] for q in plan["questions"]] == said["questions"]
        for entry, request in zip(said["new"], [r for r in plan["requests"] if r["kind"] == "create"], strict=True):
            record, link = resolver.record_from_entry(entry, project_id=PROJECT, taken=(), by=imp.IMPORTER)
            # The same record M1-4 makes, but for the sheets the cards add, and the same link.
            plain = copy.deepcopy(request["content"])
            for state in plain.get("states") or []:
                state["sheet"] = None
            if "sheet" in plain:
                plain["sheet"] = None
            assert plain["recordKey"] == record["recordKey"] and plain == {**record, "recordKey": plain["recordKey"]}
            assert next(x for x in plan["links"] if x["recordKey"] == record["recordKey"]) == link


def test_a_sheet_link_puts_the_id_on_the_state_of_the_card_it_was_linked_to():
    linked = card("old", "C_NARIN_CHILD", "C_NARIN_PRETEEN")
    plan = run(B, cards=[linked])
    (placed,) = [p for p in plan["placed"] if p["how"] == "sheet_link"]
    pre_teen = next(p for p in plan["placed"] if p["id"] == "C_NARIN_PRETEEN")
    assert placed == {"id": "C_NARIN_CHILD", "recordKey": pre_teen["recordKey"], "stateKey": pre_teen["stateKey"],
                      "how": "sheet_link", "from": "script"}
    assert sheet_of(plan, "C_NARIN_PRETEEN") == "old" and sheet_of(plan, "C_NARIN_CHILD") == "old"
    link = next(x for x in plan["links"] if x["recordKey"] == pre_teen["recordKey"])
    assert {"id": "C_NARIN_CHILD", "stateKey": pre_teen["stateKey"], "from": "script", "by": imp.IMPORTER} in link["ids"]
    # Decision 11: an ID a glossary lists, the one before included, came from a glossary.
    assert [p["from"] for p in run(B, previous=A, cards=[linked])["placed"] if p["how"] == "sheet_link"] == ["glossary"]


def test_a_sheet_link_never_places_an_id_the_glossary_lists_or_the_owner_answered_about():
    two = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N1", "ageCategory": "pre_teen"}]},
           {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N2", "ageCategory": "pre_teen"}]},
           {"name": "백은호", "type": "CHARACTER", "variants": [{"id": "C_E", "ageCategory": "pre_teen"}]}]
    plan = run(two, cards=[card("x", "C_E", "C_N1")])
    assert [p["id"] for p in plan["placed"]] == ["C_E"]  # C_N1 stays a question of the glossary's
    (question,) = [q for q in plan["questions"] if q["question"]["ids"][0]["id"] == "C_N1"]
    e = next(p for p in plan["placed"] if p["id"] == "C_E")
    assert question["cardIds"] == ["x"]
    assert question["hints"] == [{"recordKey": e["recordKey"], "stateKey": e["stateKey"], "why": "sheet_link"}]
    answers = [{"id": "C_OLD", "name": "", "type": "CHARACTER", "ageCategory": None, "answer": "not_same",
                "recordKey": "chr_zzz", "stateKey": None, "by": "owner:u1", "at": "2026-11-26T00:00:00Z"}]
    plan = run(B, cards=[card("x", "C_NARIN_PRESENT", "C_OLD")], answers=answers)
    assert [p for p in plan["placed"] if p["how"] == "sheet_link"] == []
    assert {"code": "SHEET_LINK_ANSWERED", "id": "C_OLD", "cardId": "x"} in plan["notes"]


def test_one_id_two_cards_link_to_different_states_is_placed_nowhere():
    plan = run(B, cards=[card("x", "C_NARIN_PRESENT", "C_OLD"), card("y", "C_NARIN_PRETEEN", "C_OLD")])
    assert [p for p in plan["placed"] if p["how"] == "sheet_link"] == []
    assert {"code": "SHEET_LINK_SPLIT", "id": "C_OLD", "cardIds": ["x", "y"]} in plan["notes"]
    # Each card is still the sheet of its own state.
    assert sheet_of(plan, "C_NARIN_PRESENT") == "x" and sheet_of(plan, "C_NARIN_PRETEEN") == "y"


def test_a_card_of_another_kind_or_of_two_things_is_nobodys_sheet():
    plan = run(B, cards=[card("x", "I_NARIN_CELLPHONE"), card("y", "C_NARIN_PRESENT", "C_NARIN_PRETEEN", "C_OLD")])
    assert plan["sheets"] == [] and [p for p in plan["placed"] if p["how"] == "sheet_link"] == []
    assert set(codes(plan)) == {"CARD_KIND", "CARD_SPLIT"}


@pytest.mark.parametrize("drawn, placed", [((True, True), None), ((True, False), "a"), ((False, True), "b"),
                                           ((False, False), None)])
def test_two_cards_for_one_state_give_it_a_sheet_only_where_the_page_and_direction_agree(drawn, placed):
    plan = run(B, cards=[card("a", "C_NARIN_PRESENT", drawn=drawn[0]), card("b", "C_NARIN_PRESENT", drawn=drawn[1])])
    assert sheet_of(plan, "C_NARIN_PRESENT") == placed
    (note,) = [n for n in plan["notes"] if n["code"] == "CARD_TWICE"]
    assert note["cardIds"] == ["a", "b"] and note["placedCardId"] == placed


def test_a_card_with_no_picture_that_no_id_reaches_is_noted_and_one_the_glossary_asks_about_waits():
    plan = run(B, cards=[card("u", "C_GONE", drawn=False)])
    assert {"code": "CARD_UNREACHED", "cardId": "u", "ids": ["C_GONE"]} in plan["notes"]
    nameless = [{"name": "", "type": "CHARACTER", "variants": [{"id": "C_X", "ageCategory": "pre_teen"}]}]
    plan = run(nameless, cards=[card("w", "C_X")])
    assert plan["sheets"] == [] and plan["notes"] == [] and plan["questions"][0]["cardIds"] == ["w"]


def test_an_existing_record_is_never_given_a_sheet_and_one_it_has_is_left_alone():
    first = run(B)
    known = [{"record": r["content"], "link": next(x for x in first["links"] if x["recordKey"] == r["recordKey"])}
             for r in first["requests"]]
    plan = run(B, known=known, cards=[card("x", "C_NARIN_PRESENT")])
    assert plan["requests"] == [] and plan["links"] == [] and plan["sheets"] == []
    (held,) = plan["heldBack"]
    assert held["what"] == "sheet" and held["why"] == "EXISTING_RECORD" and held["cardId"] == "x"
    assert held["id"] == "C_NARIN_PRESENT"


def test_the_order_of_the_cards_changes_nothing():
    props, backgrounds = cards_for(A)
    extra = [card("z1", "C_NARIN_PRESENT", "C_OLD1"), card("z2", "C_GONE", drawn=False), card("z3", "C_NARIN_CHILD")]
    one = run(B, previous=A, cards=props + extra, backgrounds=backgrounds)
    two = run(B, previous=A, cards=(props + extra)[::-1], backgrounds=backgrounds[::-1])
    assert {k: v for k, v in one.items() if k != "read"} == {k: v for k, v in two.items() if k != "read"}


# --- 5.3: phase 2, the cards no current ID reaches -----------------------------------------------


def where(plan, script_id):
    """(name, age category) of the state an ID is placed on."""
    (placed,) = [p for p in plan["placed"] if p["id"] == script_id]
    content = next(r["content"] for r in plan["requests"] if r["kind"] == "create" and r["recordKey"] == placed["recordKey"])
    age = next((s["ageCategory"] for s in content.get("states") or [] if s["stateKey"] == placed["stateKey"]), None)
    return content["names"]["display"]["ko"], age


def asked_ids(plan):
    return sorted(v["id"] for q in plan["questions"] for v in q["question"]["ids"])


def test_s2_glossary_b_with_the_cards_drawn_for_a_and_the_glossary_before_it():
    props, backgrounds = cards_for(A)
    plan = run(B, previous=A, cards=props, backgrounds=backgrounds)
    assert sorted(created(plan)) == [("나린", "person"), ("나린의 핸드폰", "prop"), ("백은호", "person")]
    # Phase 1 places the sheets of the IDs both glossaries have.
    assert sheet_of(plan, "C_NARIN_PRESENT") == "c_C_NARIN_PRESENT"
    assert sheet_of(plan, "I_NARIN_CELLPHONE") == "c_I_NARIN_CELLPHONE"
    # Phase 2 attaches A's IDs by M1-4's own rule (the same name and age category), and their cards are the sheets.
    attached = [p for p in plan["placed"] if p["how"] == "attached"]
    assert [(p["id"], p["from"]) for p in attached] == [("C_NARIN_CHILD", "glossary"), ("C_EUNHO_PRESENT", "glossary"),
                                                         ("C_EUNHO_CHILD", "glossary")]
    assert where(plan, "C_NARIN_CHILD") == where(plan, "C_NARIN_PRETEEN") == ("나린", "pre_teen")
    assert where(plan, "C_EUNHO_PRESENT") == where(plan, "C_BAEK_EUNHO_PRESENT") == ("백은호", "young_adult")
    assert where(plan, "C_EUNHO_CHILD") == where(plan, "C_BAEK_EUNHO_PRETEEN") == ("백은호", "pre_teen")
    for script_id in ("C_NARIN_CHILD", "C_EUNHO_PRESENT", "C_EUNHO_CHILD"):
        assert sheet_of(plan, script_id) == f"c_{script_id}"
    assert len(plan["sheets"]) == 5
    # The one ID no record can take is asked, as a card's, and no record is made from it.
    (question,) = plan["questions"]
    assert question["source"] == "card" and question["cardIds"] == ["c_C_BOYS_BROTHER_CHILD"]
    assert question["question"]["name"] == "남자아이의 형"
    assert [(i["id"], i["why"], i["candidates"]) for i in question["question"]["ids"]] == [
        ("C_BOYS_BROTHER_CHILD", "NO_MATCH", [])]
    assert len(plan["skipped"]) == 4


def test_s2_prime_without_the_glossary_before_every_orphan_is_asked_with_nothing_to_offer():
    props, backgrounds = cards_for(A)
    plan = run(B, cards=props, backgrounds=backgrounds)
    assert sorted(created(plan)) == [("나린", "person"), ("나린의 핸드폰", "prop"), ("백은호", "person")]
    assert len(plan["sheets"]) == 2 and [p for p in plan["placed"] if p["how"] != "new"] == []
    assert asked_ids(plan) == ["C_BOYS_BROTHER_CHILD", "C_EUNHO_CHILD", "C_EUNHO_PRESENT", "C_NARIN_CHILD"]
    for q in plan["questions"]:
        assert q["source"] == "card" and q["question"]["from"] == "script" and q["question"]["name"] == ""
        assert [i["candidates"] for i in q["question"]["ids"]] == [[]]


def test_s3_as_s2_prime_with_the_pd_s_link_of_c_narin_child_s_card():
    props, backgrounds = cards_for(A)
    for p in props:
        if p["name"] == "C_NARIN_CHILD":
            p["rc3Aliases"] = ["C_NARIN_PRETEEN"]
    plan = run(B, cards=props, backgrounds=backgrounds)
    assert sorted(created(plan)) == [("나린", "person"), ("나린의 핸드폰", "prop"), ("백은호", "person")]
    assert [(p["id"], p["how"]) for p in plan["placed"] if p["how"] != "new"] == [("C_NARIN_CHILD", "sheet_link")]
    assert where(plan, "C_NARIN_CHILD") == ("나린", "pre_teen")
    assert sheet_of(plan, "C_NARIN_PRETEEN") == "c_C_NARIN_CHILD" and len(plan["sheets"]) == 3
    assert asked_ids(plan) == ["C_BOYS_BROTHER_CHILD", "C_EUNHO_CHILD", "C_EUNHO_PRESENT"]


def test_phase_2_never_makes_a_record_and_asks_what_m1_4_would_have_made():
    # A card for an item, where the glossary names no item: M1-4 would call it new. It is asked, not made.
    persons = [e for e in B if e["type"] == "CHARACTER"]
    plan = run(persons, previous=A, cards=[card("i", "I_NARIN_CELLPHONE", category="object")])
    assert [c["content"]["kind"] for c in plan["requests"]] == ["person", "person"]
    (question,) = plan["questions"]
    assert question["why"] == "NOT_IN_GLOSSARY" and question["source"] == "card" and question["cardIds"] == ["i"]
    assert question["question"]["name"] == "나린의 핸드폰" and question["question"]["type"] == "ITEM"
    # M1-4 can answer it as it stands: a "new" makes the prop.
    known = [{"record": r["content"], "link": next(x for x in plan["links"] if x["recordKey"] == r["recordKey"])}
             for r in plan["requests"]]
    done = resolver.answer(question["question"], {"answer": "new"}, known, by="owner:u1", at="2026-11-26T00:00:00Z",
                           project_id=PROJECT)
    assert [r["kind"] for r in done["records"]] == ["prop"]


def test_an_older_card_for_a_state_that_has_its_sheet_is_not_its_sheet():
    props, _ = cards_for(A)
    newer = card("n", "C_NARIN_PRETEEN")
    plan = run(B, previous=A, cards=props + [newer])
    assert sheet_of(plan, "C_NARIN_PRETEEN") == "n" and sheet_of(plan, "C_NARIN_CHILD") == "n"
    assert {"code": "SHEET_TAKEN", "recordKey": where_key(plan, "C_NARIN_CHILD"), "stateKey": state_key(plan, "C_NARIN_CHILD"),
            "cardIds": ["c_C_NARIN_CHILD"], "sheetCardId": "n"} in plan["notes"]


def where_key(plan, script_id):
    return next(p["recordKey"] for p in plan["placed"] if p["id"] == script_id)


def state_key(plan, script_id):
    return next(p["stateKey"] for p in plan["placed"] if p["id"] == script_id)


def test_an_orphan_of_a_place_in_the_glossary_before_is_skipped_with_its_card():
    previous = [{"name": "방", "type": "LOCATION", "variants": [{"id": "C_ODD"}]}]
    plan = run(B, previous=previous, cards=[card("o", "C_ODD")])
    assert {"what": "place", "id": "C_ODD", "cardId": "o", "why": "D-2"} in plan["skipped"]


# --- 5.4: identity records -----------------------------------------------------------------------

# Hand-made, before the code: what a PD could have saved on the Step 3 page (rc3_identity.clean_record's fields).
S5_IDENTITY = {"C_NARIN_CHILD": {"inheritsFrom": "C_NARIN_PRESENT", "ageNote": "8살", "constraints": []},
               "C_EUNHO_CHILD": {"inheritsFrom": None, "ageNote": "", "constraints": [{"kind": "face_hidden"}]}}


def held(plan, what):
    return [h for h in plan["heldBack"] if h["what"] == what]


def test_s5_identity_records_on_s1():
    props, backgrounds = cards_for(A)
    plan = run(A, cards=props, backgrounds=backgrounds, identity=S5_IDENTITY)
    assert len(created(plan)) == 4 and len(plan["sheets"]) == 6 and plan["questions"] == []
    narin = where_key(plan, "C_NARIN_CHILD")
    assert [(r["kind"], r["recordKey"]) for r in plan["requests"]][:2] == [("create", narin), ("change", narin)]
    (change,) = [r for r in plan["requests"] if r["kind"] == "change"]
    assert change == {"kind": "change", "recordKey": narin, "decisions": 1, "reason": imp.SUGGEST_REASON,
                      "ops": [{"op": "suggest", "where": f"states.{state_key(plan, 'C_NARIN_CHILD')}.apparentAge",
                               "text": {"ko": "8살"}}]}
    assert held(plan, "face_hidden") == [{"what": "face_hidden", "id": "C_EUNHO_CHILD", "recordKey": where_key(plan, "C_EUNHO_CHILD"),
                                          "stateKey": state_key(plan, "C_EUNHO_CHILD"), "text": None, "base": None,
                                          "cardId": None, "why": "M3"}]
    assert held(plan, "visual_reference") == [{"what": "visual_reference", "id": "C_NARIN_CHILD", "recordKey": narin,
                                               "stateKey": state_key(plan, "C_NARIN_PRESENT"), "text": None,
                                               "base": "C_NARIN_PRESENT", "cardId": None, "why": "OWNER_ONLY"}]
    assert len(plan["heldBack"]) == 2 and plan["notes"] == []
    # Nothing of it is in a record: no rule, no visual reference, no fact.
    for request in plan["requests"]:
        if request["kind"] == "create" and request["content"]["kind"] == "person":
            assert request["content"]["visibility"] == [] and request["content"]["visualReference"] is None


def test_an_age_note_without_hangul_is_english_and_notes_that_say_the_same_are_one():
    plan = run(A, identity={"C_NARIN_CHILD": {"ageNote": " 8 years old "}})
    assert [r["ops"] for r in plan["requests"] if r["kind"] == "change"] == [
        [{"op": "suggest", "where": f"states.{state_key(plan, 'C_NARIN_CHILD')}.apparentAge", "text": {"en": "8 years old"}}]]
    linked = card("old", "C_NARIN_CHILD", "C_NARIN_PRETEEN")
    same = run(B, cards=[linked], identity={"C_NARIN_CHILD": {"ageNote": "8살"}, "C_NARIN_PRETEEN": {"ageNote": "8살 "}})
    assert [len(r["ops"]) for r in same["requests"] if r["kind"] == "change"] == [1]


def test_two_notes_that_differ_for_one_state_are_both_held_back():
    linked = card("old", "C_NARIN_CHILD", "C_NARIN_PRETEEN")
    plan = run(B, cards=[linked], identity={"C_NARIN_CHILD": {"ageNote": "8살"}, "C_NARIN_PRETEEN": {"ageNote": "9살"}})
    assert [r for r in plan["requests"] if r["kind"] == "change"] == []
    assert sorted((h["id"], h["text"], h["why"]) for h in held(plan, "age_note")) == [
        ("C_NARIN_CHILD", "8살", "DIFFER"), ("C_NARIN_PRETEEN", "9살", "DIFFER")]


def test_what_an_identity_record_says_of_an_id_that_stands_for_nothing_is_held_back_and_hinted():
    props, _ = cards_for(A)
    plan = run(B, cards=props, identity={"C_EUNHO_CHILD": {"inheritsFrom": "C_BAEK_EUNHO_PRESENT", "ageNote": "8세",
                                                          "constraints": [{"kind": "face_hidden", "note": "꿈속"}]}})
    assert sorted((h["what"], h["why"]) for h in plan["heldBack"]) == [
        ("age_note", "NOT_PLACED"), ("face_hidden", "M3"), ("visual_reference", "OWNER_ONLY")]
    assert held(plan, "face_hidden")[0]["text"] == "꿈속"
    (question,) = [q for q in plan["questions"] if q["question"]["ids"][0]["id"] == "C_EUNHO_CHILD"]
    assert question["hints"] == [{"recordKey": where_key(plan, "C_BAEK_EUNHO_PRESENT"),
                                  "stateKey": state_key(plan, "C_BAEK_EUNHO_PRESENT"), "why": "identity_base"}]


def test_a_base_on_another_record_is_noted():
    plan = run(B, identity={"C_NARIN_PRETEEN": {"inheritsFrom": "C_BAEK_EUNHO_PRESENT"}})
    (note,) = plan["notes"]
    assert note["code"] == "IDENTITY_SPLIT" and note["id"] == "C_NARIN_PRETEEN" and note["base"] == "C_BAEK_EUNHO_PRESENT"


def test_an_identity_record_of_a_prop_says_nothing_it_can_place():
    plan = run(B, identity={"I_NARIN_CELLPHONE": {"ageNote": "새것"}})
    assert [(h["what"], h["why"], h["stateKey"]) for h in plan["heldBack"]] == [("age_note", "NOT_PLACED", None)]
    assert [r["kind"] for r in plan["requests"]] == ["create"] * 3


def test_an_existing_record_gets_no_age_note_and_one_it_has_is_not_held_back():
    first = run(A, identity={"C_NARIN_CHILD": {"ageNote": "8살"}})
    known = [{"record": r["content"], "link": next(x for x in first["links"] if x["recordKey"] == r["recordKey"])}
             for r in first["requests"] if r["kind"] == "create"]
    plan = run(A, known=known, identity={"C_NARIN_CHILD": {"ageNote": "8살"}})
    assert plan["requests"] == [] and [(h["what"], h["why"]) for h in plan["heldBack"]] == [("age_note", "EXISTING_RECORD")]
    narin = next(k for k in known if k["record"]["recordKey"] == where_key(first, "C_NARIN_CHILD"))
    state = next(s for s in narin["record"]["states"] if s["stateKey"] == state_key(first, "C_NARIN_CHILD"))
    state["appearance"]["apparentAge"] = {"text": {"ko": "8살"}, "origin": "suggested", "evidence": None,
                                          "by": imp.IMPORTER, "at": "2026-11-26T00:00:00Z", "suggestedBy": None,
                                          "unverified": None, "override": None, "others": []}
    assert run(A, known=known, identity={"C_NARIN_CHILD": {"ageNote": "8살"}})["heldBack"] == []


def test_a_note_that_shows_nothing_is_no_note():
    plan = run(A, identity={"C_NARIN_CHILD": {"ageNote": "ㅤ", "constraints": [{"kind": "face_hidden", "note": " "}]}})
    assert [r for r in plan["requests"] if r["kind"] == "change"] == []
    assert [(h["what"], h["text"]) for h in plan["heldBack"]] == [("face_hidden", None)]


# --- 5.5: the acceptance suite -------------------------------------------------------------------

ROOT = f"projects/{PROJECT}"
INPUT_FIELDS = ("designSheetImageRef", "rc3Aliases", "matchedLocationId", "inheritsFrom", "ageNote", "constraints",
                "propDesigner", "bgSheet", "rc3Identity", "idConverter", "glossaryPrevious", "category")


class Store:
    """Step 3 as the Store would hold it, in memory. Each request goes through the Store's own planner (M1-6 phase 1,
    which calls M1-3) as ``script:import``, and its writes are kept. Links are only kept and checked: their writer is
    Store phase 3, which is not built."""

    def __init__(self):
        self.docs, self.links, self.order, self.n = {}, {}, [], 0

    def read(self, key):
        path = store.record_path(ROOT, key)
        under = lambda name: [copy.deepcopy(d) for p, d in sorted(self.docs.items()) if p.startswith(f"{path}/{name}/")]  # noqa: E731
        return {"head": copy.deepcopy(self.docs.get(path)), "versions": under("versions"), "decisions": under("decisions")}

    def history(self, key):
        return store.history_of(self.read(key))

    def send(self, request):
        self.n += 1
        asked = {"requestId": f"import_{self.n:06d}", **copy.deepcopy(request)}
        planned = store.plan(asked, root=ROOT, stored=self.read(request["recordKey"]), by=imp.IMPORTER,
                             at=f"2026-11-26T10:{self.n // 60 % 60:02d}:{self.n % 60:02d}Z", owner_id=None, links=[],
                             texts=None, episode_root=None, episode=None, repeat=None)
        for write in planned["writes"]:
            assert (self.docs.get(write["path"]) is None) == (write["op"] == "create"), write["path"]
            assert write["path"].startswith((f"{ROOT}/rc3Characters/", f"{ROOT}/rc3Items/")), write["path"]
        self.docs.update({w["path"]: copy.deepcopy(w["data"]) for w in planned["writes"]})
        assert versions.history_errors(self.history(request["recordKey"])) == []
        if request["kind"] == "create":
            self.order.append(request["recordKey"])

    def keep(self, link):
        key = link["recordKey"]
        assert records.link_errors(link, versions.current(self.history(key)), from_series=False) == []
        assert store.link_errors(link) == []
        assert store.is_store_path(store.link_path(ROOT, key), root=ROOT, key=key, episode_root=ROOT)
        self.links[key] = copy.deepcopy(link)

    def apply(self, plan, *, changes=True, links=True, only=None):
        for request in plan["requests"]:
            if (only is None or request["recordKey"] in only) and (request["kind"] == "create" or changes):
                self.send(request)
        for link in plan["links"] if links else []:
            if only is None or link["recordKey"] in only:
                self.keep(link)
        return self

    def known(self):
        return [{"record": versions.current(self.history(k)), "link": self.links.get(k) or records.new_link(k)}
                for k in self.order]

    def again(self, glossary, **given):
        return run(glossary, known=self.known(), taken=list(self.order), **given)


def scenarios():
    """S1 to S5 of the plan, each as (glossary, the rest of what it is given)."""
    a_props, a_backgrounds = cards_for(A)
    linked = copy.deepcopy(a_props)
    for p in linked:
        if p["name"] == "C_NARIN_CHILD":
            p["rc3Aliases"] = ["C_NARIN_PRETEEN"]
    rec_props, rec_backgrounds = recorded_cards()
    return {
        "S1": (A, {"cards": a_props, "backgrounds": a_backgrounds}),
        "S2": (B, {"previous": A, "cards": a_props, "backgrounds": a_backgrounds}),
        "S2'": (B, {"cards": a_props, "backgrounds": a_backgrounds}),
        "S3": (B, {"cards": linked, "backgrounds": a_backgrounds}),
        "S4": (NOV20, {"cards": rec_props, "backgrounds": rec_backgrounds}),
        "S5": (A, {"cards": a_props, "backgrounds": a_backgrounds, "identity": S5_IDENTITY}),
    }


EXPECTED = {  # the plan's section 5, written before the code: records, sheets, questions
    "S1": (4, 6, 0), "S2": (3, 5, 1), "S2'": (3, 2, 4), "S3": (3, 3, 3), "S4": (3, 5, 0), "S5": (4, 6, 0)}


def strings_under(value, parent=None, out=None):
    """Every string inside ``value``, with the key (or list) it stands under."""
    out = [] if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            strings_under(v, k, out)
    elif isinstance(value, list):
        for v in value:
            strings_under(v, parent, out)
    elif isinstance(value, str):
        out.append((parent, value))
    return out


def keys_in(value, out=None):
    out = set() if out is None else out
    if isinstance(value, dict):
        out |= set(value)
        for v in value.values():
            keys_in(v, out)
    elif isinstance(value, list):
        for v in value:
            keys_in(v, out)
    return out


def direction_view(props, backgrounds):
    """Direction's snapshot of the cards, as the exact text it would be kept as (S3-008's ``buildAssets``)."""
    items = [p["name"] for p in props if p.get("category") == "object"]
    return json.dumps(rc3_direction.build_assets(props, backgrounds, items), ensure_ascii=False, sort_keys=True)


def require_a7(glossary, given, plan_given=None):
    """A7: what a plan is made from is exactly what it was before, and the plan names nothing but records and links."""
    everything = {"glossary": glossary, **given}
    before = {name: imp.digest(value) for name, value in everything.items()}
    copies = copy.deepcopy(everything)
    view = direction_view(given.get("cards") or [], given.get("backgrounds") or [])
    plan = imp.plan(PROJECT, **everything, **(plan_given or {}))
    require_contract(plan)  # 5.6 F1: every plan made here keeps the contract M1-7 reads
    assert {name: imp.digest(value) for name, value in everything.items()} == before
    assert everything == copies
    assert direction_view(given.get("cards") or [], given.get("backgrounds") or []) == view
    assert not mutable_ids(plan) & mutable_ids(everything)
    # Only records and links are written, each in its own place of the Store.
    for request in plan["requests"]:
        key = request["recordKey"]
        assert store.is_store_path(store.record_path(ROOT, key), root=ROOT, key=key, episode_root=None)
    for link in plan["links"]:
        assert store.is_store_path(store.link_path(ROOT, link["recordKey"]), root=ROOT, key=link["recordKey"],
                                   episode_root=ROOT)
    # A card is named only as the card that holds a sheet; nothing of a card, a background or an identity record is in it.
    card_ids = {c["id"] for c in (given.get("cards") or []) + (given.get("backgrounds") or [])}
    assert {parent for parent, text in strings_under(plan) if text in card_ids} <= {"cardId", "cardIds", "placedCardId",
                                                                                   "sheetCardId"}
    assert not keys_in({k: v for k, v in plan.items() if k != "read"}) & set(INPUT_FIELDS)
    return plan


@pytest.mark.parametrize("name", list(EXPECTED))
def test_each_scenario_of_the_plan_gives_what_was_written_before_the_code(name):
    glossary, given = scenarios()[name]
    plan = run(glossary, **given)
    assert (len(created(plan)), len(plan["sheets"]), len(plan["questions"])) == EXPECTED[name]


def test_s6_the_frozen_project_plans_nothing_whatever_it_is_given():
    for glossary, given in scenarios().values():
        assert code(imp.plan, FROZEN, glossary=glossary, **given) == "FROZEN"


@pytest.mark.parametrize("name", list(EXPECTED))
def test_a7_no_card_background_or_identity_record_is_changed(name):
    glossary, given = scenarios()[name]
    require_a7(glossary, given)


@pytest.mark.parametrize("name", list(EXPECTED))
def test_a_second_run_plans_nothing(name):
    glossary, given = scenarios()[name]
    first = run(glossary, **given)
    held = Store().apply(first)
    second = held.again(glossary, **given)
    assert second["requests"] == [] and second["links"] == []
    assert second["questions"] == first["questions"]
    assert second["heldBack"] == first["heldBack"] and second["skipped"] == first["skipped"]
    assert second["sheets"] == [] and {p["how"] for p in second["placed"]} <= {"held"}
    # What the glossary and the older cards hold is held; what a sheet link placed is in its link and is not linked again.
    assert {p["id"] for p in second["placed"]} == {p["id"] for p in first["placed"] if p["how"] != "sheet_link"}
    assert {p["id"] for p in first["placed"]} <= {e["id"] for link in held.links.values() for e in link["ids"]}
    # And a third time, the same.
    third = held.again(glossary, **given)
    assert {k: v for k, v in third.items() if k != "read"} == {k: v for k, v in second.items() if k != "read"}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_every_fact_is_a_suggestion_and_nothing_is_approved(name):
    glossary, given = scenarios()[name]
    plan = run(glossary, **given)
    assert {r["kind"] for r in plan["requests"]} <= {"create", "change"}
    held = Store().apply(plan)
    for key in held.order:
        history = held.history(key)
        assert history["head"]["approvedVersion"] is None and history["head"]["pendingVersion"] in (1, 2)
        assert all(v["state"] == "pending" for v in history["versions"])
        assert all(d["by"] == imp.IMPORTER for d in history["decisions"])
        found = versions.facts_of(versions.current(history))
        assert all(f["origin"] == "unknown" or (f["origin"] == "suggested" and f["by"] == imp.IMPORTER)
                   for f in found.values())
        assert all(f["origin"] in ("unknown", "suggested") for f in found.values())
        assert versions.current(history)["visualReference"] is None if "visualReference" in versions.current(history) else True
    made = [f for key in held.order for f in versions.facts_of(versions.current(held.history(key))).values()
            if f["origin"] != "unknown"]
    assert len(made) == (1 if name == "S5" else 0)


def test_every_create_is_one_m1_3_takes_from_the_importer_alone():
    for glossary, given in scenarios().values():
        for request in run(glossary, **given)["requests"]:
            if request["kind"] == "create":
                versions.create(request["content"], by=imp.IMPORTER, at="2026-11-26T00:00:00Z", reason=request["reason"])
                # Who is not the importer cannot write it as it is: a model never names a sheet.
                if any(s.get("sheet") for s in request["content"].get("states") or []) or request["content"].get("sheet"):
                    with pytest.raises(versions.VersionError):
                        versions.create(request["content"], by="model:step1", at="2026-11-26T00:00:00Z", reason="r")


def test_after_a_partial_apply_where_only_the_creates_landed_the_next_run_finishes_it():
    for name in ("S1", "S2", "S3", "S5"):
        glossary, given = scenarios()[name]
        first = run(glossary, **given)
        held = Store().apply(first, changes=False, links=False)
        second = held.again(glossary, **given)
        # No record twice: the records are there, and M1-4 gives each its IDs back by name and age.
        assert [r for r in second["requests"] if r["kind"] == "create"] == []
        assert {link["recordKey"] for link in second["links"]} == set(held.order)
        assert second["questions"] == first["questions"]
        if name == "S5":  # the age note was in the change that did not land: it is held back, never written into a record
            assert [(h["what"], h["why"]) for h in second["heldBack"] if h["what"] == "age_note"] == [
                ("age_note", "EXISTING_RECORD")]
        held.apply(second)
        third = held.again(glossary, **given)
        assert third["requests"] == [] and third["links"] == []
        ids = [e["id"] for link in held.links.values() for e in link["ids"]]
        assert len(ids) == len(set(ids)) and sorted(ids) == sorted(p["id"] for p in first["placed"])


def test_after_a_partial_apply_where_some_records_are_missing_nothing_is_made_twice_and_the_rest_is_asked():
    """M1-4's rule (its finding F5): once a person is known, a name no record has is asked, never made. So the records a
    partial write left out are asked about, with the owner's "new" as the way to make them. Nothing is made twice."""
    glossary, given = scenarios()["S1"]
    first = run(glossary, **given)
    narin = where_key(first, "C_NARIN_PRESENT")
    held = Store().apply(first, only={narin})
    second = held.again(glossary, **given)
    assert [r["content"]["kind"] for r in second["requests"] if r["kind"] == "create"] == ["prop"]
    assert sorted(q["question"]["name"] for q in second["questions"]) == ["남자아이의 형", "백은호"]
    assert all(r["recordKey"] != narin for r in second["requests"])
    # Without ages, a record whose link was lost is asked about too, never matched and never made twice.
    glossary, given = scenarios()["S4"]
    first = run(glossary, **given)
    held = Store().apply(first, changes=False, links=False)
    second = held.again(glossary, **given)
    assert second["requests"] == []
    # The prop is matched by its name alone (M1-4), so its link is given back; the persons' IDs have no age and are asked.
    assert [(link["recordKey"][:4], [e["id"] for e in link["ids"]]) for link in second["links"]] == [
        ("itm_", ["I_NARIN_HANDPHONE"])]
    assert {i["why"] for q in second["questions"] for i in q["question"]["ids"]} == {"AGE_UNKNOWN"}


def test_a_loose_name_is_never_matched():
    first = run(B)
    held = Store().apply(first)
    for name in ("은호", "나린이", "백 은 호x", "Narin"):
        variant = {"id": "C_NEW", "ageCategory": "young_adult"}
        plan = held.again([{"name": name, "type": "CHARACTER", "role": "main", "variants": [variant]}])
        assert plan["requests"] == [] and plan["links"] == []
        assert asked_ids(plan) == ["C_NEW"]
    for glossary in ([{"name": "엄마", "type": "CHARACTER", "variants": [{"id": "C_MOM", "ageCategory": "middle_aged"}]}],
                     [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_OLDER", "ageCategory": "elderly"}]}],
                     [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N1", "ageCategory": "pre_teen"}]},
                      {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N2", "ageCategory": "pre_teen"}]}]):
        plan = held.again(glossary)
        assert plan["requests"] == [] and plan["links"] == [] and plan["questions"] != []


def test_every_placed_id_is_one_m1_4_placed_or_one_a_card_links():
    for glossary, given in scenarios().values():
        plan = run(glossary, **given)
        keys = {k for c in given.get("cards") or [] for k in [c["name"], *c.get("rc3Aliases", [])]}
        for placed in plan["placed"]:
            assert placed["how"] in ("held", "attached", "new", "sheet_link")
            if placed["how"] == "sheet_link":
                assert placed["id"] in keys


def test_every_question_is_one_m1_4_can_answer():
    for glossary, given in scenarios().values():
        plan = run(glossary, **given)
        known = [{"record": r["content"], "link": next(x for x in plan["links"] if x["recordKey"] == r["recordKey"])}
                 for r in plan["requests"] if r["kind"] == "create"]
        for wrapper in plan["questions"]:
            done = resolver.answer(wrapper["question"], {"answer": "new", "name": {"ko": "새 사람"}}, known,
                                   by="owner:u1", at="2026-11-26T00:00:00Z", project_id=PROJECT)
            assert len(done["records"]) == 1


def test_the_same_input_gives_the_same_plan_byte_for_byte_and_identity_order_changes_nothing():
    for glossary, given in scenarios().values():
        one, two = run(glossary, **given), run(glossary, **copy.deepcopy(given))
        assert json.dumps(one, ensure_ascii=False, sort_keys=False) == json.dumps(two, ensure_ascii=False, sort_keys=False)
    glossary, given = scenarios()["S5"]
    turned = {**given, "identity": dict(reversed(list(given["identity"].items())))}
    assert {k: v for k, v in run(glossary, **turned).items() if k != "read"} == {
        k: v for k, v in run(glossary, **given).items() if k != "read"}


def test_the_order_of_the_glossary_changes_only_the_order_of_lists():
    for glossary, given in scenarios().values():
        one, two = run(glossary, **given), run(glossary[::-1], **given)
        for field in ("requests", "links", "placed", "sheets", "heldBack", "skipped", "notes"):
            assert sorted(map(json.dumps, one[field])) == sorted(map(json.dumps, two[field])), field


def test_every_request_and_link_is_within_the_machines_limits():
    for glossary, given in scenarios().values():
        plan = run(glossary, **given)
        for request in plan["requests"]:
            raw = json.dumps({"requestId": "import_000001", **request}, ensure_ascii=False).encode("utf-8")
            assert store.read_request(raw) == {"requestId": "import_000001", **request}
        assert all(store.link_errors(link) == [] for link in plan["links"])


# A seeded random walk over the recorded IDs, cards, links and identity records, with partial applies. Every case keeps
# every promise above. The seeds are fixed, so the suite is the same on every run.


def random_case(rng):
    glossary = copy.deepcopy(rng.choice([A, B, NOV20]))
    rng.shuffle(glossary)
    previous = rng.choice([None, A, B, NOV20])
    props = []
    for source in (cards_for(A, "a")[0], cards_for(B, "b")[0], recorded_cards()[0]):
        props += [p for p in source if rng.random() < 0.6]
    ids = sorted({p["name"] for p in props} | {v["id"] for e in A + B for v in e["variants"]})
    for p in props:
        if rng.random() < 0.25:
            p["rc3Aliases"] = rng.sample(ids, rng.randint(1, 2))
        if rng.random() < 0.2:
            p["designSheetImageRef"] = ""
    rng.shuffle(props)
    backgrounds = [b for b in cards_for(A)[1] + recorded_cards()[1] if rng.random() < 0.5]
    identity = {}
    for script_id in rng.sample(ids, rng.randint(0, 4)):
        identity[script_id] = {"inheritsFrom": rng.choice([None, *ids]), "ageNote": rng.choice(["", "8살", "9살", "20대"]),
                               "constraints": [{"kind": "face_hidden"}] if rng.random() < 0.3 else []}
    return glossary, {"previous": previous, "cards": props, "backgrounds": backgrounds, "identity": identity}


@pytest.mark.parametrize("seed", range(40))
def test_random_cases_keep_every_promise(seed):
    rng = random.Random(seed)
    glossary, given = random_case(rng)
    first = require_a7(glossary, given)
    assert json.loads(json.dumps(first, ensure_ascii=False)) == first
    keys = {k for c in given["cards"] for k in [c["name"], *c.get("rc3Aliases", [])]}
    assert all(p["how"] != "sheet_link" or p["id"] in keys for p in first["placed"])
    held = Store()
    partial = rng.random() < 0.3
    if partial:  # a partial write: only the creates landed
        held.apply(first, changes=False, links=False)
        held.apply(held.again(glossary, **given))
    else:
        held.apply(first)
    second = held.again(glossary, **given)
    assert second["requests"] == [] and second["links"] == []
    assert len(held.order) == len(set(held.order)) == len([r for r in first["requests"] if r["kind"] == "create"])
    if not partial:
        assert asked_ids(second) == asked_ids(first)
    else:
        # A record whose link was lost gets its IDs back by name and age (M1-4). A glossary that records no age gives
        # none: those IDs are asked (AGE_UNKNOWN), never matched, and nothing is made twice.
        extra = [i for q in second["questions"] for i in q["question"]["ids"] if i["id"] not in asked_ids(first)]
        assert set(asked_ids(first)) <= set(asked_ids(second))
        assert all(i["why"] == "AGE_UNKNOWN" and i["ageCategory"] is None for i in extra)
    for key in held.order:
        history = held.history(key)
        assert history["head"]["approvedVersion"] is None
        assert all(f["origin"] in ("unknown", "suggested") and f["by"] in (None, imp.IMPORTER)
                   for f in versions.facts_of(versions.current(history)).values())
    links = [held.links.get(k) or records.new_link(k) for k in held.order]
    assert records.id_conflicts(links) == []


# --- what the undo checks of step 5.5 asked for --------------------------------------------------


def test_a_card_key_is_read_in_the_composed_form_the_glossary_ids_are_read_in():
    glossary = [{"name": "가", "type": "CHARACTER", "variants": [{"id": "C_가", "ageCategory": "pre_teen"}]}]
    decomposed = "C_가"  # the same ID, decomposed (NFD)
    plan = run(glossary, cards=[card("x", decomposed)])
    assert sheet_of(plan, "C_가") == "x"


def test_a_base_that_is_the_character_itself_is_no_base():
    plan = run(A, identity={"C_NARIN_CHILD": {"inheritsFrom": " C_NARIN_CHILD "}})
    assert plan["heldBack"] == []


def test_a_record_the_glossary_no_longer_names_is_noted_as_absent():
    first = run(A)
    held = Store().apply(first)
    plan = held.again([e for e in A if e["name"] != "남자아이의 형"])
    (absent,) = [n for n in plan["notes"] if n["code"] == "ABSENT"]
    assert absent == {"code": "ABSENT", "phase": 1, "recordKey": where_key(first, "C_BOYS_BROTHER_CHILD"),
                      "ids": ["C_BOYS_BROTHER_CHILD"]}


def test_an_older_card_with_no_picture_is_not_resolved():
    # A drawn older card would be attached by its name and age in the glossary before (S2); one with no picture is not.
    plan = run(B, previous=A, cards=[card("u", "C_NARIN_CHILD", drawn=False)])
    assert [p for p in plan["placed"] if p["id"] == "C_NARIN_CHILD"] == [] and plan["questions"] == []
    assert {"code": "CARD_UNREACHED", "cardId": "u", "ids": ["C_NARIN_CHILD"]} in plan["notes"]


def test_an_id_a_current_card_links_is_not_resolved_again_from_an_older_card():
    # The glossary before calls C_X someone else. The current card's link places it on 나린; an older card that also
    # holds it does not send it through M1-4 again, where its other name would be asked about.
    previous = [{"name": "백은호", "type": "CHARACTER", "variants": [{"id": "C_X", "ageCategory": "young_adult"}]}]
    plan = run(B, previous=previous, cards=[card("now", "C_NARIN_PRESENT", "C_X"), card("old", "C_X")])
    assert [(p["id"], p["how"]) for p in plan["placed"] if p["id"] == "C_X"] == [("C_X", "sheet_link")]
    assert plan["questions"] == []


def test_a_plan_that_would_hand_out_a_fact_or_a_broken_link_is_refused(monkeypatch):
    made = resolver.record_from_entry

    def with_a_fact(entry, **given):
        record, link = made(entry, **given)
        if record["kind"] != "person":
            return record, link
        record["shared"]["eyes"] = {"text": {"ko": "검은 눈"}, "origin": "suggested", "evidence": None, "by": imp.IMPORTER,
                                    "at": "2026-11-26T00:00:00Z", "suggestedBy": None, "unverified": None,
                                    "override": None, "others": []}
        return record, link

    monkeypatch.setattr(imp.resolver, "record_from_entry", with_a_fact)
    assert code(run, A) == "PLAN"
    monkeypatch.setattr(imp.resolver, "record_from_entry", made)
    attach = resolver.attach

    def twice(link, attached, **given):
        out = attach(link, attached, **given)
        out["ids"] += copy.deepcopy(out["ids"][:1])
        return out

    monkeypatch.setattr(imp.resolver, "attach", twice)
    assert code(run, B, cards=[card("old", "C_NARIN_CHILD", "C_NARIN_PRETEEN")]) == "PLAN"


# --- 5.6: what the full undo campaign of the phase found unchecked (owner's go-ahead, 2026-11-27) ------
#
# The phase-end campaign (``docs/audit/M1_5_IMPORT_STEP_5_6_PHASE_END_REPORT_2026-11-27.md``) left 76 mutants alive
# that change what a plan says. The module was right on every one; the tests did not look.
#
# - F1: the plan's contract, as M1-7 will read it;
# - F2: rules the tests reached but did not check;
# - F3: what no test reached. The inputs are those of the campaign's ``survivor_probes.py``.
#
# Every expected word below is written out, never read from the module, so a word changed there fails here.


def known_of(glossary, n):
    """What Step 3 would hold for entry ``n`` of a glossary: M1-4's record and link."""
    record, link = resolver.record_from_entry(resolver.entries(glossary)[n], project_id=PROJECT, taken=())
    return {"record": record, "link": link}


def without(plan, *fields):
    return {k: v for k, v in plan.items() if k not in fields}


# F1: the contract --------------------------------------------------------------------------------

PLAN_FIELDS = {"schema", "project", "by", "read", "requests", "links", "placed", "sheets", "questions", "heldBack",
               "skipped", "unread", "notes"}
READ_NAMES = {"glossary", "previous", "cards", "backgrounds", "identity", "known", "answers"}
CREATE_TEXT = "Made from what this project already had: its glossary and its sheets. Nothing is approved."
SUGGEST_TEXT = "Suggested from the age note this project already had. Nothing is approved."
ITEM_FIELDS = {
    "placed": {"id", "recordKey", "stateKey", "how", "from"},
    "sheets": {"recordKey", "stateKey", "cardId", "ids"},
    "questions": {"question", "source", "cardIds", "why", "hints"},
    "heldBack": {"what", "id", "recordKey", "stateKey", "text", "base", "cardId", "why"},
    "skipped": {"what", "id", "cardId", "why"},
    "unread": {"source", "at", "why"},
}
HELD_WHY = {"face_hidden": {"M3"}, "visual_reference": {"OWNER_ONLY"}, "sheet": {"EXISTING_RECORD"},
            "age_note": {"NOT_PLACED", "DIFFER", "EXISTING_RECORD"}}
NOTE_FIELDS = {
    "CARD_TWICE": {"code", "recordKey", "stateKey", "cardIds", "placedCardId"},
    "CARD_SPLIT": {"code", "cardId", "stands"},
    "CARD_KIND": {"code", "cardId", "recordKeys"},
    "CARD_UNREACHED": {"code", "cardId", "ids"},
    "SHEET_TAKEN": {"code", "recordKey", "stateKey", "cardIds", "sheetCardId"},
    "SHEET_LINK_SPLIT": {"code", "id", "cardIds"},
    "SHEET_LINK_ANSWERED": {"code", "id", "cardId"},
    "IDENTITY_SPLIT": {"code", "id", "base", "recordKeys"},
    "ABSENT": {"code", "phase", "recordKey", "ids"},
    "GROUPED_APART": {"code", "phase", "name", "recordKeys"},  # M1-4's notes, passed on with their phase
    "GROUPED_TOGETHER": {"code", "phase", "recordKey", "names"},
}
UNREAD_SOURCES = {"glossary", "previous", "card", "background", "identity",  # an entry
                  "cards", "backgrounds", "known", "answers"}  # a whole copy that is no JSON


def named(value):
    """A word that names something. Where nothing is named, a plan says None, never an empty word."""
    return isinstance(value, str) and value.strip() != ""


def named_or_none(value):
    return value is None or named(value)


def hex_of(value, length):
    return isinstance(value, str) and len(value) == length and set(value) <= set("0123456789abcdef")


def require_contract(plan):
    """The plan as M1-7 will read it: every field, its type, and every word it can hold."""
    assert set(plan) == PLAN_FIELDS
    assert plan["schema"] == "rc3.step3.import.v1" and plan["by"] == "script:import" and named(plan["project"])
    assert set(plan["read"]) == READ_NAMES and all(v is None or hex_of(v, 64) for v in plan["read"].values())
    for request in plan["requests"]:
        assert named(request["recordKey"])
        if request["kind"] == "create":
            assert set(request) == {"kind", "recordKey", "content", "reason"} and request["reason"] == CREATE_TEXT
            assert request["content"]["recordKey"] == request["recordKey"]
        else:
            assert request["kind"] == "change" and set(request) == {"kind", "recordKey", "decisions", "ops", "reason"}
            assert request["decisions"] == 1 and request["reason"] == SUGGEST_TEXT and request["ops"] != []
            for op in request["ops"]:
                assert set(op) == {"op", "where", "text"} and op["op"] == "suggest"
                assert op["where"].startswith("states.") and op["where"].endswith(".apparentAge")
                assert len(op["text"]) == 1 and set(op["text"]) <= {"ko", "en"} and all(map(named, op["text"].values()))
    assert all(named(link["recordKey"]) for link in plan["links"])
    for name, fields in ITEM_FIELDS.items():
        for item in plan[name]:
            assert set(item) == fields, (name, item)
    for p in plan["placed"]:
        assert named(p["id"]) and named(p["recordKey"]) and named_or_none(p["stateKey"])
        assert p["how"] in ("held", "attached", "new", "sheet_link") and p["from"] in ("glossary", "script", "step3")
    for s in plan["sheets"]:
        assert named(s["recordKey"]) and named_or_none(s["stateKey"]) and named(s["cardId"])
        assert s["ids"] != [] and all(map(named, s["ids"])) and s["ids"] == sorted(s["ids"])
    for q in plan["questions"]:
        assert q["source"] in ("glossary", "card") and q["why"] in (None, "NOT_IN_GLOSSARY")
        assert q["source"] == "card" or q["why"] is None
        assert all(map(named, q["cardIds"])) and q["cardIds"] == sorted(set(q["cardIds"]))
        assert isinstance(q["question"], dict) and q["question"]["ids"] != []
        if q["why"] == "NOT_IN_GLOSSARY":
            assert all(i["why"] == "NO_MATCH" and i["candidates"] == [] for i in q["question"]["ids"])
        for hint in q["hints"]:
            assert set(hint) == {"recordKey", "stateKey", "why"} and hint["why"] in ("sheet_link", "identity_base")
            assert named(hint["recordKey"]) and named_or_none(hint["stateKey"])
    for h in plan["heldBack"]:
        assert h["why"] in HELD_WHY[h["what"]], h
        assert all(named_or_none(h[k]) for k in ("id", "recordKey", "stateKey", "text", "base", "cardId")), h
        assert h["recordKey"] is not None or h["stateKey"] is None, h
    for s in plan["skipped"]:
        assert (s["what"], s["why"]) in (("place", "D-2"), ("unknown_type", "TYPE"))
        assert named_or_none(s["id"]) and named_or_none(s["cardId"])
    for u in plan["unread"]:
        assert u["source"] in UNREAD_SOURCES and isinstance(u["at"], str) and named(u["why"]), u
        assert not u["at"].startswith("#") or hex_of(u["at"][1:], 12), u  # named by what it holds
    for note in plan["notes"]:
        assert set(note) == NOTE_FIELDS[note["code"]], note
        assert note.get("phase", 1) in (1, 2)
        assert named_or_none(note.get("placedCardId")) and named_or_none(note.get("sheetCardId")), note
        for stand in note.get("stands", []):
            assert set(stand) == {"recordKey", "stateKey"} and named(stand["recordKey"]) and named_or_none(stand["stateKey"])


@functools.cache
def contract_cases():
    """Plans that between them hold every kind of item and note a plan hands out."""
    a_props, a_backgrounds = cards_for(A)
    cases = {name: run(glossary, **given) for name, (glossary, given) in scenarios().items()}
    for name in ("S1", "S2"):  # what Step 3 holds is held: in phase 1, and in phase 2 through the older cards
        glossary, given = scenarios()[name]
        cases[f"{name} again"] = Store().apply(run(glossary, **given)).again(glossary, **given)
    two = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N1", "ageCategory": "pre_teen"}]},
           {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N2", "ageCategory": "pre_teen"}]},
           {"name": "백은호", "type": "CHARACTER", "variants": [{"id": "C_E", "ageCategory": "pre_teen"}]}]
    cases["a question of phase 1"] = run(two, cards=[card("x", "C_E", "C_N1")])
    persons = [e for e in B if e["type"] == "CHARACTER"]
    cases["a question of phase 2"] = run(persons, previous=A, cards=[card("i", "I_NARIN_CELLPHONE", category="object")])
    no_json = copy.deepcopy(a_props)
    no_json[0]["createdAt"] = object()
    cases["what is not read"] = run(
        [*A, {"name": "x", "type": "CHARACTER"}], previous=[5, *A],
        cards=[*a_props, 7, {"name": "C_B", "category": "character"}, {"id": "p3", "name": "C_B"},
               {"id": "p5", "name": " ", "category": "object", "rc3Aliases": ["", 3]},
               {"id": "p6", "name": "C_B", "category": "character", "rc3Aliases": "C_C"}],
        backgrounds=[*a_backgrounds, {"id": "b1"}, {"name": "x"}],
        identity={" ": {}, "C_A": {}, "C_A ": {}, "C_B": []})
    cases["a copy that is no JSON"] = run(A, cards=no_json)
    cases["cards of another kind or of two things"] = run(
        B, cards=[card("x", "I_NARIN_CELLPHONE"), card("y", "C_NARIN_PRESENT", "C_NARIN_PRETEEN", "C_OLD"),
                  card("u", "C_GONE", drawn=False)])
    cases["held back where nothing is placed"] = run(B, cards=a_props, identity={
        "C_EUNHO_CHILD": {"inheritsFrom": "C_BAEK_EUNHO_PRESENT", "ageNote": "8세",
                          "constraints": [{"kind": "face_hidden", "note": "꿈속"}]}})
    cases["a base on nothing"] = run(B, cards=a_props, identity={"C_EUNHO_CHILD": {"inheritsFrom": "C_NOBODY"}})
    cases["a base on another record"] = run(B, identity={"C_NARIN_PRETEEN": {"inheritsFrom": "C_BAEK_EUNHO_PRESENT"}})
    cases["two current cards and an older one for one state"] = run(
        B, previous=A, cards=a_props + [card("n1", "C_NARIN_PRETEEN"), card("n2", "C_NARIN_PRETEEN")])
    cases["links split and answered"] = run(
        B, cards=[card("x", "C_NARIN_PRESENT", "C_OLD"), card("y", "C_NARIN_PRETEEN", "C_OLD"),
                  card("z", "C_NARIN_PRESENT", "C_ASKED")],
        answers=[{"id": "C_ASKED", "name": "", "type": "CHARACTER", "ageCategory": None, "answer": "not_same",
                  "recordKey": "chr_zzz", "stateKey": None, "by": "owner:u1", "at": "2026-11-26T00:00:00Z"}])
    held = Store().apply(run(B))
    cases["an existing record"] = held.again(B, cards=[card("x", "C_NARIN_PRESENT")])
    cases["a record no longer named"] = held.again([e for e in B if e["name"] != "백은호"])
    narin = known_of(A, 0)
    split = [{**A[0], "variants": [v]} for v in A[0]["variants"]]
    cases["M1-4's notes of phase 1"] = run(split, known=[narin], taken=[narin["record"]["recordKey"]])
    cases["M1-4's notes of phase 2"] = run([], previous=split, cards=cards_for(A[:1])[0], known=[narin],
                                           taken=[narin["record"]["recordKey"]])
    cases["a type Step 3 does not keep"] = run([{"name": "회의", "type": "EVENT", "variants": [{"id": "E_MEETING"}]}])
    return cases


@pytest.mark.parametrize("name", [
    "S1", "S2", "S2'", "S3", "S4", "S5", "S1 again", "S2 again", "a question of phase 1", "a question of phase 2",
    "what is not read", "a copy that is no JSON", "cards of another kind or of two things",
    "held back where nothing is placed", "a base on nothing", "a base on another record",
    "two current cards and an older one for one state", "links split and answered", "an existing record",
    "a record no longer named", "M1-4's notes of phase 1", "M1-4's notes of phase 2", "a type Step 3 does not keep"])
def test_f1_every_plan_keeps_the_contract_m1_7_reads(name):
    require_contract(contract_cases()[name])


def test_f1_the_contract_cases_hold_every_kind_of_item_and_note():
    plans = list(contract_cases().values())
    every = lambda field, key: {item[key] for p in plans for item in p[field]}  # noqa: E731
    assert every("placed", "how") == {"held", "attached", "new", "sheet_link"}
    assert every("placed", "from") == {"glossary", "script"}
    assert every("heldBack", "what") == set(HELD_WHY)
    assert {(h["what"], h["why"]) for p in plans for h in p["heldBack"]} >= {("age_note", "NOT_PLACED"), ("sheet", "EXISTING_RECORD")}
    assert every("skipped", "what") == {"place", "unknown_type"}
    assert {(q["source"], q["why"]) for p in plans for q in p["questions"]} == {
        ("glossary", None), ("card", None), ("card", "NOT_IN_GLOSSARY")}
    assert every("unread", "source") == {"glossary", "previous", "card", "background", "identity", "cards"}
    assert every("notes", "code") == set(NOTE_FIELDS) - {"GROUPED_APART"}  # M1-4's own; passed on as its twin is
    assert any(r["kind"] == "change" for p in plans for r in p["requests"])
    assert any(h["recordKey"] is None for p in plans for h in p["heldBack"])
    assert any(n.get("sheetCardId", "") is None for p in plans for n in p["notes"])
    assert any(s["id"] is None for p in plans for s in p["skipped"])


def test_f1_what_the_plan_says_it_read_is_named_by_these_words():
    plan = run(A)
    assert set(plan["read"]) == {"glossary", "previous", "cards", "backgrounds", "identity", "known", "answers"}
    assert plan["read"]["glossary"] == imp.digest(A) and plan["read"]["previous"] == hashlib.sha256(b"null").hexdigest()
    assert plan["read"]["known"] == plan["read"]["answers"] == hashlib.sha256(b"[]").hexdigest()


# F2: rules reached but not checked ------------------------------------------------------------------


def test_f2_a_lone_card_with_no_picture_is_its_states_sheet_and_the_only_drawn_card_of_several_is():
    plan = run(B, cards=[card("u", "C_NARIN_PRESENT", drawn=False)])
    narin, present = where_key(plan, "C_NARIN_PRESENT"), state_key(plan, "C_NARIN_PRESENT")
    assert plan["sheets"] == [{"recordKey": narin, "stateKey": present, "cardId": "u", "ids": ["C_NARIN_PRESENT"]}]
    assert sheet_of(plan, "C_NARIN_PRESENT") == "u" and plan["notes"] == []
    for drawn, chosen in (((True, False), "a"), ((False, True), "b")):
        plan = run(B, cards=[card("a", "C_NARIN_PRESENT", drawn=drawn[0]), card("b", "C_NARIN_PRESENT", drawn=drawn[1])])
        assert plan["sheets"] == [{"recordKey": narin, "stateKey": present, "cardId": chosen, "ids": ["C_NARIN_PRESENT"]}]
        assert plan["notes"] == [{"code": "CARD_TWICE", "recordKey": narin, "stateKey": present, "cardIds": ["a", "b"],
                                  "placedCardId": chosen}]


def test_f2_a_sheet_names_only_the_ids_that_reach_its_state():
    two = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N1", "ageCategory": "pre_teen"}]},
           {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N2", "ageCategory": "pre_teen"}]},
           {"name": "백은호", "type": "CHARACTER", "variants": [{"id": "C_E", "ageCategory": "pre_teen"}]}]
    plan = run(two, cards=[card("x", "C_E", "C_N1")])  # C_N1 is asked: it reaches no state
    assert plan["sheets"] == [{"recordKey": where_key(plan, "C_E"), "stateKey": state_key(plan, "C_E"), "cardId": "x",
                               "ids": ["C_E"]}]


def test_f2_a_card_that_is_not_one_changes_nothing_but_what_was_not_read():
    props, _ = cards_for(A)
    base = without(run(A, cards=props), "read", "unread")
    for junk, why in (({"id": "p3", "name": "C_NARIN_PRESENT"}, "CATEGORY"),
                      ({"id": "p4", "name": "C_NARIN_PRESENT", "category": "creature"}, "CATEGORY"),
                      ({"id": "p5", "name": " ", "category": "object", "rc3Aliases": ["", 3]}, "NO_KEY")):
        plan = run(A, cards=props + [junk])
        assert without(plan, "read", "unread") == base
        assert plan["unread"] == [{"source": "card", "at": junk["id"], "why": why}]
    twice = run(A, cards=props + [card("dup", "C_NARIN_PRESENT"), card("dup", "C_NARIN_CHILD", drawn=False)])
    assert without(twice, "read", "unread") == base
    assert twice["unread"] == [{"source": "card", "at": "dup", "why": "ID_TWICE"}]


def test_f2_an_unreadable_entry_is_named_by_the_digest_of_what_it_holds():
    plan = run([], cards=[7, 8])
    marks = sorted(u["at"] for u in plan["unread"])
    assert marks == sorted("#" + hashlib.sha256(text).hexdigest()[:12] for text in (b"7", b"8"))


def test_f2_card_notes_come_from_the_sheet_pass_after_the_link_notes():
    cards = [card("k", "I_NARIN_CELLPHONE"), card("x1", "C_BAEK_EUNHO_PRESENT", "C_OLD"),
             card("x2", "C_NARIN_PRESENT", "C_OLD"), card("y", "C_NARIN_PRESENT", "C_NARIN_PRETEEN")]
    plan = run(B, cards=cards)
    narin = where_key(plan, "C_NARIN_PRESENT")
    stands = sorted([{"recordKey": narin, "stateKey": state_key(plan, "C_NARIN_PRESENT")},
                     {"recordKey": narin, "stateKey": state_key(plan, "C_NARIN_PRETEEN")}], key=lambda s: s["stateKey"])
    assert plan["notes"] == [
        {"code": "SHEET_LINK_SPLIT", "id": "C_OLD", "cardIds": ["x1", "x2"]},
        {"code": "CARD_KIND", "cardId": "k", "recordKeys": [where_key(plan, "I_NARIN_CELLPHONE")]},
        {"code": "CARD_SPLIT", "cardId": "y", "stands": stands}]


def test_f2_a_base_that_stands_for_nothing_gives_no_hint():
    props, _ = cards_for(A)
    plan = run(B, cards=props, identity={"C_EUNHO_CHILD": {"inheritsFrom": "C_NOBODY"}})
    (question,) = [q for q in plan["questions"] if q["question"]["ids"][0]["id"] == "C_EUNHO_CHILD"]
    assert question["hints"] == []
    assert held(plan, "visual_reference") == [{"what": "visual_reference", "id": "C_EUNHO_CHILD", "recordKey": None,
                                               "stateKey": None, "text": None, "base": "C_NOBODY", "cardId": None,
                                               "why": "OWNER_ONLY"}]


def test_f2_sheets_are_in_the_order_of_their_record_then_their_state():
    for name in ("S1", "S2", "S4"):
        glossary, given = scenarios()[name]
        sheets = run(glossary, **given)["sheets"]
        assert len(sheets) > 1
        assert [(s["recordKey"], s["stateKey"] or "") for s in sheets] == sorted(
            (s["recordKey"], s["stateKey"] or "") for s in sheets)


# F3: what no test reached ---------------------------------------------------------------------------


def test_f3_a_key_used_before_is_never_used_again():
    used = [r["recordKey"] for r in run(A)["requests"] if r["kind"] == "create"]
    again = run(A, taken=used)
    made = [r["recordKey"] for r in again["requests"] if r["kind"] == "create"]
    assert len(made) == len(used) == 4 and not set(made) & set(used)
    assert {link["recordKey"] for link in again["links"]} == set(made)


def test_f3_an_id_conflict_step3_held_already_is_asked_and_does_not_refuse_the_plan():
    narin, eunho = known_of(A, 0), known_of(A, 1)
    shared = narin["link"]["ids"][0]
    eunho["link"]["ids"].append({**shared, "stateKey": eunho["link"]["ids"][0]["stateKey"]})
    assert shared["id"] == "C_NARIN_PRESENT" and records.id_conflicts([narin["link"], eunho["link"]]) != []
    plan = run(A, known=[narin, eunho], taken=[narin["record"]["recordKey"], eunho["record"]["recordKey"]])
    assert [r["content"]["kind"] for r in plan["requests"]] == ["prop"]
    assert asked_ids(plan) == ["C_BOYS_BROTHER_CHILD", "C_NARIN_PRESENT"]
    assert [link["recordKey"] for link in plan["links"]] == [plan["requests"][0]["recordKey"]]


@pytest.mark.parametrize("identity, why", [
    ({"C_NARIN_CHILD": {"ageNote": "8살", "constraints": "not a list"}}, "FIELDS"),
    ({"C_NARIN_CHILD": {"ageNote": "8살", "inheritsFrom": 5}}, "FIELDS"),
    ({"C_NARIN_CHILD": {"ageNote": "8살"}, " C_NARIN_CHILD": {"ageNote": "9살"}}, "ID_TWICE"),
])
def test_f3_an_identity_record_that_is_not_one_or_is_given_twice_is_used_for_nothing(identity, why):
    plan = run(A, identity=identity)
    assert without(plan, "read", "unread") == without(run(A), "read", "unread")
    assert plan["unread"] == [{"source": "identity", "at": "C_NARIN_CHILD", "why": why}]


def test_f3_a_broken_record_with_a_sound_link_is_refused_as_what_step3_holds():
    broken = known_of(A, 0)
    broken["record"]["zzz"] = 1
    assert records.record_errors(broken["record"]) != []
    assert records.link_errors(broken["link"], broken["record"], from_series=False) == []
    assert code(run, A, known=[broken]) == "KNOWN"


@pytest.mark.parametrize("known", [None, 5, True, 1.5])
def test_f3_what_step3_holds_that_is_no_list_is_refused_not_a_crash(known):
    assert code(run, A, known=known) == "KNOWN"


@pytest.mark.parametrize("previous, unread", [
    ([5, *A], {"source": "previous", "at": "0", "why": "NOT_AN_OBJECT"}),
    ([{"name": "x", "type": "CHARACTER"}, *A], {"source": "previous", "at": "0", "why": "NO_VARIANTS"}),
    ([{**A[0], "variants": [5, *A[0]["variants"]]}, *A[1:]], {"source": "previous", "at": "0.0", "why": "NO_ID"}),
])
def test_f3_a_broken_entry_of_the_glossary_before_is_named_and_changes_nothing(previous, unread):
    props, _ = cards_for(A)
    for glossary in (B, []):  # phase 1 only; and phase 2, where every card is an older one
        clean = run(glossary, previous=A, cards=props)
        plan = run(glossary, previous=previous, cards=props)
        assert without(plan, "read", "unread") == without(clean, "read", "unread")
        assert plan["unread"] == [unread]


def test_f3_an_entry_of_a_type_step3_does_not_keep_is_skipped_as_such():
    plan = run([{"name": "회의", "type": "EVENT", "variants": [{"id": "E_MEETING"}]}, A[0]])
    assert plan["skipped"] == [{"what": "unknown_type", "id": "E_MEETING", "cardId": None, "why": "TYPE"}]
    assert [r["content"]["kind"] for r in plan["requests"]] == ["person"]


def test_f3_what_m1_4_notes_is_passed_on_with_its_phase():
    narin = known_of(A, 0)
    key = narin["record"]["recordKey"]
    split = [{**A[0], "variants": [v]} for v in A[0]["variants"]]  # one record, two entries of one name
    assert run(split, known=[narin], taken=[key])["notes"] == [
        {"code": "GROUPED_TOGETHER", "recordKey": key, "names": ["나린", "나린"], "phase": 1}]
    older = run([], previous=split, cards=cards_for(A[:1])[0], known=[narin], taken=[key])
    assert older["notes"] == [
        {"code": "ABSENT", "phase": 1, "recordKey": key, "ids": ["C_NARIN_PRESENT", "C_NARIN_CHILD"]},
        {"code": "GROUPED_TOGETHER", "recordKey": key, "names": ["나린", "나린"], "phase": 2}]


def test_f3_an_id_or_a_note_that_shows_only_an_invisible_character_is_none():
    zwsp = "​"  # a zero-width space: not white space to str.strip, and shows nothing
    props, _ = cards_for(A)
    plan = run(A, cards=props + [card("zw", zwsp)])
    assert without(plan, "read", "unread") == without(run(A, cards=props), "read", "unread")
    assert plan["unread"] == [{"source": "card", "at": "zw", "why": "NO_KEY"}]
    plan = run(A, identity={"C_NARIN_CHILD": {"constraints": [{"kind": "face_hidden", "note": zwsp}]}})
    assert [(h["what"], h["id"], h["text"]) for h in plan["heldBack"]] == [("face_hidden", "C_NARIN_CHILD", None)]


def test_f3_two_cards_that_hint_the_same_state_give_the_hint_once():
    held = Store().apply(run(B))
    cards = [card("h1", "C_NARIN_PRESENT", "C_BOYS_BROTHER_CHILD"), card("h2", "C_NARIN_PRESENT", "C_BOYS_BROTHER_CHILD")]
    plan = held.again(A, cards=cards)
    (question,) = [q for q in plan["questions"] if q["question"]["ids"][0]["id"] == "C_BOYS_BROTHER_CHILD"]
    assert question["cardIds"] == ["h1", "h2"]
    assert question["hints"] == [{"recordKey": where_key(plan, "C_NARIN_PRESENT"),
                                  "stateKey": state_key(plan, "C_NARIN_PRESENT"), "why": "sheet_link"}]


# --- 5.7 review, M-1: phase 2 reads the whole glossary before (owner's go-ahead, 2026-11-27) --------------
#
# Phase 2 used to hand M1-4 each entity of the glossary before cut down to the older cards' IDs. M1-4's doubts that
# rest on the rest of an entry or of the run could then not fire, and an ID was attached where M1-4 asks. These are the
# review's two probe cases (``M1_5_IMPORT_STEP_5_7_INDEPENDENT_REVIEW_2026-11-27.md``, M-1), written before the fix.

M1_NOW = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N_A", "ageCategory": "pre_teen"}]}]
M1_CARDS = [card("ka", "C_N_A"), card("kb", "C_N_B")]  # kb holds no ID of the current glossary: an older card


def require_asked_not_attached(previous, why):
    """C_N_B, the older card's ID, is asked with M1-4's own reason; nothing else of the glossary before is asked; the
    question is one M1-4 answers; and a second run, on what the first wrote, asks it again and plans nothing."""
    plan = run(M1_NOW, previous=previous, cards=M1_CARDS)
    require_contract(plan)
    assert [(p["id"], p["how"]) for p in plan["placed"]] == [("C_N_A", "new")]
    (question,) = plan["questions"]
    assert (question["source"], question["why"], question["cardIds"]) == ("card", None, ["kb"])
    assert question["question"]["name"] == "나린" and question["question"]["type"] == "CHARACTER"
    assert [(i["id"], i["ageCategory"], i["why"]) for i in question["question"]["ids"]] == [("C_N_B", "pre_teen", why)]
    narin, state = where_key(plan, "C_N_A"), state_key(plan, "C_N_A")
    assert [(r["kind"], r["recordKey"]) for r in plan["requests"]] == [("create", narin)]
    assert [[e["id"] for e in link["ids"]] for link in plan["links"]] == [["C_N_A"]]
    assert plan["sheets"] == [{"recordKey": narin, "stateKey": state, "cardId": "ka", "ids": ["C_N_A"]}]
    assert plan["notes"] == [] and plan["heldBack"] == [] and plan["skipped"] == []
    known = [{"record": plan["requests"][0]["content"], "link": plan["links"][0]}]
    done = resolver.answer(question["question"], {"answer": "same", "recordKey": narin, "states": {"C_N_B": None}},
                           known, by="owner:u1", at="2026-11-27T00:00:00Z", project_id=PROJECT)
    assert [e["id"] for link in done["links"] for e in link["ids"]] == ["C_N_A", "C_N_B"]
    held = Store().apply(plan)
    second = held.again(M1_NOW, previous=previous, cards=M1_CARDS)
    assert second["requests"] == [] and second["links"] == [] and second["questions"] == plan["questions"]
    return plan


def test_m1_two_ids_of_one_age_in_one_entry_before_are_asked_not_attached():
    previous = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N_A", "ageCategory": "pre_teen"},
                                                                  {"id": "C_N_B", "ageCategory": "pre_teen"}]}]
    require_asked_not_attached(previous, "SEVERAL_IDS")


def test_m1_two_entries_of_one_name_before_are_asked_not_attached():
    previous = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N_B", "ageCategory": "pre_teen"}]},
                {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_N_C", "ageCategory": "pre_teen"}]}]
    plan = require_asked_not_attached(previous, "SEVERAL_ENTRIES")
    assert "C_N_C" not in {i["id"] for q in plan["questions"] for i in q["question"]["ids"]}  # no card: not this import's


def test_m1_what_m1_4_says_of_ids_of_the_glossary_before_with_no_older_card_is_not_used():
    """M1-4 now reads the whole glossary before. Only what it says of the older cards' IDs is the import's: an ID with
    no card is neither attached nor asked, and an entry with none of them asks nothing."""
    before = copy.deepcopy(A)
    for entity in before:
        if entity["name"] == "나린의 핸드폰":
            entity["variants"] = [*entity["variants"], {"id": "I_PHONE_OLD"}]  # a second ID, with no card
    before.append({"name": "우산", "type": "ITEM", "variants": [{"id": "I_UMBRELLA"}]})  # no card at all
    persons = [e for e in B if e["type"] == "CHARACTER"]  # no item record: M1-4 calls an item of the run new
    plan = run(persons, previous=before, cards=[card("i", "I_NARIN_CELLPHONE", category="object"), card("e", "C_EUNHO_CHILD")])
    require_contract(plan)
    # 백은호's C_EUNHO_CHILD has a card: attached. C_EUNHO_PRESENT and 나린's C_NARIN_CHILD have none: not placed.
    assert [(p["id"], p["how"]) for p in plan["placed"] if p["how"] != "new"] == [("C_EUNHO_CHILD", "attached")]
    assert where(plan, "C_EUNHO_CHILD") == where(plan, "C_BAEK_EUNHO_PRETEEN") == ("백은호", "pre_teen")
    assert sorted(e["id"] for link in plan["links"] for e in link["ids"]) == [
        "C_BAEK_EUNHO_PRESENT", "C_BAEK_EUNHO_PRETEEN", "C_EUNHO_CHILD", "C_NARIN_PRESENT", "C_NARIN_PRETEEN"]
    # The phone is new to M1-4 and asked, with its carded ID only. The umbrella and 남자아이의 형 have no card: not asked.
    assert [(q["why"], q["cardIds"], q["question"]["name"], [i["id"] for i in q["question"]["ids"]])
            for q in plan["questions"]] == [("NOT_IN_GLOSSARY", ["i"], "나린의 핸드폰", ["I_NARIN_CELLPHONE"])]
