"""Slice 3 of the fact-authority design (owner brief "Slice 3 — Direction Must Respect Approved Facts", 2026-12-11):
Step 4 (Direction) uses the approved world and never redefines it.

**What Step 4 decides** (never checked against a fact): actions and emotions, blocking and positions, the camera's
place, direction and framing, composition, light and atmosphere, and story-driven changes of a person or an object
through explicit events. **What it may not redefine**: a person's look or approved outfit, a room's geometry and
connections, an object's design, material, size or facing, and a door's size, hinge and swing. Those are Step 3's.

**The check** (``shot_findings`` per shot, ``summary`` for the Direction). It reuses the fact gate's detectors on the
Direction alone (no 05 frame), so Step 4 sees the same conflicts the storyboard gate would hold later:

- a contradiction the Direction wrote (``FACT_DOOR_CONFLICT``, ``FACT_OUTFIT_CONFLICT``, and ``FACT_FIRST_MOMENT``
  below) is the Direction's to correct (Step 4) and blocks its approval (``blocking``); no override reason lifts it.
  Correcting the text (an edit) or making the Direction again with the approved facts in its input are the ways out;
  an approved fact is never changed to match the text;
- a decision the shot needs that nobody made at Step 4 (``FACT_VIEWPOINT_MISSING``, ``FACT_VIEWPOINT_UNKNOWN``) blocks
  it too; the owner states where the camera stands (``viewpoints``);
- a fact missing or unapproved at Step 3 (a place, a person, an object) is a task for Step 3. It does not block the
  Direction (Step 4 cannot fix it), and the storyboard and keyframe gates hold the shot until it exists (fail closed).

**Where the camera stands** (S03_SH07). A shot whose present people stand on both sides of one door while the frame
shows only one side has no camera side unless the owner declares it (``rc3_state_v2._viewpoint_need``). It holds; the
task lists each side with who stands there as a proposal, never applied. A declared stand (``viewpoints[shot] =
{stand}``, a zone or a person whose place the camera takes) is read by the camera hand-off (``_carry_camera``), so the
solver's camera room, FRAMING and the clip use the same zone.

**The first moment** (``first_moment``). A keyframe is its shot's first moment. A shot that performs a change listed
in ``TRANSITIONS`` (waking: eyes closed, then open) must not show the change's result at its start: in the Direction's
``entry_state`` (Step 4) or in 05's ``start_state`` (Step 5, held by the keyframe gate). The change happens during the
shot; ``exit_state`` and the later shots show it.

Pure: no I/O, no clock, no settings. The reads are ``app.services.rc4_fact_gate.direction_facts``.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc4_fact_gate as gate

SCHEMA = "rc4.direction_facts.v1"

# Holds at Step 4 that only the Direction (or the owner's Step 4 decision) can clear: they block its approval.
BLOCKING = frozenset({gate.DOOR_CONFLICT, gate.OUTFIT_CONFLICT, gate.OBJECT_CONFLICT, gate.FIRST_MOMENT,
                      gate.VIEWPOINT_MISSING, gate.VIEWPOINT_UNKNOWN, gate.VIEWPOINT_CONFLICT})
REFUSED = "direction_contradicts_facts"  # the approval's and the edit's refusal code
FAILED_CODE = "FACT:FACT_SOURCE_UNAVAILABLE:gate_failed"  # the checkError of a check that could not run

# Direction text fields that describe the first frame, and those that describe what happens in the shot.
# Review H3: the first frame is drawn from more than ``entry_state``: the composition and focus say what the camera
# sees at that place (Step 4), and 05's ``visual_instruction`` is sent with its ``start_state`` (Step 5).
START_FIELDS = ("entry_state", "composition", "focus")
SHOT_FIELDS = ("purpose", "entry_state", "exit_state", "focus", "composition", "camera_movement")
FRAME_START_FIELDS = ("start_state", "visual_instruction")

# A change a shot can perform, the words that say the shot performs it, and the words that show its result. A first
# frame showing the result of the shot's own change is drawn one moment too late. Korean and English (the Direction is
# written in Korean, 05 in English). ``start`` and ``end`` are said to the owner.
# Korean eye-opening (뜨다), by its endings in the plain, 합니다 and 해요 styles. ``_OPENING``: the act, as a verb;
# never 뜨지 못한다, 뜨려 한다 or another 떠- verb (떠나다, 떠올리다). ``_SLOW``: how a person waking opens them
# ("눈을 크게 뜨다" is surprise, so it is not here).
_OPENING = (r"(?:뜨(?:며|면서|고|자|는|네)|뜬다|뜹니|떴(?:다|습|어|지|네)|떠(?:요|서(?![가-힣])|버|(?=\s|[.,…!]|$))|"
            r"떠(?:진|집|졌|지[며고는]))")
_SLOW = r"(?:(?:번쩍|천천히|서서히|스르르|살며시|슬며시|가만히|겨우|간신히|힘겹게|조심스레|조심스럽게|저절로|막)\s*)"
TRANSITIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "waking",
        # Review M1, N2, N3: a person waking up (sleep or eyes in the words, or 깬다 with its subject), never 깨다 of a
        # thing ("컵을 깬다"), waking someone else ("잠에서 깨운다", "wakes up her brother", "Mina wakes Jun"), the idiom
        # "눈이 번쩍 뜨이다" (a realisation, in any of its forms: 뜨인다, 뜨였다, 뜨입니다, 뜨여, 뜨일, 뜨임), "in the wake
        # of", or a past waking ("who woke an hour ago"). 번쩍 needs the eye: a status window or a light 번쩍 뜬다 too.
        "doing": re.compile(
            r"깨어\s*[나난날남납났]|잠에서\s*(?:깨(?![우운웠])|[깬깹깰깼])|잠을\s*(?:깨(?![우운웠])|[깬깹깰깼])|"
            r"[가-힣]+(?:가|이|는|은)\s+(?:깬다|깹니다)|"
            rf"눈(?:꺼풀)?(?:을|이|도)?\s*{_SLOW}?{_OPENING}|눈(?:을|이)?\s*번쩍\s*뜬|(?:막|방금)\s*눈을\s*뜬|"
            r"\bwak(?:e|es|ing)\s+up\b(?!\s+(?:her|his|him|them|their|the|a|an|(?-i:[A-Z가-힣])))|\bwak(?:e|es|ing)\s+from\b"
            r"|\bwak(?:es|ing)\b(?!\s+(?:of|up|from|him|her|them|his|their|the|a|an)\b)(?!\s+(?-i:[A-Z가-힣]))|\bwake\b(?=\s+(?:as|when|to|with|at)\b)"
            # ... and the ways English says it without "wake"; "opens her eyes wide" is surprise, like "눈을 크게 뜨다"
            r"|\bawaken(?:s|ing)?\b|\bopens?\s+(?:her|his|their|both)\s+(?:\w+\s+)?eyes\b(?!\s+wide)|\bopens?\s+eyes\b(?!\s+wide)"
            r"|\beyes\s+(?:\w+ly\s+)?(?:snap|fly|flutter|spring|pop|blink|crack)(?:s|ing)?\s+open\b"
            r"|\b(?:snap|fling|blink|force|crack)(?:s|ing)?\s+(?:her|his|their|both)\s+(?:\w+\s+)?eyes\s+open\b"
            r"|\b(?:stirs?|stirring|jolts?|snaps?|jerks?|starts?|comes?)\s+awake\b", re.I),
        "result": re.compile(
            r"눈을\s*(?:번쩍\s*|크게\s*|동그랗게\s*|부릅\s*)?(?:뜬|뜨고|뜨며|떴|뜨는)|눈이\s*(?:번쩍\s*)?(?:뜨(?![이인였입여일임])|떠|떴)|"
            rf"눈(?:꺼풀)?(?:을|이|도)?\s*{_SLOW}?{_OPENING}|눈을\s*{_SLOW}뜬|"
            r"깨어\s*[있나난남납났]|잠에서\s*[깬깹깼]|"
            r"\beyes?\s+(?:are\s+|is\s+|wide\s+|snap\s+|snaps\s+|flying\s+|fly\s+|\w+ly\s+|flutter\s+|spring\s+|pop\s+|blink\s+|crack\s+)*open\b|\bwide[-\s]+(?:\w+\s+)?eyes\b|"
            r"\bwide[-\s]eyed\b|\bawake\b|\bwak(?:es|ing)\s+up\b|"
            r"\beyes\s+(?:are\s+)?wide\b|\bopens?\s+(?:(?:her|his|their|both)\s+)?(?:\w+\s+)?eyes\b|"
            r"\b(?:snap|fling|blink|force|crack)(?:s|ing)?\s+(?:her|his|their|both)\s+(?:\w+\s+)?eyes\s+open\b", re.I),
        # Review N3: in the composition and the focus (what the camera sees, which may narrate the change over the
        # shot), only the result as a state ("눈을 번쩍 뜬 미나의 얼굴", "eyes open", "awake"), never the change itself.
        "state": re.compile(
            r"눈을\s*(?:번쩍\s*|크게\s*|동그랗게\s*|부릅\s*)?뜬(?!다)|눈이\s*(?:번쩍\s*)?떠\s*있|깨어\s*있|"
            r"\beyes?\s+(?:are\s+|is\s+)?(?:wide\s+)?open\b(?!ing)|\bwide[-\s]eyed\b|\bawake\b", re.I),
        # "눈이 번쩍 뜨이다" is the body's waking only beside a word that says they slept (an alarm, the one asleep).
        "idiom": re.compile(r"눈이\s*번쩍\s*뜨[이인였입여일임]"),
        "idiom_cue": re.compile(r"알람|자명종|잠든|잠들어\s*있|자고\s*있|자던|잠결|악몽에서|악몽을\s*꾸"),
        "who": "the person who wakes",
        "start": "asleep, eyes closed",
        "end": "awake, eyes open",
    },
    {
        "id": "falling_asleep",
        "doing": re.compile(
            r"잠이\s*든다|잠든다|잠이\s*(?:듭니다|들었(?!던))|잠(?:듭니다|들었(?!던)|들어요)|눈을\s*감(?:습니다|아요)|잠이\s*들(?:고|며|어)|잠들(?:고|며|어\s*간|어\s*버)|눈을\s*감(?:는|으며|는다)|"
            r"\bfall(?:s|ing)?\s+asleep\b|\bdrift(?:s|ing)?\s+off\b(?![-\s]*(?:screen|camera|frame)\b)|\bclos(?:e|es|ing)\s+(?:her|his|their)\s+(?:\w+\s+)?eyes\b|"
            r"\b(?:doz(?:e|es|ing)|nod(?:s|ding)?)\s+off\b(?![-\s]*(?:screen|camera|frame)\b)|\bdrift(?:s|ing)?\s+(?:in)?to\s+(?:a\s+)?(?:\w+\s+)?sleep\b|"
            r"\beyes\s+(?:\w+ly\s+)?(?:drift|flutter|fall|slide|slip|droop|ease)(?:s|ing)?\s+(?:shut|closed)\b",
            re.I),
        "result": re.compile(
            r"잠든|잠들어\s*있|자고\s*있|눈을\s*감고\s*있|눈을\s*감은|\basleep\b|\beyes\s+(?:are\s+|\w+ly\s+)*(?:closed|shut)\b|"
            r"\bsleeping\b|\bwith\s+(?:(?:her|his|their|both)\s+)?closed\s+eyes\b|\bdozing\b(?!\s+off)", re.I),
        "state": re.compile(r"잠든|잠들어\s*있|자고\s*있|눈을\s*감은|\basleep\b|\beyes\s+(?:are\s+|\w+ly\s+)*(?:closed|shut)\b|"
                            r"\bwith\s+(?:(?:her|his|their|both)\s+)?closed\s+eyes\b", re.I),
        "who": "the person who falls asleep",
        "start": "awake, eyes open",
        "end": "asleep, eyes closed",
    },
)
# The start fields read with the change's ``state`` words only (review N3); the others with its ``result`` words.
STATE_ONLY_FIELDS = frozenset({"composition", "focus"})


def _texts(shot: dict[str, Any], fields: tuple[str, ...]) -> list[tuple[str, str]]:
    out = [(f, shot[f]) for f in fields if isinstance(shot.get(f), str) and shot[f].strip()]
    return out


def _doing_texts(shot: dict[str, Any], frame: dict[str, Any] | None, cues: list[str] | tuple[str, ...]) -> list[str]:
    texts = [t for _f, t in _texts(shot, SHOT_FIELDS)]
    texts += [a.get("instruction") for a in shot.get("acting") or []
              if isinstance(a, dict) and isinstance(a.get("instruction"), str)]
    texts += [t for t in ((frame or {}).get("visual_instruction"),) if isinstance(t, str)]
    texts += [c for c in cues or () if isinstance(c, str)]
    return texts


def performed(shot: dict[str, Any], frame: dict[str, Any] | None = None,
              cues: list[str] | tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """The listed changes (``TRANSITIONS``) the shot performs, by its Direction text, 05's instruction and staging's
    cues."""
    texts = _doing_texts(shot, frame, cues)
    doing = " \n ".join(texts)
    return [c for c in TRANSITIONS if c["doing"].search(doing) or (
        "idiom" in c and any(c["idiom"].search(t) and c["idiom_cue"].search(t) for t in texts))]


def start_line(shot: dict[str, Any], cues: list[str] | tuple[str, ...] = ()) -> str | None:
    """Review H3: the keyframe request's line for a shot that performs a listed change: the frame is the instant before
    it. None for any other shot (the request is unchanged)."""
    changes = performed(shot, None, cues)
    if not changes:
        return None
    # Review N2: said of the person who performs the change, never of everyone in the frame.
    said = "; ".join(f"{c['who']} is {c['start']} (the {c['id'].replace('_', ' ')} happens after this frame: do not "
                     f"draw them {c['end']})" for c in changes)
    return f"FIRST MOMENT: this keyframe is the instant before the shot's change: {said}."


def first_moment(shot: dict[str, Any], shot_id: str, *, frame: dict[str, Any] | None = None,
                 cues: list[str] | tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """``FACT_FIRST_MOMENT`` findings for a shot whose first frame shows the result of a change the shot performs: in
    the Direction's ``entry_state`` (Step 4), and with ``frame`` in 05's ``start_state`` (Step 5). ``cues``: staging's
    words for what happens in the shot (a performance's nuance cue), read only to know that the change is performed."""
    out: list[dict[str, Any]] = []
    for change in performed(shot, frame, cues):
        starts = [("step4", f"direction.{f}", t) for f, t in _texts(shot, START_FIELDS)]
        starts += [("step5", f"storyboard.{f}", t) for f, t in _texts(frame or {}, FRAME_START_FIELDS)]
        for step, path, text in starts:
            found = change["state" if path.rsplit(".", 1)[-1] in STATE_ONLY_FIELDS else "result"].search(text)
            if not found:
                continue
            who = "The Direction" if step == "step4" else "The storyboard (05)"
            out.append(gate._finding(
                gate.FIRST_MOMENT, step, f"{shot_id}:{change['id']}",
                f"{who} starts {shot_id} with '{found.group(0).strip()}', which is the result of the shot's own change "
                f"({change['id'].replace('_', ' ')}). The keyframe is the shot's first moment: start {change['start']}; "
                f"the change happens during the shot, and its end ({change['end']}) is the shot's exit state.",
                path=path, change=change["id"], said=found.group(0).strip()))
    return out


# --- what things are made of: the approved place pack's doors and objects -------------------------------------------------


def material_classes(text: Any) -> set[str]:
    """The material classes (CD-109's: wood, metal, glass) a design's material words name, in English or Korean."""
    from app.core import rc3_step45_consistency as consistency

    words = re.findall(r"[A-Za-z]+|[가-힣]+", str(text or ""))
    found = {consistency._EN_WORD_MATERIAL[w.lower()] for w in words if w.lower() in consistency._EN_WORD_MATERIAL}
    for word in words:
        for material, ko in consistency._KO_MATERIALS.items():
            if any(word.startswith(k) for k in ko):
                found.add(material)
    return found


def _pack_doors(rooms: dict[str, dict[str, Any]] | None, keys: list[str]) -> list[dict[str, Any]]:
    """``[{room, openingId, label, design, materials}]`` for each door (a doorway with a leaf) of the places ``keys``
    whose approved design names a material."""
    out = []
    for key in keys:
        pack = ((rooms or {}).get(key) or {}).get("pack") or {}
        designs = {d.get("designId"): d for d in pack.get("designs") or [] if isinstance(d, dict)}
        objects = {o.get("objectId"): o for o in pack.get("objects") or [] if isinstance(o, dict)}
        for o in pack.get("openings") or []:
            if not isinstance(o, dict) or o.get("kind") != "door":
                continue
            design = designs.get((objects.get(o.get("objectId")) or {}).get("designId")) or {}
            classes = material_classes(design.get("material"))
            if classes:
                out.append({"room": key, "openingId": o.get("openingId"), "label": o.get("label"),
                            "design": design.get("designId"), "material": design.get("material"),
                            "materials": classes})
    return out


def pack_door_conflicts(direction_doc: dict[str, Any], shot_id: str, rooms: dict[str, dict[str, Any]] | None,
                        frame: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Slice 3: a door material the Direction (Step 4) or 05 (Step 5, with ``frame``) writes that no door of the shot's
    approved place has. The approved door is the place pack's (a doorway whose object has an approved design with a
    material); CD-109's reader finds the material said of a door (``_materials``: "철문", "steel door", "door made of
    oak"). Several doors of different materials: a word matching any of them is no conflict (which door is meant is
    not guessed)."""
    from app.core import rc3_step45_consistency as consistency

    doc = direction_doc if isinstance(direction_doc, dict) else {}
    keys = list(dict.fromkeys(k for a in gate._place_ids(doc, shot_id, frame) for k in gate.bound_rooms(rooms, a)))
    doors = _pack_doors(rooms, keys)
    if not doors:
        return []
    approved = set().union(*(d["materials"] for d in doors))
    shot = gate._shot(doc, shot_id)
    texts = [("step4", f"direction.{n}", shot.get(n)) for n in consistency.DIRECTION_FIELDS]
    texts += [("step4", f"direction.acting[{k}]", a.get("instruction"))
              for k, a in enumerate(shot.get("acting") or []) if isinstance(a, dict)]
    texts += [("step5", f"storyboard.{n}", (frame or {}).get(n)) for n in consistency.FRAME_FIELDS]
    out: list[dict[str, Any]] = []
    for step in ("step4", "step5"):
        said = [(m, path, phrase) for st, path, text in texts if st == step and isinstance(text, str)
                for m, phrase in consistency._materials(text)]
        wrong = [(m, path, phrase) for m, path, phrase in said if m not in approved]
        if not wrong or any(m in approved for m, _p, _ph in said):
            continue
        what = ", ".join(sorted({m for m, _p, _ph in wrong}))
        door = doors[0] if len(doors) == 1 else None
        named = f"the {door['label']}" if door and door.get("label") else "the door"
        who = "The Direction" if step == "step4" else "The storyboard (05)"
        out.append(gate._finding(
            gate.DOOR_CONFLICT, step, f"{shot_id}:door_material",
            f"{who} makes {named} of {shot_id} {what} ('{wrong[0][2]}'), but the approved place makes it "
            f"{', '.join(sorted(approved))} ({'; '.join(str(d['material']) for d in doors)}). The approved door is "
            "drawn; correct the text (or, if the place really has such a door, change it at Step 3).",
            fields=[*({"source": "direction" if step == "step4" else "storyboard", "path": p, "value": ph}
                      for _m, p, ph in wrong),
                    *({"source": "place_pack", "path": f"{d['room']}.designs[{d['design']}].material",
                       "value": str(d["material"])} for d in doors)]))
    return out


_KO_OBJECT_MATERIAL = re.compile(r"^(?:철|강철|스틸|금속|철판|쇠|나무|목재|원목|유리)(?:제)?$")


def _material_before(text: str, name: str) -> list[tuple[str, str]]:
    """``[(material class, phrase)]`` for each place ``name`` stands in ``text`` with a material word right before it
    ("철제 책상", "steel desk", "metal-framed desk" is not one: a frame) or as its Korean prefix ("철책상")."""
    from app.core import rc3_step45_consistency as consistency

    out = []
    for m in re.finditer(re.escape(name), text, re.I):
        before = text[:m.start()]
        if before[-1:].isalnum() and before[-1:].isascii():
            continue  # inside another English word
        last = re.search(r"([A-Za-z]+|[가-힣]+)\s*$", before)
        if not last:
            continue
        word = last.group(1)
        # Review M1: a bare material word or its "-제" form ("철제"), never a genitive ("유리의 책상": 유리 is a name)
        if not (word.lower() in consistency._EN_WORD_MATERIAL or _KO_OBJECT_MATERIAL.match(word)):
            continue
        for c in material_classes(word):
            out.append((c, text[last.start(1):m.end()]))
    return out


def object_conflicts(direction_doc: dict[str, Any], shot_id: str, rooms: dict[str, dict[str, Any]] | None,
                     frame: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Slice 3, conservatively: an approved object design of the shot's place (not a door: ``pack_door_conflicts``)
    named in the text by its own name, with a material word right before it that its approved material is not
    ("철제 책상" for a wooden desk). A name the text does not use, or no material said, is never a finding: which object
    a paraphrase means is not guessed."""
    from app.core import rc3_step45_consistency as consistency

    doc = direction_doc if isinstance(direction_doc, dict) else {}
    keys = list(dict.fromkeys(k for a in gate._place_ids(doc, shot_id, frame) for k in gate.bound_rooms(rooms, a)))
    shot = gate._shot(doc, shot_id)
    texts = [("step4", f"direction.{n}", shot.get(n)) for n in consistency.DIRECTION_FIELDS]
    texts += [("step4", f"direction.acting[{k}]", a.get("instruction"))
              for k, a in enumerate(shot.get("acting") or []) if isinstance(a, dict)]
    texts += [("step5", f"storyboard.{n}", (frame or {}).get(n)) for n in consistency.FRAME_FIELDS]
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for key in keys:
        pack = ((rooms or {}).get(key) or {}).get("pack") or {}
        doors = {(o.get("objectId")) for o in pack.get("openings") or [] if isinstance(o, dict)}
        placed = {o.get("designId") for o in pack.get("objects") or [] if isinstance(o, dict)
                  and o.get("objectId") not in doors}
        for design in pack.get("designs") or []:
            if not isinstance(design, dict) or design.get("designId") not in placed:
                continue
            approved = material_classes(design.get("material"))
            name = str(design.get("name") or "").strip()
            if not approved or len(name) < 2:
                continue
            for step, path, text in texts:
                if not isinstance(text, str) or (step, design["designId"]) in seen:
                    continue
                wrong = [(c, ph) for c, ph in _material_before(text, name) if c not in approved]
                if not wrong:
                    continue
                seen.add((step, design["designId"]))
                who = "The Direction" if step == "step4" else "The storyboard (05)"
                out.append(gate._finding(
                    gate.OBJECT_CONFLICT, step, f"{shot_id}:{design['designId']}",
                    f"{who} makes the {name} of {shot_id} {wrong[0][0]} ('{wrong[0][1]}'), but its approved design is "
                    f"{design.get('material')}. The approved design is drawn; correct the text.",
                    path=path, design=design["designId"]))
    return out


