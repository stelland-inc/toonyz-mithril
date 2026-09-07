"""Character canon constraint block for the stage 05 adaptation prompt (#829).

Pure string builder -- no I/O, no Firestore, no job coupling. Takes canon entries
already resolved by `app.workers.handlers.character_canon` and renders the block
that rides in `global_constraints`, exactly as
`_build_series_guide_constraints_line` (`prompts/series_video_guide.py:99-109`)
does for the frozen series guide. The handler owns loading and selection; this
module owns wording and shape.

**Fail-open by construction.** No canon, no entries, or entries with nothing left
after filtering all render `""`, so the adaptation prompt is byte-identical to
today. That is what lets the injection site be one appended line with no "canon
off" branch.

Payload decisions, all three carried from measurement rather than taste:

1. **No `episodeDeltas`.** The `assembleCharacterPrompt` set includes them and
   #829 originally specified them. #836 found what they actually contain on live
   data -- an `[17화]` blob of `gender` / `visual_traits` / `appearance` /
   `personality` / `background_story`, including "she is kidnapped at the end of
   the episode" -- keyed to *publication* order, appearance-oriented, and a
   measured contaminant when a scene's diegetic time is the prologue. #827 puts
   appearance at 2.6%. They cost tokens to restate the category the model already
   respects, and they carry the wrong-timeline problem. Cut from v1.

2. **Appearance filtered by deny-list, never allow-list.** `fixedAttributes`
   categories are hand-authored Korean prose with no `kind` field (`미모`,
   `머리색`, `성격`, `원래 신분`, `마력 상실`, `정령사 능력`), so "select by fact
   kind" means classifying PD prose -- the exact trap #836 failed in. An unknown
   category is therefore **kept**: a miss costs tokens, where an allow-list miss
   would silently drop the capability facts that are the entire point. #827's
   measured violations (원래 신분 / 마력 상실 / 정령사 능력) all survive this
   filter, which is the acceptance bar for the filter itself.

3. **Relationships included**, first time those edges reach any prompt (#825
   documents them as xlsx-imported, stored, merged, and read by nothing). #827's
   Ascencio-alive-at-the-banquet violation is a relationship contradiction, so
   they are not decoration here.

**PRD §20 binds hardest on this block.** Over-locking canon turns adaptation into
description and takes away the reordering and compression stage 05 exists to do.
Two things hold that line: the payload is a *subset*, and the header says out loud
that anything absent from the block is free to adapt. If this block ever grows
into a full transcription of the master document, the design has failed regardless
of how correct each line reads.
"""

from typing import Any

# Cap the cast, not the facts. The handler orders entries by how often the part's
# text mentions them, so truncation drops the walk-ons rather than the leads.
MAX_CANON_CHARACTERS = 12
# Elisa alone carries 17 relationship edges (~740 chars). Unbounded, one character
# can outweigh the rest of the cast combined.
MAX_RELATIONSHIPS_PER_CHARACTER = 6

# Categories that are purely visual. Measured at 2.6% violation by #827 -- the one
# category the model already respects, and the one already injected downstream at
# stage 06 by `characterAppearances`. Matched against the *start* of the label
# after any timeline marker is stripped, so `외모(현재 시점)` and `손목의 멍` are
# both caught. Anything not listed is kept: see payload decision 2 above.
APPEARANCE_CATEGORY_PREFIXES = (
    "머리색", "머리", "눈동자색", "눈동자", "미모", "얼굴형", "얼굴",
    "키", "손", "외모", "체형", "복장", "의상", "헤어",
)

CANON_BLOCK_HEADER = (
    "[인물 캐논 (시리즈 고정 설정, 반드시 준수)] 아래는 이 시리즈에서 확정된 인물 "
    "사실입니다. 각색은 이 사실과 모순되면 안 됩니다. 단, 여기에 없는 내용은 "
    "자유롭게 각색하십시오 — 이 블록은 금지 목록이지 대본이 아닙니다."
)


def _label_of(attribute: dict[str, Any]) -> str:
    """`category` + `attributeName`, collapsed when one contains the other.

    Live `this-life` rows carry `category="성격"` with
    `attributeName="성격(회귀 전, 26~32세 시점 회상)"` -- joining both yields
    `성격 / 성격(회귀 전…)`, which spends tokens restating the category inside a
    block whose whole design constraint is that it stays a subset. The frontend's
    `assembleCharacterPrompt` only ever collapses on exact equality; this is
    deliberately stricter, and applies in both directions because the xlsx import
    path and the labeling patch path disagree about which field holds the detail.
    """
    category = str(attribute.get("category") or "").strip()
    name = str(
        attribute.get("attributeName") or attribute.get("attribute_name") or ""
    ).strip()
    if not category:
        return name
    if not name:
        return category
    if name.startswith(category):
        return name
    if category.startswith(name):
        return category
    return f"{category} / {name}"


