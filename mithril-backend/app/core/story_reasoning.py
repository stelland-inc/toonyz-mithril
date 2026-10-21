"""Story Reasoning Schema — pure logic (spec docs/story-reasoning-schema-spec.md).

No I/O, no job/credits coupling. Consumed by
app.workers.handlers.story_adaptation_generation, which owns the actual Gemini calls.
"""

import re

from app.core.direction_grammar import get_pattern, get_patterns_by_goal
from app.core.shot_camera import PLANNABLE_CAMERA_MOVEMENTS, SHOT_PLAN_SOURCE_PASS_B, VALID_SHOT_TYPES

_NARRATIVE_FUNCTIONS = (
    "foreshadowing", "conflict_start", "twist", "emotional_transition",
    "information_delivery", "setup", "payoff", "resolution",
)
_REVEAL_TIMINGS = ("immediate", "delayed", "withheld", "gradual")

# scene_purpose → default goal (used as fallback when model abstains on direction_goal)
_SCENE_PURPOSE_TO_GOAL: dict[str, str] = {
    "betrayal": "shock",
    "reveal": "shock",
    "regression": "shock",
    "danger": "tension",
    "cliffhanger": "tension",
    "discovery": "shock",
    "comedic_payoff": "shock",
    "emotional_turn": "emotion",
    "battle": "tension",
    "confession": "emotion",
    "romance_tension": "emotion",
    "grief": "emotion",
    "awakening": "emotion",
    "revenge": "tension",
}
# hookType -> goal, the last resort when the model gave no goal or pattern AND the scene has no
# scenePurpose (#969, DIRECTION_GOAL_HOOK_FALLBACK_ENABLED). Proposal pending PD review (spec Q2).
_HOOK_TYPE_TO_GOAL: dict[str, str] = {
    "opening_hook": "shock",
    "reveal": "shock",
    "escalation": "tension",
    "cliffhanger": "tension",
    "climax": "tension",
    "resolution": "emotion",
}
# default pattern id per goal when full fallback is needed
_GOAL_DEFAULT_PATTERN: dict[str, str] = {
    "shock": "S-01",
    "tension": "T-01",
    "emotion": "E-01",
}


# ── RS-2 (spec §5, Pass 1 Reasoning) — merge validated reasoning onto scenes ─────────────
def _validate_reveal_timing(value) -> str | None:
    return value if value in _REVEAL_TIMINGS else None


def _apply_scene_reasoning(scenes: list[dict], reasoning_items: list[dict]) -> None:
    """Merge validated Pass 1 reasoning onto `scenes` in place, keyed by scene_index.
    Invalid/out-of-range/malformed items are skipped — fail open, adaptation is unaffected."""
    for item in reasoning_items:
        try:
            idx = int(item.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= idx < len(scenes)):
            continue
        narrative_function = item.get("narrative_function")
        if narrative_function not in _NARRATIVE_FUNCTIONS:
            continue
        scene_goal = item.get("scene_goal")
        audience_must_notice = item.get("audience_must_notice")
        arc_from = item.get("emotional_arc_from")
        arc_to = item.get("emotional_arc_to")
        primary_focus = item.get("primary_focus")
        if not (scene_goal and audience_must_notice and arc_from and arc_to and primary_focus):
            continue

        reasoning = {
            "sceneGoal": scene_goal,
            "narrativeFunction": narrative_function,
            "emotionalArc": {"from": arc_from, "to": arc_to},
            "audienceMustNotice": audience_must_notice,
        }
        if item.get("audience_question"):
            reasoning["audienceQuestion"] = item["audience_question"]
        reveal_timing = _validate_reveal_timing(item.get("reveal_timing"))
        if reveal_timing:
            reasoning["revealTiming"] = reveal_timing
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)):
            reasoning["confidence"] = max(0.0, min(1.0, float(confidence)))

        importance = {"primaryFocus": primary_focus}
        if item.get("secondary_focus"):
            importance["secondaryFocus"] = item["secondary_focus"]
        ignore = item.get("ignore")
        if isinstance(ignore, list) and ignore:
            importance["ignore"] = [x for x in ignore if isinstance(x, str)]

        scenes[idx]["reasoning"] = reasoning
        scenes[idx]["importance"] = importance


