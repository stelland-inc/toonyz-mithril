"""RC4 SA-P4 N2-1a-3a: ``rc3_ledger.heal_candidates``, ``heal_target_decision`` and ``heal_target_identity`` (D-N3 D-F,
D-N3-6, D-N3-11; D-3a-3, D-3a-6, D-3a-7).

A heal ends exactly one active condition facet, chosen explicitly: every active facet is a candidate (from
``story_state.active_condition_facets``, the one resolver), a permanent one visible but ineligible for a staging heal,
``suggested`` only when exactly one is eligible and never selected. A chosen key that the resolver shows was set and
has since been healed or ended is inactive (409); one it never shows (retired, proposed, later, other subject) is unknown
(422). The target's identity is (key, entryId, projectId). Pure and offline."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_ledger
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused

CURRENT = "ep2"
EARLIER = {"ep1": 1}  # the earlier episodes only (ranks_from_nearest)
SERIES = {"ep1": 1, "ep2": 2, "ep3": 3}  # a whole series' order


def fact(project, value, scene, shot=None, key=None, permanence=None, *, entry=None, status="approved",
         subject="C_HOST", detail=None, until=None, entity_key=None, timeline=None):
    out = {"entryId": entry or f"{project}-{scene}-{shot}-{key}-{value}", "projectId": project, "entityId": subject,
           "attribute": "condition", "value": value, "key": key, "detail": detail, "permanence": permanence,
           "status": status, "validFrom": {"sceneId": scene, "shotId": shot}}
    if until is not None:
        out["validUntil"] = until
    if entity_key:
        out["entityKey"] = entity_key
    if timeline:
        out["timeline"] = timeline
    if project is None:
        del out["projectId"]
    return out


ARM = fact("ep1", "injured", "S01", "S01_SH1", "cond:left arm cut", detail="left arm cut", entry="arm")
LEG = fact("ep1", "injured", "S02", "S02_SH1", "cond:right leg broken", detail="right leg broken", entry="leg")
BLIND = fact("ep1", "blind", "S03", None, "vision", "permanent", entry="blind")
LEGACY = fact(None, "injured", "S04", "S04_SH1", entry="legacy")  # this episode's, keyless: the legacy facet
HEAL = {"entryId": "heal", "entityId": "C_HOST", "attribute": "condition", "key": ss.UNRESOLVED_HEAL_KEY,
        "value": "healed", "status": "proposed", "cause": {"verb": "heal"},
        "validFrom": {"sceneId": "S07", "shotId": "S07_SH3"}}


def listing(entries, heal=HEAL, rank=EARLIER, staging=True):
    return rc3_ledger.heal_candidates(entries, rank, CURRENT, heal, staging=staging)


def decide(entries, key, heal=HEAL, rank=EARLIER, staging=True):
    return rc3_ledger.heal_target_decision(entries, rank, CURRENT, heal, key, staging=staging)


def refusal(entries, key, **kwargs):
    with pytest.raises(LedgerFactRefused) as info:
        decide(entries, key, **kwargs)
    return info.value


def keys(out):
    return [(c["key"], c["eligible"], c["reason"]) for c in out["candidates"]]


# --- candidates and the suggestion (D-N3-11, D-3a-7) ---------------------------------------------------------------------


def test_one_active_condition_is_a_candidate_with_its_full_identity_and_the_suggestion():
    out = listing([ARM])
    assert out == {"suggested": "cond:left arm cut", "candidates": [{
        "key": "cond:left arm cut", "entryId": "arm", "projectId": "ep1", "entityId": "C_HOST", "value": "injured",
        "detail": "left arm cut", "permanence": "lasting", "kind": "physical",
        "validFrom": {"sceneId": "S01", "shotId": "S01_SH1"}, "legacy": False, "conditionText": "left arm cut",
        "eligible": True, "reason": None}]}


def test_several_eligible_conditions_get_no_suggestion():
    out = listing([ARM, LEG, LEGACY])
    assert keys(out) == [("cond:left arm cut", True, None), ("cond:right leg broken", True, None),
                         ("injury", True, None)]
    assert out["suggested"] is None
    assert [c["conditionText"] for c in out["candidates"]] == ["left arm cut", "right leg broken", "injured"]


def test_a_permanent_condition_stays_visible_but_a_staging_heal_cannot_take_it():
    assert listing([BLIND]) == {"suggested": None, "candidates": [
        {**listing([BLIND], staging=False)["candidates"][0], "eligible": False, "reason": "permanent"}]}
    out = listing([ARM, BLIND])
    assert keys(out) == [("cond:left arm cut", True, None), ("vision", False, "permanent")]
    assert out["suggested"] == "cond:left arm cut"  # the one eligible candidate


def test_an_owners_heal_may_take_a_permanent_condition():
    assert keys(listing([BLIND], staging=False)) == [("vision", True, None)]
    assert listing([BLIND], staging=False)["suggested"] == "vision"
    assert listing([ARM, BLIND], staging=False)["suggested"] is None  # two eligible: no suggestion


def test_no_condition_means_no_candidate():
    assert listing([]) == {"candidates": [], "suggested": None}


# --- choosing the target -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [None, "", "   ", ss.UNRESOLVED_HEAL_KEY])
def test_a_heal_without_a_chosen_target_is_refused_with_the_candidates(key):
    error = refusal([ARM], key)  # one eligible candidate: suggested, never chosen
    assert (error.code, error.status) == ("heal_target_required", 422)
    assert error.detail["suggested"] == "cond:left arm cut"
    assert [c["key"] for c in error.detail["candidates"]] == ["cond:left arm cut"]


@pytest.mark.parametrize(("key", "code"), [("heal:other", "reserved_key"), ("Vision", "noncanonical_key"),
                                           ("cond:Left", "noncanonical_key"), ("a:b", "noncanonical_key")])
def test_a_key_no_facet_can_have_is_refused(key, code):
    error = refusal([ARM], key)
    assert (error.code, error.status, error.detail["suggested"]) == (code, 422, "cond:left arm cut")


@pytest.mark.parametrize(("entries", "key", "entry"), [
    ([ARM, LEG, BLIND, LEGACY], "cond:right leg broken", "leg"),
    ([ARM, LEG, BLIND, LEGACY], "injury", "legacy"),  # the legacy facet, chosen explicitly
    ([ARM, LEG, BLIND, LEGACY], "cond:left arm cut", "arm"),
])
def test_a_chosen_active_condition_is_the_target(entries, key, entry):
    out = decide(entries, key)
    assert (out["target"]["key"], out["target"]["entryId"], out["target"]["eligible"]) == (key, entry, True)
    assert out["suggested"] is None and len(out["candidates"]) == 4


def test_a_staging_heal_on_a_permanent_condition_is_refused_and_an_owners_heal_is_not():
    error = refusal([ARM, BLIND], "vision")
    assert (error.code, error.status, error.detail["target"]["key"]) == ("heal_target_permanent", 422, "vision")
    assert error.detail["suggested"] == "cond:left arm cut"
    out = decide([ARM, BLIND], "vision", staging=False)
    assert (out["target"]["entryId"], out["target"]["kind"]) == ("blind", "permanent")


def test_a_target_is_found_in_an_earlier_episode_and_in_this_one():
    assert decide([ARM], "cond:left arm cut")["target"]["projectId"] == "ep1"
    own = fact(None, "injured", "S05", "S05_SH1", "cond:cut lip", entry="lip")
    assert decide([own], "cond:cut lip")["target"]["projectId"] == CURRENT  # a stored entry has no projectId


@pytest.mark.parametrize(("shot", "found"), [("S07_SH1", True), ("S07_SH3", False), ("S07_SH4", False), (None, True)])
def test_a_target_in_the_heals_scene_must_start_in_an_earlier_shot(shot, found):
    lip = fact(CURRENT, "injured", "S07", shot, "cond:cut lip", entry="lip")
    if found:
        assert decide([lip], "cond:cut lip")["target"]["entryId"] == "lip"
    else:
        assert refusal([lip], "cond:cut lip").code == "heal_target_unknown"


def test_the_target_is_the_facets_latest_fact_and_ties_follow_input_order():
    old = fact("ep1", "injured", "S01", None, "cond:cut", entry="old")
    new = fact("ep1", "injured", "S05", None, "cond:cut", entry="new")
    assert decide([new, old], "cond:cut")["target"]["entryId"] == "new"
    a = fact("ep1", "injured", "S05", None, "cond:cut", entry="a")
    b = fact("ep1", "injured", "S05", None, "cond:cut", entry="b")
    assert decide([a, b], "cond:cut")["target"]["entryId"] == "b"
    assert ss.active_facts(ss.resolve([a, b], EARLIER, CURRENT))[0]["entryId"] == "b"  # as the resolver


def test_identity_is_matched_as_the_resolver_matches_it():
    mapped = fact("ep1", "injured", "S01", None, "cond:cut", entity_key="C:host", subject="C_HOST_OLD", entry="cut")
    annotated = {**HEAL, "entityKey": "C:host"}
    out = decide([mapped], "cond:cut", heal=annotated)
    assert (out["target"]["entityId"], out["target"]["entityKey"]) == ("C_HOST_OLD", "C:host")
    assert refusal([mapped], "cond:cut").code == "heal_target_unknown"  # unannotated heal: another subject


# --- inactive and unknown (D-3a-6) --------------------------------------------------------------------------------------


@pytest.mark.parametrize("ender", [
    fact("ep1", "healed", "S05", None, "cond:left arm cut", entry="healed"),  # healed earlier
    fact(None, "healed", "S06", None, "cond:left arm cut", entry="healed"),  # healed earlier in this episode
])
def test_a_condition_healed_before_the_heal_is_inactive(ender):
    error = refusal([ARM, ender], "cond:left arm cut")
    assert (error.code, error.status) == ("heal_target_inactive", 409)


@pytest.mark.parametrize("until", [{"projectId": "ep1", "sceneId": "S09"}, {"projectId": "ep2", "sceneId": "S05"},
                                   {"projectId": "ep2", "sceneId": "S07"}, "yes"])
def test_a_condition_ended_before_the_heal_is_inactive(until):
    ended = fact("ep1", "injured", "S01", None, "cond:left arm cut", entry="arm", until=until)
    assert refusal([ended], "cond:left arm cut").code == "heal_target_inactive"


def test_a_condition_ending_after_the_heal_is_still_active():
    later = fact("ep1", "injured", "S01", None, "cond:x", entry="x", until={"projectId": "ep2", "sceneId": "S08"})
    assert decide([later], "cond:x")["target"]["entryId"] == "x"


@pytest.mark.parametrize(("entries", "rank"), [
    ([], EARLIER),  # never set
    ([fact("ep1", "injured", "S01", None, "cond:x", status="retired")], EARLIER),
    ([fact("ep1", "injured", "S01", None, "cond:x", status="proposed")], EARLIER),
    ([fact("ep3", "injured", "S01", None, "cond:x")], SERIES),  # a later episode
    ([fact(None, "injured", "S09", None, "cond:x")], EARLIER),  # later in this episode
    ([fact("ep1", "injured", "S01", None, "cond:x", "temporary")], EARLIER),  # never carried
    ([fact("ep1", "injured", "S01", None, "cond:x", timeline="dream")], EARLIER),
    ([fact("ep1", "injured", "S01", None, "cond:x", subject="C_OTHER")], EARLIER),
    ([fact("ep1", "healed", "S01", None, "cond:x")], EARLIER),  # only ever a heal: nothing to end
])
def test_a_condition_the_resolver_never_shows_is_unknown(entries, rank):
    error = refusal(entries, "cond:x", rank=rank)
    assert (error.code, error.status) == ("heal_target_unknown", 422)


def test_a_retired_heal_does_not_make_its_target_inactive():
    retired = fact("ep1", "healed", "S05", None, "cond:left arm cut", status="retired")
    assert decide([ARM, retired], "cond:left arm cut")["target"]["entryId"] == "arm"


def test_an_unresolved_or_approved_sentinel_heal_never_ends_a_real_facet():
    sentinel = fact("ep1", "healed", "S05", None, ss.UNRESOLVED_HEAL_KEY)
    assert decide([ARM, sentinel], "cond:left arm cut")["target"]["entryId"] == "arm"
    assert [c["key"] for c in listing([ARM, sentinel])["candidates"]] == ["cond:left arm cut"]


def test_the_heal_itself_in_the_ledger_changes_nothing():
    """The stored proposal, or the same heal once approved and bound at its own position, is not before itself."""
    stored = {**HEAL, "projectId": CURRENT}
    bound = {**stored, "status": "approved", "key": "cond:left arm cut"}
    for own in (stored, bound):
        assert decide([ARM, own], "cond:left arm cut")["target"]["entryId"] == "arm"


# --- what cannot be ordered, and caller mistakes ------------------------------------------------------------------------


@pytest.mark.parametrize(("entries", "heal", "rank"), [
    ([ARM], {**HEAL, "validFrom": None}, EARLIER),
    ([ARM], {**HEAL, "validFrom": {"shotId": "S07_SH3"}}, EARLIER),
    ([ARM], {**HEAL, "validFrom": "S07"}, EARLIER),
    ([ARM], {**HEAL, "projectId": "ep9"}, EARLIER),  # another episode's heal
    ([ARM], {k: v for k, v in HEAL.items() if k != "entityId"}, EARLIER),  # no character
    ([fact("ep9", "injured", "S01", None, "cond:x")], HEAL, EARLIER),  # an episode the rank cannot place
    ([ARM], HEAL, {"ep1": "1"}),
    ([ARM], HEAL, {"ep1": 2, "ep2": 2}),
    ([{**ARM, "validFrom": "S01"}], HEAL, EARLIER),
])
def test_facts_that_cannot_be_ordered_are_refused_as_a_conflict(entries, heal, rank):
    for call in (lambda: listing(entries, heal=heal, rank=rank),
                 lambda: decide(entries, "cond:left arm cut", heal=heal, rank=rank)):
        with pytest.raises(LedgerFactRefused) as info:
            call()
        assert (info.value.code, info.value.status) == ("heal_context_invalid", 409)


@pytest.mark.parametrize(("heal", "key", "staging"), [
    ({**HEAL, "value": "injured"}, "cond:x", True),  # not a heal
    ({**HEAL, "attribute": "item_condition"}, "cond:x", True),
    ("heal", "cond:x", True),
    (HEAL, 3, True),
    (HEAL, "cond:x", "yes"),
    (HEAL, "cond:x", None),
])
def test_a_caller_mistake_is_a_type_error(heal, key, staging):
    with pytest.raises(TypeError):
        decide([ARM], key, heal=heal, staging=staging)


# --- identity, determinism and purity -----------------------------------------------------------------------------------


def test_the_target_identity_is_key_entry_and_project():
    target = decide([ARM, LEG], "cond:left arm cut")["target"]
    assert rc3_ledger.heal_target_identity(target) == ("cond:left arm cut", "arm", "ep1")
    assert rc3_ledger.heal_target_identity({**target, "entryId": "other"}) != rc3_ledger.heal_target_identity(target)
    assert rc3_ledger.heal_target_identity({**target, "projectId": "ep0"}) != rc3_ledger.heal_target_identity(target)


@pytest.mark.parametrize("target", [None, {}, {"key": "k", "entryId": "e"}, {"key": "k", "entryId": "", "projectId": "p"},
                                    {"key": 1, "entryId": "e", "projectId": "p"}])
def test_an_incomplete_target_has_no_identity(target):
    with pytest.raises(TypeError):
        rc3_ledger.heal_target_identity(target)


def test_the_same_inputs_give_the_same_answer_and_nothing_is_changed_or_shared():
    entries = [ARM, LEG, BLIND, LEGACY, fact("ep1", "healed", "S06", None, "cond:x")]
    before = copy.deepcopy((entries, HEAL))
    first, second = decide(entries, "injury"), decide(entries, "injury")
    assert first == second and (entries, HEAL) == before
    json.dumps(first)
    first["target"]["validFrom"]["sceneId"] = "CHANGED"
    first["candidates"][0]["detail"] = "CHANGED"
    assert decide(entries, "injury") == second and (entries, HEAL) == before
    assert first["target"] is not first["candidates"][2]
    error = refusal(entries, None)
    json.dumps(error.as_detail())
    assert (entries, HEAL) == before


def test_a_refusal_lists_the_same_candidates_as_the_listing():
    entries = [ARM, LEG, BLIND, LEGACY]
    for key in (None, "heal:x", "cond:nothing", "vision"):
        assert refusal(entries, key).detail["candidates"] == listing(entries)["candidates"]
