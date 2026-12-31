"""Batch 6 (intent rc3-frames-and-clips-are-not-checked-against-the-plan).

Code writes yes/no questions from the scene graph and the performances. A vision model answers
them on a keyframe or a clip without seeing the expected answers. Code judges the answers and
gives each mismatch a targeted correction (design §11.2).

Warn-only: nothing here blocks, redraws or stops a chain.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg

HARD = "hard"
SOFT = "soft"
ANSWERS = ("yes", "no", "unsure")
# Gemini takes at most about 20 MB inline per request; leave room for the sheets and the text.
MAX_INLINE_BYTES = 18 * 1024 * 1024
# A check kind is a candidate for blocking or auto-redraw only past both (design §11.3).
CALIBRATION_MIN_ITEMS = 50
KAPPA_READY = 0.6

_LETTERING = "lettering drawn over the picture, such as captions, speech bubbles, sound effects or stray letters"


def _scene(graph: dict[str, Any] | None) -> dict[str, Any]:
    return (graph or {}).get("scene") or {}


def _locate(direction_doc: dict[str, Any] | None, shot_id: str) -> tuple[dict[str, Any], int] | None:
    """The current graph that holds the shot, and the shot's index in its scene."""
    if not sg.graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        shots = _scene(graph).get("shots") or []
        index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
        if index is not None:
            return graph, index
    return None


def _names(scene: dict[str, Any], state: dict[str, Any]) -> dict[str, str]:
    geography = scene.get("geography") or {}
    return {
        **{z.get("zone_id"): z.get("description") for z in geography.get("zones") or [] if z.get("description")},
        **{o.get("opening_id"): o.get("description") for o in geography.get("openings") or [] if o.get("description")},
        **{p: v["description"] for p, v in state["props"].items() if v.get("description")},
        **{c: v["name"] for c, v in state["characters"].items() if v.get("name")},
    }


def _clean(text: str) -> str:
    return text.strip().rstrip(".")


def _item(kind: str, severity: str, question: str, expect: str, correction: str) -> dict[str, Any]:
    return {"kind": kind, "severity": severity, "question": question, "expect": expect, "correction": correction}


def _numbered(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"id": f"q{i + 1}", **item} for i, item in enumerate(items)]


IN_VIEW_ONLY = " (judge only the clothes that are in view)"


