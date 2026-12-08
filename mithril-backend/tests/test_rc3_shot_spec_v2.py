"""SA-P4 P4-F.d-1: the shot spec of a stamped graph (owner decisions QFD-1 to QFD-3).

``rc3_shot_spec.build`` sends a stamped graph to the registered ``shot_spec`` reader, which builds the same spec from the
shot's verified first frame (``walk_v2``). v1's selection is kept (the first-frame cast, the close-up rule, the camera's
subject, the costume as STAGING and LOOK read it, staging's zone descriptions); two things are new, both approved:
- props (QFD-2, D7 A6): hand-held and worn items of visible characters, and loose props in a zone the cast is in; never
  a pocketed or contained item, nor one carried by someone off frame or absent, so ``validate`` drops their references;
- ``movement`` on every cast entry (QFD-3, D6), beside the unchanged ``posture``.
Unstamped graphs are byte-identical (``test_rc3_downstream_golden``). Registered only explicitly. Offline and $0."""

from __future__ import annotations

import ast
import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_shot_spec
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_ledger_v2 import SCENE, ZONES, P, _prop, _stamp
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

THIRD, LEAVER, LATE = "C_THIRD_PRESENT", "C_LEAVER_PRESENT", "C_LATE_PRESENT"
BOTH = [{"entity_id": HOST, "screen": "left", "depth": "fore"}, {"entity_id": VISITOR, "screen": "right", "depth": "mid"}]
ALONE = [{"entity_id": HOST, "screen": "center", "depth": "mid"}]
MS = {"size": "MS", "angle": "eye", "toward": HOST}


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _spec(g: dict, shot_id: str, face_hidden: set | None = None) -> dict | None:
    return rc3_shot_spec.build(_doc((SCENE, g)), shot_id, face_hidden)


def _unmoved(spec: dict | None) -> dict | None:
    """The spec without its QFD-3 ``movement``: what v1 builds when the models agree."""
    if not spec:
        return spec
    out = copy.deepcopy(spec)
    for c in out["visibleCast"]:
        c.pop("movement")
    return out


def _props(spec: dict) -> dict:
    return {p["entityId"]: p["heldBy"] for p in spec["props"]}


# --- props (QFD-2, D7 A6) ---------------------------------------------------------------------------------------------


def _props_scene() -> dict:
    """At SH2's first frame: the host holds a cup, wears a bag, pockets a phone; the visitor put a key in a box that lies
    in view; a third character off frame holds an umbrella; someone who left holds a ring; a book lies in another zone."""
    loose = [_prop("p_cup", "a chipped cup"), _prop("p_bag", "a shoulder bag"), _prop("p_phone", "a phone"),
             _prop("p_key", "a brass key"), _prop("p_box", "a wooden box"), _prop("p_ring", "a silver ring"),
             {**_prop("p_umbrella", "an umbrella"), "zone": "z_hall"}, {**_prop("p_book", "a red book"), "zone": "z_hall"}]
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed"), char(THIRD, "z_hall"), char(LEAVER, "z_bed")], [
        shot("SH1", [ev("pick_up", HOST, target="p_cup", refs=P), ev("pick_up", HOST, target="p_bag", carry="worn", refs=P),
                     ev("pick_up", HOST, target="p_phone", carry="pocket", refs=P),
                     ev("pick_up", VISITOR, target="p_key", refs=P),
                     ev("put_down", VISITOR, target="p_key", to="p_box", refs=P),
                     ev("pick_up", THIRD, target="p_umbrella", refs=P), ev("pick_up", LEAVER, target="p_ring", refs=P),
                     ev("exit", LEAVER, refs=P)], kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", camera=MS, in_frame=BOTH),
    ], props=loose, zones=ZONES)


