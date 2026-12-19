"""The shot contract (production overhaul, owner request 2026-12-18): contradictory instructions for one shot are found
BEFORE the paid keyframe draw. It is part of the fact gate (``rc4_fact_gate.check_shot`` adds its findings, so they
reach the storyboard gate, the start readiness route and the frame worker at once), never a parallel system, and it
acts only with ``rc4_fact_gate_enabled`` and its own sub-switch ``rc4_shot_contract_enabled`` (both off by default).

**What a shot is said to be.** From what exists, each shot gets four kinds of words (``contract``):

- the *opening* and *selected frame*: the Direction's ``entry_state``, ``composition`` and ``focus`` (Step 4), the
  storyboard's ``start_state`` and ``visual_instruction`` (Step 5), and each person's start in STAGING (``start_nuance``
  as the performance lexicon words it, and ``gaze``) — a keyframe is the shot's first frame, and all of these are sent
  as that frame;
- the *progression*: the Direction's ``acting[].instruction`` and ``purpose``, and the walked scene's
  ``during_shot_after_start_frame`` sentences;
- the *ending*: the Direction's ``exit_state`` and the walk's ``doors_at_end_of_shot``;
- the walked start itself (``shotFacts.start_frame``, ``rc3_state_v2._carry_shot_facts``): the code-checked state the
  shot starts in, which carries the previous shot's end. It is read, never re-walked.

A sentence that tells a change over time ("opens her eyes", "wakes and looks at the clock", "then", "until", "다가",
"더니") is progression, never a contradiction: it is left out of the frame words. A clause that negates ("not",
"never", "않", "말고") states nothing.

**Holds** (a contradiction the image model cannot draw; nothing is drawn or charged; the message names the two
instructions and the stage that wrote each):

- ``SC_MOMENT_CONFLICT``: the frame's words ask one person for two moments at once: asleep or eyes closed AND looking at
  someone or something, searching, alert, or reacting;
- ``SC_PHYSICAL_CONFLICT``: inside one shot, a door or window that must be closed while people embrace or touch through
  it or are seen through it; a door that must stay as it is ("stays ajar", "neither moves it yet", "아무도 건드리지
  않는다") while the shot's action opens or closes it or takes the foot out of it; an object both held and lying
  somewhere; a person both inside and outside;
- ``SC_STALE_STATE``: the storyboard's (or the Direction's) start disagrees with the walked start (the door's open or
  closed state, via CD-109's own reader; a foot in a door nobody blocks), or the storyboard still shows what the
  Direction's start says is over (the foot already out of the door, the gaze already on another thing);
- ``SC_DOOR_SWING_CONFLICT``: words that make a door swing the other way than the approved place record says
  (inward/outward, 안쪽/바깥쪽, 안으로/밖으로), in the Direction, the storyboard or the final request text. Approved
  facts are the source of truth; the text is corrected, never the fact;
- ``SC_REFERENCE_NOT_SENT``: a person the shot's frame shows is approved and needs their sheet, but the request as it is
  about to be sent carries no picture of them (``prompt_findings``, the worker's last pass; ``VISIBLE_WITHOUT_SHEET``
  and ``FACT_CAST_NO_REFERENCE`` hold a person with no sheet at all, ``RC_OBJECT_REFERENCE_MISSING`` an object's
  design picture: this only adds the list as sent).

**Notes** (ambiguous wording; recorded, never a hold): ``SC_MOMENT_UNCLEAR`` (two moments, but whose is not clear, or a
waking shot's whole-shot gaze), ``SC_STATE_UNCLEAR`` (the start shows a state the Direction's acting ends in this
shot: right for a first frame, wrong if the keyframe is meant to be the end; several objects of one kind),
``SC_DOOR_SWING_UNCLEAR`` (push or pull, or a hinge side, depends on which side the person stands).

Nothing here names a story, a person, a shot or a door: every rule reads the shot's own words, names and records.
Pure: no I/O, no clock, no settings (``read_inputs`` only walks the stamped graph the caller already holds).
"""

from __future__ import annotations

import re
from typing import Any

from app.core import english_text

SCHEMA = "rc4.shot_contract.v1"

MOMENT_CONFLICT = "SC_MOMENT_CONFLICT"
PHYSICAL_CONFLICT = "SC_PHYSICAL_CONFLICT"
STALE_STATE = "SC_STALE_STATE"
DOOR_SWING_CONFLICT = "SC_DOOR_SWING_CONFLICT"
REFERENCE_NOT_SENT = "SC_REFERENCE_NOT_SENT"
MOMENT_UNCLEAR = "SC_MOMENT_UNCLEAR"
STATE_UNCLEAR = "SC_STATE_UNCLEAR"
DOOR_SWING_UNCLEAR = "SC_DOOR_SWING_UNCLEAR"
CHECK_FAILED = "SC_CHECK_FAILED"

# The fact gate's ``LEVEL`` entries for these codes ("hold" / "note", as ``rc4_fact_gate.HOLD`` / ``NOTE``).
LEVELS = {MOMENT_CONFLICT: "hold", PHYSICAL_CONFLICT: "hold", STALE_STATE: "hold", DOOR_SWING_CONFLICT: "hold",
          REFERENCE_NOT_SENT: "hold", MOMENT_UNCLEAR: "note", STATE_UNCLEAR: "note", DOOR_SWING_UNCLEAR: "note",
          CHECK_FAILED: "note"}

# Who wrote a piece of text, as the owner reads it (EN, KO), and the step that corrects it.
STAGES = {
    "direction": ("the Direction (Step 4)", "연출(4단계)", "step4"),
    "staging": ("the staging (Step 4)", "배치(4단계)", "step4"),
    "storyboard": ("the storyboard (Step 5)", "스토리보드(5단계)", "step5"),
    "walk": ("the checked start of the shot (the staged scene, carried from the shot before)",
             "검증된 샷 시작 상태(앞 샷의 끝에서 이어진 배치)", "step4"),
    "prompt": ("the keyframe request text", "키프레임 요청 문장", "step5"),
    "place": ("the approved place record (Step 3)", "승인된 장소 기록(3단계)", "step3"),
}
FRAME, PROGRESSION, END = "frame", "progression", "end"

# --- reading text ------------------------------------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?。])\s+|\n+")
_CLAUSE = re.compile(r",\s*|\s+but\s+|\s+while\s+|\s+whereas\s+|(?:지만|는데)\s+")
# A sentence that tells a change over time: progression, never a frame state.
_PROGRESSION = re.compile(
    r"\b(?:then|after(?:wards)?|until|till|before|as\s+soon\s+as|begins?\s+to|beginning\s+to|starts?\s+to|starting\s+to|"
    r"slowly|gradually|eventually|finally|over\s+the\s+shot|in\s+the\s+end|by\s+the\s+end|later)\b|"
    r"\bwak(?:e|es|ing)\b|\bawaken|\bopens?\s+(?:(?:her|his|their|both|one)\s+)?(?:\w+\s+)?eyes?\b|"
    r"\beyes\s+(?:\w+ly\s+)?(?:snap|fly|flutter|spring|pop|blink|crack)(?:s|ing)?\s+open\b|"
    r"\b(?:snap|fling|blink|force|crack)(?:s|ing)?\s+(?:her|his|their|both)\s+(?:\w+\s+)?eyes\s+open\b|"
    r"\b(?:stirs?|stirring|jolts?|snaps?|jerks?|starts?|comes?)\s+awake\b|\b(?:doz(?:e|es|ing)|nods?|drifts?)\s+off\b|\bfall(?:s|ing)?\s+asleep|"
    r"\bclos(?:e|es|ing)\s+(?:her|his|their)\s+eyes|"
    r"다가|더니|고\s*나서|(?:한|은|난|운)\s*(?:후|뒤|다음)|자마자|이윽고|서서히|천천히|마침내|결국|기\s*시작|그러다|"
    r"이내|잠에서\s*깨|깨어\s*나|눈을\s*(?:번쩍\s*|천천히\s*|서서히\s*)?뜨|잠이\s*들|잠들(?:고|며|어\s*간)|"
    r"Intent:", re.I)
_NEGATION_EN = re.compile(r"n['’]t\b|\b(?:not|never|no\s+longer|don't|doesn't|do\s+not|does\s+not|without|instead\s+of|"
                          r"rather\s+than|neither|nor)\b", re.I)
_NEGATION_KO = re.compile(r"않|말고|없이|아니|못\s*하")


def _sentences(text: Any) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(str(text or "")) if s and s.strip()]


def _negated(sentence: str, start: int) -> bool:
    """The match at ``start`` is said in the negative: an English negation earlier in its sentence, or a Korean one in
    its own clause (Korean negates after the verb)."""
    if _NEGATION_EN.search(sentence[:start]):
        return True
    begin = max([m.end() for m in _CLAUSE.finditer(sentence[:start])], default=0)
    after = _CLAUSE.search(sentence, start)
    clause = sentence[begin:after.start() if after else len(sentence)]
    return bool(_NEGATION_KO.search(clause))


def _progression(sentence: str) -> bool:
    return bool(_PROGRESSION.search(sentence))


# --- whose state a phrase is -------------------------------------------------------------------------------------------

# "view" alone is how somebody is seen ("stands in three-quarter view, watching"); "the view" is the camera's
_CAMERA = re.compile(r"\b(?:camera|lens|viewer|audience|we|frame|shot|(?:the|our)\s+view|close-up)\b|카메라|화면|시청자", re.I)
_KO_OBJECT_PARTICLE = re.compile(r"^(?:을|를|에게|한테|의|와|과|에|께|으로|로|쪽)")
_EN_OBJECT_BEFORE = re.compile(r"\b(?:at|to|toward|towards|on|with|by|from|of|into|onto|beside|behind|past|over|under|near|around|against|"
                               r"across|through|above|below|in)\s*(?:\s(?:the|a|an)\s*)?$", re.I)
# "Eunho's shoulder" is what somebody looks over, as "은호의 어깨" is; "Narin's eyes are fixed on" is Narin looking
_EN_OWNER = re.compile(r"^['’]s\s+(?!(?:[\w-]+\s+){0,2}?(?:eyes?|eyelids?|gaze|pupils?|face|head|look|stare|expression)\b)", re.I)
_NOBODY = object()  # a camera's or the viewer's phrase: no person's state


def _mentions(sentence: str, names: dict[str, str]) -> list[tuple[int, int, Any]]:
    """``[(start, end, entity or _NOBODY)]`` for every name of a person (and every camera word) in ``sentence``."""
    out: list[tuple[int, int, Any]] = []
    for name, entity in names.items():
        if not name:
            continue
        pattern = rf"\b{re.escape(name)}\b" if name.isascii() else re.escape(name)
        out += [(m.start(), m.end(), entity) for m in re.finditer(pattern, sentence, re.I)]
    out += [(m.start(), m.end(), _NOBODY) for m in _CAMERA.finditer(sentence)]
    return sorted(out)


