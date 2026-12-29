"""The last picture of a clip, for a clip whose ending words alone do not bring about (Step 6 story audit, 2026-12-19;
``rc4_end_picture_enabled``, with ``rc4_story_in_clips_enabled`` and first-frame mode).

The video model is sent the picture a clip opens on and told the rest. Told twice, in the approved words, that a door never
shuts because a shoe comes into its gap from outside, it shut the door and put the shoe in front of it. So where somebody
comes in during the shot, or somebody stops a door, the picture the approved ending describes is drawn first, as a change of
the clip's own first picture, is checked, and goes along as the clip's last frame.

Pure: no I/O, no settings, no model call. Nothing here reads a story: only a shot's approved words, its staging and its place.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core import (
    rc3_frame_prompt,
    rc3_state_review,
    rc3_step4_words,
    rc3_world_model,
    rc4_clip_story,
    rc4_close_look,
    rc4_door_kind,
    rc4_object_look,
)
from app.core import rc3_scene_graph as sg
from app.core.rc3_handoff_carry import short_door
from app.core.rc4_door_kind import HINGED, SLIDES, UNSURE

VERSION = "rc4.endpicture.v1"
WRONG = "END_PICTURE_WRONG"
NOT_DRAWN = "END_PICTURE_NOT_DRAWN"
DRAWS = 2  # the first draw and one more, told what was wrong with it
LAST_FRAME_LINE = ("The second picture given is the clip's last frame: end exactly on it. What happens between the two pictures "
                   "comes from the STORY, once and in its order, and passes through nothing that contradicts either picture.")
ONE_THING = ("{names}, which comes into view during the clip, is the very thing of that last frame from the first moment any of it shows: "
             "its back, its edges and its front have the same colours and material. No other one is seen before it.")
# Told only that it is stopped, the door shut to a hand's width first and stood wide again at the end (shot 3-5, 2026-12-20).
NO_FURTHER = "The door that is stopped closes just as far as the second picture shows it, no further at any moment, and stays so."
# The words had the door's lower edge strike the top of the shoe, the close look wanted the shoe beside the edge: the one check
# refused what the other asked for, so eight draws in two runs were all refused (shot 3-5, 2026-12-20).
MEETS = "However the approved words put their meeting (over, under, on top of, at the lower edge), it is drawn like this and no other way"
HELD = ("This shot ends on something that words alone did not bring about in a clip, so its last picture was drawn first, and it "
        "does not show the approved ending ({why}). No clip was rendered. Make the clip again to draw that picture anew.")
FAILED = "The last picture of this clip could not be drawn ({why}). No clip was rendered; make the clip again."


# Whose eyes the camera is reaches into the picture: told the sleeve in words only, the clip drew a bare arm (shot 1-4, 2026-12-20).
REACHING = ("The hand and forearm that have come in from the edge of the picture are {name}'s, who sees this from where the camera is: "
            "no other part of {name} shows. What {name} wears covers that arm as far as it covers an arm, in its own colour: {wears}.")


# Owner review of clips 3-3, 3-4 and 3-8 (2026-12-20, ``rc4_end_picture_long_enabled``): the room held in every clip sent a
# last picture and broke in the three longest clips (11, 13 and 15 s), sent none: some way in, the video model jumped and drew
# the room again from the words (the sink and the window became a plain wall, a door came onto a papered wall). A clip this long
# also gets a last picture, drawn from its first, so the room is held at both ends.
LONG_SEC = 10.0
ROOM_HOLDS = ("The place of the last frame is the place of the first: every wall, window, door and piece of furniture between them "
              "is the same and stays where it is, also while the camera moves.")


# Owner review of clip 3-4 2026-12-20 (``rc4_end_picture_closer_enabled``): an edit of the first picture keeps its framing,
# so where the approved camera moves closer, the check of the last picture found the move missing every time and stopped the
# clip (four draws, $0.32, no clip), while the room in it was right. Such a last picture is drawn as framed, and then cut
# closer around what the camera moves to, as the end of that move frames it.
CLOSER = re.compile(r"다가(?:가|간|갑|갔|온|와|오)|줌\s*인|좁혀|\bpush(?:es|ing)?\s+in\b|\bdolly(?:ing|ies)?\s+in\b|\bzoom(?:s|ing)?\s+in\b"
                    r"|\b(?:moves?|moving|comes?|coming|creeps?|creeping|drifts?|drifting|pushes|pushing)\s+(?:slowly\s+|gently\s+)?(?:in\s+)?closer\b"
                    r"|\bcloses?\s+in\b", re.I)
AWAY = re.compile(r"물러|멀어|줌\s*아웃|빠진다|빠지며|\bpull(?:s|ing)?\s+(?:back|out)\b|\bdolly(?:ing|ies)?\s+(?:out|back)\b"
                  r"|\bzoom(?:s|ing)?\s+out\b|\bmoves?\s+(?:back|away)\b", re.I)
GENTLE = re.compile(r"아주\s*천천히|살짝|조금|약간|미세|\bslightly\b|\ba little\b|\bvery slowly\b|\bbarely\b|\bsubtly\b", re.I)
ZOOM, GENTLE_ZOOM = 1.5, 1.25  # how much closer the end of the move is: the picture's width over the cut's width
ROOM_AROUND = 1.25  # what the camera moves to fills at most 1 / this of the cut, so it is never cut off
LEAST_ZOOM = 1.1  # closer than this is no move a viewer sees: the picture is not cut
HEADROOM = 0.42  # where in the cut, from its top, the middle of what the camera moves to comes to be


def closer(direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """The approved camera words of a shot whose camera moves closer, or None (no such move, or the words also move it away)."""
    words = rc4_clip_story._clean(rc3_step4_words.shot_of(direction_doc, shot_id).get("camera_movement"))
    return words if words and CLOSER.search(words) and not AWAY.search(words) else None


# Paid clip test 6D (2026-12-29), for a clip made from approved positions (``rc4_clip_from_approved_enabled``): an edit of the first
# picture keeps its framing, so a camera that slides, turns or pulls back never got a last picture the check could pass, and the clip was
# held for good. Such a shot gets none for its length or for who comes into it: they keep their sheet. (One it gets for another reason, a
# stopped door or who shows only in part, is drawn as before.) Read from the approved camera words alone.
STAYS, NEARER, ELSEWHERE = "stays", "closer", "elsewhere"
# What says nothing of a move of the camera: the focus, an angle ("looking down"), and somebody who comes toward it.
_NO_MOVE = re.compile(
    r"초점[^,.。]*|랙\s*포커스|(?:내려|올려)\s*다\s*보(?:는|이는)|(?:내려|올려)\s*본\s|다가\s*[온와오올]\w*"
    r"|\brack(?:s|ing)?[- ]focus\b[^.;]*|\b(?:shift(?:s|ing)?|pull(?:s|ing)?|rack(?:s|ing)?)\s+(?:the\s+)?focus\b[^.;]*|\bfocus\s+(?:slips|shifts|moves|racks|pulls|goes)\b[^.;]*", re.I)
# A move that is denied says nothing of another one ("no zoom, only a crab to the left"); only no move at all is a still camera.
_DENIED = re.compile(
    r"(?:팬|줌|틸트|패닝|이동|움직임|흔들림)(?:이나\s*\w+)?\s*(?:도\s*|이\s*|은\s*)?(?:없\w*)|(?:움직이|이동하|따라가|바꾸)지\s*(?:도\s*)?않\w*"
    r"|\b(?:no|without(?:\s+any)?)\s+(?:camera\s+)?(?:movement|move|motion|pan|zoom|tilt|push(?:[- ]in)?)\b|\b(?:doesn['’]?t|does\s+not|never|not)\s+(?:move|follow)\w*", re.I)
_UNMOVED = re.compile(r"(?:이동|움직임|미동)\s*(?:도\s*|이\s*|은\s*)?없|(?:움직이|이동하)지\s*(?:도\s*)?않|\b(?:no|without(?:\s+any)?)\s+(?:camera\s+)?(?:movement|move|motion)\b"
                      r"|\b(?:doesn['’]?t|does\s+not|never|not)\s+move\b", re.I)
_FIXED = re.compile(r"고정|정지|붙박|삼각대|\b(?:static|locked|fixed|anchored|stays?\s+put|stationary|motionless|unmoving)\b|\block(?:ed)?[- ]?off\b", re.I)
# Said of a still camera, and of one that moves too ("holds her in frame"): enough where no move is said beside it.
_STILL = re.compile(r"유지|버티|버틴|꼼짝|가만히|멈춘|멈춰|머문|머무|응시|지켜본|지켜보|그대로|미동|세워\s*[두둔]|정적"
                    r"|\b(?:still|steady|holds?|holding|remains?|stays?|rests?|resting)\b", re.I)
# "holds, then ...": a camera that is still and moves after that.
_AND_THEN = re.compile(r"다가(?=[\s,.]|$)|[하보]다,|시작|[한은]\s*뒤|\s후(?=[\s,])|던(?=\s)|이어|이윽고|마지막|나중|[으리하되나가오지히기]면\s"
                       r"|\b(?:then|until|starts?|starting|begins?|before|after|later|finally|eventually|at\s+first|becomes?|end(?:s|ing)|finish(?:es|ing))\b", re.I)
# Held on somebody who moves meanwhile: a camera that goes along with them, unless its words say no more than that.
_ALONG = re.compile(r"\b(?:stays?|holds?|holding|remains?|rests?|static|locked|fixed|anchored)\b(?:\s+[\w'’]+){0,5}?\s+(?:with|on|at|to|behind|beside|in\s+frame)\b.*"
                    r"\b(?:as|while|when|keeping|(?:the\s+whole|all\s+the)\s+way)\b", re.I)
# How a Korean sentence ends that says how a still camera looks or stands. One that ends on another verb may be a move.
_LOOKS = re.compile(r"고정|정지|정적|담|잡|본|봅|보인|보는|응시|주시|지켜|유지|버티|버틴|두|둔|있|없|않|멈|머문|머무|기다|포착|바라|받아|낸|냅|기록|비춘|집중|촬영|강조|보여|극대|지킨|지키|배치|관조|처리|표현|전달|찍|남|살린|그대로|미동|샷|컷|앵글|구도|숏|쇼트|화면|프레임|클로즈업|카메라|높이|상태")
_PAST = re.compile(r"지나|통과|스쳐|스치|주위|주변을|맴돌|옆으로|[갔했]다가|솟|\b(?:past|through|around|over\s+to|up\s+and\s+over|out|rises?|rising)\b", re.I)
_MOVE = re.compile(  # what only a camera does
    r"패닝|팬(?:[하한할합으을]|(?![가-힣]))|틸트|트래킹|트랙|달리\s*(?:인|아웃|샷|백)|돌리\s*(?:인|아웃|샷|백)|줌|푸시|크레인|아크|풀\s*(?:아웃|백)|드론|궤도"
    r"|\b(?:pan|tilt|track|doll(?:y|ie)|crane|zoom|arc|orbit|whip|boom|jib|pedestal|truck)(?:s|ed|ing|ning)?\b|\bpush(?:es|ing)?[- ]in\b"
    r"|\bpull(?:s|ing)?[- ]?(?:back|out|away)\b", re.I)
_GOES = re.compile(  # what a camera does, and a person may too
    r"따라|뒤따|이동|다가|밀[고어려며]|나아[가간갑]|접근|낮[추춘]|전진|후진|물러|멀어|선회|회전|올[라려린리립]|내[려리린립]|오[르른]|훑|미끄러|좁[혀히]|넓[혀히어]|빠[져지진]|옮|움직(?!임)|흐르"
    r"|기울|숙[여이]|쫓|좇|상승|하강|돈다|도는|돌[아며고]|돌[리린려]|호를\s*그|진입|파고[드든들듭]|조여\s*[드든들]|들어\s*[가간갑]|확대|교차|번갈|솟[구아]|달린|날아|낙하|뒷걸음"
    r"|\b(?:follow|drift|creep|glid|circl|sweep|jolt|jerk|travel|descend|ascend|sprint|slid|rotat|spin|widen|swing|swoop|soar|climb|retreat|advanc)(?:e|es|s|ed|ing|ning)?\b"
    r"|\b(?:push(?:es|ing)?|pull(?:s|ing)?|mov(?:e|es|ing)|ris(?:e|es|ing)|lower(?:s|ing)?|walk(?:s|ing)?|turn(?:s|ing)?|roll(?:s|ing)?|step(?:s|ping)?|goes|backs?|dip(?:s|ping)?)\b", re.I)
# Beside "static" or "locked", only what the camera itself is said to do: at the head of a clause, or after its name.
_CAMERA_DOES = re.compile(
    r"(?:^|[.,;:]\s*|\bcamera\s+|\band\s+)(?:\w+ly\s+)?(?:follow|drift|creep|glide|circle|sweep|jolt|jerk|travel|descend|ascend|slide|rotate|spin|widen|swing|swoop|climb"
    r"|push|pull|move|rise|lower|walk|turn|roll|step|back|dip|look|close|goe)(?:s|es)\b", re.I)
_SIDEWAYS = re.compile(r"따라|이동|옆으로|훑|돌[아며고리린려]|기울|\b(?:follow|drift|sweep|circl|glid|slid|swing)(?:e|es|s|ed|ing)?\b", re.I)
# The other words for a camera that moves closer (``CLOSER`` is what the older way was approved with, and stays as it is).
_INTO = re.compile(r"밀고\s*들어\s*(?:가|간|갑)|파고[드든들듭]|조여\s*[드든들]|다가\s*[서선섭]|푸시\s*-?\s*인|돌리\s*인|달리\s*인|확대해\s*들어"
                   r"|\b(?:push|dolly|creep|zoom)(?:es|ing|s)?[- ]in\b|\bcreeps?\s+(?:forward|in)\b|\b(?:slow(?:est)?|gentle)\s+(?:\w+\s+)?push\b(?!\s+past)", re.I)


def camera_ends(words: str | None) -> str:
    """Where a camera of these approved words has got to when the shot ends: ``STAYS`` (it is said to be still, or nothing is said),
    ``NEARER`` (it moves closer and nothing else: the drawn picture can be cut closer) or ``ELSEWHERE`` (what it then sees is no part of
    the first picture's framing). A still camera stays, whoever walks up to it in the same words. Words that are not known say
    ``ELSEWHERE``: that costs a last picture, where a move that is missed has the clip held for a picture that can never be right."""
    said = rc4_clip_story._clean(words)
    if not re.search(r"\w", said):
        return STAYS
    told = _NO_MOVE.sub(" ", _DENIED.sub(" ", said))
    last = (told.split() or [""])[-1]  # a Korean sentence ends on its own verb: what the camera itself does
    then = _AND_THEN.search(told)
    may_go = bool(then or _ALONG.search(told) or re.search(r"[가-힣]", last) and not _LOOKS.search(last))
    if _FIXED.search(said) or _UNMOVED.search(said):
        if not (may_go or _MOVE.search(told) or CLOSER.search(last) or _INTO.search(last) or _GOES.search(last) or _CAMERA_DOES.search(told)):
            return STAYS
    elif _STILL.search(told) and not (may_go or _MOVE.search(told) or _GOES.search(told) or CLOSER.search(told) or _INTO.search(told)):
        return STAYS
    rest = _INTO.sub(" ", CLOSER.sub(" ", told))
    if rest != told and not AWAY.search(told) and not _MOVE.search(rest) and not _SIDEWAYS.search(rest) and not _PAST.search(rest):
        return NEARER
    return ELSEWHERE


def camera_leaves(direction_doc: dict[str, Any] | None, shot_id: str, cuts_closer: bool) -> bool:
    """Whether this shot's camera ends where an edit of the first picture cannot: its length and who comes into it are then no reason for a
    last picture. ``cuts_closer``: whether a
    picture is cut for a camera that moves closer (``rc4_end_picture_closer_enabled``)."""
    ends = camera_ends(rc3_step4_words.shot_of(direction_doc, shot_id).get("camera_movement"))
    return ends == ELSEWHERE or ends == NEARER and not cuts_closer


def moves_nearer(direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """As ``closer``, by ``camera_ends``: not for a fixed camera somebody walks up to, and in more words for the same move."""
    words = rc4_clip_story._clean(rc3_step4_words.shot_of(direction_doc, shot_id).get("camera_movement"))
    return words if camera_ends(words) == NEARER else None


def zoom(words: str) -> float:
    """How much closer the camera ends: a little where the words say it moves only a little or very slowly."""
    return GENTLE_ZOOM if GENTLE.search(words or "") else ZOOM


def cut(box: list[int] | None, width: int, height: int, by: float) -> tuple[int, int, int, int] | None:
    """The part of a ``width`` x ``height`` picture the camera ends on, ``(left, top, right, bottom)`` in pixels, with the
    picture's own shape: ``by`` times closer, around ``box`` (``[ymin, xmin, ymax, xmax]``, 0 to 1000; None: the middle, as a
    camera that moves straight ahead), never so close that what is in ``box`` is cut off, and inside the picture. None when
    that is too little to be a move."""
    cx, cy, fit, aimed = width / 2, height / 2, by, False
    if box:
        y0, x0, y1, x1 = box
        bw, bh = (x1 - x0) / 1000 * width, (y1 - y0) / 1000 * height
        if bw > 0 and bh > 0:
            cx, cy, aimed = (x0 + x1) / 2000 * width, (y0 + y1) / 2000 * height, True
            fit = min(by, width / (bw * ROOM_AROUND), height / (bh * ROOM_AROUND))
    if fit < LEAST_ZOOM:
        return None
    w, h = width / fit, height / fit
    left = min(max(cx - w / 2, 0.0), width - w)
    top = min(max(cy - h * (HEADROOM if aimed else 0.5), 0.0), height - h)
    return round(left), round(top), round(left + w), round(top + h)


# Paid clip test 6D (2026-12-29): a door that opened during the shot was drawn turning on a line in the middle of its doorway, with
# its handle beside that line, and the one question about place, camera and every door together was answered "the same, hinged on the
# left". The request had never said how the open leaf stands. So it is said, and each fact of a door is asked on its own.
DOOR_SEEN = 0.01  # of the picture: a doorway smaller than this shows no hinge and no handle
LEAF_TURNED = 0.25  # of the leaf's length: how much nearer or farther its free edge is before a picture shows it taller or shorter
# What a doorway can hold that is not one leaf on one upright post: nothing is said or asked of its hinges.
_NOT_ONE_LEAF = re.compile(r"쌍여닫이|양여닫이|양문|양쪽\s*문|두\s*짝|접이|차고|발\s*문|해치|뚜껑|주렴|(?:커튼|장막|휘장)\s*문"
                           r"|\b(?:double|twin|paired|french|saloon|folding|accordion|garage|overhead|two\s+leaves|gates|half[- ]door|dutch|stable|trapdoor|flaps?|curtains?\s+doors?|hatch|bead(?:ed)?|portcullis|drawbridge)\b", re.I)


def doors_at_end(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None = None,
                 camera: dict[str, Any] | None = None, aspect: float = 16 / 9) -> list[dict[str, Any]]:
    """The doors of the approved place that the last picture shows, as the camera of the first picture sees them:
    ``[{key, name, kind, where, moved, wasShut, held, state, edge, other, into, depth, way, edgeOn}]``. ``edge``: the post of its doorway a door hangs on,
    None for one that slides, has two leaves or whose hinges the place does not say; ``into``: the side of the wall its leaf opens to, "here"
    or "beyond", None where the place does not say or the camera is in neither room; ``depth``: whether its free edge is "nearer" or "farther"
    than its hinges, None where hardly; ``way``: where its open leaf stretches from there. A door of the camera's own room that
    moves in the shot is one of them also where the planned camera looks past it: the approved words had it in the middle of the picture, and
    so it was drawn (test 6D). Which post it hangs on is then still sure, how its leaf stretches is not. A door that moves by staging and is
    in no approved place (many stories have none, and none of their doors was asked about) is one of them too, with nothing known of its hinges."""
    if not record or not camera:
        return _doors_of_staging(direction_doc, shot_id, None)
    pose, out = rc3_world_model.pose_of(camera), []
    facts = [d for d in rc4_clip_story.door_facts(direction_doc, shot_id, record, camera) if d["id"]]
    states = {d["id"]: rc3_world_model.door_state(d["end"]) for d in facts}
    seen = {i["id"]: i["box"] for i in rc3_world_model.view(record, pose, {}, states, aspect, DOOR_SEEN)["items"] if i["kind"] == "opening"}
    here, known = camera.get("room"), _doors_of_staging(direction_doc, shot_id, record)
    for d in facts:
        box, state = seen.get(d["id"]), states[d["id"]]
        if not box and not (d["way"] and d["edge"] and here in d["rooms"]):  # (no edge: it is behind the camera)
            continue
        o = rc3_world_model._opening_for(record, d["id"])
        said = [d["name"], d["look"], str(o.get("label") or ""), str(o.get("labelKo") or "")]
        edge = None if _NOT_ONE_LEAF.search(" ".join(said)) or rc4_door_kind.cloth(*said) else d["edge"]
        kind = HINGED if edge else rc4_door_kind.kind(*said) or UNSURE  # (a place that says where a door hangs is sure of it)
        leaf = rc3_world_model.leaf_seen(record, o, pose, state, aspect) if box and edge else None
        into = None if here not in d["rooms"] or not o.get("swingInto") else "here" if o["swingInto"] == here else "beyond"
        out.append({"key": d["key"], "name": d["name"], "kind": kind, "where": rc3_world_model._screen_word(box["uc"]) if box else None, "moved": bool(d["way"]),
                    "wasShut": rc3_world_model.door_state(d["state"]) == "closed", "held": d["held"], "state": state, "edge": edge,
                    "other": {"left": "right", "right": "left"}.get(edge), "into": into, "depth": _leaf_depth(record, o, pose, state) if leaf and into else None,
                    "way": (leaf or {}).get("way"), "edgeOn": bool((leaf or {}).get("edgeOn"))})
    return [*out, *known]


def _doors_of_staging(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The doors that move in this shot by staging alone and are none of the approved place's (``record``, None where there is none). Not one
    whose words name no door, nor one that no name tells from another of the scene."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return []
    scene, state = sg._scene(graph), rc3_world_model.door_state
    index = next(i for i, x in enumerate(scene.get("shots") or []) if x.get("shot_id") == shot_id)
    walked = sg.walk(sg.up_to_shot(graph, index))[0]
    start, end = (dict(walked[i].get("openings") or {}) for i in (index, index + 1))
    moved = [k for k, was in start.items() if state(end.get(k, was)) != state(was)]
    if not moved:
        return []
    called, looks, held, out = rc3_state_review.door_names(graph), rc3_state_review.door_looks(graph), set(rc4_clip_story.stopped_doors(direction_doc, shot_id)), []
    told = {str(o.get("opening_id")): str(o.get("description") or "") for o in (scene.get("geography") or {}).get("openings") or []}
    short, nouns, full = short_door(called), {k: rc4_door_kind.noun(v) for k, v in called.items()}, [v.strip().casefold() for v in called.values()]
    for key in moved:
        name = str(called.get(str(key)) or "").strip().rstrip(".")
        kind = rc4_door_kind.kind(name, told.get(str(key)) or "", looks.get(str(key)) or "")
        if not name or not kind or full.count(called[str(key)].strip().casefold()) > 1:
            continue
        if record and rc4_clip_story._the_door(record, direction_doc, shot_id, key, len(start)):
            continue
        words = set(nouns[str(key)].casefold().split())  # "Door" of "Door to the kitchen" would be the iron door to the yard as well
        alone = not any(words <= set(re.findall(r"[\w'-]+", v.casefold())) for k, v in called.items() if str(k) != str(key))
        out.append({"key": key, "name": short.get(str(key)) or (nouns[str(key)] if alone else name), "kind": kind, "where": None, "moved": True, "wasShut": state(start[key]) == "closed",
                    "held": key in held, "state": state(end.get(key, start[key])), "edge": None, "other": None, "into": None, "depth": None, "way": None, "edgeOn": False})
    return out


def _leaf_depth(record: dict[str, Any], o: dict[str, Any], pose: dict[str, Any], state: str) -> str | None:
    """Whether the free edge of an open leaf is "nearer" to the camera than its hinges, or "farther": seen from the side, a door that opens
    into the camera's room may turn its free edge away from it."""
    leaf = rc3_world_model.door_leaf(o, record, state)
    if not leaf:
        return None
    hinge, free = (rc3_world_model.project(pose, (p[0], p[1], pose["z"]), 16 / 9) for p in leaf)
    long = ((leaf[1][0] - leaf[0][0]) ** 2 + (leaf[1][1] - leaf[0][1]) ** 2) ** 0.5
    if not hinge or not free or abs(free[2] - hinge[2]) < LEAF_TURNED * long:
        return None
    return "nearer" if free[2] < hinge[2] else "farther"


