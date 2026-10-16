"""Scene tier derivation (hookType/scenePurpose -> core). Pure, shared by the Story
Adaptation handler and the hook re-derive endpoint (#945)."""

_CORE_HOOK_TYPES = {"opening_hook", "cliffhanger", "reveal", "climax"}
# `reveal` stays so scenes saved before scene tags v1.0 keep their tier.
_CORE_SCENE_PURPOSES = {"betrayal", "danger", "discovery", "reveal"}


def derive_scene_tier(hook_type: str | None, scene_purpose: str | None, model_tier: str | None) -> str:
    """core is a deterministic function of hookType/scenePurpose — never trust the model
    for it, so a scene can't end up tagged hookType=reveal but sceneTier=standard. The model
    only judges standard vs filler, which isn't derivable from existing enums."""
    if hook_type in _CORE_HOOK_TYPES or scene_purpose in _CORE_SCENE_PURPOSES:
        return "core"
    if model_tier in ("standard", "filler"):
        return model_tier
    return "standard"
