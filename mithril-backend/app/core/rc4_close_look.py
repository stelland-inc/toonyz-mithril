"""What is asked about the small spots of a drawn picture, and how it is put right (Step 6 story audit, 2026-12-19;
``rc4_close_look_enabled``). ``app/workers/handlers/rc4_close_look.py`` makes the calls. Read from any picture: no story, no
thing and no person is named here. Pure: no I/O."""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step4_words, rc4_clip_story
from app.prompts.rc4_close_look import FIND_SCHEMA, LOOK_SCHEMA, MOST_SPOTS

VERSION = "rc4.close_look.v1"
KIND = "close_look"
MENDS = 2  # a hand made whole by the first may still be the other hand: seen in a paid test, put right by the second
HANDS = ("HANDS: a hand that shows is a whole natural hand, a thumb and four fingers of natural length, slim, each with its joints. "
         "Where it grips or holds something, its fingers go round it: those on the side that faces the camera lie flat on it and end "
         "in a tip with its nail; a thumb or finger on the far side is hidden behind it. No finger is a stump, a loop, fused, doubled or missing.")
NAMED = "a hand these approved words name is that very hand, left or right, of that person: “{words}”"
NAMED_LATER = "this comes later in the shot; where the picture already shows it, it is with the hand these approved words name: “{words}”"
EDGE = ("the free edge of {door} runs straight and unbroken down to its bottom corner, the corner itself shows whole, and what stops {door} "
        "stands wholly beside that edge, in the gap, with no part of it over the door, and touches that edge: no room is left between them")
_AS = {
    "hand": "Draw this hand anew as a whole natural hand in the same place doing the same thing: a thumb and four slim fingers of natural length, "
            "each with its joints; where it grips something, the fingers go round it and lie flat on the near side, each ending in a tip with its nail.",
    # Told how a left hand differs from a right one, the image model put the hand on the wrong side of the door (paid test).
    "side": "Only the fingers change. The sleeve, the wrist, the place of the hand and the side of the thing it comes from stay as they are. Where "
            "it grips something, its thumb is behind that thing and is NOT drawn: exactly four fingers show, side by side, going round "
            "the edge and lying flat on the near side, each ending in a tip with its nail.",
    "meet": "Draw both things whole, side by side: they only touch, each keeps its whole outline, and nothing of one is cut away, bent or covered "
            "where the other is.",
    "told": "Draw it as the approved words say.",
}
_HAND = re.compile(r"(?:왼|오른)\s*(?:손|팔)|\b(?:left|right)[- ](?:hand|arm|fist|palm|wrist|thumb)", re.I)
MARGIN, LEAST = 0.5, 0.16  # how much is seen around a spot, and the smallest part of the picture that is cut out


def stopped(doors: list[str], blocked: bool) -> list[str]:
    """What must be so of a door somebody stops (``doors``: the clip's door lines; ``blocked``: somebody stops one in this shot)."""
    if not blocked:
        return []
    return ["; ".join(x for x in (EDGE.format(door=rc4_clip_story._the(line.split(":")[0])), rc4_clip_story.slants(line)) if x)
            for line in doors if rc4_clip_story.NEVER_SHUT in line]


