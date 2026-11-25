"""RC4 SA-P4 N2-1a-3a: ``rc3_ledger.build_ledger_fact`` and ``LedgerFactRefused`` (D-N3; D-3a-1 to D-3a-7).

The one builder of an owner-written ledger fact (the PD's ``add`` now, the M94 answer later): checks in a fixed order,
the condition key policy (a derived ``cond:`` key, a kept explicit key, no new ``injury``, no ``heal:``, nothing
non-canonical), a condition text with a letter or a digit, a heal that names a validated target and is stored lasting,
the server's own fields (origin, status, confidence, actor), and the PD's entry IDs as before. Pure and offline."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_ledger
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused

ACTOR = {"uid": "u-owner", "name": "PD Kim"}
PD = {"verb": "pd"}


def build(**overrides):
    fields = {"project_id": "ep2", "entity_id": "C_A", "attribute": "condition", "value": "injured",
              "scene_id": "S05", "origin": "pd", "cause": PD, "actor": ACTOR}
    return rc3_ledger.build_ledger_fact(**{**fields, **overrides})


def refused(**overrides):
    with pytest.raises(LedgerFactRefused) as info:
        build(**overrides)
    return info.value


# Earlier facts a PD heal may target (ep1), and the decision's targets for them.
ARM = {"entryId": "arm", "projectId": "ep1", "entityId": "C_A", "attribute": "condition", "key": "cond:left arm cut",
       "value": "injured", "detail": "left arm cut", "status": "approved", "validFrom": {"sceneId": "S01", "shotId": None}}
BLIND = {"entryId": "blind", "projectId": "ep1", "entityId": "C_A", "attribute": "condition", "key": "vision",
         "value": "blind", "permanence": "permanent", "status": "approved", "validFrom": {"sceneId": "S02"}}
LEGACY = {"entryId": "legacy", "projectId": "ep1", "entityId": "C_A", "attribute": "condition", "value": "injured",
          "status": "approved", "validFrom": {"sceneId": "S03"}}
PD_HEAL = {"entityId": "C_A", "attribute": "condition", "value": "healed", "validFrom": {"sceneId": "S05"}}


def target(key):
    return rc3_ledger.heal_target_decision([ARM, BLIND, LEGACY], {"ep1": 1}, "ep2", PD_HEAL, key,
                                           staging=False)["target"]


def heal(key, **overrides):
    return build(value="healed", key=key, heal_target=target(key), **overrides)


# --- a new condition's key (D-N3 B, N2-1a-1 policy) ---------------------------------------------------------------------


@pytest.mark.parametrize(("value", "detail", "key"), [
    ("injured", "Left arm cut.", "cond:left arm cut"),  # the generic injury: its detail names it
    ("Injured", "  LEFT  arm cut ", "cond:left arm cut"),
    ("blind", None, "cond:blind"),  # its value names it
    ("Blind.", "eyes clouded", "cond:blind"),
    ("injured", None, "cond:injured"),  # no detail: the generic key
    ("부러진 오른쪽 다리", None, "cond:부러진 오른쪽 다리"),
])
def test_a_condition_without_a_key_gets_its_own_cond_key(value, detail, key):
    assert build(value=value, detail=detail)["key"] == key


def test_an_empty_key_is_no_key_as_in_the_route():
    assert build(detail="left arm cut", key="")["key"] == "cond:left arm cut"
    assert build(attribute="outfit", value="coat", key="")["key"] == "outfit"


@pytest.mark.parametrize("key", ["vision", "cond:left arm cut", ss.condition_key("x" * 80)])
def test_an_explicit_canonical_key_is_kept(key):
    assert build(value="blind", key=key)["key"] == key


@pytest.mark.parametrize(("key", "code"), [
    ("injury", "legacy_key_refused"),  # a new condition never joins the shared legacy facet
    (ss.UNRESOLVED_HEAL_KEY, "reserved_key"), ("heal:anything", "reserved_key"),
    ("Vision", "noncanonical_key"), (" vision", "noncanonical_key"), ("foo:bar", "noncanonical_key"),
    ("cond:Left arm", "noncanonical_key"), ("x" * 65, "noncanonical_key"),
])
def test_an_explicit_key_a_new_condition_cannot_take_is_refused(key, code):
    error = refused(key=key)
    assert (error.code, error.status) == (code, 422)


@pytest.mark.parametrize("overrides", [
    {"entity_id": ""}, {"entity_id": None}, {"scene_id": ""}, {"value": ""}, {"value": None}, {"value": "   "},
    {"value": "..."}, {"value": " . "},
    # D-3a-5: a condition's text needs a letter or a digit (the builder checks it; the normalization is unchanged)
    {"value": "．"}, {"value": "​"}, {"value": "!!!"}, {"value": "—"}, {"value": "​‍"},
    {"value": "injured", "detail": "​"}, {"value": "injured", "detail": "?!"},
])
def test_a_fact_without_an_entity_a_scene_or_a_readable_value_is_missing_fields(overrides):
    error = refused(**overrides)
    assert (error.code, error.status) == ("missing_fields", 422)


@pytest.mark.parametrize("value", ["x", "①", "Ⅻ scar", "a 3", "멍"])
def test_one_letter_or_digit_is_enough(value):
    assert build(value=value)["key"].startswith("cond:")


def test_the_text_check_is_for_conditions_only():
    assert build(attribute="outfit", value="．")["value"] == "．"  # other attributes as before


def test_unknown_attributes_and_permanences_are_refused():
    assert refused(attribute="mood").code == "unknown_attribute"
    assert refused(permanence="forever").code == "unknown_permanence"


@pytest.mark.parametrize(("overrides", "code"), [
    ({"attribute": "mood", "permanence": "forever", "value": ""}, "unknown_attribute"),
    ({"permanence": "forever", "value": ""}, "unknown_permanence"),
    ({"value": "", "key": "injury"}, "missing_fields"),
    ({"value": "!!!", "key": "heal:x"}, "missing_fields"),
    ({"key": "injury", "permanence": "permanent"}, "legacy_key_refused"),
    ({"value": "healed", "key": None, "permanence": "temporary"}, "heal_target_required"),
    ({"value": "healed", "key": "Vision", "permanence": "temporary"}, "noncanonical_key"),
    ({"value": "healed", "key": "vision", "permanence": "temporary"}, "heal_permanence_refused"),
])
def test_the_checks_run_in_a_fixed_order(overrides, code):
    assert refused(**overrides).code == code


# --- what the PD's add stores, as before -------------------------------------------------------------------------------


def test_a_non_condition_fact_is_built_exactly_as_the_route_builds_it():
    entry = build(entity_id="C_A", name="Narin", attribute="outfit", value="a raincoat.", scene_id="S04")
    assert entry == {
        "attribute": "outfit", "cause": {"sourceRefs": [], "verb": "pd"}, "confidence": "pd", "decidedBy": "PD Kim",
        "decidedByUid": "u-owner", "detail": "", "entityId": "C_A", "entryId": "9b93c8254cdb212f7199",
        "episode": {"projectId": "ep2"}, "key": "outfit", "name": "Narin", "origin": "pd", "permanence": "scene",
        "scope": "scene", "status": "approved", "timeline": "main", "validFrom": {"sceneId": "S04", "shotId": None},
        "validUntil": None, "value": "a raincoat"}
    assert entry["entryId"] == rc3_ledger._entry_id("pd", "ep2", "S04", "C_A", "outfit", "outfit", "a raincoat")


@pytest.mark.parametrize(("attribute", "value", "key", "permanence", "scope"), [
    ("place_condition", "burned", "whole", "permanent", "series"),
    ("possession", "a bag", "owner", "lasting", "series"),
    ("ability", "unavailable", "ability", "lasting", "series"),
    ("item_condition", "destroyed", "whole", "permanent", "series"),
])
def test_other_attributes_keep_their_default_key_and_permanence(attribute, value, key, permanence, scope):
    entry = build(attribute=attribute, value=value, entity_id="X")
    assert (entry["key"], entry["permanence"], entry["scope"]) == (key, permanence, scope)
    assert entry["entryId"] == rc3_ledger._entry_id("pd", "ep2", "S05", "X", attribute, key, value)


def test_an_explicit_key_on_another_attribute_is_kept_unchecked_as_before():
    assert build(attribute="ability", value="available", key="Flight Power")["key"] == "Flight Power"


def test_an_explicit_key_condition_keeps_its_entry_id():
    entry = build(value="blind", key="vision", permanence="permanent", source_refs=["P0012"])
    assert entry["entryId"] == "f4650018cb5bd7df43af"  # the route's ID for the same fact
    assert (entry["confidence"], entry["cause"], entry["scope"], entry["permanence"]) == (
        "source", {"verb": "pd", "sourceRefs": ["P0012"]}, "arc", "permanent")


def test_a_keyless_condition_now_gets_the_id_of_its_derived_key():
    """Approved (D-N3 B): a keyless condition is stored under its own key, so its ID is no longer the legacy one."""
    entry = build(value="injured", detail="Left arm cut.")
    assert (entry["key"], entry["entryId"]) == ("cond:left arm cut", "d89b767296327b2a27e0")
    assert rc3_ledger._entry_id("pd", "ep2", "S05", "C_A", "condition", "injury", "injured") == "3e4789355d22a2a72c07"


@pytest.mark.parametrize(("refs", "confidence"), [((), "pd"), ([], "pd"), (["P0001"], "source"),
                                                  (("P0001", "P0002"), "source")])
def test_source_paragraphs_set_the_confidence(refs, confidence):
    entry = build(source_refs=refs)
    assert (entry["confidence"], entry["cause"]["sourceRefs"]) == (confidence, list(refs))


def test_the_server_fields_come_from_the_builder_and_its_trusted_caller():
    entry = build(name=None)
    assert (entry["origin"], entry["status"], entry["timeline"], entry["validUntil"], entry["episode"]) == (
        "pd", "approved", "main", None, {"projectId": "ep2"})
    assert (entry["decidedBy"], entry["decidedByUid"], entry["name"]) == ("PD Kim", "u-owner", "C_A")
    assert "createdAt" not in entry and "decidedAt" not in entry  # timestamps are the persistence layer's


@pytest.mark.parametrize("field", ["status", "confidence", "decidedBy", "decidedByUid", "entryId", "validUntil",
                                   "timeline", "editor_name"])
def test_no_client_can_set_what_the_server_decides(field):
    with pytest.raises(TypeError):
        build(**{field: "spoofed"})


@pytest.mark.parametrize("overrides", [
    {"origin": "staging"}, {"origin": "staging+pd"}, {"origin": None},
    {"actor": {"uid": "u"}}, {"actor": {"name": "PD Kim"}}, {"actor": {"uid": "", "name": "x"}}, {"actor": None},
    {"cause": {}}, {"cause": {"verb": ""}}, {"cause": {"verb": "pd", "sourceRefs": ["P1"]}}, {"cause": None},
    {"project_id": ""}, {"source_refs": "P0001"}, {"source_refs": [1]},
    {"id_namespace": ""}, {"id_namespace": "a|b"}, {"id_extra": ("x",)}, {"id_namespace": "answer", "id_extra": "x"},
    {"id_namespace": "answer", "id_extra": ("",)}, {"id_namespace": "answer", "id_extra": ("a|b",)},
    {"value": 3}, {"detail": 3}, {"key": 3}, {"scene_id": 3}, {"permanence": 3},
])
def test_a_caller_mistake_is_a_type_error_never_a_refusal(overrides):
    with pytest.raises(TypeError):
        build(**overrides)


# --- a PD heal (D-N3 F, D-3a-1) ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("key", "permanence"), [("injury", "lasting"), ("vision", "permanent"),
                                                 ("cond:left arm cut", "lasting")])
def test_a_pd_heal_names_its_target_and_records_it(key, permanence):
    entry = heal(key)
    assert (entry["key"], entry["value"], entry["origin"], entry["status"]) == (key, "healed", "pd", "approved")
    assert set(entry["healTarget"]) <= set(rc3_ledger.HEAL_TARGET_FIELDS)
    assert entry["healTarget"] == {f: target(key)[f] for f in rc3_ledger.HEAL_TARGET_FIELDS if f in target(key)}
    assert entry["healTarget"]["permanence"] == permanence and "eligible" not in entry["healTarget"]
    assert entry["healTarget"]["legacy"] is (key == "injury")


def test_a_heal_without_a_permanence_is_stored_lasting_so_the_resolver_reads_it():
    entry = heal("cond:left arm cut", permanence=None)
    assert entry["permanence"] == "lasting"
    assert ss.resolve([ARM, {**entry, "projectId": "ep2"}], {"ep1": 1, "ep2": 2}, "ep3") == []  # it ends the arm


@pytest.mark.parametrize("permanence", ["permanent", "temporary", "scene"])
def test_a_heal_is_lasting_or_refused(permanence):
    with pytest.raises(LedgerFactRefused) as info:
        heal("injury", permanence=permanence)
    assert (info.value.code, info.value.status) == ("heal_permanence_refused", 422)
    assert heal("injury", permanence="lasting")["permanence"] == "lasting"


@pytest.mark.parametrize("value", ["healed", "Healed.", "none", "repaired", "intact"])
def test_every_clearing_value_is_a_heal_and_needs_a_target(value):
    with pytest.raises(LedgerFactRefused) as info:
        build(value=value)
    assert info.value.code == "heal_target_required"
    assert build(value=value, key="injury", heal_target=target("injury"))["healTarget"]["key"] == "injury"


@pytest.mark.parametrize(("key", "code"), [(None, "heal_target_required"), ("", "heal_target_required"),
                                           ("  ", "heal_target_required"), (ss.UNRESOLVED_HEAL_KEY, "heal_target_required"),
                                           ("heal:other", "reserved_key"), ("Vision", "noncanonical_key")])
def test_a_heal_without_a_real_target_key_is_refused(key, code):
    error = refused(value="healed", key=key)
    assert (error.code, error.status) == (code, 422)


@pytest.mark.parametrize("heal_target", [
    None, {}, {"key": "vision", "entryId": "blind"}, {"key": "injury", "entryId": "blind", "projectId": "ep1"},
    {"key": "vision", "entryId": "", "projectId": "ep1"},
])
def test_a_heal_is_never_built_without_the_validated_target_of_its_key(heal_target):
    with pytest.raises(TypeError):
        build(value="healed", key="vision", heal_target=heal_target)


@pytest.mark.parametrize("overrides", [{"value": "injured"}, {"attribute": "outfit", "value": "coat"}])
def test_only_a_heal_has_a_target(overrides):
    with pytest.raises(TypeError):
        build(heal_target=target("vision"), **overrides)


# --- the M94 answer, later (D-3a-2) and determinism ---------------------------------------------------------------------


def test_an_answer_uses_its_own_namespace_cause_and_shot():
    answer = build(value="blind", key="vision", permanence="permanent", shot_id="S05_SH2", source_refs=["P0040"],
                   cause={"verb": "state_review", "answerId": "A-1"}, id_namespace="answer", id_extra=("A-1",))
    pd = build(value="blind", key="vision", permanence="permanent")
    assert answer["entryId"] == rc3_ledger._entry_id("answer", "ep2", "S05", "C_A", "condition", "vision", "blind", "A-1")
    assert answer["entryId"] != pd["entryId"] and answer["origin"] == "pd"  # an owner-origin fact (OD-1)
    assert answer["cause"] == {"verb": "state_review", "answerId": "A-1", "sourceRefs": ["P0040"]}
    assert answer["validFrom"] == {"sceneId": "S05", "shotId": "S05_SH2"}


def test_the_same_inputs_give_the_same_entry_and_nothing_is_shared_or_changed():
    cause, actor, refs = {"verb": "pd", "extra": {"a": [1]}}, dict(ACTOR), ["P0001"]
    chosen = target("vision")
    inputs = copy.deepcopy((cause, actor, refs, chosen))
    first = build(value="healed", key="vision", heal_target=chosen, cause=cause, actor=actor, source_refs=refs)
    second = build(value="healed", key="vision", heal_target=chosen, cause=cause, actor=actor, source_refs=refs)
    assert first == second and (cause, actor, refs, chosen) == inputs
    first["cause"]["extra"]["a"].append(2)
    first["healTarget"]["validFrom"]["sceneId"] = "CHANGED"
    first["cause"]["sourceRefs"].append("P9")
    assert (cause, actor, refs, chosen) == inputs


# --- the refusal --------------------------------------------------------------------------------------------------------


def test_a_refusal_carries_its_code_status_and_detail():
    error = LedgerFactRefused("heal_target_inactive", "gone", status=409, detail={"candidates": [{"key": "k"}]})
    assert isinstance(error, ValueError) and str(error) == "heal_target_inactive: gone"
    assert (error.code, error.message, error.status) == ("heal_target_inactive", "gone", 409)
    assert error.as_detail() == {"code": "heal_target_inactive", "message": "gone", "candidates": [{"key": "k"}]}
    json.dumps(error.as_detail())
    error.as_detail()["candidates"].append("x")
    assert error.detail == {"candidates": [{"key": "k"}]}  # handed out as a copy
    assert LedgerFactRefused("missing_fields", "m").status == 422 and LedgerFactRefused("x", "m").detail == {}
    given = {"candidates": [{"key": "k"}]}
    kept = LedgerFactRefused("c", "m", detail=given)
    given["candidates"][0]["key"] = "changed"
    assert kept.detail == {"candidates": [{"key": "k"}]}  # taken in as a copy


@pytest.mark.parametrize(("args", "kwargs"), [(("", "m"), {}), (("c", ""), {}), (("c", "m"), {"status": "422"}),
                                              (("c", "m"), {"status": True}), (("c", "m"), {"detail": {"code": "x"}}),
                                              (("c", "m"), {"detail": {"message": "x"}})])
def test_a_malformed_refusal_is_a_type_error(args, kwargs):
    with pytest.raises(TypeError):
        LedgerFactRefused(*args, **kwargs)
