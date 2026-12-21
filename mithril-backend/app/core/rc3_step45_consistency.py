"""CD-109 (Step 4/5 consistency, 2026-12-09): the deterministic Step 4 gate of the storyboard job.

Three model calls each decide a shot: Direction 03 (prose: ``entry_state``, ``composition`` ...), STAGING 03s (the
structured scene graph, walked by the state engine into ``shot_facts``) and the storyboard 05 (English
``start_state`` and ``visual_instruction``, appended to the keyframe prompt). STAGING is the physical source: the
keyframe's FRAMING and STAGING blocks are built from it. This module finds where the prose of the other two
contradicts it, before money is spent on what would be drawn wrong.

- ``before_storyboard(direction_doc, facts)``: Direction against STAGING and its shot facts, before the paid 05 call:
  the door's state at the shot's start, the door's material against the place record, and an embrace the entry state
  assumes while the start frame has the people apart.
- ``after_storyboard(storyboard, direction_doc, facts)``: 05's prose against STAGING: the shot size and the camera
  angle against ``camera``, the door's state in ``start_state`` against the facts' start, the door's material against
  the place record.

Each finding is ``{code, level, shot_id, fields: [{source, path, value}], versions, explanation}``; ``level`` is
``error`` (a contradiction that would be drawn: the job does not go on) or ``warning`` (recorded, never blocking).
Findings come in the direction's shot order, then by code. Pure: no I/O, no settings, no model call. Every reading is
conservative: a phrase that cannot be tied to the one door, a negated phrase and a mention STAGING agrees with never
make a finding.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.prompts.rc3 import contracts

SCHEMA = "rc4.step45_consistency.v1"
ERROR, WARNING = "error", "warning"

# --- codes (every one is also a ``checkErrors`` code when its level is error) --------------------------------------
# before 05: Direction vs STAGING / shot facts
DIRECTION_DOOR_STATE = "STEP45_DIRECTION_DOOR_STATE"  # error: entry_state says closed where the start is open/ajar, or the reverse
# warning (demo of 2026-12-19): the words have the door open and the shot itself opens it (the approved script's own
# event). The start stays STAGING's: 05 is told to draw the facts' start and is checked against it. The reverse, a door
# written closed that the shot only then closes, stays an error.
DIRECTION_DOOR_STATE_LATER = "STEP45_DIRECTION_DOOR_STATE_LATER"
DIRECTION_DOOR_OPENING = "STEP45_DIRECTION_DOOR_OPENING"  # warning: "wide open" against ajar, or "ajar" against open
DIRECTION_DOOR_MATERIAL = "STEP45_DIRECTION_DOOR_MATERIAL"  # warning: Direction's door material is not the record's
DIRECTION_EMBRACE_APART = "STEP45_DIRECTION_EMBRACE_APART"  # warning: entry_state assumes an embrace; the start has them apart
# after 05: storyboard prose vs STAGING / shot facts
STORYBOARD_SHOT_SIZE = "STEP45_STORYBOARD_SHOT_SIZE"  # error: two or more size classes from STAGING's camera.size
STORYBOARD_SHOT_SIZE_NEAR = "STEP45_STORYBOARD_SHOT_SIZE_NEAR"  # warning: exactly one size class away
STORYBOARD_CAMERA_ANGLE = "STEP45_STORYBOARD_CAMERA_ANGLE"  # error: Dutch where STAGING has none, or low vs high
STORYBOARD_CAMERA_ANGLE_NEAR = "STEP45_STORYBOARD_CAMERA_ANGLE_NEAR"  # warning: one step (eye vs high, high vs top)
STORYBOARD_DOOR_STATE = "STEP45_STORYBOARD_DOOR_STATE"  # error: start_state's door open/closed against the facts' start
STORYBOARD_DOOR_OPENING = "STEP45_STORYBOARD_DOOR_OPENING"  # warning: "wide open" against ajar, or "ajar" against open
STORYBOARD_DOOR_MATERIAL = "STEP45_STORYBOARD_DOOR_MATERIAL"  # warning (fix pass H3): until calibrated on real output

LEVELS = {
    DIRECTION_DOOR_STATE: ERROR, DIRECTION_DOOR_STATE_LATER: WARNING, DIRECTION_DOOR_OPENING: WARNING, DIRECTION_DOOR_MATERIAL: WARNING,
    DIRECTION_EMBRACE_APART: WARNING,
    STORYBOARD_SHOT_SIZE: ERROR, STORYBOARD_SHOT_SIZE_NEAR: WARNING, STORYBOARD_CAMERA_ANGLE: ERROR,
    STORYBOARD_CAMERA_ANGLE_NEAR: WARNING, STORYBOARD_DOOR_STATE: ERROR, STORYBOARD_DOOR_OPENING: WARNING,
    STORYBOARD_DOOR_MATERIAL: WARNING,
}

# The Direction shot fields read as prose (the material check reads them all; the door state and the embrace read
# ``entry_state`` only: it is the shot's start).
DIRECTION_FIELDS = ("entry_state", "composition", "focus", "camera_movement", "exit_state", "purpose")
FRAME_FIELDS = ("start_state", "visual_instruction")  # both reach the keyframe prompt (rc3_storyboard.frame_prompt)

# --- vocabulary --------------------------------------------------------------------------------------------------------
# Shot size classes on one ordered scale: ECU < CU < MCU < MS < MLS (= MFS, "medium full") < FS (= LS, "full shot")
# < WS (= EWS). STAGING's camera.size enum is ECU, CU, MCU, MS, MLS, WS, EWS (rc3_staging.schema.json).
STAGING_SIZE_CLASS = {"ECU": 0, "CU": 1, "MCU": 2, "MS": 3, "MLS": 4, "WS": 6, "EWS": 6}
SIZE_NAMES = {0: "extreme close-up", 1: "close-up", 2: "medium close-up", 3: "medium shot",
              4: "medium long (medium full) shot", 5: "full shot", 6: "wide shot"}
# Prose sizes, longest phrase first at any one position ("medium close-up" before "close-up", "medium full shot"
# before "full shot"). "two-shot", "over-the-shoulder", "insert" and "POV" name no size; "medium two-shot" is a medium
# shot and "medium bust shot" a bust shot (MCU). Abbreviations count only in capitals ("MS", never "Ms").
_SIZE_PHRASES: tuple[tuple[str, int], ...] = (
    (r"extreme[\s-]+close[\s-]?ups?|extreme[\s-]+close[\s-]+shots?|big[\s-]+close[\s-]?ups?|(?-i:\b(?:ECU|XCU|BCU)\b)",
     0),
    (r"medium[\s-]+close[\s-]?ups?|medium[\s-]+close[\s-]+shots?|bust[\s-]+shots?|head[\s-]+and[\s-]+shoulders[\s-]+shots?"
     r"|(?-i:\bMCU\b)", 2),
    (r"extreme[\s-]+(?:wide|long)[\s-]+shots?|establishing[\s-]+shots?|wide[\s-]+shots?|(?-i:\b(?:EWS|WS|ELS)\b)", 6),
    (r"medium[\s-]+(?:full|long|wide)[\s-]+shots?|three[\s-]+quarter[\s-]+shots?|knee[\s-]+shots?|cowboy[\s-]+shots?"
     r"|(?-i:\b(?:MLS|MFS|MWS)\b)", 4),
    (r"full[\s-]+(?:body|length)[\s-]+shots?|full[\s-]+shots?|long[\s-]+shots?|(?-i:\b(?:FS|LS)\b)", 5),
    (r"close[\s-]?ups?|close[\s-]+shots?|(?-i:\bCU\b)", 1),
    (r"medium[\s-]+(?:two[\s-]+)?shots?|mid[\s-]?shots?|waist[\s-]+shots?|(?-i:\bMS\b)", 3),
)
_SIZE = re.compile("|".join(f"(?P<s{i}>\\b(?:{p})\\b)" for i, (p, _) in enumerate(_SIZE_PHRASES)), re.IGNORECASE)

# Camera angles. STAGING's camera.angle enum is eye, low, high, top, pov; it has no Dutch (canted) angle. Vertical
# ladder: top (bird's-eye) +2, high +1, eye 0, low -1, worm's-eye -2. ``pov`` is never compared.
STAGING_ANGLE = {"top": 2, "high": 1, "eye": 0, "low": -1}
ANGLE_NAMES = {2: "bird's-eye (top-down)", 1: "high angle", 0: "eye level", -1: "low angle", -2: "worm's-eye"}
_ANGLE_PHRASES: tuple[tuple[str, int], ...] = (
    (r"bird'?s?[\s-]+eye(?:[\s-]+view)?|top[\s-]+down|overhead[\s-]+(?:shot|view|angle)", 2),
    (r"worm'?s?[\s-]+eye(?:[\s-]+view)?", -2),
    (r"high[\s-]+angle", 1),
    (r"low[\s-]+angle", -1),
    (r"eye[\s-]+level|eye[\s-]+height", 0),
)
_ANGLE = re.compile("|".join(f"(?P<a{i}>\\b(?:{p})\\b)" for i, (p, _) in enumerate(_ANGLE_PHRASES)), re.IGNORECASE)
_DUTCH = re.compile(r"\b(?:dutch(?:[\s-]+(?:angle|tilt))?|canted(?:[\s-]+(?:angle|frame))?|oblique[\s-]+angle)\b",
                    re.IGNORECASE)

# Simple English negation just before a phrase ("not a close-up", "no Dutch angle", "rather than a wide shot").
_NEGATION_BEFORE = re.compile(
    r"(?:\b(?:not|no|never|without|nor|instead\s+of|rather\s+than|no\s+longer|avoid(?:s|ing)?)|n['’]t)\b(?:\s+[\w'-]+){0,2}\s*$",
    re.IGNORECASE)
# Korean negation just after a phrase ("닫히지 않은", "닫혀 있지 않다", "포옹하지 않는다").
_KO_NEGATION_AFTER = re.compile(r"^\S{0,4}\s*(?:있지\s*)?(?:않|아니|못)")

# Door states. Classes: closed; open (plain "open": open or ajar both agree); open_full ("wide open"); ajar
# ("slightly open", "half-open", "cracked open"); not_closed ("not closed"). A facts position is open, ajar or closed.
_EN_STATE = r"(?P<st>opened|open|closed|shut|locked|ajar|cracked(?:\s+open)?)"
_EN_DEGREE = (r"(?P<deg>(?:wide|fully|completely|all\s+the\s+way|half|partially|partly|slightly|barely|just|"
              r"a\s+little|a\s+crack|firmly|tightly|securely)[\s-]+)?")
_EN_DOOR = r"doors?\b(?![\s-]*(?:frames?|handles?|knobs?|jambs?|sills?|mats?|bells?|steps?|hinges?|ways?|locks?)\b)"
# Fix pass H3: a state word counts only when it is tied to the door noun. Attributive: "<state> [up to two name
# words] door" ("the open front door", "a partially opened door"), never across a preposition, an article or a
# pronoun ("eyes locked on the front door", "eyes closed beside the door", "open near the door").
_EN_PRE = re.compile(r"\b(?P<neg>(?:not|never)\s+)?" + _EN_DEGREE + _EN_STATE + r"\s+(?P<mods>(?:[\w'-]+\s+){0,2}?)"
                     + _EN_DOOR, re.IGNORECASE)
# Predicate on the door subject: "door [of the flat] [, which] is/remains [still] <state>": "The front door is
# closed", "the door, which is ajar", "the door left ajar".
_EN_POST = re.compile(
    r"\b" + _EN_DOOR + r"(?P<of>\s+(?:of|to|behind|beside|in)\s+(?:the\s+|a\s+|an\s+)?[\w'-]+(?:\s+[\w'-]+)?)?\s*,?\s*"
    r"(?P<rel>which\s+|that\s+)?(?P<verb>is|are|was|were|isn['’]t|aren['’]t|wasn['’]t|remains?|stays?|stands?|stood|sits?|hangs?|lies|being|left|kept|held"
    r"|propped|swung|(?:has|had)\s+(?:been\s+)?(?:left|kept|propped|swung|stood|stayed|remained)|has(?=\s+(?:closed|shut|opened)\b)|(?:still|now|already)(?=\s))\s+"
    r"(?P<neg>(?:not|never)\s+)?(?:(?:still|now|already|left)\s+)?" + _EN_DEGREE + _EN_STATE + r"\b", re.IGNORECASE)
# "holding/keeps the door ajar", "with the door closed": a held state.
_EN_HELD = re.compile(r"\b(?:hold|holds|holding|held|keeps?|keeping|kept|props?|propping|propped|with)\s+(?:the\s+)?"
                      r"(?P<mods>(?:[\w'-]+\s+){0,2}?)" + _EN_DOOR + r"\s+" + _EN_DEGREE + _EN_STATE + r"\b",
                      re.IGNORECASE)
# Words that never stand between a state word and its door, and the prepositions that make the door an object.
_EN_PREPOSITIONS = frozenset({
    "on", "onto", "at", "to", "toward", "towards", "in", "into", "by", "near", "beside", "behind", "from", "through",
    "past", "of", "with", "under", "over", "against", "across", "around", "beyond", "inside", "outside", "upon",
})
_EN_FUNCTION = _EN_PREPOSITIONS | frozenset({
    "the", "a", "an", "her", "his", "their", "its", "my", "your", "our", "this", "that", "these", "those", "and", "or",
    "but", "is", "are", "was", "were", "as", "while", "so", "then", "now", "she", "he", "they", "it", "we", "i", "you",
    "him", "them", "me", "us", "eyes", "eye", "lips", "mouth", "hand", "hands", "fist", "fists",
})
# Any open or closed word in a sentence: a sentence that has both (a change, "was open, now closed", or another
# thing's state, "the window is open, the door closed") is read as ambiguous.
_EN_ANY_CLOSED = re.compile(r"\b(?:closed|closes|closing|shut|shuts|shutting|locked(?![\s-]+(?:off|on|onto|down)\b)|locks|locking)\b", re.IGNORECASE)
_EN_ANY_OPEN = re.compile(r"\b(?:open|opened|opens|opening|ajar|cracked)\b", re.IGNORECASE)
_KO_ANY_CLOSED = re.compile(r"(?:^|\s)(?:닫[히혀힌혔힘는았고아]|잠[겨긴겼김그근갔])")
_KO_ANY_OPEN = re.compile(r"(?:^|\s)(?:열[려린렸림리었고어]|연다|개방)")
_EN_AJAR_DEGREE = ("half", "partially", "partly", "slightly", "barely", "just", "a little", "a crack")
_EN_FULL_DEGREE = ("wide", "fully", "completely", "all the way")
# A mention naming another kind of door is not the place's door unless the facts' door says so too.
_OTHER_DOOR = frozenset({
    "wardrobe", "closet", "cabinet", "cupboard", "fridge", "refrigerator", "car", "elevator", "lift", "train", "bus",
    "taxi", "oven", "locker", "shower", "bathroom", "toilet", "bedroom", "kitchen", "balcony", "garage", "back",
    "side", "glass", "sliding", "screen", "cell", "store", "shop", "neighbor's", "neighbour's", "next",
})

# Korean door words: an eojeol that is a door noun with an optional particle. The allowed prefixes keep out "질문",
# "주문", "창문" (window), "방문" (also "visit"), and "문고리" / "문지방" / "문틀" (a handle, a sill, a frame).
_KO_DOOR_PREFIXES = ("현관철", "현관", "철제", "강철", "스틸", "금속", "철", "쇠", "나무", "목재", "원목", "유리",
                     "출입", "대", "앞", "뒷", "정", "미닫이", "여닫이", "방화", "")
_KO_PARTICLE = r"(?:에서|으로|까지|이며|이고|조차|[이가을를은는도의에과와로만])?"
_KO_DOOR = re.compile(r"^(?P<pre>" + "|".join(_KO_DOOR_PREFIXES) + r")문(?:짝|틈)?(?P<particle>" + _KO_PARTICLE + r")$")
_KO_CLOSED = re.compile(r"^(?:닫혀|닫힌|닫혔|닫힘|잠겨|잠긴|잠겼|잠김)")
_KO_OPEN = re.compile(r"^(?:열려|열린|열렸|열림|개방)")
_KO_NOT_CLOSED = re.compile(r"^닫히지$")  # + "않" next: not closed
_KO_NOT_OPEN = re.compile(r"^열리지$")  # + "않" next: closed
_KO_MODIFIER = re.compile(r"(?:린|힌|긴|진)$")  # 열린, 닫힌, 잠긴, 열려진: a state that modifies the next noun
_KO_AJAR_DEGREE = ("살짝", "조금", "약간", "반쯤", "빼꼼", "빼꼼히", "빠끔", "빠끔히", "비좁게", "좁게", "가늘게", "틈만")
_KO_FULL_DEGREE = ("활짝", "완전히", "크게", "한껏")
# Fix pass H3: the eojeols that may stand between a state word and its door ("굳게 닫힌 회색 현관 철문"): the
# entrance word, a material, a colour or an adjective; any other noun ("열린 창문 옆 현관문") ends the lookback.
_KO_COLOURS = frozenset({"회색", "회색빛", "잿빛", "흰", "하얀", "흰색", "검은", "검정", "까만", "검정색", "갈색", "밤색",
                         "고동색", "녹색", "초록", "초록색", "파란", "푸른", "붉은", "빨간", "은색", "은빛", "금색",
                         "베이지색", "짙은", "옅은", "어두운", "밝은"})
_KO_ADJECTIVE = re.compile(r"^[가-힣]+(?:한|운|은|던|된|란|른)$")
# The adverbs that may stand between the door subject and its state ("현관문이 완전히 닫혀 있다").
_KO_STATE_ADVERBS = frozenset({"굳게", "꽉", "단단히", "이미", "여전히", "아직", "아직도", "계속", "그대로", "꼭",
                               "살며시", "조용히", "반", "다시"})
_KO_OTHER_DOOR = {"옷장": "wardrobe", "장롱": "wardrobe", "붙박이장": "wardrobe", "냉장고": "fridge",
                  "엘리베이터": "elevator", "승강기": "elevator", "차": "car", "자동차": "car", "화장실": "bathroom",
                  "욕실": "bathroom", "베란다": "balcony", "발코니": "balcony", "창고": "store", "서랍": "drawer",
                  "침실": "bedroom", "부엌": "kitchen", "주방": "kitchen"}

# Door materials, by class. Colour words ("grey", "회색") are not materials: lighting changes them.
_MATERIALS = {
    "wood": ("wood", "wooden", "timber", "oak", "pine", "walnut", "mahogany", "teak", "plywood"),
    "metal": ("metal", "metallic", "steel", "iron", "aluminium", "aluminum"),
    "glass": ("glass", "glazed"),
}
_KO_MATERIALS = {"wood": ("나무", "목재", "원목"), "metal": ("철제", "강철", "스틸", "금속", "철판", "철", "쇠"),
                 "glass": ("유리",)}
_EN_WORD_MATERIAL = {w: m for m, words in _MATERIALS.items() for w in words}
_KO_MATERIAL_EOJEOL = re.compile(r"^(?P<m>" + "|".join(sorted({w for ws in _KO_MATERIALS.values() for w in ws},
                                                                 key=len, reverse=True)) + r")(?:제|로|으로|의)?$")
_KO_MADE = frozenset({"된", "만든", "만들어진"})
# Fix pass H3: colour words. A hyphenated colour compound ("steel-grey", "pine-green") or a material word right before
# a colour ("steel grey door") names a colour, never a material.
_EN_COLOURS = frozenset({
    "grey", "gray", "green", "blue", "red", "black", "white", "brown", "silver", "gold", "golden", "beige", "cream",
    "ivory", "navy", "teal", "yellow", "orange", "pink", "purple", "charcoal", "tan", "bronze", "copper", "coloured",
    "colored", "toned", "tone", "tinted", "hued", "dark", "light", "pale", "blonde", "olive", "slate",
})
# A hyphenated compound that does name the door's material ("steel-clad", "oak-panelled" does not: a panel).
_EN_MATERIAL_SUFFIXES = frozenset({"clad", "plated", "sheathed", "faced", "covered"})
# Words that end the modifiers before "door": "a steel lever handle on the wooden door" never makes the door steel.
_EN_MATERIAL_STOP = frozenset({
    "handle", "handles", "knob", "knobs", "lever", "levers", "frame", "frames", "hinge", "hinges", "lock", "locks",
    "plate", "and", "or", "with", "of", "on", "to", "toward", "towards", "at", "in", "into", "by", "from", "beside",
    "behind", "near", "past", "through", "is", "are", "was", "were", "while", "as",
})

# Embraces: an entry state that has two people in each other's arms at the shot's start. STAGING has no lasting
# embrace (``hug`` is an event during a shot), so a start frame never shows one.
_EN_EMBRACE = re.compile(
    r"\b(?:embrac(?:e|es|ed|ing)|hug(?:s|ged|ging)?|in\s+(?:his|her|their|both|two|each\s+other['’]?s?|[\w-]+['’]s)\s+arms"
    r"|arms\s+(?:wrapped|locked|thrown|folded|clasped)\s+around"
    r"|(?:wrap|throw|put|slip|wind|fling|lock|fold)(?:s|ping|ing|ting)?\s+(?:(?:her|his|their|both|two|an|one)\s+)+?(?:\w+\s+)?arms?\s+"
    r"(?:tight\s+|tightly\s+)?around"
    r"|(?:hold|holds|holding|clutch|clutches|clutching|cling\s+to|clings\s+to|clinging\s+to)\s+each\s+other(?!\s*['’]))\b", re.IGNORECASE)
# "a box in her arms", "with the blanket in his arms": a thing that is carried. A person is named, or said by one of these words.
_EN_CARRIED = re.compile(r"\b(?:a|an|the|some|her|his|their|its|two|several)\s+((?:[\w'’-]+\s+){1,4})$", re.IGNORECASE)
_EN_PERSON_WORD = re.compile(
    r"\b(?:man|woman|boy|girl|child|kid|baby|infant|toddler|son|daughter|brother|sister|mother|father|mom|mum|dad|friend|lover|wife|"
    r"husband|person|figure|body|grand\w+|twin|teen\w*|lady|guy|stranger|nephew|niece|cousin|girlfriend|boyfriend|"
    r"couple|pair|two|fiancée?|hero|heroine|prince\w*|king|queen|sleeps|asleep|sleeping|cries|crying|sobs|sobbing)\b", re.IGNORECASE)
# "hugging her knees", "hugs the wall": a hug of no person.
_EN_HUG_NOT_PERSON = re.compile(
    r"\s+(?:(?:her|his|their|its|one['’]s)\s+(?:own\s+)?(?:knees?|legs?|pillow|cushion|bag|backpack|blanket|arms|chest"
    r"|body|sides?|shoulders|coat|jacket|phone)|herself|himself|themselves|itself|(?:the|a)\s+(?:wall|walls|corner"
    r"|shadows?|edge|railing|curb|kerb|pillow|cushion|bag|blanket|coast|shore|ground))\b", re.IGNORECASE)
# Fix pass L4: Korean embraces that need no object (an embrace whatever is held), and the plain verbs ("안고",
# "껴안아", "감싸 안은") that count only with a person as their object ("민아를 안고", never "가방을 안고").
_KO_EMBRACE = re.compile(r"끌어안|부둥켜\s*안|품에\s*(?:안|파묻|갇)|품\s*안에|포옹|(?<![가-힣])안(?:겨|긴)(?![가-힣])")
_KO_EMBRACE_OBJECT = re.compile(r"껴안|감싸\s*안|(?<![가-힣])안(?:고|아|은|는)(?![가-힣])")
_KO_PERSON_WORDS = ("아이", "아기", "애", "동생", "엄마", "어머니", "아빠", "아버지", "친구", "소년", "소녀", "남자", "여자",
                    "그", "그녀", "언니", "누나", "오빠", "형", "딸", "아들", "할머니", "할아버지", "연인", "사람", "아내",
                    "남편", "서로", "둘", "두 사람")
_KO_BODY = ("어깨", "품", "손", "손목", "얼굴", "눈", "눈동자", "머리", "머리칼", "머리카락", "등", "귓가", "뺨", "입술", "표정",
            "전신", "몸", "팔", "허리", "목", "목소리", "시선", "이마", "볼")
_KO_NAME_BEFORE_BODY = re.compile(r"(?<![가-힣])([가-힣]{2,4})의\s*(?:" + "|".join(sorted(_KO_BODY, key=len, reverse=True))
                                  + r")(?:에서|으로|[을를이가은는에의도로와과])?(?![가-힣])")
_CONTACT_IN_FACTS = re.compile(r"\b(?:hug|hugs|hugging|embrac\w*|in\s+[\w']+\s+arms|arms\s+around)\b", re.IGNORECASE)


# --- small readers ------------------------------------------------------------------------------------------------------


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _versions(direction_doc: dict[str, Any], storyboard: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"directionDigest": direction_doc.get("directionDigest")}
    if direction_doc.get("sceneGraphDigest") is not None:
        out["sceneGraphDigest"] = direction_doc["sceneGraphDigest"]
    if storyboard is not None:
        out["storyboardDigest"] = contracts.digest(storyboard)
    return out


def _finding(code: str, shot_id: str, fields: list[dict[str, str]], versions: dict[str, Any],
             explanation: str) -> dict[str, Any]:
    return {"code": code, "level": LEVELS[code], "shot_id": shot_id, "fields": fields, "versions": dict(versions),
            "explanation": explanation}


def _field(source: str, path: str, value: Any) -> dict[str, str]:
    return {"source": source, "path": path, "value": str(value)}


def _ordered(findings: list[dict[str, Any]], shot_order: list[str]) -> list[dict[str, Any]]:
    rank = {s: i for i, s in enumerate(shot_order)}
    return sorted(findings, key=lambda f: (rank.get(f["shot_id"], len(rank)), f["code"],
                                           [(x["path"], x["value"]) for x in f["fields"]]))


def _negated_before(text: str, start: int) -> bool:
    clause = re.split(r"[.;:!?,]", text[max(0, start - 40):start])[-1]
    return _NEGATION_BEFORE.search(clause) is not None


def _negated_after_ko(text: str, end: int) -> bool:
    return _KO_NEGATION_AFTER.match(text[end:end + 12]) is not None


def _shots(direction_doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in ((direction_doc.get("direction") or {}).get("shots") or []) if isinstance(s, dict)]


def _staging_shot(direction_doc: dict[str, Any], shot_id: str) -> tuple[str, dict[str, Any]] | None:
    """The shot of the current scene graph that holds ``shot_id``, with its path in the direction document."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return None
    # By the scene it is, never by identity: the graph is a copy once it carries the owner's camera stand or the approved
    # places' names, and the camera gate then read no shot at all.
    scene_id = sg._scene(graph).get("scene_id")
    key = next((k for k, entry in (direction_doc.get("sceneGraphs") or {}).items()
                if not (entry or {}).get("error") and sg._scene((entry or {}).get("graph")).get("scene_id") == scene_id
                and any(s.get("shot_id") == shot_id for s in sg._scene(entry["graph"]).get("shots") or [])), None)
    for k, shot in enumerate(sg._scene(graph).get("shots") or []):
        if key is not None and shot.get("shot_id") == shot_id:
            return f"sceneGraphs.{key}.graph.scene.shots[{k}]", shot
    return None


