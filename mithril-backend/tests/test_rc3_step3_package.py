"""Step 3 S3-107 (A-19, contract K-3): the package, built from one read of the store, on the in-memory client of the
store's own tests. Every record here is made, changed and approved through the store itself (resolve, change, approve,
with the approver rule's marks), so the package is held to documents exactly as the store writes them. Where a test needs
a document the store would never write (a broken history, a link written around it), it says so.

Acceptance criteria AC-1 to AC-8: ``docs/audit/step3-package-a19-2026-12-01/A-19-S3-107-step-2026-12-01/00-scope.md``.
"""
from __future__ import annotations

import ast
import asyncio
import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core import rc3_step3_approvers as A
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_package as K
from app.core import rc3_step3_records as records
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as V
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_store import READ_ONLY, raw, run
from tests.test_rc3_step3_store_links import REF, a_store, answer, episode, resolve
from tests.test_rc3_step3_store_plan import OWNER, PROJECT, SCRIPT

APP = Path(__file__).resolve().parents[1] / "app"
TEXT = ["하윤이 교복을 입고 학교에 갔다.", "하윤은 비옷을 입었다.", "사람들이 광장에 모였다.", "얼굴이 그림자에 가렸다."]
PARAGRAPHS = [{"id": f"P{i + 1:04d}", "text": t} for i, t in enumerate(TEXT)]
ON = SimpleNamespace(rc3_step3_foundation_enabled=True, rc3_step3_records_enabled=True,
                     rc3_step3_records_projects=frozenset({"p1"}))
FROZEN = "IvPqLgt2BOLTYtxQHMAu"


def settings_of(foundation=True, records_on=True, projects="p1"):
    return Settings(_env_file=None, rc3_step3_foundation_enabled=foundation, rc3_step3_records_enabled=records_on,
                    rc3_step3_records_projects_csv=projects)


def moment(n):
    return {"paragraph": f"P{n:04d}", "fingerprint": facts.paragraph_fingerprint(TEXT[n - 1])}


def scene(scene_id, *actors, refs=()):
    return {"scene_id": scene_id, "source_refs": list(refs), "beats": [{"actor_refs": list(actors), "source_refs": []}]}


class Episode:
    """QA-S1 episode 1's first run, resolved through the store: four records (하윤, 미라, 도겸, the necklace) and their
    links. Changes and approvals go through the store as the server sends them."""

    def __init__(self):
        self.client, self.store = a_store()
        assert resolve(self.store, 1, qa.RUN_1).outcome == S.WRITTEN
        self.ids = episode(self.client).ids
        self.n = 0

    def key(self, script_id):
        return self.ids[script_id]

    def history(self, key):
        return run(self.store.read_record(PROJECT, key)).history

    def submit(self, key, kind, **more):
        self.n += 1
        head = self.history(key)["head"]
        request = {"requestId": f"pkg_{self.n:06d}", "kind": kind, "recordKey": key, "reason": "the test's",
                   "decisions": head["decisions"], **more}
        if kind == "approve":
            request.update(version=head["pendingVersion"], named=V.waiting(self.history(key)))
        result = run(self.store.submit(raw(request), root=PROJECT, by=OWNER,
                                       session_ref=REF if kind == "approve" else None))
        assert result.outcome == S.WRITTEN, (result.code, result.detail)
        return result

    def change(self, script_id, *ops):
        return self.submit(self.key(script_id), "change", ops=list(ops))

    def approve(self, script_id):
        return self.submit(self.key(script_id), "approve")

    def read(self):
        return run(self.store.read_for_package(PROJECT))

    def package(self, script=None, paragraphs=PARAGRAPHS):
        script = script if script is not None else {"scenes": [scene("S1", "C_HAYUN", "C_MIRA", refs=["P0001"])]}
        return K.build(self.read(), episode="p1", script=script, paragraphs=paragraphs)

    def age(self, script_id):
        """The age state a script ID stands for."""
        return next(i["stateKey"] for i in self.link(script_id)["ids"] if i["id"] == script_id)

    def link(self, script_id):
        return P.unwrap(self.client.docs[P.link_path(PROJECT, self.key(script_id))])

    def put_link(self, script_id, **fields):
        """A link edited in place, around the store (its guard holds IDs only, so the episode still reads)."""
        path = P.link_path(PROJECT, self.key(script_id))
        self.client.docs[path] = P.wrap({**P.unwrap(self.client.docs[path]), **fields})


def design(where, ko):
    return {"op": "design", "where": where, "text": {"ko": ko}}


def suggest(where, ko):
    return {"op": "suggest", "where": where, "text": {"ko": ko}}


def add_state(key, modifies, kind="outfit", applies="moments"):
    return {"op": "addState", "stateKey": key, "kind": kind, "label": {"ko": "비옷"}, "ageCategory": None, "modifies": modifies,
            "appearance": {}, "appliesTo": applies, "sheet": None}


def add_rule(key, scope="moments"):
    return {"op": "addRule", "ruleKey": key, "what": "face", "shown": "hidden", "part": None, "scope": scope, "how": None,
            "text": {"ko": "얼굴이 보이지 않는다"}}


@pytest.fixture
def ep():
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"), suggest("shared.eyes", "검은 눈"))
    e.approve("C_HAYUN")
    return e


def reasons(package, key=None):
    return sorted(((m["recordKey"], m["id"], m["stateKey"], m["paragraph"], m["reason"]) for m in package["notApproved"]
                   if key is None or m["recordKey"] == key), key=lambda t: tuple(v or "" for v in t))


# --- AC-1, AC-2: what is in it, and only what is approved and counts ------------------------------------------------


def test_a_package_holds_the_approved_record_its_lookup_its_cast_its_pins_and_what_was_left_out(ep):
    package = ep.package()
    hayun, mira = ep.key("C_HAYUN"), ep.key("C_MIRA")
    # E-04b (CD-66): the A-19 amendment adds ``roles`` and ``kinds`` and bumps the schema to v2.
    assert set(package) == {"schema", "episode", "lookup", "entries", "scenes", "pins", "notApproved", "roles", "kinds",
                            "undecidedRules", "digest"}
    assert package["undecidedRules"] == {}  # E-04b MC-2: 하윤's suggestion is not a visibility rule
    assert (package["schema"], package["episode"]) == ("rc3.step3.package.v2", "p1")
    assert set(package["lookup"]) == {"C_HAYUN", "C_MIRA", "C_DOGYEOM", "I_NECKLACE"}
    age = package["lookup"]["C_HAYUN"]["stateKey"]
    assert package["lookup"]["C_HAYUN"] == {"recordKey": hayun, "stateKey": age, "approved": True}
    assert package["lookup"]["C_MIRA"] == {"recordKey": mira, "stateKey": ep.age("C_MIRA"), "approved": False}
    assert package["lookup"]["I_NECKLACE"]["stateKey"] is None
    entry = package["entries"][hayun]
    history = ep.history(hayun)
    approved = V.approved(history, 1)
    assert list(package["entries"]) == [hayun]
    assert entry == {
        "recordKey": hayun, "kind": "person", "version": 1, "digest": approved["digest"], "parts": approved["parts"],
        "identities": ["unverified"], "display": {"ko": "하윤"}, "facts": {"shared.build": {"ko": "큰 키"}},
        "omitted": ["shared.eyes"],
        "states": {age: {"kind": "age", "label": {"en": "teenage"}, "ageCategory": "teenager", "modifies": None,
                         "appliesTo": "ids", "sheet": None}},
        "visibility": {}}
    assert package["scenes"] == {"S1": {"cited": ["P0001"], "cast": [
        {"recordKey": hayun, "ids": ["C_HAYUN"], "approved": True, "by": "line", "states": [age], "visibility": []},
        {"recordKey": mira, "ids": ["C_MIRA"], "approved": False, "by": "line", "states": [], "visibility": []}]}}
    assert package["pins"] == {"records": {hayun: {"version": 1, "digest": approved["digest"]}}, "sheets": {}, "rooms": None}
    assert reasons(package) == sorted((ep.key(i), None, None, None, K.NOT_APPROVED)
                                      for i in ("C_MIRA", "C_DOGYEOM", "I_NECKLACE"))
    assert package["digest"] == K.digest(package)