def test_props_are_what_a_frame_can_show_and_validate_drops_the_rest(registered):
    g = _props_scene()
    stamped, res = _stamp(g)
    assert [i for i in res["reviewItems"] if i.get("kind") == "event"] == []  # every carry change was applied
    first = v2.walk_v2(stamped)[0][1]["props"]
    assert (first["p_phone"]["carry"], first["p_key"]["contained_in"], first["p_ring"]["holder"]) == ("pocket", "p_box",
                                                                                                      LEAVER)
    spec = _spec(stamped, "SH2")
    # Included: in hand, worn, and the box lying in view. Excluded: pocketed, contained (its box is in view), carried
    # off frame, carried by someone absent, and lying in a zone no cast member is in.
    assert _props(spec) == {"p_cup": HOST, "p_bag": HOST, "p_box": None}
    assert set(spec["knownProps"]) == {"p_cup", "p_bag", "p_phone", "p_key", "p_box", "p_ring", "p_umbrella", "p_book"}
    assets = [f"CHAR:{HOST}", f"CHAR:{VISITOR}", *(f"ITEM:{p}" for p in spec["knownProps"])]
    checked = rc3_shot_spec.validate(spec, assets, {a: {"imageRef": a} for a in assets})
    assert {a for a in checked["assetIds"] if a.startswith("ITEM:")} == {"ITEM:p_cup", "ITEM:p_bag", "ITEM:p_box"}
    assert set(checked["dropped"]) == {"ITEM:p_phone", "ITEM:p_key", "ITEM:p_ring", "ITEM:p_umbrella", "ITEM:p_book"}
    # v1 reads staging's own claims: the pocketed phone is held and the key lies loose, so both would be referenced.
    assert {"p_phone", "p_key"} <= set(_props(_spec(g, "SH2")))


@pytest.mark.parametrize("carry,shown", [("hand", True), ("worn", True), ("pocket", False)])
def test_each_carry_is_shown_only_when_a_frame_can_show_it(carry, shown, registered):
    g = graph(SCENE, [char(HOST, "z_bed")], [
        shot("SH1", [ev("pick_up", HOST, target="p_item", carry=carry, refs=P)], kind="scene_change", camera=MS,
             in_frame=ALONE),
        shot("SH2", camera=MS, in_frame=ALONE),
    ], props=[_prop("p_item", "an item")], zones=ZONES)
    stamped, _ = _stamp(g)
    assert ("p_item" in _props(_spec(stamped, "SH2"))) is shown


def test_a_carried_item_follows_its_holder_in_and_out_of_frame(registered):
    stamped, _ = _stamp(_props_scene())
    doc = _doc((SCENE, stamped))
    # The host's items are seen only while the host is in the cast.
    alone = copy.deepcopy(stamped)
    alone["scene"]["shots"][1]["in_frame"] = [{"entity_id": VISITOR}]
    alone["scene"]["shots"][1]["camera"] = {"size": "MS", "angle": "eye", "toward": VISITOR}
    assert _props(rc3_shot_spec.build(_doc((SCENE, alone)), "SH2")) == {"p_box": None}
    assert _props(rc3_shot_spec.build(doc, "SH2")) == {"p_cup": HOST, "p_bag": HOST, "p_box": None}


# --- movement (QFD-3, D6) and the first frame -----------------------------------------------------------------------


def _moving() -> dict:
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed")], [
        shot("SH1", kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", [ev("reblock", None, reason="time_passes", refs=P,
                        characters=[{"entity_id": HOST, "zone": "z_hall", "posture": "standing", "movement": "running"}])],
             kind="time_skip", camera=MS, in_frame=BOTH),
        shot("SH3", kind="continuous", camera=MS, in_frame=BOTH),
        shot("SH4", kind="reaction", camera=MS, in_frame=BOTH),
    ], zones=ZONES)


