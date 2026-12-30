"""Paid clip test 6D-2, 2026-12-30: four of five last pictures with an opened door were drawn wrong while the people were drawn too, one that was
right but for a handle was thrown away, and an umbrella in a hand was gone from the last picture. Invented words only. Offline, $0."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.core import rc3_video
from app.core import rc4_end_picture as ep
from app.workers.handlers import rc4_end_picture as draw
from tests.test_rc4_clip_story import EN, _does, _place, doc, shot
from tests.test_rc4_end_picture_doors import NOBODY, _doors


def studio_png(n):
    into = io.BytesIO()
    Image.new("RGB", (1376, 768), (n, 60, 90)).save(into, "PNG")
    return into.getvalue()


def bad(kind, say="put it right", **more):
    return {"findings": [{"id": "q1", "kind": kind, "correction": say, **more}], "answers": [], "costUsd": 0.01}


@pytest.fixture
def studio(monkeypatch):
    """Every drawn picture has its own bytes, so that which one is changed next can be told."""
    state = SimpleNamespace(requests=[], checks=[], booked=[], verdicts=[], fails=[], stored={"u": studio_png(0), "r": studio_png(1)})

    class Provider:
        async def generate_image(self, request, key):
            state.requests.append(request)
            if state.fails.pop(0) if state.fails else False:
                raise RuntimeError("refused")
            return studio_png(10 + len(state.requests))

    async def check(**kw):
        state.checks.append(kw)
        return state.verdicts.pop(0) if state.verdicts else {"findings": [], "answers": [], "costUsd": 0.01}

    async def download(url):
        return state.stored[url]

    async def upload(data, key, mime):
        state.stored[f"https://cdn/{key}"] = data
        return f"https://cdn/{key}"

    async def book(*args, **kw):
        state.booked.append(args[2])

    monkeypatch.setattr(draw, "draw_provider", lambda *a, **k: Provider())
    monkeypatch.setattr(draw, "download_image", download)
    monkeypatch.setattr(draw, "upload_image", upload)
    monkeypatch.setattr(draw, "book_rc3_cost", book)
    async def failures(*args, **kw):
        return None

    monkeypatch.setattr(draw, "book_rc3_image_failures", failures)
    monkeypatch.setattr(draw, "image_call", lambda: {"costUsd": 0.05})
    monkeypatch.setattr(draw, "image_ledger", lambda *a, **k: None)
    monkeypatch.setattr(draw, "repair_image_to_aspect_ratio", lambda image, aspect: (image, False))
    monkeypatch.setattr(draw.rc3_visual_qa_check, "run_check", check)
    return state


async def make(before=None, door=True, careful=True, words="draw it", **more):
    first = {"text": lambda wrong: f"open it {wrong or ''}", "questions": [{"id": "door"}]}
    return await draw.make(
        SimpleNamespace(id="J", rc3_shot_id="SH1"), project_id="P", run_id="R", prefix="x", aspect="16:9", first_url="u", first_key="k",
        sheets=[{"name": "Doyun", "imageRef": "r"}], text=lambda wrong: f"{words} {wrong or ''}", questions=[{"id": "q1"}], before=before,
        door_first=first if door else None, **more,
        mend_words=(lambda wrong, must: ep.mend_prompt(wrong, ["the door hangs on its left post"] if door else [], must)) if careful else None)


@pytest.mark.asyncio
async def test_the_door_is_opened_alone_and_the_people_are_drawn_into_that_picture(studio):
    record = await make()
    door, people = studio.requests
    assert door.edit_image == studio_png(0) and not door.reference_images and door.prompt.startswith("open it")
    assert people.edit_image == studio_png(11) and len(people.reference_images) == 1 and people.prompt.startswith("draw it")
    assert [c["items"][0]["id"] for c in studio.checks] == ["door", "q1"]
    assert all(c["sheets"][0][1] == studio_png(0) for c in studio.checks)  # both are held against the clip's own first picture
    assert record["wrong"] == [] and record["spentUsd"] == 0.1 and record["opened"]["imageKey"] == "x.door1.png" and record["imageKey"] == "x.end1.png"
    assert (await make(record))["reused"] and len(studio.requests) == 2


@pytest.mark.asyncio
async def test_a_door_that_stays_wrong_costs_no_other_picture(studio):
    studio.verdicts = [bad("end_place"), bad("end_place", "not here")]
    record = await make()
    assert record["wrong"] == ["not here"] and len(studio.requests) == 2 and "put it right" in studio.requests[1].prompt
    assert not ep.usable(record, record["madeFrom"]) and record["spentUsd"] == 0.1
    assert [t["wrong"] for t in record["opened"]["tries"]] == [["put it right"], ["not here"]]


@pytest.mark.asyncio
async def test_a_door_opened_right_is_not_paid_for_again_when_only_the_rest_was_wrong(studio):
    studio.verdicts = [{"findings": []}, bad("end_ending"), bad("end_ending")]
    record = await make()
    assert record["wrong"] and len(studio.requests) == 3
    again = await make(record)
    assert again["wrong"] == [] and len(studio.requests) == 4 and again["opened"]["reused"]
    assert studio.requests[3].edit_image == studio_png(11) and again["spentUsd"] == 0.2


@pytest.mark.asyncio
async def test_a_nearly_right_picture_is_put_right_in_itself_once(studio):
    studio.verdicts = [bad("end_handle", "the handle is at the free edge")]
    record = await make()
    mend = studio.requests[1]
    assert mend.edit_image == studio_png(11) and mend.reference_images == [studio_png(0)] and mend.reference_labels == [ep.BEFORE]
    assert "the handle is at the free edge" in mend.prompt and "ONLY that" in mend.prompt and "left post" in mend.prompt
    assert record["wrong"] == [] and record["opened"]["tries"][1]["mended"] and len(studio.requests) == 3
    # a mend that does not help is not mended again: one more is drawn from the picture before, and then no more
    studio.requests.clear()
    studio.verdicts = [bad("end_held"), bad("end_held"), bad("end_held")]
    record = await make(door=False)
    assert [r.edit_image == studio_png(0) for r in studio.requests] == [True, False, True] and record["wrong"]
    assert [t.get("mended", False) for t in record["tries"]] == [False, True, False]


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["the last picture's door", "its own check did not run"])
async def test_an_opened_door_its_check_may_have_missed_is_not_drawn_into_for_ever(studio, why):
    """Review of 2026-12-30: a door passed by mistake was used again on every later try, and the clip stayed held whatever was paid."""
    if why.startswith("its"):
        studio.verdicts = [{"error": "503"}, bad("end_ending"), bad("end_ending")]
    else:
        studio.verdicts = [{"findings": []}, bad("end_hinge"), bad("end_hinge"), bad("end_hinge")]
    record = await make()
    assert record["wrong"] and record["opened"]["wrong"] == []
    studio.requests.clear()
    again = await make(record)
    assert studio.requests[0].prompt.startswith("open it") and not again["opened"].get("reused") and again["wrong"] == []


@pytest.mark.asyncio
async def test_a_door_two_tries_were_wrong_about_is_opened_anew_whatever_the_last_one_was_wrong_in(studio):
    studio.verdicts = [{"findings": []}, bad("end_hinge"), bad("end_hinge"), bad("end_ending")]
    record = await make()
    assert record["wrongKinds"] == ["end_ending", "end_hinge"] and ep.door_again(record)
    assert ep.blamed([["end_hinge"], ["end_ending"]]) == ["end_ending"] and ep.blamed([]) == []  # once: it was put right


@pytest.mark.asyncio
async def test_an_opened_door_whose_file_is_gone_is_opened_anew(studio):
    studio.verdicts = [{"findings": []}, bad("end_ending"), bad("end_ending")]
    record = await make()
    del studio.stored[record["opened"]["imageUrl"]]
    studio.requests.clear()
    again = await make(record)
    assert again["wrong"] == [] and again["opened"]["reused"] is False and studio.requests[0].prompt.startswith("open it")


@pytest.mark.asyncio
async def test_a_door_paid_at_an_unknown_price_is_kept_too(studio, monkeypatch):
    monkeypatch.setattr(draw, "image_call", lambda: {"costUsd": None})
    studio.fails = [False, True]
    with pytest.raises(draw.UnfinishedError) as failed:
        await make()
    assert failed.value.record["opened"]["imageKey"] == "x.door1.png"


@pytest.mark.asyncio
async def test_what_was_paid_before_a_failure_is_kept_for_the_next_try(studio):
    studio.fails = [False, True]
    with pytest.raises(draw.UnfinishedError, match="refused") as failed:
        await make()
    record = failed.value.record
    assert record["spentUsd"] == 0.05 and record["opened"]["imageKey"] == "x.door1.png" and record["imageUrl"] is None and record["wrong"] == []
    assert not ep.usable(record, record["madeFrom"]) and rc3_video.spent_usd([{"endPicture": record}]) == 0.05
    studio.requests.clear()
    again = await make(record)
    assert len(studio.requests) == 1 and again["opened"]["reused"] and again["spentUsd"] == 0.1
    # a door that is to be opened anew stays so when the try after it fails, and nothing paid is an error as before
    faulted = {**record, "wrongKinds": ["end_hinge"]}
    studio.fails = [True]
    with pytest.raises(RuntimeError) as failed:
        await make(faulted)
    assert not isinstance(failed.value, draw.UnfinishedError)
    studio.fails = [False, True]
    with pytest.raises(RuntimeError) as failed:
        await make(careful=False, door=False, before=None, words="other")  # the first one is right: no second
        await make(careful=False, door=False, before=None, words="more")
    assert not isinstance(failed.value, draw.UnfinishedError)


@pytest.mark.asyncio
async def test_a_picture_cut_closer_is_put_right_before_the_cut(studio, monkeypatch):
    cuts = []

    async def closer(job, image, words, **kw):
        cuts.append(image)
        return studio_png(100 + len(cuts)), {"cut": [0, 0, 1, 1]}

    monkeypatch.setattr(draw, "closer", closer)
    studio.verdicts = [bad("end_handle")]
    record = await make(door=False, moves_closer="slow push-in")
    assert [r.edit_image for r in studio.requests] == [studio_png(0), studio_png(11)] and cuts == [studio_png(11), studio_png(12)]
    assert studio.requests[1].reference_images == [studio_png(0)] and record["wrong"] == [] and studio.checks[1]["target"][0] == studio_png(102)


@pytest.mark.asyncio
async def test_the_attempt_more_is_only_for_a_spot_put_right(studio, monkeypatch):
    monkeypatch.setattr(draw.get_settings(), "rc4_close_look_enabled", True)

    async def look(*a, **kw):
        return {"problems": [{"what": "hand", "fix": "five fingers", "seen": "six"}]}

    monkeypatch.setattr(draw.close_look, "look", look)
    await make(door=False)
    most = len(studio.requests)
    studio.requests.clear()
    await make(door=False, careful=False)
    assert most == len(studio.requests) == ep.DRAWS + draw.rc4_close_look.MENDS


@pytest.mark.asyncio
async def test_another_clip_is_drawn_as_before(studio):
    """Without the approved positions: two draws from the first picture, whatever was wrong."""
    studio.verdicts = [bad("end_handle"), bad("end_handle")]
    record = await make(door=False, careful=False)
    assert [r.edit_image for r in studio.requests] == [studio_png(0)] * 2 and "opened" not in record and "wrongKinds" not in record and "mended" not in record["tries"][1]


def test_only_a_spot_or_two_is_nearly_right():
    f = lambda *kinds: [{"kind": k} for k in kinds]  # noqa: E731
    assert ep.nearly_right(f("end_handle")) and ep.nearly_right(f("end_doorway", "end_held"))
    assert not ep.nearly_right([]) and not ep.nearly_right(f("end_place", "end_handle")) and not ep.nearly_right(f("end_ending"))
    assert not ep.nearly_right(f("end_object"))  # its own picture would be missing
    assert not ep.nearly_right(f("end_handle", "end_held", "end_hinge"))


def test_the_picture_with_its_door_open_has_nobody_new_in_it():
    d, places = _doors(_does("open"), record=_place())
    told = ep.open_prompt(d, "SH1", places, ["the leaf hangs on the left post"])
    assert "Change ONE thing" in told and "Nobody is added who is not in the picture already" in told and "ONLY to know what lies behind" in told and "LAST TRY WAS WRONG" in told
    asked = ep.open_questions(places)
    assert [q["kind"] for q in asked] == ["end_place", "end_added", "end_opened", "end_doorway", "end_leaves", "end_hinge", "end_handle"]
    assert [q["id"] for q in asked] == [f"q{i}" for i in range(1, 8)]
    last = ep.prompt(d, "SH1", names={}, said={}, found=NOBODY, beyond={}, doors=[], look=None, places=places)
    assert "opened already. Draw the LAST" in last and "already stands open in the picture to edit" in last and "by now. Its leaf hangs" not in last


@pytest.mark.parametrize("door,event", [("open", "close"), ("ajar", "open"), ("closed", None)])
def test_no_door_is_opened_first_that_the_shot_does_not_open(door, event):
    _, places = _doors({**_does(event), "to": "closed"} if event == "close" else _does(event) if event else None, door=door, record=_place())
    assert ep.opened(places) == []


def _holding(end=()):
    """Mina holds an umbrella when the shot starts. ``end``: what is done with it."""
    d = doc(shot(entry="She waits.", exit_state="She sits on the crate."), shots=("SH1",))
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    who = scene["entry"]["characters"][0]
    who.update(present=True, holding=["PR_1"])
    scene["entry"]["props"] = [{"prop_id": "PR_1", "description": "black umbrella", "holder": who["entity_id"], "zone": None, "condition": ""}]
    scene["shots"][0]["in_frame"] = [{"entity_id": who["entity_id"], "screen": "left", "depth": "mid"}]
    scene["shots"][0]["events"] = [{**_does("open"), "event_id": "EV_9", "actor": who["entity_id"], "verb": v, "target": "PR_1"} for v in end]
    return d, who["entity_id"]


def test_what_is_in_a_hand_of_the_first_picture_is_told_and_asked_for():
    d, who = _holding()
    things = ep.held(d, "SH1", {who: "Mina"})
    assert things == [{"id": who, "name": "Mina", "what": "black umbrella"}]
    told = ep.prompt(d, "SH1", names={}, said={}, found=NOBODY, beyond={}, doors=[], look=None, holds=things)
    assert "does not vanish" in told and "black umbrella (Mina)" in told and "What it does not show is not added" in told
    (q,) = (q for q in ep.questions(d, "SH1", NOBODY, {}, [], holds=things) if q["kind"] == "end_held")
    # staging is not always right about hands: what the first picture does not show is no fault, nor what the approved words put away
    assert q["expect"] == "no" and "black umbrella, with Mina" in q["question"] and "does not show it" in q["question"] and "She sits on the crate." in q["question"]


def test_what_is_put_down_or_belongs_to_one_who_comes_later_is_not_asked_for():
    assert ep.held(_holding(("put_down",))[0], "SH1", EN) == []
    d, who = _holding()
    assert ep.held(d, "SH1", {who: "Mina"}, {who}) == [] and ep.held(d, "SH1", {}) == [] and ep.held(None, "SH1", EN) == []


def test_where_staging_names_nothing_it_is_asked_in_one_question_and_elsewhere_not_at_all():
    d, _ = _doors()
    kw = {"names": {}, "said": {}, "found": NOBODY, "beyond": {}, "doors": [], "look": None}
    (q,) = (q for q in ep.questions(d, "SH1", NOBODY, {}, [], holds=[]) if q["kind"] == "end_held")
    assert "what each person holds or carries" in q["question"] and "does not vanish" in ep.prompt(d, "SH1", **kw, holds=[])
    assert "does not vanish" not in ep.prompt(d, "SH1", **kw) and "end_held" not in [q["kind"] for q in ep.questions(d, "SH1", NOBODY, {}, [])]


def test_somebody_already_at_the_door_stays_there():
    """Stored case: one who comes nearer behind a closed glass door was to be kept, and the space behind the door to be empty."""
    d, places = _doors(_does("open"), record=_place())
    told, asked = ep.open_prompt(d, "SH1", places), {q["kind"]: q for q in ep.open_questions(places)}
    assert "Whoever the picture shows at a door, in its doorway or behind it stays there" in told and "nobody stands" not in told
    assert "empty of people" not in asked["end_added"]["correction"] and "the open leaf covers" in asked["end_place"]["question"]


def test_the_light_through_an_opened_door_is_no_other_light():
    d, places = _doors(_does("open"), record=_place())
    say = lambda p: next(q["question"] for q in ep.questions(d, "SH1", NOBODY, {}, [], places=p) if q["kind"] == "end_place")  # noqa: E731
    assert "the light that falls through, may differ" in say(places) and "may differ" not in say([]) and "may differ" not in say(None)
    last = ep.prompt(d, "SH1", names={}, said={}, found=NOBODY, beyond={}, doors=[], look=None, places=places)
    assert "the light that falls through it stay too" in last


def test_two_doors_of_one_name_are_told_apart_when_only_one_is_opened():
    _, places = _doors(_does("open"), record=_place())
    asked = ep.open_questions([{**places[0], "where": "left"}, {**places[0], "where": "right", "moved": False}])
    assert all("(left in the picture)" in q["question"] for q in asked[2:]) and len(asked) == 7


def test_who_has_left_took_it_along():
    d, who = _holding()
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    scene["shots"][0]["events"] = [{**_does("open"), "event_id": "EV_9", "actor": who, "verb": "exit", "target": None, "to": None}]
    assert ep.held(d, "SH1", {who: "Mina"}) == []
    (q,) = (q for q in ep.questions(d, "SH1", NOBODY, {}, [], holds=[]) if q["kind"] == "end_held")
    assert "is not in the checked picture any more" in q["question"] and "while they are in the picture" in ep.HOLDS


@pytest.mark.parametrize("text,name", [
    ("Mr. Kim's walking stick", "Mr. Kim's walking stick"), ("St. Christopher medal on a chain. Worn thin.", "St. Christopher medal on a chain"),
    ("No. 7 locker key", "No. 7 locker key"), ("Cord approx. 5 m long", "Cord approx. 5 m long"), ("나린의 휴대폰 한 대. 다른 소품 없음", "나린의 휴대폰 한 대"),
    ("A photo of Jia. No other props.", "A photo of Jia"), ("Narin's phone. no other props", "Narin's phone"),
    ("Narin's phone; colour unspecified", "Narin's phone"), ("A capped pen.", "A capped pen"), ("1.5 litre bottle", "1.5 litre bottle"), ("", "")])
def test_the_name_of_a_thing_is_not_cut_at_a_short_form(text, name):
    assert ep._first_sentence(text) == name


# Paid picture test 6E-1, 2026-12-30: a glass door the first picture had drawn with two leaves lost one of them when it was opened.
@pytest.mark.parametrize("look", ["glass door", "double doors", "쌍여닫이 나무문"])
def test_the_other_leaf_of_a_door_is_told_to_stay_and_asked_for(look):
    d, places = _doors(_does("open"), record=_place(look=look))
    told, asked = ep.open_prompt(d, "SH1", places), {q["kind"]: q for q in ep.open_questions(places)}
    assert "If the first picture shows two leaves on hinges" in told and "both are still there" in told and "It has two leaves" not in told and "or each of its leaves" in ep._stands_already(places)[0]
    q = asked["end_leaves"]
    assert q["expect"] == "no" and "no if there is only one leaf" in q["question"] and "not a fixed pane" in q["question"] and "every leaf the first picture shows" in q["correction"]
    assert ep.nearly_right([{"kind": "end_leaves"}]) and ep.door_again({"wrongKinds": ["end_leaves"]})
    last = [x["kind"] for x in ep.questions(d, "SH1", NOBODY, {}, [], places=places)]
    assert "end_leaves" in last


def test_a_door_named_as_a_pair_is_opened_first_and_hangs_on_no_one_post():
    d, places = _doors(_does("open"), record=_place(look="double doors"))
    assert places[0]["kind"] == "hinged" and places[0]["edge"] is None and ep.opened(places) == places
    assert "one of the two upright posts" in ep.stands(places[0], places)


def test_the_leaves_are_counted_also_when_the_door_was_shut_and_a_hidden_one_is_no_fault():
    d, places = _doors(_does("close"), door="open", record=_place())
    (q,) = (q for q in ep.questions(d, "SH1", NOBODY, {}, [], places=places) if q["kind"] == "end_leaves")
    assert "the wall or another leaf may hide it" in q["question"] and "slides or folds" in q["question"]


def test_a_door_that_is_only_ajar_is_not_told_open():
    d, places = _doors(_does("open"), record=_place())
    told = ep.open_prompt(d, "SH1", [{**places[0], "state": "ajar"}])
    assert "stands partly open now" in told and "stands open now" not in told


def test_a_plan_with_one_leaf_is_no_fault_of_a_picture_with_two():
    _, places = _doors(_does("open"), record=_place())
    hinge = next(q["question"] for q in ep.open_questions(places) if q["kind"] == "end_hinge")
    assert places[0]["edge"] and "shows two leaves in this doorway: no as long as each turns at the post of its own side" in hinge


# The same test: "stopped right before the open door" was drawn at the far side of the room, and the one question about the whole moment let it pass.
def _ending(words, names, said=None):
    return [x["name"] for x in ep.placed(doc(shot(entry="She waits.", exit_state=words), shots=("SH1",)), "SH1", names, said)]


@pytest.mark.parametrize("words,names,said,who", [
    ("Mina stands right before the open door while Doyun sits.", {"A": "Mina", "B": "Doyun", "C": "Sena"}, None, ["Mina", "Doyun"]),
    ("도윤이 열린 문 바로 앞에 서 있고, 미나는 앉아 있다.", {"A": "Mina", "B": "Doyun"}, {"A": "미나", "B": "도윤"}, ["도윤", "미나"]),
    ("만수가 궤짝에 걸터앉아 있고 윤서가 주저앉아 있다.", {"A": "Mansu", "B": "Yunseo"}, {"A": "박만수", "B": "윤서"}, ["만수", "윤서"]),
    ("만수가 앉아 있다.", {"A": "Mansu", "B": "Yunseo"}, {"A": "박만수", "B": "김만수"}, []),
    ("Gus stands by the shed.", {"A": "Gus Harrow", "B": "Winifred Harrow"}, None, ["Gus"]),
    ("Harrow stands by the shed.", {"A": "Gus Harrow", "B": "Winifred Harrow"}, None, []),  # whose place is meant is not said
    ("주인이 문 앞에 서고 손님은 안쪽에 앉는다.", {"A": "Owner", "B": "Guest"}, {"A": "가게 주인", "B": "가게 손님"}, ["주인", "손님"]),
    ("The taxi driver leans on the guard.", {"A": "Taxi Driver", "B": "Guard"}, None, ["Taxi Driver", "Guard"]),
    ("Mina가 문 앞에 서 있다.", {"A": "Mina"}, None, ["Mina"]), ("O’Brien waits at the gate.", {"A": "O'Brien"}, None, ["O'Brien"]),
    ("민준이 문 앞에 서 있다.", {"A": "M", "B": "Minjun"}, {"A": "민", "B": "민준"}, ["민준"]), ("진이 문 앞에 서 있다.", {"A": "Jin"}, {"A": "진"}, ["진"]),
    ("박만수가 문 앞에 서 있고 나린이 앉아 있다.", {"A": "Mansu", "B": "Narin"}, {"A": "박만수 경감", "B": "나린 (아역)"}, ["박만수", "나린"]),
    ("Jun stands by the door.", {"A": "Mother of Jun", "B": "Jun"}, None, ["Jun"]), ("Mina opens Jun's door.", {"A": "Jun's Mother", "B": "Mina"}, None, ["Mina"]),
    ("She stands in the hall with her back at the window.", {"A": "Man in Red", "B": "Man with a scar", "C": "Woman at the window"}, None, []),
    # a word that only begins as a name does, or is one of its own
    ("도윤이 유리문 앞에 서 있다.", {"A": "Yuri"}, {"A": "유리"}, []), ("그가 복도 끝으로 사라진다.", {"A": "Sara"}, {"A": "사라"}, []),
    ("한 손으로 문을 잡는다.", {"A": "Han"}, {"A": "한"}, []), ("그가 가게 문 앞에 선다.", {"A": "Owner"}, {"A": "가게 주인"}, []),
    ("보라색 문 앞이다.", {"A": "Bora"}, {"A": "김보라"}, []), ("Ann-Marie stands there.", {"A": "Ann"}, None, []), ("Will they open it?", {"A": "Guard"}, None, []),
    ("An answer comes from the hall.", {"A": "Ann"}, None, []), ("She sits on the crate.", {"A": "Mina"}, None, []),
    ("Mina stands by the door.", {"A": "Mina", "B": "Mina"}, None, []), ("", {"A": "Mina"}, None, [])])
def test_whose_place_is_asked_for_is_read_from_the_approved_ending(words, names, said, who):
    assert _ending(words, names, said) == who


def test_whoever_is_the_camera_has_no_place_in_the_picture(monkeypatch):
    monkeypatch.setattr(ep.rc4_clip_story, "eyes_of", lambda *a: [{"id": "A"}])
    assert _ending("Doyun's right hand rests on the gate while Mina waits.", {"A": "Doyun", "B": "Mina"}) == ["Mina"]


def test_each_place_is_asked_on_its_own_and_the_request_names_nobody():
    d = doc(shot(entry="She waits.", exit_state="Mina stands right before the open door while Doyun sits."), shots=("SH1",))
    kw = {"names": {}, "said": {}, "found": NOBODY, "beyond": {}, "doors": [], "look": None}
    whose = [{"name": "Mina", "wears": "a red coat"}, {"name": "Doyun", "wears": ""}]
    assert ep.PLACED in ep.prompt(d, "SH1", **kw, whose=whose) and "WHERE EACH" not in ep.prompt(d, "SH1", **kw) and "WHERE EACH" not in ep.prompt(d, "SH1", **kw, whose=[])
    asked = [q for q in ep.questions(d, "SH1", NOBODY, {}, [], whose=whose) if q["kind"] == "end_where"]
    assert len(asked) == 2 and "where Mina is by now" in asked[0]["question"] and "Mina is the one who wears: a red coat" in asked[0]["question"] and all(q["expect"] == "no" for q in asked)
    assert "Doyun" not in asked[0]["question"].split("”.")[1] and "who wears" not in asked[1]["question"]
    assert "no if either fits" in asked[0]["question"] and not ep.nearly_right([{"kind": "end_where"}])  # who stands wrong is drawn anew
    assert "end_where" not in [q["kind"] for q in ep.questions(d, "SH1", NOBODY, {}, [])]
