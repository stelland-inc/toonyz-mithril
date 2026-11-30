"""RC3 eval: draft a case's answer key and contract from the episode text (#1073 D2).

One call reads the numbered paragraphs (and, when the team has them, the existing scene labels) and proposes
what a viewer must be able to answer, the moments the script must keep, the lines that must stay word for word
and the ending. A PD corrects the draft; it is never used as truth until then (C4).

The response schema is a module constant so a change to it moves the content hash.
"""

from typing import Any

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

MIN_QUESTIONS, MAX_QUESTIONS = 3, 6
MIN_MOMENTS, MAX_MOMENTS = 2, 5
MAX_MUST_NOT = 3

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "a": {"type": "string"},
                    "source_refs": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["q", "a", "source_refs"],
            },
        },
        "required_moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "source_refs": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["description", "source_refs"],
            },
        },
        "locked_lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "speaker_id": {"type": "string"},
                    "source_ref": {"type": "string"},
                },
                "required": ["text", "speaker_id", "source_ref"],
            },
        },
        "ending_ref": {"type": "string"},
        "must_not": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["questions", "required_moments", "locked_lines", "ending_ref", "must_not"],
}

_LABEL_FIELDS = (
    ("scene_summary", "summary"),
    ("must_keep_element", "must keep"),
    ("evidence", "evidence"),
    ("viewer_question", "viewer question"),
)


def _render_case_draft(
    paragraphs: list[dict[str, str]],
    names: list[tuple[str, str, str, str]] | None = None,
    labels: list[dict[str, Any]] | None = None,
) -> str:
    """``names`` is ``(id, type, name, description)`` per glossary variant (``glossary_entries``)."""
    text = "\n".join(f"{p['id']}: {p['text']}" for p in paragraphs)
    parts = [
        "You help a producer prepare a test for an adaptation of a story episode into a short video script. "
        "Below is the episode, one numbered paragraph per line (the text may be in Korean). "
        "Propose the answer key for the test. Use only paragraph IDs that appear below.",
        f"EPISODE\n{text}",
    ]
    if names:
        rows = "\n".join(
            f"{entity_id} ({(kind or 'entity').lower()}): {name}" + (f", {description}" if description else "")
            for entity_id, kind, name, description in names
        )
        parts.append(
            "ENTITIES: the episode text uses these IDs for people, places and things. One person can have several "
            "IDs (for example as a child and as an adult). In questions, answers, descriptions and wrong readings, "
            "write the name, never the ID. Quoted lines stay exactly as in the text.\n" + rows
        )
    if labels:
        lines = []
        for label in labels:
            fields = [f"{name}: {label[key]}" for key, name in _LABEL_FIELDS if label.get(key)]
            if fields:
                lines.append("- " + " | ".join(fields))
        if lines:
            parts.append(
                "EARLIER NOTES on this episode, written by a person or an earlier tool. They may be wrong; "
                "check them against the text.\n" + "\n".join(lines)
            )
    parts.append(
        "Write:\n"
        f"1. {MIN_QUESTIONS} to {MAX_QUESTIONS} questions a viewer who sees only the finished video must be able "
        "to answer to follow the story. Give each a short answer and the paragraph IDs that support it. "
        "Ask about events, reasons, relationships and turns, not about wording.\n"
        f"2. {MIN_MOMENTS} to {MAX_MOMENTS} required moments: what the video must show for the story to hold, "
        "each with a one-line description and its paragraph IDs.\n"
        "3. Locked lines: dialogue that must stay word for word (a promise, a threat, a key reveal, a line that "
        "is echoed later). Quote each exactly as written in its paragraph, with speaker_id: the ID of the one who "
        "says it, exactly as it appears in ENTITIES (the ID for that age or form), and the paragraph ID. "
        "Fewer is better; give none if no line is that important.\n"
        "4. ending_ref: the paragraph ID of the last event the video must reach.\n"
        f"5. Up to {MAX_MUST_NOT} wrong readings: things a careless adaptation might say or show that are not "
        "true in this episode (for example a dream treated as real). Each as a short statement of the wrong "
        "claim. Give none if you see no real risk.\n"
        "Return JSON only."
    )
    return "\n\n".join(parts)


ACTIVE_RC3_EVAL_CASE_DRAFT_PROMPT = PromptTemplate(
    id="rc3_eval_case_draft",
    version="v2",
    model=MODEL_NAME,
    _render=_render_case_draft,
    _hash_extra=(
        repr(RESPONSE_SCHEMA),
        repr(_LABEL_FIELDS),
        str((MIN_QUESTIONS, MAX_QUESTIONS, MIN_MOMENTS, MAX_MOMENTS, MAX_MUST_NOT)),
    ),
)
