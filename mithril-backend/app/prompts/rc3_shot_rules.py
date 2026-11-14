"""RC3 one-framing rule for prompt 03 and the clip prompt (batch 1, intent rc3-shots-cut-inside-a-clip).

Every RC3 direction shot becomes one Seedance generation of 5, 8 or 10 seconds. Prompt 03 is
never told so: it says not to force a cut count and treats a shot as a responsibility
assignment, so a shot may describe two framings ("…close-up, then a close-up of her face") or a
montage. Seedance renders those as hard cuts inside the clip (about 9 cuts inside 7 of 16 clips
in the 2026-11-13 run), and one shot asks for subjects at different heights in one frame (the
door push drawn at the bottom of the door).

``RC3_ONE_FRAMING_RULES`` is Mithril's own block, appended to the direction system text after the
language block, like the place-ID block for 01 (the package files stay byte-identical). It is
written in Korean to match the package. ``ONE_CONTINUOUS_SHOT`` is appended to the clip prompt;
Pipeline A sends the same instruction ("one continuous shot", "Avoid: cuts").

``multi_framing_shots`` is a warn-only heuristic over a direction's ``composition`` and
``camera_movement`` text: it lists shots that still describe a cut or a second framing.

Pure: no I/O.
"""

from __future__ import annotations

import re
from typing import Any

_HEADER = "## 샷 하나 = 연속된 영상 하나"

_LINES = (
    "- 샷 하나는 5~10초 길이의 영상 한 번으로 그대로 생성된다. 샷 안에서는 카메라가 끊기지 않는다.",
    "- 샷 하나에는 프레이밍(샷 크기와 앵글)을 하나만 쓴다. '이후 ~로 전환', '~한 뒤 클로즈업', 몽타주, "
    "교차편집처럼 샷 안에서 화면이 바뀌는 연출은 쓰지 않는다. 그런 연출이 필요하면 샷을 나눈다.",
    "- 한 화면에 함께 보여야 하는 대상은 같은 프레이밍 안에 자연스럽게 들어오는 것만 고른다. 높이나 거리가 "
    "크게 다른 두 대상(예: 문손잡이를 미는 손과 바닥의 발)은 샷을 나누어 각각 보여준다.",
    "- 손이나 몸이 물건에 닿는 동작은 닿는 부위와 위치를 `composition`에 구체적으로 쓴다(예: 두 손바닥으로 "
    "문 가장자리, 손잡이 쪽을 민다).",
)

RC3_ONE_FRAMING_RULES: str = _HEADER + "\n" + "\n".join(_LINES)

# Appended to the clip prompt sent to Seedance.
ONE_CONTINUOUS_SHOT = "One continuous shot from a single camera: no cuts, no scene changes."

# Batch 7 (intent rc3-episodes-are-silent-between-lines; #973): who speaks, and every other
# mouth closed. Code constants appended to what Seedance receives, like ONE_CONTINUOUS_SHOT.
NOBODY_SPEAKS = "Nobody speaks in this shot; every mouth stays closed."

# V-04 (batch 1 run, batch 2 probe): the image model drew sound effects and captions into
# keyframes, and Seedance carried them into clips. Appended to what both models receive.
NO_LETTERING = (
    "No lettering anywhere in the picture: no captions, speech bubbles, sound-effect text, "
    "or stray letters."
)

# Intent rc3-keyframe-strays-from-the-plan: QA Q2's keyframes changed the flat's door from shot to
# shot (wood, grey, with and without glass) and SH012 drew a second door beside the sheet's one.
# Appended to a keyframe prompt that has a background reference.
KEEP_THE_PLACE = (
    "Draw the place exactly as in the background reference: the same doors, windows and furniture "
    "in the same colours and materials. Add no door, window or furniture the reference does not "
    "show; a part of the place it does not show uses the same materials and style."
)


def named_speak_prompt(prompt: str, spoken_text: str, speaker_name: str) -> str:
    """The line with its speaker named and every other mouth closed (replaces speak_prompt)."""
    return f"{prompt}; {speaker_name} speaks: {{{spoken_text}}}; everyone else keeps their mouth closed"

# Words that describe a cut or a second framing inside one shot (Korean and English).
_CUT_CUES = re.compile(
    r"(이후[^.。]{0,30}(전환|클로즈업|샷)|전환한다|컷으로|몽타주|교차\s*편집|"
    r"\bcut(s)? to\b|\bthen cut\b|\bmontage\b|→|->)",
    re.IGNORECASE,
)


def multi_framing_shots(direction: dict[str, Any] | None) -> list[str]:
    """Shot ids whose composition or camera text still describes a cut or a second framing."""
    found: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        text = " ".join(
            str(shot.get(field) or "") for field in ("composition", "camera_movement")
        )
        if _CUT_CUES.search(text):
            found.append(str(shot.get("shot_id")))
    return found
