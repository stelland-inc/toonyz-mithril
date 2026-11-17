"""Probe: what actually suppresses the intermittent grid in character master sheets?

The sheet prompt forbids grids in words ("do not draw any grid lines, boxes, borders, or
frames"), yet grids still appear on some runs. Negation is weak conditioning and fights a
strong prior — training data labelled "character design sheet" is overwhelmingly gridded.
This measures which intervention actually moves the grid rate.

Arms form a ladder; each step changes exactly ONE variable against the one before it, so a
drop in grid rate is attributable. Changing aspect + wording + template at once would tell
you that something worked but not what.

    A0  current prompt, no template      baseline — reproduces today's behavior
    A1  revised prompt, no template      isolates wording (positive vs negation)
    A2  revised prompt, labels template  isolates the template itself
    A3  revised prompt, fill template    isolates labels-only vs gray-fill extents
    A6  shipped prompt + blank + GATE    residual grid rate after the reroll gate

A6 is the shipped config (A5) with the grid reroll gate on top: it regenerates when a grid is
detected, up to MAX_GRID_REROLLS times, exactly as prop_design_sheet_generation.py does at runtime.
Its grid rate against A5's shows what the gate buys. The gate's reroll decision uses the same
panel_separation rubric as app/core/grid_detector.py (copied inline below rather than imported, so
this script stays free of the app's Redis/config imports).

Aspect is fixed at 16:9 — the one PropListView submits today — so it is not a variable here.
Every arm describes the same 4-row structure as the shipped prompt (5/5/5/7).

No character reference images are sent — this isolates layout. Real generations also carry
mannequin/base-sheet refs, which may shift the rate on their own; probe that separately.

Model is pinned to the one prop design actually uses (see providers/image/gemini.py).

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_character_sheet_layout.py --dry-run
    python mithril-backend/scripts/probe_character_sheet_layout.py --runs 20 --yes

Outputs <out>/<arm>/<nn>.png, results.json, and contact_sheet.html for eyeballing.
"""

import argparse
import asyncio
import base64
import io
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = REPO_ROOT / "public" / "mithril" / "character-master"

IMAGE_MODEL = "gemini-3-pro-image-preview"
JUDGE_MODEL = "gemini-3.5-flash-lite"

MAX_CONCURRENCY = 4

# Mirrors MAX_GRID_REROLLS in prop_design_sheet_generation.py — keep in sync so A6 measures the
# gate the handler actually ships.
MAX_GRID_REROLLS = 2

CHARACTER = {
    "name": "HAN YEOREUM",
    "description": (
        "A 19-year-old woman with long silver hair tied in a high ponytail, violet eyes, "
        "wearing a navy military academy coat with gold trim and black knee-high boots."
    ),
    "genre": "Fantasy",
}

LOCK_LIST = "hair color, eye color, and core costume design (ornaments, patterns, signature colors)"

# The "blank" template is generated in-memory, matching make_blank_page() in
# app/services/image_processor.py (LAYOUT_PAGE_SIZES). It is NOT a file on disk — runtime never reads
# one either — so the blank arms exercise the exact page the handler ships, not a stand-in.
#
# Values are duplicated rather than imported on purpose: this script stays free of the app's
# Redis/config imports (see the module docstring). That makes them a drift risk — if the blank arms
# are to mean anything, LAYOUT_PAGE_SIZES and LAYOUT_PAGE_COLOR must match image_processor.py.
LAYOUT_PAGE_SIZES = {
    "16:9": (4096, 2304),
    "9:16": (2304, 4096),
    "1:1": (4096, 4096),
}
# Mirrors LAYOUT_PAGE_COLOR in app/services/image_processor.py. Was "#FFFFFF" for the original
# 80-run measurement; the sheet has since moved to a neutral mid-grey ground.
LAYOUT_PAGE_COLOR = "#808080"


