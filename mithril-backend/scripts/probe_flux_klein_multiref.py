#!/usr/bin/env python3
"""
Probe: how does ModelsLab `flux-klein` (FLUX.2-klein-9B) treat a MULTI-image
`init_image` array in img2img?

Context
-------
The webtoon-to-video StyleConverter restyles each panel with a single
`init_image` at `strength: 0.1`. We want to know whether we can *also* feed a
character reference sheet so the restyle keeps characters on-model across panels.

ModelsLab's img2img `init_image` accepts an ARRAY of URLs. What is NOT documented
is how flux-klein combines multiple entries:
  - Is init_image[0] the structure-to-preserve (the panel) and the rest identity
    references?  ... or ...
  - Does it blend/average all of them (which would wreck the panel composition)?
  - Does `strength` apply uniformly across the array?

This script runs a small matrix (single vs multi, image order, strength sweep),
downloads every result, and writes a summary so you can eyeball the behavior.

Requirements
------------
  pip install requests
  export MODELSLAB_API_KEY=...        # or pass --key

`init_image` needs PUBLICLY reachable URLs (S3/CloudFront is fine). Local files
won't work — ModelsLab fetches the URLs server-side. Use a panel crop URL and a
character sheet URL that are already uploaded (e.g. the roster's sheetS3Url /
referenceS3Url, or any public image).

Usage
-----
  python probe_flux_klein_multiref.py \
      --source "https://.../panel.jpg" \
      --sheet  "https://.../character_sheet.png" \
      --prompt "restyle in clean 2D anime style, keep the same characters" \
      --strengths 0.1,0.35,0.6 \
      --out ./flux_klein_probe_out

Add multiple --sheet flags to test 2+ reference sheets in one request.
"""

import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Missing dependency. Run: pip install requests")

IMG2IMG_URL = "https://modelslab.com/api/v6/images/img2img"
MODEL_ID = "flux-klein"

POLL_INTERVAL_S = 5.0
MAX_POLLS = 36  # 36 x 5s = 180s ceiling per job
DOWNLOAD_ATTEMPTS = 8
DOWNLOAD_RETRY_S = 5.0


def submit(key: str, init_images: list[str], prompt: str, strength: str) -> dict:
    """Submit one img2img request. Returns the raw JSON response."""
    payload = {
        "key": key,
        "model_id": MODEL_ID,
        "prompt": prompt,
        "init_image": init_images,  # ARRAY — the thing we're probing
        "samples": "1",
        "strength": str(strength),
        "enhance_prompt": False,
    }
    resp = requests.post(IMG2IMG_URL, json=payload, timeout=60)
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"Non-JSON response ({resp.status_code}): {resp.text[:300]}")
    if resp.status_code == 429:
        raise RuntimeError(f"Rate limited (429): {resp.text[:300]}")
    return data


def poll(fetch_url: str, key: str) -> str:
    """Poll a `fetch_result` URL until an image URL is ready."""
    for attempt in range(1, MAX_POLLS + 1):
        time.sleep(POLL_INTERVAL_S)
        resp = requests.post(fetch_url, json={"key": key}, timeout=30)
        try:
            data = resp.json()
        except ValueError:
            print(f"    poll {attempt}: non-JSON ({resp.status_code})")
            continue
        status = data.get("status")
        print(f"    poll {attempt}/{MAX_POLLS}: status={status}")
        if status == "success" and data.get("output"):
            out = data["output"]
            return out[0] if isinstance(out, list) else out
        if status == "error":
            raise RuntimeError(f"Generation error: {data.get('message', data)}")
        # "processing" / "pending" -> keep polling
    raise RuntimeError(f"Timed out after {MAX_POLLS * POLL_INTERVAL_S:.0f}s")


def resolve_output(data: dict, key: str) -> str:
    """Turn a submit response into a final image URL (immediate or via polling)."""
    status = data.get("status")
    if status == "success" and data.get("output"):
        out = data["output"]
        return out[0] if isinstance(out, list) else out
    if status == "processing":
        fetch_url = data.get("fetch_result")
        if not fetch_url:
            raise RuntimeError("status=processing but no fetch_result URL")
        return poll(fetch_url, key)
    if status == "error":
        raise RuntimeError(f"Submit error: {data.get('message', data)}")
    raise RuntimeError(f"Unexpected response: {json.dumps(data)[:400]}")


