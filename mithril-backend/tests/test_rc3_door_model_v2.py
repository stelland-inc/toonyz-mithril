"""RC4 E1 P1b (D5 (c); owner decisions P1b-Q1 to Q5, 2026-11-18): the production door fix behind
``rc3_door_model_v2_enabled`` (off by default, in no profile).

A v1 graph stamped ``{"doorModel": "v2"}`` (and no ``stateModel``) has real "ajar" doors: ``open``/``close`` honour
``to`` (V2-1), ALREADY_* only when nothing changes (V2-2), and frames and visual QA say "ajar" (V2-4). The stamp is
written by ``stage_scenes`` on the v1 path when the flag is on, before the check; readers follow the stamp, never the
flag (M91). Every unstamped graph is v1 exactly (M38). Synthetic fixtures only."""

import copy
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_visual_qa as vq
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests import test_rc3_state_v2_parity as parity
from tests import test_rc3_visual_qa_golden as qa_golden
from tests.test_rc3_staging import ASSETS, DIRECTION, PARAGRAPHS, SCRIPT, staging_reply

STAMP = {"doorModel": "v2"}


def door_event(verb, to=None):
    return {"verb": verb, "actor": "P1", "target": "back_door", "to": to, "outfit": None, "source_refs": []}


def one_event(start, verb, to, stamped):
    g = staging_reply("SC1", ("SH1",), events={"SH1": [door_event(verb, to)]})
    g["scene"]["entry"]["openings"] = [{"opening_id": "back_door", "state": start}]
    if stamped:
        g["stamp"] = dict(STAMP)
    states, violations = sg.walk(g)
    codes = [v["code"] for v in violations if v["code"] in ("ALREADY_OPEN", "ALREADY_CLOSED")]
    return states[-1]["openings"]["back_door"], codes


# (start, verb, to) -> (v1 result, P1b result)
MATRIX = [
    (("closed", "open", None), (("open", []), ("open", []))),
    (("closed", "open", "ajar"), (("open", []), ("ajar", []))),
    (("ajar", "open", None), (("open", []), ("open", []))),
    (("open", "open", None), (("open", ["ALREADY_OPEN"]), ("open", ["ALREADY_OPEN"]))),
    (("ajar", "open", "ajar"), (("open", []), ("ajar", ["ALREADY_OPEN"]))),
    (("open", "close", None), (("closed", []), ("closed", []))),
    (("open", "close", "ajar"), (("closed", []), ("ajar", []))),
    (("ajar", "close", None), (("closed", []), ("closed", []))),
    (("closed", "close", None), (("closed", ["ALREADY_CLOSED"]), ("closed", ["ALREADY_CLOSED"]))),
    (("ajar", "close", "ajar"), (("closed", []), ("ajar", ["ALREADY_CLOSED"]))),
    (("closed", "close", "ajar"), (("closed", ["ALREADY_CLOSED"]), ("ajar", []))),
    (("open", "close", "wide"), (("closed", []), ("closed", []))),  # an unknown `to` is the default
    (("closed", "open", "closed"), (("open", []), ("open", []))),  # `open` never closes
]


@pytest.mark.parametrize("case,expected", MATRIX, ids=[f"{s}-{v}-{t}" for (s, v, t), _ in MATRIX])
def test_open_and_close_honour_to_only_with_the_door_stamp(case, expected):
    start, verb, to = case
    v1, p1b = expected
    assert one_event(start, verb, to, stamped=False) == v1
    assert one_event(start, verb, to, stamped=True) == p1b


def test_only_the_door_stamp_selects_the_door_branch_and_it_stays_a_v1_graph():
    g = staging_reply()
    assert not sg._door_v2(g) and not sg._door_v2(None)
    assert not sg._door_v2({**g, "stamp": {"doorModel": "v1"}})
    assert not sg._door_v2({**g, "stamp": {"stateModel": "rc4.1", "doorModel": "v2"}})  # a v4 graph: the v2 engine's
    assert sg._door_v2({**g, "stamp": dict(STAMP)})
    assert not sg._stamped({**g, "stamp": dict(STAMP)})  # every v1 path, reader and stamp check still applies


def _stored(label):
    return dict(parity._sources(parity.FIX))[label]


