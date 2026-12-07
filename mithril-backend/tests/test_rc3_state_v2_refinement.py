"""PV12-F2b (PV-12, 2026-12-06): a condition recorded in one scene, re-described at the start of the next.

PV-12: S02's ``injure`` carried no detail, so 미라 holds the physical part ``"injured"``; S03's own first paragraph has her
with bandages over both eyes, and staging wrote that new look. The evidence check compares texts, so it raised
``PHYSICAL_WITHOUT_EVIDENCE`` (with one script ID or two). ``evaluate_scene(refinements=<mentions>)`` (only with
``rc3_step3_planning_enabled``, through ``V4Staging.refine``) accepts a staged **physical** part that names, in
``refines``, a physical or permanent part the **inherited, verified** state holds for the same person (its own ID, or
another ID of the same approved person through PV12-F2's map), and cites in ``source_refs`` paragraphs of this scene's
beats that name the staged ID. Anything less fires the finding exactly as today; off, every result is today's.

Fixture: the person's ID A is hurt by a detail-less ``injure`` in scene 2 (``"injured"``); in scene 3 the bandages are
staged, under B (A's other ID) or under A. Every reply here is hand-written. Offline and $0; the engine is real."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import VISITOR, char, ev, graph, shot

A, B = "C_HOST_SIGHTED", "C_HOST_BLIND"
KEY = "chr_host#age:adult"
PEOPLE = {A: KEY, B: KEY}
BANDAGES = "white bandages wrapped around both eyes"
INJURED = "injured"

# Scene 3's beats: P0074 names B and the visitor, P0077 names A, P0080 names the visitor only.
# The StoryPack's record of which paragraphs mention each ID (F2bR-2): P0076 is in B's beat but does not mention B.
BEATS3 = [{"beat_id": "S03_B01", "kind": "action", "actor_refs": [B, VISITOR], "text": "x", "source_refs": ["P0074"]},
          {"beat_id": "S03_B02", "kind": "action", "actor_refs": [A], "text": "x", "source_refs": ["P0077"]},
          {"beat_id": "S03_B03", "kind": "action", "actor_refs": [VISITOR], "text": "x", "source_refs": ["P0080"]},
          {"beat_id": "S03_B04", "kind": "action", "actor_refs": [B], "text": "x", "source_refs": ["P0076"]}]
M = {B: ["P0074", "P0081"], A: ["P0077"], VISITOR: ["P0074", "P0080"]}


def part(text, kind="physical", refines=None, refs=()):
    """An entry condition part in the refinement schema's shape (hand-written)."""
    return {"text": text, "kind": kind, "until": None, "refines": refines, "source_refs": list(refs)}


def bandaged(refines=INJURED, refs=("P0074",), kind="physical", text=BANDAGES):
    return part(text, kind=kind, refines=refines, refs=refs)


def scene2():
    """Scene 2: A is hurt by an ``injure`` with no detail (PV-12's S02_SH07), cited from the scene's beats."""
    return graph("S02_MEETING", [char(A, "z_door"), char(VISITOR, "z_door")],
                 [shot("SH1", kind="scene_change"), shot("SH2", [ev("injure", A, target=A, refs=["P0038"])])])


def exit2():
    result = v2.evaluate_scene(s.scene_input(scene2(), "S02_MEETING"), None)
    assert result["status"] == "accepted", result["findings"]
    return result["effectiveExit"]


def two_ids(b_parts=None, a_parts=None):
    """Scene 3, PV-12's shape: the person staged present as B; A listed off screen with the inherited part."""
    b_parts = [part(INJURED), bandaged()] if b_parts is None else b_parts
    a_parts = [part(INJURED)] if a_parts is None else a_parts
    return graph("S03_WARNING", [char(B, "z_door", conditions=b_parts), char(A, None, present=False, conditions=a_parts),
                                 char(VISITOR, "z_door")], [shot("SH9", kind="scene_change")])


def one_id(a_parts=None):
    """Scene 3 with the same ID: A present, the inherited part kept and the bandages refining it (cited from P0077)."""
    a_parts = [part(INJURED), bandaged(refs=("P0077",))] if a_parts is None else a_parts
    return graph("S03_WARNING", [char(A, "z_door", conditions=a_parts), char(VISITOR, "z_door")],
                 [shot("SH9", kind="scene_change")])