def viewpoint_findings(shot_id: str, view: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The camera-side holds of one shot from its hand-off ``viewpoint`` (``rc3_state_v2._viewpoint_need``)."""
    if not isinstance(view, dict):
        return []
    if view.get("unknown"):
        return [gate._finding(
            gate.VIEWPOINT_UNKNOWN, "step4", f"{shot_id}:viewpoint",
            f"The viewpoint set for {shot_id} ('{view.get('declared')}') names no zone of the approved layout and no "
            "person present at the shot's start. Choose where the camera stands again.",
            declared=view.get("declared"))]
    if not view.get("needed"):
        return []
    sides = "; ".join(
        f"{c.get('label') or 'one side'}" + (f" (with {', '.join(c['people'])})" if c.get("people") else "")
        for c in view.get("candidates") or [])
    return [gate._finding(
        gate.VIEWPOINT_MISSING, "step4", f"{shot_id}:viewpoint",
        f"In {shot_id} people stand on both sides of a door and the frame shows one side, but nothing says which side "
        f"the camera is on. Choose where the camera stands: {sides}. Nothing is assumed, so the shot is not drawn "
        "until you choose.", candidates=view.get("candidates") or [])]


# Review H4: the Direction names whose view a shot is ("나린의 시선", "Narin's point of view", "POV of Narin").
# Review N4: 시선 is as often a character's gaze ("나린의 시선이 준에게 꽂힌다"); only the camera's wording counts.
_KO_POV = re.compile(r"([가-힣]{1,6})의\s*(?:시점|시선으로|시선에서|시선\s*샷)")
# In English the name is as the novel writes it (Latin, or Hangul in an English sentence) and may have two words; the
# words of the camera start a sentence as often as not ("Through 나린's eyes", "Point of view of Elena").
_EN_NAME = r"([A-Z][\w-]*(?:\s+[A-Z][\w-]*)?|[가-힣]{1,6}(?:\s+[가-힣]{1,6})?)"
_EN_POV = re.compile(rf"(?<!\w){_EN_NAME}['’]s\s+(?:(?:direct|subjective|own|optical)\s+)?(?:[Pp]oint[\s-]+of[\s-]+[Vv]iew|POV|[Vv]iewpoint|"
                     r"[Pp]erspective)"
                     rf"|\b(?:POV|[Pp]oint[\s-]+of[\s-]+view|[Vv]iewpoint|[Pp]erspective)\s+(?:of|from)\s+{_EN_NAME}(?!\w|['’]s)"
                     rf"|\b[Tt]hrough\s+{_EN_NAME}['’]s\s+eyes")
POV_FIELDS = ("composition", "focus", "camera_movement", "entry_state", "purpose")


def _person_names(view: dict[str, Any], package: dict[str, Any] | None) -> dict[str, str]:
    """``{name: entity}`` for each person present at the shot's start: the staging's name and, from the approved
    Step 3 record, its Korean names (a three-syllable name also by its given name)."""
    out: dict[str, str] = {}
    entries = (package or {}).get("entries") or {}
    for p in view.get("present") or []:
        out[str(p.get("name") or "").strip()] = p["entityId"]
        item = gate._lookup(package, p["entityId"]) or {}
        for name in gate._ko_names((entries.get(item.get("recordKey")) or {}).get("display")):
            out.setdefault(name, p["entityId"])
    out.pop("", None)
    return out


def _side(view: dict[str, Any]) -> dict[str, Any]:
    """The staging's camera side as a candidate: the zone and the people standing there."""
    there = [p for p in view.get("present") or [] if p.get("zone") == view.get("side")]
    label = next((p.get("label") for p in there if p.get("label")), None)
    return {"zone": view["side"], "label": label, "people": [p["name"] for p in there],
            "entities": [p["entityId"] for p in there],
            "members": [{"entityId": p["entityId"], "name": p["name"]} for p in there]}


def pov_conflicts(direction_doc: dict[str, Any], shot_id: str, view: dict[str, Any] | None,
                  package: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Review H4: the Direction says the shot is seen through a present person's eyes, nobody declared the camera's
    stand, and the staging puts the camera on another side (its foreground). The owner states the stand (the
    person's place, or another side on purpose); nothing is decided for them."""
    if not isinstance(view, dict) or view.get("declared") or not view.get("side"):
        return []
    names = _person_names(view, package)
    zones = {p["entityId"]: p for p in view.get("present") or []}
    shot = gate._shot(direction_doc, shot_id)
    for field in POV_FIELDS:
        text = shot.get(field)
        if not isinstance(text, str):
            continue
        said = [m.group(1) for m in _KO_POV.finditer(text)]
        said += [next(g for g in m.groups() if g) for m in _EN_POV.finditer(text)]
        for name in said:
            entity = names.get(name) or next((names[w] for w in name.split() if w in names), None)
            person = zones.get(entity) if entity else None
            if person is None or person["zone"] == view["side"]:
                continue
            return [gate._finding(
                gate.VIEWPOINT_CONFLICT, "step4", f"{shot_id}:viewpoint",
                f"The Direction says {shot_id} is seen through {person['name']}'s eyes ('{name}', in {field}), but the "
                f"staging puts the camera on the other side of the door. Choose where the camera stands: from "
                f"{person['name']}'s place ({person.get('label') or 'their side'}), or keep the other side on purpose.",
                path=f"direction.{field}",
                # review N4: the staging's side too, so the owner can keep it on purpose from the page
                candidates=[{"zone": person["zone"], "label": person.get("label"), "people": [person["name"]],
                             "entities": [entity], "members": [{"entityId": entity, "name": person["name"]}]},
                            _side(view)])]
    return []


def shot_findings(direction_doc: dict[str, Any], shot_id: str, *, spec: dict[str, Any] | None,
                  facts: dict[str, Any] | None, package: dict[str, Any] | None, sources: dict[str, Any] | None,
                  rooms: dict[str, dict[str, Any]] | None, door: list[dict[str, Any]] | None = None,
                  cues: list[str] | tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Every Step 4 finding of one shot of a Direction that is not approved yet: the fact gate's own detectors on the
    Direction alone (places, people, objects and sheets as tasks for Step 3; door and outfit contradictions), the
    viewpoint, and the first moment. Never the 'Direction not approved' finding (approving it is what this is for)."""
    doc = direction_doc if isinstance(direction_doc, dict) else {}
    out: list[dict[str, Any]] = []
    if not spec or facts is None:
        out.append(gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.NO_GRAPH,
                                 f"{shot_id} has no current staged scene, so what it shows cannot be checked."))
    else:
        out += gate._places(doc, shot_id, None, rooms, facts, spec)
        if package:
            found, cast = gate._cast(doc, shot_id, spec, facts, package, sources)
            out += found
            found, props = gate._props(doc, shot_id, spec, package, sources)
            out += found
            out += gate.outfit_conflicts(doc, shot_id, None, spec, package)
            out += gate.card_findings(package, sources, [f"CHAR:{c}" for c in cast] + props, shot_id)
        out += viewpoint_findings(shot_id, facts.get("viewpoint"))
        out += pov_conflicts(doc, shot_id, facts.get("viewpoint"), package)
    if not package:
        out.append(gate._finding(gate.SOURCE_UNAVAILABLE, "step3", gate.NO_PACKAGE,
                                 "The approved Step 3 records could not be read, so nothing in the Direction can be "
                                 "checked against them."))
    out += door or []
    # The approved place pack's own doors (Slice 2's records); a step CD-109 already holds for is not said twice.
    held = {f["step"] for f in door or [] if f.get("code") == gate.DOOR_CONFLICT}
    out += [f for f in pack_door_conflicts(doc, shot_id, rooms) if f["step"] not in held]
    out += object_conflicts(doc, shot_id, rooms)
    out += first_moment(gate._shot(doc, shot_id), shot_id, cues=cues)
    return out


def checkable(direction_doc: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """``(doc, stale)``: the Direction as the check reads it. After an edit its staging belongs to the text before the
    edit (``sceneGraphDigest`` differs), and every staged reader returns nothing, which would let an edited text pass
    unseen. For this check only, the stored staging is read as the scene the edited text plays in (who is where, which
    doors): the text's own words are what an edit changes. The storyboard and keyframe gates keep holding a shot whose
    staging is not current."""
    doc = direction_doc if isinstance(direction_doc, dict) else {}
    if doc.get("sceneGraphs") and doc.get("sceneGraphDigest") != doc.get("directionDigest") and doc.get("directionDigest"):
        return {**doc, "sceneGraphDigest": doc["directionDigest"]}, True
    return doc, False


def blocking(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The findings that stop the Direction's approval: Step 4's own holds of ``BLOCKING``."""
    return [f for f in findings if f.get("level") == gate.HOLD and f.get("step") == "step4" and f["code"] in BLOCKING]


def summary(findings_by_shot: dict[str, list[dict[str, Any]]], digest: Any = None,
            viewpoints: Any = None) -> dict[str, Any]:
    """The Direction's ``factCheck`` record: each shot's findings, the tasks by owning step, the blocking findings, and
    the digests of the Direction and of its declared viewpoints it was made for (an approval compares both)."""
    blocked = {s: blocking(f) for s, f in findings_by_shot.items()}
    return {"schema": SCHEMA, "directionDigest": digest, "viewpointsDigest": viewpoints,
            "status": gate.HELD if any(blocked.values()) else gate.PASS,
            "blocking": [{"shotId": s, **f} for s, fs in blocked.items() for f in fs],
            "tasks": gate.tasks(findings_by_shot),
            "shots": {s: {"findings": f, "blocking": bool(blocked[s])} for s, f in findings_by_shot.items()}}


def codes(record: dict[str, Any] | None) -> list[str]:
    """The checkErrors a ``factCheck`` record adds: one ``FACT:<code>:<shot>`` per blocking finding, in order."""
    return list(dict.fromkeys(f"FACT:{b['code']}:{b['shotId']}" for b in (record or {}).get("blocking") or []))


def added(before: dict[str, Any] | None, after: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The blocking findings ``after`` has that ``before`` did not (an edit is refused only for those)."""
    seen = {(b["shotId"], b["code"], b["subject"]) for b in (before or {}).get("blocking") or []}
    return [b for b in (after or {}).get("blocking") or [] if (b["shotId"], b["code"], b["subject"]) not in seen]


# --- what Direction is told: the approved facts it may only refer to (D2) ---------------------------------------------


def _design_words(design: dict[str, Any]) -> str:
    words = [str(design.get(k)).strip() for k in ("colour", "material") if design.get(k)]
    name = str(design.get("name") or design.get("designId") or "").strip()
    look = str(design.get("look") or "").strip()
    head = " ".join([*words, name]).strip()
    return f"{head} ({look})" if look else head


def _words_of(value: Any) -> str | None:
    """A shown record value as words: ``{value: …}`` unwrapped, a ``{en, ko}`` pair as both, else the text."""
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    if isinstance(value, dict):
        said = [str(value[k]).strip() for k in ("ko", "en") if value.get(k)]
        return " / ".join(dict.fromkeys(said)) or None
    return str(value).strip() or None if value is not None else None


def place_facts(rooms: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Each approved place record as Direction may use it: its backgrounds (``BG:`` IDs), its doorways (what they are
    made of, where they lead, which way they open) and its objects by design. Words only; never coordinates."""
    out: list[dict[str, Any]] = []
    for key, read in sorted((rooms or {}).items()):
        pack = read.get("pack") or {}
        designs = {d.get("designId"): d for d in pack.get("designs") or [] if isinstance(d, dict)}
        objects = {o.get("objectId"): o for o in pack.get("objects") or [] if isinstance(o, dict)}
        doors = []
        for o in pack.get("openings") or []:
            if not isinstance(o, dict):
                continue
            design = designs.get((objects.get(o.get("objectId")) or {}).get("designId")) or {}
            entry = {"label": o.get("label"), "kind": o.get("kind")}
            if design:
                entry["design"] = _design_words(design)
            if o.get("kind") == "door":
                into = o.get("swingInto")
                entry["opens"] = ("into this room" if into == "here" else "away from this room" if into else None)
            entry["leadsTo"] = o.get("leadsTo")
            doors.append({k: v for k, v in entry.items() if v})
        things = sorted({_design_words(d) for d in designs.values() if d.get("category") != "structural"} - {""})
        out.append({"place": key, "name": _words_of(read.get("name")),
                    "backgrounds": sorted(b.get("assetId") for b in pack.get("bindings") or []
                                          if isinstance(b, dict) and b.get("assetId")),
                    "doorways": doors, "objects": things})
    return out


def people_facts(package: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Each scene's approved people as Direction may use them: their look and outfit in that scene, in the words the
    keyframe's LOOK line uses (``rc4_approved_look.body``). Never a look nobody approved."""
    from app.core import rc4_approved_look as looks_core

    if not package:
        return []
    ids = sorted(k for k, v in (package.get("lookup") or {}).items() if isinstance(v, dict) and v.get("approved"))
    out = []
    for scene_id in sorted(package.get("scenes") or {}):
        found, _sources, _fallback = looks_core.looks_of(package, ids, scene_id, set())
        people = [{"ids": [script_id], "look": looks_core.body(look)} for script_id, look in sorted(found.items())
                  if looks_core.body(look)]
        if people:
            out.append({"scene_id": scene_id, "people": people})
    return out


def approved_facts(package: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None) -> dict[str, Any] | None:
    """The ``approved_facts`` field of 03's and the editor's input, or None when nothing is approved (the request then
    stays exactly as it was)."""
    places, people = place_facts(rooms), people_facts(package)
    if not places and not people:
        return None
    return {"places": places, "people_by_scene": people}
