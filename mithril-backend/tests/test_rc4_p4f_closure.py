"""RC4 SA-P4 P4-F closure guard (P0 specification §3.3: a test fails if any v1 walk runs on a stamped graph).

Three parts that complement each other:
1. **Inventory** (``tests.rc4_p4f_inventory``, AST): every function of ``app`` that reads scene-graph state, directly or
   through a call chain, is discovered automatically. ``CLASSIFICATION`` must name exactly the discovered set: a new
   state-reading function, or one that no longer reads state, fails until it is classified.
2. **Rules per class** (AST): a v2 reader shows its dispatch (the stamp check and ``sg._v2`` in itself, in a named
   function of its module, or only the ten dispatched functions); nothing outside the S0 monitor calls a v1-only state
   helper; a v2 reader never catches a failure around its dispatch; consumers, structural, staging/acting and
   other-namespace functions read nothing they should not.
3. **Runtime**: every v2 reader runs on the stamped REF graphs with every reader registered, staging's raw entry
   replaced by a trap and every v1-only helper forbidden, so any v1 state body raises; each run reaches ``sg._v2``;
   with no reader, a tampered stamp or an unwalked scene each fails closed, never into v1.

Documented exceptions (not v2 readers): the S0 monitor (F2, still open: ``rc3_scene_state`` and the direction worker's
``_scene_state``), staging orchestration (P4-C), and staging's framing and acting (QFD-8: raw ``in_frame``,
performances, ``reacts_to``). Offline and $0."""

from __future__ import annotations

