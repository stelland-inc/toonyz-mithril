"""Series character registry: one ID name part per person across a series (#984).

Pure logic, no Firestore, no genai. The glossary job mints character IDs per project, so the
same person gets `C_YOORA_PRESENT` in one episode and `C_YURA_PRESENT` in the next. Given a
registry doc keyed on the Korean name, `apply_registry` rewrites the *name part* of a named
character's variant IDs; the variant suffix (`_PRESENT`, `_TEEN`) is kept as the model wrote it.

Registry doc shape (`series/{id}/characterRegistry/map`):

    names:       {name_key: name_part}        canonical spelling, first project wins
    nameAliases: {name_key: name_key}         PD-confirmed "same person" (alias -> canonical)
    nameSplits:  {project_id: [name_key]}     PD-confirmed "different person" for that project

The same rules, with `kind="location"`, rewrite single-variant places' slugs from the series
place registry (`series/{id}/placeRegistry/map`, same shape; values are whole slugs) (#985).
"""

import re
import unicodedata
from typing import Any

# Variant markers, not part of a person's name. Closed list; anything else stays in the name part.
SUFFIX_TOKENS = frozenset({
    "PRESENT", "PAST", "CHILD", "PRETEEN", "TEEN", "YOUNG", "ADULT", "ELDER", "ELDERLY",
    "BEFORE", "AFTER",
})

# A name that is only one of these names a position, not a person ("할머니", "의사"). Two
# projects' grandmothers are not the same grandmother, so these are never joined. A possessive
# ("수완의 할머니") or a named prefix ("수아 할머니") is not bare and still joins.
GENERIC_ROLE_NAMES = frozenset({
    "엄마", "아빠", "어머니", "아버지", "할머니", "할아버지", "선생", "선생님", "사장", "대표",
    "팀장", "과장", "부장", "직원", "점원", "기사", "의사", "간호사", "경찰", "형사", "학생",
    "아이", "소년", "소녀", "남자", "여자", "노인", "청년", "손님", "행인", "친구", "동생",
    "누나", "언니", "오빠", "형",
})

# A place named only by one of these is a kind of place, not a place ("카페", "집"). Two
# projects' cafés are not the same café, so these are never joined (#985). A possessive or a
# named prefix ("수완의 집", "다낭 공항") is not bare and still joins. Compared after `name_key`.
GENERIC_PLACE_NAMES = frozenset({
    # home
    "집", "방", "거실", "주방", "부엌", "침실", "안방", "화장실", "욕실", "현관", "마당", "옥상",
    "베란다", "아파트", "원룸", "자취방", "옥탑방",
    # food and shops
    "카페", "커피숍", "식당", "레스토랑", "술집", "바", "포장마차", "편의점", "마트", "시장",
    "가게", "상점", "빵집",
    # work, school, care
    "회사", "사무실", "회의실", "학교", "교실", "강의실", "학원", "도서관", "병원", "병실",
    "응급실", "경찰서", "체육관",
    # buildings and inside
    "복도", "계단", "엘리베이터", "로비", "주차장", "호텔", "객실", "교회", "성당",
    # outside and transit
    "거리", "길", "골목", "골목길", "도로", "공원", "광장", "해변", "바다", "강", "산", "숲",
    "공항", "역", "버스", "택시", "차", "차안", "지하철",
})

_MIN_CONTAINMENT_LEN = 2


def name_key(name: str) -> str:
    """NFC, whitespace and middle dot removed."""
    return re.sub(r"[\s·]+", "", unicodedata.normalize("NFC", name or ""))


def is_generic_role_name(name: str) -> bool:
    return name_key(name) in GENERIC_ROLE_NAMES


# Words that end in 의 but are nouns, not a possessive ("회의 장소" is not "회 장소").
_NOUNS_ENDING_IN_UI = frozenset({"회의", "강의", "협의", "토의", "논의", "합의", "정의", "동의", "의의"})


