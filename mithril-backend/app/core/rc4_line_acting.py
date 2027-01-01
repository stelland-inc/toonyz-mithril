"""How each line is said, from the approved Direction (owner, 2026-12-31; ``rc4_line_acting_enabled``).

A line's voice was directed by the staging of its *shot*: one loudness, one pace and one arc of feeling for everything a
person says in it. In 3-4 of 사방신 ep.1 Narin snaps at the stranger and then mutters "설마… 예지몽…?"; both went out as
"[very angry][loudly]", although the approved Direction says of the second "낮은 목소리로 조용히 중얼거린다". The Direction has
such an acting note for every line, and nothing read it.

- ``read_note``: the voice words of an acting note (Korean or English): feeling, loudness, pace, manner, breath. A word
  counts only where the note speaks of speaking ("천천히 눈을 깜빡인다" is no slow line); quoted dialogue and what the note
  denies ("목소리를 높이지 않고", "without raising your voice") are not read. ``했다가`` / ``then`` makes two stages.
  A line whose note says nothing of the voice takes the shot's sound note, where only one person speaks in the shot.
- ``compile_lines``: one delivery for the lines a take says, each directed by itself: the person's own setting for that
  line, then its acting note, then the staging. A path of feelings is read at the moment of the line in the shot.
- ``breathless``: who is out of breath, and for how long. A push winds the one who pushes, a fall the one who falls, for
  the next ``BREATH_SHOTS`` shots, and never somebody who speaks calmly.

Pure: no I/O. The staging's own values, the approved Direction and the script are only read.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc3_voice_performance as vp
from app.core import rc4_voice_melody as vm
from app.prompts.rc3_performance_lexicon import known_path, tts_tag

MAX_TAGS = 3  # feeling, how it is said, and one more; a segment with more reads as noise
BREATH_SHOTS = 2  # about ten seconds: a push or a fall is no longer heard after this many shots
PATH_EARLY = 0.05  # a step this little after a segment's end is the feeling the segment arrives at
OUT_OF_BREATH = "out of breath"
QUIET, STRONG = ("whisper", "soft"), ("loud", "shout")
LOUD_TAGS = {**vp.LOUDNESS_TAGS, "mutter": "muttering"}
GASPS = "gasps"
PLAIN = "speaking normally"  # ends a tag of the segment before, which the voice model would carry on

# --- Reading a note ---------------------------------------------------------------------------------------------------

_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"|(?<![A-Za-z])[‘'][^’'\n]*(?:(?<=[A-Za-z])[’'](?=[A-Za-z])[^’'\n]*)*[’'](?![A-Za-z])")
_DENIED = re.compile(
    r"\S*(?<!까)지\s*(?:도\s*)?(?:않|못|말(?=[고며아라]|\s|$))\S*|[가-힣]+(?:나|과|와)\s+[가-힣]+\s+없(?:이|는)|[가-힣]+에도(?=\s)|\S+에\s+(?:아랑곳|동요)\S*|비명을 삼\S+|\S+려던\s|"
    r"\b(?:without|instead of|rather than|never|not|no longer|avoiding)\b[^,.;]*", re.I)
_STAGES = re.compile(r"다가\s*,?\s|\bthen\b", re.I)
_CLAUSES = re.compile(r"[.;:!?]\s*|(?<![게히로고])(?<!ly),\s*|(?<=며)\s+|(?<=면서)\s+|(?<=면서도)\s+|(?<=채)\s+|\band\b(?=\s+(?:say|speak|ask|call|shout|whisper|bark|read|answer|croak)s?\b)", re.I)
_VOICE = re.compile(
    r"목소리|음성|어조|어투|말투|톤으로|저음|언성|목청|고함|비명|외침|속삭임|중얼거림|되묻기|핏대|더듬|\bvoice\b|\btones?\b", re.I)
_SPEAKS = re.compile(
    r"말[한하]|(?<![가-힣])(?:혼잣|반|존댓|거짓|귓속|끝|첫)?말을|말한다|묻는|물으|되묻|대답|답한|답하|속삭|중얼|읊|외[치친]|소리[치친]|소리를 지|쏘아붙|따[지져진]|항의|호통|으름장|경고|당부|다짐|끝맺|약속|고백|청혼|"
    r"[라다냐자]며|(?:말|인사|농담|위로|질문|한마디|대사|안부|사과|축하|감사|조언|격려|대답|제안|부탁)[를을]?\s*(?:[가-힣]+\s+)?건[네넨넸]|덧붙|밝힌|밝히|부른|부르며|달래|애원|다그치|다그친|악을 쓰|(?<![가-힣])전[한하]|입을 (?:[가-힣]+ )?[연열]|"
    r"\b(?:say|speak|ask|answer|repl|whisper|mutter|murmur|shout|yell|scream|call|bark|snap|demand|warn|read|croak|deliver|"
    r"plead|beg|tell|announce|insist|stammer|growl|hiss|sob)(?:s|es|ies|y|ing|ed)?\b", re.I)
_HEARS = re.compile(
    r"(?:\S+\s+)?(?:목소리|음성|고함|비명|외침)\S*\s+(?:[가-힣]+\s+)?(?:듣|들(?:리|려오)(?:자|는\s*(?:쪽|곳|방향)))\S*|"
    r"들(?:린|려온|려오는|리는)\s+(?:[가-힣]+\s+){0,2}(?:목소리|음성|고함|비명|외침)(?:에|를|을)(?=\s)|"
    r"(?<!we )(?<!you )\b(?:hear(?:s|ing)?|listen(?:s|ing)? to)\s+(?:(?!(?:he|she|they|I)\b)[\w'’]+\s+){0,3}?(?:voices?|shouts?|screams?|cr(?:y|ies)|whispers?)\b[^,.;]*", re.I)
# How somebody else feels, whom the words are for: "he soothes the startled child".
_ANOTHERS = re.compile(
    r"(?:깜짝\s+)?(?:놀란|지친|슬퍼하는|슬픈|화난|성난|걱정하는|불안해하는|겁먹은|겁에 질린|우는|울먹이는)\s+"
    r"(?!목소리|음성|표정|얼굴|말투|어조|기색|숨|눈|몸|어깨|고개|마음|손|듯|채)[가-힣]+(?:를|을|에게|한테)(?=\s)|"
    r"\b(?:the|a|an|his|her|their) (?:startled|frightened|scared|terrified|tired|exhausted|sad|angry|worried|crying) (?!voice|tone|face|eyes|whisper|cry|shout)\w+\b", re.I)


def _table(*rows: tuple[str, str]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((tag, re.compile(words, re.I)) for tag, words in rows)


# The first row that matches is the feeling; what is said about the voice comes before what the words do.
FEELINGS = _table(
    ("tearful", r"울먹|울음|흐느|애원|눈물 (?:어린|섞인)|\btearful|\bsob(?:s|bing)?\b|\bplead|\bbeg(?:s|ging)?\b"),
    ("fearful", r"겁에 질|공포|두려[움운]|새파랗게 질|\bfearful|\bterrified|\bscared|\bfrightened"),
    ("angry", r"(?<![가-힣])화가 (?:[가-힣]+ )?(?:난|나(?!타|이|머)|치|섞|묻|실[린려]|어[린려]|끓)|화난|(?<![가-힣])화를 (?!풀|삭|가라|면|피)|성난|분노|격앙|험악|\bangr(?:y|ily)|\bfurious|\bharsh"),
    ("annoyed", r"짜증|\bannoyed|\birritat"),
    ("indignant", r"따[지져진]|억울|항의|어이없|기가 막|\bindignant"),
    ("urgent", r"다급|절박|필사적|급하게|\burgen|\bdesperate|\binsisten"),
    ("sad", r"슬[픈프픔퍼]|서글|서럽|서러|침울|울적|비통|처연|\bsad(?:ly|ness)?\b|\bsorrow|\bmournful|\bheartbroken|\bgrie[fv]"),
    ("surprised", r"놀(?:라(?!울|운)|란|람|랐)|깜짝|경악|충격|\bsurpris(?!ingly)|\bastonish|\bstunned|\bshocked|\bstartled|\bdisbelie"),
    ("worried", r"걱정(?!\s*(?:말|마))|염려|불안(?!정)|초조|\bworr(?:y|ied|iedly)\b|\banxious|\bconcerned|\bnervous|\buneas"),
    ("tired", r"지친|지쳐|피곤|피로|기운 없|힘없|맥없|맥 빠|\btired|\bweary|\bwearily|\bexhausted"),
    ("excited", r"들뜬|들떠|신[나난]|기쁨에|환희|\bexcited|\btriumphant"),
    ("playful", r"장난|\bplayful|\bteasing"),
    ("cheerful", r"밝은|밝게|쾌활|활기|경쾌|해맑|당차|\bcheer|\bbright"),
    ("deeply moved", r"감격|벅차"),
    ("hopeful", r"기대에|\bhopeful|\beager"),
    ("tender", r"다정|애정|애틋|그리움|감미|\btender|\baffection|\bloving"),
    ("hesitant", r"조심스|더듬|머뭇|확신 없|\bhesita|\bcautious|\bcareful|\bstammer|\bfalter"),
    ("cold", r"서늘|차갑|차가운|냉정|비정|\bcold(?:ly)?\b|\bicy\b"),
    ("calm", r"차분|침착|담담|\bcalm|\bevenly\b|\beven (?:voice|tone)|\bsteady\b|\bsmooth"),
    ("firm", r"단호|단단|확고|결연|결의|확신에|단정한|\bfirm|\bresolut|\bunwavering|\bauthority"),
    ("solemn", r"진지|진중|엄중|심각|\bsolemn|\bgrave(?:ly)?\b|\bserious"),
    ("flatly", r"건조|무심|\bflat(?:ly)?\b|\bdeadpan|\bdry\b"),
    ("earnest", r"간절|진심|\bearnest|\bsincere"),
    ("gently", r"부드[럽러]|상냥|따뜻|\bgent(?:ly|le)|\bwarm"),
    ("relaxed", r"여유로|느긋|\brelaxed|\bcasual"),
    ("tense", r"\btight(?:ly)?\b|\btense"),
    ("puzzled", r"의아|\bpuzzled|\bquestioning"),
)
_OF_THE_PERSON = ("sad", "surprised", "worried", "tired")  # said of the one who speaks as often as of the voice
# Two feelings of one note that say more together ("차분하고 단호한"); any other second one is left out.
PAIRS = {("calm", "firm"), ("tender", "firm"), ("fearful", "angry"), ("cold", "firm"), ("firm", "solemn"), ("calm", "solemn"),
         ("tearful", "angry"), ("gently", "firm"), ("firm", "gently")}
MANNERS = _table(
    ("sharply", r"날카롭|날 선|앙칼|카랑|뾰족|쏘아붙|\bsharp|\bsnap|\bbark|\bclipped|\bcurt"),
    ("hoarse", r"(?<!에 )잠긴 (?:듯한 )?(?:목|음성)|목이 잠|쉰 |목이 쉬|쇳소리|\bhoarse|\bhusky|\brasp|\bcroak"),
    ("trailing off", r"말끝을 흐|말을 흐|\btrail(?:s|ing)? off"),
    ("low voice", r"낮은|낮고|낮게|저음|중저음|묵직|\blow\b"),
)
_TREMBLES = re.compile(r"떨[리려며린]|갈라[지진]|\btrembl|\bshak(?:y|en|ing)|\bquaver|\bunsteady|\bwaver", re.I)
_LOUDNESS = _table(
    ("whisper", r"속삭|\bwhisper"),
    ("shout", r"소리[치친]|소리를 지|고함|악을 쓰|외[치친침]|비명|핏대|호통|\bshout|\byell|\bscream|\bbellow|top of (?:his|her|their|your) lungs"),
    ("mutter", r"중얼|혼잣말|\bmutter|\bmumbl|under (?:his|her|their|your) breath"),
    ("loud", r"(?:목소리|언성|목청)[을를]? (?:한껏 )?높|큰 (?:목)?소리|크게 (?:말|외)|\bloud|\bcalls? out"),
    ("soft", r"나지막|나직|읊조|조용|작은 (?:목)?소리|작게|목소리를 낮[추춰]|낮추어|\bquiet|\bsoft(?:ly)?\b|\bhushed|\bmurmur"),
)
_SLOW = re.compile(r"천천히|느리게|느린|속도를 늦|한 (?:마디|글자|음절|음|자)(?:씩| 한)|\bslow(?:ly)?\b|\bdeliberate", re.I)
_FAST = re.compile(r"빠[르른]|빨리|거침없이|급[히하]|한 호흡|\bfast\b|\bquick(?:ly)?\b|\brapid|\brush|\bhurried", re.I)
# A sharp breath in, not a deep or a slow one, nor the scoff of "헛숨".
_IN = r"(?:들이\s?[켜키켠킨켰켭쉬쉰마])"
_GASP = re.compile(
    rf"(?:짧|날카|헉|흡|헙|훅|급[히하한]|순간적|깜짝|놀[라란]|경악|눈을? (?:크게|부릅)|눈이 커지)[^.。]{{0,14}}(?<!헛)숨을?\s*{_IN}|"
    rf"(?<!헛)숨을?\s*(?:(?:짧게|날카롭게|헉|흡|헙|훅|턱|급히|급하게|순간)\s*)+{_IN}|헉\s*(?:하고|소리)|"
    r"\bgasp(?:s|ing)?\b(?! for (?:air|breath))|\b(?:sharp|quick|short|startled|sudden)(?:ly)?(?:,? \w+)? (?:inhales?|breath(?: in)?|intake of breath)(?=[\s,.;]|$)(?! out)|"
    r"\b(?:inhal(?:es?|ing)|breath(?:es?|ing) in) (?:sharply|suddenly)|\bsuck(?:s|ing)? in (?:a|her|his|their) breath|\bcatch(?:es|ing)? (?:her|his|their) breath in (?:shock|surprise|fright)", re.I)
_DEEP = re.compile(r"깊|천천히|서서히|느리|길게|\b(?:slow|deep|long|steady)", re.I)
_HELD = re.compile(r"\b(?:stifl|suppress|swallow|hold|bit(?:es?|ing) back)\w*[^,.;]{0,16}$", re.I)
# Somebody else's breath, seen or heard: "지훈이 숨을 헉", "hears her gasp", "as Minho gasps".
_THEIRS = re.compile(r"(?:상대|누군가|사람들|모두|소년|소녀|아이|남자|여자|그|그녀)(?:이|가|들이)\s[^.。]{0,10}$|[가-힣]{2,4}(?<!눈)(?<!턱)(?<!입)[이가]\s+$|"
                     r"(?:['’]s|\b(?:her|his|their))\s+(?:\w+\s+)?$|\b(?:as|when|while)\s+(?!(?:he|she|they|it)\b)[\w ]{1,20}\s$", re.I)
_SEEN = re.compile(r"^[가-힣]*[는은]\s+(?:것[을에]|걸|모습|순간)")
_WINDED = re.compile(r"숨을 몰아|헐떡|(?:거친|가쁜|거칠게) 숨(?!을 (?:[가-힣]+ )?(?:고르|가라앉|가다듬))|숨이 (?:턱까지 |턱 끝까지 )?(?:차|가쁘|가빠)|\bout of breath|\bbreathing hard|\bpanting|\bbreathless", re.I)
# A composed voice does not also sound afraid or angry: what is staged inside then only leaks through.
_COMPOSED = ("calm", "firm", "solemn", "flatly", "cold")
_UPSET_FAMILIES = ("fear", "surprise", "cry", "anger")
# The staging's word for the same feeling adds nothing beside the note's.
_SAME = {"firm": "determined", "gently": "warmly", "cheerful": "happy", "indignant": "angry", "urgent": "panicked"}
_CALM = ("calm", "tender", "gently", "cold", "flatly", "solemn")
_CALM_FAMILIES = ("neutral", "smile")
_LOUD_FAMILIES = ("fear", "anger", "surprise", "cry", "laugh")  # what somebody shouts with
_NEVER_SHOUTED = ("neutral", "cognition", "smile")  # but for a joyful smile


def _spoken_clauses(note: str, voice_only: bool) -> list[str]:
    """The clauses about speaking, split so that a manner of the body stays with the body. "고" splits only after a verb
    of the body: "낮고 차분한 목소리로" is one manner."""
    out: list[str] = []
    for clause in _CLAUSES.split(note):
        parts: list[str] = [""]
        for word in clause.split():
            parts[-1] += f" {word}"
            if word.rstrip(",").endswith("고") and not re.search(r"[라다자냐]고$", word) and not _is_manner(word):
                parts.append("")
        # A voice this person hears is not their own, nor is what the other feels.
        parts = [p if voice_only else _ANOTHERS.sub(" ", _HEARS.sub(" ", p)) for p in parts]
        out += [p.strip() for p in parts if _VOICE.search(p) or (not voice_only and _SPEAKS.search(p))]
    return out


def _is_manner(word: str) -> bool:
    return any(p.search(word) for _, p in (*FEELINGS, *MANNERS, *_LOUDNESS)) or bool(re.match(r"또렷|분명|맑|깊|무거|크|작", word))


def _reading(note: str, voice_only: bool) -> dict[str, Any]:
    spoken = _spoken_clauses(note, voice_only)
    text, voice = " / ".join(spoken), " / ".join(c for c in spoken if _VOICE.search(c))
    at = {tag: m.start() for tag, words in FEELINGS if (m := words.search(text))}
    # What stands nearest to the voice is how it sounds: "startled, he answers calmly", "a calm but sad voice".
    of_voice = {tag for tag, words in FEELINGS if words.search(voice)}
    feelings = [tag for tag in at if tag not in _OF_THE_PERSON or (tag in of_voice or not of_voice) and all(
        at[tag] > at[other] for other in at if other not in _OF_THE_PERSON)]
    pair = next(((a, b) for i, a in enumerate(feelings) for b in feelings[i + 1:] if (a, b) in PAIRS), None)
    out: dict[str, Any] = {}
    if feelings:
        out["feelings"] = list(pair) if pair and pair[0] == feelings[0] else feelings[:1]
    manners = [tag for tag, words in MANNERS if words.search(text)]
    if any(_TREMBLES.search(c) for c in spoken if _VOICE.search(c)):
        manners.insert(0, "voice trembling slightly")
    if manners:
        out["manners"] = manners
    loudness = next((level for level, words in _LOUDNESS if words.search(text)), None)
    if loudness:
        out["loudness"] = loudness
    slow, fast = _SLOW.search(text), _FAST.search(text)
    if bool(slow) != bool(fast):
        out["pace"] = "slow" if slow else "fast"
    if _WINDED.search(note):
        out["breath"] = True
    return out


def read_note(note: str | None, voice_only: bool = False) -> list[dict[str, Any]]:
    """The stages of an acting note, each ``{feelings?, manners?, loudness?, pace?, breath?}``; ``[]`` when it says nothing
    about the voice. ``voice_only``: only what is said of a voice by name (a shot's sound note)."""
    text = _DENIED.sub(" ", _QUOTED.sub(" ", note or ""))
    stages = [r for r in (_reading(part, voice_only) for part in _STAGES.split(text)) if r]
    return stages[:1] + stages[-1:] if len(stages) > 1 and stages[0] != stages[-1] else stages[:1]


def acting_note(shot: dict[str, Any] | None, beat_id: str | None, speaker: str) -> str | None:
    """The approved acting note of this person for this line."""
    return next((str(a.get("instruction") or "") for a in (shot or {}).get("acting") or []
                 if isinstance(a, dict) and beat_id and a.get("beat_id") == beat_id and a.get("actor_ref") == speaker), None)


def _is_said(shot: dict[str, Any], beat_id: str) -> bool:
    """Whether somebody speaks in this beat, as its acting notes say."""
    notes = [_HEARS.sub(" ", _QUOTED.sub(" ", str(a.get("instruction") or ""))) for a in shot.get("acting") or []
             if isinstance(a, dict) and a.get("beat_id") == beat_id]
    return any(_VOICE.search(n) or _SPEAKS.search(n) for n in notes)


def _gasps(note: str, own: bool) -> bool:
    """Whether a note has its person take a sharp breath; in the note of the line itself (``own``), before the words."""
    text = _QUOTED.sub(" ", re.sub(r"[‘'\"“](헉|흡|헙)[’'\"”]", r"\1", note))
    spoken = _SPEAKS.search(text) if own else None
    text = _DENIED.sub(" ", text[:spoken.start()] if spoken else text)
    return any(not (_DEEP.search(m.group(0)) or _HELD.search(text[:m.start()]) or _THEIRS.search(text[:m.start()])
                    or _SEEN.search(text[m.end():])) for m in _GASP.finditer(text))


def gasps_before(shot: dict[str, Any] | None, beat_id: str | None, speaker: str, said: tuple[str | None, ...] = ()) -> bool:
    """Whether the approved acting has this person catch their breath right before the line: in its own note, or in what they do
    since the line before it (1-4, 2027-01-01: "두 눈을 크게 뜨고 숨을 짧게 들이켜며", and she then shouted without a breath).
    ``said``: beats known to be lines, whatever their notes say."""
    beats = (shot or {}).get("primary_beat_ids") or []
    at = beats.index(beat_id) if beat_id in beats else -1
    since = next((i + 1 for i in range(at - 1, -1, -1) if beats[i] in said or _is_said(shot or {}, beats[i])), 0)
    return any(_gasps(acting_note(shot, b, speaker) or "", b == beat_id) for b in beats[since:at + 1]) if at >= 0 else False


def moments(direction_doc: dict[str, Any] | None, lines: list[dict[str, Any]]) -> list[float] | None:
    """The share of the shot that is over when each line begins, 0 to 1 (``rc3_lipsync.layer_plan``); ``None`` when the lines are
    of several shots, or nothing but lines is in it. What is done after a line that nobody in the picture says goes on under it: in
    1-4 her hand reaches out while she shouts."""
    shots = {line.get("shotId") for line in lines}
    shot = next((s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or [] if {s.get("shot_id")} == shots), None)
    beats = (shot or {}).get("primary_beat_ids") or []
    said = {b for b in beats if _is_said(shot or {}, b)} | {line.get("lineId") for line in lines}
    done = [i for i, b in enumerate(beats) if b not in said]
    if not done or any(line.get("lineId") not in beats for line in lines):
        return None
    # A voice-over belongs to no moment of the picture.
    return [0.0 if line.get("delivery") == "voiceover" else (beats.index(line["lineId"]) if done[0] < beats.index(line["lineId"]) else 0) / len(beats) for line in lines]


def note_for(direction_doc: dict[str, Any] | None, shot: dict[str, Any], beat_id: str | None, speaker: str,
             alone: bool) -> tuple[str | None, str, list[dict[str, Any]]]:
    """``(note, where it is from, its stages)`` for a line: its acting note, else, for the only line of the only speaker
    (``alone``), what the shot's sound note says of the voice."""
    note = acting_note(shot, beat_id, speaker)
    notes = read_note(note)
    if notes or not alone or not _one_speaker(direction_doc, str(shot.get("shot_id"))):
        return note, "acting", notes
    note = shot.get("audio_intent")
    return note, "sound", read_note(note, voice_only=True)


def asked_loudness(direction_doc: dict[str, Any] | None, shot: dict[str, Any], beat_id: str | None, speaker: str,
                   own: str | None = None, alone: bool = True) -> str | None:
    """How loud a line is to be: what the person set for it (``own``), else its note, else the staging, as its take was
    asked; ``None`` when nobody says it, or it goes from one loudness to another."""
    if own:
        return own
    _, _, stages = note_for(direction_doc, shot, beat_id, speaker, alone)
    staged = ((sg.performance_of(direction_doc, str(shot.get("shot_id")), speaker) or {}).get("line") or {}).get("loudness")
    asked = {_loudness(stage, staged)[0] for stage in stages or [{}]}
    return asked.pop() if len(asked) == 1 else None


# --- The feeling at the moment of a line ------------------------------------------------------------------------------


def feelings_at(performance: dict[str, Any], window: tuple[float, float], count: int, before: int, total: int) -> list[str | None]:
    """The staged feeling of each of a line's ``count`` segments. ``window``: the line's part of the shot (0..1);
    ``before`` and ``total``: the segments the same person says before it and in all, for a change from start to end."""
    path = sorted((s for s in known_path(performance.get("nuance_path")) if s.get("at") is not None), key=lambda s: s["at"])
    if len(path) >= 2:
        first, last = window
        out: list[str | None] = []
        for i in range(count):
            end = first + (last - first) * (i + 1) / count
            out.append([s["nuance"] for s in path if s["at"] <= end + PATH_EARLY][-1] if path[0]["at"] <= end + PATH_EARLY
                       else path[0]["nuance"])
        return out
    start = performance.get("start_nuance") or performance.get("nuance")
    end = performance.get("end_nuance") or performance.get("nuance")
    return vp._nuances(total, start, end, bool(performance.get("reacts_to")))[before:before + count]


def segments_of(text: str, changes: bool) -> list[str]:
    """``rc3_voice_performance.split_segments``, never inside a stutter or after one letter ("무, 무슨 짓이에요?!")."""
    parts = vp.split_segments(text, changes)
    if len(parts) == 2 and len(vp.split_segments(text, False)) == 1:
        head, tail = (re.sub(r"\W", "", p) for p in parts)
        if len(head) < 2 or tail.startswith(head):
            return [" ".join(text.split())]
    first = re.sub(r"\W", "", parts[0]) if len(parts) > 2 else ""
    if len(first) == 1:
        parts = [" ".join(parts[:2]), *parts[2:]]  # "야! 가지마." is one breath
    return parts


# --- The delivery -----------------------------------------------------------------------------------------------------


def _loudness(stage: dict[str, Any], staged: str | None) -> tuple[str | None, bool]:
    """``(loudness, whether the staging's line speaks of another line)``."""
    own = stage.get("loudness")
    if own:
        return own, (own in (*QUIET, "mutter")) != (staged in QUIET) and staged in (*QUIET, *STRONG)
    if staged in STRONG and "low voice" in stage.get("manners", []):
        return None, True
    return staged, False


def compile_lines(lines: list[dict[str, Any]], *, voice_id: str, model: str, expressiveness: str | None = None,
                  melody: bool = False) -> vp.Delivery | None:
    """One take's delivery. Each line: ``{text, performance, notes, window, before, total, condition, breathless,
    direction}`` (``line_facts``). ``None`` when nothing directs any of them. ``melody``: the voice also goes up and moves as
    its feeling asks (``rc4_voice_melody``)."""
    segments: list[dict[str, Any]] = []
    spoken: list[str] = []
    sources: list[dict[str, Any]] = []
    paces: list[str | None] = []
    previous: list[str] = []
    strongest = 0
    shapes: list[dict[str, Any]] = []
    for line in lines:
        performance = line.get("performance") or {}
        own = {k: v for k, v in (line.get("direction") or {}).items() if v}
        staged = performance.get("line") or {}
        notes = line.get("notes") or [{}]
        texts = line["segments"]
        nuances = feelings_at(performance, line["window"], len(texts), line["before"], line["total"])
        intensity = performance.get("intensity")
        strongest = max(strongest, intensity or 0)
        pace = None
        for i, (text, nuance) in enumerate(zip(texts, nuances, strict=True)):
            stage = notes[0] if i < (len(texts) + 1) // 2 else notes[-1]
            loudness, elsewhere = _loudness(stage, staged.get("loudness"))
            loudness = own.get("loudness") or loudness
            pace = own.get("pace") or stage.get("pace") or (None if elsewhere else staged.get("pace"))
            feeling = [own["tag"]] if own.get("tag") else stage.get("feelings") or []
            staged_feeling = vp.graded(tts_tag(nuance, intensity), intensity)
            if own.get("tag") or (any(f in _COMPOSED for f in feeling) and str(nuance or "").split(".")[0] in _UPSET_FAMILIES):
                staged_feeling = nuance = None
            if loudness == "shout" and staged_feeling and nuance != "smile.joyful" and str(nuance).split(".")[0] in _NEVER_SHOUTED:
                # Nobody shouts with a puzzled or a calm face: what the whole shot is about is louder.
                nuance = performance.get("nuance")
                loud_too = str(nuance or "").split(".")[0] in _LOUD_FAMILIES
                staged_feeling = vp.graded(tts_tag(nuance, intensity), intensity) if loud_too else None
            if not feeling:
                feeling, staged_feeling = [staged_feeling], None
            elif any(str(staged_feeling or "").endswith((f, _SAME.get(f, f))) for f in feeling):
                staged_feeling = None
            loud = LOUD_TAGS.get(str(loudness or ""))
            said_as = text
            if melody:
                noted_as = [own["tag"]] if own.get("tag") else stage.get("feelings") or []
                shape = vm.asked([*noted_as, *stage.get("manners", [])], nuance, loudness, intensity, text)
                shapes.append(shape)
                said_as = vm.said(text, loudness, shape)
            noted = "loudness" in stage or "loudness" in own
            breath = [OUT_OF_BREATH] if stage.get("breath") or line.get("breathless") else []
            manners = [m for m in stage.get("manners", []) if not (m == "low voice" and loud)]
            up = [vm.HIGH_PITCHED] if melody and shape["high"] and loudness == "shout" else []
            tags = [*feeling, *([loud] if noted else []), *up, *manners, *(breath if stage.get("breath") else []),
                    *([] if noted else [loud]), staged_feeling, *breath, *vp.condition_tags(line.get("condition")), *(line.get("vocal") or []),
                    vp.leak_tag(staged.get("conceal"), nuance)]
            if melody and vm.panic(noted_as, nuance, loudness) and not own.get("tag"):
                tags = [*(vm.CRIED if i == 0 else vm.CRIED_ON), *breath, *vp.condition_tags(line.get("condition")), *(line.get("vocal") or []),
                        *(m for m in manners if "voice" not in m)]
            tags = list(dict.fromkeys(t for t in tags if t))[:MAX_TAGS + len(up)]
            written = tags if tags != previous else []
            if previous and not tags:
                written = [PLAIN]
            if i == 0 and line.get("gasps"):
                written = [GASPS, *(tags or ([PLAIN] if previous else []))]
            segments.append({"text": text, "nuance": nuance, "tags": tags, "lineId": line.get("lineId"),
                             **({"gasps": True} if i == 0 and line.get("gasps") else {})})
            spoken.append("".join(f"[{t}]" for t in written) + (" " if written else "") + said_as)
            previous = tags
        paces.append(pace)
        sources.append({"lineId": line.get("lineId"), "note": line.get("note"), "read": line.get("notes") or None,
                        "from": line.get("noteFrom"), "direction": own or None, "condition": line.get("condition") or None,
                        "breathless": line.get("breathless") or None, **({"gasps": True} if line.get("gasps") else {})})
    if not any(s["tags"] or s.get("gasps") for s in segments) and not any(paces):
        return None
    said = " ".join(spoken).strip()
    # One take has one speed: lines of different paces keep the voice's own.
    settings = vp._settings({"pace": paces[0]} if len(set(paces)) == 1 else {}, strongest or None, expressiveness)
    target = vm.together(shapes)
    if target and target["move"] >= vm.WIDE and expressiveness is None:
        settings = {**(settings or {}), "stability": vm.CREATIVE}  # a person who chose a steadier voice keeps it
    seed = vp.seed_for(voice_id, model, said, settings)
    key = "acting1:" + hashlib.sha256(json.dumps([said, settings, seed], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
    return vp.Delivery(segments, said, settings, seed, key,
                       {"lines": sources, "expressiveness": expressiveness or vp.DEFAULT_EXPRESSIVENESS, **({"melody": target} if target else {})})


def breathless(direction_doc: dict[str, Any] | None, shot_id: str, speaker: str) -> str | None:
    """The event that leaves ``speaker`` out of breath in ``shot_id`` (its source), or ``None``. A stamped scene's events
    count only where the verified walk applied them (``rc3_vocal_state``)."""
    from app.core import rc3_vocal_state

    found = rc3_vocal_state._locate(direction_doc, shot_id)
    if not found or not speaker:
        return None
    graph, shots, index = found
    applied = sg._v2("vocal_events", graph) if sg._stamped(graph) else None
    for k in range(index - 1, max(index - BREATH_SHOTS, 0) - 1, -1):
        for j, event in enumerate(shots[k].get("events") or []):
            if (applied is None or j in applied[k]) and event.get("verb") in ("fall", "push") and event.get("actor") == speaker:
                return f"event:{shots[k].get('shot_id')}:{event.get('verb')}"
    return None


def calm(performance: dict[str, Any], notes: list[dict[str, Any]], nuance: str | None) -> bool:
    """Whether the line is said calmly: by its note, slowly, or with a calm feeling."""
    if any(f in _CALM for stage in notes for f in stage.get("feelings", [])):
        return True
    return (performance.get("line") or {}).get("pace") == "slow" or str(nuance or "").split(".")[0] in _CALM_FAMILIES


def _one_speaker(direction_doc: dict[str, Any] | None, shot_id: str) -> bool:
    from app.core import rc3_vocal_state

    found = rc3_vocal_state._locate(direction_doc, shot_id)
    if not found:
        return False
    _, shots, index = found
    return sum(1 for p in shots[index].get("performances") or [] if p.get("role") == "speaker") == 1


def line_facts(direction_doc: dict[str, Any], script_lines: list[dict[str, Any]], shots: list[str], speaker: str,
               directions: dict[str, dict] | None = None) -> list[dict[str, Any]]:
    """``compile_lines``' lines for ``[{id, text}]`` said by ``speaker`` in ``shots``."""
    from app.core import rc3_vocal_state

    by_id = {s.get("shot_id"): s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []}
    out: list[dict[str, Any]] = []
    for line in script_lines:
        beat = line.get("id")
        shot_id = next((s for s in shots if beat in ((by_id.get(s) or {}).get("primary_beat_ids") or [])), shots[0])
        shot = by_id.get(shot_id) or {}
        beats = shot.get("primary_beat_ids") or []
        performance = sg.performance_of(direction_doc, shot_id, speaker) or {}
        at = beats.index(beat) if beat in beats else 0
        window = (at / len(beats), (at + 1) / len(beats)) if beat in beats else (0.0, 1.0)
        note, source, notes = note_for(direction_doc, shot, beat, speaker, len(script_lines) == 1)
        changes = len(known_path(performance.get("nuance_path"))) > 1 or bool(
            performance.get("start_nuance") and performance.get("end_nuance")
            and performance["start_nuance"] != performance["end_nuance"]) or len(notes) > 1
        out.append({
            "lineId": beat, "shotId": shot_id, "text": line["text"], "segments": segments_of(line["text"], changes),
            "performance": performance, "window": window, "note": note if notes else None, "notes": notes,
            "gasps": gasps_before(shot, beat, speaker, tuple(x.get("id") for x in script_lines)),
            "noteFrom": source if notes else None, "direction": (directions or {}).get(str(beat)),
            "condition": sg.condition_of(direction_doc, shot_id, speaker),
            "vocal": [s["kind"] for s in rc3_vocal_state.vocal_states(direction_doc, shot_id, speaker)
                      if s["kind"] != rc3_vocal_state.BREATHLESS],
        })
    for line in out:
        same = [x for x in out if x["shotId"] == line["shotId"]]
        line["before"] = sum(len(x["segments"]) for x in same[:next(k for k, x in enumerate(same) if x is line)])
        line["total"] = sum(len(x["segments"]) for x in same)
        nuance = (feelings_at(line["performance"], line["window"], len(line["segments"]), line["before"], line["total"]) or [None])[0]
        source = breathless(direction_doc, line["shotId"], speaker)
        line["breathless"] = source if source and not calm(line["performance"], line["notes"], nuance) else None
    return [line for line in out if line["segments"]]
