"""SA-P4 P4-F.d-2: the sound and vocal plans of a stamped graph (owner decisions QFD-4 to QFD-6).

A stamped scene is read through the registered ``audio_events`` reader: Foley and vocal event cues come only from the
events the v2 clip check times (``_timed_events``, one definition shared with the clip check: applied by the verified
walk, never rejected, unanswered or cut-time, with an ID-safe sentence), and a breath reads the shot's own verified end
state, never the next shot's first frame. Cue wording, mapping, order and ``{shot}#{index}`` keys are v1's; ``space``,
``segments``, reactions and who is in frame or speaking are unchanged (QFD-8). A scene the engine did not walk fails the
whole plan closed (QFD-6). Unstamped plans are byte-identical (``test_rc3_downstream_golden``). Registered only
explicitly. Offline and $0."""

from __future__ import annotations

import ast
import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_sound_plan, rc3_vocal_plan
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_ledger_v2 import (
    ACCEPTABLE,
    SCENE,
    ZONES,
    P,
    _answers,
    _events_scene,
    _prop,
    _stamp,
)
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

BOTH = [{"entity_id": HOST, "screen": "left"}, {"entity_id": VISITOR, "screen": "right"}]
MS = {"size": "MS", "angle": "eye", "toward": HOST}
EVENT_KINDS = ("pain", "grunt")  # the vocal cues an event makes (``rc3_vocal_plan._EVENTS``)
BREATHLESS = {"text": "out of breath", "kind": "temporary", "until": "time_skip"}


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _plan(*scenes: tuple[str, dict]) -> dict | None:
    return rc3_sound_plan.sound_plan(_doc(*scenes))


def _clip_timing(doc: dict, shot_id: str) -> set[str]:
    """The events the v2 clip check times for the shot: the authority the plans must match."""
    return {i["event"] for i in v2.clip_checklist_v2(doc, shot_id, timing=True) if i["kind"] == "timing"}


def _timed_keys(stamped: dict) -> set[str]:
    doc = _doc((SCENE, stamped))
    return {k for x in stamped["scene"]["shots"] for k in _clip_timing(doc, x["shot_id"])}


def _event_cues(plan: dict, scene: int = 0) -> list[dict]:
    return [c for c in plan["scenes"][scene]["vocal"] if c["kind"] in EVENT_KINDS]


# --- QFD-4: cues only from the clip check's timed events ----------------------------------------------------------------


def test_cues_come_exactly_from_the_events_the_clip_check_times(registered):
    g = _events_scene()
    stamped, res = _stamp(g)
    timed = _timed_keys(stamped)
    plan = _plan((SCENE, stamped))
    foley = {c["event"] for c in plan["scenes"][0]["foley"]}
    assert foley == timed  # exact set equality with the v2 clip check, keyed {shot}#{index}
    assert {c["event"] for c in _event_cues(plan)} <= timed
    unapplied = {f"{i['shot']}#{i['eventIndex']}" for i in res["reviewItems"] if i.get("kind") == "event" and i["open"]}
    assert unapplied == {"SH3#0", "SH4#0", "SH5#0", "SH7#0", "SH8#0", "SH9#0"}
    assert not unapplied & (foley | {c["event"] for c in plan["scenes"][0]["vocal"]})
    # v1, over the same staging, cues the rejected hand-overs and the rejected injury too.
    v1 = _plan((SCENE, g))
    assert {"SH3#0", "SH4#0", "SH7#0"} <= {c["event"] for c in v1["scenes"][0]["foley"]}
    assert ("SH7#0", "pain") in {(c["event"], c["kind"]) for c in v1["scenes"][0]["vocal"]}