def blank_page_bytes(aspect: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", LAYOUT_PAGE_SIZES[aspect], LAYOUT_PAGE_COLOR).save(buffer, format="PNG")
    return buffer.getvalue()


def current_prompt(name: str, description: str, genre: str) -> str:
    """Mirrors buildCharacterIdentitySheetPrompt in PropDesigner/types.ts (no reference image)."""
    return (
        f'2d anime character complete design sheet on a clean white background for "{name}", '
        f"Build this character's appearance, outfit, hair, and colors entirely from the description below. "
        f"Arrange all panels in evenly-spaced, aligned rows and columns with clear whitespace gaps between "
        f"them; do not draw any grid lines, boxes, borders, or frames around the panels — separate them by "
        f"spacing only. No overlaps, no insets on top of other panels. Row one, a turnaround of the same "
        f"character in one consistent outfit and proportions: front, left side, right side, back, and a solid "
        f"black silhouette. The left-side and right-side profile views must face opposite directions — the "
        f"left-side view faces left and the right-side view faces right — not both facing the same way. Row "
        f"two, five face close-ups with these expressions: smile, surprise, angry, sad, and worried. Row three, "
        f"five face close-ups showing mouth shapes A, E, I, O, and U. Row four, four full-body motion poses — "
        f"walking, running, sitting, jumping — followed by the same standing pose under three lighting "
        f"conditions: daylight, backlit, and night. The three lighting panels are full body only, identical "
        f"pose, on the same clean white background as every other panel — no colored, dark, or scenic backdrop "
        f"behind them; only the light falling on the character changes between daylight, backlit, and night. "
        f'Label every panel in English only. Stamp a small "[DO NOT CHANGE]" note in the top-right corner '
        f"listing what is locked: {LOCK_LIST}. Keep hair, eye color, facial features, outfit, and proportions "
        f"identical across every panel. Do not add any props, bags, accessories, or objects that are not in the "
        f"reference image or description. {description} {genre}."
    )


def revised_prompt(name: str, description: str, genre: str, with_template: str | None, v2: bool = False) -> str:
    """Positive framing only.

    STALE relative to what ships. This mirrors buildCharacterIdentitySheetPrompt as of the original
    80-run measurement; the shipped prompt has since gained head-crop and hands-empty rules, swapped
    the "worried" expression for "neutral", and moved the page from white to neutral mid-grey. Re-sync
    this body against PropDesigner/types.ts before rerunning, or the arms measure a prompt nobody uses.

    Deliberately contains none of the tokens 'grid', 'border', 'box', 'frame', or the phrase
    'character design sheet' — naming a thing while forbidding it still conditions on it, and
    that phrase is the strongest gridded-sheet trigger in the prompt.

    v2 targets the two failures the probe showed are systematic rather than random, which a
    retry gate cannot fix at any affordable cost:

    night_panel_dark_backdrop (12-19/20 in EVERY arm) — "night" reads as a scene, so the model
    paints a night scene. v2 never describes a time of day, only the light landing on the body,
    and asks for cut-out figures so the page has to continue behind them.

    duplicate_labels (15/20 with the template, 1/20 without) — the template draws labels above
    each slot while the prompt separately says "Label every panel", so the model does both. v2
    states the label is printed once, in the position the template already shows.
    """
    if with_template == "blank":
        # The blank page carries no slots, so it cannot be described as showing an arrangement.
        template_clause = (
            "The first image is the page to draw on: one clean, unbroken white page. Everything you "
            "draw sits directly on it, and it stays unbroken white behind every panel. "
        )
    elif with_template:
        template_clause = (
            "The first image is a blank layout template. It shows where each panel belongs and what "
            "it is labeled, and contains no character. Reproduce that exact arrangement. "
        )
    else:
        template_clause = ""
    if v2:
        lighting_clause = (
            "Row four, four full-body motion poses — walking, running, sitting, jumping — followed by three "
            "more copies of that same standing figure, each cut out and placed directly on the white page, "
            "labeled DAYLIGHT, BACKLIGHT and NIGHT. All three hold the identical pose and the white page "
            "continues unbroken behind each of them. They differ only in the light landing on the body: warm "
            "sunlight, a rim light from behind, and cool blue moonlight. "
        )
        label_clause = (
            "Print each panel's label once, in English, above its panel, in the position the template shows. "
        )
    else:
        lighting_clause = (
            "Row four, four full-body motion poses — walking, running, sitting, jumping — followed by the same "
            "standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, "
            "on the same white page as every other panel, with only the light on the character changing. "
        )
        label_clause = "Label every panel in English only. "
    return (
        f'{template_clause}2d anime character reference panels for "{name}", drawn on one continuous '
        f"unbroken white page. Every panel floats directly on that shared white page, separated from its "
        f"neighbours by empty white space alone. Build the character's appearance, outfit, hair, and colors "
        f"entirely from the description below. Row one, a turnaround of the same character in one consistent "
        f"outfit and proportions: front, left side, right side, back, and a solid black silhouette. The "
        f"left-side view faces left and the right-side view faces right, facing opposite directions. Row two, "
        f"five face close-ups: smile, surprise, angry, sad, worried. Row three, five face close-ups showing "
        f"mouth shapes A, E, I, O, U. "
        f"{lighting_clause}"
        f"{label_clause}"
        f"In the top-right corner, print the words "
        f"DO NOT CHANGE followed by: {LOCK_LIST}. Keep hair, eye color, facial features, outfit, and "
        f"proportions identical across every panel. {description} {genre}."
    )


@dataclass
class Arm:
    id: str
    prompt_style: str
    aspect: str
    template: str | None
    grid_gate: bool = False  # reroll on a detected grid, like the shipped handler

    def template_path(self) -> Path | None:
        # "blank" is synthesized in-memory (blank_page_bytes), so it has no file on disk.
        if self.template is None or self.template == "blank":
            return None
        tag = self.aspect.replace(":", "x")
        suffix = "" if self.template == "labels" else f"_{self.template}"
        return TEMPLATE_DIR / f"character_master_template_{tag}{suffix}.png"

    def template_bytes(self) -> bytes | None:
        """PNG bytes of the layout image sent with this arm, or None if it sends no template."""
        if self.template == "blank":
            return blank_page_bytes(self.aspect)
        path = self.template_path()
        return path.read_bytes() if path else None

    def build_prompt(self) -> str:
        if self.prompt_style == "current":
            return current_prompt(**CHARACTER)
        return revised_prompt(
            **CHARACTER,
            with_template=self.template,
            v2=self.prompt_style == "revised_v2",
        )


ASPECT = "16:9"

ARMS = [
    Arm("A0_current_none", "current", ASPECT, None),
    Arm("A1_revised_none", "revised", ASPECT, None),
    Arm("A2_revised_labels", "revised", ASPECT, "labels"),
    Arm("A3_revised_fill", "revised", ASPECT, "fill"),
    Arm("A4_revised_v2_labels", "revised_v2", ASPECT, "labels"),
    Arm("A5_revised_blank", "revised", ASPECT, "blank"),
    # A6: grid retry gate. Measured no benefit (run 20260720_095447) and was NOT shipped — the gate
    # judge false-positived most rerolls and real grids stuck through them. Kept to re-measure if the
    # base grid rate ever rises.
    Arm("A6_revised_blank_gate", "revised", ASPECT, "blank", grid_gate=True),
    # A7: v2 night wording on the shipped blank surface (only the lighting/label clauses differ from
    # A5). Meant to suppress the NIGHT dark backdrop — it made it WORSE (nightBG A5 6/20 -> A7 10/20,
    # run 20260720_095447) and dragged grid/rows down too. NOT shipped. Night is systematic, not
    # prompt-movable; the intended fix is a deterministic post-gen composite of the night panel.
    Arm("A7_revised_v2_blank", "revised_v2", ASPECT, "blank"),
]

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "has_grid_or_border": {
            "type": "boolean",
            "description": "True if ANY drawn line, box, border, frame, or cell separates panels.",
        },
        "separation_style": {
            "type": "string",
            "enum": ["whitespace_only", "drawn_lines", "boxes_or_frames", "mixed"],
        },
        "panel_count": {"type": "integer"},
        "character_present": {"type": "boolean"},
        "notes": {"type": "string"},
    },
    "required": ["has_grid_or_border", "separation_style", "panel_count", "character_present", "notes"],
}

