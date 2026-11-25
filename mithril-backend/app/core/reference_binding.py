"""Bind `{ID}` placeholders in a video prompt to Seedance's "Image N" numbering (#963).

Seedance numbers reference images by position in the content array, so Direction
Analysis cannot write "Image 2": sheets are picked after it runs and an end frame
shifts every number. It writes `{C_A}` instead and the number is resolved here,
at submit, from the same image order the provider puts on the wire.

Pure logic: no provider calls, no settings. The caller passes the gate in.
"""

import re
from typing import NamedTuple

# Seedance takes at most this many reference images in total, start/end included.
MAX_REFERENCE_IMAGES = 9

# `{C_HANYEOREUM}` / `{I_PHONE}` — character and item glossary IDs.
_PLACEHOLDER = re.compile(r"\{([CI]_[^{}\s]+)\}")

OPENING_FRAME_LINE = "The opening frame is Image 1."

# `patternBeat` names that withhold a face or identity on purpose (#965). A placeholder would
# bind the very face the shot is meant to hide, so these clips get no roster at all.
# Not a bare "suppressed": `suppressed_grief`, `suppressed_tears`, `impact_suppressed` hold back
# an emotion, not a face, and the face is the point of those shots.
WITHHELD_REVEAL_MARKERS: tuple[str, ...] = (
    "without_face",
    "without_identity",
    "face_suppressed",
    "identity_suppressed",
    "identity_of_threat_suppressed",
    "dominance_by_voice_only",
    "absence_established",
    "presence_confirmed_minimally",
    "key_object_withheld",
    "victim_face_withheld",
)

_CHARACTER_ID = re.compile(r"C_[^{}\s]+")


def is_withheld_reveal(pattern_beat: object) -> bool:
    return isinstance(pattern_beat, str) and any(m in pattern_beat for m in WITHHELD_REVEAL_MARKERS)


def clip_roster(adapted_clip: dict) -> dict | None:
    """The clip's character roster for Direction Analysis: `{"characters": [...], "focus": ...}`.

    Glossary IDs only. Stage 05 fields written before #954 can hold plain names; those are
    skipped, so such a clip gets no roster and writes no placeholder. `focus` is kept only
    when it is itself on the roster. None when no usable ID remains.
    """
    featured = adapted_clip.get("charactersFeatured")
    if not isinstance(featured, list):
        return None
    characters: list[str] = []
    for raw in featured:
        id_ = raw.strip() if isinstance(raw, str) else ""
        if _CHARACTER_ID.fullmatch(id_) and id_ not in characters:
            characters.append(id_)
    if not characters:
        return None
    roster: dict = {"characters": characters}
    focus = adapted_clip.get("focusCharacter")
    if isinstance(focus, str) and focus.strip() in characters:
        roster["focus"] = focus.strip()
    return roster


# Direction Analysis fields that must carry no placeholder (#965): only `beats` may. These feed
# the legacy per-variant video prompts and the frame image prompt, and an image model has no
# resolver in front of it.
NO_PLACEHOLDER_FIELDS: tuple[str, ...] = (
    "narrative_action",
    "static_description",
    "dynamic_description_a",
    "dynamic_description_b",
    "dynamic_description_c",
    "dynamic_description_d",
)


def placeholders_outside_beats(da: dict) -> dict[str, list[str]]:
    """Warn-only validator (#965): field -> placeholder IDs found in a field that must have none."""
    found: dict[str, list[str]] = {}
    for field in NO_PLACEHOLDER_FIELDS:
        value = da.get(field)
        ids = list(dict.fromkeys(_PLACEHOLDER.findall(value))) if isinstance(value, str) else []
        if ids:
            found[field] = ids
    return found


def unknown_placeholder_ids(texts: list[str], roster: list[str]) -> list[str]:
    """Warn-only validator (#965): placeholder IDs written in `texts` that are not on the roster."""
    unknown: list[str] = []
    for text in texts:
        for id_ in _PLACEHOLDER.findall(text or ""):
            if id_ not in roster and id_ not in unknown:
                unknown.append(id_)
    return unknown


class OrderedReference(NamedTuple):
    url: str
    # First glossary ID attached to this image, None for start/end frames and uploads.
    id: str | None = None
    # `start`, `end` or `ref`. Lets the resolver know whether Image 1 is the opening frame.
    role: str = "ref"
    # Further IDs that point at the same URL; they resolve to this image's number.
    aliases: tuple[str, ...] = ()


