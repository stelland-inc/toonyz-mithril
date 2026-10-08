"""Asking a vision model what a rendered clip shows, and comparing it to what was intended.

Everything here is pure: prompt text, answer parsing, the framing ladder, frame
subsampling. No torch, no model load, no I/O. That split is the point — this module is
shared by two callers that must not drift apart:

  * `scripts/probe_vlm_accuracy.py` (#875, WP3) — ranks candidate models against a
    labelled set to pick one.
  * WP5's `gpu_eval` output-vs-intent evaluator — runs the chosen model per clip in
    production and returns a verdict.

If the probe picked a model using one prompt and the evaluator then shipped a different
one, the probe's ranking would not transfer. Same for the answer parser: a model that
"fails" only because the evaluator parses its replies more strictly than the probe did is
a measurement artifact. So both import from here.

WHAT THE INTENT IS — AND WHAT IT IS NOT
---------------------------------------
`ShotSpec.shot_type` / `.camera_movement` are NOT the intent to compare a render against,
despite being the obvious candidate. They are `select_shot_and_camera`'s *instruction*,
written into the storyboard prompt at `storyboard_generation.py:500`; the storyboard model
overrides it and its answer (`dynamicDescription`) becomes the video prompt. Measured over
50 clips in 4 projects, instruction and answer disagree on ~80% of clips for shot size and
~90% for camera movement.

An evaluator comparing a render to the enums would therefore fire on four clips in five —
re-detecting that instruction/answer gap rather than finding bad renders. The comparable
intent is the prose label (`shot_prose.parse_shot_prose`), because the prose is what the
video prompt was built from. `compare_to_intent` below takes that label, not a ShotSpec.

The model seam is deliberately absent. A caller supplies `PredictFn`; this module never
loads one, so it stays importable on the CPU worker and in tests.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES
from app.core.shot_prose import parse_shot_prose

# Framing ladder, tightest to widest. `over_shoulder` and `pov` are camera positions
# rather than sizes, so they are deliberately off it — `shot_distance` returns None for
# them instead of inventing a rung.
SHOT_LADDER: tuple[str, ...] = (
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide",
    "wide", "extreme_wide",
)


class PredictFn(Protocol):
    """One vision-model call: some frames plus a question, one short answer.

    The implementation is the caller's — the probe holds a transformers model on cuda:0,
    WP5's evaluator will hold whichever checkpoint #875 selects. Keeping it a Protocol is
    what lets this module stay free of torch.
    """

    def __call__(self, frame_paths: list[str], prompt: str) -> str: ...


# ── Prompts ──────────────────────────────────────────────────────────────────
# Kept as functions, not constants, because the enum lists are interpolated and a
# closed-enum instruction must always match the enum it will be parsed against.

_PREAMBLE = "These frames are sampled in order from one video clip.\n"


def prompt_shot_type() -> str:
    return (
        _PREAMBLE
        + "Classify the shot size of the clip as a whole. Answer with exactly one value "
        "from this list and nothing else:\n" + ", ".join(VALID_SHOT_TYPES)
    )


def prompt_camera_movement() -> str:
    return (
        _PREAMBLE
        + "Classify the dominant camera movement across the clip. Answer with exactly one "
        "value from this list and nothing else:\n" + ", ".join(VALID_CAMERA_MOVEMENTS)
    )


def prompt_character_count() -> str:
    return (
        _PREAMBLE
        + "How many distinct people are visible in the clip? Count each person once even "
        "if they appear in several frames. Answer with a single integer and nothing else."
    )


# ── Answer parsing ───────────────────────────────────────────────────────────


def parse_enum(raw: str, allowed: tuple[str, ...]) -> str | None:
    """Normalize a model answer to one enum value, or None if it is not one.

    Unparseable is tracked separately from wrong on purpose: a model that cannot follow a
    closed-enum instruction has a prompt problem, not an accuracy problem, and merging the
    two would hide a fixable failure inside a model-quality number.
    """
    text = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if text in allowed:
        return text
    # A model that answers in a sentence still usually names exactly one legal value.
    # `\b` is useless here: every separator has been normalized to `_`, which is a word
    # character, so `\bwide\b` never matches inside "a_wide_shot". Treat `_` as a
    # boundary instead, then drop any hit contained in a longer hit — otherwise
    # "medium_wide" reads as the three-way ambiguity {medium, wide, medium_wide}.
    hits = [
        value for value in allowed
        if re.search(rf"(?<![a-z0-9]){value}(?![a-z0-9])", text)
    ]
    hits = [v for v in hits if not any(v != other and v in other for other in hits)]
    return hits[0] if len(hits) == 1 else None


def parse_int(raw: str) -> int | None:
    match = re.search(r"-?\d+", raw)
    return int(match.group()) if match else None


def shot_distance(predicted: str, expected: str) -> int | None:
    """Rungs apart on the framing ladder, or None if either value is off it.

    A `medium` read as `medium_wide` is a different failure from a `close_up` read as
    `extreme_wide`, and a single agreement percentage cannot tell them apart. Near-miss
    rate is what says whether a shot-size gate would be usable at all.
    """
    if predicted not in SHOT_LADDER or expected not in SHOT_LADDER:
        return None
    return abs(SHOT_LADDER.index(predicted) - SHOT_LADDER.index(expected))


# ── Field registry ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FieldSpec:
    """One thing a vision model is asked about a clip."""

    name: str
    prompt: Callable[[], str]
    enum: tuple[str, ...] | None
    kind: str  # "enum" | "int"

    def parse(self, raw: str) -> str | int | None:
        return parse_int(raw) if self.kind == "int" else parse_enum(raw, self.enum or ())


FIELDS: dict[str, FieldSpec] = {
    "shot_type": FieldSpec("shot_type", prompt_shot_type, VALID_SHOT_TYPES, "enum"),
    "camera_movement": FieldSpec(
        "camera_movement", prompt_camera_movement, VALID_CAMERA_MOVEMENTS, "enum"
    ),
    "character_count": FieldSpec("character_count", prompt_character_count, None, "int"),
}


# ── Frame selection ──────────────────────────────────────────────────────────


def subsample(frames: list[str], count: int) -> list[str]:
    """Evenly spaced subset of the extracted frames.

    The probe's set is built once at the highest frame count and subsampled here so every
    cell sees the same underlying clip coverage — re-extracting per frame count would
    confound the frame-count comparison with different sample points. The evaluator uses
    it for the same reason in reverse: to see the coverage the probe's winning cell saw.
    """
    if count >= len(frames):
        return frames
    if count == 1:
        return [frames[len(frames) // 2]]
    step = (len(frames) - 1) / (count - 1)
    return [frames[round(i * step)] for i in range(count)]


# ── Comparison ───────────────────────────────────────────────────────────────


@dataclass
class FieldComparison:
    """One field's answer set against the intent for one clip."""

    field: str
    expected: str | int | None
    predicted: str | int | None
    raw: str
    agreed: bool = False
    unparseable: bool = False
    near_miss: bool = False      # one rung off the framing ladder; shot_type only
    unlabelled: bool = False     # no intent recorded, so nothing was scored
    # Two-stage clips only (#893): the framing the prose closes on. `expected` stays the
    # opening framing; together they are the span a whole-clip answer may land in.
    expected_closing: str | None = None