def for_a_detail(items: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """The checklist of a frame that shows only a part of someone and no face (a shoe in a door:
    ``rc3_frame_prompt.on_a_detail``, whose request says so). Hair and expression cannot be seen in it, so they are not
    asked about; clothes are judged by what is in view. The rest is kept, and numbered again."""
    out = []
    for it in items or []:
        question = str(it.get("question") or "")
        if it.get("kind") in ("record_hair", "expression") or (it.get("kind") == "identity" and it.get("report") != "garments" and (
                it.get("hair") or "'s hair " in question)):
            continue
        it = {k: v for k, v in it.items() if k != "id"}
        if it.get("kind") in ("outfit", "record_outfit") or (it.get("kind") == "identity" and "wearing the costume" in question):
            it["question"] = question[:-1] + IN_VIEW_ONLY + "?" if question.endswith("?") else question + IN_VIEW_ONLY
        out.append(it)
    return _numbered(out) if items else items


HAIR_IN_VIEW_ONLY = " (judge only the hair that is in view: from behind no fringe shows)"
IF_SEEN = " (unsure if what tells it is not in view)"
_SOMEBODY = re.compile(r"^(?:Is|Does) (.+?)(?:'s | (?:wearing|on the|visible|holding|show|in |inside |looking|facing))")


def for_what_shows(items: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """The checklist of a planned place's picture asked only of what its frame shows (2026-12-20: every waist-up picture of the
    demo was a "fail" for shoes, a fringe or a door outside it, and nobody could see the two that were wrong). Where the approved
    record says somebody's outfit, the words once read off their sheet do not ask about it again (sneakers were "strap shoes").
    And who must not be there is told from somebody here with the same name in theirs ("Narin", "Young Narin")."""
    told = [str(it.get("question") or "") for it in items or []]
    names = {m.group(1) for q in told if (m := _SOMEBODY.match(q))}
    dressed = {q[3:].split(" wearing this: ")[0] for it, q in zip(items or [], told, strict=True) if it.get("kind") == "record_outfit" and " wearing this: " in q}
    out = []
    for it, question in zip(items or [], told, strict=True):
        it, kind = {k: v for k, v in it.items() if k != "id"}, it.get("kind")
        add = ""
        if kind == "identity" and " wearing the costume from " in question and question[3:].split(" wearing the costume from ")[0] in dressed:
            continue
        if kind in ("outfit", "record_outfit") or (kind == "identity" and "wearing the costume" in question):
            add = IN_VIEW_ONLY
        elif kind == "record_hair" or (kind == "identity" and "'s hair " in question):
            add = HAIR_IN_VIEW_ONLY
        elif kind in ("opening", "side"):
            add, it["unsure_ok"] = IF_SEEN, True
        elif kind == "absent" and (like := sorted(n for n in names if n != (who := question[3:].removesuffix(" visible?")) and re.search(
                rf"\b{re.escape(who)}\b", n))):
            add = f" ({' and '.join(like)} {'is' if len(like) == 1 else 'are'} somebody else and may be there)"
        if add and add not in question and "(unsure if" not in question:
            it["question"] = question[:-1] + add + "?" if question.endswith("?") else question + add
        out.append(it)
    return _numbered(out) if items else items


def with_effect_marks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The checklist of a planned place's picture with the comic's drawn effects asked about too (owner, 2026-12-20: never in
    a picture a clip opens on; the request says so, ``rc3_frame_prompt.NO_EFFECT_MARKS``). Last, so no other question moves."""
    return [*items, {"id": f"q{len(items) + 1}", **_item(
        "effects", HARD, "Is any comic effect mark drawn in: shake or vibration lines beside a thing, speed, impact or focus lines, or a "
        "symbol for a feeling or a sound (an anger mark, a floating sweat drop, music notes)? Light, rays, smoke, water, tears, sparks and "
        "power that are part of the scene are not such marks.", "no",
        "redraw without the drawn effect marks; the thing itself stays as it is")}]


def with_natural(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The checklist with one plain look as a viewer (owner, 2026-12-20: what the script leaves open must come out natural; a
    woman slept calmly with a phone held up in her hand, and every question about the words was answered yes). A note only."""
    return [*items, {"id": f"q{len(items) + 1}", **_item(
        "natural", SOFT, "Look at it as a viewer who knows no script: is anything in how a person lies, sits, stands, reaches or holds something "
        "plainly odd for a real person in that moment (asleep and calm with a thing held up in the air, a thing held the wrong way round, a body "
        "that could not stay up like that)? A strong feeling, a chase, a fight, a dream or magic is not odd by itself. Say what is odd.", "no",
        "redraw with the pose a real person would have in that moment")}]


def _people(count: int) -> str:
    return "1 person" if count == 1 else f"{count} people"


# Intent rc3-keyframe-draws-every-step: QA Q2's SH001 answered "yes" to "exactly 2 people?" while
# writing "there are four people visible". The count the model wrote is read back and wins.
_NUMBERS = {
    "no": 0, "zero": 0, "one": 1, "single": 1, "a single": 1, "a lone": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
_GENERIC = r"people|persons?|figures?|characters?|individuals?"
_SPECIFIC = r"boys?|girls?|men|man|women|woman|child|children|kids?"
_COUNTED = re.compile(
    r"\b(\d+|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")\s+((?:[a-z-]+\s+){0,2}?)"
    r"(" + _GENERIC + "|" + _SPECIFIC + r")\b",
    re.IGNORECASE,
)
# "no other people", "two more children": a count of someone besides, not of everyone.
# "one of the boys" picks one out of a group; it is not a count either.
_BESIDES = {"other", "more", "additional", "extra", "else", "further", "of"}


def seen_people(text: Any) -> int | None:
    """How many people the vision model wrote it saw, or None when it gave no explicit number.

    A count of people (persons, figures, characters) wins; otherwise counts of boys, girls, men,
    women and children are added up ("one girl and two boys" is 3). Bare articles are not counted.
    """
    text = str(text or "").strip()
    if text.isdigit():
        return int(text)
    generic, specific = None, 0
    found_specific = False
    for m in _COUNTED.finditer(text):
        number, between, noun = m.group(1).lower(), m.group(2).lower().split(), m.group(3).lower()
        if _BESIDES & set(between):
            continue
        n = int(number) if number.isdigit() else _NUMBERS[number]
        if re.fullmatch(_GENERIC, noun):
            if generic is None:
                generic = n
        else:
            specific += n
            found_specific = True
    if generic is not None:
        return generic
    return specific if found_specific else None


# Intent rc3-keyframe-does-not-name-the-look: QA Q2's SH010 answered "yes" to "Is Narin's hair the
# same … as on the sheet (Long straight black hair)?" while writing "short, wavy, black hair".
# Hair words the sheet text and the vision model's "seen" text can be compared on, English and Korean.
_HAIR_COLOURS = {
    "black": ("black", "jet", "검은", "검정", "흑발", "까만"),
    "brown": ("brown", "chestnut", "brunette", "갈색", "밤색"),
    "blonde": ("blonde", "blond", "golden", "yellow", "금발", "노란"),
    "light": ("silver", "grey", "gray", "white", "platinum", "ash", "은발", "은색", "회색", "백발", "흰", "하얀"),
    "red": ("red", "auburn", "ginger", "붉은", "빨간", "적발"),
}
_HAIR_LENGTHS = {
    "long": ("long", "긴", "장발"),
    "short": ("short", "짧은", "단발", "bob"),
}


def _hair_marks(text: str, table: dict[str, tuple[str, ...]]) -> set[str]:
    low = str(text or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    return {k for k, marks in table.items() if any((m in words) if m.isascii() else (m in low) for m in marks)}


def hair_contradicts(sheet_hair: str, seen: str) -> bool:
    """The model's own words name another hair colour, or another length, than the sheet's."""
    for table in (_HAIR_COLOURS, _HAIR_LENGTHS):
        want, got = _hair_marks(sheet_hair, table), _hair_marks(seen, table)
        if want and got and not want & got:
            return True
    return False


def cast_names(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """Entity id to the graph's name for every character of the shot's scene, for sheet labels."""
    return sg.names_for_shot(direction_doc, shot_id)


def _lasting_items(
    direction_doc: dict[str, Any] | None, shot_id: str, cast: list[Any], name: Any, clip: bool
) -> list[dict[str, Any]]:
    """W5: questions from the shot's lasting states (W4 ``shotStates``): each character in frame
    and the place show theirs; a destroyed object is gone."""
    doc = direction_doc or {}
    assets = {a.get("asset_id"): a for a in doc.get("assets") or []}
    throughout, fix = (" throughout the clip", "regenerate") if clip else ("", "redraw")
    out = []
    for state in (doc.get("shotStates") or {}).get(shot_id) or []:
        asset = assets.get(state["assetId"]) or {}
        text = state["stateText"]
        if state.get("destroyed"):
            what = _clean(str(asset.get("description") or state["assetId"]))
            out.append(_item("destroyed", SOFT, f"Is {what} visible anywhere{throughout}?", "no",
                             f"{fix} without {what}; it was destroyed earlier"))
        elif asset.get("kind") == "character":
            entity_id = state["assetId"].removeprefix("CHAR:")
            if entity_id not in cast:
                continue
            who = name(entity_id)
            out.append(_item("lasting", SOFT, f"Does {who} visibly show this lasting state{throughout}: {text}?",
                             "yes", f"{fix}; {who} still shows: {text} (use the approved state sheet)"))
        elif asset.get("kind") == "background":
            out.append(_item("lasting_place", SOFT, f"Does the place visibly show this lasting state{throughout}: {text}?",
                             "yes", f"{fix}; the place is still {text} (use the approved state plate)"))
    return out


def _ability_items(direction_doc: dict[str, Any] | None, shot_id: str, cast: list[Any], name: Any, clip: bool) -> list[dict[str, Any]]:
    """W7: a known ability used in the shot shows with its look."""
    out = []
    for use in ((direction_doc or {}).get("abilityUses") or {}).get(shot_id) or []:
        if not use.get("known") or use.get("actor") not in cast or not use.get("look"):
            continue
        who, look = name(use["actor"]), _clean(str(use["look"]))
        when = "During the clip, does" if clip else "Does"
        out.append(_item("ability", SOFT, f"{when} {who} use {use.get('name')}, looking like: {look}?", "yes",
                         f"{'regenerate' if clip else 'redraw'}; {who} uses {use.get('name')} as its look says "
                         "(use the effect reference)"))
    return out


def keyframe_checklist(
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    conditions: bool = False,
    lasting: bool = False,
    abilities: bool = False,
    sheet_look: bool = False,
    keyframe_fixes: bool = False,
    sheet_ids: set[str] | None = None,
    background: str | None = None,
    cards: dict[str, dict[str, Any]] | None = None,
    place_card: dict[str, Any] | None = None,
    face_hidden: set[str] | None = None,
    place_record: dict[str, Any] | None = None,
    structured: bool = False,
    no_expression: set[str] | None = None,
    record_looks: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]] | None:
    """Questions for a shot's keyframe from the state at the start of the shot, or None.

    ``conditions`` (W0): each character in frame with a visible condition gets a question.
    ``lasting`` (W5): the shot's lasting states get questions too.
    ``sheet_look`` (intent rc3-staging-text-overrides-the-sheets): asks about an outfit only when a
    sourced event gave it (the sheet sets the look otherwise), and never about a neutral condition.
    ``keyframe_fixes`` (``RC3_KEYFRAME_FIXES_ENABLED``, intent rc3-keyframe-draws-every-step): a
    character who arrives during the shot is expected not to be visible yet, and the head count
    question carries the expected ``count``, so ``judge`` can hold the answer to what the model
    wrote it saw.
    ``sheet_ids`` with ``sheet_look`` (intent rc3-keyframe-does-not-name-the-look): each character in
    frame whose sheet went to the check is asked whether the hair matches that sheet.
    ``background`` (the label of the background image sent with the check, intent
    rc3-keyframe-strays-from-the-plan): the place is asked about against it, so an extra door,
    window or piece of furniture is seen (QA Q2's SH012 drew a second front door and passed).
    ``cards`` and ``place_card`` (``RC3_KEYFRAME_CONSISTENCY_ENABLED``, intent
    rc3-keyframes-drift-from-their-sheets): the hair question quotes the character's card, the costume
    is asked when the LOOK block printed it, and a visible door is asked against the place card. These
    identity and place questions are hard, so they can redraw a frame (``RC3_VISUAL_QA_REDRAW_KINDS``).
    ``face_hidden`` (audit P1.3, VIS-14): a character whose face the source never shows is asked
    whether the face is hidden, so the check no longer pushes a redraw towards a full face.
    ``place_record`` (audit P1.4, VIS-15): the place question names the record's elements instead of
    comparing with the background picture, which flagged every wall the picture did not show.
    ``structured`` (audit P2.3, VIS-19): the head count, the hair and the costume questions also ask
    for a structured answer (``report``) that ``judge`` compares in code, and the crowd question
    names who should be there, so its correction can say who to add or that someone must go.
    ``no_expression`` (C-01, PC-12, ``RC4_HIDDEN_FACE_RULES_ENABLED``): characters whose face the source never shows
    are not asked about an expression. None or empty leaves the checklist byte-identical.
    ``record_looks`` (D-04, S3-316, ``RC4_RECORD_CHECK_QUESTIONS_ENABLED``): entity id → the approved Step 3 look
    (C-06's ``look_of``). Each character in frame with one, whose look no sourced event changed, is also asked the
    record's soft questions (``rc4_record_check_questions.items``: hair, the outfit where LOOK prints the costume,
    marks, a hidden face), and a face the record hides gets no expression question. None or empty leaves the checklist
    byte-identical.
    """
    from app.prompts.rc3_performance_lexicon import describe

    strict = cards is not None
    identity_severity = HARD if strict else SOFT

    described = sg.sheet_descriptions(direction_doc) if sheet_look and sheet_ids else {}

    found = _locate(direction_doc, shot_id)
    if not found:
        return None
    graph, index = found
    if sg._stamped(graph):
        # RC4 SA-P4 P4-F.b (QFB-1): a stamped graph is asked about by its v2 reader, which is registered only
        # explicitly; until then this fails closed (StampedGraphError). Unstamped graphs never reach this branch.
        return sg._v2("keyframe_checklist", direction_doc, shot_id, conditions=conditions, lasting=lasting,
                      abilities=abilities, sheet_look=sheet_look, keyframe_fixes=keyframe_fixes, sheet_ids=sheet_ids,
                      background=background, cards=cards, place_card=place_card, face_hidden=face_hidden,
                      place_record=place_record, structured=structured,
                      **({"no_expression": no_expression} if no_expression else {}),
                      **({"record_looks": record_looks} if record_looks else {}))
    if record_looks:
        from app.core import rc4_record_check_questions as record_questions

        # D-04: a face the approved record hides gets no face question, its expression included (as C-01).
        no_expression = set(no_expression or ()) | record_questions.hidden_ids(record_looks)
    scene = _scene(graph)
    shot = (scene.get("shots") or [])[index]
    states, _ = sg.walk(graph)
    state = states[index]
    if record_looks:
        record_looks = record_questions.follow(record_looks, state)  # PV12-F1: what the LOOK line says here
    names = _names(scene, state)
    name = lambda entity_id: names.get(entity_id) or str(entity_id)  # noqa: E731
    in_frame = [i for i in shot.get("in_frame") or [] if i.get("entity_id") in state["characters"]]
    later = []
    if keyframe_fixes:
        later = [i.get("entity_id") for i in in_frame if not state["characters"][i.get("entity_id")]["present"]]
        # Late arrivals and, in a close-up, everyone but its subject (who is then asked "visible? no").
        in_frame = sg.first_frame_cast(state, shot)
    frame_ids = [i.get("entity_id") for i in in_frame]

    items = []
    if in_frame:
        items.append(
            _item(
                "crowd", HARD,
                f"Count every person in the image, including the background and anyone partly visible. "
                f"Are there exactly {_people(len(in_frame))}?",
                "yes", "redraw the keyframe with nobody else in the frame",
            )
        )
    else:
        items.append(
            _item("crowd", HARD, "Is the image free of people, with nobody visible even in the background?",
                  "yes", "redraw the keyframe with nobody in the frame")
        )
    if keyframe_fixes or structured:
        items[-1]["count"] = len(in_frame)
    if structured:
        items[-1]["report"] = "count"
        items[-1]["names"] = [name(i.get("entity_id")) for i in in_frame]
    for item in in_frame:
        entity_id = item.get("entity_id")
        c = state["characters"][entity_id]
        who = name(entity_id)
        items.append(_item("cast", HARD, f"Is {who} visible?", "yes", f"redraw the keyframe with {who} in the frame"))
        if entity_id in (face_hidden or set()):
            items.append(
                _item("identity", SOFT, f"Is {who}'s face hidden (seen from behind, in shadow, or out of frame)?",
                      "yes", f"redraw with {who}'s face hidden: from behind, in shadow, or out of frame")
            )
        side = item.get("screen")
        if side in ("left", "right"):
            items.append(
                _item("screen", SOFT, f"Is {who} on the {side} half of the image?", "yes",
                      f"redraw with {who} at screen {side}; keep screen sides across the scene")
            )
        if c["outfit"] and (not sheet_look or c.get("outfitChanged")):
            outfit = _clean(c["outfit"])
            items.append(
                _item("outfit", SOFT, f"Is {who} wearing {outfit}?", "yes",
                      f"redraw with {who} in {outfit}; use a sheet that shows this outfit")
            )
        if sheet_look and sheet_ids and entity_id in sheet_ids and not c.get("appearance"):
            card = (cards or {}).get(entity_id) or {}
            hair = card.get("hair") or sg.identity_text(described.get(entity_id), only=sg.HAIR)
            notes = f" (the sheet: {hair})" if hair else ""
            item = _item("identity", identity_severity,
                         f"Is {who}'s hair the same colour and style as on {who}'s sheet{notes}?",
                         "yes", f"redraw with {who}'s hair exactly as on the sheet{': ' + hair if hair else ''}")
            if hair:
                item["hair"] = hair  # held against what the model writes it saw (see ``judge``)
                if structured:
                    item["report"] = "hair"
            items.append(item)
            if card.get("costume") and not sg.changes_outfit_from_source(graph, entity_id):
                costume = _clean(card["costume"])
                items.append(
                    _item("identity", identity_severity,
                          f"Is {who} wearing the costume from {who}'s sheet ({costume})?", "yes",
                          f"redraw with {who} in the costume from the sheet: {costume}")
                )
                if structured:
                    items[-1].update({"report": "garments", "costume": costume})
        for prop_id in c["holding"]:
            prop = _clean(name(prop_id))
            items.append(_item("holding", SOFT, f"Is {who} holding {prop}?", "yes", f"redraw with {who} holding {prop}"))
        if conditions and c["condition"].strip() and not (sheet_look and sg.is_neutral_condition(c["condition"])):
            condition = _clean(c["condition"])
            items.append(
                _item("condition", SOFT, f"Does {who} visibly show this condition: {condition}?", "yes",
                      f"redraw; {who} should visibly show: {condition}")
            )
        if record_looks and entity_id in record_looks and not c.get("appearance"):
            # D-04: the approved record's questions, soft (warn-only); the costume exactly where LOOK prints it.
            items.extend(record_questions.items(
                entity_id, who, record_looks[entity_id], clip=False, structured=structured,
                costume=not sg.changes_outfit_from_source(graph, entity_id),
                face_asked=entity_id in (face_hidden or set())))
    for entity_id, c in state["characters"].items():
        if c["present"] and entity_id not in frame_ids:
            who = name(entity_id)
            items.append(
                _item("absent", SOFT, f"Is {who} visible?", "no",
                      f"redraw without {who}; they are in the place but not in this shot")
            )
    for entity_id in later:
        who = name(entity_id)
        items.append(
            _item("absent", SOFT, f"Is {who} visible?", "no",
                  f"redraw without {who}; they arrive later in the shot, after this first frame")
        )
    for opening_id, value in state["openings"].items():
        what = _clean(name(opening_id))
        items.append(_item("opening", SOFT, f"Is {what} {value}?", "yes", f"redraw with {what} {value}"))
    for p in shot.get("performances") or []:
        if p.get("entity_id") not in frame_ids or (no_expression and p.get("entity_id") in no_expression):
            continue
        nuance = p.get("start_nuance") or p.get("nuance")
        if not nuance:
            continue
        who = name(p.get("entity_id"))
        cues = describe(nuance, p.get("intensity"))
        items.append(
            _item("expression", SOFT, f"Does {who} show {cues}?", "yes",
                  f"redraw; {who} should read as {nuance} ({cues})")
        )
    if lasting:
        items.extend(_lasting_items(direction_doc, shot_id, frame_ids, name, clip=False))
    if abilities:
        items.extend(_ability_items(direction_doc, shot_id, frame_ids, name, clip=False))
    from app.core.rc3_places import place_question_list

    elements = place_question_list(place_record)
    if elements:
        items.append(
            _item("place", HARD if strict else SOFT,
                  f"This place has these fixed elements: {_clean(elements)}. Does the picture show a door, window "
                  "or large piece of furniture that is none of them (for example a second front door)?",
                  "no", f"redraw the place with only its own fixed elements: {_clean(elements)}")
        )
    elif background:
        items.append(
            _item("place", HARD if strict else SOFT,
                  f"Compare the place with the image labelled \"{background}\". Does the picture show a door, "
                  "window or large piece of furniture that this background does not have (for example a second "
                  "front door)?",
                  "no", "redraw the place as in the background reference, with no door, window or furniture it "
                  "does not show")
        )
    if place_card and place_card.get("door"):
        door = _clean(place_card["door"])
        items.append(
            _item("place", HARD,
                  f"If a door of this place is visible, does it look like this: {door}? (unsure if no door is visible)",
                  "yes", f"redraw with the door exactly as in the background: {door}")
        )
        if structured:
            items[-1]["unsure_ok"] = True  # "unsure" is the answer when no door is in view
    items.append(
        _item("text", HARD, f"Is there any {_LETTERING}?", "no",
              "redraw without lettering; take sound effects and captions out of the frame text")
    )
    return _numbered(items)


def clip_checklist(
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    speaker: str | None = None,
    timing: bool = False,
    conditions: bool = False,
    lasting: bool = False,
    abilities: bool = False,
    sheet_look: bool = False,
    no_expression: set[str] | None = None,
    record_looks: dict[str, dict[str, Any]] | None = None,
    structured: bool = False,
) -> list[dict[str, Any]] | None:
    """Questions for a shot's clip from the change across the shot, or None.

    ``conditions`` (W0): a visible condition is asked about, at the end of the clip when the
    shot changes it, else throughout.

    ``speaker`` (audio design §6, by eye): the entity whose line the clip speaks. Their mouth
    should move and nobody else's; with no speaker, no mouth should move.

    ``no_expression`` (C-01, PC-12): as in ``keyframe_checklist``, no expression question for these characters.

    ``record_looks`` (D-04, S3-316): as in ``keyframe_checklist``, for each character of the cast still there at the end
    of the clip, asked throughout the clip; the outfit only where the clip's LOOK prints the costume and the shot does
    not change it. ``structured`` asks those questions' structured answers (the check's calibration switch); it changes
    nothing else, and nothing at all without ``record_looks``.
    """
    from app.prompts.rc3_performance_lexicon import describe

    found = _locate(direction_doc, shot_id)
    if not found:
        return None
    graph, index = found
    if sg._stamped(graph):
        # RC4 SA-P4 P4-F.b (QFB-1): the change to the shot's own end comes from the v2 reader (explicitly registered;
        # fails closed until then), never from v1's next-shot state. Unstamped graphs never reach this branch.
        return sg._v2("clip_checklist", direction_doc, shot_id, speaker, timing=timing, conditions=conditions,
                      lasting=lasting, abilities=abilities, sheet_look=sheet_look,
                      **({"no_expression": no_expression} if no_expression else {}),
                      **({"record_looks": record_looks, "structured": structured} if record_looks else {}))
    if record_looks:
        from app.core import rc4_record_check_questions as record_questions

        no_expression = set(no_expression or ()) | record_questions.hidden_ids(record_looks)  # D-04, as the keyframe
    scene = _scene(graph)
    shot = (scene.get("shots") or [])[index]
    states, _ = sg.walk(graph)
    start, end = states[index], states[index + 1]
    if record_looks:
        record_looks = record_questions.follow(record_looks, start, end)  # PV12-F1: held throughout the clip
    names = _names(scene, end)
    name = lambda entity_id: names.get(entity_id) or str(entity_id)  # noqa: E731
    arriving = [e.get("actor") for e in shot.get("events") or [] if e.get("verb") in ("enter", "appear")]
    cast = [i.get("entity_id") for i in shot.get("in_frame") or [] if i.get("entity_id") in start["characters"]]
    cast += [a for a in arriving if a in end["characters"] and a not in cast]

    items = [
        _item("cut", SOFT, "Does the clip cut to a different camera angle or shot partway through?", "no",
              "regenerate as one continuous shot, or split the shot in the plan"),
    ]
    if cast:
        items.append(
            _item("crowd", HARD, f"Does anyone appear other than {', '.join(name(c) for c in cast)}?", "no",
                  "regenerate; nobody else is in the frame")
        )
    else:
        items.append(_item("crowd", HARD, "Does any person appear?", "no", "regenerate; nobody is in the frame"))
    for entity_id in cast:
        who = name(entity_id)
        before, after = start["characters"][entity_id], end["characters"][entity_id]
        if after["present"]:
            items.append(
                _item("cast", HARD, f"Is {who} visible in the clip?", "yes",
                      f"regenerate from the keyframe with {who} in it")
            )
        else:
            items.append(
                _item("cast", SOFT, f"By the end of the clip, has {who} left?", "yes",
                      f"regenerate; {who} leaves during this shot")
            )
            continue
        if after["outfit"] and after["outfit"] != before["outfit"]:
            outfit = _clean(after["outfit"])
            items.append(
                _item("outfit", SOFT, f"At the end of the clip, is {who} wearing {outfit}?", "yes",
                      f"regenerate; {who} ends the shot in {outfit}")
            )
        elif after["outfit"] and (not sheet_look or after.get("outfitChanged")):
            outfit = _clean(after["outfit"])
            items.append(
                _item("outfit", SOFT, f"Does {who} wear {outfit} throughout the clip?", "yes",
                      f"regenerate from a keyframe with {who} in {outfit}")
            )
        for prop_id in dict.fromkeys([*before["holding"], *after["holding"]]):
            prop = _clean(name(prop_id))
            holds = prop_id in after["holding"]
            items.append(
                _item("holding", SOFT, f"At the end of the clip, is {who} holding {prop}?", "yes" if holds else "no",
                      f"regenerate; {who} {'still holds' if holds else 'no longer holds'} {prop} at the end")
            )
        if conditions and after["condition"].strip() and not (sheet_look and sg.is_neutral_condition(after["condition"])):
            condition = _clean(after["condition"])
            if after["condition"] != before["condition"]:
                question = f"At the end of the clip, does {who} visibly show this condition: {condition}?"
                fix = f"regenerate; {who} ends the shot showing: {condition}"
            else:
                question = f"Does {who} visibly show this condition throughout the clip: {condition}?"
                fix = f"regenerate from a keyframe where {who} shows: {condition}"
            items.append(_item("condition", SOFT, question, "yes", fix))
        if after["posture"] != before["posture"]:
            items.append(
                _item("posture", SOFT, f"At the end of the clip, is {who} {after['posture']}?", "yes",
                      f"regenerate; {who} ends the shot {after['posture']}")
            )
        if record_looks and entity_id in record_looks and not (before.get("appearance") or after.get("appearance")):
            # D-04: the approved record's questions, soft, throughout the clip.
            items.extend(record_questions.items(
                entity_id, who, record_looks[entity_id], clip=True, structured=structured, face_asked=False,
                costume=not sg.changes_outfit_from_source(graph, entity_id) and after["outfit"] == before["outfit"]))
    for opening_id, value in end["openings"].items():
        if start["openings"].get(opening_id) != value:
            what = _clean(name(opening_id))
            items.append(
                _item("opening", SOFT, f"At the end of the clip, is {what} {value}?", "yes",
                      f"regenerate; {what} is {value} at the end of the shot")
            )
    for p in shot.get("performances") or []:
        if p.get("entity_id") not in cast or (no_expression and p.get("entity_id") in no_expression):
            continue
        nuance = p.get("end_nuance") or p.get("nuance")
        if not nuance:
            continue
        who = name(p.get("entity_id"))
        cues = describe(nuance, p.get("intensity"))
        items.append(
            _item("expression", SOFT, f"By the end of the clip, does {who} show {cues}?", "yes",
                  f"strengthen the contrast cues for {nuance} and regenerate")
        )
    talkers = [c for c in cast if end["characters"][c]["present"] or start["characters"][c]["present"]]
    if speaker in talkers:
        who = name(speaker)
        items.append(
            _item("mouth", SOFT, f"Does {who}'s mouth move as if speaking?", "yes",
                  f"regenerate with {who} named as the speaker; check the lip-sync report")
        )
        for other in talkers:
            if other != speaker:
                items.append(
                    _item("mouth", SOFT, f"Does {name(other)}'s mouth move as if speaking?", "no",
                          f"regenerate with every mouth but {who}'s closed (mouth rules)")
                )
    elif talkers:
        items.append(
            _item("mouth", SOFT, "Does anyone's mouth move as if speaking?", "no",
                  "regenerate with every mouth closed (mouth rules); nobody speaks in this shot")
        )
    if lasting:
        # W5: the shot's lasting states hold through the clip.
        items.extend(_lasting_items(direction_doc, shot_id, cast, name, clip=True))
    if abilities:
        # W7: an ability used in the shot shows with its look.
        items.extend(_ability_items(direction_doc, shot_id, cast, name, clip=True))
    items.append(
        _item("text", SOFT, f"Does any {_LETTERING} appear?", "no",
              "redraw the keyframe without lettering, then regenerate")
    )
    if timing:
        # Batch 17 (intent rc3-foley-has-no-timing): when each sound-making event happens.
        from app.core.rc3_sound_plan import FOLEY_VERBS

        for i, event in enumerate(shot.get("events") or []):
            if event.get("verb") not in FOLEY_VERBS:
                continue
            sentence = sg._event_sentence(event, names, scene).rstrip(".")
            item = _item("timing", SOFT, f"Does this happen in the clip: {sentence}? If it does, give the second "
                         "it happens in seconds.", "yes", "regenerate; the planned action does not happen in the clip")
            item["event"] = f"{shot_id}#{i}"
            items.append(item)
    return _numbered(items)


def with_sound_questions(items: list[dict[str, Any]], shot_id: str, sounds: list[dict[str, str]]) -> list[dict[str, Any]]:
    """The checklist and one question for each blow the shot is to sound of (``rc4_sound_plan.questions``): when it happens in the
    clip. Its answer is no verdict on the clip (``ask_only``)."""
    more = [{**_item("sound", SOFT, f"Does this happen in the clip: {s['what']}? If it does, give the second it happens in seconds, "
                     "to a tenth.", "yes", ""), "event": f"{shot_id}~{s['kind']}", "ask_only": True} for s in sounds]
    return [*items, *({"id": f"s{i + 1}", **item} for i, item in enumerate(more))]


def payload(
    media: str, items: list[dict[str, Any]], reference_names: list[str], structured: bool = False
) -> dict[str, Any]:
    """The user payload: the questions without their expected answers, and what each image is.

    ``structured`` (audit P2.3): a question that asks for a structured answer says which (``report``).
    """
    return {
        "media": media,
        "references": [{"image": i + 1, "name": n} for i, n in enumerate(reference_names)],
        "checked": f"attachment {len(reference_names) + 1}",
        "questions": [
            {"id": it["id"], "question": it["question"], **({"report": it["report"]} if structured and it.get("report") else {})}
            for it in items
        ],
    }


HAIR_COLOUR_ANSWERS = ("black", "brown", "blonde", "light", "red", "other", "unsure")
HAIR_LENGTH_ANSWERS = ("long", "medium", "short", "unsure")


def reply_schema(structured: bool = False) -> dict[str, Any]:
    schema = _reply_schema()
    if structured:
        # Audit P2.3 (VIS-19): what the model counted and saw, compared in code (see ``judge``).
        schema["properties"]["answers"]["items"]["properties"].update(
            {
                "count": {"type": "integer", "minimum": 0},
                "hair_colour": {"type": "string", "enum": list(HAIR_COLOUR_ANSWERS)},
                "hair_length": {"type": "string", "enum": list(HAIR_LENGTH_ANSWERS)},
                "garments": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
            }
        )
    return schema


def _reply_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["answers"],
        "properties": {
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "answer", "seen"],
                    "properties": {
                        "id": {"type": "string"},
                        "answer": {"type": "string", "enum": list(ANSWERS)},
                        "seen": {"type": "string"},
                        # Batch 17: for a timing question, when it happens (seconds from the start).
                        "seconds": {"type": "number"},
                    },
                },
            }
        },
    }


