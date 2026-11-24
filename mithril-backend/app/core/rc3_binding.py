"""RC3 clip image binding (#1005): name the reference images a clip sends.

Seedance numbers reference images by position. An RC3 clip sends the start frame and the shot's
sheets, but prompt 06's text never says which "Image N" is whom, and some plans leak raw
`(CHAR:...)` asset IDs. At submit this module builds a roster in front of the prompt and rewrites
the tags in the text to `(Image N)`, or removes them. `providerPrompt` is never changed; the
caller stores the bound text as `sentPrompt`.

Pure logic: no provider, Firestore or S3 calls. Numbers come from `ordered_references`, the
function the Seedance provider uses to lay out the payload, so text and payload cannot disagree.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from app.core import rc3_scene_text
from app.core.reference_binding import _number_by_id, ordered_references, remove_matches

CHARACTER_PREFIX = "CHAR:"
ITEM_PREFIX = "ITEM:"
BACKGROUND_PREFIX = "BG:"

# `(CHAR:C_ELISA_PRESENT)`, `CHAR:C_ELISA_PRESENT`, `(ITEM:I_SWORD)`, `(BG:Hall)`.
# Groups: optional "(", the tag, optional ")".
_TAG = re.compile(r"(\()?((?:CHAR|ITEM|BG):[^\s(),.;]+)(\))?")
_ID_TAIL = re.compile(r"[A-Za-z0-9_]")

_CUE_MAX = 40
_CUE_SPLIT = re.compile(r"[,.;，。]")

_KIND_EN = {"character": "character sheet", "item": "item sheet", "background": "background"}
_KIND_EN_ARTICLE = {"character": "a character sheet", "item": "an item sheet", "background": "a background"}


class AssetName(NamedTuple):
    """What the roster says about one sheet. `name` is None when no readable name exists."""

    name: str | None
    kind: str  # "character" | "item" | "background"
    cue: str | None = None  # glossary variant description, first clause (D6)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def asset_kind(asset_id: str) -> str:
    if asset_id.startswith(ITEM_PREFIX):
        return "item"
    if asset_id.startswith(BACKGROUND_PREFIX):
        return "background"
    return "character"


def _entity_ref(asset_id: str) -> str:
    for prefix in (CHARACTER_PREFIX, ITEM_PREFIX, BACKGROUND_PREFIX):
        if asset_id.startswith(prefix):
            return asset_id[len(prefix) :]
    return asset_id


def _first_clause(description: str) -> str | None:
    clause = _CUE_SPLIT.split(description, maxsplit=1)[0].strip()
    return clause[:_CUE_MAX].strip() or None


def asset_names(
    asset_ids: list[str],
    asset_sources: dict[str, dict[str, Any]],
    glossary: Any,
    story_pack: dict[str, Any] | None,
) -> dict[str, AssetName]:
    """Readable name and kind per asset ID (D5, D6). Never returns an ID as a name.

    Characters and items: the glossary entity `name` that owns the variant, else the story
    pack's `display_name`, else no name. Backgrounds: the sheet's `assetSources[id].name`.
    """
    variants: dict[str, tuple[str, str]] = {}
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        entity_name = _text(entity.get("name"))
        for variant in entity.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id") and str(variant["id"]) not in variants:
                variants[str(variant["id"])] = (entity_name, _text(variant.get("description")))
    pack_names = {
        _text(e.get("entity_id")): _text(e.get("display_name"))
        for e in (story_pack or {}).get("entities", [])
        if isinstance(e, dict)
    }

    out: dict[str, AssetName] = {}
    for asset_id in asset_ids:
        kind = asset_kind(asset_id)
        if kind == "background":
            name = _text((asset_sources.get(asset_id) or {}).get("name"))
            out[asset_id] = AssetName(name if name and name != asset_id else None, kind)
            continue
        ref = _entity_ref(asset_id)
        glossary_name, description = variants.get(ref, ("", ""))
        name = glossary_name or pack_names.get(ref, "")
        out[asset_id] = AssetName(name or None, kind, _first_clause(description) if description else None)
    return out


def _roster_line(n: int, entry: AssetName | None, kind: str, cue: str | None) -> str:
    name = entry.name if entry else None
    if not name:
        return f"Image {n}: {_KIND_EN_ARTICLE[kind]}."
    shown = f"{name}, {cue}" if cue else name
    return f"Image {n}: {shown} ({_KIND_EN[kind]})."


def _rewrite_tags(prompt: str, numbers: dict[str, int]) -> tuple[str, list[str]]:
    """Known tags become `Image N` (parentheses kept); the rest are removed and listed."""
    by_length = sorted(numbers, key=len, reverse=True)

    def repl(match: re.Match) -> str:
        open_paren, token, close_paren = match.group(1) or "", match.group(2), match.group(3) or ""
        number = numbers.get(token)
        tail = ""
        if number is None:
            # a particle may touch the ID (`CHAR:C_X를`); take the longest known ID that is a prefix
            for known in by_length:
                if token.startswith(known) and not _ID_TAIL.match(token[len(known) :] or " "):
                    number, tail = numbers[known], token[len(known) :]
                    break
        if number is None:
            return match.group(0)
        return f"{open_paren}Image {number}{tail}{close_paren}"

    rewritten = _TAG.sub(repl, prompt)
    unbound: list[str] = []
    for match in _TAG.finditer(rewritten):
        if match.group(2) not in unbound:
            unbound.append(match.group(2))
    return (remove_matches(rewritten, _TAG) if unbound else rewritten), unbound


def bind_clip_prompt(
    prompt: str,
    request: dict[str, Any],
    names: dict[str, AssetName],
    cards: list[dict[str, Any]] | None = None,
    reference_limit: int = 8,
) -> dict[str, Any]:
    """Roster plus rewritten tags for one clip (D2-D7). Roster wording is English (D4; probe waived).

    `request` is `rc3_video.clip_request`'s result. Returns `{sent_prompt, roster, unbound_tags}`;
    `roster` items are `{n, role, assetId, name, kind}` with `n` the image's position in the
    payload, 1-based.

    #1037 D7: `cards` (`[{itemId, text, imageRef}]`) are sent after the sheets; each gets one fixed
    roster line and a roster item `{role: "scene_text", kind: "scene_text"}`, and the result gains
    `sceneTextRefs` (the cards that were bound, to append to the payload) and `sceneTextNoRoom`.
    Sheets plus cards over `reference_limit` keep the sheets and bind no card (`sceneTextNoRoom`).
    Without `cards` the result is unchanged.
    """
    ordered = ordered_references(
        (request.get("startImage") or {}).get("imageUrl"),
        None,
        [r["imageRef"] for r in request.get("references") or []],
        [r["assetId"] for r in request.get("references") or []],
    )

    sheet_entries = [(ref, names.get(ref.id)) for ref in ordered if ref.role != "start" and ref.id]
    seen: dict[str, int] = {}
    for _, entry in sheet_entries:
        if entry and entry.name:
            seen[entry.name] = seen.get(entry.name, 0) + 1

    roster: list[dict[str, Any]] = []
    lines: list[str] = []
    for n, ref in enumerate(ordered, start=1):
        if ref.role == "start":
            roster.append({"n": n, "role": "start", "assetId": None, "name": None, "kind": None})
            lines.append(f"Image {n} is the opening frame.")
            continue
        entry = names.get(ref.id) if ref.id else None
        kind = entry.kind if entry else (asset_kind(ref.id) if ref.id else "character")
        duplicate = bool(entry and entry.name and seen.get(entry.name, 0) > 1)
        lines.append(_roster_line(n, entry, kind, entry.cue if duplicate and entry else None))
        roster.append(
            {
                "n": n,
                "role": "sheet",
                "assetId": ref.id,
                "name": entry.name if entry else None,
                "kind": kind,
            }
        )

    card_refs: list[dict[str, Any]] = []
    no_room = False
    if cards:
        if len(request.get("references") or []) + len(cards) > reference_limit:
            no_room = True
        else:
            for card in cards:
                n = len(ordered) + len(card_refs) + 1
                shown = rc3_scene_text.item_name(
                    {asset_id: entry.name or "" for asset_id, entry in names.items()}, card["itemId"]
                )
                lines.append(rc3_scene_text.card_line(n, shown, card["text"]))
                roster.append({"n": n, "role": "scene_text", "assetId": None, "name": shown, "kind": "scene_text"})
                card_refs.append({"itemId": card["itemId"], "text": card["text"], "imageRef": card["imageRef"]})

    body, unbound = _rewrite_tags(prompt, _number_by_id(ordered))
    sent = "\n".join(lines) + "\n\n" + body if lines else body
    result = {"sent_prompt": sent, "roster": roster, "unbound_tags": unbound}
    if cards:
        result["sceneTextRefs"] = card_refs
        result["sceneTextNoRoom"] = no_room
    return result


# --- First-frame mode (batch 2, intent rc3-clip-opening-frame-is-only-a-hint) ----------------

# 06 writes "Narin (asset CHAR:C_NARIN_PRESENT)": the aside names an image that first-frame mode
# does not send, and the text before it already names the subject.
_ASSET_ASIDE = re.compile(r"\(\s*asset\s+(?:CHAR|ITEM|BG):[^\s(),.;]+\s*\)")

FIRST_FRAME_LINE = (
    "Start exactly from the given first frame and keep every character's face, hair and clothes "
    "as they appear in it."
)


def bind_first_frame_prompt(prompt: str, names: dict[str, AssetName]) -> dict[str, Any]:
    """The sent prompt when the approved frame is Seedance's first frame (no sheets, no roster).

    The frame is the only image, so nothing is numbered: `(asset TAG)` asides are removed, other
    known tags become the asset's name, and tags with no name are removed and listed. Returns
    the same shape as `bind_clip_prompt`.
    """
    body = remove_matches(prompt, _ASSET_ASIDE)
    by_length = sorted((k for k, v in names.items() if v and v.name), key=len, reverse=True)

    def repl(match: re.Match) -> str:
        open_paren, token, close_paren = match.group(1) or "", match.group(2), match.group(3) or ""
        entry = names.get(token)
        tail = ""
        if not (entry and entry.name):
            for known in by_length:
                if token.startswith(known) and not _ID_TAIL.match(token[len(known) :] or " "):
                    entry, tail = names[known], token[len(known) :]
                    break
        if not (entry and entry.name):
            return match.group(0)
        return f"{open_paren}{entry.name}{tail}{close_paren}"

    body = _TAG.sub(repl, body)
    unbound: list[str] = []
    for match in _TAG.finditer(body):
        if match.group(2) not in unbound:
            unbound.append(match.group(2))
    if unbound:
        body = remove_matches(body, _TAG)
    roster = [{"n": 1, "role": "first_frame", "assetId": None, "name": None, "kind": None}]
    return {"sent_prompt": FIRST_FRAME_LINE + "\n\n" + body, "roster": roster, "unbound_tags": unbound}