def test_movement_is_the_first_frame_s_and_posture_is_kept(registered):
    stamped, _ = _stamp(_moving())
    states = v2.walk_v2(stamped)[0]
    seen = {}
    for i, sid in enumerate(("SH1", "SH2", "SH3", "SH4")):
        host = next(c for c in _spec(stamped, sid)["visibleCast"] if c["entityId"] == HOST)
        assert host["movement"] == states[i]["characters"][HOST]["movement"]  # the shot's own first frame
        seen[sid] = (host["posture"], host["movement"], host["zone"])
    # The cut-time reblock moves and starts the run at SH2's first frame; a continuous cut keeps it; a reaction cut ends
    # it (D6). Posture is never replaced by movement.
    assert seen == {"SH1": ("standing", "stationary", "z_bed"), "SH2": ("standing", "running", "z_hall"),
                    "SH3": ("standing", "running", "z_hall"), "SH4": ("standing", "stationary", "z_hall")}
    assert states[3]["characters"][HOST]["movement"] != seen["SH3"][1]  # SH3's end is not its first frame


def test_a_cut_time_reblock_is_already_in_place_at_the_first_frame(registered):
    g = _moving()
    stamped, _ = _stamp(g)
    spec = _spec(stamped, "SH2")
    assert spec["place"]["zone"] == "z_hall" and spec["zones"] == {"z_bed": "the narrow bed", "z_hall": "the short hall"}
    assert {c["entityId"]: c["zone"] for c in spec["visibleCast"]} == {HOST: "z_hall", VISITOR: "z_bed"}
    assert "movement" not in str(_spec(g, "SH2"))  # v1 never gains the field


def _outfits() -> dict:
    return graph(SCENE, [char(HOST, "z_bed", outfit="pyjamas")], [
        shot("SH1", kind="scene_change", camera=MS, in_frame=ALONE),
        shot("SH2", [ev("change_outfit", HOST, refs=P, outfit="day clothes"), ev("sit", HOST, refs=P)], kind="time_skip",
             camera=MS, in_frame=ALONE),
        shot("SH3", [ev("change_outfit", HOST, refs=P, outfit="a raincoat"), ev("stand", HOST, refs=P)], camera=MS,
             in_frame=ALONE),
        shot("SH4", camera=MS, in_frame=ALONE),
    ], zones=ZONES)


def test_the_costume_follows_the_first_frame_as_staging_and_look_read_it(registered):
    stamped, _ = _stamp(_outfits())
    doc = _doc((SCENE, stamped))
    card = {HOST: {"hair": "dark", "costume": "a plain outfit"}}
    expected = {"SH1": {"source": "sheet"}, "SH2": {"source": "event", "label": "day clothes"},
                "SH3": {"source": "event", "label": "day clothes"}, "SH4": {"source": "event", "label": "a raincoat"}}
    for sid, outfit in expected.items():
        assert _spec(stamped, sid)["visibleCast"][0]["outfit"] == outfit, sid
        frame = next(x for x in sg.compile_staging(stamped, sid, {}, sheet_look=True, first_frame=True).splitlines()
                     if x.startswith("In frame"))
        look = sg.look_for_shot(doc, sid, first_frame=True, cards=card)
        if outfit["source"] == "event":
            # STAGING names the outfit and LOOK leaves the sheet costume out: one costume, as the spec says (QF-6).
            assert f"wearing {outfit['label']}" in frame and "a plain outfit" not in look, sid
        else:
            assert "wearing" not in frame, sid
    # LOOK also leaves the costume out of SH1, because the walk changes the outfit later in the scene (Q-B2-3b): the
    # spec reads the first frame only, so it keeps the sheet costume for SH1's keyframe.
    assert "a plain outfit" not in sg.look_for_shot(doc, "SH1", first_frame=True, cards=card)


