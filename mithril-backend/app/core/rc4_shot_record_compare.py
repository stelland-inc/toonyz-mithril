"""The shadow shot record (``rc4_shot_record_v2``) against what was really sent: the keyframe request (its ``shotSpec``,
``worldModel`` and ``sentPrompt``), the clip request (its ``sentPrompt``) and the 06 text (``providerPrompt``).

For each fact of each shot one row: the record's value, the request's value, whether they agree, whether a difference
means anything, why it is there, and whether a person must decide. A request that was not made, or that does not keep the
fact, is ``NOT_AVAILABLE``: nothing is compared that was not there. A difference the code of the time explains (the request
was built before a change the record already has) is said so, with the commit.

Offline only: nothing in the app reads it. Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.core import rc3_dialogue, rc3_input_images, rc3_step4_words
from app.core import rc4_shot_record_v2 as v2
from app.core.rc3_handoff_carry import AJAR_GLOSS
from app.core.rc3_scene_graph import HIDDEN_FACE_CUE

AGREE, DIFFER, NOT_AVAILABLE = "AGREE", "DIFFER", "NOT_AVAILABLE"
KEYFRAME, CLIP, VIDEO_TEXT = "keyframe", "clip", "06"

# Changes of the code that a request built before them lacks: (commit, its time in UTC, what it changed, the fact). Each was
# checked against the commit's diff (``git show``) and, for the camera, by planning the shot again with the code before it.
TIMELINE = (
    ("2f7e6e965", "2026-12-19T02:01:26Z", "the request says each fact once and opens with a SHOT line", "size"),
    ("54468d65e", "2026-12-19T02:48:09Z", "the Direction's entry_state and composition are sent word for word", "words"),
    ("54468d65e", "2026-12-19T02:48:09Z", "a Step 3 object the shot's words neither list nor name leaves the spec "
     "(rc3_step4_words.directed_spec)", "unnamed"),
    ("8203226c4", "2026-12-19T11:57:42Z", "for written acting the stock face cues are not sent: the feeling is named",
     "expression"),
    ("b5008738c", "2026-12-19T20:31:52Z", "the spec says faceShown for a face that shows", "faces"),
    ("10dbed273", "2026-12-19T22:33:15Z", "a door the words have half open is drawn half open", "door"),
    ("10dbed273", "2026-12-19T22:33:15Z", "whoever has a foot in a door's gap stands at it, so the camera is planned again",
     "camera"),
)

_SIZE_WORDS = {"ECU": "extreme close-up", "CU": "close-up", "MCU": "medium close-up", "MS": "medium shot",
               "MLS": "medium long shot", "WS": "wide shot", "EWS": "extreme wide shot"}
_STORY = "STORY OF THIS CLIP"


def door_line(text: str, door: str) -> str | None:
    """How the request's own door line has ``door`` at the start: ``narrow``, ``half``, ``open``, ``closed``; None when no
    line of the request says it (the quoted words are not read here)."""
    m = re.search(re.escape(door) + r" is (" + re.escape(AJAR_GLOSS) + r"|half open|wide open|open|closed|ajar)", text)
    if not m:
        return None
    said = m.group(1)
    return {AJAR_GLOSS: "narrow", "ajar": "narrow", "half open": "half", "wide open": "open"}.get(said, said)


def words_half(text: str) -> bool:
    """Whether the words the clip quotes for its own first picture ("The clip opens on: “…”") have a door half open, read by
    the workers' own reader (``rc3_step4_words.half_open``). Other quotes (the clip before) are not this shot's picture, and
    "반쯤 닫혀" (half shut) is no half-open door."""
    m = re.search(r"The clip opens on[^“]*“([^”]*)”", text)
    return bool(m) and rc3_step4_words.half_open({"entry_state": m.group(1)})


def clip_face(text: str, name: str) -> str:
    """How the clip text has one person's face, from that person's own line: in the hidden-face block
    (``rc4_unseen_face.block``) or under "Characters:" in the compact text (``rc4_compact_prompt``): from behind, the mouth
    only, hidden; or the PERFORMANCE cue for a hidden face on a line of theirs; otherwise seen."""
    section = None
    for line in text.splitlines():
        if line.startswith("SEEN FROM BEHIND"):
            section = v2.BEHIND
        elif line.startswith("FACES THAT MUST STAY UNSEEN"):
            section = v2.HIDDEN
        elif not line.startswith("- "):
            section = None
        elif section and line.startswith(f"- {name}:"):
            if section == v2.HIDDEN and "only the mouth shows" in line:
                return v2.EYES_HIDDEN
            return section
    # the compact text (``rc4_compact_prompt``): one sentence on the person's own line under "Characters:"
    compact = {f"Seen only from behind for the whole clip: the back of {name}'s head": v2.BEHIND,
               f"{name}'s eyes and nose stay hidden for the whole clip": v2.EYES_HIDDEN,
               f"{name}'s face stays hidden for the whole clip": v2.HIDDEN}
    for line in text.splitlines():
        if line.startswith(f"- {name}"):
            for words, state in compact.items():
                if words in line:
                    return state
    for line in text.splitlines():
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", line) and HIDDEN_FACE_CUE in line:
            return v2.HIDDEN
    return v2.SEEN


def size_said(line: str) -> str:
    """The shot size a SHOT line says: the longest size words in it ("medium close-up" is not "close-up"); "" without a
    line, the line itself when it names none."""
    if not line:
        return ""
    found = [w for w in _SIZE_WORDS.values() if re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", line, re.I)]
    return max(found, key=len) if found else line[:60]


def door_06(text: str) -> str | None:
    """How 06's English has the door at the start: its opening sentence, where a state word stands next to "door" (up to
    two words between: "the open front door", "the door stays narrowly ajar"). A reading of free text, never a structured
    value; a state word elsewhere in the sentence ("her mouth slightly open") is not the door's, and a later sentence may
    be the door's movement, not its start."""
    states = (("narrow", r"narrowly ajar|ajar|a crack|a narrow gap|slightly open"), ("half", r"half[- ]open"),
              ("open", r"wide open|open|opened"), ("closed", r"closed|shut"))
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip())[:1]:  # its opening sentence: the clip's start
        for state, words in states:
            before = rf"\b(?:{words})\s+(?:[\w-]+\s+){{0,2}}door\b"
            after = rf"\bdoor\s+(?:[\w-]+\s+){{0,3}}(?:{words})\b"
            if re.search(before, sentence, re.I) or re.search(after, sentence, re.I):
                return state
    return None