def _this_door(door: dict[str, Any], doors: list[dict[str, Any]]) -> str:
    """The door's name, and where it is where the picture shows more than one."""
    return rc4_clip_story._the(door["name"]) + (f" ({door['where']} in the picture)" if len(doors) > 1 and door["where"] else "")


def stands(door: dict[str, Any], doors: list[dict[str, Any]]) -> str | None:
    """How a door that opened during the shot, and is not shut when it ends, stands in the last picture. ``edge`` None: on which post it hangs
    is not known, and still it hangs on one of the two."""
    if not door["moved"] or not door["wasShut"] or door["held"] or door["state"] == "closed" or door["kind"] == UNSURE:
        return None  # (how a stopped door stands is said by ``must_be``; one that stood open shows its hinges in the first picture)
    name, edge, other = _this_door(door, doors), door["edge"], door["other"]
    shown = "" if door["where"] else " (All this only if the first picture shows this doorway: where it does not, no door is added.)"
    opens = f"{name[:1].upper()}{name[1:]} stands {'open' if door['state'] == 'open' else 'partly open'} by now."
    if door["kind"] == SLIDES:
        return (f"{opens} It slides: its leaf has moved sideways in its own plane, flat along the wall. It never turns out of the wall as a door on hinges "
                f"does. The doorway is as wide as in the first picture and in the same place.{shown}")
    comes = {"here": " From that post it comes out into this room, on the camera's side of the wall",
             "beyond": " From that post it goes back into the space beyond the doorway, on the far side of the wall"}.get(door["into"]) or ""
    turned = {"nearer": ", its free edge nearer to the camera and drawn taller than the edge it hangs on",
              "farther": ", its free edge farther off and drawn shorter than the edge it hangs on"}.get(door["depth"] or "", "")
    looks = ("; seen from here it is almost edge-on, a narrow upright shape at that post" if door["edgeOn"] else
             f"; seen from here it stretches to the {door['way']} of that post, clear of the opening" if door["way"] == edge else
             f"; seen from here it stretches to the {door['way']} of that post, across part of the opening" if door["way"] else "")
    comes = f"{comes}{turned}{looks}." if comes and edge else ""
    hangs = (f"the {edge} post of its doorway" if edge else
             "one of the two upright posts of its doorway, the one the first picture shows its hinges at or the one away from its handle,")
    posts = f"its {edge} post and its {other} post stand" if edge else "both its posts stand"
    made = "Its leaf hangs on" if edge else "It is made as the first picture shows it. Where that is a door on hinges, its leaf hangs on"
    return (f"{opens} {made} {hangs} over its whole height, and on nothing else: never on a line inside the opening.{comes} A handle at one of its "
            f"edges is at the free edge, never beside the post it hangs on. The doorway is as wide as in the first picture and in the same place: {posts} "
            f"where they stood, and no wall, post or panel has come between them.{shown}")