def _subject_like(sentence: str, start: int, end: int) -> bool:
    """A mention that can be a subject: in Korean not followed by an object particle, in English not after a
    preposition ("looks at Mina": Mina is what is looked at)."""
    return not (_KO_OBJECT_PARTICLE.match(sentence[end:]) or _EN_OBJECT_BEFORE.search(sentence[:start])
                or _EN_OWNER.match(sentence[end:]))


_AMBIGUOUS = object()  # a pronoun with two or more people named in its sentence: whose is not guessed
# Where a clause starts (the subject of a phrase is looked for in its own clause first).
_CLAUSE_EDGE = re.compile(r"[,;:()]|\b(?:and|but|while|as|who|which|where|whereas|when|whose)\b|"
                          r"(?:고|며|면서|지만|는데|니)(?=\s)", re.I)
# Words that may stand before a person's own verb without being another subject ("she", "her eyes", "still").
_EN_SELF = frozenset({"she", "he", "they", "her", "his", "their", "eyes", "eye", "gaze", "still", "now", "also", "then",
                      "is", "are", "was", "were", "with", "just", "both", "only", "already", "lies", "lying", "sits",
                      "sitting", "stands", "standing", "s"})
# The person themself right before the phrase ("the instant she looks"), or a clause with no subject of its own whose
# object is theirs ("... and fixes her gaze on"): never another subject.
_EN_OWN = re.compile(r"\b(?:she|he|they)\s+(?:(?:\w+ly|still|now|only|also|just|is|are|was|were)\s+)*$|"
                     r"^\s*(?:\w+ly\s+)?[a-z]+(?:s|ing)\s+(?:her|his|their)\s+$", re.I)
_EN_PRONOUN = re.compile(r"\b(?:she|he|her|his)\b", re.I)
_KO_SELF = re.compile(r"그녀|그(?=[가는는의를])")
# A Korean word with a subject particle that names something else ("고양이가", "달빛이"); adverbs in 이 are not one.
_KO_SUBJECT = re.compile(r"([가-힣]{1,8})(?:가|이|께서)(?=\s|$)")
_KO_ADVERB = frozenset({"같", "깊", "높", "많", "길", "넓", "굳", "깨끗", "조용", "가만", "멀", "가까", "천천", "살며시"})
# A determiner right before a single word: it is a noun or a thing's adjective ("an alert", "the glare", "a startled
# cat", "the searching lights"), never what a person does.
_DETERMINER_BEFORE = re.compile(r"\b(?:a|an|the|its|this|that|no|any|some|every)\s+$", re.I)


def _clause_start(sentence: str, start: int) -> int:
    return max([m.end() for m in _CLAUSE_EDGE.finditer(sentence[:start])], default=0)


def _other_subject(prefix: str, names: dict[str, str]) -> bool:
    """The clause before a phrase has its own subject that is no person of the shot ("A cat watches", "the moonlight
    watching", "고양이가 지켜본다", "rain is outside")."""
    if _EN_OWN.search(prefix):
        return False
    bare = re.sub(r"\b(?:on|in|at|by|from|under|beside|near|behind|across|over|into|onto|against|with|of|to|toward|"
                  r"towards|inside|outside)\s+(?:(?:the|a|an|her|his|their|its|this|that)\s+)?[A-Za-z'-]+", " ", prefix,
                  flags=re.I)
    # "나린's eyes": the 's of a name written in Korean is no word of its own
    words = [w for w in re.findall(r"[A-Za-z'’]+", re.sub(r"(?<=[가-힣])['’]s\b", " ", bare)) if w.strip("'’")]
    named = {n.lower() for n in names}
    if any(w.lower() not in _EN_SELF and w.lower() not in named and not w.lower().endswith("ly")
           and w.lower().rstrip("'’s") not in named
           and re.sub(r"['’]s$", "", w.lower()) not in named for w in words):
        return True
    for m in _KO_SUBJECT.finditer(prefix):
        word = m.group(1)
        if word in names or _KO_SELF.match(word) or word in _KO_ADVERB or len(word) < 2 and m.group(0)[-1] == "이":
            continue
        return True
    return False


def _who(sentence: str, start: int, end: int, names: dict[str, str], closed: bool = False) -> Any:
    """The person a state phrase at ``[start, end)`` is said of:

    - a sleep word right after a name ("Mina sleeping", "Mina, asleep") or right before one ("the sleeping Mina",
      "잠든 미나", "자고 있는 미나"): that name, whatever the sentence's subject (one watches the other sleep);
    - else the nearest subject named in its own clause; ``_NOBODY`` when the clause has another subject (a cat, the
      moonlight, the camera);
    - else a pronoun with two or more people named in the sentence: ``_AMBIGUOUS``;
    - else the nearest subject named before it in the sentence, then the first after it; None when no one is named."""
    found = _mentions(sentence, names)
    if closed:
        left = [x for x in found if x[1] <= start and re.fullmatch(r"(?:['’]s)?[\s,]*(?:is\s+|was\s+)?",
                                                                       sentence[x[1]:start])]
        if left:
            return left[-1][2]
        tail = re.match(r"(?:는|은|던)?\s*", sentence[end:])
        right = [x for x in found if x[0] == end + (tail.end() if tail else 0)]
        if right:
            return right[0][2]
    edge = _clause_start(sentence, start)
    mine = [x for x in found if edge <= x[0] and x[1] <= start and _subject_like(sentence, x[0], x[1])]
    if mine:
        return mine[-1][2]
    prefix = sentence[edge:start]
    if _other_subject(prefix, names):
        return _NOBODY
    people = {x[2] for x in found if x[2] is not _NOBODY}
    if len(people) > 1 and (_EN_PRONOUN.search(prefix) or _KO_SELF.search(prefix)):
        return _AMBIGUOUS
    before = [x for x in found if x[1] <= start and _subject_like(sentence, x[0], x[1])]
    if before:
        return before[-1][2]
    after = [x for x in found if x[0] >= end and _subject_like(sentence, x[0], x[1])]
    return after[0][2] if after else None


# --- the moment a person is in -------------------------------------------------------------------------------------------

_CLOSED = re.compile(
    r"\basleep\b|\bsleeping\b(?!\s+(?:bag|pill|pills|mask|quarters|area|car))|\bsleeps\b|\bdoz(?:es|ing)\b|"
    r"\bslumber(?:s|ing)?\b|\b(?:eyes|eyelids)\s+(?:are\s+|still\s+|squeezed\s+|\w+ly\s+)*(?:closed|shut)\b|"
    r"\b(?:with|has|and)\s+(?:(?:her|his|their|both)\s+)?closed\s+eyes\b|\bin\s+(?:a\s+)?(?:deep|sound)\s+sleep\b|"
    r"\bunconscious\b|\bpassed\s+out\b|"
    r"잠든|잠들어\s*있|자고\s*있|잠자는|졸고\s*있|눈을\s*감(?:은|고|았|아\s*있)|눈이\s*감겨|의식을\s*잃|기절한", re.I)
_ALERT = re.compile(
    r"\blook(?:s|ing)?\s+(?:up\s+|down\s+|over\s+|straight\s+|directly\s+|intently\s+|back\s+|around\s+)?"
    r"(?:at|toward|towards|into|around)\b|\bgaz(?:e|es|ing)\s+(?:up\s+|down\s+|out\s+|back\s+)?(?:at|toward|towards|into|on|fixed)\b|"
    r"\bstar(?:e|es|ing)\s+(?:up\s+|down\s+|out\s+|back\s+)?(?:at|into|toward|towards)\b|\bstar(?:es|ing)\b|\bwatch(?:es|ing)\b|\bglanc(?:e|es|ing)\b|"
    r"\beyes\s+(?:(?:are|is|still|remain|stay)\s+)*(?:fixed|locked|darting|searching|scanning|wide|on\s)|\bsearching\b|\bscan(?:s|ning)\s+(?!(?:(?:a|the|her|his)\s+)?(?:code|barcode|card|qr|ticket|badge)\b)\w|"
    r"\balert\b|\bwide[-\s]eyed\b|\bglar(?:e|es|ing)\b|\bpeer(?:s|ing)?\b|\beye\s+contact\b|"
    r"\bread(?:s|ing)\s+(?:the|her|his|a)\b|"
    r"바라(?:보|본|봐)|쳐다(?:보|본|봐)|응시|노려(?:보|본)|살피|살펴|두리번|훑어|지켜(?:보|본)|주시하|경계하|"
    r"시선을\s*(?:고정|보내|던지|돌리)|내려다(?:보|본)|올려다(?:보|본)|들여다(?:보|본)|눈을\s*(?:크게\s*)?뜬\s*채|"
    r"읽(?:는|고|으며)", re.I)
_REACTING = re.compile(
    r"\breact(?:s|ing)?\b|\bflinch(?:es|ing)?\b|\bstartl(?:ed|es|ing)\b|\banswers\b|\bresponds?\b|"
    r"반응|움찔|흠칫|놀라|돌아보|대답", re.I)
# A gaze that is a direction of the head, not something looked at.
_GAZE_NOTHING = re.compile(r"^(?:down|downward|away|none|null|closed|nowhere|inward|forward|ahead|lowered|-)$", re.I)


# --- doors and the like ---------------------------------------------------------------------------------------------------

_DOOR = r"(?:door|doorway|gate|window|drawer|hatch)"
_KO_DOOR = r"(?:문(?![제장자화학서법단구의])|창문|서랍|현관)"
_DOOR_WORD = re.compile(rf"\b{_DOOR}s?\b|{_KO_DOOR}", re.I)
_PERSIST = (
    # (value, pattern): the text says the door must stay as it is through the shot
    ("closed", re.compile(
        rf"\b{_DOOR}\s+(?:\w+\s+){{0,2}}(?:stays?|remains?|is\s+kept|must\s+stay|must\s+remain|kept)\s+"
        r"(?:firmly\s+|tightly\s+|fully\s+)?(?:closed|shut)\b|\bkeeps?\s+(?:the\s+)?(?:\w+\s+)?"
        rf"{_DOOR}\s+(?:firmly\s+|tightly\s+)?(?:closed|shut)\b|"
        rf"\b{_DOOR}\s+(?:does\s+not|doesn't|never|won't|will\s+not)\s+open\b|"
        r"닫힌\s*채(?:로)?\s*(?:유지|둔|있|남)|계속\s*닫혀\s*있|굳게\s*닫힌\s*채|(?:열리지|열지)\s*않", re.I)),
    ("open", re.compile(
        rf"\b{_DOOR}\s+(?:\w+\s+){{0,2}}(?:stays?|remains?|is\s+kept|must\s+stay|must\s+remain|kept)\s+"
        r"(?:slightly\s+|half\s+|wide\s+)?(?:ajar|open|half-open|cracked(?:\s+open)?)\b|\bstays?\s+ajar\b|"
        r"\bremains?\s+ajar\b|(?:살짝\s*|반쯤\s*|조금\s*)?열린\s*채(?:로)?\s*(?:유지|둔|있|남)|계속\s*열려\s*있|"
        rf"\b{_DOOR}\s+(?:does\s+not|doesn't|never|won't|will\s+not)\s+(?:close|shut)\b|(?:닫히지|닫지)\s*않", re.I)),
    ("unmoved", re.compile(
        r"\b(?:neither|nobody|no\s+one|none)\s+(?:of\s+them\s+)?(?:moves?|touch(?:es)?|opens?|closes?|pushes?|pulls?|"
        r"shuts?)\s+(?:it|the\s+\w+)|\b(?:untouched|unmoved)\b|\bnot\s+yet\s+(?:opened|closed|moved|touched)\b|"
        r"아무도\s*(?:\S+\s*){0,2}?(?:건드리지|움직이지|열지|닫지|밀지|당기지)\s*않|"
        r"(?:둘\s*다|누구도|아직)\s*(?:\S+\s*){0,2}?(?:건드리지|움직이지|밀지|당기지|닫지|열지)\s*않|"
        r"그대로\s*(?:둔다|두고|두며|둔\s*채)", re.I)),
    ("blocked", re.compile(
        r"\b(?:keeps|keeping|leaves|leaving)\s+(?:her|his|their)\s+foot\s+(?:in|wedged|jammed|between|against)\b|"
        r"\bfoot\s+(?:stays|remains)\s+(?:in|wedged|jammed|between)\b|"
        r"발을\s*(?:\S+\s*)?(?:끼운|넣은|건|댄)\s*채", re.I)),
)
_STATE_CLOSED = re.compile(
    rf"\b(?:closed|shut)\s+(?:(?!(?:by|near|at|on|beside|behind|the|a|and|or|but|of|to|in|with|from|against|its|her|his)\b)[\w-]+\s+){{0,2}}?{_DOOR}\b|\b{_DOOR}\s+(?:is\s+|was\s+|stands\s+|now\s+|firmly\s+|still\s+)*"
    r"(?:closed|shut)\b|닫힌\s*(?:문|창|서랍|현관)|(?:문|창문|서랍|현관문?)[이은가는]?\s*(?:꼭\s*|굳게\s*|여전히\s*)?닫혀\s*있",
    re.I)
