"""What a person carries or wears through the story needs a card before anything is drawn (story check of 2026-12-19, cause 5;
``rc4_shot_agreement_enabled``).

Narin's bag was on her shoulder in nine shots and no card said what it looks like, so each picture made one up. She lay in
bed in the cardigan and shoes she goes out in, because one outfit was all there was.

Two findings, read from the staged scenes: a thing one person has with them in several pictures that neither its own card
nor that person's approved outfit describes (held within one scene, the picture before shows it); and somebody asleep in the clothes they wear outside. Each is settled at
Step 3, or by a written reason at the approval. Sure cases only, by what staging and the words say; a thing in the room
(a table, a bowl) is the place's, not the person's. Pure.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words

ITEM_NO_CARD = "ITEM_NO_CARD"
OUTFIT_UNFIT = "OUTFIT_UNFIT"
WORN_SHOTS = 2  # worn in this many pictures: they must agree
_STOP = frozenset("a an the of in on with and her his their small large big long short old new worn held kept s".split())
_BED = re.compile(r"침대|이불|베개|매트리스|잠든|잠들|자고\s*있|누워\s*자|(?<!flower )(?<!truck )(?<!river )(?<!garden )\bbed\b|\b(?:blankets?|duvet|quilt|comforter|pillows?|mattress|futon|bunk|cot|sleeping bag|asleep|sleep|sleeping|sleeps|slept|dozing|dozes)\b|요\s*위", re.I)
_NIGHT = re.compile(r"잠옷|파자마|나이트가운|실내복|속옷|슬립|환자복|\b(?:pajamas?|pyjamas?|nightgown|nightdress|nightshirt|nightie|sleepwear|nightwear|loungewear|lounge wear|night ?clothes|pjs|"
                    r"sleep shirt|sleep set|sleep(?:ing)? clothes|house ?clothes|bathrobe|underwear|(?:hospital|patient) gown)\b", re.I)


def _words(text: Any) -> set[str]:
    return {w for w in re.findall(r"[a-z]+|[가-힣]+", str(text or "").lower()) if w not in _STOP and len(w) > 1}


def _described(description: str, prop_id: str, worn: str, card: str) -> bool:
    """Whether the person's outfit or own card names the thing: by the noun its description ends its first phrase with
    ("small crossbody bag", "Narin's school bag worn on her shoulder")."""
    said = f"{worn}\n{card}".lower()
    phrase = re.split(r"\b(?:worn|held|kept|with|in|on|of|from|that|which|and)\b|[,;(]", re.sub(r"^\S+['\u2019]s\s+", "", description.strip()), maxsplit=1, flags=re.I)[0]
    noun = (re.findall(r"[A-Za-z]+|[가-힣]+", phrase) or [""])[-1].lower()
    tail = (re.findall(r"[a-z]+", prop_id.lower()) or [""])[-1]
    return any(len(n) > 2 and re.search(rf"\b{re.escape(n)}(?:e?s)?\b", said) for n in {noun, tail})


def findings(direction_doc: dict[str, Any] | None, outfits: dict[str, dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """``[{code, shotId, what, who, shots}]``. ``outfits``: ``{scene ID: {entity ID: the approved words of what they wear
    there, and carry with it}}``; somebody not in it is known by their card's description alone."""
    if not isinstance(direction_doc, dict) or not sg.graph_is_current(direction_doc):
        return []
    cards = {str(a.get("entity_ref")): str(a.get("description") or "") for a in direction_doc.get("assets") or []
             if isinstance(a, dict) and a.get("kind") == "character"}
    items = {str(a.get("asset_id"))[len(rc3_step4_words.ITEM):] for a in direction_doc.get("assets") or []
             if isinstance(a, dict) and str(a.get("asset_id") or "").startswith(rc3_step4_words.ITEM)}
    had: dict[str, list[dict[str, Any]]] = {}
    seen: dict[str, list[dict[str, Any]]] = {}
    names: dict[str, str] = {}
    for shot in (direction_doc.get("direction") or {}).get("shots") or []:
        shot_id, scene = str(shot.get("shot_id") or ""), str(shot.get("scene_id") or "")
        graph = sg._current_graph_with(direction_doc, shot_id)
        if graph is None:
            continue
        shots = sg._scene(graph).get("shots") or []
        try:
            state = sg.walk(graph)[0][next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)]
        except Exception:  # noqa: BLE001 - a scene nobody can read is refused elsewhere
            continue
        names.update(sg.names_for_shot(direction_doc, shot_id) or {})
        framed = set(sg.in_frame_of(direction_doc, shot_id) or [])
        for key, prop in (state.get("props") or {}).items():
            holder, how = prop.get("holder"), prop.get("carry")
            if key not in items and holder in framed and how in ("worn", "hand"):
                had.setdefault(key, []).append({"shot": shot_id, "scene": scene, "who": holder, "how": how,
                                                "what": str(prop.get("description") or key)})
        for who in framed:
            posture = str(((state.get("characters") or {}).get(who) or {}).get("posture") or "")
            seen.setdefault(who, []).append({"shot": shot_id, "scene": scene, "bed": posture == "lying" and bool(
                _BED.search("\n".join(str(shot.get(f) or "") for f in ("entry_state", "composition", "focus"))))})
    return [*_items(had, cards, outfits or {}, names), *_clothes(seen, cards, outfits or {}, names)]


def _items(had: dict[str, list[dict[str, Any]]], cards: dict[str, str], outfits: dict[str, dict[str, str]],
           names: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for key, shown in had.items():
        bare = [h for h in shown if not _described(h["what"], key, (outfits.get(h["scene"]) or {}).get(h["who"], ""), cards.get(h["who"], ""))]
        worn = [h for h in bare if h["how"] == "worn"]
        if len(worn) >= WORN_SHOTS or len({h["scene"] for h in bare}) > 1 or len({h["who"] for h in bare}) > 1:
            first = bare[0]
            out.append({"code": ITEM_NO_CARD, "shotId": first["shot"], "what": first["what"],
                        "who": names.get(first["who"]) or first["who"], "shots": [h["shot"] for h in bare]})
    return out


def _clothes(seen: dict[str, list[dict[str, Any]]], cards: dict[str, str], outfits: dict[str, dict[str, str]],
             names: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for who, shown in seen.items():
        def wears(scene: str, who: str = who) -> str:
            return (outfits.get(scene) or {}).get(who, "")

        abed = {s["scene"]: s["shot"] for s in reversed(shown) if s["bed"]}
        up = [s for s in shown if s["scene"] not in abed]
        for scene, shot in sorted(abed.items(), key=lambda x: x[1]):
            here = wears(scene)
            if _NIGHT.search(here or cards.get(who, "")):
                continue
            same = [s["shot"] for s in up if wears(s["scene"]) == here]
            if same:
                out.append({"code": OUTFIT_UNFIT, "shotId": shot, "what": here or "", "who": names.get(who) or who,
                            "shots": [shot, *same]})
    return out
