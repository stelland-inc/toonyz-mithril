"""SA-P4 P4-F.a-4: LOOK kept consistent with STAGING (QF-6) and the explicit registration of ``compile_staging``.

QF-6: LOOK leaves the sheet costume out when the verified first frame already has the outfit changed
(``outfitChanged``, carried over a scene boundary) or when the verified walk changes it in this scene (Q-B2-3b,
unchanged). Under ``sheet_look`` STAGING prints the outfit exactly when ``outfitChanged`` is set, so the two blocks
never name two outfits. Registration: nine readers at F.a-4 (17 since F.d-3); ``compile_staging`` is served only after an explicit
``register_readers()`` call (into a monkeypatched registry here); ``check`` cannot be registered; a fresh process
registers nothing. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import copy
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_sheet_cards
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_compile_staging_fa2 import _ref
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_state_v2_readers_b2_3 import CARDS, _doc

# The approved registry: nine readers at P4-F.a-4, eleven since P4-F.b-2 added the two visual-QA checklists, twelve
# since P4-F.c-2b added the episode end state, 13 since P4-F.c-3 added the ledger events, 14 since P4-F.d-1 added
# the shot spec, 15 since P4-F.d-2 added the audio events, 17 since P4-F.d-3 added the vocal and ability events.
# CD-105 added ``handoff_facts`` (the 18th: ``rc3_handoff_carry.facts_for_shot``'s reader).
READERS = ["ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of", "end_state", "episode_end_state",
           "handoff_facts", "initial_state", "keyframe_checklist", "ledger_events", "look_for_shot", "names_for_shot",
           "places_for_shot", "shot_spec", "vocal_events", "walk"]
ALONE = [{"entity_id": HOST}]
ZONES = {"z_bed": "the narrow bed", "z_hall": "the short hall"}
SHEET_COSTUME = f"wearing {CARDS[HOST]['costume']}"  # "wearing pyjamas"


def _look_line(look: str | None, who: str) -> str | None:
    return next((x for x in (look or "").splitlines() if x.startswith(f"{who}:")), None)


def _staging_line(block: str | None, who: str) -> str | None:
    return next((x for x in (block or "").splitlines()
                 if x.startswith(f"In frame: {who} ") or x.startswith(f"In frame: {who},")), None)


def _blocks(stamped: dict, scene_id: str, shot_id: str, first_frame: bool) -> tuple[str | None, str]:
    """LOOK and STAGING as a keyframe or clip with the sheet look on (the only setting that sends LOOK)."""
    look = v2.look_for_shot_v2(_doc(stamped, scene_id), shot_id, first_frame=first_frame, cards=CARDS)
    staging = v2.compile_staging_v2(stamped, shot_id, {}, sheet_look=True, first_frame=first_frame)
    return look, staging


def _one_outfit_everywhere(stamped: dict, scene_id: str) -> int:
    """For every shot, both frame modes and every character both blocks name: LOOK's sheet costume and STAGING's
    outfit are never both printed, and STAGING prints the outfit exactly when the verified first frame has it
    changed. Returns how many pairs were compared."""
    states, _ = v2.walk_v2(stamped)
    compared = 0
    for i, x in enumerate(stamped["scene"]["shots"]):
        for first_frame in (False, True):
            look, staging = _blocks(stamped, scene_id, x["shot_id"], first_frame)
            for cid, c in states[i]["characters"].items():
                in_look, in_staging = _look_line(look, cid), _staging_line(staging, cid)
                if in_look is None or in_staging is None or not c["outfit"]:
                    continue
                compared += 1
                names_outfit = f"wearing {c['outfit']}" in in_staging
                assert not ("wearing " in in_look and names_outfit), (x["shot_id"], first_frame, cid, in_look, in_staging)
                assert names_outfit == bool(c.get("outfitChanged")), (x["shot_id"], first_frame, cid)
    return compared


# --- QF-6: LOOK and STAGING never name two outfits ----------------------------------------------------------------------


def test_the_s02_to_s03_continuous_boundary_no_longer_names_two_outfits():
    s02, s03 = _ref()
    states, _ = v2.walk_v2(s03)
    reader = v2.reader_context(s03)
    assert v2._outfits_changed_in_scene(s03, reader) == set()  # S03 itself changes nothing (Q-B2-3b alone)
    # What B2-3's rule alone printed for S03: the sheet's pyjamas beside STAGING's day clothes.
    assert SHEET_COSTUME in rc3_sheet_cards.look_line(HOST, CARDS[HOST], costume=True)
    for i, x in enumerate(s03["scene"]["shots"]):
        assert states[i]["characters"][HOST]["outfitChanged"] is True  # carried from S02's verified exit
        for first_frame in (False, True):
            look, staging = _blocks(s03, "S03_WARNING", x["shot_id"], first_frame)
            assert _look_line(look, HOST) == f"{HOST}: hair long black; eyes dark.", (x["shot_id"], first_frame)
            assert "wearing day clothes" in _staging_line(staging, HOST)
            # The visitor's outfit never changed: the sheet's costume stays, and STAGING names no outfit.
            if _staging_line(staging, VISITOR) is not None:  # framed (gone from SH012's first frame)
                assert "wearing dark coat" in _look_line(look, VISITOR)
                assert "wearing dark coat" not in _staging_line(staging, VISITOR)
    assert _one_outfit_everywhere(s02, "S02_MEETING") > 0 and _one_outfit_everywhere(s03, "S03_WARNING") > 0


def _single(change: str | None) -> dict:
    """One scene: SH3 changes HOST's outfit (``change`` "sourced" or "unsourced"), or nothing changes (None)."""
    events = {"sourced": [ev("change_outfit", HOST, refs=["P1"], outfit="raincoat")],
              "unsourced": [ev("change_outfit", HOST, outfit="raincoat")], None: []}[change]
    return graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_hall", outfit="dark coat")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("stand", HOST, refs=["P1"])], in_frame=ALONE),
        shot("SH3", events, in_frame=ALONE),
        shot("SH4", in_frame=ALONE),
    ], zones=ZONES)


