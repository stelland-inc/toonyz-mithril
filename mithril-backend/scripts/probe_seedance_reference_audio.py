#!/usr/bin/env python3
"""
Probe: will Seedance accept a `reference_audio` content item, and what does it
do with it?

Context
-------
#799 embeds dialogue by synthesizing it on ElevenLabs and muxing it onto the
finished clip with ffmpeg (`app/core/dialogue_mux.py`). Muxed audio is exact and
cheap, but it lands on a video that was generated with no knowledge of the line,
so nothing on screen is lip-synced to it — the `offset_seconds` work is a patch
around that.

`references/plan/seedance-prompt.py` (BytePlus docs) shows model
`dreamina-seedance-2-0-260128` — the FULL model, not the fast one we default to —
accepting a fourth content type:

    {"type": "audio_url", "audio_url": {"url": ...}, "role": "reference_audio"}

Our provider explicitly refuses to send that (`app/providers/seedance.py:83-86`,
asserted by `tests/providers/test_seedance_ref_to_video.py:93`), on the grounds
that "the Seedance r2v models reject an audio_url content item". That rule came
out of the #387 restyle scaffold and was never re-checked against the full model
with a dialogue track. If it is wrong, the good version of #799 is:

    ElevenLabs synth (stable voiceId, exact text)
        -> feed as reference_audio so Seedance animates to it
        -> still mux the clean track for exactness

which gets lip-sync for free and keeps the one thing native `generate_audio`
cannot give us: the same voice for the same character across every clip.

What this answers
-----------------
  1. Does the FULL model 400 on an `audio_url` item? (arms B, C)
  2. Does the FAST model? (arm D)
  3. If accepted, is the returned video actually driven by that audio —
     does it carry an audio track, and does the mouth follow the line?
  4. How does that compare to native Seedance TTS, where the line goes in the
     prompt in `{braces}` and `generate_audio=True` does the speaking? (arm E)

Arms
----
  A  full  no audio item      generate_audio=False   control / baseline motion
  B  full  reference_audio    generate_audio=False   accepted? audio-driven?
  C  full  reference_audio    generate_audio=True    accepted together?
  D  fast  reference_audio    generate_audio=True    fast model accept it?
  E  full  no audio item      generate_audio=True    native TTS, line in {braces}
  F  fast  reference_audio    generate_audio=False   is the output OUR audio?
  G  fast  no audio item      generate_audio=False   silent control
  H  fast  no audio item      generate_audio=True    native TTS on the fast model

Reading F/G/H against D
-----------------------
  F has an audio track   -> the reference reaches the output; this is the win
  F is silent            -> the reference only conditions motion, if anything;
                            compare F against G to see whether motion changed
  H sounds like D        -> D's audio was native TTS and the reference was
                            ignored, whatever the accept-without-400 suggests

Every arm runs independently — an arm that 400s records the exact error and the
run continues, since "which arms 400" IS the result.

Requirements
------------
  pip install requests
  ffprobe on PATH (audio-stream report; skipped with a warning if absent)
  export ARK_API_KEY=...              # or --ark-key
  export ELEVENLABS_API_KEY=...       # only when synthesizing (--voice-id)

Seedance fetches `audio_url` and `image_url` server-side, so both must be
PUBLICLY reachable. Either pass an already-hosted mp3 with --audio-url, or pass
--voice-id plus --bucket/--cloudfront to synthesize on ElevenLabs and upload.

Usage
-----
  # audio already hosted
  python -m scripts.probe_seedance_reference_audio \
      --audio-url "https://cdn.example.com/line.mp3" \
      --dialogue  "형, 진짜로 여기서 멈출 거야?" \
      --image     "https://cdn.example.com/frame.png" \
      --prompt    "close-up, the young man speaks to camera, subtle head motion" \
      --out ./seedance_audio_probe

  # synthesize the line first (Korean voice consistency is the whole point)
  python -m scripts.probe_seedance_reference_audio \
      --dialogue "형, 진짜로 여기서 멈출 거야?" \
      --voice-id <elevenlabs_voice_id> \
      --bucket toonyz-videos --cloudfront d123abc.cloudfront.net \
      --image "https://cdn.example.com/frame.png" \
      --prompt "close-up, the young man speaks to camera, subtle head motion"

  --arms B,C          run a subset
  --dry-run           print each payload and exit, no API calls, no spend
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Missing dependency. Run: pip install requests")

# Korean dialogue goes straight to stdout; a Windows console defaults to cp1252
# and dies on the first Hangul syllable.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ARK_TASKS_URL = "https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"  # matches app/services/tts.py

SEEDANCE_MODEL_FAST = "dreamina-seedance-2-0-fast-260128"
SEEDANCE_MODEL_FULL = "dreamina-seedance-2-0-260128"

ALLOWED_DURATIONS = [5, 8, 10, 12, 15]  # SEEDANCE_CONSTRAINTS.durations

POLL_INTERVAL_SECONDS = 8
POLL_MAX_ATTEMPTS = 150  # mirrors PollingConfig in app/providers/seedance.py

# arm -> (model, send_audio_item, generate_audio, put_line_in_prompt)
#
# A-C and E are on the FULL model, which account 3002471017 has not activated —
# they 404 at submit until someone enables dreamina-seedance-2-0-260128 in the
# Ark Console. F-H are the fast-model equivalents and run today.
#
# Arm D established that the fast model ACCEPTS an audio_url item (contra
# app/providers/seedance.py:83-86), returning aac 2ch. It cannot show whose
# audio that is: D sends the reference AND sets generate_audio, so a native TTS
# track and a passed-through reference look identical from ffprobe. F removes
# generate_audio (any audio in the output must come from the reference); H
# removes the reference (any audio must be native). G is the silent control.
ARMS = {
    "A": (SEEDANCE_MODEL_FULL, False, False, False),
    "B": (SEEDANCE_MODEL_FULL, True, False, False),
    "C": (SEEDANCE_MODEL_FULL, True, True, False),
    "D": (SEEDANCE_MODEL_FAST, True, True, False),
    "E": (SEEDANCE_MODEL_FULL, False, True, True),
    "F": (SEEDANCE_MODEL_FAST, True, False, False),
    "G": (SEEDANCE_MODEL_FAST, False, False, False),
    "H": (SEEDANCE_MODEL_FAST, False, True, True),
}


# ---------------------------------------------------------------------------
# ElevenLabs
# ---------------------------------------------------------------------------

def synthesize(dialogue: str, voice_id: str, api_key: str) -> bytes:
    """Synthesize the line to MP3 bytes. Same model id the pipeline uses."""
    response = requests.post(
        ELEVENLABS_TTS_URL.format(voice_id=voice_id),
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        json={"text": dialogue, "model_id": ELEVENLABS_MODEL_ID},
        timeout=120,
    )
    if response.status_code >= 400:
        sys.exit(f"ElevenLabs TTS error {response.status_code}: {response.text[:500]}")
    return response.content


def upload_to_s3(data: bytes, bucket: str, key: str, cloudfront: str) -> str:
    """Upload the mp3 and return the URL Seedance will fetch it from."""
    try:
        import boto3
    except ImportError:
        sys.exit("--bucket needs boto3. Run: pip install boto3 (or pass --audio-url)")
    boto3.client("s3").put_object(
        Bucket=bucket, Key=key, Body=data, ContentType="audio/mpeg"
    )
    domain = cloudfront.replace("https://", "").rstrip("/")
    return f"https://{domain}/{key}"


# ---------------------------------------------------------------------------
# Seedance
# ---------------------------------------------------------------------------

def build_payload(
    arm: str,
    prompt: str,
    dialogue: str,
    audio_url: str | None,
    image_url: str | None,
    duration: int,
    ratio: str,
) -> dict:
    """Assemble one arm's request body.

    Content order follows app/providers/seedance.py: text, then references. The
    audio item is the part under test — role `reference_audio`, exactly as in
    references/plan/seedance-prompt.py.
    """
    model, send_audio_item, generate_audio, line_in_prompt = ARMS[arm]

    text = prompt
    if line_in_prompt:
        # The docs' native-TTS syntax: spoken content goes in braces inside the
        # prompt. Arm E is the "let Seedance say it" alternative to muxing.
        text = f"{prompt}; the character speaks: {{{dialogue}}}"

    content: list[dict] = [{"type": "text", "text": text}]

    if image_url:
        content.append({
            "type": "image_url",
            "image_url": {"url": image_url},
            "role": "reference_image",
        })

    if send_audio_item:
        if not audio_url:
            sys.exit(f"arm {arm} needs an audio URL — pass --audio-url or --voice-id")
        content.append({
            "type": "audio_url",
            "audio_url": {"url": audio_url},
            "role": "reference_audio",
        })

    return {
        "model": model,
        "content": content,
        "ratio": ratio,
        "duration": duration,
        "watermark": False,
        "generate_audio": generate_audio,
    }


def submit(payload: dict, ark_key: str) -> tuple[str | None, str | None]:
    """Create a task. Returns (task_id, error) — never raises, the 400 IS data."""
    response = requests.post(
        ARK_TASKS_URL,
        headers={"Authorization": f"Bearer {ark_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=60,
    )
    try:
        body = response.json()
    except ValueError:
        body = {"raw": response.text[:500]}

    if not response.ok:
        message = (
            body.get("error", {}).get("message")
            or body.get("message")
            or json.dumps(body)[:500]
        )
        return None, f"HTTP {response.status_code}: {message}"

    task_id = body.get("id")
    if not task_id:
        return None, f"no task id in response: {json.dumps(body)[:500]}"
    return task_id, None


def poll(task_id: str, ark_key: str) -> tuple[dict | None, str | None]:
    """Poll to a terminal state. Returns (task_data, error)."""
    for attempt in range(POLL_MAX_ATTEMPTS):
        response = requests.get(
            f"{ARK_TASKS_URL}/{task_id}",
            headers={"Authorization": f"Bearer {ark_key}", "Content-Type": "application/json"},
            timeout=30,
        )
        if not response.ok:
            return None, f"status HTTP {response.status_code}: {response.text[:300]}"

        data = response.json()
        status = data.get("status", "")
        if status in ("succeeded", "completed"):
            return data, None
        if status in ("failed", "cancelled"):
            error = (
                data.get("error", {}).get("message")
                or data.get("message")
                or f"task {status}"
            )
            return None, error

        print(f"    {status} ({attempt + 1}/{POLL_MAX_ATTEMPTS})", flush=True)
        time.sleep(POLL_INTERVAL_SECONDS)

    return None, f"still running after {POLL_MAX_ATTEMPTS} polls"


def extract_video_url(task_data: dict) -> str | None:
    """Same two response shapes SeedanceProvider._extract_video_url handles."""
    content = task_data.get("content")
    if isinstance(content, dict) and content.get("video_url"):
        return content["video_url"]
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "video_url":
                nested = item.get("video_url")
                if isinstance(nested, dict) and nested.get("url"):
                    return nested["url"]
    return task_data.get("video_url")


# ---------------------------------------------------------------------------
# Inspection
# ---------------------------------------------------------------------------

def probe_audio_stream(path: Path) -> str:
    """Report the video's audio track via ffprobe. Never fatal."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=codec_name,channels,duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return "ffprobe unavailable"

    if result.returncode != 0:
        return f"ffprobe rc={result.returncode}"

    streams = json.loads(result.stdout or "{}").get("streams", [])
    if not streams:
        return "NO audio track"
    stream = streams[0]
    duration = stream.get("duration", "?")
    return f"audio: {stream.get('codec_name')} {stream.get('channels')}ch {duration}s"


