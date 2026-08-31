"""#813 Phase 0: does the direction-pattern chain actually fire end to end?

Every hop in this chain is already written and greps as working — which is exactly why
it needs watching rather than reading. This follows one value (a scene's
`directionPatternId` and the beats it prescribes) across the checkpoints that are
observable from Firestore, and reports where it stops appearing.

    python mithril-backend/scripts/verify_pattern_chain.py --project <projectId>

Checkpoints:
  1. scene carries directionPatternId          (storyAdaptation doc)
  2. stage 07 would render the beat block      (rendered here from the same builder)
  3. clip carries patternBeat/patternBeatIndex  (storyboard clip doc — stage 07 tagged)
  4. clip carries directionRuleIds              (storyboard clip doc — backend stamped)
  5. Layer 1 emitted constraint_notes           (NOT persisted — worker log only)
  6. constraint_notes reached negativeConstraints + videoPromptA (clip doc)

Checkpoint 5 has no Firestore trace by design: Layer 1's story_analysis is passed to
Layer 2 in memory and discarded. `_log_pattern_beat_constraints` in
direction_analysis_generation.py logs it; this script tells you when to go read that log.

Exit code is 0 when every patterned clip clears checkpoints 3, 4 and 6, 1 otherwise, so
it can gate a manual A/B run.
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.core.direction_grammar import get_pattern  # noqa: E402
from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers.storyboard_generation import (  # noqa: E402
    build_direction_pattern_block,
)

# The strings the three beat classes are instructed to append (prompts/direction_analysis.py).
BEAT_CONSTRAINT_STRINGS = {
    "consequence_shown_first": "suppress cause context, result framing only",
    "_withheld": "suppress subject face, no direct identity reveal",
    "_bookend": "mirror opening shot composition exactly",
}
WITHHELD_SUBSTRINGS = (
    "without_face", "without_identity", "suppressed", "action_without_face",
    "dominance_by_voice_only", "absence_established", "threat_communicated_without_face",
    "presence_confirmed_minimally", "key_object_withheld", "victim_face_withheld",
    "threat_space_without_identity",
)
BOOKEND_BEATS = (
    "opening_repeated_with_new_meaning", "same_object_new_meaning",
    "same_face_opposite_emotion", "collapse_mirrors_opening",
)

OK, BAD, SKIP = "PASS", "FAIL", "  --"


def expected_constraint(beat: str) -> str | None:
    """Which suppression string this beat's class should produce, if any."""
    if beat == "consequence_shown_first":
        return BEAT_CONSTRAINT_STRINGS["consequence_shown_first"]
    if any(s in beat for s in WITHHELD_SUBSTRINGS):
        return BEAT_CONSTRAINT_STRINGS["_withheld"]
    if beat in BOOKEND_BEATS:
        return BEAT_CONSTRAINT_STRINGS["_bookend"]
    return None


async def load_adapted_scenes(db, project_id: str, part_index: int) -> list[dict]:
    """Same lookup DirectionAnalysis uses: per-part doc, falling back to the legacy root."""
    base = db.collection("projects").document(project_id).collection("storyAdaptation")
    ref = base.document("data").collection("parts").document(f"part_{part_index}")
    doc = await ref.get()
    if not doc.exists:
        doc = await base.document("data").get()
    if not doc.exists:
        return []
    return (doc.to_dict() or {}).get("adaptedScenes", [])


async def load_clips_by_scene(db, project_id: str, part_index: int | None) -> dict[int, list[dict]]:
    base = (
        db.collection("projects").document(project_id)
        .collection("storyboard").document("data")
    )
    scenes_ref = (
        base.collection("parts").document(f"part_{part_index}").collection("scenes")
        if part_index is not None
        else base.collection("scenes")
    )
    scene_docs = await scenes_ref.get()
    out: dict[int, list[dict]] = {}
    for scene_doc in scene_docs:
        data = scene_doc.to_dict() or {}
        idx = data.get("sceneIndex")
        if idx is None:
            idx = int(scene_doc.id.replace("scene_", ""))
        clip_docs = await scene_doc.reference.collection("clips").get()
        clips = []
        for cd in clip_docs:
            c = cd.to_dict() or {}
            c.setdefault("clipIndex", int(cd.id.replace("clip_", "")))
            clips.append(c)
        clips.sort(key=lambda c: c["clipIndex"])
        out[idx] = clips
    return out


