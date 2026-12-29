"""A drawn picture of a place is looked at against the place's plan (``rc3_room_check_enabled``, 2026-12-20): what is asked,
what an answer means, which of two pictures is kept, and that off nothing is asked and nothing is written ($0, no network)."""

from __future__ import annotations

import copy
import json
import random

import pytest

from app.config import get_settings
from app.core import credit_limit
from app.core import rc3_place_plan as pp
from app.core import rc3_posed_view as posed
from app.core import rc3_room_check as rc
from app.core import rc3_world_model as wm
from app.services import picture_price
from app.services import rc3_room_check as service
from tests import test_rc3_place_plan_service as plans
from tests.test_rc3_place_plan import HALL, HOME, door, plan_of, reply, room, thing, world

at = plans.at  # the project of the place plan's own service tests
run = plans.run


def seen(record, key=HOME, view="in"):
    plan = posed.plan(record, key, pp.poses(record, key)[view], film_set=True)
    return plan, rc.questions(record, plan)


def of(asked, kind, name=None):
    return [q for q in asked if q["kind"] == kind and (name is None or (q["thing"] or {}).get("en") == name)]


def a_room(*things, **more):
    """One room with its door in the south wall and these things in it."""
    given = reply()
    given["rooms"][0]["things"] = list(things)
    given["rooms"][0].update(more)
    return world(plan_of(given))[0]


# --- what is asked ------------------------------------------------------------------------------------------------------


def test_a_wardrobe_seen_from_its_side_must_show_its_plain_side():
    """The owner's case: "which way does this wardrobe face?" The plan had its plain side toward the camera, the picture its
    doors, and nothing asked."""
    for wall, way in (("W", "right"), ("E", "left")):
        _, asked = seen(a_room(thing("wardrobe", wall, 0.5, 1.0, 0.6, 2.0)))
        (front,) = of(asked, rc.FRONT, "wardrobe")
        assert front["hard"] and front["expect"] == "yes"
        assert "a plain side, with no doors, drawers, shelves or handles" in front["question"] or f"toward the {way} side of the picture" in front["question"]
        assert f"faces the {way} of the picture" in front["correction"]
        (there,) = of(asked, rc.THERE, "wardrobe")
        assert f"in the {'left' if wall == 'W' else 'right'} half" in there["question"]
        (straight,) = of(asked, rc.STRAIGHT, "wardrobe")
        assert f"square to the {'left' if wall == 'W' else 'right'} wall" in straight["question"] and straight["hard"]
    _, asked = seen(a_room(thing("wardrobe", "N", 0.5, 1.0, 0.6, 2.0)))
    assert "turned toward the camera?" in of(asked, rc.FRONT, "wardrobe")[0]["question"]
    assert "square to the wall at the back" in of(asked, rc.STRAIGHT, "wardrobe")[0]["question"]


def test_doors_that_cannot_be_seen_from_here_are_not_missed():
    """The paid test of 2026-12-20: the wardrobe rightly showed its plain side, and was said to lack its two doors."""
    hidden = "doors, drawers and handles that are hard to see or missing from here are no mistake"
    for wall, way in (("W", "right"), ("E", "left"), ("N", None)):
        _, asked = seen(a_room({**thing("wardrobe", wall, 0.5, 1.0, 0.6, 2.0), "look": "white, two doors with silver handles"},
                               {**thing("bed", "W" if wall != "W" else "E", 0.8, 2.0, 1.2, 0.5), "look": "a low wooden bed"}))
        (look,) = of(asked, rc.LOOK, "wardrobe")
        assert (hidden in look["question"]) == bool(way) and (not way or f"turned toward the {way} side" in look["question"])
        assert all(hidden not in q["question"] for q in of(asked, rc.LOOK, "bed"))


def test_a_bed_is_asked_about_its_wall_and_has_no_front():
    _, asked = seen(a_room(thing("bed", "W", 0.8, 2.0, 1.2, 0.5)))
    assert of(asked, rc.STRAIGHT, "bed") and not of(asked, rc.FRONT, "bed")


