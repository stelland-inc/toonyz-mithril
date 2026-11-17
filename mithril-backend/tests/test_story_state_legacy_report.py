"""RC4 SA-P4 N2-1a-1: ``story_state.legacy_condition_report`` (Q7-f D7; N2-1a D-J; T-9).

The stored condition facts that need the PD's attention under N2's facet keys: reserved keys in use, legacy heal
proposals that name no condition, permanent or non-injury conditions on the shared legacy ``injury`` facet,
conditions that facet already collapsed, legacy heals that ended several conditions or a permanent one, and conditions
stored both on the legacy facet and under their own key. Pure and read-only: nothing is changed, migrated, re-keyed,
approved or retired; the input is never modified. Offline; no runner (N2-1a-4)."""

from __future__ import annotations

import copy

import pytest

from app.core import story_state as ss

RANK = {"ep1": 1, "ep2": 2}
FIELDS = {"code", "projectId", "entryId", "entityId", "entityKey", "key", "value", "detail", "permanence", "status",
          "reason"}


def fact(project, value, scene, shot=None, key=None, permanence=None, *, entry, subject="C_A", status="approved",
         detail=None, until=None, entity_key=None, timeline=None, attribute="condition"):
    out = {"entryId": entry, "projectId": project, "entityId": subject, "attribute": attribute, "value": value,
           "key": key, "detail": detail, "permanence": permanence, "status": status,
           "validFrom": {"sceneId": scene, "shotId": shot}}
    if until is not None:
        out["validUntil"] = until
    if entity_key:
        out["entityKey"] = entity_key
    if timeline:
        out["timeline"] = timeline
    return out


SERIES = [
    fact("ep1", "blind", "S01", None, "heal:x", "permanent", entry="reserved", subject="C_R"),
    fact("ep2", "healed", "S01", "S01_SH1", ss.UNRESOLVED_HEAL_KEY, entry="sentinel-approved", subject="C_R"),
    fact("ep2", "healed", "S02", "S02_SH1", ss.UNRESOLVED_HEAL_KEY, entry="sentinel-proposed", subject="C_R",
         status="proposed"),
    fact("ep2", "healed", "S03", "S03_SH1", entry="legacy-heal-proposed", subject="C_P", status="proposed"),
    fact("ep1", "blind", "S02", None, None, "permanent", entry="blind", subject="C_A", detail="eyes clouded"),
    fact("ep1", "a scar", "S03", None, entry="scar", subject="C_S"),
    fact("ep1", "injured", "S01", "S01_SH1", entry="arm", subject="C_B", detail="left arm cut"),
    fact("ep1", "injured", "S02", "S02_SH1", entry="leg", subject="C_B", detail="right leg broken"),
    fact("ep2", "healed", "S01", "S01_SH1", entry="legacy-heal", subject="C_B"),
    fact("ep1", "injured", "S01", "S01_SH1", entry="hand-legacy", subject="C_C", detail="burned hand"),
    fact("ep2", "injured", "S01", "S01_SH1", ss.condition_key("burned hand"), entry="hand-keyed", subject="C_C",
         detail="burned hand"),
]


def codes(entries, rank=RANK):
    return {(r["code"], r["entryId"]) for r in ss.legacy_condition_report(entries, rank)}


def test_every_code_on_a_series():
    assert codes(SERIES) == {
        ("RESERVED_KEY_IN_USE", "reserved"),
        ("RESERVED_KEY_IN_USE", "sentinel-approved"),  # an approved unresolved heal is a reserved key in use
        ("LEGACY_UNRESOLVED_HEAL_PROPOSAL", "legacy-heal-proposed"),
        ("LEGACY_PERMANENT_ON_INJURY", "blind"),
        ("LEGACY_NON_INJURY_ON_INJURY", "blind"),
        ("LEGACY_NON_INJURY_ON_INJURY", "scar"),
        ("LEGACY_COLLAPSED", "arm"),  # hidden by "leg" on the shared facet
        ("LEGACY_HEAL_CLEARS_MANY", "legacy-heal"),  # it ended both "arm" and "leg"
        ("LEGACY_KEYED_DUPLICATE", "hand-legacy"),
    }


