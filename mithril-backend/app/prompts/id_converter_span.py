"""RC3-01 span tagging prompt: the model points at references in numbered lines; it never rewrites the story.

A sibling of the tag-only chunk prompts in ``id_converter.py``, which stay byte-identical (Pipeline A keeps using
them). The backend checks and applies the references (``app/core/span_tagging.py``).
"""

from app.prompts.base import PromptTemplate

_SPAN_INSTRUCTIONS = """
Task: find the references to glossary entities in the numbered story lines below and list them as JSON.
Do NOT rewrite, translate, summarise or repeat the story. The backend puts the IDs into the original text;
you only point at the words.

Return one JSON object and nothing else:
{"references": [...], "unresolved": [...]}

Each item of "references":
- "line": the number before "|" of the line the words are on.
- "text": the referring word or words exactly as written in that line, with the particle attached to the last
  word ("나린은", "그녀의", "핸드폰을", "로잘린 드 아나타를"). Copy every character exactly. Do not include
  words that only describe the entity ("시녀장 마리를" → "마리를").
- "occurrence": 1 if this exact text appears once in the line; otherwise which appearance it is, counting
  from the start of the line.
- "id": the variant ID from the glossary.
- "kind": "name" (the entity's name or a word of it), "title" (a title that is part of the glossary name),
  "alias" (another name for the entity) or "pronoun" (그녀, 그, 그분, 그자, 자신, 자기, 제, 저).
- "evidence": at most 60 characters: why this ID (for a pronoun, who was named just before).

Each item of "unresolved": "line", "text", "occurrence" and a short "reason", for references you are not sure
about. Leave them out of "references".

Rules:
1. Tag names and words of names of glossary entities. When a character has several variants, pick the one that
   fits this moment (time period, lasting appearance); keep the variant in use unless the story clearly changes it.
2. Tag a personal pronoun only when it is certain which glossary character it means AND the story has already
   named that character by that point. If two characters could be meant, put it under "unresolved".
3. Never tag common nouns or descriptions (남자, 소년, 여자아이, 그 남자, 웬 남자, 아이, a description of looks),
   even when you know who is meant. The story may be keeping someone's identity hidden; do not reveal it.
4. Never tag times, dates, weather, the sky, feelings or descriptive phrases as places or items. Tag a place or an
   item only by its name or a word of its name.
5. Never tag anything inside quotation marks (“…”, "…", ‘…’, 「…」, 『…』): dialogue and thoughts stay as written.
6. Use only IDs from the glossary. Never invent an ID.
7. When unsure, leave it out or put it under "unresolved". A missing tag is acceptable; a wrong tag is not.
"""


def _glossary_lines(glossary: list[dict]) -> str:
    lines = []
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict) or not variant.get("id"):
                continue
            fields = [str(variant["id"]), str(entity.get("type") or ""), str(entity.get("name") or ""),
                      str(variant.get("description") or "")]
            if variant.get("gender") in ("male", "female"):
                fields.append(variant["gender"])
            lines.append(" | ".join(fields))
    return "\n".join(lines)


def _render_span_prompt(
    numbered_lines: str,
    glossary: list[dict],
    previous_context: str,
    named_so_far: list[str],
    variants_in_use: dict[str, str],
) -> str:
    named = ", ".join(named_so_far) if named_so_far else "(none yet)"
    in_use = ", ".join(f"{name}: {vid}" for name, vid in variants_in_use.items()) or "(none)"
    return (
        f"{_SPAN_INSTRUCTIONS}\n"
        f"GLOSSARY (one line per variant: ID | type | name | description [| gender]):\n{_glossary_lines(glossary)}\n\n"
        f"CHARACTERS THE STORY HAS NAMED BEFORE THESE LINES: {named}\n"
        f"VARIANTS IN USE AT THE END OF THE PREVIOUS PART: {in_use}\n\n"
        f"PREVIOUS CONTEXT (for continuity only; do not tag):\n{previous_context}\n\n"
        f"STORY LINES:\n{numbered_lines}\n"
    )


ACTIVE_ID_CONVERTER_SPAN_PROMPT = PromptTemplate(
    id="id_converter_span_tagging",
    version="v1",
    model="",  # chosen at runtime via settings.id_converter_llm_model, like the chunk prompts
    _render=_render_span_prompt,
    _hash_extra=(_SPAN_INSTRUCTIONS,),
)