def _with_stamp(scenes):
    out = copy.deepcopy(scenes)
    for entry in out.values():
        if entry.get("graph"):
            entry["graph"]["stamp"] = dict(STAMP)
    return out


def test_m08_the_stored_ajar_scene_has_no_already_closed_and_says_ajar():
    stored = _stored("stored:stored_e")  # the synthetic copy of f25e531e
    for stamped in (False, True):
        scenes = _with_stamp(stored) if stamped else stored
        g = scenes["S03_WARNING"]["graph"]
        ids = [s["shot_id"] for s in sg._scene(g)["shots"]]
        states, _ = sg.walk(g)
        doors = [st["openings"]["o_front_door"] for st in states]
        codes = [v["code"] for v in sg.check(g, ids, []) if v["code"].startswith("ALREADY_")]
        frame = sg.compile_staging(g, "S03_SH02", {})
        doc = {"sceneGraphs": {sid: {"graph": e["graph"]} for sid, e in scenes.items() if e.get("graph")},
               "sceneGraphDigest": "d", "directionDigest": "d", "assets": []}
        asked = [q["question"] for q in vq.keyframe_checklist(doc, "S03_SH03") or [] if q["kind"] == "opening"]
        if stamped:
            assert doors == ["open", "ajar", "ajar", "closed", "closed"] and codes == []
            assert "is ajar at the start." in frame and asked and asked[0].endswith("ajar?")
        else:  # the stored direction itself stays exactly as it is
            assert doors == ["open", "closed", "closed", "closed", "closed"] and codes == ["ALREADY_CLOSED"]
            assert "is closed at the start." in frame and asked[0].endswith("closed?")


def test_m37_m38_stamping_changes_only_the_scenes_that_staged_a_door_to():
    sources = parity._sources(parity.FIX)
    stamped = [(label, _with_stamp(scenes)) for label, scenes in sources]
    a, b = parity.v1_outputs(sg, sources), parity.v1_outputs(sg, stamped)
    qa, qb = qa_golden.v1_visual_qa_outputs(sources), qa_golden.v1_visual_qa_outputs(stamped)
    pairs = [(label, sid) for label, scenes in sources for sid in scenes]

    def scene_of(key):
        return next(((label, sid) for label, sid in pairs if key.startswith(f"{label}:{sid}:")), key)

    changed = {scene_of(k) for k in a if a[k] != b[k]} | {scene_of(k) for k in qa if qa[k] != qb[k]}
    # the only two scenes that staged `close to=ajar`: the stored f25e531e copy and E1d run 1
    assert changed == {("stored:stored_e", "S03_WARNING"), ("run1", "S03_WARNING")}


def test_m91_the_readers_follow_the_stamp_never_the_flag(monkeypatch):
    g = copy.deepcopy(_stored("stored:stored_e")["S03_WARNING"]["graph"])
    g["stamp"] = dict(STAMP)
    outputs = []
    for on in (True, False):
        monkeypatch.setattr(direction_handler.settings, "rc3_door_model_v2_enabled", on)
        outputs.append((sg.walk(g), sg.end_state(g), sg.compile_staging(g, "S03_SH02", {})))
    assert outputs[0] == outputs[1] and outputs[1][1]["openings"]["o_front_door"] == "closed"
    assert "is ajar at the start." in outputs[1][2]


def test_the_flag_is_off_by_default_and_in_no_profile():
    from app.core import rc3_profiles

    assert Settings().rc3_door_model_v2_enabled is False
    assert all("rc3_door_model_v2_enabled" not in profile for profile in rc3_profiles.PROFILES.values())


# --- stage_scenes (P1b-Q3, Q5) -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_the_flag_staging_stamps_nothing():
    async def call_pass(payload, scene_id, attempt):
        return staging_reply(scene_id, ("SH1",) if scene_id == "SC1" else ("SH2",))

    graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                            call_pass=call_pass)
    assert all("stamp" not in e["graph"] for e in graphs.values())