def reply_errors(reply: Any, structured: bool = False) -> list[str]:
    from jsonschema import Draft202012Validator

    return [
        "SCHEMA:" + str(e.json_path) for e in Draft202012Validator(reply_schema(structured)).iter_errors(reply)
    ]


# Audit P2.3 (VIS-19): garment families the card and the model's three garments are compared on.
_GARMENTS = {
    "top": ("shirt", "blouse", "tee", "top", "sweater", "hoodie", "knit", "jumper", "sweatshirt", "tshirt", "pullover",
            "shirts", "셔츠", "블라우스", "티셔츠",
            "니트", "스웨터", "후드"),
    "outer": ("jacket", "blazer", "coat", "parka", "cardigan", "windbreaker", "overcoat", "raincoat", "trenchcoat",
              "재킷", "자켓", "코트", "점퍼",
              "가디건", "카디건"),
    "dress": ("dress", "gown", "원피스", "드레스"),
    "skirt": ("skirt", "치마", "스커트"),
    "trousers": ("trousers", "pants", "jeans", "slacks", "shorts", "바지", "청바지", "반바지"),
    "uniform": ("uniform", "교복", "제복"),
    "suit": ("suit", "tuxedo", "정장", "양복"),
    "traditional": ("hanbok", "robe", "kimono", "한복", "도포"),
    "armour": ("armor", "armour", "갑옷"),
}


