"""Character canon loader (#828, Gap 3 canon slice 2/5): series master +
episode override resolution for Stage 05 story adaptation.

**#834** adds the token join: Stage 05 names characters by IdConverter glossary
variant id (`C_ELISA_PRESENT`) and `characterMasters` is keyed by master id with a
Korean display name (`C001` / `엘리사 오베른`). `MasterCharacterDocument.canonicalIds`
is documented to bridge them but live data holds UUIDs, not tokens, so it can't. The
project's glossary can: `token -> glossary name -> master`. See
`resolve_characters_featured` / `_match_character`.

**#836** asked which of a resolved character's facts are true at the moment a scene
names them, built both recommended treatments, measured them, and pulled both. The
record and the numbers live above `_strip_timeline_marker`; read it before
attempting a third. What the module keeps from that work is the token's identity
(`matchedToken`) and per-variant data (`tokenVariants`) -- inputs, not answers.

**One caller.** #829 added it: `story_adaptation_generation.py:785` builds the
canon block into Stage 05's `global_constraints_line`. `grep -r load_character_canon`
/ `grep -r resolve_characters_featured` must return this definition, that call, its
tests, and the `scripts/probe_*` / `scripts/case_check_*` measurement scripts --
nothing else. Prompts stay byte-identical whenever `character_canon_enabled` is off,
which is the default.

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
import re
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


async def _load_glossary_tokens(project_id: str) -> dict[str, dict[str, Any]]:
    """`C_ELISA_PRESENT` -> `{name, description, variantCount}`, from
    `projects/{id}/idConverter/data.glossary`.

    A glossary entry is `{name, type, variants: [{id, description, ...}]}`; `name`
    is the same Korean name the master carries, so every variant id under it maps
    to that name (used for the token->master join, #834).

    `description` and `variantCount` ride along as *data about the mismatch*, not
    as a treatment for it: the pipeline has one token per character-per-timeline,
    the canon store has one row per character, and `variantCount > 1` is what
    marks a character whose master facts are not all true at every token naming
    them. #836 measured two ways of acting on that and pulled both -- read the
    NO-GO record above `_strip_timeline_marker` before building a third. Kept
    because #829's payload selection and #830's validation both need to know a
    scene named a non-primary variant, whatever they then do about it.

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
    tokens: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        # Locations and props share the glossary; only characters join to canon.
        if str(entry.get("type") or "").upper() not in ("", "CHARACTER"):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        variants = [v for v in (entry.get("variants") or []) if isinstance(v, dict) and v.get("id")]
        for variant in variants:
            tokens[str(variant["id"])] = {
                "name": name,
                "description": str(variant.get("description") or "").strip(),
                # Every variant under this glossary name counts, including this
                # one -- a name with one variant is single-timeline and #836's
                # treatment must be a no-op for it.
                "variantCount": len(variants),
            }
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


# ---------------------------------------------------------------------------
# #836 -- which of a character's facts are true at this moment: MEASURED, NO-GO
#
# The mismatch is real. The canon store has one row per character; the pipeline
# has one token per character-per-timeline (`C_ELISA_YOUNG` /
# `C_ELISA_CRUEL_ADULT` / `C_ELISA_PRESENT` are all `C001`). Where a master needs
# to distinguish timelines it does so inside the attribute label, in Korean prose
# -- "성격(회귀 전 성인 시점, 회상)" -- a parenthetical, not a field.
#
# The issue's recommended treatment was A+C: inject the glossary variant's
# description as scene-time context (A), and annotate marked facts with their
# timeline (C). **Both were built, measured, and pulled**, per the issue's own
# rule that the choice is settled by numbers rather than argument.
#
# `scripts/probe_timeline_variant_scope.py` (step 1, deterministic):
#     multi-variant glossary characters       5/35
#     timeline-marked fixedAttributes         12/76 (16%)
#     scenes referencing non-primary variant  2/20   -> 4 (scene, character) pairs
#
# 2/20 scenes is too small for the violation-rate A/B the issue scoped, so
# `scripts/case_check_timeline_treatment.py` scored all 4 affected pairs in both
# arms with #827's judge (gemini-2.5-pro, 2026-09-02):
#     0 of 4 cases cleared, 2 of 4 made worse.
#
# **A actively harms.** The variant description is glossary prose written to
# disambiguate a token, not a canon fact. Injected into a canon block the judge
# treats it as canon and it becomes *contradictable*: `C_LEON_TEEN`'s description
# says he died amid his mother's 방관 (bystanding), the adapted scene renders that
# beat with Elisa horrified and reaching out, and the judge scored a violation
# that does not exist without A. A adds contradiction surface faster than context.
#
# **C is 1 hit, 1 miss.** On `C_LEON_TEEN` it removed exactly the false positive
# #836 was filed for (untreated, the judge read `성격(회귀 전 성인 시점...)` as
# "Leon is an adult" and flagged the scene for calling him a teenager; treated,
# that violation is gone). On `C_ELISA_CRUEL_ADULT` it *created* one by making a
# marked personality fact more salient. At n=2 marked-fact cases that is a coin
# flip, and it was pulled rather than shipped unmeasured into the path #829 will
# A/B -- the exact confound #836 exists to prevent, arriving from the other side.
#
# **What the measurement actually found.** 마력 상실 / 정령사 능력 drove 3 of the
# 4 cases, carry no marker, and were identical in both arms. The bulk of the
# wrong-timeline content in a prologue scene's block is not in marked labels at
# all -- it is the post-regression `summary`, the `[17화]` episode deltas, and 17
# post-regression `relationships` lines, none of which carry a parenthetical for
# any parser to find. **That is a payload-selection problem (#829) or option D's
# schema (`blocked:no-pd`), not something a label parser can reach.** #827's
# finding 1 holds: violations are capability and status, not appearance and not
# timeline.
#
# What survives here is the marker parser, because the probes import it and
# because knowing 12/76 labels carry a timeline is a fact about the data worth
# keeping. Nothing in the resolution path calls it. `tokenVariants` survives on
# the loader for the same reason -- #829 and #830 both need per-variant data
# regardless of what is done with it.
# ---------------------------------------------------------------------------

_TIMELINE_MARKER_RE = re.compile(r"\(([^()]+)\)\s*$")

# Vocabulary, not grammar. A marker qualifies only if it names a time -- the
# regression axis this series is built on (회귀), an explicit point of view
# (시점 / 당시 / 시절), a direction on it (과거 / 현재 / 미래 / 이전 / 이후),
# a flashback (회상), a numbered life (`첫 번째 생`), or an age (`26~32세`).
# Deliberately excludes bare `전` / `후` / `세`, which collide with ordinary
# Korean words inside non-timeline labels.
#
# The whitelist is why the pulled treatment was at least measuring the right
# thing: on live `this-life` data 19 labels end in `(...)` and only 12 name a
# time. The other 7 are grades, scopes, events and PD authoring notes --
# `정치적 수완(고급)`, `리더십(부하 대우)`, `희생적 결단력(자신을 미끼로)`,
# `유머/상상력(신규 발견)`, `감정 표현이 적은 성격(재확인)`, `결단력(신뢰 선언)`,
# `감정(레온 생일 연회 중)`. `재확인` ("re-checked") is a note to the PD, not a
# scope; treating it as one tells a reader a fact is conditional when it is not.
_TIMELINE_MARKER_KEYWORDS = (
    "회귀", "회상", "시점", "당시", "시절",
    "과거", "현재", "미래", "이전", "이후",
    "번째 생",
)
_AGE_MARKER_RE = re.compile(r"\d+\s*세")


def _is_timeline_marker(marker: str) -> bool:
    return bool(marker) and (
        any(keyword in marker for keyword in _TIMELINE_MARKER_KEYWORDS)
        or bool(_AGE_MARKER_RE.search(marker))
    )


def _strip_timeline_marker(text: str) -> tuple[str, str]:
    """`"성격(회귀 전 성인 시점, 회상)"` -> `("성격", "회귀 전 성인 시점, 회상")`.

    Only a *trailing* parenthetical counts, and only one that names a time --
    `"정치적 수완(고급)"` comes back whole, marker `""`. This is a hand-authored
    label, not a parser target: matching anywhere in the string risks catching an
    incidental `(...)` inside a value, and matching every trailing `(...)` catches
    the grade / scope / authoring-note parentheticals that outnumber timelines
    7 to 12 in live data.

    **Read-only measurement helper.** Used by
    `scripts/probe_timeline_variant_scope.py` and
    `scripts/case_check_timeline_treatment.py`. No resolution path calls it --
    see the NO-GO record above before wiring it into one.
    """
    trimmed = text.strip()
    match = _TIMELINE_MARKER_RE.search(trimmed)
    if not match:
        return trimmed, ""
    marker = match.group(1).strip()
    if not _is_timeline_marker(marker):
        return trimmed, ""
    return trimmed[: match.start()].strip(), marker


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
    one character's share of the prompt.

    Which of a character's *facts* are true at that moment is **not** answered here.
    #836 measured its two candidate treatments and both were pulled (see the NO-GO
    record above `_strip_timeline_marker`). `matchedToken` rides along on each
    resolved entry so a consumer can see which variant the scene actually named --
    that is the input any future treatment needs, and it is the honest amount of
    the problem this module solves today.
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
        # `entry["prompt"]` is untouched and stays the payload a Stage 05 injector
        # reads. The token and the reason it matched ride alongside so a consumer
        # can tell `C_LEON_TEEN` from `C_LEON_YOUNG_CHILD` after the join has
        # collapsed both to `C002`.
        resolved.append({**entry, "matchedToken": str(raw), "matchReason": reason})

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