def _framing() -> dict:
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed"), char(THIRD, "z_hall"), char(LATE, None,
                                                                                                    present=False)], [
        shot("SH1", kind="scene_change", camera={"size": "CU", "angle": "low", "toward": VISITOR}, in_frame=BOTH),
        shot("SH2", camera={"size": "MS", "angle": "eye", "toward": THIRD}, in_frame=ALONE),
        shot("SH3", [ev("enter", LATE, to="z_bed", refs=P)], camera=MS,
             in_frame=[*ALONE, {"entity_id": LATE, "screen": "right", "depth": "back"}]),
        shot("SH4", camera=MS, in_frame=[*ALONE, {"entity_id": LATE, "screen": "right", "depth": "back"}]),
    ], props=[{**_prop("p_book", "a red book"), "zone": "z_hall"}], zones=ZONES)


def test_close_ups_the_camera_s_subject_and_arrivals_follow_v1_s_rules(registered):
    stamped, _ = _stamp(_framing())
    cast = {sid: [(c["entityId"], c.get("subjectOnly", False)) for c in _spec(stamped, sid)["visibleCast"]]
            for sid in ("SH1", "SH2", "SH3", "SH4")}
    assert cast["SH1"] == [(VISITOR, False)]  # a close-up shows only its subject
    assert cast["SH2"] == [(HOST, False), (THIRD, True)]  # the camera's subject, present but not listed
    assert cast["SH3"] == [(HOST, False)]  # arriving during the shot: not in its first frame
    assert cast["SH4"] == [(HOST, False), (LATE, False)]
    subject = _spec(stamped, "SH2")["visibleCast"][1]
    assert (subject["side"], subject["depth"], subject["movement"]) == (None, None, "stationary")
    assert _props(_spec(stamped, "SH2")) == {"p_book": None}  # the subject's zone is shown


def test_a_hidden_face_is_marked_as_in_v1(registered):
    stamped, _ = _stamp(_framing())
    spec = _spec(stamped, "SH2", {THIRD})
    assert [c.get("faceHidden") for c in spec["visibleCast"]] == [None, True]


# --- twin parity ---------------------------------------------------------------------------------------------------------


def _agreeing() -> dict:
    """Everything both models read alike: items in hand, no movement, no cut-time change, sourced events only."""
    return graph(SCENE, [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_bed"), char(THIRD, "z_hall"),
                         char(LATE, None, present=False)], [
        shot("SH1", [ev("pick_up", HOST, target="p_cup", refs=P)], kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", [ev("change_outfit", HOST, refs=P, outfit="a raincoat"), ev("sit", VISITOR, refs=P)],
             camera={"size": "CU", "angle": "low", "toward": VISITOR}, in_frame=BOTH),
        shot("SH3", [ev("hand_over", HOST, target="p_cup", to=VISITOR, refs=P)],
             camera={"size": "WS", "angle": "high", "move": "dolly_in", "toward": THIRD}, in_frame=BOTH),
        shot("SH4", [ev("enter", LATE, to="z_bed", refs=P)], camera=MS,
             in_frame=[*BOTH, {"entity_id": LATE, "screen": "center", "depth": "back"}]),
        shot("SH5", camera=MS, in_frame=[*BOTH, {"entity_id": LATE, "screen": "center", "depth": "back"}]),
    ], props=[{**_prop("p_cup", "a chipped cup")}, _prop("p_vase", "a blue vase"),
              {**_prop("p_book", "a red book"), "zone": "z_hall"}], zones=ZONES)


@pytest.mark.parametrize("face", [None, frozenset({HOST})])
def test_where_both_models_agree_the_specs_are_equal(face, registered):
    g = _agreeing()
    stamped, res = _stamp(g)
    assert [i for i in res["reviewItems"] if i.get("kind") == "event"] == []
    for x in g["scene"]["shots"]:
        v2_spec = _spec(stamped, x["shot_id"], set(face or ()))
        assert {c["movement"] for c in v2_spec["visibleCast"]} == {"stationary"}
        v1_spec = _spec(g, x["shot_id"], set(face or ()))
        # CD-108: the v2 reader reads the stamped entry in ID order (a stored map keeps no key order), v1 in staging's
        # list order; the same props, the same facts about each.
        assert _by_id(_unmoved(v2_spec)) == _by_id(v1_spec), x["shot_id"]


