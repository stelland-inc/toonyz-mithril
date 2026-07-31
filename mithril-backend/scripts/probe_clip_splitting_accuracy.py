"""Probe FIRST for #692 (epic #686): measure subject-change classification accuracy
before enabling `clip_splitting_enabled`.

Per the PD addendum, the question is no longer "how often does splitting fire" but
**how accurately `app.core.clip_splitting.subjects_differ()` classifies subject-change
vs same-subject-reframe** — both error directions have real cost (see module docstring
in that file, and #692's issue body). Do NOT flip `clip_splitting_enabled` on real
projects until this probe's numbers are in — same lesson as #629 (anchor-ratio 71%
false-positive) and the grid-retry gate (10/12 false positives), both measured after
shipping and pulled.

This script works in three stages, run separately:

1. `worksheet` — scan one or more exported StoryAdaptationDocument JSON files (a
   Firestore `storyAdaptation` doc dump: top-level `adaptedScenes`, or a bare list of
   scenes) for every clip declaring 2+ shots, and emit a hand-labeling CSV. A human
   fills in `human_label` (differ / same) per row by reading `shot_a`/`shot_b` content
   against the clip's `action` text — the model's own verdict is included for
   reference but must not bias the label.

2. `score` — read the filled-in worksheet and report BOTH misclassification rates
   separately (never a single blended accuracy number — see issue body):
     - subject_change_misread_as_same_subject_rate  (the bug this epic exists to kill)
     - same_subject_misread_as_subject_change_rate  (wasted generation, spurious cut)

3. `compare` — read two corpora of exported docs (split ON vs OFF, ideally the same
   source stories re-run with the flag flipped) and report the issue's secondary
   metrics: clip-count inflation, 2+-shot share, split-clip cost delta, and a
   core-tier-touched proxy for budget pressure. Time-padding drift (sub-5s beats
   snapping to 5s) is NOT measured here — the issue is explicit that this needs eyes
   on generated video output, not counters; this probe cannot substitute for that.

#710 (epic #686, needs #708) folds in two more subcommands for the probe cohort —
flags are already true in mithril-backend/.env, so SHOTS_PROBE lines and both split
ON/OFF corpora should already be accumulating for this run:

4. `shots-log` — parse grep'd SHOTS_PROBE worker log lines (folds in #701, closed as
   deferred): declared-shot-count distribution (validates/moves `_MAX_SPLIT_SHOTS=5`),
   subject differ-vs-match rate, and routing outcome breakdown.

5. `cost` — same ON/OFF corpora as `compare`, reports extra split-clip count as the
   #710 cost metric (duration is explicitly not the goal — C.2) and a rough image-
   generation dollar cost. Video cost is NOT estimated (Seedance is token-priced, not
   duration-priced) — pull that from the credits ledger for the cohort's video jobs.

Beat survival and identity-drift-across-split-boundaries (#710's other two metrics)
need eyes on real generated output from a blind comparison (see issue's "Judge
circularity" section) and are not covered by this script — same reason `compare`
can't cover time-padding drift.

Usage:
    python mithril-backend/scripts/probe_clip_splitting_accuracy.py worksheet \\
        --doc project1.json project2.json --out worksheet.csv

    (hand-label worksheet.csv's human_label column: "differ" or "same")

    python mithril-backend/scripts/probe_clip_splitting_accuracy.py score \\
        --worksheet worksheet.csv

    python mithril-backend/scripts/probe_clip_splitting_accuracy.py compare \\
        --on-dir exports/split_on/ --off-dir exports/split_off/

    python mithril-backend/scripts/probe_clip_splitting_accuracy.py shots-log \\
        --log shots_probe.log

    python mithril-backend/scripts/probe_clip_splitting_accuracy.py cost \\
        --on-dir exports/split_on/ --off-dir exports/split_off/
"""

import argparse
import ast
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.core.clip_splitting import cap_shots, subjects_differ  # noqa: E402
from app.services.credits import IMAGE_COST_TABLE  # noqa: E402

_WORKSHEET_FIELDS = [
    "source", "scene_index", "scene_title", "clip_index", "clip_action",
    "shot_a_subject", "shot_a_content", "shot_b_subject", "shot_b_content",
    "model_verdict", "human_label",
]