def place_key(name: str) -> str:
    """`name_key`, after dropping a possessive 의 that ends a word before a space (#985).

    The same place comes back as "유라의 대표실" and "유라 대표실" across runs; both key to
    "유라대표실". Only a 의 followed by a space counts, so "회의실" and the last word are kept.
    """
    words = unicodedata.normalize("NFC", name or "").split()
    for i, word in enumerate(words[:-1]):
        if len(word) >= 2 and word.endswith("의") and word not in _NOUNS_ENDING_IN_UI:
            words[i] = word[:-1]
    return name_key(" ".join(words))


def is_generic_place_name(name: str) -> bool:
    return name_key(name) in GENERIC_PLACE_NAMES


def place_slug(entity: dict) -> str | None:
    """The slug after `L_` of a place's ID, or None when it is not exactly one `L_` ID.

    Places are rewritten whole: no suffix split, `_PRESENT` stays as the model wrote it (#985).
    """
    ids = [v["id"] for v in entity.get("variants") or [] if v.get("id")]
    if len(ids) != 1 or not ids[0].upper().startswith("L_") or len(ids[0]) <= 2:
        return None
    return ids[0][2:].upper()


def _tokens(entity_id: str) -> list[str]:
    body = entity_id[2:] if entity_id.upper().startswith("C_") else entity_id
    return [t for t in body.upper().split("_") if t]


def name_part(entity: dict) -> str | None:
    """The name part shared by an entity's variant IDs, or None when it cannot be told.

    Several variants: the longest common `_`-token prefix. One variant: the ID with trailing
    suffix tokens and digits stripped.
    """
    # An ID with no `_` is not an ID at all (the model sometimes echoes the schema key, `"id"`);
    # it would empty the common prefix, so it is ignored here and left alone by the rewrite.
    token_lists = [
        _tokens(v["id"]) for v in entity.get("variants") or [] if v.get("id") and "_" in v["id"]
    ]
    if not token_lists:
        return None
    if len(token_lists) > 1:
        prefix: list[str] = []
        for column in zip(*token_lists):
            if len(set(column)) != 1:
                break
            prefix.append(column[0])
    else:
        prefix = list(token_lists[0])
        while prefix and (prefix[-1] in SUFFIX_TOKENS or prefix[-1].isdigit()):
            prefix.pop()
    return "_".join(prefix) or None


def rewrite_entity(entity: dict, old_part: str, new_part: str) -> dict[str, str]:
    """`{old_id: new_id}` for each variant whose ID starts with `old_part`; suffix kept."""
    rewrites: dict[str, str] = {}
    for variant in entity.get("variants") or []:
        old_id = variant.get("id") or ""
        body = old_id[2:] if old_id.upper().startswith("C_") else old_id
        if not body.upper().startswith(old_part):
            continue
        new_id = f"C_{new_part}{body[len(old_part):]}"
        if new_id != old_id:
            rewrites[old_id] = new_id
    return rewrites


def apply_rewrites(entities: list[dict], rewrites: dict[str, str]) -> int:
    """Replace variant IDs in place using `{old_id: new_id}`; returns how many changed."""
    changed = 0
    for entity in entities:
        for variant in entity.get("variants") or []:
            new_id = rewrites.get(variant.get("id") or "")
            if new_id:
                variant["id"] = new_id
                changed += 1
    return changed


def _unique_part(part: str, taken: set[str]) -> str:
    if part not in taken:
        return part
    n = 2
    while f"{part}_{n}" in taken:
        n += 1
    return f"{part}_{n}"