@pytest.mark.asyncio
async def test_with_the_flag_each_reply_is_stamped_before_the_check_and_the_chain_carries_ajar():
    payloads = []
    first = staging_reply("SC1", ("SH1",), events={"SH1": [door_event("close", "ajar"), door_event("close")]})
    first["scene"]["entry"]["openings"] = [{"opening_id": "back_door", "state": "open"}]
    ajar_end = staging_reply("SC1", ("SH1",), events={"SH1": [door_event("open"), door_event("close", "ajar")]})
    ajar_end["scene"]["entry"]["openings"] = [{"opening_id": "back_door", "state": "closed"}]

    async def call_pass(payload, scene_id, attempt):
        payloads.append((scene_id, attempt, copy.deepcopy(payload)))
        return copy.deepcopy(ajar_end if scene_id == "SC1" else staging_reply("SC2", ("SH2",)))

    graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                            call_pass=call_pass, door_model_v2=True)
    assert all(e["graph"]["stamp"] == STAMP for e in graphs.values())
    assert [(s, a) for s, a, _ in payloads] == [("SC1", 1), ("SC2", 1)]  # no repair: nothing wrong with its doors
    assert payloads[1][2]["previous_state"]["openings"]["back_door"] == "ajar"
    # the same reply without the flag: v1 doors, so the chain says closed
    payloads.clear()
    graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                            call_pass=call_pass)
    assert payloads[1][2]["previous_state"]["openings"]["back_door"] == "closed"
    # The close-to-ajar-then-close scene (f25e531e's shape): checked stamped, so no repair is asked for; v1 asks.
    for flag, expected in ((True, [("SC1", 1), ("SC2", 1)]), (False, [("SC1", 1), ("SC1", 2), ("SC2", 1)])):
        payloads.clear()

        async def staged_first(payload, scene_id, attempt):
            payloads.append((scene_id, attempt, copy.deepcopy(payload)))
            return copy.deepcopy(first if scene_id == "SC1" else staging_reply("SC2", ("SH2",)))

        graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS,
                                                paragraphs=PARAGRAPHS, call_pass=staged_first,
                                                **({"door_model_v2": True} if flag else {}))
        assert [(s, a) for s, a, _ in payloads] == expected
        assert sg.errors(graphs["SC1"]["violations"]) == ([] if flag else graphs["SC1"]["violations"])
        if not flag:
            assert [v["code"] for v in payloads[1][2]["violations"]] == ["ALREADY_CLOSED"]


@pytest.mark.asyncio
async def test_a_repair_request_carries_the_models_own_reply_and_the_repair_is_stamped():
    calls = []
    twice = staging_reply("SC1", ("SH1",), events={"SH1": [door_event("open"), door_event("open")]})
    fixed = staging_reply("SC1", ("SH1",), events={"SH1": [door_event("open")]})

    async def call_pass(payload, scene_id, attempt):
        calls.append((scene_id, attempt, copy.deepcopy(payload)))
        if scene_id == "SC2":
            return staging_reply("SC2", ("SH2",))
        return copy.deepcopy(twice if attempt == 1 else fixed)

    graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                            call_pass=call_pass, door_model_v2=True)
    repair = next(p for s, a, p in calls if a == 2)
    assert repair["previous_reply"] == twice and "stamp" not in repair["previous_reply"]
    assert [v["code"] for v in repair["violations"]] == ["ALREADY_OPEN"]
    assert graphs["SC1"]["graph"] == {**fixed, "stamp": STAMP} and graphs["SC1"]["violations"] == []


@pytest.mark.asyncio
async def test_the_handler_passes_the_flag_only_when_it_is_on(monkeypatch):
    calls = []

    async def stage_scenes(**kwargs):
        calls.append(kwargs)
        return {}

    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    settings = direction_handler.settings
    for name in ("rc3_story_timeline_enabled", "rc3_state_refs_enabled", "rc3_world_checks_enabled",
                 "rc3_constrained_staging_enabled", "rc3_constrained_staging_v4_enabled"):
        monkeypatch.setattr(settings, name, False)

    async def update(fields):
        return None

    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    kwargs = dict(run={"script": {"scenes": []}}, direction={"shots": []}, assets=[], provider_id="gemini", model="m",
                  api_key="k")
    monkeypatch.setattr(settings, "rc3_door_model_v2_enabled", False)
    await direction_handler._stage(recorder, **kwargs)
    assert "door_model_v2" not in calls[-1]  # exactly the old call
    monkeypatch.setattr(settings, "rc3_door_model_v2_enabled", True)
    await direction_handler._stage(recorder, **kwargs)
    assert calls[-1]["door_model_v2"] is True