def run3(g, inherited=None, *, beats=BEATS3, release="positions", **kw):
    scene = s.scene_input(g, "S03_WARNING", release=release)
    scene["beats"] = copy.deepcopy(beats)
    return v2.evaluate_scene(scene, exit2() if inherited is None else inherited, **kw)


def findings(result):
    return [(f["rule"], f.get("entity")) for f in result["findings"]]


def refined_only(result, cid):
    """Accepted: the one finding is the record-level CONDITION_REFINED (F2bR-1 a); nothing blocks."""
    assert findings(result) == [("CONDITION_REFINED", cid)], findings(result)
    assert result["status"] == "accepted" and result["reviewItems"] == []
    assert [v["level"] for v in result["violations"]] == ["warning"]


def parts(result, cid):
    return result["effectiveExit"]["characters"][cid]["conditions"]


def stripped(g):
    """The same reply without the two refinement fields (the shape the schema has with the switch off)."""
    g = copy.deepcopy(g)
    for c in g["scene"]["entry"]["characters"]:
        for p in c.get("conditions") or []:
            p.pop("refines", None)
            p.pop("source_refs", None)
    return g


# --- today, and the switch off ----------------------------------------------------------------------------------------


def test_today_the_new_look_has_no_evidence_with_one_id_or_two():
    """PV-12 as it ran: the detail-less injury is "injured"; the bandages are another text."""
    assert [p["text"] for p in exit2()["characters"][A]["conditions"]] == [INJURED]
    assert findings(run3(stripped(one_id()))) == [("PHYSICAL_WITHOUT_EVIDENCE", A)]
    assert findings(run3(stripped(two_ids()), people=PEOPLE)) == [("PHYSICAL_WITHOUT_EVIDENCE", B)]


@pytest.mark.parametrize("kw", [pytest.param({}, id="default"), pytest.param({"refinements": None}, id="none")])
@pytest.mark.parametrize("build", [one_id, two_ids], ids=["one_id", "two_ids"])
def test_off_a_refinement_claim_is_not_read_and_every_result_is_todays(kw, build):
    """With refinements off the claim fields are ignored: the whole result equals today's on the stripped reply."""
    with_claims, today = run3(build(), people=PEOPLE, **kw), run3(stripped(build()), people=PEOPLE)
    assert with_claims == today
    assert ("PHYSICAL_WITHOUT_EVIDENCE", A if build is one_id else B) in findings(with_claims)


# --- on: the contract reply passes -------------------------------------------------------------------------------------


def test_two_ids_the_contract_reply_needs_no_repair():
    result = run3(two_ids(), people=PEOPLE, refinements=M)
    refined_only(result, B)
    [f] = result["findings"]
    assert f["level"] == "record" and f["attribute"] == "condition" and f["shot"] is None and f["eventIndex"] is None
    assert result["violations"] == [{"level": "warning", "code": "CONDITION_REFINED", "shot_id": None,
                                     "message": f["message"]}]
    assert f["evidence"] == {"text": BANDAGES, "refines": INJURED, "source_refs": ["P0074"],
                             "citedBeats": ["S03_B01: x"]}
    assert f["message"] == f"{B} is staged {BANDAGES!r} as how 'injured' looks now (P0074)"
    assert parts(result, B) == [{"text": INJURED, "kind": "physical"},
                                {"text": BANDAGES, "kind": "physical",
                                 "source": {"refines": INJURED, "source_refs": ["P0074"]}}]


def test_one_id_the_contract_reply_needs_no_repair():
    result = run3(one_id(), refinements=M)
    refined_only(result, A)
    texts = [p["text"] for p in parts(result, A)]
    assert texts == [INJURED, BANDAGES]
    assert parts(result, A)[1]["source"] == {"refines": INJURED, "source_refs": ["P0077"]}


def test_the_inherited_part_is_unchanged_and_its_provenance_too():
    on, today = run3(one_id(), refinements=M), run3(stripped(one_id()))
    assert parts(on, A)[0] == parts(today, A)[0] == exit2()["characters"][A]["conditions"][0]
    assert on["effectiveExit"]["prov"] == today["effectiveExit"]["prov"]


