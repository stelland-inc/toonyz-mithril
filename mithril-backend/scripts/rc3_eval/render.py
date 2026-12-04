"""Readable HTML for an RC3 eval case: paragraphs with their numbers, names in place of entity IDs (#1076 W3, S8).

Shared with #1075 (its plan step 10 adds ``script_html``). Everything that reaches the page is HTML-escaped.
"""

from __future__ import annotations

import html
from typing import Any

from app.core.rc3_script import entity_names, glossary_entries
from scripts.rc3_eval.draft_case import readable_names
from scripts.rc3_eval.ids import ENTITY_ID


def variant_names(glossary: Any) -> dict[str, str]:
    """A name per variant ID that a reviewer can tell apart (#1073 C5).

    The glossary name, plus the start of the variant's description when two variants share it
    (``미스터리한 남자 (대여섯 살의 어린 남자아이, 얼굴이)``).
    """
    entries = [e for e in glossary_entries(glossary) if e.get("id") and e.get("name")]
    return readable_names(entries)


def replace_ids(text: str, names: dict[str, str]) -> str:
    """``text`` with every known entity ID replaced by its name. Unknown IDs are left as they are."""
    return ENTITY_ID.sub(lambda m: names.get(m.group(0), m.group(0)), text or "")


def paragraph_anchor(ref: str) -> str:
    """The element ID of a paragraph on the page, for links from items."""
    return f"para-{ref}"


def source_html(case: Any, names: dict[str, str] | None = None) -> str:
    """One block per paragraph of a loaded case: its ``P`` number and its text with names, escaped."""
    names = variant_names(case.glossary) if names is None else names
    blocks = []
    for p in case.paragraphs:
        ref = html.escape(p["id"])
        text = html.escape(replace_ids(p["text"], names)).replace("\n", "<br>")
        blocks.append(
            f'<div class="para" id="{paragraph_anchor(ref)}" data-ref="{ref}">'
            f'<span class="pnum">{ref}</span><p>{text}</p></div>'
        )
    return "\n".join(blocks)


def script_html(run: dict[str, Any]) -> str:
    """A run's script for a reader (#1075 B2, G1): scenes and beats, speaker names in place of entity IDs.

    Reads the beats the way ``score.beat_lines`` does (kind, speaker, text) but shows no beat numbers, source refs,
    scene purposes, run IDs, versions, dates or scores, so nothing on the page tells two runs apart but the script.
    """
    names = entity_names(run.get("storyPack") or {})
    scenes = []
    for si, scene in enumerate((run.get("script") or {}).get("scenes") or [], start=1):
        beats = []
        for beat in scene.get("beats") or []:
            kind = str(beat.get("kind") or "beat")
            text = html.escape(replace_ids(str(beat.get("text") or "").strip(), names)).replace("\n", "<br>")
            css = "".join(c for c in kind if c.isalnum() or c in "-_") or "beat"
            if kind == "dialogue":
                actors = beat.get("actor_refs") or []
                speaker = html.escape(names.get(actors[0], "unknown speaker") if actors else "unknown speaker")
                beats.append(f'<p class="beat {css}"><span class="speaker">{speaker}</span> {text}</p>')
            else:
                beats.append(f'<p class="beat {css}">{text}</p>')
        scenes.append(f'<section class="scene"><h4>Scene {si}</h4>\n' + "\n".join(beats) + "</section>")
    return "\n".join(scenes)
