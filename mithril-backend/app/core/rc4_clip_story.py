"""A clip tells the approved Direction (Step 6 story audit, 2026-12-19, part 1; ``rc4_story_in_clips_enabled``).

A clip was asked for in the video step's retelling of the shot, beside staging notes that could say something else: the
door that swings shut was sent as a door standing ajar, the man who puts his foot in the gap as already standing there.
The words a person approved were never sent. Now they are, word for word and in their order: how the shot opens, what
each person does, how it ends, its camera and its sound, and the effect of a moment that must land. The retelling stays
beside them in English, because the video model reads it best; the approved words win.

What staging says about the opening and the approved words contradict is put right from those words, and recorded. One
contradiction no text can put right: the clip opens on its approved picture, and that picture already shows a person or
an object that only comes in during the shot (``later``). Step 5 then leaves it out of the picture (``opening_doc``,
``left_for_later``), and a clip whose picture was drawn before that is held, before it is paid for (``hold``).

Pure: no I/O, no settings, no model call. Nothing here reads a story: only a shot's own fields and the names given.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.core import rc3_first_picture as first
from app.core import rc3_frame_prompt, rc3_input_images, rc3_key_shots, rc3_step4_words, rc3_world_model, rc4_shot_agreement, rc4_shot_contract
from app.core import rc3_scene_graph as sg

VERSION = "rc4.clipstory.v1"
HELD = "PICTURE_AHEAD_OF_STORY"
Whose = Callable[[list[str]], dict[int, str]]
NOT_YET = "not in the picture when the clip opens"  # in STAGING's line of somebody who only comes in later
DRAWN_WITHOUT = "notYetInPicture"  # on a frame: who and what its picture was asked to leave for later

# The rules below decide that something is not in the opening picture yet, which takes it out of a drawing and can hold a
# clip. So each asks for the whole sure form (who or what, the verb, and the place), never a verb alone: "a look of surprise
# appears on his face", "he pushes the key into the lock" and "she takes a letter out of the bag" bring nobody in and leave
# the bag where it is. A form they do not know is simply not found.
_PLACE_KO = r"(?:방|안|안쪽|실내|집|문|문틈|문간|문가|문턱|현관|현관문|화면|프레임|골목|복도|교실|가게|건물|입구|마당)"
# An English word that may stand before a noun: never one that starts another place ("into her slippers by the door").
_ADJ_EN = r"(?:(?!(?:by|at|near|of|to|from|on|in|into|with|behind|beside|through|and|or|the|a|an|as|while|for|onto|off|under|over)\b)[\w'’-]+ )"
_PLACE_EN = (r"(?:(?:the|a|an|her|his|their) )?" + _ADJ_EN + r"{0,3}?(?:room|frame|shot|picture|view|hall|hallway|corridor|apartment|house|home|"
             r"office|kitchen|studio|bedroom|bathroom|classroom|shop|store|alley|yard|garden|building|door|doorway|gate|entrance)\b(?! of\b)")
_BODY_KO = r"(?<![가-힣])(?:발|발끝|한쪽 발|오른발|왼발|구두|신발|손|손끝|오른손|왼손|팔|몸|몸통|어깨|다리|무릎|머리)(?:을|를|로)?\s"
_BODY_EN = r"\b(?:foot|shoe|boot|toe|hand|fingers|arm|elbow|shoulder|body|leg|knee|himself|herself|themselves)\b"
_INTO_GAP = r",? (?:firmly |hard |quickly |fast |deep |right |straight )?(?:into|in|between|through|inside) (?:the |a |its |his |her |their |that )?" + _ADJ_EN + (
    r"{0,3}?(?:gap|door|doorway|door frame|crack|opening)\b(?! (?:lock|handle|knob))")
_COMES_IN = re.compile(
    # a part of them goes into the gap of a door
    _BODY_KO + r"(?:[^.。]{0,24}\s)?(?:문틈|틈|문|문짝|문틀)[^.。]{0,24}?(?:(?:밀어|끼워|디밀어|집어|들이)\s*[넣밀민]|끼[운웠우])|"
    r"(?<![가-힣])(?:문틈|틈|문|문짝|문틀)\S*\s(?:[^.。]{0,16}\s)?" + _BODY_KO + r"[^.。]{0,24}?(?:(?:밀어|끼워|디밀어|집어|들이)\s*[넣밀민]|끼[운웠우])|"
    # they come in by a named way
    r"(?<![가-힣])" + _PLACE_KO + r"(?:\s*안)?(?:으로|로|에|을|를)\s+(?:[^.。,\s]+\s+){0,2}?(?:들어[서선설섰오온와왔]|뛰어\s*[드든들듭])|"
    r"(?<![가-힣])(?:문가|문간|문틈|모퉁이|화면|입구|복도|계단|어둠|골목)\S*\s+(?:[^.。,\s]+\s+){0,2}?나타[난나났]|"
    r"(?<![가-힣])모습을\s*드러[내낸낼냅냈]|"
    r"\b(?:thrusts?|push(?:es)?|shoves?|wedges?|jams?|sticks?|slides?|slips?|puts?|pokes?|forces?|plants?|squeezes?|inserts?|reach(?:es)?|"
    r"extends?|shoots?|drives?|kicks?|jerks?|thrusting|pushing|shoving|wedging|jamming|sticking|sliding|forcing|squeezing|reaching) [^.,;]{0,30}?"
    + _BODY_EN + _INTO_GAP + r"|" + _BODY_EN + r" (?:(?!of\b|is\b|are\b)[\w'’-]+ ){0,3}?(?:wedg|push|slid|slip|reach|jam|shoot|com|shov|thrust|pok|squeez)\w*(?: in)?"
    + _INTO_GAP + r"|"
    r"\benters? " + _PLACE_EN + r"|"
    r"(?<!voice )(?<!sound )(?<!light )(?<!wind )(?<!air )(?<!smoke )\b(?:comes?|steps?|walks?|runs?|rush(?:es)?|bursts?|slips?|strides?|hurr(?:y|ies)|darts?|storms?|barges?|sneaks?|squeezes?|ducks?|stumbles?|"
    r"staggers?|dash(?:es)?|leaps?) (?:back )?(?:in|into|in through|through|in from) " + _PLACE_EN + r"|"
    r"\b(?:appears?|emerges?) (?:in|at|from|from behind) (?:" + _PLACE_EN + r"|(?:the |a )?(?:corner|stairs|staircase|stairwell|dark|darkness|shadows|gap)\b)|"
    r"\b(?:comes?|appears?) (?:from )?around the corner\b|\b(?:shows|reveals) (?:himself|herself|themselves)\b", re.I)
# Somebody is in the opening picture though no name says so: then nobody is called late.
_SOMEBODY = re.compile(
    r"(?<![가-힣])(?:사람|남자|여자|남성|여성|사내|청년|소년|소녀|아이|노인|인물|주인공|일행|부부|연인|커플|모두|누군가|누구|엄마|아빠|어머니|아버지|"
    r"형사|경찰|학생|선생|군인|그[가는의를도]|그녀|둘[이은의]|(?:두|세|네|몇)\s*(?:명|사람)|실루엣|형체|그림자|뒷모습|옆모습|"
    r"얼굴|눈동자|눈[가빛썹매]|두 눈|입술|입가|뺨|볼|이마|턱|목덜미|어깨|가슴|손(?!잡이)|손가락|손등|주먹|발(?!코니|매트|판)|구두|맨발)|"
    r"\b(?:he|she|they|his|her|their|someone|somebody|everyone|everybody|man|men|woman|women|boys?|girls?|child|children|people|person|couple|"
    r"soldiers?|officers?|detectives?|police(?:man|woman)?|teacher|students?|mother|father|mom|mum|dad|brother|sister|lady|stranger|protagonist|"
    r"crowd|figure|silhouette|(?<!in )(?<!in the )shadow|face(?! of (?:the|a) (?:clock|building|cliff))|eyes?(?![- ](?:level|height|line)\b)|lips?|"
    r"mouth(?! of (?:the|a|an) (?:alley|tunnel|cave|street|river|corridor))|cheeks?|forehead|chin|nape|"
    r"(?<!left-)(?<!right-)(?<!second )hands?(?![- ](?:rail|made|written|held)\b)(?! side\b)(?! of (?:the|a) clock)|fingers?|fists?|"
    r"foot(?! of (?:the|a|his|her) (?:bed|stairs|door|wall|hill))|feet|shoes?(?![- ](?:cabinet|rack|closet|shelf|shop|store|box)\b)|"
    r"shoulders?|the two of|both of|back of (?:(?:his|her|their|the|a|[\w'’]+['’]s) )?(?:\w+ )?(?:head|neck|hand))\b", re.I)
_KO_WORD = r"[^.。,\s]*[^.。,\s을를고며]"  # a word between an object and its verb that starts no other object or action
_TAKEN_KO = (r"(?:을|를)\s+(?:" + _KO_WORD + r"\s+){0,4}?(?:꺼[내낸낼냅냈]|뽑[아는은을았]|빼\s*[드든들듭내낸낼냅냈]|집어\s*[드든들듭올]|주워)")
_OUT_OF = (r"(?:out\b|from (?:(?:her|his|their|the|a|an) )?(?:[\w'’-]+ ){0,2}(?:pocket|bag|coat|jacket|drawer|purse|backpack|box|case|"
           r"desk|table|shelf|floor|ground|holster|sleeve|pouch|wallet|basket|cupboard|cabinet|closet|wardrobe|fridge|refrigerator|sheath|"
           r"scabbard|belt|nightstand|counter|rack|wall|hook|bed|chair|sofa|drawers)\b)")
_TAKE = r"\b(?:takes?|pulls?|draws?|whips?|digs?|fish(?:es)?|slides?|snatch(?:es)?|grabs?|gets?|brings?|fumbles?) "
_DOOR = (r"(?<![가-힣])(?:문짝|(?:현관|대|방|철|뒷|앞|옆|쪽|유리|교실|나무|철제|자동|회전|미닫이|여닫이|화장실|욕실|침실|엘리베이터\s?)?문)")
_STEP = r"(?:[^.。,\s]*[^.。,\s이가]\s+){0,4}?"  # up to four words, none of them another subject
_SHUTTING = re.compile(
    _DOOR + r"(?:짝)?(?:\s*(?:하단|상단|아래쪽|윗부분|끝|모서리))?(?:이|가|은|는)\s+" + _STEP
    + r"(?:닫혀\s*[오온와가간갔]|닫히고\s*있|닫히는\s*(?:중|순간|찰나)|닫히려|닫힌다)|"
    r"(?:닫혀\s*오는|닫히는)\s+(?:[^.。,\s]+\s+){0,1}?" + _DOOR
    + r"|\bdoor (?:(?:is|was|slowly|quickly|already|still|heavily) ){0,3}(?:closing|(?:swinging|sliding|slamming|falling) (?:shut|closed))\b"
    r"(?! (?:her|his|the|a|an) )|\bdoor (?:(?:slowly|quickly|heavily) )?(?:swings|slides|slams|falls|closes)(?: (?:slowly|quickly|heavily))?(?: shut| closed)\b|"
    r"\bclosing (?:[\w-]+ )?door\b|"
    r"\bdoor(?:, [^.,;]{0,60},|(?: (?!and\b|but\b|as\b|while\b|when\b|until\b)[\w'’-]+){0,4}?) (?:(?:begins|starts) (?:to (?:close|shut|swing|slide|fall)\b|"
    r"(?:closing|swinging|sliding)\b)|is (?:about|beginning|starting) to (?:close|shut|swing shut)\b)(?! (?:her|his|the|a|an) )|"
    r"\bdoor (?:is )?(?:(?:quickly|slowly|being|already|still) ){0,2}(?:shutting|pushed (?:shut|closed))\b", re.I)
_DOOR_LINE = re.compile(r"^(?P<door>.+?) is (?P<value>open|closed|ajar)\b.*? at the start.*$")
WAITS = "waits"  # in ``later``'s answer, only when somebody does: in the picture where they stood, what they do comes later
WAITING = ("{name} is in this picture only where {name} already stood in the shot before, on that side of the door or the wall, as much of "
           "them as this camera sees there. What {name} does in this shot comes later: {name} stands wholly on the floor beyond the "
           "threshold, and no foot, hand or other part of {name} is in the opening or on this side of it yet.")
# Who is to stop the door stood in its path already, so the foot had nowhere to come from (shot 3-5, 2026-12-20).
CLEAR = (" {name} stands back from the door, farther from it than the door is wide: a wide piece of bare floor lies between the threshold and "
         "both shoes, and the door can swing shut past them without touching them.")
NEVER_SHUT = "it is never fully shut in this clip"
SOLID = ("Solid things only touch, they never pass into each other: each keeps its whole outline to its last corner, and where one is in "
         "front of another it covers it along one clean edge. (Only what the approved words put into something, through an opening "
         "or by force, goes into it.)")
ONE_WAY = "moves once and one way only"
# "pushes the door hard to close it" opens nothing.
_PUSHED_SHUT = re.compile(r"\b(?:pushes|pulls|pushing|pulling)\b(?=(?:(?!\bopen)[^.]){0,40}?\bdoor\b(?:(?!\bopen|\bthen\b|\band\b)[^.]){0,30}\b(?:clos|shut))", re.I)
_SHUTS = re.compile(r"닫(?:는|아|고|으|힌|혀|히)|\b(?:clos(?:e|es|ing)|shuts?|shutting)\b", re.I)
_HOW_OPEN = {"closed": 0, "ajar": 1, "open": 2}
MOMENTS_LABEL = "moments of the checked clip itself, in order, left to right and top to bottom"
FIRST_PICTURE = "first picture of the clip"  # the label the check sees it under
_THROUGH = re.compile(r"^Through the [^:]+: ")

TITLE = "STORY OF THIS CLIP (the approved direction, word for word; what happens comes from here, once, in this order):"
IN_ENGLISH = ("The same shot told in English, to help read the words above; where the two differ, the approved words win, "
              "and nothing is added to them:")
WINS = "On what happens, when, and what the clip opens and ends on, STORY OF THIS CLIP wins over every other text."
# Stage 6: the clip opens on a picture drawn from the positions approved in Step 4, which the shot's own words may tell otherwise.
WINS_AS_APPROVED = ("On what happens, when, and what the clip ends on, STORY OF THIS CLIP wins over every other text. On who is in the picture when "
                    "the clip opens, where they stand and how the doors are then, STAGING wins over every other text, as the first picture shows it.")
OPENS_AS_APPROVED = "- The clip opens on its first picture: who is there, where, and how the doors are is told in STAGING. The words for that moment: “{words}”"


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split()).replace("“", "'").replace("”", "'")


def _says(text: str, names: list[str]) -> bool:
    """Whether ``text`` names one of ``names``, or a name's last word ("핸드폰" of "나린의 알람용 핸드폰")."""
    for name in names:
        tail = (name.split() or [""])[-1].strip(".,")
        if len(tail) > 1 and re.search(rc3_step4_words._pattern(tail), text, re.I):
            return True
    return False


