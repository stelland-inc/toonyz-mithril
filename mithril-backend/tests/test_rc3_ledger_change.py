"""RC4 SA-P4 N2-1a-3b-3a: ``rc3_ledger.ledger_change_problem``, the D6 and D-I rules for a change to a stored entry
(D-3b3-1 to D-3b3-3, U-1 to U-3, T-1 to T-4).

A decision may change only status, value, detail, permanence, validUntil and origin (never the key). On a condition,
read as the resolver reads it: a heal is approved only by ``approve_ledger_heal``; a ``heal:`` key is never approved;
a condition is never edited into a heal nor a heal back into a condition; a heal stays lasting; a legacy ``injury``
never becomes permanent; and an approved permanent condition is never ended, retired or downgraded. Only an actual
change counts. Other attributes keep their behaviour. Pure and offline."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_ledger
from app.core import story_state as ss

problem = rc3_ledger.ledger_change_problem
UNTIL = {"projectId": "ep1", "sceneId": "S04"}
LATER = {"projectId": "ep1", "sceneId": "S09"}


def condition(value="injured", key="cond:left arm cut", permanence=None, status="approved", **extra):
    entry = {"entryId": "e1", "attribute": "condition", "entityId": "C_A", "value": value, "status": status,
             "validFrom": {"sceneId": "S01", "shotId": None}, **extra}
    if key is not None:
        entry["key"] = key
    if permanence is not None:
        entry["permanence"] = permanence
    return entry


ARM = condition()
BLIND = condition("blind", "vision", "permanent")
ENDED_BLIND = condition("blind", "vision", "permanent", validUntil=UNTIL)
PROPOSED_BLIND = condition("blind", "vision", "permanent", status="proposed")
LEGACY = condition("injured", None)  # keyless: the legacy facet
LEGACY_KEYED = condition("injured", "injury")
HEAL = condition("healed", "cond:left arm cut", "lasting", healTarget={"key": "cond:left arm cut", "entryId": "a",
                                                                         "projectId": "ep1"})
PROPOSED_HEAL = condition("healed", ss.UNRESOLVED_HEAL_KEY, "lasting", status="proposed")
OLD_HEAL = condition("healed", None, status="proposed")  # a legacy proposed heal, no permanence stored


# --- allowed --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("entry", "fields"), [
    (BLIND, {"detail": "both eyes clouded"}),  # an unrelated edit of a permanent condition
    (BLIND, {"value": "completely blind"}),
    (BLIND, {"origin": "staging+pd"}),
    (BLIND, {"status": "approved"}),  # re-approving an approved non-heal
    (BLIND, {"permanence": "permanent"}),  # its own permanence again (U-2)
    (ARM, {"status": "retired"}), (ARM, {"validUntil": UNTIL}), (ARM, {"permanence": "temporary"}),
    (ARM, {"permanence": "permanent"}),  # a keyed condition may become permanent
    (condition(status="proposed"), {"status": "approved"}),
    (ENDED_BLIND, {"validUntil": UNTIL}),  # the same end again (U-2)
    (ENDED_BLIND, {"validUntil": None}),  # lifting the end brings it back
    (ENDED_BLIND, {"detail": "both eyes"}),
    (PROPOSED_BLIND, {"status": "retired"}), (PROPOSED_BLIND, {"validUntil": UNTIL}),  # never active
    (PROPOSED_BLIND, {"permanence": "lasting"}),
    (condition("blind", "vision", "permanent", status="pending"), {"status": "retired"}),  # an unknown stored status
    (condition("blind", "vision", "forever"), {"status": "retired"}),  # an unknown permanence reads as lasting
    (HEAL, {"status": "retired"}),  # retiring a heal: a correction that restores the condition
    (condition("healed", "vision", "permanent"), {"status": "retired"}),  # D6 is for conditions, never heals
    (HEAL, {"status": "approved"}),  # already approved: not an approval (U-2)
    (HEAL, {"permanence": "lasting"}), (HEAL, {"detail": "it healed well"}), (HEAL, {"value": "repaired"}),
    (HEAL, {"validUntil": UNTIL}),
    (OLD_HEAL, {"permanence": "lasting"}),  # no permanence stored reads as lasting
    (PROPOSED_HEAL, {"status": "retired"}),
    (LEGACY, {"value": "badly injured"}), (LEGACY, {"status": "retired"}),
    (condition("injured", None, "permanent"), {"permanence": "permanent"}),  # already permanent: no change (U-2)
])
def test_an_allowed_change(entry, fields):
    assert problem(entry, fields) is None


@pytest.mark.parametrize(("entry", "fields"), [
    ({"attribute": "outfit", "value": "a coat", "status": "approved"}, {"value": "none"}),
    ({"attribute": "item_condition", "value": "destroyed", "permanence": "permanent", "status": "approved"},
     {"status": "retired"}),
    ({"attribute": "place_condition", "value": "burned", "permanence": "permanent", "status": "approved"},
     {"validUntil": UNTIL}),
    ({"attribute": "possession", "value": "a bag", "status": "proposed", "key": "heal:x"}, {"status": "approved"}),
    ({"attribute": "ability", "value": "available", "permanence": "permanent", "status": "approved"},
     {"permanence": "temporary"}),
    ({"value": "healed", "status": "proposed"}, {"status": "approved"}),  # no attribute: not a condition
])
def test_other_attributes_keep_their_behaviour(entry, fields):
    assert problem(entry, fields) is None


# --- refused ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("entry", "fields", "code"), [
    # a heal is approved only by approve_ledger_heal
    (PROPOSED_HEAL, {"status": "approved"}, "heal_target_required"),
    (OLD_HEAL, {"status": "approved"}, "heal_target_required"),
    (condition(status="proposed"), {"status": "approved", "value": "healed"}, "heal_target_required"),
    (condition("injured", ss.UNRESOLVED_HEAL_KEY, status="proposed"), {"status": "approved"}, "reserved_key"),
    (condition("injured", "heal:anything", status="retired"), {"status": "approved"}, "reserved_key"),
    # D-I
    (ARM, {"value": "healed"}, "heal_requires_add"), (ARM, {"value": "Healed."}, "heal_requires_add"),
    (ARM, {"value": "none"}, "heal_requires_add"), (LEGACY, {"value": "repaired"}, "heal_requires_add"),
    (BLIND, {"value": "healed"}, "heal_requires_add"),  # D-I is checked before D6
    (HEAL, {"value": "injured"}, "heal_edit_refused"), (OLD_HEAL, {"value": "blind"}, "heal_edit_refused"),
    (condition(None, "cond:x"), {"value": "injured"}, "heal_edit_refused"),  # a missing value reads as a heal
    (HEAL, {"permanence": "temporary"}, "heal_permanence_refused"),  # U-1
    (HEAL, {"permanence": "scene"}, "heal_permanence_refused"),
    (HEAL, {"permanence": "permanent"}, "heal_permanence_refused"),
    (OLD_HEAL, {"permanence": "permanent"}, "heal_permanence_refused"),
    (condition("healed", "vision", "temporary"), {"permanence": "scene"}, "heal_permanence_refused"),
    (LEGACY, {"permanence": "permanent"}, "rekey_required"),
    (LEGACY_KEYED, {"permanence": "permanent"}, "rekey_required"),
    # D6 on an approved permanent condition
    (BLIND, {"validUntil": UNTIL}, "permanent_requires_heal"),
    (BLIND, {"status": "retired"}, "permanent_requires_heal"),
    (BLIND, {"permanence": "lasting"}, "permanent_requires_heal"),
    (BLIND, {"permanence": "temporary"}, "permanent_requires_heal"),
    (BLIND, {"permanence": "scene"}, "permanent_requires_heal"),
    (ENDED_BLIND, {"status": "retired"}, "permanent_requires_heal"),  # already ended: still refused (U-3)
    (ENDED_BLIND, {"validUntil": LATER}, "permanent_requires_heal"),  # a different end
    (ENDED_BLIND, {"permanence": "lasting"}, "permanent_requires_heal"),
    (condition("injured", "injury", "permanent"), {"status": "retired"}, "permanent_requires_heal"),
])
def test_a_refused_change(entry, fields, code):
    assert problem(entry, fields) == code
    assert code in rc3_ledger.LEDGER_CHANGE_MESSAGES


@pytest.mark.parametrize(("entry", "fields", "code"), [
    (BLIND, {"value": "healed", "status": "retired"}, "heal_requires_add"),  # D-I before D6
    (PROPOSED_HEAL, {"status": "approved", "permanence": "temporary"}, "heal_target_required"),
    (condition(status="proposed"), {"status": "approved", "value": "none", "permanence": "permanent"},
     "heal_target_required"),
    (HEAL, {"value": "injured", "permanence": "temporary"}, "heal_edit_refused"),
    (LEGACY, {"value": "healed", "permanence": "permanent"}, "heal_requires_add"),
    (condition("injured", "injury", "permanent"), {"permanence": "permanent", "status": "retired"},
     "permanent_requires_heal"),
])
def test_the_rules_are_checked_in_a_fixed_order(entry, fields, code):
    assert problem(entry, fields) == code


# --- the contract (TypeError) ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fields", [
    {}, None, "status", [("status", "retired")],  # T-2, and not a mapping
    {"key": "cond:other"}, {"key": "cond:left arm cut"},  # a key never changes, not even to itself
    {"decidedBy": "x"}, {"decidedByUid": "u"}, {"entityId": "C_B"}, {"attribute": "outfit"}, {"healTarget": None},
    {"status": "proposed"}, {"status": None}, {"status": "pending"}, {"status": "Approved"},  # T-1
    {"permanence": "forever"}, {"permanence": None},  # T-3
    {"value": None}, {"value": 3}, {"origin": 3}, {"origin": None}, {"detail": 3}, {"validUntil": "S04"},
    {"validUntil": ["ep1", "S04"]},
])
@pytest.mark.parametrize("entry", [ARM, {"attribute": "outfit", "value": "a coat"}])
def test_a_malformed_decision_is_a_type_error_for_every_attribute(entry, fields):
    with pytest.raises(TypeError):
        problem(entry, fields)


@pytest.mark.parametrize("entry", [None, "e1", ["condition"]])
def test_the_entry_must_be_a_mapping(entry):
    with pytest.raises(TypeError):
        problem(entry, {"status": "retired"})


def test_the_permanences_are_the_committed_ones():
    for permanence in ss.PERMANENCE:
        problem(ARM, {"permanence": permanence})  # never a TypeError


# --- purity --------------------------------------------------------------------------------------------------------------


def test_nothing_is_changed_and_the_answer_is_always_the_same():
    cases = [(BLIND, {"validUntil": copy.deepcopy(UNTIL)}), (HEAL, {"permanence": "temporary"}),
             (ARM, {"detail": "deep", "validUntil": None}), (LEGACY, {"permanence": "permanent"})]
    for entry, fields in cases:
        before = copy.deepcopy((entry, fields))
        first, second = problem(entry, fields), problem(entry, fields)
        assert first == second and (entry, fields) == before


def test_every_code_has_its_message():
    assert set(rc3_ledger.LEDGER_CHANGE_MESSAGES) == {
        "heal_target_required", "reserved_key", "heal_requires_add", "heal_edit_refused", "heal_permanence_refused",
        "rekey_required", "permanent_requires_heal"}
    assert all(isinstance(m, str) and m for m in rc3_ledger.LEDGER_CHANGE_MESSAGES.values())
    assert rc3_ledger.LEDGER_CHANGE_FIELDS == ("status", "value", "detail", "permanence", "validUntil", "origin")
