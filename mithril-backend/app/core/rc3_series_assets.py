"""Audit P2.5 (SER-05, VIS-22): a recurring entity reuses the sheet an earlier episode drew. Pure.

The W2 identity index gives every glossary ID of every episode its series identity key. A sheet
another episode of the series drew for the same key is offered to this episode ("use series sheet,
ep.1"); using it copies the sheet's document into this project, linked to this episode's ID, so the
direction binds it with no redraw. The offer is recomputed on the server when it is used.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_direction

CHARACTER, ITEM, PLACE = "character", "item", "place"
COPIED_FIELDS_DROPPED = ("id", "rc3Aliases", "createdAt", "updatedAt", "seriesSource")


def kind_of(entity_id: str) -> str | None:
    head = str(entity_id or "")[:2]
    return {"C_": CHARACTER, "I_": ITEM, "L_": PLACE}.get(head)


def _ids(doc: dict[str, Any], field: str) -> list[str]:
    return [str(i) for i in [doc.get(field), *(doc.get("rc3Aliases") or [])] if i]


def sheet_index(sheets: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """``{entityId: {kind, docId, imageRef, name, doc}}`` for one project's drawn sheets."""
    out: dict[str, dict[str, Any]] = {}
    for kind, docs in ((CHARACTER, sheets.get("characters")), (ITEM, sheets.get("items"))):
        for doc in docs or []:
            image = doc.get("designSheetImageRef")
            if not image:
                continue
            for entity_id in _ids(doc, "name"):
                out.setdefault(entity_id, {"kind": kind, "docId": doc.get("id"), "imageRef": image, "doc": doc})
    for doc in sheets.get("places") or []:
        image = rc3_direction._first_angle_image(doc)
        if not image:
            continue
        for entity_id in _ids(doc, "matchedLocationId"):
            out.setdefault(entity_id, {"kind": PLACE, "docId": doc.get("id"), "imageRef": image, "doc": doc})
    return out


def offers(
    project_id: str, index: dict[str, Any], sheets_by_project: dict[str, dict[str, list[dict[str, Any]]]]
) -> dict[str, Any]:
    """``{offers, join}``. ``offers``: for each ID of this project with no sheet here, the sheet
    the nearest earlier episode (else any other) drew for the same identity. ``join`` (shadow
    report): how many of this project's IDs share an identity with another episode, and how many
    of those have a sheet there."""
    projects = list(index.get("projects") or [])
    keys = index.get("keys") or {}
    own = keys.get(project_id) or {}
    own_sheets = sheet_index(sheets_by_project.get(project_id) or {})
    position = projects.index(project_id) if project_id in projects else len(projects)
    others = [p for p in reversed(projects[:position])] + projects[position + 1:]
    sheets = {p: sheet_index(sheets_by_project.get(p) or {}) for p in others}
    out, shared, with_sheet = [], 0, 0
    for entity_id, key in sorted(own.items()):
        kind = kind_of(entity_id)
        if not kind:
            continue
        found = None
        recurring = False
        for other in others:
            ids = [i for i, k in (keys.get(other) or {}).items() if k == key]
            if not ids:
                continue
            recurring = True
            match = next((sheets[other][i] for i in ids if i in sheets[other] and sheets[other][i]["kind"] == kind), None)
            if match:
                found = (other, ids, match)
                break
        if recurring:
            shared += 1
            with_sheet += 1 if found else 0
        if found and entity_id not in own_sheets:
            other, ids, match = found
            out.append({
                "entityId": entity_id, "entityKey": key, "kind": kind,
                "fromProjectId": other, "fromEpisode": projects.index(other) + 1 if other in projects else None,
                "fromIds": ids, "docId": match["docId"], "imageRef": match["imageRef"],
                # A sheet pushed to the project's assets is the approved one (Prop Designer).
                "approved": bool(match["doc"].get("pushedToAssets")),
            })
    return {"offers": out, "join": {"ids": len([i for i in own if kind_of(i)]), "recurring": shared,
                                    "recurringWithSheet": with_sheet}}


def own_entry(sheets: dict[str, list[dict[str, Any]]], offer: dict[str, Any]) -> str | None:
    """This project's undrawn doc for the offered ID (filled in place), or None."""
    group, field = (("places", "matchedLocationId") if offer["kind"] == PLACE else
                    ("items", "name") if offer["kind"] == ITEM else ("characters", "name"))
    for doc in sheets.get(group) or []:
        if offer["entityId"] in _ids(doc, field):
            return doc.get("id")
    return None


def canon_fields(offer: dict[str, Any], by: str, at: str) -> dict[str, Any]:
    """Audit P3.2: a character prop from a master's identity sheet, linked to this episode's ID."""
    return {
        "name": offer["entityId"], "category": "character", "designSheetImageRef": offer["imageRef"],
        "masterCharacterId": offer["docId"], "identitySheetSource": "series", "rc3Aliases": [],
        "seriesSource": {"canon": True, "masterId": offer["docId"], "imageRef": offer["imageRef"], "by": by, "at": at},
    }


def copy_fields(offer: dict[str, Any], source: dict[str, Any], by: str, at: str) -> dict[str, Any]:
    """The new doc for this project: the source sheet, linked to this episode's ID."""
    data = {k: v for k, v in source.items() if k not in COPIED_FIELDS_DROPPED}
    link = "matchedLocationId" if offer["kind"] == PLACE else "name"
    data[link] = offer["entityId"]
    data["rc3Aliases"] = []
    data["seriesSource"] = {"projectId": offer["fromProjectId"], "docId": offer["docId"],
                            "episode": offer.get("fromEpisode"), "imageRef": offer["imageRef"], "by": by, "at": at}
    return data
