"""Tests for #871 (WP4) identity_continuity.py.

Pure logic — no GPU, no model, no I/O. Embeddings are passed in directly, exactly the
seam `gpu_eval_generation._identity_evaluator` calls through once `local_embeddings.py`
can actually produce one. Keys are `(clip_uid, casefolded character name)`.
"""

from app.core.identity_continuity import score_continuity
from app.core.shot_spec import ShotSpec

SAME = [1.0, 0.0]
OTHER = [0.0, 1.0]


def _shot(clip_uid: str, characters: list[str], scene_uid: str = "scene-1") -> ShotSpec:
    return ShotSpec(clip_uid=clip_uid, scene_uid=scene_uid, characters=characters)


def _embeddings(**by_clip: dict[str, list[float] | None]) -> dict:
    """`_embeddings(clip_1={"elena": SAME})` -> `{("clip-1", "elena"): SAME}`.

    Keyword names use underscores because clip uids contain hyphens.
    """
    return {
        (clip.replace("_", "-"), character): embedding
        for clip, characters in by_clip.items()
        for character, embedding in characters.items()
    }


def test_scores_a_character_shared_between_consecutive_shots() -> None:
    shots = [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])]
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"elena": SAME})

    pairs = score_continuity(shots, embeddings)

    assert len(pairs) == 1
    assert pairs[0]["character"] == "Elena"
    assert pairs[0]["clip_uid_a"] == "clip-1"
    assert pairs[0]["clip_uid_b"] == "clip-2"
    assert pairs[0]["score"] == 1.0


def test_each_character_is_scored_from_their_own_embedding() -> None:
    """The regression this keying exists for: a frame-level vector reused across
    everyone in the shot emits N identical scores under N different names, inflating
    both halves of #870's false-positive ratio. Elena holds, Marcus does not."""
    shots = [_shot("clip-1", ["Elena", "Marcus"]), _shot("clip-2", ["Elena", "Marcus"])]
    embeddings = _embeddings(
        clip_1={"elena": SAME, "marcus": SAME},
        clip_2={"elena": SAME, "marcus": OTHER},
    )

    pairs = score_continuity(shots, embeddings)

    assert {pair["character"]: pair["score"] for pair in pairs} == {
        "Elena": 1.0,
        "Marcus": 0.0,
    }


def test_one_character_without_an_embedding_does_not_suppress_the_other() -> None:
    shots = [_shot("clip-1", ["Elena", "Marcus"]), _shot("clip-2", ["Elena", "Marcus"])]
    embeddings = _embeddings(
        clip_1={"elena": SAME, "marcus": None},
        clip_2={"elena": SAME, "marcus": SAME},
    )

    pairs = score_continuity(shots, embeddings)

    assert [pair["character"] for pair in pairs] == ["Elena"]


def test_a_character_absent_from_one_side_is_not_compared() -> None:
    """Only characters ShotSpec.characters lists on BOTH sides are "who should be
    present" — a character who leaves or enters the scene is not a continuity check."""
    shots = [_shot("clip-1", ["Elena", "Marcus"]), _shot("clip-2", ["Marcus"])]
    embeddings = _embeddings(
        clip_1={"elena": SAME, "marcus": SAME},
        clip_2={"marcus": SAME},
    )

    pairs = score_continuity(shots, embeddings)

    assert [pair["character"] for pair in pairs] == ["Marcus"]


def test_character_matching_is_case_insensitive() -> None:
    shots = [_shot("clip-1", ["elena"]), _shot("clip-2", ["Elena"])]
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"elena": SAME})

    pairs = score_continuity(shots, embeddings)

    assert len(pairs) == 1


def test_no_shared_characters_produces_no_pairs() -> None:
    shots = [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Marcus"])]
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"marcus": SAME})

    assert score_continuity(shots, embeddings) == []


def test_shots_in_different_scenes_are_not_compared() -> None:
    """Across a scene cut the same name can legitimately look different (time skip,
    costume change, a flashback). Scoring that pair reads a deliberate cut as an
    identity break."""
    shots = [
        _shot("clip-1", ["Elena"], scene_uid="scene-1"),
        _shot("clip-2", ["Elena"], scene_uid="scene-2"),
    ]
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"elena": OTHER})

    assert score_continuity(shots, embeddings) == []


def test_an_unknown_scene_boundary_skips_the_pair() -> None:
    """An absent scene_uid is not permission to assume there is no cut — same rule
    ShotSpec applies to every other absent field."""
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"elena": SAME})

    assert score_continuity(
        [_shot("clip-1", ["Elena"], scene_uid=""), _shot("clip-2", ["Elena"])],
        embeddings,
    ) == []
    assert score_continuity(
        [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"], scene_uid="")],
        embeddings,
    ) == []


def test_a_missing_embedding_on_either_side_skips_the_pair_rather_than_scoring_it() -> None:
    """A missing operand is not evidence of discontinuity — it must not appear as a
    score of 0.0, or a warn-only gate reads a model outage as an identity break."""
    shots = [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])]

    assert score_continuity(
        shots, _embeddings(clip_1={"elena": None}, clip_2={"elena": SAME})
    ) == []
    assert score_continuity(shots, _embeddings(clip_1={"elena": SAME})) == []
    assert score_continuity(shots, {}) == []


def test_only_adjacent_shots_are_compared_not_every_pair() -> None:
    shots = [
        _shot("clip-1", ["Elena"]),
        _shot("clip-2", ["Elena"]),
        _shot("clip-3", ["Elena"]),
    ]
    embeddings = _embeddings(
        clip_1={"elena": SAME}, clip_2={"elena": SAME}, clip_3={"elena": SAME}
    )

    pairs = score_continuity(shots, embeddings)

    assert [(pair["clip_uid_a"], pair["clip_uid_b"]) for pair in pairs] == [
        ("clip-1", "clip-2"),
        ("clip-2", "clip-3"),
    ]


def test_a_single_shot_or_empty_list_produces_no_pairs() -> None:
    assert score_continuity([], {}) == []
    assert score_continuity(
        [_shot("clip-1", ["Elena"])], _embeddings(clip_1={"elena": SAME})
    ) == []


def test_low_cosine_similarity_surfaces_as_a_low_score() -> None:
    shots = [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])]
    embeddings = _embeddings(clip_1={"elena": SAME}, clip_2={"elena": OTHER})

    pairs = score_continuity(shots, embeddings)

    assert pairs[0]["score"] == 0.0
