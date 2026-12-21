"""W8 (intent rc3-relationships-and-personas-are-not-data): relationships as data, by code.

Story world audit §5.2, §6.3, §8. Pure. A relationship is a series' typed, directional link between
two characters (keyed by their Korean names, as in W2), written and approved by the PD. Its status
changes are W3 ledger facts (attribute ``relationship``, entity = the relationship id, key
``status``). Staging gets them as context; a line that calls someone by a kinship word their
relationship rules out is flagged.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.core.character_registry import name_key

TYPES = ("parent", "sibling", "spouse", "partner", "friend", "enemy", "mentor", "superior", "other")
SYMMETRIC = frozenset({"sibling", "spouse", "partner", "friend", "enemy", "other"})
INVERSE = {"parent": "child", "mentor": "student", "superior": "subordinate"}
APPROVED = "approved"
WARNING = "warning"

NOTE = (
    "How this scene's characters are related: 'from' is the 'type' of 'to' (for example the parent of), with the "
    "story's own word and their current status. Let the performances follow it; nothing in staging changes it."
)

# (words, type, side): "target" when the word names the other character (어머니: they are the parent),
# "source" when it names the master (아들: the master is the parent).
_WORDS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("어머니", "엄마", "아버지", "아빠", "부모", "mother", "father", "mom", "dad", "parent"), "parent", "target"),
    (("아들", "딸", "자녀", "자식", "son", "daughter", "child"), "parent", "source"),
    (("형제", "자매", "남매", "언니", "누나", "오빠", "형", "동생", "sister", "brother", "sibling"), "sibling", "target"),
    (("남편", "아내", "부부", "배우자", "husband", "wife", "spouse"), "spouse", "target"),
    (("연인", "애인", "여자친구", "남자친구", "약혼", "lover", "girlfriend", "boyfriend", "partner"), "partner", "target"),
    (("친구", "절친", "friend"), "friend", "target"),
    (("적", "원수", "라이벌", "enemy", "rival"), "enemy", "target"),
    (("스승", "사부", "mentor", "teacher"), "mentor", "target"),
    (("제자", "student", "apprentice", "disciple"), "mentor", "source"),
    (("상사", "보스", "주군", "boss", "superior", "lord"), "superior", "target"),
    (("부하", "비서", "수하", "subordinate", "servant", "assistant"), "superior", "source"),
)

PARENT_WORDS = ("엄마", "어머니", "아빠", "아버지", "mom", "mother", "dad", "father")
SIBLING_WORDS = ("언니", "누나", "오빠", "형", "동생", "sister", "sis", "brother", "bro")
CHILD_WORDS = ("아들", "딸", "son", "daughter")


def relationship_id(from_key: str, to_key: str, type_: str) -> str:
    a, b = sorted((from_key, to_key)) if type_ in SYMMETRIC else (from_key, to_key)
    return "rel_" + hashlib.sha1(f"{a}|{b}|{type_}".encode()).hexdigest()[:10]


def approved(profiles: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [p for p in profiles or [] if p.get("status") == APPROVED]


def _classify(text: str) -> tuple[str, str] | None:
    lowered = text.strip().lower()
    for words, type_, side in _WORDS:
        # A one-letter word (형, 딸, 적) counts only alone: it is inside too many other words.
        # An English word counts as a whole word: "grandmother", "person" and "landlord" hold mother, son and lord.
        if any(lowered == w or (re.search(rf"(?<![a-z])(?:step|half|ex|foster)?[\s-]?{w}s?(?![a-z]|-in-law)", lowered) is not None
                                if w.isascii() else len(w) >= 2 and w in lowered) for w in words):
            return type_, side
    return None


def candidates(masters: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The Character Bible's relationships, typed by their wording, for the PD to review."""
    out = []
    for master in masters or []:
        source = master.get("name") or ""
        for rel in master.get("relationships") or []:
            target, text = rel.get("targetName") or "", str(rel.get("relationshipType") or "").strip()
            if not source or not target:
                continue
            found = _classify(text)
            type_, side = found if found else ("other", "source")
            from_name, to_name = (target, source) if side == "target" and type_ not in SYMMETRIC else (source, target)
            out.append({"fromName": from_name, "toName": to_name, "type": type_, "label": text,
                        "dynamics": rel.get("description") or "", "evidenceStatus": rel.get("evidenceStatus") or "",
                        "quote": rel.get("quote") or None})
    return out


def ids_by_key(glossary: list[dict[str, Any]] | None) -> dict[str, list[str]]:
    """``{name key: [variant ids]}`` of the episode's characters."""
    out: dict[str, list[str]] = {}
    for entity in glossary or []:
        if entity.get("type") != "CHARACTER":
            continue
        key = name_key(entity.get("name") or "")
        ids = [v["id"] for v in entity.get("variants") or [] if isinstance(v, dict) and v.get("id")]
        if key and ids:
            out.setdefault(key, []).extend(ids)
    return out


def _key_of(keys: dict[str, list[str]]) -> dict[str, str]:
    return {i: k for k, ids in keys.items() for i in ids}


def _statuses(world_state: list[dict[str, Any]] | None) -> dict[str, str]:
    return {
        str(row.get("entityId")): str(f.get("value") or "")
        for row in world_state or []
        for f in row.get("facts") or []
        if f.get("attribute") == "relationship"
    }


SOURCED_NOTE = NOTE + (
    " Each row says where it comes from: 'source' cites the source paragraphs in 'source_refs'; 'pd' is the "
    "PD's decision; 'inferred' was read into the story, so treat it as a guess and never state it as fact."
)