def garment_families(text: str) -> set[str]:
    return _hair_marks(text, _GARMENTS)


def _opposite(expect: str) -> str:
    return "no" if expect == "yes" else "yes"


def _structured_value(it: dict[str, Any], answer: dict[str, Any], value: Any) -> Any:
    """Audit P2.3: the model's structured answer, compared in code, decides or overrules."""
    report = it.get("report")
    if report == "count" and isinstance(answer.get("count"), int) and it.get("count") is not None:
        return it["expect"] if answer["count"] == it["count"] else _opposite(it["expect"])
    if value != it["expect"] or it["expect"] != "yes":
        return value
    if report == "hair" and it.get("hair"):
        for table, field in ((_HAIR_COLOURS, "hair_colour"), (_HAIR_LENGTHS, "hair_length")):
            want, got = _hair_marks(it["hair"], table), answer.get(field)
            if want and got in table and got not in want:
                return "no"
    if report == "garments" and it.get("costume"):
        want = garment_families(it["costume"])
        got = garment_families(" ; ".join(str(g) for g in answer.get("garments") or []))
        if want and got and not want & got:
            return "no"
    return value


def _crowd_correction(it: dict[str, Any], answer: dict[str, Any]) -> str:
    """Audit P2.3 (VIS-19): too many people → remove the extra; too few → add who is missing."""
    seen = answer.get("count") if isinstance(answer.get("count"), int) else seen_people(answer.get("seen"))
    want, names = it.get("count"), it.get("names") or []
    if seen is None or want is None or seen == want:
        return it["correction"]
    if seen > want:
        if not names:
            return "redraw the keyframe with nobody in the frame; remove every person"
        return f"redraw the keyframe with only {', '.join(names)} in the frame; remove the extra person"
    return f"redraw the keyframe with all of {', '.join(names)} in the frame, each as on their sheet; nobody else"