def test_the_anchor_is_matched_as_the_check_matches_texts_and_recorded_as_inherited():
    result = run3(one_id([part(INJURED), bandaged(refines="  Injured ", refs=("P0077",))]), refinements=M)
    refined_only(result, A)
    assert parts(result, A)[1]["source"] == {"refines": INJURED, "source_refs": ["P0077"]}


def test_several_paragraphs_each_from_a_beat_naming_the_id():
    beats = [*BEATS3, {"beat_id": "S03_B05", "kind": "action", "actor_refs": [B], "text": "x", "source_refs": ["P0081"]}]
    result = run3(two_ids([part(INJURED), bandaged(refs=("P0074", "P0081"))]), beats=beats, people=PEOPLE,
                  refinements=M)
    refined_only(result, B)
    assert result["findings"][0]["message"].endswith("looks now (P0074, P0081)")


def test_the_rule_is_the_same_under_release_none():
    result = run3(one_id(), release="none", refinements=M)
    assert "PHYSICAL_WITHOUT_EVIDENCE" not in [r for r, _ in findings(result)]


# --- on: what still fires (no invented condition) ----------------------------------------------------------------------


def _fires(result, cid, rule="PHYSICAL_WITHOUT_EVIDENCE"):
    assert (rule, cid) in findings(result), findings(result)
    assert all(p["text"] != BANDAGES for p in parts(result, cid))  # never applied: it goes to review


def test_two_ids_without_the_map_the_other_ids_condition_is_no_anchor():
    _fires(run3(two_ids(), refinements=M), B)


@pytest.mark.parametrize("people", [{A: KEY, B: "chr_host#age:child"}, {A: KEY, B: "chr_other#age:adult"}, {B: KEY}],
                         ids=["another_age", "another_record", "only_b"])
def test_two_ids_not_one_person_at_one_age_is_no_anchor(people):
    _fires(run3(two_ids(), people=people, refinements=M), B)


@pytest.mark.parametrize("refines", ["burned", "injured badly", "", None, 7], ids=["other", "longer", "empty", "none", "int"])
def test_a_refines_that_names_no_inherited_part_fires(refines):
    _fires(run3(one_id([part(INJURED), bandaged(refines=refines, refs=("P0077",))]), refinements=M), A)


@pytest.mark.parametrize("refs", [(), ("P0038",), ("P0080",), ("P0077", "P0080"), ("P0099",), (12,)],
                         ids=["none", "another_scene", "beat_not_naming_a", "one_bad_of_two", "unknown", "not_text"])
def test_a_citation_that_is_not_this_scenes_naming_beat_fires(refs):
    _fires(run3(one_id([part(INJURED), bandaged(refs=refs)]), refinements=M), A)


def test_a_beat_naming_the_other_id_is_not_enough():
    """B staged, citing P0077, whose beat names A (the same person, but not the ID staged)."""
    _fires(run3(two_ids([part(INJURED), bandaged(refs=("P0077",))]), people=PEOPLE, refinements=M), B)


def test_source_refs_that_are_not_a_list_fire():
    reply = one_id([part(INJURED), {**bandaged(), "source_refs": "P0077"}])
    _fires(run3(reply, refinements=M), A)


def test_unknown_beats_accept_nothing():
    scene = s.scene_input(one_id(), "S03_WARNING", release="positions", with_beats=False)
    result = v2.evaluate_scene(scene, exit2(), refinements=M)
    _fires(result, A)


def test_an_uninjured_person_cannot_be_given_a_condition_by_a_refinement():
    """The invented case: the visitor was never hurt; a cited paragraph naming him and A's text as anchor do not help."""
    reply = one_id()
    reply["scene"]["entry"]["characters"][1]["conditions"] = [part("a broken left arm", refines=INJURED, refs=("P0074",))]
    result = run3(reply, refinements=M)
    assert ("PHYSICAL_WITHOUT_EVIDENCE", VISITOR) in findings(result)
    assert parts(result, VISITOR) == []


