"""The place plan's work and its routes: one claimed run at a time, the paid calls faked, the records really written to an
in-memory database through ``Rc3RunService`` ($0, no network)."""

from __future__ import annotations

import asyncio
import copy
import io
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from app.api.routes import rc3_places as route
from app.config import get_settings
from app.core import rc3_place_plan as core
from app.services import firestore as fs
from app.services import rc3_place_plan as service
from tests.test_rc3_place_plan import HALL, HOME, STORY, door, nested, reply, room, thing

PROJECT = "ep1"
USER = SimpleNamespace(uid="u1", email="", role="user")


def run(work):
    return asyncio.run(work)


class Doc:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def collection(self, name):
        return Col(self.db, f"{self.path}/{name}")

    async def get(self, transaction=None):
        data = copy.deepcopy(self.db.docs.get(self.path))
        return SimpleNamespace(exists=data is not None, id=self.path.rsplit("/", 1)[1], to_dict=lambda: data)

    async def set(self, data):
        assert not nested(data), "a list inside a list cannot be stored"
        self.db.docs[self.path] = copy.deepcopy(data)


class Col:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def document(self, name):
        return Doc(self.db, f"{self.path}/{name}")

    def select(self, fields):
        return self

    async def stream(self):
        for path in sorted(self.db.docs):
            if path.rsplit("/", 1)[0] == self.path:
                yield await Doc(self.db, path).get()


class Db:
    def __init__(self):
        self.docs = {}

    def collection(self, name):
        return Col(self, name)

    def document(self, path):
        return Doc(self, path)

    def transaction(self):
        db = self

        class Txn:
            def set(self, ref, data):
                assert not nested(data), "a list inside a list cannot be stored"
                db.docs[ref.path] = copy.deepcopy(data)

            def update(self, ref, data):
                db.docs[ref.path].update(copy.deepcopy(data))

        return Txn()


@pytest.fixture
def at(monkeypatch):
    """A project with one script place, its story, a queue and faked paid calls."""
    db = Db()
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda f: f)
    import google.cloud.firestore_v1.async_transaction as txn

    monkeypatch.setattr(txn, "async_transactional", lambda f: f)
    runs = object.__new__(fs.Rc3RunService)
    runs.db = db
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(fs, "get_db", lambda: db)
    state = SimpleNamespace(
        db=db, runs=runs, asked=[], replies=[reply()], spent=[], queued=[], drawn=[], notes=["a small studio"],
        backgrounds=f"projects/{PROJECT}/bgSheet/settings/backgrounds", paragraphs=copy.deepcopy(STORY),
        picture=lambda guide: guide)
    db.docs[f"{state.backgrounds}/b1"] = {"matchedLocationId": HOME, "name": "Narin's studio"}

    async def read_run(project_id, run_id):
        return {"script": {"scenes": [{"scene_id": "SC1", "location_ref": HOME, "beats": [{"text": "She opens the door."}]}]},
                "storyPack": {"locations": [{"location_id": HOME, "source_refs": ["P0001"], "facts": state.notes[0]}]}}

    async def paragraphs(project_id, the_run):
        return state.paragraphs

    async def glossary(project_id):
        return {"glossary": []}

    async def cast(project_id):
        return {"C_NARIN": {"height": 1.6, "name": "Narin"}}

    async def ask(project_id, run_id, uid, payload, attempt=1):
        state.asked.append(payload)
        given = state.replies[min(len(state.asked), len(state.replies)) - 1]
        if isinstance(given, Exception):
            raise given
        return copy.deepcopy(given)

    async def style(project_id):
        return None

    async def allowed(project_id, user):
        return None

    async def spend(uid, kind, ctx=None):
        state.spent.append((kind, (ctx or {}).get("count", 1)))

    async def kiq(*args):
        state.queued.append(args)

    monkeypatch.setattr(service.rc3_step3_fill, "read_run", read_run)
    monkeypatch.setattr(service.rc3_step3_fill, "story_paragraphs", paragraphs)
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: SimpleNamespace(get_data=glossary))
    monkeypatch.setattr(runs, "get_style_profile", style, raising=False)
    monkeypatch.setattr(service, "cast_of", cast)
    monkeypatch.setattr(service, "ask", ask)
    monkeypatch.setattr(route, "require_project_access", allowed)
    monkeypatch.setattr(route, "require_project_decider", allowed)
    monkeypatch.setattr(route, "enforce_spend", spend)
    monkeypatch.setattr(get_settings(), "rc3_place_plan_enabled", True)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test")
    from app.workers import tasks

    monkeypatch.setattr(tasks.process_rc3_place_plan, "kiq", kiq)
    from app.services import rc3_background_views as views

    async def paid_picture(project_id, uid, prompt, images, labels, place_id, name, api_key):
        state.drawn.append(SimpleNamespace(prompt=prompt, images=images, labels=labels, place=place_id, name=name))
        made = state.picture(images[0])
        return made, f"https://pictures/{len(state.drawn)}.png", 0.07

    async def download(url):
        return url.encode()

    monkeypatch.setattr(views, "paid_picture", paid_picture)
    monkeypatch.setattr("app.services.s3.download_image", download)
    return state