# --- doors --------------------------------------------------------------------------------------------------------------


def _facts_door_class(position: Any) -> str | None:
    word = (_text(position).strip().split() or [""])[0].lower()
    return {"open": "open", "ajar": "ajar", "closed": "closed", "locked": "closed", "shut": "closed"}.get(word)


def _en_class(state: str, degree: str | None, negated: bool) -> str | None:
    state, degree = state.lower(), " ".join((degree or "").lower().replace("-", " ").split())
    if state.startswith("cracked") or state == "ajar":
        cls = "ajar"
    elif state in ("closed", "shut", "locked"):
        cls = "closed"
    elif degree in _EN_AJAR_DEGREE:
        cls = "ajar"
    elif degree in _EN_FULL_DEGREE:
        cls = "open_full"
    else:
        cls = "open"
    if not negated:
        return cls
    if degree:  # "not fully closed", "not wide open": too vague to compare
        return None
    return {"closed": "not_closed", "open": "closed"}.get(cls)


def _door_words(door: dict[str, Any]) -> set[str]:
    return set(re.findall(r"[a-z']+", f"{_text(door.get('door'))} {_text(door.get('looks_like'))}".lower()))


def _which_door(mods: str, doors: list[dict[str, Any]]) -> int | None:
    """The index of the facts door an English mention names, or None. One door: any mention without another kind of
    door's word; two or more: the one whose name's words the mention carries."""
    words = set(re.findall(r"[a-z']+", mods.lower()))
    if len(doors) == 1:
        return None if (words & _OTHER_DOOR) - _door_words(doors[0]) else 0
    named = [i for i, d in enumerate(doors)
             if words and words & (set(re.findall(r"[a-z']+", _text(d.get("door")).lower())) - {"door", "the"})]
    return named[0] if len(named) == 1 else None


