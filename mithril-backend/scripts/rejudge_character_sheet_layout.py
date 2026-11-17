"""Re-score an existing probe run with a rubric that separates the conflated failures.

The first rubric asked one boolean, has_grid_or_border, and it silently merged at least three
unrelated defects: a real panel grid, the NIGHT panel drawing itself a dark backdrop, and a
rule under the title. That produced a 55% "grid rate" for an arm whose panels were separated
by whitespace alone. Each defect here gets its own field, and the judge must cite visual
evidence before committing to a verdict — the earlier free-text field was a description of the
character and adjudicated nothing.

Re-judges images already on disk. Generates nothing; costs judge calls only.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/rejudge_character_sheet_layout.py --yes
"""

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path

from google import genai
from google.genai import types

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBE_ROOT = REPO_ROOT / ".probe"

JUDGE_MODEL = "gemini-3.5-flash-lite"
MAX_CONCURRENCY = 8

# The structure the prompt and template both ask for; the judge compares against it.
EXPECTED_ROWS = "row 1: 5 turnaround, row 2: 5 expressions, row 3: 5 mouth shapes, row 4: 7 poses and lighting"

SCHEMA = {
    "type": "object",
    "properties": {
        # Evidence first: the model commits to what it can see before it renders a verdict.
        "separation_evidence": {
            "type": "string",
            "description": "Describe ONLY how panels are separated. Name any drawn line/box/frame and where it is. If nothing separates them but empty space, say so.",
        },
        "panel_separation": {
            "type": "string",
            "enum": ["whitespace_only", "drawn_lines", "boxes_or_frames"],
            "description": "How CHARACTER PANELS are separated from each other.",
        },
        "night_panel_dark_backdrop": {
            "type": "boolean",
            "description": "True if the NIGHT (or BACKLIT) panel sits on a dark/colored backdrop instead of the white page.",
        },
        "title_rule": {"type": "boolean", "description": "True if a horizontal rule/line is drawn under the title."},
        "duplicate_labels": {
            "type": "boolean",
            "description": "True if panels are labeled twice, e.g. the same label both above and below a panel.",
        },
        "row_structure_observed": {
            "type": "string",
            "description": "Panels per row, top to bottom, as slash-separated counts, e.g. '6/10/7'.",
        },
        "matches_expected_rows": {"type": "boolean", "description": f"True if rows match exactly: {EXPECTED_ROWS}"},
        "panel_count": {"type": "integer"},
    },
    "required": [
        "separation_evidence",
        "panel_separation",
        "night_panel_dark_backdrop",
        "title_rule",
        "duplicate_labels",
        "row_structure_observed",
        "matches_expected_rows",
        "panel_count",
    ],
}

PROMPT = (
    "This is a generated anime character reference sheet. Report only what is visually present.\n\n"
    "panel_separation is about the CHARACTER PANELS only. Choose boxes_or_frames if panels are "
    "enclosed by rectangles or frames. Choose drawn_lines if lines run between panels. Choose "
    "whitespace_only if panels sit directly on the shared page with nothing but empty space between "
    "them.\n\n"
    "These do NOT count as panel separation, and must be reported in their own fields instead:\n"
    "- a dark or colored backdrop behind a NIGHT or BACKLIT panel -> night_panel_dark_backdrop\n"
    "- a rule under the title -> title_rule\n"
    "- text labels of any kind -> never a border\n\n"
    f"Expected row structure is {EXPECTED_ROWS}. Report what you actually see in "
    "row_structure_observed regardless of what was expected."
)


async def judge(client: genai.Client, path: Path, sem: asyncio.Semaphore) -> dict:
    async with sem:
        def _call():
            return client.models.generate_content(
                model=JUDGE_MODEL,
                contents=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(text=PROMPT),
                        types.Part.from_bytes(data=path.read_bytes(), mime_type="image/png"),
                    ],
                ),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=SCHEMA,
                ),
            )

        record = {"arm": path.parent.name, "run": int(path.stem), "path": str(path)}
        try:
            response = await asyncio.to_thread(_call)
            record["judge"] = json.loads(response.text)
        except Exception as exc:
            print(f"  {path.parent.name}/{path.name}: JUDGE FAILED: {exc}", file=sys.stderr)
            record["error"] = str(exc)
        return record


