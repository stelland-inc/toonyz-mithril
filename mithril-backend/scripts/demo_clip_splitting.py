"""Side-by-side demo for #686: clip splitting OFF vs ON, on real project clips.

Companion to `probe_clip_splitting_accuracy.py` (#692). The probe answers "how often
does the model classify subject-change correctly"; this script answers the prior
question a reviewer actually asks first — "what does the feature *do*?" — by running
three real clips through the real code path with the flag both ways and printing the
resulting clip list.

Zero generation cost: no LLM call, no image, no video. It imports the actual handler
branch (`_build_clips_for_shot_count`), `app.core.shot_camera.select_shot_and_camera`
and `app.core.clip_duration.assign_clip_duration`, so the output is the real decision,
not a re-implementation.

The ONE thing hand-authored here is the `shots` array on each demo clip. Stage 05 only
emits `shots` when `multi_shot_clips_enabled` or `clip_splitting_enabled` is on, and
both default OFF, so no stored project has one (verified: 0 of the 20 most recently
updated projects carrying clips). Everything else -- clip `action` text, scene
`directionArchetype`, `hookType`, `estimatedDurationSeconds` -- is verbatim from the
Firestore export of project `ymvy3sB73e8SoHfZQEan` ("Episode Test - 전생의프로 1화").

Usage:
    python mithril-backend/scripts/demo_clip_splitting.py
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.config import get_settings  # noqa: E402
from app.core.clip_duration import assign_clip_duration  # noqa: E402
from app.core.shot_camera import select_shot_and_camera  # noqa: E402
from app.workers.handlers.story_adaptation_generation import (  # noqa: E402
    _build_clips_for_shot_count,
)

settings = get_settings()  # lru_cached -- the same instance the handler module holds

SOURCE_PROJECT = "ymvy3sB73e8SoHfZQEan"  # "Episode Test - 전생의프로 1화"

_SCENE_OMINOUS_WELCOME = {
    "sceneTitle": "An Ominous Welcome",
    "directionArchetype": "atmosphere",
    "hookType": "opening_hook",
}
_SCENE_UNSPOKEN_SORROW = {
    "sceneTitle": "The Unspoken Sorrow",
    "directionArchetype": "reveal",
    "hookType": "cliffhanger",
}
_SCENE_JACKPOT = {
    "sceneTitle": "Jackpot of a Lifetime",
    "directionArchetype": "reveal",
    "hookType": "opening_hook",
}

CASES = [
    {
        "label": "CASE A-1  subject CHANGES  (infant's eye -> mother's face)",
        "scene": _SCENE_OMINOUS_WELCOME,
        "clip": {
            "clipIndex": 1,
            "action": ("An infant's eye flutters open. In the reflection, the blurry image of a "
                       "woman's face comes into focus. The camera pulls back slightly to reveal "
                       "the baby's full face."),
            "shotType": "extreme_close_up",
            "cameraMovement": "zoom_out",
            "estimatedDurationSeconds": 6,
            "transitionOut": "dissolve",
            "shots": [
                {"subject": "infant Arel", "size": "Extreme Close-up",
                 "content": "An infant's eye flutters open, pupil sharpening into focus."},
                {"subject": "Ripana", "size": "Close-up",
                 "content": "Ripana's face resolves out of the blur, looking down at him."},
            ],
        },
    },
    {
        "label": "CASE A-2  subject CHANGES  (mother and child -> the maid Chena)",
        "scene": _SCENE_UNSPOKEN_SORROW,
        "clip": {
            "clipIndex": 8,
            "action": ("The camera slowly pulls back, revealing the wider room. In the shadowy "
                       "background, the maid, Chena, stands perfectly still, watching the mother "
                       "and child with a cold, unreadable expression."),
            "shotType": "wide",
            "cameraMovement": "dolly",
            "estimatedDurationSeconds": 8,
            "transitionOut": "cut",
            "shots": [
                {"subject": "Ripana and Arel", "size": "Medium",
                 "content": "Ripana holds Arel, the room opening up around them."},
                {"subject": "Chena", "size": "Medium Close-up",
                 "content": "Chena stands motionless in shadow, watching them, cold and unreadable."},
            ],
        },
    },
    {
        "label": "CASE B    subject HOLDS  (baby's eye -> same baby's whole face)",
        "scene": _SCENE_JACKPOT,
        "clip": {
            "clipIndex": 2,
            "action": ("The camera rapidly zooms out to reveal the baby's whole face, which "
                       "breaks into a huge, silent, ecstatic grin."),
            "shotType": "close_up",
            "cameraMovement": "zoom_out",
            "estimatedDurationSeconds": 4.5,
            "transitionOut": "cut",
            "shots": [
                {"subject": "infant Arel", "size": "Extreme Close-up",
                 "content": "The baby's eye, snapped wide open."},
                {"subject": "infant Arel", "size": "Close-up",
                 "content": "Pull out to his whole face breaking into an ecstatic grin."},
            ],
        },
    },
]

TIER = "core"


def run_case(case: dict, split_on: bool) -> list[dict]:
    """Run one case through the real handler branch with the split gate set either way."""
    settings.clip_splitting_enabled = split_on
    settings.multi_shot_clips_enabled = True  # #667 path stays available in both columns

    base = dict(case["clip"])
    raw_shots = base.pop("shots")
    built = _build_clips_for_shot_count(base, raw_shots)

    rendered = []
    for index, clip in enumerate(built):
        shot_type, camera_movement = select_shot_and_camera(
            clip, case["scene"], index, len(built)
        )
        duration = assign_clip_duration(
            TIER, clip.get("estimatedDurationSeconds"), shot_count=clip.get("shotCount", 1)
        )
        rendered.append({
            "action": clip["action"],
            "shotType": shot_type,
            "cameraMovement": camera_movement,
            "shotCount": clip.get("shotCount", 1),
            "duration": duration,
            "transitionOut": clip.get("transitionOut"),
            "clipSplit": bool(clip.get("clipSplit")),
        })
    return rendered


def _print_column(clips: list[dict], header: str) -> None:
    print(f"  {header}")
    print(f"    {len(clips)} clip(s), {sum(c['duration'] for c in clips)}s total")
    for n, clip in enumerate(clips, 1):
        print(f"    [{n}] {clip['shotType']:<18} {clip['cameraMovement']:<10} "
              f"{clip['duration']}s  shotCount={clip['shotCount']}  out={clip['transitionOut']}")
        print(f"        reference image must show: {clip['action']}")
    print()


def main() -> None:
    print(f"Source clips: project {SOURCE_PROJECT}\n")
    for case in CASES:
        print("=" * 100)
        print(case["label"])
        scene = case["scene"]
        print(f"scene: {scene['sceneTitle']}  "
              f"(archetype={scene['directionArchetype']}, hook={scene['hookType']})")
        print("=" * 100)
        shots = case["clip"]["shots"]
        print(f"  declared shots: A subject={shots[0]['subject']!r} | "
              f"B subject={shots[1]['subject']!r}\n")
        _print_column(run_case(case, split_on=False),
                      "BEFORE  (CLIP_SPLITTING_ENABLED=false -- today)")
        _print_column(run_case(case, split_on=True),
                      "AFTER   (CLIP_SPLITTING_ENABLED=true  -- #686)")


if __name__ == "__main__":
    main()