def _row(shot: str, request: str, fact: str, record: Any, sent: Any, *, cls: str | None = None, cause: str | None = None,
         human: bool = False, state: str | None = None) -> dict[str, Any]:
    if state is None:
        state = AGREE if record == sent else DIFFER
    if state == AGREE:  # whatever a difference would have been, an agreement is none
        cls = v2.NONE
    return {"shotId": shot, "request": request, "fact": fact, "record": record, "sent": sent, "state": state,
            "meaningful": state == DIFFER and cls not in (v2.NONE, v2.SCOPE), "class": cls if state != NOT_AVAILABLE else None,
            # a difference is explained when its cause is known and it is no conflict (a code version, a reading, a scope);
            # a conflict stays unexplained whatever it is called
            "cause": cause, "human": human or (state == DIFFER and cls == v2.HUMAN),
            "explained": state != DIFFER or (bool(cause) and cls not in (v2.TRUE_CONFLICT, v2.HUMAN))}


def _missing(shot: str, request: str, fact: str, record: Any, why: str) -> dict[str, Any]:
    return _row(shot, request, fact, record, None, state=NOT_AVAILABLE, cause=why)


def _when(at: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _built_before(drawn_at: Any, fact: str) -> tuple[str, str] | None:
    """The first change of ``fact``'s code made after the request was: the difference is the request's age."""
    drawn = _when(drawn_at)
    if drawn is None:
        return None
    for commit, at, what, about in TIMELINE:
        if about == fact and drawn < _when(at):
            return commit, what
    return None


# The kind of difference each dated change makes: only that kind is put down to the request's age.
_MADE_BY = {
    "door": lambda mine, sent: {mine, sent} == {"half", "narrow"},  # 10dbed273: half open said where ajar was
    "size": lambda mine, sent: sent == "",  # 2f7e6e965: no SHOT line before it
    "words": lambda mine, sent: mine is True and sent is False,  # 54468d65e: the words were not quoted before it
    "expression": lambda mine, sent: "," in str(sent) and "," not in str(mine),  # 8203226c4: a list of stock face cues
    "faces": lambda mine, sent: True,  # checked by the caller: only faceShown differs
    "unnamed": lambda mine, sent: True,  # checked by the caller: the difference is exactly the objects left unnamed
}


def _dated(shot: str, request: str, fact: str, mine: Any, sent: Any, drawn_at: Any, about: str, *,
           cause: str | None = None) -> dict[str, Any]:
    """A fact the code has changed: a difference of the kind the change makes, on a request made before it, is the
    request's age (TEMPORAL_MISMATCH). Any other difference stays a conflict."""
    fits = _MADE_BY.get(about, lambda mine, sent: False)
    timeline = _built_before(drawn_at, about) if mine != sent and fits(mine, sent) else None
    if timeline:
        return _row(shot, request, fact, mine, sent, cls=v2.TEMPORAL,
                    cause=f"drawn {drawn_at} before {timeline[0]} ({timeline[1]})")
    return _row(shot, request, fact, mine, sent, cls=v2.TRUE_CONFLICT, cause=cause)


def _cast_of(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(c.get("entityId")): c for c in spec.get("visibleCast") or [] if isinstance(c, dict)}


def _face(c: dict[str, Any]) -> str:
    return v2.BEHIND if c.get("fromBehind") else "hidden" if c.get("faceHidden") else v2.SEEN


# --- the keyframe ----------------------------------------------------------------------------------------------------------


def keyframe(record: dict[str, Any], frame: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The record's keyframe view against the stored keyframe request."""
    shot = record["shot_id"]
    view = record["requests"]["keyframe"]
    if not isinstance(frame, dict) or not frame.get("sentPrompt"):
        return [_missing(shot, KEYFRAME, "request", view.get("framing"), "no keyframe request stored")]
    rows: list[dict[str, Any]] = []
    spec = frame.get("shotSpec")
    text = rc3_input_images.uncited(str(frame.get("sentPrompt") or ""))
    if not isinstance(spec, dict):
        rows.append(_missing(shot, KEYFRAME, "shotSpec", view.get("framing"), "the request kept no shot spec"))
    else:
        f_rec, f_sent = view.get("framing") or {}, spec.get("framing") or {}
        for key in ("size", "angle", "toward", "move"):
            rows.append(_row(shot, KEYFRAME, f"framing.{key}", f_rec.get(key), f_sent.get(key), cls=v2.TRUE_CONFLICT,
                             cause=None))
        mine, sent = {p["who"]: p for p in view.get("people") or []}, _cast_of(spec)
        rows.append(_row(shot, KEYFRAME, "cast", sorted(mine), sorted(sent), cls=v2.TRUE_CONFLICT))
        for who in sorted(set(mine) & set(sent)):
            rows.append(_row(shot, KEYFRAME, f"side.{who}", mine[who].get("screen"), sent[who].get("side"), cls=v2.TRUE_CONFLICT))
            rows.append(_row(shot, KEYFRAME, f"depth.{who}", mine[who].get("depth"), sent[who].get("depth"), cls=v2.TRUE_CONFLICT))
            got, want = (view.get("faces") or {}).get(who), _face(sent[who])
            row = _row(shot, KEYFRAME, f"face.{who}", got, want, cls=v2.TRUE_CONFLICT)
            rows.append(row)
        record_props = sorted(str(p.get("item")) for p in view.get("props") or [])
        sent_props = sorted(str(p.get("entityId")) for p in spec.get("props") or [] if isinstance(p, dict))
        # only objects the words do not name, which the spec leaves out since 54468d65e (one that also comes later may
        # already be gone from the old request)
        extra = set(sent_props) - set(record_props)
        unnamed = bool(extra) and extra <= set(view.get("unnamedLeftOut") or []) and set(record_props) <= set(sent_props)
        rows.append(_dated(shot, KEYFRAME, "props", record_props, sent_props, frame.get("drawnAt"),
                           "unnamed" if unnamed else "-"))
        spec_keys = {k for c in sent.values() for k in c}
        record_spec = view.get("spec") or {}
        if record_spec and record_spec != spec:
            only = {k for c in _cast_of(record_spec).values() for k in c} - spec_keys
            props_only = unnamed and {k: v for k, v in record_spec.items() if k != "props"} == \
                {k: v for k, v in spec.items() if k != "props"}
            rows.append(_dated(shot, KEYFRAME, "shotSpec", "as built now", "as sent", frame.get("drawnAt"),
                               "faces" if only == {"faceShown"} else "unnamed" if props_only else "-"))
        elif record_spec:
            rows.append(_row(shot, KEYFRAME, "shotSpec", "as built now", "as built now"))
    rows += _keyframe_text(shot, record, view, text, frame)
    return rows


def _keyframe_text(shot: str, record: dict[str, Any], view: dict[str, Any], text: str,
                   frame: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    size = (view.get("framing") or {}).get("size")
    if size in _SIZE_WORDS:
        line = next((ln for ln in text.splitlines() if ln.startswith("SHOT:")), "")
        rows.append(_dated(shot, KEYFRAME, "text.size", _SIZE_WORDS[size], size_said(line), frame.get("drawnAt"), "size"))
    for f in ("entry_state", "composition"):
        words = (view.get("words") or {}).get(f)
        if words:
            quoted = str(words).strip() in text
            rows.append(_dated(shot, KEYFRAME, f"text.words.{f}", True, quoted, frame.get("drawnAt"), "words",
                               cause=None if quoted else "the words were not quoted whole"))
    for door in record["state"]["space"]["doors"]:
        mine = (door.get("sent") or {}).get("keyframe")
        if not mine:
            continue
        said = door_line(text, door["door"])
        if said is None:
            rows.append(_missing(shot, KEYFRAME, f"door.{door['door']}", mine[0], "the request has no line for this door"))
            continue
        rows.append(_dated(shot, KEYFRAME, f"door.{door['door']}", mine[0], said, frame.get("drawnAt"), "door"))
    camera = (frame.get("worldModel") or {}).get("camera") if isinstance(frame.get("worldModel"), dict) else None
    mine = view.get("camera")
    if not camera and not mine:
        rows.append(_missing(shot, KEYFRAME, "camera.position", None, "no place plan in either"))
    elif not camera or not mine:
        rows.append(_missing(shot, KEYFRAME, "camera.position", mine, "the place plan is in only one of them"))
    else:
        near = all(abs(float(mine.get(k) or 0) - float(camera.get(k) or 0)) <= tol
                   for k, tol in (("x", 0.02), ("y", 0.02), ("z", 0.02), ("yaw", 0.5)))
        same = near and mine.get("room") == camera.get("room")
        # 10dbed273 moves a camera within its room; a camera in another room is not put down to it
        timeline = None if same or mine.get("room") != camera.get("room") else _built_before(frame.get("drawnAt"), "camera")
        rows.append(_row(shot, KEYFRAME, "camera.position", _rounded(mine), _rounded(camera),
                         state=AGREE if same else DIFFER, cls=v2.TEMPORAL if timeline else v2.TRUE_CONFLICT,
                         cause=f"drawn {frame.get('drawnAt')} before {timeline[0]} ({timeline[1]})" if timeline else None))
    later = frame.get("notYetInPicture")
    if isinstance(later, dict):
        # Both by ID: the frame's mark keeps the IDs (rc4_clip_story.drawn_without).
        rows.append(_row(shot, KEYFRAME, "notYet", {"people": sorted(str(p) for p in view["notYet"]["people"]),
                                                     "items": sorted(str(i) for i in view["notYet"]["items"])},
                         {"people": sorted(str(p) for p in later.get("people") or []),
                          "items": sorted(str(i) for i in later.get("items") or [])},
                         cls=v2.TRUE_CONFLICT))
    for p in view.get("people") or []:
        name = str((record["state"]["visibility"].get(p["who"]) or {}).get("name") or p["who"])
        found = re.search(r"Expression(?: \(([^)]*)\))?: ([^\n]+?)\.(?: |$)", _person_block(text, name, p["who"], record))
        acted = str(p.get("acting") or "").partition("; looking")[0]
        if not acted and not found:
            continue
        if not found:
            rows.append(_missing(shot, KEYFRAME, f"expression.{p['who']}", acted,
                                 "the request draws no expression for this person (asleep, from behind or a detail)"))
            continue
        sent = found.group(2).partition("; looking")[0].strip()  # the gaze is the plan's (``_gaze``)
        rows.append(_dated(shot, KEYFRAME, f"expression.{p['who']}", acted, sent, frame.get("drawnAt"), "expression"))
    return rows


def _rounded(camera: dict[str, Any]) -> dict[str, Any]:
    return {k: (round(float(camera[k]), 2) if isinstance(camera.get(k), int | float) else camera.get(k))
            for k in ("room", "x", "y", "z", "yaw")}


def _person_block(text: str, name: str, who: str, record: dict[str, Any]) -> str:
    english = next((c.get("name") for c in record["state"]["start"]["cast"] if c["who"] == who), None) or name
    start = text.find(f"- {english},")
    if start < 0:
        return ""
    end = text.find("\n- ", start + 3)
    return text[start:end if end > 0 else len(text)]


# --- the clip --------------------------------------------------------------------------------------------------------------


def clip(record: dict[str, Any], clip_doc: dict[str, Any] | None, script_beats: dict[str, Any]) -> list[dict[str, Any]]:
    """The record's clip view against the stored clip request and its 06 text."""
    shot = record["shot_id"]
    view = record["requests"]["clip"]
    if not isinstance(clip_doc, dict) or not clip_doc.get("sentPrompt"):
        return [_missing(shot, CLIP, "request", None, "no clip request stored")]
    text = str(clip_doc.get("sentPrompt") or "")
    rows: list[dict[str, Any]] = []
    compact = _STORY not in text
    for f, label in (("entry_state", "opens on"), ("exit_state", "ends on"), ("camera_movement", "camera")):
        words = (view.get("words") or {}).get(f)
        if compact:
            rows.append(_missing(shot, CLIP, f"words.{f}", bool(words),
                                 "the clip was sent the compact English text (rc4_compact_prompt): the words are retold, "
                                 "not quoted"))
            continue
        if not words:
            rows.append(_missing(shot, CLIP, f"words.{f}", None, "the record has no words for it"))
            continue
        quoted = str(words).strip() in text
        rows.append(_row(shot, CLIP, f"words.{f}", True, quoted, cls=v2.TRUE_CONFLICT,
                         cause=None if quoted else f"the clip's '{label}' words differ from the record's"))
    in_frame = [c for c in record["state"]["start"]["cast"]]
    staging = text[text.find("STAGING"):] if "STAGING" in text else ""
    if staging:
        named = [c["who"] for c in in_frame
                 if c.get("name") and re.search(rf"(?<!\w){re.escape(str(c['name']))}(?!\w)", staging)]
        rows.append(_row(shot, CLIP, "staging.cast", sorted(c["who"] for c in in_frame), sorted(named), cls=v2.TRUE_CONFLICT))
    else:
        rows.append(_missing(shot, CLIP, "staging.cast", None, "the clip text has no STAGING block (compact text)"))
    for door in record["state"]["space"]["doors"]:
        mine = (door.get("sent") or {}).get("clip")
        if not mine:
            continue
        line = door_line(text, door["door"])
        if line is None:
            rows.append(_missing(shot, CLIP, f"door.{door['door']}", mine, "the clip text has no line for this door"))
            continue
        said = sorted({line} | ({"half"} if line == "narrow" and words_half(text) else set()))
        rows.append(_row(shot, CLIP, f"door.{door['door']}", mine, said, cls=v2.TRUE_CONFLICT))
    timed = {str(t.get("beatId")) for t in clip_doc.get("dialogueTiming") or [] if isinstance(t, dict)}
    for line in record["state"]["audio"]["lines"]:
        said = str((script_beats.get(line["beat"]) or {}).get("text") or "")
        in_text = bool(said) and (said in text or rc3_dialogue.calm_pauses(said) in text)  # the workers' spoken form
        if timed:
            rows.append(_row(shot, CLIP, f"line.{line['beat']}", True, line["beat"] in timed, cls=v2.TRUE_CONFLICT,
                             cause=None if line["beat"] in timed else "the line was not timed in the clip"))
        else:
            rows.append(_row(shot, CLIP, f"line.{line['beat']}", True, in_text, cls=v2.TRUE_CONFLICT,
                             state=None if in_text or "supplied separately" not in text else NOT_AVAILABLE,
                             cause=None if in_text else ("the lines are given separately (re-voiced)"
                                                         if "supplied separately" in text else "the line is not in the text")))
    music = "No music" in text or "make none" in text
    rows.append(_row(shot, CLIP, "music", "made_later" if record["state"]["audio"]["music"] == "made_later" else "as_words",
                     "made_later" if music else "as_words", cls=v2.TRUE_CONFLICT))
    for who, face in (view.get("faces") or {}).items():
        name = next((c.get("name") for c in in_frame if c["who"] == who), None)
        if not name:
            rows.append(_missing(shot, CLIP, f"face.{who}", face, "not in the picture at the clip's start"))
            continue
        said = clip_face(text, str(name))
        rows.append(_row(shot, CLIP, f"face.{who}", face, said, cls=v2.TRUE_CONFLICT,
                         cause=None if said == face else "the clip text says this person's face otherwise"))
    provider = clip_doc.get("providerPrompt")
    if isinstance(provider, str) and provider:
        for c in in_frame:
            name = str(c.get("name") or "")
            if name:
                rows.append(_row(shot, VIDEO_TEXT, f"named.{c['who']}", True, name in provider, cls=v2.COMPLEMENTARY,
                                 cause=None if name in provider else "06 retells the shot and need not name everyone"))
        doors = [d for d in record["state"]["space"]["doors"] if ((d.get("start") or {}).get("width"))]
        for door in doors:
            width = door["start"]["width"]
            said = door_06(provider) if len(doors) == 1 else None
            if said is None:
                rows.append(_missing(shot, VIDEO_TEXT, f"door.{door['door']}", width,
                                     "06's opening sentence says nothing of the door's start" if len(doors) == 1 else
                                     "06 does not say which of the shot's doors it means"))
                continue
            agrees = said in width.values()
            # a free-text reading: a difference is for a person to look at, never explained by the comparer
            rows.append(_row(shot, VIDEO_TEXT, f"door.{door['door']}", sorted(set(width.values())), [said],
                             state=None if not agrees else AGREE, cls=v2.HUMAN if not agrees else None,
                             cause=None if agrees else "06's opening sentence has the door otherwise than staging and the "
                             "words (a reading of free text: a person should look)"))
    else:
        rows.append(_missing(shot, VIDEO_TEXT, "providerPrompt", None, "no 06 text stored with the clip"))
    return rows


# --- all shots -------------------------------------------------------------------------------------------------------------


def compare(record: dict[str, Any], observed: dict[str, dict[str, Any]], beats: dict[str, Any]) -> dict[str, Any]:
    """Every shot of ``record`` (``rc4_shot_record_v2.build``) against its stored requests (``observed``: shot ID ->
    ``{"frame", "clip"}``): ``{rows, counts, unexplained}``. ``unexplained`` lists the differences with no cause."""
    rows: list[dict[str, Any]] = []
    for shot_id in record.get("order") or []:
        shot = record["shots"][shot_id]
        seen = observed.get(shot_id) or {}
        rows += keyframe(shot, seen.get("frame"))
        rows += clip(shot, seen.get("clip"), beats)
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in (AGREE, DIFFER, NOT_AVAILABLE)}
    by_class = {c: sum(1 for r in rows if r["state"] == DIFFER and r["class"] == c) for c in v2.CLASSES}
    return {"rows": rows, "counts": counts, "byClass": by_class,
            "unexplained": [r for r in rows if r["state"] == DIFFER and not r["explained"]]}
