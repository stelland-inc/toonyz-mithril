"""RC4 (intent rc3-scenes-have-no-physical-world): the Background Bible's data model, inventory,
ranking and draft reconstruction. Pure: no I/O, and wired into nothing. E0a (the read-only inventory,
scripts/rc3_e0_inventory.py) uses `classify`, `room_type` and `RECURRENCE`; the draft reconstruction and the
shadow place are for E0b, after review.

- **Inventory (M1)** groups every background, place record and view by place: the W2 identity key in
  a series, else the glossary ``L_`` ID. Every background lands in exactly one entry; a background
  with no place link is listed as unlinked, never dropped.
- **Ranking (M2)** counts each place's use (episodes = projects of the series that use it, and
  scenes of each project's latest ready run) and applies the recurrence threshold (T2).
- **Reconstruction (M3)** turns a place into a **draft** environment and room, version 1:
  - the place record's elements become inventory objects, against a compass wall (far → N,
    left → W, right → E, behind → S), with their order along it and no coordinates;
  - the record's zones become room zones;
  - the background's master and plates become views with a conventional camera pose (unchecked).

  Everything carries ``confidence: inferred``. Nothing is invented: unknown sizes, positions and
  shapes stay unknown.

A draft changes nothing in production (design §4.11): until a room is approved, every shot keeps
today's binding.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.core import rc3_zone_views

WALL_TO_COMPASS = {"far": "N", "left": "W", "right": "E", "behind": "S"}
COMPASS = ("N", "E", "S", "W")
# The camera that sees a wall stands at the opposite wall, looking at it (yaw: 0 = north).
FACING_POSE = {"N": ("S", 0), "E": ("W", 90), "S": ("N", 180), "W": ("E", 270)}
DEFAULT_HFOV = 60
RECURRENCE = {"episodes": 2, "scenesInEpisode": 3}

# Object categories, checked in this order (a "desk lamp" is functional, a "built-in wardrobe" a fixture).
_CATEGORY_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("structural", ("door", "doorway", "window", "wall", "stair", "staircase", "pillar", "column", "archway",
                    "문", "창문", "창", "계단", "기둥", "벽", "현관", "출입구")),
    ("fixture", ("air conditioner", "aircon", "ceiling light", "light fixture", "chandelier", "built-in", "sink",
                 "radiator", "fireplace", "counter", "에어컨", "천장등", "형광등", "붙박이", "싱크대", "벽난로", "조리대")),
    ("functional", ("computer", "monitor", "laptop", "television", "tv", "lamp", "fridge", "refrigerator",
                    "microwave", "speaker", "fan", "washing machine", "컴퓨터", "모니터", "노트북", "텔레비전", "티비",
                    "램프", "스탠드", "냉장고", "전자레인지", "선풍기", "세탁기")),
    ("furniture", ("bed", "desk", "chair", "sofa", "couch", "table", "wardrobe", "closet", "cabinet", "dresser",
                   "bookshelf", "bookcase", "shelf", "bench", "stool", "nightstand", "bedside", "침대", "책상", "의자",
                   "소파", "탁자", "테이블", "옷장", "장롱", "서랍장", "책장", "선반", "협탁", "벤치")),
    ("decor", ("painting", "picture", "poster", "plant", "clock", "rug", "carpet", "curtain", "blind", "mirror",
               "vase", "frame", "그림", "액자", "포스터", "화분", "식물", "시계", "러그", "카펫", "커튼", "블라인드", "거울", "꽃병")),
    ("prop", ("book", "cup", "mug", "bag", "document", "paper", "bottle", "box", "pen", "책", "컵", "머그", "가방",
              "서류", "종이", "병", "상자", "펜")),
)
PERMANENCE = {"structural": "fixed", "fixture": "fixed", "furniture": "movable", "decor": "movable",
              "functional": "movable", "prop": "temporary", "unclassified": "movable"}
ESSENTIAL = {"structural", "fixture", "furniture"}

# Specific types first: "주방" (kitchen) also ends in "방".
_ROOM_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("kitchen", ("kitchen", "부엌", "주방")),
    ("bathroom", ("bathroom", "restroom", "toilet", "욕실", "화장실")),
    ("living_room", ("living room", "lounge", "거실")),
    ("hallway", ("hallway", "corridor", "hall", "entrance", "복도", "현관")),
    ("classroom", ("classroom", "교실")),
    ("office", ("office", "사무실")),
    ("street", ("street", "alley", "road", "거리", "골목", "도로")),
    ("nature", ("forest", "field", "meadow", "park", "beach", "sea", "숲", "들판", "초원", "공원", "해변", "바다")),
    ("bedroom", ("bedroom", "침실", "자취방", "원룸", "방")),
)
_EXTERIOR = {"street", "nature"}
_ENV_KIND = {"bedroom": "residence", "living_room": "residence", "kitchen": "residence", "bathroom": "residence",
             "hallway": "residence", "classroom": "school", "office": "office", "street": "street", "nature": "nature"}


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf"\b{re.escape(word)}s?\b", text) is not None
    if len(word) == 1:
        # One Hangul syllable ("문", "방") counts only as a word of its own or at a word's end ("자취방"),
        # never at its start ("문서" is a document) or inside one.
        return re.search(rf"{re.escape(word)}(?![가-힣])", text) is not None
    return word in text


def classify(text: str) -> str:
    """An element's object category from its words (English or Korean); ``unclassified`` if none."""
    low = str(text or "").lower()
    for category, words in _CATEGORY_WORDS:
        if any(_has(low, w) for w in words):
            return category
    return "unclassified"