def _mention_count(handle: str, text: str) -> int:
    """How many times `handle` appears in `text` as a whole word.

    Whole-word, because glossary tokens nest: a plain `in` test would count every
    `C_ELISA_PRESENT` as a mention of `C_ELISA` on any series that carries both.
    Korean names have no word boundary to anchor on, so they fall back to a plain
    count -- over-counting a name that appears inside a longer name only affects
    ordering, never membership.
    """
    if not handle or not text:
        return 0
    if re.fullmatch(r"[A-Za-z0-9_]+", handle):
        return len(re.findall(rf"(?<![A-Za-z0-9_]){re.escape(handle)}(?![A-Za-z0-9_])", text))
    return text.count(handle)


def select_canon_for_text(
    canon: dict[str, Any] | None,
    source_text: str,
    log_prefix: str = "",
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """The canon entries for characters this part's text actually names (#829).

    **This exists because `charactersFeatured` is not available where the canon
    block is built.** #829 specifies capping the block by the part's
    `charactersFeatured` "where that is available at prompt-build time" -- it is
    not: `global_constraints_line` is assembled at
    `story_adaptation_generation.py:747-754`, before `_build_prompt`, and
    `charactersFeatured` is that call's *output*. The issue's fallback is the full
    master list bounded by a count, which on `this-life` is 20 characters and
    roughly 5k tokens of mostly-absent cast.

    The source text answers it instead. Stage 05 reads a StorySplitter part, which
    is post-IdConverter, so the text already carries the glossary tokens the model
    later echoes back as `charactersFeatured`. Scanning for them is deterministic,
    costs nothing, and reuses #834's join rather than adding a second one.

    Ordered by mention count so `limit` truncates walk-ons rather than leads.
    Falls back to plain-name matching when no token is found (an unconverted or
    hand-pasted part), and returns `[]` when neither hits -- which renders an empty
    block and leaves the prompt byte-identical to today.

    `limit` defaults to the block's own `MAX_CANON_CHARACTERS` rather than a second
    number here: the renderer caps too, and two constants that must agree are a
    drift waiting to happen. Selecting past the render cap would also mislead the
    log, which is the only place the cap is visible in production.
    """
    if not canon or not source_text:
        return []

    if limit is None:
        from app.prompts.character_canon import MAX_CANON_CHARACTERS

        limit = MAX_CANON_CHARACTERS

    token_names = canon.get("tokenNames") or {}
    counted = [
        (token, _mention_count(token, source_text)) for token in token_names
    ]
    handles = [token for token, count in counted if count]

    if not handles:
        # No tokens in the text: either IdConverter never ran for this project or
        # the part was pasted in raw. `_match_character` takes plain names too, so
        # try those before giving up on the whole block.
        counted = [
            (str(entry.get("characterName") or ""), 0)
            for entry in (canon.get("characters") or {}).values()
        ]
        counted = [
            (name, _mention_count(name, source_text)) for name, _ in counted if name
        ]
        handles = [name for name, count in counted if count]

    if not handles:
        logger.info(
            "%s canon selection: no character named in this part's text; canon block omitted",
            log_prefix,
        )
        return []

    by_count = {handle: count for handle, count in counted}
    handles.sort(key=lambda handle: (-by_count[handle], handle))

    resolved = resolve_characters_featured(canon, handles, log_prefix)
    if len(resolved) > limit:
        logger.info(
            "%s canon selection: %d characters named, capped to %d",
            log_prefix, len(resolved), limit,
        )
    return resolved[:limit]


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
        # Logged, not silent: this is the branch that makes the canon join
        # unmeasurable. Without it a job that carries no `series_id` and a
        # deploy with the gate off produce the same evidence -- nothing --
        # so "the join never ran" cannot be told apart from "the join ran and
        # resolved nothing". Both downstream logs (`canon selection` /
        # `canon join`) sit past this return.
        logger.info(
            "%s canon skipped: gate_enabled=%s series_id=%s",
            log_prefix, settings.character_canon_enabled, series_id or "(absent)",
        )
        return None

    # The resolution loop is inside the try on purpose, not just the reads.
    # Fail-open has to cover malformed documents, not only unreachable ones —
    # the loader's eventual caller is Stage 05, so an exception escaping here
    # would fail an adaptation job rather than degrade to "no canon".
    try:
        masters = await _load_masters(series_id)
        if not masters:
            logger.info(
                "%s canon skipped: no character masters for series=%s",
                log_prefix, series_id,
            )
            return None
        overrides = await _load_overrides(series_id, project_id, masters)
        glossary_tokens = await _load_glossary_tokens(project_id)
        token_names = {token: info["name"] for token, info in glossary_tokens.items()}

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

        return {
            "seriesId": series_id,
            "characters": characters,
            "tokenNames": token_names,
            "tokenVariants": glossary_tokens,
        }
    except Exception:
        logger.warning(
            "%s failed to load character canon for series %s; proceeding without it",
            log_prefix, series_id, exc_info=True,
        )
        return None