_STATE_BLOCKED = re.compile(
    r"\bfoot\s+(?:is\s+|still\s+)*(?:in|wedged\s+in|jammed\s+in|blocking|blocks|between|against|in\s+the\s+gap)\b|"
    rf"\b(?:blocks|blocking|wedges|wedging|jams|jamming)\s+(?:the\s+)?(?:\w+\s+)?(?:{_DOOR}|gap)\b|"
    rf"\b(?:holds?|holding|props|propping)\s+(?:the\s+)?(?:\w+\s+)?{_DOOR}\s+(?:open|ajar)\b|"
    r"발을?\s*(?:문틈에|문\s*사이에|문에|틈에|문틈으로)\s*(?:\S+\s*)?(?:끼|넣|밀어\s*넣|걸|댄|대고)|"
    r"발(?:이|로)\s*(?:문|문틈)(?:을|에)?\s*(?:\S+\s*)?막|문을\s*(?:\S+\s*)?막(?:고|은|아)", re.I)
_ACT_CLOSE = re.compile(
    rf"\b(?:closes|closing|shuts|shutting|slams|slamming)\s+(?:the\s+|her\s+|his\s+|their\s+)?(?:\w+\s+)?{_DOOR}\b|"
    rf"\b(?:pulls|pushes|swings|kicks)\s+(?:the\s+)?(?:\w+\s+)?{_DOOR}\s+(?:shut|closed)\b|"
    rf"\b{_DOOR}\s+(?:swings|clicks|slams|falls|bangs|thuds|eases)\s+shut\b|\b{_DOOR}\s+closes\b|"
    r"(?:문|창문|서랍|현관문)[을를]?\s*(?:\S+\s*)?(?:닫는|닫으|닫고|닫아|닫았|닫습)|"
    r"(?:문|현관문)[이가]?\s*(?:\S+\s*)?닫(?:힌다|히며|히고|혔)|쾅\s*닫", re.I)
_ACT_OPEN = re.compile(
    rf"\b(?:opens|opening)\s+(?:the\s+|her\s+|his\s+|their\s+)?(?:\w+\s+)?{_DOOR}\b|"
    rf"\b(?:pushes|pulls|flings|throws|swings|kicks|yanks)\s+(?:the\s+)?(?:\w+\s+)?{_DOOR}\s+(?:wide\s+)?open\b|"
    rf"\b{_DOOR}\s+(?:swings|flies|creaks|bursts|slides)\s+open\b|\b{_DOOR}\s+opens\b|"
    r"(?:문|창문|서랍|현관문)[을를]\s*(?:\S+\s*)?(?:연다|열고|열며|열어|열었|엽니)|"
    r"(?:문|현관문)[이가]\s*(?:\S+\s*)?열(?:린다|리며|리고|렸)|벌컥\s*열", re.I)
_ACT_UNBLOCK = re.compile(
    r"\b(?:removes|removing|pulls|pulling|takes|taking|draws|drawing|withdraws|withdrawing|lifts|eases|slides)\s+"
    r"(?:back\s+|away\s+|out\s+)?(?:her|his|their|the)\s+foot\b|\bsteps?\s+back\s+from\s+the\s+(?:door|gap)\b|"
    r"발을\s*(?:\S+\s*)?(?:뺀다|빼고|빼며|뺐|거둔다|거두|뗀다|떼고|떼며|뗐|치운다|치우)", re.I)
_UNBLOCKED = re.compile(
    r"\b(?:has|had|have)\s+(?:already\s+)?(?:removed|pulled|taken|drawn|withdrawn)\s+(?:back\s+|away\s+)?"
    r"(?:her|his|their|the)\s+foot\b|\bfoot\s+(?:is\s+|now\s+|already\s+)*(?:removed|withdrawn|clear|gone)\b|"
    r"\bno\s+longer\s+(?:blocks|blocking|in\s+the\s+(?:door|gap))\b|"
    r"\b(?:after|having)\s+(?:removing|pulling|withdrawing|taken|removed|pulled)\s+(?:back\s+)?(?:her|his|their)\s+foot|"
    r"발을\s*(?:\S+\s*)?(?:뺀|거둔|뗀|치운)\s*(?:채|뒤|후|다음)|이미\s*발을\s*(?:\S+\s*)?(?:뺐|뺀|거뒀|뗐)|"
    r"더\s*이상\s*(?:문을\s*)?막지\s*않", re.I)
_EMBRACE = re.compile(
    r"\b(?:embrac(?:e|es|ing)|hug(?:s|ging)?|in\s+each\s+other['’]s\s+arms|hold(?:s|ing)?\s+each\s+other|"
    r"kiss(?:es|ing)?)\b|포옹|껴안|끌어안|부둥켜|안아\s*(?:준|주|들)|안긴|입을\s*맞", re.I)
# An embrace that needs the door open: in the doorway, across the threshold, through or across the door (never "by the
# door", "near the door", "닫힌 문 앞에서": people on one side of a closed door embrace freely).
_ACROSS_DOOR = re.compile(r"\b(?:in|into|on|at|across)\s+the\s+(?:\w+\s+)?(?:doorway|threshold|doorframe|door\s+frame)\b|"
                          r"\b(?:through|across)\s+the\s+(?:\w+\s+)?(?:door|doorway|gap)\b|문간|문턱|문지방|문\s*(?:사이|틈)|"
                          r"문을\s*사이에\s*(?:두고|둔)|문\s*너머", re.I)
# The opening a door phrase is about: its kind, and the word that tells it from another of its kind ("front", "현관").
_EN_OPENING = re.compile(r"\b(?:([a-z][a-z-]*)\s+)?(door|doorway|gate|window|drawer|hatch)s?\b", re.I)
_KO_OPENING = re.compile(r"(?:([가-힣]{1,6})\s+)?(현관문|현관|대문|창문|서랍|창(?![가고구])|문(?![제장자화학서법단구의간턱지]))")
_KO_KIND = {"현관문": ("door", "현관"), "현관": ("door", "현관"), "대문": ("door", "대문"), "창문": ("window", None),
            "창": ("window", None), "서랍": ("drawer", None), "문": ("door", None)}
_NOT_A_NAME = frozenset({"the", "a", "an", "her", "his", "their", "its", "this", "that", "closed", "shut", "open",
                         "ajar", "half", "slightly", "same", "only", "one", "front's"})
_KO_PARTICLE_END = re.compile(r"(?:이|가|은|는|을|를|도|에|의|와|과|로|서|고|며|면)$")
_THROUGH = re.compile(
    r"\b(?:visible|seen|shown|we\s+see)\s+(?:through|beyond)\s+the\s+(?:\w+\s+)?(?:door|doorway|gap)\b|"
    r"\bthrough\s+the\s+(?:\w+\s+)?(?:door|doorway|gap)\b[^.]*\b(?:see|seen|visible|shows?)\b|"
    r"\bboth\s+sides\s+of\s+the\s+(?:door|doorway)\b|"
    r"\b(?:reach(?:es|ing)?|hands?|touch(?:es|ing)?|grabs?|takes?\s+(?:her|his)\s+hand)\b[^.]*"
    r"\b(?:through|across)\s+the\s+(?:door|doorway|threshold|gap)\b|"
    r"문\s*(?:너머|건너편)(?:로|에|의)?\s*(?:\S+\s*)?(?:보이|보인|비친)|문\s*양쪽|"
    r"문\s*(?:틈|사이)(?:으로|로)\s*(?:\S+\s*)?(?:손|잡|만지|닿)", re.I)
_GLASS = re.compile(r"\bglass\b|\bglazed\b|\bfrosted\b|유리", re.I)

# --- held and placed, inside and outside -------------------------------------------------------------------------------------

_HELD_EN = re.compile(
    r"\b(?:holds|holding|carries|carrying|clutches|clutching|grips|gripping|cradles|cradling|clasps|clasping)\s+(?:up\s+|out\s+|onto\s+)?"
    r"((?i:a|an|the|her|his|their)|(?:[A-Z]\w+|[가-힣]+)['’]s)\s+((?:[a-z-]+\s+){0,2}?)([a-z-]+)\b"
    r"(?=\s*(?:[,.;:]|$|\s+(?:in|to|against|close|tight|tightly|with|and|while|as|up|out|near)\b))")
_HELD_HAND_EN = re.compile(r"\b(?:her|his|their|a|the)\s+([a-z-]+)\s+in\s+(?:her|his|their|one)\s+hands?\b")
_PLACED_EN = re.compile(
    r"\b((?i:a|an|the|her|his|their)|(?:[A-Z]\w+|[가-힣]+)['’]s)\s+((?:[a-z-]+\s+){0,2}?)([a-z-]+)\s+(?:lies|lying|rests|resting|sits|sitting|"
    r"is\s+(?:placed|set|left|lying|resting|sitting)|placed|left|lays)\s+(?:face[-\s]down\s+|face[-\s]up\s+)?"
    r"(?:on|upon|atop|beside|next\s+to|on\s+top\s+of)\b")
