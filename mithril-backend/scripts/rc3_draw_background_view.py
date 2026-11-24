"""Draw one more view of an RC3 background (intent rc3-one-background-for-every-zone). PAID with --write.

The PD does this on the RC3 sheets page (each background's "Views for other zones"); this script
is the same action for QA and for a project without the page. A background has one RC3 image, its
``medium`` angle. A zone the medium angle does not show (the hallway outside a flat's door) gets
its own view: drawn from the medium image as the reference, so the materials, light and the door
stay the same, and stored as an ``angles`` entry with ``rc3View: true`` and the ``description``
frames match against the zone on screen (``RC3_ZONE_VIEWS_ENABLED``). Run inside the worker:

    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION"          # dry run
    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION" --write  # one image

The description should name the zone the way staging does ("the hallway outside the apartment
door"), in English. Cost: one Gemini image, booked on the credits ledger. Drawing a view again
under the same name replaces it.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys


async def main(args: argparse.Namespace) -> int:
    from app.core import rc3_zone_views
    from app.services import rc3_background_views as views
    from app.services.firestore import get_db, get_rc3_run_service

    if not re.fullmatch(rc3_zone_views.NAME_PATTERN, args.name):
        print("a view name is lower-case letters, digits and dashes, e.g. hallway")
        return 1
    runs = get_rc3_run_service()
    background = await runs.get_background(args.project, args.background)
    if not background:
        print(f"no background {args.background} in {args.project}")
        return 1
    print("background:", background.get("name"), "| views now:", [v["name"] for v in rc3_zone_views.pd_views(background)])
    print("prompt:", views.prompt_for(background, args.description))
    if not args.write:
        print("dry run: nothing drawn (add --write to draw one image)")
        return 0
    project = (await get_db().collection("projects").document(args.project).get()).to_dict() or {}
    owner = str(project.get("userId") or project.get("ownerId") or project.get("createdBy") or "qa-script")
    try:
        view = await views.draw_view(runs, args.project, args.background, args.name, args.description, owner)
    except views.BackgroundViewError as refused:
        print(f"refused ({refused.code}): {refused.message}")
        return 1
    print("drawn:", view["imageRef"])
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Draw one more view of an RC3 background (paid with --write).")
    parser.add_argument("project")
    parser.add_argument("background")
    parser.add_argument("name", help="short view name, e.g. hallway")
    parser.add_argument("description", help="what the view shows, in English, as staging names the zone")
    parser.add_argument("--write", action="store_true", help="draw and store the view (one paid image)")
    sys.exit(asyncio.run(main(parser.parse_args())))
