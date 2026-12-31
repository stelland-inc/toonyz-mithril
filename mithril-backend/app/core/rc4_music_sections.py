"""The music of an episode as its approved Direction tells it: sections of the story, and silences on purpose (owner,
2026-12-31; ``rc4_music_sections_enabled``, with ``rc4_story_music_enabled``).

``rc4_story_music`` reads a whole sound note as words for the music: children's laughter made it "lively", a door made "a
sudden sharp accent", a whisper made it "hushed". Every clip was a part of its own (15 in 106 s), and one tension per scene
asked for a peak over nine shots in a row. Here a shot's sound note is read as what it is, a short account in time:

- Only a clause that names the music (an instrument, a melody, a drone, a held resonance) says how the music sounds. What is
  said of a voice, a footstep or a door is not music.
- Where the note says the music or the whole background goes, the music stops *there*, not for the shot or its last moment:
  before, between or after its lines, whose times in the finished clips are known. It is back where a note says so, or with
  the next shot. A short stretch between two silences that no note asks for stays silent: a snippet of music is a mistake
  to the ear.
- Where it stops at something that sounds (a door, a blow, a gasp), it stops *when that sounds in the finished clip*: ``sounds``
  are the jumps in the clip's own sound (``rc4_clip_sounds``) and ``events`` the seconds the clip check gave. Without them
  the order of the note's words says when, as before.
- What the approved reading takes away before a moment that must land (``must_land.withhold``) is taken away even where that
  shot's own note does not say so: the music goes at most ``HOLD_SEC`` before the moment and is back after its line.
- What is heard is cut into sections of the story: where another music is asked for, where place and time change, where the
  tension turns. None is shorter than ``MIN_SECTION_SEC`` if it can join its neighbour.
- The peak is where the Direction says a moment must land (``reading.must_land``); before it the tension rises, after it it
  holds back. A faint music under a peak stays faint.
- Every section has the same key, tempo and leading instrument, so it is one score.
- Or (``songs``; owner, 2026-12-31: "there is only one music and it does not follow the scenes"; ``rc4_music_songs_enabled``)
  the cut has several pieces: a new one begins where the place or time changes, or after a long silence, if the music wanted
  there is of another kind. Each has its own tempo, mode and instrument; the key note stays the project's.

Pure: no I/O, no settings, no model call. Nobody's words are rewritten; a note that says nothing of the music leaves it to the
tension and to what the scene's own reading says.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable
from typing import Any

from app.core import rc4_clip_joins
from app.core import rc4_music_feelings as feelings_of
from app.core import rc4_story_music as base

VERSION = "rc4.music.v3"
LONGEST_QUIET_SEC, MIN_BACK_SEC = 15.0, 5.0  # with the sound plan: no longer without music than the first, if it may come back for the second
MIN_FREE_SEC = 8.0  # music no note asks for, between two silences
MIN_ASKED_SEC = 1.5
MIN_SECTION_SEC = 6.0
MIN_GAP_SEC = 0.4  # shorter is no silence, only a dip
REST_SEC = 3.0  # a silence this long is a part of its own (the provider's shortest), so the music enters after it afresh
BRIEF_SEC = 1.5  # "for a moment"
HARD, SOFT_OUT, SOFT_IN = 0.12, 0.8, 1.0
HOLD_SEC = 2.0  # the silence before a moment that must land
EVENT_NEAR_SEC, SOUND_NEAR_SEC, GUESS_NEAR_SEC = 2.0, 1.0, 1.5  # the check's second to the note's; a sound to either
TAIL_SEC = base.TAIL_SEC

# --- Reading one note -------------------------------------------------------------------------------------------------

_CLAUSE = re.compile(
    r"(?<=[.!?。])\s+|[,;]\s*|(?<=위로)\s|(?<=아래로)\s|(?<=속에서)\s|(?<=속에)\s|(?<=속)\s(?=[가-힣]+(?:이|가|은|는|의)\s)|(?<=가운데)\s|(?<=뒤)\s|(?<=직후)\s|(?<=[^일]순간)\s|"
    r"(?<=[가-힣]다가)\s|(?<=[가-힣]며)\s|(?<=면서)\s|(?<=[가-힣]다)\s(?=뚝)|"
    r"\s(?=\b(?:while|then|as|before|after|until|over which|under which|and then|but)\b)", re.I)
_VOICE = re.compile(
    r"목소리|음성|육성|대사|외침|속삭임|속삭이|중얼거|되묻|말소리|말이|말을|말투|고함|비명|내레이션|나레이션|"
    r"\bvoices?\b|\blines?\b|\bwhisper\w*|\bshout\w*|\bspeak\w*|\bsays?\b|\bwords?\b|\bmutter\w*|\bcr(?:y|ies)\b|\bscream\w*", re.I)
_ALL_LINES_OVER = re.compile(r"(?:말|대사|목소리|문장|한마디)[이가은는을를]?\s*(?:모두\s*|다\s*)?(?:끝|멎|그치|마치)|\bafter the (?:last )?lines?\b|"
                             r"\b(?:line|voice|words?) (?:ends?|is over|fades?|dies)\b|\bafter (?:he|she|they) (?:speaks?|finish\w*)\b", re.I)
# What names the music. A reverb or a drone is music only where it is not the sound of a voice.
_MUSIC = re.compile(
    r"음악|선율|멜로디|반주|현악|현음|피아노|바이올린|첼로|기타|오르골|타악|드럼|북소리|신시사이저|신스|패드|코드|화음|스트링|브라스|관악|플루트|하프|BGM|"
    r"(?<!발걸음 )(?<!심장 )리듬|(?<!중)저음|드론|테마|스코어|"
    r"\b(?:music|score|underscore|melod\w+|tune|theme|strings?(?! of\b)|violins?|cellos?|piano|guitar|flute|harp|(?:low|muted|warm|"
    r"bright) brass(?! (?:key|knob|handle|bell|lamp|lock))|brass (?:section|swell|chord|fanfare)s?|french horns?|synths?|pads?|chords?|"
    r"percussion|music box|drones?|bass|orchestra\w*|bgm|ostinato|arpeggio\w*)\b", re.I)
_DRUM = re.compile(r"\bdrum(?:s|beats?)?\b(?! (?:on|against|his|her|their|the)\b)", re.I)
_RING = re.compile(r"잔향|공명|\breverb\w*|\bresonan\w*", re.I)
# A deep voice, and the tail of a noise: neither is the score.
_NOT_A_TONE = re.compile(r"(?:(?<!악기)(?<!현악)의\s+(?:[가-힣]+\s+){0,3}(?:중)?저음(?=[이은으]|\s*(?:선언|경고|대답|한마디)))|(?:잔향|공명)처럼|\bresonant (?:silence|voice)\b|"
    r"천둥[가-힣]*\s*저음|"
                         r"(?:알람|벨|발소리|발걸음|웃음|문|충돌|타격|효과음|비명|총성)[가-힣]*\s*(?:소리[가-힣]*\s*)?(?:잔향|공명)|(?:잔향|공명)\s*이펙트", re.I)
_NOT_THE_SCORE = re.compile(  # music the story itself plays, or the word in another sense
    r"(?:라디오|텔레비전|티비|TV|휴대폰|스피커|이어폰|카페|가게|옆집)[가-힣]*\s*(?:[가-힣]+\s*)?(?:노래(?:[와과]\s*음악)?|음악)|벨\s*소리|알람|"
    r"\b(?:radio|television|tv|phone|jukebox|speaker|car stereo)(?:'s|s)?\b[^.,;]*\b(?:music|song|tune)\b|\bbass voice\b|\bbottom line\b|"
    # A word that is a thing here, not an instrument.
    r"음악\s*(?:실|선생|교사|시간|학원|방송|회관)|테마\s*파크|기타(?=\s*(?:등(?!장)|생활|소음|잡음|소지품|물건|여러|다른|잡다|환경|주변|사람|사항))|"
    r"(?:마우스|어깨|무릎|브레이크|키|터치|요가|게임|발)\s*패드|패드(?=[를을]?\s*(?:누르|눌|치|두드))|"
    r"(?:전원|전기|충전|비밀번호|도어|바|QR|소스|비상|콘센트)\s*코드|코드(?=[를을]?\s*(?:뽑|꽂|입력|찍|스캔|누르|눌))|"
    r"\b(?:he|she|it|they|cat|dog)\s+pads?\b|\bpads?\b(?=\s+(?:across|over to|along|down|up|toward|towards|through|barefoot|of)\b)|"
    r"\b(?:mouse|knee|brake|yoga|launch|landing|key|note)\s*pads?\b|\bbass of (?:the|a|an|his|her|their)\b|\bstrings?\b(?=\s+(?:hanging|dangling|tied|attached)\b)|"
    r"\btheme park\b|\b(?:door|zip|bar|area|dress|pass) ?codes?\b|"
    r"\bresonant$|\bresonan\w*(?:\s+[\w-]+){0,3}\s+(?:slam|thud|clang|clank|click|boom|bang|crash|knock|thump|creak|snap|footsteps?)\b", re.I)
_PLACE_NOISE = r"(?:생활|주변|복도|거리|배경|교실|도시|바깥|실내|주위)[가-힣]*\s*(?:[가-힣]+\s*)?(?:소음|소리|음향|잡음)"
_GOES = r"(?:비워|비우|비운|사라|빠지|빠진|빠져|멎|멈추|멈춘|멈췄|끊|잦아든|잦아들|사그라|걷히|꺼지|꺼진|차단|소거|음소거|없는|없이)"
_WHOLE = r"(?:배경\s*음악?|음악|선율|반주|멜로디|BGM)"
_PLAYER = (r"(?:(?:피아노|첼로|바이올린|기타|오르골|플루트|하프|드럼|신시사이저|신스)(?:\s*(?:소리|선율|연주|음))?|"
           r"현악(?:음|기)?|현음|타악(?:기)?|드론|스트링|브라스)")
_TUNE = rf"(?:{_WHOLE}|{_PLAYER})"
_ONE = re.compile(rf"^(?:(?!{_WHOLE}|모든|배경|소리[가는]).)*{_PLAYER}|^\s*(?:the )?(?:piano|strings|cellos?|violins?|guitar|flute|harp|drones?|synths?|percussion|drums|music box)\b", re.I)
_TUNE_EN = (r"\b(?:music|score|underscore|melody|theme|piano|strings(?! of\b)|cellos?|violins?|guitar|flute|harp|drones?|synths?|percussion|drums|"
            r"orchestra|music box)\b")
# What is said of a stop that does not come ("the music never stops").
_GOES_ON = re.compile(
    r"(?:멈추|멎|끊|사라|빠|잦아|그치|꺼|비우|비워|줄어|차단|사그라|걷히)[가-힣]{0,2}지(?:는|도)?\s*(?:않|못|말)[가-힣]*|\b(?:멈출|그칠|끊일)\s*줄(?:을|도)?\s*모르[가-힣]*|"
    r"(?<![가-힣])안\s+(?:멈추|멎|끊)[가-힣]*|(?:없어서|빠져서|빼놓아서|빼놓을)(?:는|도)?\s*(?:안|수\s*없)[가-힣]*|"
    r"(?:\b(?:never|not|without|cannot)|n['’]t)\s+(?:(?:once|quite|ever|even|really|fully)\s+)?(?:stop|ceas|cut|drop|fall|fad|halt|vanish|disappear|die|let)\w*(?:\s+(?:out|off|away|up|silent))?", re.I)
_UNTIL = r"(?:(?!소리[가는]|목소리|말이|대사가|숨[이소])[^.,;!?]){0,28}?"
# ... and no further than to what else the clause speaks of ("the strings play and his steps stop").
_ITSELF = r"(?:(?!소리[가는]|목소리|말이|대사가|숨[이소]|(?<![가-힣])[가-힣]*[가-힣](?<!없)(?<!같)(?<!깊)(?<!높)(?:이|가|을|를)\s)[^.,;!?]){0,28}?"
_AS_IF = r"(?![가-힣]*\s*(?:듯|것\s*(?:같|처럼)))"
# The music, or all sound, stops at that moment ...
_STOPS = re.compile(
    rf"(?:{_TUNE}|잔향|저음|현음|비트)(?:(?:이|가|은|는|을|를)(?=\s){_ITSELF}|(?:도|과|와){_UNTIL})(?:비워|비우|빠지|빠진|빠져|멎|멈추|멈춘|멈췄|멈춰|끊|완전히 사라|갑자기 사라|차단){_AS_IF}|"
    rf"모든\s*(?:배경\s*)?(?:[가-힣]+\s*)?(?:소리|소음|음향|음악?)(?:이|가|은|는|을|를|과|와){_UNTIL}{_GOES}|"
    r"(?:^|순간|동시에|일제히|일순간|일순|채)\s*소리(?:가|는|를)?\s*(?:[가-힣]+\s+){0,2}(?:끊|멎|사라|꺼지|꺼진)|"
    rf"{_TUNE_EN}(?:\s+(?!and\b|then\b|as\b)\w+){{0,2}}\s+(?:stops?|stopped|cuts? (?:out|off)|drops? (?:out|away)|falls? silent|"
    r"falls? away|is gone|goes silent|"
    r"vanish\w*|ceases?|halts?|disappears?|is cut)\b|"
    r"(?:\b(?:all|every|the)\s+|^)(?:(?:background|ambient|surrounding|other) )?(?:sounds?|everything|background|ambien(?:ce|t)|noise)\b(?!\s+of\b)(?:\s+\w+)?\s+(?:stops?|"
    r"cuts? (?:out|off)|drops? (?:out|away)|"
    r"falls? silent|falls? away|is gone|goes silent|vanish\w*|ceases?|halts?|is cut)\b|\bcuts? to silence\b", re.I)
# ... or there is none, for as long as the shot lasts ...
_NONE = re.compile(
    rf"{_WHOLE}(?:이나|이|은|는|도|과|을)?\s*(?:[가-힣]+(?:도|과|이나)?\s+){{0,3}}(?:없|비운|넣지)|무음|음소거|"
    r"\bno (?:background )?(?:music|score|underscore)\b|\bwithout (?:any )?(?:background )?(?:music|score)\b", re.I)
# ... or it dies away slowly and is over ("twice it sinks" is no end).
_FADES_OUT = re.compile(
    rf"{_TUNE}(?:이|가|은|는|의\s*볼륨이)(?=\s){_ITSELF}(?:잦아|사그라|사라|줄어){_AS_IF}|{_TUNE_EN}(?:\s+(?!and\b|then\b|as\b)\w+){{0,2}}\s+(?:fades?|dies|"
    rf"recedes?)(?: (?:out|away))?\b(?! in)", re.I)
_DIPS = re.compile(r"(?:한|두|세|몇)\s*번|(?:들리|전달되|살아나)(?:게|도록)|\b(?:once|twice|briefly)\b|\bso (?:that )?(?:\w+\s+){1,3}(?:is|can be|comes?|carr\w+|stands?)\b", re.I)
_BACKGROUND_GOES = re.compile(
    rf"{_PLACE_NOISE}(?:이|가|은|는|을|를)\s*(?:[가-힣]+\s+){{0,3}}{_GOES}", re.I)
_SILENCE = re.compile(
    r"(?:완전한|완벽한|돌연한|갑작스러운|깊은|짧은|무거운)\s*(?:[가-힣]+\s*)?(?:정적|침묵|적막)|(?:정적|침묵|적막)(?:이|만|이\s*잠시)\s*(?:[가-힣]+\s+){0,2}(?:흐르|흐른|감돌|감돈|깔리|깔린|"
    r"내려앉|남|이어지|이어진|찾아|맴)|"
    # Everything that was heard has gone, and it is still.
    r"(?:소리|소음|소란)(?:이|가)\s*(?:[가-힣]+\s+){0,2}(?:잦아든|사라진|멎은|걷힌|빠진|끊긴)\s*(?:[가-힣]+\s+){0,2}(?:정적|고요|침묵|적막)|(?:정적|침묵|적막)\.?$|"
    r"\b(?:complete|dead|total|utter|absolute|sudden|heavy) silence\b|\bsilence (?:falls|settles|hangs|follows|holds|remains)\b|"
    r"\bbeat of silence\b", re.I)
_ALL = re.compile(r"배경\s*(?:음(?!악)|소리|소음)|모든|(?:소리|소음)(?:이|가|는)?\s|무음|\b(?:all|every\w*|sounds?|background)\b", re.I)
_ITS_SOUND = re.compile(r"(?:피아노|첼로|바이올린|기타|오르골|플루트|하프|드럼|신시사이저|신스)\s*소리")  # not all sound
_ABRUPT = re.compile(r"뚝|툭|갑자기|돌연|일순|순식간|단번에|한순간|확 |끊|\babrupt\w*|\bsudden\w*|\bcuts?\b|\binstantly\b|\bstops? dead\b", re.I)
_BRIEF = re.compile(r"잠시|잠깐|한\s*박자|짧은|\bfor a (?:moment|beat|second)\b|\bbriefly\b|\bmomentar\w+|\bbeat of\b", re.I)
_ENTERS = re.compile(r"시작|들어오|들어온|다시|이어서|깔리기|스며|\bbegins?\b|\bstarts?\b|\benters?\b|\bcomes? (?:back )?in\b|\breturns?\b|\bresumes?\b|\bfades? in\b|"
    r"\bcreeps? in\b", re.I)
_AT = re.compile(r"무렵|순간|직후|뒤에?$|끝나|끝에|마지막|\bas\b|\bwhen\b|\bafter\b|\bthen\b|\bfinally\b", re.I)
# Something that sounds at one moment, not wind, steps or breathing that goes on: what a stop may hang on.
_SOUNDS = re.compile(
    r"부딪|부딛|충돌|쿵|쾅|철컥|찰칵|덜컥|덜컹|쨍그랑|탁\s|딱\s|닫히|닫힌|닫는|들이켜|들이키|들이킴|들이쉬|헉|헛숨|파열|총성|총소리|천둥|비명|알람|초인종|벨\s*소리|유리\s*깨|깨지는|"
    r"소리(?:가|를|이)?\s*(?:크게|날카롭게|둔탁하게)|(?:둔탁한|날카로운)\s*(?:[가-힣]+\s*)?(?:소리|효과음)|"
    r"\b(?:slam\w*|thud\w*|crash\w*|bang(?:s|ed)?|clicks?|clicked|clunk\w*|knock\w*|snaps?|snapped|cracks?|cracked|shatter\w*|gasp\w*|"
    r"sharp (?:breath|inhale)|catch\w* (?:his|her|their) breath|impact|collid\w*|collision|hits?|strikes?|struck|gunshot|thunder\w*|scream\w*|"
    r"alarm|doorbell)\b", re.I)
_STILL = re.compile(r"(?:정적|적막|고요)(?!을?\s*(?:깨|가르|뚫))|\b(?:silence|stillness|hush)\b", re.I)
_A_PERSONS = re.compile(r"[가-힣]의\s*침묵(?!\s*속)", re.I)  # somebody says nothing
_QUIET = re.compile(r"정적|고요|적막|침묵|\bsilence\b|\bhush\b|\bstillness\b|\bquiet\b", re.I)

CALM = {"gentle", "warm", "dreamy", "hushed", "lively and light-footed", "comic and playful"}  # of a scene, not its height
FAINT, BUILDS, FADES, FULL = "faint", "builds", "fades", "full"
_DYNAMICS = (
    (BUILDS, re.compile(r"고조|커지|커진|차오르|높아지|거세|쌓여|점점\s*(?:크|빨)|\bbuild\w*|\bswell\w*|\bcrescendo\b|\bris(?:es|ing)\b|\bgrow\w*", re.I)),
    (FADES, re.compile(r"잦아들|흩어|사그라|옅어|멀어지|\bfad(?:es?|ing)\b(?! in)|\breced\w*|\bdissolv\w*|\bdies? away\b", re.I)),
    (FAINT, re.compile(r"얇게|얇은|희미|미세|은은|나지막이|아주\s*작|아득|낮게|잔잔히|\bfaint\w*|\bthin(?:ly)?\b|\bbarely\b|\bsubtl\w+|\bdistant\b|\bsoftly\b|\blow in the mix\b|"
    r"\bunder(?:neath)? the\b", re.I)),
    (FULL, re.compile(r"터지|터져|폭발|웅장|강렬|휘몰아|\bburst\w*|\bfull orchestra\b|\bpowerful\b|\bthunder\w*|\bsoaring\b", re.I)),
)
SAID = {FAINT: "barely there, a few long quiet notes", BUILDS: "builds slowly from almost nothing", FADES: "thins out and drifts away",
        FULL: "full and open, the whole ensemble"}
_STYLES = tuple((style, re.compile(words, re.I)) for style, words in (
    ("low sustained strings", r"(?:낮은|낮고[가-힣\s]*|묵직한)\s*현(?:음|악)|\blow(?:-pitched)? strings?\b|\bcellos?\b|첼로"),
    ("a thin high string note", r"높은\s*현(?:음|악)|\bhigh(?:-pitched)? strings?\b"),
    ("strings", r"현음|스트링"),
    ("a long echoing tail", r"잔향|공명|\breverb\w*|\bresonan\w*"),
    ("sorrowful", r"서글|구슬프|처연"), ("lyrical", r"서정|\blyrical\b"), ("ominous", r"음산|음침"), ("mysterious", r"미스터리"),
    ("suspenseful", r"서스펜스|스릴"), ("solemn and sacred", r"신성|성스러|\bsacred\b"), ("acoustic", r"어쿠스틱|\bacoustic\b"),
    ("with an East Asian folk colour", r"동양풍|국악|가야금|대금|해금|거문고"),
    ("guitar", r"기타|\bguitar\b"), ("flute", r"플루트|\bflute\b"), ("harp", r"하프|\bharp\b"),
    ("brass", r"브라스|관악|금관|\b(?:low|muted|warm|bright) brass\b|\bbrass (?:section|swell|chord|fanfare)|\bfrench horns?\b"), ("synth pads", r"신시사이저|신스|패드|\bsynths?\b|\bpads?\b"),
))
_LEADS = {"soft strings": "strings", "low sustained strings": "strings", "a thin high string note": "strings", "strings": "strings",
          "solo piano": "a solo piano", "music box": "a music box", "guitar": "a guitar", "flute": "a flute", "harp": "a harp",
          "brass": "brass", "synth pads": "synth pads"}


def _styles(text: str) -> list[str]:
    """The styles of a clause about the music, in the order it says them."""
    own = [(m.start(), style) for style, words in _STYLES if (m := words.search(text))]
    names = {style for _, style in own}
    known = [(m.start(), style) for kind, style, words in base._WORDS if (m := words.search(text))
             and not (style == "soft strings" and names & {"low sustained strings", "a thin high string note"})]
    if len(names & {"strings", "low sustained strings", "a thin high string note"}) > 1:
        own = [(at, style) for at, style in own if style != "strings"]
    return list(dict.fromkeys(style for _, style in sorted([*own, *known])))


def _share(said: str, stop: re.Match[str]) -> float:
    """How far into its clause the stop is: at its start, unless something is heard first ("the door slams and the music
    stops"). Where a voice is heard in it, the stop is the space it is heard in, or it ends the voice."""
    before = said[:stop.start()]
    if _VOICE.search(before):
        return 0.0 if re.search(r"함께|\bwith\b", before) else 1.0
    return 0.0 if _VOICE.search(said) or not re.search(r"소리|울리|부딪|\b(?:sound|noise|crash|slam|thud)\w*", before, re.I) else stop.start() / len(said)


def clauses(note: str) -> list[dict[str, Any]]:
    """The note's clauses in order: ``{at: 0..1, voice, over, music: {styles, dynamics, enters} | None, stop: {all, abrupt,
    brief} | None}``."""
    text = " ".join((note or "").split())
    out, start = [], 0
    ends = [(m.start(), m.end()) for m in _CLAUSE.finditer(text)]
    for a, b in [*ends, (len(text), len(text))]:
        said = text[start:a].strip()
        if said:
            ends_here = _GOES_ON.sub(lambda m: " " * len(m.group()), said)  # as long as it was: where a stop is counts
            fades = None if _DIPS.search(said) else _FADES_OUT.search(ends_here)
            none = _NONE.search(ends_here)
            stop = _STOPS.search(ends_here) or none or _BACKGROUND_GOES.search(ends_here) or _SILENCE.search(ends_here) or fades
            if stop and (base._UNBROKEN.search(said) or _A_PERSONS.search(said)):
                stop = None
            one = bool(stop) and bool(_ONE.search(stop.group()))
            if one and _MUSIC.search(ends_here[stop.end():]):  # one instrument gives way to another
                stop, fades = None, None
            voice = bool(_VOICE.search(said))
            dying = bool(stop) and stop is fades and not re.match(r"(?:진|든)(?!다)", said[stop.end():])  # heard as it goes, not gone already
            rest = _NOT_A_TONE.sub(" ", _NOT_THE_SCORE.sub(" ", said if not stop or dying else said[stop.end():]))
            rest = base._NOT_HEARD.sub(" ", base._NO_LONGER.sub(" ", rest))
            music = None
            if voice:
                rest = re.sub(r"저음", " ", rest)
            if _MUSIC.search(rest) or _DRUM.search(rest) or (_RING.search(rest) and not voice):
                music = {"styles": _styles(rest), "dynamics": next((d for d, words in _DYNAMICS if words.search(rest)), None),
                         "enters": bool(_ENTERS.search(rest))}
            out.append({
                "text": said, "at": start / len(text), "to": a / len(text), "voice": voice and not _ALL_LINES_OVER.search(said),
                "over": bool(_ALL_LINES_OVER.search(said)), "music": music,
                "stop": {"cue": said[:stop.start()], "all": bool(_ALL.search(_ITS_SOUND.sub(" ", stop.group())) or _BACKGROUND_GOES.search(said)), "abrupt": bool(_ABRUPT.search(said)),
                         "brief": bool(_BRIEF.search(said)), "share": 0.0 if stop is none else 0.5 if dying else _share(said, stop), "dying": dying,
                         "always": stop is none and not music and not re.search(r"뒤|직후|부터|\bafter\b|\bthen\b", said)} if stop else None,
                "one": one, "with": bool(re.search(r"함께$|\bwith\b", said)), "moment": bool(_AT.search(said)),
            })
        start = b
    # "In complete silence a low string note flows": quiet around the music, not a stop. Nor is what a voice is heard in.
    for now, after in zip(out, out[1:], strict=False):
        if now["one"] and now["stop"] and after["music"] and not after["stop"]:  # "the drums drop out, leaving a lone cello"
            now["stop"] = None
        if after["music"] and not after["stop"] and _QUIET.search(now["text"]) and re.search(r"(?:속에서?|가운데|위로)$|^in\b", now["text"], re.I):
            now["stop"] = None
            after["music"]["dynamics"] = after["music"]["dynamics"] or FAINT
            after["music"]["styles"] = list(dict.fromkeys([*after["music"]["styles"], *base._styles(now["text"], (base._MOOD,))]))
    return out


def _times(read: list[dict[str, Any]], length: float, lines: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """When each clause happens in the shot: ``(start, end)`` seconds. Clauses about a voice are the shot's lines, in order;
    the others lie between them as far apart as the note says them."""
    out: list[tuple[float, float] | None] = [None] * len(read)
    speaks = [i for i, c in enumerate(read) if c["voice"]]
    if lines and speaks:
        for k, i in enumerate(speaks[:len(lines)]):
            out[i] = (lines[k][0], lines[-1][1] if k == min(len(speaks), len(lines)) - 1 else lines[k][1])
        for i in speaks[len(lines):]:
            out[i] = lines[-1]
    for i, c in enumerate(read):
        if c["over"] and lines:
            out[i] = (lines[-1][1], lines[-1][1])
    i = 0
    while i < len(read):
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < len(read) and out[j] is None:
            j += 1
        first = out[i - 1][1] if i else 0.0
        last = max(first, out[j][0]) if j < len(read) else length
        lo, hi = read[i]["at"], read[j]["at"] if j < len(read) else 1.0
        for k in range(i, j):
            a, b = ((read[k][e] - lo) / max(hi - lo, 1e-6) for e in ("at", "to"))
            out[k] = (first + (last - first) * min(max(a, 0.0), 1.0), first + (last - first) * min(max(b, 0.0), 1.0))
        i = j
    return out  # type: ignore[return-value]


def _hangs_on_a_sound(read: list[dict[str, Any]], i: int) -> bool:
    """The stop in clause ``i`` comes with something that sounds: said before it in its clause, or in the one before."""
    before = read[i - 1] if i else None
    return not read[i]["stop"]["always"] and bool(_SOUNDS.search(read[i]["stop"]["cue"]) or before and not before["voice"] and not before["over"] and _SOUNDS.search(before["text"]))


def hangs_on_a_sound(note: str) -> bool:
    """Whether the clip's own sound is needed to know when this note's music stops."""
    read = clauses(note)
    return any(c["stop"] and _hangs_on_a_sound(read, i) for i, c in enumerate(read))


def _when(guess: float, until: float, events: list[float], sounds: list[tuple[float, float]], lines: list[tuple[float, float]]) -> float:
    """When the sound a stop hangs on is heard: the highest jump near the second the clip check gave, else near what the note's
    words say; the check's second where nothing jumps, and the note's without either. A voice's own beginning is no such sound."""
    near = min((e for e in events if abs(e - guess) <= EVENT_NEAR_SEC and e < until), key=lambda e: abs(e - guess), default=None)
    middle, reach = (guess, GUESS_NEAR_SEC) if near is None else (near, SOUND_NEAR_SEC)
    heard = [(rise, -at) for at, rise in sounds if abs(at - middle) <= reach and at < until
             and not any(a - 0.1 <= at <= b + 0.1 for a, b in lines)]
    return -max(heard)[1] if heard else middle


def read_shot(note: str, length: float, lines: list[tuple[float, float]] | None = None, events: list[float] | None = None,
              sounds: list[tuple[float, float]] | None = None) -> dict[str, Any]:
    """One shot's account of the music: ``{silent: [{start, end, all, out, in, open}], music: [{start, styles, dynamics}]}``, in
    the shot's seconds. ``open``: it lasts as the shot ends. ``events``, ``sounds``: when something happens and sounds in the
    finished clip."""
    read = clauses(note)
    times = _times(read, length, [x for x in lines or [] if x[1] > x[0]])
    silent: list[dict[str, Any]] = []
    music: list[dict[str, Any]] = []
    for i, (clause, (a, b)) in enumerate(zip(read, times, strict=True)):
        if clause["stop"]:
            # A shot that opens in it is silent from its cut; else from where the note is by then.
            first = clause["stop"]["always"] and not any(c["music"] for c in read[:i]) or (i == 0 and not clause["stop"]["dying"]) or (i == 1 and clause["stop"]["abrupt"] and read[0]["at"] == 0 and b <= 0.6)
            start = 0.0 if first else a + (b - a) * clause["stop"]["share"]
            if start and i == len(read) - 1 and not lines:
                start = min(start, length - min(base.END_SILENCE_SEC, length / 2))
            if not first and (events or sounds) and _hangs_on_a_sound(read, i):
                until = next((times[k][0] for k in range(i + 1, len(read)) if read[k]["music"]), length)
                start = _when(start, max(until, start + 1e-3), events or [], sounds or [], lines or [])
            if not silent or silent[-1]["end"] < length:
                silent.append({"start": start, "end": min(start + BRIEF_SEC, length) if clause["stop"]["brief"] and not clause["stop"]["all"]
                               and _STOPS.search(clause["text"]) else length,
                               "all": clause["stop"]["all"], "out": HARD if clause["stop"]["abrupt"] else SOFT_OUT, "in": SOFT_IN})
            else:
                silent[-1]["all"] = silent[-1]["all"] or clause["stop"]["all"]
        if clause["music"]:
            # "With his mutter a low note begins": as he begins; "as the last word ends": there.
            start = a if not (i and read[i - 1]["with"]) else times[i - 1][0]
            before = [s for s in silent if s["start"] <= start]
            if before and before[-1]["end"] > start:
                if start - before[-1]["start"] < MIN_GAP_SEC:
                    silent.remove(before[-1])
                else:
                    before[-1]["end"] = start
                before[-1]["in"] = SOFT_IN
            elif not music and not before and not (clause["music"]["enters"] or clause["over"] or (i and read[i - 1]["moment"])):
                start = 0.0  # it lies under the whole shot
            music.append({"start": start, **{k: clause["music"][k] for k in ("styles", "dynamics")}})
    for gap in silent:
        gap["open"] = gap["end"] >= length - 1e-6
    return {"silent": [g for g in silent if g["end"] - g["start"] > 1e-6], "music": music}


# --- The tension of each shot -----------------------------------------------------------------------------------------


def levels(shots: list[dict[str, Any]], tension: dict[str, int], landing: set[str]) -> dict[str, int]:
    """How tense each shot is, 1..5. A scene's one tension is its height: it is reached where a moment must land, it rises to
    the first of them from where the story was, and it holds back one step between and after them. A scene without such a
    moment keeps its tension."""
    out: dict[str, int] = {}
    before: int | None = None
    for scene in dict.fromkeys(s["scene_id"] for s in shots):
        own = [s for s in shots if s["scene_id"] == scene]
        height = tension[scene]
        peaks = [i for i, s in enumerate(own) if landing & set(s.get("primary_beat_ids") or [])]
        start = min(height, before if before is not None else max(height - 1, 1))
        for i, shot in enumerate(own):
            if not peaks or i in peaks:
                level = height
            elif i < peaks[0]:
                level = start + round((height - start) * i / peaks[0])
            else:
                level = max(height - 1, 1)
            out[shot["shot_id"]] = level
        before = out[own[-1]["shot_id"]]
    return out


def _scene_moods(reading: dict[str, Any]) -> dict[str, tuple[list[str], list[str]]]:
    """What the approved reading says a scene feels like: as it begins, and once it has turned ("from A to B")."""
    out = {}
    for scene in reading.get("scenes") or []:
        if isinstance(scene, dict):
            found = base._styles(base._clean(scene.get("turn")), (base._MOOD,))
            out[scene.get("scene_id")] = (found[:1], found[-1:])
    return out


def _taken_away(reading: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """By beat: what the approved reading takes away before the moment lands, where that is the music or all sound."""
    out = {}
    for moment in reading.get("must_land") or []:
        if not isinstance(moment, dict) or not moment.get("beat_id"):
            continue
        text = base._clean(moment.get("withhold"))
        stops = [c["stop"] for c in clauses(text) if c["stop"]]
        if stops or _STILL.search(text):
            out[moment["beat_id"]] = {"all": any(s["all"] for s in stops) or not stops, "out": HARD if any(s["abrupt"] for s in stops) else SOFT_OUT}
    return out


def _lands(beat_id: str, shot: dict[str, Any], kinds: dict[str, str], length: float, lines: list[tuple[float, float]],
           events: list[float]) -> tuple[float, float] | None:
    """When a beat of the shot is on screen: its line, or what lies between the lines around it."""
    beats = shot.get("primary_beat_ids") or []
    spoken = [b for b in beats if kinds.get(b) == "dialogue"]
    if beat_id in spoken:
        if not lines:
            return None
        k = spoken.index(beat_id)
        return lines[-1] if k == len(spoken) - 1 else lines[min(k, len(lines) - 1)]
    before = sum(kinds.get(b) == "dialogue" for b in beats[:beats.index(beat_id)])
    if before and len(lines) < before:
        return None
    since = lines[before - 1][1] if before else 0.0
    until = lines[before][0] if before < len(lines) else length
    at = next((e for e in sorted(events) if since <= e <= until), (since + until) / 2)
    return at, min(at + BRIEF_SEC, until)


# --- The whole cut ----------------------------------------------------------------------------------------------------


def identity(project_id: str, heard: list[dict[str, Any]]) -> list[str]:
    """What every section shares. The key note is the project's own, so its episodes stay in one key; the tempo and whether it
    is major or minor come from how tense the story is; the lead is the instrument its notes name most."""
    named = [_LEADS[style] for part in heard for style in part["moods"] if style in _LEADS]
    lead = max(dict.fromkeys(named), key=named.count) if named else "strings"
    total = sum(p["end"] - p["start"] for p in heard) or 1.0
    mean = sum(p["tension"] * (p["end"] - p["start"]) for p in heard) / total
    tonic = "CDEFGA"[int(hashlib.sha256((project_id or "").encode()).hexdigest(), 16) % 6]
    return [f"in {tonic} {'minor' if mean >= 3 else 'major'}", f"about {72 + round(mean - 3) * 8} BPM throughout", f"led by {lead}"]


def line_times(timing: list[dict[str, Any]] | None, trim_in: float = 0.0, rate: float = 1.0) -> list[tuple[float, float]]:
    """A clip's stored line times, in its seconds on screen."""
    out = [((float(t["startSec"]) - trim_in) / rate, (float(t["endSec"]) - trim_in) / rate) for t in timing or []
           if t.get("startSec") is not None and t.get("endSec") is not None]
    return sorted((max(a, 0.0), b) for a, b in out if b > max(a, 0.0))


def score(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None, overrides: dict[str, Any] | None,
          shot_ids: list[str], durations: list[float], lines: list[list[tuple[float, float]]] | None = None,
          project_id: str = "", songs: bool = False, heard: list[dict[str, Any]] | None = None,
          longest: float | None = None, feelings: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The music of a cut whose clips are ``shot_ids``, each on screen for its seconds, ``lines[i]`` when somebody speaks in
    it: ``{pieces, silent, identity}``. ``pieces`` as ``rc4_story_music.pieces`` gives them (one, or more where the cut is
    longer than the provider makes; with ``songs`` one per kind of music, each with its own ``identity``), ``silent``:
    ``[{shot, start, end, all, out, in}]`` in the cut's seconds. ``heard[i]``: ``{moments, sounds}`` of that clip, in its
    seconds on screen. ``longest``: a silence longer than this, which no single note asks for, is broken where the music is
    not asked to be away. ``feelings``: what the viewer should feel in each shot (``rc4_music_feelings``); with ``songs`` it says what
    kind of music plays, and the tension only how much. None when the Direction does not say how tense its scenes are."""
    doc = direction_doc or {}
    if not base.notes(doc) or not shot_ids:
        return None
    reading = doc.get("reading") or {}
    shots = [s for s in doc["direction"]["shots"] if isinstance(s, dict) and s.get("shot_id")]
    by_id = {s["shot_id"]: s for s in shots}
    tension = {s.get("scene_id"): s.get("tension") for s in reading["scenes"] if isinstance(s, dict)}
    landing = {m.get("beat_id") for m in reading.get("must_land") or [] if isinstance(m, dict)}
    level, feels = levels(shots, tension, landing), _scene_moods(reading)
    on = rc4_clip_joins.going_on(doc, script, overrides)

    # A clip split in two is one shot.
    spans: list[dict[str, Any]] = []
    t = 0.0
    for i, (shot_id, length) in enumerate(zip(shot_ids, durations, strict=True)):
        said = [(max(a, 0.0), min(b, length)) for a, b in (lines or [[]] * len(shot_ids))[i] if a < length]
        own = heard[i] if i < len(heard or []) else {}
        events = [e for e in own.get("moments") or [] if 0 <= e < length]
        sounds = [(at, rise) for at, rise in own.get("sounds") or [] if 0 <= at < length]
        if spans and spans[-1]["shot"] == shot_id:
            since = spans[-1]["length"]
            spans[-1]["length"] += length
            spans[-1]["lines"] += [(a + since, b + since) for a, b in said]
            spans[-1]["moments"] += [e + since for e in events]
            spans[-1]["sounds"] += [(at + since, rise) for at, rise in sounds]
        else:
            spans.append({"shot": shot_id, "start": t, "length": length, "lines": said, "moments": events, "sounds": sounds})
        t += length
    total = t

    silent: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    asked: dict[str, Any] | None = None  # the last music a note asked for, while the story stays where it is
    previous: str | None = None
    taken = _taken_away(reading)
    kinds = {b.get("beat_id"): b.get("kind") for s in (script or {}).get("scenes") or [] if isinstance(s, dict)
             for b in s.get("beats") or [] if isinstance(b, dict)}
    scene_since = quiet_since = 0.0  # where the story last changed place or time, and where the last line ended
    for span in spans:
        shot = by_id.get(span["shot"])
        if shot is None:  # a clip outside the plan: the music before it goes on under it
            if parts:
                parts[-1]["end"] = span["start"] + span["length"]
            continue
        jump = previous is not None and on.get(span["shot"]) != previous and by_id[previous]["scene_id"] != shot["scene_id"]
        if jump:
            asked, scene_since = None, span["start"]
        previous = span["shot"]
        note = shot["audio_intent"] if isinstance(shot.get("audio_intent"), str) else ""
        told = read_shot(note, span["length"], span["lines"], span["moments"], span["sounds"])
        at, end = span["start"], span["start"] + span["length"]
        silent += [{"shot": span["shot"], "start": at + g["start"], "end": at + g["end"], "all": g["all"], "out": g["out"], "in": g["in"]}
                   for g in told["silent"]]
        if not told["silent"] and not _STILL.search(note):
            for beat in shot.get("primary_beat_ids") or []:
                lands = _lands(beat, shot, kinds, span["length"], span["lines"], span["moments"]) if beat in taken else None
                if lands:
                    ended = max([quiet_since, scene_since, *(at + b for _, b in span["lines"] if b <= lands[0] + 1e-6)])
                    since = max(ended, at + lands[0] - HOLD_SEC)
                    if at + lands[0] - since >= MIN_GAP_SEC:
                        silent.append({"shot": span["shot"], "start": since, "end": at + lands[1], "in": SOFT_IN, **taken[beat]})
        quiet_since = max([quiet_since, *(at + b for _, b in span["lines"])])
        own = [i for i, s in enumerate(shots) if s["scene_id"] == shot["scene_id"]]
        landed = any(landing & set(shots[i].get("primary_beat_ids") or []) for i in own if shots[i]["shot_id"] != shot["shot_id"]
                     and i < shots.index(shot))
        begins, turned = feels.get(shot["scene_id"], ([], []))
        lands_later = any(landing & set(shots[i].get("primary_beat_ids") or []) for i in own)
        mood = begins if lands_later and not landed else turned
        free = {"moods": [m for m in mood if level[span["shot"]] < 4 or m not in CALM], "dynamics": None}
        felt = (feelings or {}).get(span["shot"]) if songs else None
        if felt:
            free["moods"] = []  # the feeling says it for the shot; the scene's words are about the whole scene
        marks = [m for m in told["music"] if m["styles"] or m["dynamics"]]
        starts = [(at, None)] if not marks or marks[0]["start"] > 1e-6 else []
        starts += [(at + m["start"], m) for m in marks]
        for k, (start, mark) in enumerate(starts):
            if mark is not None:
                keep = [] if mark["styles"] else (asked or {}).get("moods") or []
                asked = {"moods": mark["styles"] or keep, "dynamics": mark["dynamics"]}
            now = asked or free
            parts.append({"start": start, "end": starts[k + 1][0] if k + 1 < len(starts) else end, "tension": level[span["shot"]],
                          # The way it swells or thins is the shot's own; the instruments go on.
                          "moods": list(now["moods"]), "dynamics": now["dynamics"] if mark is not None else None,
                          "asked": mark is not None, "jump": jump and k == 0, "speech": bool(span["lines"]), "shot": span["shot"],
                          **({"feeling": felt["feeling"]} if felt else {})})
    if not parts:
        return None
    parts[0]["start"] = 0.0
    silent = _whole(silent, parts, total) if longest is None else _broken(silent, parts, total, longest)
    sections = _sections(parts, silent)
    if not sections:
        return {"pieces": [], "silent": silent, "identity": []}
    shared = identity(project_id, [s for s in sections if not s["rest"]] or sections)
    return {"pieces": _songs(sections, total, project_id) if songs else _pieces(sections, total), "silent": silent, "identity": shared}


def _broken(silent: list[dict[str, Any]], parts: list[dict[str, Any]], total: float, longest: float) -> list[dict[str, Any]]:
    """``_whole``, but where several short silences became one longer than ``longest`` the music comes back in the longest stretch
    between two of them, if that is long enough to hear."""
    kept: set[float] = set()
    while True:
        out = _whole(silent, parts, total, kept)
        free = []
        for gap in (g for g in out if g["end"] - g["start"] > longest):
            since = None
            for own in sorted((g for g in silent if gap["start"] - 1e-6 <= g["start"] < gap["end"]), key=lambda g: g["start"]):
                if since is not None and own["start"] - since >= MIN_BACK_SEC and own["start"] not in kept:
                    free.append((own["start"] - since, own["start"]))
                since = max(since or 0.0, own["end"])
        if not free:
            return out
        kept.add(max(free)[1])


def _whole(silent: list[dict[str, Any]], parts: list[dict[str, Any]], total: float, kept: set[float] | None = None) -> list[dict[str, Any]]:
    """The silences of the cut: those that touch become one, and a short stretch between two (or before the first) that no
    note asked for is silent too."""
    out: list[dict[str, Any]] = []
    for gap in sorted(silent, key=lambda g: g["start"]):
        since = out[-1]["end"] if out else 0.0
        between = gap["start"] - since
        wanted = any(p["asked"] and p["end"] > since + 1e-6 and p["start"] < gap["start"] - 1e-6 for p in parts)
        if gap["start"] not in (kept or ()) and between < (MIN_ASKED_SEC if wanted else MIN_FREE_SEC) and (out or between > 1e-6):
            if out:
                # The sound of the place comes back between them: only the music stays away.
                out[-1] = {**out[-1], "end": max(out[-1]["end"], gap["end"]), "in": gap["in"],
                           "whole": [*out[-1]["whole"], *([(gap["start"], gap["end"])] if gap["all"] else [])]}
                continue
            gap = {**gap, "start": 0.0, "whole": [(gap["start"], gap["end"])] if gap["all"] else []}
        out.append({"whole": [(gap["start"], gap["end"])] if gap["all"] else [], **gap})
    if out and 0 < total - out[-1]["end"] < MIN_FREE_SEC and not any(p["asked"] and p["end"] > out[-1]["end"] + 1e-6 for p in parts):
        out[-1]["end"] = total
    return [g for g in out if g["end"] - g["start"] >= MIN_GAP_SEC or g["end"] >= total - 1e-6]


def _sections(parts: list[dict[str, Any]], silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What is heard, cut where the story turns; a long silence is a rest of its own."""
    out: list[dict[str, Any]] = []
    for part in parts:
        for a, b in base.heard(part["start"], part["end"] - part["start"], silent):
            after = next((g for g in silent if abs(g["end"] - a) < 1e-6), None)
            out.append({**part, "start": a, "end": b, "rest": False, "fresh": after is not None and after["end"] - after["start"] >= REST_SEC})
    joined: list[dict[str, Any]] = []
    for part in out:
        last = joined[-1] if joined else None
        if last and not part["fresh"] and not part["jump"] and _feel(last) == _feel(part) and last["tension"] == part["tension"]:
            last["end"], last["speech"], last["asked"] = part["end"], last["speech"] or part["speech"], last["asked"] or part["asked"]
        else:
            joined.append(dict(part))
    # Too short to be a section: it joins the neighbour it is most like.
    while len(joined) > 1:
        short = [i for i, p in enumerate(joined) if p["end"] - p["start"] < MIN_SECTION_SEC]
        pairs = [(abs(joined[a]["tension"] - joined[a + 1]["tension"]) + _apart(joined[a], joined[a + 1]),
                  joined[a + 1]["end"] - joined[a]["start"], a)
                 for i in short for a in (i - 1, i) if 0 <= a < len(joined) - 1 and _may_join(joined[a], joined[a + 1])]
        if not pairs:
            break
        a = min(pairs)[2]
        first, second = joined[a], joined[a + 1]
        # The words of the one a note asked for, else of the one it opens with; the height of the higher.
        length = {id(p): p["end"] - p["start"] for p in (first, second)}
        keep, other = (first, second) if (first["asked"], not second["asked"] or length[id(first)] >= length[id(second)]) >= (
            second["asked"], False) else (second, first)
        joined[a:a + 2] = [{
            **keep, "start": first["start"], "end": second["end"],
            "tension": max(p["tension"] for p in (first, second) if p is keep or p["end"] - p["start"] >= base.MIN_PART_SEC),
            "moods": list(dict.fromkeys([*keep["moods"], *(other["moods"] if other["asked"] else [])]))[:base.MAX_MOODS],
            "dynamics": keep["dynamics"] or other["dynamics"], "asked": first["asked"] or second["asked"],
            "speech": first["speech"] or second["speech"], "fresh": first["fresh"], "jump": first["jump"],
            **({"feeling": max((p for p in (first, second) if p.get("feeling")), key=lambda p: length[id(p)])["feeling"]}
               if first.get("feeling") or second.get("feeling") else {})}]
    # The silences belong to the part before them, or are a rest.
    whole: list[dict[str, Any]] = []
    for part in joined:
        since = whole[-1]["end"] if whole else 0.0
        if part["start"] - since >= REST_SEC:
            whole.append({"start": since, "end": part["start"], "rest": True, "tension": part["tension"], "moods": [], "dynamics": None,
                          "speech": False, "asked": False})
        elif whole:
            whole[-1]["end"] = part["start"]
        else:
            part = {**part, "start": 0.0}
        whole.append(part)
    return whole


def _feel(part: dict[str, Any]) -> tuple[Any, ...]:
    return (*part["moods"], part["dynamics"], *([part["feeling"]] if part.get("feeling") else []))


def _apart(first: dict[str, Any], second: dict[str, Any]) -> int:
    """How unlike two sections are; by their feelings, a far one costs more than a near one."""
    if _feel(first) == _feel(second):
        return 0
    known = first.get("feeling") and second.get("feeling")
    return 3 if not known or feelings_of.near(first["feeling"], second["feeling"]) else 6


def _may_join(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Not over a long silence, nor music a note asked for with the place after it that asks for none."""
    return not second["fresh"] and not (second["jump"] and (first["asked"] or second["asked"]))


def _pieces(sections: list[dict[str, Any]], total: float) -> list[dict[str, Any]]:
    """One piece, or more where the cut is longer than the provider makes: split at a rest, else at a section."""
    # A section longer than the provider's longest part is several that go on.
    sections = [{**p, "start": p["start"] + (p["end"] - p["start"]) * i / n, "end": p["start"] + (p["end"] - p["start"]) * (i + 1) / n}
                for p in sections for n in [max(1, math.ceil((p["end"] - p["start"]) / base.MAX_PART_SEC))] for i in range(n)]
    out: list[dict[str, Any]] = []
    limit = base.MAX_PIECE_SEC - TAIL_SEC - 1
    group: list[dict[str, Any]] = []
    for part in sections:
        if group and (part["end"] - group[0]["start"] > limit or len(group) >= base.MAX_PARTS - 1):
            rests = [i for i, p in enumerate(group) if p["rest"] and i]
            cut = rests[-1] if rests else len(group)
            out.append(group[:cut])
            group = [p for p in group[cut:] if not p["rest"] or p is not group[cut]]
        group.append(part)
    out.append(group)
    pieces = []
    for group in out:
        start = group[0]["start"]
        end = max(group[-1]["end"], group[0]["start"] + base.MIN_PART_SEC)
        pieces.append({"start": start, "length": min(end, max(total, start + base.MIN_PART_SEC)) - start, "parts": [
            {"start": p["start"] - start, "length": p["end"] - p["start"],
             **{k: p[k] for k in ("tension", "moods", "dynamics", "rest", "speech", "feeling") if k in p}} for p in group]})
    return pieces


# kind of music: (its moods, BPM, mode, what leads it when no note names an instrument)
SONGS: dict[str, tuple[frozenset[str], int, str, str]] = {
    "grand": (frozenset({"grand and uplifting"}), 84, "major", "full strings and brass"),
    "bright": (frozenset({"lively and light-footed", "comic and playful", "busy everyday rhythm", "urgent"}), 116, "major",
               "pizzicato strings and light woodwinds"),
    "sorrow": (frozenset({"sorrowful"}), 60, "minor", "a solo cello"),
    "tender": (frozenset({"dreamy", "gentle", "warm", "fluttering, romantic", "nostalgic", "intimate and hushed", "lyrical"}), 66,
               "major", "a solo piano"),
    "still": (frozenset(), 54, "minor", "a low sustained drone"),
    "tense": (frozenset(), 96, "minor", "low strings"),
    "plain": (frozenset(), 80, "major", "a soft piano and light strings"),
}
# Tension between people is not a battle: with a beat and no word against drums the demo's quarrel at a door came back as a march
# (owner, 2027-01-01). Unless a note asks for something big, a tense song is a few low strings with no beat.
BIG = frozenset({"percussion", "brass", "grand and uplifting"})
CLOSE = ("slow and free, no steady beat", "led by a few low strings")
CLOSE_SAID = "a small group playing close and quietly, unease between two people"
CLOSE_NEVER = ("percussion", "drums", "marching rhythm", "pounding bass", "epic trailer music", "battle music", "brass", "full orchestra")
OVER_SEC = 1.5  # one song rings on under the beginning of the next


def _unbroken(parts: Iterable[dict[str, Any]]) -> float:
    """How long the music goes on before the next rest."""
    lasts = 0.0
    for part in parts:
        if part["rest"]:
            break
        lasts += part["end"] - part["start"]
    return lasts


def _new_song(before: dict[str, Any], parts: list[dict[str, Any]], i: int, turns: bool) -> bool:
    """Whether another song begins with section ``i``. By feelings: where the feeling is far from the one before, after a pause or
    a change of place at once, else only if both last long enough to be music."""
    part, last = parts[i], next(p for p in reversed(before["parts"]) if not p["rest"])
    if parts[i - 1] is last and min(_unbroken(reversed(before["parts"])), _unbroken(parts[i:])) < base.MIN_PART_SEC:
        return False  # a second or two before a silence, or after one, is the music beside it going out or coming in
    if not (part.get("feeling") and last.get("feeling")):
        return turns and _kind(part) != before["kind"]
    # After a moment the song itself counts, not the moment: back to the same battle, or on from a standoff to a loss.
    stands = last["feeling"] if last["end"] - last["start"] >= feelings_of.MIN_SPLIT_SEC else _leads(before["parts"])
    if feelings_of.near(part["feeling"], stands):
        return False
    lasts = 0.0
    for p in parts[i:]:
        if not p["rest"] and not (p.get("feeling") and feelings_of.near(p["feeling"], part["feeling"])):
            break
        lasts += p["end"] - p["start"]
    return turns or min(lasts, last["end"] - before["parts"][0]["start"]) >= feelings_of.MIN_SPLIT_SEC


def _leads(parts: list[dict[str, Any]]) -> str | None:
    """The feeling these sections are in the longest; a moment only where there is no other."""
    lasts: dict[str, float] = {}
    for part in (p for p in parts if not p["rest"] and p.get("feeling")):
        lasts[part["feeling"]] = lasts.get(part["feeling"], 0.0) + part["end"] - part["start"]
    return max(lasts, key=lambda f: (f != feelings_of.MOMENT, lasts[f]), default=None)


def _by_feeling(song: dict[str, Any], key: str, named: list[str]) -> tuple[str, list[str]]:
    """The feeling a song is of (the one it is in the longest) and what its sections share."""
    feeling = _leads(song["parts"])
    own = feelings_of.FEELINGS[feeling]
    return feeling, [f"in {key} {own.mode}", own.tempo, f"led by {max(dict.fromkeys(named), key=named.count) if named else own.lead}"]


def _in_its_time(shared: list[str], song: str, feeling: str) -> list[str]:
    """What a song's sections share, for one of them: the song's tempo, but the feeling's own where one of the two has no beat or
    the two are far apart. A frozen moment in a battle has no beat, and takes none from the battle."""
    lead, own = feelings_of.FEELINGS[song].tempo, feelings_of.FEELINGS[feeling].tempo
    keeps = feelings_of.near(song, feeling) and (lead == feelings_of.STILL) == (own == feelings_of.STILL)
    return shared if keeps else [own if x == lead else x for x in shared]


def _kind(part: dict[str, Any]) -> str:
    """What kind of music a section wants. A height is tense, or still where the music is faint; below it the first mood that
    is of a kind says it."""
    if part.get("feeling"):
        return part["feeling"]
    if part["tension"] >= 4 and "grand and uplifting" not in part["moods"]:
        return "still" if part["dynamics"] == FAINT else "tense"
    for mood in part["moods"]:
        found = next((kind for kind, (moods, *_) in SONGS.items() if mood in moods), None)
        if found:
            return found
    return "tense" if part["tension"] == 3 else "plain"


def _songs(sections: list[dict[str, Any]], total: float, project_id: str) -> list[dict[str, Any]]:
    """The sections as pieces of their own kind; a silence between two pieces belongs to neither."""
    songs: list[dict[str, Any]] = []
    rest: dict[str, Any] | None = None
    for i, part in enumerate(sections):
        if part["rest"]:
            rest = part
            continue
        turns = rest is not None or bool(part.get("jump"))
        if not songs or _new_song(songs[-1], sections, i, turns):
            songs.append({"kind": _kind(part), "parts": []})
        elif rest is not None:
            songs[-1]["parts"].append(rest)
        songs[-1]["parts"].append(part)
        rest = None
    out: list[dict[str, Any]] = []
    for i, song in enumerate(songs):
        named = [_LEADS[style] for part in song["parts"] for style in part["moods"] if style in _LEADS]
        key = identity(project_id, song["parts"])[0].split()[1]
        if all(p.get("feeling") or p["rest"] for p in song["parts"]):
            kind, own = _by_feeling(song, key, named)
            out += [{**piece, "identity": own, "kind": kind, "feeling": True} for piece in _pieces(song["parts"], total)]
            _rings_over(songs, i, out[-1])
            continue
        _, tempo, mode, lead = SONGS[song["kind"] if song["kind"] in SONGS else "plain"]
        own = [f"in {key} {mode}", f"about {tempo} BPM throughout", f"led by {max(dict.fromkeys(named), key=named.count) if named else lead}"]
        close = song["kind"] == "tense" and not any(p["dynamics"] == FULL or BIG & set(p["moods"]) for p in song["parts"])
        if close:
            own = [own[0], CLOSE[0], CLOSE[1] if not named or own[2] == "led by strings" else own[2]]
        pieces = [{**piece, "identity": own, "kind": song["kind"], **({"close": True} if close else {})} for piece in _pieces(song["parts"], total)]
        _rings_over(songs, i, pieces[-1])
        out += pieces
    return out


def _rings_over(songs: list[dict[str, Any]], i: int, last: dict[str, Any]) -> None:
    follows = songs[i + 1]["parts"][0]["start"] if i + 1 < len(songs) else None
    ends = songs[i]["parts"][-1]["end"]
    if follows is not None and last["start"] + last["length"] > ends + 1e-6:
        last["until"] = ends - last["start"]  # made longer than it is needed: the provider's least
    if follows is not None and abs(follows - ends) < 1e-6:
        last["over"] = OVER_SEC


def spans(piece: dict[str, Any], silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``rc4_story_music.spans`` with how it comes in and goes: a stop the note calls sudden is sudden, a return is not."""
    length = piece.get("until", piece["length"])
    end = piece["start"] + length
    out = []
    for a, b in base.heard(piece["start"], length, silent):
        after = next((g for g in silent if abs(g["end"] - a) < 1e-6), None)
        before = next((g for g in silent if abs(g["start"] - b) < 1e-6), None)
        out.append({"start": round(a, 3), "length": round(b - a, 3), "from": round(a - piece["start"], 3),
                    "fade": after["in"] if after else None, "fade_out": before["out"] if before else None if b < end else None})
    over = min([piece.get("over") or 0.0, *(g["start"] - end for g in silent if g["end"] > end)])  # never into a silence
    if out and over >= 0.1 and abs(out[-1]["start"] + out[-1]["length"] - end) < 0.01:
        out[-1] = {**out[-1], "length": round(out[-1]["length"] + over, 3), "fade_out": round(over, 3)}
    return out


def quiet_place(silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The silences the place falls silent in too."""
    return [{"shot": g["shot"], "start": a, "end": b, "all": True, "out": g["out"], "in": g["in"]} for g in silent for a, b in g["whole"]]


# --- What the music model is asked ------------------------------------------------------------------------------------

ALWAYS = ("instrumental score for an animated drama", "one recurring theme, varied from section to section")
ROOM = "leaves room for spoken dialogue"
REST = ("a long rest, almost nothing sounds", "one held breath")
FEEL = {1: "at rest", 2: "light, little tension", 3: "tension begins to rise", 4: "high tension, held", 5: "the peak of the tension, gripping"}
UNDER = "the tension is underneath, not loud"


def _enters(before: dict[str, Any] | None, now: dict[str, Any]) -> str:
    if before is None:
        return "opens the score"
    if before["rest"]:
        return "comes in out of silence"
    if now["tension"] != before["tension"]:
        return "the theme grows more intense" if now["tension"] > before["tension"] else "the theme eases back"
    return "the theme takes a new colour" if _feel(now) != _feel(before) else "the theme goes on and develops"


def _always(own: feelings_of.Feeling) -> list[str]:
    """``ALWAYS``, without a theme for a feeling that has no melody."""
    return [x for x in ALWAYS if not ("melody" in own.never and "theme" in x)]


def styles_said(part: dict[str, Any]) -> list[str]:
    """What the approved note itself asks of the music."""
    return [*part["moods"], *([SAID[part["dynamics"]]] if part["dynamics"] else [])]


def composition(piece: dict[str, Any], shared: list[str], length_sec: float | None = None) -> dict[str, Any]:
    """The provider's ``composition_plan`` of one piece: a chunk per section and per rest, on half seconds, with a few seconds
    more than needed at its end (as ``rc4_story_music.composition``)."""
    total = min(math.ceil(round(max(length_sec or 0.0, piece["length"], base.MIN_PART_SEC), 3)), int(base.MAX_PIECE_SEC))
    parts: list[dict[str, Any]] = []
    for part in piece["parts"]:
        start = math.floor(part["start"] * 2 + 0.5) / 2
        if parts and start - parts[-1]["start"] < base.MIN_PART_SEC:
            # Shorter than the provider makes: the part before gives way, or goes on.
            if part["rest"]:
                continue
            start = parts[-1]["start"] + base.MIN_PART_SEC
        if total - start >= base.MIN_PART_SEC or not parts:
            parts.append({**part, "start": start})
    chunks: list[dict[str, Any]] = []
    before: dict[str, Any] | None = None

    def add(name: str, styles: list[str], length_ms: int, never: tuple[str, ...]) -> None:
        cuts = max(1, math.ceil(length_ms / (base.MAX_PART_SEC * 1000)))
        for i in range(cuts):
            chunks.append({"text": f"[{name}]", "duration_ms": length_ms // cuts + (length_ms % cuts if i == cuts - 1 else 0),
                           "positive_styles": list(styles), "negative_styles": [*base.NEVER, *never]})

    for i, part in enumerate(parts):
        length_ms = round(((parts[i + 1]["start"] if i + 1 < len(parts) else total) - part["start"]) * 1000)
        name, feel = base.TENSION[part["tension"]][0], FEEL[part["tension"]]
        if part["rest"]:
            add("Rest", [*REST, *shared], length_ms, ("new melody", "percussion"))
        else:
            faint = part["dynamics"] == FAINT
            styles = [*part["moods"], *([SAID[part["dynamics"]]] if part["dynamics"] else []), _enters(before, part),
                      *([UNDER] if faint and part["tension"] >= 3 else [] if faint else [feel]), *([ROOM] if part["speech"] else []),
                      *shared, *ALWAYS]
            if piece.get("feeling"):
                own = feelings_of.FEELINGS[part["feeling"]]
                add(own.name, [*feelings_of.styles(part["feeling"], part["tension"], faint), *styles_said(part), _enters(before, part),
                               *([ROOM] if part["speech"] else []), *_in_its_time(shared, piece["kind"], part["feeling"]), *_always(own)],
                    length_ms, (*base.FLAT, *feelings_of.never(part["feeling"], part["moods"], part["dynamics"] == FULL)))
            elif piece.get("close"):
                add("Faint" if faint else "Quiet suspense", [CLOSE_SAID, *styles], length_ms, (*base.FLAT, *CLOSE_NEVER))
            else:
                add("Faint" if faint else name, styles, length_ms, base.FLAT)
        before = part
    if total + TAIL_SEC <= base.MAX_PIECE_SEC and len(chunks) < base.MAX_PARTS:
        last = next((p for p in reversed(parts) if not p["rest"]), parts[-1])
        close = bool(piece.get("close"))
        if piece.get("feeling"):
            own = feelings_of.FEELINGS[last["feeling"]]
            add(own.name, [*own.said, *styles_said(last), *base.GOES_ON, *_in_its_time(shared, piece["kind"], last["feeling"]), *_always(own)], round(TAIL_SEC * 1000),
                (*base.NO_END, *feelings_of.never(last["feeling"], last["moods"], last["dynamics"] == FULL)))
            return {"chunks": chunks}
        add("Quiet suspense" if close else base.TENSION[last["tension"]][0], [*last["moods"], *base.GOES_ON, *shared, *ALWAYS],
            round(TAIL_SEC * 1000), (*base.NO_END, *CLOSE_NEVER) if close else base.NO_END)
    return {"chunks": chunks}


def line(parts: list[dict[str, Any]]) -> str:
    """The music in one line, for the page and the records."""
    said = ["silence" if p["rest"] else ", ".join([FEEL[p["tension"]], *p["moods"], *([SAID[p["dynamics"]]] if p["dynamics"] else [])])
            for p in parts]
    return " → ".join(x for i, x in enumerate(said) if not i or said[i - 1] != x)


def report(found: dict[str, Any]) -> dict[str, Any]:
    """What a cut records of its music."""
    return {"version": VERSION, "identity": found["identity"],
            "silentShots": list(dict.fromkeys(gap["shot"] for gap in found["silent"])),
            "silences": [{"startSec": round(g["start"], 2), "endSec": round(g["end"], 2)} for g in found["silent"]],
            "pieces": [{"startSec": round(p["start"], 2), "lengthSec": round(p["length"], 2),
                        **({"kind": p["kind"], "identity": p["identity"]} if p.get("identity") else {}),
                        **({"theme": "home" if p["theme"]["home"] else p["theme"]["says"]} if p.get("theme") else {}),
                        "parts": [{"startSec": round(p["start"] + x["start"], 2), "tension": x["tension"], "moods": x["moods"],
                                   **({"feeling": x["feeling"]} if x.get("feeling") else {}),
                                   **({"rest": True} if x["rest"] else {})} for x in p["parts"]]} for p in found["pieces"]]}
