"""RC4 SA-P4 N2-1a-1: ``story_state.active_condition_facets``, the facets a healing fact may target (Q7-f D4-D6;
N2-1a D-G, D-H; T-7, T-8, T-10).

It is the resolver's own fold (the same subject identity, facets, approval, main-timeline and carried filters,
clearing rule, tie-breaking and input order) with one positional filter: a fact counts when it starts strictly before
the heal's ``(episode rank, sceneId, shotId or "")`` and has not ended by then. Later episodes, same-shot facts,
reserved keys and anything whose episode the rank cannot place never become candidates; a rank or position it cannot
order safely fails closed. Pure and offline."""

from __future__ import annotations

import copy

import pytest

from app.core import story_state as ss

CURRENT = "ep2"
EARLIER = {"ep1": 1}  # the earlier episodes only (ranks_from_nearest), as resolve's callers pass it
SERIES = {"ep1": 1, "ep2": 2, "ep3": 3}  # a whole series' order, with a later episode
AT = {"sceneId": "S07", "shotId": "S07_SH3"}


def fact(project, value, scene, shot=None, key=None, permanence=None, *, entry=None, until=None, subject="C_HOST",
         entity_key=None, status="approved", detail=None, timeline=None, attribute="condition"):
    out = {"entryId": entry or f"{project}-{scene}-{shot}-{value}-{key}", "projectId": project, "entityId": subject,
           "attribute": attribute, "value": value, "key": key, "detail": detail, "permanence": permanence,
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


def keys(entries, rank=EARLIER, at=AT, subject="C_HOST", current=CURRENT):
    return [c["key"] for c in ss.active_condition_facets(entries, rank, current, at, subject)]


ARM = fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("left arm cut"), detail="left arm cut")
LEG = fact("ep1", "injured", "S02", "S02_SH1", ss.condition_key("right leg broken"), detail="right leg broken")
BLIND = fact("ep1", "blind", "S03", None, "vision", "permanent")
LEGACY = fact("ep1", "injured", "S04", "S04_SH1")  # keyless: the legacy "injury" facet


def test_concurrent_injuries_are_separate_candidates_with_their_target_fields():
    out = ss.active_condition_facets([ARM, LEG, BLIND, LEGACY], EARLIER, CURRENT, AT, "C_HOST")
    assert [c["key"] for c in out] == ["cond:left arm cut", "cond:right leg broken", "injury", "vision"]
    arm = out[0]
    assert arm == {"key": "cond:left arm cut", "entryId": ARM["entryId"], "projectId": "ep1", "entityId": "C_HOST",
                   "value": "injured", "detail": "left arm cut", "permanence": "lasting", "kind": "physical",
                   "validFrom": {"sceneId": "S01", "shotId": "S01_SH1"}, "legacy": False}
    assert out[2]["legacy"] is True and out[3]["kind"] == "permanent" and out[3]["legacy"] is False


def test_equivalent_text_is_one_facet_and_different_text_two():
    first = fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("Left arm cut."), entry="first")
    again = fact("ep1", "injured", "S05", "S05_SH1", ss.condition_key("left  arm cut"), entry="again")
    other = fact("ep1", "injured", "S06", "S06_SH1", ss.condition_key("a cut on the left arm"), entry="other")
    out = ss.active_condition_facets([first, again, other], EARLIER, CURRENT, AT, "C_HOST")
    assert [(c["key"], c["entryId"]) for c in out] == [("cond:a cut on the left arm", "other"),
                                                       ("cond:left arm cut", "again")]  # the later one, as resolve


@pytest.mark.parametrize(("project", "scene", "shot", "candidate"), [
    ("ep1", "S99", "S99_SH9", True),  # an earlier episode, whatever its scene
    ("ep2", "S06", "S06_SH9", True),  # an earlier scene
    ("ep2", "S07", None, True),  # the heal's scene, from its start
    ("ep2", "S07", "S07_SH1", True),  # an earlier shot of the heal's scene
    ("ep2", "S07", "S07_SH3", False),  # T-8: the same shot is never a candidate
    ("ep2", "S07", "S07_SH4", False),  # a later shot
    ("ep2", "S08", "S08_SH1", False),  # a later scene
])
def test_only_what_starts_strictly_before_the_heal_counts(project, scene, shot, candidate):
    injury = fact(project, "injured", scene, shot, ss.condition_key("burned hand"))
    assert keys([injury]) == (["cond:burned hand"] if candidate else [])


def test_a_heal_at_its_scene_start_excludes_facts_at_that_scene_start():
    injury = fact("ep2", "injured", "S07", None, ss.condition_key("cut"))
    assert keys([injury], at={"sceneId": "S07"}) == [] and keys([injury], at={"sceneId": "S08"}) == ["cond:cut"]