def test_the_rows_and_their_reasons():
    rows = ss.legacy_condition_report(SERIES, RANK)
    assert all(set(r) == FIELDS for r in rows)
    assert all("automatically" in r["reason"] for r in rows)  # nothing is ever changed on the PD's behalf
    by = {(r["code"], r["entryId"]): r for r in rows}
    blind = by[("LEGACY_PERMANENT_ON_INJURY", "blind")]
    assert (blind["key"], blind["value"], blind["permanence"], blind["status"], blind["entityId"]) == (
        "injury", "blind", "permanent", "approved", "C_A")  # the key as normalize reads it
    assert "'cond:blind'" in blind["reason"]
    assert "leg (ep1)" in by[("LEGACY_COLLAPSED", "arm")]["reason"]
    assert "cannot be reconstructed automatically" in by[("LEGACY_COLLAPSED", "arm")]["reason"]
    assert "arm (ep1), leg (ep1)" in by[("LEGACY_HEAL_CLEARS_MANY", "legacy-heal")]["reason"]
    assert "'cond:burned hand' (hand-keyed)" in by[("LEGACY_KEYED_DUPLICATE", "hand-legacy")]["reason"]
    assert "heal:x" in by[("RESERVED_KEY_IN_USE", "reserved")]["reason"]


def test_rows_are_sorted_by_code_then_place_and_do_not_depend_on_input_order():
    rows = ss.legacy_condition_report(SERIES, RANK)
    order = [ss.LEGACY_REPORT_CODES.index(r["code"]) for r in rows]
    assert order == sorted(order)
    assert ss.legacy_condition_report(list(reversed(SERIES)), RANK) == rows


def test_a_single_healed_injury_needs_no_attention():
    assert codes([fact("ep1", "injured", "S01", None, entry="a", subject="C_B"),
                  fact("ep2", "healed", "S01", None, entry="b", subject="C_B")]) == set()


def test_a_legacy_heal_ending_a_permanent_condition_is_flagged():
    rows = ss.legacy_condition_report([fact("ep1", "blind", "S01", None, None, "permanent", entry="blind"),
                                       fact("ep2", "healed", "S01", None, entry="heal")], RANK)
    assert {(r["code"], r["entryId"]) for r in rows} == {
        ("LEGACY_PERMANENT_ON_INJURY", "blind"), ("LEGACY_NON_INJURY_ON_INJURY", "blind"),
        ("LEGACY_HEAL_CLEARS_MANY", "heal")}
    assert "including a permanent one" in next(r for r in rows if r["code"] == "LEGACY_HEAL_CLEARS_MANY")["reason"]


def test_a_condition_that_ended_before_the_next_one_did_not_collapse():
    ended = fact("ep1", "injured", "S01", None, entry="a", subject="C_B", until={"projectId": "ep1", "sceneId": "S02"})
    assert codes([ended, fact("ep1", "injured", "S03", None, entry="b", subject="C_B")]) == set()
    still = fact("ep1", "injured", "S01", None, entry="a", subject="C_B", until={"projectId": "ep1", "sceneId": "S05"})
    assert codes([still, fact("ep1", "injured", "S03", None, entry="b", subject="C_B")]) == {("LEGACY_COLLAPSED", "a")}


@pytest.mark.parametrize(("until_scene", "next_shot", "collapsed"), [
    ("S03", None, False),  # an end counts from its scene's start
    ("S03", "S03_SH1", False),
    ("S04", None, True),
])
def test_an_end_counts_from_its_scene_start(until_scene, next_shot, collapsed):
    first = fact("ep1", "injured", "S01", None, entry="a", subject="C_B",
                 until={"projectId": "ep1", "sceneId": until_scene})
    second = fact("ep1", "injured", "S03", next_shot, entry="b", subject="C_B")
    assert (("LEGACY_COLLAPSED", "a") in codes([first, second])) is collapsed


def test_a_legacy_heal_empties_the_facet_so_a_later_injury_collapses_nothing():
    assert codes([fact("ep1", "injured", "S01", None, entry="a", subject="C_B"),
                  fact("ep1", "healed", "S02", None, entry="h", subject="C_B"),
                  fact("ep1", "injured", "S03", None, entry="b", subject="C_B")]) == set()