def check_clip(clip: dict, pattern_id: str, verdicts: Counter) -> list[str]:
    """Checkpoints 3, 4 and 6 for one clip of a patterned scene."""
    beat = clip.get("patternBeat")
    beat_index = clip.get("patternBeatIndex")
    rule_ids = clip.get("directionRuleIds") or []
    da = clip.get("directionAnalysis") or {}
    neg = da.get("negativeConstraints") or ""
    vpa = clip.get("videoPromptA") or ""

    lines = []
    if beat:
        verdicts["cp3_pass"] += 1
        lines.append(f"    cp3 {OK}  patternBeat={beat!r} index={beat_index}")
    else:
        verdicts["cp3_fail"] += 1
        lines.append(f"    cp3 {BAD}  no patternBeat — stage 07 did not tag this clip")
        return lines

    if pattern_id in rule_ids:
        verdicts["cp4_pass"] += 1
        lines.append(f"    cp4 {OK}  directionRuleIds={rule_ids}")
    else:
        verdicts["cp4_fail"] += 1
        lines.append(
            f"    cp4 {BAD}  directionRuleIds={rule_ids or None} — expected {pattern_id!r}; "
            "grep worker log for 'direction rule trace skipped'"
        )

    want = expected_constraint(beat)
    if want is None:
        verdicts["cp6_skip"] += 1
        lines.append(f"    cp6 {SKIP}  beat {beat!r} has no constraint rule — nothing expected")
    elif not da:
        verdicts["cp6_fail"] += 1
        lines.append(f"    cp6 {BAD}  no directionAnalysis on clip — DA has not run yet")
    elif want in neg and want in vpa:
        verdicts["cp6_pass"] += 1
        lines.append(f"    cp6 {OK}  {want!r} in negativeConstraints and videoPromptA")
    elif want in neg:
        verdicts["cp6_fail"] += 1
        lines.append(f"    cp6 {BAD}  {want!r} in negativeConstraints but NOT videoPromptA")
    else:
        verdicts["cp6_fail"] += 1
        lines.append(
            f"    cp6 {BAD}  {want!r} absent — check 'L1 beat' in the worker log: "
            "present there means Layer 2 dropped the merge, absent means Layer 1 ignored the beat"
        )
    return lines


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, help="projectId to inspect")
    parser.add_argument(
        "--part", type=int, default=None,
        help="part index, 0-based (part_0 is the first); omit for flat projects",
    )
    parser.add_argument(
        "--scene", type=int, default=None,
        help="only this scene, 0-based. NOTE: the UI labels scenes from 1, so "
             "'Scene 3' in ScriptTable is --scene 2 here.",
    )
    parser.add_argument("--show-block", action="store_true", help="print the rendered stage 07 block")
    args = parser.parse_args()

    db = get_db()
    adapted = await load_adapted_scenes(db, args.project, args.part if args.part is not None else 0)
    clips_by_scene = await load_clips_by_scene(db, args.project, args.part)

    if not adapted:
        print(f"No storyAdaptation data for project {args.project} — nothing to verify.")
        return 1
    print(f"project {args.project}: {len(adapted)} adapted scenes, "
          f"{sum(len(v) for v in clips_by_scene.values())} storyboard clips\n")

    verdicts: Counter = Counter()
    patterned = 0
    control_dirty = 0

    for idx, scene in enumerate(adapted):
        if args.scene is not None and idx != args.scene:
            continue
        pattern_id = scene.get("directionPatternId")
        title = scene.get("sceneTitle") or ""
        clips = clips_by_scene.get(idx, [])
        pattern = get_pattern(pattern_id) if pattern_id else None

        if not pattern:
            # Control scene: every field this feature writes must be absent.
            dirty = [
                c["clipIndex"] for c in clips
                if c.get("patternBeat") or c.get("directionRuleIds")
            ]
            if dirty:
                control_dirty += len(dirty)
                print(f"scene {idx} [{title}] — no pattern")
                print(f"    ctl {BAD}  clips {dirty} carry beat/rule fields but the scene has none")
            continue

        patterned += 1
        print(f"scene {idx} (UI: Scene {idx + 1}) [{title}] — cp1 {OK} pattern={pattern_id} "
              f"({pattern['patternName']}, {len(pattern['sequence'])} beats), {len(clips)} clips")
        block = build_direction_pattern_block(pattern_id)
        print(f"    cp2 {OK if block else BAD}  stage 07 block "
              f"{'renders' if block else 'renders EMPTY — unknown pattern id'}")
        if args.show_block and block:
            print("".join(f"      {ln}\n" for ln in block.strip().splitlines()))
        if not clips:
            print(f"    cp3 {BAD}  scene has no storyboard clips — run stage 07 first")
            continue
        for clip in clips:
            print(f"  clip {clip['clipIndex']}:")
            for line in check_clip(clip, pattern_id, verdicts):
                print(line)
        print()

    print("=" * 72)
    if not patterned:
        print("No patterned scenes found. Set a pattern in the StoryAdaptation")
        print("DirectionGoalPatternControl dropdown, then re-run stage 07.")
        return 1
    print(f"patterned scenes: {patterned}")
    print(f"cp3 tagged        {verdicts['cp3_pass']} pass / {verdicts['cp3_fail']} fail")
    print(f"cp4 rule trace    {verdicts['cp4_pass']} pass / {verdicts['cp4_fail']} fail")
    print(f"cp6 constraint    {verdicts['cp6_pass']} pass / {verdicts['cp6_fail']} fail "
          f"/ {verdicts['cp6_skip']} n/a (beat has no rule)")
    print(f"control clips dirty: {control_dirty}")
    print("\ncp5 (Layer 1 constraint_notes) is not persisted — read it with:")
    print('  docker compose logs worker | grep "L1 beat"')

    failed = (
        verdicts["cp3_fail"] or verdicts["cp4_fail"] or verdicts["cp6_fail"] or control_dirty
    )
    print("\nVERDICT:", "chain is live end to end." if not failed else "chain is broken — see failures above.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