def test_the_camera_changes_the_side_in_the_picture_and_never_the_wall_of_a_thing():
    """Seen from the other end of the room the same plan is mirrored in the picture: what is asked follows the camera, and
    the plan stays as it is."""
    given = reply()
    given["rooms"][0]["things"] = [thing("rack", "W", 0.5, 1.0, 0.4, 1.9), thing("shelf", "E", 0.5, 1.0, 0.4, 1.9)]
    given["openings"] = [door("front", HOME, HALL, "S", 0.5)]  # the camera stands in the middle
    record, _ = world(plan_of(given))
    before = json.dumps(record, sort_keys=True, ensure_ascii=False)
    sides = {}
    for view in ("in", "back"):
        _, asked = seen(record, view=view)
        sides[view] = {n: next(w for w in ("left", "right") if f"the {w} wall" in of(asked, rc.STRAIGHT, n)[0]["question"]) for n in ("rack", "shelf")}
    assert sides["in"] == {"rack": "left", "shelf": "right"} and sides["back"] == {"rack": "right", "shelf": "left"}
    assert json.dumps(record, sort_keys=True, ensure_ascii=False) == before


def test_a_door_or_a_thing_the_place_does_not_have_is_asked_about():
    _, asked = seen(a_room(thing("bed", "W", 0.8, 2.0, 1.2, 0.5), thing("window", "N", 0.5, 1.2, 0.1, 1.2, 0.9, category="window")))
    (doors,) = of(asked, rc.MORE_DOORS)
    assert doors["expect"] == "no" and "other than the window" in doors["question"] and "front" not in doors["question"]
    (things,) = of(asked, rc.MORE_THINGS)
    assert "the bed" in things["question"] and things["hard"] and things["thing"] is None
    _, back = seen(a_room(thing("bed", "W", 0.8, 2.0, 1.2, 0.5)), view="back")
    assert "other than the front door" in of(back, rc.MORE_DOORS)[0]["question"] and "is it closed" in of(back, rc.THERE, "front door")[0]["question"]
    _, bare = seen(a_room())
    assert of(bare, rc.MORE_DOORS)[0]["question"] == "Is there any door, window or archway in the picture?"


def test_what_stands_behind_the_camera_must_not_show():
    record = a_room(thing("desk", "N", 0.8, 1.2, 0.6, 0.75), thing("cabinet", "S", 0.85, 0.9, 0.4, 1.1))
    _, asked = seen(record)
    (things,) = of(asked, rc.MORE_THINGS)
    assert "The cabinet: behind the camera or out of its view, so drawn here it counts" in things["question"]
    assert not of(asked, rc.THERE, "cabinet") and of(asked, rc.THERE, "desk")


def test_outdoors_nobody_is_asked_about_walls_to_stand_against_nor_doors():
    record = a_room(thing("bench", "W", 0.8, 1.6, 0.6, 0.8), kind="outdoor")
    _, asked = seen(record)
    assert not of(asked, rc.STRAIGHT) and not of(asked, rc.MORE_DOORS) and not of(asked, rc.FRONT)
    assert "building, wall, fence, door or piece of furniture" in of(asked, rc.MORE_THINGS)[0]["question"]


def test_a_handle_is_asked_about_only_where_a_person_set_the_side():
    """A side the plan guessed follows the pictures (``as_pictured``); the one a person set is theirs."""
    for basis, count in (("guess", 0), ("user", 1)):
        given = plan_of()
        given["openings"][0]["basis"] = basis
        record = {**world(given)[0], "plan": given}  # as it is stored
        plan, asked = seen(record, view="back")
        handles = of(asked, rc.HANDLE)
        assert len(handles) == count
        if handles:
            stage = plan["stage"]
            side = posed.handle_words(stage, stage["openings"][0], plan["camera"])
            assert f"on its {side} side" in handles[0]["question"]


def test_a_thing_hidden_behind_another_is_not_asked_about():
    near = thing("wardrobe", "middle", 0.5, 3.4, 0.6, 2.2)
    record = a_room(near, thing("box", "N", 0.5, 0.5, 0.4, 0.5))
    _, asked = seen(record)
    assert of(asked, rc.THERE, "wardrobe") and not of(asked, rc.THERE, "box")


def test_korean_and_english_places_are_asked_the_same():
    """The questions are read from where things are, never from the words they are named in."""
    given = reply()
    _, plain = seen(world(plan_of(given))[0])
    for entry in [*given["rooms"], *given["openings"], *(t for r in given["rooms"] for t in r["things"])]:
        entry["label"]["ko"] = "한국어 " + entry["label"]["en"]
    _, named = seen(world(plan_of(given))[0])
    assert [(q["kind"], q["question"]) for q in named] == [(q["kind"], q["question"]) for q in plain]
    assert of(named, rc.THERE, "bed")[0]["thing"] == {"ko": "한국어 bed", "en": "bed"}
    for entry in [t for r in given["rooms"] for t in r["things"]]:
        entry["label"]["en"] = ""
    _, korean = seen(world(plan_of(given))[0])
    assert [q["kind"] for q in korean] == [q["kind"] for q in plain] and any("한국어 bed" in q["question"] for q in korean)