def _door_questions(doors: list[dict[str, Any]], closer: bool, ask: Any) -> list[dict[str, Any]]:
    """One fact of one door at a time, each asked for the fault, so that agreeing with the question never passes it."""
    out, first = [], rc4_clip_story.FIRST_PICTURE
    for door in doors:
        name, edge, other = _this_door(door, doors), door["edge"], door["other"]
        if not closer:  # (a picture cut closer shows everything larger)
            out.append(ask("end_doorway", f"Look only at the doorway of {name}: the opening in the wall between its two upright posts, whether a leaf stands in "
                           f"it or not. Against the image “{first}”, is that opening clearly narrower or wider, or has one of its posts moved to another "
                           "place on the wall? (unsure if people hide it or it is out of the picture)", "no",
                           f"the doorway of {name} is exactly as wide as in the first picture, with both its posts where they stood"))
        if door["state"] == "closed" or door["kind"] == UNSURE:
            continue
        if door["kind"] == SLIDES:
            if door["moved"]:
                out.append(ask("end_slides", f"Does the leaf of {name} stand turned out of the wall, as a door on hinges does, rather than flat along the wall? "
                               "(unsure if it is hidden or out of the picture)", "no", f"the leaf of {name} slides flat along its wall and never turns out of it"))
            continue
        if not door["moved"] or not door["wasShut"]:  # it stood open in the first picture, which shows where it hangs
            if edge or door["moved"]:
                out.append(ask("end_leaf", f"Does the open leaf of {name} hang on another edge of its doorway than in the image “{first}”, or stand on another side "
                               "of the wall? (unsure if it is hidden or out of the picture)", "no", f"the leaf of {name} hangs and stands as in the first picture"))
            continue
        or_other = "" if edge else ", or if this door slides, folds or lifts instead of turning on hinges"  # no text says how it is made
        line = (f"Is that edge anywhere else than at the {edge} post of the doorway: part of the way across the opening, or at the {other} post?" if edge else
                "Is that edge part of the way across the opening, with a stretch of the opening on both sides of it, rather than at one of the two posts of the doorway?")
        out.append(ask("end_hinge", f"Find the upright edge on which the open leaf of {name} turns, where the leaf meets the doorway. {line} (unsure if it is hidden "
                       f"or out of the picture{or_other})", "no", f"the leaf of {name} hangs on {f'the {edge} post' if edge else 'one of the two posts'} of its doorway, never on a "
                       "line inside the opening"))
        out.append(ask("end_handle", f"Find the handle, ring or knob on the open leaf of {name}. Is it beside the edge on which the leaf turns, rather than near the "
                       f"free edge that swings? (unsure if no handle shows{or_other})", "no",
                       f"the handle of {name} is at the free edge of its leaf, away from the {f'{edge} ' if edge else ''}post it hangs on"))
    return out