def test_a_suggestion_and_a_pending_change_never_reach_a_package(ep):
    ep.change("C_HAYUN", design("shared.hairColour", "은발"), design("shared.build", "작은 키"))
    ep.change("C_MIRA", design("shared.build", "마른 체형"))
    sent = json.dumps(ep.package(), ensure_ascii=False)
    assert "큰 키" in sent  # the approved version 1, while version 2 waits
    for pending_or_suggested in ("검은 눈", "은발", "작은 키", "마른 체형"):
        assert pending_or_suggested not in sent


def test_every_fact_in_an_entry_is_what_counts_and_every_other_fact_is_named_without_its_text(ep):
    ep.change("C_HAYUN", design("shared.outfit", "교복"), suggest("shared.hairStyle", "단발"), add_rule("vis_face", "always"))
    ep.approve("C_HAYUN")
    entry = ep.package()["entries"][ep.key("C_HAYUN")]
    content = V.approved(ep.history(ep.key("C_HAYUN")), entry["version"])["content"]
    every = V.facts_of(content)
    assert entry["facts"] == {w: facts.value(f) for w, f in every.items() if facts.value(f) is not None}
    assert entry["omitted"] == sorted(w for w, f in every.items() if facts.value(f) is None)
    assert set(entry["facts"]) | set(entry["omitted"]) == set(every) and "visibility.vis_face" in entry["facts"]
    assert entry["visibility"] == {"vis_face": {"what": "face", "shown": "hidden", "part": None, "scope": "always", "how": None}}


def test_a_rule_whose_statement_does_not_count_is_not_in_the_entry():
    e = Episode()
    e.n += 1
    key = e.key("C_HAYUN")
    head = e.history(key)["head"]
    rule = {**add_rule("vis_sug", "always")}
    request = {"requestId": "pkg_model_1", "kind": "change", "recordKey": key, "reason": "the test's",
               "decisions": head["decisions"], "ops": [rule]}
    result = run(e.store.submit(raw(request), root=PROJECT, by="model:proposal"))  # a machine proposes: a suggestion
    assert result.outcome == S.WRITTEN, (result.code, result.detail)
    e.approve("C_HAYUN")
    entry = e.package()["entries"][key]
    assert entry["visibility"] == {} and "visibility.vis_sug" in entry["omitted"]
    assert e.package()["scenes"]["S1"]["cast"][0]["visibility"] == []


# --- AC-1: the cast and the states per scene ---------------------------------------------------------------------------


def test_the_cast_is_in_the_order_the_lines_name_it_once_per_record_and_unknown_ids_are_listed(ep):
    script = {"scenes": [
        {"scene_id": "S1", "source_refs": [], "beats": [{"actor_refs": ["C_MIRA"], "source_refs": ["P0002"]},
                                                         {"actor_refs": ["C_HAYUN", "C_MIRA", "C_GHOST"], "source_refs": []}]},
        scene("S2")]}
    package = ep.package(script)
    cast = package["scenes"]["S1"]["cast"]
    assert [(m["recordKey"], m["ids"]) for m in cast] == [
        (ep.key("C_MIRA"), ["C_MIRA"]), (ep.key("C_HAYUN"), ["C_HAYUN"]), (None, ["C_GHOST"])]
    assert cast[2] == {"recordKey": None, "ids": ["C_GHOST"], "approved": False, "by": "line", "states": [], "visibility": []}
    assert package["scenes"]["S1"]["cited"] == ["P0002"] and package["scenes"]["S2"] == {"cited": [], "cast": []}
    assert (None, "C_GHOST", None, None, K.NO_RECORD) in reasons(package)
    assert list(package["scenes"]) == ["S1", "S2"]


def test_a_state_applied_by_moments_applies_only_in_the_scenes_that_cite_its_paragraph(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")), add_rule("vis_shadow"))
    ep.approve("C_HAYUN")
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]}, visibilityMoments={"vis_shadow": [moment(4)]})
    script = {"scenes": [scene("S1", "C_HAYUN", refs=["P0001"]), scene("S2", "C_HAYUN", refs=["P00002"]),
                         scene("S3", "C_HAYUN", refs=["P0004", "P0002"])]}
    package = ep.package(script)
    age = package["lookup"]["C_HAYUN"]["stateKey"]
    member = {s: package["scenes"][s]["cast"][0] for s in ("S1", "S2", "S3")}
    assert member["S1"]["states"] == [age] and member["S1"]["visibility"] == []
    assert member["S2"]["states"] == [age, "st_rain"]  # P00002 is P0002
    assert member["S3"]["states"] == [age, "st_rain"] and member["S3"]["visibility"] == ["vis_shadow"]
    assert package["scenes"]["S3"]["cited"] == ["P0004", "P0002"]


def test_a_state_and_a_rule_of_one_name_apply_each_by_its_own_moments(ep):
    ep.change("C_HAYUN", add_state("rain", ep.age("C_HAYUN")), add_rule("rain"))
    ep.approve("C_HAYUN")
    ep.put_link("C_HAYUN", stateMoments={"rain": [moment(2)]}, visibilityMoments={"rain": [moment(4)]})
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0002"]), scene("S2", "C_HAYUN", refs=["P0004"])]})
    age = ep.age("C_HAYUN")
    s1, s2 = (package["scenes"][s]["cast"][0] for s in ("S1", "S2"))
    assert (s1["states"], s1["visibility"]) == ([age, "rain"], [])
    assert (s2["states"], s2["visibility"]) == ([age], ["rain"])


