"""Step 3 M1 (S3-101): versions, approval and history. M1's free acceptance criterion A5 (a series record not confirmed
for an episode is treated as not approved for it) and the Step 3 proposal's sections 5.4, 9.3 and 12.15.

Names such as "review 1 B2" are findings of the independent review of 2026-11-25, "review 3" of the third one the same day:
each has a test here. The people are
built by the resolver from the recorded glossaries, read only, so the slices are tested together.
"""

from __future__ import annotations

import copy
import itertools
import json
import random
from datetime import datetime
from pathlib import Path

import pytest

from app.core import rc3_bible_bindings
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_versions as versions
from app.core.rc3_step3_versions import VersionError

FIXTURES = Path(__file__).parent / "fixtures" / "rc3_source_checks"
GLOSSARY_A = json.loads((FIXTURES / "sabangsin_paid_check.json").read_text(encoding="utf-8"))["glossary"]
GLOSSARY_B = json.loads((FIXTURES / "sabangsin_runtime_444b36b9.json").read_text(encoding="utf-8"))["glossary"]
T = [f"2026-11-25T{h:02d}:00:00Z" for h in range(24)]
OWNER_ID = "u1"
OWNER = "owner:u1"
OTHER = "owner:u2"  # a person, and not the one who approves here
MODEL = "model:proposal"
READ = "read:sheet.png"
SCRIPT = "script:m1"
WRITERS = (OWNER, OTHER, MODEL, READ, SCRIPT)
STORY = [{"id": "P0001", "text": "나린의 검은 머리가 흩날렸다. 갈색 머리로도 보였다. 얼굴은 보이지 않았다."}]
TEXTS = {"ep1": STORY, "ep2": STORY, "ep3": STORY}
ADULT, CHILD = "state_st_adult", "state_st_child"
ALL = ["record", ADULT, CHILD]
HAIR = "shared.hairColour"


def narin():
    """나린 as code makes her: two ages, a sheet each, nothing about a look."""
    record = records.new_record("person", "chr_1", {"ko": "나린"})
    record["role"] = {"value": "main", "origin": "glossary"}
    record["states"] = [resolver.age_state("st_adult", "young_adult", "나린"),
                        resolver.age_state("st_child", "pre_teen", "나린")]
    record["states"][0]["sheet"] = {"cardId": "p1"}
    return record


# --- operations, as they are asked for -----------------------------------------------------------


def suggest(where, ko):
    return {"op": "suggest", "where": where, "text": {"ko": ko}}


def state(where, ko, quote="검은 머리", episode="ep1", paragraph="P0001"):
    return {"op": "state", "where": where, "text": {"ko": ko}, "quote": quote, "paragraph": paragraph, "episode": episode}


def design(where, ko):
    return {"op": "design", "where": where, "text": {"ko": ko}}


def op(name, **fields):
    return {"op": name, **fields}


def add_state(key, kind="age", **changes):
    made = {"stateKey": key, "kind": kind, "label": {"ko": key}, "ageCategory": None, "modifies": None, "appearance": {},
            "appliesTo": "ids", "sheet": None}
    if kind != "age":
        made.update(modifies="st_adult", appliesTo="moments")
    return op("addState", **{**made, **changes})


def add_rule(key="vis_1", **changes):
    return op("addRule", **{"ruleKey": key, "what": "face", "shown": "hidden", "part": None, "scope": "moments",
                            "how": None, "text": {"ko": "얼굴이 보이지 않는다"}, **changes})


def alias(text="나린", quote="나린의 검은 머리", episode="ep1"):
    return op("alias", text=text, quote=quote, paragraph="P0001", episode=episode)


# --- an episode's link ---------------------------------------------------------------------------


def link(**changes):
    made = records.new_link("chr_1")
    made["ids"] = [{"id": "C_NARIN_PRESENT", "stateKey": "st_adult", "from": "glossary", "by": "script:resolver"},
                   {"id": "C_NARIN_CHILD", "stateKey": "st_child", "from": "glossary", "by": "script:resolver"}]
    return {**made, **changes}


def use(link_=None, from_series=False):
    return [{"link": link_ if link_ is not None else link(), "fromSeries": from_series}]


def with_id(script_id, key):
    return link(ids=[*link()["ids"], {"id": script_id, "stateKey": key, "from": "script", "by": OWNER}])


class Record:
    """One record's history. Every change is applied, and everything is checked again after it."""

    def __init__(self, content=None, by=SCRIPT, links=()):
        self.links, self.clock, self.past = list(links), 0, []
        self.history = None
        self.do(versions.create(content or narin(), by=by, at=T[0], reason="from the glossary"))

    @property
    def approved(self):
        return versions.approved(self.history, self.head["approvedVersion"])

    def do(self, result):
        before = copy.deepcopy(self.history)
        new = versions.applied(self.history, result)
        assert versions.history_errors(new) == [] and versions.seal_errors(new) == []
        assert before is None or versions.extends(before, new) == []
        assert self.history == before  # nothing is changed in place
        # what is written, put over what is there, is the new history: what a store does
        there = {d["version"]: d for d in (before or {"versions": []})["versions"]}
        assert result["versions"] and all(there.get(d["version"]) != d for d in result["versions"])
        assert new["versions"] == [d for _, d in sorted({**there, **{d["version"]: d for d in result["versions"]}}.items())]
        assert new["head"] == result["head"]
        assert new["decisions"] == [*(before or {"decisions": []})["decisions"], result["decision"]]
        assert json.loads(json.dumps(new, ensure_ascii=False)) == new
        self.past.append(copy.deepcopy(new))
        self.history = new
        return result

    def now(self):
        self.clock += 1
        return f"2026-11-25T10:{self.clock // 60 % 60:02d}:{self.clock % 60:02d}Z"

    @property
    def head(self):
        return self.history["head"]

    @property
    def read(self):
        return self.head["decisions"]

    def doc(self, number):
        return next(d for d in self.history["versions"] if d["version"] == number)

    def content(self):
        return versions.current(self.history)

    def fact(self, where):
        return versions.facts_of(self.content())[where]

    def change(self, *ops, by=OWNER, **given):
        return self.do(versions.change(self.history, list(ops), **{
            "decisions": self.read, "by": by, "at": self.now(), "reason": "why", "links": self.links, "texts": TEXTS, **given}))

    def approve(self, named=None, **given):
        return self.do(versions.approve(self.history, **{
            "version": self.head["pendingVersion"], "decisions": self.read, "owner_id": OWNER_ID, "by": OWNER,
            "named": versions.waiting(self.history) if named is None else named, "at": self.now(), "reason": "reviewed",
            **given}))

    def discard(self, **given):
        return self.do(versions.discard(self.history, **{
            "version": self.head["pendingVersion"], "decisions": self.read, "owner_id": OWNER_ID, "by": OWNER,
            "at": self.now(), "reason": "not this", "links": self.links, **given}))


def approved_record(**given):
    record = Record(**given)
    record.approve()
    return record


def storied():
    """An approved record with a story fact, a suggestion and a design."""
    record = Record()
    record.change(state(HAIR, "검은 머리"), suggest("shared.eyes", "갈색"), by=MODEL)
    record.change(design("shared.skin", "흰"))
    record.approve()
    return record


def code(call, *args, **kwargs) -> str:
    with pytest.raises(VersionError) as caught:
        call(*args, **kwargs)
    return caught.value.code


def refused(call, *args, **kwargs) -> str:
    with pytest.raises(VersionError) as caught:
        call(*args, **kwargs)
    return str(caught.value)


def rehash(history):
    """The log's chain made to fit again, as somebody with write access to every document would."""
    previous = None
    for entry in history["decisions"]:
        entry["previous"] = previous
        previous = versions.digest(entry)
    history["head"]["lastDecision"] = previous
    return history


# --- a new record --------------------------------------------------------------------------------


def test_a_new_record_is_version_1_pending_and_nothing_of_it_counts():
    record = Record()
    (doc,) = record.history["versions"]
    assert (doc["version"], doc["state"], doc["revision"], doc["basedOn"], doc["approvals"]) == (1, "pending", 1, None, {})
    (entry,) = record.history["decisions"]
    assert record.head == {"schema": "rc3.step3.head.v1", "recordKey": "chr_1", "approvedVersion": None, "pendingVersion": 1,
                           "lastVersion": 1, "decisions": 1, "lastDecision": versions.digest(entry),
                           "usedStates": ["st_adult", "st_child"], "usedRules": []}
    assert (entry["n"], entry["previous"], entry["kind"], entry["by"], entry["at"], entry["reason"], entry["digest"]) == (
        1, None, "create", SCRIPT, T[0], "from the glossary", versions.digest(narin()))
    assert entry["detail"] == {"content": narin()} and versions.waiting(record.history) == ALL
    assert versions.for_episode(record.history, link(), from_series=False) is None
    assert code(versions.approved, record.history, 1) == "NOT_APPROVED"


@pytest.mark.parametrize("kind", records.KINDS)
def test_every_kind_of_record_is_versioned(kind):
    record = Record(records.new_record(kind, "key_1", {"ko": "이름"}))
    record.approve(["record"])
    assert (record.head["approvedVersion"], record.head["pendingVersion"]) == (1, None)
    assert versions.approved(record.history, 1) == {
        "content": record.content(), "parts": ["record"], "digest": versions.digest(record.content())}


def first(**changes):
    return {**narin(), **changes}


def with_shared(fact):
    return first(shared={"eyes": fact})


@pytest.mark.parametrize(
    ("content", "by", "why"),
    [
        (with_shared(facts.design({"ko": "갈색"}, by=OWNER, at=T[0])), OWNER, "FIRST"),
        (with_shared(facts.design({"ko": "갈색"}, by=OWNER, at=T[0])), SCRIPT, "FIRST"),
        (with_shared(facts.source({"ko": "a"}, quote="검은", paragraph="P0001", episode="ep1", paragraphs=STORY, by=MODEL,
                                  at=T[0])), MODEL, "FIRST"),
        (with_shared(facts.suggested({"ko": "갈색"}, by=MODEL, at=T[0])), SCRIPT, "FIRST"),
        (with_shared(facts.reject(facts.suggested({"ko": "갈색"}, by=OWNER, at=T[0]), by=OWNER, at=T[0])), OWNER, "FIRST"),
        (with_shared(facts.source({"ko": "a"}, quote="없음", paragraph="P0001", episode="ep1", paragraphs=STORY, by=MODEL,
                                  at=T[0])), MODEL, "FIRST"),
        (first(), READ, "NOT_THEIRS"), (first(), MODEL, "NOT_THEIRS"),
        (first(), OWNER, "NOT_THEIRS"),  # Q7: a role is the glossary's, and a person writes none
        (first(role=None), MODEL, "NOT_THEIRS"),  # a sheet of a state
        (first(role=None, states=[]), READ, "NOT_THEIRS"),
        (with_shared(facts.suggested({"ko": "갈색"}, by=SCRIPT, at=T[1])), SCRIPT, "FIRST"),  # made at another time
        (first(role=None, names={"display": {"ko": "나린"}, "aliases": [records.alias(
            "나린", quote="나린의", paragraph="P0001", episode="ep1", paragraphs=STORY, by=OWNER, at=T[0])]}), OWNER, "FIRST"),
        (first(visibility=[{"ruleKey": "vis_1", "what": "face", "shown": "hidden", "part": None, "scope": "always", "how": None,
                            "stated": facts.unknown()}]), SCRIPT, "FIRST"),
        (first(visualReference="st_adult"), SCRIPT, "NOT_THEIRS"),
        (first(role=None, visualReference="st_adult"), MODEL, "NOT_THEIRS"),
        (first(stateMoments={}), SCRIPT, "CONTENT"), (None, SCRIPT, "CONTENT"), ("x", SCRIPT, "CONTENT"), ({}, SCRIPT, "CONTENT"),
        ({1: 2}, SCRIPT, "CONTENT"), (first(names={"display": {}, "aliases": []}), SCRIPT, "CONTENT"),
    ],
)
def test_a_new_record_brings_suggestions_of_its_own_writer_and_nothing_that_was_decided(content, by, why):
    """Review 2 B3, review 1 M2: no quote was checked and nobody decided anything."""
    assert code(versions.create, content, by=by, at=T[0], reason="r") == why


def test_a_new_record_may_bring_suggestions():
    content = with_shared(facts.suggested({"ko": "갈색"}, by=SCRIPT, at=T[0]))
    content["visibility"] = [{"ruleKey": "vis_1", "what": "face", "shown": "hidden", "part": None, "scope": "always", "how": None,
                              "stated": facts.suggested({"ko": "얼굴이 보이지 않는다"}, by=SCRIPT, at=T[0])}]
    record = Record(content)
    assert versions.waiting(record.history) == [*ALL, "rule_vis_1"] and record.head["usedRules"] == ["vis_1"]
    nobodys = first(role=None)
    nobodys["states"][0]["sheet"] = None
    Record(nobodys, by=MODEL)
    Record(with_shared(facts.unknown()))
    assert Record().history["decisions"][0]["reason"] == versions.create(narin(), by=SCRIPT, at=T[0], reason="  from the glossary ")[
        "decision"]["reason"]
    Record(first(role=None, visualReference="st_adult"), by=OWNER)
    prop = records.new_record("prop", "prop_1", {"ko": "핸드폰"})
    prop["sheet"] = {"cardId": "i1"}
    Record(prop, by=SCRIPT)
    assert code(versions.create, prop, by=MODEL, at=T[0], reason="r") == "NOT_THEIRS"


# --- approval by parts ---------------------------------------------------------------------------


def test_an_approval_names_its_parts_and_says_who_when_and_why():
    record = Record()
    result = record.approve(["record", ADULT])
    at = result["decision"]["at"]
    assert record.doc(1)["state"] == "approved" and record.doc(1)["decidedBy"] == OWNER and record.doc(1)["decidedAt"] == at
    assert record.doc(1)["approvals"] == {p: {"version": 1, "by": OWNER, "at": at} for p in ("record", ADULT)}
    assert versions.approved(record.history, 1)["parts"] == ["record", ADULT]
    entry = record.history["decisions"][-1]
    assert (entry["kind"], entry["version"], entry["by"], entry["reason"]) == ("approve", 1, OWNER, "reviewed")
    assert entry["before"] == {"approvedVersion": None, "pendingVersion": 1, "lastVersion": 1}
    assert entry["after"] == {"approvedVersion": 1, "pendingVersion": 2, "lastVersion": 2}
    assert entry["detail"] == {"parts": ["record", ADULT], "next": 2, "left": {"conflicts": 0, "suggestions": 0}}


def test_review_1_b2_review_2_b1_a_part_that_was_not_named_is_approved_later_as_it_is():
    record = Record()
    record.approve(["record", ADULT])
    assert record.head["pendingVersion"] == 2 and versions.waiting(record.history) == [CHILD]
    assert record.content() == narin()
    record.approve([CHILD])
    assert (record.head["approvedVersion"], record.head["pendingVersion"]) == (2, None)
    assert versions.approved(record.history, 2) == {"content": narin(), "parts": ALL, "digest": versions.digest(narin())}
    assert {p: g["version"] for p, g in record.doc(2)["approvals"].items()} == {"record": 1, ADULT: 1, CHILD: 2}


def test_review_1_b2_review_2_b2_an_approved_version_holds_approved_parts_only():
    record = Record()
    record.approve(["record", ADULT])
    assert [s["stateKey"] for s in versions.approved(record.history, 1)["content"]["states"]] == ["st_adult"]
    record.change(add_state("st_new"), design("states.st_new.outfit", "초안"), design("states.st_adult.outfit", "교복"),
                  op("name", display={"ko": "이나린"}))
    record.approve(["record"])
    found = versions.approved(record.history, 2)
    assert found["parts"] == ["record", ADULT] and found["content"]["names"]["display"] == {"ko": "이나린"}
    assert [(s["stateKey"], s["appearance"]) for s in found["content"]["states"]] == [("st_adult", {})]
    record.discard()
    assert record.content() == found["content"]  # what was approved, all of it and nothing else


def test_a_part_that_is_not_named_keeps_its_approved_content_and_its_change_stays_pending():
    record = approved_record()
    record.change(design("states.st_adult.outfit", "교복"), design("states.st_child.outfit", "원피스"),
                  design("shared.eyes", "갈색 눈"))
    before = record.content()
    record.approve([ADULT])
    assert (record.head["approvedVersion"], record.head["pendingVersion"], record.head["lastVersion"]) == (2, 3, 3)
    content = versions.approved(record.history, 2)["content"]
    assert content["states"][0]["appearance"] and not content["states"][1]["appearance"] and content["shared"] == {}
    assert record.content() == before and versions.waiting(record.history) == ["record", CHILD]
    assert record.doc(3)["basedOn"] == 2
    record.approve([CHILD])
    record.approve(["record"])
    assert (record.head["approvedVersion"], record.head["pendingVersion"]) == (4, None)
    assert versions.approved(record.history, 4)["content"] == before


def test_review_1_l6_what_goes_on_pending_keeps_who_wrote_it():
    record = approved_record()
    record.change(suggest("shared.eyes", "갈색"), by=MODEL)
    at = record.doc(2)["updatedAt"]
    record.change(design("states.st_adult.outfit", "교복"), by=OTHER)
    record.approve([ADULT])
    assert (record.doc(3)["createdBy"], record.doc(3)["createdAt"]) == (MODEL, at)
    assert record.doc(3)["updatedBy"] == OTHER and record.doc(3)["updatedAt"] > at and record.doc(3)["revision"] == 1
    assert record.doc(3)["approvals"] == {} and record.doc(3)["reason"] is None


def test_review_1_t1_an_approval_names_the_version_that_was_approved_last():
    record = approved_record()
    record.change(design("states.st_adult.outfit", "교복"))
    at = record.approve(by=OTHER, owner_id="u2")["decision"]["at"]
    assert record.doc(2)["approvals"] == {"record": {"version": 1, "by": OWNER, "at": record.doc(1)["decidedAt"]},
                                          ADULT: {"version": 2, "by": OTHER, "at": at},
                                          CHILD: {"version": 1, "by": OWNER, "at": record.doc(1)["decidedAt"]}}


def test_a_rule_is_approved_by_itself():
    """Section 11.10 asks for a hidden-face rule one by one; an approval of the record is not one of its rules."""
    record = Record()
    record.change(add_rule(quote="얼굴은 보이지 않았다", paragraph="P0001", episode="ep1", scope="always"), by=MODEL)
    record.approve(ALL)
    assert versions.approved(record.history, 1)["content"]["visibility"] == []
    assert versions.waiting(record.history) == ["rule_vis_1"]
    record.approve(["rule_vis_1"])
    assert len(versions.approved(record.history, 2)["content"]["visibility"]) == 1


def test_review_2_m8_what_is_approved_stands_by_itself():
    record = Record()
    record.change(add_state("st_robe", "outfit", modifies="st_child"), op("visualReference", stateKey="st_child"))
    assert "STATE_UNKNOWN:$.visualReference" in refused(record.approve, ["record", ADULT])
    assert "MODIFIES:$.states[1].modifies" in refused(record.approve, ["record", ADULT, "state_st_robe"])
    record.approve(["record", CHILD])
    record.approve(["state_st_robe"])
    assert versions.approved(record.history, 2)["parts"] == ["record", CHILD, "state_st_robe"]