_HELD_KO = re.compile(r"([가-힣]{1,8}?)(?:을|를)\s*(?:\S+\s*)?(?:손에\s*)?(?:쥔|쥐고|든\s|들고|잡은|잡고|움켜)")
_PLACED_KO = re.compile(r"([가-힣]{1,8}?)(?:이|가|은|는)\s*(?:[가-힣]+\s*){0,2}?(?:놓여|놓인|올려져|올려진|내려놓인)")
_INSIDE = re.compile(
    r"\b(?:stands?|standing|waits?|waiting|sits?|sitting|is|remains?|stays?|kneels?|kneeling|lies|lying)\s+"
    r"(?:just\s+|still\s+|alone\s+)?(?:inside|indoors)\b|(?:방|집|실내)\s*안(?:쪽)?에\s*(?:\S+\s*)?(?:서\s*있|서서|있|앉|기다리|누워)",
    re.I)
_OUTSIDE = re.compile(
    r"\b(?:stands?|standing|waits?|waiting|sits?|sitting|is|remains?|stays?|kneels?|kneeling|lies|lying)\s+"
    r"(?:just\s+|still\s+|alone\s+)?(?:outside|out\s+in\s+the\s+(?:hall|hallway|corridor)|in\s+the\s+(?:hall|hallway|corridor))"
    r"\b|(?:문\s*)?(?:밖|바깥|복도)(?:쪽)?에\s*(?:\S+\s*)?(?:서\s*있|서서|있|앉|기다리)", re.I)

# --- what a person looks at ----------------------------------------------------------------------------------------------------

_GAZE_EN = re.compile(
    r"\b(?:look(?:s|ing)?|gaz(?:e|es|ing)|star(?:e|es|ing)|glanc(?:e|es|ing)|peer(?:s|ing)?)\s+(?:down\s+|up\s+|over\s+|"
    r"straight\s+|directly\s+|intently\s+|back\s+|fixedly\s+)?(?:at|toward|towards|into)\s+(?:the\s+|her\s+|his\s+|"
    r"their\s+|a\s+|an\s+)?((?:[\w'-]+\s+){0,2}?[\w'-]+)(?=\s*(?:[,.;:)]|$|\s+(?:and|while|as|with|in|on|from|across|"
    r"through|then|before|but|which|that|above|by|near|beside)\b))|"
    r"\beyes\s+(?:fixed\s+|locked\s+)?on\s+(?:the\s+|her\s+|his\s+|their\s+)?((?:[\w'-]+\s+){0,2}?[\w'-]+)"
    r"(?=\s*(?:[,.;:)]|$|\s+(?:and|while|as|with|in|on|then)\b))", re.I)
_GAZE_KO = re.compile(r"([가-힣A-Za-z]{1,8}?)(?:을|를)\s*(?:\S+\s*)?(?:바라|쳐다|응시|내려다|올려다|들여다|노려|주시)|"
                      r"([가-힣]{1,8}?)\s*쪽을\s*(?:\S+\s*)?(?:바라|보|본|쳐다)")
# Generic things a person looks at, in English and Korean, so a Korean Direction and an English storyboard compare.
# Words for things only: never a story's own names.
_CONCEPTS = {
    "door": ("door", "doorway", "문", "현관", "현관문", "대문", "방문", "출입문"),
    "window": ("window", "창", "창문", "창밖"),
    "clock": ("clock", "watch", "시계", "벽시계", "알람시계", "자명종", "손목시계"),
    "phone": ("phone", "smartphone", "cellphone", "mobile", "휴대폰", "핸드폰", "스마트폰", "폰", "전화기", "휴대전화"),
    "floor": ("floor", "ground", "바닥", "땅", "발밑"),
    "ceiling": ("ceiling", "천장", "천정"),
    "mirror": ("mirror", "거울"),
    "table": ("table", "탁자", "테이블", "식탁"),
    "desk": ("desk", "책상"),
    "bed": ("bed", "침대"),
    "screen": ("screen", "monitor", "화면", "모니터"),
    "tv": ("tv", "television", "티비", "텔레비전", "TV"),
    "book": ("book", "책"),
    "letter": ("letter", "note", "편지", "쪽지"),
    "photo": ("photo", "photograph", "picture", "사진"),
    "sky": ("sky", "하늘"),
    "wall": ("wall", "벽"),
    "hands": ("hand", "hands", "손"),
    "camera": ("camera", "lens", "카메라", "렌즈"),
}
_CONCEPT_OF = {w.lower(): c for c, words in _CONCEPTS.items() for w in words}

# --- the approved swing ------------------------------------------------------------------------------------------------------

_SWING_EN = (
    ("inward", re.compile(
        r"\b(?:opens?|opening|swings?|swung|swinging|pushes?\s+open|pulls?\s+open)\s+(?:\w+\s+){0,2}?"
        r"(?:inward|inwards|in\s+toward\s+the\s+room|into\s+the\s+room)\b|\binward[-\s](?:opening|swinging)\b|"
        r"\binward\s+swing\b|\bswings?\s+in\b(?!\s*(?:to|the|a|an|across|on|over|with|and|its|her|his|their)\b)",
        re.I)),
    ("outward", re.compile(
        r"\b(?:opens?|opening|swings?|swung|swinging|pushes?\s+open|pulls?\s+open)\s+(?:\w+\s+){0,2}?"
        r"(?:outward|outwards|out\s+of\s+the\s+room)\b|\boutward[-\s](?:opening|swinging)\b|\boutward\s+swing\b|"
        r"\bswings?\s+out\b(?!\s*(?:of\s+(?:view|frame|sight)))", re.I)),
)
# an opening verb, never a noun that starts the same ("열쇠" key, "열기" heat)
_OPEN_VERB_KO = r"(?:\S+\s*)?(?:열(?:리|린|려|고|며|어|었|게|면|자|립)|연다|연\s|엽니|젖혀|밀려\s*열)"
_SWING_KO = (
    ("inward", re.compile(rf"(?:안쪽|안|실내\s*쪽|방\s*안(?:쪽)?)\s*(?:으로|쪽으로)\s*{_OPEN_VERB_KO}|안여닫이|안열림|"
                          r"안으로\s*열리는")),
    ("outward", re.compile(rf"(?:바깥쪽|바깥|밖|밖쪽|복도\s*쪽)\s*(?:으로|쪽으로)\s*{_OPEN_VERB_KO}|밖여닫이|밖열림|"
                           r"밖으로\s*열리는")),
)
_PUSH_PULL = re.compile(
    r"\b(?:push(?:es|ing)?|pull(?:s|ing)?)\s+(?:the\s+)?(?:\w+\s+)?door\b|\bpush(?:es)?\s+(?:it\s+)?open\b|"
    r"\bpull(?:s)?\s+(?:it\s+)?open\b|밀어\s*(?:서\s*)?(?:연|열)|당겨\s*(?:서\s*)?(?:연|열)|잡아당겨", re.I)
_HINGE = re.compile(r"\bhinged?\s+(?:on\s+the\s+)?(left|right)\b|\bhinges?\s+(?:are\s+|is\s+)?on\s+the\s+(left|right)\b|"
                    r"경첩(?:이|은)?\s*(왼|오른)쪽", re.I)
_SWING_WORDS = {"inward": ("opens inward, into the room", "안쪽(방 안)으로 열림"),
                "outward": ("opens outward, out of the room", "바깥쪽(방 밖)으로 열림"),
                "sliding": ("slides", "미닫이")}


# --- the contract -------------------------------------------------------------------------------------------------------------


def _entry(source: str, path: str, text: Any, role: str, entity: Any = None) -> dict[str, Any] | None:
    if not isinstance(text, str) or not text.strip():
        return None
    return {"source": source, "path": path, "text": text.strip(), "role": role, "entity": entity}


def _lexicon(nuance: Any) -> str | None:
    try:
        from app.prompts.rc3_performance_lexicon import LEXICON
    except Exception:  # noqa: BLE001 - no lexicon: the nuance's own words only
        return None
    entry = LEXICON.get(str(nuance or ""))
    return entry.cues if entry else None


def contract(shot: dict[str, Any] | None, frame: dict[str, Any] | None, inputs: dict[str, Any] | None,
             names: dict[str, str] | None = None, things: dict[str, str] | None = None) -> dict[str, Any]:
    """The shot's words by kind (``entries``: each ``{source, path, text, role, entity}``) and the walked facts. ``inputs``
    is ``read_inputs``' (performances, walk); ``names`` maps a person's name to their entity ID; ``things`` a staged
    prop's ID to its description (how a gaze at it is worded)."""
    shot = shot if isinstance(shot, dict) else {}
    frame = frame if isinstance(frame, dict) else {}
    inputs = inputs if isinstance(inputs, dict) else {}
    by_entity: dict[str, str] = {}
    for n, e in (names or {}).items():
        by_entity.setdefault(e, n)  # STAGING's own name first (``_names`` lists it first)
    entries = [_entry("direction", f"direction.{f}", shot.get(f), FRAME) for f in ("entry_state", "composition", "focus")]
    entries += [_entry("storyboard", f"storyboard.{f}", frame.get(f), FRAME)
                for f in ("start_state", "visual_instruction")]
    entries += [_entry("direction", "direction.purpose", shot.get("purpose"), PROGRESSION)]
    entries += [_entry("direction", f"direction.acting[{k}]", a.get("instruction"), PROGRESSION,
                       a.get("actor_ref") if isinstance(a.get("actor_ref"), str) else None)
                for k, a in enumerate(shot.get("acting") or []) if isinstance(a, dict)]
    entries += [_entry("direction", "direction.exit_state", shot.get("exit_state"), END)]
    for k, p in enumerate(inputs.get("performances") or []):
        if not isinstance(p, dict) or not p.get("entity_id"):
            continue
        entity = p["entity_id"]
        start = p.get("start_nuance") or p.get("nuance")
        cues = _lexicon(start) or (str(start).replace("_", " ").replace(".", " ") if start else None)
        gaze = p.get("gaze")
        if isinstance(gaze, str) and gaze.strip() and not _GAZE_NOTHING.match(gaze.strip()):
            looked = by_entity.get(gaze) or (things or {}).get(gaze) or gaze.replace("_", " ")
            cues = f"{cues + '; ' if cues else ''}looking at {looked}"
        staged = _entry("staging", f"staging.performances[{k}]", cues, FRAME, entity)
        if staged and isinstance(gaze, str) and gaze.strip():
            staged["gaze"] = gaze.strip()
        entries.append(staged)
    walk = inputs.get("walk") if isinstance(inputs.get("walk"), dict) else None
    for k, sentence in enumerate((walk or {}).get("during_shot_after_start_frame") or []):
        entries.append(_entry("walk", f"walk.during_shot_after_start_frame[{k}]", sentence, PROGRESSION))
    return {"entries": [e for e in entries if e], "walk": walk}


