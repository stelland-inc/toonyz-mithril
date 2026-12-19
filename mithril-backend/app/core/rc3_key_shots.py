"""The moments that must land, and the shots that carry them (audit 2026-12-19, G4 and G5). Pure logic.

Direction's reading names the beats that must land (``must_land``: the effect, what is withheld) and how tense each scene
is. ``weak`` measures, on a draft, whether such a beat got a shot of its own weight; the editor fixes what it finds.
``shot_intent`` is what the storyboard (05) is told about each shot.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import english_text as en
from app.core import rc3_step45_consistency as framing_words

KEY_WEAK = "KEY_WEAK"
FIELD = "shot_intent"

# Korean names of the sizes and angles of ``rc3_step45_consistency`` (the same scale), the longest first.
_SHOT = r"\s*(?:샷|숏|쇼트)"
_KO_SIZES: tuple[tuple[str, int], ...] = (
    (r"(?:익스트림|초)\s*(?:클로즈\s*업|근접)", 0),
    (r"미디엄\s*클로즈\s*업|(?:바스트|흉상)" + _SHOT, 2),
    (r"(?:익스트림\s*)?(?:와이드|설정)" + _SHOT + r"|익스트림\s*롱" + _SHOT, 6),
    (r"(?:미디엄\s*(?:롱|풀|와이드)|니|무릎)" + _SHOT, 4),
    (r"(?:풀|전신|롱)" + _SHOT, 5),
    (r"클로즈\s*업", 1),
    (r"(?:미디엄(?:\s*투)?|미드|웨이스트|허리)" + _SHOT, 3),
)
_KO_SIZE = re.compile("|".join(f"(?P<s{i}>{p})" for i, (p, _) in enumerate(_KO_SIZES)))
_KO_ANGLES: tuple[tuple[str, int], ...] = (
    (r"버드\s*아이|탑\s*(?:앵글|뷰|샷)|직부감", 2),
    (r"하이\s*앵글|부감", 1),
    (r"로[우]?\s*앵글|앙각", -1),
    (r"아이\s*레벨|눈높이", 0),
)
_KO_ANGLE = re.compile("|".join(f"(?P<a{i}>{p})" for i, (p, _) in enumerate(_KO_ANGLES)))
# "클로즈업이 아닌", "클로즈업 대신": a framing the shot does not use.
_KO_NOT_AFTER = re.compile(r"^\S{0,2}\s*(?:아니|아닌|않|대신|없이|피한|말고)")
_FACE = re.compile(r"얼굴|표정|눈물|눈빛|눈동자|눈시울|입술|미소|\b(?:face|faces|expression|eyes|tears?|gaze|smile)\b", re.IGNORECASE)
_WIDEST_FOR_FACE = framing_words.STAGING_SIZE_CLASS["MS"]


# English ways the shared readers miss: whose eye level it is, and how many people a size shows ("medium close-up two shot").
_EN_EYE_LEVEL = re.compile(r"\b(?:at|from)\s+(?:the\s+|an?\s+|her\s+|his\s+|their\s+)?(?:[\w'’-]+\s+){0,2}?eye[- ](?:level|height)\b", re.I)
_EN_HOW_MANY = re.compile(r"\b(?:two|three|group)[- ]shot\b", re.I)
_EN_WAIST = re.compile(r"\bwaist(?:[- ]up)?(?:[- ]shot)?\b(?=\s*(?:shot|framing|view|[.,;]|$))", re.I)


def _read(pattern: re.Pattern[str], table: tuple[tuple[str, int], ...], text: str) -> set[int]:
    return {table[int(m.lastgroup[1:])][1] for m in pattern.finditer(text)
            if m.lastgroup and not _KO_NOT_AFTER.match(text[m.end():m.end() + 10])}


def framing(shot: dict[str, Any]) -> tuple[int | None, int | None]:
    """``(size, angle)`` of a Direction shot from its composition, on the scales of ``rc3_step45_consistency``. None: not
    said, or said in two ways, so never compared."""
    text = shot.get("composition") if isinstance(shot.get("composition"), str) else ""
    if en.is_english(text):
        text = _EN_WAIST.sub("medium shot", _EN_HOW_MANY.sub("shot", text))
        sizes = {size for size, _ in framing_words._sizes(text)}
        angles = {angle for angle, _ in framing_words._angles(text)[0]} | ({0} if _EN_EYE_LEVEL.search(text) else set())
        return (next(iter(sizes)) if len(sizes) == 1 else None), (next(iter(angles)) if len(angles) == 1 else None)
    sizes = {size for size, _ in framing_words._sizes(text)} | _read(_KO_SIZE, _KO_SIZES, text)
    angles = {angle for angle, _ in framing_words._angles(text)[0]} | _read(_KO_ANGLE, _KO_ANGLES, text)
    return (next(iter(sizes)) if len(sizes) == 1 else None), (next(iter(angles)) if len(angles) == 1 else None)


def _must_land(reading: Any) -> dict[str, dict[str, Any]]:
    """Each beat that must land, once."""
    out: dict[str, dict[str, Any]] = {}
    for item in (reading.get("must_land") if isinstance(reading, dict) else None) or []:
        if isinstance(item, dict) and item.get("beat_id"):
            out.setdefault(item["beat_id"], item)
    return out


def weak(direction: dict[str, Any], reading: dict[str, Any] | None, english: bool = False) -> list[dict[str, Any]]:
    """A beat that must land in a shot framed exactly like the one before it in its scene, or too wide for the face it
    is about. One fact per shot; a framing the text does not say is never a finding."""
    key = _must_land(reading)
    facts: list[dict[str, Any]] = []
    before: dict[str, Any] | None = None
    for shot in direction.get("shots") or []:
        beats = [b for b in shot.get("primary_beat_ids") or [] if b in key]
        previous, before = before, shot
        if not beats:
            continue
        size, angle = framing(shot)
        if size is None:
            continue
        why = []
        if previous is not None and previous.get("scene_id") == shot.get("scene_id") and framing(previous) == (size, angle):
            why.append("It has the same size and angle as the shot right before it, so it is not stressed. Use another size or angle." if english else
                       "바로 앞 샷과 크기와 각도가 같아 강조되지 않는다. 앞 샷과 다른 크기나 각도를 쓴다.")
        if size > _WIDEST_FOR_FACE and any(_FACE.search(f"{key[b].get('effect')} {key[b].get('one_take')}") for b in beats):
            why.append("A face has to tell this moment, and the picture is too wide to read a face. Use a medium shot or closer." if english else
                       "얼굴이 전해야 하는 순간인데 얼굴을 읽기에는 화면이 너무 넓다. 미디엄 샷이나 더 가까운 크기를 쓴다.")
        if why:
            facts.append({"shot_id": shot["shot_id"], "code": KEY_WEAK,
                          "detail": (f"The shot of {', '.join(beats)}, which must land, is weak. " if english else
                                     f"반드시 꽂혀야 하는 {', '.join(beats)}의 샷이 약하다. ") + " ".join(why)})
    return facts


def shot_intent(direction_doc: dict[str, Any] | None) -> list[dict[str, Any]]:
    """One line per shot for 05: whether a moment that must land is in it and its effect, the scene's tension, why its
    camera was chosen, and what it must not show yet (``withhold`` is what is left out just before the moment, so it
    belongs to the shot before). Empty when the direction has no reading (nothing is sent then)."""
    doc = direction_doc or {}
    reading = doc.get("reading") if isinstance(doc.get("reading"), dict) else {}
    key = _must_land(reading)
    if not key:
        return []
    tension = {s.get("scene_id"): s.get("tension") for s in reading.get("scenes") or [] if isinstance(s, dict)}
    reasons = {s.get("shot_id"): (s.get("take") or {}).get("reason") for s in reading.get("shots") or []
               if isinstance(s, dict) and isinstance(s.get("take"), dict)}
    out: list[dict[str, Any]] = []
    for shot in (doc.get("direction") or {}).get("shots") or []:
        moments = [key[b] for b in shot.get("primary_beat_ids") or [] if b in key]
        line: dict[str, Any] = {"shot_id": shot.get("shot_id"), "key": bool(moments)}
        if effect := _said(moments, "effect"):
            line["effect"] = effect
        if tension.get(shot.get("scene_id")) is not None:
            line["tension"] = tension[shot.get("scene_id")]
        if reasons.get(shot.get("shot_id")):
            line["camera_reason"] = reasons[shot.get("shot_id")]
        if out and (held := _said(moments, "withhold")):
            out[-1]["hold_back"] = held
        out.append(line)
    return out


def _said(moments: list[dict[str, Any]], field: str) -> str:
    return " / ".join(m[field].strip() for m in moments if isinstance(m.get(field), str) and m[field].strip())