def test_a_later_episode_never_counts_and_the_series_rank_is_clipped():
    later = fact("ep3", "injured", "S01", "S01_SH1", ss.condition_key("broken nose"))
    assert keys([ARM, later], rank=SERIES) == ["cond:left arm cut"]
    # The current episode keeps its own rank (2), never max + 1 (4): its own earlier facts still come after ep1's.
    own = fact("ep2", "healed", "S01", "S01_SH1", ss.condition_key("left arm cut"))
    assert keys([ARM, own, later], rank=SERIES) == []


def test_with_an_earlier_only_rank_the_current_episode_follows_the_earlier_ones():
    own = fact("ep2", "healed", "S01", "S01_SH1", ss.condition_key("left arm cut"))
    assert keys([ARM, own], rank={"ep0": 1, "ep1": 2}) == []  # ep2 is placed after ep1 (3), so its heal comes later


def test_permanent_and_physical_candidates():
    out = {c["key"]: c["kind"] for c in ss.active_condition_facets([ARM, BLIND], EARLIER, CURRENT, AT, "C_HOST")}
    assert out == {"cond:left arm cut": "physical", "vision": "permanent"}


def test_a_healed_facet_is_no_candidate_until_the_heal_is_later_than_the_target_position():
    healed = fact("ep2", "healed", "S03", "S03_SH1", ss.condition_key("left arm cut"))
    later_heal = fact("ep2", "healed", "S09", "S09_SH1", ss.condition_key("left arm cut"))
    assert keys([ARM, healed]) == [] and keys([ARM, later_heal]) == ["cond:left arm cut"]
    legacy_heal = fact("ep2", "healed", "S05", "S05_SH1")  # keyless: clears only the legacy facet
    assert keys([ARM, LEG, LEGACY, legacy_heal]) == ["cond:left arm cut", "cond:right leg broken"]


def test_explicit_keys_such_as_vision_are_candidates():
    assert keys([BLIND]) == ["vision"]
    pd_heal = {**fact("ep2", "healed", "S04", None, "vision"), "origin": "pd"}
    assert keys([BLIND, pd_heal]) == []


@pytest.mark.parametrize(("until", "candidate"), [
    ({"projectId": "ep2", "sceneId": "S06"}, False),  # ended earlier in this episode
    ({"projectId": "ep2", "sceneId": "S07"}, False),  # an end counts at its scene's start
    ({"projectId": "ep2", "sceneId": "S08"}, True),  # ends later in this episode
    ({"sceneId": "S08"}, True),  # an end with no episode is the fact's own (ep2)
    ({"projectId": "ep1", "sceneId": "S99"}, False),  # ended in an earlier episode
])
def test_ends_inside_this_episode_and_in_earlier_ones(until, candidate):
    injury = fact("ep2", "injured", "S04", "S04_SH1", ss.condition_key("cut lip"), until=until)
    assert keys([injury]) == (["cond:cut lip"] if candidate else [])


def test_an_end_in_a_later_episode_has_not_happened_yet():
    injury = fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("cut"), until={"projectId": "ep3", "sceneId": "S01"})
    assert keys([injury], rank=SERIES) == ["cond:cut"]


def test_a_non_dict_end_is_read_as_the_resolver_reads_it():
    assert keys([fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("cut"), until="yes")]) == []


def test_an_unresolved_heal_proposal_never_clears_anything():
    unresolved = fact("ep2", "healed", "S06", "S06_SH9", ss.UNRESOLVED_HEAL_KEY, status="proposed")
    assert keys([ARM, LEG, BLIND, unresolved]) == ["cond:left arm cut", "cond:right leg broken", "vision"]


def test_an_accidentally_approved_unresolved_heal_cannot_clear_a_real_facet():
    approved = fact("ep2", "healed", "S06", "S06_SH9", ss.UNRESOLVED_HEAL_KEY)
    assert keys([ARM, LEG, BLIND, LEGACY, approved]) == ["cond:left arm cut", "cond:right leg broken", "injury",
                                                         "vision"]
    active = {f["key"] for f in ss.active_facts(ss.resolve([ARM, LEG, BLIND, LEGACY, approved], EARLIER, CURRENT))}
    assert active == {"cond:left arm cut", "cond:right leg broken", "injury", "vision"}


@pytest.mark.parametrize("key", [ss.UNRESOLVED_HEAL_KEY, "heal:anything"])
def test_a_reserved_key_is_never_a_candidate(key):
    assert keys([ARM, fact("ep1", "blind", "S02", None, key, "permanent")]) == ["cond:left arm cut"]


def test_identity_is_matched_as_the_resolver_matches_it():
    mapped = fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("left arm cut"), subject="C_HOST_OLD",
                  entity_key="C:host")
    out = ss.active_condition_facets([mapped], EARLIER, CURRENT, AT, "C:host")
    assert [(c["key"], c["entityId"], c["entityKey"]) for c in out] == [("cond:left arm cut", "C_HOST_OLD", "C:host")]
    assert keys([mapped], subject="C_HOST") == [] and keys([mapped], subject="C_HOST_OLD") == []
    assert keys([ARM], subject="C_HOST") == ["cond:left arm cut"] and "entityKey" not in \
        ss.active_condition_facets([ARM], EARLIER, CURRENT, AT, "C_HOST")[0]
    assert keys([ARM], subject="C_OTHER") == []