def start(**more):
    return run(route.post_place_plan(route.PlacePlanRequest(project_id=PROJECT, **more), USER))


def work(at, n=-1):
    project_id, kind, run_id, uid = at.queued[n]
    target = service.run_pictures if kind == "pictures" else service.run_plan
    return run(target(at.db, project_id, run_id, uid))


def shown():
    return run(route.get_place_plan(PROJECT, USER))


def stored(at, place=HOME):
    return run(at.runs.get_world_record(PROJECT, f"BG:{place}"))


def test_a_press_makes_one_call_and_every_place_has_its_record(at):
    assert start()["places"] == [HOME] and at.spent == [("rc3_place_plan", 1)]
    assert shown()["plan"]["status"] == "running"
    ended = work(at)
    assert (ended["status"], ended["places"], len(at.asked)) == ("done", [HOME], 1)
    record = stored(at)
    assert core.problems(record) == [] and record["status"] == "approved" and record["approval"] == {"by": "auto"}
    assert (record["version"], record["placeKey"], record["madeBy"]) == (1, f"BG:{HOME}", "place_plan")
    assert record["cast"] == [{"entityId": "C_NARIN", "height": 1.6, "name": "Narin"}]
    page = shown()
    assert [p["place"] for p in page["groups"][0]["places"]] == [HOME, HALL] and page["open"] == []
    assert len(page["groups"][0]["toDraw"]) == 4
    # the story's change opens the place again; nothing else does
    at.notes[0] = "a studio with a balcony"
    assert shown()["open"] == [HOME]


def test_one_run_at_a_time_and_a_task_delivered_twice_pays_once(at):
    start()
    with pytest.raises(HTTPException) as second:
        start()
    assert second.value.detail["code"] == "already_running" and len(at.queued) == 1
    assert work(at)["status"] == "done" and work(at) == {"status": "skipped"} and len(at.asked) == 1
    with pytest.raises(HTTPException) as nothing:
        start()
    assert nothing.value.detail["code"] == "nothing_open"
    assert start(places=[HOME])["places"] == [HOME]  # asked for by name: again