def needed(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]],
           hands: list[dict[str, Any]] | None = None, long: bool = False) -> bool:
    """Whether this clip gets a last picture: its approved words say how it ends, and somebody comes in or something is taken
    out during it (the picture it opens on cannot say how that looks), a door is stopped, or a dressed arm reaches in from
    where the camera is (``hands``: ``rc4_clip_story.reaching_in``), or it is long (``long``: see ``LONG_SEC``)."""
    ending = str(rc3_step4_words.shot_of(direction_doc, shot_id).get("exit_state") or "").strip()
    return bool(ending) and bool(long or found["people"] or found["items"] or hands
                                 or rc4_clip_story.stopped_doors(direction_doc, shot_id))


def is_long(duration_sec: Any) -> bool:
    """Whether a clip of this many seconds is long enough to lose its room without a last picture."""
    try:
        return float(duration_sec or 0.0) >= LONG_SEC
    except (TypeError, ValueError):
        return False


def last_frame_line(found: dict[str, list[dict[str, str]]], stopped: bool = False, long: bool = False) -> str:
    """What the clip is told of its last picture, and that what it shows for the first time was that thing all along: the video
    model knew a phone from its last frame only, and took another out of the bag (paid test, 2026-12-19). ``long``: that the
    place is the same at both ends."""
    names = [rc4_clip_story._the(i["name"]) for i in found["items"]]
    said = " and ".join(names)
    return " ".join([LAST_FRAME_LINE, *([ROOM_HOLDS] if long else []), *([NO_FURTHER] if stopped else []),
                     *([ONE_THING.format(names=said[:1].upper() + said[1:])] if names else []), rc4_clip_story.SOLID])