def _is_two_stage(prose_label: dict) -> bool:
    """Whether the prose names two distinct framings. Derived from the framings rather than
    trusting a stored `is_multi_stage`, so a label missing that key still reads right."""
    label = prose_label or {}
    closing = label.get("closing_shot")
    return closing is not None and closing != label.get("opening_shot")


def _ladder_span(prose_label: dict) -> tuple[int, int] | None:
    """(tightest, widest) ladder index a two-stage clip travels through, or None when it is
    single-stage or either framing is off the ladder (`over_shoulder`, `pov`)."""
    if not _is_two_stage(prose_label):
        return None
    opening, closing = prose_label.get("opening_shot"), prose_label.get("closing_shot")
    if opening not in SHOT_LADDER or closing not in SHOT_LADDER:
        return None
    a, b = SHOT_LADDER.index(opening), SHOT_LADDER.index(closing)
    return (min(a, b), max(a, b))


def score_answer(
    field: str, predicted: str | int, expected: str | int, prose_label: dict
) -> tuple[bool, bool]:
    """(agreed, near_miss) for one parsed answer against the clip's intent.

    Shared by `compare_to_intent` and `scripts/probe_vlm_accuracy.py` so the probe ranks
    models by the same rule the evaluator enforces.

    Two-stage shot size (#893). 95% of labelled variant-A clips name two framings
    ("ECU ... then pulls out to a MS"), and the question asks for the shot size of the clip
    as a whole. A clip that travels ECU -> MS passes through every size between, so any of
    them is an honest answer: inside the span agrees, one rung outside it is a near miss.
    Scoring against the opening framing alone flagged renders that followed the prose.
    """
    if field == "shot_type":
        span = _ladder_span(prose_label)
        if span is not None and predicted in SHOT_LADDER:
            index = SHOT_LADDER.index(predicted)
            lo, hi = span
            if lo <= index <= hi:
                return True, False
            return False, min(abs(index - lo), abs(index - hi)) == 1
        agreed = predicted == expected
        near = not agreed and shot_distance(str(predicted), str(expected)) == 1
        return agreed, near
    return predicted == expected, False