def _by_id(spec: dict) -> dict:
    return {**spec, "props": sorted(spec.get("props") or [], key=lambda p: str(p.get("entityId")))}


def test_ref_twins_differ_only_where_the_approved_rules_say(registered):
    s02, s03, _ = _ref()
    stamped = _doc(("S02_MEETING", s02), ("S03_WARNING", s03))
    plain = _doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03()))
    differences = {}
    for x in [*s02["scene"]["shots"], *s03["scene"]["shots"]]:
        a, b = _unmoved(rc3_shot_spec.build(stamped, x["shot_id"])), rc3_shot_spec.build(plain, x["shot_id"])
        differences[x["shot_id"]] = sorted(k for k in a if a[k] != b[k])
    # SH007, SH009: the verified walk applied SH006's cut-time reblock (D8 R1), so the host is at the door, and the phone
    # is in the worn bag, not lying around (QFD-2). SH012: the changed outfit carried over the boundary (QF-6).
    assert {k: v for k, v in differences.items() if v} == {"SH007": ["place", "props", "visibleCast"],
                                                          "SH009": ["place", "props", "visibleCast"],
                                                          "SH012": ["visibleCast"]}
    for sid in ("SH007", "SH009"):
        spec = rc3_shot_spec.build(stamped, sid)
        assert _props(spec) == {"p_host_bag": HOST} and spec["place"]["zone"] == "z_door"
        assert "I_HOST_PHONE" in _props(rc3_shot_spec.build(plain, sid))
    assert rc3_shot_spec.build(stamped, "SH012")["visibleCast"][0]["outfit"] == {"source": "event", "label": "day clothes"}


# --- fail closed --------------------------------------------------------------------------------------------------------

CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "unknown release": lambda g: g["stamp"]["reader"].__setitem__("release", "sideways"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
    "forged pass-through": lambda g: g["stamp"]["reader"].__setitem__("passthrough", "ENGINE_ERROR"),
    "malformed in_frame": lambda g: g["scene"]["shots"][1].__setitem__("in_frame", HOST),
    "malformed events in an earlier shot": lambda g: g["scene"]["shots"][0].__setitem__("events", "stand"),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamped_graph_fails_closed(corruption, registered):
    stamped, _ = _stamp(_props_scene())
    CORRUPTIONS[corruption](stamped)
    with pytest.raises(sg.StampedGraphError):
        _spec(stamped, "SH2")


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_a_scene_the_engine_did_not_walk_fails_closed(kind, registered, monkeypatch):
    _, _, episode = _ref()
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, episode["scenes"][0]["effectiveExit"], monkeypatch))["graph"]
    with pytest.raises(sg.StampedGraphError, match="shot spec"):
        rc3_shot_spec.build(_doc(("S03_WARNING", unwalked)), "SH010")


def test_without_its_reader_a_stamped_spec_fails_closed_even_with_every_other_reader(monkeypatch):
    stamped, _ = _stamp(_props_scene())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    with pytest.raises(sg.StampedGraphError, match="shot_spec"):
        _spec(stamped, "SH2")
    v2.register_readers([n for n in sorted(v2._READERS) if n != "shot_spec"])
    with pytest.raises(sg.StampedGraphError, match="shot_spec"):
        _spec(stamped, "SH2")


def test_a_direct_call_never_reads_an_unstamped_graph_or_a_missing_shot(registered):
    g = _props_scene()
    stamped, _ = _stamp(g)
    with pytest.raises(sg.StampedGraphError):
        v2.shot_spec_v2(_doc((SCENE, stamped)), "SH_NOT_HERE")
    with pytest.raises(sg.StampedGraphError):
        v2.shot_spec_v2(_doc((SCENE, g)), "SH2")


