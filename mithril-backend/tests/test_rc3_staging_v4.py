"""SA-P3: the constrained staging prompt and schema v4 (design §6.5.3 and §6.5.4, AM-3; spec §6 P3).

v4 is opt-in only (``staging_bundle(..., constrained_v4=True)``): the direction job keeps v3 until SA-P4. The base
templates, the 20 v3 templates and every existing lock entry are unchanged; v4 adds 20 ``*_constrained_v4`` templates.
The dry runs here are offline (committed synthetic fixtures; the original export only locally). $0: nothing calls a
provider or Firestore.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from itertools import product
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from app.prompts import rc3_staging as sp
from app.prompts.registry import ALL_PROMPT_TEMPLATES, ENGLISH_TEMPLATES
from tests import rc4_e1_support as s
from tests.test_rc3_staging_schema_budget import FULL

BACKEND = Path(__file__).resolve().parents[1]
LOCK = json.loads((BACKEND / "prompts.lock.json").read_text())
# The 104 lock entries before P3 (prompts.lock.json at 6dac61e5), canonical JSON: every one must stay byte-identical.
# One conscious change since (owner decision R-2, 2026-11-18): image_reference_roles v4 -> v5 adds the next_shot role.
# With that entry put back to v4 (hash 5be989f7c28f) the digest is the original 87ef2920f685…, so nothing else moved.
PRE_P3_LOCK_DIGEST = "4f9a15ad0f2a137c78bd7b1ec1d96a400331beec3af8ffe208be640a8fb5417e"
BASES = [*sp._STAGING_BASES, *sp.WORLD_STAGING_PROMPTS.values(), *sp.EXPRESSION_STAGING_PROMPTS.values()]
CORRIDOR_WORDS = ("corridor", "hallway", "stairs", "복도", "계단")
ORIGINALS = os.environ.get("RC4_E1_ORIGINAL_FIXTURES")


def _v4_schema() -> dict[str, Any]:
    return sp.staging_bundle(**FULL, constrained_v4=True)[1]


def _v3_schema() -> dict[str, Any]:
    return sp.staging_bundle(**FULL, constrained=True)[1]


# --- completing a fixture: what it does not model gets a schema-valid placeholder; what it has is never changed ----
def _types(schema: dict[str, Any]) -> list[Any]:
    kind = schema.get("type")
    return kind if isinstance(kind, list) else [kind]


def _fits(value: Any, schema: dict[str, Any]) -> bool:
    if "enum" in schema:
        return value in schema["enum"]
    checks = {"null": value is None, "object": isinstance(value, dict), "array": isinstance(value, list),
              "string": isinstance(value, str), "boolean": isinstance(value, bool),
              "number": isinstance(value, (int, float)) and not isinstance(value, bool),
              "integer": isinstance(value, int) and not isinstance(value, bool)}
    return any(checks.get(kind, False) for kind in _types(schema))


def _placeholder(schema: dict[str, Any]) -> Any:
    if "anyOf" in schema:
        if any("null" in _types(b) for b in schema["anyOf"]):
            return None
        return _placeholder(schema["anyOf"][0])
    if "enum" in schema:
        return schema["enum"][0]
    kinds = _types(schema)
    if "null" in kinds:
        return None
    if "object" in kinds or "properties" in schema:
        return _complete({}, schema)
    if "array" in kinds:
        return _complete([], schema)
    if "number" in kinds or "integer" in kinds:
        return schema.get("minimum", 0)
    if "boolean" in kinds:
        return False
    return "x" * schema.get("minLength", 0)


def _complete(value: Any, schema: dict[str, Any]) -> Any:
    if "anyOf" in schema:
        if value is None:
            return None
        return _complete(value, next((b for b in schema["anyOf"] if _fits(value, b)), schema["anyOf"][0]))
    if isinstance(value, dict) and ("properties" in schema or "object" in _types(schema)):
        out = dict(value)
        for name in schema.get("required", []):
            out.setdefault(name, _placeholder(schema["properties"][name]))
        return {k: _complete(v, schema["properties"][k]) if k in (schema.get("properties") or {}) else v
                for k, v in out.items()}
    if isinstance(value, list) and "items" in schema:
        out = [_complete(v, schema["items"]) for v in value]
        while len(out) < schema.get("minItems", 0):
            out.append(_placeholder(schema["items"]))
        return out
    return value


def _errors(reply: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    return [f"{list(e.absolute_path)}: {e.message[:120]}"
            for e in Draft202012Validator(schema).iter_errors(_complete(copy.deepcopy(reply), schema))]


def _keys(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node.get("properties") or {}) | {k for v in node.values() for k in _keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in _keys(v)}
    return set()


# --- 1. the lockfile -------------------------------------------------------------------------------------------------
# W-1 (2026-11-19, owner "Ya, mulai W-1"): three later templates (05 and 06 with the room block), outside P3's scope.
W1_ROOM_TEMPLATES = {"rc3_storyboard_room", "rc3_video_request_room", "rc3_video_request_neighbours_room"}
# Audit RC3-01 (2026-11-20, owner "Approve as recommended"): the span tagging prompt, a new sibling of the A2 chunk prompts.
RC3_01_TEMPLATES = {"id_converter_span_tagging"}
# Merge of sandbox stages 2-5 (#1057): #1037's on-screen text read, added after P3.
# Stage 6: #1044's music brief.
SANDBOX_MERGE_TEMPLATES = {"rc3_scene_text_read", "rc3_music_brief"}
# Step 4 (2026-11-25, STEP4_FINAL_QUALITY_REPORT.md): the reading of 03 and the editor pass over it, off by default.
STEP4_TEMPLATES = {"rc3_direction_reading", "rc3_direction_editor", "rc3_direction_editor_takes"}
# E-02 (D9, 2026-11-30): each 03 template with the cited-source block, chosen only with its switch on (off by default).
E02_TEMPLATES = {"rc3_direction_source", "rc3_direction_one_framing_source", "rc3_direction_budget_source",
                 "rc3_direction_one_framing_budget_source", "rc3_direction_reading_source"}
# #1059: the meaning review of a script (07).
SEMANTIC_REVIEW_TEMPLATES = {"rc3_semantic_review"}
# #1071: the instruction for a sheet redraw that edits the current picture.
SHEET_EDIT_TEMPLATES = {"rc3_sheet_edit"}
# #1072: the label of a PD correction and the rule drafted from accepted corrections; #1073: the eval's case draft,
# answer and grade. Both arrived with the 2026-12-02 sandbox merge (7142579e) without a line here.
CORRECTION_TEMPLATES = {"rc3_correction_label", "rc3_rule_draft"}
EVAL_TEMPLATES = {"rc3_eval_case_draft", "rc3_eval_answer", "rc3_eval_grade"}
# SC-2 / E-01 (owner decision E12, 2026-12-03; from 3153c3bf): the BLOCKING rules on each v4 template, off everywhere.
SC2_BLOCKING_TEMPLATES = {f"{b.id}_constrained_v4_blocking" for b in BASES}
# E-04 (S3-206; CD-61): the Step 3 package's block on each 03 template (with and without E-02's source block), each v4
# staging template (with and without SC-2's blocking rules) and both 05 templates; off everywhere.
_E04_03 = ("rc3_direction", "rc3_direction_one_framing", "rc3_direction_budget", "rc3_direction_one_framing_budget",
           "rc3_direction_reading")
E04_STEP3_TEMPLATES = (
    {f"{t}_step3" for t in _E04_03} | {f"{t}_source_step3" for t in _E04_03}
    | {f"{b.id}_constrained_v4_step3" for b in BASES} | {f"{b.id}_constrained_v4_blocking_step3" for b in BASES}
    | {"rc3_storyboard_step3", "rc3_storyboard_room_step3"}
)
# PV12-F2b (CD-92): the CONDITIONS THAT CONTINUE block on each v4 staging template, with and without SC-2's blocking
# rules and E-04's Step 3 block; off everywhere.
F2B_CONDITIONS_TEMPLATES = {
    f"{b.id}_constrained_v4{blocking}{step3}_conditions"
    for b in BASES for blocking in ("", "_blocking") for step3 in ("", "_step3")}
# #1077 P3: the candidate 02 texts, sent only on the Sandbox for a project that names one.
CANDIDATE_TEMPLATES = {"rc3_adaptation_script_cand_no_purpose_rules", "rc3_adaptation_script_canon_cand_no_purpose_rules"}
# CD-106: the 05 and 06 templates with the shot_facts block (the four 05 bases, with and without the room block and
# E-04's looks block, and the four 06 bases); off everywhere.
CD106_FACTS_TEMPLATES = {
    *(f"rc3_storyboard{room}{step3}_facts" for room in ("", "_room") for step3 in ("", "_step3")),
    *(f"rc3_video_request{n}{r}_facts" for n in ("", "_neighbours") for r in ("", "_room")),
}
# CD-110: the four 05 facts templates with STAGING's framing block; only with rc3_step45_consistency_enabled (off).
CD110_FRAMING_TEMPLATES = {f"rc3_storyboard{room}{step3}_facts_framing" for room in ("", "_room") for step3 in ("", "_step3")}
# S2-A fix pass M-4: the eight 05 facts templates (with and without framing) and the four 06 facts templates with the
# door-block block; only with rc3_step5_request_fixes_enabled (off).
S2A_BLOCKING_TEMPLATES = {f"{t}_doorblock" for t in CD106_FACTS_TEMPLATES | CD110_FRAMING_TEMPLATES}
# Fact authority Slice 5 (2026-12-14): the hard visual fact check of a keyframe (rc4_visual_facts, a vision prompt with
# its own version, which its calibration is stamped with); only with rc4_visual_facts_enabled (off).
SLICE5_VISUAL_FACTS_TEMPLATES = {"rc4_visual_facts"}
# Hands off the door (#1128, 2026-12-14): each door-block template (above) with the hands-off block, taken only when the
# facts carry ``blocked_with``; only with rc3_door_hands_off_enabled (off).
HANDS_OFF_TEMPLATES = {f"{t}_handsoff" for t in S2A_BLOCKING_TEMPLATES}
# #1122: the English sibling of each template with a language block, sent only for a project that writes in English.
ENGLISH_1122_TEMPLATES = {t.id for t in ENGLISH_TEMPLATES.values()} | {
    "id_converter_glossary_en", "id_converter_glossary_source_facts_en", "id_converter_glossary_source_facts_places_en",
}
# #1147: the 02 templates with the must-have rule, and their English siblings; chosen only when the contract has points.
MUST_HAVE_TEMPLATES = {
    f"rc3_adaptation_script{canon}_must_have{en}" for canon in ("", "_canon") for en in ("", "_en")}
# #1079 T1 (sandbox): the offline optimizer's reflector, merge and conflict check (scripts/rc3_optimizer); no job sends
# them. Sandbox registered them without listing them here (this test failed on origin/sandbox 333534d59); added at the
# 2026-12-16 sandbox sync.
OPTIMIZER_TEMPLATES = {"rc3_opt_reflect", "rc3_opt_merge", "rc3_opt_conflict"}
# OpenAI migration Stream B (2026-12-17): the narrative plan's analysis and repair prompts and the four 02 templates that
# follow the plan, the two with the must-have rule since 2026-12-28 (their English siblings are in ENGLISH_1122_TEMPLATES); only with rc4_narrative_plan_enabled (off).
NARRATIVE_TEMPLATES = {
    "rc4_narrative_analysis", "rc4_narrative_repair", "rc3_adaptation_script_narrative", "rc3_adaptation_script_canon_narrative",
    "rc3_adaptation_script_must_have_narrative", "rc3_adaptation_script_canon_must_have_narrative",
}
# Production overhaul (2026-12-18): the Story Reasoning review of the whole plan after Direction (Gemini 4 Neon); only
# with rc3_story_reasoning_enabled (off).
STORY_REASONING_TEMPLATES = {"rc4_story_reasoning"}
CHARACTER_CARDS_TEMPLATES = {"rc3_character_cards"}  # owner decision 2026-12-19: Step 3's cards filled from the story
PLACE_PLAN_TEMPLATES = {"rc3_place_plan"}  # owner decision 2026-12-19: the places worked out from the script
FIRST_VIEWER_TEMPLATES = {"rc4_first_viewer_watch", "rc4_first_viewer_compare"}  # Step 6 story audit, 2026-12-19
MUSIC_FEELINGS_TEMPLATES = {"rc4_music_feelings"}  # Step 7 music by feeling, 2027-01-01
CLOSE_LOOK_TEMPLATES = {"rc4_close_look_find", "rc4_close_look"}  # the same audit: a drawn picture looked at enlarged
ROOM_CHECK_TEMPLATES = {"rc3_room_check"}  # 2026-12-20: a drawn picture of a place looked at against its plan
END_AIM_TEMPLATES = {"rc4_end_picture_aim"}  # 2026-12-20: what a camera that moves closer ends on
LATER_TEMPLATES = (
    END_AIM_TEMPLATES | ROOM_CHECK_TEMPLATES | PLACE_PLAN_TEMPLATES | FIRST_VIEWER_TEMPLATES | CLOSE_LOOK_TEMPLATES | MUSIC_FEELINGS_TEMPLATES |
    STORY_REASONING_TEMPLATES | ENGLISH_1122_TEMPLATES | OPTIMIZER_TEMPLATES | NARRATIVE_TEMPLATES | W1_ROOM_TEMPLATES | RC3_01_TEMPLATES | SANDBOX_MERGE_TEMPLATES | STEP4_TEMPLATES | E02_TEMPLATES
    | SEMANTIC_REVIEW_TEMPLATES | SHEET_EDIT_TEMPLATES | CORRECTION_TEMPLATES | EVAL_TEMPLATES | SC2_BLOCKING_TEMPLATES
    | E04_STEP3_TEMPLATES | CANDIDATE_TEMPLATES | F2B_CONDITIONS_TEMPLATES | CD106_FACTS_TEMPLATES
    | CHARACTER_CARDS_TEMPLATES | CD110_FRAMING_TEMPLATES | S2A_BLOCKING_TEMPLATES | SLICE5_VISUAL_FACTS_TEMPLATES | HANDS_OFF_TEMPLATES | MUST_HAVE_TEMPLATES
)
# Entries changed on purpose after P3, as they were before the change, so the digest below still proves that nothing
# else moved. Audit RC3-02 (2026-11-20): the 02 prompts gained the purpose block.
PRE_P3_ENTRIES_CHANGED_LATER: dict[str, dict[str, str]] = {
    "rc3_adaptation_script": {"hash": "06f0c700c1fb", "version": "v2"},
    "rc3_adaptation_script_canon": {"hash": "6ae0b321014d", "version": "v1"},
    # Merge of sandbox stage 6 (#1057): 01 took sandbox's PD wording.
    "rc3_story_understanding": {"hash": "085d18e21911", "version": "v4"},
    "rc3_story_understanding_canon": {"hash": "1dd14dc3f441", "version": "v1"},
    # PD prompt edit 2026-12-04: 00_common, 03, 05, 06 reworded.
    "rc3_direction": {"hash": "e842a8952e9b", "version": "v2"},
    "rc3_direction_budget": {"hash": "0557cc584e93", "version": "v1"},
    "rc3_direction_one_framing": {"hash": "7c2fd38c2f00", "version": "v1"},
    "rc3_direction_one_framing_budget": {"hash": "4b6f8a208634", "version": "v1"},
    "rc3_storyboard": {"hash": "9dc4557c6e36", "version": "v2"},
    "rc3_video_request": {"hash": "6feecf335be6", "version": "v2"},
    "rc3_video_request_neighbours": {"hash": "973179a7de2e", "version": "v1"},
}


def test_the_lock_adds_exactly_twenty_v4_entries_and_keeps_every_existing_entry_byte_identical():
    v4 = {k: e for k, e in LOCK.items() if k.endswith("_constrained_v4")}
    rest = {k: e for k, e in LOCK.items() if k not in v4 and k not in LATER_TEMPLATES}
    rest = {**rest, **PRE_P3_ENTRIES_CHANGED_LATER}
    # E1d run 3 follow-up (owner O-1): v4.1, the stopped-close door rule. v4.2 (2026-11-18): the four fidelity lines.
    assert LATER_TEMPLATES <= set(LOCK)
    assert len(LOCK) == 124 + len(LATER_TEMPLATES) and len(v4) == 20 and {e["version"] for e in v4.values()} == {"v4.2"}
    assert hashlib.sha256(json.dumps(rest, sort_keys=True).encode()).hexdigest() == PRE_P3_LOCK_DIGEST
    assert {k.removesuffix("_constrained_v4") for k in v4} == {b.id for b in BASES}
    assert all(LOCK[f"{b.id}_constrained"]["version"] == "v3" for b in BASES)
    assert {t.id: {"version": t.version, "hash": t.content_hash} for t in ALL_PROMPT_TEMPLATES} == LOCK


# --- 2. rule 1, replaced exactly once in all 20 bases; bases and v3 untouched ---------------------------------------
@pytest.mark.parametrize("base", BASES, ids=lambda b: b.id)
def test_rule_1_is_replaced_exactly_once_and_the_base_and_v3_are_untouched(base):
    text = base.render()
    assert text.count(sp.RC3_RULE1_GEOGRAPHY) == 1
    v4 = sp.CONSTRAINED_V4_STAGING_PROMPTS[base.id]
    assert (v4.id, v4.version) == (f"{base.id}_constrained_v4", "v4.2")
    assert v4.render() == text.replace(sp.RC3_RULE1_GEOGRAPHY, sp.RC3_RULE1_GEOGRAPHY_V4) + "\n\n" + sp.RC3_CONSTRAINED_TEXT_V4
    assert sp.RC3_RULE1_GEOGRAPHY not in v4.render()
    v3 = sp.CONSTRAINED_STAGING_PROMPTS[base.id]
    assert v3.version == "v3" and v3.render() == text + "\n\n" + sp.RC3_CONSTRAINED_TEXT


# --- 3. boundary and physical-world constraints in the v4 text ------------------------------------------------------
def test_v4_keeps_the_owner_s_boundary_text_verbatim_sa_d2():
    owner = next(line for line in sp.RC3_CONSTRAINED_TEXT.splitlines() if '"boundary": true' in line)
    assert owner in sp.RC3_CONSTRAINED_TEXT_V4.splitlines()
    assert "A character in a boundary zone is inside the room" in sp.RC3_CONSTRAINED_TEXT_V4
    assert "never a place to stand" in sp.RC3_CONSTRAINED_TEXT_V4


# --- E1d run 3 follow-up (owner decisions, 2026-11-17): a door stopped by a foot is never closed first --------------
# Run 3's S03 staged close (to "closed"), then block: the engine refused the block, then the unblock and the close. The
# fix is the prompt's; the engine's door rules are unchanged (the guard test below).
DOORS_BULLET = ('- Doors are open, ajar or closed. open and close take to: the position they leave the door in (close '
                'with to "ajar" leaves it ajar). A foot or hand holding a door is block (actor by the door, target: the '
                'opening id; the door must not be closed): the door is held ajar and nobody moves. unblock ends it. '
                'Nobody passes a door that is not open.')
STOPPED_CLOSE = "- A door stopped by a foot or hand is never closed first."
STOPPED_CLOSE_EXAMPLE = "  For example: shot 1: close (actor: the one inside, target: the door's opening id, to: \"ajar\")"


@pytest.mark.parametrize("base", BASES, ids=lambda b: b.id)
def test_the_stopped_close_rule_and_its_example_appear_once_in_every_v4_prompt_and_never_in_v3(base):
    lines = sp.CONSTRAINED_V4_STAGING_PROMPTS[base.id].render().splitlines()
    rule = [i for i, line in enumerate(lines) if line.startswith(STOPPED_CLOSE)]
    example = [i for i, line in enumerate(lines) if line.startswith(STOPPED_CLOSE_EXAMPLE)]
    assert len(rule) == 1 and len(example) == 1
    assert lines[rule[0] - 1] == DOORS_BULLET and example[0] == rule[0] + 1  # directly after the unchanged Doors bullet
    assert STOPPED_CLOSE not in sp.CONSTRAINED_STAGING_PROMPTS[base.id].render()


def test_the_stopped_close_rule_states_the_approved_order():
    lines = sp.RC3_CONSTRAINED_TEXT_V4.splitlines()
    rule = next(line for line in lines if line.startswith(STOPPED_CLOSE))
    steps = [rule.index(x) for x in ('close with to "ajar"', "then block", 'unblock, then close with to "closed"')]
    assert steps == sorted(steps)
    assert 'Never stage close with to "closed" before the block, and never block a closed door.' in rule
    assert "even when it first says the door was shut and then corrects itself" in rule
    example = next(line for line in lines if line.startswith(STOPPED_CLOSE_EXAMPLE))
    steps = [example.index(x) for x in ('to: "ajar")', "then block", "Shot 2: unblock", CLOSER, "exit")]
    assert steps == sorted(steps)
    assert 'close (to: "closed")' not in example  # v4.2 (F1-D1 B): the final close names its actor
    assert DOORS_BULLET in lines  # the Doors bullet is verbatim


# --- v4.2 (owner decisions U2-D7, U2-O1 C, F1-D1 B, F2-D1 B, V42-D1, 2026-11-18; V42_CHECKLIST.md §1) -----------------
# Four lines in the v4-only block: the base text and v3 are untouched (the lock test above pins the 104 others).
CLOSER = 'close (actor: whoever the source says shuts the door, often the one inside; to: "closed")'
P1_DESCRIPTIONS = ("- initial_state gives each object it lists its description: copy it into entry exactly. Never "
                   "re-describe an object initial_state gives.")
P2_REPAIR = ("- When the input has violations (a repair), change only what they name. Copy every description, name and "
             "other text from previous_reply exactly, unless a violation is about it.")
P4_REACH = ("- When the source has someone take, use or hand over an object they cannot reach, stage a move to it "
            "first, then the action. Never leave the action out.")
START_ENTRY = "- Start entry from initial_state and keep it, unless something in this scene changes it."
PROP_RULE = "- A prop is in a zone, or held (holder, and carry: hand;"


@pytest.mark.parametrize("base", BASES, ids=lambda b: b.id)
def test_the_v42_lines_appear_once_each_in_every_v4_prompt_where_approved_and_never_in_v3(base):
    lines = sp.CONSTRAINED_V4_STAGING_PROMPTS[base.id].render().splitlines()
    for line in (P1_DESCRIPTIONS, P2_REPAIR, P4_REACH):
        assert lines.count(line) == 1, line
    assert sum(CLOSER in line for line in lines) == 1
    # P-1 directly after "Start entry…"; P-4 directly after the prop rule; P-2 the block's last line.
    assert lines[lines.index(P1_DESCRIPTIONS) - 1] == START_ENTRY
    assert lines[lines.index(P4_REACH) - 1].startswith(PROP_RULE)
    assert lines[-1] == P2_REPAIR
    v3 = sp.CONSTRAINED_STAGING_PROMPTS[base.id].render()
    assert not any(x in v3 for x in (P1_DESCRIPTIONS, P2_REPAIR, P4_REACH, CLOSER))
    assert not any(x in base.render() for x in (P1_DESCRIPTIONS, P2_REPAIR, P4_REACH, CLOSER))


def _s03_after_ref_s02(s03: dict[str, Any]) -> dict[str, Any]:
    r02 = v2.evaluate_scene(s.scene_input(s.ref_s02(), "S02_MEETING", release="all"), None)
    return v2.evaluate_scene(s.scene_input(s03, "S03_WARNING", release="none"), r02["effectiveExit"])


def test_the_engine_still_refuses_a_full_close_before_the_block_and_accepts_the_approved_order():
    run3 = s.ref_s03()  # run 3's sequence: close to "closed", block; unblock, close to "closed", exit
    run3["scene"]["shots"][0]["events"][0]["to"] = "closed"
    run3["scene"]["shots"][1]["events"][1]["to"] = "closed"
    result = _s03_after_ref_s02(run3)
    assert result["status"] == "review"
    assert sorted(f["rule"] for f in result["findings"]) == ["ALREADY_CLOSED", "BLOCK_CLOSED_DOOR", "NOT_BLOCKING"]
    approved = _s03_after_ref_s02(s.ref_s03())  # close to "ajar", block; unblock, close, exit
    assert approved["status"] == "accepted" and approved["findings"] == []
    assert approved["states"][1]["openings"]["obj_door"] == {"position": "ajar", "blockedBy": s.VISITOR}
    assert approved["effectiveExit"]["openings"]["obj_door"] == {"position": "closed", "blockedBy": None}


@pytest.mark.parametrize("base", BASES, ids=lambda b: b.id)
def test_the_v4_prompt_names_no_corridor_and_never_offers_owner_instruction_m32_m55(base):
    text = sp.CONSTRAINED_V4_STAGING_PROMPTS[base.id].render().lower()
    assert not any(word in text for word in CORRIDOR_WORDS)
    assert "owner_instruction" not in text


def test_v4_states_every_approved_rule_it_carries():
    text = sp.RC3_CONSTRAINED_TEXT_V4
    for needle in ("room_context.adjacent", "room_context.openings", "block", "unblock", "carry", "contained_in",
                   "set_condition", "movement", "source_refs", "first in its shot", "never in a continuous shot",
                   "Never put an emotion in conditions", "Nobody passes a door that is not open"):
        assert needle in text, needle
    reasons = text.split("reason is one of", 1)[1].split("A reblock never", 1)[0]
    assert all(reason in reasons for reason in sp.V4_REBLOCK_REASONS) and "owner_instruction" not in reasons


def test_no_side_field_is_offered_m33():
    assert not ({"side", "boundary_side"} & _keys(_v4_schema()))


# --- 4. the schema against the REF graphs and run 2's replies --------------------------------------------------------
def _as_reply(graph: dict[str, Any]) -> dict[str, Any]:
    """A REF graph as a staging reply. REF is an engine fixture: its reblock has no actor, which the engine never
    reads. The staging schema requires a string actor on every event (v3 too; run 1 wrote the moved character, run 2
    "system"), so the reblock gets the first character it moves. Nothing else is changed."""
    graph = copy.deepcopy(graph)
    for shot in graph["scene"]["shots"]:
        for event in shot["events"]:
            if event["verb"] == "reblock" and event.get("actor") is None:
                event["actor"] = (event.get("characters") or [{}])[0].get("entity_id", "")
    return {"status": "ready", "issues": [], **graph}


@pytest.mark.parametrize("ref", ["s02", "s03"])
def test_the_ref_graphs_validate_against_the_v4_schema(ref):
    graph = {"s02": s.ref_s02, "s03": s.ref_s03}[ref]()
    assert _errors(_as_reply(graph), _v4_schema()) == []


@pytest.mark.parametrize("which", ["first", "second"])
def test_run_2_s03_repair_replies_validate_against_v3_and_v4(which):
    reply = s.run("run2_S03_repair")[which]
    assert _errors(reply, _v3_schema()) == [] and _errors(reply, _v4_schema()) == []


@pytest.mark.parametrize("label", ["run1", "run2"])
def test_e1d_run_replies_validate_against_v3_and_v4(label):
    for scene_id, record in s.run(label).items():
        graph = record.get("graph")
        if graph:
            assert _errors(graph, _v3_schema()) == [], scene_id
            assert _errors(graph, _v4_schema()) == [], scene_id


def test_v4_fields_with_the_wrong_shape_are_refused():
    scene = _v4_schema()["properties"]["scene"]["properties"]
    part = scene["entry"]["properties"]["characters"]["items"]["properties"]["conditions"]["items"]
    assert list(Draft202012Validator(part).iter_errors({"text": "drowsy", "until": None}))  # an entry part needs a kind
    assert not list(Draft202012Validator(part).iter_errors({"text": "drowsy", "kind": "temporary", "until": "action"}))
    event = scene["shots"]["items"]["properties"]["events"]["items"]["properties"]["conditions"]["anyOf"][1]["items"]
    # set_condition writes temporary parts only: a kind there is refused.
    assert list(Draft202012Validator(event).iter_errors({"text": "a cast", "until": None, "kind": "physical"}))


# --- 5. M62 and M81, schema side -----------------------------------------------------------------------------------
def test_carry_containment_and_a_carry_change_are_expressible_m62():
    graph = s.graph("S03_WARNING", [s.char(s.HOST, "z_door")], [
        s.shot("SH010", [s.ev("pick_up", s.HOST, target="p_host_bag", carry="hand", refs=["P0074"])], kind="scene_change"),
    ], props=[{"prop_id": "p_host_bag", "description": "a bag", "zone": None, "holder": s.HOST, "carry": "worn",
               "contained_in": None, "condition": ""},
              {"prop_id": "I_HOST_PHONE", "description": "a phone", "zone": None, "holder": None, "carry": None,
               "contained_in": "p_host_bag", "condition": ""}])
    assert _errors({"status": "ready", "issues": [], **graph}, _v4_schema()) == []


def test_condition_parts_are_typed_and_emotions_are_not_conditions_m81():
    character = _v4_schema()["properties"]["scene"]["properties"]["entry"]["properties"]["characters"]["items"]
    part = character["properties"]["conditions"]["items"]
    assert part["required"] == ["text", "kind", "until"] and set(part["properties"]) == {"text", "kind", "until"}
    assert "emotion belongs to the performance" in sp.RC3_CONSTRAINED_TEXT_V4
    kinds = sp.RC3_CONSTRAINED_TEXT_V4.split("kind is", 1)[1].split("Never put an emotion", 1)[0]
    assert all(k in kinds for k in sp.V4_CONDITION_KINDS)


# --- 6. the vocabulary equals the engine's ---------------------------------------------------------------------------
def test_the_v4_vocabulary_equals_the_engine_s():
    assert sp.V4_POSTURES == v2.POSTURES and sp.V4_MOVEMENTS == v2.MOVEMENTS and sp.V4_CARRY == v2.CARRY
    assert sp.V4_CONDITION_KINDS == v2.CONDITION_KINDS and sp.V4_UNTIL == v2.UNTIL
    assert set(sp.V4_DOOR_POSITIONS) == set(v2.POSITIONS)
    assert set(sp.V4_SOURCED_VERBS) == v2.S1_VERBS
    assert set(sp.V4_REBLOCK_REASONS) == set(sg.REBLOCK_REASONS) - {"owner_instruction"}
    assert "blocking" in sp.V4_INTERACTION_KINDS and set(sp.INTERACTION_KINDS) < set(sp.V4_INTERACTION_KINDS)


def test_every_v4_schema_verb_is_known_to_the_engine():
    for flags in product([False, True], repeat=8):
        verbs = sp.staging_bundle(*flags, constrained_v4=True)[1]["properties"]["scene"]["properties"]["shots"][
            "items"]["properties"]["events"]["items"]["properties"]["verb"]["enum"]
        assert set(sp.V4_VERBS) <= set(verbs) <= set(sg.VERBS) | set(sg.CONSTRAINED_VERBS) | set(sp.V4_VERBS)
    graph = s.graph("S02_MEETING", [s.char(s.HOST, "z_bed", posture="lying")], [
        s.shot("SH004", [s.ev("set_condition", s.HOST, refs=["P0036"], conditions=[{"text": "drowsy", "until": "action"}])],
               kind="scene_change")])
    results = v2.evaluate_episode([s.scene_input(graph, "S02_MEETING", release="all")])["scenes"]
    results += s.ref_episode()["scenes"]
    assert not [f for r in results for f in r["findings"] if f["rule"] == "UNKNOWN_VERB"]


# --- opt-in only: production stays on v3 -----------------------------------------------------------------------------
def test_v4_is_reached_only_through_the_explicit_opt_in():
    import ast

    for flags in product([False, True], repeat=8):
        for constrained in (False, True):
            assert not sp.staging_bundle(*flags, constrained=constrained)[0].id.endswith("_constrained_v4")
        assert sp.staging_bundle(*flags, constrained_v4=True)[0].id.endswith("_constrained_v4")
    for path in (BACKEND / "app/core/rc3_staging.py", BACKEND / "app/config.py"):
        assert "constrained_v4" not in path.read_text(), path
    # SA-P4 P4-C-7b (owner-approved amendment, decision B11): the direction worker asks for the v4 bundle in exactly one
    # place, the v4 branch of ``_stage``, which runs only with ``rc3_constrained_staging_v4_enabled`` on.
    worker = (BACKEND / "app/workers/handlers/rc3_direction_generation.py").read_text()
    assert worker.count("constrained_v4") == 1
    tree = ast.parse(worker)
    stage = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_stage")
    key = next(n for n in ast.walk(stage) if isinstance(n, ast.Constant) and n.value == "constrained_v4")
    branch = next(n for n in ast.walk(stage) if isinstance(n, ast.If) and any(key in list(ast.walk(b)) for b in n.body))
    assert ast.unparse(branch.test) == "v4"
    assert "v4 = settings.rc3_constrained_staging_v4_enabled" in ast.unparse(stage)


# --- 7. the offline dry run: v4 payloads with room_context_v2 -------------------------------------------------------
def _dry_run(folder: Path) -> list[tuple[str, str, dict[str, Any]]]:
    """SA-P4: the v4 chain. Each stored staging is evaluated against the previous scene's effective exit, and the next
    payload's ``initial_state`` is ``initial_state_v2`` of that verified exit, never staging's own end state."""
    load = lambda name: json.loads((folder / name).read_text())  # noqa: E731
    rooms, scenes = load("bible_rooms.json"), load("script_scenes.json")
    build = v2.constrained_for_v4(rooms)
    out = []
    for label, staging in load("stored_stagings.json").items():
        previous_state, last = None, None
        for scene in scenes:
            graph = (staging.get(scene["scene_id"]) or {}).get("graph")
            shots = list((sg._scene(graph).get("shots") or []) if graph else [])
            constrained = build(scene, previous_state, last, "main")
            release = constrained["initial_state"]["release"]
            room = rooms.get(scene.get("location_ref"))
            assert constrained["initial_state"] == v2.initial_state_v2(previous_state, release, room)
            payload = rc3_staging.staging_payload(scene, shots, [], [], previous_state, with_time=True,
                                                  constrained=constrained)
            out.append((label, scene["scene_id"], payload))
            if graph:
                previous_state = v2.evaluate_scene(
                    {"sceneId": scene["scene_id"], "graph": graph, "room": v2.derive_room(room),
                     "beats": scene.get("beats"), "release": release, "decisionContinuous": release == "none"},
                    previous_state)["effectiveExit"]
            last = scene
    return out


def _check_dry_run(folder: Path, rooms: dict[str, Any]) -> list[tuple[int, str, list[str]]]:
    """Every v4 payload carries ``room_context_v2`` with no corridor word. Returns the payloads whose ``initial_state``
    names a corridor zone: with ``initial_state_v2`` from the effective exit (SA-P4; M72's second half), none does."""
    payloads = _dry_run(folder)
    labels = list(json.loads((folder / "stored_stagings.json").read_text()))
    assert len(payloads) == 15
    leaks = []
    for label, scene_id, payload in payloads:
        place = next(sc["location_ref"] for sc in json.loads((folder / "script_scenes.json").read_text())
                     if sc["scene_id"] == scene_id)
        assert payload["room_context"] == v2.room_context_v2(rooms.get(place)), (label, scene_id)
        if payload["room_context"] is not None:
            assert [a["space_id"] for a in payload["room_context"]["adjacent"]] == ["ext_z_door"]
        room_text = json.dumps(payload["room_context"], ensure_ascii=False).lower()
        assert not any(word in room_text for word in ("corridor", "hallway", "stairs")), (label, scene_id)
        assert "previous_state" not in payload
        zones = sorted({str(c.get("zone")) for c in (payload["initial_state"] or {}).get("characters") or []
                        if any(word in str(c.get("zone")).lower() for word in ("corridor", "hallway", "stairs"))})
        if zones or any(w in json.dumps(payload["initial_state"], ensure_ascii=False).lower() for w in CORRIDOR_WORDS):
            leaks.append((labels.index(label), scene_id, zones))
    return leaks


# SA-P3 pinned one gap here: the fifth stored staging's S02 staged a character into ``z_corridor``, and the v1
# ``initial_state`` passed that zone into S03. SA-P4's ``initial_state_v2`` reads the verified effective exit, where
# the unmapped zone was never applied: the gap is closed (``test_the_closed_leak_was_staging_s_own_claim``).
KNOWN_INITIAL_STATE_LEAKS: list[tuple[int, str, list[str]]] = []


def test_the_closed_leak_was_staging_s_own_claim():
    staging = s.load("stored_stagings.json")["stored_e"]
    claim = sg.end_state(staging["S02_MEETING"]["graph"])  # what the v1 chain handed to S03
    assert "corridor" in json.dumps(claim).lower()
    s03 = next(p for label, scene_id, p in _dry_run(s.FIX) if label == "stored_e" and scene_id == "S03_WARNING")
    assert "corridor" not in json.dumps(s03["initial_state"]).lower()


def test_offline_dry_run_on_the_synthetic_fixtures():
    assert _check_dry_run(s.FIX, s.load("bible_rooms.json")) == KNOWN_INITIAL_STATE_LEAKS
    template = sp.staging_bundle(**FULL, constrained_v4=True)[0]
    assert template.id.endswith("_constrained_v4")
    assert not any(word in template.render().lower() for word in CORRIDOR_WORDS)


@pytest.mark.skipif(not ORIGINALS, reason="local only: the original sandbox export is not committed")
def test_offline_dry_run_on_the_original_export_local_only():
    folder = Path(ORIGINALS)
    assert _check_dry_run(folder, json.loads((folder / "bible_rooms.json").read_text())) == KNOWN_INITIAL_STATE_LEAKS