_NO_NAME = frozenset("the of in a an and at on from with to by for mr mrs ms miss dr sir lady lord young old".split())


def _named(text: str, names: list[str]) -> bool:
    """Whether ``text`` names a person by any part of a name: "Elizabeth" of "Elizabeth Bennet", "태오" of "강태오"."""
    for name in names:
        words = re.split(r"[\s·]+", name)
        for word in [w for w in words if w.lower().strip(".") not in _NO_NAME] or words:
            parts = [word, word[1:]] if re.fullmatch(r"[가-힣]{3}", word) else [word]
            if any(len(w) > 1 and re.search(re.escape(w) if re.search(r"[가-힣]", w) else rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])",
                                            text, re.I) for w in parts):
                return True
    return False


def _taken_out(action: str, names: list[str]) -> bool:
    """Whether ``action`` takes out one of ``names``: the thing itself, never what it is taken out of."""
    for name in names:
        tail = (name.split() or [""])[-1].strip(".,")
        if len(tail) < 2:
            continue
        one = re.escape(tail)
        if re.search(r"[가-힣]", tail):
            found = re.search(rf"{one}{_TAKEN_KO}", action)
        else:
            found = re.search(rf"{_TAKE}(?:out )?(?:(?!from\b|of\b)[\w'’-]+ ){{0,4}}{one}s?\b(?: [\w'’-]+)?,? {_OUT_OF}|"
                              rf"{_TAKE}out (?:(?!from\b|of\b)[\w'’-]+ ){{0,4}}{one}s?\b|"
                              rf"\bpicks? up (?:(?!from\b|of\b)[\w'’-]+ ){{0,4}}{one}s?\b|"
                              rf"\bpicks? (?:(?!from\b|of\b)[\w'’-]+ ){{0,4}}{one}s? up\b", action, re.I)
        if found:
            return True
    return False


# --- what only comes in during the shot ------------------------------------------------------------------------------


def _props_held(direction_doc: dict[str, Any] | None, shot_id: str) -> list[dict[str, Any]]:
    """The objects staging puts in somebody's hand, or on them, when the shot opens."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return []
    shots = sg._scene(graph).get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    state = sg.walk(graph)[0][index]
    return [{"id": str(key), "holder": str(p.get("holder")), "description": str(p.get("description") or "").strip().rstrip(".")}
            for key, p in (state.get("props") or {}).items()
            if p.get("holder") and (p.get("carry") or "hand") == "hand"]


def later(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None,
          english: dict[str, str] | None = None) -> dict[str, list[dict[str, str]]]:
    """``{"people": [{id, name}], "items": [{id, name}]}``: who staging has in the picture, and what it has in a hand, when
    the shot opens, while the approved words bring them in only during the shot. Sure cases only: the opening words do not
    name them (nor anybody unnamed), and the person's own action says they come in, or take it out.

    ``said_names``: entity ID to the name the words use; ``english``: to the name staging uses."""
    out: dict[str, list[dict[str, str]]] = {"people": [], "items": []}
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not rc3_step4_words.has_words(shot):
        return out
    said, english = said_names or {}, english or {}
    opening = str(shot.get("entry_state") or "")
    does: dict[str, str] = {}
    for act in shot.get("acting") or []:
        if isinstance(act, dict) and act.get("actor_ref"):
            does[str(act["actor_ref"])] = f"{does.get(str(act['actor_ref']), '')}\n{act.get('instruction') or ''}"
    seen = sg.in_frame_of(direction_doc, shot_id) or []
    held = _props_held(direction_doc, shot_id)
    there, stopping = _there_before(direction_doc, shot_id), set(who_stops(direction_doc, shot_id).values())
    for who in seen:
        names = [n for n in (said.get(who), english.get(who)) if n]
        if (said.get(who) and _COMES_IN.search(does.get(who, "")) and not _named(opening, names)
                and not _SOMEBODY.search(opening)):
            out.setdefault(WAITS, []) if who in there else None
            out[WAITS if who in there else "people"].append({"id": who, "name": english.get(who) or said[who],
                                                             **({"stops": True} if who in there and who in stopping else {})})
    described = _described(direction_doc)
    for prop in held:
        names = [n for n in (described.get(prop["id"]), prop["description"], *_called(said.get(prop["id"]) or "")) if n]
        taken = any(_taken_out(part, names) for part in does.get(prop["holder"], "").split("\n"))
        if prop["description"] and taken and not _says(opening, names):
            out["items"].append({"id": prop["id"], "name": prop["description"]})
    return out


_KEPT = re.compile(r",.*$|\s+(?:that is |which is )?(?:kept|held|tucked|stored|hidden|carried|worn|lying)\b.*$", re.I)


def brought_out(direction_doc: dict[str, Any] | None, shot_id: str, said: dict[str, str] | None) -> list[dict[str, str]]:
    """``[{id, name}]``: what is out of sight on somebody when the shot opens (a pocket, a bag) and in their hand at its end,
    and their own words take it out. Staging has the opening right, so ``later`` has nothing to put right there; but the
    picture the clip opens on cannot say how the thing looks (shot 3-6, 2026-12-20: the phone would have been invented)."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if graph is None or not rc3_step4_words.has_words(shot):
        return []
    shots = sg._scene(graph).get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    states = sg.walk(sg.up_to_shot(graph, index))[0]
    start, end = (states[i].get("props") or {} for i in (index, index + 1))
    described, out = _described(direction_doc), []
    for key, now in end.items():
        was, who = start.get(key) or {}, now.get("holder")
        name = _KEPT.sub("", str(now.get("description") or "").strip().rstrip("."))
        hidden = was.get("holder") == who and (was.get("contained_in") or (was.get("carry") or "hand") not in ("hand", "worn"))
        if not name or not who or not hidden or (now.get("carry") or "hand") != "hand":
            continue
        names = [n for n in (described.get(str(key)), name, *_called((said or {}).get(str(key)) or "")) if n]
        acts = [str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict) and str(a.get("actor_ref")) == str(who)]
        if any(_taken_out(part, names) for part in acts) and not _says(str(shot.get("entry_state") or ""), names):
            out.append({"id": str(key), "name": name})
    return out


_HAND = re.compile(r"손|팔|\b(?:hands?|arms?|forearms?|fingers?)\b", re.I)
# The one who watches a dream from where the camera is (``rc3_watchers``) reaches into it: the first picture of that shot had
# the arm in it already, a grey one (shot 1-4, 2026-12-20).
REACHES = ("NOT IN THIS PICTURE YET (it comes in only after this moment, so do not draw it): the hand and arm of {name}, who sees this "
           "from where the camera stands. Every hand and arm in this picture belongs to somebody named above.")
EYES = ("- {name} is not in the picture: the camera stands where {name} does and sees what {name} sees. No face or body of {name} "
        "comes into it.{hand}")


