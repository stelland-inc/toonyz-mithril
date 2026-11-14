"""W8 (intent rc3-relationships-and-personas-are-not-data): identity states as data, by code.

Story world audit §5.2. Pure. An identity state is a series' persona, possession, disguise or form
of one body (its owner), with a label, the visible marks (look) and an optional voice, written and
approved by the PD. Staging switches a character into one, or back with ``none``, by an event
(``switch_identity`` / ``transform``); that is a W3 ledger fact (``identity_state``) and a W4
lasting state, so the body keeps its identity sheet with the state's look and voice. A performance
never sets one: an emotion is not an identity.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core.character_registry import name_key
from app.core.rc3_scene_graph import IDENTITY_VERBS

__all__ = ["IDENTITY_VERBS"]
KINDS = ("persona", "possession", "disguise", "form")
APPROVED = "approved"
NONE = "none"

NOTE = (
    "Identity states these characters can be in: the same body as another persona, possessed, disguised or in "
    "another form. Switch one on only when the source says so, with an event {verb: switch_identity, actor: the "
    "owner, target: null, to: null, outfit: null, detail: the state_id, or \"none\" to return, source_refs}. An "
    "emotion is never an identity state."
)


def identity_id(owner_key: str, label: str) -> str:
    return "ids_" + hashlib.sha1(f"{owner_key}|{name_key(label).lower()}".encode()).hexdigest()[:10]


def approved(profiles: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [p for p in profiles or [] if p.get("status") == APPROVED]


def labels(profiles: list[dict[str, Any]] | None) -> dict[str, str]:
    """``{stateId: "label (look)"}``: how W4 writes an active state."""
    out = {}
    for p in approved(profiles):
        look = str(p.get("look") or "").strip().rstrip(".")
        out[str(p.get("stateId"))] = f"{p.get('label')} ({look})" if look else str(p.get("label"))
    return out


def _active(world_state: list[dict[str, Any]] | None, character_id: str) -> str | None:
    for row in world_state or []:
        ids = row["currentIds"] if "currentIds" in row else [row.get("entityId")]
        if character_id in ids:
            for fact in row.get("facts") or []:
                if fact.get("attribute") == "identity_state":
                    return str(fact.get("value"))
    return None


def scene_identities(
    scene: dict[str, Any], owners: dict[str, list[dict[str, Any]]], world_state: list[dict[str, Any]] | None
) -> dict[str, Any] | None:
    """The scene payload's ``identity_states``: its characters' states, and which one is active."""
    actors = sorted({a for beat in scene.get("beats") or [] for a in beat.get("actor_refs") or []})
    rows = [
        {"state_id": p.get("stateId"), "owner": actor, "kind": p.get("kind"), "label": p.get("label"),
         "look": p.get("look") or "", "active": _active(world_state, actor) == p.get("stateId")}
        for actor in actors
        for p in owners.get(actor, [])
    ]
    return {"note": NOTE, "identity_states": rows} if rows else None


def by_shot(
    facts_by_shot: dict[str, dict[str, list[dict[str, Any]]]], profiles: list[dict[str, Any]] | None
) -> dict[str, dict[str, dict[str, Any]]]:
    """``{shotId: {characterId: {stateId, label, voiceId}}}`` from W4's facts at each shot's start."""
    by_id = {str(p.get("stateId")): p for p in approved(profiles)}
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for shot_id, by_asset in (facts_by_shot or {}).items():
        for asset_id, facts in by_asset.items():
            if not asset_id.startswith("CHAR:"):
                continue
            for fact in facts:
                profile = by_id.get(str(fact.get("value")))
                if fact.get("attribute") == "identity_state" and profile:
                    out.setdefault(shot_id, {})[asset_id.removeprefix("CHAR:")] = {
                        "stateId": profile["stateId"], "label": profile.get("label"),
                        "voiceId": profile.get("voiceId") or None,
                    }
    return out


def persona_voice(direction_doc: dict[str, Any] | None, shot_id: Any, speaker: Any) -> str | None:
    """The voice of the speaker's active identity state in this shot, if it has one."""
    state = (((direction_doc or {}).get("identityStates") or {}).get(shot_id) or {}).get(speaker) or {}
    return state.get("voiceId") or None
