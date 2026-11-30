"""Regenerate the RC3 Prompt Map page from the live prompt code.

Usage (from mithril-backend/):
    .venv/Scripts/python -m scripts.rc3_prompt_map            # Windows
    .venv/bin/python -m scripts.rc3_prompt_map                # macOS / Linux
    ... -m scripts.rc3_prompt_map --out path/to/page.html

`template.html` holds the page prose and layout. Every prompt block in it is a `{{key}}`
marker and every version is a `{{v:<template id>}}` marker. This script fills them from the
code that actually builds each prompt, so a prompt edit or version bump shows up on the
next run with no hand copying:

- backend: `app/prompts/rc3_templates.py`, `rc3_language.py`, `rc3_place_ids.py`,
  `id_converter.py`, `image.py`, the RC3 package `.txt` files, `core/rc3_storyboard.py`,
  `core/lipsync_warp.py`, and the label strings in `providers/image/gemini.py`;
- frontend: the stage 41 sheet builders, through `sheet_prompts.ts` (run with `npx tsx`)
  and the background builder in `useGuidedPropBgDesign.ts` (read as text).

It fails when a marker has no value or a source it reads has moved, and it warns when the
prompt registry has an `rc3_*` / `id_converter_*` template the page does not cover. Prose
around the prompts (what a stage does, gates, payload shapes) is hand-written in the
template; edit it there when behaviour changes.

After a run, ask Claude to republish the output to the existing artifact URL.
"""

from __future__ import annotations

import argparse
import ast
import datetime as _dt
import html
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
REPO = BACKEND.parent
TEMPLATE = HERE / "template.html"
DEFAULT_OUT = HERE / "out" / "rc3-prompt-map.html"

# Template ids the page documents; anything else with these prefixes triggers a warning.
COVERED_IDS = {
    "rc3_story_understanding",
    "rc3_adaptation_script",
    "rc3_direction",
    "rc3_storyboard",
    "rc3_video_request",
    "rc3_semantic_review",
    "id_converter_glossary",
    "id_converter_glossary_source_facts",
    "id_converter_glossary_source_facts_places",
    "id_converter_chunk",
    "id_converter_chunk_tag_only",
    "id_converter_chunk_tag_only_places",
    "image_generation",
    "image_reference_roles",
}
WATCHED_PREFIXES = ("rc3_", "id_converter_")

# Gate defaults the template's prose states; a mismatch means the prose is stale.
EXPECTED_GATE_DEFAULTS = {
    "id_converter_tag_only_enabled": True,
    "id_converter_glossary_source_facts_enabled": False,
    "id_converter_place_tags_enabled": False,
    "rc3_semantic_review_enabled": False,
}

# Markers whose value is HTML, not text to escape.
RAW_KEYS = {"stamp"}

MARKER = re.compile(r"\{\{([a-z0-9_:]+)\}\}")


class SourceMoved(Exception):
    """A source this script reads no longer has the shape it expects."""


def _one(pattern: str, text: str, what: str, flags: int = re.S) -> str:
    match = re.search(pattern, text, flags)
    if not match:
        raise SourceMoved(f"could not find {what}")
    return match.group(1)


def _gemini_label(strings: list[str], prefix: str) -> str:
    found = [s for s in strings if s.startswith(prefix)]
    if len(found) != 1:
        raise SourceMoved(f"providers/image/gemini.py: expected one label starting {prefix!r}, found {len(found)}")
    return found[0]