def _load_scenes(doc_path: Path) -> list[dict]:
    data = json.loads(doc_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    scenes = data.get("adaptedScenes")
    if scenes is None:
        print(f"WARNING: {doc_path} has no top-level 'adaptedScenes' -- skipping", file=sys.stderr)
        return []
    return scenes


def _cmd_worksheet(args: argparse.Namespace) -> None:
    rows = []
    for doc_arg in args.doc:
        doc_path = Path(doc_arg)
        scenes = _load_scenes(doc_path)
        for scene_index, scene in enumerate(scenes):
            for clip in scene.get("clips") or []:
                shots = cap_shots(clip.get("shots"), 2)
                if len(shots) < 2:
                    continue
                shot_a, shot_b = shots[0], shots[1]
                rows.append({
                    "source": doc_path.name,
                    "scene_index": scene_index,
                    "scene_title": scene.get("sceneTitle", ""),
                    "clip_index": clip.get("clipIndex", ""),
                    "clip_action": clip.get("action", ""),
                    "shot_a_subject": shot_a.get("subject", ""),
                    "shot_a_content": shot_a.get("content", ""),
                    "shot_b_subject": shot_b.get("subject", ""),
                    "shot_b_content": shot_b.get("content", ""),
                    "model_verdict": "differ" if subjects_differ(shot_a, shot_b) else "same",
                    "human_label": "",
                })

    if not rows:
        print("No clips with 2+ shots found across the given docs -- nothing to label.", file=sys.stderr)
        sys.exit(1)

    out_path = Path(args.out)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_WORKSHEET_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"{len(rows)} clips with 2+ shots found. Worksheet written to {out_path}.")
    print("Fill in 'human_label' per row with 'differ' or 'same', then run the 'score' command.")


def _cmd_score(args: argparse.Namespace) -> None:
    worksheet_path = Path(args.worksheet)
    with worksheet_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    unlabeled = [r for r in rows if r["human_label"].strip().lower() not in ("differ", "same")]
    if unlabeled:
        print(
            f"ERROR: {len(unlabeled)}/{len(rows)} rows have no valid human_label "
            "('differ'/'same') -- label every row before scoring.",
            file=sys.stderr,
        )
        sys.exit(1)

    n = len(rows)
    human_differ = [r for r in rows if r["human_label"].strip().lower() == "differ"]
    human_same = [r for r in rows if r["human_label"].strip().lower() == "same"]

    # The failure this epic exists to prevent: a real subject change read as one continuous
    # subject, so Shot 2 conjures a subject absent from the reference image.
    fn = [r for r in human_differ if r["model_verdict"] == "same"]
    # The other direction: a continuous action needlessly cut in two, wasting a generation.
    fp = [r for r in human_same if r["model_verdict"] == "differ"]

    fn_rate = len(fn) / len(human_differ) if human_differ else None
    fp_rate = len(fp) / len(human_same) if human_same else None

    print(f"Labeled sample: {n} clips ({len(human_differ)} human=differ, {len(human_same)} human=same)")
    print()
    print("subject_change_misread_as_same_subject_rate "
          "(reproduces the original bug -- Shot 2 invents an absent subject):")
    print(f"  {len(fn)}/{len(human_differ)} = "
          f"{'n/a (no differ-labeled rows)' if fn_rate is None else f'{fn_rate:.1%}'}")
    print()
    print("same_subject_misread_as_subject_change_rate "
          "(wastes a generation, inserts a spurious cut):")
    print(f"  {len(fp)}/{len(human_same)} = "
          f"{'n/a (no same-labeled rows)' if fp_rate is None else f'{fp_rate:.1%}'}")

    if fn:
        print("\nMissed subject-changes (source, scene_index, clip_index):")
        for r in fn:
            print(f"  {r['source']} scene={r['scene_index']} clip={r['clip_index']}")
    if fp:
        print("\nSpurious splits (source, scene_index, clip_index):")
        for r in fp:
            print(f"  {r['source']} scene={r['scene_index']} clip={r['clip_index']}")

    print(
        "\nNOTE: report both rates in the #686 write-up separately -- do not blend into a "
        "single accuracy number (issue #692). A sample from one corpus is not enough to "
        "trust a rate; widen the sample before making an enable/don't-enable call."
    )


