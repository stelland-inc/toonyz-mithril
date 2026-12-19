"""Step 6 story audit, part 4 (``rc4_first_viewer_enabled``): the first viewer of a finished cut. The paid calls are faked,
the cut's document is really written to an in-memory database ($0, no network); with ffmpeg installed the copy is made."""

import asyncio
import copy
import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_cut_jobs as route
from app.config import get_settings
from app.core import rc4_first_viewer as core
from app.core.credit_limit import estimate_usd
from app.models.job import JobType
from app.prompts import rc4_first_viewer as prompts
from app.services import firestore as fs
from app.services import rc4_first_viewer as service
from app.workers import tasks
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_cut_handler as cut_tests

USER = SimpleNamespace(uid="u1", email="", role="user")
IDS = ("p1", "r1", "d1", "s1", "pl1", "cut1")
PATH = "projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/pl1/cuts/cut1"
SCRIPT = {"scenes": [
    {"scene_id": "A", "purpose": "They meet", "beats": [{"beat_id": "B1", "text": "She opens the door."}, {"beat_id": "B2", "text": "He smiles."}]},
    {"scene_id": "B", "purpose": "He warns her", "beats": [{"beat_id": "B3", "text": "He says someone is coming."}]},
    {"scene_id": "C", "purpose": "Left out", "beats": [{"beat_id": "B4", "text": "Night falls."}]}]}
DIRECTION = {
    "direction": {"shots": [
        {"shot_id": "S1", "scene_id": "A", "primary_beat_ids": ["B1"]}, {"shot_id": "S2", "scene_id": "A", "primary_beat_ids": ["B1", "B2"]},
        {"shot_id": "S3", "scene_id": "B", "primary_beat_ids": ["B3"]}, {"shot_id": "S4", "scene_id": "C", "primary_beat_ids": ["B4"]}]},
    "reading": {"scenes": [{"scene_id": "A", "turn": "a stranger becomes somebody she knows"}],
                "must_land": [{"beat_id": "B3", "effect": "dread"}, {"beat_id": "B4", "effect": "not in this film"}],
                "viewer_question": "Who is coming?"}}
FILM = [{"shotId": "S1", "sec": 5.0}, {"shotId": "S2", "sec": 60.0}, {"shotId": "S3", "sec": 10.0}]
CUT = {"status": "completed", "videoKey": "k/cut1.mp4", "durationSec": 75.02, "timeline": FILM}
ACCOUNT = {"in_short": "A woman opens a door to a man.", "question_left": "Why did he come?",
           "happened": [{"from": "00:00", "to": "01:05", "what": "She opens the door.", "why": "", "felt": "curious"},
                        {"from": "01:05", "to": "01:16", "what": "He talks.", "why": "a warning", "felt": "uneasy"}],
           "people": [{"who": "the woman in grey", "wants": ""}], "lost": [{"at": "01:07", "what": "Who was he talking about?"}]}
COMPARED = {"scenes": [{"scene_id": "A", "understood": "yes", "missing": ""}, {"scene_id": "B", "understood": "partly", "missing": "that someone is coming"}],
            "moments": [{"beat_id": "B3", "landed": "no", "felt": "only a chat"}], "question": "partly",
            "breaks": [{"at": "01:07", "what": "She hears a warning about nobody.", "why": "Someone is coming for her.", "cause": "words"},
                       {"at": "00:04", "what": "The door was already open.", "why": "She opens it.", "cause": "action"}]}


def approved():
    return core.story(DIRECTION, SCRIPT, core.timeline(CUT))


# --- the rules --------------------------------------------------------------------------------------------------------


def test_the_film_is_timed_by_what_the_cut_stored_else_by_its_trims():
    assert core.timeline(CUT) == [{"shot": "S1", "start": 0, "end": 5}, {"shot": "S2", "start": 5, "end": 65}, {"shot": "S3", "start": 65, "end": 75}]
    clips = [{"shot_id": "S1", "trim_in": 1, "trim_out": 5, "playback_rate": 2}, {"shot_id": "S2", "trim_out": 6}]
    assert core.timeline({"durationSec": 16}, clips) == [{"shot": "S1", "start": 0, "end": 4}, {"shot": "S2", "start": 4, "end": 16}]
    assert core.timeline({"durationSec": 16}, [{"shot_id": "S1"}]) == [] == core.timeline({}, []) == core.timeline(None)


