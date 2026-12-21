"""A face the story keeps hidden, read from the approved words (story check of 2026-12-19, cause 4;
``rc4_shot_agreement_enabled``).

The Direction wrote that the boy's face is lost in the light behind him, and the item "never shown" was nowhere a fact the
picture's request or its check knew, so the picture showed his face. The words are enough: in this shot, or (when something
hides the face, and not only the frame's edge) in the whole scene until the words show it, or always when the person's own
Step 3 description says so.

``hidden`` gives who, and the words that say it. The request then says it above every reference picture, no face picture of
them is sent, and the check asks it as a question a picture may not fail. Korean and English. Pure.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import english_text, rc3_step4_words, rc4_shot_agreement
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm

_FACE = r"(?:얼굴|이목구비|생김새|\bface\b|\bfacial features\b)"
_EYES = r"(?:눈가|눈매|눈동자|두\s*눈|\beyes\b)"
_HID = (r"(?:묻혀|묻힌|묻히|가려|가린|가리(?!키|켜|킨)|보이지\s*않|안\s*보이|알아볼\s*수\s*없|분간할\s*수\s*없|드러나지\s*않|드러내지\s*않|"
        r"식별(?:되지|할\s*수\s*없)|(?:그림자|어둠|그늘)에\s*(?:잠|덮|묻)|감춰|감추|감춘|"
        r"\b(?:hidden|obscured|lost in|lost to|cannot be (?:seen|recogni[sz]ed|made out)|can't be (?:seen|made out)|unseen|not (?:visible|seen|shown|recogni[sz]able)|"
        r"never (?:seen|shown|visible)|cannot be read|too dark to (?:see|make out|read)|lost against|buried in (?:the )?(?:[\w-]+ )?(?:\w*light|shadows?|dark(?:ness)?|fog|mist|smoke|glare|gloom)|unrecogni[sz]able|in (?:deep )?shadow|washed out|swallowed)\b)")
# Hidden by something in the scene: it stays hidden from one shot of the scene to the next.
_COVERED = re.compile(
    rf"{_FACE}.{{0,40}}?{_HID}|(?:역광|그림자|어둠|안개|빛)[^.]{{0,24}}?{_FACE}.{{0,12}}?(?:가려|가린|가리(?!키|켜|킨)|묻|덮|숨)|"
    rf"얼굴\s*없는|얼굴을\s*(?:가린|숨긴)|\bfaceless\b|\b(?:backlight(?:ing)?|shadows?|light|darkness|fog|smoke|mist|hood|hat|brim|hair|scarf|umbrella)\b.{{0,30}}?\b(?:hides?|covers?|conceals?|obscures?)\b.{{0,16}}?\bface\b|"
    rf"{_EYES}.{{0,24}}?{_HID}|"
    # only an outline against the light: no face can be read in it
    rf"(?:얼굴|이목구비)(?:이|은|의)?\s*[^.,과와]{{0,14}}?(?:윤곽만|실루엣(?:으로|처럼|만))|역광[^.,]{{0,16}}?(?:실루엣|윤곽만|(?:에|으로)\s*가려)|실루엣만|"
    rf"역광.{{0,60}}?얼굴에\s*(?:짙은\s*)?그림자가?\s*(?:진|드리)|"
    rf"\bbacklit (?:silhouette|outline)\b|\bsilhouetted\b|\bonly (?:a|an|his|her|their) (?:dark )?(?:silhouette|outline)\b|\bin silhouette\b|\bbacklight\b[^.;]{{0,60}}?\b(?:silhouette|outline)\b", re.I)
_OUTLINE = re.compile(r"실루엣|윤곽|silhouette|outline", re.I)
_PARTLY = re.compile(_FACE + r"\s*(?:의\s*)?(?:절반|반쪽|반|한쪽|일부)(?![가-힣]{3})|반쯤|\b(?:half|part|one side) of\b|\b(?:half|partly|partially)\b",
                     re.I)  # the rest of it can be read
# What somebody wears over their face is part of how they look, and their own picture shows it.
_WORN = re.compile(r"마스크|가면|복면|두건|투구|헬멧|베일|붕대|안대|선글라스|\b(?:mask|veil|helmet|bandages?|sunglasses|visor|blindfold)", re.I)
_BY_HAND = re.compile(r"(?:손|팔|손바닥|소매|이불|베개|책)(?:으로|로|에|이|가)\s|\b(?:with|behind|by|in) (?:his|her|their|both|a|the)\s+(?:\w+\s+)?"
                      r"(?:hands?|arms?|palms?|sleeves?|blanket|pillow|book)\b", re.I)  # only while they hold it there
# The part that stays in the open: "only the mouth is clear".
_MOUTH = re.compile(r"(?:입가|입술|입매|입꼬리|미소|볼우물|\b(?:mouth|lips|smile)\b)[^.。!?;,]{0,20}?(?:또렷|선명|보이(?!지)|보인|드러|\b(?:clear|visible|seen|shown)\b)", re.I)
# English says no before the word: "his face is not hidden", "nothing covers her face", "no longer lost in shadow".
_NOT_HID = re.compile(r"\b(?:not|never|no longer|nothing|without|isn['’]t|aren['’]t)\s+(?:\w+\s+){0,2}?(?:hidden|obscured|lost|hides?|covers?|conceals?|obscures?|unseen|"
                      r"swallowed|washed|in (?:deep )?shadow)\b", re.I)
# Left out by the frame's edge or by a turned back: only this picture.
_OUT_OF_FRAME = re.compile(
    _FACE + r"[^.。!?;]{0,16}?(?:화면|프레임)\s*(?:의\s*)?(?:상단|위쪽|위|아래|하단|바깥|밖)?\s*(?:밖|바깥|너머|위로\s*잘|에서\s*잘)|"
    r"\bface\b[^.;]{0,20}?\b(?:out of (?:the )?frame|outside the frame|above the frame|cut off|cropped out)\b|"
    r"(?:뒷모습|뒤통수|등)만\s*(?:보|나오|담|잡)|\bonly (?:(?:seen|shown|visible) )?from behind\b|\bfrom behind only\b|\bonly (?:his|her|their) back\b", re.I)
_SHOWN = re.compile(
    _FACE + r"[^.。!?;]{0,30}?(?:선명|또렷|뚜렷|분명(?:히|하게)|정면으로|드러난|드러나(?!지)|보인다|보이(?:고|며|도록)|잡힌|비친|"
    r"\b(?:clearly|fully|plainly) (?:visible|seen|shown)\b|\b(?:is|are) (?:visible|revealed|seen|clear|sharp|in (?:sharp )?focus)\b|\bshows\b|\bturns into the light\b)", re.I)
_NOT = re.compile(r"(?:지\s*않|없이|아니)|\b(?:not|never|no longer|without)\b|n['’]t\b", re.I)
_ALWAYS = re.compile(r"늘|항상|언제나|한\s*번도|끝내|절대|끝까지|\b(?:always|never)\b", re.I)


# Somebody spoken of without a name. Such a word beside a name means the one named ("소년 은호"); alone it means somebody else.
_SOMEBODY = re.compile(r"(?:남자|여자)\s*아이|소년|소녀|아이|남자|여자|남성|여성|청년|노인|사내|꼬마|"
                       r"\b(?:boy|girl|man|woman|child|kid|stranger|figure|youth)\b", re.I)
_BEFORE_A_NAME = re.compile(r"^(?:\s*(?:어린|젊은|늙은|그|한|작은|현재의|과거의|낯선|정체불명의|\S{1,3}\s*살|\d+세)(?=\s))*\s*")
_OWNER = re.compile(r"^(?:님|씨)?(?:의|['’]s)\s*(?:(?:옆|앞)\s*)?$")


def _described(clause: str, end: int, spoken: list[tuple[int, int, str | None]]) -> tuple[int, int, str | None] | None:
    """Whom the words that end at ``end`` describe: in Korean what stands before the noun ends in "-n" or in "of", and at most a
    few words stand between ("얼굴이 가려진 채 서 있는 | 어린 은호", "역광 실루엣의 | 소년 은호")."""
    first = clause.rfind(" ", 0, end) + 1  # the word it ends in
    for word in list(re.finditer(r"[^\s]+(?:\s|$)", clause[first:]))[:6]:
        token, stop = word.group(0).rstrip(), first + word.end()
        if re.search(r"[.。!?,;]$", token):
            return None
        if token[-1] == "의" or ("가" <= token[-1] <= "힣" and (ord(token[-1]) - 0xAC00) % 28 == 4):
            begin = stop + _BEFORE_A_NAME.match(clause[stop:]).end()  # type: ignore[union-attr]
            noun = _SOMEBODY.match(clause, begin)
            found = next((x for x in spoken if stop <= x[0] <= (noun.end() + 1 if noun else begin)), None)
            if found:
                return found
    return None


def _of_whom(clause: str, at: int, end: int, people: dict[str, dict[str, Any]], before: str, actor: str | None) -> str | None:
    """Whose face a clause speaks of at ``at``: its owner ("Jun's face"); whom the words describe ("the boy whose face ...",
    "얼굴이 가려진 은호"); the last person before it; in somebody's own acting, theirs; else the last one named in the words
    before, the only one named after it, or the only person there is. Somebody without a name is never taken for one who is
    named beside them: that is the one other person of the shot, or nobody."""
    named = rc4_shot_agreement.mentions(clause, people)
    spans = [(s, e) for s, e, _k in named]
    others = [(m.start(), m.end(), None) for m in _SOMEBODY.finditer(clause) if not any(s < m.end() and m.start() < e for s, e in spans)
              and not any(0 <= s - m.end() <= 1 for s, _e in spans)]
    spoken = sorted([*named, *others], key=lambda x: x[0])

    def who(found: tuple[int, int, str | None]) -> str | None:
        if found[2]:
            return found[2]
        sentence = re.split(r"[.!?。]\s", before)[-1]
        beside = {k for _s, _e, k in [*named, *rc4_shot_agreement.mentions(sentence, people)]}
        if not beside and rc4_shot_agreement.mentions(before, people):
            return None  # may be one who was named a sentence ago
        rest = [k for k, p in people.items() if p["cast"] and k not in beside]
        return rest[0] if len(rest) == 1 else None

    owner = next((x for x in reversed(spoken) if x[1] <= at and _OWNER.match(clause[x[1]:at])), None)
    if owner:
        return who(owner)
    described = _described(clause, end, spoken)
    if described:
        return who(described)
    ahead = [x for x in spoken if x[0] < at]
    if ahead:
        return who(ahead[-1])
    if actor in people:
        return actor
    earlier = rc4_shot_agreement.mentions(before, people)
    unnamed = [m for m in _SOMEBODY.finditer(before) if re.search(r"\b(?:the|a|an)\s(?:\w+\s)?$", before[:m.start()], re.I)
               and (not earlier or m.start() >= earlier[-1][1])] if english_text.is_english(before) else []
    if unnamed and not others:  # "... behind the stranger, so his eyes are lost": him, not who was named before him
        return who((unnamed[-1].start(), unnamed[-1].end(), None))
    if earlier and not others:
        return earlier[-1][2]
    if len({k for _s, _e, k in named}) == 1:
        return named[0][2]
    return next(iter(people)) if len(people) == 1 else None


# --- somebody the camera stands behind ----------------------------------------------------------------------------------

BEHIND = "behind"
_KO_NAMED = r"^(?:님|씨)?"
# The back of somebody in the picture: "화면 왼쪽 앞에 백은호의 어깨와 뒷머리가 걸리고", "멀어지는 은호의 뒷모습".
_BACK_KO = re.compile(_KO_NAMED + r"(?:의)?\s+(?:[^\s,.。]+\s+){0,3}?(?P<part>뒷모습|뒤태|뒤통수|뒷머리|등(?:판)?(?=[이가은는만과을도]?\s))(?P<case>[가-힣]{0,2})(?P<rest>[^,.。]*)")
_WHOLE_BACK = ("뒷모습", "뒤태")
_IN_THE_PICTURE = re.compile(r"화면|전경|프레임|앞쪽|앞에|걸리|걸려|걸친|걸쳐|잡히|잡혀|잡힌|보이|보인|차지|들어오|들어와|흐리|흐릿|배치|\b(?:foreground|frame|edge|visible|seen|shows?|showing|"
                             r"shown|fills?|filling|blur\w*|soft|out of focus|camera|anchors?|looms?|silhouett\w+)\b", re.I)
_LOOKED_AT = re.compile(r"바라|쳐다|지켜|응시|쫓|쓰다듬|어루만|때리|두드|밀|잡아당|끌어안|껴안|감싸|기대|긁|만지|쥐|문지")
_BACK_TO_US_KO = re.compile(_KO_NAMED + r"(?:이|가|은|는)\s+(?:[^\s,.。]+\s+){0,4}?(?:(?:카메라|화면|렌즈|관객)(?:를|을|에|쪽으로|\s*쪽으로)?\s*(?:완전히\s*)?등(?:을|지|진)|등(?:을)?\s*(?:보이(?:고|며|는|면서)|보인|돌리고|돌린)\s*(?:채|서|선|앉|있))")
_BACK_TO_US_BEFORE_KO = re.compile(r"(?:카메라|화면|렌즈)(?:를|을|에)\s*등(?:진|지고\s*(?:선|앉은|있는)|을\s*(?:보인|돌린))\s+(?:채\s+)?(?:[가-힣]+\s+)?$")
# Over somebody's shoulder, or from behind them, where the camera's own place is told.
_OVER_KO = re.compile(_KO_NAMED + r"(?:의)?\s+(?:[^\s,.。]+\s+)?어깨\s*너머")
_FROM_BACK_KO = re.compile(_KO_NAMED + r"(?:의)?\s+(?:바로\s+)?(?:등\s*)?뒤(?:쪽)?에서\s+(?:[^\s,.。]+\s+){0,4}?(?:잡|담|찍|촬영|따라|뒤따|비추|비춘|카메라|바라본\s+(?:화면|구도|샷))")
_A_SHOT_KO = re.compile(r"^(?:로|의|에서|로\s*(?:본|보이는|잡은|바라본))?\s*(?:[^\s.,。]+\s+){0,4}?(?:샷|숏|쇼트|클로즈업|구도|앵글|시점|화면)")
_MOVES_FIRST = re.compile(r"이동|옮겨|옮긴|돌아|회전|패닝|다가가|물러나|따라가다|이어|뒤이어|하다가|[가-힣](?:했다가|았다가|었다가)\s|끌어안|[가-힣](?:고|며|면서|자|뒤|다가)[\s,]|"
                          r"\b(?:moves?|moving|pans?|then|until|after|before|as|when|settles?|ends?|circles?|arcs?|swings?|pulls?|pushes|dolly|dollies|tracks? (?:around|to))\b", re.I)
_TURNS = re.compile(r"돌아서|돌아선|돌아보|뒤돌|몸을\s*(?:휙\s*)?돌|고개를\s*(?:휙\s*)?돌|떠나|\b(?:turns?|turning|spins?|looks? back|walks? (?:away|off)|leaves?)\b", re.I)
_BACK_EN = re.compile(r"^['’]s\s+(?:[\w-]+\s+){0,4}?(?:back(?! (?:away|off|up|door|yard|room|pocket|seat))|nape|back of (?:the|his|her|their) head)\b", re.I)
_BACK_OF_EN = re.compile(r"\bback\s+of\s+(?:the\s+)?(?:[\w-]+\s+)?$", re.I)
_BEHIND_EN = re.compile(r"^,?\s*(?:(?:is|are)\s+)?(?:(?:seen|shown|framed|filmed|viewed|shot|standing|sitting|walking)\s+)?(?:in the foreground\s+)?from\s+(?:directly\s+|just\s+)?behind\b", re.I)
_BACK_TO_US_EN = re.compile(r"^(?:['’]s)?[^.;]{0,60}?\bback\s+(?:is\s+|are\s+)?(?:turned\s+)?(?:to|toward|towards)\s+(?:the\s+)?(?:camera|lens|us|viewer|audience)\b", re.I)
_OVER_EN = re.compile(r"\bover\s+(?:the\s+(?:(?:left|right)\s+)?shoulder\s+of\s+(?:the\s+)?)?$", re.I)
_SHOULDER_EN = re.compile(r"^['’]s\s+(?:[\w-]+\s+)?shoulder\b", re.I)
_TOUCHED_EN = re.compile(r"\b(?:hug|grab|embrac|call|approach|attack|push|touch|tap|strok|pat|slap|hit|rub|hold|kiss|cradl|ruffl|support|scratch|lean|look|peer|glanc|gaz|star|reach|lung|press|hand|arm)\w*\b"
                         r"[^.;,]{0,30}$", re.I)
# Their own face in the same words: the camera then is not behind them, or the words say two things.
_OWN_FACE = re.compile(r"^(?:님|씨)?(?:(?:의|이|가|은|는)\s+|['’]s\s+|\s+(?:with|and)\s+(?:his|her|their|a|an)\s+|,?\s+(?:his|her|their)\s+)(?P<gap>(?:[^\s,.。;]+\s+){0,4}?)"
                       r"(?:얼굴|옆얼굴|옆모습|앞모습|정면|측면|표정|눈빛|눈동자|눈매|미소|입가|입술|입꼬리|프로필|(?:face|expression|eyes|eyebrows|profile|smile|lips|mouth|gaze|grin)\b)", re.I)
_NOT_THEIRS = re.compile(r"어깨|너머|뒤|뒷|등|가슴|\b(?:shoulder|back|behind|over|chest|toward|towards|into|on|at|of)\b", re.I)


def from_behind(shot: dict[str, Any] | None, people: dict[str, dict[str, Any]], whole: bool = False) -> dict[str, str]:
    """``{entity ID: the words}`` of whom the first picture sees from behind: the camera looks over their shoulder, or the
    words put their back in the picture. The staged scene has no field for it, so the request asked for the face of a man of
    whom the words show a shoulder and the back of a head (2026-12-20, shot 3-6). Sure cases only: nothing that is turned to
    during the shot, nothing somebody looks at or touches, nobody whose face the same words show. ``whole``: for a clip, also
    nobody who turns round later in it, or whose face their own acting moves."""
    shot = shot or {}
    out: dict[str, str] = {}
    faces: set[str] = set()
    for field in ("entry_state", "composition", "focus", "camera_movement"):
        for sentence in _sentences(shot.get(field)):
            named = rc4_shot_agreement.mentions(sentence, people)
            for i, (start, end, who) in enumerate(named):
                until = named[i + 1][0] if i + 1 < len(named) else len(sentence)
                before, rest = sentence[:start], sentence[end:until]
                own = _OWN_FACE.match(rest)
                if own and field != "camera_movement" and not _NOT_THEIRS.search(own["gap"]):
                    faces.add(who)
                elif _is_behind(field, before, rest, sentence[end:]):
                    out.setdefault(who, sentence[sentence.rfind(", ", 0, start) + 1:(sentence.find(", ", end) + 1 or len(sentence) + 1) - 1].strip())
    for who in list(out):
        acted = " ".join(str(a.get("instruction") or "") for a in shot.get("acting") or []
                         if isinstance(a, dict) and str(a.get("actor_ref")) == who)
        if who in faces or (whole and (_TURNS.search(acted) or re.search(f"{_FACE}|{_EYES}|표정|미소|입|smil|frown|expression", acted, re.I))):
            del out[who]
    return out


def face_named(shot: dict[str, Any] | None, people: dict[str, dict[str, Any]]) -> set[str]:
    """Whose own face the first picture's words show ("휴대폰을 든 나린의 얼굴", "Mina's eyes"): no line may then turn them away."""
    out: set[str] = set()
    for field in ("entry_state", "composition", "focus"):
        for sentence in _sentences((shot or {}).get(field)):
            named = rc4_shot_agreement.mentions(sentence, people)
            for i, (_start, end, who) in enumerate(named):
                own = _OWN_FACE.match(sentence[end:named[i + 1][0] if i + 1 < len(named) else len(sentence)])
                if own and not _NOT_THEIRS.search(own["gap"]):
                    out.add(who)
    return out


