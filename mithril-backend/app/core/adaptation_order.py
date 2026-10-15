"""Opening-hook check over Story Adaptation scenes (issue #943, epic #941).

Pure functions/dataclasses, no I/O, no LLM calls, no credits. The animation prompt asks
for the hook to be ONE clip at the start, after which the story runs in source order
through to the end, reaching the hooked moment again. Two things are measured:

- `hook_clip_count`: clips in scene 1 when the hook was moved. Expected 1.
- `hook_payoff`: does a later scene's located `sourceExcerpt` reach the hook's source
  position again? On sandbox the ending-hook was never reached in 63% of jobs.

Same placement rules as the coverage check (`story_adaptation_coverage`): scenes are
placed by their quoted excerpt, an unlocated scene is skipped (never evidence of a miss),
and an ambiguous quote is not placed. A moved hook means scene 1 sits later in the source
than scene 2 by more than `tolerance` of the source.

Warn-only (#684): the caller stores the report and never retries or blocks on it.
"""

import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core import story_adaptation_coverage as coverage

# Backward steps smaller than this share of the source are matcher noise (merge scenes
# quoting overlapping sentences), not a moved hook.
DEFAULT_TOLERANCE = 0.02
# Below this many located scenes after scene 1 there is no order to read a payoff from.
MIN_LOCATED_REST = 1
EXPECTED_HOOK_CLIPS = 1


@dataclass
class HookReport:
    hook_moved: bool = False
    hook_clip_count: int | None = None  # clips in scene 1; only set when the hook moved
    hook_ratio: float | None = None  # where scene 1 sits in the source, 0..1
    hook_payoff: bool | None = None  # None = not measurable (no moved hook / unlocated)

    @property
    def one_clip(self) -> bool | None:
        return None if self.hook_clip_count is None else self.hook_clip_count == EXPECTED_HOOK_CLIPS

    def to_dict(self) -> dict[str, Any]:
        return {
            "hookMoved": self.hook_moved,
            "hookClipCount": self.hook_clip_count,
            "hookRatio": self.hook_ratio,
            "hookPayoff": self.hook_payoff,
        }


def evaluate_hook(source_text: str, scenes: list[dict], tolerance: float = DEFAULT_TOLERANCE) -> HookReport:
    source = unicodedata.normalize("NFKC", source_text or "")
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    report = HookReport()
    if len(scenes) < 2 or not source:
        return report

    norm_src, src_index = coverage._normalize(source)
    spans: list[tuple[int, int] | None] = []
    for scene in scenes:
        excerpt = unicodedata.normalize("NFKC", coverage._scene_excerpt(scene))
        located = coverage._locate_excerpt(norm_src, src_index, excerpt) if excerpt and norm_src else []
        spans.append((min(s for s, _ in located), max(e for _, e in located)) if located else None)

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
    return report
