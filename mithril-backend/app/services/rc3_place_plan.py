"""The place plan: the paid text call, what it writes, and the pictures drawn from it (owner decision 2026-12-19).

The rules are ``app/core/rc3_place_plan.py``'s. What runs here:

- ``begin``: one run per project at a time for each kind of work (``plan``, ``pictures``), claimed in a transaction at
  ``projects/{id}/rc3PlacePlan/{kind}``, so two presses never pay twice. One left running by a process that stopped no
  longer counts after ``STUCK_AFTER_S``.
- ``run_plan`` (the worker's task): reads the script, the story and the cards; makes the one call (and at most one
  repair), booked in the name of the person who confirmed it; writes one record for each group of joined places, under
  every place's key; and links the places the plan joins, where the person linked none.
- ``run_pictures`` (the worker's task): two pictures of each room from the exact cameras of the record, one after the
  other so each takes its look from the one before. Started only by the person, who said yes to their count and cost.
- ``change``: one correction by the person. Free: the layout is worked out again from the plan, no call is made.

Nobody's approval is claimed: the record says ``approval: {"by": "auto"}`` until a person approves a place's card
(``approve``), and that approval holds only for what the card showed.
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core import rc3_place_names
from app.core import rc3_place_plan as core
from app.core.model_routing import FIXED_ROUTES, fixed_route
from app.services import picture_price, rc3_step3_fill

logger = logging.getLogger(__name__)

PLAN, PICTURES = "plan", "pictures"
RUNNING, DONE, FAILED = "running", "done", "failed"
STUCK_AFTER_S = {PLAN: 900, PICTURES: 3600}
NO_STORY, NO_PLACES, NOTHING_OPEN, ALREADY_RUNNING, NO_PLAN, NO_KEY = (
    "no_story", "no_places", "nothing_open", "already_running", "no_plan", "no_api_key")
PICTURE_STAGE = "rc3_image_draw"  # one picture's price, as every background picture's


class PlanRefused(Exception):
    """The work was not started, or could not run. ``code`` is the page's."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code


def _runs() -> Any:
    from app.services.firestore import get_rc3_run_service

    return get_rc3_run_service()


# --- one run at a time ----------------------------------------------------------------------------------------------


def state_path(project_id: str, kind: str) -> str:
    return f"projects/{project_id}/rc3PlacePlan/{kind}"


async def read_state(client: Any, project_id: str, kind: str) -> dict[str, Any] | None:
    snapshot = await client.document(state_path(project_id, kind)).get()
    return (snapshot.to_dict() or None) if snapshot.exists else None


