"""RC3 English prompts (#1122, D4): the sibling of each template that carries the Korean language block.

The sibling is the finished base template with the Korean block taken out and the English block added last, so it has
the final word over the Korean blocks that follow the language block's place. Template selection does not move:
``call_stage`` swaps the finished template by ID. Pure: no I/O, and it never imports the registry.
"""

from __future__ import annotations

import inspect

from app.prompts.base import PromptTemplate
from app.prompts.rc3_language import language_lines, language_lines_en, stage_of_block


def english(template: PromptTemplate) -> PromptTemplate:
    """``template`` writing in English; its own ID, version and hash. Raises ValueError without a Korean block."""
    stage = stage_of_block(template.render())
    if stage is None:
        raise ValueError(f"{template.id} has no language block")

    def render() -> str:
        parts = template.render().split("\n\n" + language_lines(stage))
        if len(parts) != 2:
            raise ValueError(f"{template.id} no longer contains its language block exactly once")
        return "".join(parts) + "\n\n" + language_lines_en(stage)

    return PromptTemplate(
        id=f"{template.id}_en",
        version=f"{template.version}-en",
        model=template.model,
        _render=render,
        _hash_extra=(template.content_hash, language_lines_en(stage)),
    )


def english_siblings(templates: list[PromptTemplate]) -> dict[str, PromptTemplate]:
    """Base ID -> sibling, for every template that renders without arguments and carries a Korean block."""
    return {
        t.id: english(t)
        for t in templates
        if not inspect.signature(t._render).parameters and stage_of_block(t.render()) is not None
    }