def _some_place(rng):
    names = iter(f"{a} {b}" for a in ("red", "old", "low", "tall") for b in ("shelf", "chest", "bench", "table", "cabinet", "lamp"))
    def things(count):
        return [thing(next(names), rng.choice("NESW"), rng.uniform(0.1, 0.9), rng.uniform(0.3, 2.0), rng.uniform(0.2, 1.0), rng.uniform(0.3, 2.2),
                      category=rng.choice(("furniture", "structural", "small", "fixture", "light"))) for _ in range(count)]
    given = reply()
    given["rooms"] = [room(HOME, "home", rng.uniform(2.5, 8), rng.uniform(2.5, 8), things(rng.randint(0, 6)), kind=rng.choice(("indoor", "indoor", "outdoor"))),
                      room(HALL, "corridor", rng.uniform(2, 10), rng.uniform(1.2, 3), things(rng.randint(0, 3)))]
    given["openings"] = [door("front", HOME, HALL, rng.choice("NESW"), rng.uniform(0.2, 0.8), rng.choice(("left", "right")))]
    return world(plan_of(given))[0]


def test_every_question_agrees_with_the_plan_in_any_place():
    """240 views of made-up places: no question says anything the projection of the plan does not, each is asked once, and the
    list of what may show holds everything that is asked for."""
    rng, views = random.Random(20261220), 0
    while views < 240:
        record = _some_place(rng)
        if wm.validate(record):
            continue
        for entry in pp.picture_order(record):
            plan, asked = seen(record, entry["room"], entry["view"])
            views += 1
            items = {it["label"]: it for it in plan["view"]["items"]}
            allowed = of(asked, rc.MORE_THINGS)[0]["question"].split(" One of these drawn")[0]
            assert len({q["id"] for q in asked}) == len(asked) == len({q["question"] for q in asked}) <= 40
            for q in asked:
                if not q["thing"]:
                    continue
                it, name = items[q["thing"]["en"]], q["thing"]["en"]
                box = it["box"]
                assert name in allowed or q["kind"] == rc.HANDLE
                if q["kind"] == rc.THERE:
                    middle = (max(box["u0"], 0) + min(box["u1"], 1)) / 2
                    assert ("left half" in q["question"]) <= (middle < 0.5) and ("right half" in q["question"]) <= (middle > 0.5)
                if q["kind"] == rc.STRAIGHT and "wall at the back" not in q["question"] and "its wall" not in q["question"]:
                    obj = next(o for o in plan["stage"]["objects"] if o["objectId"] == it["id"])
                    poly = next(r for r in plan["stage"]["rooms"] if r["roomId"] == entry["room"])["polygon"]
                    rx, ry = wm._right(plan["camera"]["yaw"])
                    along = [p[0] * rx + p[1] * ry for p in poly]
                    mine = (obj["box"][0] + obj["box"][2]) / 2 * rx + (obj["box"][1] + obj["box"][3]) / 2 * ry
                    assert ("left wall" in q["question"]) == (mine - min(along) < max(along) - mine)


# --- what the answers mean ------------------------------------------------------------------------------------------------


def answers(asked, **changed):
    return {"drawn": [], "answers": [{"id": q["id"], "seen": "as drawn", "answer": changed.get(q["id"], q["expect"])} for q in asked]}


def test_what_differs_is_kept_and_only_what_matters_asks_for_another_picture():
    _, asked = seen(a_room(thing("wardrobe", "W", 0.5, 1.0, 0.6, 2.0)))
    assert rc.reply_errors(answers(asked), asked) == [] and rc.judged(asked, answers(asked))["status"] == rc.OK
    front, look = of(asked, rc.FRONT)[0], of(asked, rc.LOOK)[0]
    check = rc.judged(asked, answers(asked, **{front["id"]: "no", look["id"]: "no"}))
    assert check["status"] == rc.DIFFERS and [f["kind"] for f in check["findings"]] == [rc.FRONT, rc.LOOK]
    assert [f["kind"] for f in rc.wrong(check)] == [rc.FRONT] and front["correction"] in rc.again(check) and look["correction"] not in rc.again(check)
    # nobody could tell: the person is told to look, nothing is drawn again; of a small matter nothing is said
    check = rc.judged(asked, answers(asked, **{front["id"]: "unsure", look["id"]: "unsure"}))
    assert [(f["kind"], f["unsure"]) for f in check["findings"]] == [(rc.FRONT, True)] and not rc.wrong(check) and rc.again(check) == ""
    assert rc.for_page(check) == {"status": "differs", "findings": [{"kind": "front", "thing": {"ko": "wardrobe", "en": "wardrobe"}, "unsure": True}]}


