"""SA-P4 P4-F.b-2: visual QA's stamp dispatch and the explicit registration of its two v2 readers (QFB-1).

``rc3_visual_qa.keyframe_checklist`` and ``clip_checklist`` send a stamped graph to the ``keyframe_checklist`` /
``clip_checklist`` readers through ``rc3_scene_graph``'s registry, before any v1 state is read; an unstamped graph never
reaches the branch (v1's byte parity: ``test_rc3_visual_qa_golden``). Nothing registers on import: a stamped direction
fails closed until ``register_readers()`` is called (into a monkeypatched registry here). Twelve readers; ``check``
cannot be registered. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import ast
import copy
import itertools
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_state_v2_visual_qa import CORRUPTIONS, STRICT, _doc, _ref, _ref_doc, _twin

READERS = ["ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of", "end_state", "episode_end_state",
           "handoff_facts", "initial_state", "keyframe_checklist", "ledger_events", "look_for_shot", "names_for_shot",
           "places_for_shot", "shot_spec", "vocal_events", "walk"]
V1_ONLY = ("walk", "apply_event", "_event_sentence", "changes_outfit_from_source")


def _forbid_v1_bodies(monkeypatch) -> None:
    """A v1 state body or v1 helper that reads staging's claims must never run on a stamped graph."""
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in V1_ONLY:
        monkeypatch.setattr(sg, internal, forbidden)


def _keyframe_flags():
    for conditions, sheet_look, keyframe_fixes, structured in itertools.product((False, True), repeat=4):
        for extra in ({}, STRICT):
            yield dict(conditions=conditions, sheet_look=sheet_look, keyframe_fixes=keyframe_fixes,
                       structured=structured, **extra)


def _clip_flags():
    for speaker in (None, HOST):
        for timing, conditions, sheet_look in itertools.product((False, True), repeat=3):
            yield speaker, dict(timing=timing, conditions=conditions, sheet_look=sheet_look, lasting=True, abilities=True)


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    assert v2.register_readers() == READERS
    return sg._V2_READERS


# --- the registry -------------------------------------------------------------------------------------------------------


def test_the_registry_holds_the_approved_readers_and_never_check(monkeypatch):
    assert sorted(v2._READERS) == READERS and len(v2._READERS) == 18  # 11 at F.b-2; 12 at F.c-2b; 13 at F.c-3; 14 at F.d-1; 15 at F.d-2; 17 at F.d-3; 18 at CD-105
    assert v2._READERS["keyframe_checklist"] is v2.keyframe_checklist_v2
    assert v2._READERS["clip_checklist"] is v2.clip_checklist_v2
    assert "check" not in v2._READERS
    assert sg._V2_READERS == {}  # the real registry: importing registered nothing
    monkeypatch.setattr(sg, "_V2_READERS", {})
    for names in (["check"], ["keyframe_checklist", "check"]):
        with pytest.raises(KeyError):
            v2.register_readers(names)
    assert sg._V2_READERS == {}  # an unknown name registers nothing


# --- before registration: fail closed, no v1 body -----------------------------------------------------------------------


def test_before_registration_a_stamped_direction_fails_closed_before_any_v1_state_is_read(monkeypatch):
    assert sg._V2_READERS == {}
    _forbid_v1_bodies(monkeypatch)  # an AssertionError here would mean the stamp check came after a v1 read
    doc = _ref_doc()
    for shot_id in ("SH005", "SH010"):
        with pytest.raises(sg.StampedGraphError, match="keyframe_checklist"):
            vq.keyframe_checklist(doc, shot_id, **STRICT)
        with pytest.raises(sg.StampedGraphError, match="clip_checklist"):
            vq.clip_checklist(doc, shot_id, HOST, timing=True)


def test_one_reader_registered_alone_never_opens_the_other(monkeypatch):
    doc = _ref_doc()
    for only, other in (("keyframe_checklist", vq.clip_checklist), ("clip_checklist", vq.keyframe_checklist)):
        monkeypatch.setattr(sg, "_V2_READERS", {})
        v2.register_readers([only])
        served = vq.keyframe_checklist if only == "keyframe_checklist" else vq.clip_checklist
        assert served(doc, "SH011")
        with pytest.raises(sg.StampedGraphError):
            other(doc, "SH011")
        with pytest.raises(sg.StampedGraphError):
            sg.walk(doc["sceneGraphs"]["S03_WARNING"]["graph"])  # the state readers stay closed too


# --- after registration: v2 answers, after a JSON round trip ------------------------------------------------------------


def test_after_registration_every_stamped_shot_is_answered_by_its_v2_reader(registered, monkeypatch):
    _forbid_v1_bodies(monkeypatch)
    doc = _ref_doc()
    stored = _roundtrip(doc)  # as Firestore hands it back
    for g in doc["sceneGraphs"].values():
        for x in g["graph"]["scene"]["shots"]:
            for kw in _keyframe_flags():
                assert vq.keyframe_checklist(stored, x["shot_id"], **kw) == \
                    v2.keyframe_checklist_v2(doc, x["shot_id"], **kw), (x["shot_id"], kw)
            for speaker, kw in _clip_flags():
                assert vq.clip_checklist(stored, x["shot_id"], speaker, **kw) == \
                    v2.clip_checklist_v2(doc, x["shot_id"], speaker, **kw), (x["shot_id"], speaker, kw)