def prompt(direction_doc: dict[str, Any] | None, shot_id: str, *, names: dict[str, str], said: dict[str, str],
           found: dict[str, list[dict[str, str]]], beyond: dict[str, dict[str, str]], doors: list[str],
           look: str | None, wrong: list[str] | None = None, objects: list[str] | None = None,
           hands: list[dict[str, Any]] | None = None, places: list[dict[str, Any]] | None = None) -> str:
    """The request that changes the clip's first picture into its last one. ``wrong``: what the draw before got wrong.
    ``objects``: what is taken out during the shot and has a picture of its own here. ``places``: ``doors_at_end``."""
    shot, clean = rc3_step4_words.shot_of(direction_doc, shot_id), rc4_clip_story._clean
    out = ["The attached picture to edit is the FIRST picture of one film shot. Draw the LAST picture of the same shot, a few "
           "seconds later.",
           "KEEP exactly as in the first picture: the camera, the framing and the lens; every wall, the floor, the light; every door's "
           "frame, the edge it hangs on and the side it opens to; every thing in the room, its place, shape and colour; the drawing style."]
    if clean(shot.get("camera_movement")):
        out.append(f"CAMERA, as approved (where it moves, it has made that move by now, and nothing else about it changes): “{clean(shot['camera_movement'])}”")
    same = rc4_clip_story.called([(said[w], names[w]) for w in names if said.get(w) and said[w] != names[w]])
    out.append("WHAT HAS HAPPENED BY NOW, in the approved words:" + (f" (Names: {'; '.join(same)}.)" if same else ""))
    out += [f"- {names.get(str(a.get('actor_ref'))) or 'Someone'}: “{clean(a['instruction'])}”" for a in shot.get("acting") or []
            if isinstance(a, dict) and clean(a.get("instruction"))]
    out.append(f"THE PICTURE TO DRAW is this last moment, held still: “{clean(shot.get('exit_state'))}”")
    if clean(shot.get("composition")):
        out.append(f"How the approved direction lays the shot out: “{clean(shot['composition'])}”")
    out += [rc4_clip_story.comes_through(p["name"], beyond[p["id"]]) for p in found["people"] if p["id"] in beyond]
    out += [line for line in doors if rc4_clip_story.ONE_WAY not in line and rc4_clip_story.LAST_MOMENT not in line]  # how it moves is nothing a picture shows
    out += [line for d in places or [] if (line := stands(d, places or []))]
    out += [REACHING.format(name=h["name"], wears=h["wears"]) for h in hands or []]
    out += [f"In the picture by now: {name}. It is the very thing of the picture “{rc4_object_look.label(name)}”: the same shape, "
            "colours and material, at its natural size." for name in objects or []]
    out += [f"It must be so, whatever else is drawn: {m}. {MEETS}." for m in must_be(direction_doc, shot_id, doors)]
    out.append(rc4_clip_story.SOLID)
    if look:
        out.append(f"{look}\nOnly the part of a person that this framing holds is drawn.")
    if wrong:
        out.append("THE LAST TRY WAS WRONG. Put this right: " + "; ".join(wrong) + ".")
    out.append("Nothing else has changed. One single picture: no second panel, no arrow, no lettering. " + rc3_frame_prompt.NO_EFFECT_MARKS)
    return "\n".join(out)


