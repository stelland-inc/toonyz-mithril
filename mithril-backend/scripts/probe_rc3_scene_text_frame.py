"""#1037 D1 follow-up: does a frame drawn WITH the card carry the right words, and does the clip?

The first probe (probe_rc3_scene_text.py) showed S02_SH03 exact but S05_SH01 wrong, because the
S05 start frame itself already showed the S02 note text. This one redraws the S05_SH01 frame
once with the card as one more reference (plus one fixed sentence naming the words), then renders
the clip once from that frame, with the same references, prompt and card line as the first probe.

Same two phases as the first probe:

  1. DRY RUN (default, free). PROD env, Firestore read only. Writes ``--out/frame_bundle.json``.

       python scripts/probe_rc3_scene_text_frame.py --env-file .env --out <scratchpad>/probe

  2. ``--apply`` (PAID: one Gemini image call ~$0.04 + one Seedance render ~$0.61). SANDBOX env.
     Needs ``--out/bundle.json`` and the card from the first probe. Uploads the new frame to the
     sandbox bucket, saves ``probe_frame_S05_SH01.png`` and ``probe_clip_S05_SH01.mp4``.

       python scripts/probe_rc3_scene_text_frame.py --env-file sandbox/.env --apply --out <scratchpad>/probe

No Firestore writes in either phase.
"""

import argparse
import asyncio
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

SHOT = "S05_SH01"


def frame_sentence(item_name: str | None, text: str) -> str:
    """One fixed sentence appended to the frame prompt; Hangul only inside the quotes."""
    what = item_name or "the paper note"
    return f"The words written on {what} read exactly '{text}'; no other writing on it."


def card_label(item_name: str | None, text: str) -> str:
    what = item_name or "the item"
    return f"the words written on {what} (show exactly '{text}')"


def build_frame_arm(frame: dict[str, Any], item_id: str, text: str, card_url: str) -> dict[str, Any]:
    """The probe's frame request from a recorded frame doc. Pure."""
    refs = list(frame.get("references") or [])
    name = next((r.get("name") for r in refs if str(r.get("assetId") or "").endswith(f":{item_id}")), None)
    return {
        "prompt": f"{frame['prompt']}\n\n{frame_sentence(name, text)}",
        "stylePrompt": frame.get("stylePrompt") or "",
        "aspectRatio": frame.get("aspectRatio") or "16:9",
        "references": [
            *({"name": r["name"], "role": r.get("role") or "sheet", "imageRef": r["imageRef"]} for r in refs),
            {"name": card_label(name, text), "role": "sheet", "imageRef": card_url},
        ],
    }