def _is_behind(field: str, before: str, rest: str, after: str) -> bool:
    """Whether the words round a name (``before`` it, ``rest`` up to the next name, ``after`` it) have the camera behind them."""
    camera = field in ("camera_movement", "composition")
    later = field != "entry_state" and bool(_MOVES_FIRST.search(before))
    if camera and not later:
        over = _OVER_KO.match(rest)
        if over and (field == "camera_movement" or _A_SHOT_KO.match(rest[over.end():]) or not before.strip()):
            return True
        if _FROM_BACK_KO.match(rest) and not _LOOKED_AT.search(rest):
            return True
        if _OVER_EN.search(before) and not _TOUCHED_EN.search(re.sub(r"\b(?:camera|frame|shot)\s+\w+", "camera", before)) and (_SHOULDER_EN.match(rest) or re.search(r"shoulder of", before[-24:], re.I)):
            return True
    if field == "camera_movement":
        return not later and bool(_BEHIND_EN.match(rest))
    if field != "entry_state" and (later and _TURNS.search(before) or _TURNS.search(rest)):
        return False
    if (back := _BACK_KO.match(rest)) and not _LOOKED_AT.search(back["rest"]):
        if back["part"] in _WHOLE_BACK or _IN_THE_PICTURE.search(before[-40:] + back["rest"]):
            return True
    if _BACK_TO_US_KO.match(rest) or _BACK_TO_US_BEFORE_KO.search(before) or _BACK_TO_US_EN.match(rest):
        return True
    if _TOUCHED_EN.search(before):
        return False
    if _BEHIND_EN.match(rest):
        return True
    return bool((_BACK_EN.match(rest) or (_BACK_OF_EN.search(before) and re.match(r"['’]s\s+head\b", rest, re.I)))
                and _IN_THE_PICTURE.search(before + " " + after))


