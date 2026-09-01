"""Character canon loader (#828, Gap 3 canon slice 2/5): series master +
episode override resolution for Stage 05 story adaptation.

**No caller yet.** This issue adds only the loader — `grep -r load_character_canon`
must return this definition and its tests, nothing else. Prompts stay
byte-identical until the injection issue (3/5) reads `load_character_canon`.

Structurally the same shape as the #702/#703 Series Video Guide precedent
(`app/workers/handlers/series_video_guide.py`): a plain async function, fail-open,
gated, one Firestore read path, no Taskiq task of its own.
"""

import asyncio
import logging
from typing import Any

from app.config import get_settings
from app.services.firestore import get_db

logger = logging.getLogger(__name__)
settings = get_settings()


def _master_fixed_attributes(master: dict[str, Any]) -> list[dict[str, Any]]:
    """`fixedAttributes` or `fixed_attributes` — the xlsx import path and the
    labeling patch path disagree on casing and both occur in live documents
    (mirrors `app/core/character_similarity.py:178`).
    """
    attributes = master.get("fixedAttributes") or master.get("fixed_attributes") or []
    return attributes if isinstance(attributes, list) else []


async def _load_masters(series_id: str) -> list[dict[str, Any]]:
    """Reuses the collection path + shape tolerance proven in
    `app/workers/handlers/character_labeling.py:254-268`.
    """
    db = get_db()
    collection = db.collection("characterMasters").document(series_id).collection("characters")
    docs = await collection.get()

    masters: list[dict[str, Any]] = []
    for doc in docs:
        data = doc.to_dict() or {}
        data.setdefault("id", doc.id)
        masters.append(data)
    return masters