JUDGE_PROMPT = (
    "This is a generated anime character reference sheet. Report only what is visually present. "
    "has_grid_or_border must be true if ANY drawn line, rectangle, box, border, frame, or cell "
    "outline separates or surrounds the panels. It must be false ONLY if panels are separated by "
    "empty whitespace alone. Panel labels and text are not borders. Count the character panels. "
    "character_present is false if the page is blank or shows only text."
)


@dataclass
class Result:
    arm: str
    run: int
    path: str
    error: str | None = None
    judge: dict = field(default_factory=dict)
    attempts: int = 1  # image generations spent (>1 only on gate arms that rerolled)


async def generate(client: genai.Client, arm: Arm, prompt: str) -> bytes:
    parts: list = [types.Part.from_text(text=prompt)]

    template_bytes = arm.template_bytes()
    if template_bytes:
        # Matches the labelled-group pattern in providers/image/gemini.py: a text part naming
        # the role of the images that follow, so the model does not conflate reference classes.
        parts.append(
            types.Part.from_text(
                text="LAYOUT TEMPLATE — this image defines panel placement ONLY. Reproduce this exact "
                "arrangement on one continuous white page. It contains no character; do not copy its "
                "text verbatim."
            )
        )
        parts.append(types.Part.from_bytes(data=template_bytes, mime_type="image/png"))

    def _call():
        return client.models.generate_content(
            model=IMAGE_MODEL,
            contents=types.Content(role="user", parts=parts),
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=arm.aspect),
            ),
        )

    response = await asyncio.to_thread(_call)
    for candidate in response.candidates or []:
        for part in (candidate.content.parts if candidate.content else []) or []:
            if getattr(part, "inline_data", None) and part.inline_data.data:
                return part.inline_data.data
    raise RuntimeError("no image in response")