def _words_before(text: str, start: int, limit: int = 3, hyphens: bool = False) -> list[str]:
    """Up to ``limit`` words just before ``start`` in the same clause, stopping at a preposition, a conjunction or a
    fitting's name ("handle"): the words that can modify the noun at ``start``. ``hyphens``: a hyphenated compound
    ("steel-grey") is one word."""
    clause = re.split(r"[.;:!?,()]", text[max(0, start - 60):start])[-1]
    out: list[str] = []
    for token in reversed(re.findall(r"[A-Za-z'-]+" if hyphens else r"[A-Za-z']+", clause)[-limit:]):
        if token.lower() in _EN_MATERIAL_STOP:
            break
        out.insert(0, token)
    return out


def _mods_tied(mods: str) -> bool:
    """The words between a state word and its door are name words ("front", "heavy"), never a preposition, an article,
    a pronoun or a body part ("locked on the", "closed beside the", "open near the")."""
    return not any(w.lower() in _EN_FUNCTION or w.lower().endswith("ly") for w in mods.split())


def _door_is_object(text: str, start: int) -> bool:
    """The door noun at ``start`` follows a preposition in its clause ("her eyes on the door are closed")."""
    clause = re.split(r"[.;:!?,()]", text[max(0, start - 60):start])[-1]
    words = [w.lower() for w in re.findall(r"[A-Za-z']+", clause)][-4:]
    return any(w in _EN_PREPOSITIONS for w in words)


