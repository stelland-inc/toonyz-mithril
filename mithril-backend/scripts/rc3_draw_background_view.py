"""Draw one more view of an RC3 background (intent rc3-one-background-for-every-zone). PAID with --write.

The PD does this on the RC3 sheets page (each background's "Views for other zones"); this script
is the same action for QA and for a project without the page. A background has one RC3 image, its
``medium`` angle. A zone the medium angle does not show (the hallway outside a flat's door) gets
its own view: drawn from the medium image as the reference, so the materials, light and the door
stay the same, and stored as an ``angles`` entry with ``rc3View: true`` and the ``description``
frames match against the zone on screen (``RC3_ZONE_VIEWS_ENABLED``). Run inside the worker:

    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION"          # dry run
    python scripts/rc3_draw_background_view.py PROJECT BACKGROUND_ID NAME "DESCRIPTION" --write  # one image

A view that must look another way than the main picture is drawn from an exact camera of the place's approved Step 3
layout (``rc3_posed_view``; words alone kept the main picture's camera):

    ... --needed DIRECTION_ID [--run RUN_ID]          # free: the fewest cameras the direction's held shots need
    ... NAME "DESCRIPTION" --pose X,Y,YAW[,HFOV]      # dry run: the words, and the layout guide as a PNG (--guide FILE)
    ... NAME "DESCRIPTION" --pose X,Y,YAW[,HFOV] --write   # one image

Metres and degrees clockwise from north, in the place record's own layout. What is printed at the end is the picture's
camera, to enter with the picture in the place record.

The description should name the zone the way staging does ("the hallway outside the apartment
door"), in English. Cost: one Gemini image, booked on the credits ledger. Drawing a view again
under the same name replaces it.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path


def camera(text: str | None) -> dict[str, float] | None:
    if text is None:
        return None
    values = [float(v) for v in text.split(",")]
    if len(values) not in (3, 4):
        raise argparse.ArgumentTypeError("a pose is X,Y,YAW or X,Y,YAW,HFOV")
    return dict(zip(("x", "y", "yaw", "hfov"), values, strict=False))


async def needed(args: argparse.Namespace) -> int:
    """The fewest cameras that clear the direction's "no approved picture looks this way" holds. Free."""
    from app.config import get_settings
    from app.core import rc3_posed_view as posed
    from app.core import rc3_state_v2
    from app.services import rc4_fact_gate as gate
    from app.services.firestore import get_rc3_run_service

    rc3_state_v2.register_readers()  # as the worker's start does: a script has no start of its own
    runs = get_rc3_run_service()
    direction = await runs.get_direction(args.project, args.run, args.needed)
    if not direction:
        print(f"no direction {args.needed} in run {args.run}")
        return 1
    rooms = await gate.approved_places(args.project)
    needs = gate.view_needs(direction, rooms, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    by_place: dict[str, list[dict]] = {}
    for need in needs:
        by_place.setdefault(need["record"]["placeKey"], []).append(need)
    left = {(n["shotId"], n["room"]) for n in needs}
    for group in by_place.values():
        record = group[0]["record"]
        names = {r["roomId"]: r["label"] for r in record["rooms"]}
        for found in posed.propose(record, group):
            pose = found["pose"]
            left -= {(s, found["room"]) for s in found["shots"]}
            print(f"{names[found['room']]}: --pose {pose['x']},{pose['y']},{pose['yaw']:g},{pose['hfov']:g}"
                  f"  for {', '.join(found['shots'])}")
    for shot_id, room in sorted(left):
        print(f"{shot_id}: no camera inside {room} gives a picture of what it sees; check the staging")
    if not needs:
        print("every shot that can be placed has the pictures it needs")
    return 0


async def main(args: argparse.Namespace) -> int:
    if args.needed:
        return await needed(args)
    if not (args.background and args.name and args.description):
        print("give the background, a name and a description (or --needed DIRECTION_ID --run RUN_ID)")
        return 1
    from app.core import rc3_posed_view as posed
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
    if args.pose is None:
        print("prompt:", views.prompt_for(background, args.description))
    else:
        try:
            asked = await views.posed_request(args.project, background, args.description, args.pose)
        except views.BackgroundViewError as refused:
            print(f"refused ({refused.code}): {refused.message}")
            return 1
        print("prompt:", asked["prompt"])
        if args.guide:
            Path(args.guide).write_bytes(asked["guide"])
            print("layout guide:", args.guide)
    if not args.write:
        print("dry run: nothing drawn (add --write to draw one image)")
        return 0
    project = (await get_db().collection("projects").document(args.project).get()).to_dict() or {}
    owner = str(project.get("userId") or project.get("ownerId") or project.get("createdBy") or "qa-script")
    try:
        view = await views.draw_view(runs, args.project, args.background, args.name, args.description, owner,
                                     pose=args.pose)
    except views.BackgroundViewError as refused:
        print(f"refused ({refused.code}): {refused.message}")
        return 1
    print("drawn:", view["imageRef"])
    if view.get("pose"):
        match = view.get("layoutMatch")
        if match is not None and match < posed.FOLLOWS:
            print(f"NOT the asked camera: the picture has {match:.0%} of the layout's lines. Do not put it in the place "
                  "record with this camera.")
        else:
            print(f"its camera, for the place record: {view['pose']} (layout match {match}). Look at the picture before "
                  "you approve it: the number cannot see a door or a wall the model added.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Draw one more view of an RC3 background (paid with --write).")
    parser.add_argument("project")
    parser.add_argument("background", nargs="?")
    parser.add_argument("name", nargs="?", help="short view name, e.g. hallway")
    parser.add_argument("description", nargs="?", help="what the view shows, in English, as staging names the zone")
    parser.add_argument("--pose", type=camera, help="the exact camera in the approved layout: X,Y,YAW[,HFOV]")
    parser.add_argument("--guide", help="write the layout guide the model gets to this file (with --pose)")
    parser.add_argument("--needed", metavar="DIRECTION_ID", help="list the cameras the direction's shots need (free)")
    parser.add_argument("--run", help="the direction's run (with --needed)")
    parser.add_argument("--write", action="store_true", help="draw and store the view (one paid image)")
    sys.exit(asyncio.run(main(parser.parse_args())))