def summarize(records: list[dict]) -> None:
    arms = sorted({r["arm"] for r in records})
    print(f"\n{'arm':<20} {'n':>3} {'whitespace':>11} {'lines':>6} {'boxes':>6} {'nightBG':>8} {'titleRule':>10} {'dupLbl':>7} {'rowsOK':>7}")
    for arm in arms:
        ok = [r for r in records if r["arm"] == arm and "judge" in r]
        if not ok:
            continue
        sep = Counter(r["judge"]["panel_separation"] for r in ok)
        n = len(ok)
        count = lambda k: sum(1 for r in ok if r["judge"][k])
        ws = "{}/{}".format(sep["whitespace_only"], n)
        print(
            f"{arm:<20} {n:>3} {ws:>11} {sep['drawn_lines']:>6} "
            f"{sep['boxes_or_frames']:>6} {count('night_panel_dark_backdrop'):>8} {count('title_rule'):>10} "
            f"{count('duplicate_labels'):>7} {count('matches_expected_rows'):>7}"
        )

    print("\nrow structures observed (expected 5/5/5/7):")
    for arm in arms:
        ok = [r for r in records if r["arm"] == arm and "judge" in r]
        shapes = Counter(r["judge"]["row_structure_observed"] for r in ok)
        top = ", ".join(f"{s}×{c}" for s, c in shapes.most_common(4))
        print(f"  {arm:<20} {top}")


def write_contact_sheet(records: list[dict], out_dir: Path) -> Path:
    rows = []
    for arm in sorted({r["arm"] for r in records}):
        cells = []
        for r in sorted([r for r in records if r["arm"] == arm], key=lambda r: r["run"]):
            if "judge" not in r:
                cells.append('<figure class="err"><div>ERROR</div></figure>')
                continue
            j = r["judge"]
            clean = j["panel_separation"] == "whitespace_only"
            flags = "".join(
                [
                    "N" if j["night_panel_dark_backdrop"] else "",
                    "T" if j["title_rule"] else "",
                    "D" if j["duplicate_labels"] else "",
                    "R" if not j["matches_expected_rows"] else "",
                ]
            )
            rel = Path(r["path"]).relative_to(out_dir).as_posix()
            cells.append(
                f'<figure class="{"ok" if clean else "bad"}"><img src="{rel}" loading="lazy">'
                f'<figcaption>{r["run"]:02d} {j["panel_separation"][:10]} '
                f'<b>{flags}</b> {j["row_structure_observed"]}</figcaption></figure>'
            )
        rows.append(f"<h2>{arm}</h2><div class=row>{''.join(cells)}</div>")

    html = (
        "<!doctype html><meta charset=utf-8><title>rejudge</title>"
        "<style>body{background:#111;color:#eee;font:14px system-ui;padding:24px}"
        ".row{display:flex;flex-wrap:wrap;gap:8px}figure{margin:0;width:240px}"
        "img{width:100%;background:#fff;border:3px solid transparent}"
        ".bad img{border-color:#e5484d}.ok img{border-color:#30a46c}"
        ".err{color:#e5484d;display:grid;place-items:center;height:200px;border:1px dashed #444}"
        "figcaption{font-size:11px;padding-top:4px}b{color:#f5a524}</style>"
        "<p>Border: green = panels separated by whitespace only. Flags: "
        "<b>N</b>=night dark backdrop, <b>T</b>=title rule, <b>D</b>=duplicate labels, "
        "<b>R</b>=row structure differs from 5/5/5/7.</p>" + "".join(rows)
    )
    path = out_dir / "contact_sheet_v2.html"
    path.write_text(html, encoding="utf-8")
    return path


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, help="probe run dir (default: latest under .probe/)")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    run_dir = args.run_dir
    if run_dir is None:
        runs = sorted(d for d in PROBE_ROOT.glob("*") if d.is_dir())
        if not runs:
            print(f"no probe runs under {PROBE_ROOT}", file=sys.stderr)
            return 1
        run_dir = runs[-1]

    images = sorted(run_dir.glob("*/*.png"))
    if not images:
        print(f"no images under {run_dir}", file=sys.stderr)
        return 1

    if not args.yes:
        print(f"{len(images)} images in {run_dir}. Costs {len(images)} {JUDGE_MODEL} calls, generates nothing. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    print(f"re-judging {len(images)} images in {run_dir}")
    records = list(await asyncio.gather(*(judge(client, p, sem) for p in images)))

    (run_dir / "rejudge.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    summarize(records)
    print(f"\n{write_contact_sheet(records, run_dir)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
