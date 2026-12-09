"""S2-A fix pass (independent review ``docs/audit/s2a-request-fixes-2026-12-09/03-review.md``, NOT READY): one or more
tests per finding, on neutral synthetic scenes (``tests/test_s2a_request_fixes.py``'s garden) and CD-106's neutral
fixture. Each was strict xfail on 273c70d20 (tests first); the fix pass removes the markers.

- H-1: only a description actually carried over the boundary is settled (the previous scene's verified exit, through
  the direction's ``stateChain``), never a prop a ``positions`` scene introduces with its own state;
- H-2: the cut keeps the item's noun phrase and drops only the state; when it cannot do that safely the text is kept
  and recorded as unsettled, never a broken phrase;
- H-3: PERFORMANCE prints the settled description;
- M-1: an inherited momentary condition is dropped with the description's state (a re-stated one keeps both);
- M-2: Korean: no broken text, no figurative phrase dropped; unsure: kept and recorded;
- M-3: the clip's STAGING and check use A2 and A3 with the switch on;
- M-4: the 05/06 facts block says what ``blocked_by`` is, in its own template variant (switch on only);
- L-1: ``unblock`` is worded without hands; L-2: a window (창문) is no door, an unknown wall is not "not shown";
  L-3: the facts record says ``transient: []`` with the switch on and nothing dropped; L-5: a zone view kept gets
  SET_RULE, not the looking-out rule.

Offline and $0."""

from __future__ import annotations

import contextlib
import copy

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import test_s2a_request_fixes as t
from tests.rc4_e1_support import ev


def _fx():
    from app.core import rc3_step5_request_fixes as fx

    return fx


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


@contextlib.contextmanager
def _applied(doc):
    """The fixes for ``doc`` as a job applies them: the context, then the carry map read from the direction."""
    fx = _fx()
    with fx.applied(True) as record:
        fx.prime(doc)
        yield record


# --- H-1 -------------------------------------------------------------------------------------------------------------


def _positions_doc() -> dict:
    """SC_A (all) keeps only the can; SC_B (positions) introduces the radio, blaring, as its own new prop."""
    a = t._scene("SC_A", t.GARDEN, t.GATE, t._garden_cast(), [
        t._shot("A1", [{"entity_id": t.ROSA, "screen": "left", "depth": "mid"}], t.ROSA, kind="scene_change")],
        props=[t._prop("p_can", t.CAN, zone="z_garden")], doors={"o_gate": "open"})
    stamped_a, res_a = t._stamp(a, "SC_A", "all")
    b = t._scene("SC_B", t.GARDEN, t.GATE, t._garden_cast(), [
        t._shot("B1", [{"entity_id": t.ROSA, "screen": "center", "depth": "fore"}], t.ROSA, size="MCU",
                kind="scene_change")],
        props=[t._prop("p_can", t.CAN, zone="z_garden"), t._prop("p_radio", t.RADIO_EN, holder=t.ROSA)],
        doors={"o_gate": "open"})
    stamped_b, _res_b = t._stamp(b, "SC_B", "positions", inherited=res_a["effectiveExit"])
    return t._doc(("SC_A", stamped_a), ("SC_B", stamped_b))


@pytest.mark.xfail(strict=True, reason="H-1 on 273c70d20")
def test_h1_a_prop_a_positions_scene_introduces_keeps_its_state(registered):
    doc = _positions_doc()
    with _applied(doc) as record:
        staging = t._staging(doc, "B1")
    assert t.RADIO_EN in staging and _fx().dropped(record) == []


@pytest.mark.xfail(strict=True, reason="H-1 on 273c70d20")
def test_h1_without_a_state_chain_nothing_is_settled(registered):
    doc = t.garden()["doc"]
    doc.pop("stateChain", None)
    with _applied(doc) as record:
        staging = t._staging(doc, "B4")
    assert t.RADIO_EN in staging and _fx().dropped(record) == []


# --- H-2 -------------------------------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="H-2 on 273c70d20")
@pytest.mark.parametrize("text, settled", [
    ("the fire alarm going off", "the fire alarm"),
    ("a lit up neon sign", "a neon sign"),
    ("a warning light flashing red", "a warning light"),
    ("an LED display glowing", "an LED display"),
    ("a string of Christmas lights flashing", "a string of Christmas lights"),
    ("a smartphone vibrating in a cracked red case", "a smartphone in a cracked red case"),
    ("a phone ringing and a pager flashing", "a phone and a pager"),
])
def test_h2_the_cut_keeps_the_items_noun_phrase(text, settled):
    assert _fx().settle(text)[0] == settled