def test_a_run_left_by_a_stopped_process_does_not_block(at):
    start()
    doc = at.db.docs[service.state_path(PROJECT, "plan")]
    doc["startedAt"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert shown()["plan"]["status"] == "failed" and start()["outcome"] == "started"


@pytest.mark.parametrize("empty,code", [("paragraphs", "no_story"), ("switch", "place_plan_disabled")])
def test_what_is_refused_is_refused_before_anything_is_paid(at, monkeypatch, empty, code):
    if empty == "switch":
        monkeypatch.setattr(get_settings(), "rc3_place_plan_enabled", False)
    else:
        at.paragraphs = []
    with pytest.raises(HTTPException) as refused:
        start()
    assert refused.value.detail["code"] == code and not at.spent and not at.queued


def test_a_failed_call_says_so_and_writes_nothing(at):
    at.replies = [service.PlanRefused("call_failed")]
    start()
    assert work(at)["error"] == "call_failed" and stored(at) is None
    assert shown()["plan"]["error"] == "call_failed" and start()["outcome"] == "started"


def test_a_plan_that_does_not_fit_is_asked_about_once_and_the_better_one_kept(at):
    bad = reply()
    bad["rooms"][0]["things"] = []
    at.replies = [bad, reply()]
    start()
    work(at)
    assert len(at.asked) == 2 and at.asked[1]["problems"] == [f"{HOME} has nothing in it: give its things"]
    assert stored(at)["objects"]
    at.replies = [bad, service.PlanRefused("call_failed")]
    at.asked.clear()
    start(places=[HOME])
    assert work(at)["status"] == "done"  # the first reply stands


def test_the_places_are_linked_where_the_person_set_nothing(at):
    at.db.docs[f"{at.backgrounds}/b2"] = {"matchedLocationId": "L_STORE"}

    async def read_run(project_id, run_id):
        return {"script": {"scenes": [{"location_ref": HOME, "beats": []}, {"location_ref": "L_STORE", "beats": []}]}}

    service.rc3_step3_fill.read_run = read_run
    given = reply()
    given["rooms"].append(room("L_STORE", "store", 3, 3, [thing("shelf", "N", 0.5, 1, 0.3, 2)]))
    given["openings"].append(door("store", "L_STORE", HALL, "N", 0.5))
    at.replies = [given]
    start()
    work(at)
    links = {d["matchedLocationId"]: d.get("connectedTo") for p, d in at.db.docs.items() if p.startswith(at.backgrounds)}
    assert links == {HOME: ["L_STORE"], "L_STORE": [HOME]}
    assert stored(at, "L_STORE")["groupId"] == stored(at)["groupId"] and len(shown()["groups"]) == 1
    at.db.docs[f"{at.backgrounds}/b1"]["connectedTo"] = []  # the person removed the link
    start(places=[HOME])
    work(at)
    assert at.db.docs[f"{at.backgrounds}/b1"]["connectedTo"] == []
    assert at.asked[-1]["places"][0]["opens_onto"] == []


def test_a_layout_a_person_measured_is_never_written_over(at):
    at.db.docs[f"projects/{PROJECT}/rc3WorldModels/BG:{HOME}"] = {"schema": "rc4.world.v1", "placeKey": f"BG:{HOME}"}
    start()
    assert work(at)["places"] == []
    assert stored(at) == {"schema": "rc4.world.v1", "placeKey": f"BG:{HOME}"}
    assert len(run(at.runs.list_world_records(PROJECT))) == 1 and run(service.records(PROJECT)) == []


def patch(**body):
    return run(route.patch_place_plan(route.PlaceChangeRequest(project_id=PROJECT, place=HOME, **body), USER))


def test_a_correction_is_free_and_outlives_the_next_run(at):
    start()
    work(at)
    page = patch(op="edit", target="desk", values={"where": "left"})
    assert page["version"] == 2 and len(at.asked) == 1 and len(at.spent) == 1
    desk = next(t for t in page["places"][0]["things"] if t["id"] == "desk")
    assert (desk["where"], desk["basis"]) == ("left", "user")
    patch(op="remove", target="shoe_cabinet")
    patch(op="add", values={"label": {"ko": "", "en": "mirror"}, "where": "door"})
    start(places=[HOME])
    work(at)
    assert at.asked[-1]["decided"]["removed"] == ["shoe cabinet"]
    assert {o["objectId"] for o in stored(at)["objects"] if o["room"] == HOME} == {"bed", "desk", "mirror"}
    with pytest.raises(HTTPException) as gone:
        patch(op="remove", target="shoe_cabinet")
    assert gone.value.status_code == 404


# --- pictures -----------------------------------------------------------------------------------------------------------


def draw(count=4, **more):
    return run(route.post_place_pictures(route.PlacePicturesRequest(project_id=PROJECT, place=HOME, count=count, **more), USER))


def test_the_pictures_are_drawn_in_order_each_from_the_one_before(at):
    start()
    work(at)
    with pytest.raises(HTTPException) as more:
        draw(count=3)
    assert more.value.detail["code"] == "count_changed" and len(at.spent) == 1
    assert draw()["count"] == 4 and at.spent[-1] == ("rc3_image_draw", 4)
    assert work(at) == {"status": "done", "error": None, "done": 4}
    assert [(d.place, d.name) for d in at.drawn] == [("l_narin_room", "in"), ("l_narin_room", "back"), ("x_corridor", "back"),
                                                     ("x_corridor", "in")]
    assert len(at.drawn[0].images) == 1 and "IMAGE 2" not in at.drawn[0].prompt  # nothing to take a look from yet
    assert at.drawn[1].images[1] == at.drawn[0].images[0] and "the same place from a DIFFERENT camera" in at.drawn[1].prompt
    assert "THE OTHER SIDE OF THE DOOR" in at.drawn[2].prompt and at.drawn[2].images[1] == at.drawn[1].images[0]
    record = stored(at)
    assert len(record["pictures"]) == 4 and all(p["match"] == 1.0 and not p.get("lookOnly") for p in record["pictures"])
    assert "front" in next(p for p in record["pictures"] if p["pictureId"] == f"{HALL}:back")["crops"]
    page = shown()
    assert page["groups"][0]["toDraw"] == [] and page["pictures"]["done"] == 4
    with pytest.raises(HTTPException):
        draw()
    assert draw(count=2, rooms=[HOME])["count"] == 2  # asked for again by name


def test_the_view_into_the_room_becomes_the_places_own_picture_and_keeps_the_one_before(at):
    place = at.db.docs[f"{at.backgrounds}/b1"]
    place.update(description="A small room", angles=[{"angle": "medium", "imageRef": "https://old.png", "prompt": "p"},
                                                     {"angle": "wide", "imageRef": "https://wide.png"}])
    start()
    work(at)
    draw()
    work(at)
    view = next(p for p in stored(at)["pictures"] if p["pictureId"] == f"{HOME}:in")
    place = at.db.docs[f"{at.backgrounds}/b1"]
    assert [(a["angle"], a["imageRef"]) for a in place["angles"]] == [("medium", view["imageRef"]), ("wide", "https://wide.png")]
    assert place["referenceImageRef"] == place["sheetDraw"]["imageRef"] == view["imageRef"]
    assert place["sheetDraw"]["drawnAt"] == place["angles"][0]["sheetDrawnAt"] > 0 and place["sheetDraw"]["prompt"]
    assert [(h["imageRef"], h["prompt"], h["drawnAt"]) for h in place["sheetHistory"]] == [("https://old.png", "p", None)]
    assert "prompt" not in view
    draw(count=2, rooms=[HOME])
    work(at)  # drawn again: the one before joins the history, the first stays once
    place = at.db.docs[f"{at.backgrounds}/b1"]
    assert [h["imageRef"] for h in place["sheetHistory"]] == ["https://old.png", view["imageRef"]]


def test_the_pictures_are_drawn_in_the_projects_own_style(at):
    start()
    work(at)
    draw(project_style=" 2D webtoon, clean line art. ")
    work(at)
    assert all(d.prompt.startswith("2D webtoon, clean line art.") and
               "DRAWING STYLE OF THE WHOLE PICTURE: 2D webtoon, clean line art." in d.prompt for d in at.drawn)


def test_a_place_with_no_picture_before_gets_this_one(at):
    start()
    work(at)
    draw()
    work(at)
    place = at.db.docs[f"{at.backgrounds}/b1"]
    assert [a["angle"] for a in place["angles"]] == ["medium"] and place["sheetHistory"] == []


def test_a_changed_list_puts_the_pictures_out_of_date(at):
    start()
    work(at)
    draw()
    work(at)
    page = patch(op="remove", target="desk")
    assert len(page["toDraw"]) == 4 and all(p["outOfDate"] for p in page["places"][0]["pictures"])
    assert all(p["lookOnly"] and p["crops"] == {} for p in stored(at)["pictures"])
    draw()
    work(at)
    assert not any(p.get("lookOnly") for p in stored(at)["pictures"])


def approve(place=HOME):
    return run(route.post_place_approval(route.PlaceApproveRequest(project_id=PROJECT, place=place), USER))


def test_a_person_approves_a_place_as_its_card_shows_it(at):
    start()
    work(at)
    with pytest.raises(HTTPException) as early:
        approve()
    assert early.value.detail["code"] == "not_drawn" and shown()["groups"][0]["places"][0]["approval"] == "not_drawn"
    draw()
    work(at)
    assert shown()["groups"][0]["places"][0]["approval"] == "waiting"
    page = approve()
    assert page["places"][0]["approval"] == "approved" and "approval" not in page["places"][1]  # the corridor has no card
    assert stored(at)["approval"]["places"][HOME]["by"] == "u1"
    with pytest.raises(HTTPException) as unknown:
        approve("L_NOWHERE")
    assert unknown.value.status_code == 404
    # worked out again with the same result, it still stands; any change asks again
    start(places=[HOME])
    work(at)
    assert shown()["groups"][0]["places"][0]["approval"] == "approved"
    assert patch(op="remove", target="desk")["places"][0]["approval"] == "not_drawn"
    draw()
    work(at)
    assert shown()["groups"][0]["places"][0]["approval"] == "waiting"


def blank():
    out = io.BytesIO()
    Image.new("RGB", (64, 36), "white").save(out, format="PNG")
    return out.getvalue()


def test_a_picture_that_misses_the_camera_is_drawn_once_more_and_no_more(at):
    start()
    work(at)
    at.picture = lambda guide: blank()
    draw()
    work(at)
    assert len(at.drawn) == 8 and all(p["lookOnly"] and p["crops"] == {} for p in stored(at)["pictures"])


def test_the_places_own_picture_is_the_look_of_the_first_one(at):
    at.db.docs[f"{at.backgrounds}/b1"]["angles"] = [{"angle": "medium", "name": "medium", "imageRef": "https://main.png"}]
    start()
    work(at)
    draw()
    work(at)
    assert at.drawn[0].images[1] == b"https://main.png" and at.drawn[1].images[1] == at.drawn[0].images[0]


def test_a_picture_drawn_again_never_takes_its_look_from_itself(at):
    """Drawn again because its wardrobe faced the wrong way, the room's main picture was handed the old one back as the look
    "from a different camera", mistakes and all (2026-12-20). The room's other view is another camera."""
    at.db.docs[f"{at.backgrounds}/b1"]["angles"] = [{"angle": "medium", "name": "medium", "imageRef": "https://main.png"}]
    start()
    work(at)
    draw()
    work(at)
    own = {p["pictureId"]: p["imageRef"] for p in stored(at)["pictures"]}
    draw(rooms=[HOME])
    work(at)
    assert [d.images[1] for d in at.drawn[4:]] == [own[f"{HOME}:back"].encode(), at.drawn[4].images[0]]


def test_what_was_drawn_is_kept_when_the_work_stops(at, monkeypatch):
    start()
    work(at)
    draw()
    count = {"n": 0}
    first = at.picture

    def fails(guide):
        count["n"] += 1
        if count["n"] == 2:
            raise RuntimeError("the provider is down")
        return first(guide)

    at.picture = fails
    ended = work(at)
    assert (ended["status"], ended["done"]) == ("failed", 1) and len(stored(at)["pictures"]) == 1
    assert len(shown()["groups"][0]["toDraw"]) == 3


def test_the_worker_task_refuses_a_stranger(at, monkeypatch):
    from app.api import video_key_access
    from app.workers import tasks

    async def no(project_id, user):
        return False

    monkeypatch.setattr(video_key_access, "has_project_access", no)
    start()
    assert run(tasks.process_rc3_place_plan(*at.queued[0]))["error"] == "forbidden" and not at.asked


def test_the_worker_task_itself_works_out_the_places_and_draws_them(at, monkeypatch):
    """The task body is run, not only the service: a wrong import inside it shows nowhere else."""
    from app.api import video_key_access
    from app.workers import tasks

    asked = []

    async def yes(project_id, user):
        asked.append((project_id, user.uid))
        return True

    monkeypatch.setattr(video_key_access, "has_project_access", yes)
    start()
    assert run(tasks.process_rc3_place_plan(*at.queued[-1]))["status"] == "done"
    draw()
    assert run(tasks.process_rc3_place_plan(*at.queued[-1]))["status"] == "done"
    assert asked == [(PROJECT, "u1")] * 2 and len(stored(at)["pictures"]) == 4