def hands_named(direction_doc: dict[str, Any] | None, shot_id: str, last: bool = False) -> list[str]:
    """Which hand, where the approved words say it: of the picture a shot opens on, or (``last``) of the one it ends on."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    acting = [a.get("instruction") for a in shot.get("acting") or [] if isinstance(a, dict)]

    def sentences(texts: list[Any]) -> list[str]:
        return list(dict.fromkeys(s.strip() for t in texts for s in re.split(r"(?<=[.!?。])\s+", rc4_clip_story._clean(t)) if _HAND.search(s)))

    if last:
        return [NAMED.format(words=s) for s in sentences([shot.get("exit_state"), *acting[-1:]])]
    now = sentences([shot.get("entry_state"), *acting[:1]])
    later = [s for s in sentences([*acting[1:], shot.get("exit_state")]) if s not in now]
    return [*(NAMED.format(words=s) for s in now), *(NAMED_LATER.format(words=s) for s in later[:3])]


def errors(reply: Any, schema: dict[str, Any]) -> list[str]:
    from jsonschema import Draft202012Validator  # noqa: PLC0415

    return ["SCHEMA:" + str(e.json_path) for e in Draft202012Validator(schema).iter_errors(reply)]


def find_errors(reply: Any) -> list[str]:
    return errors(reply, FIND_SCHEMA)


def look_errors(reply: Any, count: int) -> list[str]:
    found = errors(reply, LOOK_SCHEMA)
    if not found and {p["part"] for p in reply["parts"]} != set(range(1, count + 1)):
        found.append("PARTS:every part once")
    return found


def areas(spots: list[dict[str, Any]], width: int, height: int) -> list[dict[str, Any]]:
    """``[{kind, what, crop}]`` in pixels: each spot with room around it, never a sliver, a spot inside another one once."""
    out: list[dict[str, Any]] = []
    for s in spots[:MOST_SPOTS]:
        y0, x0, y1, x1 = s["box"]
        if y1 <= y0 or x1 <= x0:
            continue
        cx, cy = (x0 + x1) / 2000 * width, (y0 + y1) / 2000 * height
        side = max((x1 - x0) / 1000 * width, (y1 - y0) / 1000 * height) * (1 + MARGIN)
        side = min(max(side, LEAST * width), height)
        left, top = min(max(cx - side / 2, 0), width - side), min(max(cy - side / 2, 0), height - side)
        crop = tuple(round(v) for v in (left, top, left + side, top + side))
        if not any(_share(crop, o["crop"]) > 0.6 for o in out):
            out.append({"kind": s["kind"], "what": str(s["what"])[:160], "crop": crop})
    return out


def _share(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0) / max(min((x[2] - x[0]) * (x[3] - x[1]) for x in (a, b)), 1)


def grid(width: int, height: int) -> list[dict[str, Any]]:
    """The parts when the spots could not be found: the whole picture in six squares."""
    side = min(height * 0.62, width * 0.4)
    return [{"kind": "meet", "what": "this part of the picture", "crop": tuple(round(v) for v in (x, y, x + side, y + side))}
            for y in (0, height - side) for x in (0, (width - side) / 2, width - side)]


def problems(reply: dict[str, Any], parts: list[dict[str, Any]], must: list[str]) -> list[dict[str, Any]]:
    """``[{kind, what, seen, fix}]`` of the parts that are drawn wrong."""
    out = []
    for p in sorted(reply["parts"], key=lambda p: p["part"]):
        kind = p["problem"] if p["problem"] != "told" or must else "none"
        if kind == "none":
            continue
        what = re.sub(r"\s+", " ", p["what"] or parts[p["part"] - 1]["what"]).strip(" .")[:240]
        where = parts[p["part"] - 1]["what"].strip(" .")
        out.append({"kind": kind, "what": what, "seen": p["seen"][:400],
                    "fix": f"{where}: {what}. " + _AS[kind]})
    return out


def mend_prompt(found: list[dict[str, Any]], must: list[str]) -> str:
    """The request that puts a finished picture right, and nothing else in it."""
    return "\n".join([
        "The attached picture to edit is finished, except for what is listed here. Redraw ONLY that. Everything else stays exactly as it is: "
        "the camera, the framing, the people, their faces, hair and clothes, the place, the light, the colours and the drawing style.",
        "PUT THIS RIGHT:", *(f"- {p['fix']}" for p in found),
        *(f"It must be so: {m}." for m in must), rc4_clip_story.SOLID,
        "One single picture: no second panel, no arrow, no shake or speed lines, no lettering that was not there."])


def with_findings(checked: dict[str, Any], record: dict[str, Any] | None) -> dict[str, Any]:
    """The frame's check with what the close look still found wrong in it, for the page. The check as it is for nothing."""
    from app.core import rc3_visual_qa as vq  # noqa: PLC0415

    left = (record or {}).get("left") or []
    if not left:
        return checked
    items = [{"id": f"close{i + 1}", "kind": KIND, "severity": vq.SOFT, "question": f"From close by: is this drawn right: {p['what']}?",
              "expect": "yes", "correction": p["fix"], "dimension": vq.PICTURE, "impact": vq.MAJOR} for i, p in enumerate(left)]
    both = list(zip(items, left, strict=True))
    out = {**checked, "items": [*(checked.get("items") or []), *items],
           "answers": [*(checked.get("answers") or []), *({"id": i["id"], "answer": "no", "seen": p["seen"]} for i, p in both)],
           "findings": [*(checked.get("findings") or []), *({**{k: v for k, v in i.items() if k != "expect"}, "expected": "yes", "seen": p["seen"]}
                                                           for i, p in both)]}
    if not checked.get("error"):
        out["level"] = vq.level_of(out["findings"])
        if "storySeverity" in checked:
            out.update(vq.story_summary(out["findings"]))
    return out
