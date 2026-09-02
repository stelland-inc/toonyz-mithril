"""Character canon loader (#828, Gap 3 canon slice 2/5): series master +
episode override resolution for Stage 05 story adaptation.

**#834** adds the token join: Stage 05 names characters by IdConverter glossary
variant id (`C_ELISA_PRESENT`) and `characterMasters` is keyed by master id with a
Korean display name (`C001` / `엘리사 오베른`). `MasterCharacterDocument.canonicalIds`
is documented to bridge them but live data holds UUIDs, not tokens, so it can't. The
project's glossary can: `token -> glossary name -> master`. See
`resolve_characters_featured` / `_match_character`.

**No caller yet.** `grep -r load_character_canon` / `grep -r resolve_characters_featured`
must return this definition and its tests, nothing else. Prompts stay byte-identical
until the injection issue (#829) reads them.

Structurally the same shape as the #702/#703 Series Video Guide precedent
(`app/workers/handlers/series_video_guide.py`): a plain async function, fail-open,
gated, one Firestore read path, no Taskiq task of its own.

**Fail-open rule, learned three times over.** `load_character_canon`'s outer
`except` exists for the *master* read: no masters means no canon, and returning
None is right. Every layer added on top -- episode overrides, the glossary token
map, anything next -- must guard its own read and degrade to "that layer is
missing", because reaching the outer handler instead turns one null field or one
unreachable collection into *all canon dropped*, silently. That failure has
already been shipped once (`a287ad05`, an empty `project_id` taking the master
data down with it) and re-introduced twice more in #834. When adding to this
module, ask what a caller loses if your new read throws.
"""

import asyncio
import logging
from collections import Counter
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


async def _load_glossary_token_names(project_id: str) -> dict[str, str]:
    """`C_ELISA_PRESENT` -> `엘리사`, from `projects/{id}/idConverter/data.glossary`.

    A glossary entry is `{name, type, variants: [{id, ...}]}`; `name` is the same
    Korean name the master carries, so every variant id under it maps to that name.
    Empty `project_id` is not a valid path segment (same guard as `_load_overrides`).

    **Guards its own read.** The token layer sits on top of master resolution, so
    its failure must cost only the token layer: without it, plain names still
    resolve and the canon block is merely thinner. Left to the caller's outer
    `except`, an unreachable Firestore here would drop the masters and overrides
    too -- the third instance of the failure `a287ad05` fixed for an empty
    `project_id`. Anything this loader adds on top of the master read gets its own
    guard; the outer try is for the master read.
    """
    if not project_id:
        return {}

    try:
        db = get_db()
        snapshot = (
            await db.collection("projects")
            .document(project_id)
            .collection("idConverter")
            .document("data")
            .get()
        )
    except Exception:
        logger.warning(
            "failed to read the IdConverter glossary for project %s; "
            "resolving canon without the token layer",
            project_id, exc_info=True,
        )
        return {}

    if not snapshot.exists:
        return {}

    entries = (snapshot.to_dict() or {}).get("glossary") or []
    tokens: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        # Locations and props share the glossary; only characters join to canon.
        if str(entry.get("type") or "").upper() not in ("", "CHARACTER"):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        for variant in entry.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id"):
                tokens[str(variant["id"])] = name
    return tokens


def _norm(value: str) -> str:
    return "".join(str(value or "").split()).lower()


def _match_character(
    featured: str, characters: dict[str, dict[str, Any]], token_names: dict[str, str]
) -> tuple[dict[str, Any] | None, str]:
    """(entry, reason) for one `charactersFeatured` value -- a glossary token or a
    plain name.

    Two hops: token -> glossary name (when the value is a token), then name ->
    character. The name hop tolerates containment in either direction -- the
    glossary says `엘리사`, the master says `엘리사 오베른`, neither side changes.
    Containment must be **unique**: two characters matching one name is an
    ambiguous join, and silently taking the first would attribute one character's
    canon to another. Ambiguity is refused, not resolved (#834).
    """
    raw = str(featured or "").strip()
    if not raw:
        return None, "empty"

    name = token_names.get(raw, raw)
    needle = _norm(name)
    if not needle:
        return None, "empty"

    for entry in characters.values():
        candidates = (
            entry.get("characterName"),
            entry.get("characterId"),
            *(entry.get("aliases") or []),
        )
        if any(candidate and _norm(candidate) == needle for candidate in candidates):
            return entry, "exact"

    partial = [
        entry
        for entry in characters.values()
        if any(
            candidate and (needle in _norm(candidate) or _norm(candidate) in needle)
            for candidate in (entry.get("characterName"), *(entry.get("aliases") or []))
        )
    ]
    if len(partial) == 1:
        return partial[0], "partial"
    if len(partial) > 1:
        return None, "ambiguous"
    return None, "unmatched-token" if raw in token_names else "no-glossary-entry"