# ── RS-3 (spec §4) — bias directionGoal/directionPatternId from reasoning ────────────────
def _rising_arc(arc_from: str, arc_to: str) -> bool:
    """Heuristic for 'rising' emotionalArc: any change in stated emotion. The free-text arc
    values aren't an ordered scale, so exact escalation can't be detected — a changed arc is
    treated as evidence of rising stakes, per spec §4's conflict_start rule."""
    return bool(arc_from) and bool(arc_to) and arc_from.strip().lower() != arc_to.strip().lower()


def _bias_rule_from_reasoning(reasoning: dict) -> tuple[str, str] | None:
    """First-match-wins per spec §4 pseudo-code. Returns (goal, rule name) — the rule name is
    recorded in the direction selection trace — or None when reasoning gives no basis to
    override, in which case the caller must leave the existing directionGoal untouched."""
    arc = reasoning.get("emotionalArc") or {}
    if (arc.get("to") or "").strip().lower() == "shock":
        return "shock", "arc_to_shock"
    if reasoning.get("narrativeFunction") == "conflict_start" and _rising_arc(arc.get("from", ""), arc.get("to", "")):
        return "tension", "conflict_start_rising_arc"
    if reasoning.get("narrativeFunction") == "emotional_transition":
        return "emotion", "emotional_transition"
    return None


def _bias_goal_from_reasoning(reasoning: dict) -> str | None:
    matched = _bias_rule_from_reasoning(reasoning)
    return matched[0] if matched else None


def _preferred_pattern_id(goal: str, reveal_timing: str | None) -> str:
    """Prefer bookend/delayed-disclosure patterns within the goal family when revealTiming
    is withheld/delayed (spec §4); otherwise fall back to the existing goal default."""
    if reveal_timing in ("withheld", "delayed"):
        for p in get_patterns_by_goal(goal):
            name = p.get("patternName", "")
            if "bookend" in name or "withheld" in name:
                return p["id"]
    return _GOAL_DEFAULT_PATTERN[goal]


def _apply_reasoning_direction_prior(scenes: list[dict]) -> None:
    """Override directionGoal/directionPatternId using reasoning as a stronger prior than the
    cold classification. Only touches scenes where reasoning was attached (RS-2 fail-open) and
    where a rule actually matches — leaves directionMatchedTriggers/directionPatternConfidence
    untouched, since those remain diagnostics from the original classification pass.

    Appends a `reasoning_override` step to the scene's `directionSelectionTrace` whenever a
    rule fires, including when the result equals what was already there."""
    for scene in scenes:
        reasoning = scene.get("reasoning")
        if not reasoning:
            continue
        matched = _bias_rule_from_reasoning(reasoning)
        if matched is None:
            continue
        biased_goal, rule = matched
        reveal_timing = reasoning.get("revealTiming")
        from_goal = scene.get("directionGoal")
        from_pattern = scene.get("directionPatternId")
        scene["directionGoal"] = biased_goal
        scene["directionPatternId"] = _preferred_pattern_id(biased_goal, reveal_timing)
        trace = scene.get("directionSelectionTrace")
        if isinstance(trace, dict):
            trace.setdefault("steps", []).append({
                "stage": "reasoning_override",
                "rule": rule,
                "revealTiming": reveal_timing,
                "fromGoal": from_goal,
                "toGoal": biased_goal,
                "from": from_pattern,
                "to": scene["directionPatternId"],
            })
            trace["final"] = {
                "goal": biased_goal,
                "patternId": scene["directionPatternId"],
                "source": "reasoning",
            }