def is_running(doc: Any, kind: str, now: datetime | None = None) -> bool:
    if not isinstance(doc, dict) or doc.get("status") != RUNNING:
        return False
    try:
        started = datetime.fromisoformat(doc["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return (now or datetime.now(UTC)) - started < timedelta(seconds=STUCK_AFTER_S[kind])


def for_page(doc: Any, kind: str) -> dict[str, Any] | None:
    """What the page is told of the last run of a kind."""
    if not isinstance(doc, dict):
        return None
    status = doc.get("status")
    if status == RUNNING and not is_running(doc, kind):
        status = FAILED
    return {"status": status, "startedAt": doc.get("startedAt"), "error": doc.get("error") if status == FAILED else None,
            "done": doc.get("done") or 0, "count": doc.get("count") or 0, "places": doc.get("places") or []}


async def begin(client: Any, project_id: str, kind: str, uid: str, **fields: Any) -> dict[str, Any]:
    """Claim the project's one run of ``kind``."""
    from google.cloud.firestore_v1.async_transaction import async_transactional

    ref = client.document(state_path(project_id, kind))
    run = {"id": uuid.uuid4().hex, "status": RUNNING, "startedAt": datetime.now(UTC).isoformat(), "by": uid,
           "error": None, "done": 0, **fields}

    @async_transactional
    async def claim(transaction: Any) -> dict[str, Any]:
        snapshot = await ref.get(transaction=transaction)
        if snapshot.exists and is_running(snapshot.to_dict() or {}, kind):
            raise PlanRefused(ALREADY_RUNNING)
        transaction.set(ref, run)
        return run

    return await claim(client.transaction())


async def take(client: Any, project_id: str, kind: str, run_id: str, uid: str) -> dict[str, Any] | None:
    """The claimed run, marked as taken by the one task that runs it; None when the task was delivered twice."""
    from google.cloud.firestore_v1.async_transaction import async_transactional

    ref = client.document(state_path(project_id, kind))

    @async_transactional
    async def mark(transaction: Any) -> dict[str, Any] | None:
        snapshot = await ref.get(transaction=transaction)
        run = (snapshot.to_dict() or {}) if snapshot.exists else {}
        if (run.get("id"), run.get("status"), run.get("by")) != (run_id, RUNNING, uid) or run.get("takenAt"):
            return None
        transaction.set(ref, {**run, "takenAt": datetime.now(UTC).isoformat()})
        return run

    return await mark(client.transaction())


async def note(client: Any, project_id: str, kind: str, run_id: str, fields: dict[str, Any]) -> None:
    """Write how a run stands, unless another one took its place meanwhile."""
    now = await read_state(client, project_id, kind)
    if now and now.get("id") == run_id:
        await client.document(state_path(project_id, kind)).set({**now, **fields})


async def finish(client: Any, project_id: str, kind: str, run_id: str, fields: dict[str, Any]) -> None:
    await note(client, project_id, kind, run_id, {**fields, "finishedAt": datetime.now(UTC).isoformat()})


# --- reading --------------------------------------------------------------------------------------------------------


async def sources(project_id: str, run_id: str | None) -> dict[str, Any]:
    """What the places are worked out from: ``{run, places, links, backgrounds}``. ``links``: only the person's own."""
    from app.services.firestore import get_id_converter_service

    run = await rc3_step3_fill.read_run(project_id, run_id)
    glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")
    places = core.places_of(glossary, (run or {}).get("storyPack"), (run or {}).get("script"))
    backgrounds = {str(b["matchedLocationId"]): b for b in await _runs().list_backgrounds(project_id)
                   if b.get("matchedLocationId")}
    links = {k: [x for x in b["connectedTo"] if isinstance(x, str)] for k, b in backgrounds.items()
             if not core.links_are_ours(b)}
    return {"run": run, "places": places, "links": links, "backgrounds": backgrounds}


async def records(project_id: str) -> list[dict[str, Any]]:
    """Every planned record of the project, each group once."""
    out: dict[str, dict[str, Any]] = {}
    for record in await _runs().list_world_records(project_id, planned=True):
        key = record.get("groupId") or record.get("placeKey")
        if key not in out or (record.get("version") or 0) > (out[key].get("version") or 0):
            out[key] = record
    return sorted(out.values(), key=lambda r: str(r.get("placeKey")))


def open_places(read: dict[str, Any], known: list[dict[str, Any]], only: list[str] | None = None) -> list[dict[str, Any]]:
    """The places a run would ask about now: one with no plan, or whose part of the script changed since, with every
    place joined to it (a group is worked out together). ``only``: these places and their groups, changed or not."""
    digests = core.input_digests(read["places"], (read["run"] or {}).get("script"), read["links"])
    had = {place: digest for record in known for place, digest in (record.get("inputs") or {}).items()}
    wanted = {p for p in digests if (p in only if only is not None else had.get(p) != digests[p])}
    groups = [set(core.script_places(r["plan"])) for r in known if r.get("plan")]
    groups += [{place, *links} for place, links in read["links"].items()]
    while True:
        more = {p for group in groups if group & wanted for p in group} - wanted
        if not more:
            break
        wanted |= more
    return [p for p in read["places"] if p["id"] in wanted][:core.MOST_PLACES]


async def with_cast(project_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """The record with the people's heights as their cards say them now; whose card gives no number, about how tall its words
    make them (``guess``: for the sketch and the camera only)."""
    now = await cast_of(project_id, words=True)
    kept = [c for c in record.get("cast") or [] if c.get("entityId") not in now or (
        now[c["entityId"]].get("guess") and not c.get("guess"))]
    known = {c["entityId"] for c in kept}
    return {**record, "cast": [*kept, *({"entityId": k, **v} for k, v in sorted(now.items()) if k not in known)]} if now else record


async def cast_of(project_id: str, words: bool = False) -> dict[str, dict[str, Any]]:
    """Each person's height as their Step 3 card says it, by script ID: ``{id: {height, name}}``; {} when the cards cannot be
    read. Nobody's is guessed, unless ``words``: then from the card's words, marked ``guess``."""
    from app.core import rc3_step3_records
    from app.services.firestore import get_db
    from app.services.rc3_step3_store import Rc3Step3Store

    def metres(holder: Any) -> float | None:
        fact = (holder or {}).get(rc3_step3_records.HEIGHT)
        if not isinstance(fact, dict):
            return None
        return rc3_step3_records.height_metres((fact.get("override") or {}).get("text") or fact.get("text"))

    def said(holders: list[Any], field: str) -> str:
        for holder in holders:
            fact = (holder or {}).get(field)
            text = ((fact.get("override") or {}).get("text") or fact.get("text")) if isinstance(fact, dict) else None
            if text:
                return str(text.get("en") or text.get("ko") or "") if isinstance(text, dict) else str(text)
        return ""

    out: dict[str, dict[str, Any]] = {}
    try:
        known = (await Rc3Step3Store(get_db()).read_for_import(f"projects/{project_id}"))["known"]
        for item in known:
            record = item["record"]
            states = {s["stateKey"]: s.get("appearance") for s in record.get("states") or []}
            name = record["names"]["display"]
            for entry in item["link"]["ids"]:
                height = metres(states.get(entry.get("stateKey"))) or metres(record.get("shared"))
                if height:
                    out[entry["id"]] = {"height": height, "name": name.get("en") or name.get("ko")}
                elif words:
                    holders = [states.get(entry.get("stateKey")), record.get("shared")]
                    about = core.height_from_words(*(said(holders, f) for f in ("build", "apparentAge", "gender")))
                    if about:
                        out[entry["id"]] = {"height": about, "guess": True}
    except Exception:  # noqa: BLE001 - a place without heights is still a place
        logger.warning("[PLACE-PLAN] %s: the cards' heights could not be read", project_id, exc_info=True)
    return out


# --- the call -------------------------------------------------------------------------------------------------------


async def ask(project_id: str, run_id: str, uid: str, payload: dict[str, Any], attempt: int = 1) -> dict[str, Any]:
    """One paid call. Raises ``PlanRefused`` when it gives no usable reply (it is booked all the same)."""
    from app.config import get_settings
    from app.prompts.rc3_place_plan import ACTIVE_RC3_PLACE_PLAN_PROMPT, reply_schema
    from app.providers.llm import get_llm_provider
    from app.services.rc3_identity_assets import ledger_job
    from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, call_stage

    route = fixed_route(core.TASK)

    async def keep(_: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3/{project_id}/place-plan/{run_id}", keep,
                            job=ledger_job(run_id, uid, project_id, kind=core.STAGE))
    try:
        return await call_stage(
            recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model,
            api_key=get_settings().gemini_api_key or "", template=ACTIVE_RC3_PLACE_PLAN_PROMPT, stage=core.STAGE,
            task=core.TASK, schema_name="place_plan",
            file_name=core.FILE_NAME if attempt == 1 else core.FILE_NAME.replace(".json", f"_{attempt}.json"),
            payload=payload, schema=reply_schema(), validator=core.reply_errors)
    except RunStoppedError as stop:
        raise PlanRefused("call_failed", str(stop)) from stop


async def _style(project_id: str) -> str:
    try:
        profile = await _runs().get_style_profile(project_id) or {}
    except Exception:  # noqa: BLE001 - the style only colours the plan's words
        return ""
    return ". ".join(str(x).strip() for x in (profile.get("styleKeyword"), profile.get("styleRules")) if str(x or "").strip())


def _records(plan: dict[str, Any], cast: dict[str, Any], digests: dict[str, str]) -> list[dict[str, Any]]:
    """The plan's records, one for each group of joined places. A group that cannot be drawn up falls back to what the
    story and the person say of it."""
    out = []
    for group in core.groups(plan):
        record, notes = core.to_world(group, cast=cast)
        if core.problems(record):
            group = core.plain(group)
            record, notes = core.to_world(group, cast=cast)
            notes.append("plain")
        places = core.script_places(group)
        out.append({**record, "status": "approved", "approval": {"by": "auto"}, "plan": group, "notes": notes,
                    "groupId": core.PLACE + min(places), "inputs": {p: digests[p] for p in places if p in digests}})
    return out


async def run_plan(client: Any, project_id: str, run_id: str, uid: str) -> dict[str, Any]:
    """One run, from its claimed document to its end. Never raises: how it ended is in the document."""
    claimed = await take(client, project_id, PLAN, run_id, uid)
    if claimed is None:
        return {"status": "skipped"}
    try:
        read = await sources(project_id, claimed.get("runId"))
        known = await records(project_id)
        places = open_places(read, known, claimed.get("only"))
        if not places:
            raise PlanRefused(NOTHING_OPEN)
        paragraphs = await rc3_step3_fill.story_paragraphs(project_id, read["run"])
        if not paragraphs:
            raise PlanRefused(NO_STORY)
        cast = await cast_of(project_id)
        asked = {p["id"] for p in places}
        old = core.join([r["plan"] for r in known if set(core.script_places(r["plan"])) & asked])
        payload = core.payload(places, paragraphs, script=(read["run"] or {}).get("script"), links=read["links"],
                               heights={k: v["height"] for k, v in cast.items()}, style=await _style(project_id),
                               kept=core.decided(old))
        digests = core.input_digests(places, (read["run"] or {}).get("script"), read["links"])

        def made(reply: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
            plan = core.merge(old, core.read_reply(reply, places, paragraphs, project_id))
            return plan, core.plan_problems(plan, read["links"])

        reply = await ask(project_id, run_id, uid, payload)
        plan, wrong = made(reply)
        if wrong:
            # One repair, told what does not fit. A reply that is no better, or none, leaves the first one standing.
            try:
                again, still = made(await ask(project_id, run_id, uid, {**payload, "previous_reply": reply,
                                                                       "problems": wrong}, attempt=2))
                if len(still) < len(wrong):
                    plan, wrong = again, still
            except PlanRefused:
                logger.warning("[PLACE-PLAN] %s: the repair gave no reply; the first one is used", project_id)
        written: list[str] = []
        for record in _records(plan, cast, digests):
            keys = [core.PLACE + p for p in core.script_places(record["plan"])]
            stored = await _runs().change_world_records(
                project_id, keys, lambda now, mine=record: {**mine, "pictures": core.carry_pictures(now, mine),
                                                              # counts again only where nothing of the place changed
                                                              "approval": (now or {}).get("approval") or mine["approval"]},
                {"id": uid, "by": f"model:{FIXED_ROUTES[core.TASK][1]}"})
            if stored is None:
                logger.warning("[PLACE-PLAN] %s: %s keeps the layout a person measured", project_id, keys)
                continue
            written += core.script_places(record["plan"])
        await _link(project_id, plan, read["backgrounds"])
        ended = {"status": DONE, "error": None, "places": written, "done": len(written), "problems": wrong}
    except PlanRefused as err:
        logger.warning("[PLACE-PLAN] %s: %s", project_id, err)
        ended = {"status": FAILED, "error": err.code}
    except Exception:  # noqa: BLE001 - the page is told it failed; the places stand as they are
        logger.exception("[PLACE-PLAN] %s: the run failed", project_id)
        ended = {"status": FAILED, "error": "failed"}
    await finish(client, project_id, PLAN, run_id, ended)
    return ended


async def _link(project_id: str, plan: dict[str, Any], backgrounds: dict[str, dict[str, Any]]) -> None:
    """G6: what each place opens onto, on the place itself, where the person set nothing."""
    for place, links in core.links_of(plan).items():
        background = backgrounds.get(place)
        if background is None or not core.links_are_ours(background) or (not links and "connectedTo" not in background):
            continue
        try:
            await _runs().set_planned_links(project_id, background["id"], links)
        except Exception:  # noqa: BLE001 - the record holds the doors; this is for the page and the old pictures
            logger.warning("[PLACE-PLAN] %s: %s could not be linked", project_id, place, exc_info=True)


# --- one correction --------------------------------------------------------------------------------------------------


async def _group(project_id: str, place: str) -> dict[str, Any]:
    """The planned record a place (a script place, or an ``X_`` space of a group) belongs to."""
    found = next((r for r in await records(project_id) if core.room_by(r.get("plan") or {}, place)), None)
    if found is None:
        raise PlanRefused(NO_PLAN)
    return found


def _keys(record: dict[str, Any]) -> list[str]:
    return [core.PLACE + p for p in core.script_places(record["plan"])]


async def change(project_id: str, uid: str, place: str, op: str, target: str | None,
                 values: dict[str, Any] | None) -> dict[str, Any]:
    """One correction of one place, on the plan as it stands now. ``core.ChangeRefused`` when it cannot be made."""
    group = await _group(project_id, place)
    cast = {c["entityId"]: {"height": c["height"], "name": c.get("name")} for c in group.get("cast") or []}

    def changed(now: dict[str, Any] | None) -> dict[str, Any] | None:
        if now is None or not core.room_by(now.get("plan") or {}, place):
            return None
        plan = core.change(now["plan"], op, room=place, target=target, values=values)
        record, notes = core.to_world(plan, cast=cast)
        if core.problems(record):
            raise core.ChangeRefused("does_not_fit")
        kept = {k: now[k] for k in ("status", "approval", "groupId", "inputs") if k in now}
        return {**record, **kept, "plan": plan, "notes": notes, "pictures": core.carry_pictures(now, record)}

    stored = await _runs().change_world_records(project_id, _keys(group), changed, {"id": uid, "by": "person"})
    if stored is None:
        raise PlanRefused(NO_PLAN)
    return stored


async def approve(project_id: str, uid: str, place: str) -> dict[str, Any]:
    """The person says yes to one place's card as it stands: what is in it and its pictures. Free."""
    group = await _group(project_id, place)
    if place not in core.script_places(group["plan"]):
        raise core.ChangeRefused("no_place")
    at = datetime.now(UTC).isoformat()

    def stamped(now: dict[str, Any] | None) -> dict[str, Any] | None:
        return core.approved(now, place, uid, at) if now and core.room_by(now.get("plan") or {}, place) else None

    stored = await _runs().change_world_records(project_id, _keys(group), stamped, {"id": uid, "by": "person"})
    if stored is None:
        raise PlanRefused(NO_PLAN)
    return stored


# --- pictures --------------------------------------------------------------------------------------------------------


def pictures_open(record: dict[str, Any], only: list[str] | None = None) -> list[dict[str, Any]]:
    """The pictures to draw of a group, in order: the ones it lacks or whose list changed since. ``only``: these rooms,
    and all of theirs when none is out of date (a person who asks again wants another)."""
    now = core.layout_digest(record)
    have = {p["pictureId"]: p for p in record.get("pictures") or []}
    asked = [p for p in core.picture_order(record) if only is None or p["room"] in only]
    stale = [p for p in asked if (have.get(p["pictureId"]) or {}).get("layoutDigest") != now]
    return stale or (asked if only is not None else [])


async def _look(record: dict[str, Any], entry: dict[str, Any], backgrounds: dict[str, dict[str, Any]],
                fresh: dict[str, bytes]) -> tuple[bytes | None, str]:
    """Image 2 of a picture: the other view of the same room, or the next place's picture that shows their door, or the
    place's own main picture; ``(None, "none")`` when there is nothing to take a look from."""
    from app.core import rc3_posed_view as posed
    from app.core.rc3_zone_views import medium_angle
    from app.services.s3 import download_image

    async def stored(picture_id: str | None) -> bytes | None:
        if picture_id in fresh:
            return fresh[picture_id]
        pic = next((p for p in record.get("pictures") or [] if p["pictureId"] == picture_id), None)
        return await download_image(pic["imageRef"]) if pic else None

    same = entry["look"] if entry["look"] and entry["look"].startswith(f"{entry['room']}:") else None
    if same and (image := await stored(same)):
        return image, posed.SAME
    own = medium_angle(backgrounds.get(entry["room"]) or {})
    if own and own.get("imageRef"):
        mine = next((p for p in record.get("pictures") or [] if p["pictureId"] == entry["pictureId"]), None)
        if mine and mine.get("imageRef") == own["imageRef"]:
            # Drawn again, the place's main picture is this very one: as the look "from a different camera" it would hand on
            # the mistakes it is drawn again for (a wardrobe turned the wrong way). The room's other view is another camera.
            other = next((p["pictureId"] for p in record["pictures"] if p["room"] == entry["room"] and p["pictureId"] != entry["pictureId"]), None)
            if image := await stored(other):
                return image, posed.SAME
        return await download_image(own["imageRef"]), posed.SAME
    if entry["look"] and not same and (image := await stored(entry["look"])):
        return image, posed.NEXT
    return None, posed.NONE


def request_for(record: dict[str, Any], entry: dict[str, Any], *, style: str, look: str) -> dict[str, Any]:
    """What one picture sends besides its look: ``{prompt, guide, pose, plan}``. Free."""
    from app.core import rc3_posed_view as posed

    room = next(r for r in record["rooms"] if r["roomId"] == entry["room"])
    view = posed.plan(record, entry["room"], core.poses(record, entry["room"])[entry["view"]], film_set=True)
    prompt = posed.prompt(record, view, style=style, finishes=room.get("finishes") or "",
                          description=f"Light: {room['light']}" if room.get("light") else "", look=look)
    if style:
        # The grey blocks pull the picture toward a 3D render: said once more at the end, where it weighs most.
        prompt += (f"\nDRAWING STYLE OF THE WHOLE PICTURE: {style.strip().rstrip('.')}. The grey blocks of image 1 say where "
                   "things are, never how they are drawn: every surface, line and shadow is drawn in this style, the same one "
                   "the characters of this project are drawn in. Where image 2 is drawn differently, this style wins.")
    pose = {k: view["pose"][k] for k in ("x", "y", "z", "yaw", "hfov", "pitch", "back", "filmSet") if k in view["pose"]}
    return {"prompt": prompt, "guide": posed.guide(record, view), "pose": pose, "plan": view}


async def draw_one(project_id: str, uid: str, record: dict[str, Any], entry: dict[str, Any], *, style: str,
                   backgrounds: dict[str, dict[str, Any]], fresh: dict[str, bytes], api_key: str) -> dict[str, Any]:
    """One picture, drawn again once when it does not follow the layout; the better of the two is kept.

    With ``rc3_room_check_enabled`` a picture that follows it is also looked at against the plan, drawn again once when a
    thing that matters is wrong in it, told what was wrong; ``check`` says how the kept one stands."""
    from PIL import Image

    from app.core import rc3_posed_view as posed
    from app.core import rc3_room_check
    from app.services import rc3_room_check as room_check
    from app.services.rc3_background_views import paid_picture

    look, kind = await _look(record, entry, backgrounds, fresh)
    made = request_for(record, entry, style=style, look=kind)
    images, labels = [made["guide"]], [posed.GUIDE_LABEL]
    if look is not None:
        images.append(look)
        labels.append(posed.LOOK_LABEL if kind == posed.SAME else posed.NEXT_LABEL)
    best: dict[str, Any] | None = None
    cost, checks, words = 0.0, room_check.enabled(), made["prompt"]
    for n in range(2):
        try:
            image, url, paid = await paid_picture(project_id, uid, words, images, labels,
                                                  core.slug(entry["room"], "place"), entry["view"], api_key)
        except Exception:
            if best is None:
                raise
            break  # the first one is there and paid for
        cost += paid
        match = posed.follows(made["guide"], image)
        if checks:
            check = rc3_room_check.missed() if match < posed.FOLLOWS else await room_check.look(
                project_id, uid, record, made["plan"], image, name=f"{core.slug(entry['room'], 'place')}_{entry['view']}_{n + 1}")
            cost += check["costUsd"]
            if best is None or rc3_room_check.rank(check, match) > rc3_room_check.rank(best["check"], best["match"]):
                best = {"image": image, "url": url, "match": match, "check": check}
            words = made["prompt"] + rc3_room_check.again(check)
            if match >= posed.FOLLOWS and not rc3_room_check.wrong(check):
                break
            continue
        if best is None or match > best["match"]:
            best = {"image": image, "url": url, "match": match}
        if match >= posed.FOLLOWS:
            break
    with Image.open(io.BytesIO(best["image"])) as opened:
        size = opened.size
    fresh[entry["pictureId"]] = best["image"]
    return {"pictureId": entry["pictureId"], "room": entry["room"], "view": entry["view"], "imageRef": best["url"],
            "prompt": made["prompt"], "pose": made["pose"], "size": list(size), "crops": core.crops_of(record, made["plan"], size),
            "doors": posed.doors_drawn(record, made["plan"], best["image"], core.crops_of(record, made["plan"], size)),
            "match": best["match"], "layoutDigest": core.layout_digest(record), "costUsd": round(cost, 4),
            **({"check": best["check"]} if checks else {}),
            # A picture that missed the camera twice still shows how the room looks, not where things are.
            **({"lookOnly": True, "missed": True, "crops": {}} if best["match"] < posed.FOLLOWS else {})}


async def keep_directions(project_id: str, place: str) -> None:
    """After the pictures: a Direction that was told the same list of a place goes on with its new picture, for nothing
    (owner decision of 2026-12-20: only the picture changed). Never raises: it is then out of date, as any redraw made it."""
    from app.core.rc3_zone_views import medium_angle

    try:
        group = await _group(project_id, place)
        layout, told = core.layout_digest(group), core.told_digest(group)
        mine = {p["room"]: p["imageRef"] for p in group.get("pictures") or [] if p["view"] == core.IN and p.get("layoutDigest") == layout}
        for background in await _runs().list_backgrounds(project_id):
            key = str(background.get("matchedLocationId"))
            if key in mine and (medium_angle(background) or {}).get("imageRef") == mine[key]:
                kept = await _runs().repin_planned_picture(project_id, background, key, told)
                if kept:
                    logger.info("[PLACE-PLAN] %s: %s has a new picture of the same list; %s directions go on with it", project_id, key, len(kept))
    except Exception:  # noqa: BLE001
        logger.warning("[PLACE-PLAN] %s: the directions were not moved to the new pictures", project_id, exc_info=True)


async def run_pictures(client: Any, project_id: str, run_id: str, uid: str) -> dict[str, Any]:
    """The pictures the person said yes to, one after the other. Never raises."""
    from app.config import get_settings

    claimed = await take(client, project_id, PICTURES, run_id, uid)
    if claimed is None:
        return {"status": "skipped"}
    from app.providers.image.gemini import IMAGE_MODEL_USED

    done = 0
    try:
        api_key = get_settings().gemini_api_key or ""
        if not api_key:
            raise PlanRefused(NO_KEY)
        await picture_price.use_project_model(project_id)
        group = await _group(project_id, claimed["place"])
        wanted = {p["pictureId"] for p in pictures_open(group, claimed.get("only"))}
        todo = [p for p in core.picture_order(group) if p["pictureId"] in wanted][:claimed["count"]]
        backgrounds = {str(b.get("matchedLocationId")): b for b in await _runs().list_backgrounds(project_id)}
        # the style every other sheet of the project is drawn in (the page knows it), else the approved style profile
        heights = {c["entityId"]: {"height": c["height"], "name": c.get("name")} for c in group.get("cast") or []}
        style, fresh = claimed.get("style") or await _style(project_id), {}
        for entry in todo:
            picture = await draw_one(project_id, uid, group, entry, style=style, backgrounds=backgrounds, fresh=fresh,
                                     api_key=api_key)
            model = IMAGE_MODEL_USED.get()

            last = entry is todo[-1]
            words = picture.pop("prompt")  # for the place's own picture below; the record stays small

            def added(now: dict[str, Any] | None, mine: dict[str, Any] = picture) -> dict[str, Any] | None:
                if now is None:
                    return None
                drawn = {**now, "pictures": core.carry_pictures(
                    {"pictures": core.with_picture(now.get("pictures") or [], mine)}, now)}
                # only once the last one is drawn: the next picture is asked for with the same plan as the first
                return core.as_pictured(drawn, cast=heights) if last else drawn

            await _runs().change_world_records(project_id, _keys(group), added, {"id": uid, "by": "pictures"})
            own = backgrounds.get(entry["room"])
            if own and entry["view"] == "in":
                # The place's main picture is this one from now on, for the card and for every later step.
                await _runs().set_planned_picture(project_id, own["id"], picture["imageRef"], words,
                                                  int(datetime.now(UTC).timestamp() * 1000), model)
            done += 1
            await note(client, project_id, PICTURES, run_id, {"done": done})
        ended = {"status": DONE, "error": None, "done": done}
        await keep_directions(project_id, claimed["place"])
    except PlanRefused as err:
        ended = {"status": FAILED, "error": err.code, "done": done}
    except Exception:  # noqa: BLE001 - what was drawn is kept; the page offers the rest again
        logger.exception("[PLACE-PLAN] %s: the pictures stopped after %s", project_id, done)
        ended = {"status": FAILED, "error": "failed", "done": done}
    await finish(client, project_id, PICTURES, run_id, ended)
    return ended


# --- for the steps that read the plan ----------------------------------------------------------------------------------


async def next_place(project_id: str, place: str, carry: dict[str, Any] | None, sources: dict[str, Any]
                     ) -> dict[str, Any] | None:
    """The place a shot shows across its door, with the picture the direction took of it (``sources``: its
    ``assetSources``), for a shot the layout could not place: ``{key, name, imageRef, description, outside}``. None with
    the switch off, when the shot shows no far side, or when the place or its picture is not known (fail-open)."""
    from app.config import get_settings

    outside = rc3_place_names.stands_outside(carry)
    if not get_settings().rc3_place_plan_enabled or not (outside or (carry or {}).get("farSide")):
        return None
    try:
        backgrounds = await _runs().list_backgrounds(project_id)
        record = rc3_place_names.by_place(await records(project_id)).get(place)
        near = rc3_place_names.beside(place, backgrounds, record)
        found = rc3_place_names.across(carry, near)
    except Exception:  # noqa: BLE001 - the shot is drawn as before
        logger.warning("[PLACE-PLAN] %s: the place beyond %s could not be read", project_id, place, exc_info=True)
        return None
    image = (sources.get(f"BG:{found['key']}") or {}).get("imageRef") or found["imageRef"] if found else None
    return {**found, "imageRef": image, "outside": outside} if image else None


async def planned_records(project_id: str) -> list[dict[str, Any]]:
    """The records directing and staging are told; [] with the switch off or when they cannot be read (fail-open)."""
    from app.config import get_settings

    if not get_settings().rc3_place_plan_enabled:
        return []
    try:
        return await records(project_id)
    except Exception:  # noqa: BLE001
        logger.warning("[PLACE-PLAN] %s: the plans could not be read", project_id, exc_info=True)
        return []