def test_no_inherited_state_no_anchor():
    _fires(run3(one_id(), inherited={"characters": {}, "props": {}, "openings": {}, "place": {"condition": ""},
                                     "prov": {}}, refinements=M), A)


def test_a_temporary_anchor_is_no_anchor():
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [{"text": INJURED, "kind": "temporary", "until": "action"}]
    _fires(run3(one_id([bandaged(refs=("P0077",))]), inherited, release="none", refinements=M), A)


def test_a_part_staged_in_the_same_reply_is_no_anchor():
    """A staged "injured" never vouches for the bandages: only the verified inherited state does."""
    inherited = exit2()
    inherited["characters"][A]["conditions"] = []
    result = run3(one_id(), inherited, refinements=M)
    assert findings(result) == [("PHYSICAL_WITHOUT_EVIDENCE", A), ("PHYSICAL_WITHOUT_EVIDENCE", A)]


def test_a_permanent_refinement_still_needs_the_canon():
    result = run3(one_id([part(INJURED), bandaged(kind="permanent", refs=("P0077",))]), refinements=M)
    assert findings(result) == [("PERMANENT_WITHOUT_EVIDENCE", A)]


def test_a_canon_part_is_never_an_anchor():
    """F2bR-1 d: the reviewer's case. A permanent canon scar (a fact the record states) never anchors a refinement: an
    unhurt person cannot be given "left arm broken, in a sling" through it."""
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [{"text": "a long scar on the left cheek", "kind": "permanent",
                                                 "source": {"fact": "f1"}}]
    reply = one_id([part("a long scar on the left cheek", kind="permanent"),
                    bandaged(text="left arm broken, in a sling", refines="a long scar on the left cheek",
                             refs=("P0077",))])
    result = run3(reply, inherited, refinements=M)
    assert findings(result) == [("PHYSICAL_WITHOUT_EVIDENCE", A)]
    assert [p["text"] for p in parts(result, A)] == ["a long scar on the left cheek"]


@pytest.mark.parametrize("source", [{"fact": "f1"}, {"owner": "ans-1"}, None, {"shot": "SH2", "source_refs": []},
                                    {"shot": "SH2"}, {"source_refs": ["P0038"]}, {"shot": "SH2", "source_refs": "P0038"},
                                    {"shot": None, "source_refs": ["P0038"]}],
                         ids=["fact", "owner", "none", "no_refs", "refs_missing", "no_shot", "refs_text", "shot_none"])
def test_only_a_part_gained_by_a_sourced_event_is_an_anchor(source):
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [{"text": INJURED, "kind": "physical",
                                                 **({} if source is None else {"source": source})}]
    _fires(run3(one_id(), inherited, refinements=M), A)


@pytest.mark.parametrize("kind, source", [
    ("permanent", {"shot": "SH2", "source_refs": ["P0038"]}),
    ("temporary", {"shot": "SH2", "source_refs": ["P0038"]}),
    ("physical", {"shot": "SH2", "source_refs": ["P0038"], "refines": "injured"})],
    ids=["permanent_with_event_source", "temporary_with_event_source", "refined_with_event_source"])
def test_an_event_source_alone_does_not_make_an_anchor(kind, source):
    """Only a physical part, never a refined one, even with a shot and paragraphs in its source (belt and braces for
    F2bR-1 b and d)."""
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [{"text": INJURED, "kind": kind, "source": source,
                                                 **({"until": "action"} if kind == "temporary" else {})}]
    _fires(run3(one_id(), inherited, release="none", refinements=M), A)


def test_a_refined_part_is_never_an_anchor_in_a_later_scene():
    """F2bR-1 b: non-transitive. S03 refines "injured" to the bandages; S04 cannot refine the bandages further."""
    s03 = run3(one_id(), refinements=M)
    refined_only(s03, A)
    later = one_id([part(INJURED), part(BANDAGES), bandaged(text="both eyes removed", refines=BANDAGES,
                                                             refs=("P0077",))])
    result = run3(later, s03["effectiveExit"], refinements=M)
    assert findings(result) == [("PHYSICAL_WITHOUT_EVIDENCE", A)]