def select_direction_pattern(
    raw_goal: object,
    raw_pattern_id: object,
    scene_purpose: str | None,
    confidence: object = None,
    triggers: object = None,
    hook_type: str | None = None,
    goal_from_hook: bool = False,
) -> tuple[str | None, str | None, dict]:
    """Coerce the stage-35 LLM's direction classification into a valid (goal, pattern id)
    and record how it got there.

    Returns (goal, pattern_id, trace). The trace keeps the LLM's raw answer under `llm` —
    the only place it survives, since the coerced values overwrite it on the scene — plus
    one `parse` step per correction applied, and `final` with the value's `source`:
    `llm` (the model's pattern stood), `default` (the family default filled a gap), or
    None (no goal could be resolved, so no pattern either). `_apply_reasoning_direction_prior`
    later appends its own step and rewrites `final`.

    `goal_from_hook` (#969, DIRECTION_GOAL_HOOK_FALLBACK_ENABLED): when the goal is still empty
    after the `scenePurpose` step, take it from `hook_type`. `scenePurpose` itself stays as it was;
    the family default then fills the pattern. Off, the result is unchanged.
    """
    goal = raw_goal or None
    pattern_id = raw_pattern_id or None
    steps: list[dict] = []

    if goal is not None and goal not in tuple(_GOAL_DEFAULT_PATTERN):
        steps.append({"stage": "parse", "action": "invalid_goal_dropped", "value": goal})
        goal = None

    if pattern_id is not None:
        matched = get_pattern(pattern_id) if isinstance(pattern_id, str) else None
        if not matched:
            steps.append({"stage": "parse", "action": "invalid_id_dropped", "value": pattern_id})
            pattern_id = None
        elif goal and matched["goal"] != goal:
            # Mismatch: trust the pattern id, correct the goal
            steps.append({"stage": "parse", "action": "goal_corrected", "from": goal, "to": matched["goal"]})
            goal = matched["goal"]

    if goal is None:
        goal = _SCENE_PURPOSE_TO_GOAL.get(scene_purpose or "")
        if goal is not None:
            steps.append({"stage": "parse", "action": "goal_from_purpose", "scenePurpose": scene_purpose, "to": goal})

    if goal is None and goal_from_hook:
        goal = _HOOK_TYPE_TO_GOAL.get(hook_type or "")
        if goal is not None:
            steps.append({"stage": "parse", "action": "goal_from_hook", "hookType": hook_type, "to": goal})

    source: str | None = "llm" if pattern_id is not None else None
    if goal is not None and pattern_id is None:
        pattern_id = _GOAL_DEFAULT_PATTERN[goal]
        source = "default"
        steps.append({"stage": "parse", "action": "default_filled", "to": pattern_id})

    if not steps and pattern_id is not None:
        steps.append({"stage": "parse", "action": "kept"})

    trace = {
        "llm": {
            "goal": raw_goal or None,
            "patternId": raw_pattern_id or None,
            "confidence": confidence,
            "triggers": triggers,
        },
        "steps": steps,
        "final": {"goal": goal, "patternId": pattern_id, "source": source},
    }
    return goal, pattern_id, trace


# ── RS-4 (spec §5 Pass 2) — clip authoring honors importance/emotionalArc ────────────────
# `focusCharacter` seeding and `ignore` suppression are pure data operations (no ambiguity in
# what "honoring" means). `emotionalArc` progression is a prose-quality concern handled by an
# LLM revision pass — its prompt/schema live in app.prompts.story_adaptation, but the merge
# back onto scenes (`_apply_emotion_progression`) is pure and lives here.
def _seed_focus_character(scene: dict) -> None:
    importance = scene.get("importance")
    primary_focus = importance.get("primaryFocus") if importance else None
    if not primary_focus:
        return
    for clip in scene.get("clips", []):
        if not clip.get("focusCharacter"):
            clip["focusCharacter"] = primary_focus


def _suppress_ignored_hints(scene: dict) -> None:
    importance = scene.get("importance")
    ignore_terms = [t.lower() for t in (importance.get("ignore") or []) if isinstance(t, str)] if importance else []
    if not ignore_terms:
        return
    for clip in scene.get("clips", []):
        for field in ("propNotes", "backgroundContext"):
            value = clip.get(field)
            if value and any(term in value.lower() for term in ignore_terms):
                clip[field] = None


def _apply_emotion_progression(scenes: list[dict], revised_scenes: list[dict]) -> None:
    for rs in revised_scenes:
        try:
            scene_index = int(rs.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= scene_index < len(scenes)):
            continue
        clip_map = {c.get("clipIndex"): c for c in scenes[scene_index].get("clips", [])}
        for rc in rs.get("clips", []):
            try:
                clip_index = int(rc.get("clip_index"))
            except (TypeError, ValueError):
                continue
            emotional_beat = rc.get("emotional_beat")
            clip = clip_map.get(clip_index)
            if clip is not None and emotional_beat:
                clip["emotionalBeat"] = emotional_beat