def eyes_of(direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str] | None) -> list[dict[str, Any]]:
    """``[{id, name, hand, wears}]``: who acts in the shot only from where the camera is, by its own words; ``hand``: a hand of
    theirs reaches into the picture, and not from the start."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not rc3_step4_words.has_words(shot):
        return []
    acts = [a for a in shot.get("acting") or [] if isinstance(a, dict)]
    seen = rc4_shot_agreement._seen_acting(shot) | set(sg.in_frame_of(direction_doc, shot_id) or [])
    out = []
    for who in dict.fromkeys(str(a.get("actor_ref")) for a in acts):
        if who in seen or not (names or {}).get(who):
            continue
        does = " ".join(str(a.get("instruction") or "") for a in acts if str(a.get("actor_ref")) == who)
        opens = _HAND.search(str(shot.get("entry_state") or "")) and _named(str(shot.get("entry_state") or ""), [names[who]])
        out.append({"id": who, "name": names[who], "hand": bool(_HAND.search(does)) and not opens, "wears": _wears(direction_doc, shot_id, who)})
    return out


def reaching_in(direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str] | None) -> list[dict[str, Any]]:
    """Whoever is the clip's camera and reaches a dressed arm into it during the clip."""
    return [e for e in eyes_of(direction_doc, shot_id, names) if e["hand"] and e["wears"]]


def only_faces_seen(performance: str, direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str] | None) -> str:
    """PERFORMANCE without whoever is the clip's camera: told of their shock and their gaze, the clip goes looking for a face."""
    unseen = tuple(f"{e['name']}: " for e in eyes_of(direction_doc, shot_id, names))
    return "\n".join(line for line in performance.split("\n") if not (unseen and line.startswith(unseen)))


def _wears(direction_doc: dict[str, Any] | None, shot_id: str, who: str) -> str:
    graph = sg._current_graph_with(direction_doc or {}, shot_id)
    shots = (sg._scene(graph).get("shots") or []) if graph else []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return ""
    return str(((sg.walk(graph)[0][index].get("characters") or {}).get(who) or {}).get("outfit") or "").strip().rstrip(".")


def reaching(direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str] | None) -> str | None:
    """The keyframe's line for a hand that only reaches in during the shot."""
    return "\n".join(REACHES.format(name=e["name"]) for e in eyes_of(direction_doc, shot_id, names) if e["hand"]) or None


def _there_before(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    """Who the shot just before in the same scene showed, and who still stands where they stood then. A viewer has just seen
    them there: a picture without them asks where they went (shot 3-5, 2026-12-20: he stood at the door, then nobody did)."""
    graph = sg._current_graph_with(direction_doc or {}, shot_id)
    shots = (sg._scene(graph).get("shots") or []) if graph else []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), 0)
    if not index:
        return set()
    states = sg.walk(graph)[0]
    before, now = ((states[i].get("characters") or {}) for i in (index - 1, index))
    return {str(i.get("entity_id")) for i in shots[index - 1].get("in_frame") or []
            if (c := now.get(i.get("entity_id"))) and c.get("present", True) and c.get("zone")
            and c["zone"] == (before.get(i.get("entity_id")) or {}).get("zone")}


def _described(direction_doc: dict[str, Any] | None) -> dict[str, str]:
    """``{item ID: its name in the story's own language}``."""
    return {str(a.get("asset_id"))[len(rc3_step4_words.ITEM):]: str(a.get("description") or "")
            for a in (direction_doc or {}).get("assets") or []
            if isinstance(a, dict) and str(a.get("asset_id") or "").startswith(rc3_step4_words.ITEM)}


def names_of_items(direction_doc: dict[str, Any] | None, shot_id: str) -> list[str]:
    """What the things in somebody's hand in this shot are called, in the story's words and in staging's."""
    described = _described(direction_doc)
    return [n for p in _props_held(direction_doc, shot_id) for n in (described.get(p["id"]), p["description"]) if n]


def _called(name: str) -> list[str]:
    """``name`` and the other everyday words for the same thing: the script's "핸드폰" is the Direction's "휴대폰"."""
    last = (name.split() or [""])[-1].strip(".,").lower()
    same = next((words for words in rc4_shot_contract.CONCEPTS.values() if last in {w.lower() for w in words}), ())
    return [name, *(w for w in same if len(w) > 1 and w.lower() != last)]


