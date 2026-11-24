"""#1037 D1: does Seedance show the exact words when it is given a text card?

Two renders: the PD project's shots ``S02_SH03`` and ``S05_SH01``, each with the same start
frame, references and prompt as its newest clip in the given plan, plus one card reference and
the D7 roster line. The control is the existing no-card clip of the same shot. A person scores.

Two phases, so prod is only ever read and sandbox is only ever written:

  1. DRY RUN (default, free). Reads Firestore (use the PROD env), builds both requests,
     draws both cards, prints what would be sent and writes ``--out/bundle.json`` and the cards.
     No upload, no provider call, no Firestore write.

       python scripts/probe_rc3_scene_text.py --env-file .env --project nlfRNvVcy4gqz2V8fUke \
           --plan 440617f8 --out <scratchpad>/probe

  2. ``--apply`` (PAID, ~$1.2-2; needs go-ahead). Reads ``--out/bundle.json`` only, no
     Firestore. Use the SANDBOX env: uploads the cards to the sandbox bucket, submits both
     Seedance renders in parallel, saves the mp4s to ``--out``.

       python scripts/probe_rc3_scene_text.py --env-file sandbox/.env --apply --out <scratchpad>/probe

Deviation from the recorded clips: no dialogue audio is sent (the question is the picture, and
recorded reference-audio URLs may have expired), so ``generate_audio`` is off in the probe renders.
"""

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

SHOTS = ("S02_SH03", "S05_SH01")
REFERENCE_LIMIT = 8
_ROSTER = re.compile(r"^Image \d+[: ]")


def card_line(n: int, item_name: str | None, text: str) -> str:
    """The D7 roster line, English; Hangul only inside the quotes."""
    what = item_name or "the item"
    return f"Image {n}: the words written on {what}. Show exactly '{text}' on it; add no other writing."


def with_card(
    sent_prompt: str, roster: list[dict[str, Any]], item_name: str | None, text: str
) -> tuple[str, int]:
    """(prompt with the card line at the end of the roster, the card's image number). Pure.

    The roster block is the lines before the first blank line; the card goes last (D7: after
    the item's sheet). Raises when the roster already fills ``REFERENCE_LIMIT``.
    """
    n = len(roster) + 1
    if n > REFERENCE_LIMIT:
        raise ValueError(f"scene_text_no_room: {len(roster)} images already")
    head, sep, body = sent_prompt.partition("\n\n")
    if not _ROSTER.match(head):
        raise ValueError("sent prompt has no roster block")
    return f"{head}\n{card_line(n, item_name, text)}{sep}{body}", n


def build_arm(clip: dict[str, Any], text: str, card_url: str, item_id: str) -> dict[str, Any]:
    """The probe's Seedance request for one shot, from its recorded clip doc. Pure."""
    roster = clip.get("imageRoster") or []
    # The item's sheet may carry a CHAR: tag (known tag bug, out of scope): match on the entity.
    name = next(
        (r.get("name") for r in roster if str(r.get("assetId") or "").endswith(f":{item_id}")), None
    )
    prompt, n = with_card(clip["sentPrompt"], roster, name, text)
    refs = [r["imageRef"] for r in clip.get("references") or []] + [card_url]
    return {
        "prompt": prompt,
        "image_url": (clip.get("startImage") or {}).get("imageUrl"),
        "reference_image_urls": refs,
        "duration": clip["durationSec"],
        "aspect_ratio": clip.get("aspectRatio") or "9:16",
        "cardImageNumber": n,
    }