async def _load_overrides(
    series_id: str, project_id: str, masters: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """One document per (character, project) under the series — mirrors
    `getEpisodeOverrides` (`src/components/Mithril/services/firestore/characterMasters.ts:209-226`).

    N+1 reads by construction, issued concurrently via `asyncio.gather` for the
    same reason the frontend uses `Promise.all`: sequentially these are N round
    trips inside a worker. The count is logged by the caller so it does not
    silently grow.
    """
    # An empty project_id is not a Firestore path segment -- `.document("")` builds
    # `.../episodeOverrides/` and the server rejects it with 400 InvalidArgument.
    # Caught here rather than left to fail-open: the outer handler would swallow the
    # error and drop *all* canon, so a missing project id would silently cost the
    # master data too, instead of resolving master-only as it should.
    if not project_id:
        return {}

    db = get_db()
    character_ids = [
        master.get("id")
        for master in masters
        if isinstance(master, dict) and master.get("id")
    ]
    if not character_ids:
        return {}

    async def _fetch(character_id: str) -> tuple[str, dict[str, Any] | None]:
        doc_ref = (
            db.collection("characterMasters")
            .document(series_id)
            .collection("characters")
            .document(character_id)
            .collection("episodeOverrides")
            .document(project_id)
        )
        snapshot = await doc_ref.get()
        if not snapshot.exists:
            return character_id, None
        data = snapshot.to_dict() or {}
        data.setdefault("id", snapshot.id)
        return character_id, data

    results = await asyncio.gather(*(_fetch(cid) for cid in character_ids))
    return {cid: data for cid, data in results if data is not None}


def _join_label(category: str, attribute_name: str) -> str:
    if not category:
        return attribute_name
    if not attribute_name or attribute_name == category:
        return category
    return f"{category} / {attribute_name}"


def _format_attribute_line(attribute: dict[str, Any]) -> str:
    category = str(attribute.get("category") or "").strip()
    attribute_name = str(
        attribute.get("attributeName") or attribute.get("attribute_name") or ""
    ).strip()
    value = str(attribute.get("value") or "").strip()
    label = _join_label(category, attribute_name)
    if label and value:
        return f"{label}: {value}"
    return value or label


def _build_line(label: str, value: Any) -> str:
    trimmed = str(value or "").strip()
    return f"{label}: {trimmed}" if trimmed else ""


def _build_list(label: str, values: list[str]) -> str:
    cleaned = [value.strip() for value in values if value and value.strip()]
    if not cleaned:
        return ""
    body = "\n".join(f"- {value}" for value in cleaned)
    return f"{label}:\n{body}"


def resolve_character_prompt(master: dict[str, Any], override: dict[str, Any] | None) -> str:
    """`master ⊕ override` -> the same text the frontend's
    `resolveForModel(..., 'text')` / `assembleCharacterPrompt` produces
    (`src/components/Mithril/services/firestore/characterPromptAssembly.ts:46-61`)
    for the same character — same section order, same formatting. This
    equivalence is the acceptance test (#828), verified against the TypeScript
    output rather than only asserted.

    Parity holds **while `emotionLabels` is empty**, which is the canon case.
    The TS assembler has a sixth `Emotion/action labels` section this omits
    deliberately: canon is what the character *is*, not how they are acting in
    a given shot. Anything that starts passing emotion labels needs that
    section added here, or the two sides diverge silently.
    """
    character_id = str(master.get("id") or "").strip()
    name = str(master.get("name") or "").strip()
    character_line = " / ".join(part for part in (character_id, name) if part)

    # Both sides guard on isinstance: this data is hand-authored in Excel by a
    # Content PD and imported (scripts/character-master-xlsx-to-json.ts), so a
    # stray non-dict entry in an attribute array is a realistic shape, not a
    # theoretical one.
    fixed_lines = [
        _format_attribute_line(a) for a in _master_fixed_attributes(master) if isinstance(a, dict)
    ]
    override_attributes = (override or {}).get("attributes") or []
    override_lines = [
        _format_attribute_line(a) for a in override_attributes if isinstance(a, dict)
    ]

    sections = [
        _build_line("Character", character_line),
        _build_line("Role", master.get("role")),
        _build_line("Summary", master.get("summary")),
        _build_list("Fixed master appearance", fixed_lines),
        _build_list("Episode deltas", override_lines),
    ]
    return "\n".join(section for section in sections if section)


async def load_character_canon(
    series_id: str | None, project_id: str, log_prefix: str
) -> dict | None:
    """The resolved `master ⊕ override` canon for `series_id`/`project_id`, or None.

    **Fail-open, and be the single place that decides so** — mirrors
    `series_video_guide.py:30-57`'s docstring. Returns None when the gate is
    off, `series_id` is absent, no masters exist, or the read errors. Every
    injection site must render "" from None (no caller does yet — #828 is the
    loader only).
    """
    if not settings.character_canon_enabled or not series_id:
        return None

    # The resolution loop is inside the try on purpose, not just the reads.
    # Fail-open has to cover malformed documents, not only unreachable ones —
    # the loader's eventual caller is Stage 05, so an exception escaping here
    # would fail an adaptation job rather than degrade to "no canon".
    try:
        masters = await _load_masters(series_id)
        if not masters:
            return None
        overrides = await _load_overrides(series_id, project_id, masters)

        logger.info(
            "%s loaded character canon (series=%s, masters=%d, overrides=%d)",
            log_prefix, series_id, len(masters), len(overrides),
        )

        characters: dict[str, dict[str, Any]] = {}
        for master in masters:
            if not isinstance(master, dict):
                continue
            character_id = master.get("id")
            if not character_id:
                continue
            characters[character_id] = {
                "characterId": character_id,
                "characterName": master.get("name", ""),
                "prompt": resolve_character_prompt(master, overrides.get(character_id)),
            }

        return {"seriesId": series_id, "characters": characters}
    except Exception:
        logger.warning(
            "%s failed to load character canon for series %s; proceeding without it",
            log_prefix, series_id, exc_info=True,
        )
        return None