def room_type(*texts: str) -> str:
    low = " ".join(str(t or "") for t in texts).lower()
    for kind, words in _ROOM_TYPES:
        if any(_has(low, w) for w in words):
            return kind
    return "unknown"


def stable_id(prefix: str, text: str) -> str:
    """``prefix_<ascii slug>`` when the text has one, else ``prefix_<8 hex>`` of its digest."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:40]
    if len(slug) >= 3:
        return f"{prefix}_{slug}"
    return f"{prefix}_{hashlib.sha1(str(text or '').encode('utf-8')).hexdigest()[:8]}"


# --- M1 inventory and M2 ranking -------------------------------------------------------------


def _bg_ids(doc: dict[str, Any]) -> list[str]:
    return [str(i) for i in [doc.get("matchedLocationId"), *(doc.get("rc3Aliases") or [])] if i]


def inventory(projects: list[dict[str, Any]], keys: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    """``{places: {placeKey: {...}}, unlinked: [...], projects: [...]}``.

    ``projects``: ``[{projectId, name, entries, backgrounds, records{bgId: record}, scenes[location_ref]}]`` in
    episode order. ``keys`` is the W2 index ``{projectId: {variantId: entityKey}}`` (empty without a series).
    """
    keys = keys or {}
    places: dict[str, dict[str, Any]] = {}
    unlinked = []

    def place(key: str) -> dict[str, Any]:
        return places.setdefault(key, {"placeKey": key, "names": [], "locationIds": {}, "episodes": [],
                                        "scenesByEpisode": {}, "backgrounds": []})

    def key_of(project_id: str, location_id: str) -> str:
        return (keys.get(project_id) or {}).get(location_id) or location_id

    for p in projects:
        pid = p["projectId"]
        names = {e["id"]: e.get("name") for e in p.get("entries") or [] if str(e.get("type") or "").upper() == "LOCATION"}
        for location_id in [s for s in p.get("scenes") or [] if s]:
            entry = place(key_of(pid, location_id))
            entry["scenesByEpisode"][pid] = entry["scenesByEpisode"].get(pid, 0) + 1
            entry["locationIds"].setdefault(pid, [])
            if location_id not in entry["locationIds"][pid]:
                entry["locationIds"][pid].append(location_id)
            if names.get(location_id) and names[location_id] not in entry["names"]:
                entry["names"].append(names[location_id])
        for doc in p.get("backgrounds") or []:
            ids = _bg_ids(doc)
            images = [a for a in doc.get("angles") or [] if isinstance(a, dict) and str(a.get("imageRef") or "").strip()]
            row = {"projectId": pid, "backgroundId": doc.get("id"), "name": doc.get("name"),
                   "hasImage": bool(images), "views": len(images),
                   "hasRecord": bool((p.get("records") or {}).get(doc.get("id"))),
                   "elements": len(((p.get("records") or {}).get(doc.get("id")) or {}).get("elements") or [])}
            if not ids:
                unlinked.append(row)
                continue
            entry = place(key_of(pid, ids[0]))
            entry["backgrounds"].append(row)
            entry["locationIds"].setdefault(pid, [])
            for i in ids:
                if i not in entry["locationIds"][pid]:
                    entry["locationIds"][pid].append(i)
            if names.get(ids[0]) and names[ids[0]] not in entry["names"]:
                entry["names"].append(names[ids[0]])
    order = [p["projectId"] for p in projects]
    for entry in places.values():
        used = set(entry["scenesByEpisode"]) | {b["projectId"] for b in entry["backgrounds"]}
        entry["episodes"] = [pid for pid in order if pid in used]
    return {"places": places, "unlinked": unlinked, "projects": order}


def rank(inv: dict[str, Any], threshold: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Places by reuse (episodes × scenes), each with ``reuseCount`` and ``recurring`` (T2)."""
    threshold = {**RECURRENCE, **(threshold or {})}
    rows = []
    for entry in inv["places"].values():
        episodes = len(entry["episodes"])
        scenes = sum(entry["scenesByEpisode"].values())
        most_in_one = max(entry["scenesByEpisode"].values(), default=0)
        rows.append({
            "placeKey": entry["placeKey"], "names": entry["names"], "episodes": episodes, "scenes": scenes,
            "reuseCount": episodes * max(1, scenes),
            "recurring": episodes >= threshold["episodes"] or most_in_one >= threshold["scenesInEpisode"],
            "backgrounds": len(entry["backgrounds"]),
            "drawn": sum(1 for b in entry["backgrounds"] if b["hasImage"]),
        })
    rows.sort(key=lambda r: (-r["reuseCount"], -r["scenes"], r["placeKey"]))
    for i, row in enumerate(rows, start=1):
        row["rank"] = i
    return rows