def test_collapse_follows_the_episode_rank_not_scene_names():
    later = fact("ep2", "injured", "S01", None, entry="later", subject="C_B")
    earlier = fact("ep1", "injured", "S05", None, entry="earlier", subject="C_B")
    assert codes([later, earlier]) == {("LEGACY_COLLAPSED", "earlier")}


def test_subjects_are_grouped_by_identity_as_the_resolver_groups_them():
    old = fact("ep1", "injured", "S01", None, entry="old", subject="C_OLD", entity_key="C:x")
    new = fact("ep2", "injured", "S01", None, entry="new", subject="C_NEW", entity_key="C:x")
    assert codes([old, new]) == {("LEGACY_COLLAPSED", "old")}
    rows = ss.legacy_condition_report([old, new], RANK)
    assert (rows[0]["entityId"], rows[0]["entityKey"]) == ("C_OLD", "C:x")
    assert codes([{k: v for k, v in old.items() if k != "entityKey"},
                  {k: v for k, v in new.items() if k != "entityKey"}]) == set()


@pytest.mark.parametrize("change", [{"timeline": "dream"}, {"status": "proposed"}, {"status": "retired"},
                                    {"permanence": "temporary"}, {"validUntil": "yes"}])
def test_what_the_resolver_never_reads_is_not_analysed_for_collapse(change):
    first = fact("ep1", "injured", "S01", None, entry="a", subject="C_B")
    second = {**fact("ep1", "injured", "S02", None, entry="b", subject="C_B"), **change}
    assert ("LEGACY_COLLAPSED", "a") not in codes([first, second])


def test_a_detail_less_injury_says_only_the_generic_key_can_be_derived():
    rows = ss.legacy_condition_report([fact("ep1", "injured", "S01", None, entry="a", subject="C_B"),
                                       fact("ep1", "injured", "S02", None, entry="b", subject="C_B")], RANK)
    assert "only the generic 'cond:injured'" in rows[0]["reason"]


def test_a_keyed_duplicate_needs_the_same_subject_the_same_text_and_approval():
    legacy = fact("ep1", "injured", "S01", None, entry="legacy", subject="C_C", detail="burned hand")
    key = ss.condition_key("burned hand")
    assert codes([legacy, fact("ep2", "injured", "S01", None, key, entry="k", subject="C_OTHER")]) == set()
    assert codes([legacy, fact("ep2", "injured", "S01", None, key, entry="k", subject="C_C", status="proposed")]) == set()
    assert codes([legacy, fact("ep2", "injured", "S01", None, "cond:other", entry="k", subject="C_C")]) == set()
    assert codes([legacy, fact("ep2", "injured", "S01", None, key, entry="k", subject="C_C")]) == {
        ("LEGACY_KEYED_DUPLICATE", "legacy")}


def test_reserved_keys_are_reported_except_for_a_proposed_unresolved_heal():
    assert codes([fact("ep1", "healed", "S01", None, ss.UNRESOLVED_HEAL_KEY, entry="p", status="proposed")]) == set()
    assert codes([fact("ep1", "injured", "S01", None, ss.UNRESOLVED_HEAL_KEY, entry="i", status="proposed")]) == {
        ("RESERVED_KEY_IN_USE", "i")}
    assert codes([fact("ep1", "a raincoat", "S01", None, "heal:x", entry="o", attribute="outfit")]) == set()


def test_the_input_is_never_changed():
    entries = copy.deepcopy(SERIES)
    ss.legacy_condition_report(entries, RANK)
    assert entries == SERIES


@pytest.mark.parametrize(("entries", "rank"), [
    ([{**SERIES[0], "projectId": None}], RANK),
    ([{k: v for k, v in SERIES[0].items() if k != "projectId"}], RANK),
    (SERIES, {"ep1": "1"}),
    (SERIES, ["ep1"]),
])
def test_project_ids_and_a_valid_rank_are_required(entries, rank):
    with pytest.raises(ValueError):
        ss.legacy_condition_report(entries, rank)