def must_be(direction_doc: dict[str, Any] | None, shot_id: str, doors: list[str]) -> list[str]:
    """What must be so of a door somebody stops: how its edge and what stops it meet (the request and the close look)."""
    return rc4_close_look.stopped(doors, bool(rc4_clip_story.stopped_doors(direction_doc, shot_id)))


def questions(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]],
              beyond: dict[str, dict[str, str]], doors: list[str], objects: list[str] | None = None,
              hands: list[dict[str, Any]] | None = None, close: bool = False, places: list[dict[str, Any]] | None = None,
              closer: bool = False) -> list[dict[str, Any]]:
    """What the drawn picture is asked, beside the first picture: each answer that is not the expected one sends it back.
    ``close``: the picture is looked at from close by next, which puts right how a door and what stops it touch. A picture
    that was right but for a covered corner was drawn anew from nothing, and worse (shot 3-5, 2026-12-20). ``places``: ``doors_at_end``,
    asked one fact at a time; ``closer``: the picture is cut closer before it is asked about."""
    def ask(kind: str, question: str, expect: str, correction: str) -> dict[str, Any]:
        return {"kind": kind, "severity": "hard", "question": question, "expect": expect, "correction": correction}

    the, clean = rc4_clip_story._the, rc4_clip_story._clean
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    ending, moves = clean(shot.get("exit_state")), clean(shot.get("camera_movement"))
    meets = "".join(f" {MEETS}: {m}. A picture with that is a yes, also when only the tip of it touches or the gap is wide."
                    for m in must_be(direction_doc, shot_id, doors))
    leaf = ""
    if close and meets:
        leaf = "".join(f" It must also be so: {s}." for line in doors if rc4_clip_story.NEVER_SHUT in line and (s := rc4_clip_story.slants(line)))
        meets = (f"{leaf} How closely a door and what stops it touch is looked at later: what stops it may cover a little of its corner, reach a "
                 "little under it or stand a little away from it. That alone is never a no.")
    out = [ask("end_ending", f"Does the checked picture show this moment, as far as its framing can show it: “{ending}”?{meets}", "yes",
               f"show the approved last moment.{leaf}".rstrip(".") if leaf else "show the approved last moment"),
           ask("end_place", f"Compare it with the image “{rc4_clip_story.FIRST_PICTURE}”. Is it the same place from the same camera: the same "
               "walls, floor, light and things, and each door in the same frame, hanging on the same edge? (A door may stand more or less open.)"
               + (f" The camera has made its approved move by now, and what that changes of the view is right: “{moves}”" if moves else ""),
               "yes", "keep the place and the camera of the first picture")]
    for p in found["people"]:
        if p["id"] in beyond:
            door = the(beyond[p["id"]]["door"])
            out.append(ask("end_side", f"Does {p['name']}, or the part of them that shows, reach in from the other side of {door}, through its "
                           "opening, rather than stand on the camera's side in front of it?", "yes",
                           f"{p['name']} reaches in from beyond {door}, through its opening, never in front of it"))
    for h in hands or []:
        out.append(ask("end_sleeve", f"Look at the arm that reaches in from the edge of the checked picture. Does it wear what {h['name']} wears, in "
                       f"the same colour, as far down the arm as those clothes go ({h['wears']})? (Yes too where they leave that part of the "
                       "arm bare, or where only a hand shows.)", "yes", f"the arm that reaches in wears what {h['name']} wears: {h['wears']}"))
    for name in objects or []:
        label = rc4_object_look.label(name)
        out.append(ask("end_object", f"Look at {the(name)} in the checked picture and at the image “{label}”. Is it the same thing, with the same "
                       "main colour and the same kind of shape? (unsure if it is too small or turned away to tell)", "yes",
                       f"{the(name)} has the shape and the colours of its own picture"))
    for line in doors:
        if rc4_clip_story.NEVER_SHUT in line:
            door = the(line.split(":")[0])
            out.append(ask("end_shut", f"Is {door} fully shut in its frame, with no gap?", "no", f"{door} is not shut: what stops it keeps a gap open"))
    out += _door_questions(places or [], closer, ask)
    return [{"id": f"q{i + 1}", **q} for i, q in enumerate(out)]



def digest(first_picture: str, text: str, references: list[str]) -> str:
    """What a drawn last picture was made from: a later render uses it again only while this is the same."""
    return hashlib.sha256(json.dumps([VERSION, first_picture, text, references], ensure_ascii=False).encode()).hexdigest()


def usable(record: dict[str, Any] | None, made_from: str) -> bool:
    """Whether a clip's earlier last picture can be sent again: made from the same things, and found right."""
    return bool(record and record.get("imageUrl") and record.get("madeFrom") == made_from and not record.get("wrong"))
