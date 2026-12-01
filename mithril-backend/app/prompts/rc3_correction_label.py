"""#1072 O2: label one PD correction to a script beat with a category (spec S2, v1).

Offline use only (``scripts/rc3_corrections/label.py``). The category list and meanings come from
``app.core.rc3_corrections``; the response schema is a module constant so a change to it moves the content hash.
"""

from typing import Any

from app.core.rc3_corrections import CATEGORIES
from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

# One-line meanings, in the order of CATEGORIES (spec S2).
CATEGORY_MEANINGS: dict[str, str] = {
    "event_missing": "A required event, or its result, isn't in the beats",
    "promise_terms_missing": "A promise, deal or request is shown without what was promised, to whom or on what condition",
    "cause_missing": "A reaction or action has lost the action or line that causes it",
    "order_wrong": "Events, or a character realising something, happen in a different order from the source, "
    "or a reveal comes too early",
    "place_time_merged": "Two places or time layers (dream, flashback, reality) are merged into one",
    "speaker_wrong": "The line belongs to a different character",
    "spoken_line_in_action": "A spoken line is hidden inside an action or reaction beat",
    "speech_level_wrong": "Wrong formality or honorifics for this speaker and listener",
    "voice_off": "Doesn't sound like this character's way of speaking or personality",
    "tone_shifted": "The emotion or genre tone has changed, for example annoyance turned into fear",
    "invented": "Content that isn't in the source",
    "too_long": "A line or beat is too long for its moment or for the target length",
    "wording": "A wording preference with no change in meaning",
    "other": "Anything else",
}

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "confidence": {"type": "number"},
        "evidence": {"type": "string"},
    },
    "required": ["category", "confidence", "evidence"],
}


def _beat_line(speaker: str | None, text: str | None) -> str:
    return f"[{speaker}] {text}" if speaker else f"{text}"


def _render_label(
    before: dict[str, Any],
    after: dict[str, Any],
    paragraphs: dict[str, str],
    neighbours: list[dict[str, Any]],
    categories: tuple[str, ...] = CATEGORIES,
    reason: str | None = None,
) -> str:
    """``before`` / ``after`` are ``{speaker, text}``; ``paragraphs`` maps cited paragraph IDs to text."""
    cats = "\n".join(f"- {c}: {CATEGORY_MEANINGS[c]}" for c in categories)
    parts = [
        "A producer corrected one beat of an AI-written script for a short animation. Decide which kind of "
        "mistake the model made, from the list below. The text may be in Korean.",
        f"CATEGORIES\n{cats}",
        f"MODEL'S BEAT\n{_beat_line(before.get('speaker'), before.get('text'))}",
        f"PRODUCER'S BEAT\n{_beat_line(after.get('speaker'), after.get('text'))}",
    ]
    if reason:
        parts.append(f"THE PRODUCER'S OWN NOTE (a hint; it may be short or off)\n{reason}")
    if paragraphs:
        parts.append("SOURCE PARAGRAPHS THE BEAT CITES\n" + "\n".join(f"{k}: {v}" for k, v in paragraphs.items()))
    if neighbours:
        parts.append(
            "NEIGHBOURING BEATS (final text)\n"
            + "\n".join(f"{n.get('beatId')}: {_beat_line(n.get('speaker'), n.get('text'))}" for n in neighbours)
        )
    parts.append(
        "Return JSON: category (exactly one ID above; use other if none fits, wording if only the phrasing "
        "changed), confidence (0 to 1, how sure you are), and evidence (one sentence on what differs and why "
        "that category; you may quote the source paragraphs). JSON only."
    )
    return "\n\n".join(parts)


ACTIVE_RC3_CORRECTION_LABEL_PROMPT = PromptTemplate(
    id="rc3_correction_label",
    version="v1",
    model=MODEL_NAME,
    _render=_render_label,
    _hash_extra=(repr(RESPONSE_SCHEMA), repr(CATEGORY_MEANINGS)),
)