def test_the_approved_story_is_told_as_far_as_the_film_holds_it():
    story = approved()
    assert [(s["scene_id"], s["from_sec"], s["to_sec"], s["turn"], s["beats"]) for s in story["scenes"]] == [
        ("A", 0, 65, "a stranger becomes somebody she knows", ["She opens the door.", "He smiles."]),
        ("B", 65, 75, "He warns her", ["He says someone is coming."])]
    assert [(m["beat_id"], m["from_sec"], m["effect"]) for m in story["moments"]] == [("B3", 65, "dread")]
    assert story["question"] == "Who is coming?"
    old = core.story({"direction": DIRECTION["direction"]}, SCRIPT, core.timeline(CUT))
    assert old["moments"] == [] and "question" not in old and len(old["scenes"]) == 2


def test_a_moment_the_reading_lists_twice_is_judged_once():
    doc = {**DIRECTION, "reading": {"must_land": [{"beat_id": "B3", "effect": "dread"}, {"beat_id": "B3", "effect": "cold"}]}}
    moments = core.story(doc, SCRIPT, core.timeline(CUT))["moments"]
    assert [(m["beat_id"], m["effect"]) for m in moments] == [("B3", "dread / cold")]


def test_the_viewer_is_told_nothing_of_the_story():
    assert core.watch_payload(75.02, "ko") == {"length": "01:15", "answer_language": "Korean"}
    sent = core.compare_payload(approved(), ACCOUNT, "en")
    assert (sent["story"]["scenes"][1]["from"], sent["story"]["moments"][0]["to"]) == ("01:05", "01:15")
    assert "from_sec" not in json.dumps(sent) and sent["viewer"] is ACCOUNT


@pytest.mark.parametrize(("text", "at"), [("00:00", 0), ("01:07", 67), ("01:17", 75), ("01:30", None), ("107", None), ("1:7", None), ("", None)])
def test_a_time_is_read_as_written_or_not_at_all(text, at):
    assert core.seconds(text, 75.02) == at


def test_an_account_that_tells_nothing_or_a_time_outside_the_film_is_refused():
    assert core.watch_errors(ACCOUNT, 75) == []
    assert core.watch_errors({**ACCOUNT, "happened": []}, 75) and core.watch_errors({**ACCOUNT, "in_short": " "}, 75)
    assert core.watch_errors({**ACCOUNT, "lost": [{"at": "09:00", "what": "x"}]}, 75) == ["'09:00' is no time in the film"]
    assert core.watch_errors({"in_short": "x"}, 75)


def test_every_scene_and_moment_is_judged_once_and_nothing_else():
    story = approved()
    assert core.compare_errors(COMPARED, story, 75) == []
    for change in ({"scenes": COMPARED["scenes"][:1]}, {"scenes": COMPARED["scenes"] + COMPARED["scenes"][:1]},
                   {"moments": [{**COMPARED["moments"][0], "beat_id": "B9"}]}, {"breaks": [{**COMPARED["breaks"][0], "at": "03:00"}]}):
        assert core.compare_errors({**COMPARED, **change}, story, 75)


def test_the_page_gets_each_break_with_its_shot_in_the_films_order():
    told = core.result(approved(), core.timeline(CUT), ACCOUNT, COMPARED, 75.02)
    assert [(b["atSec"], b["shotId"], b["cause"]) for b in told["breaks"]] == [(4, "S1", "action"), (67, "S3", "words")]
    assert [(s["sceneId"], s["understood"]) for s in told["scenes"]] == [("A", "yes"), ("B", "partly")]
    assert told["moments"][0]["landed"] == "no" and told["question"] == {"approved": "Who is coming?", "left": "partly"}
    assert told["happened"][1]["toSec"] == 75 and told["lost"][0]["shotId"] == "S3"


