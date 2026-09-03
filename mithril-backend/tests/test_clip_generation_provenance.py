"""Per-clip generation provenance (#809, Gap 1 issue 4/4)."""

from app.core.clip_provenance import (
    GENERATION_PROVENANCE_KEYS,
    attach_generation_provenance,
    build_generation_provenance,
)


def _result(*clip_counts: int) -> dict:
    return {
        "scenes": [
            {"clips": [{"story": f"s{i}c{j}"} for j in range(n)]}
            for i, n in enumerate(clip_counts)
        ]
    }


def test_build_records_provider_model_and_mode():
    prov = build_generation_provenance(
        provider="gemini", model="gemini-2.5-pro", mode="single", prompt_version="v7"
    )
    assert prov == {
        "provider": "gemini",
        "providerModelVersion": "gemini-2.5-pro",
        "generationParams": {"mode": "single", "promptVersion": "v7"},
    }
    assert set(prov) == set(GENERATION_PROVENANCE_KEYS)


def test_build_records_the_derive_call_when_it_ran():
    prov = build_generation_provenance(
        provider="gemini", model="gemini-2.5-pro", mode="template", prompt_version="v2",
        derive_provider="gemini", derive_model="gemini-2.5-flash",
        derive_prompt_version="v3",
    )
    assert prov["generationParams"] == {
        "mode": "template",
        "promptVersion": "v2",
        "deriveModelVersion": "gemini-2.5-flash",
        "deriveProvider": "gemini",
        "derivePromptVersion": "v3",
    }


def test_build_ties_the_derive_prompt_version_to_the_derive_call():
    """No derive call means no derive prompt version, even if one is passed — the fields
    describe one call and must appear or vanish together."""
    prov = build_generation_provenance(
        provider="gemini", model="m", mode="trailer", derive_prompt_version="v3",
    )
    assert prov["generationParams"] == {"mode": "trailer"}


def test_build_separates_the_ab_arms_by_variant():
    """The A/B arms swap a block inside one template, so promptVersion is identical across
    both and promptVariant is the only field that tells them apart."""
    default = build_generation_provenance(
        provider="gemini", model="m", mode="single", prompt_version="v7",
        prompt_variant="default",
    )
    reference = build_generation_provenance(
        provider="gemini", model="m", mode="single", prompt_version="v7",
        prompt_variant="reference",
    )

    assert default["generationParams"]["promptVersion"] == reference["generationParams"]["promptVersion"]
    assert default["generationParams"]["promptVariant"] == "default"
    assert reference["generationParams"]["promptVariant"] == "reference"
    assert default["generationParams"] != reference["generationParams"]


def test_build_omits_the_variant_on_paths_that_have_no_lever():
    """Template and trailer render their own prompts and never see `prompt_variant`.
    Absent is the honest record — it is not the same claim as "default"."""
    prov = build_generation_provenance(
        provider="gemini", model="m", mode="template", prompt_version="v2",
    )
    assert "promptVariant" not in prov["generationParams"]


def test_build_omits_the_derive_call_when_it_did_not_run():
    """Trailer mode never derives, and the two-stage flag ships OFF — claiming a derive
    model there would name a producer that never answered."""
    prov = build_generation_provenance(
        provider="gemini", model="gemini-2.5-pro", mode="trailer", prompt_version="v1",
    )
    assert prov["generationParams"] == {"mode": "trailer", "promptVersion": "v1"}


def test_build_omits_an_absent_prompt_version():
    prov = build_generation_provenance(provider="gemini", model="m", mode="single")
    assert prov["generationParams"] == {"mode": "single"}


def test_attach_stamps_every_clip():
    result = _result(2, 1)
    prov = build_generation_provenance(provider="gemini", model="m", mode="single")
    assert attach_generation_provenance(result, prov) == 3

    for scene in result["scenes"]:
        for clip in scene["clips"]:
            assert clip["provider"] == "gemini"
            assert clip["providerModelVersion"] == "m"
            assert clip["generationParams"] == {"mode": "single"}
            assert clip["story"]  # content is untouched


def test_attach_overwrites_an_earlier_producer():
    """The last producer of a clip is the one that made it what it is."""
    result = _result(1)
    attach_generation_provenance(
        result, build_generation_provenance(provider="gemini", model="old", mode="single")
    )
    attach_generation_provenance(
        result, build_generation_provenance(provider="openai", model="new", mode="single")
    )
    clip = result["scenes"][0]["clips"][0]
    assert clip["provider"] == "openai"
    assert clip["providerModelVersion"] == "new"


def test_attach_is_a_noop_without_provenance():
    result = _result(2)
    assert attach_generation_provenance(result, {}) == 0
    assert all("provider" not in c for c in result["scenes"][0]["clips"])


def test_attach_tolerates_malformed_members():
    result = {"scenes": [{"clips": ["not a dict", {}]}, None, {"clips": None}]}
    prov = build_generation_provenance(provider="gemini", model="m", mode="single")
    assert attach_generation_provenance(result, prov) == 1
    assert result["scenes"][0]["clips"][1]["provider"] == "gemini"


def test_attach_handles_a_result_with_no_scenes():
    assert attach_generation_provenance({}, {"provider": "gemini"}) == 0


def test_generation_params_are_flat_scalars():
    """The block is written to Firestore as-is, so nested containers would be a hazard."""
    prov = build_generation_provenance(
        provider="gemini", model="m", mode="batched", prompt_version="v1",
        prompt_variant="reference",
        derive_provider="gemini", derive_model="flash", derive_prompt_version="v3",
    )
    assert all(
        isinstance(v, str) for v in prov["generationParams"].values()
    )
