"""Draw one more view of an RC3 background (intent rc3-one-background-for-every-zone). PAID with --write.

A background has one RC3 image, its ``medium`` angle. A zone the medium angle does not show (the
hallway outside a flat's door) gets its own view: drawn from the medium image as the reference, so
the materials, light and the door stay the same, and stored as an ``angles`` entry with
``rc3View: true`` and the ``description`` frames match against the zone on screen
(``RC3_ZONE_VIEWS_ENABLED``). Run inside the worker container:

    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION"          # dry run
    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION" --write  # one image

The description should name the zone the way staging does ("the hallway outside the apartment
door"), in English. Cost: one Gemini image, booked on the credits ledger. Drawing a view again
under the same name replaces it.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid


def view_prompt(style: str, place: str, description: str) -> str:
    """The text for a new view: the same place as the reference image, seen where the zone is."""
    head = f"{style.rstrip('.')}. " if style else ""
    return (
        f"{head}{description.rstrip('.')}. This is another part of the same place as the reference image "
        f"({place.rstrip('.')}): keep its architecture, materials, colours, light and its front door exactly "
        "as in the reference (same door colour, panels, glass and handle). Background only: no people, no "
        "characters, no animals, no text or lettering."
    )


async def main(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.core import rc3_zone_views
    from app.providers.image import gemini_image_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.services.credits import get_credit_cost, get_credits_service
    from app.services.firestore import get_db
    from app.services.s3 import download_image, upload_image

    db = get_db()
    ref = (db.collection("projects").document(args.project).collection("bgSheet").document("settings")
           .collection("backgrounds").document(args.background))
    doc = (await ref.get()).to_dict()
    if not doc:
        print(f"no background {args.background} in {args.project}")
        return 1
    views = rc3_zone_views.views_of(doc)
    medium = next((a for a in doc.get("angles") or [] if a.get("angle") == rc3_zone_views.MEDIUM), None)
    if not medium or not medium.get("imageRef"):
        print("the background has no medium image to draw from")
        return 1
    style = str(medium.get("prompt") or "").split(". ", 1)[0] if ". " in str(medium.get("prompt") or "") else ""
    prompt = view_prompt(style, str(doc.get("description") or ""), args.description)
    print("background:", doc.get("name"), "| views now:", [v["view"] for v in views])
    print("prompt:", prompt)
    if not args.write:
        print("dry run: nothing drawn (add --write to draw one image)")
        return 0

    settings = get_settings()
    reference = await download_image(medium["imageRef"])
    request = ImageGenerateRequest(
        prompt=prompt, reference_images=[reference], reference_labels=[str(doc.get("name") or "the place")],
        reference_roles=["background"], aspect_ratio="16:9",
    )
    error = gemini_image_provider.validate_request(request)
    if error:
        print("invalid request:", error)
        return 1
    image = await gemini_image_provider.generate_image(request, settings.gemini_api_key or "")
    job_id = f"rc3-bg-view-{uuid.uuid4().hex[:10]}"
    project = (await db.collection("projects").document(args.project).get()).to_dict() or {}
    try:
        await get_credits_service().record_credit(
            user_id=str(project.get("userId") or project.get("ownerId") or project.get("createdBy") or "qa-script"),
            project_id=args.project, job_id=job_id, job_type="rc3_background_view", provider_id="gemini",
            cost_usd=get_credit_cost("image", "gemini"), update_job_doc=False,
        )
    except Exception as exc:  # record-only, like every RC3 booking
        print("could not book the cost:", exc)
    key = f"mithril/{args.project}/backgrounds/{args.background}/view_{args.name}_{job_id[-10:]}.png"
    url = await upload_image(image, key, "image/png")
    angles = rc3_zone_views.add_view(doc, args.name, args.description, url, prompt, int(time.time() * 1000))
    await ref.update({"angles": angles})
    print("drawn:", url)
    print("views now:", [v["view"] for v in rc3_zone_views.views_of({**doc, "angles": angles})])
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Draw one more view of an RC3 background (paid with --write).")
    parser.add_argument("project")
    parser.add_argument("background")
    parser.add_argument("name", help="short view name, e.g. hallway")
    parser.add_argument("description", help="what the view shows, in English, as staging names the zone")
    parser.add_argument("--write", action="store_true", help="draw and store the view (one paid image)")
    sys.exit(asyncio.run(main(parser.parse_args())))