def test_an_answer_left_out_or_given_twice_is_no_answer():
    _, asked = seen(a_room(thing("bed", "W", 0.8, 2.0, 1.2, 0.5)))
    whole = answers(asked)
    assert rc.reply_errors({**whole, "answers": whole["answers"][1:]}, asked)
    assert rc.reply_errors({**whole, "answers": [*whole["answers"], whole["answers"][0]]}, asked)
    assert rc.reply_errors({"answers": whole["answers"]}, asked) and rc.reply_errors("ok", asked)


def finding(hard=True, fix="Turn it."):
    return {"kind": rc.FRONT, "thing": {"ko": "옷장", "en": "wardrobe"}, "hard": hard, "seen": "doors", "fix": fix}


def check(*findings):
    return {"version": rc.VERSION, "status": rc.DIFFERS if findings else rc.OK, "asked": 5, "findings": list(findings), "costUsd": 0.05}


def test_which_of_two_pictures_is_kept():
    best_first = [(check(), 0.7), (check(finding(False)), 0.9), (check(finding()), 0.8), (check(finding(), finding()), 0.95),
                  (rc.not_looked("down"), 0.99), (rc.missed(), 0.5), (rc.missed(), 0.4)]
    ranks = [rc.rank(*pair) for pair in best_first]
    assert ranks == sorted(ranks, reverse=True) and len(set(ranks)) == len(ranks)


# --- in the picture's task ------------------------------------------------------------------------------------------------


@pytest.fixture
def looked(at, monkeypatch):
    """The project with the check on and its one call faked: ``given`` says what each look finds, in order."""
    monkeypatch.setattr(get_settings(), "rc3_room_check_enabled", True)
    at.looks, at.given = [], []

    async def look(project_id, uid, record, view_plan, image, *, name):
        at.looks.append((name, uid, image))
        return copy.deepcopy(at.given.pop(0) if at.given else check())

    monkeypatch.setattr(service, "look", look)
    plans.start()
    plans.work(at)
    return at


def pictures(project, key=HOME):
    return {p["view"]: p for p in plans.stored(project)["pictures"] if p["room"] == key}


def test_off_nothing_is_asked_and_nothing_is_written(at, monkeypatch):
    async def never(*args, **kwargs):
        raise AssertionError("no look may be paid for")

    monkeypatch.setattr(service, "look", never)
    assert get_settings().rc3_room_check_enabled is False
    plans.start()
    plans.work(at)
    assert plans.draw()["count"] == 4 and plans.work(at)["status"] == "done" and len(at.drawn) == 4
    assert all("check" not in p for p in plans.stored(at)["pictures"])
    page = plans.shown()
    assert "looksAtPictures" not in page and all("check" not in p for r in page["groups"][0]["places"] for p in r["pictures"])
    assert "GOT THIS WRONG" not in "".join(d.prompt for d in at.drawn)


def test_a_picture_that_is_right_is_drawn_once_and_says_so(looked):
    plans.draw()
    assert plans.work(looked)["status"] == "done" and len(looked.drawn) == len(looked.looks) == 4
    assert all(p["check"]["status"] == rc.OK and p["costUsd"] == pytest.approx(0.12) for p in plans.stored(looked)["pictures"])
    page = plans.shown()
    assert page["looksAtPictures"] is True
    assert all(p["check"] == {"status": "ok", "findings": []} for r in page["groups"][0]["places"] for p in r["pictures"])


def test_a_wrong_one_is_drawn_once_more_told_what_was_wrong_and_the_better_is_kept(looked):
    looked.given = [check(finding(fix="Turn the wardrobe so that its front faces the right.")), check()]
    plans.draw()
    plans.work(looked)
    assert len(looked.drawn) == 5 and len(looked.looks) == 5
    first, second = looked.drawn[0], looked.drawn[1]
    assert second.prompt.startswith(first.prompt) and second.prompt.endswith("- Turn the wardrobe so that its front faces the right.")
    assert "GOT THIS WRONG" not in first.prompt + looked.drawn[2].prompt  # the next picture starts from its own words
    kept = pictures(looked)["in"]
    assert (kept["imageRef"], kept["check"]["status"], kept["costUsd"]) == ("https://pictures/2.png", rc.OK, 0.24)
    assert looked.drawn[2].images[1] == looked.looks[1][2]  # and takes its look from the one kept