async def judge(client: genai.Client, image_bytes: bytes) -> dict:
    def _call():
        return client.models.generate_content(
            model=JUDGE_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=JUDGE_PROMPT),
                    types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=JUDGE_SCHEMA,
            ),
        )

    response = await asyncio.to_thread(_call)
    return json.loads(response.text)


# Gate rubric — copied from app/core/grid_detector.py, which took it from
# rejudge_character_sheet_layout.py. Judges CHARACTER-PANEL separation only, so the reroll fires on
# a real grid and not on the night backdrop / title rule the v1 JUDGE_PROMPT conflates with one.
GATE_SCHEMA = {
    "type": "object",
    "properties": {
        "separation_evidence": {"type": "string"},
        "panel_separation": {
            "type": "string",
            "enum": ["whitespace_only", "drawn_lines", "boxes_or_frames"],
        },
    },
    "required": ["separation_evidence", "panel_separation"],
}

GATE_PROMPT = (
    "This is a generated anime character reference sheet. Report only what is visually present.\n\n"
    "panel_separation is about the CHARACTER PANELS only. Choose boxes_or_frames if panels are "
    "enclosed by rectangles or frames. Choose drawn_lines if lines run between panels. Choose "
    "whitespace_only if panels sit directly on the shared page with nothing but empty space between "
    "them.\n\n"
    "These do NOT count as panel separation:\n"
    "- a dark or colored backdrop behind a NIGHT or BACKLIT panel\n"
    "- a rule under the title\n"
    "- text labels of any kind -> never a border"
)


async def gate_has_grid(client: genai.Client, image_bytes: bytes) -> bool:
    """The shipped gate's reroll decision. Fail-open: any error treats the image as clean."""
    def _call():
        return client.models.generate_content(
            model=JUDGE_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=GATE_PROMPT),
                    types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=GATE_SCHEMA,
            ),
        )

    try:
        response = await asyncio.to_thread(_call)
        return json.loads(response.text)["panel_separation"] in ("drawn_lines", "boxes_or_frames")
    except Exception as exc:
        print(f"  gate judge failed, treating as clean: {exc}", file=sys.stderr)
        return False