@pytest.mark.xfail(strict=True, reason="H-2 on 273c70d20")
@pytest.mark.parametrize("text", ["incoming call banner", "a flashing red beacon on the roof",
                                  "a phone ringing tone", "a buzzing"])
def test_h2_a_text_that_cannot_be_cut_safely_is_kept_and_reported(text):
    out, gone, unsettled = _fx().settle_report(text)
    assert (out, gone) == (text, []) and unsettled


# --- H-3 / M-1 -------------------------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="H-3 on 273c70d20")
def test_h3_performance_prints_the_settled_description(registered):
    built = t.garden()
    doc = built["doc"]
    graph = doc["sceneGraphs"]["SC_B"]["graph"]
    shot = next(s for s in graph["scene"]["shots"] if s["shot_id"] == "B4")
    shot["performances"] = [{"entity_id": t.ROSA, "nuance": "calm", "intensity": "slightly", "gaze": "p_radio"}]
    with _applied(doc) as _record:
        texts = [v2.compile_performance_v2(graph, "B4", {}, first_frame=ff) or "" for ff in (False, True)]
    assert texts[0] and all(t.RADIO_EN not in x for x in texts), texts


def _inherited_condition_doc(second_staged: bool) -> dict:
    """SC_A: Tomas's phone ringing (its condition). SC_B restages the phone (``second_staged``) or leaves it out (the
    engine then carries it with its condition)."""
    props_a = [t._prop("p_phone", "a silver phone", holder=t.TOMAS, condition="ringing")]
    a = t._scene("SC_A", t.GARDEN, t.GATE, t._garden_cast(), [
        t._shot("A1", [{"entity_id": t.TOMAS, "screen": "center", "depth": "mid"}], t.TOMAS, kind="scene_change")],
        props=props_a, doors={"o_gate": "open"})
    stamped_a, res_a = t._stamp(a, "SC_A", "all")
    b = t._scene("SC_B", t.GARDEN, t.GATE, t._garden_cast(), [
        t._shot("B1", [{"entity_id": t.TOMAS, "screen": "center", "depth": "fore"}], t.TOMAS, size="MCU",
                kind="scene_change")],
        props=copy.deepcopy(props_a) if second_staged else [], doors={"o_gate": "open"})
    stamped_b, _ = t._stamp(b, "SC_B", "none", inherited=res_a["effectiveExit"])
    return t._doc(("SC_A", stamped_a), ("SC_B", stamped_b))


@pytest.mark.xfail(strict=True, reason="M-1 on 273c70d20")
@pytest.mark.parametrize("second_staged", [False, True])
def test_m1_an_inherited_momentary_condition_is_dropped(registered, second_staged):
    doc = _inherited_condition_doc(second_staged)
    with _applied(doc) as record:
        facts = t._facts(doc)
    assert facts["B1"]["start_frame"]["in_frame"][0]["holding"] == ["a silver phone"]
    assert [(e["prop"], e.get("condition")) for e in _fx().dropped(record)] == [("p_phone", "ringing")]


# --- M-2 -------------------------------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="M-2 on 273c70d20")
@pytest.mark.parametrize("text, settled", [
    ("화면이 깜빡이는 휴대폰", "휴대폰"),
    ("전화벨이 울리는 낡은 전화기", "낡은 전화기"),
    ("불빛이 번쩍이는 경광등", "경광등"),
])
def test_m2_a_signal_subject_goes_with_its_verb(text, settled):
    assert _fx().settle(text)[0] == settled


@pytest.mark.xfail(strict=True, reason="M-2 on 273c70d20")
@pytest.mark.parametrize("text", ["종이 울리는 시계탑", "마음을 울리는 편지"])
def test_m2_an_unknown_subject_or_a_figure_is_kept_and_reported(text):
    out, gone, unsettled = _fx().settle_report(text)
    assert (out, gone) == (text, []) and unsettled


# --- M-3 / L-1: the clip ---------------------------------------------------------------------------------------------


def _chain(doc: dict) -> dict:
    doc["stateChain"] = [{"sceneId": "SCENE_02", "inheritsFrom": None, "timeline": "main"},
                         {"sceneId": "SCENE_03", "inheritsFrom": "SCENE_02", "timeline": "main"}]
    return doc