def put_away(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None = None) -> list[dict[str, str]]:
    """``[{id, name}]``: the things of this shot that staging rightly has in nobody's hand at the start, and that somebody
    takes out during it. Nothing said so, and the request names what comes later too: her phone was in her hand before she
    reached for it (shot 3-6, 2026-12-20). Not when the opening words name the thing: then it is there already.
    ``said_names``: entity ID to what the script calls it (a Direction's own description may be a whole sentence)."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not rc3_step4_words.has_words(shot):
        return []
    held, listed = {p["id"] for p in _props_held(direction_doc, shot_id)}, {str(a) for a in shot.get("asset_ids") or []}
    does = [str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict)]
    out = []
    for key, described in _described(direction_doc).items():
        name = str((said_names or {}).get(key) or described)
        names = _called(name) if name else []
        if key not in held and f"{rc3_step4_words.ITEM}{key}" in listed and any(_taken_out(act, names) for act in does) \
                and not _says(str(shot.get("entry_state") or ""), names):
            out.append({"id": key, "name": name})
    return out


_AFTER_IT = re.compile(r",|\s+(?:about|across|against|along|around|at|behind|beneath|beside|between|by|for|from|in|inside|into|near|on|onto|over|that|through|to|"
                       r"under|which|with|without)\b(?!-)", re.I)
_TOLD_NOT_NAMED = re.compile(r"다\.?$|\.\s")  # a description that is a sentence of its own, or more than one


# "letter lying on the table", "towel neatly folded on it": the thing may stand before such a word; "large painting on the wall" is one itself.
_MAY_BE_STATE = re.compile(r"\w{2,}(?:ed|ing|en|ly)$|(?:torn|hung|bent|worn|bound|left|kept|held|set|stuck|laid|thrown|drawn|cut|up|down|out|open|half)$", re.I)
_SO_MANY = frozenset("pair pairs bunch set stack pile couple handful".split())  # "pair of scissors" is scissors
_FULL_OF = frozenset("bundle bouquet box bag roll basket case sheaf pack packet armful tray".split())  # both the box and the letters


def _readings(name: str) -> tuple[list[list[str]], list[str]]:
    """``(the thing's name as words, in every way it may be read; the words after "of")``, without brackets and what its description adds.
    No list of words can tell "sword hanging on the wall" from "oil painting on the wall", so both ways count."""
    plain = re.sub(r"\([^)]*\)", " ", name).strip()
    if re.search(r"[가-힣]", plain):
        return [[w.strip(".,") for w in plain.split()]], []
    sentence = re.split(r"\.\s", plain)[0]
    head = _AFTER_IT.split(sentence, maxsplit=1)[0]

    def ways(words: list[str], goes_on: bool) -> list[list[str]]:
        out = [words] if words else []
        while goes_on and len(words) > 1 and _MAY_BE_STATE.match(words[-1]):
            words = words[:-1]
            out.append(words)
        return out
    thing, *of = ([w.strip(".,") for w in part.split()] for part in re.split(r"\s+of\s+", head, maxsplit=1))
    goes_on = len(head) < len(sentence.rstrip())
    if not of or not of[0] or not thing:
        return ways(thing, goes_on), []
    what, inside = thing[-1].lower(), ways(of[0], goes_on)
    return inside if what in _SO_MANY else [thing, *(inside if what in _FULL_OF else [])], of[0]


def _own_nouns(names: list[str]) -> list[str]:
    """What a thing goes by, without what its description adds: "bottle" of "pill bottle inside the top drawer of the desk", whose last word
    is another thing's; "photograph" and "father" of "photograph of her father"; "towel" of "towel draped on the bench"."""
    nouns = []
    for name in names:
        ways, of = _readings(name)
        nouns += [words[-1] for words in [*ways, *([of] if of else [])] if words]
    return [c for n in dict.fromkeys(nouns) if n for c in _called(n)]


def _one_of(word: str) -> str:
    """"glass" of "glasses", "knif" of "knife" and "knives"."""
    word = re.sub(r"(?<=ss|sh|ch)es$|(?<=x)es$", "", re.sub(r"ves$|(?<=i)fe$", "f", re.sub(r"(?<=\w\w)ies$", "y", word.lower())))
    return re.sub(r"(?<=\w\w)(?<!s)s$", "", word)


def same_thing(one: str, other: str) -> bool:
    """Whether two names may be one thing's: the same noun in one way to read them, and not each with a describing word of its own ("coat
    on the hook" and "coat", "pair of scissors" and "scissors"; not "single bed" and "toy doll bed")."""
    def of(name: str) -> list[tuple[str, set[str]]]:
        ways = [[w for w in words if w and w.lower() not in _NO_NAME] for words in _readings(name)[0]]
        return [(_one_of(words[-1]), {_one_of(w) for w in words[:-1]}) for words in ways if words]

    def noun(a: str, b: str) -> bool:
        short, long = sorted((a, b), key=len)
        return a == b or (len(short) > 3 and long.endswith(short))  # "phone" and "smartphone"
    if one.strip().lower() == other.strip().lower():
        return bool(one.strip())
    return any(noun(a, b) and (not about_a or not about_b or bool(about_a & about_b)) for a, about_a in of(one) for b, about_b in of(other))


# such a name says what it shows, not where it is
_SHOWS_IT = re.compile(r"사진|그림|지도|초상|조각|인형|\b(?:statue|carving|doll|photo(?:graph)?|picture|painting|drawing|sketch|portrait|poster|postcard|print|map|model|figurine)s?\b", re.I)
# only words that say it was lying there. Not "in": the vase of "flowers in a vase" is in the hand too; nor "on" alone: "food on a tray"
_LAY_THERE = r"(?:(?:still|now|neatly|loosely|carefully|half) )?(?:draped|hanging|hung|lying|laid|placed|leaning|resting|propped|sitting|standing)"
# what may well be in the hand with the thing on it, however big the place's record has it (one without a size gets a default one)
_CARRIED_TOO = re.compile(r"(?:쟁반|접시|바구니|상자|그릇|방석|쿠션|받침|판|책|천)$|\b(?:tray|plate|platter|saucer|dish|bowl|basket|box|case|cushion|pillow|board|clipboard|book|cloth)s?$", re.I)
_THERE = r"on top of|next to|in front of|on|atop|over|across|under|beneath|behind|beside|by|near|against"
_LAY_THERE_KO = r"(?:놓인|놓여진|걸린|걸쳐진|올려진|세워진|기대진|(?:놓여|걸려|걸쳐|세워져|기대어)\s?(?:있는|있던)|(?:걸쳐|올려|세워|기대)\s?(?:놓은|둔))"


def off_its_place(name: str, places: list[str]) -> str:
    """The name of a thing in somebody's hand without where it lay before: "wet towel" of "wet towel draped on the bench", "젖은 수건" of
    "벤치에 걸쳐진 젖은 수건". The name brought the bench along, into another room (paid test 5D-3, 2026-12-29). Only where the words say
    that it lay at one of ``places``, the furniture of the approved place; what is not plainly said so stays as it is."""
    if _SHOWS_IT.search(name):
        return name
    for place in sorted({p.strip() for p in places if p and p.strip() and not _CARRIED_TOO.search(p.strip())}, key=len, reverse=True):
        if re.search(r"[가-힣]", place):
            m = re.match(rf"(?:\S+\s+)?{re.escape(place)}(?:\s*(?:위|옆|밑|아래|앞|뒤))?에\s+{_LAY_THERE_KO}\s+(\S.*)$", name.strip())
            if m:
                return m[1]
            continue
        # to the end of the name, or of this part of it: "draped on the old bench, still wet"
        m = re.match(rf"([^,]*?[^\s,]),?\s+{_LAY_THERE}\s+(?:{_THERE})\s+(?:(?:the|a|an|its|his|her|their)\s+)?(?:[\w'-]+\s+){{0,2}}?{re.escape(place)}\s*(?=,|$)(.*)$",
                     name.strip(), re.I)
        if m and (last := m[1].split()[-1].lower()) not in _NOT_ITS_END and not last.endswith("ly"):
            return m[1] + m[2]
    return name


_NOT_ITS_END = frozenset("a an and are be been found from in is left lying of on or seen still that the to was were which with".split())


def _maybe_says(text: str, names: list[str]) -> bool:
    """Whether ``text`` may speak of the thing: any word of its name, its colour or stuff too ("the papers" for "folded paper contract").
    Where a name gives nothing to ask for (one syllable, a whole sentence in Korean), it may."""
    korean = bool(re.search(r"[가-힣]", text))
    asked = [n for n in (re.sub(r"\([^)]*\)", " ", n).strip() for n in names) if bool(re.search(r"[가-힣]", n)) == korean]
    if not asked or (korean and any(_TOLD_NOT_NAMED.search(n) for n in asked)):
        return True
    for name in asked:
        words = [w.strip(".,") for w in name.split()] if korean else \
            [w.strip(".,") for w in _AFTER_IT.split(re.split(r"\.\s", name)[0], maxsplit=1)[0].split() if w.lower() not in _NO_NAME]
        if not words or len(words[-1]) < 2:
            return True
        if any(_says(text, _called(w if korean else re.sub(r"(?<=\w\w)s$", "", w))) for w in words if len(w) > 1):
            return True
    return _says(text, _own_nouns(asked))


def taken_later(direction_doc: dict[str, Any] | None, shot_id: str, picture: dict[str, Any],
                said_names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """``[{id, name, names, who, eyes}]``: the things staging has somebody take in hand during the shot, and in no hand of the picture it
    opens on (``picture``: ``rc4_approved_picture.of_shot``). ``who``: who takes it; ``eyes``: whose eyes staging has on it only once it is
    out: it is out of sight when the shot opens, or what they react to is its being taken. "Looking at the contract" was sent with "her
    hand on the closed drawer", and she was drawn reading it (paid test 5D-2, 2026-12-28).

    Read from staging, not from the verbs of the acting. It may well lie in plain sight, so nothing here says it is not in the picture.
    Nothing at all is said of a thing somebody of the picture touches, nor of one the opening words may speak of: then the two could
    disagree. ``said_names``: ``put_away``."""
    graph, shot = sg._current_graph_with(direction_doc, shot_id), rc3_step4_words.shot_of(direction_doc, shot_id)
    if graph is None or not rc3_step4_words.has_words(shot):
        return []
    shots = sg._scene(graph).get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    props = sg.walk(sg.up_to_shot(graph, index))[0][index].get("props") or {}
    opening, described, people = str(shot.get("entry_state") or ""), _described(direction_doc), {str(p) for p in picture["people"]}
    touched = {str(t["id"]) for things in (picture.get("holding") or {}).values() for t in things}
    in_hand = [str(p.get("description") or "") for p in props.values() if str(p.get("holder")) in people and (p.get("carry") or "hand") == "hand"]
    takes: dict[str, list[tuple[int, str]]] = {}
    for k, e in enumerate(shots[index].get("events") or []):
        if e.get("verb") not in ("pick_up", "hand_over"):
            continue
        if e.get(first.AT_CUT) is True or e.get(first.TIMING) == first.UNDER_WAY:
            touched.add(str(e.get("target")))  # the first picture shows it done or under way: whatever comes after, a hand is on it
        else:
            takes.setdefault(str(e.get("target")), []).append((k, str(e.get("actor"))))
    out = []
    for key, acts in takes.items():
        prop = props.get(key) or {}
        holder = str(prop.get("holder") or "")
        out_of_sight = bool(prop.get("contained_in") or (holder and (holder not in people or (prop.get("carry") or "hand") not in ("hand", "worn"))))
        name = str(prop.get("description") or "").strip().rstrip(".")
        names = [n for n in ((said_names or {}).get(key) or described.get(key), name) if n]
        if not name or key in touched or (holder in people and not out_of_sight) or _maybe_says(opening, names) \
                or any(same_thing(name, h) for h in in_hand):  # another of its kind is in a hand
            continue
        out.append({"id": key, "name": name, "names": names, "who": sorted({who for _, who in acts}), "eyes": sorted(
            str(p.get("entity_id")) for p in shots[index].get("performances") or []
            if p.get("gaze") == key and (out_of_sight or p.get("reacts_to") in {f"{shot_id}#{k}" for k, _ in acts}))})
    return out


def in_no_hand(taken: list[dict[str, Any]]) -> str | None:
    """The keyframe request's line for ``taken_later``: true of a thing in a drawer and of one on the table."""
    return f"IN NOBODY'S HAND YET (taken in hand only after this moment): {'; '.join(t['name'] for t in taken)}." if taken else None


def eyes_free(performance: str | None, taken: list[dict[str, Any]], names: dict[str, str]) -> str | None:
    """The PERFORMANCE block without "looking at" for whoever's eyes are on a thing that is not out yet (``taken_later``)."""
    at = {(str(names.get(p)), t["name"]) for t in taken for p in t["eyes"]}
    if not performance or not at:
        return performance
    out = []
    for line in performance.split("\n"):
        for thing in (t for who, t in at if line.startswith(f"{who}: ")):  # a gaze that follows the body's direction stays
            line = line.replace(f"; looking at {thing}", "", 1)
        out.append(line)
    return "\n".join(out)


def acted_before(acted: dict[str, str], taken: list[dict[str, Any]]) -> dict[str, str]:
    """``rc4_approved_acting.opening_words`` up to where they come to one of those things, for who takes it: the picture is the moment
    before. Nothing of them where what is left says nothing of a face."""
    from app.core import rc4_approved_acting  # noqa: PLC0415 - it reads this module

    out = {}
    for who, said in acted.items():
        nouns = _own_nouns([n for t in taken if who in t["who"] for n in t["names"]])
        parts = re.split(r"(?<=[,;.!?])\s+", said)
        kept = next((k for k, part in enumerate(parts) if nouns and _says(part, nouns)), len(parts))
        left = said if kept == len(parts) else " ".join(parts[:kept]).rstrip(",; ")
        if left == said or (left and rc4_approved_acting._A_FACE.search(left)):
            out[who] = left
    return out


def not_there(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None,
              said_names: dict[str, str] | None = None) -> set[str]:
    """The asset IDs of things the Direction lists for a shot that nobody has there and none of its words name: the phone of
    the next scene went as a picture into the dream before it (shot 1-4, 2026-12-20)."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not spec or not rc3_step4_words.has_words(shot):
        return set()
    there = {str(p.get("entityId")) for p in spec.get("props") or []}
    words = " ".join([*(str(shot.get(f) or "") for f in ("entry_state", "composition", "focus", "exit_state")),
                      *(str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict))])
    out = set()
    for asset in shot.get("asset_ids") or []:
        key = str(asset)[len(rc3_step4_words.ITEM):] if str(asset).startswith(rc3_step4_words.ITEM) else ""
        name = str((said_names or {}).get(key) or "") if key else ""
        if name and key not in there and not _says(words, _called(name)):
            out.add(str(asset))
    return out


def taken_out_in(direction_doc: dict[str, Any] | None, shot_id: str, prop_id: str) -> bool:
    """Whether the thing is only taken out during this shot, so its first picture does not show it."""
    return any(i["id"] == prop_id for i in later(direction_doc, shot_id, None)["items"])


# --- Step 5: the picture the clip opens on ---------------------------------------------------------------------------


def opening_doc(direction_doc: dict[str, Any], shot_id: str, found: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    """The loaded Direction with the people of ``found`` not in this shot's first picture, for every reader of the scene
    (never stored). The document itself when there is nobody."""
    gone = {p["id"] for p in found["people"]}
    graphs = direction_doc.get("sceneGraphs")
    if not gone or not isinstance(graphs, dict):
        return direction_doc

    def scene(graph: Any) -> Any:
        if not isinstance(graph, dict):
            return graph
        if isinstance(graph.get("scene"), dict):
            return {**graph, "scene": scene(graph["scene"])}
        if not any(s.get("shot_id") == shot_id for s in graph.get("shots") or []):
            return graph
        return {**graph, "shots": [
            {**s, "in_frame": [i for i in s.get("in_frame") or [] if i.get("entity_id") not in gone]}
            if s.get("shot_id") == shot_id else s for s in graph["shots"]]}

    return {**direction_doc, "sceneGraphs": {
        k: {**e, "graph": scene(e.get("graph"))} if isinstance(e, dict) else e for k, e in graphs.items()}}


def without_later(spec: dict[str, Any] | None, found: dict[str, list[dict[str, str]]]) -> dict[str, Any] | None:
    """The shot spec without the objects that are taken out only during the shot."""
    gone = {i["id"] for i in found["items"]}
    return {**spec, "props": [p for p in spec.get("props") or [] if str(p.get("entityId")) not in gone]} if spec and gone else spec


def left_for_later(found: dict[str, list[dict[str, str]]]) -> str | None:
    """The keyframe request's line for what is not in the picture yet."""
    parts = [f"{p['name']}, and no part of them" for p in found["people"]] + [f"{i['name']} in a hand" for i in found["items"]]
    lines = [f"NOT IN THIS PICTURE YET (it comes in only after this moment, so do not draw it): {'; '.join(parts)}."] if parts else []
    lines += [WAITING.format(name=p["name"]) + (CLEAR.format(name=p["name"]) if p.get("stops") else "") for p in found.get(WAITS) or []]
    return "\n".join(lines) or None


def whom_the_picture_left_out(frame: dict[str, Any] | None) -> list[str]:
    """The people this frame's current picture was asked to leave for later, by ID."""
    mark = (frame or {}).get(DRAWN_WITHOUT) or {}
    return [str(p) for p in mark.get("people") or []] if mark.get("imageKey") and mark["imageKey"] == (frame or {}).get("imageKey") else []


def as_drawn(found: dict[str, list[dict[str, str]]], frame: dict[str, Any] | None) -> dict[str, list[dict[str, str]]]:
    """``later``'s answer for the clip of a picture that is there: whom it was asked to leave out still comes in later, though
    today's picture would show them waiting where they stood."""
    left = set(whom_the_picture_left_out(frame))
    out = [p for p in found.get(WAITS) or [] if p["id"] in left]
    if not out:
        return found
    rest = [p for p in found[WAITS] if p["id"] not in left]
    return {**{k: v for k, v in found.items() if k != WAITS}, "people": [*found["people"], *out], **({WAITS: rest} if rest else {})}


def drawn_without(found: dict[str, list[dict[str, str]]], image_key: str) -> dict[str, Any]:
    """What a keyframe records with its picture: the IDs it was asked to leave for later."""
    return {"imageKey": image_key, "people": [p["id"] for p in found["people"]], "items": [i["id"] for i in found["items"]]}


# --- Step 6: the retelling (06) ---------------------------------------------------------------------------------------

_RETOLD = ("start_state", "visual_instruction")  # the storyboard step's own words for the picture


def own_words_only(storyboard: dict[str, Any], direction_doc: dict[str, Any] | None) -> dict[str, Any]:
    """The storyboard 06 reads, without another model's words for a shot that has the approved ones: they told the paid
    test's 06 of a phone in her hand and a shoe in the door before either was there. The picture itself is attached."""
    return {**storyboard, "frames": [
        {k: v for k, v in f.items() if k not in _RETOLD}
        if rc3_step4_words.has_words(rc3_step4_words.shot_of(direction_doc, str(f.get("shot_id")))) else f
        for f in storyboard.get("frames") or []]}


def facts_as_approved(facts: list[dict[str, Any]], direction_doc: dict[str, Any] | None,
                      said_names: dict[str, str] | None, later_in: Any = None) -> list[dict[str, Any]]:
    """``rc3_handoff_carry.shot_facts`` in line with the approved words, as the picture and STAGING are: nobody is in the
    first frame who only comes in later, no hand holds what is taken out later or what the words do not know, and what
    comes later is listed as happening during the shot (06 writes no other change of hands or people). ``later_in``
    (stage 6, ``rc4_approved_clip.later_in``): who comes later as approved in Step 4, in place of what the words say of it."""
    out = []
    for fact in facts:
        shot_id = str(fact.get("shot_id"))
        english = sg.names_for_shot(direction_doc, shot_id)
        found = later(direction_doc, shot_id, said_names, english)
        if later_in is not None:
            found = later_in(direction_doc, shot_id, found, english, said_names or {})
        people = {p["id"] for p in found["people"]}
        gone = {i["name"] for i in found["items"]} | {p["description"] for p in _unnamed(direction_doc, shot_id) if p["description"]}
        start = fact.get("start_frame")
        if not isinstance(start, dict) or not (people or gone):
            out.append(fact)
            continue
        # "X" and "X (its condition)" are the same thing in a hand
        seen = [{**who, "holding": [h for h in who.get("holding") or [] if not any(h == g or str(h).startswith(f"{g} (") for g in gone)]}
                for who in start.get("in_frame") or []]
        coming = [f"{p['name']} comes into the picture; no part of them is in the first frame." for p in found["people"]]
        coming += [f"{i['name'][:1].upper()}{i['name'][1:]} is taken out; it is in nobody's hand in the first frame." for i in found["items"]]
        out.append({**fact, "start_frame": {
            **start,
            "in_frame": [w for w in seen if w.get("ref") not in people],
            "partly_in_frame": [w for w in start.get("partly_in_frame") or [] if w.get("ref") not in people],
            "not_in_frame": [*(start.get("not_in_frame") or []),
                             *({k: w[k] for k in ("ref", "name", "where") if k in w} for w in seen if w.get("ref") in people)],
        }, "during_shot_after_start_frame": [*coming, *(fact.get("during_shot_after_start_frame") or [])]})
    return out


# --- Step 6: the clip -------------------------------------------------------------------------------------------------


def hold(found: dict[str, list[dict[str, str]]], frame: dict[str, Any]) -> str | None:
    """Why this clip must not be rendered from ``frame``'s picture, or None. Only where the request that drew the picture
    asked for the person or the object; a picture whose request is not known is not called wrong."""
    done = frame.get(DRAWN_WITHOUT) or {}
    done = done if done.get("imageKey") == frame.get("imageKey") else {}  # of another picture: says nothing of this one
    # A line that says who is elsewhere asks for nobody. The line about what is not in the picture yet stays: a picture that
    # was made from it carries the mark above, and without the mark it is the request of a redraw that never finished.
    asked = "\n".join(x for x in rc3_input_images.uncited(str(frame.get("sentPrompt") or "")).split("\n") if not x.startswith("Not in frame:"))
    shown = [x["name"] for kind in ("people", "items") for x in found[kind]
             if x["id"] not in (done.get(kind) or []) and (x["name"].lower() in asked.lower() or _says(asked, [x["name"]]))]
    if not shown:
        return None
    what = " and ".join(dict.fromkeys(shown))
    return (f"This shot's picture already shows {what}, but in the approved direction that comes in only during the shot, so "
            "the clip would start after its own action. Draw this shot's picture again in Storyboard, then make the clip. "
            "Nothing was rendered or charged.")


def staging(text: str | None, direction_doc: dict[str, Any] | None, shot_id: str,
            found: dict[str, list[dict[str, str]]], doors_told: bool = True, whose: Whose | None = None) -> tuple[str | None, list[str]]:
    """``(STAGING, what was put right)``: the notes about the opening brought in line with the approved words. ``doors_told`` off
    (stage 6): the doors are as they were approved in Step 4, and the words are not asked again. ``whose`` (stage 6): which line
    tells of whom, where a name alone does not say it."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not text or not rc3_step4_words.has_words(shot):
        return text, []
    opening, lines, changed = str(shot.get("entry_state") or ""), text.split("\n"), []
    for i, line in enumerate(lines):
        # Who lies in bed and "sits down" was told to go the wrong way (shot 2-1, 2026-12-20).
        for name in re.findall(r"(?:^In this shot: |\. )([^.]+?) sits down(?=\.)", line) if line.startswith("In this shot: ") else []:
            if any(re.match(rf"In frame: {re.escape(name)} .*\blying\b", other) for other in lines):
                lines[i] = lines[i].replace(f"{name} sits down.", f"{name} sits up.")
                changed.append("sits up")
    doors = [i for i, line in enumerate(lines) if _DOOR_LINE.match(line)]
    if doors_told and len(doors) == 1:
        m = _DOOR_LINE.match(lines[doors[0]])
        assert m is not None
        now = None
        if _SHUTTING.search(opening) and m["value"] != "open":
            now = f"{m['door']} is swinging shut when the clip opens; it is still moving."
        elif m["value"] == "closed" and rc3_step4_words._OPENS.search(opening) and not rc3_step4_words._SHUT.search(opening):
            now = f"{m['door']} is being opened when the clip opens."
        if now:
            lines[doors[0]] = now
            lines = [line for line in lines if not _THROUGH.match(line)]
            changed.append("door")
    told_of = whose(lines) if whose else None
    for person in found["people"]:
        for i, line in enumerate(lines):
            if told_of.get(i) == person["id"] if told_of is not None else line.startswith(f"In frame: {person['name']} "):
                lines[i] = f"{line.rstrip('.')}; {NOT_YET}, only once the STORY brings them in."
                changed.append("person")
    gone = {i["name"] for i in found["items"]} | {
        p["description"] for p in _unnamed(direction_doc, shot_id) if p["description"]}
    emptied = hands_free("\n".join(lines), gone)
    if emptied != "\n".join(lines):
        lines = emptied.split("\n")
        changed.append("item")
    for item in found["items"]:
        lines.append(f"{item['name'][:1].upper()}{item['name'][1:]} is in nobody's hand when the clip opens; it is taken out during it.")
    return "\n".join(lines), list(dict.fromkeys(changed))


HANGS = re.compile(r": it hangs on its \w+ edge\b.*? and opens (toward|away from) the camera\b")
ONE_LEAF = ("it is a hinged door, not a sliding one: one flat leaf as wide as its opening, which only turns on its hinges and never slides along "
            "its frame, folds or splits in two")
# The door is solid in a clip as in a picture: a hand reached through it for the inside handle (3-9), and it swung through
# a leg (3-5, 2026-12-20). Said of every door that moves.
SOLID_DOOR = ("it is solid: a hand, arm, foot or anything else that meets it stops at its surface and never passes into or through "
              "it; whoever moves it holds it only on their own side, by the handle or the face turned to them")


def slants(line: str) -> str | None:
    """How a door that is not shut stands in its frame, from the line ``doors_move`` gives of it; None for one that slides."""
    # Told only "at a slant away from the camera", three of four pictures slanted it the other way (shot 3-5, 2026-12-20).
    m = HANGS.search(line)
    far = ("rises from there: the free corner stands on the floor beyond the threshold, further from the camera, so it is a little higher in the picture "
           "than the corner at the hinges") if m and m.group(1) != "toward" else (
           "runs down from there: the free corner stands on the floor this side of the threshold, nearer to the camera, so it is a little lower in the "
           "picture than the corner at the hinges")
    return m and (f"{_the(line.split(':')[0])} is a hinged door, not a sliding one: one flat leaf as wide as its opening, turned on its hinges {m.group(1)} the camera: its corner at "
                  f"the hinges is at the threshold, and in the picture its lower edge {far}; it never lies flat along the threshold, and there is no second leaf. It is nearly shut: the leaf covers most of its opening, and "
                  "the gap left beside its free edge is hardly wider than what stops it")


# A door that goes sideways (or up) has a leaf that turns on nothing, whatever a plan of the place says of its hinges.
_SLIDES = re.compile(r"미닫이|슬라이드|슬라이딩|자동문|엘리베이터|승강기|셔터|회전문|\b(?:sliding|slides?|pocket door|automatic|elevator|lift|shutter|"
                     r"roll(?:er|-up)|revolving|shoji|fusuma)\b", re.I)


def doors_move(direction_doc: dict[str, Any] | None, shot_id: str, after: str | None = None,
               record: dict[str, Any] | None = None, camera: dict[str, Any] | None = None) -> list[str]:
    """How each door that moves in this shot moves, as lines for the video model, which shut a door it was told only
    "swings shut", and opened it again to the wrong side (paid test, 2026-12-19). From staging: whether the door is ever
    shut in this clip. From the approved place (``record``) and the camera its picture was planned with (``camera``): the
    edge it hangs on and the side it opens to. ``after``: the shot that goes straight on from this one
    (``rc4_clip_joins.going_on``). And, as a line of its own, that it only closes or only opens: a door with a short way to go
    swung to and fro for the rest of the time; not said where it has to do both or lets somebody through.
    [] for a shot no door moves in: a door at rest is not spoken of."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return []
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    states = sg.walk(sg.up_to_shot(graph, index))[0]
    start, end = (dict(states[i].get("openings") or {}) for i in (index, index + 1))
    words = rc3_step4_words.shot_of(direction_doc, shot_id)
    held = set(stopped_doors(direction_doc, shot_id))
    shutting = len(start) == 1 and _SHUTTING.search(str(words.get("entry_state") or ""))
    still = len(start) == 1 and after and _SHUTTING.search(str(
        rc3_step4_words.shot_of(direction_doc, after).get("entry_state") or ""))
    described = {str(o.get("opening_id")): o for o in (scene.get("geography") or {}).get("openings") or []}
    acting = "\n".join(str(a.get("instruction") or "") for a in words.get("acting") or [] if isinstance(a, dict))
    both_ways = bool(rc3_step4_words._OPENS.search(_PUSHED_SHUT.sub(" ", acting)) and _SHUTS.search(acting)) or _passes(states[index], states[index + 1])
    out = []
    for key, was in start.items():
        now = end.get(key, was)
        if was == now and key not in held and not shutting:
            continue
        o = _the_door(record, direction_doc, shot_id, key, len(start)) if record else None
        name = str((described.get(key) or {}).get("description") or (o or {}).get("label") or "").strip().rstrip(".")
        if not name or (o or {}).get("kind", "door") != "door":
            continue
        parts = []
        way = "closes" if shutting or _HOW_OPEN.get(now, 0) < _HOW_OPEN.get(was, 0) else "opens" if now != was else None
        if o and camera and not _SLIDES.search(f"{name} {o.get('label') or ''} {o.get('labelKo') or ''} {o.get('look') or ''}"):
            edge = rc3_world_model.hinge_edge(o, rc3_world_model.pose_of(camera))
            side = o.get("swingInto") and ("toward the camera" if o["swingInto"] == camera.get("room") else "away from the camera")
            if edge and side:
                parts.append(f"it hangs on its {edge} edge, as the first picture shows it, and opens {side}; it turns only there and "
                             "only on that side, and its frame stops it: it never swings through the frame to the other side; " + ONE_LEAF)
                if way_shut := _closed_by(o, record, acting, closes=way == "closes"):
                    parts[-1] += way_shut
                if (told := rc3_step4_words.leaf_side(words)) and told != edge:
                    parts[-1] += f"; where the words have it come from the {told}, this is the side"
        if (was != "closed" or shutting) and (now != "closed" or still):
            parts.append(f"{NEVER_SHUT}: a gap is open from the first picture to the last")
        if way or key in held:
            parts.append(SOLID_DOOR)
        if parts:
            out.append(f"{name[:1].upper()}{name[1:]}: {'; '.join(parts)}.")
        if way and not both_ways:
            out.append(f"{name[:1].upper()}{name[1:]} {ONE_WAY}: from how far open the first picture shows it, it only {way}, evenly, and then "
                       "it rests. It never turns back and never swings to and fro; the light on it stays as it is.")
    return out


def _passes(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Whether somebody is somewhere else, or has come or gone, when the shot ends: a door may have let them through."""
    people = [{k: (c.get("zone"), c.get("present")) for k, c in (s.get("characters") or {}).items()} for s in (before, after)]
    return people[0] != people[1]


# --- who is on the other side of a door -------------------------------------------------------------------------------

_DEPTH = re.compile(r", in (?:the )?(?:foreground|middle ground|background)\b")


def beyond_a_door(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None = None,
                  camera: dict[str, Any] | None = None, stand: str | None = None) -> dict[str, dict[str, str]]:
    """``{entity ID: {"door", "there", "here"}}``: everybody who stands on the other side of a door from the camera when the
    shot opens. The clip that was told "in the foreground, outside the front door" while its camera stood inside put a shoe
    on the camera's side of a shut door (paid test 2026-12-19). By the approved place and the camera its picture was planned
    with; without them by the zone the camera stands in (``stand``, else staging's own). {} where the side is not known."""
    inputs = rc3_world_model.shot_inputs(direction_doc, shot_id)
    if not inputs:
        return {}
    graph = sg._current_graph_with(direction_doc, shot_id)
    described = {str(o.get("opening_id")): str(o.get("description") or "") for o in (
        sg._scene(graph).get("geography") or {}).get("openings") or []} if graph else {}
    zone, out = stand or inputs.get("cameraZone"), {}
    for person in inputs["people"]:
        for key, door in inputs["doorZones"].items():
            ends, labels = door["between"], door["labels"]
            if len(ends) != 2 or person["zone"] not in ends:
                continue
            mine = ends.index(person["zone"])
            if record and camera:
                rooms = [(rc3_world_model.resolve_zone(record, z, label) or {}).get("room") for z, label in zip(ends, labels, strict=True)]
                apart = rooms[1 - mine] == camera.get("room") and rooms[mine] not in (None, camera.get("room"))
                if None in rooms:
                    apart = zone == ends[1 - mine]
            else:
                apart = zone == ends[1 - mine]
            if apart:
                out[person["entityId"]] = {"door": described.get(key, "").strip().rstrip(".") or "the door",
                                           "there": str(labels[mine] or "").strip().rstrip("."),
                                           "here": str(labels[1 - mine] or "").strip().rstrip(".")}
                break
    return out


def on_their_side(text: str | None, found: dict[str, list[dict[str, str]]], beyond: dict[str, dict[str, str]],
                  names: dict[str, str] | None, whose: Whose | None = None) -> str | None:
    """STAGING with everybody beyond a door said to be there, never "in the foreground", and with where those come from who
    come in during the shot. ``whose``: as in ``staging``."""
    if not text or not beyond:
        return text
    late, lines = {p["id"] for p in found["people"]}, text.split("\n")
    told_of = whose(lines) if whose else None
    for who, side in beyond.items():
        name = (names or {}).get(who)
        for i, line in enumerate(lines):
            if not name or (told_of.get(i) != who if told_of is not None else not line.startswith(f"In frame: {name} ")):
                continue
            lines[i] = _DEPTH.sub("", line, count=1) + f" {comes_through(name, side)}" if who in late else _DEPTH.sub(
                f", beyond {_the(side['door'])}", line, count=1)
    shown = [line for line in lines if line.startswith("In frame: ")]
    coming = [(names or {}).get(p) for p in late if p in beyond]
    nobody_yet = all(told_of.get(i) in late and told_of[i] in beyond for i, line in enumerate(lines) if line.startswith("In frame: ")) if (
        told_of is not None) else all(any(line.startswith(f"In frame: {n} ") for n in coming if n) for line in shown)
    if shown and coming and nobody_yet:
        # Nobody is there yet: the place is the camera's side of the door, not theirs.
        side = next(beyond[p] for p in late if p in beyond)
        lines = [f"Place: {side['here']}{line[len('Place: ' + side['there']):]}" if side["there"] and side["here"]
                 and line.startswith(f"Place: {side['there']}") else line for line in lines]
    return "\n".join(lines)


def comes_through(name: str, side: dict[str, str]) -> str:
    """Where somebody comes from who is on the other side of a door when the shot opens."""
    there = f" ({side['there']})" if side["there"] else ""
    return (f"{name} is beyond {_the(side['door'])}{there} and comes from there, only through its opening: the part of them that "
            "shows first shows in the opening and reaches from the far side toward the camera (a foot or a hand pushed through points "
            "toward the camera's side, not along the door). Nobody stands or steps in front of "
            f"{_the(side['door'])} on the camera's side.")


def _the(name: str) -> str:
    return name if re.match(r"(?:the|a|an|his|her|their)\b", name, re.I) or "'s " in name else f"the {name}"


# Also said alone, where the place was changed after the picture was drawn: what it says now is not what the picture shows, but
# the picture still holds for the whole clip (shot 3-2, 2026-12-20, was told nothing).
STAYS = ("PLACE (the walls, floor, doors, windows, furniture and light stay exactly as the first picture shows them until the "
         "last; nothing of the place appears, vanishes, moves or changes colour).")
BUT_THE_STORY = "Only a door or a thing that somebody moves in the STORY moves, as it says."


# Research of the clip text 2026-12-30 (``rc4_clip_out_of_picture_enabled``): the clip was told by name of things its first
# picture does not show (the furniture deeper in the room, the door behind the camera), so the video model drew them: in 3-4
# a grey door stood behind Eunho for 2.3 s that is in no plan. Where nothing of the place is uncovered in the shot but more of
# the same (``rc4_clip_review_words.nothing_new_in_view`` says where), those names are left out and that is said.
UNCOVERED = ("- When people move or the camera comes closer, what comes into view behind and beside them is only more of this "
             "same place, as it looks right next to it, with nothing new in it.")


def staged_move(direction_doc: dict[str, Any] | None, shot_id: str) -> tuple[str | None, bool]:
    """How staging moves this shot's camera, and whether anybody opens a door in it (one opened and shut again in the shot
    stands at its end as at its start). (None, False) without a staging."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    shot = next((s for s in sg._scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), {}) if graph else {}
    return (shot.get("camera") or {}).get("move"), any(e.get("verb") == "open" for e in shot.get("events") or [])


def place_stays(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None,
                camera: dict[str, Any] | None, in_picture_only: bool = False) -> str | None:
    """The place for the video model, which was told nothing of it and papered the corridor like the room behind the door:
    all stays as the first picture shows it, and what each side of a door that stands open in this clip is made of.
    ``in_picture_only``: without the list of what would stand beyond a door should more of it show."""
    if not record or not camera or not camera.get("room"):
        return None
    rooms, here = rc3_world_model._rooms(record), str(camera["room"])

    def said(room: str) -> str:
        r = rooms.get(room) or {}
        made = str(r.get("finishes") or "").strip().rstrip(".")
        return f"{_the(str(r.get('label') or room))}{f' ({made})' if made else ''}"

    out = [f"{STAYS[:-1]}:", f"- The camera is in {said(here)}."]
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is not None:
        shots = sg._scene(graph).get("shots") or []
        index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
        states = sg.walk(sg.up_to_shot(graph, index))[0]
        start, end = (dict(states[i].get("openings") or {}) for i in (index, index + 1))
        for key, was in start.items():
            o = _the_door(record, direction_doc, shot_id, key, len(start))
            far = next((r for r in (o or {}).get("rooms") or [] if r != here), None)
            if not o or not far or here not in o["rooms"] or o.get("kind") == "window" or (was == "closed" and end.get(key, was) == "closed"):
                continue
            more = was != "open" and end.get(key, was) == "open" or ((shots[index].get("camera") or {}).get("move") or "static") != "static"
            things = [str(x.get("label")) for x in record.get("objects") or [] if more and not in_picture_only and x.get("room") == far
                      and not x.get("doorOf") and x.get("label")]
            out.append(f"- Beyond {_the(str(o.get('label') or 'door'))} is {said(far)}" + (
                f"; should more of it come into view, what stands there is: {', '.join(things)}" if things else "")
                + ". Each side keeps its own walls.")
    return "\n".join(out)


# Owner review of clips 3-3 and 3-4 (2026-12-20): "the camera may move, but the room has to stay the same". The first picture
# was drawn from a list of what stands where (the kitchenette in the middle and low, the window at the far left, other walls
# plain); the clip was told only what the walls are made of. As the camera moved in or back, the model made the room up
# again: in 3-3 the sink and the window turned into a plain wall, in 3-4 a tall glass door came in on the right.
DRAWN_FROM = ("THE PLACE AS THE FIRST PICTURE SHOWS IT (the words the first picture was drawn from): every wall, window, door "
              "and piece of furniture named here stays in the same spot, with the same look, for the whole clip. The camera "
              "may move: when it comes closer, they stay behind and beside the people where they were, partly hidden; when it "
              "moves back or turns, they are still there, the same, and come back into view in their places. Nothing named "
              "here vanishes or turns into a plain wall, and no door, window, glass panel or furniture the first picture "
              "and these words do not have comes into view.")
_PLACE_HEAD = "PLACE: "


def place_drawn(picture_request: str | None, in_picture_only: bool = False) -> str | None:
    """The PLACE paragraph of the first picture's own request (``rc3_frame_prompt``), word for word, under ``DRAWN_FROM``;
    None where that request has none. Without the numbers of that request's pictures: the clip is sent others.
    ``in_picture_only``: without the line of what the picture does not show, and with ``UNCOVERED`` at its end. What is only
    behind somebody stays named (it shows when they move), and so does a door out of the camera's view: the clip's DOORS
    describe it, and this line alone says that it is not in the picture."""
    text = rc3_input_images.uncited(str(picture_request or ""))
    at = 0 if text.startswith(_PLACE_HEAD) else text.find("\n\n" + _PLACE_HEAD) + 2
    if at == 1:  # not found
        return None
    end = text.find("\n\n", at)
    block = text[at:end if end >= 0 else len(text)].strip()
    if len(block) <= len(_PLACE_HEAD):
        return None
    lines = block[len(_PLACE_HEAD):].split("\n")
    if in_picture_only:
        lines = [*(line for line in lines if not line.startswith(rc3_frame_prompt.NOT_DRAWN)), UNCOVERED]
    return "\n".join([DRAWN_FROM, *lines])


def stopped_doors(direction_doc: dict[str, Any] | None, shot_id: str) -> list[str]:
    """The doors somebody stops during this shot."""
    return sorted(who_stops(direction_doc, shot_id))


def who_stops(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """``{door: who stops it}`` of this shot (staging's ``blockedBy`` at its end and not at its start)."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return {}
    shots = sg._scene(graph).get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    states = sg.walk(graph)[0]
    held = [{k: str(v["blockedBy"]) for k, v in (states[i].get("openingsV2") or {}).items() if (v or {}).get("blockedBy")} for i in (index, index + 1)]
    return {k: who for k, who in held[1].items() if k not in held[0]}


# Only who came into view during the shot was told which way his foot points. Who was seen from the start pushed it along the door:
# its tip then lay over the door's corner or under it in eleven of twelve last pictures (shot 3-5, 2026-12-20).
STOPS = ("{name} stops {door} from beyond it, in the last moment before it would shut. The foot or hand that does it goes straight toward the "
         "camera through the narrow gap that is left, over the threshold: its tip is the part nearest to the camera, the heel or wrist is behind it on "
         "the far side. It never points sideways along {door}. The free edge of {door} presses against the side of it, and nothing of it is in "
         "front of {door} or under it. {door_} hides whatever of {name} is behind its leaf.")
# Told nothing of when, the clip shut the door, opened it again and only then set the foot down; told that the foot is there first, it
# stood in the way from the start and the door stopped half open (shot 3-5, 2026-12-20, the owner: she pushes, then the foot comes).
LAST_MOMENT = "comes at the last moment"
WHEN = ("How {name} stops {door} " + LAST_MOMENT + ": while {door} swings, {name} stands back where the first picture shows them, and nothing of them is in "
        "the way. {door_} is pushed on until only a narrow gap is left. Only then, before it can shut, the foot or hand shoots forward into that "
        "gap, {door} hits the side of it and stops dead. {door_} is never shut, and never opens again.")


def stops_from_beyond(direction_doc: dict[str, Any] | None, shot_id: str, beyond: dict[str, dict[str, str]],
                      names: dict[str, str] | None) -> list[str]:
    """How somebody on the other side of a door stops it, and (a line with ``LAST_MOMENT``, for the clip only) when."""
    out = []
    for who in dict.fromkeys(who_stops(direction_doc, shot_id).values()):
        if who in beyond and (names or {}).get(who):
            door = _the(beyond[who]["door"])
            out += [line.format(name=(names or {})[who], door=door, door_=door[:1].upper() + door[1:]) for line in (STOPS, WHEN)]
    return out


def what_must_happen(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]],
                     beyond: dict[str, dict[str, str]], doors: list[str], place: bool = False) -> list[dict[str, Any]]:
    """The check's questions about whether the clip did what the approved words say, beside those staging gives: a door that
    must not shut or turn back, a thing taken out that must stay one thing, things that meet and must only touch, from where
    somebody comes, how the clip ends, and whether the place stayed (``place``: the clip's first picture goes to the check
    under ``FIRST_PICTURE``). Each asks for the whole clip, from its first moment to its last."""
    def ask(kind: str, question: str, expect: str, correction: str) -> dict[str, Any]:
        return {"kind": kind, "severity": "soft", "question": question, "expect": expect, "correction": correction,
                "dimension": "story", "impact": "critical"}

    out = []
    for line in doors:
        if NEVER_SHUT in line:
            name = _the(line.split(":")[0])
            out.append(ask("door_shut", f"Look at {name} in every moment of the clip, above all in the middle. Is there any moment when it is "
                           "fully shut in its frame, with no gap left?", "no", f"never shut {name} in this clip"))
        if ONE_LEAF in line:
            name = _the(line.split(":")[0])
            out.append(ask("one_leaf", f"Follow {name} through the moments in their order, above all while it moves. Is there any moment when it looks like "
                           "two panels, folds or slides sideways in its frame, rather than turning on its hinges as one flat leaf?", "no",
                           f"{name} stays one flat leaf that turns on its hinges"))
        if ONE_WAY in line:
            name = _the(line.split(f" {ONE_WAY}")[0])
            out.append(ask("door_turns_back", f"Follow {name} through the moments in their order. Does it ever turn back (open wider and then close, "
                           "or close and then open wider), or swing out through its frame to the other side?", "no",
                           f"{name} moves once and one way only, and stays on its own side of its frame"))
    for item in found["items"]:
        out.append(ask("one_thing", f"Follow {_the(item['name'])} from the first moment any of it shows, even half hidden in a hand, to the last. Does "
                       "each side of it (its front, its back, its edges) keep the same colour and shape throughout, with no different one seen first?", "yes",
                       f"{_the(item['name'])} is one and the same thing from the first moment it shows"))
    for line in doors:
        if LAST_MOMENT in line:
            name = line.split(" stops ")[0].removeprefix("How ")
            out.append(ask("stopped_late", f"Follow the door and {name} through the moments in their order. Does the door first swing until it is nearly shut, "
                           f"with {name}'s feet and hands still back and out of its way, and only then a foot or hand of {name} moves forward into the narrow gap "
                           "and stops it? Answer no when it stands in the way from the start, or the door stops half open.", "yes",
                           f"the door swings until nearly shut, and only then {name} moves into the gap and stops it"))
    if doors or found["items"]:
        out.append(ask("only_touch", "Look closely at every spot where two solid things meet in the clip (a door and what is in its gap, a hand and what "
                       "it holds). Is there any moment when one cuts into, melts into or passes through the other, "
                       "though the approved words do not say so? (A hand in a bag or a key in its lock is right.)", "no",
                       "where two solid things meet they only touch, and each keeps its whole outline"))
    for p in found["people"]:
        side = beyond.get(p["id"])
        if side:
            out.append(ask("comes_from", f"When {p['name']}, or a part of them, comes into the picture: do they come from the other side of "
                           f"{_the(side['door'])}, through its opening? (Answer no when they come from this side of it, or stand in front of a "
                           "shut door.)", "yes", f"bring {p['name']} in from beyond {_the(side['door'])}, through its opening"))
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if rc3_step4_words.has_words(shot) and _clean(shot.get("exit_state")):
        out.append(ask("ending", f"Is this what the last moment of the clip shows, as far as the picture can show it: “{_clean(shot['exit_state'])}”?",
                       "yes", "end the clip on its approved ending"))
    if place:
        out.append(ask("place_stays", f"Compare the whole clip with the image “{FIRST_PICTURE}”. Do the walls, floor, doors, windows and furniture "
                       "keep their places, shapes and colours until the end? (A camera that moves and a door that is opened or closed are no "
                       "change.)", "yes", "keep the place as in the clip's first picture"))
    return out


def moments(seconds: float) -> list[float]:
    """When to take the stills the story check sees beside the clip: three a second, 12 to 24 of them, first to last."""
    count = min(24, max(12, round(seconds * 3)))
    return [round(max(0.0, seconds - 0.1) * i / (count - 1), 3) for i in range(count)]


def with_story_check(checked: dict[str, Any] | None, found: dict[str, Any]) -> dict[str, Any] | None:
    """The clip's check with the story check's questions, answers and findings in it: one verdict for the page. ``storyCheck``
    says which model answered, what it cost, and whether it could run at all."""
    from app.core import rc3_visual_qa as vq  # noqa: PLC0415

    mark = {k: found.get(k) for k in ("model", "costUsd", "callKey", "error")}
    if checked is None:
        return {**found, "storyCheck": mark} if found.get("items") else None
    out = {**checked, "storyCheck": mark}
    if found.get("error") or not found.get("items"):
        return out
    for key in ("items", "answers", "findings"):
        out[key] = [*(checked.get(key) or []), *(found.get(key) or [])]
    if not checked.get("error"):
        out["level"] = vq.level_of(out["findings"])
    if "storySeverity" in checked or "storyReview" in checked:
        out.update(vq.story_summary(out["findings"]))
    return out


_SHUT_BY_PUSH = re.compile(r"밀어\s*(?:서\s*)?닫|\bpush(?:es|ing)?\b[^.]{0,40}\b(?:clos|shut)", re.I)


def _closed_by(o: dict[str, Any], record: dict[str, Any], acting: str, *, closes: bool = False) -> str:
    """How a door that is pushed shut in the words, or (``closes``) that closes in this shot, moves in the approved place: a
    door that opens into the corridor is pulled shut from the room, whoever does it (shot 3-5, 2026-12-20). Shot 3-9 closed
    its door "from outside" with no push in the words, was told nothing, and a hand went through the door for the handle."""
    if not closes and not _SHUT_BY_PUSH.search(acting):
        return ""
    rooms = {r["roomId"]: rc3_world_model._thing(r["label"]) for r in record.get("rooms") or [] if r.get("label")}
    far = o.get("swingInto")
    near = next((r for r in o.get("rooms") or [] if r != far), None)
    return f"; it is closed by pulling it from {rooms[near]}, and by pushing it from {rooms[far]}" if near in rooms and far in rooms else ""


def _the_door(record: dict[str, Any], direction_doc: dict[str, Any] | None, shot_id: str, key: str, doors: int) -> dict[str, Any] | None:
    """The approved place's door that staging calls ``key``: by its ID, by the two zones it joins, or the only one there is."""
    found = rc3_world_model._opening_for(record, key)
    if found:
        return found
    inputs = rc3_world_model.shot_inputs(direction_doc, shot_id, None) or {}
    named = rc3_world_model.doors_by_zones(record, inputs).get(key)
    if named:
        return rc3_world_model._opening_for(record, named)
    only = [o for o in record.get("openings") or [] if o.get("kind") == "door"]
    return only[0] if len(only) == 1 and doors == 1 else None


def hands_free(text: str, names: Any) -> str:
    """STAGING without ``names`` in anybody's hand ("holding X", with X's condition beside it)."""
    lines = text.split("\n")
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        one = re.escape(name) + r"(?: \([^)]*\))?"
        for i, line in enumerate(lines):
            if not line.startswith("In frame: ") or "holding " not in line:
                continue
            new = re.sub(rf"holding {one} and ", "holding ", line)
            new = re.sub(rf"(holding .*?) and {one}(?=[,.])", r"\1", new) if new == line else new
            lines[i] = re.sub(rf", holding {one}(?=[,.;])", "", new) if new == line else new
    return "\n".join(lines)


def _unnamed(direction_doc: dict[str, Any] | None, shot_id: str) -> list[dict[str, str]]:
    """What staging leaves in a hand in a shot whose words neither list nor name it (``rc3_step4_words.unnamed_items``)."""
    held = _props_held(direction_doc, shot_id)
    spec = {"props": [{"entityId": p["id"], **p} for p in held]}
    return rc3_step4_words.unnamed_items(direction_doc, shot_id, spec)


_OF_THE_FACE = {"record_hair", "expression", "identity", "mouth"}  # what a shot of no more than a hand or a foot cannot answer


def asked_as_approved(items: list[dict[str, Any]], direction_doc: dict[str, Any] | None, shot_id: str,
                      spoken: bool = False, part: bool = False) -> list[dict[str, Any]]:
    """The check's questions about a made clip, without whether somebody holds what the approved words do not know of.
    ``spoken``: the clip was asked for with its own lines, so a mouth that moves is no fault, and what is said is no
    lettering. ``part``: only a part of a person is in the shot, so nothing is asked about a face or hair."""
    if part:
        items = [i for i in items if i.get("kind") not in _OF_THE_FACE]
    gone = {p["description"] for p in _unnamed(direction_doc, shot_id) if p["description"]}
    if spoken:
        items = [{**i, "question": f"{i['question']} Words that are only spoken are not lettering."} if i.get("kind") == "text" else i
                 for i in items if not (i.get("kind") == "mouth" and str(i.get("question")).startswith("Does anyone's mouth"))]
    return [i for i in items if i.get("kind") != "holding" or not any(
        re.search(rf"holding {re.escape(g)}(?= \(|\?)", str(i.get("question"))) for g in gone)]


# A clip of two pairs of shoes cut to the faces above them, and to somebody else's, halfway (shot 3-5, 2026-12-20): its request
# told the faces, the feelings and how the clip before ended, and nothing said that the close-up holds.
CLOSE_UP = ("- This whole clip is one close-up, framed as its first picture frames it: whatever that picture leaves out (faces, heads, "
            "upper bodies) stays out until the last moment, and the clip never cuts or moves to it.")


def shows_only_that(text: str) -> str:
    """The request of such a clip without the words that ask to keep faces: there are none, nor bags on shoulders."""
    text = text.replace("keep every character's face, hair and clothes as they appear in it", "keep everything as it appears in it")
    return re.sub(r"(?m)^(In frame: .*?), wearing .+? worn on [^,\n]+?(?=[,.])", r"\1", text)


def stays_on_a_detail(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None) -> bool:
    """Whether the clip shows no more than a detail from its first picture to its last: the picture is one
    (``rc3_frame_prompt.on_a_detail``), and how the shot ends and what its camera does name no face either."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    return rc3_frame_prompt.on_a_detail(spec) and not rc4_shot_agreement.names_a_face(
        f"{_clean(shot.get('exit_state'))}\n{_clean(shot.get('camera_movement'))}")


def look_on_a_detail(look: str | None, direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """The LOOK block of such a clip: what each of them wears, and at the floor what they wear there."""
    if not look:
        return look
    low = rc3_step4_words.camera_hints(rc3_step4_words.shot_of(direction_doc, shot_id)).get("floor")
    title, *lines = look.split("\n")
    out, who = [title], ""
    for line in lines:
        if not line.startswith("wearing "):
            who = line.split(":")[0]
            continue
        worn = rc3_frame_prompt.worn_low(line[len("wearing "):]) if low else line[len("wearing "):]
        out.append(f"{who}: wearing {worn.rstrip('.')}.")
    return "\n".join(out) if len(out) > 1 else None


def called(pairs: list[tuple[str, str]]) -> list[str]:
    """Who each name of the approved words is. One name two people share (somebody and their younger self) is said once, with
    both: "X is A; X is B" made one of them the other."""
    whose: dict[str, list[str]] = {}
    for name, who in dict.fromkeys(pairs):
        whose.setdefault(name, []).append(who)
    return [f"{name} is {who[0]}" if len(who) == 1 else f"{name} is {' or '.join(who)}, whichever of them the words speak of"
            for name, who in whose.items()]


def block(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None,
          english: dict[str, str] | None, before: str | None = None, close_up: bool = False, as_approved: bool = False) -> str | None:
    """The shot's approved words as the clip's story, or None where the Direction has none. ``before``: part 2's line.
    ``close_up`` (``stays_on_a_detail``): said, in place of how the clip before ended, which tells of faces. ``as_approved``
    (stage 6): the clip opens on the approved positions, which STAGING tells."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not rc3_step4_words.has_words(shot):
        return None
    said, english = said_names or {}, english or {}
    acts = [a for a in shot.get("acting") or [] if isinstance(a, dict) and _clean(a.get("instruction"))]
    words = " ".join([_clean(shot.get("entry_state")), _clean(shot.get("exit_state")), *(_clean(a["instruction"]) for a in acts)])
    cast = list(dict.fromkeys([*(str(a.get("actor_ref")) for a in acts), *english]))
    same = called([(said[c], english[c]) for c in cast
                   if said.get(c) and english.get(c) and said[c] != english[c] and said[c] in words])
    out = [TITLE]
    if same:
        out.append(f"- Names: {'; '.join(same)}.")
    for one in eyes_of(direction_doc, shot_id, english):
        sleeve = f", in the sleeve of what {one['name']} wears ({one['wears']})" if one["wears"] else ""
        out.append(EYES.format(name=one["name"], hand=f" The hand and forearm that reach in from the lower edge are {one['name']}'s{sleeve}."
                               if one["hand"] else ""))
    if close_up:
        out.append(CLOSE_UP)
    elif before:
        out.append(before)
    out.append(OPENS_AS_APPROVED.format(words=_clean(shot.get("entry_state"))) if as_approved else
               f"- The clip opens on: “{_clean(shot.get('entry_state'))}”")
    beat: Any = None
    for act in acts:
        who = english.get(str(act.get("actor_ref"))) or said.get(str(act.get("actor_ref"))) or "Someone"
        together = act.get("beat_id") is not None and act.get("beat_id") == beat
        out.append(f"- {'At the same moment' if together else 'Then'} {who}: “{_clean(act['instruction'])}”")
        beat = act.get("beat_id")
    if _clean(shot.get("exit_state")):
        out.append(f"- The clip ends on: “{_clean(shot.get('exit_state'))}”")
    if _clean(shot.get("camera_movement")):
        out.append(f"- Camera: “{_clean(shot.get('camera_movement'))}”")
    if _clean(shot.get("audio_intent")):
        out.append("- Sound of this clip only; music these words name is added later, so make none: "
                   f"“{_clean(shot.get('audio_intent'))}”")
    intent = next((x for x in rc3_key_shots.shot_intent(direction_doc) if x.get("shot_id") == shot_id), {})
    if intent.get("key") and _clean(intent.get("effect")):
        out.append("- This is a moment the film depends on. Give it room: let it be read clearly before the clip ends. "
                   f"What the viewer should feel: “{_clean(intent['effect'])}”")
    return "\n".join(out)


def with_story(text: str, story: str, opens: str | None = None) -> str:
    """The clip's request with the story first and the retelling after it, named as such. ``opens``: the sentence of
    first-frame mode, which stays the first thing said."""
    # 06 numbers the pictures it was shown; the clip is sent its own only.
    rest = re.sub(r"\bapproved keyframe,? \(?image \d+\)?", "first frame" if opens else "approved keyframe", text.strip())
    head = ""
    if opens and rest.startswith(opens):
        head, rest = f"{opens}\n\n", rest[len(opens):].strip()
    return f"{head}{story}\n\n{IN_ENGLISH}\n{rest}"


def door_facts(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None,
               camera: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every door of this shot as facts of the approved place, for the clip text's door lines (``rc4_clip_review_words``)
    and the short video text (``rc4_compact_prompt``): its name and look, its size in metres, the edge it hangs on and the side it opens to as the camera sees it, whether it moves and which
    way, whether a gap stays open, how it is moved from each side, and whether it is the only door of the rooms seen. The
    video model drew a wooden door that is in no plan, four times too wide, when told of a door by name only (3-3, 3-4,
    2026-12-20). Without the camera the picture was planned with (a place approved again since), the same facts but the
    edge and the swing. [] without the place or a scene graph."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None or not record:
        return []
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    states = sg.walk(sg.up_to_shot(graph, index))[0]
    start, end = (dict(states[i].get("openings") or {}) for i in (index, index + 1))
    words = rc3_step4_words.shot_of(direction_doc, shot_id)
    held = set(stopped_doors(direction_doc, shot_id))
    shutting = len(start) == 1 and bool(_SHUTTING.search(str(words.get("entry_state") or "")))
    described = {str(o.get("opening_id")): o for o in (scene.get("geography") or {}).get("openings") or []}
    acting = "\n".join(str(a.get("instruction") or "") for a in words.get("acting") or [] if isinstance(a, dict))
    here = str((camera or {}).get("room") or "")
    seen = {here} | {r for o in record.get("openings") or [] if here in (o.get("rooms") or []) for r in o.get("rooms") or []}
    doors_seen = [o for o in record.get("openings") or [] if o.get("kind", "door") == "door"
                  and (not camera or set(o.get("rooms") or []) & seen)]
    out = []
    for key, was in start.items():
        o = _the_door(record, direction_doc, shot_id, key, len(start))
        if not o or o.get("kind", "door") != "door":
            continue
        name = str(o.get("label") or (described.get(key) or {}).get("description") or "").strip().rstrip(".")
        if not name:
            continue
        now = end.get(key, was)
        way = "closes" if shutting or _HOW_OPEN.get(now, 0) < _HOW_OPEN.get(was, 0) else "opens" if now != was else None
        span = o.get("span") or []
        width = round(((span[1][0] - span[0][0]) ** 2 + (span[1][1] - span[0][1]) ** 2) ** 0.5, 2) if len(span) == 2 else None
        slides = bool(_SLIDES.search(f"{name} {o.get('labelKo') or ''} {o.get('look') or ''}"))
        edge = None if slides or not camera else rc3_world_model.hinge_edge(o, rc3_world_model.pose_of(camera))
        opens = camera and o.get("swingInto") and ("toward the camera" if o["swingInto"] == here else "away from the camera")
        out.append({
            "key": key, "name": name, "look": str(o.get("look") or "").strip().rstrip("."), "width": width,
            "height": o.get("height"), "edge": edge, "opens": None if slides else opens or None, "slides": slides,
            "state": was, "way": way, "held": key in held,
            "gap": (was != "closed" or shutting) and now != "closed" and bool(way or key in held),
            "movedBy": _closed_by(o, record, acting, closes=True).removeprefix("; it is closed by ").strip() if way else "",
            "only": len(doors_seen) == 1, "rooms": list(o.get("rooms") or []), "id": o.get("openingId"), "end": now,
        })
    return out