def _stamp(g: dict, scene_id: str = "S02_MEETING", inherited=None, answers=None, continuous: bool = True,
           release: str = "all"):
    res = v2.evaluate_scene(s.scene_input(g, scene_id, release=release, with_room=False, with_beats=False,
                                          decision_continuous=continuous), inherited, answers=answers)
    return v2.scene_record(g, res)["graph"], res


def test_a_change_within_the_scene_leaves_the_costume_out_before_and_after_it():
    stamped, _ = _stamp(_single("sourced"))
    for shot_id, changed_yet in (("SH1", False), ("SH2", False), ("SH3", False), ("SH4", True)):
        for first_frame in (False, True):
            look, staging = _blocks(stamped, "S02_MEETING", shot_id, first_frame)
            assert "wearing" not in _look_line(look, HOST), (shot_id, first_frame)  # Q-B2-3b: the whole scene
            assert ("wearing raincoat" in _staging_line(staging, HOST)) is changed_yet, (shot_id, first_frame)
            assert "wearing pyjamas" not in _staging_line(staging, HOST)
    assert _one_outfit_everywhere(stamped, "S02_MEETING") > 0


def test_no_change_keeps_the_sheet_costume_and_staging_names_no_outfit():
    stamped, _ = _stamp(_single(None))
    for x in stamped["scene"]["shots"]:
        for first_frame in (False, True):
            look, staging = _blocks(stamped, "S02_MEETING", x["shot_id"], first_frame)
            assert SHEET_COSTUME in _look_line(look, HOST) and "wearing" not in _staging_line(staging, HOST)
    assert _one_outfit_everywhere(stamped, "S02_MEETING") > 0


def _previous_exit(previous: str) -> dict:
    """The verified exit of a scene whose SH3 changes HOST's outfit: ``sourced`` (applied), ``unsourced`` (rejected:
    not a change) or ``owner_accepted`` (the owner applied it, OD-1)."""
    first = _single("unsourced" if previous == "owner_accepted" else previous)
    answers = None
    if previous == "owner_accepted":
        _, res = _stamp(first)
        item = next(i for i in res["reviewItems"] if "OUTFIT_WITHOUT_SOURCE" in i["rules"])
        record = v2.build_answer_record(item, "accept_staged", reason="the owner checked the source",
                                        by={"uid": "owner-1"}, at="2026-11-16T10:00:00Z", direction_digest="d")
        answers = {record["itemId"]: record}
    _, res = _stamp(first, answers=answers)
    return res["effectiveExit"]


def _next_scene(outfit: str) -> dict:
    return graph("S03_WARNING", [char(HOST, "z_bed", outfit=outfit), char(VISITOR, "z_hall", outfit="dark coat")], [
        shot("SH10", kind="scene_change", in_frame=ALONE), shot("SH11", in_frame=ALONE),
    ], zones=ZONES)