def _apply_action_script(scenes: list[dict], items: list[dict]) -> None:
    for item in items:
        try:
            scene_index = int(item.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= scene_index < len(scenes)):
            continue
        # #704: action_script is a beat array. Tolerate a model that ignores the schema
        # and returns a bare string — wrap it as a single beat rather than dropping it.
        action_script = item.get("action_script")
        if isinstance(action_script, list):
            beats = [b.strip() for b in action_script if isinstance(b, str) and b.strip()]
            if beats:
                scenes[scene_index]["actionScript"] = beats
        elif isinstance(action_script, str) and action_script.strip():
            scenes[scene_index]["actionScript"] = [action_script.strip()]

        # Per-clip causal narrative (clipNarrative). Defensive index match by
        # clip_index — on miss, skip that clip's narrative rather than raising.
        clip_map = {c.get("clipIndex"): c for c in scenes[scene_index].get("clips", [])}
        for rc in item.get("clips", []) or []:
            if not isinstance(rc, dict):
                continue
            try:
                clip_index = int(rc.get("clip_index"))
            except (TypeError, ValueError):
                continue
            clip_narrative = rc.get("clip_narrative")
            clip = clip_map.get(clip_index)
            if clip is not None and isinstance(clip_narrative, str) and clip_narrative.strip():
                clip["clipNarrative"] = clip_narrative


# ── Pass B (direction, issue #653/SAS-2) — merge directorial-intent onto scenes ──────────
_DIRECTION_ARCHETYPES = frozenset({
    "pursuit", "duel", "impact", "journey", "atmosphere", "reveal",
    "confrontation", "interrogation", "negotiation",
})
_TRANSITION_OUTS = frozenset({"cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve"})
# `handheld` is not written (#969): v1.1 bans camera shake, so a scene that asks for it keeps no
# `movement` and the archetype camera applies.
_CAMERA_MOVEMENTS = frozenset(PLANNABLE_CAMERA_MOVEMENTS)
_RHYTHMS = frozenset({"climax_explosive", "slow_burn", "fast_paced", "steady"})

# `emotion` (#691) is free text whose prompt example uses "긴장 → 압박 → 경외", but the model
# does not reliably emit U+2192 — an observed run produced '">"' on every scene and a bare
# '""' where the arrow was dropped entirely. The field is passed verbatim into the storyboard
# prompt (storyboard_generation._build_adapted_scenes_block), so the garbled separator reaches
# stage 07 as-is. Normalize the common substitutes to a single canonical arrow here.
#
# `"` only matches as a separator when the quotes enclose nothing but optional whitespace and
# an optional '>', so real quoted text ('He said "stop"') is left alone.
_ARROW_SEPARATOR_RE = re.compile(r'\s*(?:→|-{1,2}>|={1,2}>|"\s*>?\s*"|>)\s*')


def normalize_arrow_flow(text: str) -> str:
    """Collapse any arrow-ish separator in a flow string to a canonical ' → '.

    Splits on the separator, drops empty segments (so a doubled or trailing separator
    cannot produce a blank step), and rejoins. A string with no separator at all comes
    back stripped and otherwise unchanged.
    """
    parts = [p.strip() for p in _ARROW_SEPARATOR_RE.split(text)]
    return " → ".join(p for p in parts if p)


# A flow step is a short emotion label ("묘한 긴장감", "Calm Acceptance"). An observed run
# stored 'resolve → " and → is the only thing outputted. No further text or explanation. ```':
# the model narrating its output format after the first step. A step that is sentence-long,
# carries a backtick, or holds an unbalanced quote is that chatter, not an emotion.
_FLOW_STEP_MAX_CHARS = 60


def is_well_formed_arrow_flow(normalized: str) -> bool:
    """True when every step of an already-normalized ' → ' flow looks like an emotion label."""
    for step in normalized.split(" → "):
        if len(step) > _FLOW_STEP_MAX_CHARS or "`" in step or step.count('"') % 2:
            return False
    return True