def backend_values() -> tuple[dict[str, str], dict[str, str]]:
    from app.core import lipsync_warp, rc3_storyboard
    from app.prompts import id_converter as ic
    from app.prompts import image as im
    from app.prompts import rc3_templates as t
    from app.prompts.rc3_language import (
        ADAPTATION,
        DIRECTION,
        SEMANTIC_REVIEW,
        STORY,
        STORYBOARD,
        VIDEO_REQUEST,
        language_lines,
    )
    from app.prompts.registry import ALL_PROMPT_TEMPLATES
    from app.providers.image.gemini import reference_intro

    versions = {tpl.id: tpl.version for tpl in ALL_PROMPT_TEMPLATES}
    missing = sorted(COVERED_IDS - versions.keys())
    if missing:
        raise SourceMoved(f"templates no longer in the registry: {', '.join(missing)}")
    uncovered = sorted(
        i for i in versions if i.startswith(WATCHED_PREFIXES) and i not in COVERED_IDS
    )
    for i in uncovered:
        print(f"WARNING: registry template {i!r} is not on the page; add it to template.html", file=sys.stderr)

    # Source-facts Elisa examples are an inline replacement; take them from the built prompt.
    elisa = "\n".join(
        line for line in ic.GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT.splitlines() if "-> C_ELISA_" in line
    )
    if "genderEvidence" not in elisa:
        raise SourceMoved("source-facts Elisa examples no longer carry genderEvidence")

    chunk = ic.ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT.render(
        chunk_text="{chunk_text}", glossary=[], previous_context="{previous_context}"
    )
    chunk = chunk.replace("GLOSSARY:\n\n", "GLOSSARY:\n{glossary}\n")

    gemini_src = (BACKEND / "app" / "providers" / "image" / "gemini.py").read_text(encoding="utf-8")
    strings = [
        n.value for n in ast.walk(ast.parse(gemini_src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]

    role_words = list(dict.fromkeys(im.REFERENCE_ROLE_TAGS.values()))
    intro = im.ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(part="intro", index=0, label="{name}", role="sheet")
    intro = intro.replace("Reference 1", "Reference {n}").replace("(sheet)", "({" + "|".join(role_words) + "})")
    roles = f"{im.REFERENCE_ROLES_HEADER}\n{intro}     ← one line per image\n{im.REFERENCE_ROLES_CLOSING}"

    named_intro = reference_intro(0, "{name}").replace("image 1", "image {n}")
    named = f"{_gemini_label(strings, 'NAMED REFERENCE IMAGES')}\n{named_intro}     ← one line per image"

    frame = rc3_storyboard.frame_request(
        {"start_state": "{frame.start_state}", "visual_instruction": "{frame.visual_instruction}", "asset_ids": []},
        {},
    )["prompt"]

    values = {
        "common": t.COMMON_TEXT,
        "p01": t.STORY_UNDERSTANDING_TEXT,
        "p02": t.ADAPTATION_SCRIPT_TEXT,
        "p03": t.DIRECTION_TEXT,
        "p05": t.STORYBOARD_TEXT,
        "p06": t.VIDEO_REQUEST_TEXT,
        "a04": t._read("04_assets.txt"),
        "p07": t.SEMANTIC_REVIEW_TEXT,
        "a08": t._read("08_media_review.txt"),
        "l_story": language_lines(STORY),
        "l_adapt": language_lines(ADAPTATION),
        "l_review": language_lines(SEMANTIC_REVIEW),
        "l_dir": language_lines(DIRECTION),
        "l_sb": language_lines(STORYBOARD),
        "l_vid": language_lines(VIDEO_REQUEST),
        "place": t.RC3_PLACE_ID_RULES,
        "gloss": ic.GLOSSARY_SYSTEM_PROMPT,
        "sf_gender": ic._SOURCE_FACTS_GENDER_SECTION,
        "sf_suffix": ic._SOURCE_FACTS_ID_RULE,
        "sf_desc": ic._SOURCE_FACTS_DESCRIPTION_RULE,
        "sf_elisa": elisa,
        "places_gloss": ic._PLACES_GLOSSARY_SECTION,
        "chunk": chunk,
        "places_chunk": ic._PLACES_CHUNK_SECTION,
        "frame": frame,
        "roles": roles,
        "named": named,
        "speak": lipsync_warp.speak_prompt("{prompt}", "{spoken_text}"),
        "g_style": _gemini_label(strings, "STYLE ANCHORS — "),
        "g_identity": _gemini_label(strings, "IDENTITY ANCHOR — "),
        "g_pose": _gemini_label(strings, "POSE REFERENCE IMAGES — "),
        "g_prop": _gemini_label(strings, "PROP REFERENCE IMAGES — "),
    }
    return values, versions


def check_gate_defaults() -> None:
    from app.config import Settings

    for name, expected in EXPECTED_GATE_DEFAULTS.items():
        field = Settings.model_fields.get(name)
        if field is None:
            print(f"WARNING: setting {name!r} no longer exists; update the stage 1 gate table", file=sys.stderr)
        elif field.default != expected:
            print(
                f"WARNING: {name} now defaults to {field.default!r}; the stage 1 gate prose says {expected!r}",
                file=sys.stderr,
            )


def frontend_values() -> dict[str, str]:
    helper = HERE / "sheet_prompts.ts"
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    result = subprocess.run(
        [npx, "tsx", str(helper)], cwd=REPO, capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise SourceMoved(f"sheet_prompts.ts failed:\n{result.stderr.strip()}")
    sheets = json.loads(result.stdout)

    base, anchored = sheets["character"], sheets["characterWithAnchor"]
    start = 0
    while start < len(base) and base[start] == anchored[start]:
        start += 1
    end = 0
    while end < len(base) - start and base[-1 - end] == anchored[-1 - end]:
        end += 1
    anchor = anchored[start : len(anchored) - end]
    # The diff is ambiguous around the space before "Row one": slide the insertion left over
    # spaces only, so [ANCHOR] sits right after "failure." where the builder adds it.
    while start > 0 and anchor and anchor[-1] == " " and base[start - 1] == " ":
        start -= 1
        anchor = anchor[-1] + anchor[:-1]
    if not anchor.strip():
        raise SourceMoved("character sheet prompt no longer changes when an identity anchor is set")

    bg_src = (REPO / "src" / "components" / "Mithril" / "Studio" / "hooks" / "useGuidedPropBgDesign.ts").read_text(
        encoding="utf-8"
    )
    bg = _one(r"export function buildBgImagePrompt\([^)]*\)[^{]*\{\s*return `([^`]*)`", bg_src, "buildBgImagePrompt")
    bg = bg.replace("${stylePrompt}", "{style}").replace("${description}", "{description}")
    if "${" in bg:
        raise SourceMoved("buildBgImagePrompt has a new interpolation this script does not map")
    bg_neg = _one(
        r"export function buildBgNegativePrompt\(.*?\n\s*return \"([^\"]+)\";", bg_src, "buildBgNegativePrompt"
    )

    return {
        "char": base[:start] + "[ANCHOR]" + base[start:],
        "char_anchor": anchor,
        "object": sheets["object"],
        "bg": bg,
        "bg_neg": bg_neg,
    }


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def render(values: dict[str, str], versions: dict[str, str]) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    unknown: list[str] = []
    used: set[str] = set()

    def fill(match: re.Match) -> str:
        key = match.group(1)
        if key.startswith("v:"):
            version = versions.get(key[2:])
            if version is None:
                unknown.append(key)
                return match.group(0)
            return html.escape(version)
        if key not in values:
            unknown.append(key)
            return match.group(0)
        used.add(key)
        value = values[key]
        return value if key in RAW_KEYS else html.escape(value.strip("\n"), quote=False)

    # One pass: filled text is never re-scanned, so a prompt containing "{{...}}" is safe.
    page = MARKER.sub(fill, template)
    if unknown:
        raise SourceMoved(f"template markers with no value: {', '.join(sorted(set(unknown)))}")
    for key in sorted(values.keys() - used):
        print(f"WARNING: value {key!r} is not used by template.html", file=sys.stderr)
    return page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output file (default {DEFAULT_OUT})")
    args = parser.parse_args()

    try:
        values, versions = backend_values()
        values.update(frontend_values())
        check_gate_defaults()
        branch, sha = git("rev-parse", "--abbrev-ref", "HEAD"), git("rev-parse", "--short", "HEAD")
        dirty = " + uncommitted changes" if git("status", "--porcelain") else ""
        values["stamp"] = (
            f"generated {_dt.date.today().isoformat()} from "
            f"<code>{html.escape(branch)}</code> @ <code>{html.escape(sha)}</code>{dirty}"
        )
        page = render(values, versions)
    except SourceMoved as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8", newline="\n")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