def test_a_break_seen_at_a_cut_is_in_the_clip_that_comes_in():
    film = [{"shot": "S1", "start": 0.0, "end": 7.5}, {"shot": "S2", "start": 7.5, "end": 11.0}, {"shot": "S3", "start": 11.0, "end": 20.0}]
    assert [core._cut_at(film, at) for at in (6, 7, 8, 10, 11, 19)] == ["S1", "S2", "S2", "S2", "S3", "S3"]


def test_the_prompts_name_no_story_and_every_field_they_ask_for():
    for text, schema in ((prompts.WATCH_RULES, prompts.WATCH_SCHEMA), (prompts.COMPARE_RULES, prompts.COMPARE_SCHEMA)):
        for field, what in schema["properties"].items():
            assert f"`{field}" in text
            assert all(f"`{inner}`" in text for inner in what.get("items", {}).get("properties", {}))
    assert all(f"`{cause}`" in prompts.COMPARE_RULES for cause in prompts.CAUSES)


# --- the work ---------------------------------------------------------------------------------------------------------


class Ref:
    def __init__(self, db, path=PATH):
        self.db, self.path = db, path

    async def get(self, transaction=None):
        data = copy.deepcopy(self.db.docs.get(self.path))
        return SimpleNamespace(exists=data is not None, to_dict=lambda: data)


class Db:
    def __init__(self):
        self.docs = {PATH: copy.deepcopy(CUT)}

    def transaction(self):
        return SimpleNamespace(update=lambda ref, data: self.docs[ref.path].update(copy.deepcopy(data)))


@pytest.fixture
def at(monkeypatch):
    import google.cloud.firestore_v1.async_transaction as txn

    monkeypatch.setattr(txn, "async_transactional", lambda f: f)
    db = Db()
    state = SimpleNamespace(db=db, asked=[], spent=[], queued=[], booked=[], replies={core.WATCH_STAGE: [ACCOUNT], core.COMPARE_STAGE: [COMPARED]},
                            direction=copy.deepcopy(DIRECTION), language="ko", allowed=True, series_allowed=True)

    async def get_cut(*ids):
        assert ids == IDS
        return copy.deepcopy(db.docs.get(PATH))

    async def get_run(*ids):
        return {"script": SCRIPT}

    async def get_direction(*ids):
        return state.direction

    async def get_project(project_id):
        return {"outputLanguage": state.language}

    runs = SimpleNamespace(db=db, _cut_ref=lambda *ids: Ref(db), get_cut=get_cut, get_run=get_run, get_direction=get_direction,
                           get_project=get_project)
    job = SimpleNamespace(id="cut1", type=JobType.RC3_CUT, user_id="other", project_id="p1", rc3_run_id="r1", rc3_direction_id="d1",
                          rc3_storyboard_id="s1", rc3_plan_id="pl1", rc3_cut_clips=[])
    state.runs, state.job = runs, job

    async def get_job(job_id):
        return job if job_id == "cut1" else None

    async def ask_stage(**call):
        state.asked.append(call)
        replies = state.replies[call["stage"]]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        errors = call["validator"](reply)
        return rc3_calls.StageCall(request={}, reply=reply, usage=None, latency_ms=1, error="; ".join(errors) or None,
                                   provider_id=call["provider_id"], model=call["model"], attempts=[])

    async def book(job, **call):
        state.booked.append((job.user_id, job.type.value, call["task"]))

    async def nothing(*a, **k):
        return None

    async def film(key, length):
        assert (key, length) == ("k/cut1.mp4", 75.02)
        return b"FILM"

    async def spend(uid, kind, ctx=None):
        state.spent.append((uid, kind, ctx))

    async def kiq(*args):
        state.queued.append(args)

    async def access(project_id, user):
        return state.allowed

    queue = SimpleNamespace(get_job=get_job)
    for module in (fs, route):
        monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)
        monkeypatch.setattr(module, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "ask_stage", ask_stage)
    monkeypatch.setattr(rc3_calls, "book_rc3_call", book)
    monkeypatch.setattr(rc3_calls, "upload_json_object", nothing)
    monkeypatch.setattr(service, "copy_of", film)
    for check in ("require_project_access", "require_series_of_project_access"):
        monkeypatch.setattr(route, check, nothing)
    monkeypatch.setattr(route, "enforce_spend", spend)
    monkeypatch.setattr(tasks.process_rc4_first_viewer, "kiq", kiq)
    monkeypatch.setattr("app.api.video_key_access.has_project_access", access)

    async def series(project_id, user):
        if not state.series_allowed:
            raise HTTPException(403)

    monkeypatch.setattr("app.api.rc3_access.require_series_of_project_access", series)
    monkeypatch.setattr(get_settings(), "rc4_first_viewer_enabled", True)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test")
    return state