def judge(items: list[dict[str, Any]], reply: dict[str, Any] | None, structured: bool = False) -> dict[str, Any]:
    """``{level, findings, asked, passed, unsure, unanswered}``; level is ok, soft or hard.

    ``structured`` (audit P2.3): structured answers decide in code, a crowd correction says which
    way the count is off, and an unsure or missing answer to a hard question is a soft finding.
    """
    answers = {a.get("id"): a for a in (reply or {}).get("answers") or [] if isinstance(a, dict)}
    findings = []
    counts = {"passed": 0, "unsure": 0, "unanswered": 0}
    for it in items:
        if it.get("ask_only"):
            continue
        answer = answers.get(it["id"]) or {}
        value = answer.get("answer")
        if structured:
            value = _structured_value(it, answer, value)
        counted = structured and isinstance(answer.get("count"), int)
        if value == it["expect"] and it.get("count") is not None and not counted:
            # A "yes" to "exactly N people?" with another number in what it saw is a "no".
            seen = seen_people(answer.get("seen"))
            if seen is not None and seen != it["count"]:
                value = "no" if it["expect"] == "yes" else "yes"
        if value == "yes" == it["expect"] and it.get("hair") and hair_contradicts(it["hair"], answer.get("seen") or ""):
            # "Yes, matches the sheet (long straight black hair)" while seeing "short, wavy, black hair".
            value = "no"
        if value not in ANSWERS:
            counts["unanswered"] += 1
        elif value == "unsure":
            counts["unsure"] += 1
        elif value == it["expect"]:
            counts["passed"] += 1
        else:
            correction = it["correction"]
            if structured and it.get("kind") == "crowd":
                correction = _crowd_correction(it, answer)
            findings.append(
                {
                    "id": it["id"],
                    "kind": it["kind"],
                    "severity": it["severity"],
                    "question": it["question"],
                    "expected": it["expect"],
                    "seen": (answer.get("seen") or "").strip() or value,
                    "correction": correction,
                }
            )
            continue
        if structured and value != it["expect"] and it["severity"] == HARD and not it.get("unsure_ok"):
            # A hard question the model could not answer is shown, never acted on.
            findings.append(
                {
                    "id": it["id"],
                    "kind": it["kind"],
                    "severity": SOFT,
                    "unsure": True,
                    "question": it["question"],
                    "expected": it["expect"],
                    "seen": (answer.get("seen") or "").strip() or (value if value in ANSWERS else "no answer"),
                    "correction": it["correction"],
                }
            )
    return {"level": level_of(findings), "findings": findings, "asked": sum(not it.get("ask_only") for it in items), **counts}


def level_of(findings: list[dict[str, Any]]) -> str:
    return "hard" if any(f["severity"] == HARD for f in findings) else "soft" if findings else "ok"


def image_mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


# --- Calibration (design §11.3): PD labels against the model, per check kind ---------------

# D-03 (master plan M10, S3-408 prep; contract K-7): what a calibration measured. κ is a property of one vision model
# answering one prompt version; a record made for another model or prompt says nothing about the current check.
# Stored check field -> calibration CSV column.
CALIBRATION_STAMP_COLUMNS = {"check_model": "model", "prompt_id": "promptId", "prompt_version": "promptVersion"}
CALIBRATION_STAMP_FIELDS = tuple(CALIBRATION_STAMP_COLUMNS.values())