def _corpus_stats(dir_path: Path) -> dict:
    total_clips = 0
    multi_shot_declared = 0  # clips with 2+ shots (either outcome)
    split_clips = 0          # clips produced by expand_clip_shots (clipSplit=True)
    core_floor_breaches = 0  # core-tier clips under the 8s floor -> budget reached core
    docs = 0

    for doc_path in sorted(dir_path.glob("*.json")):
        docs += 1
        for scene in _load_scenes(doc_path):
            tier = scene.get("sceneTier")
            for clip in scene.get("clips") or []:
                total_clips += 1
                if len(cap_shots(clip.get("shots"), 2)) >= 2:
                    multi_shot_declared += 1
                if clip.get("clipSplit"):
                    split_clips += 1
                duration = clip.get("estimatedDurationSeconds")
                if tier == "core" and isinstance(duration, (int, float)) and duration < 8:
                    core_floor_breaches += 1

    return {
        "docs": docs,
        "total_clips": total_clips,
        "multi_shot_declared": multi_shot_declared,
        "split_clips": split_clips,
        "core_floor_breaches": core_floor_breaches,
    }


def _cmd_compare(args: argparse.Namespace) -> None:
    on_stats = _corpus_stats(Path(args.on_dir))
    off_stats = _corpus_stats(Path(args.off_dir))

    def _share(part: int, whole: int) -> str:
        return f"{part}/{whole} ({part / whole:.1%})" if whole else "n/a"

    print(f"{'metric':<32} {'OFF (split disabled)':<26} {'ON (split enabled)'}")
    print(f"{'docs':<32} {off_stats['docs']:<26} {on_stats['docs']}")
    print(f"{'total_clips':<32} {off_stats['total_clips']:<26} {on_stats['total_clips']}")
    print(
        f"{'clips_declaring_2plus_shots':<32} "
        f"{_share(off_stats['multi_shot_declared'], off_stats['total_clips']):<26} "
        f"{_share(on_stats['multi_shot_declared'], on_stats['total_clips'])}"
    )
    print(
        f"{'split_clips (clipSplit=True)':<32} "
        f"{_share(off_stats['split_clips'], off_stats['total_clips']):<26} "
        f"{_share(on_stats['split_clips'], on_stats['total_clips'])}"
    )
    print(
        f"{'core_tier_floor_breaches':<32} "
        f"{off_stats['core_floor_breaches']:<26} {on_stats['core_floor_breaches']}"
    )

    if on_stats["total_clips"] and off_stats["total_clips"]:
        inflation = on_stats["total_clips"] / off_stats["total_clips"] - 1
        print(f"\nclip_count_inflation: {inflation:+.1%} (ON vs OFF, total clips)")

    print(
        "\nNOTE: 'clips_declaring_2plus_shots' over ~15-20% suggests the model over-detects "
        "shot boundaries and the shots instruction needs tightening -- same over-fire failure "
        "mode as the #629 anchor-ratio probe (71% flag rate) and the grid-retry gate "
        "(10/12 false positives), both pulled after shipping. 'core_tier_floor_breaches' "
        "routine (not rare) means the budget math needs revisiting, not the splitter "
        "(clip_duration.py:149-156 treats core as a last resort, not a normal target)."
    )
    print(
        "\nSTILL MISSING from this report -- needs eyes on generated video output, not "
        "counters: time-padding drift on sub-5s beats snapped to 5s, and whether Case A "
        "(dragon head-raise) survives to videoPrompt while Case B (crown) stays unsplit. "
        "See issue #692's 'Time-padding drift' section."
    )


# #710 (epic #686): folds in #701's deferred deliverable. SHOTS_PROBE lines
# (story_adaptation_generation.py:_log_shots_probe) are already accumulating —
# both CLIP_SPLITTING_ENABLED and MULTI_SHOT_CLIPS_ENABLED are true in
# mithril-backend/.env for this cohort. Get lines with:
#   cd mithril-backend && docker compose logs worker | grep SHOTS_PROBE > shots_probe.log
_SHOTS_PROBE_RE = re.compile(
    r"SHOTS_PROBE raw_shots=(?P<raw>\d+) capped=(?P<capped>\d+) subjects=(?P<subjects>\[.*?\]) "
    r"differ_vector=(?P<differ>\[.*?\]) split_flag=(?P<split_flag>\w+) "
    r"multi_shot_flag=(?P<multi_flag>\w+) outcome=(?P<outcome>\w+)"
)


