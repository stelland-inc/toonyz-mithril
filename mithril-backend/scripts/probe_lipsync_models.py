#!/usr/bin/env python3
"""
Probe: does a dedicated lip-sync model animate a stylised RC3 face better than Seedance's re-speak?

Context (audio V4, intent rc3-line-timing-is-guessed-by-stt; audit §9.2–9.4)
------------------------------------------------------------------------
RC3 today is option A: Seedance re-speaks the line from reference audio, and the ElevenLabs line is
warped onto Seedance's word timing (#1009, `lipsync_dialogue`). Seedance does not play the supplied
track, Korean is not a documented Seedance 2.0 prompt language, and a failed sync falls back to a
mouth moving on the wrong words (or, with audio V4's gate, a closed mouth).

Option B: render the shot silent (every mouth closed; the V4 closed-mouth fallback makes exactly
these), then let a lip-sync model redraw the mouth to the ElevenLabs line. Every vendor documents
human faces only, so it must be measured on RC3's own frames before anything changes.

Arms, per item of the manifest (5 stylised RC3 renders × 3 Korean lines in the audit's plan):
    sync     sync.so lipsync-2         POST https://api.sync.so/v2/generate (x-api-key)
    kling    Kling lip sync on fal     POST https://queue.fal.run/fal-ai/kling-video/lipsync/audio-to-video
    current  the shipped RC3 clip for the same line (option A), when the manifest gives one

Manifest (JSON list): {"label", "video_url" (silent render), "audio_url" (the line), "duration_sec",
"current_url"?}. Kling takes video 2–10 s at 720–1920 px and audio 2–60 s under 5 MB.

CRITERIA (fixed before any paid run; change them in review, not after reading the numbers)
-----------------------------------------------------------------------------------------
The PD rates every output blind on three 1–5 scales in the report's ratings CSV:
    mouth   the mouth says these words, at these times
    face    the character still looks like its sheet (style, eyes, line work)
    clean   no artifacts around the mouth or jaw
Option B is chosen for a model when, over all items:
    mean mouth ≥ 4.0, mean face ≥ 4.0, no item with face ≤ 2,
    and mean mouth ≥ the current arm's mean mouth + 0.5.
Otherwise RC3 stays on option A.

Phases
------
    plan       free (default): validates the manifest, prints what would be sent and the
               estimated cost.
    generate   paid: needs --run, SYNC_API_KEY and/or FAL_KEY. Submits, polls, writes
               summary.json with every output URL, the wall time and any error.
    report     free: report.html (the arms side by side, labels hidden behind letters) and
               ratings.csv for the PD.

Costs used for the estimate (audit §9.3, vendor pages read 2026-11-14): sync.so $0.04–0.13 per
second (the upper bound is used), Kling about $0.014 per second rounded up to 5 s.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import html
import json
import math
import os
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SYNC_URL = "https://api.sync.so/v2/generate"
SYNC_MODEL = "lipsync-2"
FAL_URL = "https://queue.fal.run/fal-ai/kling-video/lipsync/audio-to-video"
SYNC_USD_PER_SEC = 0.13
KLING_USD_PER_SEC = 0.014
KLING_MIN_SEC = 5
POLL_SEC = 5.0
TIMEOUT_SEC = 900.0
ARMS = ("sync", "kling")


@dataclass
class Item:
    label: str
    video_url: str
    audio_url: str
    duration_sec: float = 5.0
    current_url: str | None = None


@dataclass
class Output:
    label: str
    arm: str
    url: str | None = None
    error: str | None = None
    wall_sec: float | None = None
    job_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def load_manifest(raw: Any) -> list[Item]:
    """Items from the manifest JSON; raises ValueError naming the first bad entry."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("the manifest must be a non-empty JSON list")
    items, seen = [], set()
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError(f"item {i} is not an object")
        label = str(entry.get("label") or "").strip()
        video, audio = str(entry.get("video_url") or ""), str(entry.get("audio_url") or "")
        if not label or label in seen:
            raise ValueError(f"item {i}: a unique label is required")
        if not video.startswith("https://") or not audio.startswith("https://"):
            raise ValueError(f"item {label}: video_url and audio_url must be https URLs")
        seen.add(label)
        items.append(Item(label, video, audio, float(entry.get("duration_sec") or 5.0), entry.get("current_url") or None))
    return items