def test_applied_cues_keep_v1_s_wording_mapping_order_and_keys(registered):
    """For the events both plans cue, the stamped plan is v1's plan restricted to the timed events."""
    for scenes in ([(SCENE, _events_scene())], [("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())]):
        if scenes[0][0] == SCENE:
            stamped = [(SCENE, _stamp(scenes[0][1])[0])]
        else:
            s02, s03, _ = _ref()
            stamped = [("S02_MEETING", s02), ("S03_WARNING", s03)]
        doc = _doc(*stamped)
        timed = {k for _sid, g in stamped for x in g["scene"]["shots"] for k in _clip_timing(doc, x["shot_id"])}
        new, old = _plan(*stamped), _plan(*scenes)
        for k, scene in enumerate(new["scenes"]):
            assert scene["foley"] == [c for c in old["scenes"][k]["foley"] if c["event"] in timed]
            assert _event_cues(new, k) == [c for c in _event_cues(old, k) if c["event"] in timed]


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_an_unanswered_or_rejected_event_never_gets_a_cue(answer, registered):
    g = _events_scene()
    _, res = _stamp(g)
    for answered in (None, answer):
        records = {}
        if answered:
            for sid in ACCEPTABLE:
                item = next(i for i in res["reviewItems"] if i.get("kind") == "event" and i.get("shot") == sid)
                r = v2.build_answer_record(item, answered, reason="checked", by={"uid": "owner-1"},
                                           at="2026-11-16T10:00:00Z", direction_digest="d")
                records[r["itemId"]] = r
        stamped, _ = _stamp(g, records)
        plan = _plan((SCENE, stamped))
        cued = {c["event"] for c in plan["scenes"][0]["foley"]} | {c["event"] for c in plan["scenes"][0]["vocal"]}
        assert not cued & {"SH3#0", "SH4#0", "SH7#0"}


def test_an_event_the_owner_accepts_is_cued_once_the_walk_applies_it(registered):
    g = _events_scene()
    _, res = _stamp(g)
    stamped, _ = _stamp(g, _answers(res, "SH3", "SH7"))
    plan = _plan((SCENE, stamped))
    timed = _timed_keys(stamped)
    assert {"SH3#0", "SH4#0", "SH7#0"} <= timed  # SH4 applies once the key changed hands in SH3
    assert {c["event"] for c in plan["scenes"][0]["foley"]} == timed
    assert ("SH7#0", HOST, "pain") in {(c["event"], c["entity_id"], c["kind"]) for c in _event_cues(plan)}


def test_an_applied_event_the_clip_check_cannot_time_gets_no_cue(registered):
    """An item with no description: the clip check cannot ask about it without an ID, so it is never timed, and its
    cue could never be laid; the plan leaves it out rather than list an untimeable cue."""
    g = graph(SCENE, [char(HOST, "z_bed")], [
        shot("SH1", [ev("pick_up", HOST, target="p_bare", refs=P), ev("sit", HOST, refs=P)], kind="scene_change",
             camera=MS, in_frame=[{"entity_id": HOST}]),
    ], props=[_prop("p_bare", "")], zones=ZONES)
    stamped, res = _stamp(g)
    assert [i for i in res["reviewItems"] if i.get("kind") == "event"] == []
    assert [c["event"] for c in _plan((SCENE, stamped))["scenes"][0]["foley"]] == ["SH1#1"] == sorted(_timed_keys(stamped))
    assert [c["event"] for c in _plan((SCENE, g))["scenes"][0]["foley"]] == ["SH1#0", "SH1#1"]  # v1


# --- QFD-5: a breath reads the shot's own end -------------------------------------------------------------------------


def _breathing(*shots: dict) -> dict:
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed")], list(shots), zones=ZONES)


def _breaths(stamped: dict) -> list[tuple[str, str]]:
    return [(c["shot_id"], c["entity_id"]) for c in rc3_vocal_plan.vocal_cues(stamped) if c["kind"] == "breath"]


def test_a_breath_at_a_shot_s_end_survives_a_time_skip_into_the_next(registered):
    stamped, _ = _stamp(_breathing(
        shot("SH1", [ev("set_condition", VISITOR, refs=P, conditions=[BREATHLESS])], kind="scene_change", camera=MS,
             in_frame=BOTH),
        shot("SH2", kind="time_skip", camera=MS, in_frame=BOTH),
    ))
    doc = _doc((SCENE, stamped))
    assert sg.condition_of(doc, "SH1", VISITOR) == "out of breath"  # the end of SH1
    assert v2.walk_v2(stamped)[0][1]["characters"][VISITOR]["condition"] == ""  # SH2's first frame: ended at the cut
    assert _breaths(stamped) == [("SH1", VISITOR)]
    breath = next(c for c in rc3_vocal_plan.vocal_cues(stamped) if c["kind"] == "breath")
    assert (breath["event"], breath["delay"], breath["pan"]) == (None, rc3_vocal_plan.BREATH_AT, 0.35)  # v1's cue


def test_a_condition_reached_inside_a_shot_breathes_at_its_end(registered):
    stamped, _ = _stamp(_breathing(
        shot("SH1", [ev("sit", HOST, refs=P), ev("injure", HOST, detail="exhausted", refs=P)], kind="scene_change",
             camera=MS, in_frame=BOTH),
        shot("SH2", camera=MS, in_frame=BOTH),
    ))
    assert v2.walk_v2(stamped)[0][0]["characters"][HOST]["condition"] == ""  # not at SH1's start
    assert _breaths(stamped) == [("SH1", HOST), ("SH2", HOST)]  # a physical part lasts into SH2


def test_a_condition_cleared_before_the_shot_ends_never_breathes(registered):
    stamped, _ = _stamp(_breathing(
        shot("SH1", [ev("set_condition", VISITOR, refs=P, conditions=[BREATHLESS]),
                     ev("set_condition", VISITOR, refs=P, conditions=[])], kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", camera=MS, in_frame=BOTH),
    ))
    assert _breaths(stamped) == []


def test_a_condition_that_starts_in_the_next_shot_never_breathes_in_this_one(registered):
    """Within a scene the verified walk never adds a condition at a cut (a cut only ends movement and time-skip
    conditions), so the next shot's state can only gain one through its own events: this shot never hears it."""
    stamped, _ = _stamp(_breathing(
        shot("SH1", kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", [ev("set_condition", VISITOR, refs=P, conditions=[BREATHLESS])], camera=MS, in_frame=BOTH),
        shot("SH3", kind="time_skip", camera=MS, in_frame=BOTH),
    ))
    assert _breaths(stamped) == [("SH2", VISITOR)]


def test_each_character_and_each_shot_breathes_from_its_own_end(registered):
    stamped, _ = _stamp(_breathing(
        shot("SH1", [ev("set_condition", HOST, refs=P, conditions=[BREATHLESS])], kind="scene_change", camera=MS,
             in_frame=BOTH),
        shot("SH2", [ev("set_condition", VISITOR, refs=P, conditions=[{"text": "panting", "kind": "temporary",
                                                                         "until": "action"}])],
             kind="time_skip", camera=MS, in_frame=BOTH),
        shot("SH3", [ev("stand", VISITOR, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH4", camera=MS, in_frame=[{"entity_id": HOST}]),
    ))
    # SH1: the host, at its end; SH2: the host's time-skip condition ended at the cut, the visitor starts panting;
    # SH3: the visitor's own action ends it; SH4: the visitor is off frame.
    assert _breaths(stamped) == [("SH1", HOST), ("SH2", VISITOR)]


def test_a_speaker_never_breathes_over_their_line(registered):
    g = _breathing(shot("SH1", [ev("set_condition", VISITOR, refs=P, conditions=[BREATHLESS])], kind="scene_change",
                        camera=MS, in_frame=BOTH))
    g["scene"]["shots"][0]["performances"] = [{"entity_id": VISITOR, "role": "speaker", "nuance": "neutral",
                                               "intensity": 2}]
    stamped, _ = _stamp(g)
    assert _breaths(stamped) == []
    assert [c["kind"] for c in rc3_vocal_plan.vocal_cues(_stamp(_breathing(shot(
        "SH1", [ev("set_condition", VISITOR, refs=P, conditions=[BREATHLESS])], kind="scene_change", camera=MS,
        in_frame=BOTH)))[0], {"SH1": {VISITOR}})] == []


# --- segments: the cut lays what the plan lists ---------------------------------------------------------------------


@pytest.mark.parametrize("trims", [None, 0.5])
def test_segments_lay_the_timed_cues_as_v1_lays_them(trims, registered):
    g = _events_scene()
    stamped, _ = _stamp(g)
    new, old = _plan((SCENE, stamped)), _plan((SCENE, g))
    timed = _timed_keys(stamped)
    restricted = copy.deepcopy(old)
    restricted["scenes"][0]["foley"] = [c for c in old["scenes"][0]["foley"] if c["event"] in timed]
    restricted["scenes"][0]["vocal"] = [c for c in old["scenes"][0]["vocal"] if c["event"] is None or c["event"] in timed]
    shot_ids = [x["shot_id"] for x in g["scene"]["shots"]]
    every = {f"{x['shot_id']}#{i}": 1.0 for x in g["scene"]["shots"] for i, _ in enumerate(x["events"])}
    extra = ([trims] * len(shot_ids), [1.25] * len(shot_ids)) if trims else (None, None)
    for times in (None, every):  # untimed, and a check that (wrongly) timed every staged event
        laid = rc3_sound_plan.segments(new, shot_ids, [3.0] * len(shot_ids), times, *extra)
        assert laid == rc3_sound_plan.segments(restricted, shot_ids, [3.0] * len(shot_ids), times, *extra)
        assert not {f["event"] for f in laid["foley"]} - timed


# --- QFD-6 and fail closed --------------------------------------------------------------------------------------------

CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "unknown release": lambda g: g["stamp"]["reader"].__setitem__("release", "sideways"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
    "forged pass-through": lambda g: g["stamp"]["reader"].__setitem__("passthrough", "ENGINE_ERROR"),
    "missing reader keys": lambda g: g["stamp"]["reader"].pop("answers"),
    "malformed events": lambda g: g["scene"]["shots"][0].__setitem__("events", "stand"),
    "malformed in_frame": lambda g: g["scene"]["shots"][1].__setitem__("in_frame", HOST),
    "malformed performances": lambda g: g["scene"]["shots"][1].__setitem__("performances", [{"entity_id": HOST}, "x"]),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamped_graph_fails_closed(corruption, registered):
    stamped, _ = _stamp(_events_scene())
    CORRUPTIONS[corruption](stamped)
    for read in (lambda: _plan((SCENE, stamped)), lambda: rc3_vocal_plan.vocal_cues(stamped),
                 lambda: v2.audio_events_v2(stamped)):
        with pytest.raises(sg.StampedGraphError):
            read()


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_one_scene_the_engine_did_not_walk_fails_the_whole_plan(kind, registered, monkeypatch):
    s02, _, episode = _ref()
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, episode["scenes"][0]["effectiveExit"], monkeypatch))["graph"]
    assert _plan(("S02_MEETING", s02))["scenes"]  # the walked scene alone has a plan
    with pytest.raises(sg.StampedGraphError, match="audio events"):
        _plan(("S02_MEETING", s02), ("S03_WARNING", unwalked))  # never a partial plan without S03
    with pytest.raises(sg.StampedGraphError):
        rc3_vocal_plan.vocal_cues(unwalked)


def test_without_its_reader_a_stamped_plan_fails_closed_even_with_every_other_reader(monkeypatch):
    stamped, _ = _stamp(_events_scene())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    with pytest.raises(sg.StampedGraphError):
        _plan((SCENE, stamped))
    v2.register_readers([n for n in sorted(v2._READERS) if n != "audio_events"])
    for read in (lambda: _plan((SCENE, stamped)), lambda: rc3_vocal_plan.vocal_cues(stamped)):
        with pytest.raises(sg.StampedGraphError, match="audio_events"):
            read()


def test_a_direct_call_never_reads_an_unstamped_graph(registered):
    with pytest.raises(sg.StampedGraphError):
        v2.audio_events_v2(_events_scene())


def test_no_v1_state_body_runs_for_a_stamped_plan(registered, monkeypatch):
    stamped, _ = _stamp(_events_scene())
    expected = _plan((SCENE, stamped))

    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    monkeypatch.setitem(sg._V2_READERS, "walk", forbidden)  # vocal cues no longer walk a stamped scene
    for internal in ("apply_event", "_event_sentence"):
        monkeypatch.setattr(sg, internal, forbidden)
    assert _plan((SCENE, stamped)) == expected


def test_unstamped_plans_never_reach_v2(monkeypatch):
    g = _events_scene()
    before = (_plan((SCENE, g)), rc3_vocal_plan.vocal_cues(g), rc3_vocal_plan.space(_doc((SCENE, g)), "SH2", HOST))

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setattr(sg, "_v2", boom)
    assert (_plan((SCENE, g)), rc3_vocal_plan.vocal_cues(g), rc3_vocal_plan.space(_doc((SCENE, g)), "SH2", HOST)) == before


def test_space_is_unchanged_and_reads_the_first_frame(registered):
    s02, s03, _ = _ref()
    doc = _doc(("S02_MEETING", s02), ("S03_WARNING", s03))
    for x in [*s02["scene"]["shots"], *s03["scene"]["shots"]]:
        for speaker in (None, HOST, VISITOR):
            room = rc3_vocal_plan.space(doc, x["shot_id"], speaker)
            assert set(room) == {"reverb", "pan"}


def test_a_stamp_reads_the_same_after_json(registered):
    stamped, _ = _stamp(_events_scene())
    assert _plan((SCENE, _roundtrip(stamped))) == _plan((SCENE, stamped))
    assert v2.audio_events_v2(_roundtrip(stamped)) == v2.audio_events_v2(stamped)


# --- registration: explicit only ----------------------------------------------------------------------------------------


def test_the_registry_has_the_audio_events_and_one_reader_alone_opens_nothing_else(monkeypatch):
    assert v2._READERS["audio_events"] is v2.audio_events_v2 and len(v2._READERS) == 18  # 18 with CD-105's handoff_facts
    stamped, _ = _stamp(_events_scene())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers(["audio_events"]) == ["audio_events"]
    assert sg._v2("audio_events", stamped)["timed"]
    for read in (lambda: sg.walk(stamped), lambda: _plan((SCENE, stamped))):  # the plan also needs initial_state
        with pytest.raises(sg.StampedGraphError):
            read()


def test_a_fresh_process_registers_nothing_and_a_stamped_plan_fails_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.core.rc3_sound_plan, app.core.rc3_vocal_plan\n"
        "import app.workers.handlers.rc3_cut_generation, app.workers.handlers.rc3_direction_generation\n"
        "from tests import test_rc3_audio_plan_v2 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "stamped, _ = t._stamp(t._events_scene())\n"
        "for read in (lambda: t._plan((t.SCENE, stamped)), lambda: app.core.rc3_vocal_plan.vocal_cues(stamped)):\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        pass\n"
        "    else:\n"
        "        raise SystemExit('a stamped plan was built without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


@pytest.mark.parametrize("module", [rc3_sound_plan, rc3_vocal_plan])
def test_the_plans_reach_v2_only_through_the_registry_and_only_for_a_stamped_graph(module):
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg" and n.func.attr == "_v2"]
    assert len(calls) == 1 and calls[0].args[0].value == "audio_events"
    guards = [n for n in ast.walk(tree) if isinstance(n, ast.IfExp) and calls[0] in list(ast.walk(n.body))]
    assert len(guards) == 1 and ast.unparse(guards[0].test) == "sg._stamped(graph)"


def test_the_clip_check_and_the_plans_share_one_timed_set():
    """One definition: the v2 clip check and the audio reader both take their timed events from ``_timed_events``."""
    tree = ast.parse(Path(v2.__file__).read_text())
    users = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
             and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_timed_events"
                     for c in ast.walk(n))}
    assert users == {"clip_checklist_v2", "audio_events_v2"}
    foley = [n for n in ast.walk(tree) if isinstance(n, ast.Compare) and "FOLEY_VERBS" in ast.unparse(n)]
    assert len(foley) == 1  # the Foley filter exists once, inside _timed_events


def test_the_stamped_plan_does_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "import app.core.rc3_state_v2 as v2\n"
        "from tests import test_rc3_audio_plan_v2 as t\n"
        "v2.register_readers()\n"
        "stamped, res = t._stamp(t._events_scene())\n"
        "s02, s03, _ = t._ref()\n"
        "out = [t._plan((t.SCENE, stamped)), t._plan(('S02_MEETING', s02), ('S03_WARNING', s03)),\n"
        "       v2.audio_events_v2(stamped)]\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1