def test_a_moment_whose_paragraph_changed_or_is_gone_is_not_applied_and_is_named(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")))
    ep.approve("C_HAYUN")
    stale = {"paragraph": "P0002", "fingerprint": facts.paragraph_fingerprint("다른 문단")}
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [stale, moment(3), {**moment(1), "paragraph": "P0009"}]})
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0002", "P0009"]), scene("S2", "C_HAYUN", refs=["P0003"])]})
    hayun = ep.key("C_HAYUN")
    assert "st_rain" not in package["scenes"]["S1"]["cast"][0]["states"]
    assert "st_rain" in package["scenes"]["S2"]["cast"][0]["states"]
    assert reasons(package, hayun) == [(hayun, None, "st_rain", "P0002", K.MOMENT_NOT_FOUND),
                                       (hayun, None, "st_rain", "P0009", K.MOMENT_NOT_FOUND)]


def test_moments_of_a_state_or_rule_that_is_not_approved_are_left_out_and_named(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")), add_rule("vis_shadow"))  # pending: never approved
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]}, visibilityMoments={"vis_shadow": [moment(4)]})
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0002", "P0004"])]})
    hayun = ep.key("C_HAYUN")
    member = package["scenes"]["S1"]["cast"][0]
    assert member["approved"] is True and "st_rain" not in member["states"] and member["visibility"] == []
    assert reasons(package, hayun) == [(hayun, None, "st_rain", None, K.STATE_NOT_APPROVED),
                                       (hayun, None, "vis_shadow", None, K.RULE_NOT_APPROVED)]


def test_an_id_whose_state_is_not_approved_stands_as_not_approved_while_its_record_counts():
    e = Episode()
    e.approve("C_DOGYEOM")
    assert resolve(e.store, 2, qa.RUN_2).outcome == S.WRITTEN
    dogyeom = e.key("C_DOGYEOM")
    assert answer(e.store, 3, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}}).outcome == S.WRITTEN
    e.ids = episode(e.client).ids
    package = e.package({"scenes": [scene("S1", "C_DOGYEOM", "C_TAEO")]})
    taeo_state = package["lookup"]["C_TAEO"]["stateKey"]
    assert package["lookup"]["C_DOGYEOM"]["approved"] is True and package["lookup"]["C_TAEO"] == {
        "recordKey": dogyeom, "stateKey": taeo_state, "approved": False}
    [member] = package["scenes"]["S1"]["cast"]
    assert member["ids"] == ["C_DOGYEOM", "C_TAEO"] and member["states"] == [package["lookup"]["C_DOGYEOM"]["stateKey"]]
    assert (dogyeom, "C_TAEO", taeo_state, None, K.STATE_NOT_APPROVED) in reasons(package)
    assert taeo_state not in package["entries"][dogyeom]["states"]


def test_a_group_appears_where_its_paragraphs_are_cited_and_a_placeholder_that_is_not_approved_nowhere(ep):
    group = records.new_record("group", "grp_crowd", {"ko": "사람들"})
    shadow = records.new_record("placeholder", "chr_shadow", {"ko": "그림자"})
    for record in (group, shadow):
        ep.n += 1
        result = run(ep.store.submit(raw({"requestId": f"pkg_make_{ep.n}", "kind": "create", "recordKey": record["recordKey"],
                                          "reason": "the test's", "content": record}), root=PROJECT, by=SCRIPT))
        assert result.outcome == S.WRITTEN, (result.code, result.detail)
    ep.submit("grp_crowd", "change", ops=[design("look.who", "광장의 사람들")])
    ep.submit("grp_crowd", "approve")
    # Links for them, written around the store (the answer flow that makes them is not what is tested here)
    guard_path = L.guard_path(PROJECT)
    guard = ep.client.docs[guard_path]
    ids = dict(guard["doc"]["ids"])
    for key, script_id, where in (("grp_crowd", "G_CROWD", [moment(3)]), ("chr_shadow", "X_SHADOW", [moment(3)])):
        link = {**records.new_link(key), "appearsIn": where,
                "ids": [{"id": script_id, "stateKey": None if key == "grp_crowd" else "st_x", "from": "step3", "by": OWNER}]}
        ep.client.docs[P.link_path(PROJECT, key)] = P.wrap(link)
        ids[script_id] = key
    ep.client.docs[guard_path] = {**guard, "doc": {**guard["doc"], "ids": ids}}
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0003"]), scene("S2", "C_HAYUN", refs=["P0001"])]})
    s1 = package["scenes"]["S1"]["cast"]
    assert [(m["recordKey"], m["by"], m["approved"]) for m in s1] == [
        (ep.key("C_HAYUN"), "line", True), ("grp_crowd", "appearsIn", True)]
    assert s1[1] == {"recordKey": "grp_crowd", "ids": [], "approved": True, "by": "appearsIn", "states": [], "visibility": []}
    assert [m["recordKey"] for m in package["scenes"]["S2"]["cast"]] == [ep.key("C_HAYUN")]
    assert package["entries"]["grp_crowd"]["facts"] == {"look.who": {"ko": "광장의 사람들"}}
    assert package["lookup"]["G_CROWD"] == {"recordKey": "grp_crowd", "stateKey": None, "approved": True}
    assert "chr_shadow" not in package["entries"] and any(m["recordKey"] == "chr_shadow" for m in package["notApproved"])


def test_a_prop_and_a_state_pin_the_sheet_they_name(ep):
    age = ep.package()["lookup"]["C_HAYUN"]["stateKey"]
    ep.change("C_HAYUN", {"op": "sheet", "stateKey": age, "cardId": "card_hayun"})
    ep.approve("C_HAYUN")
    ep.change("I_NECKLACE", {"op": "sheet", "cardId": "card_necklace"})
    ep.approve("I_NECKLACE")
    ep.change("C_MIRA", {"op": "sheet", "stateKey": ep.link("C_MIRA")["ids"][0]["stateKey"], "cardId": "card_mira"})
    package = ep.package()
    hayun, necklace = ep.key("C_HAYUN"), ep.key("I_NECKLACE")
    assert package["pins"]["sheets"] == {hayun: {age: {"cardId": "card_hayun"}}, necklace: {"record": {"cardId": "card_necklace"}}}
    assert package["entries"][necklace]["sheet"] == {"cardId": "card_necklace"} and "sheet" not in package["entries"][hayun]
    assert package["entries"][hayun]["states"][age]["sheet"] == {"cardId": "card_hayun"}
    assert "card_mira" not in json.dumps(package)  # pending: not approved


# --- AC-2, AC-4: what does not count, fail closed ----------------------------------------------------------------------


def broken_history(e, key):
    path = P.decision_path(PROJECT, key, 1)
    e.client.docs[path] = {**e.client.docs[path], "doc": {**e.client.docs[path]["doc"], "reason": "rewritten"}}


def unmarked(e, key):
    for path, doc in e.client.docs.items():
        if path.startswith(P.record_path(PROJECT, key) + "/decisions/") and doc["doc"]["kind"] == "approve":
            e.client.docs[path] = {**doc, "meta": {k: v for k, v in doc["meta"].items() if k != "identity"}}


