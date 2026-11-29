"""Stream C, C-01 (S3-208 part, PC-12): a face the source hides gets no expression asked for or checked.

The input is the existing face-hidden constraint (``rc3_identity.face_hidden_ids``). With
``RC4_HIDDEN_FACE_RULES_ENABLED`` on, the PERFORMANCE block of keyframes and clips gives a face-hidden character
``sg.hidden_face_sentence`` (no lexicon cue, no "Not …" contrast) and neither checklist (v1 or v2) asks an
"expression" question about them. Off, every request and checklist is byte-identical (the committed goldens in
``test_rc3_state_v2_parity`` and ``test_rc3_visual_qa_golden`` cover the builders; the handler snapshots below cover the
sent text). The acceptance measure is the contradiction count over a recorded episode (the structural clones of the
sandbox stagings in ``fixtures/rc4_e1``): off it is above zero, on it is zero. Offline and $0.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from app.core import rc3_identity
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from app.prompts.rc3_performance_lexicon import LEXICON
from tests.test_rc3_state_v2_parity import FIX, _sources

# --- the contradiction measure ------------------------------------------------------------------------------------

_CUES = sorted({n.cues for n in LEXICON.values()} | {n.not_cues for n in LEXICON.values()}, key=len, reverse=True)


def _line_for(block: str | None, who: str) -> str | None:
    for line in (block or "").splitlines()[1:]:
        if line.startswith(f"{who}: "):
            return line
    return None


def performance_contradictions(block: str | None, hidden_names: list[str]) -> list[str]:
    """Every PERFORMANCE line asking a face-hidden character for an expression: a lexicon cue or a "Not …"."""
    out = []
    for who in hidden_names:
        line = _line_for(block, who)
        if line is None:
            continue
        rest = line[len(who) + 2:]
        if " Not " in f" {rest}" or any(c in rest for c in _CUES):
            out.append(line)
    return out


def checklist_contradictions(items: list[dict[str, Any]] | None, hidden_names: list[str]) -> list[str]:
    return [i["question"] for i in items or [] if i["kind"] == "expression"
            and any(f" {w} " in f" {i['question']} " for w in hidden_names)]


def _names(graph: dict[str, Any]) -> dict[str, str]:
    return {c: v.get("name") or c for c, v in sg.initial_state(graph)["characters"].items()}


def _doc(scenes: dict[str, Any]) -> dict[str, Any]:
    return {"sceneGraphs": {sid: {"graph": e.get("graph")} for sid, e in scenes.items() if e.get("graph")},
            "sceneGraphDigest": "d", "directionDigest": "d", "assets": []}


def episode_requests(on: bool) -> dict[str, Any]:
    """Every request part C-01 touches, over the recorded episode, with each performing character face-hidden in turn:
    the keyframe and clip PERFORMANCE blocks and both checklists (identity parts on, so ``face_hidden`` reaches the
    keyframe check as it does today)."""
    out: dict[str, Any] = {}
    for label, scenes in _sources(FIX):
        doc = _doc(scenes)
        for sid, entry in sorted(scenes.items()):
            graph = entry.get("graph")
            if not graph:
                continue
            names = _names(graph)
            performers = sorted({p.get("entity_id") for x in sg._scene(graph).get("shots") or []
                                 for p in x.get("performances") or []} & set(names))
            for hidden in performers:
                fh = {hidden}
                extra = {"face_hidden": fh} if on else {}
                qa = {"no_expression": fh} if on else {}
                for x in sg._scene(graph).get("shots") or []:
                    shot_id = x.get("shot_id")
                    key = f"{label}:{sid}:{shot_id}:{hidden}"
                    out[key] = {
                        "hidden": [names[hidden]],
                        "keyframe": sg.performance_for_shot(doc, shot_id, {}, first_frame=True, **extra),
                        "keyframe_plain": sg.performance_for_shot(doc, shot_id, {}, **extra),
                        "keyframe_qa": vq.keyframe_checklist(doc, shot_id, keyframe_fixes=True, face_hidden=fh, **qa),
                        "clip_qa": vq.clip_checklist(doc, shot_id, conditions=True, **qa),
                    }
    return out


def _count(requests: dict[str, Any]) -> int:
    total = 0
    for r in requests.values():
        total += len(performance_contradictions(r["keyframe"], r["hidden"]))
        total += len(performance_contradictions(r["keyframe_plain"], r["hidden"]))
        total += len(checklist_contradictions(r["keyframe_qa"], r["hidden"]))
        total += len(checklist_contradictions(r["clip_qa"], r["hidden"]))
    return total


def test_the_recorded_episode_has_contradictions_off_and_none_on():
    off, on = episode_requests(False), episode_requests(True)
    assert set(off) == set(on) and len(off) > 100
    assert _count(off) > 0  # PC-12 is measured, not assumed
    assert _count(on) == 0


def test_on_changes_only_the_hidden_characters_lines_and_questions():
    off, on = episode_requests(False), episode_requests(True)
    changed = 0
    for key, r_on in on.items():
        r_off, who = off[key], r_on["hidden"][0]
        for part in ("keyframe", "keyframe_plain"):
            keep = lambda b: [ln for ln in (b or "").splitlines() if not ln.startswith(f"{who}: ")]  # noqa: E731
            assert keep(r_on[part]) == keep(r_off[part]), key
            line = _line_for(r_on[part], who)
            if line is not None:
                assert sg.HIDDEN_FACE_CUE in line
                changed += line != _line_for(r_off[part], who)
        for part in ("keyframe_qa", "clip_qa"):
            strip = lambda items: [  # noqa: E731
                {k: v for k, v in i.items() if k != "id"} for i in items or []
                if not (i["kind"] == "expression" and f" {who} " in f" {i['question']} ")]
            assert strip(r_on[part]) == strip(r_off[part]), key
    assert changed > 0


def test_off_none_and_empty_are_byte_identical_to_the_call_without_the_argument():
    for label, scenes in _sources(FIX):
        doc = _doc(scenes)
        for sid, entry in sorted(scenes.items()):
            graph = entry.get("graph")
            for x in sg._scene(graph).get("shots") or []:
                shot_id = x.get("shot_id")
                for first_frame in (False, True):
                    base = sg.compile_performance(graph, shot_id, {}, first_frame=first_frame)
                    assert sg.compile_performance(graph, shot_id, {}, first_frame=first_frame, face_hidden=None) == base
                    empty = sg.compile_performance(graph, shot_id, {}, first_frame=first_frame, face_hidden=set())
                    assert empty == base
                    assert sg.performance_for_shot(doc, shot_id, {}, first_frame=first_frame,
                                                   face_hidden=set()) == sg.performance_for_shot(
                        doc, shot_id, {}, first_frame=first_frame)
                assert vq.keyframe_checklist(doc, shot_id, no_expression=set()) == vq.keyframe_checklist(doc, shot_id)
                assert vq.clip_checklist(doc, shot_id, no_expression=None) == vq.clip_checklist(doc, shot_id)


def test_a_character_not_in_the_set_keeps_its_cues():
    for _label, scenes in _sources(FIX):
        for _sid, entry in sorted(scenes.items()):
            graph = entry.get("graph")
            for x in sg._scene(graph).get("shots") or []:
                shot_id = x.get("shot_id")
                base = sg.compile_performance(graph, shot_id, {})
                assert sg.compile_performance(graph, shot_id, {}, face_hidden={"C_NOBODY"}) == base


def test_the_hidden_line_keeps_gaze_and_intent_and_drops_cues_and_contrast():
    p = {"entity_id": "C_A", "nuance": "smile.joyful", "intensity": 5, "gaze": "C_B", "intent": "hide the letter."}
    line = sg.hidden_face_sentence(p, {"C_A": "Ana", "C_B": "Bo"})
    assert line == f"Ana: {sg.HIDDEN_FACE_CUE}; looking at Bo. Intent: hide the letter."
    assert sg.hidden_face_sentence({"entity_id": "C_A", "gaze": "o_door"}, {"C_A": "Ana"}) == \
        f"Ana: {sg.HIDDEN_FACE_CUE}."
    assert sg.hidden_face_sentence({"entity_id": "C_A", "gaze": "the window"}, {}) == \
        f"C_A: {sg.HIDDEN_FACE_CUE}; looking at the window."
    assert not any(c in line for c in _CUES)


def test_the_face_hidden_input_is_the_existing_constraint():
    records = {"C_A": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}, "C_B": {"constraints": []}}
    assert rc3_identity.face_hidden_ids(records) == {"C_A"}


def test_the_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields["rc4_hidden_face_rules_enabled"].default is False


# --- v2 (stamped graphs) ------------------------------------------------------------------------------------------

@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    return sg._V2_READERS


def test_v2_reader_drops_the_expression_exactly_as_v1(registered):
    from tests.rc4_e1_support import HOST, VISITOR
    from tests.test_rc3_state_v2_readers_b2_4 import _stamp, _twin

    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    doc_v1 = {"sceneGraphs": {"S": {"graph": twin}}, "sceneGraphDigest": "d", "directionDigest": "d"}
    doc_v2 = {"sceneGraphs": {"S": {"graph": stamped}}, "sceneGraphDigest": "d", "directionDigest": "d"}
    seen = 0
    for x in twin["scene"]["shots"]:
        shot_id = x["shot_id"]
        for hidden in (set(), {HOST}, {VISITOR}, {HOST, VISITOR}):
            for first_frame in (False, True):
                a = sg.compile_performance(stamped, shot_id, {}, first_frame=first_frame, face_hidden=hidden)
                b = sg.compile_performance(twin, shot_id, {}, first_frame=first_frame, face_hidden=hidden)
                assert a == b, (shot_id, hidden, first_frame)
                names = [HOST, VISITOR]
                if hidden:
                    assert not performance_contradictions(a, [n for n in names if n in hidden])
                    seen += sg.HIDDEN_FACE_CUE in (a or "")
            kq = vq.keyframe_checklist(doc_v2, shot_id, face_hidden=hidden, no_expression=hidden)
            cq = vq.clip_checklist(doc_v2, shot_id, no_expression=hidden)
            assert not checklist_contradictions(kq, sorted(hidden)) and not checklist_contradictions(cq, sorted(hidden))
            if not hidden:
                assert kq == vq.keyframe_checklist(doc_v2, shot_id)
                assert cq == vq.clip_checklist(doc_v2, shot_id)
        assert vq.keyframe_checklist(doc_v1, shot_id, no_expression={HOST}) is not None
    assert seen > 0


def test_v2_checklists_without_the_hidden_set_still_ask_the_expression(registered):
    from tests.rc4_e1_support import HOST
    from tests.test_rc3_state_v2_readers_b2_4 import _stamp, _twin

    stamped, _ = _stamp(_twin())
    doc = {"sceneGraphs": {"S": {"graph": stamped}}, "sceneGraphDigest": "d", "directionDigest": "d"}
    asked = [i for x in stamped["scene"]["shots"] for i in vq.keyframe_checklist(doc, x["shot_id"]) or []
             if i["kind"] == "expression" and HOST in i["question"]]
    assert asked  # the measure would otherwise pass vacuously


# --- handler request snapshots ----------------------------------------------------------------------------------

def _perf(eid: str, nuance: str, **kw: Any) -> dict[str, Any]:
    return {"entity_id": eid, "role": "actor", "intent": "", "nuance": nuance, "start_nuance": nuance,
            "end_nuance": nuance, "intensity": 3, "gaze": "", "reacts_to": None, **kw}


def _graph_with(entity: str, nuance: str) -> dict[str, Any]:
    from tests.test_rc3_staging import staging_reply

    graph = staging_reply("SC1", ("SH1", "SH2", "SH3"))
    for x in graph["scene"]["shots"]:
        x["performances"] = [_perf(entity, nuance, intent="keep calm")]
    return graph


@pytest.fixture
def clip_env(monkeypatch):
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from tests import test_rc3_clip_handler as clip_tests

    state = clip_tests.env.__wrapped__(monkeypatch)
    state.runs.direction.update({"directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": {
        "SC1": {"graph": _graph_with("P1", "anger.suppressed"), "violations": [], "error": None}}})
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_performance_enabled", True)
    state.identity_reads = 0

    async def list_identity_records(project_id):
        state.identity_reads += 1
        return {"P1": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}}
    state.runs.list_identity_records = list_identity_records

    async def run(on: bool) -> str:
        monkeypatch.setattr(clip_handler.settings, "rc4_hidden_face_rules_enabled", on)
        await clip_handler.process_rc3_clip("clip-SH1")
        return clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt

    state.run = run
    state.handler = clip_handler
    return state


@pytest.mark.asyncio
async def test_clip_request_off_is_unchanged_and_reads_nothing_new(clip_env):
    off = await clip_env.run(False)
    assert "Mira: clearly jaw clenched, lips pressed thin" in off
    assert clip_env.identity_reads == 0
    again = await clip_env.run(False)
    assert again == off


@pytest.mark.asyncio
async def test_clip_request_on_has_no_expression_for_the_hidden_face(clip_env):
    off = await clip_env.run(False)
    on = await clip_env.run(True)
    assert clip_env.identity_reads == 1
    assert f"Mira: {sg.HIDDEN_FACE_CUE}. Intent: keep calm." in on
    assert not performance_contradictions(on[on.index("PERFORMANCE"):], ["Mira"])
    assert performance_contradictions(off[off.index("PERFORMANCE"):], ["Mira"])
    # Only the PERFORMANCE line differs.
    assert on.replace(_line_for(on[on.index("PERFORMANCE"):], "Mira"), "") == \
        off.replace(_line_for(off[off.index("PERFORMANCE"):], "Mira"), "")


@pytest.mark.asyncio
async def test_clip_identity_parts_reuse_the_one_read(clip_env, monkeypatch):
    monkeypatch.setattr(clip_env.handler.settings, "rc3_identity_assets_enabled", True)
    seen = {}

    async def identity_references(runs, job, project_id, references, **kw):
        seen.update(kw)
        return references, {}
    monkeypatch.setattr(clip_env.handler.rc3_identity_assets, "identity_references", identity_references)
    await clip_env.run(True)
    assert clip_env.identity_reads == 1 and seen["face_hidden"] == {"P1"}
    await clip_env.run(False)
    assert clip_env.identity_reads == 2 and seen["face_hidden"] == {"P1"}


@pytest.mark.asyncio
async def test_clip_check_gets_the_hidden_set_only_when_on(clip_env, monkeypatch):
    monkeypatch.setattr(clip_env.handler.settings, "rc3_visual_qa_enabled", True)
    calls = []

    def clip_checklist(*a, **kw):
        calls.append(kw)
        return None
    monkeypatch.setattr(clip_env.handler.rc3_visual_qa, "clip_checklist", clip_checklist)
    await clip_env.run(False)
    await clip_env.run(True)
    assert "no_expression" not in calls[0] and calls[1]["no_expression"] == {"P1"}


@pytest.fixture
def frame_env(monkeypatch):
    from app.workers.handlers import rc3_frame_generation as frame_handler
    from tests import test_rc3_frame_handler as frame_tests

    state = frame_tests.env.__wrapped__(monkeypatch)
    graph = _graph_with("P1", "smile.joyful")
    state.runs.direction.update({"directionDigest": "dd", "sceneGraphDigest": "dd",
                                 "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}})
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_performance_enabled", True)
    state.identity_reads = 0

    async def list_identity_records(project_id):
        state.identity_reads += 1
        return {"P1": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}}
    state.runs.list_identity_records = list_identity_records

    async def run(on: bool) -> str:
        monkeypatch.setattr(frame_handler.settings, "rc4_hidden_face_rules_enabled", on)
        state.runs.frame = {"order": 0, "status": "queued", "missing": [], "approval": {"imageKey": "x"}}
        await frame_handler.process_rc3_frame("frame-1")
        return state.provider.requests[-1][0].prompt

    state.run = run
    state.handler = frame_handler
    return state


@pytest.mark.asyncio
async def test_frame_request_off_is_unchanged_and_reads_nothing_new(frame_env):
    off = await frame_env.run(False)
    assert "PERFORMANCE (keep exactly):" in off and frame_env.identity_reads == 0
    assert await frame_env.run(False) == off


@pytest.mark.asyncio
async def test_frame_request_on_has_no_expression_for_the_hidden_face(frame_env):
    off = await frame_env.run(False)
    on = await frame_env.run(True)
    block_off, block_on = off[off.index("PERFORMANCE"):], on[on.index("PERFORMANCE"):]
    who = next(ln.split(":")[0] for ln in block_off.splitlines()[1:] if ":" in ln)
    assert performance_contradictions(block_off, [who]) and not performance_contradictions(block_on, [who])
    assert sg.HIDDEN_FACE_CUE in block_on
    assert on.replace(_line_for(block_on, who), "") == off.replace(_line_for(block_off, who), "")


@pytest.mark.asyncio
async def test_frame_with_identity_parts_uses_the_same_face_hidden_set(frame_env, monkeypatch):
    monkeypatch.setattr(frame_env.handler.settings, "rc3_identity_assets_enabled", True)

    async def identity_references(runs, job, project_id, references, **kw):
        return references, {}

    async def style_anchor(runs, project_id):
        return None, None
    monkeypatch.setattr(frame_env.handler.rc3_identity_assets, "identity_references", identity_references)
    monkeypatch.setattr(frame_env.handler.rc3_identity_assets, "style_anchor", style_anchor)
    on = await frame_env.run(True)
    assert frame_env.identity_reads == 1  # the identity parts' read is reused
    assert sg.HIDDEN_FACE_CUE in on


@pytest.mark.asyncio
async def test_frame_check_gets_the_hidden_set_only_when_on(frame_env, monkeypatch):
    monkeypatch.setattr(frame_env.handler.settings, "rc3_visual_qa_enabled", True)
    calls = []

    def keyframe_checklist(*a, **kw):
        calls.append(kw)
        return None
    monkeypatch.setattr(frame_env.handler.rc3_visual_qa, "keyframe_checklist", keyframe_checklist)
    await frame_env.run(False)
    await frame_env.run(True)
    assert "no_expression" not in calls[0] and calls[1]["no_expression"] == {"P1"}


def test_the_measure_is_reproducible_as_a_report():
    """The numbers the step report quotes."""
    off, on = episode_requests(False), episode_requests(True)
    report = {"requests": len(off), "contradictions_off": _count(off), "contradictions_on": _count(on)}
    assert json.loads(json.dumps(report)) == report
    assert copy.deepcopy(report)["contradictions_on"] == 0