def _apply_direction(scenes: list[dict], items: list[dict], plan_shots: bool = False) -> None:
    """Merge validated Pass B (direction) output onto `scenes` in place, keyed by
    scene_index/clip_index. B has no authority over narrative content, scene order,
    hookType, or adaptationAction — only the B-owned fields below are ever written.
    Invalid/out-of-range/malformed items are skipped — fail open, Pass A's result is
    unaffected.

    `plan_shots` (#969, STORY_ADAPTATION_SHOT_PLAN_ENABLED): also write each clip's planned
    `shotType` and `cameraMovement` plus `shotPlanSource="pass_b"`, only when both are valid
    enum values (`handheld` is not one) and the clip is not a subject-change split, whose
    `shotType` is already declared. Anything else leaves the clip on the Pass A placeholder."""
    for item in items:
        try:
            scene_index = int(item.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= scene_index < len(scenes)):
            continue
        scene = scenes[scene_index]

        archetype = item.get("direction_archetype")
        if archetype in _DIRECTION_ARCHETYPES:
            scene["directionArchetype"] = archetype
        style_mood = item.get("direction_style_mood")
        if isinstance(style_mood, str) and style_mood.strip():
            scene["directionStyleMood"] = style_mood
        cinematic_approach = item.get("cinematic_approach")
        if isinstance(cinematic_approach, str) and cinematic_approach.strip():
            scene["cinematicApproach"] = cinematic_approach

        # EVS new scene fields (#686/#691) — free-text, optional.
        directing_intent = item.get("directing_intent")
        if isinstance(directing_intent, str) and directing_intent.strip():
            scene["directingIntent"] = directing_intent
        emotion = item.get("emotion")
        if isinstance(emotion, str) and emotion.strip():
            # Canonicalize the arrow separators before storing — the raw value goes
            # straight into the stage-07 prompt, so it must be readable there. A malformed
            # flow is dropped: the field is optional and stage 07 is better off without it.
            normalized_emotion = normalize_arrow_flow(emotion)
            if normalized_emotion and is_well_formed_arrow_flow(normalized_emotion):
                scene["emotion"] = normalized_emotion

        # Episode Video Script scene-tier promotion (#686/#690) — all optional.
        movement = item.get("movement")
        if movement in _CAMERA_MOVEMENTS:
            scene["movement"] = movement
        shot_transition = item.get("shot_transition")
        if shot_transition in _TRANSITION_OUTS:
            scene["shotTransition"] = shot_transition
        sound_cue = item.get("sound_cue")
        if isinstance(sound_cue, str) and sound_cue.strip():
            scene["soundCue"] = sound_cue
        rhythm = item.get("rhythm")
        if rhythm in _RHYTHMS:
            scene["rhythm"] = rhythm

        clip_map = {c.get("clipIndex"): c for c in scene.get("clips", [])}
        for rc in item.get("clips", []) or []:
            if not isinstance(rc, dict):
                continue
            try:
                clip_index = int(rc.get("clip_index"))
            except (TypeError, ValueError):
                continue
            clip = clip_map.get(clip_index)
            if clip is None:
                continue

            color_palette = rc.get("color_palette")
            if isinstance(color_palette, list) and color_palette:
                clip["colorPalette"] = [c for c in color_palette if isinstance(c, str)]
            lighting_mood = rc.get("lighting_mood")
            if isinstance(lighting_mood, str) and lighting_mood.strip():
                clip["lightingMood"] = lighting_mood
            atmosphere = rc.get("atmosphere")
            if isinstance(atmosphere, str) and atmosphere.strip():
                clip["atmosphere"] = atmosphere
            transition_out = rc.get("transition_out")
            if transition_out in _TRANSITION_OUTS:
                clip["transitionOut"] = transition_out
            sound_design_hint = rc.get("sound_design_hint")
            if isinstance(sound_design_hint, str) and sound_design_hint.strip():
                clip["soundDesignHint"] = sound_design_hint

            if plan_shots and not clip.get("clipSplit"):
                shot_size = rc.get("shot_size")
                camera_movement = rc.get("camera_movement")
                if shot_size in VALID_SHOT_TYPES and camera_movement in PLANNABLE_CAMERA_MOVEMENTS:
                    clip["shotType"] = shot_size
                    clip["cameraMovement"] = camera_movement
                    clip["shotPlanSource"] = SHOT_PLAN_SOURCE_PASS_B
