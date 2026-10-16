"""Opening-hook and source-order checks over Story Adaptation scenes (#943/#944, epic #941).

Pure functions/dataclasses, no I/O, no LLM calls, no credits. The animation prompt asks
for the hook to be ONE clip at the start, after which the story runs in source order
through to the end, reaching the hooked moment again. Two things are measured:

- `hook_clip_count`: clips in scene 1 when the hook was moved. Expected 1.
- `opening_hook_count` / `opening_hook_first` / `opening_hook_misplaced` (#948): label-only,
  client rule max 1 `opening_hook` per part, and it is scene 1.
- `hook_callback` (#950): client rule "a hook scene can come back, but only as a callback that
  adds new information or meaning". Does a later clip hold a callback to the hook clip with a
  non-empty `change`? Measured only when the hook moved.
- `hook_payoff`: does a later scene's located `sourceExcerpt` reach the hook's source
  position again? On sandbox the ending-hook was never reached in 63% of jobs.

Same placement rules as the coverage check (`story_adaptation_coverage`): scenes are
placed by their quoted excerpt, an unlocated scene is skipped (never evidence of a miss),
and an ambiguous quote is not placed. A moved hook means scene 1 sits later in the source
than scene 2 by more than `tolerance` of the source.

`evaluate_order` (#944) reads the scenes AFTER the hook: the longest run already in source
order is the story; every located scene outside it is "displaced". Hook (#943) and order
(#944) are separate checks so a hook is never reported as a displaced scene. Scenes the
viewer is told are not "now" (`has_time_marker`: past, dream, future, imagined; #947) may
jump back, so they are left out of the run and never displaced.

Warn-only (#684): the caller stores the reports. The one exception is the optional order
retry (`STORY_ADAPTATION_ORDER_RETRY_ENABLED`, #944), which regenerates once.
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.core import story_adaptation_coverage as coverage

# Backward steps smaller than this share of the source are matcher noise (merge scenes
# quoting overlapping sentences), not a moved hook.
DEFAULT_TOLERANCE = 0.02
# Below this many located scenes after scene 1 there is no order to read a payoff from.
MIN_LOCATED_REST = 1
# The audit reads order from >= 2 located scenes after the hook (one pair can always invert).
MIN_LOCATED_ORDER = 2
EXPECTED_HOOK_CLIPS = 1
MAX_OPENING_HOOKS = 1  # client rule [2].4 (#948)


def has_time_marker(scene: dict) -> bool:
    """True when the scene carries the #942 structured marker (`timeFrame` other than
    present, or a `timeLabel`). The stage 35 and Storyboard tab badges show these to the PD,
    so a marked jump back is told to the viewer, not hidden. Mirrored by `hasTimeMarker` in
    the frontend `sourceOrder.ts`."""
    frame = scene.get("timeFrame")
    return bool((frame and frame != "present") or str(scene.get("timeLabel") or "").strip())


def callback_scene_indexes(scenes: list[dict]) -> set[int]:
    """Indexes of scenes the order check treats as marked callbacks (#949): at least one clip
    has a `callback` to a strictly earlier scene other than scene 1. A bookend back to the
    opening hook does not count: it lands where the story reaches the hook again (the #943
    payoff check), so it needs no exemption and stays checked. Forward and self callbacks do
    not count either. Reads the stored `targetSceneUid`, or before `resolve_clip_callbacks`
    runs (the order retry evaluates then) the raw `scenePosition` / `clipPosition`, counted
    only when that clip exists, as `resolve_clip_callbacks` would keep it. Mirrored by
    `callbackSceneUids` in the frontend `sourceOrder.ts`."""
    index_by_uid = {s["sceneUid"]: i for i, s in enumerate(scenes) if isinstance(s, dict) and s.get("sceneUid")}
    marked: set[int] = set()
    for i, scene in enumerate(scenes):
        clips = scene.get("clips") if isinstance(scene, dict) else None
        for clip in clips if isinstance(clips, list) else []:
            cb = clip.get("callback") if isinstance(clip, dict) else None
            if not isinstance(cb, dict):
                continue
            target = index_by_uid.get(cb.get("targetSceneUid"))
            if target is None:
                target = _raw_callback_scene(scenes, cb)
            if target is not None and 1 <= target < i:
                marked.add(i)
                break
    return marked


def _raw_callback_scene(scenes: list[dict], cb: dict) -> int | None:
    """Target scene of an unresolved callback, or None when its clip does not exist."""
    s, c = cb.get("scenePosition"), cb.get("clipPosition")
    if type(s) is not int or type(c) is not int or not 0 <= s < len(scenes) or c < 0:
        return None
    clips = scenes[s].get("clips") if isinstance(scenes[s], dict) else None
    return s if isinstance(clips, list) and c < len(clips) else None


def opening_hook_indexes(scenes: list[dict]) -> list[int]:
    """Indexes of scenes labelled `opening_hook` (#948). Shared with the order audit; same
    reading as the frontend `hookLabels.findHookWarnings`."""
    return [i for i, s in enumerate(scenes) if isinstance(s, dict) and s.get("hookType") == "opening_hook"]


def hook_callback_adds_meaning(scenes: list[dict]) -> bool:
    """#950: a clip in a later scene has a callback to scene 1 (the hook) whose `change` is
    non-empty. A bare `repeat` is an exact repeat and does not count; `echo` / `mirror` count
    only with a `change` too. Reads the stored `targetSceneUid`, or before
    `resolve_clip_callbacks` runs (`_check_hook` evaluates then) the raw `scenePosition` /
    `clipPosition`, counted only when that clip exists, as `resolve_clip_callbacks` would keep
    it; otherwise the stored check would pass a callback the saved scenes no longer have."""
    hook_uid = scenes[0].get("sceneUid") if scenes else None
    for scene in scenes[1:]:
        clips = scene.get("clips")
        for clip in clips if isinstance(clips, list) else []:
            cb = clip.get("callback") if isinstance(clip, dict) else None
            if not isinstance(cb, dict) or not str(cb.get("change") or "").strip():
                continue
            if (hook_uid and cb.get("targetSceneUid") == hook_uid) or _raw_callback_scene(scenes, cb) == 0:
                return True
    return False


@dataclass
class HookReport:
    hook_moved: bool = False
    hook_clip_count: int | None = None  # clips in scene 1; only set when the hook moved
    hook_ratio: float | None = None  # where scene 1 sits in the source, 0..1
    hook_payoff: bool | None = None  # None = not measurable (no moved hook / unlocated)
    hook_callback: bool | None = None  # None = no moved hook; else a later clip calls back to the hook with a `change` (#950)
    opening_hook_count: int = 0  # scenes labelled `opening_hook` (#948); client rule: max 1 per part
    opening_hook_first: bool | None = None  # None = no opening_hook scene; else it is scene 1
    opening_hook_misplaced: int = 0  # opening_hook scenes other than scene 1 (frontend `misplaced`)

    @property
    def one_clip(self) -> bool | None:
        return None if self.hook_clip_count is None else self.hook_clip_count == EXPECTED_HOOK_CLIPS

    @property
    def single_opening_hook(self) -> bool:
        return self.opening_hook_count <= MAX_OPENING_HOOKS

    def to_dict(self) -> dict[str, Any]:
        return {
            "hookMoved": self.hook_moved,
            "hookClipCount": self.hook_clip_count,
            "hookRatio": self.hook_ratio,
            "hookPayoff": self.hook_payoff,
            "hookCallback": self.hook_callback,
            "openingHookCount": self.opening_hook_count,
            "openingHookFirst": self.opening_hook_first,
            "openingHookMisplaced": self.opening_hook_misplaced,
        }


def _scene_spans(source: str, scenes: list[dict]) -> list[tuple[int, int] | None]:
    """Source span per scene via its quoted excerpt; None = unlocated or ambiguous.
    `source` must already be NFKC-normalized."""
    norm_src, src_index = coverage.normalize_with_index(source)
    spans: list[tuple[int, int] | None] = []
    for scene in scenes:
        excerpt = unicodedata.normalize("NFKC", coverage.scene_excerpt(scene))
        located = coverage.locate_excerpt(norm_src, src_index, excerpt) if excerpt and norm_src else []
        spans.append((min(s for s, _ in located), max(e for _, e in located)) if located else None)
    return spans


def evaluate_hook(source_text: str, scenes: list[dict], tolerance: float = DEFAULT_TOLERANCE) -> HookReport:
    source = unicodedata.normalize("NFKC", source_text or "")
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    report = HookReport()
    # Label-only check (#948): needs no source positions, so it runs before the span guards.
    hook_indexes = opening_hook_indexes(scenes)
    report.opening_hook_count = len(hook_indexes)
    report.opening_hook_misplaced = sum(1 for i in hook_indexes if i != 0)
    if hook_indexes:
        report.opening_hook_first = hook_indexes[0] == 0
    if len(scenes) < 2 or not source:
        return report

    spans = _scene_spans(source, scenes)

    hook = spans[0]
    rest = [sp for sp in spans[1:] if sp is not None]
    if hook is None or len(rest) < MIN_LOCATED_REST:
        return report

    tol = int(len(source) * tolerance)
    report.hook_ratio = hook[0] / len(source)
    if hook[0] <= rest[0][0] + tol:
        return report
    report.hook_moved = True
    clips = scenes[0].get("clips")
    report.hook_clip_count = len(clips) if isinstance(clips, list) else 0
    report.hook_payoff = max(end for _, end in rest) >= hook[0] - tol
    report.hook_callback = hook_callback_adds_meaning(scenes)
    return report


# A whole-excerpt match shorter than this (normalized chars) can land in another part by chance.
MIN_OUT_OF_PART_CHARS = coverage.MIN_SENTENCE_CHARS


def locate_out_of_part(
    scenes: list[dict], unlocated: Iterable[int], other_parts: dict[int, str]
) -> dict[int, dict[str, Any]]:
    """#951, client rule [2].2: of the scenes at `unlocated` (excerpt not found in their own
    part), those whose excerpt is found in another part. Returns {scene index: {"partIndex",
    "sourceStartRatio"}} for those scenes only.

    Exact whole-excerpt match only, and only when the excerpt occurs exactly once across all
    the other parts: a quote in two parts, or twice in one, is not reported. The coverage
    matcher's sentence and fuzzy steps are tuned for the own part, where the quote is expected;
    here most unlocated excerpts are paraphrases, and one shared line (a repeated catchphrase,
    an episode-opening recap) would flag the wrong scene. Paraphrased or invented excerpts
    match nowhere and stay plain "unlocated"."""
    pending = []
    for i in unlocated:
        excerpt = unicodedata.normalize("NFKC", coverage.scene_excerpt(scenes[i]))
        if len(coverage.normalize_with_index(excerpt)[0]) >= MIN_OUT_OF_PART_CHARS:
            pending.append((i, excerpt))
    if not pending or not other_parts:
        return {}
    hits: dict[int, list[tuple[int, float]]] = {i: [] for i, _ in pending}
    for part_index in sorted(other_parts):
        text = unicodedata.normalize("NFKC", other_parts[part_index] or "")
        norm_src, src_index = coverage.normalize_with_index(text)
        if not norm_src:
            continue
        for i, excerpt in pending:
            for start, _ in coverage.find_exact_occurrences(norm_src, src_index, excerpt):
                hits[i].append((part_index, start / len(text)))
    return {
        i: {"partIndex": found[0][0], "sourceStartRatio": found[0][1]}
        for i, found in hits.items() if len(found) == 1
    }


@dataclass
class OrderReport:
    # Per scene, in input order: {"sceneUid", "sourceStartRatio"} plus "outOfPart" (#951) when
    # the excerpt is found in another part; ratio None = unlocated.
    scenes: list[dict[str, Any]] = field(default_factory=list)
    out_of_part_scene_uids: list[str] = field(default_factory=list)  # #951
    displaced_indexes: list[int] = field(default_factory=list)  # indexes into the input scenes
    displaced_scene_uids: list[str] = field(default_factory=list)
    marked_scene_uids: list[str] = field(default_factory=list)  # scenes 2..N skipped as time-marked (#947)
    inversions: int = 0
    backward_jumps: list[dict[str, Any]] = field(default_factory=list)
    measurable: bool = False

    @property
    def has_located_scene(self) -> bool:
        """Some scene has a position. The handler persists the report on this, not on
        `measurable`: an unmeasurable part still keeps its positions and marked scenes, so the UI
        can re-flag a scene whose marker the PD removes (#947)."""
        return any(s.get("sourceStartRatio") is not None for s in self.scenes)

    @property
    def worth_persisting(self) -> bool:
        """Located positions, or scenes pulled from another part (#951): an all-foreign part
        has no located scene but still needs its flags kept."""
        return self.has_located_scene or bool(self.out_of_part_scene_uids)

    @property
    def unlocated_indexes(self) -> list[int]:
        return [i for i, s in enumerate(self.scenes) if s.get("sourceStartRatio") is None]

    def add_out_of_part(self, scenes: list[dict], other_parts: dict[int, str]) -> None:
        """#951: trace this report's unlocated scenes to other parts. Separate from
        `evaluate_order` so the caller loads the split only when some scene is unlocated."""
        scenes = [s for s in (scenes or []) if isinstance(s, dict)]
        for i, hit in sorted(locate_out_of_part(scenes, self.unlocated_indexes, other_parts).items()):
            self.scenes[i]["outOfPart"] = hit
            if uid := scenes[i].get("sceneUid"):
                self.out_of_part_scene_uids.append(uid)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenes": self.scenes,
            "outOfPartSceneUids": self.out_of_part_scene_uids,
            "displacedSceneUids": self.displaced_scene_uids,
            "markedSceneUids": self.marked_scene_uids,
            "inversions": self.inversions,
            "backwardJumps": self.backward_jumps,
        }


def longest_ordered_run(positions: list[int], tol: int) -> list[int]:
    """Indexes (into `positions`) of the longest subsequence that is non-decreasing up to
    `tol` chars. O(n^2); n is a scene count."""
    n = len(positions)
    if not n:
        return []
    best = [1] * n
    parent = [-1] * n
    for j in range(n):
        for i in range(j):
            if positions[i] <= positions[j] + tol and best[i] + 1 > best[j]:
                best[j], parent[j] = best[i] + 1, i
    j = max(range(n), key=lambda k: (best[k], -k))
    run = []
    while j >= 0:
        run.append(j)
        j = parent[j]
    return run[::-1]


def count_inversions(positions: list[int], tol: int) -> int:
    return sum(
        1
        for a in range(len(positions))
        for b in range(a + 1, len(positions))
        if positions[a] > positions[b] + tol
    )


def evaluate_order(
    source_text: str,
    scenes: list[dict],
    tolerance: float = DEFAULT_TOLERANCE,
    other_parts: dict[int, str] | None = None,
) -> OrderReport:
    """Scenes 2..N against the source order; scene 1 is the allowed hook. Unlocated scenes
    are listed with a null ratio and never counted. Time-marked (#947) and callback (#949)
    scenes keep their ratio but sit outside the run and are never displaced. Needs MIN_LOCATED_ORDER located
    unmarked scenes after the hook, else `measurable` is False and nothing is flagged.
    `other_parts` ({part index: text}, #951) lets an unlocated scene be traced to another part;
    None skips that check."""
    source = unicodedata.normalize("NFKC", source_text or "")
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    report = OrderReport()
    if not scenes or not source:
        return report

    spans = _scene_spans(source, scenes)
    total = len(source)
    report.scenes = [
        {"sceneUid": scene.get("sceneUid"), "sourceStartRatio": None if sp is None else sp[0] / total}
        for scene, sp in zip(scenes, spans)
    ]
    if other_parts:
        report.add_out_of_part(scenes, other_parts)
    callbacks = callback_scene_indexes(scenes)
    marked = {i for i, scene in enumerate(scenes) if i > 0 and (has_time_marker(scene) or i in callbacks)}
    report.marked_scene_uids = [uid for i in sorted(marked) if (uid := scenes[i].get("sceneUid"))]
    rest = [(i, sp) for i, sp in enumerate(spans) if i > 0 and sp is not None and i not in marked]
    if len(rest) < MIN_LOCATED_ORDER:
        return report
    report.measurable = True

    tol = int(total * tolerance)
    positions = [sp[0] for _, sp in rest]
    in_run = set(longest_ordered_run(positions, tol))
    report.displaced_indexes = [rest[k][0] for k in range(len(rest)) if k not in in_run]
    report.displaced_scene_uids = [
        uid for i in report.displaced_indexes if (uid := scenes[i].get("sceneUid"))
    ]
    report.inversions = count_inversions(positions, tol)
    for (ia, a), (ib, b) in zip(rest, rest[1:]):
        if a[0] > b[0] + tol:
            report.backward_jumps.append({
                "fromIndex": ia, "toIndex": ib, "fromSceneUid": scenes[ia].get("sceneUid"),
                "toSceneUid": scenes[ib].get("sceneUid"), "dropRatio": (a[0] - b[0]) / total,
            })
    return report


# A coverage gap this close to either end of a part is its opening or ending not adapted.
# Same value as the frontend `partSeams.ts` EDGE_RATIO.
SEAM_EDGE_RATIO = 0.02


def seam_problems(parts: dict[int, dict]) -> list[dict[str, Any]]:
    """#952, client rule [2].3: problems at the seam between each pair of consecutive parts.

    `parts` is {part index: {"coverage": CoverageReport.to_dict() | None, "out_of_part": [part
    index each foreign-quoting scene points at]}}. A skip is part N's tail gap plus part N+1's
    head gap; an overlap is a scene in either part quoting the other (#951). Only seams with a
    skip or overlap are returned, as {"from", "to", "skipped_tail", "skipped_head", "overlap",
    "unverified"}. Reads stored reports only, no matching. Mirrors the frontend `buildPartSeams`."""
    def share(report: dict | None, tail: bool) -> float:
        for gap in (report or {}).get("gaps") or []:
            if tail and gap["endRatio"] >= 1 - SEAM_EDGE_RATIO:
                return max(0.0, 1 - gap["startRatio"])
            if not tail and gap["startRatio"] <= SEAM_EDGE_RATIO:
                return max(0.0, gap["endRatio"])
        return 0.0

    def verified(part: dict) -> bool:
        report = part.get("coverage")
        return bool(report) and report.get("status") != "unverified"

    found: list[dict[str, Any]] = []
    for a in sorted(parts):
        b = a + 1
        if b not in parts:
            continue
        tail, head = share(parts[a].get("coverage"), True), share(parts[b].get("coverage"), False)
        overlap = (sum(1 for x in parts[a].get("out_of_part") or [] if x == b)
                   + sum(1 for x in parts[b].get("out_of_part") or [] if x == a))
        if tail > 0 or head > 0 or overlap > 0:
            found.append({"from": a, "to": b, "skipped_tail": tail, "skipped_head": head,
                          "overlap": overlap, "unverified": not (verified(parts[a]) and verified(parts[b]))})
    return found
