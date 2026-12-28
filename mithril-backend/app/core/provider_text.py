"""The one exit point for RC3 text sent to an image or video model (audit P0.5, VIS-03).

Story and asset IDs ("C_NARIN_PRESENT", "ITEM:I_NARIN_PHONE", "L_NEW_DREAMSCAPE") are join keys, not
words. Placed next to a reference image, Gemini draws them as lettering: the 2026-11-13 frame
S02_SH02 printed "REFERENCE IMAGE 1 / ITEM:I_NARIN_CELLPHONE / CHAR:C_NARIN_PRESENT". Every RC3
keyframe and clip prompt, and every reference label, passes through here last:

- an ID becomes the entity's name when one is known, and is removed otherwise;
- a label that holds an ID becomes "<name>'s character sheet", "<name> (item)" or "<name>
  (background)", or a kind word when no name is known. It is never the ID.

Names come, in rising priority, from the StoryPack's ``display_name``s, from "Name (ID)" pairs in
the text itself (the storyboard writes "Narin (C_NARIN_PRESENT)", in the prompt's language), and
from the scene graph's cast.

Pure logic: no provider calls, no settings. CC-11: ``label`` reads the job's age words (``rc4_record_names``), set by
the keyframe and clip handlers only with ``rc4_record_names_enabled``; unset, labels are as before.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc4_record_names
from app.core.rc3_storyboard import strip_ids

# The same token rc3_storyboard.strip_ids removes, as a whole word.
ID_RE = re.compile(r"\b(?:CHAR:|ITEM:|BG:)?[A-Z]{1,4}_[A-Z0-9_]*[A-Z0-9]\b")
# "Narin (C_NARIN_PRESENT" or "Baek Eunho (CHAR:C_BAEK_EUNHO, ...": a name the text pairs with an ID.
_PAIR_RE = re.compile(
    r"([A-Z][\w'’-]*(?: [A-Z][\w'’-]*){0,3}) \((?:CHAR:|ITEM:|BG:)?([A-Z]{1,4}_[A-Z0-9_]*[A-Z0-9])\b"
)
_KIND_BY_PREFIX = {"CHAR:": "character", "ITEM:": "item", "BG:": "background"}
_KIND_BY_ID = {"C": "character", "I": "item", "L": "background"}


def find_ids(text: str | None) -> list[str]:
    """Every ID-like token in ``text``, in order."""
    return ID_RE.findall(text or "")


def _bare(identifier: str) -> str:
    return identifier.split(":", 1)[-1]


def harvest_names(*texts: str | None) -> dict[str, str]:
    """IDs to the names the texts pair them with ("Narin (C_NARIN_PRESENT)" → C_NARIN_PRESENT: Narin)."""
    names: dict[str, str] = {}
    for text in texts:
        for name, identifier in _PAIR_RE.findall(text or ""):
            if not ID_RE.fullmatch(name):
                names.setdefault(identifier, name)
    return names


def names_for(run_doc: dict[str, Any] | None, cast: dict[str, str] | None = None, *texts: str | None) -> dict[str, str]:
    """Entity ID to display name, for ``clean`` and ``label``."""
    names: dict[str, str] = {}
    entities = ((run_doc or {}).get("storyPack") or {}).get("entities") or []
    for entity in entities:
        if isinstance(entity, dict) and entity.get("entity_id") and entity.get("display_name"):
            names[str(entity["entity_id"])] = str(entity["display_name"])
    names.update(harvest_names(*texts))
    names.update({k: v for k, v in (cast or {}).items() if v})
    return names


# An ID standing in the sentence (not right after "(", which strip_ids handles) without a known name
# becomes a kind word, so "lies in L_NARIN_ROOM" reads "lies in the place", not "lies in".
_BARE_ID_RE = re.compile(r"(?<!\()" + ID_RE.pattern)
_KIND_WORD = {"character": "a character", "item": "an item", "background": "the place"}


def _in_sentence(match: re.Match[str], names: dict[str, str]) -> str:
    token = match.group(0)
    return names.get(_bare(token)) or _KIND_WORD.get(_kind(token, None, default=None) or "", "")


def clean(text: str | None, names: dict[str, str]) -> str:
    """``text`` with every ID replaced by its name, or by a kind word, or removed (in brackets)."""
    out = _BARE_ID_RE.sub(lambda m: _in_sentence(m, names), text or "")
    out = strip_ids(out, names)
    # A token strip_ids left (an ID later in a bracketed list) goes too.
    out = ID_RE.sub(lambda m: names.get(_bare(m.group(0)), ""), out)
    return re.sub(r"[ \t]{2,}", " ", out).replace(" .", ".").replace(" ,", ",").replace("()", "").strip()


_THING_ID = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")


def thing_ids(*docs: Any) -> set[str]:
    """Every ID of a thing, a door or a spot in ``docs``: ``glove_rack``, never a file name or an account in somebody's words."""
    out: set[str] = set()

    def read(x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, str) and str(k).lower().endswith("id") and _THING_ID.fullmatch(v):
                    out.add(v)
                read(v)
        elif isinstance(x, list):
            for v in x:
                read(v)
    for doc in docs:
        read(doc)
    return out


def known_spoken(text: str, names: dict[str, str], bare: bool = False) -> str:
    """``text`` with the IDs of ``names`` said by name, also right before a Korean particle ("glove_rack에"), and "the" once. Nothing else
    changes: "beside glove_rack" was sent as it is (free replay en_a, 2026-12-29), but "jisoo_92" on a sign is what the sign says.
    ``bare``: not in brackets or behind a prefix ("BG:L_HALL"), which ``clean`` takes care of."""
    if not names:
        return text
    ids = "|".join(re.escape(k) for k in sorted(names, key=len, reverse=True))

    def said(m: re.Match[str]) -> str:
        name = names[m.group(2)]
        return m.group(1) + (name[4:] if m.group(1) and name.lower().startswith("the ") else name)
    return re.sub(rf"((?:\b[Tt]he )?)(?<![A-Za-z0-9_/.@{':(' if bare else ''}-])({ids})(?![A-Za-z0-9_/@-]|\.[A-Za-z0-9])", said, text)


def _kind(asset_id: str | None, role: str | None, default: str | None = "character") -> str | None:
    asset_id = asset_id or ""
    for prefix, kind in _KIND_BY_PREFIX.items():
        if asset_id.startswith(prefix):
            return kind
    if role == "background":
        return "background"
    return _KIND_BY_ID.get(_bare(asset_id)[:1], default)


def label(text: str | None, names: dict[str, str], asset_id: str | None = None, role: str | None = None) -> str:
    """A reference label without IDs. A label that is or holds an ID is rebuilt from the asset."""
    text = (text or "").strip()
    if text and not find_ids(text):
        return text
    if role == "previous_shot":
        return "previous shot"
    if role == "next_shot":
        return "next shot"
    name = names.get(_bare(asset_id or "")) or next((names[_bare(i)] for i in find_ids(text) if _bare(i) in names), "")
    kind = _kind(asset_id, role)
    if kind == "character":
        # CC-11 (rc4_record_names_enabled): one person's sheets at two ages say which age (``rc4_record_names.aged``).
        name = rc4_record_names.aged(_bare(asset_id or ""), name) or name
        return f"{name}'s character sheet" if name else "a character sheet"
    if kind == "item":
        return f"{name} (item)" if name else "an item"
    return f"{name} (background)" if name else "the background"