import ast
import contextlib
import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import (
    rc3_duration,
    rc3_episode_state,
    rc3_frame_prompt,
    rc3_handoff_carry,
    rc3_ledger,
    rc3_shot_spec,
    rc3_sound_plan,
    rc3_state_refs,
    rc3_vocal_plan,
    rc3_vocal_state,
    rc3_world_model,
    rc4_approved_acting,
    rc4_clip_review_words,
    rc4_clip_story,
    rc4_door_in_picture,
    rc4_end_picture,
    rc4_line_acting,
    rc4_object_look,
    story_abilities,
    story_checks,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST
from tests.rc4_p4f_inventory import BACKEND, DISPATCHED, V1_ONLY, Entry, inventory, other_namespace
from tests.test_rc3_state_v2_episode_carry import SCRIPT, _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough

V2, CONSUMER, STRUCTURAL, ACTING = "v2 reader", "consumer", "structural", "staging/acting (QFD-8)"
MONITORING, ORCHESTRATION, OTHER = "monitoring (S0, F2)", "orchestration (P4-C)", "other namespace"
# Step 4 blocking (ACTOR_STAGING_BLOCKING_AUDIT.md): an advice-only view. State comes from the dispatched walk and entry
# alone; staging's events are read only to say who did what, less the ones the engine held back (its own review items).
PLANNING = "planning (Step 4 blocking)"
# One truth per shot (2026-12-19): the approved words put on the loaded scene before anything else reads it, and what they
# still disagree on. State comes from the dispatched walk alone; staging's events are read only to find the one that opens a
# door. A scene that cannot be walked is left exactly as it is, so the reader after it fails closed as before.
AGREEMENT = "the loaded scene (one truth per shot)"
C, W = "app/core/", "app/workers/handlers/"


class _Anybody(dict):
    """A name for everybody."""

    def get(self, key, default=None):
        return f"Person {key}"


_ANYBODY = _Anybody()
_PLANNED = {"madeBy": "place_plan", "rooms": [], "openings": []}  # a planned place with no door: only the walk is read
_SEEN = {"ok": True, "view": {"items": []}, "placed": {}, "camera": {}}

# Every discovered function: (class, how it reaches v2 state, why). ``how`` for a v2 reader: "self" (the stamp check and
# sg._v2 in the function), "via:<function>" (in that function of the same module), "sg" (only the dispatched functions),
# "calls" (only other v2 readers).
CLASSIFICATION: dict[str, tuple[str, str | None, str]] = {
    # --- v2 readers ---------------------------------------------------------------------------------------------------
    C + "rc3_episode_state.py::end_state_from_graphs": (V2, "self", "episode_end_state reader (F.c-2b)"),
    C + "rc3_episode_state.py::episode_end_state": (V2, "via:end_state_from_graphs", "rc3EndState (F.c-2b)"),
    C + "rc3_handoff_carry.py::facts_for_shot": (V2, "self", "handoff_facts reader (CD-105); an unstamped graph has "
                                                             "no facts"),
    C + "rc3_world_model.py::shot_inputs": (V2, "sg", "walk, dispatched (world model prototype, 2026-12-10); an "
                                                      "unstamped graph gives None"),
    C + "rc3_handoff_carry.py::shot_facts": (V2, "via:facts_for_shot", "shot_facts for 05 and 06 (CD-106), through "
                                                                       "the handoff_facts reader"),
    C + "rc3_ledger.py::_shot_events": (V2, "self", "ledger_events reader (F.c-3)"),
    C + "rc3_ledger.py::proposals_from_graphs": (V2, "via:_shot_events", "ledger proposals (F.c-3)"),
    C + "rc3_ledger.py::contradictions": (V2, "sg", "initial_state, dispatched"),
    C + "rc3_shot_spec.py::build": (V2, "self", "shot_spec reader (F.d-1)"),
    C + "rc3_shot_spec.py::_shot": (V2, "sg", "v1 body's walk, dispatched; build sends stamped graphs to v2 first"),
    C + "rc4_clip_story.py::_props_held": (V2, "sg", "walk, dispatched (Step 6 story audit, 2026-12-19)"),
    C + "rc4_clip_story.py::_unnamed": (V2, "calls", "what _props_held gives; a scene that cannot be walked gives nothing"),
    C + "rc4_clip_story.py::facts_as_approved": (V2, "sg", "names_for_shot, dispatched, and what later and _unnamed give, on facts the v2 reader made"),
    C + "rc4_clip_story.py::later": (V2, "calls", "what _props_held gives, and in_frame"),
    C + "rc4_clip_story.py::put_away": (V2, "calls", "what _props_held gives"),
    C + "rc4_clip_story.py::eyes_of": (V2, "calls", "what _wears gives, and in_frame"),
    C + "rc4_clip_story.py::reaching": (V2, "calls", "what eyes_of gives"),
    C + "rc4_clip_story.py::block": (V2, "calls", "what eyes_of gives"),
    C + "rc4_clip_story.py::_wears": (V2, "sg", "walk, dispatched: what somebody out of the picture wears (2026-12-20)"),
    C + "rc4_clip_story.py::brought_out": (V2, "sg", "walk, dispatched: what is out of sight on somebody at the start and in their hand at the end (2026-12-20)"),
    C + "rc4_clip_story.py::_there_before": (V2, "sg", "walk, dispatched: who still stands where the shot before showed them (2026-12-20)"),
    C + "rc4_clip_story.py::asked_as_approved": (V2, "calls", "what _unnamed gives"),
    C + "rc4_clip_story.py::staging": (V2, "calls", "what _unnamed gives"),
    C + "rc4_clip_story.py::door_facts": (V2, "sg", "walk, dispatched: each door at the start and the end of the shot (2026-12-20)"),
    C + "rc4_clip_review_words.py::block": (V2, "calls", "what door_facts gives (2026-12-20)"),
    C + "rc4_clip_review_words.py::nothing_new_in_view": (V2, "calls", "what door_facts gives (2026-12-30)"),
    C + "rc4_clip_review_words.py::pull_lines": (V2, "calls", "what shot_inputs gives"),
    C + "rc4_clip_review_words.py::held_lines": (V2, "calls", "what who_stops and shot_inputs give"),
    C + "rc4_clip_story.py::_the_door": (V2, "calls", "shot_inputs, whose walk is dispatched"),
    C + "rc4_clip_story.py::doors_move": (V2, "sg", "walk, dispatched: each door at the start and the end of the shot"),
    C + "rc4_clip_story.py::who_stops": (V2, "sg", "walk, dispatched: who stops a door at the start and the end of the shot"),
    C + "rc4_clip_story.py::stopped_doors": (V2, "calls", "what who_stops gives"),
    C + "rc4_clip_story.py::stops_from_beyond": (V2, "calls", "what who_stops gives"),
    C + "rc4_clip_story.py::beyond_a_door": (V2, "calls", "shot_inputs, whose walk is dispatched"),
    C + "rc4_clip_story.py::place_stays": (V2, "sg", "walk, dispatched: which doors stand open in the shot"),
    C + "rc4_clip_story.py::door_facts": (V2, "sg", "walk, dispatched: each door at the start and the end of the shot (2026-12-20)"),
    C + "rc4_door_in_picture.py::taking_part": (V2, "calls", "what door_facts gives (2026-12-20)"),
    C + "rc4_door_in_picture.py::keep_in_view": (V2, "calls", "what taking_part gives"),
    C + "rc4_door_in_picture.py::door_hand": (V2, "calls", "what door_facts gives"),
    C + "rc4_end_picture.py::needed": (V2, "calls", "what stopped_doors gives"),
    C + "rc4_end_picture.py::doors_at_end": (V2, "calls", "what door_facts gives (test 6D, 2026-12-29)"),
    C + "rc4_end_picture.py::_doors_of_staging": (V2, "sg", "walk, dispatched: a door that moves and is in no approved place (2026-12-29)"),
    C + "rc4_end_picture.py::held": (V2, "sg", "walk, dispatched: what is in the hands of who the first picture shows (2026-12-30)"),
    C + "rc4_end_picture.py::placed": (V2, "calls", "what eyes_of and _wears give (test 6E-1, 2026-12-30)"),
    C + "rc4_clip_story.py::taken_out_in": (V2, "calls", "what later gives"),
    C + "rc3_frame_prompt.py::now_is": (V2, "sg", "walk, dispatched: conditions and hair when the shot opens (2026-12-19)"),
    C + "rc4_approved_acting.py::_names": (V2, "sg", "names_for_shot, dispatched (2026-12-19)"),
    C + "rc4_approved_acting.py::as_approved": (V2, "sg", "names_for_shot, dispatched, and what _names and felt give"),
    C + "rc4_approved_acting.py::questions": (V2, "sg", "names_for_shot, dispatched, and what _names gives"),
    C + "rc4_approved_acting.py::opening_words": (V2, "calls", "what later and names_of_items give (2026-12-19)"),
    C + "rc4_clip_story.py::names_of_items": (V2, "calls", "what _props_held gives"),
    C + "rc4_end_picture.py::prompt": (V2, "calls", "what must_be gives"),
    C + "rc4_end_picture.py::questions": (V2, "calls", "what must_be gives"),
    C + "rc4_end_picture.py::must_be": (V2, "calls", "what stopped_doors gives"),
    C + "rc3_duration.py::something_happens": (V2, "sg", "walk, dispatched: whether the shot leaves things as it found them"),
    C + "rc4_object_look.py::sheet_of": (V2, "sg", "names_for_shot, dispatched, and what _props_held gives (2026-12-19)"),
    C + "rc4_object_look.py::shown_in": (V2, "sg", "walk, dispatched: who holds the thing when each shot opens"),
    C + "rc3_sound_plan.py::plan_from_graphs": (V2, "self", "audio_events reader (F.d-2)"),
    C + "rc3_sound_plan.py::_foley": (V2, "via:plan_from_graphs", "cued from the timed events only (F.d-2)"),
    C + "rc3_sound_plan.py::sound_plan": (V2, "via:plan_from_graphs", "the plan the cut lays (F.d-2)"),
    C + "rc3_state_refs.py::asset_facts": (V2, "calls", "W4 lasting facts from the verified proposals (F.c-3)"),
    C + "rc3_state_refs.py::shot_states": (V2, "calls", "W4 state sheets from asset_facts"),
    C + "rc3_visual_qa.py::keyframe_checklist": (V2, "self", "keyframe_checklist reader (F.b)"),
    C + "rc3_visual_qa.py::clip_checklist": (V2, "self", "clip_checklist reader (F.b)"),
    C + "rc3_visual_qa.py::cast_names": (V2, "sg", "names_for_shot, dispatched"),
    C + "rc3_vocal_plan.py::vocal_cues": (V2, "self", "audio_events reader (F.d-2)"),
    C + "rc3_vocal_plan.py::space": (V2, "sg", "walk's first frame, dispatched; pan from in_frame (QFD-8)"),
    C + "rc3_vocal_state.py::vocal_states": (V2, "self", "vocal_events reader (F.d-3)"),
    C + "rc4_line_acting.py::breathless": (V2, "self", "vocal_events reader: who is out of breath, and until when (2026-12-31)"),
    C + "rc4_line_acting.py::line_facts": (V2, "via:breathless", "each line's direction (2026-12-31)"),
    C + "story_abilities.py::_events": (V2, "self", "ability_events reader (F.d-3)"),
    C + "story_abilities.py::uses": (V2, "via:_events", "W7 ability uses, QF-2 (F.d-3)"),
    C + "story_abilities.py::checks": (V2, "via:_events", "W7 checks, QF-2 uses and Option A changes (F.d-3)"),
    C + "story_checks.py::world_checks": (V2, "sg", "W5: initial_state dispatched, proposals, performances (QFD-8)"),
    C + "story_checks.py::_destroyed_before": (V2, "calls", "W5 destroyed objects from the verified proposals"),
    # --- consumers: read state only through v2 readers or dispatched functions -------------------------------------
    W + "rc3_calls.py::zone_view_sources": (CONSUMER, None, "places_for_shot, dispatched"),
    "app/services/rc3_world_model.py::_plan_shot": (CONSUMER, None, "shot_inputs, dispatched (world model)"),
    "app/services/rc3_world_model.py::drawn_as_planned": (CONSUMER, None, "plan_only, dispatched (was a neighbour drawn from the plan of now, 2026-12-20)"),
    "app/services/rc3_world_model.py::as_said": (CONSUMER, None, "shot_inputs, dispatched (how far a door stands open, 2026-12-20)"),
    "app/services/rc3_world_model.py::camera_facts": (CONSUMER, None, "facts_for_shot and plan_only, as prepare "
                                                                       "(2026-12-19)"),
    "app/services/rc3_world_model.py::_in_order": (CONSUMER, None, "facts_for_shot and shot_inputs, for plan_only and "
                                                                    "prepare (2026-12-19)"),
    "app/services/rc3_world_model.py::comes_back_to": (CONSUMER, None, "facts_for_shot and shot_inputs (2026-12-19)"),
    "app/services/rc3_world_model.py::background_questions": (CONSUMER, None, "facts_for_shot and shot_inputs (2026-12-19)"),
    "app/services/rc3_world_model.py::plan_only": (CONSUMER, None, "facts_for_shot and shot_inputs, as prepare "
                                                    "plans (review H4: no references made)"),
    "app/services/rc3_world_model.py::prepare": (CONSUMER, None, "facts_for_shot and shot_inputs (world model); a "
                                                                 "stamped failure is re-raised, never drawn around"),
    W + "rc3_clip_generation.py::_check_clip": (CONSUMER, None, "clip checklist"),
    W + "rc3_clip_generation.py::_generate": (CONSUMER, None, "clip job"),
    W + "rc3_clip_generation.py::_generate_in": (CONSUMER, None, "STAGING, PERFORMANCE, names, shot spec, lipsync"),
    W + "rc3_clip_generation.py::_lay_dialogue": (CONSUMER, None, "lipsync voice layer"),
    W + "rc3_clip_generation.py::_revoice_in": (CONSUMER, None, "lipsync"),
    W + "rc3_clip_generation.py::_revoice_job": (CONSUMER, None, "lipsync"),
    W + "rc3_clip_generation.py::_speaker_name": (CONSUMER, None, "names_for_shot, dispatched"),
    W + "rc3_clip_generation.py::_compact_prompt": (CONSUMER, None, "in_frame_of and door_facts, dispatched (2026-12-20)"),
    W + "rc3_clip_generation.py::process_rc3_clip": (CONSUMER, None, "clip worker"),
    W + "rc3_clip_generation.py::_remake_once": (CONSUMER, None, "the clip worker's own make, once more (2026-12-21)"),
    W + "rc3_cut_generation.py::_lay_sound": (CONSUMER, None, "sound plan; ships the cut unmixed on failure (P4-C)"),
    W + "rc3_cut_generation.py::_sound_plan": (CONSUMER, None, "effects of events; none on failure, and _lay_sound then says so (P4-C)"),
    W + "rc3_cut_generation.py::_with_space": (CONSUMER, None, "vocal space"),
    W + "rc3_cut_generation.py::process_rc3_cut": (CONSUMER, None, "cut worker"),
    W + "rc3_direction_generation.py::_ledger_conflicts": (CONSUMER, None, "ledger contradictions; a stamped "
                                                                          "failure raises, never [] (P4-C-6)"),
    C + "rc3_camera.py::first_frame": (CONSUMER, None, "RC4 E3-1 (P-1): walk's first frame, dispatched; a stamped "
                                                       "failure is state_unavailable"),
    "app/services/rc3_camera_shadow.py::shadow_for_frame": (CONSUMER, None, "RC4 E3-3 (T-5): first_frame for the "
                                                                            "shadow record; only its solved wall is "
                                                                            "read back (W-1)"),
    "app/services/rc4_render_pins.py::_found": (CONSUMER, None, "C-07: names_for_shot, dispatched, for the entities "
                                                                 "a draw pins; a stamped failure pins nothing "
                                                                 "(build_failed), the draw goes on"),
    "app/services/rc4_render_pins.py::keyframe_pins": (CONSUMER, None, "C-07: _found"),
    "app/services/rc4_render_pins.py::clip_pins": (CONSUMER, None, "C-07: _found"),
    "app/services/rc4_approved_look.py::looks_for_shot": (CONSUMER, None, "C-06: names_for_shot, dispatched, for the "
                                                                          "characters of the shot's scene; a stamped "
                                                                          "failure uses no approved look (build_failed)"),
    "app/services/rc4_approved_look.py::outfit_changes": (CONSUMER, None, "C-06's looks_for_shot, with the place plan; a "
                                                                          "stamped failure finds no look, so nothing changes"),
    W + "rc3_visual_qa_check.py::record_looks": (CONSUMER, None, "D-04: C-06's looks_for_shot, for the record questions "
                                                                 "of a check; a stamped failure asks none "
                                                                 "(build_failed), the check goes on"),
    "app/services/rc3_places.py::walls_needed": (CONSUMER, None, "B-3: shot specs for the walls the shots face; a "
                                                                 "stamped failure leaves that shot's wall unknown"),
    "app/api/routes/rc3_places.py::get_rc3_place_needs": (CONSUMER, None, "B-3: walls_needed for one direction, "
                                                                          "read only"),
    C + "rc3_derived.py::ledger_conflicts": (CONSUMER, None, "ledger contradictions, moved from _ledger_conflicts "
                                                             "(P4-D-4a); a stamped failure raises"),
    "app/services/rc3_derived_inputs.py::ledger_facts": (CONSUMER, None, "the ledger facts read (P4-D-4a); a stamped "
                                                                         "failure is never a failed read (P4-C-6)"),
    "app/services/rc3_derived_inputs.py::read_for_answer": (CONSUMER, None, "every derived input an answer reads "
                                                                            "before its transaction (P4-D-4d, AS-15)"),
    "app/services/rc3_derived_inputs.py::derivation_for": (ORCHESTRATION, None, "the answer's fingerprint and "
                                                                                "derivation, inside its transaction "
                                                                                "(P4-D-4d, AS-15)"),
    W + "rc3_frame_generation.py::_check_frame": (CONSUMER, None, "keyframe checklist"),
    W + "rc3_frame_generation.py::process_rc3_frame": (CONSUMER, None, "STAGING, LOOK, names, shot spec"),
    W + "rc3_frame_generation.py::_shot_angle": (CONSUMER, None, "the camera angle, for Slice 5's limit and check"),
    W + "rc3_clip_generation.py::_things_taken_out": (CONSUMER, None, "sheet_of, whose walk is dispatched (2026-12-19)"),
    "app/services/rc3_neighbours.py::look_of": (CONSUMER, None, "shown_in, whose walk is dispatched (2026-12-19)"),
    W + "rc3_clip_generation.py::_only_a_part": (CONSUMER, None, "the shot spec's framing (2026-12-19)"),
    "app/core/rc4_clip_story.py::only_faces_seen": (CONSUMER, None, "eyes_of, whose walk is dispatched (2026-12-20)"),
    "app/core/rc4_clip_story.py::reaching_in": (CONSUMER, None, "eyes_of, whose walk is dispatched (2026-12-20)"),
    "app/core/rc4_unseen_face.py::in_a_clip": (CONSUMER, None, "hidden, for a whole clip (2026-12-20)"),
    W + "rc3_clip_generation.py::_needs_no_sheet": (CONSUMER, None, "who is in frame, for the clip's mode (2026-12-20)"),
    W + "rc3_lipsync.py::_laid_sec": (CONSUMER, None, "voice_layer's line delivery (2026-12-20)"),
    W + "rc4_voice_after.py::chain_mouths": (CONSUMER, None, "voice_layer's line delivery for every mouth (2026-12-20)"),
    W + "rc3_clip_generation.py::_check_join": (CONSUMER, None, "names_for_shot for the join questions (2026-12-19); a "
                                                               "failure is recorded and leaves the finished clip"),
    W + "rc3_lipsync.py::line_delivery": (CONSUMER, None, "condition_of and vocal_states; a failure gives no direction "
                                                          "(caught: P4-C reporting), never v1 state"),
    W + "rc3_lipsync.py::measure_lines": (CONSUMER, None, "line delivery"),
    W + "rc3_lipsync.py::prepare": (CONSUMER, None, "line delivery"),
    W + "rc3_lipsync.py::_prepare_rc4": (CONSUMER, None, "line delivery (split out of prepare on sandbox, D8)"),
    W + "rc3_lipsync.py::voice_layer": (CONSUMER, None, "line delivery"),
    W + "rc3_video_request_generation.py::process_rc3_video_request": (CONSUMER, None, "dialogue record, lipsync"),
    "app/workers/tasks.py::process_rc3_clip_job": (CONSUMER, None, "task wrapper"),
    "app/workers/tasks.py::process_rc3_cut_job": (CONSUMER, None, "task wrapper"),
    "app/workers/tasks.py::process_rc3_direction_job": (CONSUMER, None, "task wrapper (direction: orchestration)"),
    "app/workers/tasks.py::process_rc3_frame_job": (CONSUMER, None, "task wrapper"),
    W + "rc3_storyboard_generation.py::_step3_looks": (CONSUMER, None, "PV12-F1: scene_states (walk, dispatched) so 05's "
                                                         "looks leave out a carried thing staging moves; a scene that "
                                                         "cannot be walked, a stamped one with no reader included, is "
                                                         "read as without staging"),
    W + "rc3_storyboard_generation.py::process_rc3_storyboard": (CONSUMER, None, "storyboard worker: _step3_looks"),
    "app/workers/tasks.py::process_rc3_storyboard_job": (CONSUMER, None, "task wrapper"),
    "app/workers/tasks.py::process_rc3_video_request_job": (CONSUMER, None, "task wrapper"),
    # --- structural: graph presence, transitions, timelines, lookups; no state ---------------------------------------
    C + "qa_oracle.py::check_direction": (STRUCTURAL, None, "offline QA oracle: every scene has a graph"),
    C + "qa_oracle.py::evaluate_text_run": (STRUCTURAL, None, "offline QA oracle"),
    C + "rc3_episode_state.py::_typed": (STRUCTURAL, None, "whether the last eligible graph is stamped (QFC-11)"),
    C + "rc3_visual_qa.py::_locate": (STRUCTURAL, None, "finds the shot's current graph"),
    C + "rc3_vocal_state.py::_locate": (STRUCTURAL, None, "finds the shot's current graph"),
    C + "story_position.py::_opens_with": (STRUCTURAL, None, "the first shot's transition"),
    C + "story_position.py::_opens_with_dream_exit": (STRUCTURAL, None, "the first shot's transition"),
    C + "story_position.py::scene_timelines": (STRUCTURAL, None, "W1 timelines from transitions"),
    W + "rc3_clip_generation.py::_chain_dependencies": (STRUCTURAL, None, "transition chains"),
    W + "rc3_clip_generation.py::_start_next": (STRUCTURAL, None, "transition chains"),
    W + "rc3_cut_generation.py::_jl_cuts": (STRUCTURAL, None, "transitions"),
    W + "rc3_cut_generation.py::_seams": (STRUCTURAL, None, "transitions"),
    C + "rc4_cut_joins.py::scene_dips": (STRUCTURAL, None, "transitions, a scene's place and time of day"),
    C + "rc3_duration.py::glances": (STRUCTURAL, None, "transitions"),
    C + "rc4_cut_joins.py::seams": (STRUCTURAL, None, "transitions"),
    W + "rc3_direction_generation.py::_timeline_state": (STRUCTURAL, None, "W1 timelines"),
    W + "rc3_direction_generation.py::_find_watchers": (STRUCTURAL, None, "W1 timelines: the dream watchers (CD-104)"),
    C + "rc3_derived.py::_skip": (STRUCTURAL, None, "W1: the scenes off the main timeline (P4-D-4a)"),
    C + "rc3_derived.py::ledger_args": (STRUCTURAL, None, "W1 skip, W2 by_entity, W3 locations (P4-D-4a)"),
    "app/services/rc3_derived_inputs.py::scene_world": (STRUCTURAL, None, "W1/W6 timelines (P4-D-4a)"),
    W + "rc3_frame_generation.py::_cards": (STRUCTURAL, None, "sheet descriptions"),
    # Step 6 story audit (2026-12-19).
    C + "rc4_clip_joins.py::_staged_scene": (STRUCTURAL, None, "a scene's zones and time of day"),
    C + "rc4_clip_joins.py::going_on": (STRUCTURAL, None, "a scene's place and time of day"),
    C + "rc4_music_sections.py::score": (STRUCTURAL, None, "a scene's place and time of day, through going_on"),
    W + "rc3_cut_generation.py::_sections": (STRUCTURAL, None, "a scene's place and time of day, through going_on"),
    C + "rc4_story_music.py::_runs_on": (STRUCTURAL, None, "a scene's place and time of day, through going_on"),
    C + "rc4_story_music.py::pieces": (STRUCTURAL, None, "a scene's place and time of day, through going_on"),
    W + "rc3_music_generation.py::_from_the_story": (STRUCTURAL, None, "the same, for the track of the whole film"),
    W + "rc3_music_generation.py::process_rc3_music": (STRUCTURAL, None, "music worker: _from_the_story"),
    "app/workers/tasks.py::process_rc3_music_job": (STRUCTURAL, None, "task wrapper"),
    # --- staging's framing and acting (QFD-8): not state ---------------------------------------------------------
    C + "rc3_dialogue_record.py::_reactions": (ACTING, None, "reacts_to"),
    C + "rc3_dialogue_record.py::build": (ACTING, None, "in_frame and performances"),
    C + "rc3_frame_prompt.py::as_drawn": (ACTING, None, "performances' start expression (2026-12-19)"),
    C + "rc4_approved_acting.py::felt": (ACTING, None, "performances' expression names, in their order (2026-12-19)"),
    C + "rc3_frame_prompt.py::feelings_of": (ACTING, None, "performances' expression names (2026-12-19)"),
    C + "rc4_clip_joins.py::_in_frame": (ACTING, None, "in_frame (2026-12-19)"),
    C + "rc4_clip_joins.py::questions": (ACTING, None, "in_frame (2026-12-19)"),
    C + "rc4_clip_story.py::opening_doc": (ACTING, None, "in_frame of one shot on a loaded copy (2026-12-19)"),
    C + "rc3_sound_plan.py::_music": (ACTING, None, "performance arcs"),
    C + "rc3_vocal_plan.py::_side": (ACTING, None, "pan from in_frame"),
    C + "rc3_voice_performance.py::compile_line": (ACTING, None, "reacts_to"),
    C + "rc4_line_acting.py::compile_lines": (ACTING, None, "performances: intensity, line (2026-12-31)"),
    C + "rc4_line_acting.py::feelings_at": (ACTING, None, "a performance's feelings at the moment of a line (2026-12-31)"),
    C + "rc4_line_acting.py::_one_speaker": (ACTING, None, "performances' roles (2026-12-31)"),
    C + "rc4_line_acting.py::note_for": (ACTING, None, "a line's note, through _one_speaker (2027-01-01)"),
    C + "rc4_line_acting.py::asked_loudness": (ACTING, None, "a performance's loudness (2027-01-01)"),
    W + "rc3_cut_generation.py::_asked_loudness": (ACTING, None, "performances' loudness for the mix, through asked_loudness (2027-01-01)"),
    C + "story_relations.py::address_checks": (ACTING, None, "W8 addresses from performances and dialogue"),
    W + "rc3_lipsync.py::find_line": (ACTING, None, "in_frame"),
    W + "rc3_clip_generation.py::_speaker_on_screen": (ACTING, None, "in_frame: L-2, E2E 2026-11-18"),
    W + "rc3_lipsync.py::performance_tag": (ACTING, None, "performance"),
    # CC-13: the line a first-frame voiced clip's re-voice will lay, through find_line (in_frame); no state of its own.
    W + "rc4_voice_after.py::plan": (ACTING, None, "in_frame through find_line"),
    # Hands off the door (rc3_door_hands_off_enabled, with S2-A): the blocker's own performance intent and cues in a
    # block's shot; the block events are the verified walk's applied ones, handed in by rc3_state_v2._hands_off_how
    # (``applied``); no walk of its own.
    C + "rc3_door_hands_off.py::_evidence": (ACTING, None, "a blocker's performance intent and cues"),
    C + "rc3_door_hands_off.py::instrument": (ACTING, None, "the walk's applied block events, through _evidence"),
    # CD-109 (Step 4 gate): STAGING's camera (size, angle) of the current graph's shot, against 05's prose; every state
    # fact it compares (doors, who is where) comes from the shot_facts the handoff_facts reader built.
    C + "rc3_step45_consistency.py::_staging_shot": (ACTING, None, "a staged shot's camera (framing)"),
    C + "rc3_step45_consistency.py::after_storyboard": (ACTING, None, "the staged camera through _staging_shot"),
    # CD-110: the same staged camera (size, angle) handed to 05 as each shot's framing, through _staging_shot.
    C + "rc3_step45_consistency.py::framing": (ACTING, None, "the staged camera through _staging_shot"),
    # Fact authority Slice 1 (rc4_fact_gate_enabled): the gate reads the shot spec and the hand-off facts through their
    # registered readers (shot_spec, handoff_facts), and CD-109's door checks through shot_facts; no walk of its own.
    C + "rc4_fact_gate.py::door_conflicts": (CONSUMER, None, "shot_facts and CD-109's before/after_storyboard"),
    # Production overhaul 2026-12-18: the Story Reasoning review (rc3_story_reasoning_enabled, off) reads no scene graph
    # state; only its StoryPack view matches the scan, by the StoryPack's own "events" key.
    # its "events" are the StoryPack's story events, not a scene graph's state events
    C + "rc4_story_reasoning_review.py::_story_pack_view": (OTHER, None, "the StoryPack's story events, read for the review"),
    "app/services/rc4_fact_gate.py::shot": (CONSUMER, None, "shot_spec and handoff_facts, dispatched; door_conflicts"),
    # Shot contract (rc4_shot_contract_enabled, 2026-12-18): one shot's own words compared with each other, inside the
    # gate. It reads the walked start through shot_facts and CD-109's door mapping, the staging through the scene
    # graph's shot readers; no walk of its own, and nothing it reads is written back.
    C + "rc4_fact_gate.py::check_shot": (CONSUMER, None, "the shot contract's findings, when its inputs are given"),
    C + "rc4_shot_contract.py::read_inputs": (CONSUMER, None, "the scene graph's performances and names, shot_facts"),
    C + "rc4_shot_contract.py::contract": (CONSUMER, None, "the shot's words, the staging and the walked start"),
    C + "rc4_shot_contract.py::shot_findings": (CONSUMER, None, "_shot_findings, a failure is one note"),
    C + "rc4_shot_contract.py::_shot_findings": (CONSUMER, None, "contract, then the four rules"),
    C + "rc4_shot_contract.py::_people": (CONSUMER, None, "the spec's visible cast and the staged performances"),
    C + "rc4_shot_contract.py::_walk_door_states": (CONSUMER, None, "shot_facts' doors through CD-109's mapping"),
    C + "rc4_shot_contract.py::last_pass": (CONSUMER, None, "the scene graph's names, then prompt_findings"),
    "app/services/rc4_cast_gate.py::shots": (CONSUMER, None, "_spec, per shot (G1a: the people-only check)"),
    "app/services/rc4_cast_gate.py::prompt_sources": (CONSUMER, None, "_spec, per shot (which objects a picture is made of)"),
    **{C + f"rc4_shot_agreement.py::{n}": (AGREEMENT, None, why) for n, why in {
        "agreed": "walk, dispatched: who is there and how the door stands when each shot opens",
        "findings": "walk, dispatched", "_in_a_hand": "walk, dispatched: what is ever in a hand",
        "_door_at": "walk, dispatched: the scene walked again with the door opened",
        "_frame_of": "in_frame, and the walked state it is given", "_opened": "the event that opens the door",
        "_with_door": "that event, marked as done when the shot opens", "people_of": "names_for_shot, dispatched",
        "loaded": "agreed", "summary": "agreed and findings",
        "_looks_at_those_left": "in_frame, and the walked state it is given"}.items()},
    C + "rc4_shot_agreement.py::_renamed": (AGREEMENT, None, "NAMES_ONLY: the names of things, in both entries"),
    C + "rc4_card_needed.py::findings": (AGREEMENT, None, "walk, dispatched: who holds and wears what, who lies down"),
    C + "rc4_unseen_face.py::hidden": (AGREEMENT, None, "names_for_shot, dispatched, and people_of"),
    "app/services/rc4_shot_agreement.py::check": (CONSUMER, None, "the core's summary"),
    "app/services/rc4_shot_agreement.py::after_direction": (CONSUMER, None, "check"),
    "app/services/rc4_shot_agreement.py::before_approval": (CONSUMER, None, "check"),
    C + "rc3_camera_side.py::with_stands": (CONSUMER, None, "shot_inputs, dispatched (which zone a door's side is)"),
    # Prompt optimization Slice 1 (rc4_shot_record_enabled, shadow): one record per shot from what the readers already read
    # (the agreement, the camera stands, the hand-off facts, the hidden faces); no walk of its own, nothing written back.
    C + "rc4_shot_record.py::build": (CONSUMER, None, "agreed, with_stands, facts_for_shot and findings, dispatched"),
    C + "rc4_shot_record.py::_record": (CONSUMER, None, "the hand-off facts it is given, hidden and people_of"),
    C + "rc4_shot_record.py::_one": (CONSUMER, None, "facts_for_shot, dispatched, with and without the words' stands"),
    C + "rc4_shot_record.py::_cast": (CONSUMER, None, "the walked first frame it is given"),
    C + "rc4_shot_record.py::_acting": (ACTING, None, "performances of one staged shot"),
    C + "rc4_shot_record.py::_staged_shot": (STRUCTURAL, None, "finds the shot in its current graph"),
    C + "rc4_shot_record.py::_scene_look": (STRUCTURAL, None, "the current graph's look (time of day, light)"),
    C + "rc4_shot_record.py::graphs_digest": (STRUCTURAL, None, "a digest of the stored graphs, never read as state"),
    C + "rc4_shot_record.py::current": (STRUCTURAL, None, "graphs_digest"),
    "app/services/rc4_shot_record.py::build_for": (CONSUMER, None, "the core's build"),
    "app/services/rc4_shot_record.py::after_direction": (CONSUMER, None, "build_for"),
    "app/services/rc4_shot_record.py::before_approval": (CONSUMER, None, "build_for and current"),
    # Shot record v2 (rc4_shot_record_v2_enabled, shadow): the keyframe and clip workers' own steps, in their order, on the
    # loaded Direction; nothing reads the record.
    C + "rc4_shot_record_v2.py::build": (CONSUMER, None, "the workers' loaded Direction, walked per shot"),
    C + "rc4_shot_record_v2.py::_one": (CONSUMER, None, "facts_for_shot, _keyframe and _clip, dispatched"),
    C + "rc4_shot_record_v2.py::_agreed": (CONSUMER, None, "rc4_shot_agreement.loaded"),
    C + "rc4_shot_record_v2.py::_stood": (CONSUMER, None, "rc3_camera_side.with_stands"),
    C + "rc4_shot_record_v2.py::_keyframe": (CONSUMER, None, "the keyframe worker's chain: hidden, later, as_drawn, "
                                             "facts_for_shot, shot_spec, the place plan"),
    C + "rc4_shot_record_v2.py::_clip": (CONSUMER, None, "the clip worker's in_a_clip and with_stands"),
    C + "rc4_shot_record_v2.py::_keyframe_view": (CONSUMER, None, "the staged shot of the drawn Direction"),
    C + "rc4_shot_record_v2.py::_walked": (CONSUMER, None, "walk, dispatched: the state at the shot's start and end"),
    C + "rc4_shot_record_v2.py::_visibility": (CONSUMER, None, "the walked first frame it is given"),
    C + "rc4_shot_record_v2.py::_people_rows": (CONSUMER, None, "the walked first frame it is given"),
    C + "rc4_shot_record_v2.py::_lines": (ACTING, None, "performances of one staged shot"),
    C + "rc4_shot_record_v2.py::_performances": (ACTING, None, "performances of one staged shot"),
    C + "rc4_shot_record_v2.py::_who_names": (CONSUMER, None, "names_for_shot, dispatched"),
    C + "rc4_shot_record_v2.py::sources_of": (STRUCTURAL, None, "graphs_digest: a digest, never read as state"),
    # the offline comparer reads request text only; HIDDEN_FACE_CUE is the scene graph's wording, matched as text
    # Spatial ownership, stage 1: the report of where the words and staging differ, called by nothing.
    C + "rc4_intent_mismatch.py::report": (CONSUMER, None, "of_shot for every shot"),
    C + "rc4_intent_mismatch.py::of_shot": (CONSUMER, None, "walk, dispatched: the state at the shot's start and own end"),
    C + "rc4_intent_mismatch.py::walked": (CONSUMER, None, "the scene's states from its own engine, for the API too (stage 4A)"),
    C + "rc4_intent_mismatch.py::_by_data": (CONSUMER, None, "Direction's own positions against the walked states it is given (stage 3)"),
    C + "rc3_first_picture.py::was_asked": (ORCHESTRATION, None, "whether the reply has the fields it asks for, no state read"),
    C + "rc4_intent_mismatch.py::_begun": (AGREEMENT, None, "staging's events the engine applied, only for which are under way in the first picture"),
    C + "rc4_intent_mismatch.py::_held_back": (STRUCTURAL, None, "the scene's ID, for the engine's own review items"),
    C + "rc4_intent_mismatch.py::_back_at_once": (AGREEMENT, None, "staging's events under way as the next picture begins, only for who is on their way in it"),
    C + "rc4_intent_mismatch.py::_there": (AGREEMENT, None, "the walked states it is given; events only for who goes through a door"),
    C + "rc4_position_review.py::_called_here": (STRUCTURAL, None, "the scene's zones and the names Direction has for them, for the page's wording"),
    C + "rc4_position_review.py::in_short": (STRUCTURAL, None, "_called_here for every scene, laid over what is sent to the page"),
    C + "rc4_position_names.py::links": (STRUCTURAL, None, "the IDs of the scene's zones and openings, no state read"),
    C + "rc4_position_names.py::of_graph": (STRUCTURAL, None, "the scene's ID"),
    C + "rc4_intent_mismatch.py::_pictures": (CONSUMER, None, "the staged frame and the walked first frame it is given"),
    # Spatial ownership, stage 4A (rc4_position_review_enabled): questions for a person where the words and the staging differ, read
    # from the states of the scene's own engine. They give nobody a state; an answer is kept and corrects nothing.
    C + "rc4_position_review.py::_Scene": (CONSUMER, None, "walked: the states at both ends of each shot"),
    C + "rc4_position_review.py::_question": (CONSUMER, None, "one difference with the staged values _Scene gives"),
    C + "rc4_position_review.py::questions": (CONSUMER, None, "of_shot's differences, as questions"),
    C + "rc4_position_review.py::review": (CONSUMER, None, "questions, with the answers so far"),
    C + "rc4_position_review.py::refusal": (CONSUMER, None, "review: what holds the approval"),
    C + "rc4_position_review.py::decided": (CONSUMER, None, "questions: the one that is answered"),
    C + "rc3_workflow.py::approve_direction": (CONSUMER, None, "refusal"),
    "app/api/routes/rc3_approvals.py::read_rc4_position_review": (CONSUMER, None, "review"),
    "app/api/routes/rc3_approvals.py::decide_rc4_position": (CONSUMER, None, "decided and review"),
    # Spatial ownership, stage 4B (rc4_scene_restage_enabled): one scene staged again with a person's decisions. The states come from the
    # engine that owns the chain, for the whole chain; nothing is written before the person approves it.
    C + "rc3_state_review.py::initial_state": (ORCHESTRATION, None, "the effective exit of the scene before, for the request, as staging was sent it"),
    C + "rc3_state_review.py::with_scenes": (ORCHESTRATION, None, "replay of the whole chain with scenes put in place, and its derived fields"),
    C + "rc4_staging_versions.py::digest_now": (STRUCTURAL, None, "the names of the stored scenes' content"),
    C + "rc4_scene_restage.py::corrections": (CONSUMER, None, "review: the decisions that wait"),
    C + "rc4_scene_restage.py::scope": (CONSUMER, None, "walked: who is there when a shot starts"),
    C + "rc4_scene_restage.py::_rewritten": (AGREEMENT, None, "staging's events before and after, compared as they are written"),
    C + "rc4_scene_restage.py::body": (STRUCTURAL, None, "the graph without its stamp"),
    C + "rc4_scene_restage.py::request": (STRUCTURAL, None, "the stored request and the scene as it is staged"),
    C + "rc4_scene_restage.py::merged": (ORCHESTRATION, None, "which rows of the staging reply are taken, before the engine evaluates them"),
    C + "rc4_scene_restage.py::as_record": (STRUCTURAL, None, "the record the engine is to evaluate"),
    C + "rc4_scene_restage.py::_held": (CONSUMER, None, "of_shot: whether a decision is so"),
    C + "rc4_scene_restage.py::judge": (CONSUMER, None, "the walked states before and after, side by side, and questions"),
    "app/services/rc4_scene_restage.py::basis": (CONSUMER, None, "digest_now"),
    "app/services/rc4_scene_restage.py::current": (CONSUMER, None, "corrections and basis"),
    "app/services/rc4_scene_restage.py::_inputs": (CONSUMER, None, "read_for_answer"),
    "app/services/rc4_scene_restage.py::_derived": (CONSUMER, None, "derivation_for"),
    "app/services/rc4_scene_restage.py::_evaluated": (CONSUMER, None, "with_scenes"),
    "app/services/rc4_scene_restage.py::_plan": (CONSUMER, None, "the request and its price"),
    "app/services/rc4_scene_restage.py::_prepared": (CONSUMER, None, "_plan and _evaluated"),
    "app/services/rc4_scene_restage.py::preview": (CONSUMER, None, "_prepared"),
    "app/services/rc4_scene_restage.py::start": (CONSUMER, None, "_prepared"),
    "app/services/rc4_scene_restage.py::run": (CONSUMER, None, "_attempt"),
    "app/services/rc4_scene_restage.py::_attempt": (CONSUMER, None, "the call, merged, _result"),
    "app/services/rc4_scene_restage.py::_result": (CONSUMER, None, "_evaluated and judge"),
    "app/services/rc4_scene_restage.py::_call": (CONSUMER, None, "the one call, with the stored schema"),
    "app/services/rc4_scene_restage.py::settle": (CONSUMER, None, "_result, or the earlier versions through _evaluated"),
    "app/services/rc4_scene_restage.py::_written": (CONSUMER, None, "versioned"),
    "app/services/rc4_scene_restage.py::view": (CONSUMER, None, "corrections and current"),
    # Spatial ownership, stage 4C (rc4_direction_rewrite_enabled): words of Direction written again. The staging is read and never written.
    C + "rc4_direction_rewrite.py::_scene": (CONSUMER, None, "the walked states, as the questions read them"),
    C + "rc4_direction_rewrite.py::corrections": (CONSUMER, None, "review: the decisions that wait"),
    C + "rc4_direction_rewrite.py::request": (CONSUMER, None, "corrections; no staged state is sent but the values a person was shown"),
    C + "rc4_direction_rewrite.py::_put_back": (CONSUMER, None, "the positions data before and after; no staged state is written"),
    C + "rc4_direction_rewrite.py::rewritten": (CONSUMER, None, "_put_back"),
    C + "rc4_direction_rewrite.py::_held": (CONSUMER, None, "the data and the sentence of a moment"),
    C + "rc4_words_read.py::people_in": (CONSUMER, None, "people_of, with the names the scene was read with"),
    C + "rc4_direction_rewrite.py::_also_said": (CONSUMER, None, "the sentences about somebody no decision is about"),
    C + "rc4_direction_rewrite.py::judge": (CONSUMER, None, "questions before and after"),
    C + "rc4_direction_rewrite.py::carried": (CONSUMER, None, "questions: which decisions still count"),
    "app/services/rc4_direction_rewrite.py::plan": (CONSUMER, None, "the request and its price"),
    "app/services/rc4_direction_rewrite.py::_facts": (CONSUMER, None, "direction_facts"),
    "app/services/rc4_direction_rewrite.py::readable": (CONSUMER, None, "_facts"),
    "app/services/rc4_direction_rewrite.py::worked_out": (CONSUMER, None, "derived fields, checks and judge; the staging is kept"),
    "app/services/rc4_direction_rewrite.py::written": (STRUCTURAL, None, "digest_now"),
    "app/services/rc4_direction_rewrite.py::may_undo": (CONSUMER, None, "digest_now"),
    "app/services/rc4_direction_rewrite.py::undone": (CONSUMER, None, "_evaluated"),
    "app/services/rc4_direction_rewrite.py::afterwards": (CONSUMER, None, "after_direction, the shadow record"),
    "app/services/rc4_scene_restage.py::_settle_words": (CONSUMER, None, "worked_out and undone"),
    # Spatial ownership, stage 6 (rc4_clip_from_approved_enabled): a clip told by the positions its first picture was drawn from.
    C + "rc4_approved_clip.py::of_shot": (AGREEMENT, None, "the approved picture, with the walked start and end beside Direction's data"),
    C + "rc4_approved_clip.py::loaded": (CONSUMER, None, "of_shot, and the loaded scene"),
    C + "rc4_approved_clip.py::opened": (CONSUMER, None, "rc4_approved_picture.opened"),
    C + "rc4_approved_clip.py::_as_framed": (STRUCTURAL, None, "the approved side and depth, in STAGING's own words"),
    C + "rc4_approved_clip.py::staging": (STRUCTURAL, None, "the finished STAGING text and the record"),
    C + "rc4_approved_clip.py::facts": (STRUCTURAL, None, "06's facts and the record"),
    C + "rc4_approved_clip.py::warnings": (CONSUMER, None, "of_shot, for the shots whose instruction was edited"),
    "app/api/routes/rc3_video_request_jobs.py::edit_rc3_video_prompt": (CONSUMER, None, "rc4_approved_clip.warnings"),
    W + "rc3_clip_generation.py::_start_shot": (STRUCTURAL, None, "_start_next, after a clip whose picture is not ready"),
    C + "rc4_approved_clip.py::_never_comes": (AGREEMENT, None, "whether the staged events bring somebody into the shot"),
    C + "rc4_approved_clip.py::_doors_in": (AGREEMENT, None, "the staged arrival of who comes in later: by which opening"),
    # Spatial ownership, stage 5 (rc4_picture_from_approved_enabled): the first picture drawn from the approved positions.
    C + "rc4_approved_picture.py::of_shot": (AGREEMENT, None, "the walked start beside Direction's data; events only for who is just arriving in the first picture"),
    C + "rc4_approved_picture.py::of_direction": (CONSUMER, None, "of_shot, for every shot"),
    C + "rc4_approved_picture.py::_event_of": (AGREEMENT, None, "the staged arrival under way of one person"),
    C + "rc4_approved_picture.py::_things_of": (AGREEMENT, None, "the staged contacts of one person with the place, as the walked state has the thing now"),
    C + "rc4_approved_picture.py::_begun": (AGREEMENT, None, "the staged acts a first picture shows already, or those that end after it"),
    C + "rc4_approved_picture.py::_stayed_at": (AGREEMENT, None, "the walked zones of the shots before, and who was staged to go anywhere since"),
    C + "rc4_approved_picture.py::become": (AGREEMENT, None, "the staging's own notes on a thing and its walked condition, of the shots before; never stored"),
    C + "rc4_approved_picture.py::_conditions": (AGREEMENT, None, "the condition of each thing of a walked state, clause by clause"),
    C + "rc4_approved_picture.py::_resting": (AGREEMENT, None, "who of the walked state is not in this picture, with the contacts and acts of the shots before"),
    C + "rc4_clip_story.py::staged_move": (AGREEMENT, None, "the shot's planned camera move; events only for whether a door is opened in it"),
    C + "rc4_clip_story.py::taken_later": (AGREEMENT, None, "what the walked start has in no hand of the picture, and the staged acts that take it later"),
    C + "rc4_approved_picture.py::differs": (CONSUMER, None, "the place plan against the approved picture"),
    C + "rc4_approved_picture.py::called": (CONSUMER, None, "the names of the people of a shot"),
    C + "rc4_approved_picture.py::doors_by_name": (STRUCTURAL, None, "the IDs and descriptions of the scene's openings, no state read"),
    C + "rc4_approved_picture.py::staged_as": (AGREEMENT, None, "sides and depths of the frame, on the loaded copy; never stored"),
    C + "rc4_approved_picture.py::opened": (AGREEMENT, None, "_opened, for every approved shot of the loaded copy; never stored"),
    C + "rc4_approved_picture.py::_in_order": (AGREEMENT, None, "walk, dispatched: the later shots open as before, with an act moved to the cut"),
    C + "rc4_approved_picture.py::_opened": (AGREEMENT, None, "who comes later out of the frame, an arrival that is over at the cut"),
    # Spatial ownership, stage 4D (rc4_scene_split_enabled): one scene divided into shots again, then those shots staged.
    C + "rc4_direction_rewrite.py::rows": (CONSUMER, None, "the decisions as a request says them, with the values a person was shown"),
    C + "rc4_scene_split.py::request": (CONSUMER, None, "rows; no staged state is sent"),
    C + "rc4_scene_split.py::_told_value": (CONSUMER, None, "the data and the sentence of a moment"),
    C + "rc4_scene_split.py::left_behind": (CONSUMER, None, "what the scene's doors are called"),
    C + "rc4_scene_split.py::judge": (CONSUMER, None, "the walked states, as the questions read them"),
    C + "rc4_scene_split.py::staged": (CONSUMER, None, "the staging's own checks on the reply"),
    C + "rc4_scene_split.py::_strange": (CONSUMER, None, "how many of the staging's own notes there are"),
    "app/services/rc4_scene_split.py::seeing": (CONSUMER, None, "the project's setting, passed on"),
    "app/services/rc4_scene_split.py::_wanted": (CONSUMER, None, "corrections"),
    "app/services/rc4_scene_split.py::plan": (CONSUMER, None, "the request and its price"),
    "app/services/rc4_scene_split.py::_divided": (CONSUMER, None, "corrections and the new shots"),
    "app/services/rc4_scene_split.py::shown": (CONSUMER, None, "judge"),
    "app/services/rc4_scene_split.py::plan_staging": (CONSUMER, None, "initial_state: the scene starts as the one before it ends"),
    "app/services/rc4_scene_split.py::staging_price": (CONSUMER, None, "initial_state, for the length of the request"),
    "app/services/rc4_scene_split.py::judge_staging": (CONSUMER, None, "questions before and after"),
    "app/services/rc4_scene_split.py::worked_out": (CONSUMER, None, "the scene's graph replaced, then _evaluated"),
    "app/services/rc4_scene_split.py::written": (CONSUMER, None, "versioned"),
    "app/services/rc4_scene_split.py::may_undo": (CONSUMER, None, "digest_now"),
    "app/services/rc4_scene_split.py::undone": (CONSUMER, None, "_evaluated"),
    "app/services/rc4_scene_restage.py::_prepared_split": (CONSUMER, None, "the request and price of either step"),
    "app/services/rc4_scene_restage.py::_settle_split": (CONSUMER, None, "worked_out and undone"),
    "app/workers/tasks.py::process_rc4_scene_restage": (CONSUMER, None, "the service's run"),
    "app/api/routes/rc3_approvals.py::_reviewed": (CONSUMER, None, "review and the service's view"),
    "app/api/routes/rc3_approvals.py::preview_rc4_scene_restage": (CONSUMER, None, "the service's preview"),
    "app/api/routes/rc3_approvals.py::start_rc4_scene_restage": (CONSUMER, None, "the service's start"),
    "app/api/routes/rc3_approvals.py::decide_rc4_scene_restage": (CONSUMER, None, "the service's settle"),
    C + "rc4_shot_record_compare.py::clip_face": (STRUCTURAL, None, "HIDDEN_FACE_CUE: a constant, matched in request text"),
    C + "rc4_shot_record_compare.py::clip": (STRUCTURAL, None, "clip_face"),
    C + "rc4_shot_record_compare.py::compare": (STRUCTURAL, None, "clip"),
    "app/services/rc4_shot_record_v2.py::gather": (CONSUMER, None, "record_for and plan_for (world model)"),
    "app/services/rc4_shot_record_v2.py::planner": (CONSUMER, None, "plan_for (world model)"),
    "app/services/rc4_shot_record_v2_build.py::run": (CONSUMER, None, "the core's build, in a process of its own"),
    "app/services/rc4_shot_record_v2_build.py::main": (CONSUMER, None, "run"),
    "app/services/rc4_shot_record_v2.py::refresh": (CONSUMER, None, "gather"),
    "app/services/rc4_shot_record_v2.py::refresh_later": (CONSUMER, None, "refresh"),
    "app/services/rc4_shot_record_v2.py::read": (CONSUMER, None, "gather and stale_reasons"),
    "app/services/rc3_world_model.py::plan_for": (CONSUMER, None, "_in_order, as prepare plans a shot"),
    "app/services/rc4_cast_gate.py::_spec": (CONSUMER, None, "shot_spec, dispatched (who staging has in the shot)"),
    "app/services/rc4_fact_gate.py::storyboard_shots": (CONSUMER, None, "_storyboard_shots, in S2-A's context"),
    "app/services/rc4_fact_gate.py::_storyboard_shots": (CONSUMER, None, "shot, per shot of the Direction"),
    "app/services/rc4_fact_gate.py::step6_shots": (CONSUMER, None, "shot, per shot of the storyboard (06's gate)"),
    "app/services/rc4_fact_gate.py::plan_shots": (CONSUMER, None, "facts_for_shot per shot, then plan_only (review H4: "
                                                  "every shot planned at 05's gate)"),
    # Fix B (2026-12-17): the cameras the approved pictures do not serve, from the same plan 05's gate makes.
    "app/services/rc4_fact_gate.py::view_needs": (CONSUMER, None, "_view_needs, in the gate's own context"),
    "app/services/rc4_fact_gate.py::_view_needs": (CONSUMER, None, "facts_for_shot per shot, then plan_only"),
    # The approved place record's own names for staging's zones, put on the loaded Direction; no state is decided.
    "app/core/rc4_place_names.py::zone_names": (CONSUMER, None, "the graph's zones and its assets"),
    "app/core/rc4_place_names.py::named": (CONSUMER, None, "zone_names"),
    # Starting keyframes (2026-12-17): which shots may be drawn is the gate's own answer, read before any job exists.
    "app/services/rc3_keyframe_start.py::fact_shots": (CONSUMER, None, "the service's storyboard_shots, _with_pictures"),
    "app/services/rc3_keyframe_start.py::_with_pictures": (CONSUMER, None, "shot_spec (who staging leaves out)"),
    "app/services/rc3_keyframe_start.py::refuse_held": (CONSUMER, None, "fact_shots, for a shot the storyboard held"),
    "app/services/rc3_keyframe_start.py::_load": (CONSUMER, None, "fact_shots"),
    "app/services/rc3_keyframe_start.py::readiness": (CONSUMER, None, "_load"),
    "app/services/rc3_keyframe_start.py::start": (CONSUMER, None, "_load"),
    "app/api/routes/rc3_frame_jobs.py::rc3_frames_readiness": (CONSUMER, None, "the service's readiness"),
    "app/api/routes/rc3_frame_jobs.py::start_rc3_frames": (CONSUMER, None, "the service's start"),
    "app/api/routes/rc3_frame_jobs.py::submit_rc3_frame_job": (CONSUMER, None, "refuse_held"),
    W + "rc3_frame_generation.py::_start_next_frame": (CONSUMER, None, "refuse_held, for the next shot of the chain"),
    W + "rc3_frame_generation.py::go_on_after_frame": (CONSUMER, None,
                                                        "the chain after a frame stored by a run that ended (via _start_next_frame)"),
    "app/workers/handlers/rc3_clip_generation.py::_fact_gate": (CONSUMER, None, "the service's shot (the clip's gate)"),
    # World builder (section 3): the Step 3 editor's lists of the Direction's spots and doors, read through the scene
    # graph's own readers (_current_graph_with, _scene, _zones, _openings); nothing is planned or written.
    "app/services/rc4_fact_gate.py::staging_lists": (CONSUMER, None, "the scene graph's readers, per shot of the place"),
    "app/api/routes/rc4_room_records.py::pack_staging": (CONSUMER, None, "the service's staging_lists"),
    # Slice 3: the Direction's fact check reads the staged scenes through the gate's own readers.
    C + "rc4_direction_facts.py::checkable": (CONSUMER, None, "sceneGraphDigest, for the check only (an edit's staging)"),
    "app/services/rc4_fact_gate.py::_cues": (CONSUMER, None, "the scene graph's shot (performances' cues)"),
    "app/services/rc4_fact_gate.py::direction_facts": (CONSUMER, None, "shot_spec and facts_for_shot per shot, plan_shots"),
    "app/workers/handlers/rc3_direction_generation.py::direction_fact_check": (CONSUMER, None,
                                                                               "the service's direction_facts"),
    "app/api/routes/rc3_approvals.py::_fact_check_for_approval": (CONSUMER, None, "the service's direction_facts"),
    "app/api/routes/rc3_approvals.py::approve_rc3_direction": (CONSUMER, None, "_fact_check_for_approval"),
    "app/api/routes/rc3_direction_jobs.py::_edit_fact_check": (CONSUMER, None, "the service's direction_facts, twice"),
    "app/api/routes/rc3_direction_jobs.py::edit_rc3_direction": (CONSUMER, None, "_edit_fact_check"),
    "app/api/routes/rc3_direction_jobs.py::set_rc3_viewpoint": (CONSUMER, None,
                                                                "facts_for_shot (viewpoint) and direction_facts"),
    "app/services/rc4_fact_gate.py::base_of": (CONSUMER, None, "shot, for a continuity picture's freshness"),
    # Slice 4 (rc4_render_contract): the clip's contract and 05's recompile read the shot as the keyframe's gate does
    "app/services/rc4_render_contract.py::for_clip": (CONSUMER, None, "facts_for_shot and plan_only, as the keyframe"),
    "app/services/rc4_render_contract.py::recompile_plan": (CONSUMER, None,
                                                            "facts_for_shot, plan_only and shot_spec for 05's frame"),
    "app/api/routes/rc3_storyboard_jobs.py::_recompile": (CONSUMER, None, "the service's recompile_plan"),
    "app/api/routes/rc3_storyboard_jobs.py::edit_rc3_storyboard": (CONSUMER, None, "_recompile (recompile and keep)"),
    "app/api/routes/rc3_storyboard_jobs.py::bind_rc3_storyboard_background": (CONSUMER, None, "the shadow record v2's "
                                                                              "refresh_later (off: nothing)"),
    "app/workers/handlers/rc3_clip_generation.py::_base_of": (CONSUMER, None, "the service's base_of (a chained clip)"),
    # Slice 6 (rc4_fact_sync_enabled): fact synchronisation reads the shots through Slice 1's step6_shots / shot and
    # Slice 4's compile_now (for_clip's compile, split out so the report compiles the contract as the clip does)
    "app/services/rc4_render_contract.py::compile_now": (CONSUMER, None, "facts_for_shot and plan_only, as for_clip"),
    "app/services/rc4_fact_sync.py::_context": (CONSUMER, None, "step6_shots and compile_now, per shot of the storyboard"),
    "app/services/rc4_fact_sync.py::episode_report": (CONSUMER, None, "_context"),
    "app/services/rc4_fact_sync.py::cut_refusal": (CONSUMER, None, "_context (the cut's takes)"),
    "app/services/rc4_fact_sync.py::accept_refusal": (CONSUMER, None, "cut_refusal's _context (the final video)"),
    "app/services/rc4_fact_sync.py::resync_check": (CONSUMER, None, "the gate service's shot (05's free update)"),
    "app/api/routes/rc4_fact_sync.py::fact_sync": (CONSUMER, None, "the service's episode_report"),
    "app/api/routes/rc3_cut_jobs.py::accept_rc3_cut": (CONSUMER, None, "the service's accept_refusal"),
    # SC-2c: the presence check reads a staging reply's in_frame and performances; who is there comes from the engine
    # result stage_scenes passes it (its evaluated states), never from a walk of its own. The repair's scope (SC2C-R-H1)
    # compares the first and the repaired reply's in_frame, performances and reacts_to.
    C + "rc3_presence.py::_kept": (ACTING, None, "in_frame and performances of one staged shot"),
    C + "rc3_presence.py::check": (ACTING, None, "in_frame and performances against the engine result it is given"),
    C + "rc3_presence.py::scope_reasons": (ACTING, None, "in_frame, performances and reacts_to of the first and the "
                                                         "repaired reply"),
    # --- monitoring (S0): F2 is open; these are the documented v1 transitions on stamped graphs ----------------------
    C + "rc3_scene_state.py::_events": (MONITORING, None, "S0"),
    C + "rc3_scene_state.py::_first_kind": (MONITORING, None, "S0"),
    C + "rc3_scene_state.py::_snapshot": (MONITORING, None, "S0"),
    C + "rc3_scene_state.py::_within_scene": (MONITORING, None, "S0: apply_event, unguarded (F2)"),
    C + "rc3_scene_state.py::episode_state": (MONITORING, None, "S0 (the adopted CT25 lives here; held_items retired, HQ-1)"),
    W + "rc3_direction_generation.py::_scene_state": (MONITORING, None, "runs the S0 monitor"),
    # --- orchestration (P4-C) -----------------------------------------------------------------------------------------
    C + "rc3_staging.py::stage_scenes": (ORCHESTRATION, None, "staging chain: check and end_state on staging replies; "
                                                             "the v4 path evaluates, repairs, stamps (P4-C-7a)"),
    # Spatial ownership, stage 2 (rc3_staging_first_picture_enabled): the reply, before the engine evaluates it.
    # Spatial ownership, stage 2F (rc4_staging_versions_enabled): the digests stored beside the scenes when staging is written. A
    # stamped scene is walked by its own engine directly (the answer route has no readers registered); one that cannot be
    # walked is written as not staged, as every reader goes without it. Nothing here gives anybody a state.
    C + "rc4_staging_versions.py::_view": (ORCHESTRATION, None, "who is where and what the camera sees, from what _walked gives"),
    C + "rc4_staging_versions.py::_shots_of": (ORCHESTRATION, None, "the scene's shots, no state read"),
    C + "rc4_staging_versions.py::_walked": (ORCHESTRATION, None, "walk_v2 for a stamped scene, walk for another, for a digest"),
    C + "rc4_staging_versions.py::scene_shots": (ORCHESTRATION, None, "each shot's digest, from what _walked gives"),
    C + "rc4_staging_versions.py::shots_of": (ORCHESTRATION, None, "each shot's digest with those of the shots it is planned from"),
    C + "rc4_staging_versions.py::record_for": (ORCHESTRATION, None, "the record of all scenes, from shots_of"),
    C + "rc4_staging_versions.py::version_docs": (ORCHESTRATION, None, "the scenes copied whole into their versions"),
    C + "rc4_staging_versions.py::versioned": (ORCHESTRATION, None, "the record and the versions of a write of the scenes"),
    W + "rc3_direction_generation.py::_staging_versions": (ORCHESTRATION, None, "the same, when a Direction is first staged"),
    C + "rc3_first_picture.py::settled": (ORCHESTRATION, None, "the staging reply's own added fields, no state read"),
    C + "rc3_first_picture.py::_conditions": (ORCHESTRATION, None, "settled and as_asked: the reply's own paragraphs of an injury, no state read"),
    C + "rc3_first_picture.py::injured_here": (ORCHESTRATION, None, "the reply's own injure events by person, no state read"),
    C + "rc3_first_picture.py::unasked": (ORCHESTRATION, None, "the repair check's: what two replies let somebody unnamed move, no state read"),
    C + "rc3_first_picture.py::_shot": (ORCHESTRATION, None, "settled: one shot"),
    C + "rc3_first_picture.py::_events": (ORCHESTRATION, None, "settled: one shot's events"),
    C + "rc3_first_picture.py::as_asked": (ORCHESTRATION, None, "the settled reply as the schema asks for it, for a repair's request"),
    C + "rc3_first_picture.py::gone": (ORCHESTRATION, None, "the presence check's: who the verified walk has out of a whole shot"),
    C + "rc3_first_picture.py::shut_away": (ORCHESTRATION, None, "the presence check's: who is behind a shut door from all a shot frames; reads, never writes"),
    C + "rc3_first_picture.py::told": (ORCHESTRATION, None, "one event's own words, for its printed sentence"),
    C + "rc3_first_picture.py::open_points": (ORCHESTRATION, None, "what a staged shot leaves open, for the engine's findings"),
    C + "rc3_first_picture.py::_arrivals": (ORCHESTRATION, None, "settled: an open followed by its actor's own coming in"),
    C + "rc3_first_picture.py::_told_fire": (ORCHESTRATION, None, "one fire's own words"),
    C + "rc3_first_picture.py::_tell_fire": (ORCHESTRATION, None, "the engine's: writes a fire into the condition words of the state it is given"),
    C + "rc3_first_picture.py::fire": (ORCHESTRATION, None, "the engine's: burn and extinguish on the state it walks"),
    C + "rc3_first_picture.py::changed": (ORCHESTRATION, None, "the engine's: after another change of a condition"),
    C + "rc3_first_picture.py::fires_at_start": (ORCHESTRATION, None, "the engine's: the entry's list, into the start state it builds"),
    C + "rc3_first_picture.py::unlit": (ORCHESTRATION, None, "the engine's: takes a fire no event lit back out of the start it composes"),
    C + "rc3_first_picture.py::carry_fires": (ORCHESTRATION, None, "the engine's: from the verified end of the scene before into the start it composes"),
    C + "rc3_first_picture.py::against_state": (ORCHESTRATION, None, "the engine's: each note against the state the walk has for that shot; reads, never writes"),
    C + "rc3_staging.py::speaking_two_shots": (ORCHESTRATION, None, "2026-12-19: the staging reply's shot sizes and who speaks, "
                                                            "before any state is computed from it"),
    C + "rc3_staging.py::_engine_shots": (ORCHESTRATION, None, "SC2C-R-M8: the shots whose event change the repair "
                                                               "verifier accepts on the engine's violations alone"),
    C + "rc3_staging.py::_ended_by_walk": (ORCHESTRATION, None, "D9: the fact parts the verified walk ended, from the "
                                                                "engine result's reader.entry (N2-2a)"),
    # SC-2c: a staged reply's events, counted for a witness's repair instruction and read for the repair's scope (the
    # reaction it names is an event of that shot); never applied to a state.
    C + "rc3_presence.py::_events": (ORCHESTRATION, None, "a staged shot's events, for the repair instruction and scope"),
    # SC2C-R-M4/L5: the event a reacts_to names, and whether a kept reaction still names the same event (by the repair
    # verifier's event identity) after a repair that inserted one; never applied to a state.
    C + "rc3_presence.py::_named_event": (ORCHESTRATION, None, "the staged event a reacts_to names, for the scope"),
    C + "rc3_presence.py::_event_gone": (ORCHESTRATION, None, "whether a first event's identity is missing from the "
                                                              "repaired shot, for the scope (SC2C-R-L7)"),
    C + "rc3_presence.py::_same_reaction": (ACTING, None, "a kept reacts_to of the first and the repaired reply, "
                                                          "compared by the event it names"),
    # SA-P4 P4-D-0: the pure review module; it reads stored scene records, and only the engine evaluates them.
    C + "rc3_state_review.py::_answer_view": (ORCHESTRATION, None, "a record without what an answer may change "
                                                                   "(P4-D-3)"),
    C + "rc3_state_review.py::answer_item": (ORCHESTRATION, None, "one owner answer: refusals, replay, recomputed "
                                                                  "codes (P4-D-3)"),
    "app/api/routes/rc3_approvals.py::answer_rc3_state_review": (ORCHESTRATION, None, "the owner-only answer route; "
                                                                                     "returns the answered item "
                                                                                     "(P4-D-3)"),
    C + "rc3_state_review.py::_carry_rejected_repair": (ORCHESTRATION, None, "the rejected repair carried once (D-5)"),
    C + "rc3_state_review.py::_changes_state": (ORCHESTRATION, None, "accepting a staged value, or a change of mind "
                                                                     "about one: fingerprints, replay, recomputed "
                                                                     "derived fields (P4-D-4c)"),
    C + "rc3_state_review.py::answer_report": (ORCHESTRATION, None, "changed scenes, newly open items, stale answers "
                                                                    "(P4-D-4c, AS-9)"),
    C + "rc3_state_review.py::impossible": (ORCHESTRATION, None, "never-acceptable rules an answer adds, and scenes "
                                                                 "it leaves unwalked (P4-D-4c, R5)"),
    C + "rc3_state_review.py::_checked_chain": (ORCHESTRATION, None, "the stored chain checked against the records"),
    C + "rc3_state_review.py::facts_of": (ORCHESTRATION, None, "each staged scene's stored stateFacts, read in full or "
                                                               "refused; a staged scene is one with a graph (N2-2b)"),
    C + "rc3_state_review.py::people_of": (ORCHESTRATION, None, "the staged scenes' stored statePeople map, read in "
                                                                "full or refused; one map for every staged scene "
                                                                "(PV12-F2)"),
    C + "rc3_state_review.py::refinements_of": (ORCHESTRATION, None, "each scene's stored stateRefinements mark, read "
                                                                     "in full or refused (PV12-F2b)"),
    C + "rc3_state_review.py::boundaries_of": (ORCHESTRATION, None, "each scene's stored stateBoundary mark, read in "
                                                                    "full or refused (PV12b)"),
    C + "rc3_state_review.py::ledger_operation": (ORCHESTRATION, None, "whether an answer takes the guarded ledger "
                                                                       "path, from the stored item (N2-3)"),
    "app/api/routes/rc3_approvals.py::_ledger_path": (ORCHESTRATION, None, "the answer route's pre-read choosing the "
                                                                           "guarded ledger path (N2-3)"),
    C + "rc3_state_review.py::_last_camera": (ORCHESTRATION, None, "the predecessor's last camera (K-1)"),
    C + "rc3_state_review.py::_passthrough_of": (ORCHESTRATION, None, "an unwalked scene, from its stamp"),
    C + "rc3_state_review.py::_reader": (ORCHESTRATION, None, "the stored reader context, from the stamp"),
    C + "rc3_state_review.py::check_errors": (ORCHESTRATION, None, "state codes recomputed, others kept (D-6)"),
    C + "rc3_state_review.py::replay": (ORCHESTRATION, None, "every stamped scene re-evaluated by the engine along "
                                                              "the staged chain (D-3)"),
    C + "rc3_state_review.py::self_check": (ORCHESTRATION, None, "the chain reproduces every record (K-1)"),
    C + "rc3_state_review.py::state_chain": (ORCHESTRATION, None, "the chain staging used (K-1)"),
    C + "rc3_state_review.py::state_codes": (ORCHESTRATION, None, "STATE_REVIEW, STAGING_FAILED, STATE_UNVERIFIED"),
    C + "rc3_state_review.py::summary": (ORCHESTRATION, None, "the B6 summary (D-14)"),
    W + "rc3_cut_generation.py::_keep_end_state": (ORCHESTRATION, None, "a stamped failure clears rc3EndState; "
                                                                        "proposals apart (P4-C-5)"),
    W + "rc3_direction_generation.py::_stage": (ORCHESTRATION, None, "derived fields; a stamped failure leaves the "
                                                                    "field out, direction to review (P4-C-6); the "
                                                                    "v4 staging path when on (P4-C-7b)"),
    W + "rc3_direction_generation.py::process_rc3_direction": (ORCHESTRATION, None, "direction job; v4: STATE_REVIEW, "
                                                                                    "STAGING_FAILED and STATE_UNVERIFIED "
                                                                                    "codes, the summary, S0 skipped "
                                                                                    "(P4-C-7b), the state chain (P4-D-1)"),
    W + "rc3_direction_generation.py::_verified_state_chain": (ORCHESTRATION, None, "the staged chain, kept only when "
                                                                                    "it reproduces every record "
                                                                                    "(P4-D-1, K-1)"),
    W + "rc3_direction_generation.py::_opening_inputs": (ORCHESTRATION, None, "the previous episode's verified exit "
                                                                              "(engine, via rc3_state_review) and W1 "
                                                                              "skip, read before 03; an unreadable "
                                                                              "stamp fails the job (P4-C-7c-4)"),
    C + "rc3_place_names.py::_slots": (ORCHESTRATION, None, "the place plan: where a reply holds a zone or opening ID, "
                                                            "read before the engine judges it (2026-12-19)"),
    C + "rc3_place_names.py::adopt": (ORCHESTRATION, None, "the place plan: a repair's names put into the first reply, "
                                                           "which the engine then evaluates (2026-12-19)"),
    C + "rc3_derived.py::staged_fields": (ORCHESTRATION, None, "derived fields, moved from _stage (P4-D-4a); a stamped "
                                                               "failure leaves the field out (P4-C-6)"),
    C + "rc3_derived.py::derive": (ORCHESTRATION, None, "every derived field from one set of inputs (P4-D-4a)"),
    # --- Step 4 blocking: advice, shown and never sent ------------------------------------------------------------------
    C + "rc3_blocking.py::_Geo": (PLANNING, None, "the stamp's room geometry, or a v1 graph's own zones"),
    C + "rc3_blocking.py::_engine": (PLANNING, None, "the graph's own walk and initial_state: v1's, or the v2 engine's own "
                                                     "readers, with nothing registered (owner decision 2026-11-25)"),
    C + "rc3_blocking.py::_Walked": (PLANNING, None, "walk and initial_state, through _engine; the state after each event "
                                                     "and shot by walks cut there"),
    C + "rc3_blocking.py::_frame": (PLANNING, None, "in_frame by entity"),
    C + "rc3_blocking.py::_scene_plan": (PLANNING, None, "one scene from its walked states"),
    C + "rc3_blocking.py::plan": (PLANNING, None, "every scene; a stamped failure is state_unavailable for its scene only"),
    C + "rc3_blocking.py::_frame_findings": (PLANNING, None, "in_frame against the dispatched start state"),
    C + "rc3_blocking.py::_acting_findings": (PLANNING, None, "performances and in_frame against the dispatched states"),
    C + "rc3_blocking.py::_screen": (PLANNING, None, "in_frame sides across a scene"),
    C + "rc3_blocking.py::_start_findings": (PLANNING, None, "the dispatched entry's gaps"),
    C + "rc3_blocking.py::_known_facing": (PLANNING, None, "the ID pattern only"),
    # --- other namespaces: the same key names, not a scene graph ---------------------------------------------------
    C + "qa_oracle.py::Run": (OTHER, None, "the QA oracle's own events"),
    C + "rc3_fidelity.py::candidates": (OTHER, None, "the script's events"),
    C + "rc3_script.py::build_editorial_contract": (OTHER, None, "the script's events"),
    C + "rc3_source_checks.py::_coverage": (OTHER, None, "the StoryPack's events (audit RC3-13)"),
    C + "rc3_source_checks.py::_script_references": (OTHER, None, "the StoryPack's event IDs (audit P2)"),
    C + "rc3_source_checks.py::_dropped_lines": (OTHER, None, "lines R1 quotes in the StoryPack's events (audit P2)"),
    C + "rc3_source_checks.py::_texts": (OTHER, None, "the StoryPack's event texts (audit P2)"),
    C + "rc3_source_checks.py::_event_paragraphs": (OTHER, None, "the StoryPack's event citations (audit P2)"),
    C + "rc3_adaptation_rules.py::event_status": (OTHER, None, "the StoryPack's events and citations (F1-02)"),
    "app/services/rc4_narrative/analysis.py::_known_refs": (OTHER, None, "the StoryPack's event IDs, to clean the "
                                                                        "narrative plan's refs (Stream B)"),
    "app/prompts/rc3_first_picture_blocks.py::with_fields": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_ability_verbs": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_constrained": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_constrained_v4": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_expression": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_identity_verbs": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_voice": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::_with_world": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_staging.py::performance_schema": (OTHER, None, "the reply schema's keys"),
    "app/prompts/rc3_step3_planning.py::with_condition_refinements": (OTHER, None, "the reply schema's keys "
                                                                                   "(PV12-F2b)"),
    "app/services/rc3_background_bible.py::BibleStore": (OTHER, None, "a Bible store's entry"),
    C + "rc4_shot_contract.py::stale_findings": (CONSUMER, None, "the walked start against the shot's words"),
}
OPAQUE = frozenset(k for k, (cls, _how, _why) in CLASSIFICATION.items() if cls == OTHER)


@pytest.fixture(scope="module")
def found() -> dict[str, Entry]:
    return inventory(opaque=OPAQUE)


# --- 1. the inventory -------------------------------------------------------------------------------------------------


def test_every_state_reading_function_is_classified_and_nothing_else(found):
    unclassified = sorted(set(found) - set(CLASSIFICATION))
    stale = sorted(set(CLASSIFICATION) - set(found))
    assert not unclassified, f"new state-reading functions, classify them: {unclassified}"
    assert not stale, f"no longer read state, remove them: {stale}"


def test_the_inventory_finds_the_known_readers_through_every_import_form(found):
    """Discovery is not a list: it resolves ``import ... as``, ``from app.core import``, ``from module import name`` and
    call chains across modules, down to the workers' task wrappers."""
    assert {"rc3_vocal_state.py::_locate"} <= {k.split("/")[-1] for k in found}
    assert "app/core/rc3_vocal_state.py::vocal_states" in found["app/workers/handlers/rc3_lipsync.py::line_delivery"].calls_other
    assert "app/workers/handlers/rc3_calls.py::zone_view_sources" in \
        found["app/workers/handlers/rc3_frame_generation.py::process_rc3_frame"].calls_other  # from-import of a name
    assert "app/workers/tasks.py::process_rc3_frame_job" in found


# --- 2. rules per class (AST) -----------------------------------------------------------------------------------------


def _reached(found: dict[str, Entry], key: str) -> set[str]:
    e = found[key]
    return {*e.calls_local, *e.calls_other}


@pytest.mark.parametrize("key", sorted(k for k, c in CLASSIFICATION.items() if c[0] == V2))
def test_each_v2_reader_shows_its_dispatch(key, found):
    e, how = found[key], CLASSIFICATION[key][1]
    assert not e.sg & V1_ONLY or {"_stamped", "_v2"} <= e.sg, f"{key} calls a v1 state helper outside its v1 body"
    if how == "self":
        assert {"_stamped", "_v2"} <= e.sg, key
    elif how.startswith("via:"):
        helper = f"{e.module}::{how[4:]}"
        assert CLASSIFICATION[helper][1] == "self" and {"_stamped", "_v2"} <= found[helper].sg, key
        assert helper in _reached(found, key) or key in _reached(found, helper), f"{key} is not linked to {helper}"
    elif how == "sg":
        assert e.sg & DISPATCHED and not e.raw & {"events", "entry"}, key
    else:
        assert how == "calls" and not e.sg & (V1_ONLY | DISPATCHED) and not e.raw & {"events", "entry"}, key
        assert any(CLASSIFICATION.get(k, ("",))[0] == V2 for k in _reached(found, key)), key


@pytest.mark.parametrize("key", sorted(k for k, c in CLASSIFICATION.items() if c[0] == V2))
def test_no_v2_reader_falls_back_after_a_failure(key, found):
    """A v2 reader never catches anything around its reads: a stamped failure always reaches the caller."""
    handlers = [n for n in ast.walk(found[key].node) if isinstance(n, ast.ExceptHandler)]
    assert handlers == [], f"{key} catches a failure"


def test_only_the_s0_monitor_calls_a_v1_state_helper(found):
    users = {k for k, e in found.items() if e.sg & V1_ONLY and not {"_stamped", "_v2"} <= e.sg}
    assert users == {k for k, c in CLASSIFICATION.items() if c[0] in (MONITORING, ORCHESTRATION) and found[k].sg & V1_ONLY}
    assert all(CLASSIFICATION[k][0] in (MONITORING, ORCHESTRATION) for k in users)


@pytest.mark.parametrize("cls", [CONSUMER, STRUCTURAL, ACTING])
def test_consumers_structural_and_acting_functions_read_no_state_themselves(cls, found):
    for key, (c, _how, _why) in CLASSIFICATION.items():
        if c != cls:
            continue
        e = found[key]
        assert not e.sg & V1_ONLY and not e.raw & {"events", "entry"}, key
        if cls != CONSUMER:
            assert not e.sg & DISPATCHED, key  # structural and acting code never reads a state
        if cls == ACTING:
            assert e.raw <= {"in_frame", "performances", "reacts_to", "graph", "sceneGraphs"}, key


def test_planning_functions_read_state_through_the_dispatched_functions_only(found):
    """Step 4 blocking: no v1 state helper, no raw entry, no state but ``walk`` and ``initial_state``."""
    for key, (c, _how, _why) in CLASSIFICATION.items():
        if c == PLANNING:
            e = found[key]
            assert not e.sg & V1_ONLY and "entry" not in e.raw, key
            assert e.sg & DISPATCHED <= {"walk", "initial_state"}, key


def test_the_agreement_reads_state_through_the_dispatched_functions_only(found):
    keys = [k for k, (c, _how, _why) in CLASSIFICATION.items() if c == AGREEMENT]
    assert keys
    for key in keys:
        # NAMES_ONLY: it writes a thing's name in staging's entry and in the verified one alike, and reads no state
        names_only = CLASSIFICATION[key][2].startswith("NAMES_ONLY") and found[key].sg == {"_scene"} and key.endswith("::_renamed")
        assert not found[key].sg & V1_ONLY and (names_only or "entry" not in found[key].raw), key
        assert found[key].sg & DISPATCHED <= {"walk", "names_for_shot"}, key


def test_other_namespace_functions_touch_no_scene_graph(found):
    for key in OPAQUE:
        assert other_namespace(found[key]), key


def test_the_s0_monitor_is_the_documented_f2_exception():
    readers_b2 = (BACKEND / "tests" / "test_rc3_state_v2_readers_b2.py").read_text()
    assert "def test_f2_the_s0_monitor_never_runs_v1_transitions_on_a_stamped_graph" in readers_b2
    assert "xfail" in readers_b2.split("def test_f2_the_s0_monitor_never_runs_v1_transitions_on_a_stamped_graph")[0][-400:]


# --- 3. runtime: every v2 reader on the stamped REF, any v1 state body trapped ---------------------------------------


class _Trap(dict):
    """Staging's raw entry of a stamped graph: a v1 state body starts from it, a v2 reader never reads it."""

    def _fire(self, *a, **k):
        raise AssertionError("a v1 state body read the raw entry of a stamped graph")

    __getitem__ = get = keys = items = values = __iter__ = __contains__ = __len__ = _fire


class _Env:
    def __init__(self, unwalked: str | None = None, monkeypatch=None):
        s02, s03, episode = _ref()
        if unwalked:
            s03 = v2.scene_record(s.ref_s03(), _passthrough(unwalked, episode["scenes"][0]["effectiveExit"],
                                                            monkeypatch))["graph"]
        self.s02, self.s03 = copy.deepcopy(s02), copy.deepcopy(s03)
        for g in (self.s02, self.s03):
            g["scene"]["entry"] = _Trap(g["scene"]["entry"])
        self.doc = {**_doc(("S02_MEETING", self.s02), ("S03_WARNING", self.s03)), "assets": []}
        self.direction, self.graphs = self.doc["direction"], self.doc["sceneGraphs"]
        self.shots = [x["shot_id"] for x in self.direction["shots"]]
        assets = [{"asset_id": "a_host", "kind": "character", "entity_ref": HOST}]
        self.assets = assets
        self.located = {"shots": [{**x, "asset_ids": ["a_host"]} for x in self.direction["shots"]]}
        self.locations = {"S02_MEETING": "L_HOME", "S03_WARNING": "L_HOME"}


def _told(e: _Env) -> dict:
    """The same document with a shot's approved words, which the clip's story reads (2026-12-19)."""
    shots = [{**x, "entry_state": "The yard is empty.", "acting": [{"actor_ref": HOST, "beat_id": "B", "instruction": "Waits."}]}
             for x in e.direction["shots"]]
    return {**e.doc, "direction": {**e.direction, "shots": shots}}


def _watched(e: _Env) -> dict:
    """The same, with somebody who acts in it only from where the camera stands (2026-12-20)."""
    act = {"actor_ref": "C_WATCHER", "beat_id": "B", "instruction": "Only her right hand comes into the frame from the lower edge."}
    doc = _told(e)
    return {**doc, "direction": {**doc["direction"], "shots": [{**x, "acting": [act]} for x in doc["direction"]["shots"]]}}


FACT = {"entryId": "e-1", "projectId": "p-1", "entityId": HOST, "name": HOST, "attribute": "condition",
        "value": "injured", "scope": "arc"}
PROFILES = [{"abilityId": "AB_FLIGHT", "ownerKey": "host", "name": "flight", "status": "approved"}]
EPISODE = {"projectId": "p", "runId": "r", "directionId": "d"}
EXERCISERS = {
    C + "rc3_episode_state.py::end_state_from_graphs":
        lambda e: rc3_episode_state.end_state_from_graphs(e.direction, e.graphs, SCRIPT),
    C + "rc3_episode_state.py::episode_end_state": lambda e: rc3_episode_state.episode_end_state(e.doc, SCRIPT),
    C + "rc3_handoff_carry.py::facts_for_shot": lambda e: [rc3_handoff_carry.facts_for_shot(e.doc, sid) for sid in e.shots],
    C + "rc3_handoff_carry.py::shot_facts": lambda e: rc3_handoff_carry.shot_facts(e.doc, e.shots),
    C + "rc3_world_model.py::shot_inputs": lambda e: [rc3_world_model.shot_inputs(e.doc, sid) for sid in e.shots],
    C + "rc3_ledger.py::_shot_events": lambda e: [rc3_ledger._shot_events(g) for g in (e.s02, e.s03)],
    C + "rc3_ledger.py::proposals_from_graphs":
        lambda e: rc3_ledger.proposals_from_graphs(e.direction, e.graphs, EPISODE, world=True, locations=e.locations),
    C + "rc3_ledger.py::contradictions": lambda e: rc3_ledger.contradictions([FACT], e.direction, e.graphs),
    C + "rc3_shot_spec.py::build": lambda e: [rc3_shot_spec.build(e.doc, sid, {HOST}) for sid in e.shots],
    C + "rc3_shot_spec.py::_shot": lambda e: rc3_shot_spec._shot(e.s03, "SH012"),
    C + "rc3_sound_plan.py::plan_from_graphs": lambda e: rc3_sound_plan.plan_from_graphs(e.direction, e.graphs),
    C + "rc3_sound_plan.py::_foley": lambda e: rc3_sound_plan.plan_from_graphs(e.direction, e.graphs)["scenes"][0]["foley"],
    C + "rc3_sound_plan.py::sound_plan": lambda e: rc3_sound_plan.sound_plan(e.doc),
    C + "rc3_state_refs.py::asset_facts":
        lambda e: rc3_state_refs.asset_facts(e.located, e.graphs, None, e.locations, e.assets),
    C + "rc3_state_refs.py::shot_states":
        lambda e: rc3_state_refs.shot_states(e.located, e.graphs, None, e.locations, e.assets),
    C + "rc3_visual_qa.py::keyframe_checklist":
        lambda e: [vq.keyframe_checklist(e.doc, sid, conditions=True, sheet_look=True) for sid in e.shots],
    C + "rc3_visual_qa.py::clip_checklist":
        lambda e: [vq.clip_checklist(e.doc, sid, HOST, timing=True, conditions=True, lasting=True, abilities=True)
                   for sid in e.shots],
    C + "rc3_visual_qa.py::cast_names": lambda e: [vq.cast_names(e.doc, sid) for sid in e.shots],
    C + "rc4_clip_story.py::_props_held": lambda e: [rc4_clip_story._props_held(e.doc, sid) for sid in e.shots],
    C + "rc4_clip_story.py::_unnamed": lambda e: [rc4_clip_story._unnamed(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::reaching": lambda e: [rc4_clip_story.reaching(_watched(e), sid, {"C_WATCHER": "Mina"}) for sid in e.shots],
    C + "rc4_clip_story.py::block": lambda e: [rc4_clip_story.block(_watched(e), sid, {"C_WATCHER": "Mina"}, {"C_WATCHER": "Mina"}) for sid in e.shots],
    C + "rc4_clip_story.py::later": lambda e: [rc4_clip_story.later(_told(e), sid, {HOST: "Host"}, {}) for sid in e.shots],
    C + "rc4_clip_story.py::put_away": lambda e: [rc4_clip_story.put_away(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::eyes_of": lambda e: [rc4_clip_story.eyes_of(_watched(e), sid, {"C_WATCHER": "Mina"}) for sid in e.shots],
    C + "rc4_clip_story.py::_wears": lambda e: [rc4_clip_story._wears(_told(e), sid, HOST) for sid in e.shots],
    C + "rc4_clip_story.py::brought_out": lambda e: [rc4_clip_story.brought_out(_told(e), sid, {}) for sid in e.shots],
    C + "rc4_clip_story.py::_there_before": lambda e: [rc4_clip_story._there_before(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::asked_as_approved":
        lambda e: [rc4_clip_story.asked_as_approved([{"kind": "holding", "question": "?"}], _told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::facts_as_approved":
        lambda e: [rc4_clip_story.facts_as_approved([{"shot_id": sid, "start_frame": {}}], _told(e), {HOST: "Host"}) for sid in e.shots],
    C + "rc4_clip_story.py::_the_door":
        lambda e: [rc4_clip_story._the_door({"openings": []}, _told(e), sid, "x", 1) for sid in e.shots],
    C + "rc4_clip_story.py::doors_move": lambda e: [rc4_clip_story.doors_move(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::who_stops": lambda e: [rc4_clip_story.who_stops(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::stops_from_beyond": lambda e: [rc4_clip_story.stops_from_beyond(_told(e), sid, {}, {}) for sid in e.shots],
    C + "rc4_clip_story.py::stopped_doors": lambda e: [rc4_clip_story.stopped_doors(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::beyond_a_door": lambda e: [rc4_clip_story.beyond_a_door(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::place_stays":
        lambda e: [rc4_clip_story.place_stays(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R"}) for sid in e.shots],
    C + "rc4_clip_story.py::door_facts":
        lambda e: [rc4_clip_story.door_facts(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R"}) for sid in e.shots],
    C + "rc4_door_in_picture.py::taking_part":
        lambda e: [rc4_door_in_picture.taking_part(_told(e), sid, _PLANNED, _SEEN) for sid in e.shots],
    C + "rc4_door_in_picture.py::keep_in_view":
        lambda e: [rc4_door_in_picture.keep_in_view(_PLANNED, _told(e), sid, _SEEN, lambda ids: _SEEN) for sid in e.shots],
    C + "rc4_door_in_picture.py::door_hand":
        lambda e: [rc4_door_in_picture.door_hand(_PLANNED, _told(e), sid, _SEEN, []) for sid in e.shots],
    C + "rc4_end_picture.py::needed":
        lambda e: [rc4_end_picture.needed({**_told(e), "direction": {**e.direction, "shots": [
            {**s, "exit_state": "The yard is full."} for s in e.direction["shots"]]}}, sid, {"people": [], "items": []}) for sid in e.shots],
    C + "rc4_end_picture.py::doors_at_end":
        lambda e: [rc4_end_picture.doors_at_end(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R", "x": 0.0, "y": 0.0}) for sid in e.shots],
    C + "rc4_end_picture.py::_doors_of_staging": lambda e: [rc4_end_picture._doors_of_staging(_told(e), sid, None) for sid in e.shots],
    C + "rc4_end_picture.py::held": lambda e: [rc4_end_picture.held(_told(e), sid, _ANYBODY) for sid in e.shots],
    C + "rc4_end_picture.py::placed": lambda e: [rc4_end_picture.placed({**_told(e), "direction": {**e.direction, "shots": [
        {**x, "exit_state": "Mina stands by the gate."} for x in _told(e)["direction"]["shots"]]}}, sid, {HOST: "Mina"}) for sid in e.shots],
    C + "rc4_clip_story.py::taken_out_in": lambda e: [rc4_clip_story.taken_out_in(_told(e), sid, "x") for sid in e.shots],
    C + "rc3_frame_prompt.py::now_is": lambda e: [rc3_frame_prompt.now_is(e.doc, sid) for sid in e.shots],
    C + "rc4_approved_acting.py::_names": lambda e: [rc4_approved_acting._names(_told(e), sid) for sid in e.shots],
    C + "rc4_approved_acting.py::as_approved":
        lambda e: [rc4_approved_acting.as_approved("Host: jaw set.", _told(e), sid) for sid in e.shots],
    C + "rc4_approved_acting.py::questions": lambda e: [rc4_approved_acting.questions([], _told(e), sid) for sid in e.shots],
    C + "rc4_approved_acting.py::opening_words": lambda e: [rc4_approved_acting.opening_words(_told(e), sid) for sid in e.shots],
    C + "rc4_clip_story.py::names_of_items": lambda e: [rc4_clip_story.names_of_items(_told(e), sid) for sid in e.shots],
    C + "rc4_end_picture.py::must_be":
        lambda e: [rc4_end_picture.must_be(_told(e), sid, [f"Door: {rc4_clip_story.NEVER_SHUT}."]) for sid in e.shots],
    C + "rc4_end_picture.py::questions":
        lambda e: [rc4_end_picture.questions(_told(e), sid, {"people": [], "items": []}, {}, [f"Door: {rc4_clip_story.NEVER_SHUT}"]) for sid in e.shots],
    C + "rc4_end_picture.py::prompt":
        lambda e: [rc4_end_picture.prompt(_told(e), sid, names={}, said={}, found={"people": [], "items": []}, beyond={},
                                          doors=[f"Door: {rc4_clip_story.NEVER_SHUT}."], look=None) for sid in e.shots],
    C + "rc3_duration.py::something_happens": lambda e: [rc3_duration.something_happens(e.doc, sid) for sid in e.shots],
    C + "rc4_object_look.py::sheet_of": lambda e: [rc4_object_look.sheet_of(_told(e), sid, "x", {}) for sid in e.shots],
    C + "rc4_object_look.py::shown_in": lambda e: [rc4_object_look.shown_in(_told(e), "none", "x")],
    C + "rc4_clip_story.py::staging":
        lambda e: [rc4_clip_story.staging("STAGING:", _told(e), sid, {"people": [], "items": []}) for sid in e.shots],
    C + "rc4_clip_story.py::door_facts":
        lambda e: [rc4_clip_story.door_facts(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R"}) for sid in e.shots],
    C + "rc4_clip_review_words.py::block":
        lambda e: [rc4_clip_review_words.block(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R"}) for sid in e.shots],
    C + "rc4_clip_review_words.py::nothing_new_in_view":
        lambda e: [rc4_clip_review_words.nothing_new_in_view(_told(e), sid, {"rooms": [], "openings": []}, {"room": "R"}) for sid in e.shots],
    C + "rc4_clip_review_words.py::pull_lines":
        lambda e: [rc4_clip_review_words.pull_lines(_told(e), sid, {"rooms": [], "openings": []}, []) for sid in e.shots],
    C + "rc4_clip_review_words.py::held_lines":
        lambda e: [rc4_clip_review_words.held_lines(_told(e), sid, [], 4.0) for sid in e.shots],
    C + "rc3_vocal_plan.py::vocal_cues": lambda e: [rc3_vocal_plan.vocal_cues(g) for g in (e.s02, e.s03)],
    C + "rc3_vocal_plan.py::space": lambda e: [rc3_vocal_plan.space(e.doc, sid, HOST) for sid in e.shots],
    C + "rc3_vocal_state.py::vocal_states": lambda e: [rc3_vocal_state.vocal_states(e.doc, sid, HOST) for sid in e.shots],
    C + "rc4_line_acting.py::breathless": lambda e: [rc4_line_acting.breathless(e.doc, sid, HOST) for sid in e.shots],
    C + "rc4_line_acting.py::line_facts":
        lambda e: [rc4_line_acting.line_facts(e.doc, [{"id": "B", "text": "Go."}], [sid], HOST) for sid in e.shots],
    C + "story_abilities.py::_events": lambda e: list(story_abilities._events(e.direction, e.graphs, frozenset())),
    C + "story_abilities.py::uses": lambda e: story_abilities.uses(e.direction, e.graphs, PROFILES),
    C + "story_abilities.py::checks":
        lambda e: story_abilities.checks(e.direction, e.graphs, {HOST: PROFILES}, None),
    C + "story_checks.py::world_checks":
        lambda e: story_checks.world_checks(e.direction, e.graphs, SCRIPT, None, e.locations, e.assets),
    C + "story_checks.py::_destroyed_before":
        lambda e: story_checks._destroyed_before(e.direction, e.graphs, None, e.locations, frozenset()),
}
V1_STATE_HELPERS = sorted(V1_ONLY)
# The v2 readers each exercise must reach by name: a reader whose own dispatch is bypassed (its v1 body run on states a
# dispatched walk gave it) does not reach its own reader, even though it still reaches some reader.
EXPECTED = {
    C + "rc3_episode_state.py::end_state_from_graphs": {"episode_end_state"},
    C + "rc3_episode_state.py::episode_end_state": {"episode_end_state"},
    C + "rc3_handoff_carry.py::facts_for_shot": {"handoff_facts"},
    C + "rc3_handoff_carry.py::shot_facts": {"handoff_facts"},
    C + "rc3_world_model.py::shot_inputs": {"walk"},
    C + "rc3_ledger.py::_shot_events": {"ledger_events"},
    C + "rc3_ledger.py::proposals_from_graphs": {"initial_state", "ledger_events"},
    C + "rc3_ledger.py::contradictions": {"initial_state"},
    C + "rc3_shot_spec.py::build": {"shot_spec"},
    C + "rc3_shot_spec.py::_shot": {"walk"},
    C + "rc3_sound_plan.py::plan_from_graphs": {"initial_state", "audio_events"},
    C + "rc3_sound_plan.py::_foley": {"audio_events"},
    C + "rc3_sound_plan.py::sound_plan": {"initial_state", "audio_events"},
    C + "rc3_state_refs.py::asset_facts": {"ledger_events"},
    C + "rc3_state_refs.py::shot_states": {"ledger_events"},
    C + "rc3_visual_qa.py::keyframe_checklist": {"keyframe_checklist"},
    C + "rc3_visual_qa.py::clip_checklist": {"clip_checklist"},
    C + "rc3_visual_qa.py::cast_names": {"names_for_shot"},
    C + "rc4_clip_story.py::_props_held": {"walk"},
    C + "rc4_clip_story.py::_unnamed": {"walk"},
    C + "rc4_clip_story.py::asked_as_approved": {"walk"},
    C + "rc4_clip_story.py::facts_as_approved": {"walk"},
    C + "rc4_clip_story.py::later": {"walk"},
    C + "rc4_clip_story.py::put_away": {"walk"},
    C + "rc4_clip_story.py::brought_out": {"walk"},
    C + "rc4_clip_story.py::_there_before": {"walk"},
    C + "rc4_clip_story.py::_wears": {"walk"},
    C + "rc4_clip_story.py::eyes_of": {"walk"},
    C + "rc4_clip_story.py::reaching": {"walk"},
    C + "rc4_clip_story.py::block": {"walk"},
    C + "rc4_clip_story.py::staging": {"walk"},
    C + "rc4_clip_story.py::door_facts": {"walk"},
    C + "rc4_clip_review_words.py::block": {"walk"},
    C + "rc4_clip_review_words.py::nothing_new_in_view": {"walk"},
    C + "rc4_clip_review_words.py::pull_lines": {"walk"},
    C + "rc4_clip_review_words.py::held_lines": {"walk"},
    C + "rc4_clip_story.py::doors_move": {"walk"},
    C + "rc4_clip_story.py::stopped_doors": {"walk"},
    C + "rc4_clip_story.py::who_stops": {"walk"},
    C + "rc4_clip_story.py::stops_from_beyond": {"walk"},
    C + "rc4_clip_story.py::beyond_a_door": {"walk"},
    C + "rc4_clip_story.py::place_stays": {"walk"},
    C + "rc4_clip_story.py::door_facts": {"walk"},
    C + "rc4_door_in_picture.py::taking_part": {"walk"},
    C + "rc4_door_in_picture.py::keep_in_view": {"walk"},
    C + "rc4_door_in_picture.py::door_hand": {"walk"},
    C + "rc4_end_picture.py::needed": {"walk"},
    C + "rc4_end_picture.py::doors_at_end": {"walk"},
    C + "rc4_end_picture.py::_doors_of_staging": {"walk"},
    C + "rc4_end_picture.py::held": {"walk"},
    C + "rc4_end_picture.py::placed": {"walk"},
    C + "rc4_clip_story.py::taken_out_in": {"walk"},
    C + "rc3_frame_prompt.py::now_is": {"walk"},
    C + "rc4_approved_acting.py::_names": {"names_for_shot"},
    C + "rc4_approved_acting.py::as_approved": {"names_for_shot"},
    C + "rc4_approved_acting.py::questions": {"names_for_shot"},
    C + "rc4_approved_acting.py::opening_words": {"walk"},
    C + "rc4_clip_story.py::names_of_items": {"walk"},
    C + "rc4_end_picture.py::prompt": {"walk"},
    C + "rc4_end_picture.py::questions": {"walk"},
    C + "rc4_end_picture.py::must_be": {"walk"},
    C + "rc3_duration.py::something_happens": {"walk"},
    C + "rc4_object_look.py::sheet_of": {"walk", "names_for_shot"},
    C + "rc4_object_look.py::shown_in": {"walk"},
    C + "rc4_clip_story.py::_the_door": {"walk"},
    C + "rc3_vocal_plan.py::vocal_cues": {"audio_events"},
    C + "rc3_vocal_plan.py::space": {"walk"},
    C + "rc3_vocal_state.py::vocal_states": {"vocal_events"},
    C + "rc4_line_acting.py::breathless": {"vocal_events"},
    C + "rc4_line_acting.py::line_facts": {"vocal_events"},
    C + "story_abilities.py::_events": {"ability_events"},
    C + "story_abilities.py::uses": {"ability_events"},
    C + "story_abilities.py::checks": {"ability_events"},
    C + "story_checks.py::world_checks": {"initial_state", "ledger_events"},
    C + "story_checks.py::_destroyed_before": {"ledger_events"},
}


@contextlib.contextmanager
def _guarded(monkeypatch, readers: list[str] | None = None):
    """Registered readers (all, or ``readers``), every v1-only helper forbidden, and every sg._v2 call recorded."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers(readers)

    def forbidden(*a, **k):
        raise AssertionError("a v1 state helper ran on a stamped graph")
    for name in V1_STATE_HELPERS:
        monkeypatch.setattr(sg, name, forbidden)
    calls: list[str] = []
    real = sg._v2

    def recording(name, *a, **k):
        calls.append(name)
        return real(name, *a, **k)
    monkeypatch.setattr(sg, "_v2", recording)
    yield calls


def test_every_v2_reader_has_a_runtime_exercise_and_nothing_else_does():
    assert set(EXERCISERS) == set(EXPECTED) == {k for k, c in CLASSIFICATION.items() if c[0] == V2}
    assert set().union(*EXPECTED.values()) <= set(v2._READERS)


@pytest.mark.parametrize("key", sorted(EXERCISERS))
def test_every_v2_reader_runs_on_stamped_ref_through_v2_only(key, monkeypatch):
    env = _Env()
    with _guarded(monkeypatch) as calls:
        out = EXERCISERS[key](env)
    assert EXPECTED[key] <= set(calls), f"{key} reached {sorted(set(calls))}, not its own readers {sorted(EXPECTED[key])}"
    assert out is not None


@pytest.mark.parametrize("key", sorted(EXERCISERS))
def test_every_v2_reader_fails_closed_without_registration(key, monkeypatch):
    env = _Env()
    with _guarded(monkeypatch, readers=[]), pytest.raises(sg.StampedGraphError):
        EXERCISERS[key](env)


@pytest.mark.parametrize("key", sorted(EXERCISERS))
@pytest.mark.parametrize("tamper", ["unknown state model", "malformed entry"])
def test_every_v2_reader_fails_closed_on_a_tampered_stamp(key, tamper, monkeypatch):
    env = _Env()
    for g in (env.s02, env.s03):
        if tamper == "unknown state model":
            g["stamp"]["stateModel"] = "rc9"
        else:
            g["stamp"]["reader"]["entry"]["characters"][HOST] = "x"
    with _guarded(monkeypatch), pytest.raises(sg.StampedGraphError):
        EXERCISERS[key](env)


@pytest.mark.parametrize("key", sorted(EXERCISERS))
@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_an_unwalked_scene_never_falls_into_v1(key, kind, monkeypatch):
    """A scene the engine did not walk either fails closed or gives what the v2 contract gives (an inherited exit,
    QFC-10); a v1 state body never runs on it (the traps would raise AssertionError, which this does not catch)."""
    env = _Env(unwalked=kind, monkeypatch=monkeypatch)
    with _guarded(monkeypatch), contextlib.suppress(sg.StampedGraphError):
        EXERCISERS[key](env)


def test_a_fresh_process_importing_every_state_module_registers_nothing(found):
    modules = sorted({".".join(Path(k.split("::")[0]).with_suffix("").parts) for k in found})
    code = "".join(f"import {m}\n" for m in modules) + (
        "import app.core.rc3_scene_graph as sg\n"
        "assert sg._V2_READERS == {}, sorted(sg._V2_READERS)\n"
        f"print('isolated', {len(modules)})\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == f"isolated {len(modules)}", (done.stdout, done.stderr)