def test_an_anchor_is_refined_at_most_once_per_scene():
    """F2bR-1 c: "both hands amputated" refining "injured" passes once, visibly; a second refinement of the same
    injury in the scene is refused."""
    reply = one_id([part(INJURED), bandaged(text="both hands amputated at the wrist", refs=("P0077",)),
                    bandaged(refs=("P0077",))])
    result = run3(reply, refinements=M)
    assert findings(result) == [("CONDITION_REFINED", A), ("PHYSICAL_WITHOUT_EVIDENCE", A)]
    assert result["findings"][0]["evidence"]["text"] == "both hands amputated at the wrist"
    assert [p["text"] for p in parts(result, A)] == [INJURED, "both hands amputated at the wrist"]


def test_an_anchor_is_refined_once_across_a_persons_two_ids():
    """The same injury, refined under B and again under A (both staged), counts once."""
    reply = two_ids(a_parts=[part(INJURED), bandaged(text="burned eyelids", refs=("P0077",))])
    result = run3(reply, people=PEOPLE, refinements=M)
    assert findings(result) == [("CONDITION_REFINED", B), ("PHYSICAL_WITHOUT_EVIDENCE", A)]


def test_a_cited_paragraph_the_story_does_not_record_as_mentioning_the_person_fires():
    """F2bR-2: P0076 belongs to a beat that names B, but the StoryPack does not record B in it."""
    _fires(run3(two_ids([part(INJURED), bandaged(refs=("P0076",))]), people=PEOPLE, refinements=M), B)


def test_a_paragraph_mentioning_a_same_person_id_counts():
    """F2bR-2: the paragraph may mention the staged ID or another ID of the same person."""
    mentions = {B: [], A: ["P0074"]}
    refined_only(run3(two_ids(), people=PEOPLE, refinements=mentions), B)
    _fires(run3(two_ids(), people={A: KEY, B: KEY + "x", VISITOR: KEY + "x"}, refinements=mentions), B)


def test_a_mention_recorded_for_another_person_of_the_map_does_not_count():
    """Only the staged person's own IDs: another person of the map (another record) mentioned in P0074 does not help."""
    people = {**PEOPLE, VISITOR: "chr_visitor#age:adult", "C_VISITOR_LATER": "chr_visitor#age:adult"}
    _fires(run3(two_ids(), people=people, refinements={VISITOR: ["P0074"], "C_VISITOR_LATER": ["P0074"]}), B)


@pytest.mark.parametrize("mentions", [{}, {B: ["P0081"]}, {VISITOR: ["P0074"]}], ids=["none", "other_ref", "other_id"])
def test_no_mention_no_refinement(mentions):
    _fires(run3(two_ids(), people=PEOPLE, refinements=mentions), B)


def test_dropping_the_inherited_part_is_still_a_departure():
    """The refinement is accepted, but the contract keeps the inherited part: dropping it is the integrity departure it
    is today, and the part stays."""
    result = run3(one_id([bandaged(refs=("P0077",))]), release="none", refinements=M)
    assert findings(result) == [("CONDITION_REFINED", A), ("ENTRY_DEPARTURE", A)]
    assert [p["text"] for p in parts(result, A)] == [INJURED, BANDAGES]


def test_the_first_claim_for_a_text_counts():
    reply = one_id([part(INJURED), bandaged(refs=("P0077",)), bandaged(refs=("P0080",))])
    result = run3(reply, refinements=M)
    refined_only(result, A)  # the same part twice is one refinement


def test_a_part_with_no_claim_claims_nothing_so_a_later_claim_of_the_same_text_counts():
    reply = one_id([part(INJURED), part(BANDAGES), bandaged(refs=("P0077",))])
    refined_only(run3(reply, refinements=M), A)


def test_an_empty_condition_part_is_skipped_as_the_entry_skips_it():
    reply = one_id([None, part(INJURED), bandaged(refs=("P0077",))])
    result = run3(reply, refinements=M)
    refined_only(result, A)
    assert [p["text"] for p in parts(result, A)] == [INJURED, BANDAGES]


def test_source_refs_that_are_a_tuple_are_no_citation():
    """Only a list (what a JSON reply gives) is read as citations."""
    reply = one_id([part(INJURED), {**bandaged(), "source_refs": ("P0077",)}])
    _fires(run3(reply, refinements=M), A)