def scene_relationships(
    scene: dict[str, Any], profiles: list[dict[str, Any]] | None, keys: dict[str, list[str]],
    world_state: list[dict[str, Any]] | None, with_source: bool = False,
) -> dict[str, Any] | None:
    """The scene payload's ``relationships``: approved ones between its actors, with their status.

    ``with_source`` (audit P2.5, STY-10): each row also says where it comes from (``evidence``,
    ``source_refs``), so an inferred relationship is not presented as fact.
    """
    key_of = _key_of(keys)
    actors = [a for beat in scene.get("beats") or [] for a in beat.get("actor_refs") or []]
    by_key: dict[str, str] = {}
    for actor in actors:
        if actor in key_of:
            by_key.setdefault(key_of[actor], actor)
    statuses = _statuses(world_state)
    rows = [
        {"relationship_id": p.get("relationshipId"), "from": by_key[p["fromKey"]], "to": by_key[p["toKey"]],
         "type": p.get("type"), "inverse": INVERSE.get(str(p.get("type")), p.get("type")), "label": p.get("label") or "",
         "dynamics": p.get("dynamics") or "", "status": statuses.get(str(p.get("relationshipId")), "")}
        for p in approved(profiles)
        if p.get("fromKey") in by_key and p.get("toKey") in by_key
    ]
    if with_source:
        sources = {str(p.get("relationshipId")): p for p in approved(profiles)}
        for row in rows:
            p = sources.get(str(row["relationship_id"])) or {}
            refs = list(p.get("sourceRefs") or [])
            row["evidence"] = "pd" if p.get("evidenceStatus") == "pd" else "source" if refs else "inferred"
            row["source_refs"] = refs
        return {"note": SOURCED_NOTE, "relationships": rows} if rows else None
    return {"note": NOTE, "relationships": rows} if rows else None


def _vocative(words: tuple[str, ...]) -> re.Pattern[str]:
    """Somebody called by one of the words. Korean gives a word spoken about a particle ("형은 어디"); English does not, so
    an English word calls somebody only at the start of a sentence or set off by a comma, or after "hey" or "sorry":
    "Mom, look!" and "Come here, son!", never "Where is your brother?"."""
    by_length = sorted(words, key=len, reverse=True)
    korean = "|".join(re.escape(w) for w in by_length if not w.isascii())
    english = "|".join(w for w in by_length if w.isascii())
    return re.compile(r"(?:(?:^|[\s\"“'‘(])(?P<ko>" + korean + r")(?:야|아)?\s*[,!?…~]"
                      r"|(?:^|[.,!?…~\"“”'‘’(\-—–]\s*|\b(?:hey|hi|hello|oh|yes|no|please|sorry|thanks|okay|ok|dear|bye|goodbye)\s+)"
                      r"(?P<en>" + english + r")\s*(?:[,!?…~.]|$))", re.IGNORECASE)


_BANNED = {
    "parent": (_vocative(PARENT_WORDS + SIBLING_WORDS), "parent"),
    "child": (_vocative(SIBLING_WORDS + CHILD_WORDS), "child"),
    "sibling": (_vocative(PARENT_WORDS + CHILD_WORDS), "sibling"),
}


def _role(profile: dict[str, Any], speaker_key: str) -> str | None:
    if profile.get("type") == "parent":
        return "parent" if profile.get("fromKey") == speaker_key else "child"
    return "sibling" if profile.get("type") == "sibling" else None


def address_checks(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    script: dict[str, Any] | None,
    profiles: list[dict[str, Any]] | None,
    keys: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """``WRONG_ADDRESS``: a speaker calls their addressee by a kinship word their relationship rules
    out (only vocatives: "언니,", "엄마!", "sister,")."""
    key_of = _key_of(keys)
    pairs = {}
    for p in approved(profiles):
        pairs[(p.get("fromKey"), p.get("toKey"))] = p
        pairs[(p.get("toKey"), p.get("fromKey"))] = p
    beats = {b.get("beat_id"): b for s in (script or {}).get("scenes") or [] for b in s.get("beats") or []}
    by_shot = {s.get("shot_id"): s for s in (direction or {}).get("shots") or []}
    out = []
    for scene_id, entry in (scene_graphs or {}).items():
        graph = (entry or {}).get("graph")
        if not graph or entry.get("error"):
            continue
        for shot in (graph.get("scene") or {}).get("shots") or []:
            lines = [beats.get(b) or {} for b in (by_shot.get(shot.get("shot_id")) or {}).get("primary_beat_ids") or []]
            lines = [b for b in lines if b.get("kind") == "dialogue"]
            for p in shot.get("performances") or []:
                speaker, addressee = p.get("entity_id"), ((p.get("line") or {}).get("addressee"))
                profile = pairs.get((key_of.get(speaker), key_of.get(addressee)))
                role = _role(profile, key_of.get(speaker)) if profile else None
                if not role:
                    continue
                pattern, _ = _BANNED[role]
                text = " ".join(str(b.get("text") or "") for b in lines if speaker in (b.get("actor_refs") or []))
                found = pattern.search(text)
                if found:
                    out.append({"level": WARNING, "code": "WRONG_ADDRESS", "sceneId": scene_id,
                                "shotId": shot.get("shot_id"), "entityId": speaker,
                                "message": f"{speaker} calls {addressee} '{found.group('ko') or found.group('en')}', but {speaker} is the "
                                           f"{role} in their relationship ({profile.get('label') or profile.get('type')})"})
    return out
