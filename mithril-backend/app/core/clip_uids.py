"""Stable scene/clip identity backfill (#806).

The frontend mints `sceneUid` (#734) and `clipUid` (#806) inside
`saveStoryAdaptation`. Two backend paths write `adaptedScenes` to the same
document without ever going through it:

- `workers/handlers/story_adaptation_generation.py` (persist_result=True)
- `services/firestore.py::promote_story_adaptation_result`

Both use `set(..., merge=True)`, which merges keys and not array elements, so
`adaptedScenes` is replaced wholesale. Without backfilling here, a freshly
generated adaptation would carry no uids until the director's first frontend
save — and storyboard generation immediately after adaptation is the common
case, so downstream provenance (#806 issue 2/4) would find nothing to join on.

Preserve-if-present at both levels, mirroring the frontend: minting on every
write would hand a reordered or partly deleted scene a fresh set of ids, which
is the exact failure the fields exist to prevent.
"""

import secrets
from typing import Any

# nanoid's default alphabet and length, so backend- and frontend-minted uids are
# indistinguishable in Firestore.
_ALPHABET = "useandom-26T198340PX75pxJACKVERYMINDBUSHWOLF_GQZbfghjklqvwyzrict"
_SIZE = 21


def new_uid() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_SIZE))


def backfill_scene_and_clip_uids(scenes: Any) -> Any:
    """Return `scenes` with `sceneUid`/`clipUid` filled in where absent.

    Mutates the scene/clip dicts in place (they are freshly built LLM output, not
    shared state) and returns the same list for convenient chaining. Non-list
    input and non-dict members are passed through untouched — this runs on the
    completion path and must never be the thing that fails a job.
    """
    if not isinstance(scenes, list):
        return scenes

    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        if not scene.get("sceneUid"):
            scene["sceneUid"] = new_uid()
        clips = scene.get("clips")
        if not isinstance(clips, list):
            continue
        for clip in clips:
            if isinstance(clip, dict) and not clip.get("clipUid"):
                clip["clipUid"] = new_uid()

    return scenes