def apply_registry(
    data: dict | None, entities: list[dict], project_id: str, kind: str = "character"
) -> tuple[dict[str, str], dict | None, dict[str, Any]]:
    """Rewrite named characters' ID name parts from the registry doc `data`.

    `extra` characters only read the registry: they join a spelling already there and never
    register a new one. Returns `(rewrites, update, report)`. `rewrites` maps old variant IDs to new ones. `update`
    is the part of the registry doc to merge (`{"names": {...}}`), or None when nothing new was
    registered. `report` has `joins`, `registered`, `candidates` (name pairs where one contains
    the other: reported, never joined) and `skipped`.

    `kind="location"` (#985, place registry doc): single-variant LOCATION entities only, the
    whole slug after `L_` is the registered value, bare generic place names are skipped, and
    containment is never a candidate (it is part-of: 수완의 집 / 수완의 집 주방).
    """
    if kind not in ("character", "location"):
        raise ValueError(f"unknown registry kind: {kind!r}")
    is_place = kind == "location"
    data = data or {}
    names: dict[str, str] = dict(data.get("names") or {})
    aliases: dict[str, str] = data.get("nameAliases") or {}
    splits = set((data.get("nameSplits") or {}).get(project_id) or [])
    taken = set(names.values())

    rewrites: dict[str, str] = {}
    new_names: dict[str, str] = {}
    report: dict[str, Any] = {"joins": [], "registered": [], "candidates": [], "skipped": []}
    seen: set[str] = set()
    handled: list[tuple[str, str]] = []  # (key, display name)

    for entity in entities:
        if entity.get("type") != ("LOCATION" if is_place else "CHARACTER"):
            continue
        is_extra = not is_place and entity.get("role") == "extra"
        name = entity.get("name") or ""
        key = place_key(name) if is_place else name_key(name)
        if not key:
            report["skipped"].append({"name": name, "reason": "no_name"})
            continue
        if is_place and is_generic_place_name(name):
            report["skipped"].append({"name": name, "reason": "generic_place"})
            continue
        if not is_place and is_generic_role_name(name):
            report["skipped"].append({"name": name, "reason": "generic_role"})
            continue
        if key in seen:
            report["skipped"].append({"name": name, "reason": "duplicate_in_glossary"})
            continue
        seen.add(key)
        if is_place and len([v for v in entity.get("variants") or [] if v.get("id")]) > 1:
            # One entry can hold different places (공항 = Da Nang + Seoul): never read or written.
            report["skipped"].append({"name": name, "reason": "multi_variant"})
            continue
        part = place_slug(entity) if is_place else name_part(entity)
        if part is None:
            report["skipped"].append({"name": name, "reason": "no_name_part"})
            continue

        lookup = f"{key}#{project_id}" if key in splits else aliases.get(key, key)
        if is_extra and lookup not in names:
            # Background characters may join a spelling the series already holds, but never
            # set one: a descriptive name ("금발머리 남자") can be two different people (#984).
            report["skipped"].append({"name": name, "reason": "extra_not_registered"})
            continue
        handled.append((lookup, name))
        canonical = names.get(lookup)
        if canonical is None:
            canonical = _unique_part(part, taken)
            taken.add(canonical)
            names[lookup] = canonical
            new_names[lookup] = canonical
            report["registered"].append({"name": name, "namePart": canonical})
        if canonical != part:
            if is_place:
                old_id = next(v["id"] for v in entity["variants"] if v.get("id"))
                entity_rewrites = {old_id: f"L_{canonical}"}
            else:
                entity_rewrites = rewrite_entity(entity, part, canonical)
            if entity_rewrites:
                rewrites.update(entity_rewrites)
                report["joins"].append({"name": name, "from": part, "to": canonical})

    pairs: set[tuple[str, str]] = set()
    for key, _name in [] if is_place else handled:
        for other in names:
            if other == key or "#" in key or "#" in other:
                continue
            short, long = sorted((key, other), key=len)
            if len(short) >= _MIN_CONTAINMENT_LEN and short in long:
                pairs.add((short, long))
    report["candidates"] = [{"short": lo, "long": hi} for lo, hi in sorted(pairs)]

    update = {"names": new_names} if new_names else None
    return rewrites, update, report