def ordered_references(
    image_url: str | None,
    image_end_url: str | None,
    reference_image_urls: list[str] | None,
    reference_ids: list[str | None] | None = None,
) -> list[OrderedReference]:
    """The final reference image order, with IDs attached.

    Start frame, end frame, then the extras; a URL already present is not added again
    (its ID, if any, is attached to the existing entry), capped at 9 in total.
    `reference_ids` is parallel to `reference_image_urls`, or empty.
    """
    ordered: list[OrderedReference] = []
    index_by_url: dict[str, int] = {}

    def add(url: str | None, id_: str | None, role: str) -> None:
        if not url:
            return
        existing = index_by_url.get(url)
        if existing is not None:
            if id_:
                ref = ordered[existing]
                if ref.id is None:
                    ordered[existing] = ref._replace(id=id_)
                elif id_ != ref.id and id_ not in ref.aliases:
                    ordered[existing] = ref._replace(aliases=ref.aliases + (id_,))
            return
        if len(ordered) >= MAX_REFERENCE_IMAGES:
            return
        index_by_url[url] = len(ordered)
        ordered.append(OrderedReference(url=url, id=id_, role=role))

    add(image_url, None, "start")
    add(image_end_url, None, "end")

    urls = reference_image_urls or []
    ids = reference_ids or []
    for i, url in enumerate(urls):
        add(url, ids[i] if i < len(ids) else None, "ref")

    return ordered


def ordered_references_with_drops(
    image_url: str | None,
    image_end_url: str | None,
    reference_image_urls: list[str] | None,
    reference_ids: list[str | None] | None = None,
) -> tuple[list[OrderedReference], list[OrderedReference]]:
    """R0.4 of the room audit: ``ordered_references``' result and the images it leaves out past the cap (they were
    dropped silently). The order and the cap are ``ordered_references``' own."""
    ordered = ordered_references(image_url, image_end_url, reference_image_urls, reference_ids)
    kept = {ref.url for ref in ordered}
    ids = reference_ids or []
    dropped: list[OrderedReference] = []
    for i, url in enumerate(reference_image_urls or []):
        if url and url not in kept and all(d.url != url for d in dropped):
            dropped.append(OrderedReference(url=url, id=ids[i] if i < len(ids) else None, role="ref"))
    return ordered, dropped


def _number_by_id(ordered: list[OrderedReference]) -> dict[str, int]:
    numbers: dict[str, int] = {}
    for position, ref in enumerate(ordered, start=1):
        for id_ in (ref.id, *ref.aliases):
            if id_ and id_ not in numbers:
                numbers[id_] = position
    return numbers


def remove_matches(prompt: str, pattern: re.Pattern) -> str:
    """Remove every match of `pattern` together with the spacing around it.

    Whitespace on both sides is consumed; one space is put back only when the
    match sat between two words ("a {C_A} b" -> "a b").
    """
    out: list[str] = []
    cursor = 0
    for match in pattern.finditer(prompt):
        start, end = match.start(), match.end()
        while start > cursor and prompt[start - 1] in " \t":
            start -= 1
        while end < len(prompt) and prompt[end] in " \t":
            end += 1
        at_line_start = start == 0 or prompt[start - 1] == "\n"
        at_line_end = end == len(prompt) or prompt[end] == "\n"
        spaced_both = start < match.start() and end > match.end()
        out.append(prompt[cursor:start])
        if spaced_both and not (at_line_start or at_line_end):
            out.append(" ")
        cursor = end
    out.append(prompt[cursor:])
    return "".join(out)


def _remove(prompt: str) -> str:
    """Remove every `{ID}` placeholder together with the spacing around it."""
    return remove_matches(prompt, _PLACEHOLDER)


def resolve_placeholders(
    prompt: str,
    ordered: list[OrderedReference],
    enabled: bool,
    multi_reference: bool,
    subject_noun: str | None = None,
) -> str:
    """Replace `{ID}` placeholders with `from Image N`, or remove them.

    Removed (prompt reads as it did before binding) when the gate is off, the provider
    takes a single image, or the ID has no image. A prompt without placeholders comes
    back untouched.

    `subject_noun` (#978, ID only) is for prompts where the placeholder is the whole subject:
    a resolved one becomes `<noun> from Image N` and one that would be removed becomes
    `<noun>`, so the sentence keeps a subject. None keeps the behaviour above.
    """
    if not _PLACEHOLDER.search(prompt):
        return prompt

    if not enabled or not multi_reference:
        return _PLACEHOLDER.sub(subject_noun, prompt) if subject_noun else _remove(prompt)

    numbers = _number_by_id(ordered)
    resolved = 0

    def repl(match: re.Match) -> str:
        nonlocal resolved
        number = numbers.get(match.group(1))
        if number is None:
            # left in place; removed below with its spacing, or named by the noun
            return subject_noun or match.group(0)
        resolved += 1
        return f"{subject_noun} from Image {number}" if subject_noun else f"from Image {number}"

    replaced = _PLACEHOLDER.sub(repl, prompt)
    replaced = _remove(replaced)

    if resolved and ordered and ordered[0].role == "start":
        return f"{OPENING_FRAME_LINE}\n{replaced}"
    return replaced