@pytest.mark.parametrize("continuous", [True, False])
@pytest.mark.parametrize("previous", ["sourced", "unsourced", "owner_accepted"])
def test_a_first_frame_change_from_the_previous_scene_follows_the_verified_walk(previous, continuous):
    """A scene that inherits its entry (release "none", as REF S03) starts with the previous scene's verified
    ``outfitChanged``, continuous boundary or not: only a change the previous walk applied counts."""
    exit_state = _previous_exit(previous)
    applied = previous != "unsourced"
    outfit = "raincoat" if applied else "pyjamas"
    assert exit_state["characters"][HOST]["outfit"] == outfit
    assert exit_state["characters"][HOST]["outfitChanged"] is applied
    stamped, _ = _stamp(_next_scene(outfit), "S03_WARNING", inherited=exit_state, continuous=continuous,
                        release="none")
    assert v2.walk_v2(stamped)[0][0]["characters"][HOST]["outfitChanged"] is applied
    assert v2._outfits_changed_in_scene(stamped, v2.reader_context(stamped)) == set()
    for x in stamped["scene"]["shots"]:
        for first_frame in (False, True):
            look, staging = _blocks(stamped, "S03_WARNING", x["shot_id"], first_frame)
            assert (SHEET_COSTUME in _look_line(look, HOST)) is not applied, (x["shot_id"], first_frame)
            assert ("wearing raincoat" in _staging_line(staging, HOST)) is applied, (x["shot_id"], first_frame)
    assert _one_outfit_everywhere(stamped, "S03_WARNING") > 0


def test_a_scene_released_from_its_entry_starts_unchanged_and_the_blocks_still_agree():
    """Release "all": the engine starts from staging's entry with ``outfitChanged`` cleared (an engine rule this
    increment does not change), so LOOK keeps the sheet costume and STAGING names no outfit: one outfit, the sheet's."""
    stamped, _ = _stamp(_next_scene("raincoat"), "S03_WARNING", inherited=_previous_exit("sourced"), release="all")
    assert v2.walk_v2(stamped)[0][0]["characters"][HOST]["outfitChanged"] is False
    look, staging = _blocks(stamped, "S03_WARNING", "SH10", True)
    assert SHEET_COSTUME in _look_line(look, HOST) and "wearing" not in _staging_line(staging, HOST)
    assert _one_outfit_everywhere(stamped, "S03_WARNING") > 0


def test_staging_s_own_outfit_flag_is_never_read():
    stamped, _ = _stamp(_single(None))
    claimed = copy.deepcopy(stamped)
    for c in claimed["scene"]["entry"]["characters"]:
        c["outfitChanged"] = True  # the staging reply's claim, outside the verified stamp
    for x in claimed["scene"]["shots"]:
        assert _blocks(claimed, "S02_MEETING", x["shot_id"], True) == _blocks(stamped, "S02_MEETING", x["shot_id"], True)
    assert SHEET_COSTUME in _look_line(_blocks(claimed, "S02_MEETING", "SH4", True)[0], HOST)


def test_malformed_or_unwalked_stamps_still_fail_closed_for_look(monkeypatch):
    _, s03 = _ref()
    broken = copy.deepcopy(s03)
    broken["stamp"]["reader"]["entry"]["characters"][HOST] = "x"
    with pytest.raises(sg.StampedGraphError):
        v2.look_for_shot_v2(_doc(broken, "S03_WARNING"), "SH010", cards=CARDS)
    unwalked = v2.scene_record(s.ref_s03(), _passthrough("ENGINE_ERROR", s.ref_episode()["scenes"][0]["effectiveExit"],
                                                         monkeypatch))["graph"]
    with pytest.raises(sg.StampedGraphError):
        v2.look_for_shot_v2(_doc(unwalked, "S03_WARNING"), "SH010", cards=CARDS)


# --- registration (explicit only) ---------------------------------------------------------------------------------------


def test_the_registry_holds_the_approved_readers_and_never_check():
    assert sorted(v2._READERS) == READERS and len(v2._READERS) == 18
    assert v2._READERS["compile_staging"] is v2.compile_staging_v2
    assert "check" not in v2._READERS
    assert sg._V2_READERS == {}  # the real registry: nothing registered by importing or by any test