def test_the_reply_and_the_map_are_never_changed():
    reply, people = two_ids(), dict(PEOPLE)
    before = copy.deepcopy(reply)
    run3(reply, people=people, refinements=M)
    assert reply == before and people == PEOPLE


# --- the request field: inherited_conditions_v2 -------------------------------------------------------------------------


def test_the_field_lists_each_persons_event_made_injuries_once():
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [
        {"text": INJURED, "kind": "physical", "source": {"shot": "SH2", "source_refs": ["P0038"]}},
        {"text": "drowsy", "kind": "temporary", "until": "action"},
        {"text": "a scar on the cheek", "kind": "permanent", "source": {"fact": "f1"}},
        {"text": "bruised", "kind": "physical", "source": {"refines": INJURED, "source_refs": ["P0074"]}}]
    inherited["characters"][B] = {**copy.deepcopy(inherited["characters"][A]), "present": False,
                                  "conditions": [{"text": "Injured", "kind": "physical",
                                                  "source": {"shot": "SH3", "source_refs": ["P0040"]}},
                                                 {"text": "cut hand", "kind": "physical"}]}
    got = v2.inherited_conditions_v2(inherited, [B, VISITOR], PEOPLE)
    # IDs in sorted order (B, A), each anchor in ID order, each text once (the check's own text key); never a temporary,
    # canon, refined or unsourced part.
    assert got == [{"ids": [B, A], "conditions": [{"text": "Injured", "kind": "physical", "until": None}]}]


def test_the_field_keeps_two_people_of_the_map_apart():
    """F2bR-4: two different people in the map, both in the cast, each with their own injury."""
    c, d = "C_GUEST_A", "C_GUEST_B"
    inherited = exit2()
    hurt = lambda text: {"text": text, "kind": "physical", "source": {"shot": "SH2", "source_refs": ["P0038"]}}
    inherited["characters"][c] = {**copy.deepcopy(inherited["characters"][A]), "conditions": [hurt("a cut lip")]}
    inherited["characters"][d] = {**copy.deepcopy(inherited["characters"][A]), "conditions": []}
    people = {A: KEY, B: KEY, c: "chr_guest#age:adult", d: "chr_guest#age:adult"}
    got = v2.inherited_conditions_v2(inherited, [B, d], people)
    assert got == [{"ids": [c, d], "conditions": [{"text": "a cut lip", "kind": "physical", "until": None}]},
                   {"ids": [B, A], "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]


def test_the_field_groups_by_the_map_and_lists_every_id_of_the_person():
    got = v2.inherited_conditions_v2(exit2(), [B, VISITOR], PEOPLE)
    assert got == [{"ids": sorted([A, B]), "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]


def test_the_field_without_the_map_lists_only_the_ids_own_parts():
    assert v2.inherited_conditions_v2(exit2(), [B, VISITOR], None) == []
    assert v2.inherited_conditions_v2(exit2(), [A, VISITOR], None) == [
        {"ids": [A], "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]


@pytest.mark.parametrize("inherited", [None, {}, {"characters": {A: {"conditions": []}}}], ids=["none", "empty", "v1"])
def test_the_field_is_empty_without_a_verified_state(inherited):
    assert v2.inherited_conditions_v2(inherited, [A, B], PEOPLE) == []


def test_the_field_ignores_a_cast_entry_that_is_not_an_id():
    assert v2.inherited_conditions_v2(exit2(), [None, A, 7], None) == [
        {"ids": [A], "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]


def test_the_field_is_empty_for_a_cast_with_nothing_to_show():
    assert v2.inherited_conditions_v2(exit2(), [VISITOR, "L_HOST_STUDIO_APARTMENT"], PEOPLE) == []


def test_the_field_names_the_anchors_the_check_accepts():
    """What staging is shown is exactly what the check accepts as an anchor for the staged ID."""
    [shown] = v2.inherited_conditions_v2(exit2(), [B], PEOPLE)
    for c in shown["conditions"]:
        reply = two_ids([part(c["text"]), bandaged(refines=c["text"])])
        refined_only(run3(reply, people=PEOPLE, refinements=M), B)