def _en_door_states(text: str, doors: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    """``[(door index, class, phrase)]`` of every English door-state statement in ``text``: a state word tied to the
    door noun, attributive ("the closed front door"), predicate on the door subject ("the door is ajar") or held
    ("holding the door ajar", "with the door closed")."""
    out = []
    for pattern in (_EN_PRE, _EN_POST, _EN_HELD):
        for m in pattern.finditer(text):
            groups = m.groupdict()
            negated = bool(groups.get("neg")) or bool(re.search(r"n['’]t$", groups.get("verb") or "")) or (pattern is not _EN_POST and _negated_before(text, m.start()))
            cls = _en_class(groups["st"], groups.get("deg"), negated)
            if cls is None:
                continue
            if pattern is not _EN_POST and not _mods_tied(groups.get("mods") or ""):
                continue  # "open the door", "locked on the front door", "eyes closed beside the door"
            if pattern is _EN_POST:
                if groups.get("of") and groups.get("rel"):
                    continue  # "the door beside the window, which is open": which one is open is not clear
                if not groups.get("rel") and _door_is_object(text, m.start()):
                    continue  # "her eyes on the door are closed": the door is not the subject
                if re.match(r"doors?", m.group(0), re.IGNORECASE).group(0).lower() == "door" \
                        and groups["verb"].lower() in ("are", "were"):
                    continue  # "the door ... are": the verb has another subject
            mods = groups.get("mods") if pattern is not _EN_POST else " ".join(_words_before(text, m.start()))
            index = _which_door(f"{mods} {m.group(0)}", doors)
            if index is not None:
                out.append((index, cls, m.group(0).strip()))
    return out


def _mixed_states(sentence: str) -> bool:
    """The sentence has both an open and a closed word: a change or another thing's state; never read."""
    return bool((_EN_ANY_CLOSED.search(sentence) and _EN_ANY_OPEN.search(sentence))
                or (_KO_ANY_CLOSED.search(sentence) and _KO_ANY_OPEN.search(sentence)))


def _door_states(text: str, doors: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    """Every door-state statement of ``text``, read one sentence at a time; a sentence with both an open and a closed
    word gives none ("The door that was open is now closed": the state is not clear)."""
    out = []
    for sentence in re.split(r"[.;!?\n]+", text):
        if not sentence.strip() or _mixed_states(sentence):
            continue
        out += _en_door_states(sentence, doors) + _ko_door_states(sentence, doors)
    return out


def _eojeols(text: str) -> list[str]:
    return [w.strip("\"'“”‘’()[]") for w in text.split()]


def _ko_door_states(text: str, doors: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    """``[(door index, class, phrase)]`` of every Korean door-state statement in ``text``: a state that modifies the
    door ("활짝 열린 현관문") or that the door is the subject of ("현관문이 완전히 닫혀 있다")."""
    words = _eojeols(text)
    out: list[tuple[int, str, str]] = []

    def state_at(s: int) -> str | None:
        word = words[s].rstrip(",.!?")
        nxt = words[s + 1] if s + 1 < len(words) else ""
        if _KO_NOT_CLOSED.match(word) and nxt.startswith("않"):
            return "not_closed"
        if _KO_NOT_OPEN.match(word) and nxt.startswith("않"):
            return "closed"
        if not (_KO_CLOSED.match(word) or _KO_OPEN.match(word)):
            return None
        if nxt.startswith(("않", "아니", "못")) or (nxt.startswith("있지") and s + 2 < len(words)
                                                    and words[s + 2].startswith("않")):
            return None  # negated with a state form: too vague ("닫혀 있지 않은" is read as not closed below)
        closed = bool(_KO_CLOSED.match(word))
        degree = words[s - 1].rstrip(",") if s > 0 else ""
        if closed:
            return "closed"
        if degree in _KO_AJAR_DEGREE:
            return "ajar"
        return "open_full" if degree in _KO_FULL_DEGREE else "open"

    for i, word in enumerate(words):
        m = _KO_DOOR.match(word.rstrip(",.!?"))
        if not m:
            continue
        if len(doors) != 1:
            continue  # a Korean mention carries no English name to tell two doors apart
        before = words[i - 1].rstrip(",") if i > 0 else ""
        if not m.group("pre") and before in _KO_OTHER_DOOR and _KO_OTHER_DOOR[before] not in _door_words(doors[0]):
            continue
        # a state that modifies the door, directly or across the entrance word, a material, a colour or an adjective,
        # up to three eojeols back ("굳게 닫힌 회색 현관 철문"); any other word ends it ("열린 창문 옆 현관문")
        for s in range(i - 1, max(-1, i - 4), -1):
            cls = state_at(s)
            if cls is not None and _KO_MODIFIER.search(words[s].rstrip(",")):
                out.append((0, cls, " ".join(words[max(0, s - 1):i + 1])))
                break
            between = words[s].rstrip(",")
            if cls is not None or between != words[s] or not (
                    between == "현관" or _ko_material(between) or between in _KO_COLOURS
                    or _KO_ADJECTIVE.match(between)):
                break
        # a state the door is the subject of, with only a degree adverb between ("현관문이 완전히 닫혀 있다")
        if m.group("particle") in ("", "이", "가", "은", "는", "도"):
            for s in range(i + 1, min(len(words), i + 4)):
                if words[s].startswith(("닫혀", "열려")) and s + 2 < len(words) and words[s + 1].startswith("있지") \
                        and words[s + 2].startswith("않"):
                    cls = "not_closed" if words[s].startswith("닫혀") else "closed"
                    out.append((0, cls, " ".join(words[i:s + 3])))
                    break
                cls = state_at(s)
                if cls is not None:
                    out.append((0, cls, " ".join(words[i:s + 1])))
                    break
                adverb = words[s]
                if adverb not in _KO_AJAR_DEGREE and adverb not in _KO_FULL_DEGREE \
                        and adverb not in _KO_STATE_ADVERBS:
                    break
    return out


def _door_conflict(said: str, actual: str) -> str | None:
    """``"state"`` (open against closed), ``"opening"`` (how far open) or None (they agree)."""
    if actual == "closed":
        return "state" if said in ("open", "open_full", "ajar", "not_closed") else None
    if said == "closed":
        return "state"
    if said == "open_full" and actual == "ajar":
        return "opening"
    if said == "ajar" and actual == "open":
        return "opening"
    return None


_DOOR_WORDS = {"open": "open", "open_full": "wide open", "ajar": "ajar (open only a narrow gap)",
               "closed": "closed", "not_closed": "not closed"}


def _opened_in_shot(name: Any, facts_entry: dict[str, Any]) -> bool:
    """Whether the shot itself opens this one door: closed at its start, open or ajar at its end. Two doors of one name,
    or no end recorded (the door did not move), are never read as opened."""
    ends = [d for d in facts_entry.get("doors_at_end_of_shot") or [] if isinstance(d, dict) and d.get("door") == name]
    starts = [d for d in (facts_entry.get("start_frame") or {}).get("doors") or []
              if isinstance(d, dict) and d.get("door") == name]
    if len(ends) != 1 or len(starts) != 1:
        return False
    return (_facts_door_class(starts[0].get("position")) == "closed"
            and _facts_door_class(ends[0].get("position")) in ("open", "ajar"))


def _door_findings(text: str, path: str, source: str, facts_entry: dict[str, Any], facts_path: str, shot_id: str,
                   codes: tuple[str, str], versions: dict[str, Any], who: str,
                   later: str | None = None) -> list[dict[str, Any]]:
    """``later``: the code of words that are only early, a door the shot itself then opens (Direction's entry state;
    never 05's start state, which is the picture itself)."""
    doors = [d for d in (facts_entry.get("start_frame") or {}).get("doors") or [] if isinstance(d, dict)]
    if not doors or not text:
        return []
    statements = _door_states(text, doors)
    out = []
    for index, door in enumerate(doors):
        actual = _facts_door_class(door.get("position"))
        mine = [(cls, phrase) for i, cls, phrase in statements if i == index]
        if actual is None or not mine:
            continue
        said = {cls for cls, _ in mine}
        if "closed" in said and said & {"open", "open_full", "ajar", "not_closed"}:
            continue  # the text says both: ambiguous, never a finding
        conflicts = [(_door_conflict(cls, actual), cls, phrase) for cls, phrase in mine]
        if any(c is None for c, _, _ in conflicts):
            continue  # one of the statements agrees with STAGING: the text is read as agreeing
        kind = "state" if any(c == "state" for c, _, _ in conflicts) else "opening"
        code = codes[0] if kind == "state" else codes[1]
        cls, phrase = next((cls, p) for c, cls, p in conflicts if c == kind)
        early = bool(later) and kind == "state" and _opened_in_shot(door.get("door"), facts_entry)
        if later and early:
            code = later
        held = f", held by {door['held_by']}" if door.get("held_by") else ""
        if door.get("blocked_by"):
            held = f", blocked by {door['blocked_by']}"  # S2-A A2: the facts' key with rc3_step5_request_fixes_enabled
        name = _text(door.get("door")) or "door"
        out.append(_finding(
            code, shot_id,
            [_field(source, path, phrase),
             _field("shot_facts", f"{facts_path}.start_frame.doors[{index}].position", door.get("position"))],
            versions,
            f"{who} says the {name} is {_DOOR_WORDS[cls]} when {shot_id} starts, but STAGING starts the shot with it "
            f"{_text(door.get('position')).split(' (')[0]}{held}. "
            + ("The shot itself opens it, so the words are only early: the keyframe shows STAGING's start."
               if early else
               "STAGING is the physical source the keyframe is drawn from; correct the text or the staging so they "
               "agree.")))
    return out


# --- door materials -----------------------------------------------------------------------------------------------------


def _en_materials(text: str) -> list[tuple[str, str]]:
    """``[(material class, phrase)]`` of every material that modifies a door in English ("WOODEN door", "steel front
    door", "door made of oak"); never a handle's or a frame's."""
    out = []
    for m in re.finditer(r"\b" + _EN_DOOR, text, re.IGNORECASE):
        tokens = _words_before(text, m.start(), hyphens=True)
        for k in range(len(tokens) - 1, -1, -1):
            token = tokens[k].lower().strip("-")
            if token in _OTHER_DOOR:
                break  # "steel elevator door": another door
            parts = token.split("-")
            if len(parts) > 1:
                # "steel-grey", "pine-green": a colour; "steel-clad": the material; "glass-paneled": a panel's
                if parts[-1] in _EN_MATERIAL_SUFFIXES and _EN_WORD_MATERIAL.get(parts[0]):
                    out.append((_EN_WORD_MATERIAL[parts[0]], f"{' '.join(tokens)} {m.group(0)}".strip()))
                continue
            material = _EN_WORD_MATERIAL.get(token)
            if material and not (k + 1 < len(tokens) and tokens[k + 1].lower() in _EN_COLOURS):
                out.append((material, f"{' '.join(tokens)} {m.group(0)}".strip()))  # never "steel grey door"
        tail = re.match(r"\s+(?:is\s+)?made\s+(?:of|from)\s+(?:solid\s+|heavy\s+|light\s+|dark\s+|pale\s+)?([A-Za-z]+)",
                        text[m.end():])
        if tail and _EN_WORD_MATERIAL.get(tail.group(1).lower()):
            out.append((_EN_WORD_MATERIAL[tail.group(1).lower()], f"{m.group(0)}{tail.group(0)}"))
    return out


def _ko_material(word: str) -> str | None:
    m = _KO_MATERIAL_EOJEOL.match(word.rstrip(",.!?"))
    if not m:
        return None
    return next(k for k, ws in _KO_MATERIALS.items() if m.group("m") in ws)


def _ko_materials(text: str) -> list[tuple[str, str]]:
    """``[(material class, phrase)]`` of every material of a door in Korean: the door's own prefix ("철문"), the
    eojeol before it ("금속 현관문", "철제 현관 문", "나무로 된 문") or after its genitive ("현관문의 금속 모서리")."""
    words = _eojeols(text)
    out = []
    for i, word in enumerate(words):
        m = _KO_DOOR.match(word.rstrip(",.!?"))
        if not m:
            continue
        pre = m.group("pre")
        for material, ws in _KO_MATERIALS.items():
            if pre and any(pre == w or pre == f"현관{w}" for w in ws):
                out.append((material, word))
        back = i - 1
        if back >= 0 and words[back] == "현관":
            back -= 1
        if back >= 0 and words[back] in _KO_MADE:
            back -= 1
        if back >= 0 and back < i and _ko_material(words[back]):
            out.append((_ko_material(words[back]), " ".join(words[back:i + 1])))
        if m.group("particle") == "의" and i + 1 < len(words) and _ko_material(words[i + 1]):
            out.append((_ko_material(words[i + 1]), f"{word} {words[i + 1]}"))
    return out


def _materials(text: str) -> list[tuple[str, str]]:
    return _en_materials(text) + _ko_materials(text)


def _record_materials(direction_doc: dict[str, Any], shot: dict[str, Any],
                      facts_entry: dict[str, Any] | None, facts_path: str) -> tuple[set[str], list[dict[str, str]]]:
    """The door materials the shot's place record says (its backgrounds' descriptions in ``assets``), else the facts'
    door description (STAGING's own); with the fields they come from."""
    ids = set(shot.get("asset_ids") or [])
    found: set[str] = set()
    fields: list[dict[str, str]] = []
    for n, asset in enumerate(direction_doc.get("assets") or []):
        if not isinstance(asset, dict) or asset.get("asset_id") not in ids:
            continue
        if asset.get("kind") != "background" and not str(asset.get("asset_id")).startswith("BG:"):
            continue
        for material, phrase in _materials(_text(asset.get("description"))):
            found.add(material)
            fields.append(_field("place_record", f"assets[{n}].description", phrase))
    if found or not facts_entry:
        return found, fields
    for k, door in enumerate((facts_entry.get("start_frame") or {}).get("doors") or []):
        for material, phrase in _materials(_text((door or {}).get("looks_like"))):
            found.add(material)
            fields.append(_field("shot_facts", f"{facts_path}.start_frame.doors[{k}].looks_like", phrase))
    return found, fields


def _material_finding(code: str, shot_id: str, said: list[tuple[str, str, str]], record: set[str],
                      record_fields: list[dict[str, str]], versions: dict[str, Any], who: str) -> dict[str, Any] | None:
    """``said``: ``[(material, path, phrase)]``. A finding only when nothing said is a material the record names."""
    if not said or not record or any(m in record for m, _, _ in said):
        return None
    words = ", ".join(sorted({m for m, _, _ in said}))
    return _finding(
        code, shot_id, [*(_field(_source_of(code), p, phrase) for _, p, phrase in said), *record_fields], versions,
        f"{who} describes the door of {shot_id} as {words}, but the place record makes it "
        f"{', '.join(sorted(record))}. The keyframe draws the place record's door; correct the text.")


def _source_of(code: str) -> str:
    return "direction" if code.startswith("STEP45_DIRECTION") else "storyboard"


# --- the embrace --------------------------------------------------------------------------------------------------------


def _ko_names(direction_doc: dict[str, Any]) -> frozenset[str]:
    """The Korean names Direction's prose gives people: a word before a body part's genitive ("민아의 어깨")."""
    names: set[str] = set()
    for shot in _shots(direction_doc):
        texts = [_text(shot.get(n)) for n in DIRECTION_FIELDS]
        texts += [_text(a.get("instruction")) for a in shot.get("acting") or [] if isinstance(a, dict)]
        for text in texts:
            names.update(m.group(1) for m in _KO_NAME_BEFORE_BODY.finditer(text))
    return frozenset(names)


def _ko_person_object(text: str, start: int, names: frozenset[str]) -> bool:
    """The object of the embrace verb at ``start`` is a person: the nearest object eojeol (``을``/``를``) up to three
    eojeols back is a person word or a name ("민아를 두 팔로 안고"), or "서로" stands there."""
    for word in reversed(text[:start].split()[-3:]):
        word = word.strip("\"'“”‘’(),")
        if word in ("서로", "서로를"):
            return True
        object_ = re.match(r"^([가-힣]+)(?:을|를)$", word)
        if object_:
            stem = object_.group(1)
            return (stem in names or stem in _KO_PERSON_WORDS
                    or stem.endswith(tuple(w for w in _KO_PERSON_WORDS if len(w) > 1))
                    or (stem.endswith("이") and stem[:-1] in names))
    return False


def _embrace(text: str, names: frozenset[str] = frozenset()) -> str | None:
    for m in _EN_EMBRACE.finditer(text):
        if _negated_before(text, m.start()):
            continue
        if re.match(r"hug|.*\baround$", m.group(0), re.IGNORECASE | re.DOTALL) and _EN_HUG_NOT_PERSON.match(text, m.end()):
            continue  # "hugging her knees", "wraps her arms around herself"
        carried = _EN_CARRIED.search(text[:m.start()]) if re.match(r"in\s+(?!each)", m.group(0), re.IGNORECASE) else None
        if carried and not _EN_PERSON_WORD.search(carried.group(1)):
            continue  # "a box in her arms"
        return m.group(0)
    found = [(m, False) for m in _KO_EMBRACE.finditer(text)] + [(m, True) for m in _KO_EMBRACE_OBJECT.finditer(text)]
    for m, needs_person in sorted(found, key=lambda x: x[0].start()):
        if _negated_after_ko(text, m.end()):
            continue
        if needs_person and not _ko_person_object(text, m.start(), names):
            continue  # "가방을 안고", "두 팔을 안은 채": no person is held
        end = text.find(" ", m.end())
        start = text.rfind(" ", 0, m.start())
        return text[start + 1:end if end >= 0 else len(text)]
    return None


def _apart(facts_entry: dict[str, Any]) -> list[tuple[str, dict[str, Any]]] | None:
    """The start frame's people (``[(group, entry)]``) when it has two or more and none in contact; else None."""
    start = facts_entry.get("start_frame") or {}
    people = [(g, p) for g in ("in_frame", "partly_in_frame", "not_in_frame")
              for p in start.get(g) or [] if isinstance(p, dict)]
    if len(people) < 2:
        return None
    names = {_text(p.get("name")).lower() for _, p in people if p.get("name")}
    for _, p in people:
        if _CONTACT_IN_FACTS.search(f"{_text(p.get('where'))} {_text(p.get('facing'))}"):
            return None
        if any(_text(h).lower() in names for h in p.get("holding") or []):
            return None
    return people


# --- entry points -------------------------------------------------------------------------------------------------------


def _facts_by_shot(facts: list[dict[str, Any]] | None) -> dict[str, tuple[int, dict[str, Any]]]:
    return {f.get("shot_id"): (j, f) for j, f in enumerate(facts or []) if isinstance(f, dict)}


def before_storyboard(direction_doc: dict[str, Any] | None, facts: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Direction against STAGING and its shot facts, for each shot the facts hold (a shot STAGING walked)."""
    doc = direction_doc or {}
    by_shot = _facts_by_shot(facts)
    versions = _versions(doc)
    shots = _shots(doc)
    names = _ko_names(doc)
    out: list[dict[str, Any]] = []
    for n, shot in enumerate(shots):
        shot_id = shot.get("shot_id")
        if shot_id not in by_shot:
            continue
        j, entry = by_shot[shot_id]
        facts_path = f"shot_facts[{j}]"
        base = f"direction.shots[{n}]"
        entry_state = _text(shot.get("entry_state"))
        out += _door_findings(entry_state, f"{base}.entry_state", "direction", entry, facts_path, shot_id,
                              (DIRECTION_DOOR_STATE, DIRECTION_DOOR_OPENING), versions, "Direction's entry state",
                              later=DIRECTION_DOOR_STATE_LATER)
        record, record_fields = _record_materials(doc, shot, entry, facts_path)
        said = [(m, f"{base}.{name}", phrase) for name in DIRECTION_FIELDS
                for m, phrase in _materials(_text(shot.get(name)))]
        said += [(m, f"{base}.acting[{k}].instruction", phrase) for k, a in enumerate(shot.get("acting") or [])
                 if isinstance(a, dict) for m, phrase in _materials(_text(a.get("instruction")))]
        found = _material_finding(DIRECTION_DOOR_MATERIAL, shot_id, said, record, record_fields, versions,
                                  "Direction")
        if found:
            out.append(found)
        hug = _embrace(entry_state, names)
        people = _apart(entry) if hug else None
        if hug and people:
            during = [x for x in entry.get("during_shot_after_start_frame") or []
                      if isinstance(x, str) and re.search(r"\bhugs\b", x)]
            fields = [_field("direction", f"{base}.entry_state", hug)]
            counts: dict[str, int] = {}
            for group, person in people:
                k = counts[group] = counts.get(group, -1) + 1
                fields.append(_field("shot_facts", f"{facts_path}.start_frame.{group}[{k}].where",
                                     f"{person.get('name')}: {person.get('where')}"))
            note = f" The embrace happens during the shot ({during[0]})" if during else ""
            out.append(_finding(
                DIRECTION_EMBRACE_APART, shot_id, fields, versions,
                f"Direction's entry state has the people of {shot_id} in an embrace at the start, but STAGING's start "
                f"frame has them apart.{note} The keyframe shows the start frame, so the embrace is not drawn."))
    return _ordered(out, [s.get("shot_id") for s in shots])


def _closest(values: list[tuple[int, str]], target: int) -> tuple[int, str]:
    return min(values, key=lambda v: (abs(v[0] - target), v[0]))


# Fix pass M4: a size or an angle phrase counts only when it names the camera: it holds "shot", "angle", "view" or
# "framing" ("medium shot", "low-angle"), one of them follows it ("close-up shot", "eye-level view"), or it heads its
# sentence or clause with only these words before it ("Close-up of Mina ...", "A tight close-up ...", "Low-angle
# close-up ..."). "held at eye level", "a close-up of the phone" inside a sentence and "a high shelf" never count.
_CAMERA_WORD = re.compile(r"\b(?:shots?|angles?|views?|framing)\b", re.IGNORECASE)
_CAMERA_WORD_AFTER = re.compile(r"[\s-]*(?:shots?|angles?|views?|framing)\b", re.IGNORECASE)
_HEAD_WORDS = frozenset({
    "a", "an", "the", "slight", "slightly", "tight", "tighter", "loose", "looser", "very", "static", "steady",
    "handheld", "locked-off", "gentle", "slow", "quick", "intimate", "cinematic", "dramatic", "clean", "simple",
    "frontal", "profile", "over-the-shoulder", "symmetrical", "centered", "centred", "single", "two-shot", "framing",
    "camera", "shot",
})


def _camera_tied(text: str, m: re.Match[str]) -> bool:
    if _CAMERA_WORD.search(m.group(0)) or _CAMERA_WORD_AFTER.match(text, m.end()):
        return True
    clause = re.split(r"[.;:!?\n\u2014]", text[:m.start()])[-1]
    clause = _ANGLE.sub(" ", _SIZE.sub(" ", _DUTCH.sub(" ", clause)))  # "Low-angle close-up": a camera phrase before
    if re.search(r"[^\s,A-Za-z'-]", clause):
        return False
    return all(w.lower() in _HEAD_WORDS for w in re.findall(r"[A-Za-z'-]+", clause))


def _sizes(text: str) -> list[tuple[int, str]]:
    out = []
    for m in _SIZE.finditer(text):
        if _negated_before(text, m.start()) or not _camera_tied(text, m):
            continue
        index = int(next(k for k, v in m.groupdict().items() if v)[1:])
        out.append((_SIZE_PHRASES[index][1], m.group(0)))
    return out


def _angles(text: str) -> tuple[list[tuple[int, str]], list[str]]:
    vertical = []
    for m in _ANGLE.finditer(text):
        if _negated_before(text, m.start()) or not _camera_tied(text, m):
            continue
        index = int(next(k for k, v in m.groupdict().items() if v)[1:])
        vertical.append((_ANGLE_PHRASES[index][1], m.group(0)))
    # Dutch: only "Dutch angle", "Dutch tilt", "canted frame" ... or a bare "Dutch"/"canted" followed by a camera word
    # ("Dutch shot"); a bare "Dutch" heading a clause may be a nationality.
    dutch = [m.group(0) for m in _DUTCH.finditer(text) if not _negated_before(text, m.start())
             and (re.search(r"angle|tilt|frame", m.group(0), re.IGNORECASE)
                  or re.match(r"[\s-]*(?:shots?|views?|framing|frames?|compositions?)\b", text[m.end():], re.IGNORECASE))]
    return vertical, dutch


def _camera_findings(frame: dict[str, Any], i: int, staging: tuple[str, dict[str, Any]],
                     versions: dict[str, Any]) -> list[dict[str, Any]]:
    path, shot = staging
    camera = shot.get("camera") or {}
    shot_id = shot.get("shot_id")
    out = []
    sizes = [(cls, phrase, name) for name in FRAME_FIELDS for cls, phrase in _sizes(_text(frame.get(name)))]
    target = STAGING_SIZE_CLASS.get(camera.get("size"))
    if sizes and target is not None:
        cls, phrase = _closest([(c, p) for c, p, _ in sizes], target)
        name = next(n for c, p, n in sizes if (c, p) == (cls, phrase))
        steps = abs(cls - target)
        if steps:
            code = STORYBOARD_SHOT_SIZE if steps >= 2 else STORYBOARD_SHOT_SIZE_NEAR
            out.append(_finding(
                code, shot_id,
                [_field("storyboard", f"frames[{i}].{name}", phrase),
                 _field("staging", f"{path}.camera.size", camera.get("size"))], versions,
                f"The storyboard frame of {shot_id} asks for a {SIZE_NAMES[cls]}, but STAGING frames the shot as "
                f"{camera.get('size')} ({SIZE_NAMES[target]}), {steps} size step{'s' if steps > 1 else ''} away. The "
                f"keyframe's FRAMING block says {camera.get('size')}; the prose must not say otherwise."))
    angle = camera.get("angle")
    if angle in STAGING_ANGLE:
        target = STAGING_ANGLE[angle]
        per_field = [(name, *_angles(_text(frame.get(name)))) for name in FRAME_FIELDS]
        dutch = [(name, phrase) for name, _, ds in per_field for phrase in ds]
        vertical = [(cls, phrase, name) for name, vs, _ in per_field for cls, phrase in vs]
        staging_field = _field("staging", f"{path}.camera.angle", angle)
        if dutch:
            out.append(_finding(
                STORYBOARD_CAMERA_ANGLE, shot_id,
                [*(_field("storyboard", f"frames[{i}].{name}", phrase) for name, phrase in dutch), staging_field],
                versions,
                f"The storyboard frame of {shot_id} asks for a Dutch (tilted) angle, but STAGING's camera is level at "
                f"{ANGLE_NAMES[target]}."))
        if vertical:
            cls, phrase = _closest([(c, p) for c, p, _ in vertical], target)
            name = next(n for c, p, n in vertical if (c, p) == (cls, phrase))
            steps = abs(cls - target)
            if steps:
                code = STORYBOARD_CAMERA_ANGLE if steps >= 2 else STORYBOARD_CAMERA_ANGLE_NEAR
                out.append(_finding(
                    code, shot_id, [_field("storyboard", f"frames[{i}].{name}", phrase), staging_field], versions,
                    f"The storyboard frame of {shot_id} asks for a {ANGLE_NAMES[cls]} view, but STAGING's camera is at "
                    f"{ANGLE_NAMES[target]}."))
    return out


def _camera_unchecked(shot_id: str, staging: tuple[str, dict[str, Any]] | None) -> list[dict[str, str]]:
    if staging is None:
        return [{"shot_id": shot_id, "why": "no current staged shot: the frame's shot size and camera angle are not "
                                            "checked"}]
    camera = staging[1].get("camera") or {}
    out = []
    if camera.get("size") not in STAGING_SIZE_CLASS:
        out.append({"shot_id": shot_id, "why": f"STAGING's camera size ({camera.get('size')}) is not on the compared "
                                               f"scale: the frame's shot size is not checked"})
    if camera.get("angle") not in STAGING_ANGLE:
        out.append({"shot_id": shot_id, "why": f"STAGING's camera angle ({camera.get('angle')}) is not compared: the "
                                               f"frame's camera angle is not checked"})
    return out


def after_storyboard(storyboard: dict[str, Any] | None, direction_doc: dict[str, Any] | None,
                     facts: list[dict[str, Any]] | None,
                     camera_unchecked: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """The storyboard's prose against STAGING and its shot facts, for each frame of a shot the facts hold. Fix pass M1:
    ``camera_unchecked``, when a list, receives ``{shot_id, why}`` for each frame whose camera could not be compared
    (no current staged shot, a size or an angle off the compared scale), for ``unchecked(...)``."""
    doc = direction_doc or {}
    board = storyboard or {}
    by_shot = _facts_by_shot(facts)
    versions = _versions(doc, board)
    shots = {s.get("shot_id"): s for s in _shots(doc)}
    out: list[dict[str, Any]] = []
    for i, frame in enumerate(board.get("frames") or []):
        if not isinstance(frame, dict):
            continue
        shot_id = frame.get("shot_id")
        if shot_id not in by_shot or shot_id not in shots:
            continue
        j, entry = by_shot[shot_id]
        facts_path = f"shot_facts[{j}]"
        staging = _staging_shot(doc, shot_id)
        if staging is not None:
            out += _camera_findings(frame, i, staging, versions)
        if camera_unchecked is not None:
            camera_unchecked += [u for u in _camera_unchecked(shot_id, staging) if u not in camera_unchecked]
        out += _door_findings(_text(frame.get("start_state")), f"frames[{i}].start_state", "storyboard", entry,
                              facts_path, shot_id, (STORYBOARD_DOOR_STATE, STORYBOARD_DOOR_OPENING), versions,
                              "The storyboard's start state")
        record, record_fields = _record_materials(doc, shots[shot_id], entry, facts_path)
        said = [(m, f"frames[{i}].{name}", phrase) for name in FRAME_FIELDS
                for m, phrase in _materials(_text(frame.get(name)))]
        found = _material_finding(STORYBOARD_DOOR_MATERIAL, shot_id, said, record, record_fields, versions,
                                  "The storyboard")
        if found:
            out.append(found)
    return _ordered(out, [s.get("shot_id") for s in _shots(doc)])


# --- CD-110: STAGING's framing for 05 ---------------------------------------------------------------------------------
# The 12-09 demo's 05 named another shot size or angle in 3 of 12 frames (S01_SH03, S02_SH01, S02_SH02): its facts carry
# the camera's side of the door, never its size or angle, so after_storyboard above could only stop the storyboard. 05
# is now told STAGING's own camera, in the gate's words, so it can agree.
POV_NAME = "point of view (POV)"


def framing(direction_doc: dict[str, Any] | None, facts: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """A copy of ``facts`` where each shot with a current staged shot gets ``framing``: STAGING's ``camera.size`` with
    its name ("MS (medium shot)") when it is on the compared scale, and ``camera.angle`` by name ("eye level"; "pov" as
    POV_NAME) when it is a known angle. A shot with neither, or with no staged shot, is copied unchanged. ``facts``
    itself is never changed. Pure."""
    doc = direction_doc or {}
    out: list[dict[str, Any]] = []
    for entry in facts or []:
        entry = copy.deepcopy(entry)
        out.append(entry)
        if not isinstance(entry, dict):
            continue
        staging = _staging_shot(doc, entry.get("shot_id"))
        camera = (staging[1].get("camera") or {}) if staging else {}
        size, angle = camera.get("size"), camera.get("angle")
        said: dict[str, str] = {}
        if size in STAGING_SIZE_CLASS:
            said["size"] = f"{size} ({SIZE_NAMES[STAGING_SIZE_CLASS[size]]})"
        if angle in STAGING_ANGLE:
            said["angle"] = ANGLE_NAMES[STAGING_ANGLE[angle]]
        elif angle == "pov":
            said["angle"] = POV_NAME
        if said:
            entry["framing"] = said
    return out


def error_codes(findings: list[dict[str, Any]]) -> list[str]:
    """The ``checkErrors`` codes of ``findings``' errors, first seen first, each once."""
    out: list[str] = []
    for f in findings:
        if f["level"] == ERROR and f["code"] not in out:
            out.append(f["code"])
    return out


def unchecked(direction_doc: dict[str, Any] | None, facts: list[dict[str, Any]] | None,
              skipped: list[dict[str, Any]] | None = None, storyboard: dict[str, Any] | None = None,
              camera_unchecked: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """Fix pass M1: ``[{shot_id, why}]`` of every shot (or part of a shot) the gate could not check, in the
    direction's shot order, so a pass is never silent. Before 05 (``storyboard`` None): a shot without facts (its scene
    skipped by the reader, or no current stamped shot). After 05 (``storyboard`` given, ``{}`` when 05 returned none):
    also a shot with no 05 frame, and ``camera_unchecked`` (from ``after_storyboard``): a frame whose camera could not
    be compared."""
    doc = direction_doc or {}
    by_shot = _facts_by_shot(facts)
    skipped_by_shot = {shot: entry for entry in skipped or [] if isinstance(entry, dict)
                       for shot in entry.get("shots") or []}
    frames = {f.get("shot_id") for f in ((storyboard or {}).get("frames") or []) if isinstance(f, dict)}
    camera: dict[Any, list[dict[str, str]]] = {}
    for u in camera_unchecked or []:
        camera.setdefault(u.get("shot_id"), []).append(u)
    out: list[dict[str, str]] = []
    for shot in _shots(doc):
        shot_id = shot.get("shot_id")
        if shot_id not in by_shot:
            entry = skipped_by_shot.get(shot_id)
            why = (f"no shot facts: the reader skipped scene {entry.get('sceneId')} ({entry.get('reason')})"
                   if entry else "no shot facts: no current stamped STAGING shot holds it")
            out.append({"shot_id": shot_id, "why": f"{why}; nothing of the shot is checked"})
            continue
        if storyboard is None:
            continue
        if shot_id not in frames:
            out.append({"shot_id": shot_id, "why": "no storyboard frame: 05 returned none for the shot; the frame's "
                                                   "size, angle, door state and door material are not checked"})
            continue
        out += [dict(u) for u in camera.get(shot_id, [])]
    return out


def report(before: list[dict[str, Any]], after: list[dict[str, Any]],
           unchecked_shots: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """The storyboard's ``consistency`` record. ``passed`` is about errors only; ``unchecked`` lists what the gate
    could not check (``unchecked(...)``), always present."""
    return {"schema": SCHEMA, "before": before, "after": after, "unchecked": list(unchecked_shots or []),
            "passed": not any(f["level"] == ERROR for f in [*before, *after])}