def newer_rules(e, key):
    path = P.version_path(PROJECT, key, 1)
    e.client.docs[path] = {**e.client.docs[path], "meta": {**e.client.docs[path]["meta"], "rules": P.RULES + 1}}


def gone(e, key):
    for path in [p for p in e.client.docs if p == P.record_path(PROJECT, key) or p.startswith(P.record_path(PROJECT, key) + "/")]:
        del e.client.docs[path]


def series(e, key):
    e.put_link("C_HAYUN", seriesRecord={"confirmedVersion": 1, "by": OWNER, "at": "2026-11-30T00:00:00Z"})


def misfit(e, key):
    e.put_link("C_HAYUN", stateMoments={"st_unknown": [moment(1)]})


@pytest.mark.parametrize(("damage", "reason"), [
    (newer_rules, K.UNREADABLE), (gone, K.MISSING), (series, K.SERIES), (broken_history, K.HISTORY), (misfit, K.LINK),
    (unmarked, K.NO_MARK)])
def test_an_approved_record_that_cannot_be_trusted_is_left_out_with_its_reason(ep, damage, reason):
    hayun = ep.key("C_HAYUN")
    damage(ep, hayun)
    package = ep.package()
    assert hayun not in package["entries"] and hayun not in package["pins"]["records"]
    assert package["lookup"]["C_HAYUN"]["approved"] is False
    assert reasons(package, hayun) == [(hayun, None, None, None, reason)]
    [member] = [m for m in package["scenes"]["S1"]["cast"] if m["recordKey"] == hayun]
    assert (member["approved"], member["states"], member["visibility"]) == (False, [], [])
    assert "큰 키" not in json.dumps(package, ensure_ascii=False)


def test_the_first_reason_that_holds_is_the_one_named(ep):
    hayun = ep.key("C_HAYUN")
    unmarked(ep, hayun)
    series(ep, hayun)
    broken_history(ep, hayun)
    assert reasons(ep.package(), hayun) == [(hayun, None, None, None, K.SERIES)]


def test_a_version_carrying_a_part_approved_by_an_unmarked_approval_does_not_count(ep):
    hayun = ep.key("C_HAYUN")
    unmarked(ep, hayun)  # version 1's approval loses its mark
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")))
    # version 2 is approved with a mark, and carries version 1's parts, approved without one
    head = ep.history(hayun)["head"]
    named = ["state_st_rain"]
    ep.n += 1
    result = run(ep.store.submit(raw({"requestId": f"pkg_{ep.n:06d}", "kind": "approve", "recordKey": hayun,
                                      "reason": "the test's", "decisions": head["decisions"],
                                      "version": head["pendingVersion"], "named": named}),
                                 root=PROJECT, by=OWNER, session_ref=REF))
    assert result.outcome == S.WRITTEN, (result.code, result.detail)
    assert ep.read().marks[hayun] == {1: None, 2: "unverified"}
    assert reasons(ep.package(), hayun) == [(hayun, None, None, None, K.NO_MARK)]