def calibration_rows(media: str, shot_id: str, check: dict[str, Any] | None) -> list[dict[str, str]]:
    """One row per answered question of a stored check, with an empty ``pd`` column.

    ``model`` is pass or fail (the model's answer against the plan); the PD writes pass or fail
    in ``pd`` for what the image or clip really shows. Unsure and unanswered items are left out.

    D-03 (S3-408 prep): each row also says which model and prompt version answered it (``check_model``,
    ``prompt_id``, ``prompt_version``, from the stored check), so a calibration is stamped with what it calibrated.
    """
    if not check or not check.get("items"):
        return []
    stamp = {column: str(check.get(field) or "") for column, field in CALIBRATION_STAMP_COLUMNS.items()}
    answers = {a.get("id"): a for a in check.get("answers") or [] if isinstance(a, dict)}
    rows = []
    for it in check["items"]:
        answer = answers.get(it.get("id")) or {}
        if answer.get("answer") not in ("yes", "no") or it.get("ask_only"):
            continue
        rows.append(
            {
                "media": media,
                "shot_id": shot_id,
                "id": it.get("id", ""),
                "kind": it.get("kind", ""),
                "question": it.get("question", ""),
                "expected": it.get("expect", ""),
                "answer": answer["answer"],
                "seen": answer.get("seen") or "",
                "model": "pass" if answer["answer"] == it.get("expect") else "fail",
                "pd": "",
                **stamp,
            }
        )
    return rows


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's κ between two labellings, or None without pairs."""
    n = len(pairs)
    if not n:
        return None
    labels = {x for pair in pairs for x in pair}
    observed = sum(a == b for a, b in pairs) / n
    expected = sum(
        (sum(a == label for a, _ in pairs) / n) * (sum(b == label for _, b in pairs) / n) for label in labels
    )
    if expected == 1:
        return 1.0 if observed == 1 else 0.0
    return (observed - expected) / (1 - expected)