async def dry_run(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.services.firestore import get_db, get_rc3_run_service

    print(f"Firestore project: {get_settings().firebase_project_id}  (read only)")
    out = Path(args.out)
    first = json.loads((out / "bundle.json").read_text(encoding="utf-8"))
    arm = next(a for a in first if a["shotId"] == SHOT)

    db = get_db()
    runs = get_rc3_run_service()
    plan_snap = None
    async for snap in db.collection_group("videoPlans").stream():
        parts = snap.reference.path.split("/")
        if parts[1] == args.project and parts[9].startswith(args.plan):
            plan_snap = snap
            break
    if plan_snap is None:
        raise SystemExit("plan not found")
    parts = plan_snap.reference.path.split("/")
    ids = (parts[1], parts[3], parts[5], parts[7])
    frame = next((f for f in await runs.list_frames(*ids) if f.get("shotId") == SHOT), None)
    if not frame or not frame.get("prompt"):
        raise SystemExit(f"no recorded frame for {SHOT}")

    bundle = {
        "shotId": SHOT,
        "text": arm["text"],
        "itemId": arm["itemId"],
        "cardFile": arm["cardFile"],
        "frame": build_frame_arm(frame, arm["itemId"], arm["text"], "<card-url>"),
        "clipRequest": arm["request"],
    }
    (out / "frame_bundle.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    f = bundle["frame"]
    print(f"{SHOT}: {len(f['references'])} frame references (card last), aspect {f['aspectRatio']}")
    for r in f["references"]:
        print(f"  - {r['role']}: {r['name']}")
    print("prompt tail:", f["prompt"].split(chr(10) + chr(10))[-1])
    print(f"\nDry run only. Nothing drawn or submitted. Bundle: {out / 'frame_bundle.json'}")
    return 0


def _fetch(url: str) -> bytes:
    return urllib.request.urlopen(url, timeout=60).read()


async def apply(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.core.image_size_qa import repair_image_to_aspect_ratio
    from app.core.validators import validate_image_output
    from app.models.provider import VideoSubmitRequest
    from app.providers.image import gemini_image_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.providers.seedance import SeedanceProvider
    from app.services.credits import get_seedance_token_cost
    from app.services.s3 import get_image_url, upload_image

    # One-off call from a laptop: no Redis here, so skip the shared rate-limit slot.
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _no_limit(_provider: str):
        yield

    import app.providers.image.gemini as gemini_module

    gemini_module.distributed_rate_limit = _no_limit

    settings = get_settings()
    out = Path(args.out)
    bundle = json.loads((out / "frame_bundle.json").read_text(encoding="utf-8"))
    first = json.loads((out / "bundle.json").read_text(encoding="utf-8"))
    arm = next(a for a in first if a["shotId"] == SHOT)
    if not settings.ark_api_key or not settings.gemini_api_key:
        raise SystemExit("need ARK_API_KEY and GEMINI_API_KEY in this env")

    card_key = arm["cardKey"]
    await upload_image((out / bundle["cardFile"]).read_bytes(), card_key)
    card_url = get_image_url(card_key)

    refs = bundle["frame"]["references"]
    images = [(_fetch(r["imageRef"]) if not r["imageRef"].startswith("<") else (out / bundle["cardFile"]).read_bytes()) for r in refs]
    request = ImageGenerateRequest(
        prompt=bundle["frame"]["prompt"],
        style_prompt=bundle["frame"]["stylePrompt"] or None,
        reference_images=images,
        reference_labels=[r["name"] for r in refs],
        reference_roles=[r["role"] for r in refs],
        aspect_ratio=bundle["frame"]["aspectRatio"],
    )
    error = gemini_image_provider.validate_request(request)
    if error:
        raise SystemExit(error)
    print("drawing the frame ...")
    png = await gemini_image_provider.generate_image(request, settings.gemini_api_key)
    validate_image_output(png)
    png, _ = repair_image_to_aspect_ratio(png, bundle["frame"]["aspectRatio"])
    (out / f"probe_frame_{SHOT}.png").write_bytes(png)
    frame_key = f"rc3/probe-1037/{SHOT}/frame_{len(png)}.png"
    await upload_image(png, frame_key, "image/png")
    frame_url = get_image_url(frame_key)
    print(f"frame saved: {out / f'probe_frame_{SHOT}.png'}")

    req = dict(bundle["clipRequest"])
    submit = VideoSubmitRequest(
        prompt=req["prompt"],
        image_url=frame_url,
        reference_image_urls=req["reference_image_urls"][:-1] + [card_url],
        duration=req["duration"],
        aspect_ratio=req["aspect_ratio"],
        generate_audio=False,
    )
    provider = SeedanceProvider()
    task = await provider.submit_job(submit, settings.ark_api_key)
    print(f"clip task {task.job_id}")
    constraints = provider.get_constraints()
    for _ in range(constraints.polling.max_attempts):
        status = await provider.check_status(task.job_id, settings.ark_api_key)
        if status.status == "failed":
            raise SystemExit(f"render failed: {status.error}")
        if status.status == "completed":
            path = out / f"probe_clip_{SHOT}.mp4"
            path.write_bytes(await provider.download_video(task.job_id, settings.ark_api_key))
            cost = get_seedance_token_cost(status.total_tokens) if status.total_tokens else None
            print(json.dumps({"frame": str(out / f"probe_frame_{SHOT}.png"), "clip": str(path), "clipCostUsd": cost}, indent=2))
            return 0
        await asyncio.sleep(constraints.polling.interval_ms / 1000)
    raise SystemExit("timed out")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--project", default="nlfRNvVcy4gqz2V8fUke")
    parser.add_argument("--plan", default="440617f8")
    parser.add_argument("--out", required=True)
    parser.add_argument("--apply", action="store_true", help="PAID: one image call + one Seedance render (sandbox env)")
    return parser.parse_args()


if __name__ == "__main__":
    _args = _parse_args()
    if _args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(_args.env_file, override=True):
            raise SystemExit(f"--env-file {_args.env_file}: not found or empty")
    raise SystemExit(asyncio.run((apply if _args.apply else dry_run)(_args)))