@pytest.mark.xfail(strict=True, reason="M-3 on 273c70d20")
@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_m3_the_clip_staging_and_check_use_the_fixes(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, clip_env

    state = clip_env(monkeypatch, "S03_SH06")
    _chain(state.runs.direction)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    staging = state.runs.clips["S03_SH06"]["stagingBlock"]
    assert "Jun keeps the front door from closing." in staging and "holds the front door open" not in staging
    assert "screen lit" not in staging


@pytest.mark.xfail(strict=True, reason="M-3 / L-1 on 273c70d20")
def test_m3_l1_the_clip_check_asks_about_blocking(registered):
    from app.core import rc3_visual_qa as vq
    from tests.test_cd106_shot_facts_off_baseline import scene_doc

    doc = _chain(scene_doc())
    with _applied(doc) as _record:
        items = [(i["question"], i.get("correction")) for shot in ("S03_SH06", "S03_SH07")
                 for i in vq.clip_checklist(doc, shot, None) if i.get("kind") == "opening"]
        during = t._facts(doc)["S03_SH07"]["during_shot_after_start_frame"]
    texts = repr(items)
    assert "holding" not in texts and "holds" not in texts and "lets go" not in texts, items
    assert any("blocking" in q for q, _c in items)
    assert during[0] == "Jun stops blocking the front door."


# --- M-4: the 05/06 facts block --------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="M-4 on 273c70d20")
@pytest.mark.asyncio
async def test_m4_the_05_template_says_what_blocked_by_is(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ())
    _chain(state.runs.direction)
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    await handler.process_rc3_storyboard("sb-1")
    template = state.sent[0]["template"]
    assert template["id"].endswith("_blocking") and "blocked_by" in template["text"]


@pytest.mark.xfail(strict=True, reason="M-4 on 273c70d20")
@pytest.mark.asyncio
async def test_m4_the_06_template_says_what_blocked_by_is(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, False, False)
    _chain(state.runs.direction)
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    await handler.process_rc3_video_request("plan-1")
    template = state.sent[0]["template"]
    assert template["id"].endswith("_blocking") and "blocked_by" in template["text"]


# --- L-2 / L-3 / L-5 -------------------------------------------------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="L-2 on 273c70d20")
def test_l2_a_window_is_no_door_and_an_unknown_wall_is_not_hidden():
    fx = _fx()
    windows = {"elements": [{"element": "창문", "identity": "큰 창문", "wall": "far"}]}
    assert fx.door_in_picture(windows, "현관문", None) is False
    unknown = {"elements": [{"element": "door", "identity": "red", "wall": None}]}
    assert fx.door_in_picture(unknown, "door", None) is True


@pytest.mark.xfail(strict=True, reason="L-3 on 273c70d20")
@pytest.mark.asyncio
async def test_l3_the_facts_record_says_nothing_was_dropped(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ())  # no stateChain: nothing is carried, nothing dropped
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    await handler.process_rc3_storyboard("sb-1")
    record = next(w["shotFacts"] for w in state.runs.writes if "shotFacts" in w)
    assert record["transient"] == []


@pytest.mark.xfail(strict=True, reason="L-5 on 273c70d20")
@pytest.mark.asyncio
async def test_l5_a_zone_view_kept_gets_the_set_rule(monkeypatch, registered):
    from app.core import rc3_env_trace, rc3_places
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import run_keyframe

    def prepare(state, handler_):
        _chain(state.runs.direction)
        monkeypatch.setattr(handler_.rc3_env_trace.PictureTrail, "picture",
                            lambda self, asset_id, *a: {"source": rc3_env_trace.ZONE_VIEW})

    monkeypatch.setattr(handler.settings, "rc3_step5_request_fixes_enabled", True)
    state, _asked = await run_keyframe(monkeypatch, "S03_SH02", "demo", on=True, prepare=prepare)
    frame = state.runs.frame
    assert frame["envTrace"]["cd109"]["picture"]["action"] == "kept"
    assert _fx().LOOKING_OUT_SET_RULE not in frame["sentPrompt"] and rc3_places.SET_RULE in frame["sentPrompt"]


def test_the_fixture_shot_facts_still_read_without_the_fixes(registered):
    """Control (passes before and after): outside the context the fixture's facts are CD-106's."""
    from tests.test_cd106_shot_facts_off_baseline import scene_doc

    facts = {f["shot_id"]: f for f in carry.shot_facts(_chain(scene_doc()), ["S03_SH06"], skipped=[])}
    assert "Jun holds the front door open." in facts["S03_SH06"]["during_shot_after_start_frame"]
    assert ev("block", "X")["verb"] == "block"