def estimate_usd(items: list[Item], arms: tuple[str, ...] = ARMS) -> dict[str, float]:
    out = {}
    if "sync" in arms:
        out["sync"] = round(sum(i.duration_sec for i in items) * SYNC_USD_PER_SEC, 2)
    if "kling" in arms:
        out["kling"] = round(sum(max(KLING_MIN_SEC, math.ceil(i.duration_sec)) for i in items) * KLING_USD_PER_SEC, 2)
    out["total"] = round(sum(out.values()), 2)
    return out


def sync_body(item: Item) -> dict[str, Any]:
    return {
        "model": SYNC_MODEL,
        "input": [{"type": "video", "url": item.video_url}, {"type": "audio", "url": item.audio_url}],
        # The line is the length of the shot or shorter; never loop the video to fill audio.
        "options": {"sync_mode": "cut_off"},
    }


def kling_body(item: Item) -> dict[str, Any]:
    return {"video_url": item.video_url, "audio_url": item.audio_url}


async def run_sync(client: Any, key: str, item: Item, *, poll_sec: float = POLL_SEC, sleep: Any = asyncio.sleep,
                   timeout_sec: float = TIMEOUT_SEC) -> Output:
    started = time.monotonic()
    out = Output(item.label, "sync")
    headers = {"x-api-key": key, "Content-Type": "application/json"}
    response = await client.post(SYNC_URL, headers=headers, json=sync_body(item))
    if response.status_code >= 400:
        out.error = f"submit {response.status_code}: {response.text[:300]}"
        return out
    out.job_id = str(response.json().get("id"))
    waited = 0.0
    while waited <= timeout_sec:
        status = await client.get(f"{SYNC_URL}/{out.job_id}", headers=headers)
        data = status.json() if status.status_code < 400 else {}
        state = data.get("status")
        if state == "COMPLETED":
            out.url = data.get("outputUrl")
            out.extra = {"outputDuration": data.get("outputDuration")}
            break
        if state in ("FAILED", "REJECTED") or status.status_code >= 400:
            out.error = f"{state or status.status_code}: {data.get('error') or status.text[:300]}"
            break
        await sleep(poll_sec)
        waited += poll_sec
    else:
        out.error = "timeout"
    out.wall_sec = round(time.monotonic() - started, 1)
    return out


async def run_kling(client: Any, key: str, item: Item, *, poll_sec: float = POLL_SEC, sleep: Any = asyncio.sleep,
                    timeout_sec: float = TIMEOUT_SEC) -> Output:
    started = time.monotonic()
    out = Output(item.label, "kling")
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    response = await client.post(FAL_URL, headers=headers, json=kling_body(item))
    if response.status_code >= 400:
        out.error = f"submit {response.status_code}: {response.text[:300]}"
        return out
    queued = response.json()
    out.job_id = str(queued.get("request_id"))
    waited = 0.0
    while waited <= timeout_sec:
        status = await client.get(queued["status_url"], headers=headers)
        data = status.json() if status.status_code < 400 else {}
        if data.get("status") == "COMPLETED":
            if data.get("error"):
                out.error = str(data["error"])
                break
            result = await client.get(queued["response_url"], headers=headers)
            out.url = ((result.json() or {}).get("video") or {}).get("url") if result.status_code < 400 else None
            out.error = None if out.url else f"result {result.status_code}"
            break
        if status.status_code >= 400:
            out.error = f"status {status.status_code}: {status.text[:300]}"
            break
        await sleep(poll_sec)
        waited += poll_sec
    else:
        out.error = "timeout"
    out.wall_sec = round(time.monotonic() - started, 1)
    return out


def report_html(items: list[Item], outputs: list[Output], seed: int = 7) -> tuple[str, list[dict[str, str]]]:
    """(HTML, letter key): each item's arms in a shuffled order under letters, so the PD rates
    blind. The key (letter → arm) goes in summary.json, not in the page."""
    rng = random.Random(seed)
    by = {(o.label, o.arm): o for o in outputs}
    key: list[dict[str, str]] = []
    rows = []
    for item in items:
        arms = [("current", item.current_url)] if item.current_url else []
        arms += [(arm, (by.get((item.label, arm)) or Output(item.label, arm)).url) for arm in ARMS]
        arms = [a for a in arms if a[1]]
        rng.shuffle(arms)
        cells = []
        for index, (arm, url) in enumerate(arms):
            letter = "ABCD"[index]
            key.append({"label": item.label, "letter": letter, "arm": arm})
            cells.append(
                f"<td><b>{letter}</b><br><video src=\"{html.escape(url or '')}\" controls preload=\"none\" "
                f"width=\"320\"></video></td>"
            )
        rows.append(f"<tr><th>{html.escape(item.label)}</th>{''.join(cells)}</tr>")
    page = (
        "<!doctype html><meta charset=\"utf-8\"><title>Lip-sync probe</title>"
        "<p>Rate each letter 1–5 for mouth, face and clean in ratings.csv. The arms are hidden.</p>"
        f"<table>{''.join(rows)}</table>"
    )
    return page, key


