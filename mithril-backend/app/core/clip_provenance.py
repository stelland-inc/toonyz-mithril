"""Per-artifact generation provenance for storyboard clips (#809, Gap 1 issue 4/4).

`ClipDocument` is ~50 fields of content and nothing that says what produced it. When a
model version rolls mid-batch, the only way to find the affected clips today is to look
at them. `prompt_provenance` answers "which projects got the bad prompt version"; it
cannot answer "which clip is poisoned", because it records per *job*, not per artifact.
This module supplies the missing half: the producer stamps its own identity onto every
clip it emits, so the blast radius of a bad version is a query rather than an eye test.

Written where the asset is produced, not where it is requested — the requester knows
what it asked for; only the producer knows what answered.

Pure functions only: no I/O, no settings reads, no LLM calls. The caller passes the
provider identity it actually used.
"""

# The keys this module owns on a clip. Kept here so the Firestore writer and the tests
# name them once (`ClipDocument` / `SaveClipInput` mirror them on the frontend).
GENERATION_PROVENANCE_KEYS = ("provider", "providerModelVersion", "generationParams")


def build_generation_provenance(
    *,
    provider: str,
    model: str,
    mode: str,
    prompt_version: str | None = None,
    prompt_variant: str | None = None,
    derive_provider: str | None = None,
    derive_model: str | None = None,
    derive_prompt_version: str | None = None,
) -> dict:
    """Build the generation-provenance block stamped onto each clip of one job's result.

    Args:
        provider: LLM provider id that answered the creative call (e.g. ``"gemini"``).
        model: The model string sent on that call — the version identity to query by.
        mode: Which of the handler's generation paths produced the result:
            ``"template"`` | ``"batched"`` | ``"single"`` | ``"trailer"``. A clip's text
            differs materially by path, so the path is part of what produced it.
        prompt_version: Declared version of the prompt template used for that path.
        prompt_variant: Which variant of that template rendered — ``"default"`` or
            ``"reference"``. The variant swaps a block *inside* one template, so the
            template version does not move between the two arms of the A/B
            (`process_storyboard_reference`) and this is the only field that tells them
            apart. Pass it only on paths that actually consume the variant; absent means
            the path has no variant lever, which is not the same as ``"default"``.
        derive_provider / derive_model / derive_prompt_version: The second-stage derive
            call (#613), when `STORYBOARD_TWO_STAGE_ENABLED` made one.
            `imagePromptA-D` / `backgroundIdA-D` come from that call rather than the
            creative one, so it carries its own blast radius and needs its own identity —
            model *and* prompt version, since a bad derive prompt can ship while the
            derive model stays put.

    Returns a dict of the three `GENERATION_PROVENANCE_KEYS`. `generationParams` holds
    only flat scalars — it is written to Firestore as-is.
    """
    params: dict = {"mode": mode}
    if prompt_version:
        params["promptVersion"] = prompt_version
    if prompt_variant:
        params["promptVariant"] = prompt_variant
    if derive_model:
        params["deriveModelVersion"] = derive_model
        if derive_provider:
            params["deriveProvider"] = derive_provider
        if derive_prompt_version:
            params["derivePromptVersion"] = derive_prompt_version

    return {
        "provider": provider,
        "providerModelVersion": model,
        "generationParams": params,
    }


def attach_generation_provenance(result: dict, provenance: dict) -> int:
    """Stamp ``provenance`` onto every clip in ``result``, in place. Returns clip count.

    Every clip in one storyboard result came out of the same job on the same path, so the
    block is identical across them. It is still written per clip rather than once on the
    job: the clip document is what downstream stages read, copy and regenerate, and a
    job-level record is exactly the granularity that already failed to answer the
    question. An existing value is overwritten — the last producer of a clip is the one
    that made it what it is.
    """
    if not provenance:
        return 0
    stamped = 0
    for scene in result.get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        for clip in scene.get("clips") or []:
            if not isinstance(clip, dict):
                continue
            clip.update(provenance)
            stamped += 1
    return stamped