def start():
    return asyncio.run(route.start_first_viewer("cut1", USER))


def work(at, n=-1):
    return asyncio.run(tasks.process_rc4_first_viewer.original_func(*at.queued[n]))


def look(at):
    return at.db.docs[PATH].get("firstViewer")


def refusal():
    with pytest.raises(HTTPException) as err:
        start()
    return err.value.status_code, (err.value.detail or {}).get("code") if isinstance(err.value.detail, dict) else None


def test_one_press_watches_the_film_alone_then_compares_and_keeps_the_result_on_the_cut(at):
    assert start()["status"] == "running" and at.spent == [("u1", core.SPEND, {"duration_sec": 75.02})] and look(at)["status"] == "running"
    assert work(at) == {"status": "done", "error": None}
    watch, compare = at.asked
    assert watch["media"] == [(b"FILM", "video/mp4")] and watch["payload"] == {"length": "01:15", "answer_language": "Korean"}
    assert compare["media"] is None and compare["payload"]["viewer"] == ACCOUNT
    assert {(c["provider_id"], c["model"]) for c in at.asked} == {("gemini", "gemini-4-neon")}
    assert at.booked == [("u1", "rc4_first_viewer", core.WATCH_STAGE), ("u1", "rc4_first_viewer", core.COMPARE_STAGE)]  # who asked pays
    done = look(at)
    assert done["status"] == "done" and len(done["result"]["breaks"]) == 2
    rest = {k: v for k, v in at.db.docs[PATH].items() if k != "firstViewer"}
    assert rest == CUT  # nothing else of the cut moved


def test_two_presses_and_a_task_delivered_twice_pay_once(at):
    start()
    assert refusal() == (409, "already_running") and len(at.queued) == 1
    assert work(at)["status"] == "done" and work(at) == {"status": "skipped"} and len(at.asked) == 2
    at.db.docs[PATH]["firstViewer"].update(status="running", startedAt=(datetime.now(UTC) - timedelta(hours=1)).isoformat())
    start()  # one left by a stopped process does not block