def ratings_rows(key: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"label": k["label"], "letter": k["letter"], "mouth": "", "face": "", "clean": ""} for k in key]


def decide(ratings: list[dict[str, Any]], key: list[dict[str, str]]) -> dict[str, Any]:
    """The CRITERIA above applied to the PD's ratings: per arm, the means and whether B wins."""
    arm_of = {(k["label"], k["letter"]): k["arm"] for k in key}
    scores: dict[str, dict[str, list[float]]] = {}
    for row in ratings:
        arm = arm_of.get((row["label"], row["letter"]))
        if not arm:
            continue
        for scale in ("mouth", "face", "clean"):
            if str(row.get(scale) or "").strip():
                scores.setdefault(arm, {}).setdefault(scale, []).append(float(row[scale]))

    def mean(arm: str, scale: str) -> float | None:
        values = scores.get(arm, {}).get(scale) or []
        return round(sum(values) / len(values), 2) if values else None

    current_mouth = mean("current", "mouth")
    out: dict[str, Any] = {}
    for arm in scores:
        mouth, face = mean(arm, "mouth"), mean(arm, "face")
        wins = (
            arm != "current"
            and mouth is not None and face is not None
            and mouth >= 4.0 and face >= 4.0
            and min(scores[arm].get("face") or [5]) > 2
            and (current_mouth is None or mouth >= current_mouth + 0.5)
        )
        out[arm] = {"mouth": mouth, "face": face, "clean": mean(arm, "clean"), "optionB": wins}
    return out


async def generate(items: list[Item], arms: tuple[str, ...], keys: dict[str, str]) -> list[Output]:
    import httpx

    async with httpx.AsyncClient(timeout=60.0) as client:
        jobs = []
        for item in items:
            if "sync" in arms:
                jobs.append(run_sync(client, keys["sync"], item))
            if "kling" in arms:
                jobs.append(run_kling(client, keys["kling"], item))
        return list(await asyncio.gather(*jobs))


def main() -> int:
    parser = argparse.ArgumentParser(description="Lip-sync model probe (audio V4). Paid only with --run.")
    parser.add_argument("phase", choices=["plan", "generate", "report", "decide"], nargs="?", default="plan")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", default="out/lipsync-probe")
    parser.add_argument("--arms", default="sync,kling")
    parser.add_argument("--run", action="store_true", help="actually send paid requests (generate)")
    parser.add_argument("--env-file")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        load_dotenv(args.env_file, override=True)
    items = load_manifest(json.loads(Path(args.manifest).read_text(encoding="utf-8")))
    arms = tuple(a for a in args.arms.split(",") if a in ARMS)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cost = estimate_usd(items, arms)
    if args.phase == "plan" or (args.phase == "generate" and not args.run):
        print(json.dumps({"items": len(items), "arms": arms, "estimatedUsd": cost}, indent=2))
        if args.phase == "generate":
            print("Dry run: add --run to send the paid requests.")
        return 0
    if args.phase == "generate":
        keys = {"sync": os.environ.get("SYNC_API_KEY", ""), "kling": os.environ.get("FAL_KEY", "")}
        missing = [arm for arm in arms if not keys[arm]]
        if missing:
            print(f"Missing keys for {missing}: set SYNC_API_KEY / FAL_KEY.", file=sys.stderr)
            return 2
        outputs = asyncio.run(generate(items, arms, keys))
        summary = {"estimatedUsd": cost, "outputs": [o.__dict__ for o in outputs]}
        (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {out / 'summary.json'}; {sum(1 for o in outputs if o.error)} errors.")
        return 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    outputs = [Output(**o) for o in summary["outputs"]]
    if args.phase == "report":
        page, key = report_html(items, outputs)
        (out / "report.html").write_text(page, encoding="utf-8")
        with open(out / "ratings.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["label", "letter", "mouth", "face", "clean"])
            writer.writeheader()
            writer.writerows(ratings_rows(key))
        summary["letterKey"] = key
        (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {out / 'report.html'} and {out / 'ratings.csv'}.")
        return 0
    with open(out / "ratings.csv", encoding="utf-8") as f:
        ratings = list(csv.DictReader(f))
    print(json.dumps(decide(ratings, summary.get("letterKey") or []), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