# --- M3 draft reconstruction -----------------------------------------------------------------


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


def views_from_background(background: dict[str, Any], project_id: str) -> list[dict[str, Any]]:
    """The master and the RC3 plates as views with a conventional pose; other angles unregistered."""
    out = []
    for angle in background.get("angles") or []:
        if not isinstance(angle, dict) or not str(angle.get("imageRef") or "").strip():
            continue
        name = str(angle.get("angle") or "")
        if name == rc3_zone_views.MEDIUM:
            faces = "N"
        elif angle.get("rc3View") and angle.get("faces"):
            faces = WALL_TO_COMPASS.get(str(angle.get("faces")))
        else:
            faces = None
        stands, yaw = FACING_POSE.get(faces, (None, None)) if faces else (None, None)
        out.append({
            "viewId": stable_id("view", f"{background.get('id')}_{name}"), "projectId": project_id,
            "backgroundId": background.get("id"), "angle": name, "imageRef": angle.get("imageRef"),
            "faces": faces,
            "cameraPose": {"standsAt": stands, "yaw": yaw, "hfov": DEFAULT_HFOV, "confidence": "convention"}
            if faces else None,
            "checkStatus": "unchecked" if faces else "unregistered",
            "role": "master" if name == rc3_zone_views.MEDIUM else "plate" if angle.get("rc3View") else "angle",
        })
    return out


