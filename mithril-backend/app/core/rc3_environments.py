"""RC4 (intent rc3-scenes-have-no-physical-world): shared helpers of the Background Bible model. Pure: no
I/O, and wired into nothing.

- ``classify`` and ``room_type`` read object categories and room types from words (English and Korean);
- ``objects_from_record`` and ``zones_from_record`` turn an RC3 place record into inventory objects and zones
  against a compass wall (far → N, left → W, right → E, behind → S), with no coordinates;
- the constants: compass walls, conventional camera poses, the T2 recurrence threshold.

E0a (``rc3_background_inventory``) and E0b (``rc3_bible_drafts``, ``rc3_bible_bindings``) build on them.
Everything carries ``confidence: inferred``; unknown sizes, positions and shapes stay unknown.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

WALL_TO_COMPASS = {"far": "N", "left": "W", "right": "E", "behind": "S"}
COMPASS = ("N", "E", "S", "W")
# The camera that sees a wall stands at the opposite wall, looking at it (yaw: 0 = north).
FACING_POSE = {"N": ("S", 0), "E": ("W", 90), "S": ("N", 180), "W": ("E", 270)}
DEFAULT_HFOV = 60
RECURRENCE = {"episodes": 2, "scenesInEpisode": 3}

# Object categories, checked in this order (a "desk lamp" is functional, a "built-in wardrobe" a fixture).
_CATEGORY_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("structural", ("door", "doorway", "window", "wall", "stair", "staircase", "stairway", "pillar", "column", "archway",
                    "gate", "entrance", "entryway",
                    "문", "창문", "창", "계단", "기둥", "벽", "현관", "출입구")),
    ("fixture", ("air conditioner", "aircon", "ceiling light", "ceiling lamp", "fluorescent light", "light fixture", "chandelier", "built-in", "sink",
                 "radiator", "fireplace", "counter", "에어컨", "천장등", "형광등", "붙박이", "싱크대", "벽난로", "조리대")),
    ("functional", ("computer", "monitor", "laptop", "television", "tv", "lamp", "fridge", "refrigerator",
                    "microwave", "speaker", "fan", "washing machine", "컴퓨터", "모니터", "노트북", "텔레비전", "티비",
                    "램프", "스탠드", "냉장고", "전자레인지", "선풍기", "세탁기")),
    ("furniture", ("bed", "desk", "chair", "sofa", "couch", "table", "wardrobe", "closet", "cabinet", "dresser",
                   "bookshelf", "bookshelves", "bookcase", "shelf", "shelves", "shelving", "bench", "stool", "nightstand",
                   "bedside", "armchair", "mattress", "futon", "chest of drawers", "침대", "책상", "의자",
                   "소파", "탁자", "테이블", "옷장", "장롱", "서랍장", "책장", "선반", "협탁", "벤치")),
    ("decor", ("painting", "picture", "poster", "plant", "houseplant", "flowerpot", "clock", "rug", "carpet", "curtain", "drape", "blind", "mirror",
               "vase", "frame", "그림", "액자", "포스터", "화분", "식물", "시계", "러그", "카펫", "커튼", "블라인드", "거울", "꽃병")),
    ("prop", ("book", "cup", "mug", "bag", "handbag", "backpack", "document", "paper", "bottle", "box", "pen", "책", "컵", "머그", "가방",
              "서류", "종이", "병", "상자", "펜")),
)
PERMANENCE = {"structural": "fixed", "fixture": "fixed", "furniture": "movable", "decor": "movable",
              "functional": "movable", "prop": "temporary", "unclassified": "movable"}
ESSENTIAL = {"structural", "fixture", "furniture"}

# Specific types first: "주방" (kitchen) also ends in "방".
_ROOM_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kitchen", ("kitchen", "부엌", "주방")),
    ("bathroom", ("bathroom", "restroom", "washroom", "toilet", "욕실", "화장실")),
    ("living_room", ("living room", "lounge", "거실")),
    ("hallway", ("hallway", "corridor", "hall", "entrance", "entryway", "복도", "현관")),
    ("classroom", ("classroom", "교실")),
    ("office", ("office", "사무실")),
    ("street", ("street", "alley", "alleyway", "road", "roadside", "avenue", "sidewalk", "거리", "골목", "도로")),
    ("nature", ("forest", "field", "meadow", "park", "beach", "sea", "seaside", "seashore", "woods",
                "woodland", "grassland", "숲", "들판", "초원", "공원", "해변", "바다")),
    ("bedroom", ("bedroom", "studio apartment", "studio flat", "studio room", "one-room", "one room flat", "침실", "자취방", "원룸", "방")),
)
_EXTERIOR = {"street", "nature"}
_ENV_KIND = {"bedroom": "residence", "living_room": "residence", "kitchen": "residence", "bathroom": "residence",
             "hallway": "residence", "classroom": "school", "office": "office", "street": "street", "nature": "nature"}


# English says where a thing is in the same words as what it is: "a bed against the left wall" is no wall, "a wall clock" no
# wall either ("벽시계", "벽에 붙은 침대" are read right by the Korean rule below). Where it is is taken out first.
_PARTS = r"(?:walls?|doors?|doorways?|windows?|stairs?|staircases?|stairways?|pillars?|columns?|gates?|entrances?|entryways?)"
_WHERE = re.compile(
    r"\b(?:against|near|beside|by|next\sto|along|facing|opposite|under|underneath|beneath|below|above|over|behind|in\sfront\sof|"
    r"between|across\sfrom|attached\sto|fixed\sto|leaning\son|hung\son|mounted\son|covering|on|from|toward|towards)\s"
    rf"(?:(?:the|a|an|its|one|each|both)\s)?(?:(?!(?:the|a|an|of|and|with)\b)[a-z-]+\s){{0,2}}?{_PARTS}\b")
_WALL_MOUNTED = re.compile(r"\bwall[- ](?:mounted|hung)\b")
_ON_A_WALL = re.compile(
    rf"\b{_PARTS}[- ](?=(?:{'|'.join(re.escape(w) for c, ws in _CATEGORY_WORDS if c != 'structural' for w in ws if w.isascii() and w != 'frame')}"
    r"|mats?|seats?)(?:e?s)?\b)")
# A room somebody lives or sleeps in ("나린의 방", "손님방"), not a meeting room or a dining room; a hall of a building.
_OWN_ROOM = re.compile(
    r"(?:['\u2019]s?|\b(?:my|his|her|their|our|guest|dorm|dormitory|hotel|motel|inn|nursery|rented|rooftop|spare|sleeping|attic))"
    r"\s(?:own\s|old\s|small\s|little\s|childhood\s)?room\b")
_HALL_OF = re.compile(r"\b(?:dining|concert|city|town|lecture|banquet|wedding|assembly|music|exhibition|sports|great)\shalls?\b")


def _things(text: str) -> str:
    """An element's English words without where it stands; the words as they were when nothing else is said."""
    said = _ON_A_WALL.sub(" ", _WALL_MOUNTED.sub(" ", _WHERE.sub(" ", text)))
    return said if re.search(r"[a-z가-힣]", said) else text


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf"\b{re.escape(word)}(?:e?s)?\b", text) is not None
    if len(word) == 1:
        # One Hangul syllable ("문", "방") counts only as a word of its own or at a word's end ("자취방"),
        # never at its start ("문서" is a document) or inside one.
        return re.search(rf"{re.escape(word)}(?![가-힣])", text) is not None
    return word in text