async def dry_run(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.core import rc3_scene_text as st
    from app.services.firestore import get_db, get_rc3_run_service

    print(f"Firestore project: {get_settings().firebase_project_id}  (read only)")
    db = get_db()
    runs = get_rc3_run_service()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    plan_snap = None
    async for snap in db.collection_group("videoPlans").stream():
        parts = snap.reference.path.split("/")
        if parts[1] == args.project and parts[9].startswith(args.plan):
            plan_snap = snap
            break
    if plan_snap is None:
        raise SystemExit(f"no video plan {args.plan}* in project {args.project}")
    parts = plan_snap.reference.path.split("/")
    ids = (parts[1], parts[3], parts[5], parts[7])
    plan_id = parts[9]
    print(f"plan {plan_id} (run {ids[1]})")

    run = await runs.get_run(ids[0], ids[1]) or {}
    script = run.get("script") or {}
    direction = (await runs.get_direction(*ids[:3]) or {}).get("direction") or {}
    entries = st.find(script, run.get("sourceItemRefs"))
    clips = {c["shotId"]: c for c in await runs.list_clips(*ids, plan_id)}

    arms = []
    for shot_id in SHOTS:
        shot = next((s for s in direction.get("shots") or [] if s.get("shot_id") == shot_id), None)
        clip = clips.get(shot_id)
        if not shot or not clip or not clip.get("sentPrompt"):
            raise SystemExit(f"{shot_id}: no shot or no recorded clip with a sent prompt")
        texts = st.shot_texts(shot, entries, script, run.get("sourceItemRefs"))
        if len(texts) != 1:
            raise SystemExit(f"{shot_id}: expected one item text, got {texts}")
        ((item_id, text),) = texts.items()
        card_path = out / f"card_{shot_id}_{st.card_key(text)}.png"
        card_path.write_bytes(st.render_card(text))
        arm = build_arm(clip, text, "<card-url>", item_id)
        arms.append(
            {
                "shotId": shot_id,
                "itemId": item_id,
                "text": text,
                "cardFile": card_path.name,
                "cardKey": f"rc3/{ids[0]}/scene-text/{st.card_key(text)}.png",
                "controlClipJobId": clip.get("jobId"),
                "request": arm,
            }
        )
        print(f"\n== {shot_id}  item={item_id}  text={text!r}")
        print(f"   control clip: job {clip.get('jobId')}, {len(clip.get('references') or [])} refs")
        print(f"   probe: {len(arm['reference_image_urls'])} reference images (card = Image {arm['cardImageNumber']})")
        print("   roster block:")
        for line in arm["prompt"].split("\n\n")[0].split("\n"):
            print("     " + line)
        print(f"   card: {card_path}")
    (out / "bundle.json").write_text(json.dumps(arms, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDry run only. Nothing uploaded or submitted. Bundle: {out / 'bundle.json'}")
    return 0


async def apply(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.models.provider import VideoSubmitRequest
    from app.providers.seedance import SeedanceProvider
    from app.services.credits import get_seedance_token_cost
    from app.services.s3 import get_image_url, upload_image

    settings = get_settings()
    out = Path(args.out)
    arms = json.loads((out / "bundle.json").read_text(encoding="utf-8"))
    if not settings.ark_api_key:
        raise SystemExit("no ARK_API_KEY in this env")
    print(f"Uploading cards and submitting {len(arms)} renders with {args.env_file}")
    provider = SeedanceProvider()

    async def one(arm: dict[str, Any]) -> dict[str, Any]:
        await upload_image((out / arm["cardFile"]).read_bytes(), arm["cardKey"])
        card_url = get_image_url(arm["cardKey"])
        req = dict(arm["request"])
        refs = req["reference_image_urls"][:-1] + [card_url]
        submit = VideoSubmitRequest(
            prompt=req["prompt"],
            image_url=req["image_url"],
            reference_image_urls=refs,
            duration=req["duration"],
            aspect_ratio=req["aspect_ratio"],
            generate_audio=False,
        )
        task = await provider.submit_job(submit, settings.ark_api_key)
        print(f"{arm['shotId']}: task {task.job_id}")
        constraints = provider.get_constraints()
        for _ in range(constraints.polling.max_attempts):
            status = await provider.check_status(task.job_id, settings.ark_api_key)
            if status.status == "failed":
                return {"shotId": arm["shotId"], "error": status.error}
            if status.status == "completed":
                data = await provider.download_video(task.job_id, settings.ark_api_key)
                path = out / f"probe_{arm['shotId']}.mp4"
                path.write_bytes(data)
                cost = get_seedance_token_cost(status.total_tokens) if status.total_tokens else None
                return {"shotId": arm["shotId"], "file": str(path), "costUsd": cost}
            await asyncio.sleep(constraints.polling.interval_ms / 1000)
        return {"shotId": arm["shotId"], "error": "timed out"}

    results = await asyncio.gather(*(one(a) for a in arms))
    (out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--project", default="nlfRNvVcy4gqz2V8fUke")
    parser.add_argument("--plan", default="440617f8", help="video plan id prefix")
    parser.add_argument("--out", required=True, help="scratchpad dir for cards, bundle, mp4s")
    parser.add_argument("--apply", action="store_true", help="PAID: upload cards + submit renders (sandbox env)")
    return parser.parse_args()


if __name__ == "__main__":
    _args = _parse_args()
    if _args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(_args.env_file, override=True):
            raise SystemExit(f"--env-file {_args.env_file}: not found or empty")
    raise SystemExit(asyncio.run((apply if _args.apply else dry_run)(_args)))