def test_after_registration_v1_s_end_of_clip_defect_is_gone(registered):
    doc = _ref_doc()
    clip = vq.clip_checklist(doc, "SH005", conditions=True)  # through the dispatch
    questions = [i["question"] for i in clip]
    assert f"Does {HOST} wear nightwear throughout the clip?" in questions
    assert not any("day clothes" in q for q in questions)  # never the next shot's first frame
    keyframe = vq.keyframe_checklist(doc, "SH010", sheet_look=True, **STRICT)
    assert not any("pyjamas" in i["question"] for i in keyframe)  # QFB-8, QF-6
    assert not any("obj_door" in i["question"] for i in keyframe + clip)


def test_a_direction_mixing_stamped_and_unstamped_graphs_is_answered_graph_by_graph(registered, monkeypatch):
    plain = s.ref_s02()
    for x in plain["scene"]["shots"]:
        x["in_frame"] = [{"entity_id": HOST}, {"entity_id": VISITOR}]
    _, s03 = _ref()
    mixed = _doc(("S02_MEETING", plain), ("S03_WARNING", s03))
    v1_alone = _doc(("S02_MEETING", plain))
    seen = []
    real = sg._v2
    monkeypatch.setattr(sg, "_v2", lambda name, *a, **k: seen.append(name) or real(name, *a, **k))
    assert vq.keyframe_checklist(mixed, "SH005") == vq.keyframe_checklist(v1_alone, "SH005")  # v1 for S02
    assert vq.clip_checklist(mixed, "SH005") == vq.clip_checklist(v1_alone, "SH005")
    assert seen == []
    assert vq.keyframe_checklist(mixed, "SH011") == v2.keyframe_checklist_v2(mixed, "SH011")  # v2 for S03
    assert vq.clip_checklist(mixed, "SH011") == v2.clip_checklist_v2(mixed, "SH011")
    assert seen == ["keyframe_checklist", "clip_checklist"]


# --- unstamped directions never reach v2 --------------------------------------------------------------------------------


def test_unstamped_directions_never_consult_the_registry(registered, monkeypatch):
    twin = _twin()
    doc = _doc(("S02_MEETING", twin))
    before = {(x["shot_id"], "k"): vq.keyframe_checklist(doc, x["shot_id"], conditions=True, **STRICT)
              for x in twin["scene"]["shots"]}
    before |= {(x["shot_id"], "c"): vq.clip_checklist(doc, x["shot_id"], HOST, timing=True, conditions=True)
               for x in twin["scene"]["shots"]}

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setattr(sg, "_v2", boom)
    for x in twin["scene"]["shots"]:
        assert vq.keyframe_checklist(doc, x["shot_id"], conditions=True, **STRICT) == before[(x["shot_id"], "k")]
        assert vq.clip_checklist(doc, x["shot_id"], HOST, timing=True, conditions=True) == before[(x["shot_id"], "c")]


def test_a_shot_no_current_graph_holds_is_none_before_any_stamp_is_read(registered):
    _, s03 = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS["malformed entry character"](broken)
    doc = _doc(("S03_WARNING", broken))
    assert vq.keyframe_checklist(doc, "SH999") is None and vq.clip_checklist(doc, "SH999") is None
    stale = {**_ref_doc(), "directionDigest": "other"}
    assert vq.keyframe_checklist(stale, "SH010") is None and vq.clip_checklist(stale, "SH010") is None


# --- after registration: bad stamps still fail closed -------------------------------------------------------------------


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_after_registration_a_malformed_or_tampered_stamp_fails_closed(corruption, registered):
    _, s03 = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    doc = _doc(("S03_WARNING", broken))
    with pytest.raises(sg.StampedGraphError):
        vq.keyframe_checklist(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        vq.clip_checklist(doc, "SH010")


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_after_registration_a_scene_the_engine_did_not_walk_fails_closed(kind, registered, monkeypatch):
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                         monkeypatch))["graph"]
    doc = _doc(("S03_WARNING", unwalked))
    with pytest.raises(sg.StampedGraphError):
        vq.keyframe_checklist(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        vq.clip_checklist(doc, "SH010")


# --- production isolation -----------------------------------------------------------------------------------------------


def test_a_fresh_process_registers_nothing_and_both_checklists_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg, app.core.rc3_visual_qa as vq\n"
        "import app.workers.handlers.rc3_frame_generation, app.workers.handlers.rc3_clip_generation\n"
        "import app.workers.handlers.rc3_visual_qa_check, app.core.rc3_sound_plan, app.core.rc3_places\n"
        "from tests import test_rc3_state_v2_visual_qa as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "doc = t._ref_doc()\n"
        "for read in (lambda: vq.keyframe_checklist(doc, 'SH010'), lambda: vq.clip_checklist(doc, 'SH010')):\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        continue\n"
        "    raise SystemExit('a stamped direction was asked about without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


def test_visual_qa_reaches_v2_only_through_the_registry_and_checks_the_stamp_before_any_state_read():
    source = Path(vq.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    for function, reader in (("keyframe_checklist", "keyframe_checklist"), ("clip_checklist", "clip_checklist")):
        body = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function)
        calls = [n for n in ast.walk(body) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg"]
        dispatch = [c for c in calls if c.func.attr == "_v2"]
        assert len(dispatch) == 1 and dispatch[0].args[0].value == reader
        stamped = next(c for c in calls if c.func.attr == "_stamped")
        first_state_read = min(c.lineno for c in calls if c.func.attr == "walk")
        assert stamped.lineno < dispatch[0].lineno < first_state_read
