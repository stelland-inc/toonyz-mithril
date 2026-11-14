"""Audit P3.2 (SER-06): the series canon (``characterMasters``) for RC3. Pure: no I/O.

RC3's 01 and 02 never saw the series' master characters, so a recurring character could get
another age, look or relationship in each episode. ``rows`` matches each master to this episode's
glossary IDs and keeps what the stages need, with the evidence of every fact, so a proposal is not
read as fact. ``CANON_RULE`` is Mithril's own rule appended to the 01 and 02 system text.
"""

from __future__ import annotations

from typing import Any

MAX_FACTS = 8
MAX_RELATIONS = 6

CANON_RULE = (
    "## 시리즈 설정 규칙\n"
    "- `series_canon`은 이 시리즈에 반복 등장하는 인물의 고정 설정이다. 각 항목의 `id`는 이 회차 글로서리의 ID다.\n"
    "- 이 회차 원문이 바뀌었다고 분명히 말하지 않는 한, 반복 인물의 이름·나이·외형·관계를 `series_canon`과 다르게 쓰지 않는다.\n"
    "- `evidence`가 `ai_proposed`인 항목은 제안일 뿐 사실이 아니다. 원문 근거 없이 사실처럼 쓰지 않는다.\n"
    "- `series_canon`에 없는 인물이나 사실을 만들어 넣지 않는다."
)


def _norm(text: Any) -> str:
    return "".join(str(text or "").split()).lower()


def _fact(attribute: dict[str, Any]) -> dict[str, str] | None:
    category = str(attribute.get("category") or "").strip()
    name = str(attribute.get("attributeName") or attribute.get("attribute_name") or "").strip()
    value = str(attribute.get("value") or "").strip()
    if not value:
        return None
    label = name if not category or name == category else (f"{category} / {name}" if name else category)
    return {"kind": label, "value": value, "evidence": str(attribute.get("evidenceStatus") or "unknown")}


def match_ids(master: dict[str, Any], entries: list[dict[str, str]]) -> list[str]:
    """This episode's character IDs for one master: its canonical IDs, else a name or alias match."""
    ids = {e["id"] for e in entries if str(e.get("type") or "").upper() == "CHARACTER"}
    canonical = [i for i in master.get("canonicalIds") or [] if i in ids]
    if canonical:
        return canonical
    names = {_norm(master.get("name"))} | {_norm(a) for a in master.get("aliases") or []}
    names.discard("")
    return [e["id"] for e in entries
            if str(e.get("type") or "").upper() == "CHARACTER" and _norm(e.get("name")) in names]


def rows(masters: list[dict[str, Any]], entries: list[dict[str, str]]) -> list[dict[str, Any]]:
    """``[{id, ids, name, role, facts, relationships, masterId}]`` for each master this episode uses."""
    by_master = {str(m.get("id")): m for m in masters if isinstance(m, dict) and m.get("id")}
    id_of = {mid: match_ids(m, entries) for mid, m in by_master.items()}
    out = []
    for mid, master in by_master.items():
        ids = id_of[mid]
        if not ids:
            continue
        attributes = master.get("fixedAttributes") or master.get("fixed_attributes") or []
        facts = [f for f in (_fact(a) for a in attributes if isinstance(a, dict)) if f][:MAX_FACTS]
        relations = []
        for rel in master.get("relationships") or []:
            if not isinstance(rel, dict):
                continue
            target = id_of.get(str(rel.get("targetCharacterId") or ""))
            relations.append({
                "to": target[0] if target else (rel.get("targetName") or rel.get("target") or ""),
                "type": rel.get("relationshipType") or rel.get("type") or "",
                "evidence": str(rel.get("evidenceStatus") or "unknown"),
            })
        out.append({
            "id": ids[0], "ids": ids, "name": master.get("name") or "", "role": master.get("role") or "",
            "facts": facts, "relationships": [r for r in relations if r["to"]][:MAX_RELATIONS], "masterId": mid,
        })
    return out


def sheet_offers(masters: list[dict[str, Any]], entries: list[dict[str, str]], drawn: set[str]) -> list[dict[str, Any]]:
    """The master's identity sheet for each of this episode's IDs with no drawn sheet (P2.5 offers)."""
    out = []
    for master in masters:
        image = (master or {}).get("identitySheetRef")
        if not image or not master.get("id"):
            continue
        for entity_id in match_ids(master, entries):
            if entity_id in drawn:
                continue
            out.append({
                "entityId": entity_id, "entityKey": f"canon:{master['id']}", "kind": "character",
                "fromProjectId": None, "fromEpisode": None, "fromIds": [master.get("name") or master["id"]],
                "docId": str(master["id"]), "imageRef": image, "approved": True, "source": "canon",
            })
    return out