async def run_one(client, arm: Arm, run: int, out_dir: Path, sem: asyncio.Semaphore) -> Result:
    path = out_dir / arm.id / f"{run:02d}.png"
    async with sem:
        # Gate arms reroll on a detected grid, exactly as the handler does; plain arms run once.
        max_attempts = 1 + MAX_GRID_REROLLS if arm.grid_gate else 1
        image_bytes = None
        attempts = 0
        try:
            for attempts in range(1, max_attempts + 1):
                image_bytes = await generate(client, arm, arm.build_prompt())
                if attempts == max_attempts or not arm.grid_gate:
                    break
                if not await gate_has_grid(client, image_bytes):
                    break  # clean — keep it
                print(f"  {arm.id} run {run:02d}: grid, reroll {attempts}/{MAX_GRID_REROLLS}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(image_bytes)
        except Exception as exc:
            print(f"  {arm.id} run {run}: GENERATE FAILED: {exc}", file=sys.stderr)
            return Result(arm.id, run, str(path), error=str(exc), attempts=attempts)

        try:
            verdict = await judge(client, image_bytes)
        except Exception as exc:
            print(f"  {arm.id} run {run}: JUDGE FAILED: {exc}", file=sys.stderr)
            return Result(arm.id, run, str(path), error=f"judge: {exc}", attempts=attempts)

    flag = "GRID" if verdict["has_grid_or_border"] else "ok  "
    used = f" [{attempts} gen]" if arm.grid_gate else ""
    print(f"  {arm.id} run {run:02d}: {flag} panels={verdict['panel_count']}{used}")
    return Result(arm.id, run, str(path), judge=verdict, attempts=attempts)


def write_contact_sheet(results: list[Result], out_dir: Path) -> Path:
    rows = []
    for arm in ARMS:
        cells = []
        for r in [r for r in results if r.arm == arm.id]:
            if r.error:
                cells.append(f'<figure class="err"><div>ERROR</div><figcaption>{r.run:02d}</figcaption></figure>')
                continue
            grid = r.judge.get("has_grid_or_border")
            rel = Path(r.path).relative_to(out_dir).as_posix()
            cells.append(
                f'<figure class="{"grid" if grid else "ok"}">'
                f'<img src="{rel}" loading="lazy">'
                f'<figcaption>{r.run:02d} {"GRID" if grid else "ok"}</figcaption></figure>'
            )
        rows.append(f"<h2>{arm.id}</h2><div class=row>{''.join(cells)}</div>")

    html = (
        "<!doctype html><meta charset=utf-8><title>character sheet layout probe</title>"
        "<style>body{background:#111;color:#eee;font:14px system-ui;padding:24px}"
        ".row{display:flex;flex-wrap:wrap;gap:8px}figure{margin:0;width:220px}"
        "img{width:100%;background:#fff;border:3px solid transparent}"
        ".grid img{border-color:#e5484d}.ok img{border-color:#30a46c}"
        ".err{color:#e5484d;display:grid;place-items:center;height:220px;border:1px dashed #444}"
        "figcaption{font-size:11px;padding-top:4px}</style>" + "".join(rows)
    )
    path = out_dir / "contact_sheet.html"
    path.write_text(html, encoding="utf-8")
    return path


def summarize(results: list[Result]) -> None:
    print(f"\n{'arm':<24} {'grid rate':>10} {'panels':>8} {'avg gens':>9} {'errors':>7}")
    for arm in ARMS:
        rs = [r for r in results if r.arm == arm.id]
        ok = [r for r in rs if not r.error]
        if not ok:
            print(f"{arm.id:<24} {'—':>10} {'—':>8} {'—':>9} {len(rs):>7}")
            continue
        grids = sum(1 for r in ok if r.judge["has_grid_or_border"])
        panels = sum(r.judge["panel_count"] for r in ok) / len(ok)
        gens = sum(r.attempts for r in ok) / len(ok)
        print(f"{arm.id:<24} {f'{grids}/{len(ok)}':>10} {panels:>8.1f} {gens:>9.2f} {len(rs) - len(ok):>7}")
    print("\nExpected 22 panels. Judge is a model — spot-check contact_sheet.html before trusting it.")
    print("avg gens > 1 means the gate rerolled; that many paid image calls per final sheet.")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--arms", nargs="*", help="arm id prefixes to include (default: all)")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / ".probe")
    parser.add_argument("--dry-run", action="store_true", help="print prompts and planned cost, call nothing")
    parser.add_argument("--yes", action="store_true", help="required to spend API calls")
    args = parser.parse_args()

    arms = [a for a in ARMS if not args.arms or any(a.id.startswith(p) for p in args.arms)]
    planned = len(arms) * args.runs

    if args.dry_run:
        for arm in arms:
            tpl = arm.template_path()
            label = tpl.name if tpl else ("blank (in-memory)" if arm.template == "blank" else "none")
            print(f"\n===== {arm.id} | aspect={arm.aspect} | template={label}")
            print(arm.build_prompt())
        gate_runs = sum(args.runs for a in arms if a.grid_gate)
        gate_worst = gate_runs * (MAX_GRID_REROLLS * 2)  # each reroll = 1 extra gen + 1 gate judge
        print(
            f"\n{planned} image calls + {planned} judge calls across {len(arms)} arms; "
            f"gate arms add up to {gate_worst} more calls if every run rerolls to the limit."
        )
        return 0

    missing = [str(a.template_path()) for a in arms if a.template_path() and not a.template_path().exists()]
    if missing:
        print("Missing templates — run generate_character_master_template.py first:", file=sys.stderr)
        print("\n".join(missing), file=sys.stderr)
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    if not args.yes:
        print(f"This spends {planned} {IMAGE_MODEL} calls + {planned} judge calls. Re-run with --yes.")
        return 1

    out_dir = args.out / datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    client = genai.Client(api_key=api_key)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    print(f"{planned} generations -> {out_dir}")
    results = await asyncio.gather(
        *(run_one(client, arm, run, out_dir, sem) for arm in arms for run in range(1, args.runs + 1))
    )
    results = list(results)

    (out_dir / "results.json").write_text(
        json.dumps([r.__dict__ for r in results], indent=2), encoding="utf-8"
    )
    sheet = write_contact_sheet(results, out_dir)
    summarize(results)
    print(f"\n{sheet}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