def download(url: str, dest: Path) -> None:
    """Download the result image, retrying on 404 (CDN propagation lag)."""
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        resp = requests.get(url, timeout=60, allow_redirects=True)
        if resp.status_code == 404 and attempt < DOWNLOAD_ATTEMPTS:
            print(f"    download {attempt}: 404, retrying in {DOWNLOAD_RETRY_S:.0f}s")
            time.sleep(DOWNLOAD_RETRY_S)
            continue
        resp.raise_for_status()
        dest.write_bytes(resp.content)
        return
    raise RuntimeError(f"Failed to download after {DOWNLOAD_ATTEMPTS} attempts: {url}")


def build_experiments(source: str, sheets: list[str], strengths: list[str]) -> list[dict]:
    """The probe matrix. Each entry: name, init_image array, strength."""
    exps: list[dict] = []

    # Control: single-image img2img (current production behavior) at the
    # lowest strength — establishes the "panel only" baseline to compare against.
    exps.append({"name": "control_single_s0.1", "init": [source], "strength": "0.1"})

    if not sheets:
        print("WARNING: no --sheet provided; running control only.")
        return exps

    for s in strengths:
        s_tag = str(s).replace(".", "")
        # Panel first, then reference sheet(s): the layout we'd ship if init[0]
        # is treated as the structure to preserve.
        exps.append({
            "name": f"multi_panel_first_s{s_tag}",
            "init": [source, *sheets],
            "strength": str(s),
        })
    # Order sensitivity: does putting the sheet FIRST change who wins? Only need
    # this at the baseline strength to see if ordering matters at all.
    exps.append({
        "name": "multi_sheet_first_s01",
        "init": [*sheets, source],
        "strength": "0.1",
    })
    return exps


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="Public URL of the panel to restyle")
    ap.add_argument("--sheet", action="append", default=[], help="Public URL of a character sheet (repeatable)")
    ap.add_argument("--prompt", default="restyle in clean 2D anime style, preserve the original composition and keep the characters on-model")
    ap.add_argument("--strengths", default="0.1,0.35,0.6", help="Comma-separated strengths to sweep")
    ap.add_argument("--key", default=os.environ.get("MODELSLAB_API_KEY", ""))
    ap.add_argument("--out", default="./flux_klein_probe_out")
    args = ap.parse_args()

    if not args.key:
        return int(bool(sys.stderr.write("No API key. Set MODELSLAB_API_KEY or pass --key.\n")))

    strengths = [s.strip() for s in args.strengths.split(",") if s.strip()]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    experiments = build_experiments(args.source, args.sheet, strengths)

    print(f"Prompt: {args.prompt!r}")
    print(f"Source: {args.source}")
    print(f"Sheets: {args.sheet or '(none)'}")
    print(f"Running {len(experiments)} experiment(s) -> {out_dir}\n")

    summary = []
    for i, exp in enumerate(experiments, 1):
        name = exp["name"]
        print(f"[{i}/{len(experiments)}] {name}  strength={exp['strength']}  init_count={len(exp['init'])}")
        record = {
            "name": name,
            "strength": exp["strength"],
            "init_image": exp["init"],
            "prompt": args.prompt,
        }
        t0 = time.time()
        try:
            data = submit(args.key, exp["init"], args.prompt, exp["strength"])
            image_url = resolve_output(data, args.key)
            dest = out_dir / f"{name}.png"
            download(image_url, dest)
            record.update(status="ok", image_url=image_url, file=str(dest), seconds=round(time.time() - t0, 1))
            print(f"    -> saved {dest}  ({record['seconds']}s)\n")
        except Exception as exc:
            record.update(status="error", error=str(exc), seconds=round(time.time() - t0, 1))
            print(f"    !! FAILED: {exc}\n")
        summary.append(record)

    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prompt": args.prompt,
        "source": args.source,
        "sheets": args.sheet,
        "results": summary,
    }, indent=2))

    ok = sum(1 for r in summary if r["status"] == "ok")
    print(f"Done. {ok}/{len(summary)} succeeded. Summary: {summary_path}")
    print("\nWhat to look for when comparing the images:")
    print("  * control_single vs multi_panel_first @ s0.1 — did adding the sheet change identity/faces?")
    print("  * multi_panel_first vs multi_sheet_first    — does init_image ORDER matter?")
    print("  * strength sweep (0.1 -> 0.6)               — does the panel composition survive, and")
    print("    do the characters stay on-model as the restyle gets stronger?")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