def test_a_press_that_waited_too_long_in_the_queue_is_not_paid(at):
    start()
    look(at)["startedAt"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert work(at) == {"status": "skipped"} and at.asked == []  # the page has said that it failed


def test_an_earlier_result_stays_until_a_new_one_takes_its_place(at):
    start()
    work(at)
    earlier = copy.deepcopy(look(at)["result"])
    at.replies[core.WATCH_STAGE] = [{**ACCOUNT, "happened": []}]
    start()
    assert look(at)["result"] == earlier
    assert work(at)["status"] == "failed" and look(at)["result"] == earlier
    at.replies[core.WATCH_STAGE] = [{**ACCOUNT, "in_short": "Another account."}]
    start()
    work(at)
    assert look(at)["result"]["inShort"] == "Another account."


def test_when_only_the_comparison_failed_the_next_press_does_not_buy_the_film_call_again(at):
    at.replies[core.COMPARE_STAGE] = [{**COMPARED, "scenes": []}, {**COMPARED, "scenes": []}, COMPARED]
    start()
    assert work(at)["status"] == "failed" and look(at)["account"] == ACCOUNT
    start()
    assert work(at)["status"] == "done" and [c["stage"] for c in at.asked].count(core.WATCH_STAGE) == 1
    start()  # a look asked for after a finished one watches the film again
    work(at)
    assert [c["stage"] for c in at.asked].count(core.WATCH_STAGE) == 2


def test_the_price_grows_with_the_film():
    assert estimate_usd(core.SPEND, {"duration_sec": 100}) == pytest.approx(0.30)
    assert estimate_usd(core.SPEND, {"duration_sec": 600}) == pytest.approx(0.80)


@pytest.mark.parametrize(("change", "code"), [
    (lambda at: at.db.docs[PATH].update(status="running"), "not_finished"),
    (lambda at: at.db.docs[PATH].pop("timeline"), "no_timeline"),
    (lambda at: at.db.docs[PATH].update(durationSec=3600), "too_long"),
    (lambda at: at.direction.update(direction={"shots": []}), "no_story"),
])
def test_what_cannot_be_watched_is_refused_before_anything_is_claimed_or_paid(at, change, code):
    change(at)
    assert refusal() == (409, code)
    assert at.spent == [] and at.queued == [] and look(at) is None


def test_off_the_route_is_not_there(at, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc4_first_viewer_enabled", False)
    assert refusal() == (404, None) and at.queued == []


def test_a_comparison_that_does_not_fit_is_asked_once_more_and_the_film_is_not_watched_again(at):
    at.replies[core.COMPARE_STAGE] = [{**COMPARED, "scenes": []}, COMPARED]
    start()
    assert work(at)["status"] == "done" and [c["stage"] for c in at.asked] == [core.WATCH_STAGE, core.COMPARE_STAGE, core.COMPARE_STAGE]


def test_a_failed_look_says_so_and_changes_nothing_else(at):
    at.replies[core.WATCH_STAGE] = [{**ACCOUNT, "happened": []}]
    start()
    assert work(at) == {"status": "failed", "error": "failed"} and len(at.asked) == 1
    assert look(at)["status"] == "failed" and at.db.docs[PATH]["status"] == "completed"
    at.allowed = False  # the person lost the project meanwhile
    start()
    assert work(at)["error"] == "forbidden" and len(at.asked) == 1 and look(at)["error"] == "forbidden"
    at.allowed, at.series_allowed = True, False
    start()
    assert work(at)["error"] == "forbidden" and len(at.asked) == 1


def test_an_english_project_is_answered_in_english(at):
    at.language = "en"
    start()
    work(at)
    assert {c["payload"]["answer_language"] for c in at.asked} == {"English"}


# --- the cut and the copy ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_cut_keeps_its_timeline_only_with_the_switch(monkeypatch, on):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(cut_handler.get_settings(), "rc4_first_viewer_enabled", on)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")]))
    await cut_handler.process_rc3_cut("cut-1234567890")
    cut = cut_env.runs.cut()
    assert cut["status"] == "completed" and [t["shotId"] for t in cut.get("timeline", [])] == (["SH1", "SH2"] if on else [])
    assert not on or sum(t["sec"] for t in cut["timeline"]) == pytest.approx(cut["durationSec"], abs=0.1)


def test_the_copy_stays_small_enough_whatever_the_length():
    def rate(sec):
        args = core.copy_args("a", "b", sec)
        return int(args[args.index("-b:v") + 1])

    assert rate(90) == core.MOST_VIDEO_BPS
    for sec in (90, 300, 600):
        assert (rate(sec) + core.AUDIO_BPS) * sec / 8 < core.COPY_BYTES
    assert core.copy_args("a", "b", 3600) is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
@pytest.mark.parametrize("size", ["1280x720", "720x1280"])
def test_the_copy_is_really_made(tmp_path, monkeypatch, size):
    source = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=s={size}:d=3", "-f", "lavfi", "-i", "sine=d=3", "-shortest", str(source)],
                   check=True, capture_output=True)

    async def download(key):
        return source.read_bytes()

    monkeypatch.setattr("app.services.s3.download_binary_object", download)
    made = tmp_path / "out.mp4"
    made.write_bytes(asyncio.run(service.copy_of("k", 3.0)))
    said = subprocess.run(["ffmpeg", "-i", str(made)], capture_output=True, text=True).stderr
    assert ("854x480" in said or "852x480" in said or "480x854" in said or "480x852" in said) and "Audio: aac" in said