def test_an_entry_without_a_project_id_is_this_episodes():
    own = fact(None, "injured", "S06", "S06_SH1", ss.condition_key("scraped knee"))
    out = ss.active_condition_facets([own], EARLIER, CURRENT, AT, "C_HOST")
    assert [(c["key"], c["projectId"]) for c in out] == [("cond:scraped knee", CURRENT)]
    assert keys([fact(None, "injured", "S09", "S09_SH1", ss.condition_key("x"))]) == []  # after the heal


def test_same_position_ties_follow_input_order_as_in_the_resolver():
    injury = fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("cut"), entry="b")
    healed = fact("ep1", "healed", "S01", "S01_SH1", ss.condition_key("cut"), entry="a")
    assert keys([injury, healed]) == [] and keys([healed, injury]) == ["cond:cut"]
    assert ss.resolve([injury, healed], EARLIER, CURRENT) == [] and ss.resolve([healed, injury], EARLIER, CURRENT)


def test_what_the_resolver_ignores_is_never_a_candidate():
    ignored = [
        fact("ep1", "injured", "S01", "S01_SH1", ss.condition_key("a"), status="proposed"),
        fact("ep1", "injured", "S01", "S01_SH2", ss.condition_key("b"), status="retired"),
        fact("ep1", "injured", "S01", "S01_SH3", ss.condition_key("c"), timeline="dream"),
        fact("ep1", "drowsy", "S01", "S01_SH4", ss.condition_key("d"), "temporary"),
        fact("ep1", "a raincoat", "S01", "S01_SH5", "outfit", attribute="outfit"),
    ]
    assert keys(ignored) == []


@pytest.mark.parametrize("rank", [EARLIER, SERIES])
def test_at_an_episode_start_it_agrees_with_the_resolver(rank):
    earlier = [ARM, LEG, BLIND, LEGACY,
               fact("ep1", "healed", "S05", "S05_SH1", ss.condition_key("right leg broken")),
               fact("ep1", "injured", "S06", "S06_SH1", ss.condition_key("cracked rib"),
                    until={"projectId": "ep1", "sceneId": "S08"}),
               fact("ep1", "a scar", "S07", None, ss.condition_key("a scar"), "permanent")]
    candidates = ss.active_condition_facets(earlier, rank, CURRENT, {"sceneId": "S00"}, "C_HOST")
    resolved = ss.active_facts(ss.resolve(earlier, {"ep1": 1}, CURRENT))
    assert [(c["key"], c["entryId"]) for c in candidates] == sorted((f["key"], f["entryId"]) for f in resolved)


@pytest.mark.parametrize(("entries", "rank", "at", "current"), [
    ([fact("ep9", "injured", "S01", "S01_SH1", "cond:a")], EARLIER, AT, CURRENT),  # an episode the rank cannot place
    ([ARM], {"ep1": 2, "ep2": 2}, AT, CURRENT),  # another episode shares the current rank
    ([ARM], {"ep1": "1"}, AT, CURRENT),
    ([ARM], {"ep1": True}, AT, CURRENT),
    ([ARM], ["ep1"], AT, CURRENT),
    ([ARM], EARLIER, {"shotId": "S07_SH3"}, CURRENT),
    ([ARM], EARLIER, {"sceneId": ""}, CURRENT),
    ([ARM], EARLIER, {"sceneId": "S07", "shotId": 3}, CURRENT),
    ([ARM], EARLIER, "S07", CURRENT),
    ([ARM], EARLIER, AT, ""),
    ([fact("ep1", "injured", "S01", "S01_SH1", "cond:a", until={"projectId": "ep9", "sceneId": "S01"})], EARLIER, AT,
     CURRENT),  # an end in an episode the rank cannot place
    ([{**ARM, "validFrom": "S01"}], EARLIER, AT, CURRENT),
])
def test_what_cannot_be_ordered_safely_fails_closed(entries, rank, at, current):
    with pytest.raises(ValueError):
        ss.active_condition_facets(entries, rank, current, at, "C_HOST")


def test_other_subjects_entries_are_not_validated_or_read():
    stranger = fact("ep9", "injured", "S01", "S01_SH1", "cond:a", subject="C_OTHER")
    assert keys([ARM, stranger]) == ["cond:left arm cut"]


def test_the_input_is_never_changed_and_the_result_is_a_copy():
    entries = [ARM, LEG, BLIND, LEGACY, fact(None, "injured", "S06", "S06_SH1", ss.condition_key("knee"))]
    before = copy.deepcopy(entries)
    out = ss.active_condition_facets(entries, EARLIER, CURRENT, AT, "C_HOST")
    out[0]["validFrom"]["sceneId"] = "CHANGED"
    assert entries == before
    assert ss.active_condition_facets(entries, EARLIER, CURRENT, AT, "C_HOST") != out