def resolve_characters_featured(
    canon: dict[str, Any], featured: list[str] | None, log_prefix: str = ""
) -> list[dict[str, Any]]:
    """`charactersFeatured` (glossary tokens, or plain names) -> the matched canon
    entries from a `load_character_canon` result.

    Join coverage is logged, not swallowed: if most mentions stop resolving on some
    series, whatever consumes canon is silently working on a biased slice of the
    cast (#834). Unresolved entries (empty / ambiguous / no glossary match) are
    dropped from the return value, not raised -- same fail-open discipline as the
    loader, extended to per-character resolution.

    **Deduplicated by `characterId`, first mention wins.** The token -> master join
    is many-to-one on purpose: `C_ELISA_PRESENT` and `C_ELISA_CRUEL_ADULT` are the
    same person and both resolve to `C001`. A scene naming two variants of one
    character would otherwise hand the consumer that character's canon twice, and
    #829 caps its block by `charactersFeatured` -- so the duplicate silently doubles
    one character's share of the prompt. (Which of a character's facts are true at
    that moment is a separate question, #836; this only stops the double.)
    """
    characters = canon.get("characters") or {}
    token_names = canon.get("tokenNames") or {}
    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    reasons: Counter = Counter()
    # Counted apart from `reasons`, which holds one entry per input mention and is
    # the denominator of the coverage percentage. A duplicate already counted as
    # exact/partial there; adding it again would inflate the total and understate
    # the join.
    duplicates = 0
    for raw in featured or []:
        entry, reason = _match_character(str(raw), characters, token_names)
        reasons[reason] += 1
        if entry is None:
            continue
        # Fall back to identity when a caller-built entry carries no id, so a
        # missing field degrades to "not deduplicated" rather than collapsing
        # every such entry into one.
        character_id = str(entry.get("characterId") or id(entry))
        if character_id in seen:
            duplicates += 1
            continue
        seen.add(character_id)
        resolved.append(entry)

    total = sum(reasons.values())
    if total:
        matched = reasons["exact"] + reasons["partial"]
        detail = ", ".join(f"{key}={value}" for key, value in sorted(reasons.items()))
        if duplicates:
            detail += f", duplicate={duplicates}"
        logger.info(
            "%s canon join: %d/%d charactersFeatured resolved (%d%%) [%s]",
            log_prefix, matched, total, round(matched / total * 100), detail,
        )
    return resolved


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
        token_names = await _load_glossary_token_names(project_id)

        logger.info(
            "%s loaded character canon (series=%s, masters=%d, overrides=%d, glossary_tokens=%d)",
            log_prefix, series_id, len(masters), len(overrides), len(token_names),
        )

        characters: dict[str, dict[str, Any]] = {}
        for master in masters:
            if not isinstance(master, dict):
                continue
            character_id = master.get("id")
            if not character_id:
                continue
            override = overrides.get(character_id)
            characters[character_id] = {
                "characterId": character_id,
                "characterName": master.get("name", ""),
                # Structured facts alongside the prose `prompt` -- #829 selects by
                # fact kind (appearance / role / relationship) and cannot do that
                # against a rendered string (#834).
                "aliases": [str(a) for a in (master.get("aliases") or []) if a],
                "role": master.get("role", ""),
                "summary": master.get("summary", ""),
                "fixedAttributes": [
                    a for a in _master_fixed_attributes(master) if isinstance(a, dict)
                ],
                # `or []`, not `.get(..., [])`: the default only fires when the key
                # is absent, and a document with `attributes: null` would raise here
                # -- caught by the outer except, costing *all* canon for one null
                # field. Same reason `resolve_character_prompt` uses `or []`.
                "episodeDeltas": [
                    a for a in ((override or {}).get("attributes") or []) if isinstance(a, dict)
                ],
                "relationships": [
                    r for r in (master.get("relationships") or []) if isinstance(r, dict)
                ],
                "prompt": resolve_character_prompt(master, override),
            }

        return {"seriesId": series_id, "characters": characters, "tokenNames": token_names}
    except Exception:
        logger.warning(
            "%s failed to load character canon for series %s; proceeding without it",
            log_prefix, series_id, exc_info=True,
        )
        return None