def turned_away(spec: dict[str, Any] | None, found: dict[str, dict[str, str]], faces: set[str] | None = None) -> dict[str, Any] | None:
    """The shot's spec with ``fromBehind`` on whom this picture sees from behind, and ``faceShown`` on whose face its words
    name (``faces``: ``face_named``)."""
    who, seen = {k for k, f in found.items() if f.get(BEHIND)}, (faces or set()) - set(found)
    if not spec or not (who | seen) & {c.get("entityId") for c in spec.get("visibleCast") or []}:
        return spec
    return {**spec, "visibleCast": [{**c, "fromBehind": True, "faceHidden": True} if c.get("entityId") in who else
                                    {**c, "faceShown": True} if c.get("entityId") in seen else c for c in spec["visibleCast"]]}


def _sentences(text: Any) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?。])\s+|\n+", str(text or "")) if x and x.strip()]


def _clauses(text: Any) -> list[str]:
    return [c.strip() for x in _sentences(text) for c in re.split(r"(?<=[,;])\s+|(?<=지만)\s+|\s+(?=while |but |and (?:his|her|the))", x) if c.strip()]


def _words(shot: dict[str, Any]) -> list[tuple[str, str | None]]:
    """``[(text, whose acting it is or None)]``: everything the shot says of its people. How it ends is left out: the first
    picture is what is drawn."""
    return [*((str(shot.get(f) or ""), None) for f in ("entry_state", "composition", "focus")),
            *((str(a.get("instruction") or ""), str(a.get("actor_ref") or "") or None)
              for a in shot.get("acting") or [] if isinstance(a, dict))]