def test_no_v1_state_body_runs_for_a_stamped_graph(registered, monkeypatch):
    stamped, _ = _stamp(_props_scene())
    expected = _spec(stamped, "SH2")

    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("_shot", "_outfit"):
        monkeypatch.setattr(rc3_shot_spec, internal, forbidden)
    for internal in ("apply_event", "_on_screen"):
        monkeypatch.setattr(sg, internal, forbidden)
    monkeypatch.setitem(sg._V2_READERS, "walk", forbidden)  # the spec reads the walk itself, never through dispatch
    assert _spec(stamped, "SH2") == expected


def test_unstamped_graphs_never_reach_v2(monkeypatch):
    g = _props_scene()
    before = [_spec(g, sid) for sid in ("SH1", "SH2")]

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setattr(sg, "_v2", boom)
    assert [_spec(g, sid) for sid in ("SH1", "SH2")] == before
    assert all("movement" not in c for spec in before for c in spec["visibleCast"])


def test_a_stamp_reads_the_same_after_json(registered):
    stamped, _ = _stamp(_props_scene())
    assert _spec(_roundtrip(stamped), "SH2") == _spec(stamped, "SH2")
    moving, _ = _stamp(_moving())
    assert [_spec(_roundtrip(moving), sid) for sid in ("SH2", "SH4")] == [_spec(moving, sid) for sid in ("SH2", "SH4")]


# --- registration: explicit only ----------------------------------------------------------------------------------------


def test_the_registry_has_the_shot_spec_and_one_reader_alone_opens_nothing_else(monkeypatch):
    assert v2._READERS["shot_spec"] is v2.shot_spec_v2 and len(v2._READERS) == 18  # 18 with CD-105's handoff_facts
    stamped, _ = _stamp(_props_scene())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers(["shot_spec"]) == ["shot_spec"]
    assert _props(_spec(stamped, "SH2")) == {"p_cup": HOST, "p_bag": HOST, "p_box": None}
    for read in (lambda: sg.walk(stamped), lambda: sg.initial_state(stamped)):
        with pytest.raises(sg.StampedGraphError):
            read()


def test_a_fresh_process_registers_nothing_and_a_stamped_spec_fails_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg, app.core.rc3_shot_spec as spec\n"
        "import app.workers.handlers.rc3_frame_generation, app.workers.handlers.rc3_clip_generation\n"
        "from tests import test_rc3_shot_spec_v2 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "stamped, _ = t._stamp(t._props_scene())\n"
        "try:\n"
        "    t._spec(stamped, 'SH2')\n"
        "except sg.StampedGraphError:\n"
        "    pass\n"
        "else:\n"
        "    raise SystemExit('a stamped spec was built without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


def test_rc3_shot_spec_reaches_v2_only_through_the_registry_and_only_for_a_stamped_graph():
    source = Path(rc3_shot_spec.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg" and n.func.attr == "_v2"]
    assert len(calls) == 1 and calls[0].args[0].value == "shot_spec"
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    guard = next(n for n in build.body if isinstance(n, ast.If) and calls[0] in list(ast.walk(n)))
    assert ast.unparse(guard.test) == "sg._stamped(graph)" and isinstance(guard.body[-1], ast.Return)
    v1_body = next(k for k, n in enumerate(build.body) if "_shot(graph, shot_id)" in ast.unparse(n))
    assert build.body.index(guard) < v1_body  # dispatched before any v1 state is computed


def test_the_stamped_spec_does_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "import app.core.rc3_state_v2 as v2\n"
        "from tests import test_rc3_shot_spec_v2 as t\n"
        "v2.register_readers()\n"
        "out = []\n"
        "for scene in (t._props_scene(), t._moving(), t._outfits(), t._framing(), t._agreeing()):\n"
        "    stamped, _ = t._stamp(scene)\n"
        "    out.extend(t._spec(stamped, x['shot_id'], {t.HOST}) for x in scene['scene']['shots'])\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1