def download(url: str, dest: Path) -> None:
    response = requests.get(url, timeout=300, stream=True)
    response.raise_for_status()
    with open(dest, "wb") as f:
        for chunk in response.iter_content(chunk_size=1 << 16):
            f.write(chunk)


# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Probe Seedance reference_audio support",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--prompt", required=True, help="Shot description (no dialogue)")
    parser.add_argument("--dialogue", required=True, help="The spoken line")
    parser.add_argument("--audio-url", help="Public MP3 of the line (skips synthesis)")
    parser.add_argument("--voice-id", help="ElevenLabs voice id — synthesize the line")
    parser.add_argument("--bucket", help="S3 bucket to upload synthesized audio to")
    parser.add_argument("--cloudfront", help="CloudFront domain fronting --bucket")
    parser.add_argument("--image", help="Public start-frame URL (needed for lip-sync)")
    parser.add_argument("--duration", type=int, default=5, choices=ALLOWED_DURATIONS)
    parser.add_argument("--ratio", default="16:9", choices=["16:9", "9:16"])
    parser.add_argument("--arms", default="A,B,C,D,E", help="Comma-separated subset")
    parser.add_argument("--out", default="./seedance_audio_probe", help="Output dir")
    parser.add_argument("--ark-key", default=os.environ.get("ARK_API_KEY", ""))
    parser.add_argument("--elevenlabs-key", default=os.environ.get("ELEVENLABS_API_KEY", ""))
    parser.add_argument("--dry-run", action="store_true", help="Print payloads, spend nothing")
    args = parser.parse_args()

    arms = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    unknown = [a for a in arms if a not in ARMS]
    if unknown:
        sys.exit(f"Unknown arms {unknown}. Valid: {sorted(ARMS)}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if not args.dry_run and not args.ark_key:
        sys.exit("Missing ARK_API_KEY (or --ark-key)")

    # --- audio ------------------------------------------------------------
    audio_url = args.audio_url
    needs_audio = any(ARMS[a][1] for a in arms)

    if needs_audio and not audio_url and not args.dry_run:
        if not args.voice_id:
            sys.exit("Arms B/C/D need audio — pass --audio-url or --voice-id")
        if not args.elevenlabs_key:
            sys.exit("Missing ELEVENLABS_API_KEY (or --elevenlabs-key)")
        if not (args.bucket and args.cloudfront):
            sys.exit("Synthesis needs --bucket and --cloudfront so Seedance can fetch the mp3")

        print(f"Synthesizing on ElevenLabs (voice {args.voice_id})...")
        audio_bytes = synthesize(args.dialogue, args.voice_id, args.elevenlabs_key)
        local_audio = out_dir / f"line_{stamp}.mp3"
        local_audio.write_bytes(audio_bytes)
        key = f"probes/seedance-reference-audio/{stamp}.mp3"
        audio_url = upload_to_s3(audio_bytes, args.bucket, key, args.cloudfront)
        print(f"  {len(audio_bytes)} bytes -> {local_audio}")
        print(f"  uploaded -> {audio_url}")

    # --- run arms ---------------------------------------------------------
    results: list[dict] = []

    for arm in arms:
        model, send_audio_item, generate_audio, line_in_prompt = ARMS[arm]
        print(f"\n=== arm {arm} — model={model} "
              f"audio_item={send_audio_item} generate_audio={generate_audio} "
              f"line_in_prompt={line_in_prompt} ===", flush=True)

        payload = build_payload(
            arm, args.prompt, args.dialogue, audio_url, args.image,
            args.duration, args.ratio,
        )

        if args.dry_run:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            results.append({
                "arm": arm, "model": model, "audio_item": send_audio_item,
                "generate_audio": generate_audio, "dry_run": True,
            })
            continue

        task_id, error = submit(payload, args.ark_key)
        if error:
            # This is the headline result for B/C/D — record it verbatim.
            print(f"  REJECTED: {error}")
            results.append({
                "arm": arm, "model": model, "audio_item": send_audio_item,
                "generate_audio": generate_audio, "submit_error": error,
            })
            continue

        print(f"  task {task_id}")
        task_data, error = poll(task_id, args.ark_key)
        if error:
            print(f"  FAILED: {error}")
            results.append({
                "arm": arm, "model": model, "audio_item": send_audio_item,
                "generate_audio": generate_audio, "task_id": task_id,
                "task_error": error,
            })
            continue

        video_url = extract_video_url(task_data)
        entry = {
            "arm": arm, "model": model, "audio_item": send_audio_item,
            "generate_audio": generate_audio, "task_id": task_id,
            "video_url": video_url,
            "total_tokens": task_data.get("usage", {}).get("total_tokens"),
        }

        if not video_url:
            entry["task_error"] = "succeeded but no video url"
            print("  succeeded but no video url")
        else:
            dest = out_dir / f"arm_{arm}_{stamp}.mp4"
            download(video_url, dest)
            entry["file"] = str(dest)
            entry["audio_stream"] = probe_audio_stream(dest)
            print(f"  -> {dest}  [{entry['audio_stream']}]")

        results.append(entry)

    # --- summary ----------------------------------------------------------
    summary = {
        "run": stamp,
        "prompt": args.prompt,
        "dialogue": args.dialogue,
        "audio_url": audio_url,
        "image_url": args.image,
        "duration": args.duration,
        "ratio": args.ratio,
        "results": results,
    }
    summary_path = out_dir / f"summary_{stamp}.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"\n{'arm':<5}{'model':<7}{'audio_item':<12}{'gen_audio':<11}outcome")
    for entry in results:
        if entry.get("dry_run"):
            outcome = "dry run"
        elif entry.get("submit_error"):
            outcome = f"REJECTED — {entry['submit_error'][:70]}"
        elif entry.get("task_error"):
            outcome = f"failed — {entry['task_error'][:70]}"
        else:
            outcome = entry.get("audio_stream", "?")
        model_label = "full" if entry.get("model") == SEEDANCE_MODEL_FULL else "fast"
        print(f"{entry['arm']:<5}{model_label:<7}"
              f"{str(entry.get('audio_item', '-')):<12}"
              f"{str(entry.get('generate_audio', '-')):<11}{outcome}")

    print(f"\nsummary -> {summary_path}")
    print("\nffprobe only proves an audio track exists. Watch arm B/C against arm A "
          "to judge lip-sync, and arm E to judge whether native Seedance TTS says "
          "the line at all, in the right language, in a usable voice.")


if __name__ == "__main__":
    main()