def test_never_more_than_twice_and_the_first_stays_when_the_second_is_no_better(looked):
    looked.given = [check(finding()), check(finding(), finding())]
    plans.draw()
    plans.work(looked)
    assert len(looked.drawn) == 5
    kept = pictures(looked)["in"]
    assert kept["imageRef"] == "https://pictures/1.png" and kept["check"]["status"] == rc.DIFFERS
    # the person may still approve it, and sees what differs
    assert plans.shown()["groups"][0]["places"][0]["pictures"][0]["check"]["findings"] == [
        {"kind": "front", "thing": {"ko": "옷장", "en": "wardrobe"}, "unsure": False}]
    assert plans.approve()["places"][0]["approval"] == "approved"


@pytest.mark.parametrize("given", [check(finding(hard=False)), rc.not_looked("the model is down")])
def test_a_small_difference_or_a_look_that_failed_draws_nothing_again(looked, given):
    looked.given = [given]
    plans.draw()
    assert plans.work(looked)["status"] == "done" and len(looked.drawn) == 4
    assert pictures(looked)["in"]["check"] == given


def test_a_second_one_nobody_could_look_at_does_not_take_the_place_of_the_first(looked):
    looked.given = [check(finding()), rc.not_looked("the model is down")]
    plans.draw()
    plans.work(looked)
    assert pictures(looked)["in"]["imageRef"] == "https://pictures/1.png"


def test_a_picture_from_another_camera_is_not_looked_at(looked):
    looked.picture = lambda guide: plans.blank()
    plans.draw()
    plans.work(looked)
    assert len(looked.drawn) == 8 and looked.looks == []
    assert all(p["check"]["status"] == rc.MISSED and p["lookOnly"] for p in plans.stored(looked)["pictures"])


def test_a_changed_list_keeps_what_was_found_with_the_picture_it_was_found_in(looked):
    looked.given = [check(finding(hard=False))]
    plans.draw()
    plans.work(looked)
    plans.patch(op="edit", target="bed", values={"look": "a wide iron bed"})
    shown = plans.shown()["groups"][0]["places"][0]["pictures"][0]
    assert shown["outOfDate"] and shown["check"]["status"] == rc.DIFFERS


def test_the_price_said_and_checked_includes_the_look(looked, monkeypatch):
    with_it = picture_price.place_picture_usd()
    assert plans.shown()["pictureUsd"] == with_it
    monkeypatch.setattr(get_settings(), "rc3_room_check_enabled", False)
    assert with_it == pytest.approx(picture_price.place_picture_usd() + credit_limit.ROOM_CHECK_USD)
    for openai in ("openai", "gemini"):
        plain = credit_limit.estimate_usd("rc3_image_draw", {"count": 3, "provider": openai})
        assert credit_limit.estimate_usd("rc3_image_draw", {"count": 3, "provider": openai, "room_check": True}) == pytest.approx(
            plain + 3 * credit_limit.ROOM_CHECK_USD)


# --- the call ---------------------------------------------------------------------------------------------------------------


def one_look(monkeypatch, replying):
    from app.workers.handlers import rc3_calls

    sent = []

    async def call_stage(recorder, **asked):
        sent.append(asked)
        await recorder.update({"calls": [{"usage": {"inputTokens": 4000, "outputTokens": 1000, "thinkingTokens": 1000}}]})
        return replying(asked)

    monkeypatch.setattr(rc3_calls, "call_stage", call_stage)
    record = a_room(thing("wardrobe", "W", 0.5, 1.0, 0.6, 2.0))
    plan, asked = seen(record)
    return run(service.look("p1", "u1", record, plan, b"\x89PNG\r\n\x1a\nx", name="home_in_1")), sent, asked


def test_the_call_goes_to_neon_with_the_picture_and_never_says_what_is_expected(monkeypatch):
    found, (sent,), asked = one_look(monkeypatch, lambda a: answers(a["validator"].keywords["asked"]))
    assert (sent["model"], sent["stage"], sent["task"], sent["media"][0][1]) == ("gemini-4-neon", rc.STAGE, "visual_qa_critical", "image/png")
    assert [q["id"] for q in sent["payload"]["questions"]] == [q["id"] for q in asked]
    assert all(set(q) == {"id", "question"} for q in sent["payload"]["questions"]) and "correction" not in json.dumps(sent["payload"])
    assert found["status"] == rc.OK and found["costUsd"] == pytest.approx(4000 * 3e-6 + 2000 * 15e-6)


def test_a_look_that_fails_says_so_and_raises_nothing(monkeypatch):
    def down(_):
        raise RuntimeError("the model is down")

    found, *_ = one_look(monkeypatch, down)
    assert found["status"] == rc.UNCHECKED and "down" in found["error"] and found["costUsd"] > 0