def test_what_is_left_undecided_is_written_in_the_approval():
    record = Record()
    record.change(state(HAIR, "검은 머리"), suggest("shared.eyes", "갈색"), suggest("states.st_adult.outfit", "교복"),
                  add_rule(), by=MODEL)
    record.change(state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    assert record.approve(["record"])["decision"]["detail"]["left"] == {"conflicts": 1, "suggestions": 1}
    content = versions.approved(record.history, 1)["content"]
    assert facts.value(content["shared"]["hairColour"]) is None and facts.value(content["shared"]["eyes"]) is None
    assert record.approve([ADULT])["decision"]["detail"]["left"] == {"conflicts": 0, "suggestions": 1}
    assert record.approve(["rule_vis_1"])["decision"]["detail"]["left"] == {"conflicts": 0, "suggestions": 1}
    assert record.approve([CHILD])["decision"]["detail"]["left"] == {"conflicts": 0, "suggestions": 0}


def said_twice(record, where, *, approve_first=True):
    """Two story statements that disagree, in ``where``; the first one was approved (or not)."""
    record.change(state(where, "검은색"), by=MODEL)
    if approve_first:
        record.approve()
    at = where.replace("[+]", "[0]")
    record.change(state(at, "갈색", "갈색 머리", "ep2"), by=MODEL)
    assert len(facts.open_conflicts(record.fact(at))) == 1 and facts.value(record.fact(at)) is None
    return at


def test_review_3_v3_d_an_approval_for_another_reason_takes_no_approved_value_away():
    """The reproduction of the third review: an approved eye colour, a later run that reads another, and an approval that is
    asked for because of an English name."""
    record = Record()
    record.change(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL)
    record.approve()
    record.change(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    record.change(op("name", display={"ko": "나린", "en": "Narin"}))
    before = copy.deepcopy(record.history)
    with pytest.raises(VersionError) as caught:
        record.approve(["record"])
    assert caught.value.code == "OPEN_CONFLICT"
    assert str(caught.value) == "OPEN_CONFLICT: story statements disagree where a value was approved: shared.eyes"
    assert record.history == before and versions.waiting(record.history) == ["record"]
    assert facts.value(record.approved["content"]["shared"]["eyes"]) == {"ko": "갈색"}
    assert versions.for_episode(record.history, link(), from_series=False) == counts_at(1)
    record.change(op("choose", where="shared.eyes", text={"ko": "검은색"}, reason="2화가 맞다"))  # settled, and then approved
    record.approve(["record"])
    assert facts.value(record.approved["content"]["shared"]["eyes"]) == {"ko": "검은색"}
    assert record.approved["content"]["names"]["display"] == {"ko": "나린", "en": "Narin"}
    assert facts.value(versions.approved(record.history, 1)["content"]["shared"]["eyes"]) == {"ko": "갈색"}


@pytest.mark.parametrize(("where", "part"), [
    ("shared.eyes", "record"), ("shared.marks[+]", "record"), ("behaviour.speech[+]", "record"),
    ("states.st_adult.outfit", ADULT), ("states.st_child.accessories[+]", CHILD)])
def test_review_3_v3_d_the_field_is_named_wherever_it_stands(where, part):
    record = Record()
    at = said_twice(record, where)
    for approve_for in (op("name", display={"ko": "다른 이름"}), design("states.st_adult.skin", "흰"), design("states.st_child.skin", "흰")):
        record.change(approve_for)
    assert refused(record.approve, [part]).endswith(f": {at}")
    assert refused(record.approve).endswith(f": {at}")
    others = [p for p in versions.waiting(record.history) if p != part]
    record.approve(others)  # a part that does not hold it is approved as before, and the conflict waits
    assert facts.value(versions.facts_of(record.approved["content"])[at]) == {"ko": "검은색"}
    assert versions.waiting(record.history) == [part] and refused(record.approve, [part]).endswith(f": {at}")
    record.change(op("choose", where=at, reason="1화"))
    record.approve([part])
    assert facts.value(versions.facts_of(record.approved["content"])[at]) == {"ko": "검은색"}


@pytest.mark.parametrize(("kind", "where"), [("group", "look.who"), ("group", "size"), ("prop", "look.colour"), ("prop", "look.marks[+]")])
def test_review_3_v3_d_groups_and_props_too(kind, where):
    record = Record(records.new_record(kind, "chr_1", {"ko": "이름"}))
    at = said_twice(record, where)
    assert refused(record.approve, ["record"]).endswith(f": {at}")


def test_review_3_v3_d_a_rules_statement_too_and_every_field_is_named():
    record = Record()
    record.change(add_rule(quote="얼굴은 보이지 않았다", paragraph="P0001", episode="ep1"), state(HAIR, "검은 머리"),
                  state("states.st_adult.eyes", "갈색", "갈색 머리"), by=MODEL)
    record.approve()
    record.change(state("visibility.vis_1", "손만 보인다", "얼굴은 보이지 않았다", "ep2"), state(HAIR, "은발", "갈색 머리", "ep2"),
                  state("states.st_adult.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    assert refused(record.approve, ["rule_vis_1"]).endswith(": visibility.vis_1")
    said = refused(record.approve)
    assert sorted(said.split(": ")[-1].split(", ")) == sorted(["visibility.vis_1", HAIR, "states.st_adult.eyes"])
    assert code(record.approve, ["record", "rule_vis_1"]) == "OPEN_CONFLICT"


def test_review_3_v3_d_only_a_value_that_was_approved_is_protected():
    """What was never approved, or counted for nothing when it was, is approved as what it is, as before."""
    record = Record()
    at = said_twice(record, "shared.eyes", approve_first=False)
    assert record.approve()["decision"]["detail"]["left"]["conflicts"] == 1  # the first approval: nothing counted before
    record.change(op("name", display={"ko": "이나린"}))
    record.approve(["record"])  # and it still does not
    assert facts.value(record.approved["content"]["shared"]["eyes"]) is None
    record.change(op("choose", where=at, reason="1화"))
    record.approve(["record"])
    record.change(state(at, "은색", "얼굴은", "ep3"), by=MODEL)  # now it does
    assert code(record.approve, ["record"]) == "OPEN_CONFLICT"
    record.change(op("choose", where=at, reason="1화"))
    said_new = Record()
    said_new.approve()
    said_twice(said_new, "shared.skin", approve_first=False)  # a field that was not there
    said_new.approve()
    suggested = Record()
    suggested.change(suggest("shared.face", "둥근"), by=MODEL)
    suggested.approve()  # a suggestion that was approved counted for nothing
    suggested.change(op("reject", where="shared.face"))
    said_twice(suggested, "shared.face", approve_first=False)
    suggested.approve()


def test_review_3_v3_d_an_override_and_a_statement_that_was_settled():
    record = Record()
    record.change(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL)
    record.change(op("override", where="shared.eyes", text={"ko": "은색"}, reason="설정"))
    record.approve()
    record.change(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    assert refused(record.approve, ["record"]).endswith(": shared.eyes")  # what the story says is open, under the override too
    record.change(op("withdraw", where="shared.eyes", reason="원작대로"))
    assert facts.value(record.fact("shared.eyes")) is None and code(record.approve, ["record"]) == "OPEN_CONFLICT"
    record.change(op("choose", where="shared.eyes", reason="1화"))
    record.approve(["record"])
    assert facts.value(record.approved["content"]["shared"]["eyes"]) == {"ko": "갈색"}
    record.change(state("shared.eyes", "검은색", "나린의 검은 머리", "ep2"), by=MODEL)  # opened again, with a longer quote
    assert len(facts.open_conflicts(record.fact("shared.eyes"))) == 1
    assert code(record.approve, ["record"]) == "OPEN_CONFLICT"


def test_review_3_v3_d_no_entry_of_a_log_does_it_either():
    """Neither a result that is applied, nor an entry that is written with every document around it."""
    record = storied()
    record.change(state(HAIR, "갈색 머리", "갈색 머리", "ep2"), by=MODEL)
    head, content = record.head, record.content()
    entry = {"schema": "rc3.step3.decision.v1", "n": head["decisions"] + 1, "previous": head["lastDecision"], "kind": "approve",
             "recordKey": "chr_1", "version": 2, "digest": versions.digest(content), "by": OWNER, "at": T[5], "reason": "r",
             "before": {k: head[k] for k in ("approvedVersion", "pendingVersion", "lastVersion")},
             "after": {"approvedVersion": 2, "pendingVersion": None, "lastVersion": 2},
             "detail": {"parts": ["record"], "next": None, "left": {"conflicts": 1, "suggestions": 1}}}
    assert code(versions.applied, record.history, {"head": {}, "versions": [], "decision": entry}) == "OPEN_CONFLICT"
    written = rewritten({**record.history, "decisions": [*record.history["decisions"], entry]}, entry["n"], content)
    assert versions.seal_errors(written) == [] and "OPEN_CONFLICT" in versions.history_errors(written)[0]
    assert HAIR in versions.history_errors(written)[0] and code(versions.change, written, [design("shared.build", "x")], decisions=6,
                                                                by=OWNER, at=T[6], reason="r", links=[]) == "HISTORY"


@pytest.mark.parametrize(
    ("named", "expected"),
    [([], "PARTS"), (None, "PARTS"), ("record", "PARTS"), (["record", "record"], "PARTS"), ([3], "PARTS"), ([["record"]], "PARTS"),
     ({"record": 1}, "PARTS"), (["\ud800"], "PARTS"), (["state_st_x"], "PART_UNKNOWN"), (["record", "x"], "PART_UNKNOWN"),
     ([ADULT], "RECORD_FIRST")])
def test_an_approval_that_names_no_part_of_the_record_is_refused(named, expected):
    record = Record()
    assert code(versions.approve, record.history, version=1, decisions=1, named=named, owner_id=OWNER_ID, by=OWNER, at=T[1],
                reason="r") == expected


def test_a_part_that_is_approved_and_not_changed_is_not_approved_again():
    record = approved_record()
    record.change(design("states.st_child.outfit", "원피스"))
    for named in (["record"], [ADULT], [CHILD, ADULT]):
        assert code(record.approve, named) == "PART_APPROVED"


@pytest.mark.parametrize("by", [OTHER, MODEL, SCRIPT, READ, "owner:u1 ", "owner:U1"])
def test_only_the_owner_the_caller_names_approves_or_discards(by):
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    for owner_id in (OWNER_ID, None, "", " ", 1, True, ["u1"], "\ud800"):
        for act in (record.approve, record.discard):
            before = copy.deepcopy(record.history)
            assert code(act, by=by, owner_id=owner_id) in ("OWNER", "OWNER_UNKNOWN")
            assert record.history == before
    for owner_id in (None, "", 1, True):
        assert code(record.approve, owner_id=owner_id) == "OWNER_UNKNOWN"
    assert code(record.approve, owner_id=OWNER) == "OWNER"  # an id, not an actor
    assert code(record.approve, owner_id=1, by="owner:1") == "OWNER_UNKNOWN"  # review 2 L3


def test_the_approver_is_the_callers_to_say():
    """The approver of characters, groups and props is an open decision: nothing here knows a name."""
    record = Record()
    record.approve(by=OTHER, owner_id="u2")
    assert record.doc(1)["decidedBy"] == OTHER and rc3_bible_bindings.owner_actor("u2") == OTHER


# --- decided versions are immutable --------------------------------------------------------------


def test_a_decided_version_never_changes_whatever_comes_after():
    record = approved_record()
    kept = {1: copy.deepcopy(record.doc(1))}
    record.change(design("shared.eyes", "갈색"), design("states.st_adult.outfit", "교복"))
    record.approve(["record"])
    kept[2] = copy.deepcopy(record.doc(2))
    record.discard()
    kept[3] = copy.deepcopy(record.doc(3))
    record.change(design("shared.eyes", "검은"))
    record.approve()
    for number, doc in kept.items():
        assert record.doc(number) == doc
    assert [(d["version"], d["state"]) for d in record.history["versions"]] == [
        (1, "approved"), (2, "approved"), (3, "discarded"), (4, "approved")]


def test_a_decided_version_is_neither_approved_nor_discarded():
    record = approved_record()
    decide = {"by": OWNER, "at": T[3], "reason": "r", "owner_id": OWNER_ID}

    def both(expected, version):
        before = copy.deepcopy(record.history)
        given = {**decide, "version": version, "decisions": record.read}
        assert code(versions.approve, record.history, named=["record"], **given) == expected
        assert code(versions.discard, record.history, links=[], **given) == expected
        assert record.history == before

    both("NO_PENDING", 1)
    record.change(design("shared.skin", "흰"))
    both("IMMUTABLE", 1)
    for version in (9, 0, -1, None, "2", True, 2.0, [2]):
        both("VERSION_UNKNOWN", version)
    record.discard()
    record.change(design("shared.skin", "흰"))
    both("IMMUTABLE", 2)  # a discarded one


def test_nothing_handed_out_is_the_history_itself():
    record = storied()
    record.change(design("shared.build", "큰 키"))
    before = copy.deepcopy(record.history)
    record.content()["shared"]["eyes"] = "x"
    versions.approved(record.history, 1)["content"]["names"]["display"]["ko"] = "x"
    versions.waiting(record.history).append("x")
    ops = [design("shared.face", "둥근 얼굴")]
    given = {"decisions": record.read, "by": OWNER, "at": T[3], "reason": "r"}
    for result in (versions.change(record.history, ops, links=[], **given),
                   versions.approve(record.history, version=2, named=["record"], owner_id=OWNER_ID, **given),
                   versions.discard(record.history, version=2, owner_id=OWNER_ID, links=[], **given)):
        new = versions.applied(record.history, result)
        for target in (result, new):
            target["head"]["usedStates"].append("x")
        for doc in [*result["versions"], *new["versions"]]:
            doc["content"]["shared"] = "x"
            doc["approvals"]["x"] = "x"
        result["decision"]["detail"]["x"] = new["decisions"][0]["detail"]["x"] = "x"
        assert record.history == before
    assert ops == [design("shared.face", "둥근 얼굴")]


# --- the log: history_errors, extends, applied ---------------------------------------------------


def busy():
    record = storied()
    record.change(design("states.st_adult.outfit", "교복"))
    record.change(design("shared.build", "큰 키"))
    record.approve([ADULT])
    record.discard()
    record.change(design("shared.build", "작은 키"), reason="처음")
    record.change(design("shared.build", "보통 키"), reason="다시")
    record.change(design("shared.face", "둥근 얼굴"))
    return record


def test_the_log_tells_the_whole_story_drafts_included():
    record = busy()
    assert [(e["n"], e["kind"], e["version"]) for e in record.history["decisions"]] == [
        (1, "create", 1), (2, "edit", 1), (3, "edit", 1), (4, "approve", 1), (5, "propose", 2), (6, "edit", 2),
        (7, "approve", 2), (8, "discard", 3), (9, "propose", 4), (10, "edit", 4), (11, "edit", 4)]
    for before, after in itertools.pairwise(record.history["decisions"]):
        assert before["after"] == after["before"] and after["previous"] == versions.digest(before)
    drafts = [e["detail"]["ops"][0]["text"]["ko"] for e in record.history["decisions"][8:10]]
    assert drafts == ["작은 키", "보통 키"]  # a draft that was replaced is still in the log
    assert record.history["decisions"][9]["detail"]["changed"] == ["shared.build"]
    for older, newer in itertools.pairwise(record.past):
        assert versions.extends(older, newer) == []


def test_replaying_the_log_makes_every_document_again():
    record = busy()
    empty = {"head": None, "versions": [], "decisions": record.history["decisions"]}
    assert versions.history_errors(empty) == versions.seal_errors(empty) == ["HEAD", "VERSIONS"]
    for n, then in enumerate(record.past, start=1):  # the log up to each decision, done again, with nothing else read
        made = versions._read(record.history["decisions"][:n], True)
        assert {"head": made["head"], "versions": [d for _, d in sorted(made["versions"].items())]} == {
            "head": then["head"], "versions": then["versions"]}


def leaves(value, path=()):
    if isinstance(value, dict) and value:
        for k, inner in value.items():
            yield from leaves(inner, (*path, k))
    elif isinstance(value, list) and value:
        for i, inner in enumerate(value):
            yield from leaves(inner, (*path, i))
    else:
        yield path, value


def put(document, path, value):
    out = copy.deepcopy(document)
    inner = out
    for step in path[:-1]:
        inner = inner[step]
    inner[path[-1]] = value
    return out


def test_review_1_m8_review_2_m7_any_one_value_changed_anywhere_is_found():
    """Every value of every document: the log's reasons, writers, times and operations, the drafts' too. The seal finds it,
    and with it everything that reads or changes a history."""
    history = busy().history
    found = 0
    for path, value in leaves(history):
        others = [None, "x", 1, True, 1.0, [], {}, f"{value} "] + ([value + 1] if type(value) is int else [])
        for other in others:
            if type(other) is type(value) and other == value:
                continue
            assert versions.seal_errors(put(history, path, other)) != [], (path, value, other)
            found += 1
    assert found > 3000


def test_one_value_removed_or_added_anywhere_is_found():
    history = busy().history

    def objects(value, path=()):
        if isinstance(value, dict):
            yield path, value
            for k, inner in value.items():
                yield from objects(inner, (*path, k))
        elif isinstance(value, list):
            for i, inner in enumerate(value):
                yield from objects(inner, (*path, i))

    for path, value in objects(history):
        assert versions.seal_errors(put(history, (*path, "extra"), 1) if path else {**history, "extra": 1}) != []
        for key in value:
            broken = copy.deepcopy(history)
            inner = broken
            for step in path:
                inner = inner[step]
            del inner[key]
            assert versions.seal_errors(broken) != [] and versions.history_errors(broken) != [], (path, key)


@pytest.mark.parametrize("again", [False, True], ids=["as it is", "with the chain made to fit"])
def test_entries_removed_repeated_moved_renumbered_or_foreign_are_found(again):
    history = busy().history
    n = len(history["decisions"])

    def found(change):
        out = copy.deepcopy(history)
        change(out["decisions"])
        if again:
            for i, entry in enumerate(out["decisions"], start=1):
                entry["n"] = i
            out["head"]["decisions"] = len(out["decisions"])
            rehash(out)
        return versions.seal_errors(out) != [] and versions.history_errors(out) != []

    for i in range(n):
        assert found(lambda d, i=i: d.pop(i)), i
        assert found(lambda d, i=i: d.insert(i, copy.deepcopy(d[i]))), i
        assert again or found(lambda d, i=i: d[i].update(n=d[i]["n"] + 1))
        assert i == 0 or found(lambda d, i=i: d.insert(i - 1, d.pop(i))), i
    for i, j in itertools.combinations(range(n), 2):
        assert found(lambda d, i=i, j=j: d.__setitem__(slice(None), [
            d[j] if k == i else d[i] if k == j else d[k] for k in range(n)])), (i, j)
    other = Record(records.new_record("group", "grp_1", {"ko": "승객"}))
    assert found(lambda d: d.append(other.history["decisions"][0]))
    assert found(lambda d: d.__setitem__(slice(None), other.history["decisions"]))
    assert found(lambda d: d.clear())


def rewritten(history, n, content=None, **changes):
    """Entry ``n`` changed, and everything that depends on it written again, as somebody could who writes every document:
    the chain, the head and the versions. ``content``: what the entry is said to have made instead."""
    out = copy.deepcopy(history)
    out["decisions"][n - 1].update(changes)
    contents = {versions.digest(d["content"]): d["content"] for d in history["versions"]}
    if content is not None:
        out["decisions"][n - 1]["digest"] = versions.digest(content)
        contents[versions.digest(content)] = content
    rehash(out)
    state = versions._read(out["decisions"], False)
    out["versions"] = [{**d, "content": contents[d["digest"]]} for _, d in sorted(state["versions"].items())]
    out["head"] = state["head"]
    return out


def appended(history, content, kind="edit", by=MODEL, detail=None):
    """One more entry, and everything written so that it fits."""
    head = history["head"]
    stands = {k: head[k] for k in ("approvedVersion", "pendingVersion", "lastVersion")}
    entry = {"schema": "rc3.step3.decision.v1", "n": head["decisions"] + 1, "previous": head["lastDecision"], "kind": kind,
             "recordKey": head["recordKey"], "version": head["pendingVersion"], "digest": versions.digest(content), "by": by,
             "at": T[5], "reason": "r", "before": stands, "after": stands, "detail": detail or {"ops": [], "changed": []}}
    return rewritten({**history, "decisions": [*history["decisions"], entry]}, entry["n"], content)


def every_change(history):
    """Whatever changes or decides, each with what it needs."""
    head = history["head"]
    said = {"by": OWNER, "at": T[9], "reason": "r"}
    decide = {**said, "owner_id": OWNER_ID, "version": head["pendingVersion"], "decisions": head["decisions"]}
    return [lambda: versions.change(history, [design("shared.accessories[+]", "x")], links=[], decisions=head["decisions"], **said),
            lambda: versions.approve(history, named=["record"], **decide), lambda: versions.discard(history, links=[], **decide),
            lambda: versions.confirm_series(history, link(), [], episode="ep1", version=1, confirmations=0, owner_id=OWNER_ID, **said)]


def test_review_2_t1_t2_review_1_s1_nothing_is_built_on_what_no_change_could_have_done():
    """Every document was rewritten so that the seal fits. Whatever changes or decides does the log again, and refuses."""
    record = storied()
    record.change(suggest("shared.build", "큰 키"), by=MODEL)
    history = record.history
    for call in every_change(history):
        call()
    forged = record.content()
    forged["shared"]["hairColour"] = facts.design({"ko": "빨강"}, by="owner:boss", at=T[5])  # the story's is gone
    without = {**record.content(), "shared": {}}
    used = record.content()
    used["states"].append({**add_state("st_again"), "appearance": {}, "sheet": None})
    used["states"][-1].pop("op")
    for content, detail in ((forged, None), (without, None), (used, None),
                            (record.content(), {"ops": [design("shared.build", "x")], "changed": ["shared.build"]})):
        bad = appended(history, content, detail=detail)
        assert versions.seal_errors(bad) == [] and versions.history_errors(bad) != []
        assert versions.extends(history, bad) != []
        for call in every_change(bad):
            assert code(call) == "HISTORY"
        assert code(versions.applied, bad, {"head": {}, "versions": [], "decision": {}}) == "HISTORY"


def test_review_2_t1_what_a_reader_goes_by_is_there_whatever_was_rewritten():
    record = Record()
    record.change(add_state("st_x"), add_rule())
    record.approve(["record", ADULT, "rule_vis_1"])
    history = record.history
    approved_content, pending = record.approved["content"], record.content()

    def refused_by_the_seal(n, content):
        bad = rewritten(history, n, content)
        assert versions.seal_errors(bad) != []
        for call in (lambda: versions.approved(bad, 1), lambda: versions.waiting(bad), lambda: versions.current(bad),
                     lambda: versions.for_episode(bad, link(), from_series=False), *every_change(bad)):
            assert code(call) == "HISTORY"

    assert rewritten(history, 3, approved_content) == history
    with_child = {**approved_content, "states": pending["states"][:2]}
    without_state = {**approved_content, "states": []}
    without_rule = {**approved_content, "visibility": []}
    for content in (with_child, without_state, without_rule, {**approved_content, "recordKey": "chr_2"}):
        refused_by_the_seal(3, content)
    for junk in ("x", 5, [], {}, {"states": [1]}, {**approved_content, "states": "x"}, {**approved_content, "states": [3]},
                 {**approved_content, "states": [{"stateKey": "st_adult"}]}, {**approved_content, "visibility": {"a": 1}},
                 {**approved_content, "states": [{"stateKey": ["x"], "appliesTo": "ids"}]}, {**approved_content, "kind": 3},
                 {**approved_content, "visibility": [{"ruleKey": "vis_1", "scope": None}]}, {**approved_content, "states": 5},
                 {**approved_content, "visibility": True}, {**approved_content, "states": approved_content["states"] * 2},
                 {**approved_content, "visibility": approved_content["visibility"] * 2}):
        refused_by_the_seal(3, junk)
    # the pending version has every part that was approved
    record.change(design("states.st_child.outfit", "x"))
    history, n = record.history, record.read
    for content in ({**pending, "states": pending["states"][1:]}, {**pending, "visibility": []}, {}, {**pending, "recordKey": "x"},
                    {**pending, "states": [*pending["states"], {**pending["states"][0], "stateKey": ["x"]}]},
                    {**pending, "states": [*pending["states"], pending["states"][2]]}):
        refused_by_the_seal(n, content)
    ghost = copy.deepcopy(history)
    ghost["decisions"][2]["detail"]["parts"].append("state_st_ghost")
    rehash(ghost)
    state_ = versions._read(ghost["decisions"], False)
    ghost["head"] = state_["head"]
    ghost["versions"] = [{**state_["versions"][d["version"]], "content": d["content"]} for d in ghost["versions"]]
    assert versions.seal_errors(ghost) == ["VERSION:1"] and code(versions.approved, ghost, 1) == "HISTORY"


def test_what_no_change_could_have_written_is_found_even_when_every_document_is_rewritten():
    """The seal of such a history fits. What its entries did, done again, does not make it."""
    record = storied()
    record.change(design("shared.build", "큰 키"), suggest("shared.face", "둥근"), op("accept", where="shared.eyes"))
    record.approve()
    history = record.history
    assert rewritten(history, 5) == history
    found = []
    for n, entry in enumerate(history["decisions"], start=1):
        for change in ({"by": MODEL}, {"by": OTHER}, {"by": READ}, {"at": T[20]}, {"kind": "edit"}, {"kind": "propose"},
                       {"detail": {"ops": [], "changed": []}}, {"detail": {"ops": entry["detail"].get("ops"), "changed": []}},
                       {"detail": {"content": first(role=None)}}):
            try:
                forged = rewritten(history, n, **change)
            except (VersionError, KeyError):
                continue  # its numbers do not even fit
            assert versions.seal_errors(forged) == []
            if forged != history and versions.history_errors(forged) == []:
                found.append((n, change))
    # What another request could have done as well: created at another time (it holds no fact), approved by another person
    # or at another time. Who may decide is checked when they do.
    assert found == [(1, {"at": T[20]}), (4, {"by": OTHER}), (4, {"at": T[20]}), (6, {"by": OTHER}), (6, {"at": T[20]})]


def test_the_contents_the_log_names_are_the_ones_that_are_read():
    """A content is not read when it is another than the one its entry made, whichever of the two was changed."""
    history = busy().history
    drafts = []  # what was changed again before it was decided: no document of it is kept
    for n in range(1, len(history["decisions"]) + 1):
        broken = copy.deepcopy(history)
        broken["decisions"][n - 1]["digest"] = "0" * 64
        assert versions.seal_errors(broken) != [] and versions.history_errors(broken) != []
        rehash(broken)
        assert versions.history_errors(broken) != []
        if versions.seal_errors(broken) == []:
            drafts.append(n)
    assert drafts == [2, 5, 9, 10]
    for i, doc in enumerate(history["versions"]):
        broken = copy.deepcopy(history)
        broken["versions"][i]["content"]["names"]["display"]["ko"] = "다른 이름"
        assert versions.seal_errors(broken) == [f"VERSION:{doc['version']}"]


LATER = {
    "records": lambda m: m.setattr(records, "record_errors", lambda *_: ["STRICTER:$"]),
    "texts": lambda m: m.setattr(facts, "same_text", lambda a, b: True),
    "operations": lambda m: m.delitem(versions.OPERATIONS, "name"),
    "who may": lambda m: m.setitem(versions.OPERATIONS, "state", (*versions.OPERATIONS["state"][:2], ())),
    "changed": lambda m: m.setattr(versions, "changed", lambda *_: []),
    "what it does": lambda m: m.setattr(versions, "_apply", lambda *_: None),
    "left": lambda m: m.setattr(versions, "_left", lambda *_: {}),
    "ages": lambda m: m.setattr(records, "AGE_ORDER", ()),
    "roles": lambda m: m.setattr(records, "ROLES", ()),
    "kinds": lambda m: m.setattr(records, "KINDS", ("person",)),
    "schema": lambda m: m.setattr(records, "RECORD_SCHEMA", "rc3.step3.record.v2"),
    "parts": lambda m: m.setattr(versions, "parts", lambda c: {"all": c}),
    "a rule's part": lambda m: m.setattr(versions, "rule_part", lambda k: f"visibility_{k}"),
    "a state's part": lambda m: m.setattr(versions, "state_part", lambda k: f"look_{k}"),
    "fields": lambda m: m.setattr(records, "_STATE", frozenset({*records._STATE, "new"})),
    "time": lambda m: m.setattr(facts, "is_time", lambda _: False),
    "words": lambda m: m.setattr(facts, "filled", lambda _: False),
    "writers": lambda m: m.setattr(facts, "writer_kind", lambda _: "unknown"),
}


@pytest.mark.parametrize("what", LATER)
def test_review_1_r1_review_2_r3_an_approved_version_stays_readable_when_a_rule_changes_later(what, monkeypatch):
    """Section 9.3: "the earlier one stays, so a package that pinned it stays readable". And nothing is built on it."""
    record = everything()
    number, history = record.head["approvedVersion"], record.history
    before = versions.approved(history, number)
    own = link(ids=[])
    counted = versions.for_episode(history, own, from_series=False)
    assert counted == counts_at(2) and before["digest"] == versions.digest(before["content"])
    LATER[what](monkeypatch)
    assert versions.history_errors(history) != []  # done again, it is not what it was: that is seen
    assert versions.seal_errors(history) == [] and versions.approved(history, number) == before
    assert versions.current(history) == record.history["versions"][-1]["content"]
    assert what in ("parts", "a rule's part", "a state's part") or versions.waiting(history) == [CHILD]
    assert versions.confirmation_errors([], history, episode="ep1") == [] and versions.extends(history, history) != []
    if what not in ("time", "words", "writers"):  # an episode's link is read with the rules of today
        assert versions.for_episode(history, own, from_series=False) == counted
    for call in every_change(history):
        with pytest.raises(VersionError):
            call()


@pytest.mark.parametrize("what", ["time", "words", "writers", "is_confirmation"])
def test_review_2_v3_review_1_u2_a_confirmation_counts_when_the_rules_of_who_and_when_change_later(what, monkeypatch):
    episode = Episode(approved_record(), link_=link(ids=[]))
    episode.confirm()
    if what == "is_confirmation":
        monkeypatch.setattr(records, "is_confirmation", lambda _: False)
    else:
        LATER[what](monkeypatch)
        assert versions.confirmation_errors(episode.log, episode.record.history, episode="ep1") != []
    assert episode.counts() == counts_at(1)
    with pytest.raises(VersionError):
        episode.confirm(1)


WIDENED = {
    "an age": lambda m: m.setattr(records, "AGE_ORDER", (*records.AGE_ORDER, "ancient")),
    "a role": lambda m: m.setattr(records, "ROLES", (*records.ROLES, "narrating")),
    "a kind of state": lambda m: m.setattr(records, "STATE_KINDS", (*records.STATE_KINDS, "mood")),
    "a scope": lambda m: m.setattr(records, "RULE_SCOPES", (*records.RULE_SCOPES, "at_night")),
    "a field": lambda m: m.setattr(records, "APPEARANCE", (*records.APPEARANCE, "scent")),
    "a writer": lambda m: m.setitem(versions.OPERATIONS, "role", (*versions.OPERATIONS["role"][:2], ("owner", "script"))),
    "an operation": lambda m: m.setitem(versions.OPERATIONS, "retire", (frozenset({"stateKey"}), frozenset(), ("owner",))),
}


@pytest.mark.parametrize("what", WIDENED)
@pytest.mark.parametrize("made", ["everything", "every_word"])
def test_review_3_v3_a_a_new_word_field_operation_or_writer_leaves_what_was_done_as_it_was(what, made, monkeypatch):
    """As the module says of a rule that is widened."""
    history = globals()[made]().history
    WIDENED[what](monkeypatch)
    assert versions.history_errors(history) == versions.seal_errors(history) == []


def test_review_3_v3_a_a_more_lenient_comparison_and_a_rollback_do_not(monkeypatch):
    """As the module says too: the records of before stay readable, and cannot be changed."""
    record = Record()
    record.change(*(op("suggest", where="shared.marks[+]", text={"en": word}) for word in ("Scar", "scar")), by=MODEL)
    record.approve()
    real = facts.same_text
    with monkeypatch.context() as m:
        m.setattr(facts, "same_text", lambda a, b: real({k: x.lower() for k, x in a.items()}, {k: x.lower() for k, x in b.items()}))
        assert "ALREADY_SAID" in versions.history_errors(record.history)[0]
        assert versions.seal_errors(record.history) == [] and versions.approved(record.history, 1)["parts"] == sorted(ALL)
        assert code(versions.change, record.history, [design("shared.build", "x")], decisions=3, by=OWNER, at=T[6], reason="r",
                    links=[]) == "HISTORY"
    assert versions.history_errors(record.history) == []
    newer = Record()
    with monkeypatch.context() as m:
        WIDENED["a field"](m)
        newer.change(design("shared.scent", "비누"))
        newer.approve()
    assert "FIELDS" in versions.history_errors(newer.history)[0] and versions.seal_errors(newer.history) == []
    assert versions.approved(newer.history, 1)["content"]["shared"]["scent"]["text"] == {"ko": "비누"}


def test_review_3_v3_2_v3_l_what_is_approved_need_not_count_and_the_readers_say_how_to_tell():
    """What the two docstrings say is so: ``facts.value`` says what counts, and only ``history_errors`` what could be written."""
    record = Record()
    record.change(add_rule(), suggest("shared.eyes", "갈색"), suggest("states.st_adult.outfit", "교복"), by=MODEL)
    said_twice(record, "states.st_child.outfit", approve_first=False)
    record.approve()
    found = versions.approved(record.history, 1)
    assert found["parts"] == sorted([*ALL, "rule_vis_1"])
    used = link(visibilityMoments={"vis_1": []})
    assert versions.for_episode(record.history, used, from_series=False) == counts_at(1)  # nothing is missing
    held = versions.facts_of(found["content"])
    assert set(held) == {"shared.eyes", "states.st_adult.outfit", "states.st_child.outfit", "visibility.vis_1"}
    assert all(facts.value(fact) is None for fact in held.values())  # and nothing counts
    record.change(op("accept", where="visibility.vis_1"), op("choose", where="states.st_child.outfit", reason="1화"))
    record.approve()
    counting = {w for w, fact in versions.facts_of(record.approved["content"]).items() if facts.value(fact) is not None}
    assert counting == {"visibility.vis_1", "states.st_child.outfit"}

    forged = record.approved["content"]
    forged["shared"]["eyes"] = facts.design({"ko": "빨강"}, by="owner:boss", at=T[5])
    n = record.read  # the last change and its approval, both written anew
    written = copy.deepcopy(record.history)
    written["decisions"][n - 2]["digest"] = versions.digest(forged)
    bad = rewritten(written, n, forged)
    assert versions.seal_errors(bad) == []
    assert facts.value(versions.approved(bad, 2)["content"]["shared"]["eyes"]) == {"ko": "빨강"}  # the seal fits
    assert versions.history_errors(bad) != [] and versions.history_errors(record.history) == []
    for reader in (versions.approved, versions.for_episode):
        assert "rc3_step3_facts.value(fact)" in reader.__doc__ and "history_errors(history) == []" in reader.__doc__


def test_a_document_changed_together_with_its_own_digest_is_found():
    history = busy().history
    for i, doc in enumerate(history["versions"]):
        for change in (lambda d: d["content"]["names"]["display"].update(ko="x"), lambda d: d["content"]["states"].pop(),
                       lambda d: d["content"]["shared"].pop("skin", None) or d["content"].update(role=None)):
            broken = copy.deepcopy(history)
            change(broken["versions"][i])
            broken["versions"][i]["digest"] = versions.digest(broken["versions"][i]["content"])
            assert versions.history_errors(broken) == [f"VERSION:{doc['version']}"]


@pytest.mark.parametrize("change", [
    lambda h: h["versions"].pop(), lambda h: h["versions"].append(h["versions"][0]), lambda h: h["versions"].clear(),
    lambda h: h["versions"].append({**h["versions"][0], "version": 9}), lambda h: h["versions"].append("x"),
    lambda h: h["versions"].append({"version": [1]}), lambda h: h["versions"][0].pop("content"),
    lambda h: h["versions"][0].update(content=None), lambda h: h["versions"][1].update(content=1.5),
    lambda h: h["head"].update(schema="\ud800"), lambda h: h["head"].update(decisions=10**30),
    lambda h: h["versions"][0]["content"]["shared"].update({3: 4}), lambda h: h["decisions"][0].update(digest="x"), lambda h: h["head"].update(usedStates=[]),
    lambda h: h["head"].update(usedStates=[*h["head"]["usedStates"], "st_x"]), lambda h: h["head"]["usedRules"].append("x"),
    lambda h: h["head"].update(lastDecision=None), lambda h: h.update(head=None), lambda h: h.pop("head"),
    lambda h: h.update(x=1), lambda h: h.update(decisions=None), lambda h: h.update(versions=None)])
def test_a_history_that_does_not_fit_together_is_found_and_nothing_builds_on_it(change):
    history = copy.deepcopy(busy().history)
    change(history)
    assert versions.history_errors(history) != [] and versions.seal_errors(history) != []
    said = {"by": OWNER, "at": T[9], "reason": "r"}
    decide = {**said, "owner_id": OWNER_ID, "version": 4, "decisions": 11}
    for call, given in ((versions.current, {}), (versions.waiting, {}), (versions.approved, {"number": 1}),
                        (versions.change, {"ops": [design(HAIR, "x")], "links": [], "decisions": 11, **said}),
                        (versions.approve, {"named": ["record"], **decide}), (versions.discard, {"links": [], **decide}),
                        (versions.confirm_series, {"link": link(), "log": [], "episode": "ep1", "version": 1,
                                                   "confirmations": 0, "owner_id": OWNER_ID, **said}),
                        (versions.for_episode, {"link": link(), "from_series": True}),
                        (versions.applied, {"result": {"head": {}, "versions": [], "decision": {}}})):
        assert code(call, history, **given) == "HISTORY"
    assert versions.confirmation_errors([], history, episode="ep1") != []


def test_the_order_of_the_stored_versions_says_nothing():
    history = busy().history
    assert versions.history_errors({**history, "versions": history["versions"][::-1]}) == []


def test_extends_is_about_whole_histories():
    record = busy()
    old, new = record.past[-2], record.past[-1]
    assert versions.extends(old, new) == [] and versions.extends(new, new) == []
    assert versions.extends(new, old) == ["DECISIONS"]
    other = Record(records.new_record("group", "grp_1", {"ko": "승객"})).history
    assert versions.extends(other, new) == ["DECISIONS"] and versions.extends(new, other) == ["DECISIONS"]
    for junk in (None, {}, "x", {"head": 1}):
        assert versions.extends(junk, new)[0].startswith("OLD:") and versions.extends(old, junk)[0].startswith("NEW:")


def test_review_1_m5_only_what_a_decision_makes_is_applied():
    record = storied()
    record.change(design("shared.build", "큰 키"))
    given = {"decisions": record.read, "by": OWNER, "at": T[3], "reason": "r"}
    approve = versions.approve(record.history, version=2, named=["record"], owner_id=OWNER_ID, **given)
    edit = versions.change(record.history, [design("states.st_adult.outfit", "x")], links=[], **given)
    for result in (approve, edit):
        for change in (lambda r: r["versions"][0]["content"]["shared"].pop("skin"), lambda r: r["versions"].clear(),
                       lambda r: r["versions"].append({**record.doc(1), "reason": "rewritten"}), lambda r: r["head"].update(x=1),
                       lambda r: r["versions"].append(copy.deepcopy(r["versions"][0])), lambda r: r["versions"].append(3),
                       lambda r: r["head"].update(usedStates=[]), lambda r: r["head"].update(decisions=9)):
            forged = copy.deepcopy(result)
            change(forged)
            assert code(versions.applied, record.history, forged) == "NOT_APPLICABLE"
        for change in (lambda r: r["decision"].update(n=9), lambda r: r["decision"].update(previous=None),
                       lambda r: r["decision"].update(by=MODEL), lambda r: r["decision"].update(reason=""),
                       lambda r: r["decision"].update(version=1), lambda r: r["decision"].update(recordKey="chr_2"),
                       lambda r: r.update(decision=None)):
            forged = copy.deepcopy(result)
            change(forged)
            with pytest.raises(VersionError):
                versions.applied(record.history, forged)
    for junk in (None, {}, "x", {"head": 1, "versions": 2, "decision": 3}, {**approve, "x": 1}, {**approve, "versions": None},
                 {**approve, "head": {"\ud800": 1}}, {**approve, "versions": ["\ud800"]}, {**approve, "head": 1.5}):
        assert code(versions.applied, record.history, junk) == "NOT_APPLICABLE"
    assert code(versions.applied, {}, approve) == "HISTORY"
    with pytest.raises(VersionError):
        versions.applied(None, approve)
    assert versions.applied(record.history, approve)["head"]["approvedVersion"] == 2


def test_a_forged_entry_does_what_no_change_can_do_and_is_refused():
    """An entry is done again when it is applied, so it can do only what a change can."""
    record = storied()

    def forge(kind="propose", by=MODEL, detail=None, **changes):
        head = record.head
        entry = {"schema": "rc3.step3.decision.v1", "n": head["decisions"] + 1, "previous": head["lastDecision"], "kind": kind,
                 "recordKey": "chr_1", "version": 2, "digest": "0" * 64, "by": by, "at": T[5], "reason": "r",
                 "before": {k: head[k] for k in ("approvedVersion", "pendingVersion", "lastVersion")},
                 "after": {"approvedVersion": 1, "pendingVersion": 2, "lastVersion": 2}, "detail": detail, **changes}
        return code(versions.applied, record.history, {"head": {}, "versions": [], "decision": entry})

    def ops(*done):
        return {"ops": list(done), "changed": [HAIR]}

    source = facts.source({"ko": "은발"}, quote="검은", paragraph="P0001", episode="ep1", paragraphs=STORY, by=MODEL, at=T[5])
    real = {"op": "state", "where": HAIR, "fact": source}
    assert forge(detail=ops(real)) == "ORDER"  # it may be done, and makes something else than it says
    made = record.content()
    made["shared"]["hairColour"] = facts.add_statement(made["shared"]["hairColour"], source)
    assert forge(detail=ops(real), digest=versions.digest(made)) == "NOT_APPLICABLE"  # and the documents are missing
    for changed_ in ([], ["shared.eyes"], [HAIR, "shared.eyes"], None, "x"):
        assert forge(detail={"ops": [real], "changed": changed_}, digest=versions.digest(made)) == "ORDER"
    mine = facts.design({"ko": "x"}, by=OWNER, at=T[5])
    with_others = {**source, "others": [{"kind": "repeats", "value": {k: source[k] for k in facts._KEPT}, "by": MODEL,
                                         "at": T[5], "reason": "", "settled": True, "earlier": []}]}
    assert facts.errors(with_others) == []
    overridden = {**source, "override": {"text": {"ko": "x"}, "by": OWNER, "at": T[5], "reason": "r"}}
    assert facts.errors(overridden) == []
    for fact in ({**source, "by": OWNER}, {**source, "at": T[6]}, {**source, "evidence": None}, {**mine, "by": MODEL}, facts.unknown(), None,
                 "x", with_others, overridden):
        assert forge(detail=ops({"op": "state", "where": HAIR, "fact": fact})) == "NOT_THEIRS", fact
    assert forge(by=OWNER, detail=ops({"op": "state", "where": "shared.build", "fact": mine})) == "NOT_THEIRS"
    for by in (READ, SCRIPT):
        assert forge(by=by, detail=ops({"op": "state", "where": HAIR, "fact": {**source, "by": by}})) == "NOT_THEIRS"
    for done in (design(HAIR, "x"), op("override", where=HAIR, text={"ko": "x"}, reason="r"), op("role", value="extra"),
                 op("accept", where="shared.eyes"), op("name", display={"ko": "x"})):
        assert forge(detail=ops(done)) == "NOT_THEIRS"
    rule = {k: v for k, v in add_rule().items() if k != "text"}
    for fact in ({**source, "by": OWNER}, mine, facts.unknown(), with_others, overridden):
        assert forge(detail=ops({**rule, "fact": fact})) == "NOT_THEIRS"
    assert forge(by=SCRIPT, detail=ops({**rule, "fact": {**source, "by": SCRIPT}})) == "NOT_THEIRS"
    name = records.alias("나린", quote="나린의", paragraph="P0001", episode="ep1", paragraphs=STORY, by=MODEL, at=T[5])
    for other in ({**name, "by": OWNER}, {**name, "at": T[6]}, None):
        assert forge(detail=ops(op("alias", alias=other))) == "NOT_THEIRS"
    assert forge(detail=ops(op("alias", alias={**name, "text": "백은호"}))) == "CONTENT"
    for done in (state(HAIR, "은발"), alias(), add_rule(), {"op": "state", "where": HAIR}, op("x"), "x", None, {}):
        assert forge(detail=ops(done)) == "OPERATION"
    for empty in ({"ops": [], "changed": []}, {"ops": None, "changed": []}, {"ops": 5, "changed": []}, {"ops": "x", "changed": []}):
        assert forge(detail=empty) == "OPERATION"
    good = suggest("shared.build", "큰 키")
    stands = {"approvedVersion": 1, "pendingVersion": None, "lastVersion": 1}
    made = record.content()
    made["shared"]["build"] = facts.suggested({"ko": "큰 키"}, by=MODEL, at=T[5])
    fits = {"detail": {"ops": [good], "changed": ["shared.build"]}, "digest": versions.digest(made)}
    assert forge(**fits) == "NOT_APPLICABLE"  # an entry that fits, but for the documents
    for before in ({**stands, "pendingVersion": 2}, {**stands, "approvedVersion": None}, {**stands, "lastVersion": 2}, {}, None):
        assert forge(**fits, before=before) == "ORDER"
    for wrong in ({"n": 1}, {"n": 9}, {"previous": None}, {"previous": "0" * 64}, {"after": stands}, {"after": None}):
        assert forge(**fits, **wrong) == "ORDER", wrong
    assert forge(**fits, recordKey="chr_2") == "ORDER"  # another record's
    assert forge(detail=ops(add_state("st_adult"))) == "KEY_USED"
    assert forge(detail=ops(good), version=3) == "TRANSITION"
    assert forge("edit", detail=ops(good)) == "TRANSITION"
    assert forge("discard", by=OWNER, detail={}) == "TRANSITION"
    for key in ("chr_1", "chr_2"):  # a second creation, of this record or of another
        content = {**first(role=None), "recordKey": key}
        for number in (1, 2):
            assert forge("create", detail={"content": content}, version=number, digest=versions.digest(content)) == "TRANSITION"
    approve = {"parts": ["record"], "next": None, "left": {"conflicts": 0, "suggestions": 0}}
    assert forge("approve", by=OWNER, detail=approve) == "TRANSITION"
    for wrong, why in (({"at": "x"}, "AT"), ({"by": "x"}, "WRITER"), ({"by": "owner:"}, "WRITER"), ({"reason": " "}, "REASON")):
        assert forge(**{"detail": ops(good), **wrong}) == why, wrong
    for wrong in ({"reason": ""}, {"reason": None}, {"at": ""}, {"at": None}, {"by": ""}, {"by": 3}, {"n": True}, {"version": 0}, {"version": True}, {"n": 2**40},
                  {"digest": "x"}, {"digest": None}, {"digest": "0" * 63}, {"digest": "0" * 65}, {"recordKey": 3}, {"schema": "x"}, {"detail": []},
                  {"detail": {}}, {"kind": "x"}, {"kind": ["propose"]}, {"x": 1}):
        assert forge(**{"detail": ops(good), **wrong}) == "LOG", wrong
    for kind in ("approve", "discard"):
        for by in (MODEL, READ, SCRIPT):
            assert forge(kind, by=by, detail=approve if kind == "approve" else {}) == "LOG"

    record.change(design("shared.build", "큰 키"), design("states.st_adult.outfit", "교복"),
                  add_state("st_robe", "outfit", modifies="st_child"))
    given_up = {"by": OWNER, "detail": {}, "digest": record.doc(2)["digest"], "after": {**stands, "lastVersion": 2}}
    assert forge("discard", **given_up) == "NOT_APPLICABLE"
    assert forge("discard", **given_up, recordKey="chr_2") == "ORDER"
    after = {"approvedVersion": 2, "pendingVersion": 3, "lastVersion": 3}
    detail = {**approve, "next": 3, "left": {"conflicts": 0, "suggestions": 1}}
    made = versions._approved_content(record.content(), ["record"], record.doc(1))
    good = {"by": OWNER, "after": after, "detail": detail, "digest": versions.digest(made)}
    assert forge("approve", **good) == "NOT_APPLICABLE"
    assert forge("approve", **good, recordKey="chr_2") == "ORDER"
    for wrong in ({"next": None}, {"next": 4}, {"left": {"conflicts": 1, "suggestions": 1}}, {"left": None}):
        assert forge("approve", **{**good, "detail": {**detail, **wrong}}) == "ORDER"
    for parts_ in ([], ["record", "record"], "record", None, [3]):
        assert forge("approve", **{**good, "detail": {**detail, "parts": parts_}}) == "PARTS"
    assert forge("approve", **{**good, "detail": {**detail, "parts": ["x"]}}) == "PART_UNKNOWN"
    assert forge("approve", **{**good, "detail": {**detail, "parts": [CHILD]}}) == "PART_APPROVED"
    for wrong in ({"lastVersion": 4}, {"approvedVersion": 1}, {"pendingVersion": None}):
        assert forge("approve", **{**good, "after": {**after, **wrong}}) == "ORDER"
    assert forge("approve", **{**good, "digest": record.doc(2)["digest"], "after": {**after, "pendingVersion": None, "lastVersion": 2},
                               "detail": {**detail, "next": None}}) == "ORDER"  # all of it, for one part
    assert forge("edit", by=OWNER, version=1, detail=ops(suggest("shared.face", "x"))) == "TRANSITION"
    assert forge("edit", by=OWNER, version=9, detail=ops(suggest("shared.face", "x"))) == "TRANSITION"
    assert forge(detail=ops(suggest("shared.face", "x")), version=3) == "TRANSITION"  # one is pending
    unchanged = {"approvedVersion": 1, "pendingVersion": 2, "lastVersion": 2}
    made = record.content()
    made["shared"]["face"] = facts.suggested({"ko": "x"}, by=MODEL, at=T[5])
    right = {"detail": {"ops": [suggest("shared.face", "x")], "changed": ["shared.face"]}, "digest": versions.digest(made)}
    assert forge("edit", **right, after=unchanged) == "NOT_APPLICABLE"
    assert forge("edit", **{**right, "detail": {**right["detail"], "changed": ["shared.eyes"]}}, after=unchanged) == "ORDER"
    assert forge("edit", **right, after=after) == "ORDER"
    assert forge("discard", by=OWNER, detail={}, after={**unchanged, "pendingVersion": None}) == "ORDER"  # its digest

    record = Record()  # and nothing approved
    assert forge("discard", by=OWNER, detail={}, version=1) == "NOTHING_APPROVED"
    assert forge(detail=ops(suggest("shared.face", "x")), version=2) == "TRANSITION"
    record.change(add_state("st_robe", "outfit", modifies="st_child"))
    named = ["record", "state_st_robe"]
    made = versions._approved_content(record.content(), named, None)
    assert forge("approve", by=OWNER, version=1, digest=versions.digest(made), after=after, detail={
        "parts": named, "next": 2, "left": {"conflicts": 0, "suggestions": 0}}) == "CONTENT"  # its age is not there
    assert forge("approve", by=OWNER, version=1, detail={**approve, "parts": [ADULT]}) == "RECORD_FIRST"
    record.history = None
    for key, content in (("chr_2", first(role=None)), ("chr_1", first(role=None, recordKey="chr_2"))):
        entry = {"schema": "rc3.step3.decision.v1", "n": 1, "previous": None, "kind": "create", "recordKey": key, "version": 1,
                 "digest": versions.digest(content), "by": SCRIPT, "at": T[0], "reason": "r",
                 "before": {"approvedVersion": None, "pendingVersion": None, "lastVersion": 0},
                 "after": {"approvedVersion": None, "pendingVersion": 1, "lastVersion": 1}, "detail": {"content": content}}
        assert code(versions.applied, None, {"head": {}, "versions": [], "decision": entry}) == "ORDER"
        assert code(versions.applied, None, {"head": {}, "versions": [], "decision": {**entry, "version": 2}}) == "TRANSITION"


def test_a_log_begins_with_the_creation_of_its_record():
    record = storied()
    for entry in record.history["decisions"][1:]:
        first_ = {**entry, "n": 1, "previous": None, "before": {"approvedVersion": None, "pendingVersion": None, "lastVersion": 0}}
        assert code(versions.applied, None, {"head": {}, "versions": [], "decision": first_}) == "TRANSITION"
        for kind in ("propose", "edit"):
            first_ = {**first_, "kind": kind, "detail": {"ops": [], "changed": []}}
            assert code(versions.applied, None, {"head": {}, "versions": [], "decision": first_}) == "TRANSITION"


def test_what_a_seal_reads_of_operations_may_be_anything():
    """It takes only the keys they bring. What they are is for the log done again."""
    record = storied()
    record.change(suggest("shared.build", "큰 키"), by=MODEL)
    for ops in (5, None, "x", {}, ["x"], [5], [{"op": "addState"}], [{"op": "addState", "stateKey": ["x"]}], [{"op": ["x"]}],
                [{"stateKey": "st_no"}], [{"op": "addRule", "ruleKey": 3}]):
        bad = appended(record.history, record.content(), detail={"ops": ops, "changed": []})
        assert versions.seal_errors(bad) == [] and versions.history_errors(bad) != [], ops
        assert bad["head"]["usedStates"] == record.head["usedStates"] and bad["head"]["usedRules"] == []
    bad = appended(record.history, record.content(), detail={"ops": [{"op": "addState", "stateKey": "st_no"}], "changed": []})
    assert bad["head"]["usedStates"] == ["st_adult", "st_child", "st_no"]


def test_a_document_is_what_can_be_stored():
    nested = 1
    for _ in range(24):
        nested = [nested]
    for value in (2**63 - 1, -(2**63), 0, True, None, "x", [], {}, {"a": [1]}, nested):
        assert versions._plain(value), value
    words: object = 1
    for _ in range(24):
        words = {"a": words}
    assert versions._plain(words) and not versions._plain({"a": words})
    for value in (2**63, -(2**63) - 1, 1.0, "\ud800", {"\ud800": 1}, {1: 1}, (1,), {1}, b"x", [nested], {"a": nested}, object()):
        assert not versions._plain(value), value
    assert [versions._is_number(n) for n in (1, 2**31 - 1, 2**31, 0, -1, True, 1.0, "1", None)] == [True, True] + [False] * 7


def test_the_digest_of_a_document_is_fixed():
    """A change of how it is made would leave every stored history unreadable."""
    assert versions.digest({"b": [1, True, None], "a": "나린"}) == versions.digest({"a": "나린", "b": [1, True, None]}) == (
        "f4b22bd108e786bf4c358523af696028216df55431c38f736ac6df9a7f93026b")
    assert len({versions.digest(x) for x in (1, True, None, "1", [1], {"1": 1}, "null", "true", 1.0)}) == 9


def everything():
    """A history in which every operation and every decision was made."""
    record = Record()
    record.change(state(HAIR, "검은 머리"), suggest("shared.eyes", "갈색"), alias(), add_state("st_old"), add_rule(), by=MODEL)
    record.change(state(HAIR, "갈색 머리", "갈색 머리", "ep2"), suggest("shared.face", "둥근 얼굴"), by=MODEL)
    record.change(design("shared.skin", "흰"), op("accept", where="shared.eyes", text={"ko": "옅은 갈색"}),
                  op("reject", where="shared.face", reason="아님"), op("choose", where=HAIR, reason="1화"),
                  op("override", where=HAIR, text={"ko": "은발"}, reason="설정"), op("name", display={"ko": "이나린"}),
                  op("visualReference", stateKey="st_adult"), op("stateIs", stateKey="st_old", ageCategory="elderly"),
                  op("accept", where="visibility.vis_1"), op("ruleIs", ruleKey="vis_1", scope="always"),
                  op("kind", kind="placeholder"))
    record.change(op("role", value="supporting"), op("sheet", stateKey="st_old", cardId="p9"), by=SCRIPT)
    record.approve(["record", ADULT])
    record.change(op("withdraw", where=HAIR, reason="원작"), design("shared.skin", "하얀"))
    record.approve([CHILD, "rule_vis_1"])
    record.discard()
    record.change(design("states.st_child.outfit", "원피스"))
    return record


def every_word():
    """A history that holds every word a record may use, and texts that are nearly the same. The words are written out: one
    that is taken away later is missed here."""
    record = Record(records.new_record("creature", "chr_1", {"en": "Fox"}))
    ages = ("young_child", "pre_teen", "teenager", "young_adult", "middle_aged", "elderly")
    record.change(*(add_state(f"st_{age}", ageCategory=age) for age in ages))
    record.change(*(add_state(f"st_{kind}", kind, modifies="st_elderly") for kind in ("outfit", "transformation", "condition")))
    for role in ("main", "supporting", "extra"):
        record.change(op("role", value=role), by=SCRIPT)
    record.change(*(add_rule(f"vis_{what}_{shown}_{scope}", what=what, shown=shown, scope=scope,
                             part="x" if shown == "part" else None, how="x")
                    for what in ("face", "figure") for shown in ("hidden", "silhouette", "part")
                    for scope in ("moments", "until_reveal", "always")))
    record.change(*(design(f"shared.{f}", "x") for f in ("apparentAge", "hairColour", "hairStyle", "eyes", "build", "outfit",
                                                          "face", "skin", "marks[+]", "accessories[+]")))
    record.change(design("behaviour.personality[+]", "x"), design("behaviour.speech[+]", "x"))
    for i, at in enumerate(("2026-11-25T10:00:00Z", "2026-11-25T10:00:00.123456+09:00", "1999-01-01T00:00:00-11:30")):
        record.change(op("name", display={"en": f"Fox {i}", "ko": "여우"}), at=at, by=f"owner:u {i}")
    english = [{"id": "P0001", "text": "Black hair. black hair. BLACK hair. Her hair was black."}]
    for i, text in enumerate(("Black hair", "black hair", "Black  hair", "Her hair was black")):
        record.change(op("state", where="states.st_elderly.hairStyle", text={"en": text}, quote="black", paragraph="P0001",
                         episode=f"ep{i}"), by=MODEL, texts={f"ep{i}": english})
    record.change(op("suggest", where="states.st_teenager.eyes", text={"en": "a"}), by=READ)
    hair = "states.st_teenager.hairStyle"
    for i, text in enumerate(({"ko": "검은 머리"}, {"ko": "검은 머리", "en": "black hair"}, {"ko": "검은 머리", "en": "dark hair"},
                              {"en": "black hair"})):  # what repeats, and what disagrees
        record.change(op("state", where=hair, text=text, quote="Black", paragraph="P0001", episode=f"ep{i}"), by=MODEL,
                      texts={f"ep{i}": english})
    record.change(op("choose", where=hair, text={"ko": "검은 머리", "en": "dark hair"}, reason="길" * 2000))
    record.change(op("override", where=hair, text={"en": "Dark hair"}, reason="x"))
    record.change(op("suggest", where="states.st_teenager.face", text={"ko": "긴 글 " * 500}), by=MODEL)
    record.approve()
    return record


def a_group():
    record = Record(records.new_record("group", "grp_1", {"ko": "승객"}))
    record.change(design("look.who", "직장인"), design("look.dress", "정장"), design("size", "many"))
    record.approve()
    return record


def a_prop():
    record = Record(records.new_record("prop", "prop_1", {"ko": "핸드폰"}))
    record.change(*(design(f"look.{f}", "x") for f in ("kind", "colour", "material", "sizeClass", "marks[+]")))
    record.change(op("sheet", cardId="i1"), by=SCRIPT)
    record.approve()
    return record


@pytest.mark.parametrize(("made", "contents", "log", "whole"), [
    (everything, ["bf8e7314575a", "b324b6c2f3c4", "e3a1108a2e0c", "c16d1bdba3c2"], "44e85eb60c50", "711d453cc727"),
    (every_word, ["701e578cfa38"], "ed3b66d97a55", "abdbc5ef684a"),
    (a_group, ["7456ff1c6b30"], "448ab5e6e9a2", "e8974e5c4819"),
    (a_prop, ["d578d3469c02"], "5ad22dae5024", "3b2607366449"),
])
def test_a_stored_history_is_read_tomorrow_as_it_was_written(made, contents, log, whole):
    """A log is done again by ``history_errors``, so a change of what an operation does, or of a word a record may hold,
    makes it say that a stored history is wrong. Such a change needs a new ``DECISION_SCHEMA``, and what it means for the
    entries of the old one. Approved versions stay readable without it."""
    record = made()
    if made is everything:
        assert {o["op"] for e in record.history["decisions"] for o in e["detail"].get("ops", [])} == set(versions.OPERATIONS)
    assert [d["digest"][:12] for d in record.history["versions"]] == contents
    assert versions.digest(record.history["decisions"])[:12] == log
    assert versions.digest(record.history)[:12] == whole


# --- stale and repeated requests -----------------------------------------------------------------


def test_review_1_b1_a_stale_change_never_takes_back_a_newer_one():
    record = approved_record()
    old = record.read
    record.change(op("name", display={"ko": "이나린"}), design("shared.eyes", "초록"))
    record.approve()
    assert code(record.change, design("behaviour.speech[+]", "반말"), decisions=old) == "STALE"
    record.change(design("behaviour.speech[+]", "반말"))  # and a change says only what it changes
    assert record.content()["names"]["display"] == {"ko": "이나린"} and record.content()["shared"]["eyes"]["text"] == {"ko": "초록"}


def test_a_request_sent_twice_is_done_once():
    record = approved_record()
    asked = {"decisions": record.read, "at": T[3]}
    record.change(design("shared.eyes", "갈색"), **asked)
    assert code(record.change, design("shared.eyes", "갈색"), **asked) == "STALE"
    asked = {"decisions": record.read, "version": 2}
    record.discard(**asked)
    assert code(record.discard, **asked) == "STALE"
    assert code(record.change, design("shared.eyes", "갈색"), decisions=2, at=T[3]) == "STALE"  # after the discard too
    record.change(design("shared.eyes", "갈색"))
    asked = {"decisions": record.read, "version": 3, "named": ["record"]}
    record.approve(**asked)
    assert code(record.approve, **asked) == "STALE"


@pytest.mark.parametrize("read", [None, "2", 2.0, True, 0, 1, 3, -1, [2], 10**30])
def test_every_change_names_the_decisions_it_read(read):
    record = approved_record()  # two decisions
    record_pending = approved_record()
    record_pending.change(design("shared.eyes", "갈색"))
    assert code(record.change, design("shared.eyes", "갈색"), decisions=read) == "STALE"
    if read != 3:
        assert code(record_pending.approve, decisions=read) == "STALE" and code(record_pending.discard, decisions=read) == "STALE"


def test_of_two_requests_made_from_one_reading_only_one_is_applied():
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    given = {"decisions": record.read, "by": OWNER, "at": T[3], "reason": "r"}
    decide = {**given, "owner_id": OWNER_ID, "version": 2}
    makers = [lambda h, **g: versions.change(h, [design("shared.skin", "흰")], links=[], **{**given, **g}),
              lambda h, **g: versions.change(h, [design("shared.build", "큰 키")], links=[], **{**given, **g}),
              lambda h, **g: versions.approve(h, named=["record"], **{**decide, **g}),
              lambda h, **g: versions.discard(h, links=[], **{**decide, **g})]
    for one, two in itertools.product(makers, makers):
        first_, second = one(record.history), two(record.history)
        new = versions.applied(record.history, first_)
        with pytest.raises(VersionError):
            versions.applied(new, second)
        assert code(two, new) == "STALE"


# --- operations ----------------------------------------------------------------------------------

BY_WRITER = {
    "suggest": (suggest("shared.build", "큰 키"), WRITERS),
    "state": (state("shared.build", "큰 키"), (OWNER, OTHER, MODEL)),
    "design": (design("shared.build", "큰 키"), (OWNER, OTHER)),
    "accept": (op("accept", where="shared.eyes"), (OWNER, OTHER)),
    "reject": (op("reject", where="shared.eyes", reason="아님"), (OWNER, OTHER)),
    "override": (op("override", where=HAIR, text={"ko": "은발"}, reason="r"), (OWNER, OTHER)),
    "name": (op("name", display={"ko": "이나린"}), (OWNER, OTHER)),
    "kind": (op("kind", kind="creature"), (OWNER, OTHER)),
    "role": (op("role", value="supporting"), (SCRIPT,)),  # Q7: nobody corrects it yet
    "visualReference": (op("visualReference", stateKey="st_child"), (OWNER, OTHER)),
    "sheet": (op("sheet", stateKey="st_child", cardId="p2"), (OWNER, OTHER, SCRIPT)),
    "alias": (alias(), (OWNER, OTHER, MODEL)),
    "addState": (add_state("st_robe", "outfit"), (OWNER, OTHER, MODEL, SCRIPT)),
    "stateIs": (op("stateIs", stateKey="st_adult", ageCategory="elderly"), (OWNER, OTHER)),
    "addRule": (add_rule(), (OWNER, OTHER, MODEL, SCRIPT)),
}


@pytest.mark.parametrize(("name", "by"), [(n, w) for n in BY_WRITER for w in WRITERS])
def test_each_operation_is_done_by_those_who_may(name, by):
    asked, who = BY_WRITER[name]
    record = storied()
    if by in who:
        record.change(asked, by=by)
        assert record.history["decisions"][-1]["by"] == by
    else:
        before = copy.deepcopy(record.history)
        assert code(record.change, asked, by=by) == "NOT_THEIRS" and record.history == before


def test_every_operation_is_here():
    tested = set(BY_WRITER) | {"withdraw", "choose", "ruleIs"}
    assert tested == set(versions.OPERATIONS)
    record = storied()
    record.change(op("override", where=HAIR, text={"ko": "은발"}, reason="r"), add_rule())
    record.change(state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    assert record.content()["visibility"][0]["stated"]["by"] == OWNER
    for by in (MODEL, READ, SCRIPT):
        for asked in (op("withdraw", where=HAIR, reason="r"), op("choose", where=HAIR), op("ruleIs", ruleKey="vis_1", scope="always")):
            assert code(record.change, asked, by=by) == "NOT_THEIRS"
    record.change(op("withdraw", where=HAIR, reason="원작"), op("choose", where=HAIR, text={"ko": "갈색 머리"}, reason="2화"),
                  op("ruleIs", ruleKey="vis_1", scope="always", shown="part", part="손"), by=OTHER)
    assert facts.value(record.fact(HAIR)) == {"ko": "갈색 머리"}
    assert record.content()["visibility"][0]["scope"] == "always"


def test_a_fact_is_made_in_the_name_of_who_changes_and_at_the_time_of_the_change():
    record = Record()
    result = record.change(state(HAIR, "검은 머리"), suggest("shared.eyes", "갈색"), add_rule(), alias(), by=MODEL)
    at = result["decision"]["at"]
    content = record.content()
    for fact in (content["shared"]["hairColour"], content["shared"]["eyes"], content["visibility"][0]["stated"],
                 content["names"]["aliases"][0]):
        assert (fact["by"], fact["at"]) == (MODEL, at)
    assert content["visibility"][0]["stated"]["origin"] == "suggested"
    record.change(add_rule("vis_2"), add_rule("vis_3", quote="얼굴은 보이지 않았다", paragraph="P0001", episode="ep1"), by=OTHER)
    assert [r["stated"]["origin"] for r in record.content()["visibility"]] == ["suggested", "design", "source"]


def test_review_1_b3_review_2_b3_no_fact_is_handed_in():
    """An operation says what is meant. It carries no fact, no writer, no time, no evidence and no decision."""
    record = storied()
    source = record.fact(HAIR)
    for asked in ({**design("shared.build", "x"), "by": "owner:boss"}, {**design("shared.build", "x"), "at": T[0]},
                  {"op": "state", "where": HAIR, "fact": source}, {**state(HAIR, "x"), "fact": source},
                  {**state(HAIR, "x"), "evidence": source["evidence"]}, {**suggest("shared.build", "x"), "others": []},
                  {**suggest("shared.build", "x"), "origin": "source"}, op("alias", alias={"text": "x"}),
                  {**add_rule(), "fact": source}, {**add_rule(), "stated": source}, {**add_state("st_x"), "by": OWNER}):
        for by in WRITERS:
            assert code(record.change, asked, by=by) == "OPERATION"
    for by in (OWNER, OTHER, MODEL, SCRIPT):  # a new state brings no fact and no card either
        for brought in ({"appearance": {"eyes": source}}, {"appearance": {"eyes": facts.unknown()}}, {"appearance": {"marks": []}},
                        {"appearance": None}, {"appearance": []}, {"appearance": "x"}, {"sheet": {"cardId": "x"}}, {"sheet": {}},
                        {"sheet": "x"}, {"sheet": False}):
            assert code(record.change, add_state("st_x", **brought), by=by) == "STATE"
    assert "st_x" not in record.head["usedStates"]


def test_review_1_m2_a_quote_that_is_in_no_text_makes_no_story_fact():
    record = Record()
    record.change(state(HAIR, "은발", quote="은발이 빛났다"), by=MODEL)
    assert (record.fact(HAIR)["origin"], record.fact(HAIR)["unverified"]["code"]) == ("suggested", "QUOTE_NOT_FOUND")
    assert code(record.change, alias("나린", quote="어디에도 없는 나린"), by=MODEL) == "ALIAS"
    assert code(record.change, state("shared.eyes", "x", episode="ep77"), by=MODEL) == "TEXT_UNKNOWN"
    assert code(record.change, {**state("shared.eyes", "x"), "episode": ["ep1"]}, by=MODEL) == "TEXT_UNKNOWN"
    for texts in (None, {}, [], "x", "ep1", ["ep1"], {"ep1": None}, {"ep1": [{"id": "x"}]}):
        assert code(record.change, state("shared.eyes", "x"), by=MODEL, texts=texts) in ("TEXT_UNKNOWN", "PARAGRAPHS")
    record.change(add_rule(quote="없는 말", paragraph="P0001", episode="ep1"), by=MODEL)
    assert record.content()["visibility"][0]["stated"]["origin"] == "suggested"
    whole = {"quote": "검은 머리", "paragraph": "P0001", "episode": "ep1"}
    for left_out in whole:
        assert code(record.change, add_rule("vis_2", **{k: v for k, v in whole.items() if k != left_out}), by=MODEL) == "OPERATION"
    assert code(record.change, add_rule("vis_2", **{**whole, "episode": "ep77"}), by=MODEL) == "TEXT_UNKNOWN"


def test_what_a_model_may_correct_is_its_own_suggestion_that_nobody_decided():
    record = Record()
    record.change(suggest("shared.eyes", "갈색"), by=MODEL)
    record.change(suggest("shared.eyes", "검은"), by=MODEL)
    record.change(state("shared.eyes", "검은 머리"), by=MODEL)
    assert record.fact("shared.eyes")["origin"] == "source"
    record.change(suggest("shared.build", "큰 키"), suggest("shared.outfit", "교복"))  # a person's own may be decided too
    record.change(op("accept", where="shared.build"), op("reject", where="shared.outfit"))
    assert record.fact("shared.build")["origin"] == "design" and record.fact("shared.outfit")["origin"] == "unknown"
    record.change(suggest("shared.skin", "흰"), by=SCRIPT)
    for by in (MODEL, OWNER, READ):
        assert code(record.change, suggest("shared.skin", "x"), by=by) == "NOT_UNKNOWN"
    assert code(record.change, design("shared.skin", "x")) == "NOT_UNKNOWN"  # a suggestion is accepted or rejected
    record.change(op("reject", where="shared.skin"))
    assert code(record.change, suggest("shared.skin", "흰"), by=SCRIPT) == "ALREADY_REJECTED"  # review 2 L5
    record.change(suggest("shared.skin", "검은"), by=SCRIPT)
    assert code(record.change, suggest("shared.skin", "흰"), by=SCRIPT) == "ALREADY_REJECTED"


def test_a_story_fact_is_added_to_and_overridden_and_never_replaced():
    record = storied()
    before = record.fact(HAIR)
    for asked in (design(HAIR, "은발"), suggest(HAIR, "은발"), op("accept", where=HAIR), op("reject", where=HAIR)):
        assert code(record.change, asked) in ("NOT_UNKNOWN", "NOT_A_SUGGESTION")
    assert code(record.change, state(HAIR, "은발", quote="없는 말")) == "NOT_UNKNOWN"
    record.change(state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    assert {k: record.fact(HAIR)[k] for k in facts._KEPT} == {k: before[k] for k in facts._KEPT}
    assert len(facts.open_conflicts(record.fact(HAIR))) == 1
    record.change(op("override", where=HAIR, text={"ko": "은발"}, reason="설정"))
    assert facts.value(record.fact(HAIR)) == {"ko": "은발"} and facts.differs_from_story(record.fact(HAIR))
    assert code(record.change, state(HAIR, "검은 머리"), by=MODEL) == "NO_CHANGE"  # the very same statement
    record.change(state(HAIR, "검은 머리", episode="ep2"), by=MODEL)
    assert record.fact(HAIR)["others"][-1]["kind"] == "repeats"


def test_review_2_m1_decisions_made_at_one_moment_with_one_reason_are_both_kept():
    record = storied()
    record.change(state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    for text in ("갈색 머리", "검은 머리", "갈색 머리"):
        record.change(op("choose", where=HAIR, text={"ko": text}, reason="같은 이유"), at=T[5])
    other = next(o for o in record.fact(HAIR)["others"] if o["kind"] == "disagrees")
    assert other["earlier"] == [{"by": OWNER, "at": T[5], "reason": "같은 이유"}] * 2
    for text in ("은발", "금발"):
        record.change(op("override", where=HAIR, text={"ko": text}, reason="같은 이유"), at=T[5])
    kept = json.dumps(record.history["decisions"], ensure_ascii=False)
    assert all(f'"{text}"' in kept for text in ("은발", "금발")) and len(record.history["decisions"]) == 10


def test_review_2_m11_a_changed_kind_takes_nothing_that_was_designed():
    record = storied()
    before = {k: v for k, v in record.content().items() if k != "kind"}
    record.change(op("kind", kind="creature"))
    record.approve()
    assert record.content() == {**before, "kind": "creature"}


def test_review_2_m2_a_conflict_is_settled_by_choosing_and_by_nothing_else():
    record = storied()
    record.change(state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    assert facts.value(record.fact(HAIR)) is None
    for by in WRITERS:
        for asked in (state(HAIR, "갈색 머리", "갈색 머리", "ep2"), suggest(HAIR, "x"), design(HAIR, "x")):
            try:
                record.change(asked, by=by)
            except VersionError:
                pass
            assert facts.value(record.fact(HAIR)) is None
    record.change(op("choose", where=HAIR, reason="1화"))
    assert facts.value(record.fact(HAIR)) == {"ko": "검은 머리"}
    record.change(op("choose", where=HAIR, text={"ko": "갈색 머리"}, reason="2화"))
    assert [d["reason"] for d in next(o for o in record.fact(HAIR)["others"] if o["kind"] == "disagrees")["earlier"]] == ["1화"]


@pytest.mark.parametrize("where", [None, 3, "", "eyes", "shared", "shared.", "shared.eyes[0]", "shared.marks", "shared.marks[x]",
                                   "shared.marks[-1]", "shared.marks[00000]", "behaviour.personality", "behaviour.x[+]", "look.who",
                                   "size", "states.st_adult", "states.st_adult.outfit[+]", "states.st_x.outfit", "shared.height",
                                   "visibility.vis_9", "visibility", "shared.skin[0]", "shared.skin[+]", "size[0]", "names.display", "states.st_adult.marks", "shared.eyes ",
                                   "shared.marks[0]", ["shared.eyes"], {"shared": "eyes"}, "shared.eyes\n"])
def test_a_place_that_holds_no_fact_of_this_record_is_refused(where):
    assert code(Record().change, design(where, "x")) in ("WHERE", "UNKNOWN", "CONTENT")
    assert code(storied().change, design(where, "x")) in ("WHERE", "UNKNOWN", "CONTENT")


def test_the_fields_of_every_kind_of_record_are_reached():
    group = Record(records.new_record("group", "chr_1", {"ko": "승객"}))
    group.change(design("look.who", "직장인"), design("size", "many"))
    assert group.content()["size"]["text"] == {"ko": "many"}
    assert code(group.change, suggest("size", "few"), by=MODEL) == "NOT_UNKNOWN"
    group.change(design("size", "few"))
    assert group.content()["size"]["text"] == {"ko": "few"}
    for where in ("look.colour", "look.marks[+]", "shared.eyes"):
        assert code(group.change, design(where, "x")) in ("CONTENT", "WHERE")
    prop = Record(records.new_record("prop", "chr_1", {"ko": "핸드폰"}))
    prop.change(design("look.colour", "검은"), design("look.marks[+]", "금"), op("sheet", cardId="i1"))
    assert prop.content()["sheet"] == {"cardId": "i1"} and code(prop.change, design("size", "x")) == "WHERE"
    prop.change(op("sheet", cardId=None), by=SCRIPT)
    narrator = Record(records.new_record("narrator", "chr_1", {"ko": "내레이션"}))
    for asked in (design("shared.eyes", "x"), op("sheet", cardId="x"), add_state("st_x"), add_rule(), op("visualReference", stateKey=None),
                  op("kind", kind="person")):
        assert code(narrator.change, asked) in ("WHERE", "KIND")
    assert code(narrator.change, op("role", value="main"), by=SCRIPT) == "WHERE"
    person = Record()
    person.change(design("behaviour.speech[+]", "반말"), design("shared.marks[+]", "점"), design("states.st_child.marks[+]", "흉터"))
    person.change(design("behaviour.speech[0]", "존댓말"), design("shared.marks[+]", "흉터"))
    assert [f["text"]["ko"] for f in person.content()["shared"]["marks"]] == ["점", "흉터"]
    assert code(person.change, design("shared.marks[2]", "x")) == "UNKNOWN"
    assert code(person.change, op("sheet", cardId="x")) == "WHERE"


def test_structure_is_changed_by_naming_what_changes():
    record = Record()
    record.change(op("kind", kind="placeholder"), op("name", display={"ko": "꿈속의 아이", "en": "Child"}),
                  op("visualReference", stateKey="st_child"), op("stateIs", stateKey="st_child", label={"ko": "아이"}),
                  op("stateIs", stateKey="st_adult", ageCategory=None), op("sheet", stateKey="st_adult", cardId=None))
    content = record.content()
    assert (content["kind"], content["visualReference"]) == ("placeholder", "st_child")
    assert content["states"][1]["label"] == {"ko": "아이"} and content["states"][0]["sheet"] is None
    record.change(op("visualReference", stateKey=None), op("kind", kind="person"))
    record.change(op("role", value=None), by=SCRIPT)
    assert record.content()["role"] is None
    for asked, why in ((op("kind", kind="group"), "KIND"), (op("kind", kind="x"), "KIND"), (op("kind", kind=None), "KIND"),
                       (op("name", display={}), "CONTENT"), (op("name", display="x"), "CONTENT"),
                       (op("visualReference", stateKey="st_x"), "CONTENT"), (op("stateIs", stateKey="st_x", label={"ko": "x"}), "UNKNOWN"),
                       (op("stateIs", stateKey="st_child", ageCategory="old"), "CONTENT"), (op("stateIs", stateKey="st_child"), "NO_CHANGE"),
                       (op("sheet", stateKey="st_x", cardId="x"), "UNKNOWN"), (op("sheet", stateKey="st_child", cardId=""), "CONTENT"),
                       (op("sheet", stateKey="st_child", cardId=3), "CONTENT"), (op("ruleIs", ruleKey="vis_9", scope="always"), "UNKNOWN")):
        assert code(record.change, asked) == why, asked
    record.change(add_state("st_robe", "outfit"))
    assert code(record.change, op("stateIs", stateKey="st_robe", ageCategory="elderly")) == "STATE"
    record.change(op("stateIs", stateKey="st_robe", label={"ko": "도포"}))
    assert record.content()["states"][2]["label"] == {"ko": "도포"} and record.content()["states"][2]["kind"] == "outfit"
    assert code(Record().change, op("role", value="villain"), by=SCRIPT) == "CONTENT"


def test_review_1_m7_a_state_or_rule_key_is_never_used_again():
    record = approved_record()
    record.change(add_state("st_x", "outfit"), add_rule("vis_x"))
    record.discard()
    assert "st_x" in record.head["usedStates"] and "vis_x" in record.head["usedRules"]
    for asked in (add_state("st_x"), add_state("st_adult"), add_rule("vis_x")):
        assert code(record.change, asked) == "KEY_USED"
    assert code(record.change, add_state("st_y"), add_state("st_y")) == "KEY_USED"
    assert code(record.change, add_state(None)) == "KEY_USED" and code(record.change, add_state(["x"])) == "KEY_USED"
    assert code(record.change, add_state("a b")) == "CONTENT"
    assert resolver.state_key("chr_1", "C_OLD", record.head["usedStates"]) not in record.head["usedStates"]


def test_review_2_r2_review_1_r2_a_rule_the_story_states_is_not_changed_in_its_name():
    record = Record()
    record.change(add_rule(quote="얼굴은 보이지 않았다", paragraph="P0001", episode="ep1"), by=MODEL)
    for step in range(2):  # before it is approved, and after
        before = record.content()
        for fields in ({"scope": "always"}, {"what": "figure", "shown": "part", "part": "손"}, {"how": "연기"}, {}):
            for by in (OWNER, OTHER):
                assert code(record.change, op("ruleIs", ruleKey="vis_1", **fields), by=by) == "NOT_A_DESIGN"
        assert record.content() == before and record.content()["visibility"][0]["stated"]["origin"] == "source"
        if step == 0:
            record.approve()
    record.change(op("override", where="visibility.vis_1", text={"ko": "손만 보인다"}, reason="설정"))  # beside it, with a reason
    assert facts.differs_from_story(record.content()["visibility"][0]["stated"])
    assert code(record.change, op("ruleIs", ruleKey="vis_1", scope="always")) == "NOT_A_DESIGN"
    record.change(add_rule("vis_2", what="figure", shown="part", part="손", scope="always"))  # or a rule of one's own
    assert [r["stated"]["origin"] for r in record.content()["visibility"]] == ["source", "design"]
    assert versions.waiting(record.history) == ["rule_vis_1", "rule_vis_2"]


def test_review_2_m5_a_designed_rule_is_corrected_and_is_then_the_rule_of_who_corrected_it():
    record = Record()
    record.change(add_rule(scope="always"), by=MODEL)
    assert code(record.change, op("ruleIs", ruleKey="vis_1", scope="moments")) == "NOT_A_DESIGN"  # suggested: accepted first
    record.change(op("accept", where="visibility.vis_1"), op("ruleIs", ruleKey="vis_1", scope="always"))
    record.approve()
    record.change(op("ruleIs", ruleKey="vis_1", scope="moments", how="연기"), by=OTHER)
    rule = record.content()["visibility"][0]
    assert (rule["scope"], rule["how"], rule["stated"]["by"], rule["stated"]["origin"]) == ("moments", "연기", OTHER, "design")
    assert rule["stated"]["at"] == record.history["decisions"][-1]["at"]
    assert code(record.change, op("ruleIs", ruleKey="vis_1", scope="moments")) == "NO_CHANGE"
    record.change(op("ruleIs", ruleKey="vis_1", scope="moments", how="안개"), by=OTHER)  # one of them is new
    assert record.content()["visibility"][0]["how"] == "안개"
    assert versions.waiting(record.history) == ["rule_vis_1"]
    assert record.approved["content"]["visibility"][0]["scope"] == "always"
    record.approve()
    assert record.approved["content"]["visibility"][0]["scope"] == "moments"
    assert versions.approved(record.history, 1)["content"]["visibility"][0]["scope"] == "always"
    for wrong in (op("ruleIs", ruleKey="vis_1", scope="x"), op("ruleIs", ruleKey="vis_1", shown="part"), add_rule("vis_2", what="x")):
        assert code(record.change, wrong) == "CONTENT"


def test_review_2_l2_review_1_r9_what_was_rejected_or_is_there_is_not_said_again_in_another_place():
    record = Record()
    marks = "shared.marks[+]"
    record.change(suggest(marks, "점"), suggest(marks, "흉터"), suggest(marks, "주근깨"), by=MODEL)
    assert code(record.change, suggest(marks, "점"), by=MODEL) == "ALREADY_SAID"
    record.change(op("reject", where="shared.marks[0]"), op("accept", where="shared.marks[1]"),
                  op("accept", where="shared.marks[2]", text={"ko": "옅은 주근깨"}))
    assert code(record.change, suggest(marks, "점"), by=MODEL) == "ALREADY_REJECTED"
    for word in ("흉터", "주근깨"):
        for by in (MODEL, READ, SCRIPT):
            assert code(record.change, suggest(marks, word), by=by) == "ALREADY_SAID"
    assert code(record.change, op("suggest", where=marks, text={"ko": "흉터", "en": "scar"}), by=MODEL) == "ALREADY_SAID"
    record.change(design(marks, "점"))  # a person may still want it, and may want the same thing twice
    record.change(design(marks, "점"))
    record.change(suggest("states.st_adult.marks[+]", "흉터"), by=MODEL)  # another place altogether
    record.change(state(marks, "눈물점"), by=MODEL)
    assert code(record.change, suggest(marks, "눈물점"), by=MODEL) == "ALREADY_SAID"  # the story's
    assert "shared.marks[5]" in refused(record.change, state(marks, "눈물점", episode="ep2"), by=MODEL)
    record.change(state("shared.marks[5]", "눈물점", episode="ep2"), by=MODEL)  # said again where it stands
    assert record.fact("shared.marks[5]")["others"][0]["kind"] == "repeats"
    record.change(state(marks, "점"), by=MODEL)  # a design is not the story's: the story may say it too
    record.change(design(marks, "눈물점"))  # and a person what the story says
    record.change(design("shared.marks[1]", "큰 흉터"))
    assert code(record.change, suggest(marks, "흉터"), by=MODEL) == "ALREADY_SAID"  # it was accepted, and then changed

    record.change(add_rule("vis_1"), by=MODEL)
    assert code(record.change, add_rule("vis_2"), by=MODEL) == "ALREADY_SAID"
    record.change(op("reject", where="visibility.vis_1"))
    assert code(record.change, add_rule("vis_2"), by=MODEL) == "ALREADY_REJECTED"
    record.change(add_rule("vis_3", scope="always"), add_rule("vis_4", how="연기"), by=MODEL)  # other rules
    assert "visibility.vis_4" in refused(record.change, add_rule("vis_5", how="연기"), by=MODEL)
    record.change(add_rule("vis_5"))  # a person's


def test_review_1_r6_the_same_words_of_the_same_writer_again_are_no_change():
    record = Record()
    record.change(suggest("shared.eyes", "갈색"), state("shared.build", "큰 키", quote="없는 말"), by=MODEL)
    record.change(design("shared.skin", "흰"))
    record.approve()
    assert code(record.change, suggest("shared.eyes", "갈색"), by=MODEL) == "NO_CHANGE"
    assert code(record.change, state("shared.build", "큰 키", quote="없는 말"), by=MODEL) == "NO_CHANGE"
    assert code(record.change, design("shared.skin", "흰")) == "NO_CHANGE"
    claimed = record.fact("shared.build")["unverified"]
    assert claimed and code(record.change, suggest("shared.build", "큰 키"), by=MODEL) == "NO_CHANGE"  # review 2 T7
    record.change(suggest("shared.eyes", "갈색"), suggest("shared.face", "둥근"), suggest("shared.build", "큰 키"), by=MODEL)
    assert record.fact("shared.build")["unverified"] == claimed
    assert record.history["decisions"][-1]["detail"]["changed"] == ["shared.face"]
    record.change(design("shared.skin", "흰"), by=OTHER)  # somebody else's words now
    assert record.fact("shared.skin")["by"] == OTHER


@pytest.mark.parametrize("ops", [None, [], {}, "x", [None], ["x"], [{}], [{"op": None}], [{"op": ["x"]}], [{"op": "x"}], [{"op": "design"}],
                                 [{"op": "design", "where": HAIR}], [{**design(HAIR, "x"), "x": 1}], [design(HAIR, "x"), None],
                                 [{"op": "design", "where": HAIR, "text": object()}], [{1: 2}], [{"op": "\ud800"}],
                                 [{"op": "design", "where": HAIR, "text": float("nan")}], [op("sheet")]])
def test_a_change_that_is_no_list_of_operations_is_refused(ops):
    record = Record()
    before = copy.deepcopy(record.history)
    assert code(versions.change, record.history, ops, decisions=1, by=OWNER, at=T[1], reason="r", links=[]) == "OPERATION"
    assert record.history == before


def test_all_operations_of_a_change_are_done_or_none():
    record = Record()
    before = copy.deepcopy(record.history)
    for last in (design("shared.height", "x"), add_state("st_adult"), op("accept", where="shared.skin"), state("shared.build", "x", episode="x")):
        with pytest.raises(VersionError):
            record.change(design("shared.eyes", "갈색"), add_state("st_new"), last)
        assert record.history == before
    record.change(design("shared.eyes", "갈색"), add_state("st_new"), design("states.st_new.outfit", "x"))


def test_a_change_that_changes_nothing_is_refused():
    record = approved_record()
    for asked in (op("name", display={"ko": "나린"}), op("visualReference", stateKey=None), op("stateIs", stateKey="st_adult")):
        assert code(record.change, asked) == "NO_CHANGE"
    assert code(record.change, op("role", value="main"), by=SCRIPT) == "NO_CHANGE"


@pytest.mark.parametrize("given", [
    ({"reason": ""}, "REASON"), ({"reason": "​"}, "REASON"), ({"reason": None}, "REASON"), ({"reason": "\ud800"}, "REASON"),
    ({"reason": 3}, "REASON"), ({"at": "yesterday"}, "AT"), ({"at": None}, "AT"), ({"at": "2026-11-25\ud80010:00:00+00:00"}, "AT"),
    ({"by": "u1"}, "WRITER"), ({"by": None}, "WRITER"), ({"by": "owner:"}, "WRITER"), ({"by": "owner:\ud800"}, "WRITER")])
def test_every_change_says_who_when_and_why(given):
    changes, expected = given
    record = approved_record()
    said = {"by": OWNER, "at": T[3], "reason": "r", **changes}
    assert code(versions.create, narin(), **said) == expected
    assert code(versions.change, record.history, [design("shared.eyes", "x")], decisions=2, links=[], **said) == expected
    of = {"version": 2, "decisions": 3, "owner_id": OWNER_ID}
    record.change(design("shared.skin", "흰"))
    assert code(versions.approve, record.history, named=["record"], **of, **said) == expected
    assert code(versions.discard, record.history, links=[], **of, **said) == expected
    assert code(versions.confirm_series, record.history, link(), [], episode="ep1", version=1, confirmations=0,
                owner_id=OWNER_ID, **said) == expected


def test_the_order_is_the_logs_and_not_a_clocks():
    """Two servers' clocks differ: what was decided later may say an earlier time, or the same, in any time zone."""
    record = Record()
    record.change(design("shared.eyes", "갈색"), at="2030-01-01T00:00:00Z")
    record.approve(at="1999-01-01T00:00:00+09:00")
    record.change(design("shared.eyes", "검은"), at="1999-01-01T00:00:00+09:00")
    record.approve(at="1999-01-01T00:00:00+09:00")
    assert record.head["approvedVersion"] == 2
    assert versions.approved(record.history, 2)["content"]["shared"]["eyes"]["text"] == {"ko": "검은"}
    swapped = copy.deepcopy(record.history)
    swapped["decisions"][1]["at"], swapped["decisions"][2]["at"] = swapped["decisions"][2]["at"], swapped["decisions"][1]["at"]
    assert versions.history_errors(swapped) != [] and versions.history_errors(rehash(swapped)) != []


# --- discarding, and the episodes' links ---------------------------------------------------------


def test_a_discarded_version_gives_the_record_back_as_it_was_approved():
    record = storied()
    approved_content, doc = record.content(), copy.deepcopy(record.doc(1))
    record.change(design("shared.build", "큰 키"), design("states.st_adult.outfit", "교복"), add_state("st_new"), add_rule())
    record.discard(reason="마음이 바뀜")
    assert record.content() == approved_content and record.doc(1) == doc
    assert (record.head["approvedVersion"], record.head["pendingVersion"]) == (1, None)
    assert (record.doc(2)["state"], record.doc(2)["reason"], record.doc(2)["approvals"]) == ("discarded", "마음이 바뀜", {})
    assert record.doc(2)["content"]["shared"]["build"]  # kept, to be read
    assert versions.waiting(record.history) == []


def test_a_discarded_number_is_never_used_again():
    record = approved_record()
    for n in (2, 3, 4):
        record.change(design("shared.eyes", f"갈색 {n}"))
        assert record.head["pendingVersion"] == n
        record.discard()
    record.change(design("shared.eyes", "검은"))
    record.approve()
    assert record.head["approvedVersion"] == 5 and [d["version"] for d in record.history["versions"]] == [1, 2, 3, 4, 5]


def test_nothing_to_go_back_to_is_not_gone_back_to():
    assert code(Record().discard) == "NOTHING_APPROVED"
    assert code(approved_record().discard, version=1) == "NO_PENDING"


def test_what_an_episode_uses_is_not_discarded_from_under_it():
    """Review 1 M6: whatever the link uses that only the pending version has."""
    record = Record()
    record.approve(["record", ADULT])  # the child is not approved, and waits
    record.links = use()
    assert "st_child" in refused(record.discard)
    record.links = use(link(ids=link()["ids"][:1]))
    record.discard()
    record.change(add_state("st_robe", "outfit"), add_rule())
    for used, what in ((link(ids=link()["ids"][:1], stateMoments={"st_robe": []}), "st_robe"),
                       (link(ids=link()["ids"][:1], visibilityMoments={"vis_1": []}), "vis_1")):
        record.links = use(used)
        assert what in refused(record.discard)
    record.links = use(link(ids=link()["ids"][:1], stateMoments={"st_gone": []}))  # not there before either
    record.discard()


@pytest.mark.parametrize("broken", [None, "x", {}, link(extra=1), {k: v for k, v in link().items() if k != "appearsIn"},
                                    link(recordKey="chr_2"), link(schema="x"), link(ids=None), link(ids=[{"id": "x"}]),
                                    link(ids=[{**link()["ids"][0], "by": MODEL}]), link(stateMoments=None), {"x": object()},
                                    link(ids=[{**link()["ids"][0], "stateKey": ["x"]}]), link(ids=[{**link()["ids"][0], "stateKey": {}}]),
                                    link(ids=[{**link()["ids"][0], "stateKey": 3}]), link(stateMoments={"st_adult": 3})])
def test_review_1_m6_review_2_m9_a_link_that_cannot_be_read_stops_the_change(broken):
    record = approved_record()
    record.change(add_state("st_old"))
    record.links = use(broken) if broken is not None else [{"link": None, "fromSeries": False}]
    assert code(record.discard) == "LINKS" and code(record.change, design("shared.eyes", "x")) == "LINKS"
    ok = use(link())
    for links in ([{"link": link()}], [link()], [None], "x", None, 5, {"link": link()}, [{"link": link(), "fromSeries": 1}]):
        record.links = []
        assert code(record.discard, links=links) == "LINKS" and code(record.change, design("shared.eyes", "x"), links=links) == "LINKS"
    record.links = tuple(ok)
    record.change(design("shared.eyes", "x"), links=tuple(ok))
    record.discard()


def test_a_link_that_was_broken_before_is_not_this_changes_doing():
    record = approved_record()
    record.links = use(link(ids=[{**link()["ids"][0], "stateKey": "st_gone"}, {**link()["ids"][1], "stateKey": None}]))
    record.change(design("shared.eyes", "x"))


def test_review_1_t2_review_2_m9_a_link_that_was_broken_elsewhere_still_keeps_what_it_uses():
    record = approved_record()
    record.change(add_state("st_old"), add_state("st_robe", "outfit"), add_rule())
    gone = {"id": "C_GONE", "stateKey": "st_gone", "from": "script", "by": OWNER}  # did not fit before either
    for used, what in ((link(ids=[gone, {**gone, "id": "C_OLD", "stateKey": "st_old"}]), "st_old"),
                       (link(ids=[gone], stateMoments={"st_gone": [], "st_robe": []}), "st_robe"),
                       (link(ids=[gone], visibilityMoments={"vis_gone": [], "vis_1": []}), "vis_1")):
        record.links = use(used)
        assert what in refused(record.discard)
    record.links = use(link(ids=[gone], stateMoments={"st_gone": []}, visibilityMoments={"vis_gone": []}))
    record.discard()


def test_a_change_that_would_take_something_from_a_link_is_refused():
    record = approved_record()
    record.change(add_rule(), op("kind", kind="placeholder"))
    record.links = use(link(visibilityMoments={"vis_1": []}))
    assert "vis_1" in refused(record.change, op("ruleIs", ruleKey="vis_1", scope="always"))
    record.change(op("ruleIs", ruleKey="vis_1", how="연기"))
    record.links = use(link(appearsIn=[{"paragraph": "P0001", "fingerprint": "0" * 64}]))
    assert "NAMED_BY_SCRIPT" in refused(record.change, op("kind", kind="person"))
    record.links = use()
    record.change(op("ruleIs", ruleKey="vis_1", scope="always"), op("kind", kind="person"))


def test_every_episodes_link_is_looked_at():
    record = approved_record()
    record.change(add_state("st_old"))
    record.links = [*use(), *use(), *use(with_id("C_OLD", "st_old"))]
    assert "st_old" in refused(record.discard)


# --- A5: a series record in an episode -----------------------------------------------------------

OWNERS = [OWNER_ID]


class Episode:
    def __init__(self, record, name="ep1", link_=None):
        self.record, self.name, self.link, self.log = record, name, link_ or link(), []

    def confirm(self, version=None, **given):
        done = versions.confirm_series(self.record.history, self.link, self.log, **{
            "episode": self.name, "version": version or self.record.head["approvedVersion"],
            "confirmations": len(self.log), "owner_id": OWNER_ID, "by": OWNER, "at": T[12],
            "reason": self.name, **given})
        self.link = {**self.link, "seriesRecord": done["seriesRecord"]}
        self.log = [*self.log, done["decision"]]
        assert versions.confirmation_errors(self.log, self.record.history, episode=self.name) == []
        return done

    def counts(self, **given):
        return versions.for_episode(self.record.history, given.pop("link", self.link), **{
            "from_series": True, "episode": self.name, "log": self.log, "owners": OWNERS, **given})


NOTHING_MISSING = {"ids": [], "states": [], "rules": []}


def counts_at(version, unfit=(), **missing):
    return {"version": version, "missing": {**NOTHING_MISSING, **missing}, "unfit": list(unfit)}


def test_a5_a_series_record_not_confirmed_for_an_episode_is_not_approved_for_it():
    episode = Episode(approved_record())
    assert episode.counts() is None
    done = episode.confirm()
    assert done["seriesRecord"] == {"confirmedVersion": 1, "by": OWNER, "at": T[12]}
    assert Episode(episode.record, "ep9").confirm(reason="  why ")["decision"]["reason"] == "why"
    assert done["decision"] == {"schema": "rc3.step3.confirmation.v1", "n": 1, "previous": None, "episode": "ep1",
                                "recordKey": "chr_1", "version": 1, "decisions": 2, "by": OWNER, "at": T[12], "reason": "ep1"}
    assert episode.counts() == counts_at(1)
    assert records.link_errors(episode.link, episode.record.content(), from_series=True) == []


def test_several_episodes_each_count_what_was_confirmed_for_them():
    record = approved_record()
    one, two, three = (Episode(record, name) for name in ("ep1", "ep2", "ep3"))
    one.confirm()
    record.change(design("shared.eyes", "갈색"))
    record.approve()
    assert one.counts()["version"] == 1 and two.counts() is None
    two.confirm()
    record.change(design("shared.eyes", "검은"))
    record.approve()
    three.confirm()
    one.confirm(2)
    assert [e.counts()["version"] for e in (one, two, three)] == [2, 2, 3]
    assert one.log[1]["previous"] == versions.digest(one.log[0])
    one.confirm(1)  # named, so possible
    assert one.counts()["version"] == 1


def test_review_1_m4_review_2_m3_another_episodes_confirmation_confirms_nothing():
    record = approved_record()
    one, two = Episode(record, "ep1"), Episode(record, "ep2")
    one.confirm()
    two.link, two.log = one.link, one.log  # a copied project carries both
    assert two.counts() is None and one.counts()["version"] == 1
    assert versions.confirmation_errors(one.log, record.history, episode="ep2") != []
    assert code(two.confirm, version=1) == "LOG"


def test_review_1_m4_review_1_r5_review_2_r1_a_late_or_repeated_confirmation_changes_nothing():
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    record.approve()
    episode = Episode(record)
    episode.confirm(1)
    asked = {"version": 2, "confirmations": 1}
    episode.confirm(**asked)
    episode.confirm(1)  # and back again: the owner's last word
    assert code(episode.confirm, **asked) == "STALE" and episode.counts()["version"] == 1
    for read in (0, 1, 2, 4, -1, "3", 3.0, True, None, [3]):
        assert code(episode.confirm, 2, confirmations=read) == "STALE"
    assert code(episode.confirm, 1) == "ALREADY_CONFIRMED" and len(episode.log) == 3
    record.links = []
    one, two = (Episode(record, "ep2") for _ in range(2))  # two requests made from one reading
    one.confirm(1)
    two.log = one.log
    assert code(two.confirm, 2, confirmations=0) == "STALE"


def test_only_an_approved_version_is_confirmed():
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    record.discard()
    record.change(design("shared.eyes", "검은"))
    episode = Episode(record)
    for number in (2, 3, 4, 9, -1, "1", 1.0, True, [1]):  # discarded, pending, none
        assert code(episode.confirm, number) == "NOT_APPROVED"
    assert code(Episode(Record()).confirm, 1) == "NOT_APPROVED"


def test_review_1_m3_review_2_m3_what_counts_needs_the_log_the_link_and_an_owner():
    record = approved_record()
    episode = Episode(record)
    episode.confirm()
    good = episode.link
    for owners in ([], ["u2"], [""], [None], ["owner:u1"], None, "u1", 3, [["u1"]], {"u1": 1}):
        assert episode.counts(owners=owners) is None
    for owners in (["u2", "u1"], ("u1",), {"u1"}, frozenset({"u1"}), ["u1", 1, None, ["x"]]):
        assert episode.counts(owners=owners)["version"] == 1
    assert episode.counts(log=tuple(episode.log))["version"] == 1
    nobody = {**episode.log[0], "by": "owner:"}  # written in by somebody: no owner is named, so none decided
    unnamed = {**good, "seriesRecord": {**good["seriesRecord"], "by": "owner:"}}
    for owners in ([""], [" "], [None, ""]):
        assert episode.counts(log=[nobody], link=unnamed, owners=owners) is None
    numbered = Episode(record)
    numbered.confirm(owner_id="1", by="owner:1")
    assert numbered.counts(owners=[1]) is None and numbered.counts(owners=["1"])["version"] == 1
    second = {**episode.log[0], "n": 2}
    for first_ in ({**episode.log[0], "by": MODEL}, {**episode.log[0], "by": READ}):
        chain = [first_, {**second, "previous": versions.digest(first_)}]
        assert episode.counts(log=chain) is None and episode.counts(log=[second, *chain]) is None
    assert episode.counts(log=[{**episode.log[0], "reason": "\ud800"}, {**second, "previous": "x"}]) is None
    for reason in ("\u200b", " ", ""):
        assert versions.confirmation_errors([{**episode.log[0], "reason": reason}], record.history, episode="ep1") != []
    for log in ([], None, "x", [None], [{}], [{**episode.log[0], "by": "owner:"}], [{**episode.log[0], "by": "owner:\u200b"}], [*episode.log, *episode.log], [{**episode.log[0], "by": MODEL}],
                [{**episode.log[0], "version": 9}], [{**episode.log[0], "episode": "ep2"}], [{**episode.log[0], "n": True}]):
        assert episode.counts(log=log) is None
    stranger = {**good["seriesRecord"], "by": "owner:stranger"}
    for link_ in (link(), link(seriesRecord=stranger), {**good, "junk": 1}, {"recordKey": "chr_1", "seriesRecord": good["seriesRecord"]},
                  {**good, "recordKey": "chr_2"}, None, "x", {}, {**good, "seriesRecord": {**good["seriesRecord"], "confirmedVersion": 2}},
                  {**good, "seriesRecord": "\ud800"}, {**good, "seriesRecord": 1.5},
                  {**good, "ids": None}, {**good, "x": object()}):
        assert episode.counts(link=link_) is None
    for name in ("ep2", None, "", 3, "a b"):
        assert episode.counts(episode=name) is None
    assert episode.counts()["version"] == 1


def test_a_confirmation_of_a_version_that_was_not_approved_yet_never_counts():
    """By the order of the log, not by a clock."""
    record = approved_record()
    episode = Episode(record)
    episode.confirm()
    ahead = {**episode.log[0], "version": 2}
    record.change(design("shared.eyes", "갈색"))
    record.approve()
    assert versions.confirmation_errors([ahead], record.history, episode="ep1") != []
    assert versions.confirmation_errors([{**ahead, "decisions": record.read}], record.history, episode="ep1") == []
    for decisions in (record.read + 1, 1, 0, True, None):
        assert versions.confirmation_errors([{**ahead, "decisions": decisions}], record.history, episode="ep1") != []
    record.change(design("shared.eyes", "검은"))
    record.discard()
    record.change(design("shared.eyes", "초록"))
    for number in (3, 4, 5):  # discarded, pending, none
        written = {**episode.log[0], "version": number, "decisions": record.read}
        assert versions.confirmation_errors([written], record.history, episode="ep1") != []
        said = {**episode.link, "seriesRecord": {**episode.link["seriesRecord"], "confirmedVersion": number}}
        assert episode.counts(log=[written], link=said) is None


def test_review_2_m4_what_a_link_uses_that_the_version_has_not_is_named():
    record = approved_record()
    episode = Episode(record)
    episode.confirm()
    record.change(add_state("st_old"), add_state("st_robe", "outfit"), add_rule())
    episode.link = {**episode.link, "ids": with_id("C_OLD", "st_old")["ids"], "stateMoments": {"st_robe": []},
                    "visibilityMoments": {"vis_1": []}}
    assert records.link_errors(episode.link, record.content(), from_series=True) == []
    assert episode.counts() == counts_at(1, ids=["C_OLD"], states=["st_robe"], rules=["vis_1"])
    assert "STATE_UNKNOWN" in refused(episode.confirm, 1)
    record.approve()
    episode.confirm(2)
    assert episode.counts() == counts_at(2)
    own = versions.for_episode(record.history, link(), from_series=False)
    assert own == counts_at(2)


def test_a_projects_own_record_counts_at_its_approved_version_and_names_what_waits():
    record = Record()
    assert versions.for_episode(record.history, link(), from_series=False) is None
    record.approve(["record", ADULT])
    assert versions.for_episode(record.history, link(), from_series=False) == counts_at(1, ids=["C_NARIN_CHILD"])
    record.approve([CHILD])
    assert versions.for_episode(record.history, link(), from_series=False) == counts_at(2)
    for junk in (None, {}, "x", link(x=1), link(seriesRecord={"confirmedVersion": 1, "by": OWNER, "at": T[0]})):
        assert versions.for_episode(record.history, junk, from_series=False) is None
    for said in (None, 1, "x"):
        assert code(versions.for_episode, record.history, link(), from_series=said) == "LINK"


def test_a_version_that_has_not_what_the_episode_uses_is_not_confirmed():
    record = Record()
    record.approve(["record", ADULT])
    assert "STATE_UNKNOWN:$.ids[1].stateKey" in refused(Episode(record).confirm)  # the child was never approved
    record.approve([CHILD])
    Episode(record).confirm()
    for junk in (None, "x", {}, link(recordKey="chr_2"), link(x=1)):
        assert code(versions.confirm_series, record.history, junk, [], episode="ep1", version=2, confirmations=0,
                    owner_id=OWNER_ID, by=OWNER, at=T[1], reason="r") == "LINK"


def test_review_2_n3_a_link_that_lost_its_confirmation_is_confirmed_again():
    episode = Episode(approved_record())
    episode.confirm()
    for n, lost in enumerate((None, "x", {}, {"confirmedVersion": 1, "by": MODEL, "at": T[0]},
                              {"confirmedVersion": 9, "by": OWNER, "at": T[0]},
                              {"confirmedVersion": True, "by": OWNER, "at": T[12]}, 1.5, float("nan"), b"x", object(), {"x"},
                              "\ud800", 10**5000, {1: 2}, {"confirmedVersion": 1, "by": OWNER, "at": datetime(2026, 11, 25)},
                              {"confirmedVersion": 1, "by": OWNER, "at": object()}, [object()], deep()), start=2):
        episode.link = link(seriesRecord=lost)  # written by something else
        assert episode.counts() is None
        episode.confirm(1)
        assert episode.counts()["version"] == 1 and len(episode.log) == n
    broken = link()
    del broken["seriesRecord"]
    episode.link = broken
    assert code(episode.confirm, 1) == "LINK"  # this one is no link


def test_only_the_field_to_write_is_handed_out():
    """Review 1 N3: the whole link, written, would drop what was attached meanwhile."""
    assert set(Episode(approved_record()).confirm()) == {"seriesRecord", "decision"}


@pytest.mark.parametrize("by", [OTHER, MODEL, SCRIPT, READ])
def test_only_the_owner_the_caller_names_confirms(by):
    record = approved_record()
    assert code(Episode(record).confirm, by=by) == "OWNER" and code(Episode(record).confirm, owner_id=None) == "OWNER_UNKNOWN"
    assert Episode(record).confirm(by=OTHER, owner_id="u2")["decision"]["by"] == OTHER


def test_the_confirmations_of_an_episode_fit_together():
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    record.approve()
    episode = Episode(record)
    episode.confirm(1)
    episode.confirm(2)
    episode.confirm(1)
    log = episode.log

    def wrong(changed_log):
        found = versions.confirmation_errors(changed_log, record.history, episode="ep1")
        assert found and code(versions.confirm_series, record.history, episode.link, changed_log, episode="ep1", version=2,
                              confirmations=3, owner_id=OWNER_ID, by=OWNER, at=T[13], reason="r") == "LOG"
        return found

    for n in range(3):
        if n < 2:  # without its last entry a log is only an older one
            wrong(log[:n] + log[n + 1:])
        wrong([*log[:n], log[n], *log[n:]])
        for key in log[n]:
            for value in (None, "x", 9, True, 1.0, "\ud800"):
                if not (type(value) is type(log[n][key]) and value == log[n][key]) and not (
                        n == 2 and key == "reason" and value == "x"):
                    wrong([*log[:n], {**log[n], key: value}, *log[n + 1:]])
        wrong([*log[:n], {**log[n], "x": 1}, *log[n + 1:]])
    wrong(log[::-1])
    wrong([log[1], log[0], log[2]])
    for junk in (None, "x", {}, [None], [3]):
        wrong(junk)
    assert versions.confirmation_errors([], record.history, episode="ep1") == []
    for name in (None, "", "a b", 3):
        assert versions.confirmation_errors([], record.history, episode=name) != []
        assert code(episode.confirm, 2, episode=name) == "EPISODE"
    other = Record(records.new_record("group", "grp_1", {"ko": "승객"}))
    other.approve()
    assert versions.confirmation_errors(log, other.history, episode="ep1") != []


def test_review_1_t5_confirmations_do_not_go_back_in_the_records_log():
    record = approved_record()
    episode = Episode(record)
    episode.confirm()
    record.change(design("shared.eyes", "갈색"))
    record.approve()
    episode.confirm(2)
    later, earlier = {**episode.log[0], "decisions": 4}, episode.log[1]
    for decisions, fits in ((4, True), (3, False), (2, False)):
        second = {**earlier, "version": 1, "decisions": decisions, "previous": versions.digest(later)}
        assert (versions.confirmation_errors([later, second], record.history, episode="ep1") == []) is fits


def test_review_1_r4_review_2_l7_what_a_link_has_that_stands_for_nothing_is_said():
    record = approved_record()
    nobody = link(ids=[*link()["ids"], {"id": "C_X", "stateKey": None, "from": "script", "by": OWNER}])
    assert versions.for_episode(record.history, nobody, from_series=False) == counts_at(1, ids=["C_X"])
    here = link(appearsIn=[{"paragraph": "P0001", "fingerprint": "0" * 64}])
    assert versions.for_episode(record.history, here, from_series=False) == counts_at(1, ["NAMED_BY_SCRIPT:$.appearsIn"])
    record.change(add_state("st_robe", "outfit"), add_state("st_old"))
    record.approve()
    record.change(add_rule(scope="always"))
    record.approve()
    always = link(visibilityMoments={"vis_1": []})  # it applies always, and not in the paragraphs of an episode
    assert versions.for_episode(record.history, always, from_series=False) == counts_at(3, rules=["vis_1"])
    mixed = link(ids=[{"id": "C_ROBE", "stateKey": "st_robe", "from": "script", "by": OWNER}], stateMoments={"st_old": []})
    assert versions.for_episode(record.history, mixed, from_series=False) == counts_at(3, ids=["C_ROBE"], states=["st_old"])
    prop = Record(records.new_record("prop", "chr_1", {"ko": "핸드폰"}))
    prop.approve()
    plain = link(ids=[{"id": "I_PHONE", "stateKey": None, "from": "script", "by": OWNER}])
    assert versions.for_episode(prop.history, plain, from_series=False) == counts_at(1)
    stated = link(ids=[{"id": "I_PHONE", "stateKey": "st_x", "from": "script", "by": OWNER}])
    assert versions.for_episode(prop.history, stated, from_series=False) == counts_at(1, ids=["I_PHONE"])


@pytest.mark.parametrize("key", [["x"], {}, 3, True, 1.5])
def test_review_1_r3_review_2_r4_an_id_that_stands_for_no_word_is_a_broken_link(key):
    record = approved_record()
    broken = link(ids=[{**link()["ids"][0], "stateKey": key}])
    assert versions.for_episode(record.history, broken, from_series=False) is None
    assert code(Episode(record, link_=broken).confirm) == "LINK"


# --- malformed input -----------------------------------------------------------------------------


def deep():
    value = []
    for _ in range(5000):
        value = [value]
    return value


JUNK = [None, "x", 3, 1.5, float("nan"), True, [], [[]], {}, {"a": 1}, {1: 2}, object(), b"x", {"x"}, "\ud800", 10**40, 10**5000, -(2**63) - 1, 2**63, deep(), (1,)]


@pytest.mark.parametrize("junk", JUNK, ids=lambda j: type(j).__name__)
def test_malformed_input_is_refused_by_every_function_and_never_anything_else(junk):
    record = approved_record()
    record.change(design("shared.eyes", "갈색"))
    history = record.history
    before = copy.deepcopy(history)
    said = {"by": OWNER, "at": T[3], "reason": "r"}
    decide = {**said, "owner_id": OWNER_ID, "version": 2, "decisions": 3}
    confirm = {**said, "owner_id": OWNER_ID, "episode": "ep1", "version": 1, "confirmations": 0}
    calls = [
        (versions.create, [], {"content": narin(), **said}), (versions.change, [history], {"ops": [design(HAIR, "x")],
         "decisions": 3, "links": [], "texts": TEXTS, **said}), (versions.approve, [history], {"named": ["record"], **decide}),
        (versions.discard, [history], {"links": [], **decide}), (versions.confirm_series, [history], {"link": link(), "log": [],
         **confirm}), (versions.approved, [history], {"number": 1})]
    for call, args, given in calls:
        for key in given:
            if key == "texts" and junk is None:
                continue
            try:
                call(*args, **{**given, key: junk})
            except VersionError:
                pass
        if args:
            assert code(call, junk, **given) == "HISTORY"
    assert versions.history_errors(junk) != [] and versions.extends(junk, junk) != []
    for call in (versions.current, versions.waiting):
        assert code(call, junk) == "HISTORY"
    if junk is not None:
        assert code(versions.applied, junk, {"head": {}, "versions": [], "decision": {}}) in ("HISTORY",)
    assert code(versions.applied, history, junk) == "NOT_APPLICABLE"
    for given in ({"link": junk}, {"log": junk}, {"episode": junk}):
        assert versions.for_episode(history, **{"link": link(), "from_series": True, "episode": "ep1", "log": [], "owners": OWNERS,
                                                **given}) is None
    assert versions.confirmation_errors(junk, history, episode="ep1") != [] or junk == []
    inside = [path for path, _ in leaves(link())] + [("ids",), ("ids", 0), ("seriesRecord",)]
    for path in inside:  # and inside a link
        strange = put(link(), path, junk)
        versions.for_episode(history, strange, from_series=False)
        for call in (lambda x: versions.discard(history, links=use(x), **decide), lambda x: versions.confirm_series(
                history, x, [], **confirm)):
            try:
                call(strange)
            except VersionError:
                pass
    for path, value in leaves(history):  # and anywhere in a history
        if len(path) < 5 and not (type(value) is type(junk) and value == junk):
            assert versions.seal_errors(put(history, path, junk)) != [], path
    assert history == before


# --- with the resolver (M1-4) --------------------------------------------------------------------


def test_the_records_the_resolver_makes_are_versioned_linked_and_answered():
    """A first run, an approval, a new state by the owner's answer, and a discard, one after another."""
    plan = resolver.resolve(resolver.entries(GLOSSARY_A), [])
    episode = []
    for entry in plan["new"]:
        content, link_ = resolver.record_from_entry(entry, project_id="proj", taken=[])
        record = Record(content, links=[{"link": link_, "fromSeries": False}])
        record.approve()
        episode.append(record)
    known = [{"record": r.content(), "link": r.links[0]["link"]} for r in episode]
    second = resolver.resolve(resolver.entries(GLOSSARY_B), known)
    assert second["questions"] == [] and len(second["attached"]) == 3
    for record, k in zip(episode, known, strict=True):
        attached = resolver.attach(k["link"], second["attached"])
        assert records.link_errors(attached, record.content(), from_series=False) == []
        record.links = [{"link": attached, "fromSeries": False}]
    known = [{"record": r.content(), "link": r.links[0]["link"]} for r in episode]
    question = resolver.resolve(resolver.entries([{"name": "나린", "type": "CHARACTER", "variants": [
        {"id": "C_NARIN_OLD", "ageCategory": "elderly"}]}]), known)["questions"][0]
    found = next(r for r in episode if r.content()["names"]["display"]["ko"] == "나린")
    done = resolver.answer(question, {"answer": "same", "recordKey": found.head["recordKey"], "states": {"C_NARIN_OLD": None}},
                           known, by=OWNER, at=T[3], project_id="proj", used_states=found.head["usedStates"])
    made = done["states"][0]["state"]
    found.change(op("addState", **made))
    assert found.content()["states"][-1] == made
    new_link = next(x for x in done["links"] if x["recordKey"] == found.head["recordKey"])
    assert records.link_errors(new_link, found.content(), from_series=False) == []
    found.links = [{"link": new_link, "fromSeries": False}]
    assert made["stateKey"] in refused(found.discard)
    assert versions.waiting(found.history) == [versions.state_part(made["stateKey"])]
    assert versions.for_episode(found.history, new_link, from_series=False)["missing"]["ids"] == ["C_NARIN_OLD"]
    found.approve()
    assert versions.for_episode(found.history, new_link, from_series=False)["missing"]["ids"] == []


def test_review_3_v3_6_a_state_the_resolver_makes_is_an_operation_as_it_is():
    """No field is taken out or put in by hand, and none is lost on the way."""
    ages = (None, "young_child", "pre_teen", "teenager", "young_adult", "middle_aged", "elderly")
    states = [resolver.age_state(f"st_new_{i}", age, "나린", [{"en": "Adult"}]) for i, age in enumerate(ages)]
    assert all(set(s) == versions.OPERATIONS["addState"][0] == records._STATE for s in states)
    for by in (OWNER, MODEL, SCRIPT):
        record = Record()
        before = copy.deepcopy(states)
        record.change(*(op("addState", **s) for s in states), by=by)
        assert record.content()["states"][2:] == states == before
        assert [{k: v for k, v in o.items() if k != "op"} for o in record.history["decisions"][-1]["detail"]["ops"]] == states
        record.approve()
        assert record.approved["content"]["states"][2:] == states
    for field in states[0]:
        without = {k: v for k, v in states[0].items() if k != field}
        assert code(Record().change, op("addState", **without)) == "OPERATION"
    assert code(Record().change, op("addState", **states[0], x=1)) == "OPERATION"


def test_review_3_v3_6_every_state_of_an_answer_goes_in_as_it_is():
    """The whole way, on the recorded glossaries: every answer's new states, and the links of the same answer fit then."""
    plan = resolver.resolve(resolver.entries(GLOSSARY_A), [])
    made = 0
    for entry in plan["new"]:
        content, own = resolver.record_from_entry(entry, project_id="proj", taken=[])
        if not content.get("states"):
            continue
        record = Record(content, links=[{"link": own, "fromSeries": False}])
        record.approve()
        known = [{"record": record.content(), "link": own}]
        ids = {"C_NEW_A": "elderly", "C_NEW_B": "middle_aged"}
        asked = resolver.resolve(resolver.entries([{"name": content["names"]["display"]["ko"], "type": "CHARACTER", "variants": [
            {"id": i, "ageCategory": a} for i, a in ids.items()]}]), known)["questions"]
        done = resolver.answer(asked[0], {"answer": "same", "recordKey": record.head["recordKey"], "states": dict.fromkeys(ids)},
                               known, by=OWNER, at=T[3], project_id="proj", used_states=record.head["usedStates"])
        record.change(*(op("addState", **new["state"]) for new in done["states"]))
        made += len(done["states"])
        link_ = next(x for x in done["links"] if x["recordKey"] == record.head["recordKey"])
        assert records.link_errors(link_, record.content(), from_series=False) == []
        assert record.content()["states"][-len(done["states"]):] == [new["state"] for new in done["states"]]
        record.links = [{"link": link_, "fromSeries": False}]
        record.approve()
        assert versions.for_episode(record.history, link_, from_series=False)["missing"]["ids"] == []
    assert made == 6  # two new states for each of the three people


def test_review_2_t4_review_1_s6_the_owners_new_is_created_by_the_code_that_made_the_record():
    """Q7 stays open: a role is written by the glossary's code, also when the owner answers that somebody is new."""
    plan = resolver.resolve(resolver.entries(GLOSSARY_A), [])
    content, own = resolver.record_from_entry(plan["new"][0], project_id="proj", taken=[])
    known = [{"record": content, "link": own}]
    entry = {"name": content["names"]["display"]["ko"], "type": "CHARACTER", "role": "supporting",
             "variants": [{"id": "C_SOMEBODY", "ageCategory": "elderly"}]}
    question = resolver.resolve(resolver.entries([entry]), known)["questions"][0]
    done = resolver.answer(question, {"answer": "new"}, known, by=OWNER, at=T[3], project_id="proj", used_states=[])
    (new,) = done["records"]
    assert new["recordKey"] != content["recordKey"]
    assert new["role"] == {"value": "supporting", "origin": "glossary"}
    assert code(versions.create, new, by=OWNER, at=T[3], reason="r") == "NOT_THEIRS"
    made = Record(new)
    made.approve()
    new_link = next(x for x in done["links"] if x["recordKey"] == new["recordKey"])
    assert versions.for_episode(made.history, new_link, from_series=False) == counts_at(1)
    assert new_link["ids"][0]["by"] == OWNER  # and the link says whose answer it was


def test_the_documents_are_ones_firestore_can_hold():
    """No list directly inside a list, and every key a plain word."""
    def walk(value, path=()):
        yield path, value
        for step, inner in (value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()):
            yield from walk(inner, (*path, step))

    record = busy()
    record.change(add_state("st_robe", "outfit"), add_rule(), alias(), state(HAIR, "갈색 머리", "갈색 머리"), by=MODEL)
    done = Episode(record).confirm()
    for document in (record.head, *record.history["versions"], *record.history["decisions"], done["seriesRecord"], done["decision"]):
        for path, value in walk(document):
            if isinstance(value, list):
                assert not any(isinstance(inner, list) for inner in value), path
            if isinstance(value, dict):
                assert all(isinstance(k, str) and k.isidentifier() and not k.startswith("__") for k in value), path


# --- random state machines, each with an oracle of its own ---------------------------------------


@pytest.mark.parametrize("seed", range(30))
def test_random_decisions_do_what_the_specification_says(seed):
    """An oracle written from sections 5.4 and 9.3, which knows parts and values and calls nothing of the module: what is
    current, what is approved, what waits, which numbers exist, and what each episode counts."""
    rng = random.Random(seed)
    record = Record()
    pending = {"record": "나린", "st_adult": None, "st_child": None}  # part -> its value
    good: dict | None = None  # what is approved
    number, approved_number, last = 1, None, 1  # the pending, the approved, the last version
    used = {"st_adult", "st_child"}
    frozen: dict[int, dict] = {}
    parts_of: dict[int, dict] = {}
    episodes = {name: [Episode(record, name, link(ids=[link()["ids"][0]])), None] for name in ("ep1", "ep2")}
    decisions = 1

    def named(part):
        return "record" if part == "record" else f"state_{part}"

    for n in range(45):
        act = rng.choice(["set", "set", "add", "approve", "approve", "discard", "confirm", "stale", "wrong"])
        now = dict(pending if pending is not None else good or {})
        try:
            if act == "set":
                part = rng.choice(list(now))
                value = f"v{n}"
                record.change(op("name", display={"ko": value}) if part == "record" else design(f"states.{part}.outfit", value))
                want = True
                if pending is None:
                    pending, number, last = now, last + 1, last + 1
                pending[part] = value
            elif act == "add":
                key = f"st_{rng.randint(0, 9)}"
                want = key not in used
                record.change(add_state(key))
                if pending is None:
                    pending, number, last = now, last + 1, last + 1
                pending[key] = None
                used.add(key)
            elif act == "approve":
                waits = [p for p, v in (pending or {}).items() if good is None or p not in good or good[p] != v]
                chosen = rng.sample(waits, rng.randint(0, len(waits)))
                want = bool(chosen) and (good is not None or "record" in chosen)
                record.approve([named(p) for p in chosen], version=number or 1)
                good = {**(good or {}), **{p: pending[p] for p in chosen}}
                approved_number, parts_of[number] = number, dict(good)
                if pending == good:
                    pending, number = None, None
                else:
                    number, last = last + 1, last + 1
            elif act == "discard":
                want = pending is not None and good is not None
                record.discard(version=number or 1)
                pending, number = None, None
            elif act == "confirm":
                name = rng.choice(list(episodes))
                version = rng.randint(1, last)
                episode, counted = episodes[name]
                want = version in parts_of and version != counted and "st_adult" in parts_of[version]
                episode.confirm(version)
                episodes[name][1] = version
                continue
            elif act == "stale":
                want = False
                record.change(design("shared.eyes", "x"), decisions=record.read - 1)
            else:
                want = False
                rng.choice([lambda: record.approve(["record"], by=OTHER), lambda: record.change(design("shared.eyes", "x"), by=MODEL),
                            lambda: record.discard(owner_id=None), lambda: record.approve(["state_st_zz"]),
                            lambda: record.change(op("role", value="extra"))])()
            assert want, (seed, n, act)
            decisions += 1
        except VersionError:
            assert not want, (seed, n, act)
        # what the module says, read from its documents
        content = record.content()
        held = {"record": content["names"]["display"]["ko"], **{
            s["stateKey"]: (s["appearance"].get("outfit") or {"text": {"ko": None}})["text"]["ko"] for s in content["states"]}}
        assert held == (pending if pending is not None else good), (seed, n, act)
        head = record.head
        assert (head["approvedVersion"], head["pendingVersion"], head["lastVersion"], head["decisions"]) == (
            approved_number, number, last, decisions)
        assert set(head["usedStates"]) == used
        if approved_number:
            content = record.doc(approved_number)["content"]
            assert {"record": content["names"]["display"]["ko"], **{
                s["stateKey"]: (s["appearance"].get("outfit") or {"text": {"ko": None}})["text"]["ko"]
                for s in content["states"]}} == good
            assert set(record.doc(approved_number)["approvals"]) == {named(p) for p in good}
        waits = {p for p, v in (pending or {}).items() if good is None or p not in good or good[p] != v}
        assert set(versions.waiting(record.history)) == {named(p) for p in waits}
        for number_, doc in frozen.items():
            assert record.doc(number_) == doc
        frozen.update({d["version"]: copy.deepcopy(d) for d in record.history["versions"] if d["state"] != "pending"})
        for episode, counted in episodes.values():
            assert (episode.counts() or {}).get("version") == counted


@pytest.mark.parametrize("seed", range(30))
def test_nothing_that_was_said_or_decided_is_ever_lost(seed):
    """Random operations by every writer. Each carries a word of its own, and what must stay is looked for as words in the
    document: story statements, overrides, decided suggestions, reasons. The oracle knows no shape and no validator."""
    rng = random.Random(1000 + seed)
    record = Record()
    must: set[str] = set()  # words that must be in the record
    approved_must: set[str] = set()
    for n in range(70):
        word, by = f"w{n}w", rng.choice(WRITERS)
        where = rng.choice(["shared.eyes", "states.st_adult.outfit", "shared.hairColour"])
        fact = versions.facts_of(record.content()).get(where) or facts.unknown()
        quote = rng.choice(["검은 머리", "갈색 머리"])
        kind = rng.choice(["state", "state", "suggest", "design", "accept", "accept", "reject", "override", "withdraw", "choose",
                           "choose", "approve", "discard", "name"])
        asked = {"state": lambda: state(where, word, quote, rng.choice(["ep1", "ep2", "ep3"])), "suggest": lambda: suggest(where, word),
                 "design": lambda: design(where, word), "accept": lambda: op("accept", where=where, **(
                     {"text": {"ko": word}} if rng.random() < 0.5 else {})), "reject": lambda: op("reject", where=where, reason=word),
                 "override": lambda: op("override", where=where, text={"ko": word}, reason=f"r{word}"),
                 "withdraw": lambda: op("withdraw", where=where, reason=word),
                 "choose": lambda: op("choose", where=where, reason=word, **rng.choice([{}, *[
                     {"text": o["value"]["text"]} for o in fact["others"] if o["kind"] == "disagrees"]])),
                 "name": lambda: op("name", display={"ko": word})}
        request = {} if kind in ("approve", "discard") else asked[kind]()
        try:
            if kind == "approve":
                held = versions.facts_of(record.approved["content"]) if record.head["approvedVersion"] else {}
                record.approve()
                approved_must = set(must)
                now = versions.facts_of(record.approved["content"])  # review 3 V3-D: no approval takes an approved value away
                assert all(facts.value(now[w]) is not None for w, fact in held.items() if facts.value(fact) is not None)
            elif kind == "discard":
                record.discard()
                must = set(approved_must)
            else:
                record.change(request, by=by)
                if kind == "state":
                    must.add(word)
                elif kind in ("accept", "reject"):
                    must.add(fact["text"]["ko"])
                    must |= {word} if kind == "reject" else set()
                elif kind == "override":
                    must |= {word, f"r{word}"}
                elif kind in ("withdraw", "choose"):
                    must.add(word)
        except VersionError:
            continue
        words = json.dumps(record.content(), ensure_ascii=False)
        assert all(f'"{w}"' in words for w in must), (seed, n, kind)
        if record.head["approvedVersion"]:
            words = json.dumps(record.doc(record.head["approvedVersion"])["content"], ensure_ascii=False)
            assert all(f'"{w}"' in words for w in approved_must), (seed, n, kind)
        if word in json.dumps(request, ensure_ascii=False):  # every word that was asked for is in the log
            assert word in json.dumps(record.history["decisions"], ensure_ascii=False)
        for other in versions.facts_of(record.content()).values():
            if other["origin"] == "design":
                assert facts.writer_kind(other["by"]) == "owner"
            if other["origin"] == "source":
                assert facts.writer_kind(other["by"]) in ("owner", "model")
                assert other["evidence"]["quote"] in STORY[0]["text"]
