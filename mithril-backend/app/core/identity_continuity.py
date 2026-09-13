"""Identity continuity across consecutive shots (#871, WP4 of the AWS GPU eval lane).

Not a new scorer: `character_similarity.score()` already exists and its `face` term is
generic pairwise cosine similarity between two `face_embedding` operands — it does not
care whether the "master" side is a canon reference or, as here, the same character in
the previous clip of the same scene. This module supplies the pairing logic
character_similarity.py deliberately does not own: which two clips to compare, and which
characters between them are worth comparing at all.

Embeddings are keyed **per (clip, character)**, not per clip. A frame-level key would let
one whole-frame vector stand in for every character in the shot, emitting N identical
scores under N different names — which inflates both halves of the false-positive ratio
#870 gates every evaluator on. `local_embeddings.embed_faces_from_url` is the seam that
produces the per-character operand.

Pure, no I/O — mirrors `shot_spec.py`'s style. `score_continuity` takes already-resolved
face embeddings (a dict, not a fetch) so it is fully testable without a GPU or a model.
The GPU evaluator (`gpu_eval_generation.py`) is what resolves embeddings via
`local_embeddings.py` and calls in here.
"""

from __future__ import annotations

from app.core.character_similarity import score as score_character_similarity
from app.core.shot_spec import ShotSpec

# (clip_uid, casefolded character name) -> that character's face embedding in that clip,
# or None when no face was resolved for them there.
EmbeddingKey = tuple[str, str]


class ContinuityPair(dict):
    """A single character's continuity score between two consecutive clips.

    Plain dict subclass (not a pydantic model) so it round-trips into a judge verdict's
    `details` field the same way every other gate's breakdown does.
    """


def score_continuity(
    ordered_shots: list[ShotSpec],
    face_embeddings: dict[EmbeddingKey, list[float] | None],
) -> list[ContinuityPair]:
    """Score identity continuity for every character shared between consecutive shots.

    `ordered_shots` must already be in scene playback order — this module does not sort
    them, since ordering is a fact about the scene (clip index / accumulated time) that
    belongs to whoever assembled the ShotSpec list, not to the scorer.

    `face_embeddings` is keyed `(clip_uid, casefolded character name)`. One vector per
    character per clip: a score is only meaningful as "is this the same person as before",
    and a frame-level vector cannot answer that for a shot containing two people.

    Three things narrow the comparison, each following `ShotSpec`'s design rule that an
    absent field must narrow the check and never default it:

    * **Scene.** Adjacent shots are compared only when both carry a `scene_uid` and the
      two match. Across a scene cut a different character legitimately appears, so
      scoring that pair reads a deliberate cut as an identity break; an absent
      `scene_uid` means the boundary is unknown, which is not permission to assume there
      isn't one.
    * **Presence.** A character is compared only when `ShotSpec.characters` lists them on
      BOTH sides — #871's "who should be present" signal. Someone entering or leaving the
      scene is not a continuity check.
    * **Signal.** A character missing a face embedding on either side (no rendered frame,
      no model wired yet, an embed failure, a face the detector could not assign) is
      skipped rather than scored as a match or a mismatch — a missing operand is not
      evidence of discontinuity.

    Returns one `ContinuityPair` per (character, clip pair) that survived all three.
    Callers decide what to do with an empty list (no comparable pairs is not a failure).
    """
    pairs: list[ContinuityPair] = []

    for previous, current in zip(ordered_shots, ordered_shots[1:]):
        if not _same_scene(previous, current):
            continue

        for character in _shared_characters(previous, current):
            previous_embedding = face_embeddings.get(
                (previous.clip_uid or "", character.casefold())
            )
            current_embedding = face_embeddings.get(
                (current.clip_uid or "", character.casefold())
            )
            if previous_embedding is None or current_embedding is None:
                continue

            result = score_character_similarity(
                {"face_embedding": current_embedding},
                {"face_embedding": previous_embedding},
            )
            pairs.append(
                ContinuityPair(
                    character=character,
                    clip_uid_a=previous.clip_uid,
                    clip_uid_b=current.clip_uid,
                    score=result["score"],
                )
            )

    return pairs


def _same_scene(previous: ShotSpec, current: ShotSpec) -> bool:
    """True only when both shots name the same scene. Unknown on either side is False."""
    if not previous.scene_uid or not current.scene_uid:
        return False
    return previous.scene_uid == current.scene_uid


def _shared_characters(previous: ShotSpec, current: ShotSpec) -> list[str]:
    """Characters `ShotSpec.characters` lists on both sides, order-preserved from `current`."""
    previous_set = {name.casefold() for name in previous.characters}
    return [name for name in current.characters if name.casefold() in previous_set]