def _hits(entries: list[dict[str, Any]], pattern: re.Pattern[str], names: dict[str, str], *,
          roles: tuple[str, ...] = (FRAME,), progression_too: bool = False, negated_too: bool = False,
          closed: bool = False, nouns: bool = False) -> list[dict[str, Any]]:
    """Every match of ``pattern`` in the entries of ``roles``: ``{origin, said, who}`` (``origin``: the compared entry).
    A sentence telling a change over time is left out of the frame's words (``progression_too`` keeps it); a negated match never counts. ``closed``: a
    sleep word (whose it is reads the name beside it, ``_who``); ``nouns``: a one-word match right after a determiner is
    a noun or a thing's adjective ("an alert", "the glare") and does not count."""
    out = []
    for e in entries:
        if e["role"] not in roles:
            continue
        for sentence in _sentences(e["text"]):
            if not progression_too and e["role"] == FRAME and _progression(sentence):
                continue
            for m in pattern.finditer(sentence):
                if not negated_too and _negated(sentence, m.start()):
                    continue
                said = m.group(0).strip()
                if nouns and " " not in said and _DETERMINER_BEFORE.search(sentence[:m.start()]):
                    continue
                who = e.get("entity") if e.get("entity") is not None else _who(
                    sentence, m.start(), m.end(), names, closed)
                out.append({"origin": e, "said": said, "who": who, "sentence": sentence, "match": m})
    return out


# --- findings -----------------------------------------------------------------------------------------------------------------