@pytest.mark.parametrize(("script", "code"), [
    (None, K.SCRIPT), ([], K.SCRIPT), ({}, K.SCRIPT), ({"scenes": {}}, K.SCRIPT), ({"scenes": ["S1"]}, K.SCRIPT),
    ({"scenes": [{"beats": []}]}, K.SCRIPT), ({"scenes": [{"scene_id": ""}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "beats": {}}]}, K.SCRIPT), ({"scenes": [{"scene_id": "S1", "beats": ["b"]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "beats": [{"actor_refs": "C_HAYUN"}]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "beats": [{"actor_refs": [""]}]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "beats": [{"actor_refs": [None]}]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "source_refs": ["P1"]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "source_refs": ["P0000"]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "beats": [{"source_refs": ["p0001"]}]}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1", "source_refs": "P0001"}]}, K.SCRIPT),
    ({"scenes": [{"scene_id": "S1"}, {"scene_id": "S1"}]}, K.SCRIPT),
])
def test_a_script_the_package_cannot_read_is_refused_and_no_package_is_made(ep, script, code):
    with pytest.raises(K.PackageError) as caught:
        K.build(ep.read(), episode="p1", script=script, paragraphs=PARAGRAPHS)
    assert caught.value.code == code


@pytest.mark.parametrize("paragraphs", [
    None, {}, [None], [{"id": "P0001"}], [{"text": "x"}], [{"id": "X1", "text": "x"}], [{"id": "P0001", "text": 1}],
    [{"id": "P0001", "text": "a"}, {"id": "P00001", "text": "b"}]])
def test_paragraphs_the_package_cannot_read_are_refused(ep, paragraphs):
    with pytest.raises(K.PackageError) as caught:
        K.build(ep.read(), episode="p1", script={"scenes": []}, paragraphs=paragraphs)
    assert caught.value.code == K.PARAGRAPHS


@pytest.mark.parametrize("episode_id", ["", "p/1", None, "x" * 129])
def test_an_episode_is_a_project_id(ep, episode_id):
    with pytest.raises(K.PackageError):
        K.build(ep.read(), episode=episode_id, script={"scenes": []}, paragraphs=[])


def test_a_scene_without_beats_or_references_is_a_scene_with_no_cast(ep):
    package = ep.package({"scenes": [{"scene_id": "S9"}]})
    assert package["scenes"] == {"S9": {"cited": [], "cast": []}}


# --- AC-3: determinism -------------------------------------------------------------------------------------------------


def reordered(read):
    flip = lambda d: dict(reversed(list(d.items())))  # noqa: E731
    return S.PackageRead(flip(copy.deepcopy(read.links)), flip(copy.deepcopy(read.histories)), read.unreadable,
                         flip(copy.deepcopy(read.marks)))


def test_the_same_read_script_and_paragraphs_give_the_same_package_byte_for_byte(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")), add_rule("vis_always", "always"))
    ep.approve("C_HAYUN")
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
    script = {"scenes": [scene("S1", "C_MIRA", "C_HAYUN", "C_GHOST", refs=["P0002"]), scene("S0", "C_DOGYEOM")]}
    read = ep.read()
    one = K.build(read, episode="p1", script=script, paragraphs=PARAGRAPHS)
    two = K.build(reordered(read), episode="p1", script=copy.deepcopy(script), paragraphs=list(reversed(PARAGRAPHS)))
    three = K.build(ep.read(), episode="p1", script=script, paragraphs=PARAGRAPHS)
    dump = lambda p: json.dumps(p, sort_keys=True, ensure_ascii=False)  # noqa: E731
    assert dump(one) == dump(two) == dump(three) and one["digest"] == two["digest"] == three["digest"]
    assert list(one["lookup"]) == sorted(one["lookup"]) and list(one["entries"]) == sorted(one["entries"])
    assert one["notApproved"] == sorted(one["notApproved"], key=lambda m: json.dumps(m, sort_keys=True))


def test_the_digest_is_of_everything_else_in_one_fixed_form(ep):
    package = ep.package()
    body = {k: v for k, v in package.items() if k != "digest"}
    import hashlib

    fixed = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert package["digest"] == hashlib.sha256(fixed).hexdigest()
    assert K.digest({**package, "episode": "p2"}) != package["digest"]
    assert K.digest({**package, "digest": "x"}) == package["digest"]


def test_nothing_given_is_changed_and_nothing_handed_out_is_shared(ep):
    read = ep.read()
    script = {"scenes": [scene("S1", "C_HAYUN", refs=["P0001"])]}
    before = copy.deepcopy((read.links, read.histories, read.marks, script, PARAGRAPHS))
    package = K.build(read, episode="p1", script=script, paragraphs=PARAGRAPHS)
    assert (read.links, read.histories, read.marks, script, PARAGRAPHS) == before
    kept = copy.deepcopy(package)
    package["entries"][ep.key("C_HAYUN")]["facts"]["shared.build"]["ko"] = "changed"
    package["scenes"]["S1"]["cast"][0]["ids"].append("x")
    assert K.build(read, episode="p1", script=script, paragraphs=PARAGRAPHS) == kept
    assert read.histories == before[1]


# --- AC-5: no writes ---------------------------------------------------------------------------------------------------


def test_reading_for_the_package_is_one_read_only_transaction_and_changes_no_document(ep, monkeypatch):
    docs = copy.deepcopy(ep.client.docs)
    ep.client.transactions.clear()
    called = []
    for name in ("submit", "submit_links", "_write", "_write_links"):
        if hasattr(ep.store, name):
            monkeypatch.setattr(ep.store, name, lambda *a, _n=name, **k: called.append(_n))
    package = run(K.build_for_episode(ep.store, PROJECT, script={"scenes": [scene("S1", "C_HAYUN")]}, paragraphs=PARAGRAPHS,
                                      settings=ON))
    assert package["entries"] and called == []
    assert ep.client.transactions == [READ_ONLY] and ep.client.docs == docs


def test_the_package_module_reads_no_client_writes_nothing_and_has_no_clock():
    source = (APP / "core" / "rc3_step3_package.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}
    # CD-103 second fix pass (FP-Low-1): ``unicodedata``, to read an actor ID as a link holds it (NFC)
    assert imported == {"__future__.annotations", "asyncio", "copy", "hashlib", "json", "typing.Any", "app.core.rc3_step3_access",
                        "app.core.rc3_step3_facts", "app.core.rc3_step3_records", "app.core.rc3_step3_versions",
                        # G2 (2026-12-19): the pins' pure ``sheet_of``, the card a version is drawn on
                        "app.core.rc4_picture_pins", "app.config.get_settings", "unicodedata"}
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree)
              if isinstance(n, ast.Call)}
    assert not called & {"create", "update", "delete", "batch", "commit", "submit", "submit_links", "transaction",
                         "document", "collection", "get_db", "AsyncClient", "Client", "now", "utcnow", "time", "today",
                         "getenv", "open", "urlopen", "post", "generate_content", "random"}
    assert called & {"read_for_package"} == {"read_for_package"}
    # no private part of another module is read
    private = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
               and n.value.id in ("facts", "records", "versions") and n.attr.startswith("_")}
    assert private == set()


# --- AC-6: the switch --------------------------------------------------------------------------------------------------


class Spy:
    def __init__(self, store=None):
        self.calls, self.store = [], store

    async def read_for_package(self, root):
        self.calls.append(root)
        return await self.store.read_for_package(root)


@pytest.mark.parametrize(("foundation", "records_on"), [(False, False), (False, True), (True, False)])
def test_with_the_switch_off_nothing_is_read_and_no_package_is_made(ep, foundation, records_on):
    spy = Spy(ep.store)
    settings = settings_of(foundation, records_on)
    for call in (K.build_for_episode(spy, PROJECT, script={"scenes": []}, paragraphs=[], settings=settings),
                 K.records_changed_since(spy, PROJECT, ep.package(), script={"scenes": []}, paragraphs=[],
                                         settings=settings)):
        with pytest.raises(K.PackageError) as caught:
            run(call)
        assert caught.value.code == K.OFF
    assert spy.calls == []


def test_with_the_switch_on_the_package_is_read_once_from_the_root_it_is_given(ep):
    spy = Spy(ep.store)
    settings = settings_of()
    package = run(K.build_for_episode(spy, PROJECT, script={"scenes": [scene("S1", "C_HAYUN", "C_MIRA", refs=["P0001"])]},
                                      paragraphs=PARAGRAPHS, settings=settings))
    assert spy.calls == [PROJECT] and package == ep.package()


def test_by_default_the_servers_switch_is_read_and_is_off(ep, monkeypatch):
    import app.config as config

    spy = Spy(ep.store)
    monkeypatch.setattr(config, "get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(K.PackageError):
        run(K.build_for_episode(spy, PROJECT, script={"scenes": []}, paragraphs=[]))
    monkeypatch.setattr(config, "get_settings", lambda: settings_of(projects=""))  # on, but no project opted in
    with pytest.raises(K.PackageError) as caught:
        run(K.build_for_episode(spy, PROJECT, script={"scenes": []}, paragraphs=[]))
    assert caught.value.code == K.NOT_OPTED_IN and spy.calls == []
    monkeypatch.setattr(config, "get_settings", lambda: settings_of())
    assert run(K.build_for_episode(spy, PROJECT, script={"scenes": []}, paragraphs=[]))["schema"] == K.SCHEMA
    assert spy.calls == [PROJECT]
    assert Settings.model_fields["rc3_step3_records_enabled"].default is False


@pytest.mark.parametrize(("root", "projects"), [
    (PROJECT, ""), (PROJECT, "p2"), (PROJECT, " p11 , p "), (f"projects/{FROZEN}", FROZEN), (f"projects/{FROZEN}", f"p1,{FROZEN}"),
    ("series/s1", "s1"), ("projects/p1/x", "p1/x"), ("projects/p1/x", "p1"), ("projects/", "p1"), ("p1", "p1"),
    (None, "p1")])
def test_a_project_that_is_not_opted_in_or_is_the_frozen_one_is_never_read(ep, root, projects):
    spy = Spy(ep.store)
    for call in (K.build_for_episode(spy, root, script={"scenes": []}, paragraphs=[], settings=settings_of(projects=projects)),
                 K.records_changed_since(spy, root, ep.package(), script={"scenes": []}, paragraphs=[],
                                         settings=settings_of(projects=projects))):
        with pytest.raises(K.PackageError) as caught:
            run(call)
        assert caught.value.code == K.NOT_OPTED_IN
    assert spy.calls == []


def test_a_project_opted_out_after_its_records_were_approved_is_no_longer_read(ep):
    spy = Spy(ep.store)
    script = {"scenes": [scene("S1", "C_HAYUN")]}
    earlier = run(K.build_for_episode(spy, PROJECT, script=script, paragraphs=PARAGRAPHS, settings=settings_of()))
    assert earlier["entries"] and spy.calls == [PROJECT]
    with pytest.raises(K.PackageError) as caught:
        run(K.records_changed_since(spy, PROJECT, earlier, script=script, paragraphs=PARAGRAPHS,
                                    settings=settings_of(projects="p2")))
    assert caught.value.code == K.NOT_OPTED_IN and spy.calls == [PROJECT]


GATE_CASES = [(f, r, projects, pid) for f in (False, True) for r in (False, True)
              for projects in ("", "p1", "p2", f"p1,{FROZEN}", FROZEN) for pid in ("p1", FROZEN, "p2")]


@pytest.mark.parametrize(("foundation", "records_on", "projects", "project_id"), GATE_CASES)
def test_the_package_reads_exactly_when_the_record_routes_would(ep, monkeypatch, foundation, records_on, projects,
                                                               project_id):
    """The full gate before any read: the switch and Question C, the routes' ``enabled() and opted_in()`` (H1)."""
    import app.config as config
    from app.api.routes import rc3_step3_records as routes

    settings = settings_of(foundation, records_on, projects)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    routes_would = routes.enabled() and routes.opted_in(project_id)
    spy = Spy(ep.store)
    try:
        run(K.build_for_episode(spy, f"projects/{project_id}", script={"scenes": []}, paragraphs=[], settings=settings))
        read = True
    except K.PackageError as err:
        assert err.code == (K.OFF if not (foundation and records_on) else K.NOT_OPTED_IN)
        read = False
    except P.PlanError:  # the gate let it through and the store refused the project (not in the test's documents)
        read = True
    assert read is routes_would and spy.calls == ([f"projects/{project_id}"] if routes_would else [])


def test_the_routes_and_the_package_share_one_rule():
    from app.api.routes import rc3_step3_records as routes
    from app.core import rc3_step3_access as access

    assert routes.FROZEN_PROJECTS is access.FROZEN_PROJECTS == frozenset({FROZEN})
    source = (APP / "api" / "routes" / "rc3_step3_records.py").read_text(encoding="utf-8")
    package = (APP / "core" / "rc3_step3_package.py").read_text(encoding="utf-8")
    for text in (source, package):
        assert "rc3_step3_records_projects" not in text and "FROZEN_PROJECTS = frozenset" not in text
    assert "access.enabled(" in package and "access.opted_in(" in package


def test_only_the_direction_handler_calls_the_package():
    named = re.compile(r"rc3_step3_package(?![A-Za-z0-9_])")
    users = {p.relative_to(APP).as_posix() for p in APP.rglob("*.py") if p.name != "rc3_step3_package.py"
             and named.search(p.read_text(encoding="utf-8"))}
    # E-03 (S3-107): the call site at direction time, through the entry point only (A19-D7, RR1-I1, RR1-I2; pinned by
    # tests/test_rc3_direction_step3_package.py). C-07 (S3-407A), the render pins, through build_for_episode only and
    # with no settings argument (tests/test_rc4_render_c07_pins.py). S3-207 (G-03), the cast side by side: the K-2 page
    # route ``/rc3-step3-records/cast``, through build_for_episode only, with no settings argument, after the route's own
    # switch, opt-in and person checks (tests/test_rc3_step3_cast_route.py). E-04b (S3-110), the readiness gate before
    # Direction: ``services/rc3_step3_gate.py`` through build_for_episode only, no settings argument, after the submit
    # route's person check; and the gate's pure module ``core/rc3_step3_gate.py``, which reads a built package's
    # ``roles`` / ``kinds`` through ``role_of`` / ``kind_of`` and calls no builder (tests/test_rc3_step3_gate_package.py).
    # CD-103 fix pass (CD103R-Medium-1): the Voice Bible's script drafts, through build_for_episode only, no settings
    # argument, after the shared switch and opt-in rule, with the run's script and no paragraphs, to read which script IDs
    # one record holds (its ``lookup``) and never draft a second voice for a known person.
    # G1a (2026-12-19): the people-only check's pure module reads a built package's ``roles`` / ``kinds`` as E-04b's does,
    # and the codes of a closed gate; it calls no builder.
    # Any other caller is a change this pin makes a reviewer see.
    assert users == {"workers/handlers/rc3_direction_generation.py", "services/rc4_render_pins.py",
                     "api/routes/rc3_step3_records.py", "services/rc3_step3_gate.py", "core/rc3_step3_gate.py",
                     "workers/handlers/rc3_voices.py", "core/rc4_cast_gate.py"}


# --- AC-7: a later change ----------------------------------------------------------------------------------------------


def test_a_later_change_never_changes_a_package_and_names_the_records_that_changed(ep):
    earlier = ep.package()
    kept = copy.deepcopy(earlier)
    assert K.changed_records(earlier, ep.package()) == []
    ep.change("C_HAYUN", design("shared.build", "작은 키"))  # pending only: nothing approved changed
    assert K.changed_records(earlier, ep.package()) == []
    ep.approve("C_HAYUN")
    ep.approve("C_MIRA")
    newer = ep.package()
    assert earlier == kept
    assert K.changed_records(earlier, newer) == sorted([ep.key("C_HAYUN"), ep.key("C_MIRA")])
    assert newer["digest"] != earlier["digest"]


def test_a_record_that_stops_counting_or_whose_link_changed_is_named(ep):
    earlier = ep.package()
    ep.put_link("C_MIRA", ids=[{**ep.link("C_MIRA")["ids"][0], "id": "C_MIRA_RENAMED"}])
    guard = ep.client.docs[L.guard_path(PROJECT)]
    ids = {("C_MIRA_RENAMED" if k == "C_MIRA" else k): v for k, v in guard["doc"]["ids"].items()}
    ep.client.docs[L.guard_path(PROJECT)] = {**guard, "doc": {**guard["doc"], "ids": ids}}
    unmarked(ep, ep.key("C_HAYUN"))
    assert K.changed_records(earlier, ep.package()) == sorted([ep.key("C_HAYUN"), ep.key("C_MIRA")])


def test_records_changed_since_reads_once_and_compares_with_a_package_built_now(ep):
    script = {"scenes": [scene("S1", "C_HAYUN", "C_MIRA", refs=["P0001"])]}
    earlier = run(K.build_for_episode(ep.store, PROJECT, script=script, paragraphs=PARAGRAPHS, settings=ON))
    assert run(K.records_changed_since(ep.store, PROJECT, earlier, script=script, paragraphs=PARAGRAPHS, settings=ON)) == []
    ep.approve("C_MIRA")
    assert run(K.records_changed_since(ep.store, PROJECT, earlier, script=script, paragraphs=PARAGRAPHS,
                                       settings=ON)) == [ep.key("C_MIRA")]


# --- AC-8: the store's read and its scope ------------------------------------------------------------------------------


@pytest.mark.parametrize(("root", "docs", "code"), [
    ("series/s1", {"projects/p1": {}}, "SERIES_GATE_CLOSED"), (PROJECT, {}, "NO_PROJECT")])
def test_the_read_is_refused_for_a_scope_it_may_not_read(root, docs, code):
    client, store = a_store(docs)
    with pytest.raises(P.PlanError) as caught:
        run(store.read_for_package(root))
    assert caught.value.code == code


def test_the_read_holds_every_link_each_history_and_each_approvals_mark(ep):
    read = ep.read()
    assert set(read.links) == set(read.histories) == set(read.marks) == set(ep.ids.values())
    assert read.unreadable == frozenset()
    hayun = ep.key("C_HAYUN")
    assert read.histories[hayun] == ep.history(hayun) and read.links[hayun] == ep.link("C_HAYUN")
    assert read.marks[hayun] == {1: "unverified"} and read.marks[ep.key("C_MIRA")] == {}


def test_the_read_names_what_it_cannot_read_and_hands_out_nothing_it_shares(ep):
    newer_rules(ep, ep.key("C_MIRA"))
    gone(ep, ep.key("C_DOGYEOM"))
    read = ep.read()
    assert read.unreadable == frozenset({ep.key("C_MIRA")}) and ep.key("C_MIRA") not in read.histories
    assert ep.key("C_MIRA") not in read.marks  # what cannot be read is not read further
    assert read.histories[ep.key("C_DOGYEOM")] is None and read.marks[ep.key("C_DOGYEOM")] == {}
    episode_read = run(ep.store._read_episode(PROJECT, None))
    package_read = S.package_read_of(episode_read)
    package_read.links[ep.key("C_HAYUN")]["ids"].clear()
    package_read.histories[ep.key("C_HAYUN")]["head"]["recordKey"] = "x"
    assert episode_read.episode.links[ep.key("C_HAYUN")]["ids"]
    assert P.history_of(episode_read.records[ep.key("C_HAYUN")])["head"]["recordKey"] == ep.key("C_HAYUN")


def marked(meta):
    return {"decisions": [{"doc": {"kind": "create", "version": 1}, "meta": {"rules": 1, "identity": "anything"}},
                          {"doc": {"kind": "approve", "version": 1}, "meta": meta},
                          {"doc": {"kind": "discard", "version": 2}, "meta": {"rules": 1, "identity": "unverified"}}]}


@pytest.mark.parametrize(("meta", "mark"), [
    ({"rules": 1, "identity": A.IDENTITY, "session": REF}, A.IDENTITY), ({"rules": 1, "session": REF}, None),
    ({"rules": 1, "identity": None}, None)])
def test_the_mark_of_an_approval_is_the_approver_rules_own_or_none(meta, mark):
    assert S.approval_marks(marked(meta)) == {1: mark}


@pytest.mark.parametrize("identity", ["verified", "", "Unverified", "unverified ", 7, True, ["unverified"], {}])
def test_a_mark_the_approver_rule_never_writes_is_refused(identity):
    with pytest.raises(P.PlanError) as caught:
        S.approval_marks(marked({"rules": 1, "identity": identity}))
    assert caught.value.code == "STORED"


def test_the_read_runs_off_the_event_loop(ep, monkeypatch):
    seen = []
    real = S.off_the_loop

    async def spy(threads, call, what):
        seen.append(what)
        return await real(threads, call, what)

    monkeypatch.setattr(S, "off_the_loop", spy)
    ep.read()
    assert seen == [f"{PROJECT}: package read"]


def test_building_through_the_store_runs_off_the_event_loop(ep, monkeypatch):
    seen = []
    real = asyncio.to_thread

    async def spy(call, *args, **kwargs):
        seen.append(call)
        return await real(call, *args, **kwargs)

    monkeypatch.setattr(K.asyncio, "to_thread", spy)
    run(K.build_for_episode(ep.store, PROJECT, script={"scenes": []}, paragraphs=[], settings=ON))
    assert seen == [K.build]


# --- the words of the contract, and what the mutation campaign asked for ----------------------------------------------


def test_the_reasons_and_codes_are_the_contracts_words():
    assert (K.UNREADABLE, K.MISSING, K.SERIES, K.HISTORY, K.LINK, K.NOT_APPROVED, K.NO_MARK) == (
        "UNREADABLE", "MISSING", "SERIES", "HISTORY", "LINK", "NOT_APPROVED", "NO_MARK")
    assert (K.STATE_NOT_APPROVED, K.RULE_NOT_APPROVED, K.MOMENT_NOT_FOUND, K.NO_RECORD) == (
        "STATE_NOT_APPROVED", "RULE_NOT_APPROVED", "MOMENT_NOT_FOUND", "NO_RECORD")
    assert (K.OFF, K.NOT_OPTED_IN, K.SCRIPT, K.PARAGRAPHS) == ("OFF", "NOT_OPTED_IN", "SCRIPT", "PARAGRAPHS")


@pytest.mark.parametrize(("script", "named"), [
    ({"scenes": [{"scene_id": "S1", "source_refs": "P0001"}]}, "source_refs"),
    ({"scenes": [{"scene_id": "S1", "beats": [{"source_refs": [1]}]}]}, "source_refs"),
    ({"scenes": [{"scene_id": "S1", "beats": [{"actor_refs": [1]}]}]}, "actor_refs")])
def test_a_refusal_says_its_code_and_what_is_wrong(script, named):
    with pytest.raises(K.PackageError) as caught:
        K.scenes_of(script)
    assert str(caught.value) == f"SCRIPT: {named} is a list of IDs" and caught.value.args == (str(caught.value),)


def test_a_scene_cites_each_paragraph_once_by_its_number():
    script = {"scenes": [{"scene_id": "S1", "source_refs": ["P12345", "P0002"],
                          "beats": [{"actor_refs": ["A", "B", "A"], "source_refs": ["P00002", "P012345", "P0003"]}]}]}
    assert K.scenes_of(script) == [("S1", ["A", "B"], [12345, 2, 3])]


def test_a_prop_named_by_a_line_has_no_state_in_the_scene(ep):
    ep.approve("I_NECKLACE")
    [hayun, necklace] = ep.package({"scenes": [scene("S1", "C_HAYUN", "I_NECKLACE")]})["scenes"]["S1"]["cast"]
    assert necklace == {"recordKey": ep.key("I_NECKLACE"), "ids": ["I_NECKLACE"], "approved": True, "by": "line",
                        "states": [], "visibility": []}


def test_rules_not_tied_to_paragraphs_apply_in_every_scene_the_person_is_in(ep):
    ep.change("C_HAYUN", add_rule("vis_always", "always"), add_rule("vis_reveal", "until_reveal"), add_rule("vis_m"))
    ep.approve("C_HAYUN")
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0001"]), scene("S2", "C_HAYUN"), scene("S3", "C_MIRA")]})
    assert [m["visibility"] for m in package["scenes"]["S1"]["cast"]] == [["vis_always", "vis_reveal"]]
    assert [m["visibility"] for m in package["scenes"]["S2"]["cast"]] == [["vis_always", "vis_reveal"]]
    assert [m["visibility"] for m in package["scenes"]["S3"]["cast"]] == [[]]


def test_moments_of_a_rule_approved_as_always_and_now_pending_as_moments_are_not_approved(ep):
    ep.change("C_HAYUN", add_rule("vis_x", "always"))
    ep.approve("C_HAYUN")
    ep.change("C_HAYUN", {"op": "ruleIs", "ruleKey": "vis_x", "scope": "moments"})
    ep.put_link("C_HAYUN", visibilityMoments={"vis_x": [moment(4)]})
    package = ep.package({"scenes": [scene("S1", "C_HAYUN", refs=["P0004"])]})
    hayun = ep.key("C_HAYUN")
    assert package["entries"][hayun]["visibility"]["vis_x"]["scope"] == "always"
    assert reasons(package, hayun) == [(hayun, None, "vis_x", None, K.RULE_NOT_APPROVED)]


def test_the_approval_of_the_approved_version_itself_needs_its_mark(ep):
    ep.change("C_HAYUN", design("shared.build", "작은 키"))
    ep.approve("C_HAYUN")
    hayun = ep.key("C_HAYUN")
    path = P.decision_path(PROJECT, hayun, ep.history(hayun)["head"]["decisions"])  # version 2's approval, the last entry
    assert ep.client.docs[path]["doc"]["kind"] == "approve"
    ep.client.docs[path] = {**ep.client.docs[path], "meta": {"rules": P.RULES}}
    assert ep.read().marks[hayun] == {1: "unverified", 2: None}
    assert reasons(ep.package(), hayun) == [(hayun, None, None, None, K.NO_MARK)]


def test_an_approval_with_a_mark_the_rule_never_writes_makes_its_record_unreadable(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")))
    ep.approve("C_HAYUN")  # version 2 carries version 1's parts and its own
    hayun = ep.key("C_HAYUN")
    assert ep.package()["entries"][hayun]["identities"] == [A.IDENTITY]
    path = P.decision_path(PROJECT, hayun, ep.history(hayun)["head"]["decisions"])
    ep.client.docs[path] = {**ep.client.docs[path], "meta": {**ep.client.docs[path]["meta"], "identity": "verified"}}
    read = ep.read()
    assert hayun in read.unreadable and hayun not in read.histories and hayun not in read.marks
    assert reasons(ep.package(), hayun) == [(hayun, None, None, None, K.UNREADABLE)]


def test_a_member_made_in_step3_appears_where_its_paragraphs_are_cited(ep):
    age = ep.age("C_HAYUN")
    ep.put_link("C_HAYUN", ids=[*ep.link("C_HAYUN")["ids"], {"id": "X_HAYUN_BACK", "stateKey": age, "from": "step3",
                                                                "by": OWNER}], appearsIn=[moment(3)])
    guard = ep.client.docs[L.guard_path(PROJECT)]
    ep.client.docs[L.guard_path(PROJECT)] = {**guard, "doc": {**guard["doc"], "ids": {
        **guard["doc"]["ids"], "X_HAYUN_BACK": ep.key("C_HAYUN")}}}
    package = ep.package({"scenes": [scene("S1", "C_MIRA", refs=["P0003"]), scene("S2", "C_MIRA", refs=["P0001"])]})
    assert [(m["recordKey"], m["by"]) for m in package["scenes"]["S1"]["cast"]] == [
        (ep.key("C_MIRA"), "line"), (ep.key("C_HAYUN"), "appearsIn")]
    assert [m["recordKey"] for m in package["scenes"]["S2"]["cast"]] == [ep.key("C_MIRA")]


def test_records_changed_since_reads_the_servers_switch_by_default(ep, monkeypatch):
    import app.config as config

    spy = Spy(ep.store)
    monkeypatch.setattr(config, "get_settings", lambda: Settings(_env_file=None))
    with pytest.raises(K.PackageError) as caught:
        run(K.records_changed_since(spy, PROJECT, ep.package(), script={"scenes": []}, paragraphs=[]))
    assert caught.value.code == K.OFF and spy.calls == []


def test_what_the_store_hands_the_package_cannot_be_changed_in_place(ep):
    import dataclasses

    read = ep.read()
    with pytest.raises(dataclasses.FrozenInstanceError):
        read.links = {}


# --- review M1: a changed moment is a changed record ------------------------------------------------------------------


def moments_ep(ep):
    ep.change("C_HAYUN", add_state("st_rain", ep.age("C_HAYUN")), add_rule("vis_shadow"))
    ep.approve("C_HAYUN")
    return {"scenes": [scene("S1", "C_HAYUN", refs=["P0002"]), scene("S2", "C_HAYUN", refs=["P0004"])]}


@pytest.mark.parametrize(("before", "after"), [
    ({}, {"stateMoments": {"st_rain": [moment(2)]}}),                                     # a state moment added
    ({"stateMoments": {"st_rain": [moment(2)]}}, {}),                                     # removed
    ({}, {"visibilityMoments": {"vis_shadow": [moment(4)]}}),                             # a rule moment added
    ({"visibilityMoments": {"vis_shadow": [moment(4)]}}, {}),                             # removed
    ({"stateMoments": {"st_rain": [moment(2)]}}, {"stateMoments": {"st_rain": [moment(4)]}}),  # moved to another scene
])
def test_a_changed_moment_names_its_record(ep, before, after):
    script = moments_ep(ep)
    empty = {"stateMoments": {}, "visibilityMoments": {}}
    ep.put_link("C_HAYUN", **{**empty, **before})
    earlier = ep.package(script)
    ep.put_link("C_HAYUN", **{**empty, **after})
    newer = ep.package(script)
    assert newer["digest"] != earlier["digest"]
    assert K.changed_records(earlier, newer) == [ep.key("C_HAYUN")]
    assert K.changed_records(newer, newer) == [] and K.changed_records(earlier, earlier) == []


def test_a_moment_on_a_paragraph_no_scene_cites_changes_nothing(ep):
    script = moments_ep(ep)
    earlier = ep.package(script)
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(3)]})
    newer = ep.package(script)
    assert newer["digest"] == earlier["digest"] and K.changed_records(earlier, newer) == []


def test_an_appears_in_change_names_its_record(ep):
    age = ep.age("C_HAYUN")
    ep.put_link("C_HAYUN", ids=[*ep.link("C_HAYUN")["ids"], {"id": "X_HAYUN_BACK", "stateKey": age, "from": "step3",
                                                                "by": OWNER}])
    guard = ep.client.docs[L.guard_path(PROJECT)]
    ep.client.docs[L.guard_path(PROJECT)] = {**guard, "doc": {**guard["doc"], "ids": {
        **guard["doc"]["ids"], "X_HAYUN_BACK": ep.key("C_HAYUN")}}}
    script = {"scenes": [scene("S1", "C_MIRA", refs=["P0003"])]}
    earlier = ep.package(script)
    ep.put_link("C_HAYUN", appearsIn=[moment(3)])
    newer = ep.package(script)
    assert K.changed_records(earlier, newer) == [ep.key("C_HAYUN")]
