"""Structural-reference lint over Story Adaptation clip `action` (#927, epic #925).

Pure functions/dataclasses, no I/O, no LLM calls, no credits.

`action` must describe what is visible in one clip. The storyboard renders one clip at a
time (`storyboard_generation.py`), so a pointer at another part of the video ("draws the
dagger from the opening hook", "클립 3이 반복된다", "첫 장면의 수술 자국") refers to
nothing that stage can see. Since #926 the bookend intent belongs in the clip's structured
`callback`; this lint measures how often it still leaks into `action`.

Only `action` is linted. `callback.change` is where cross-clip wording now belongs.

Patterns are deliberately narrow — every bare word that looked tempting has an on-screen
reading that would false-positive:
- "opening" alone: "charges through the opening" (a gap in a wall).
- "훅" alone: "바람이 훅 불어온다" (onomatopoeia, "suddenly").
- "first shot" alone: "fires the first shot".
- "회상" / "flashback": describes how the shot looks, not a link to another clip.

Strictly warn-only (same rule as #684): the caller logs and persists the report, never
retries or blocks on it.
"""

import re
from dataclasses import dataclass, field

MAX_SAMPLES = 5
SAMPLE_ACTION_CHARS = 160

STRUCTURAL_REFERENCE = re.compile(
    "|".join(
        [
            # English
            r"\bopening (?:hook|scene|shot|clip|moment|image|sequence)s?\b",
            r"\b(?:the )?hook (?:scene|shot|clip)s?\b",
            r"\bbookend(?:s|ed|ing)?\b",
            r"\bcallbacks? to\b",
            r"\becho(?:es|ed|ing)? (?:of )?the opening\b",
            r"\b(?:scene|clip) \d+\b",
            r"\b(?:earlier|previous|prior|preceding) (?:scene|clip|shot)s?\b",
            r"\bthe (?:first|last|final) (?:scene|clip)\b",
            r"\bsame (?:shot|composition|framing) as\b",
            # Korean
            r"오프닝",
            r"도입부",
            r"훅 ?(?:장면|씬|클립|샷)",
            r"(?:앞선|이전|앞의) ?(?:씬|장면|클립|샷)",
            r"(?:씬|장면|클립|샷) ?\d+",
            r"첫 ?(?:장면|씬|클립|샷)",
            r"(?:처음|마지막) (?:장면|씬|클립)",
            r"수미상관",
        ]
    ),
    re.IGNORECASE,
)


@dataclass
class ActionLintSample:
    scene_index: int
    clip_index: int
    match: str
    action: str

    def to_dict(self) -> dict:
        return {
            "sceneIndex": self.scene_index,
            "clipIndex": self.clip_index,
            "match": self.match,
            "action": self.action,
        }


@dataclass
class ActionLintReport:
    flagged_count: int = 0
    clip_count: int = 0
    samples: list[ActionLintSample] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "flaggedCount": self.flagged_count,
            "clipCount": self.clip_count,
            "samples": [s.to_dict() for s in self.samples],
        }


def find_structural_reference(action: object) -> str | None:
    """Return the first structural-reference phrase in `action`, or None."""
    if not isinstance(action, str) or not action:
        return None
    m = STRUCTURAL_REFERENCE.search(action)
    return m.group(0) if m else None


def lint_structural_references(scenes: object) -> ActionLintReport:
    """Count clips whose `action` points at another part of the video.

    `sceneIndex` / `clipIndex` in samples are positions in `scenes` (output order, per
    scene), not the clip's own globally renumbered `clipIndex`. Clips with an empty or
    missing `action` count toward `clipCount` but can never flag.
    """
    report = ActionLintReport()
    if not isinstance(scenes, list):
        return report
    for scene_pos, scene in enumerate(scenes):
        if not isinstance(scene, dict) or not isinstance(scene.get("clips"), list):
            continue
        for clip_pos, clip in enumerate(scene["clips"]):
            if not isinstance(clip, dict):
                continue
            report.clip_count += 1
            action = clip.get("action")
            match = find_structural_reference(action)
            if match is None:
                continue
            report.flagged_count += 1
            if len(report.samples) < MAX_SAMPLES:
                report.samples.append(
                    ActionLintSample(scene_pos, clip_pos, match, action[:SAMPLE_ACTION_CHARS])
                )
    return report