def _is_appearance_attribute(attribute: dict[str, Any]) -> bool:
    """True when the label starts with a known purely-visual category.

    Deliberately one-directional: unknown phrasing returns False and the fact is
    kept. The timeline parenthetical is not stripped here on purpose -- a marker
    never appears before the category, so prefix matching is unaffected by it.
    """
    label = _label_of(attribute)
    return any(label.startswith(prefix) for prefix in APPEARANCE_CATEGORY_PREFIXES)


def _fact_line(attribute: dict[str, Any]) -> str:
    label = _label_of(attribute)
    value = str(attribute.get("value") or "").strip()
    if label and value:
        return f"{label}: {value}"
    return value or label


def _relationship_line(relationship: dict[str, Any]) -> str:
    target = str(
        relationship.get("targetName") or relationship.get("target_name") or ""
    ).strip()
    rel_type = str(
        relationship.get("relationshipType") or relationship.get("relationship_type") or ""
    ).strip()
    # Same `target -> type: description` shape `probe_canon_violation.render_canon`
    # feeds the judge, so the block the model reads and the block the measurement
    # scores describe a relationship identically.
    head = " -> ".join(part for part in (target, rel_type) if part)
    description = str(relationship.get("description") or "").strip()
    return f"{head}: {description}" if head and description else (head or description)


def build_character_canon_entry(entry: dict[str, Any]) -> str:
    """One character as at most four lines. `""` when nothing survives filtering.

    Compact on purpose -- semicolon-joined runs rather than a bullet per fact.
    This block enters a prompt that already carries the global constraints, the
    series guide and the RAG examples, and a bullet list of 20 facts x 12
    characters is how a constraint block becomes the prompt.
    """
    character_id = str(entry.get("characterId") or "").strip()
    name = str(entry.get("characterName") or "").strip()
    role = str(entry.get("role") or "").strip()

    headline = " / ".join(part for part in (character_id, name) if part)
    if role:
        headline = f"{headline} ({role})" if headline else f"({role})"
    if not headline:
        return ""

    facts = [
        _fact_line(a)
        for a in entry.get("fixedAttributes") or []
        if isinstance(a, dict) and not _is_appearance_attribute(a)
    ]
    facts = [fact for fact in facts if fact]

    relationships = [
        _relationship_line(r)
        for r in (entry.get("relationships") or [])[:MAX_RELATIONSHIPS_PER_CHARACTER]
        if isinstance(r, dict)
    ]
    relationships = [rel for rel in relationships if rel]

    # **A summary alone is not canon.** A character with no fixed attributes and no
    # relationships has nothing a scene can contradict, and its `summary` is often
    # a note about *source coverage* rather than a fact -- live `this-life` rows
    # read "레온이 잃었다고 언급한 인물 중 하나. 원문에 구체적인 정보가 없다"
    # ("one of the people Leon mentioned losing; the source gives no detail"). That
    # is the xlsx importer recording an absence. Injected, it spends tokens telling
    # the model there is nothing to know about a character, which cannot constrain
    # anything and can only mislead. Requiring a fact or an edge drops the two
    # placeholder rows this series carries.
    if not facts and not relationships:
        return ""

    lines = [f"- {headline}"]
    summary = str(entry.get("summary") or "").strip()
    if summary:
        lines.append(f"  개요: {summary}")
    if facts:
        lines.append("  확정 사실: " + "; ".join(facts))
    if relationships:
        lines.append("  관계: " + "; ".join(relationships))
    return "\n".join(lines)


def build_character_canon_block(
    entries: list[dict[str, Any]] | None, header: str = CANON_BLOCK_HEADER
) -> str:
    """The full canon block, or `""` when there is nothing to constrain."""
    rendered = [
        block
        for block in (
            build_character_canon_entry(entry)
            for entry in (entries or [])[:MAX_CANON_CHARACTERS]
            if isinstance(entry, dict)
        )
        if block
    ]
    if not rendered:
        return ""
    return "\n".join([header, *rendered])


def _build_canon_constraints_line(entries: list[dict[str, Any]] | None) -> str:
    """StoryAdaptation's variant -- the block prefixed with a newline so it appends
    cleanly to `_build_global_constraints_line`'s output, matching
    `_build_series_guide_constraints_line` exactly.
    """
    block = build_character_canon_block(entries)
    return f"\n{block}" if block else ""