def expected_from_label(prose_label: dict, characters: list[str], field: str):
    """The intent for one field, or None when the clip carries no label for it.

    `shot_type` and `camera_movement` come from the prose label — see the module
    docstring for why not from `ShotSpec`'s enums. For a two-stage clip ("ECU ... then
    pulls out to a CU") `shot_type` returns the OPENING framing; `score_answer` widens
    that to the opening..closing span when it scores.

    A two-stage clip whose only camera intent is "static" is unscored for movement
    (#893): two held framings means a cut, and a cut between them is not a camera move —
    over sampled frames it reads as a zoom, so scoring it only produces false positives.

    None means unlabelled, never a default. Scoring an unlabelled clip as "static" would
    hand free agreement to a model that always guesses static.
    """
    if field == "shot_type":
        return (prose_label or {}).get("opening_shot")
    if field == "camera_movement":
        move = (prose_label or {}).get("primary_move")
        if move == "static" and _is_two_stage(prose_label):
            return None
        return move
    if field == "character_count":
        return len(characters) if characters else None
    return None


def compare_to_intent(
    frame_paths: list[str],
    prose_label: dict,
    characters: list[str],
    predict: PredictFn,
    fields: tuple[str, ...] = ("shot_type", "camera_movement", "character_count"),
) -> list[FieldComparison]:
    """Ask `predict` about each field and compare the answers to the clip's intent.

    Returns one `FieldComparison` per requested field, including the unlabelled ones
    (marked, not dropped) so a caller can report how much of a clip was actually
    scorable rather than silently reporting a denominator it did not explain.

    Deliberately returns comparisons, not a verdict. Turning disagreement into
    pass/warn/fail is #870's question and depends on a false-positive rate nobody has
    measured yet; baking a threshold in here would hide that decision inside a helper.
    """
    results: list[FieldComparison] = []
    for name in fields:
        spec = FIELDS[name]
        expected = expected_from_label(prose_label, characters, name)
        if expected is None:
            results.append(
                FieldComparison(name, None, None, "", unlabelled=True)
            )
            continue

        raw = predict(frame_paths, spec.prompt())
        predicted = spec.parse(raw)
        if predicted is None:
            results.append(
                FieldComparison(name, expected, None, raw, unparseable=True)
            )
            continue

        agreed, near = score_answer(name, predicted, expected, prose_label)
        closing = (
            (prose_label or {}).get("closing_shot")
            if name == "shot_type" and _ladder_span(prose_label) is not None
            else None
        )
        results.append(
            FieldComparison(
                name, expected, predicted, raw,
                agreed=agreed, near_miss=near, expected_closing=closing,
            )
        )
    return results


def build_intent_payload(
    video_url: str,
    clip: dict,
    adapted_clip: dict | None,
    *,
    variant: str = "a",
    frame_count: int | None = None,
) -> dict | None:
    """The `intent` evaluator's payload for one completed render, or None if unlabelled.

    Pure: takes the already-resolved clip and adapted clip, does no I/O. The handler owns
    the Firestore join; this owns what the evaluator is given, so the chaining site and
    `build_shotspec_eval_set.py` cannot drift into shipping different payload shapes for
    the same evaluator.

    Returns None when the prose names neither a framing nor a move. Such a clip carries no
    intent to compare against, and sending it would spend GPU seconds to produce a verdict
    of `unlabelled` on every field — noise in #870's denominator, which is the number the
    whole lane is gated on.
    """
    if not video_url:
        return None

    direction = clip.get("directionAnalysis")
    direction = direction if isinstance(direction, dict) else {}
    prose_text = direction.get(f"dynamicDescription{(variant or 'a').upper()}")
    prose = parse_shot_prose(prose_text)
    if not prose.has_label:
        return None

    payload: dict = {
        "video_url": video_url,
        # Same keys `build_shotspec_eval_set.py` emits, so the production payload and the
        # #875 eval set are the same shape and `probe_vlm_accuracy`'s ranking transfers.
        "prose_label": {
            "opening_shot": prose.opening_shot,
            "closing_shot": prose.closing_shot,
            "camera_moves": prose.camera_moves,
            "primary_move": prose.primary_move,
            "is_multi_stage": prose.is_multi_stage,
            "angles_deg": prose.angles_deg,
            "angle_token_mismatch": prose.angle_token_mismatch,
            "source_text": prose_text,
        },
        "characters": _payload_characters(adapted_clip),
        "clip_uid": clip.get("clipUid"),
        "scene_uid": clip.get("sceneUid"),
    }
    if frame_count:
        payload["frame_count"] = frame_count
    return payload


def _payload_characters(adapted_clip: dict | None) -> list[str]:
    """`charactersFeatured`, via the same projection `ShotSpec` uses.

    Imported lazily: `shot_spec` imports nothing from here, and keeping the dependency
    one-directional and local avoids a cycle if that ever changes.
    """
    from app.core.shot_spec import _characters

    return _characters(adapted_clip or {})