def score_rows(rows: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Per check kind: labelled items, κ, and whether the kind is ready to block."""
    by_kind: dict[str, list[tuple[str, str]]] = {}
    for row in rows:
        pd = (row.get("pd") or "").strip().lower()
        if pd not in ("pass", "fail"):
            continue
        by_kind.setdefault(row.get("kind") or "", []).append((row.get("model") or "", pd))
    out = {}
    for kind, pairs in sorted(by_kind.items()):
        kappa = cohen_kappa(pairs)
        out[kind] = {
            "n": len(pairs),
            "kappa": None if kappa is None else round(kappa, 3),
            "ready": kappa is not None and len(pairs) >= CALIBRATION_MIN_ITEMS and kappa >= KAPPA_READY,
        }
    return out


def calibration_stamp(rows: list[dict[str, str]]) -> tuple[dict[str, str] | None, str | None]:
    """D-03: the one model and prompt version every PD-labelled row was answered with, as ``(stamp, None)``; or
    ``(None, reason)`` when there is no labelled row, the rows mix versions, or a row does not say."""
    labelled = [r for r in rows if (r.get("pd") or "").strip().lower() in ("pass", "fail")]
    if not labelled:
        return None, "no PD-labelled rows"
    seen = {tuple((r.get(column) or "").strip() for column in CALIBRATION_STAMP_COLUMNS) for r in labelled}
    if len(seen) != 1:
        return None, f"the labelled rows were answered by {len(seen)} model / prompt versions: {sorted(seen)}"
    stamp = dict(zip(CALIBRATION_STAMP_FIELDS, seen.pop(), strict=True))
    missing = [field for field in CALIBRATION_STAMP_FIELDS if not stamp[field]]
    if missing:
        return None, f"the labelled rows do not say which {', '.join(missing)} answered them (export them again)"
    return stamp, None


def calibration_mismatch(calibration: dict[str, Any] | None, expected: dict[str, Any]) -> str | None:
    """D-03: why ``calibration`` may not decide for checks made as ``expected`` (model, prompt id and version), or
    None when it may. Fails closed: no record, no kinds, no stamp or any difference is a reason."""
    if not calibration:
        return "no calibration record"
    if not calibration.get("kinds"):
        return "the calibration record is empty"
    stamp = calibration.get("stamp")
    if not isinstance(stamp, dict):
        return "the calibration record does not say which model and prompt version it calibrated"
    for field in CALIBRATION_STAMP_FIELDS:
        if not expected.get(field):
            return f"the current check has no {field}"
        if stamp.get(field) != expected.get(field):
            return f"calibrated for {field} {stamp.get(field)!r}; the check now uses {expected.get(field)!r}"
    return None


def kind_ready(score: dict[str, Any] | None) -> bool:
    """A kind the record marks ready and whose numbers bear it out (at least ``CALIBRATION_MIN_ITEMS`` labels and
    κ ≥ ``KAPPA_READY``), so a hand-edited ``ready`` alone never lets a kind act."""
    score = score or {}
    n, kappa = score.get("n"), score.get("kappa")
    return (
        score.get("ready") is True
        and isinstance(n, int) and not isinstance(n, bool) and n >= CALIBRATION_MIN_ITEMS
        and isinstance(kappa, (int, float)) and not isinstance(kappa, bool) and kappa >= KAPPA_READY
    )


# --- Batch 15 (intent rc3-failed-checks-need-a-person-to-act): act on calibrated kinds ------


def redraw_kinds(raw: str | None) -> set[str]:
    """The check kinds allowed to act (comma list from settings); empty = none act."""
    return {k.strip() for k in (raw or "").split(",") if k.strip()}


def acting_kinds(
    configured: set[str], calibration: dict[str, Any] | None, *, expected: dict[str, Any]
) -> set[str]:
    """Audit P2.3: the configured redraw kinds that the stored calibration marks ready (κ ≥ 0.6 on
    at least 50 PD-labelled items). No calibration, no acting kind.

    D-03: only a calibration stamped with the model and prompt version the check uses now (``expected``) counts; an
    empty, unstamped or mismatched record lets no kind act (``calibration_mismatch`` says why)."""
    if calibration_mismatch(calibration, expected) is not None:
        return set()
    scores = calibration.get("kinds") or {}  # type: ignore[union-attr]
    return {k for k in configured if kind_ready(scores.get(k))}


def blocking_findings(
    check: dict[str, Any] | None, kinds: set[str], guard: bool = False
) -> list[dict[str, Any]]:
    """Hard findings of a kind calibrated to act (design §11.1: extra or missing people, text).

    12-18 (story severity, ``guard``: the caller passes ``rc4_qa_story_severity_enabled``; this module reads no
    settings, test_rc3_derived): a finding whose ``likelySource``
    is upstream (the Direction, the storyboard, the reference delivery or the prompt already says the wrong thing)
    never redraws: the same instructions would be paid for again. With the switch off (review 12) every hard finding
    of an acting kind acts as before, also one stored while the switch was on."""
    if not check or not kinds:
        return []
    return [f for f in check.get("findings") or [] if f.get("severity") == HARD and f.get("kind") in kinds
            and not (guard and f.get("likelySource") in UPSTREAM_SOURCES)]


def story_broken(check: dict[str, Any] | None) -> str | None:
    """The question a kept picture fails so plainly that the shots after it would go on from a wrong one: hard, answered
    (never "unsure"), and critical to the story or one of the planned place's (a door, a landmark, a face kept hidden).
    None when there is none."""
    for f in (check or {}).get("findings") or []:
        if f.get("severity") == HARD and not f.get("unsure") and (
                f.get("kind") == "place_plan" or impact_of(f) == (STORY, CRITICAL)):
            return str(f.get("question") or f.get("kind"))
    return None


def correction_block(corrections: list[str]) -> str:
    """What a redraw is told about the draw before it."""
    lines = ["CORRECTION (the previous draw failed the plan check; fix exactly this):"]
    lines += [f"- {c.rstrip('.')}." for c in corrections]
    return "\n".join(lines)



# --- 12-18: story severity, separate from how good the picture looks (``rc4_qa_story_severity_enabled``) ----------
#
# HARD/SOFT says whether a finding may act; ``impact`` says how much it breaks the story (or, for ``dimension``
# "picture", the picture). A beautiful but wrong picture is never "ok": a critical story finding is shown hard, stands
# unless the escalation answers that very question as planned, and sends the frame to the owner (or to a redraw where
# the calibrated kinds already allow one, and the instruction itself was not already wrong).

CRITICAL = "critical"
MAJOR = "major"
MINOR = "minor"
ACCEPTABLE = "acceptable"
IMPACTS = (CRITICAL, MAJOR, MINOR, ACCEPTABLE)  # worst first
STORY = "story"
PICTURE = "picture"
UNVERIFIED = "unverified"  # a critical question answered unsure or not at all: never a pass
NOT_CHECKED = "unchecked"  # review 10: the check could not run: never "OK"

# Where a critical or major finding most likely comes from. Every source but ``image`` is upstream of the draw: the
# instruction already says the wrong thing (or the reference was never sent), so the same draw would fail again.
SOURCE_DIRECTION = "direction"
SOURCE_STORYBOARD = "storyboard"
SOURCE_REFERENCE = "reference_delivery"
SOURCE_PROMPT = "prompt"
SOURCE_IMAGE = "image"
SOURCES = (SOURCE_DIRECTION, SOURCE_STORYBOARD, SOURCE_REFERENCE, SOURCE_PROMPT, SOURCE_IMAGE)
UPSTREAM_SOURCES = frozenset((SOURCE_DIRECTION, SOURCE_STORYBOARD, SOURCE_REFERENCE, SOURCE_PROMPT))

# Batch 6 check kinds → (dimension, impact). Context rules in ``impact_of`` refine ``identity`` and ``place``.
KIND_IMPACT: dict[str, tuple[str, str]] = {
    # critical: wrong identity, wrong place, wrong side of a door, an essential action missing or reversed, an
    # important object in the wrong state
    "crowd": (STORY, CRITICAL), "cast": (STORY, CRITICAL), "absent": (STORY, CRITICAL),
    "identity": (STORY, CRITICAL), "place": (STORY, CRITICAL), "opening": (STORY, CRITICAL),
    "side": (STORY, CRITICAL), "destroyed": (STORY, CRITICAL), "timing": (STORY, CRITICAL),
    "record_hair": (STORY, CRITICAL),
    # major: an object in the wrong hand, a position or expression that contradicts the moment, a required reference
    # not followed
    "holding": (STORY, MAJOR), "screen": (STORY, MAJOR), "expression": (STORY, MAJOR), "outfit": (STORY, MAJOR),
    "condition": (STORY, MAJOR), "posture": (STORY, MAJOR), "lasting": (STORY, MAJOR),
    "lasting_place": (STORY, MAJOR), "ability": (STORY, MAJOR), "mouth": (STORY, MAJOR), "edge": (STORY, MAJOR),
    "story": (STORY, MAJOR), "record_outfit": (STORY, MAJOR), "record_marks": (STORY, MAJOR),
    "record_face_hidden": (STORY, MAJOR),
    # the picture itself: lettering or a comic's effect marks drawn in, a clip that cuts
    "text": (PICTURE, MAJOR), "cut": (PICTURE, MAJOR), "effects": (PICTURE, MAJOR),
    "natural": (PICTURE, MAJOR),
}
# A kind no table knows is a story problem of unknown weight: major, never minor (a wrong picture is never "fine").
UNKNOWN_IMPACT = (STORY, MAJOR)

# The place questions' own openings (this module's ``keyframe_checklist`` and the v2 reader write them).
_PLACE_INVENTED = ("This place has these fixed elements:", "Compare the place with the image labelled")
_PLACE_DOOR_LOOK = "If a door of this place is visible"


def impact_of(item: dict[str, Any] | None, kind: str | None = None) -> tuple[str, str]:
    """``(dimension, impact)`` of a question by its kind and context. An item may say its own (``dimension``,
    ``impact``). ``identity``: a face that should stay hidden is a reference not followed (major); hair or costume is
    who the person is (critical). ``place``: an invented door, window or furniture is the wrong place (critical); a door
    that does not look like the place card's (a card read from a picture, not an approved fact) is major; layout, scale
    and what shows through a doorway (the world model's questions) are background placement (minor)."""
    item = item or {}
    kind = str(kind or item.get("kind") or "")
    if item.get("impact") in IMPACTS and item.get("dimension") in (STORY, PICTURE):
        return item["dimension"], item["impact"]
    question = str(item.get("question") or "")
    if kind == "identity" and "face hidden" in question.lower():
        return STORY, MAJOR
    if kind == "place":
        if question.startswith(_PLACE_INVENTED):
            return STORY, CRITICAL
        if question.startswith(_PLACE_DOOR_LOOK):
            return STORY, MAJOR
        return STORY, MINOR
    return KIND_IMPACT.get(kind, UNKNOWN_IMPACT)


def worst(impacts: list[str]) -> str:
    """The worst of ``impacts`` (``IMPACTS`` order); ``acceptable`` when there is none."""
    return next((i for i in IMPACTS if i in impacts), ACCEPTABLE)


# --- likely source: does the instruction itself already say the wrong thing? ---------------------------------------

_SENTENCE = re.compile(r"[.\n;!?]+")
_OPEN_WORDS = ("open", "opens", "opened", "ajar", "열린", "열려", "열어", "열림", "연다", "열고")
_CLOSED_WORDS = ("closed", "closes", "shut", "shuts", "locked", "닫힌", "닫혀", "닫아", "닫힘", "닫는다", "닫고", "잠긴",
                 "잠겨")
_CLAUSE = re.compile(r"[,:—–]|\bbut\b|\bwhile\b|\bthough\b|지만|는데")
_ARTICLE = r"(?:^|(?<![a-z])(?:the|a|an|this|that|its|his|her|their|our|my|your)\s+)"
# A person's place on the screen, never a hand, a side of the body or a direction they face
_SCREEN_SIDE = re.compile(r"\bscreen[- ](left|right)\b|\bframe[- ](left|right)\b|\b(?:on|at|to) the (left|right)"
                          r"(?!\s*(?:hand|arm|leg|foot|shoulder|eye|ear|cheek|wrist))\b|\b(left|right) (?:side of the "
                          r"(?:frame|image|picture|screen)|half|of (?:the )?frame)\b|화면 (왼|오른)쪽", re.I)
_STATE_OF = re.compile(r"^Is (?:the )?(?P<what>.+?) (?P<value>open|closed|ajar|shut|locked)\?$", re.I)
_WHO = re.compile(r"^(?:Is|Does|By the end of the clip, does|At the end of the clip, is|During the clip, does) "
                  r"(?P<who>[^?':,]+?)(?:'s\b| on the | holding | wearing | wears? | looks? | visible| shows?\b| uses? |"
                  r" stays? | ha(?:s|ve) )", re.I)
_SIDE_OF = re.compile(r" on the (left|right) half of the image\?$")
_LETTERING_ASKED = re.compile(r"\b(?:caption|speech bubble|sound[- ]effect text|onomatopoeia|written text|text reading|"
                              r"lettering|title card|subtitle)s?\b", re.I)
# A sentence that forbids or denies something (the no-lettering rule itself: "No lettering anywhere in the picture: no
# captions, speech bubbles …") never asks for it. English and Korean.
_FORBIDS = re.compile(r"\b(?:no|not|never|nor|without|avoid|none|free of|leave out|remove|don't|do not|must not|"
                      r"isn't|aren't|doesn't|won't)\b|n't\b|없|금지|않|말 것|말고|빼", re.I)


def _sentences(text: str | None) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(str(text or "")) if s.strip()]


def _has(sentence: str, words: tuple[str, ...] | list[str]) -> bool:
    low = sentence.lower()
    return any(re.search(rf"(?<![a-z]){re.escape(w.lower())}(?![a-z])", low) for w in words)


def _clauses(sentence: str) -> list[str]:
    return [c.strip() for c in _CLAUSE.split(sentence) if c.strip()]


def _says(clause: str, words: tuple[str, ...] | list[str]) -> bool:
    """``clause`` says one of ``words`` and does not deny it ("is not closed", "닫혀 있지 않다", "does not open yet")."""
    return _has(clause, words) and not _FORBIDS.search(clause)


def _names_opening(clause: str, label: str) -> bool:
    """The clause names this very opening: its whole label ("front door"), never another one ("the bathroom door");
    a one-word label ("door") only with nothing but an article before it; a Korean label as written."""
    label = re.sub(r"^(?:the|a|an)\s+", "", label.strip(), flags=re.I)
    if not label:
        return False
    if not label.isascii():
        return label in clause
    words = label.split()
    if len(words) > 1:
        return re.search(rf"(?<![a-z]){re.escape(label.lower())}(?![a-z])", clause.lower()) is not None
    return re.search(rf"{_ARTICLE}{re.escape(label.lower())}(?![a-z])", clause.lower()) is not None


def who_of(item: dict[str, Any] | None) -> str | None:
    """The person a question is about, from its own words ("Is Mira's hair …", "Is Mira holding …"), or None."""
    m = _WHO.match(str((item or {}).get("question") or ""))
    who = m.group("who").strip() if m else ""
    # review 9: a name is a few words; anything longer was read past the name (unsure: no person, no source rule)
    return who if who and len(who.split()) <= 4 else None


def contradicts(item: dict[str, Any] | None, text: str | None) -> bool:
    """True when ``text`` (an instruction) already says the opposite of the question's planned answer. Only plain
    cases are read, sentence by sentence, from the question's own words: a door said to be in the other state, a person
    put on the other screen side, hair words of another colour or length, lettering asked for. Anything else is False
    (the instruction is taken to be right, so the picture is the likely source)."""
    item = item or {}
    if not text:
        return False
    question, kind, sentences = str(item.get("question") or ""), str(item.get("kind") or ""), _sentences(text)
    if kind == "opening":
        m = _STATE_OF.match(question)
        if not m:
            return False
        closed = m.group("value").lower() in ("closed", "shut", "locked")
        right, wrong = (_CLOSED_WORDS, _OPEN_WORDS) if closed else (_OPEN_WORDS, _CLOSED_WORDS)
        # review 8: this very opening, said (not denied) to be in the other state, in one clause; anything unsure: no
        return any(_names_opening(c, m.group("what")) and _says(c, wrong) and not _says(c, right)
                   for s in sentences for c in _clauses(s))
    if kind == "screen":
        m, who = _SIDE_OF.search(question), who_of(item)
        if not m or not who:
            return False
        for s in sentences:
            for c in _clauses(s):
                if who.lower() not in c.lower() or _FORBIDS.search(c):
                    continue
                sides = {next(g for g in p.groups() if g) for p in _SCREEN_SIDE.finditer(c)}
                sides = {"left" if x in ("left", "왼") else "right" for x in sides}
                if sides == {"right" if m.group(1) == "left" else "left"}:
                    return True
        return False
    if item.get("hair"):
        who = who_of(item)
        return any(who and who.lower() in s.lower() and hair_contradicts(item["hair"], s) for s in sentences)
    if kind == "text":
        return any(_LETTERING_ASKED.search(s) and not _FORBIDS.search(s) for s in sentences)
    return False


def likely_source(finding: dict[str, Any], item: dict[str, Any] | None, *, direction: str | None = None,
                  storyboard: str | None = None, prompt: str | None = None,
                  references: list[str] | None = None) -> str:
    """Where a finding most likely comes from, by simple rules, first match wins:

    1. ``reference_delivery``: an identity question about a person no reference picture was sent for (``references``,
       the labels of the pictures sent; None: not known, rule skipped);
    2. ``direction``: the Direction's own text for the shot (its staging) already says the wrong thing;
    3. ``storyboard``: the storyboard's shot prompt already says it;
    4. ``prompt``: only the text sent to the image model (the blocks added to the storyboard prompt) says it;
    5. ``image``: the instruction is right (or says nothing against it): the picture is wrong.

    Every source but ``image`` is upstream: redrawing the same instructions would pay for the same mistake."""
    kind = str(finding.get("kind") or (item or {}).get("kind") or "")
    if references is not None and (kind == "identity" or kind in ("record_hair", "record_outfit")):
        who = who_of(item)
        if who and not any(str(label).lower().startswith(who.lower()) for label in references):
            return SOURCE_REFERENCE
    for source, text in ((SOURCE_DIRECTION, direction), (SOURCE_STORYBOARD, storyboard), (SOURCE_PROMPT, prompt)):
        if contradicts(item, text):
            return source
    return SOURCE_IMAGE


def grade(items: list[dict[str, Any]], verdict: dict[str, Any], reply: dict[str, Any] | None, *,
          texts: dict[str, str | None] | None = None, references: list[str] | None = None) -> dict[str, Any]:
    """12-18: each finding of ``judge``'s verdict gets ``impact`` and ``dimension``; a critical story finding is shown
    hard (``raisedFrom`` soft: never soft or ok); a critical or major one gets ``likelySource`` (``texts``: the
    ``direction``, ``storyboard`` and ``prompt`` text of the draw; ``references``: the labels of the pictures sent). A
    critical story question answered unsure or not at all becomes an ``unverified`` finding (soft: nothing to redraw
    on, but never a pass), unless it may be unsure (``unsure_ok``). Changes ``verdict`` in place and returns it."""
    texts = texts or {}
    by_id = {it["id"]: it for it in items}
    answers = {a.get("id"): a for a in (reply or {}).get("answers") or [] if isinstance(a, dict)}
    found = {f["id"] for f in verdict["findings"]}
    for f in verdict["findings"]:
        item = by_id.get(f["id"]) or {}
        f["dimension"], f["impact"] = impact_of(item, f.get("kind"))
        if f.get("unsure"):  # nothing seen wrong: only a critical story question left open matters (unverified)
            if f["dimension"] == STORY and f["impact"] == CRITICAL:
                f["unverified"] = True
            continue
        if f["dimension"] == STORY and f["impact"] == CRITICAL and f.get("severity") != HARD:
            f["raisedFrom"], f["severity"] = f.get("severity"), HARD
        if f["impact"] in (CRITICAL, MAJOR):
            f["likelySource"] = likely_source(f, item, direction=texts.get("direction"),
                                              storyboard=texts.get("storyboard"), prompt=texts.get("prompt"),
                                              references=references)
    for it in items:
        dimension, impact = impact_of(it)
        if it["id"] in found or dimension != STORY or impact != CRITICAL or it.get("unsure_ok"):
            continue
        answer = answers.get(it["id"]) or {}
        # review 11: the structured answer decides as in ``judge`` (a crowd question answered with its count alone)
        value = _structured_value(it, answer, answer.get("answer"))
        if value in ("yes", "no"):
            continue
        verdict["findings"].append({
            "id": it["id"], "kind": it["kind"], "severity": SOFT, "unsure": True, "unverified": True,
            "question": it["question"], "expected": it["expect"],
            "seen": (answer.get("seen") or "").strip() or (value if value in ANSWERS else "no answer"),
            "correction": it["correction"], "dimension": STORY, "impact": CRITICAL})
    order = {it["id"]: n for n, it in enumerate(items)}
    verdict["findings"].sort(key=lambda f: order.get(f["id"], len(order)))
    verdict["level"] = level_of(verdict["findings"])
    return verdict


def overrules(item: dict[str, Any], answer: dict[str, Any] | None) -> bool:
    """12-18: the escalation clearly overrules a critical finding only by answering that question as planned (a
    structured answer compared in code, as ``judge`` does); unsure, missing or another answer keeps it."""
    answer = answer or {}
    value = _structured_value(item, answer, answer.get("answer"))
    return value in ("yes", "no") and value == item["expect"]


def not_checked_summary() -> dict[str, Any]:
    """Review 10: the story verdict of a check that could not run (an error, no key, too large, nothing answered):
    not checked, so the owner looks; never "acceptable"."""
    return {"storySeverity": NOT_CHECKED, "storyReview": True, "storyUnverified": [], "pictureNotes": []}


def story_summary(findings: list[dict[str, Any]]) -> dict[str, Any]:
    """The frame's story verdict, apart from the picture: ``storySeverity`` (the worst standing story finding's impact,
    ``unverified`` when only a critical question could not be confirmed, ``acceptable`` with none), ``storyReview``
    (the owner must look: a critical finding or an unverified critical question), ``storyUnverified`` (those questions'
    ids) and ``pictureNotes`` (the picture's own findings, never mixed into the story verdict). An overruled finding
    (``overruledBy``) counts for neither."""
    standing = [f for f in findings if not f.get("overruledBy")]
    story = [f for f in standing if f.get("dimension") == STORY and not f.get("unsure")]
    unverified = [str(f["id"]) for f in standing if f.get("unverified")]
    severity = worst([str(f.get("impact")) for f in story])
    if severity != CRITICAL and unverified:
        severity = UNVERIFIED
    return {
        "storySeverity": severity,
        "storyReview": severity in (CRITICAL, UNVERIFIED),
        "storyUnverified": unverified,
        "pictureNotes": [{k: f.get(k) for k in ("id", "kind", "impact", "seen", "correction", "likelySource")
                          if f.get(k) is not None} for f in standing if f.get("dimension") == PICTURE],
    }


def event_times(check: dict[str, Any] | None, kind: str = "timing") -> dict[str, float]:
    """Batch 17: ``{"SHOT#i": seconds}`` for each timing question answered yes with a time. ``kind="sound"``: ``{"SHOT~kind":
    seconds}`` of the sound plan's questions."""
    if not check:
        return {}
    answers = {a.get("id"): a for a in check.get("answers") or [] if isinstance(a, dict)}
    out: dict[str, float] = {}
    for it in check.get("items") or []:
        if it.get("kind") != kind or not it.get("event"):
            continue
        answer = answers.get(it.get("id")) or {}
        seconds = answer.get("seconds")
        if answer.get("answer") == "yes" and isinstance(seconds, (int, float)) and seconds >= 0:
            out[it["event"]] = float(seconds)
    return out