def classify(text: str) -> str:
    """An element's object category from its words (English or Korean); ``unclassified`` if none."""
    low = _things(str(text or "").lower())
    for category, words in _CATEGORY_WORDS:
        if any(_has(low, w) for w in words):
            return category
    return "unclassified"


def room_type(*texts: str) -> str:
    low = _HALL_OF.sub(" ", " ".join(str(t or "") for t in texts).lower())
    for kind, words in _ROOM_TYPES:
        if any(_has(low, w) for w in words) or (kind == "bedroom" and _OWN_ROOM.search(low)):
            return kind
    return "unknown"


def stable_id(prefix: str, text: str) -> str:
    """``prefix_<ascii slug>`` when the text has one, else ``prefix_<8 hex>`` of its digest."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:40]
    if len(slug) >= 3:
        return f"{prefix}_{slug}"
    return f"{prefix}_{hashlib.sha1(str(text or '').encode('utf-8')).hexdigest()[:8]}"


# --- place records -----------------------------------------------------------------


def objects_from_record(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Inventory objects from a place record: category, permanence, wall and order; no coordinates."""
    out, seen, order = [], set(), {}
    for element in (record or {}).get("elements") or []:
        name = str(element.get("element") or "").strip()
        if not name:
            continue
        object_id = stable_id("obj", name)
        while object_id in seen:
            object_id += "_2"
        seen.add(object_id)
        wall = WALL_TO_COMPASS.get(str(element.get("wall") or ""))
        order[wall] = order.get(wall, 0) + 1
        category = classify(f"{name} {element.get('identity') or ''}")
        out.append({
            "objectId": object_id, "name": name, "category": category,
            "permanence": PERMANENCE[category], "description": str(element.get("identity") or ""),
            "against": wall, "order": order[wall] if wall else None,
            "position": None, "size": None, "yaw": None,
            "continuityEssential": category in ESSENTIAL,
            "confidence": "inferred", "source": "rc3Places",
        })
    return out


def zones_from_record(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [{"zoneId": stable_id("z", label), "label": label, "wall": WALL_TO_COMPASS.get(str(wall or "")),
             "polygon": None, "confidence": "inferred"}
            for label, wall in ((record or {}).get("zones") or {}).items()]