def _cmd_shots_log(args: argparse.Namespace) -> None:
    lines = Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()
    matches = [m for m in (_SHOTS_PROBE_RE.search(line) for line in lines) if m]

    if not matches:
        print(f"No SHOTS_PROBE lines matched in {args.log}.", file=sys.stderr)
        print(
            "Either the flags were never on for this log window, or the model never "
            "emitted `shots` -- the two are indistinguishable from this log alone.",
            file=sys.stderr,
        )
        sys.exit(1)

    raw_counts = Counter(int(m["raw"]) for m in matches)
    outcomes = Counter(m["outcome"] for m in matches)
    differ_any = sum(1 for m in matches if any(ast.literal_eval(m["differ"])))
    differ_none = len(matches) - differ_any

    print(f"SHOTS_PROBE lines matched: {len(matches)}")
    print()
    print("declared shot count distribution (raw_shots, before any cap):")
    for count in sorted(raw_counts):
        n = raw_counts[count]
        flag = "  <- validates/moves _MAX_SPLIT_SHOTS=5" if count > 5 else ""
        print(f"  {count}: {n} ({n / len(matches):.1%}){flag}")
    print()
    print("subject differ vs match (any consecutive pair differing, per any_subjects_differ):")
    print(f"  differ: {differ_any} ({differ_any / len(matches):.1%})")
    print(f"  match:  {differ_none} ({differ_none / len(matches):.1%})")
    print()
    print("routing outcome (split / multi_shot / single):")
    for outcome, n in outcomes.most_common():
        print(f"  {outcome}: {n} ({n / len(matches):.1%})")
    print(
        "\nNOTE: this is the declare rate among clips where the model emitted `shots` at "
        "all -- it says nothing about how many total clips exist in the cohort. Pair with "
        "`compare`'s total_clips to get the overall multi-subject rate."
    )


def _cmd_cost(args: argparse.Namespace) -> None:
    on_stats = _corpus_stats(Path(args.on_dir))
    off_stats = _corpus_stats(Path(args.off_dir))

    extra_split_clips = on_stats["split_clips"] - off_stats["split_clips"]
    image_cost = IMAGE_COST_TABLE.get(("image", "gemini"), 0.0)
    extra_image_cost = extra_split_clips * image_cost

    print(f"split_clips: OFF={off_stats['split_clips']} ON={on_stats['split_clips']}")
    print(f"extra split clips (ON vs OFF): {extra_split_clips}")
    print(f"  each is +1 independent image generation and +1 video generation")
    print()
    print(f"extra image-generation cost: {extra_split_clips} x ${image_cost:.3f} = ${extra_image_cost:.2f}")
    print(
        "\nVideo-generation cost is NOT estimated here -- Seedance pricing is per actual "
        "token usage (get_seedance_token_cost), not a flat duration rate, so it cannot be "
        "computed from exported docs alone. Pull actual per-job cost from the credits "
        "ledger for the cohort's video jobs instead of estimating it offline."
    )
    print(
        "\nThis is the #710 'cost' metric this measurement should use to set "
        "_MAX_SPLIT_SHOTS -- duration is explicitly not the goal (C.2), so extra "
        "generations are the real downside of raising the cap."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_worksheet = sub.add_parser("worksheet", help="Emit a hand-labeling CSV from exported docs.")
    p_worksheet.add_argument("--doc", nargs="+", required=True, help="Exported StoryAdaptationDocument JSON file(s).")
    p_worksheet.add_argument("--out", default="worksheet.csv")
    p_worksheet.set_defaults(func=_cmd_worksheet)

    p_score = sub.add_parser("score", help="Score a hand-labeled worksheet.")
    p_score.add_argument("--worksheet", required=True)
    p_score.set_defaults(func=_cmd_score)

    p_compare = sub.add_parser("compare", help="Compare split ON vs OFF corpora (secondary metrics).")
    p_compare.add_argument("--on-dir", required=True, help="Dir of exported docs with clip_splitting_enabled=True.")
    p_compare.add_argument("--off-dir", required=True, help="Dir of exported docs with clip_splitting_enabled=False.")
    p_compare.set_defaults(func=_cmd_compare)

    p_shots_log = sub.add_parser(
        "shots-log", help="#710/#701: parse worker SHOTS_PROBE lines for declare rate + shot-count distribution."
    )
    p_shots_log.add_argument("--log", required=True, help="File of grep'd SHOTS_PROBE log lines.")
    p_shots_log.set_defaults(func=_cmd_shots_log)

    p_cost = sub.add_parser("cost", help="#710: estimate extra-generation cost from split-clip inflation.")
    p_cost.add_argument("--on-dir", required=True, help="Dir of exported docs with clip_splitting_enabled=True.")
    p_cost.add_argument("--off-dir", required=True, help="Dir of exported docs with clip_splitting_enabled=False.")
    p_cost.set_defaults(func=_cmd_cost)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