def said(shot: dict[str, Any], people: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    """``{entity ID: {"how": "covered" | "frame" | "shown", "words"}}`` from one shot's own words. Hidden wins over shown
    in the same shot: a face that comes out of the light later is still hidden when the shot opens."""
    out: dict[str, dict[str, str]] = {}
    for text, actor in _words(shot):
        clauses = _clauses(text)
        for i, clause in enumerate(clauses):
            for how, pattern in (("covered", _COVERED), ("frame", _OUT_OF_FRAME), ("shown", _SHOWN)):
                m = pattern.search(clause)
                if not m or (how == "shown" and _NOT.search(m.group(0))) or (how == "covered" and _NOT_HID.search(clause)):
                    continue
                if how == "covered" and (_WORN.search(clause) or (_BY_HAND.search(clause[:m.end()]) and actor)):
                    break
                if how == "covered" and _BY_HAND.search(clause[:m.end()]):
                    how = "frame"
                if how == "covered" and _OUTLINE.search(m.group(0)) and not re.search(r"역광|backlit", clause, re.I):
                    how = "frame"  # an outline far off or in smoke: this picture's, and not the story's secret
                if how == "covered" and _PARTLY.search(clause[max(0, m.start() - 16):m.end() + 12]):
                    how = "shown"
                part = re.search(f"{_FACE}|{_EYES}|실루엣|silhouette", m.group(0), re.I)
                who = _of_whom(clause, m.start() + (part.start() if part else 0), m.end(), people, " ".join(clauses[:i]), actor)
                if who and (who not in out or (out[who]["how"] == "shown" and how != "shown")):
                    out[who] = {"how": how, "words": clause.rstrip(" ,;")}
                break
            if (m := _MOUTH.search(clause)) and (who := _of_whom(clause, m.start(), m.end(), people, " ".join(clauses[:i]), actor)) in out:
                out[who]["mouth"] = "yes"
    return out


# The top edge of the picture cuts the face off: "얼굴은 화면 상단 밖으로", "프레임 위쪽으로 얼굴이 잘린 채", "his head cropped at the top".
_ABOVE = re.compile(
    r"(?:얼굴|머리)[^.。!?;,]{0,14}?(?:화면|프레임)\s*(?:의\s*)?(?:상단|위쪽|위)(?![가-힣]*\s*(?:왼|오른|가까이|근처))[^.。!?;,]{0,6}?(?:밖|바깥|너머|잘|벗어)|"
    r"(?:화면|프레임)\s*(?:의\s*)?(?:상단|위쪽|위)(?:\s*(?:으로|로|에서|에|밖으로))?\s*(?:얼굴|머리)[^.。!?;,]{0,8}?(?:잘|벗어|나가)|"
    r"\b(?:face|head)\b[^.;]{0,30}?\babove (?:the )?(?:top of the )?(?:frame|picture|screen)\b|"
    r"\b(?:face|head)\b[^.;]{0,30}?\b(?:cut|cropped|chopped|out|off|beyond|past|leaves|hidden)\b[^.;]{0,16}?\btop\b|"
    r"\btop (?:edge )?(?:of (?:the )?(?:frame|picture|screen) )?(?:cuts|crops|cutting|cropping)\b[^.;]{0,20}?\b(?:face|head)\b", re.I)


def cut_above(shot: dict[str, Any] | None, people: dict[str, dict[str, Any]]) -> set[str]:
    """Whose face the first picture's framing leaves above its top edge. Without a camera placed for it the drawing made the
    man a giant to get his face out: his collar stood as high as the top of the door (shot 3-1, 2026-12-20)."""
    out: set[str] = set()
    for field in ("entry_state", "composition", "focus"):
        clauses = _clauses((shot or {}).get(field))
        for i, clause in enumerate(clauses):
            m = _ABOVE.search(clause)
            part = re.search(r"얼굴|머리|\b(?:face|head)\b", m.group(0), re.I) if m and not _NOT.search(clause) else None
            who = _of_whom(clause, m.start() + part.start(), m.end(), people, " ".join(clauses[:i]), None) if m and part else None
            if who:
                out.add(who)
    return out


def hidden(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None,
           whole: bool = False) -> dict[str, dict[str, str]]:
    """``{entity ID: {"name", "words"}}`` of everybody in the shot's scene whose face its first picture may not show.
    ``behind`` is set for whom only the camera's place hides (``from_behind``); ``whole``: for a clip, as there."""
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    if not rc3_step4_words.has_words(shot):
        return {}
    scene = [s for s in shots if s.get("scene_id") == shot.get("scene_id")]
    people = rc4_shot_agreement.people_of(direction_doc, shot_id, said_names)
    english = sg.names_for_shot(direction_doc, shot_id) or {}
    here, behind = said(shot, people), from_behind(shot, people, whole)
    out: dict[str, dict[str, str]] = {}
    for who in people:
        mine = here.get(who)
        if mine and mine["how"] != "shown":
            out[who] = {"name": english.get(who) or who, **{k: v for k, v in mine.items() if k != "how"}}
            continue
        if who in behind:
            out[who] = {"name": english.get(who) or who, "words": behind[who], BEHIND: "yes"}
            continue
        if mine:
            continue
        before: dict[str, str] | None = None  # what the nearest earlier shot of the scene says of this face
        for s in scene[:next((i for i, s in enumerate(scene) if s.get("shot_id") == shot_id), 0)]:
            found = said(s, rc4_shot_agreement.people_of(direction_doc, str(s.get("shot_id")), said_names)).get(who)
            before = found if found and found["how"] in ("covered", "shown") else before
        if before and before["how"] == "covered":
            out[who] = {"name": english.get(who) or who, **{k: v for k, v in before.items() if k != "how"}}
        elif not before and (always := _card(direction_doc, who)):
            out[who] = {"name": english.get(who) or who, "words": always}
    return out


def _card(direction_doc: dict[str, Any] | None, who: str) -> str | None:
    """The sentence of a person's own Step 3 description that says their face is never seen."""
    for a in (direction_doc or {}).get("assets") or []:
        if isinstance(a, dict) and a.get("kind") == "character" and str(a.get("entity_ref")) == who:
            for sentence in _sentences(a.get("description")):
                if _COVERED.search(sentence) and (_ALWAYS.search(sentence) or re.search(r"보이지\s*않|알아볼\s*수\s*없|없는|never|faceless", sentence, re.I)):
                    return sentence
    return None


def block(found: dict[str, dict[str, str]]) -> str | None:
    """What the request says of them, above every reference picture."""
    behind = [f for f in found.values() if f.get(BEHIND)]
    if behind:
        seen = "\n".join(["SEEN FROM BEHIND (the approved direction; this wins over every reference picture):", *(
            f"- {f['name']}: “{f['words']}” In this picture the camera is behind {f['name']}: the back of the head, the shoulder and the "
            "clothes show, and no part of the face, not even from the side." for f in behind)])
        rest = block({k: f for k, f in found.items() if not f.get(BEHIND)})
        return f"{rest}\n{seen}" if rest else seen
    if not found:
        return None
    return "\n".join(["FACES THAT MUST STAY UNSEEN (the approved story; this wins over every reference picture):", *(
        f"- {f['name']}: “{f['words']}” " + (
            f"No readable eyes or nose of {f['name']} anywhere in this picture, however near they are; of the face only the mouth shows."
            if f.get("mouth") else f"No readable eyes, nose or mouth of {f['name']} anywhere in this picture, however near they are.")
        + " The shape of the head, the hair and the clothes tell who it is." for f in found.values())])


def in_a_clip(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None) -> dict[str, dict[str, str]]:
    """``hidden`` for a whole clip: nobody whose face the shot's acting or its ending brings into sight."""
    found = hidden(direction_doc, shot_id, said_names, whole=True)
    if not found:
        return found
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    later = said({"entry_state": shot.get("exit_state"), "acting": shot.get("acting")}, rc4_shot_agreement.people_of(direction_doc, shot_id, said_names))
    return {who: f for who, f in found.items() if (later.get(who) or {}).get("how") != "shown"}


def clip_block(found: dict[str, dict[str, str]]) -> str | None:
    """``block`` for a clip: the light over a hidden face moved and his eyes looked out of it (shot 1-4, 2026-12-20)."""
    text = block(found)
    return text and text.replace(" anywhere in this picture, however near they are", " at any moment of this clip, also while they move, turn, "
                                 "fade or come nearer: what hides it in the first picture hides it until the last").replace(
        "In this picture the camera is", "In this whole clip the camera is")


_FACE_LOOK = re.compile(r"\s*(?:eyes?|eye colou?r|iris(?:es)?|face|eyebrows?|lips?|mouth|nose)\b", re.I)


def look_without_faces(look: str | None, names: set[str]) -> str | None:
    """The clip's LOOK block without the faces of those whose face stays unseen: told of "eyes like black pearls", it shows them."""
    if not look or not names:
        return look
    return "\n".join(
        f"{who}: {'; '.join(p for p in said.split('; ') if not _FACE_LOOK.match(p))}" if sep and who in names else line
        for line in look.split("\n") for who, sep, said in [line.partition(": ")])


def questions(found: dict[str, dict[str, str]], visible: set[str]) -> list[dict[str, Any]]:
    """What the check asks of each of them who is in the picture. Hard: the story stands on it."""
    return [{"kind": wm.PLAN_CHECK, "severity": "hard", "dimension": "story", "impact": "critical",
             "question": f"Can {f['name']}'s eyes be made out clearly, so that their face could be recognised?", "expect": "no",
             "correction": f"Draw {f['name']} from behind, with the back of the head toward the camera and no face." if f.get(BEHIND) else
             f"Hide {f['name']}'s face (“{f['words']}”): no readable eyes or nose{'' if f.get('mouth') else ' or mouth'}."}
            for who, f in found.items() if who in visible]