def test_compile_staging_is_served_only_after_an_explicit_registration(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    s02, s03 = _ref()
    with pytest.raises(sg.StampedGraphError):
        sg.compile_staging(s03, "SH012", {})
    assert v2.register_readers(["compile_staging"]) == ["compile_staging"]
    assert set(sg._V2_READERS) == {"compile_staging"}
    with pytest.raises(sg.StampedGraphError):
        sg.walk(s03)  # one reader registered alone never opens another

    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations", "_event_sentence"):
        monkeypatch.setattr(sg, internal, forbidden)
    for stamped in (s02, s03):
        for x in stamped["scene"]["shots"]:
            for continuity, sheet_look, first_frame, split_place in ((False,) * 4, (True,) * 4, (True, False, False, True)):
                kw = {"continuity": continuity, "sheet_look": sheet_look, "first_frame": first_frame,
                      "split_place": split_place}
                assert sg.compile_staging(stamped, x["shot_id"], {}, **kw) == \
                    v2.compile_staging_v2(stamped, x["shot_id"], {}, **kw), (x["shot_id"], kw)


def test_register_readers_with_no_names_registers_every_approved_reader(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers() == READERS and sorted(sg._V2_READERS) == READERS


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _direction(s02: dict, s03: dict) -> dict:
    return {"sceneGraphs": {"S02_MEETING": {"graph": s02}, "S03_WARNING": {"graph": s03}}, "sceneGraphDigest": "d",
            "directionDigest": "d", "assets": []}


def test_staging_for_shot_answers_each_shot_from_its_own_graph_after_json(registered):
    s02, s03 = _ref()
    stored = _roundtrip(_direction(s02, s03))
    for stamped in (s02, s03):
        for x in stamped["scene"]["shots"]:
            for first_frame in (False, True):
                kw = {"continuity": True, "sheet_look": True, "first_frame": first_frame}
                assert sg.staging_for_shot(stored, x["shot_id"], {}, **kw) == \
                    v2.compile_staging_v2(stamped, x["shot_id"], {}, **kw), (x["shot_id"], first_frame)
    assert sg.staging_for_shot(stored, "SH999", {}) is None


CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
    "malformed in_frame": lambda g: g["scene"]["shots"][0].__setitem__("in_frame", HOST),
    "malformed events": lambda g: g["scene"]["shots"][0].__setitem__("events", "stand"),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_after_registration_a_bad_stamp_still_fails_closed_and_an_absent_shot_is_none(corruption, registered):
    _, s03 = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    with pytest.raises(sg.StampedGraphError):
        sg.compile_staging(broken, "SH010", {})
    assert sg.compile_staging(broken, "SH999", {}) is None  # absent: None before the stamp is read


def test_a_broken_graph_never_blocks_another_graph_s_shot_or_answers_one_it_holds(registered):
    s02, s03 = _ref()
    broken = copy.deepcopy(s02)
    CORRUPTIONS["malformed entry character"](broken)
    doc = _direction(broken, s03)
    assert sg.staging_for_shot(doc, "SH011", {}) == v2.compile_staging_v2(s03, "SH011", {})  # S02 is asked first
    with pytest.raises(sg.StampedGraphError):
        sg.staging_for_shot(doc, "SH005", {})


def test_after_registration_an_unwalked_scene_still_fails_closed(registered, monkeypatch):
    for kind in ("ROOM_UNAVAILABLE", "ENGINE_ERROR"):
        unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                             monkeypatch))["graph"]
        with pytest.raises(sg.StampedGraphError):
            sg.compile_staging(unwalked, "SH010", {})


def test_unstamped_graphs_never_reach_the_registered_reader(registered, monkeypatch):
    plain = s.ref_s02()
    before = sg.compile_staging(plain, "SH006", {}, continuity=True)

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setitem(registered, "compile_staging", boom)
    assert sg.compile_staging(plain, "SH006", {}, continuity=True) == before  # the v1 body, byte for byte


def test_check_cannot_be_registered_and_still_fails_closed(registered, monkeypatch):
    _, s03 = _ref()
    with pytest.raises(sg.StampedGraphError):
        sg.check(s03, ["SH010"], [])
    monkeypatch.setattr(sg, "_V2_READERS", {})
    with pytest.raises(KeyError):
        v2.register_readers(["check"])
    with pytest.raises(KeyError):
        v2.register_readers(["compile_staging", "check"])
    assert sg._V2_READERS == {}


def test_a_fresh_process_registers_nothing_and_staging_fails_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.workers.handlers.rc3_frame_generation, app.workers.handlers.rc3_clip_generation\n"
        "import app.workers.handlers.rc3_calls, app.core.rc3_sheet_cards\n"
        "from tests import test_rc3_state_v2_compile_staging_fa2 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "s02, s03 = t._ref()\n"
        "doc = {'sceneGraphs': {'S03_WARNING': {'graph': s03}}, 'sceneGraphDigest': 'd', 'directionDigest': 'd'}\n"
        "for read in (lambda: sg.compile_staging(s03, 'SH010', {}), lambda: sg.staging_for_shot(doc, 'SH010', {}),\n"
        "             lambda: sg.look_for_shot(doc, 'SH010', first_frame=True)):\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        continue\n"
        "    raise SystemExit('a stamped graph was served without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)