def reconstruct(entry: dict[str, Any], ranked: dict[str, Any], backgrounds: dict[tuple[str, str], dict[str, Any]],
                records: dict[tuple[str, str], dict[str, Any]], by: str, at: str) -> dict[str, Any]:
    """A draft environment for one inventory place: ``{environment, rooms: [{room, version, views}]}``.

    One room from the place's first drawn background (its master); the other backgrounds' images
    become candidate views of that room, flagged for an identity review (design §12.3)."""
    drawn = [b for b in entry["backgrounds"] if b["hasImage"]]
    env_id = stable_id("env", entry["placeKey"])
    name = (entry["names"] or [entry["placeKey"]])[0]
    if not drawn:
        return {"environment": None, "rooms": [], "reason": "no drawn background"}
    main = drawn[0]
    doc = backgrounds[(main["projectId"], main["backgroundId"])]
    record = records.get((main["projectId"], main["backgroundId"])) or {}
    kind = room_type(name, doc.get("name") or "", doc.get("description") or "")
    room_id = stable_id("room", f"{entry['placeKey']}_{main['backgroundId']}")
    views = views_from_background(doc, main["projectId"])
    for other in drawn[1:]:
        for view in views_from_background(backgrounds[(other["projectId"], other["backgroundId"])], other["projectId"]):
            views.append({**view, "identityReview": "another background of the same place: same room?"})
    coverage = {c: ("drafted" if any(v["faces"] == c and not v.get("identityReview") for v in views) else "uncovered")
                for c in COMPASS}
    sources = [f"bgSheet:{b['projectId']}/{b['backgroundId']}" for b in entry["backgrounds"]]
    if record:
        sources.append(f"rc3Places:{main['projectId']}/{main['backgroundId']}")
    migration = {"state": "reconstructed", "source": sources, "rank": ranked.get("rank"),
                 "reuseCount": ranked.get("reuseCount"), "at": at, "by": by}
    approval = {"state": "draft", "by": None, "at": None}
    environment = {
        "envId": env_id, "name": name, "kind": _ENV_KIND.get(kind, "other"),
        "setting": "exterior" if kind in _EXTERIOR else "interior" if kind != "unknown" else "unknown",
        "parentEnvId": None, "placeKey": entry["placeKey"],
        "placeIds": sorted({i for ids in entry["locationIds"].values() for i in ids}),
        "rooms": [room_id], "version": 1, "approval": approval, "recurring": ranked.get("recurring", False),
        "migration": migration, "worldTransform": None, "representation3d": None,
    }
    room = {
        "roomId": room_id, "envId": env_id, "name": doc.get("name") or name, "roomType": kind,
        "setting": environment["setting"], "transform": None, "floor": None, "currentVersion": 1,
        "backgrounds": [{"projectId": b["projectId"], "backgroundId": b["backgroundId"],
                         "role": "master" if b is main else "candidate"} for b in drawn],
        "placeIds": environment["placeIds"], "approval": approval, "recurring": environment["recurring"],
        "migration": migration,
    }
    version = {
        "version": 1, "basedOn": None, "kind": "initial", "reason": "E0b draft from the place record and views",
        "shape": {"type": "unknown"},
        "walls": [{"wallId": c, "finish": None, "seenFrom": [v["viewId"] for v in views if v["faces"] == c]}
                  for c in COMPASS],
        "objects": objects_from_record(record), "zones": zones_from_record(record), "walkable": None,
        "look": {"light": record.get("light")}, "coverage": coverage, "confidence": "inferred",
        "createdAt": at, "createdBy": by,
    }
    return {"environment": environment, "rooms": [{"room": room, "version": version, "views": views}]}


# --- shadow resolution (design §4.11) --------------------------------------------------------


def shadow_place(background_id: str | None, binding: dict[str, Any] | None, room: dict[str, Any] | None) -> dict[str, Any]:
    """What a shot's place would resolve to: the room if its background is bound to one, and whether
    production would use it (only an approved room; E0b records it, and changes nothing)."""
    if not background_id:
        return {"binding": "none", "reason": "no background reference"}
    if not binding or not binding.get("roomId"):
        return {"binding": "legacy", "backgroundId": background_id, "reason": "background not bound to a room"}
    state = ((room or {}).get("approval") or {}).get("state") or "unknown"
    return {
        "binding": "bible" if state == "approved" else "legacy", "backgroundId": background_id,
        "envId": binding.get("envId"), "roomId": binding.get("roomId"), "approval": state,
        "placeUnapproved": state != "approved",
    }