def _quote(text: str, limit: int = 110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _excerpt(hit: dict[str, Any] | None, limit: int = 110) -> str:
    """The sentence a hit is in, or, when it is long, the words around the hit (so the conflicting words are shown)."""
    if not hit:
        return ""
    sentence, match = hit.get("sentence"), hit.get("match")
    if not sentence or match is None or len(sentence) <= limit:
        return _quote(sentence or hit.get("said", ""), limit)
    start = max(0, match.start() - (limit - (match.end() - match.start())) // 2)
    end = min(len(sentence), start + limit)
    start = max(0, end - limit)
    return f"{'…' if start else ''}{' '.join(sentence[start:end].split())}{'…' if end < len(sentence) else ''}"


def _finding(code: str, shot_id: str, kind: str, a: dict[str, Any], b: dict[str, Any] | None, why_en: str,
             why_ko: str, step: str | None = None, **extra: Any) -> dict[str, Any]:
    """One finding naming the two instructions that conflict (``b`` None: one instruction against an approved fact in
    ``extra['fact']``), who wrote each, and the step that corrects it (the later stage's, unless ``step``)."""
    sa, sb = STAGES[a["origin"]["source"]], STAGES[(b or a)["origin"]["source"]]
    order = ("step3", "step4", "step5")
    owner = step or max(sa[2], sb[2] if b else sa[2], key=order.index)
    said_a, said_b = _excerpt(a), _excerpt(b)
    one = f"{sa[0]} says '{said_a}' ({a['origin']['path']})"
    one_ko = f"{sa[1]}: '{said_a}'"
    if b is not None:
        two = f"{sb[0]} says '{said_b}' ({b['origin']['path']})"
        two_ko = f"{sb[1]}: '{said_b}'"
    else:
        two, two_ko = extra.get("fact_en", ""), extra.get("fact_ko", "")
    hold = LEVELS[code] == "hold"
    tail = (" Nothing is drawn or charged until one of them is corrected." if hold else "")
    tail_ko = (" 둘 중 하나를 고치기 전에는 그리지 않고 비용도 들지 않습니다." if hold else "")
    conflict = [{"stage": a["origin"]["source"], "path": a["origin"]["path"], "said": a["said"],
                 "sentence": a.get("sentence") or a["said"]}]
    if b is not None:
        conflict.append({"stage": b["origin"]["source"], "path": b["origin"]["path"], "said": b["said"],
                         "sentence": b.get("sentence") or b["said"]})
    extra = {k: v for k, v in extra.items() if k not in ("fact_en", "fact_ko")}
    return {"code": code, "level": LEVELS[code], "step": owner, "subject": f"{shot_id}:{kind}",
            "message": f"{shot_id}: {one}, but {two}. {why_en}{tail}",
            "messageKo": f"{shot_id}: {one_ko} / {two_ko}. {why_ko}{tail_ko}",
            "conflict": conflict, **extra}


def _single(people: list[Any]) -> Any:
    return people[0] if len(people) == 1 else None


def moment_findings(entries: list[dict[str, Any]], shot_id: str, names: dict[str, str], people: list[Any],
                    waking: bool = False) -> list[dict[str, Any]]:
    """Rule 1: one person asked for two moments in the frame's words (asleep or eyes closed, and looking, searching,
    alert or reacting). Whose state a phrase is follows the names; with one person in frame, an unnamed phrase is
    theirs. Unclear whose, or a waking shot's staging gaze (the gaze of the whole shot): a note."""
    closed = [h for h in _hits(entries, _CLOSED, names, closed=True) if h["who"] is not _NOBODY]
    awake = [h for h in _hits(entries, _ALERT, names, nouns=True) + _hits(entries, _REACTING, names, nouns=True)
             if h["who"] is not _NOBODY]
    if not closed or not awake:
        return []
    only = _single(people)

    def person(h: dict[str, Any]) -> Any:
        """Whose a phrase is: its named person; an unnamed one is the only person in frame's; an ambiguous pronoun
        is nobody's for sure (never a hold)."""
        if h["who"] is _AMBIGUOUS:
            return None
        return h["who"] if h["who"] is not None else only

    for c in closed:
        for a in awake:
            pc, pa = person(c), person(a)
            if c["origin"] is a["origin"] and c["sentence"] == a["sentence"] and c["match"].start() == a["match"].start():
                continue
            if pc is not None and pc == pa:
                staged_gaze = a["origin"]["source"] == "staging" and "looking at" in a["said"].lower()
                code = MOMENT_UNCLEAR if waking and staged_gaze else MOMENT_CONFLICT
                return [_finding(
                    code, shot_id, "moment", c, a,
                    "These are two different moments: a keyframe is one instant, and the same person cannot be asleep "
                    "(eyes closed) and looking or reacting in it. Say which moment the frame is." +
                    (" The gaze comes from the staging of the whole shot, and the shot wakes them: check that the "
                     "frame is the moment before." if code == MOMENT_UNCLEAR else ""),
                    "한 키프레임은 한 순간입니다. 같은 인물이 잠들어(눈 감고) 있으면서 동시에 무언가를 보거나 반응할 수 "
                    "없습니다. 프레임이 어느 순간인지 하나로 정해 주세요.",
                    person=pc)]
    if any(person(c) is None for c in closed) or any(person(a) is None for a in awake):
        c, a = closed[0], awake[0]
        return [_finding(MOMENT_UNCLEAR, shot_id, "moment", c, a,
                         "One instruction keeps someone asleep and another has someone looking or reacting; whose each "
                         "is cannot be told from the words. Name the person in each.",
                         "누군가는 잠들어 있고 누군가는 보거나 반응합니다. 각각 누구인지 문장에 이름을 써 주세요.")]
    return []


def _door_claims(entries: list[dict[str, Any]], names: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for value, pattern in _PERSIST:
        out[f"persist:{value}"] = _hits(entries, pattern, names, negated_too=True)
    out["closed"] = _hits(entries, _STATE_CLOSED, names)
    out["blocked"] = _hits(entries, _STATE_BLOCKED, names)
    out["unblocked"] = _hits(entries, _UNBLOCKED, names, negated_too=True)
    acting = (FRAME, PROGRESSION, END)
    out["act:close"] = [h for h in _hits(entries, _ACT_CLOSE, names, roles=acting, progression_too=True)]
    out["act:open"] = [h for h in _hits(entries, _ACT_OPEN, names, roles=acting, progression_too=True)]
    out["act:unblock"] = [h for h in _hits(entries, _ACT_UNBLOCK, names, roles=acting, progression_too=True)]
    out["embrace"] = [h for h in _hits(entries, _EMBRACE, names, roles=acting, progression_too=True)
                      if _ACROSS_DOOR.search(h["sentence"])]
    out["through"] = _hits(entries, _THROUGH, names, roles=acting, progression_too=True)
    return out


def _opening_in(text: str) -> list[tuple[int, str, str | None]]:
    """``[(position, kind, name)]`` for each opening noun in ``text``: a door, gate, window, drawer or hatch, with the
    word before it that names which ("front door", "현관문", "공방 문"), or None."""
    out: list[tuple[int, str, str | None]] = []
    for m in _EN_OPENING.finditer(text):
        kind = "door" if m.group(2).lower() in ("door", "doorway") else m.group(2).lower()
        word = (m.group(1) or "").lower()
        out.append((m.start(2), kind, word if word and word not in _NOT_A_NAME else None))
    for m in _KO_OPENING.finditer(text):
        kind, name = _KO_KIND[m.group(2)]
        word = m.group(1)
        if name is None and word and not _KO_PARTICLE_END.search(word) and kind == "door":
            name = word
        out.append((m.start(2), kind, name))
    return sorted(out)


def _opening(hit: dict[str, Any], persist: bool = False) -> tuple[str, str | None] | None:
    """The opening a door claim or action is about: the one its own words name; for a claim that names none ("neither
    moves it", "그대로 둔다", "열지 않는다"), the nearest one before it in its sentence (then after it), unless the claim
    names an object that is no opening ("nobody touches the food", "입을 열지 않는다", "unmoved by his plea": None)."""
    own = _opening_in(hit["said"])
    if own:
        return own[0][1], own[0][2]
    if not persist:
        return None
    if re.search(r"\b(?:the|his|her|their|a)\s+[a-z]+|\bby\b", hit["said"], re.I) or re.search(
            r"[가-힣]+(?:을|를)\s", hit["said"]):
        return None
    sentence, at = hit["sentence"], hit["match"].start()
    before = [x for x in _opening_in(sentence[:at])]
    if before:
        return before[-1][1], before[-1][2]
    # Korean puts the object before the verb, English after "it": a following noun only for English
    after = [x for x in _opening_in(sentence[hit["match"].end():]) if not re.search(r"[가-힣]", sentence)]
    return (after[0][1], after[0][2]) if after else None


def _same_opening(a: tuple[str, str | None] | None, b: tuple[str, str | None] | None) -> bool:
    """Two phrases are about the same opening: the same kind, and no two different names ("front" and "bedroom")."""
    if a is None or b is None or a[0] != b[0]:
        return False
    return a[1] is None or b[1] is None or a[1] == b[1]


def physical_findings(entries: list[dict[str, Any]], shot_id: str, names: dict[str, str], people: list[Any],
                      props: list[str] | None = None) -> list[dict[str, Any]]:
    """Rule 2: two instructions of one shot that cannot both be drawn (a closed door with people embracing, touching or
    seen through it; a door that must stay as it is while the shot moves it; one object held and lying; one person
    inside and outside)."""
    out: list[dict[str, Any]] = []
    claims = _door_claims(entries, names)
    opens = claims["act:open"]
    glass = any(_GLASS.search(e["text"]) for e in entries)
    closed_req = claims["persist:closed"] + ([] if opens else claims["closed"])
    across = claims["embrace"] + ([] if glass else claims["through"])
    if closed_req and across:
        out.append(_finding(
            PHYSICAL_CONFLICT, shot_id, "door_closed_but_across", closed_req[0], across[0],
            "A closed door is between them: people cannot embrace, touch or be seen through it in the same frame. Open "
            "the door in the shot, or move the embrace to a shot where it is open.",
            "닫힌 문을 사이에 두고 포옹하거나, 손을 맞대거나, 문 너머가 보일 수 없습니다. 문을 여는 동작을 넣거나 "
            "포옹을 문이 열린 샷으로 옮겨 주세요."))
    # A door that must stay as it is, and an action of the same shot that moves it.
    moves = {"closed": opens, "open": claims["act:close"],
             "unmoved": opens + claims["act:close"] + claims["act:unblock"], "blocked": claims["act:unblock"]}
    for value, acts in moves.items():
        keep = [(h, _opening(h, persist=True)) for h in claims[f"persist:{value}"]]
        keep = [(h, o) for h, o in keep if o is not None]  # a claim about no opening (a mouth, a plea, food)
        moved = [(a, ("door", None) if a in claims["act:unblock"] else _opening(a))
                 for a in acts if not _negated(a["sentence"], a["match"].start())]
        pairs = [(k, a) for k, ko in keep for a, ao in moved
                 if _same_opening(ko, ao) and not (k["origin"] is a["origin"] and k["sentence"] == a["sentence"])]
        if pairs:
            k, a = pairs[0]
            out.append(_finding(
                PHYSICAL_CONFLICT, shot_id, f"door_kept_but_moved:{value}", a, k,
                "One instruction keeps the door as it is for the shot while another, in the same shot, moves it. If the "
                "frame is after the action, the door has already moved; if it is before, the action must not be "
                "described as done. Make them agree.",
                "한 지시는 문을 그대로 두라고 하고, 같은 샷의 다른 지시는 문을 움직입니다(닫기·열기·발 빼기). "
                "프레임이 동작 전인지 후인지 정하고 두 문장을 맞춰 주세요.", step=STAGES[k["origin"]["source"]][2]))
            break
    out += _held_and_placed(entries, shot_id, names, props)
    inside = _hits(entries, _INSIDE, names)
    outside = _hits(entries, _OUTSIDE, names)
    only = _single(people)
    for i in inside:
        for o in outside:
            pi = i["who"] if i["who"] is not None else only
            po = o["who"] if o["who"] is not None else only
            if pi is not None and pi not in (_NOBODY, _AMBIGUOUS) and pi == po:
                out.append(_finding(PHYSICAL_CONFLICT, shot_id, "inside_and_outside", i, o,
                                    "The same person cannot be inside and outside in one frame.",
                                    "같은 인물이 한 프레임에서 안과 밖에 동시에 있을 수 없습니다.", person=pi))
                return out
    return out


def _noun_key(word: str) -> str:
    word = re.sub(r"['’]s?$", "", word.lower()).strip("-")
    single = word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word
    return _CONCEPT_OF.get(word) or _CONCEPT_OF.get(single, single)


# "her other phone", "a second cup", "다른 컵", "여분의 열쇠": a thing of the same kind, never the one held
_ANOTHER = re.compile(r"\b(?:other|another|second|spare|extra|third)\b|다른|여분|두\s*번째|또\s*하나", re.I)


def _another(hit: dict[str, Any]) -> bool:
    """The words just before the object say it is another one of its kind."""
    m = hit["match"]
    if m.lastindex and m.lastindex >= 3 and m.group(2) and _ANOTHER.search(m.group(2)):
        return True  # English: "her other phone", the words between the owner and the noun
    return bool(re.match(r"[가-힣]", m.group(0))) and bool(_ANOTHER.search(hit["sentence"][max(0, m.start() - 8):m.start()]))


def _ko_owner(hit: dict[str, Any]) -> str:
    """The Korean owner word just before the object ("준의 휴대폰": "준의"), or ""."""
    m = re.search(r"([가-힣]{1,8})의\s*$", hit["sentence"][:hit["match"].start()])
    return m.group(0).strip() if m else ""


def _owner(det: str, hit: dict[str, Any], names: dict[str, str]) -> Any:
    """Whose the object is: the person a possessive names ("Joon's", "준의"), else the one holding or naming it."""
    word = re.sub(r"(?:['’]s|의)$", "", det.strip())
    by_name = {n.lower(): e for n, e in names.items()}
    if word.lower() in by_name:
        return by_name[word.lower()]
    who = hit.get("who")
    return who if isinstance(who, str) else None


def _held_and_placed(entries: list[dict[str, Any]], shot_id: str, names: dict[str, str],
                     props: list[str] | None) -> list[dict[str, Any]]:
    held = [(h, _noun_key(h["match"].group(3)), h["match"].group(1)) for h in _hits(entries, _HELD_EN, names)]
    held += [(h, _noun_key(h["match"].group(1)), "") for h in _hits(entries, _HELD_HAND_EN, names)]
    held += [(h, _noun_key(h["match"].group(1)), _ko_owner(h)) for h in _hits(entries, _HELD_KO, names)]
    placed = [(h, _noun_key(h["match"].group(3)), h["match"].group(1)) for h in _hits(entries, _PLACED_EN, names)]
    placed += [(h, _noun_key(h["match"].group(1)), _ko_owner(h)) for h in _hits(entries, _PLACED_KO, names)]
    held = [x for x in held if not _another(x[0])]
    placed = [x for x in placed if not _another(x[0])]
    for h, noun, det_h in held:
        for p, other, det_p in placed:
            if noun != other or len(noun) < 2:
                continue
            owners = {d.lower() for d in (det_h, det_p) if d and d.lower() not in ("a", "an", "the")}
            if len(owners) > 1:
                continue  # her phone and his phone: two things
            if det_p and det_p.lower() not in ("a", "an", "the", "her", "his", "their"):
                a_owner, b_owner = _owner(det_h, h, names), _owner(det_p, p, names)
                if a_owner is not None and b_owner is not None and a_owner != b_owner:
                    continue  # Mina holds her phone; Joon's phone lies on the table
            same_kind = [d for d in props or [] if noun in {_noun_key(w) for w in re.findall(r"[A-Za-z가-힣-]+", d)}]
            if len(same_kind) > 1 or "a" in (det_h.lower(), det_p.lower()) or "an" in (det_h.lower(), det_p.lower()):
                return [_finding(STATE_UNCLEAR, shot_id, f"held_and_placed:{noun}", h, p,
                                 "One instruction has a thing held and another has one of that kind lying somewhere; "
                                 "if they are one thing, it cannot be both.",
                                 "한 지시는 물건을 손에 들고, 다른 지시는 같은 종류의 물건을 어딘가에 놓습니다. 같은 "
                                 "물건이라면 둘 다일 수 없습니다.")]
            return [_finding(PHYSICAL_CONFLICT, shot_id, f"held_and_placed:{noun}", h, p,
                             "The same object cannot be held and lying somewhere in one frame.",
                             "같은 물건이 한 프레임에서 손에 들려 있으면서 어딘가에 놓여 있을 수 없습니다.")]
    return []


def _door_class(position: Any) -> str | None:
    text = str(position or "").lower()
    if text.startswith("closed") or text == "shut":
        return "closed"
    if "ajar" in text or text.startswith("open"):
        return "open"
    return None


def stale_findings(direction_doc: dict[str, Any] | None, shot_id: str, entries: list[dict[str, Any]],
                   frame: dict[str, Any] | None, walk: dict[str, Any] | None, names: dict[str, str],
                   people: list[Any]) -> list[dict[str, Any]]:
    """Rule 3: the start the storyboard (or the Direction) writes is already out of date: against the walked start (the
    door's state by CD-109's own reader, never re-read here; a foot in a door nobody blocks), or against the Direction's
    own start (the foot already out, the gaze already elsewhere). The Direction's acting alone ends a state during the
    shot: a note."""
    out: list[dict[str, Any]] = []
    out += _walk_door_states(direction_doc, shot_id, frame, walk)
    claims = _door_claims(entries, names)
    doors = [d for d in ((walk or {}).get("start_frame") or {}).get("doors") or [] if isinstance(d, dict)]
    holders = [d for d in doors if d.get("blocked_by") or d.get("held_by")]
    blocked = [h for h in claims["blocked"] + claims["persist:blocked"]]
    if walk is not None and doors and not holders and blocked:
        b = blocked[0]
        out.append(_finding(
            STALE_STATE, shot_id, "foot_in_door", b, None,
            "The shot starts with nobody blocking the door, so the foot is drawn where nothing is. Remove it from the "
            "start, or change the staging so someone blocks the door.",
            "이 샷은 아무도 문을 막지 않은 상태로 시작합니다. 시작 상태에서 발로 막는 표현을 빼거나 배치를 고쳐 주세요.",
            fact_en=f"{STAGES['walk'][0]} has no one blocking any door",
            fact_ko=f"{STAGES['walk'][1]}: 문을 막는 사람이 없음"))
    # The Direction's start says the block is over; the storyboard still blocks.
    gone = [h for h in claims["unblocked"] if h["origin"]["source"] == "direction" and h["origin"]["role"] == FRAME]
    still = [h for h in blocked if h["origin"]["source"] == "storyboard"]
    if gone and still:
        out.append(_finding(STALE_STATE, shot_id, "foot_removed", gone[0], still[0],
                            "The Direction's frame is after the foot is taken out of the door; the storyboard still "
                            "shows it in. Correct the storyboard.",
                            "연출의 프레임은 발을 뺀 뒤인데 스토리보드는 아직 발로 문을 막고 있습니다. 스토리보드를 "
                            "고쳐 주세요."))
    elif still and not gone and not (claims["persist:blocked"] or claims["persist:unmoved"]):  # rule 2 says it
        acted = [h for h in claims["act:unblock"] if h["origin"]["source"] == "direction"]
        if acted:
            out.append(_finding(STATE_UNCLEAR, shot_id, "foot_removed", acted[0], still[0],
                                "The Direction's acting takes the foot out during this shot; the storyboard's start "
                                "still has it in. Right for a first frame; wrong if the keyframe is meant to show the "
                                "end of the action.",
                                "연출의 연기 지시는 이 샷 동안 발을 뺍니다. 시작 프레임이라면 맞고, 동작이 끝난 순간을 "
                                "그리려는 것이라면 스토리보드를 고쳐야 합니다."))
    out += _gaze_findings(entries, shot_id, names, people)
    return out


def _walk_door_states(direction_doc: dict[str, Any] | None, shot_id: str, frame: dict[str, Any] | None,
                      walk: dict[str, Any] | None) -> list[dict[str, Any]]:
    """CD-109's door-state errors (``STEP45_*_DOOR_STATE``: the text's open or closed against the walked start), as
    holds of the gate. Its reader is used as it is; the walk is never redone."""
    if not isinstance(walk, dict) or not direction_doc:
        return []
    from app.core import rc3_step45_consistency as consistency

    facts = [walk]
    try:
        found = consistency.before_storyboard(direction_doc, facts)
        if frame:
            found += consistency.after_storyboard({"frames": [frame]}, direction_doc, facts)
    except Exception:  # noqa: BLE001 - CD-109's reader failed: nothing is claimed from it
        return []
    stage = {consistency.DIRECTION_DOOR_STATE: "direction", consistency.STORYBOARD_DOOR_STATE: "storyboard"}
    out = []
    for f in found:
        if f.get("code") not in stage or f.get("shot_id") != shot_id:
            continue
        fields = f.get("fields") or []
        said = next((x for x in fields if x.get("source") != "shot_facts"), {})
        fact = next((x for x in fields if x.get("source") == "shot_facts"), {})
        entry = {"source": stage[f["code"]], "path": f"{stage[f['code']]}.{str(said.get('path')).rsplit('.', 1)[-1]}"}
        out.append(_finding(
            STALE_STATE, shot_id, f"door_state:{stage[f['code']]}", {"origin": entry, "said": said.get("value", "")},
            None, f"{f.get('explanation', '')} (CD-109 {f['code']})",
            "문 상태(열림/닫힘)가 검증된 샷 시작 상태와 다릅니다. 문장을 시작 상태에 맞춰 고쳐 주세요.",
            fact_en=f"{STAGES['walk'][0]} has it {str(fact.get('value', '')).split(' (')[0]}",
            fact_ko=f"{STAGES['walk'][1]}: {str(fact.get('value', '')).split(' (')[0]}", cd109=f["code"]))
    return out


def _targets(entries: list[dict[str, Any]], names: dict[str, str], people: list[Any],
             roles: tuple[str, ...] = (FRAME,)) -> list[tuple[dict[str, Any], Any, str]]:
    """``[(hit, person, target key)]``: what each person looks at in the entries' frame words. A target that is a
    person's name is that person; a known thing is its concept (so Korean and English compare); else its own word."""
    out = []
    only = _single(people)
    by_name = {n.lower(): e for n, e in names.items()}
    for pattern in (_GAZE_EN, _GAZE_KO):
        for h in _hits(entries, pattern, names, roles=roles):
            m = h["match"]
            phrase = next((g for g in m.groups() if g), "") or ""
            head = phrase.split()[-1] if phrase.split() else ""
            head = re.sub(r"['’]s$", "", head)
            who = h["who"] if h["who"] is not None else only
            if who is None or who is _NOBODY or who is _AMBIGUOUS:
                continue
            key = ("person:" + str(by_name[phrase.lower()]) if phrase.lower() in by_name else
                   "person:" + str(by_name[head.lower()]) if head.lower() in by_name else _noun_key(head))
            if key.startswith("person:") and key == f"person:{who}":
                continue
            out.append((h, who, key))
    for e in entries:
        gaze = e.get("gaze")
        if e["source"] == "staging" and isinstance(gaze, str) and e["role"] in roles and not _GAZE_NOTHING.match(gaze):
            words = gaze.replace("_", " ").split()
            if not words:  # "_", "  ": staging names no target
                continue
            key = f"person:{gaze}" if gaze in names.values() else _noun_key(words[-1])
            out.append(({"origin": e, "said": f"looking at {gaze}", "who": e.get("entity")}, e.get("entity"), key))
    return out


def _comparable(a: str, b: str) -> bool:
    """Two target keys can be told apart: people, known things, or words in the same script."""
    if a.startswith("person:") or b.startswith("person:") or a in _CONCEPTS or b in _CONCEPTS:
        return (a.startswith("person:") or a in _CONCEPTS) and (b.startswith("person:") or b in _CONCEPTS)
    return a.isascii() == b.isascii()


def _gaze_findings(entries: list[dict[str, Any]], shot_id: str, names: dict[str, str],
                   people: list[Any]) -> list[dict[str, Any]]:
    frame = _targets(entries, names, people)
    board = [t for t in frame if t[0]["origin"]["source"] == "storyboard"]
    upstream = [t for t in frame if t[0]["origin"]["source"] == "direction"]
    staged = [t for t in frame if t[0]["origin"]["source"] == "staging"]
    acted = [t for t in _targets(entries, names, people, roles=(PROGRESSION,)) if t[0]["origin"]["source"] == "direction"]
    out = []
    for h, who, key in board:
        mine = {k for _h, w, k in board if w == who}
        if len(mine) > 1:
            continue  # the storyboard itself gives two targets: not a stale start
        for source, level_code, why_en, why_ko in (
                (upstream, STALE_STATE,
                 "The Direction's frame has this person's eyes on something else: the storyboard still describes the "
                 "earlier look. Correct the storyboard.",
                 "연출의 프레임에서는 시선이 이미 다른 곳에 있는데 스토리보드는 이전 시선을 그대로 씁니다. 스토리보드를 "
                 "고쳐 주세요."),
                (staged, STATE_UNCLEAR,
                 "The staging's gaze (for the whole shot) and the storyboard's start disagree on what this person "
                 "looks at; both are sent to the image model.",
                 "배치의 시선(샷 전체)과 스토리보드의 시작 시선이 다릅니다. 둘 다 이미지 모델에 전달됩니다."),
                (acted, STATE_UNCLEAR,
                 "The Direction's acting turns this person's eyes to something else during the shot. Right for a "
                 "first frame; wrong if the keyframe is meant to show the end of that action.",
                 "연출의 연기 지시가 샷 동안 시선을 다른 곳으로 옮깁니다. 시작 프레임이라면 맞고, 동작이 끝난 순간을 "
                 "그리려는 것이라면 스토리보드를 고쳐야 합니다.")):
            theirs = [(hh, kk) for hh, ww, kk in source if ww == who]
            if not theirs or len({kk for _hh, kk in theirs}) > 1:
                continue
            other, other_key = theirs[0]
            if other_key == key or not _comparable(other_key, key):
                continue
            out.append(_finding(level_code, shot_id, f"gaze:{who}", other, h, why_en, why_ko, person=who))
            break
    return out


# --- the approved door swing --------------------------------------------------------------------------------------------------


def approved_doors(rooms: dict[str, dict[str, Any]] | None, keys: list[str]) -> list[dict[str, Any]]:
    """``[{room, label, swing, hinge}]`` for each door of the approved place records ``keys`` whose swing (or hinge
    side) is approved: the room record's own ``opens`` / ``hinge`` (K-4, said from inside the room) and the place
    pack's ``swingInto`` (``here``: into this room). Two sources for one room that disagree: neither is used (which
    is right is the owner's to say at Step 3, never guessed here)."""
    out = []
    for key in keys:
        read = (rooms or {}).get(key) or {}
        k4 = []
        for wall in (read.get("walls") or {}).values():
            for o in (wall or {}).get("objects") or []:
                if not isinstance(o, dict) or (o.get("kind") or {}).get("value") != "door":
                    continue
                k4.append({"room": key, "label": (o.get("name") or {}).get("value"),
                           "swing": (o.get("opens") or {}).get("value"), "hinge": (o.get("hinge") or {}).get("value")})
        pack = []
        for o in (read.get("pack") or {}).get("openings") or []:
            if isinstance(o, dict) and o.get("kind") == "door" and o.get("swingInto"):
                pack.append({"room": key, "label": o.get("label"),
                             "swing": "inward" if o["swingInto"] == "here" else "outward", "hinge": None})
        k4_swings = {d["swing"] for d in k4 if d["swing"]}
        pack_swings = {d["swing"] for d in pack}
        if k4_swings and pack_swings and k4_swings != pack_swings:
            continue
        out += k4 + pack  # one door in both says the same swing (checked above); K-4 alone has the hinge side
    return [d for d in out if d.get("swing") or d.get("hinge")]


def _label_words(label: Any) -> set[str]:
    words = label.values() if isinstance(label, dict) else [label]
    return {w.lower() for x in words if isinstance(x, str) for w in re.findall(r"[A-Za-z]{3,}|[가-힣]{1,}", x)} - {
        "the", "door", "문"}


def _doors_meant(doors: list[dict[str, Any]], sentence: str) -> list[dict[str, Any]]:
    named = [d for d in doors if _label_words(d.get("label")) & _label_words(sentence)]
    return named or doors


def swing_findings(entries: list[dict[str, Any]], shot_id: str, doors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rule 4: a door made to swing the other way than the approved place says (a hold), and push / pull or a hinge
    side that depends on where the person stands (a note). Only a door the sentence names, or the place's only swing."""
    out: list[dict[str, Any]] = []
    if not doors:
        return out
    every = (FRAME, PROGRESSION, END)
    seen: set[str] = set()
    for value, pattern in (*_SWING_EN, *_SWING_KO):
        for h in _hits(entries, pattern, {}, roles=every, progression_too=True):
            if not _DOOR_WORD.search(h["sentence"]):
                continue
            meant = [d for d in _doors_meant(doors, h["sentence"]) if d.get("swing")]
            swings = {d["swing"] for d in meant}
            if len(swings) != 1 or value in swings or h["origin"]["path"] in seen:
                continue
            approved = swings.pop()
            seen.add(h["origin"]["path"])
            door = meant[0]
            label = door.get("label")
            label = (label.get("en") or label.get("ko")) if isinstance(label, dict) else label
            named = f"the {label}" if label else "the door"
            out.append(_finding(
                DOOR_SWING_CONFLICT, shot_id, f"door_swing:{door['room']}", h, None,
                "How a door swings is an approved fact: the text is corrected, never the fact. The keyframe would "
                "otherwise draw the door the wrong way.",
                "문이 열리는 방향은 승인된 사실입니다. 사실이 아니라 문장을 고쳐야 합니다.",
                step=STAGES[h["origin"]["source"]][2],
                fact_en=f"{STAGES['place'][0]} says {named} {_SWING_WORDS[approved][0]}",
                fact_ko=f"{STAGES['place'][1]}: {_SWING_WORDS[approved][1]}", approved=approved, said=value))
    swings = {d["swing"] for d in doors if d.get("swing")}
    if len(swings) == 1 and not out:
        for h in _hits(entries, _PUSH_PULL, {}, roles=every, progression_too=True):
            approved = next(iter(swings))
            out.append(_finding(
                DOOR_SWING_UNCLEAR, shot_id, "door_push_pull", h, None,
                "Whether a door is pushed or pulled open depends on which side the person stands; check it agrees with "
                "the approved swing from where they are.",
                "문을 미는지 당기는지는 인물이 선 쪽에 따라 다릅니다. 승인된 열림 방향과 맞는지 확인해 주세요.",
                fact_en=f"{STAGES['place'][0]} says the door {_SWING_WORDS[approved][0]}",
                fact_ko=f"{STAGES['place'][1]}: {_SWING_WORDS[approved][1]}"))
            break
    hinges = {d["hinge"] for d in doors if d.get("hinge")}
    if len(hinges) == 1:
        approved = next(iter(hinges))
        for h in _hits(entries, _HINGE, {}, roles=every, progression_too=True):
            said = next(g for g in h["match"].groups() if g)
            side = {"왼": "left", "오른": "right"}.get(said, said.lower())
            if side != approved:
                out.append(_finding(
                    DOOR_SWING_UNCLEAR, shot_id, "door_hinge", h, None,
                    "The approved hinge side is said from inside the room; from the other side it reads the other "
                    "way. Check which side the text means.",
                    "승인된 경첩 방향은 방 안에서 본 것입니다. 반대쪽에서 보면 반대로 읽히니 확인해 주세요.",
                    fact_en=f"{STAGES['place'][0]} hinges it on the {approved}, as seen from inside the room",
                    fact_ko=f"{STAGES['place'][1]}: 방 안에서 볼 때 {'왼' if approved == 'left' else '오른'}쪽 경첩"))
                break
    return out


# --- the reads, and the gate's entry points ---------------------------------------------------------------------------------


def read_inputs(direction_doc: dict[str, Any] | None, shot_id: str, keyframe_fixes: bool = True) -> dict[str, Any]:
    """What the contract reads beyond the Direction and 05's frame: STAGING's performances and names for the shot, and
    the walked facts (``rc3_handoff_carry.shot_facts``: start_frame, during the shot, doors at its end). Each read that
    fails leaves its part empty (``unread`` lists it); it never raises."""
    from app.core import rc3_handoff_carry as carry_core
    from app.core import rc3_scene_graph as sg

    out: dict[str, Any] = {"performances": [], "names": {}, "walk": None, "unread": []}
    try:
        graph = sg._current_graph_with(direction_doc, shot_id)
        staged = next((s for s in sg._scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), {}) if graph else {}
        out["performances"] = [p for p in staged.get("performances") or [] if isinstance(p, dict)]
    except Exception:  # noqa: BLE001 - no staging read: the texts still decide
        out["unread"].append("performances")
    try:
        out["names"] = dict(sg.names_for_shot(direction_doc, shot_id) or {})
    except Exception:  # noqa: BLE001
        out["unread"].append("names")
    try:
        walked = carry_core.shot_facts(direction_doc, [shot_id], keyframe_fixes=keyframe_fixes)
        out["walk"] = walked[0] if walked else None
    except Exception:  # noqa: BLE001 - no walk: the walk-based checks do not run
        out["unread"].append("walk")
    return out


def _names(inputs: dict[str, Any] | None, spec: dict[str, Any] | None, package: dict[str, Any] | None) -> dict[str, str]:
    """``{name: entity}`` for each person of the shot: STAGING's names, the shot spec's, and the approved Step 3 record's
    Korean names."""
    from app.core import rc4_fact_gate as gate

    out: dict[str, str] = {}
    for entity, name in ((inputs or {}).get("names") or {}).items():
        if isinstance(name, str) and name.strip():
            out[name.strip()] = entity
    entries = (package or {}).get("entries") or {}
    for c in (spec or {}).get("visibleCast") or []:
        if isinstance(c, dict) and c.get("entityId"):
            if c.get("name"):
                out.setdefault(str(c["name"]).strip(), c["entityId"])
            key = (gate._lookup(package, c["entityId"]) or {}).get("recordKey")
            for name in gate._ko_names((entries.get(key) or {}).get("display")):
                out.setdefault(name, c["entityId"])
    for name, entity in list(out.items()):
        # "Elena" for "Elena Cross"; never "The", "Old" or "Convenience" for "Old Woman" or "Convenience Store Clerk"
        first = None if " " not in name else english_text.first_name(name) if name.isascii() else name.split()[0]
        if first and len(first) > 1:
            out.setdefault(first, entity)
    out.pop("", None)
    return out


def _people(spec: dict[str, Any] | None, inputs: dict[str, Any] | None) -> list[Any]:
    cast = [c["entityId"] for c in (spec or {}).get("visibleCast") or [] if isinstance(c, dict) and c.get("entityId")]
    if cast:
        return cast
    return list(dict.fromkeys(p["entity_id"] for p in (inputs or {}).get("performances") or [] if p.get("entity_id")))


def _waking(shot: dict[str, Any], frame: dict[str, Any] | None) -> bool:
    from app.core import rc4_direction_facts as dfacts

    return any(c["id"] == "waking" for c in dfacts.performed(shot, frame))


def shot_findings(direction_doc: dict[str, Any] | None, shot_id: str, *, frame: dict[str, Any] | None,
                  inputs: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None = None,
                  spec: dict[str, Any] | None = None, package: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every shot-contract finding of one shot (rules 1 to 4), for ``rc4_fact_gate.check_shot``. Never raises: words
    the check cannot read are one note (``SC_CHECK_FAILED``), never a crash of the gate or the frame job."""
    try:
        return _shot_findings(direction_doc, shot_id, frame=frame, inputs=inputs, rooms=rooms, spec=spec,
                              package=package)
    except Exception as exc:  # noqa: BLE001 - the contract is advice on top of the gate's own checks
        return [check_failed(shot_id, exc)]


def check_failed(shot_id: str, exc: BaseException) -> dict[str, Any]:
    """The note left when the shot contract itself fails on a shot's words: the gate's own checks still stand."""
    return {"code": CHECK_FAILED, "level": LEVELS[CHECK_FAILED], "step": "step5", "subject": f"{shot_id}:contract",
            "message": f"{shot_id}: the check that compares this shot's instructions with each other could not read "
                       "them, so it was skipped for this shot. The other checks still ran.",
            "messageKo": f"{shot_id}: 이 샷의 지시문끼리 비교하는 검사가 내용을 읽지 못해 이 샷은 건너뛰었습니다. 다른 "
                         "검사는 그대로 실행되었습니다.",
            "conflict": [], "error": type(exc).__name__}


def _shot_findings(direction_doc: dict[str, Any] | None, shot_id: str, *, frame: dict[str, Any] | None,
                   inputs: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None = None,
                   spec: dict[str, Any] | None = None, package: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    from app.core import rc4_fact_gate as gate

    doc = direction_doc if isinstance(direction_doc, dict) else {}
    shot = gate._shot(doc, shot_id)
    names = _names(inputs, spec, package)
    people = _people(spec, inputs)
    things = {p["entityId"]: str(p["description"]) for p in (spec or {}).get("props") or []
              if isinstance(p, dict) and p.get("entityId") and p.get("description")}
    built = contract(shot, frame, inputs, names, things)
    entries = built["entries"]
    props = [str(p.get("description") or "") for p in (spec or {}).get("props") or [] if isinstance(p, dict)]
    out = moment_findings(entries, shot_id, names, people, waking=_waking(shot, frame))
    out += physical_findings(entries, shot_id, names, people, props)
    out += stale_findings(doc, shot_id, entries, frame, built["walk"], names, people)
    keys = list(dict.fromkeys(k for a in gate._place_ids(doc, shot_id, frame) for k in gate.bound_rooms(rooms, a)))
    out += swing_findings(entries, shot_id, approved_doors(rooms, keys))
    return _unique(out)


def _unique(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out = []
    for f in findings:
        if (f["code"], f["subject"]) not in seen:
            seen.add((f["code"], f["subject"]))
            out.append(f)
    return out


def prompt_findings(prompt: str | None, shot_id: str, *, direction_doc: dict[str, Any] | None,
                    frame: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None, names: dict[str, str],
                    people: list[Any], references: list[dict[str, Any]] | None = None,
                    needs_sheet: list[str] | None = None,
                    already: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The worker's last pass over the exact request about to be sent: two moments for one named person, a door swung
    against the approved place, and a person the frame shows (``needs_sheet``: entity IDs) with no picture in
    ``references``. A finding the gate already made (same code and subject, ``already``) is not said twice."""
    from app.core import rc4_fact_gate as gate

    out: list[dict[str, Any]] = []
    if isinstance(prompt, str) and prompt.strip():
        # A line about the whole shot ("over the shot", "Intent:") is progression; the rest is the frame.
        lines = []
        for k, line in enumerate(prompt.splitlines()):
            role = PROGRESSION if re.search(r"over the shot|Intent:|\bexit\b|ends? (?:with|on)", line, re.I) else FRAME
            entry = _entry("prompt", f"prompt.line[{k + 1}]", line, role)
            if entry:
                lines.append(entry)
        out += [f for f in moment_findings(lines, shot_id, names, []) if f["code"] == MOMENT_CONFLICT]
        doc = direction_doc if isinstance(direction_doc, dict) else {}
        keys = list(dict.fromkeys(k for a in gate._place_ids(doc, shot_id, frame) for k in gate.bound_rooms(rooms, a)))
        out += swing_findings(lines, shot_id, approved_doors(rooms, keys))
    sent = {str(r.get("assetId")) for r in references or [] if isinstance(r, dict) and r.get("imageRef")}
    for entity in needs_sheet or []:
        if f"CHAR:{entity}" not in sent:
            name = next((n for n, e in names.items() if e == entity), entity)
            out.append({"code": REFERENCE_NOT_SENT, "level": LEVELS[REFERENCE_NOT_SENT], "step": "step5",
                        "subject": f"{shot_id}:reference:{entity}",
                        "message": f"{shot_id}: {name} is in the frame and approved, but the request about to be sent "
                                   "carries no picture of them, so the image model would invent their look. Nothing "
                                   "was drawn or charged; draw the keyframe again (if it repeats, fewer pictures must "
                                   "share the request).",
                        "messageKo": f"{shot_id}: {name}이(가) 프레임에 있고 승인되었지만, 보낼 요청에 그 인물의 그림이 "
                                     "없습니다. 그리지 않았고 비용도 들지 않았습니다.",
                        "conflict": [], "person": entity})
    done = {(f.get("code"), f.get("subject")) for f in already or [] if isinstance(f, dict)}
    return [f for f in _unique(out) if (f["code"], f["subject"]) not in done]


def last_pass(prompt: str | None, shot_id: str, *, direction_doc: dict[str, Any] | None, frame: dict[str, Any] | None,
              rooms: dict[str, dict[str, Any]] | None, spec: dict[str, Any] | None, package: dict[str, Any] | None,
              references: list[dict[str, Any]] | None, approvals: dict[str, Any] | None,
              no_picture: set[str] | frozenset[str] = frozenset(),
              already: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The keyframe worker's call just before the image request is sent: ``prompt_findings`` with the shot's names and
    the people who must have a picture (in the spec's frame, with an approval the gate recorded, and not a face the
    source hides, ``no_picture``, which CD-109 sends no image on purpose). Without a spec nobody is required. Never
    raises: a failure is one ``SC_CHECK_FAILED`` note (the gate's own checks already ran)."""
    try:
        from app.core import rc3_scene_graph as sg

        try:
            staged = {"names": dict(sg.names_for_shot(direction_doc, shot_id) or {})}
        except Exception:  # noqa: BLE001
            staged = {}
        names = _names(staged, spec, package)
        cast = [c["entityId"] for c in (spec or {}).get("visibleCast") or [] if isinstance(c, dict) and c.get("entityId")]
        needs = [e for e in cast if f"CHAR:{e}" in (approvals or {}) and e not in no_picture]
        return prompt_findings(prompt, shot_id, direction_doc=direction_doc, frame=frame, rooms=rooms, names=names,
                               people=cast, references=references, needs_sheet=needs, already=already)
    except Exception as exc:  # noqa: BLE001 - the last pass is defence in depth
        failed = check_failed(shot_id, exc)
        done = {(f.get("code"), f.get("subject")) for f in already or [] if isinstance(f, dict)}
        return [] if (failed["code"], failed["subject"]) in done else [failed]
