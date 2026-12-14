"""Hands off the door (``rc3_door_hands_off_enabled``, with S2-A on): a door someone blocks with a foot or their body, by
staging's own words, is worded "foot in the gap, hands off the door" on STAGING's door line, in the 05/06 facts
(``blocked_with``, with the KO rule) and asked in the keyframe check; the STAGING-wins line then covers how a door is
blocked.

- the evidence words (EN and KO), the hand veto, and Korean nouns that only look like 발 / 손 / 몸;
- which block an instrument comes from (the latest one before the shot; an unblock, another door, another person, the
  current shot's own block, an inherited block: none);
- the switch, its needs, and the S2-A context flag;
- the texts (EN line, QA item, KO rule, STAGING-wins) and that the KO rule says the EN line's words;
- on CD-106's neutral fixture (Mina inside, Jun in the corridor; Jun blocks the front door in S03_SH06 and it is still
  blocked at S03_SH07's start), with Jun's S03_SH06 intent set to a foot block: STAGING, the check and the facts; the
  keyframe, 05 and 06 jobs; and with a hand in the intent, or no instrument at all, nothing changes.

The switch off, with S2-A on: ``tests/test_rc3_door_hands_off_off_baseline.py`` (the base's requests, byte for byte).
Offline and $0."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.core import rc3_door_hands_off as ho
from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_step5_request_fixes as fx
from app.core import rc3_visual_qa as vq

FOOT_INTENT = "wedge his shoe into the door gap to stop it closing"
HAND_INTENT = "grab the door edge with one hand and wedge his foot in the gap"
FRONT = "door_front"


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def with_intent(doc: dict, intent: str | None = FOOT_INTENT, shot_id: str = "S03_SH06", who: str = "C_JUN") -> dict:
    """``doc`` with ``who``'s performance intent in ``shot_id`` set to ``intent`` (the stored graph's own field)."""
    for shot in doc["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"]:
        if shot["shot_id"] == shot_id:
            for p in shot.get("performances") or []:
                if p.get("entity_id") == who:
                    p["intent"] = intent
    return doc


def _doc(intent: str | None = FOOT_INTENT) -> dict:
    from tests.test_cd106_shot_facts_off_baseline import scene_doc

    return with_intent(scene_doc(), intent)


def _scene(doc: dict) -> dict:
    return sg._scene(doc["sceneGraphs"]["SCENE_03"]["graph"])


def _index(doc: dict, shot_id: str) -> int:
    return [s["shot_id"] for s in _scene(doc)["shots"]].index(shot_id)


def _read(doc: dict, shot_id: str = "S03_SH07", first_frame: bool = True) -> dict:
    return {"staging": sg.staging_for_shot(doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame,
                                           split_place=True, handoff=True),
            "questions": [i["question"] for i in vq.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True,
                                                                       keyframe_fixes=True)],
            "facts": {f["shot_id"]: f for f in carry.shot_facts(doc, [s["shot_id"] for s in _scene(doc)["shots"]],
                                                                skipped=[])}}


def _on_read(doc: dict, hands_off: bool = True, **kw) -> dict:
    with fx.applied(True, hands_off=hands_off):
        fx.prime(doc)
        return _read(doc, **kw)


# --- the evidence --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("texts, want", [
    (["wedge his shoe into the door gap"], ho.FOOT),
    (["jams a foot in the gap"], ho.FOOT),
    (["her FEET planted in the doorway"], ho.FOOT),
    (["the toe of his boot stops it"], ho.FOOT),
    (["puts her shoulder to the door"], ho.BODY),
    (["leans his whole body into the gap"], ho.BODY),
    (["발로 문을 막는다"], ho.FOOT),
    (["문틈 사이에 구두를 끼워 막는다"], ho.FOOT),
    (["구두 앞코를 문틈에 넣는다"], ho.FOOT),
    (["어깨로 문을 막는다"], ho.BODY),
    (["몸으로 버틴다"], ho.BODY),
    # a hand anywhere: nothing (a hand is part of the block)
    ([HAND_INTENT], None),
    (["holds the handle and keeps a foot in the gap"], None),
    (["foot in the gap", "gripping the edge"], None),
    (["손으로 문을 잡고 발을 끼운다"], None),
    (["문고리를 잡은 채 구두를 끼운다"], None),
    # neither word, or nothing at all
    (["keeps the door from closing"], None),
    (["stops it"], None),
    ([None, "", "   "], None),
    ([], None),
    # Korean nouns that only look like 발 / 손 / 몸 / 다리
    (["발견하고 출발한다, 발소리"], None),
    (["손님이 몸짓으로 다리미를"], None),
    (["handsome, handed down"], None),
    (["footage of a football"], None),
])
def test_classify(texts, want):
    assert ho.classify(texts) == want


def _shot(shot_id: str, events=(), performances=()) -> dict:
    return {"shot_id": shot_id, "events": list(events), "performances": list(performances)}


def _block(verb: str = "block", actor: str = "C_A", target: str = "o_1", detail=None) -> dict:
    return {"verb": verb, "actor": actor, "target": target, "detail": detail}


def _perf(intent: str, who: str = "C_A", cues=()) -> dict:
    return {"entity_id": who, "intent": intent, "nuance_path": [{"cue": c} for c in cues]}


def test_instrument_reads_the_latest_block_before_the_shot():
    scene = {"shots": [_shot("1", [_block()], [_perf("wedges her foot in")]), _shot("2"), _shot("3")]}
    assert ho.instrument(scene, 1, "o_1", "C_A") == ho.FOOT
    assert ho.instrument(scene, 2, "o_1", "C_A") == ho.FOOT
    assert ho.instrument(scene, 0, "o_1", "C_A") is None  # the shot's own block is after its start
    assert ho.instrument(scene, 1, "o_2", "C_A") is None  # another door
    assert ho.instrument(scene, 1, "o_1", "C_B") is None  # another person
    assert ho.instrument(scene, 1, None, "C_A") is None and ho.instrument(scene, 1, "o_1", None) is None
    assert ho.instrument(None, 1, "o_1", "C_A") is None and ho.instrument({}, 1, "o_1", "C_A") is None


def test_instrument_evidence_is_the_blockers_own_words_in_the_blocks_shot():
    detail = {"shots": [_shot("1", [_block(detail="with one shoulder")], [_perf("stays calm")]), _shot("2")]}
    assert ho.instrument(detail, 1, "o_1", "C_A") == ho.BODY
    cue = {"shots": [_shot("1", [_block()], [_perf("stays calm", cues=("his shoe jammed in the gap",))]), _shot("2")]}
    assert ho.instrument(cue, 1, "o_1", "C_A") == ho.FOOT
    other = {"shots": [_shot("1", [_block()], [_perf("stays calm"), _perf("stamps her foot", who="C_B")]), _shot("2")]}
    assert ho.instrument(other, 1, "o_1", "C_A") is None  # someone else's foot is no evidence
    later = {"shots": [_shot("1", [_block()], [_perf("stays calm")]), _shot("2", [], [_perf("withdraws his foot")]),
                       _shot("3")]}
    assert ho.instrument(later, 2, "o_1", "C_A") is None  # only the block's own shot counts


def test_an_unblock_after_the_block_means_the_state_is_not_from_it_and_a_new_block_counts():
    shots = [_shot("1", [_block()], [_perf("wedges a foot in")]), _shot("2", [_block("unblock")]),
             _shot("3", [_block()], [_perf("holds the edge with a hand")]), _shot("4")]
    assert ho.instrument({"shots": shots}, 2, "o_1", "C_A") is None
    assert ho.instrument({"shots": shots}, 3, "o_1", "C_A") is None  # the new block's own words name a hand
    shots[2]["performances"] = [_perf("puts his shoulder to it")]
    assert ho.instrument({"shots": shots}, 3, "o_1", "C_A") == ho.BODY


def test_malformed_shots_and_events_are_skipped():
    scene = {"shots": [_shot("1", [_block(), "x", None]), "not a shot", _shot("2")]}
    scene["shots"][0]["performances"] = [_perf("wedges a foot in"), "x"]
    assert ho.instrument(scene, 3, "o_1", "C_A") == ho.FOOT


# --- the switch and the context ------------------------------------------------------------------------------------------


def _settings(**over) -> SimpleNamespace:
    on = {ho.SWITCH: True, fx.SWITCH: True, "rc3_step45_consistency_enabled": True, "rc3_handoff_carry_enabled": True,
          "rc3_scene_graph_enabled": True}
    return SimpleNamespace(**{**on, **over})


def test_the_switch_acts_only_with_s2a_on():
    assert ho.enabled(_settings()) is True
    for name in vars(_settings()):
        assert ho.enabled(_settings(**{name: False})) is False, name
    assert ho.enabled(SimpleNamespace()) is False
    from app.config import Settings

    assert Settings.model_fields[ho.SWITCH].default is False


def test_the_switch_is_in_no_profile():
    from app.core.rc3_profiles import PROFILES

    assert all(ho.SWITCH not in (profile or {}) for profile in PROFILES.values())


def test_the_context_flag_rides_on_s2a_only():
    assert ho.active() is False
    with fx.applied(True, hands_off=True) as record:
        assert ho.active() is True and fx.active() is True
        assert fx.dropped(record) == []  # never a dropped-state record
    with fx.applied(True) as record:
        assert ho.active() is False and record == {}
    with fx.applied(False, hands_off=True) as record:
        assert record is None and ho.active() is False and fx.active() is False
    assert ho.active() is False


# --- the texts -----------------------------------------------------------------------------------------------------------


def test_the_texts():
    assert ho.clause("Jun", ho.FOOT) == (", blocked by Jun: foot in the gap, hands off the door (Jun's hands touch "
                                         "neither the door, its edge nor its handle)")
    assert ho.clause("Jun", ho.BODY).startswith(", blocked by Jun: body in the gap, hands off the door (")
    assert ho.hands_off_item("Jun", "the front door", ho.FOOT) == (
        "Are Jun's hands off the front door, its edge and its handle, with only a foot in the gap?",
        "redraw with Jun's foot in the gap and both hands off the front door, its edge and its handle")
    assert "only their body in the gap" in ho.hands_off_item("Jun", "the door", ho.BODY)[0]
    assert ho.STAGING_WINS_DOOR.replace(", whether a door is open or how a door is blocked", " or whether a door is open"
                                        ) == carry.STAGING_WINS


def test_the_staging_wins_line_changes_only_while_active_and_said():
    line = "Door is ajar at the start" + ho.clause("Jun", ho.FOOT) + "."
    assert ho.wins_line(line, carry.STAGING_WINS) == carry.STAGING_WINS  # off: always the base, whatever the text
    with fx.applied(True, hands_off=True):
        assert ho.wins_line(line, carry.STAGING_WINS) == ho.STAGING_WINS_DOOR
        assert ho.wins_line("Door is ajar at the start, blocked by Jun.", carry.STAGING_WINS) == carry.STAGING_WINS
        assert ho.wins_line(None, carry.STAGING_WINS) == carry.STAGING_WINS
    with fx.applied(True):
        assert ho.wins_line(line, carry.STAGING_WINS) == carry.STAGING_WINS


def test_in_facts():
    assert ho.in_facts(None) is False and ho.in_facts([]) is False
    assert ho.in_facts([{"start_frame": {"doors": [{"blocked_by": "Jun"}]}, "doors_at_end_of_shot": []}]) is False
    assert ho.in_facts([{"start_frame": {"doors": [{"blocked_with": "foot"}]}}]) is True
    assert ho.in_facts([{"start_frame": {}, "doors_at_end_of_shot": [{"blocked_with": "body"}]}]) is True
    assert ho.in_facts([{"start_frame": {"doors": ["x", None]}}]) is False


def test_the_ko_rule_says_the_en_lines_words():
    from app.prompts import rc3_shot_facts as prompts

    rule = prompts.RC3_FACTS_HANDS_OFF_RULES
    for how in ho.INSTRUMENTS:
        en = ho.clause("X", how).split(": ", 1)[1].split(" (", 1)[0]  # "foot in the gap, hands off the door"
        assert f"'{en}'" in rule, how
        assert f"{how}" in rule
    assert "blocked_with" in rule and ho.FACTS_KEY == "blocked_with"
    for held in ("held ajar", "holds the door", "hand on the door", "grips the handle"):
        assert held in rule
    assert "손이 문, 문의 모서리, 손잡이 어디에도 닿지 않는다" in rule  # = "hands touch neither the door, its edge nor its handle"


def test_the_hands_off_templates():
    from app.prompts import rc3_shot_facts as prompts
    from app.prompts.registry import ALL_PROMPT_TEMPLATES

    assert set(prompts.HANDS_OFF_PROMPTS) == {t.id for t in prompts.DOOR_BLOCK_PROMPTS.values()}
    ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    for base in prompts.DOOR_BLOCK_PROMPTS.values():
        template = prompts.hands_off(base)
        assert template.id == f"{base.id}_handsoff" and template.id in ids
        assert template.version == f"{base.version}.{prompts.HANDS_OFF_VERSION}"
        assert template.render() == base.render() + "\n\n" + prompts.RC3_FACTS_HANDS_OFF_RULES
        assert template.content_hash != base.content_hash and template.model == base.model
    with pytest.raises(KeyError):
        prompts.hands_off(next(iter(prompts.STORYBOARD_FACTS_PROMPTS.values())))


# --- the stamped readers on the neutral fixture --------------------------------------------------------------------------


def _door_line(staging: str) -> str:
    return next(x for x in staging.splitlines() if "at the start" in x and "blocked by" in x)


def test_foot_block_on_staging_the_check_and_the_facts(registered):
    doc = _doc()
    s2a = _on_read(copy.deepcopy(doc), hands_off=False)
    on = _on_read(doc)
    line = _door_line(on["staging"])
    assert line.endswith(ho.clause("Jun", ho.FOOT) + ".")
    assert _door_line(s2a["staging"]).endswith(", blocked by Jun.")
    # every other line of STAGING is S2-A's
    assert [x for x in on["staging"].splitlines() if x != line] == [
        x for x in s2a["staging"].splitlines() if x != _door_line(s2a["staging"])]
    # the check: S2-A's questions, plus one after S2-A's blocking question
    added = [q for q in on["questions"] if q not in s2a["questions"]]
    assert len(added) == 1 and added[0].startswith("Are Jun's hands off ") and "only a foot in the gap" in added[0]
    blocking = next(i for i, q in enumerate(on["questions"]) if q.startswith("Is Jun blocking "))
    assert on["questions"][blocking + 1] == added[0]
    assert [q for q in on["questions"] if q != added[0]] == s2a["questions"]
    # the facts: blocked_with where Jun blocks at a shot's start or end, and nothing else changes
    sh06, sh07 = on["facts"]["S03_SH06"], on["facts"]["S03_SH07"]
    assert all(ho.FACTS_KEY not in d for d in sh06["start_frame"]["doors"])  # open at SH06's start
    assert [d.get(ho.FACTS_KEY) for d in sh06["doors_at_end_of_shot"] if d.get("blocked_by")] == [ho.FOOT]
    assert [d.get(ho.FACTS_KEY) for d in sh07["start_frame"]["doors"] if d.get("blocked_by")] == [ho.FOOT]

    def strip(facts: dict) -> dict:
        out = copy.deepcopy(facts)
        for f in out.values():
            for d in [*(f["start_frame"].get("doors") or []), *(f.get("doors_at_end_of_shot") or [])]:
                d.pop(ho.FACTS_KEY, None)
        return out

    assert strip(on["facts"]) == s2a["facts"]
    assert ho.in_facts(list(on["facts"].values())) and not ho.in_facts(list(s2a["facts"].values()))


def test_the_clip_staging_too(registered):
    doc = _doc()
    on = _on_read(doc, first_frame=False)
    assert _door_line(on["staging"]).endswith(ho.clause("Jun", ho.FOOT) + ".")


@pytest.mark.parametrize("intent", [HAND_INTENT, "intent note 14", None])
def test_a_hand_or_no_instrument_changes_nothing(registered, intent):
    doc = _doc(intent)
    assert _on_read(copy.deepcopy(doc)) == _on_read(doc, hands_off=False)


def test_the_switch_without_s2a_changes_nothing(registered):
    doc = _doc()
    plain = _read(copy.deepcopy(doc))
    with fx.applied(False, hands_off=True):
        assert _read(doc) == plain
    assert ", held by Jun." in plain["staging"] and ho.MARKER not in plain["staging"]


def test_the_stored_graph_is_never_changed(registered):
    doc = _doc()
    frozen = copy.deepcopy(doc)
    _on_read(doc)
    assert doc == frozen


# --- the jobs ------------------------------------------------------------------------------------------------------------


def _switches(monkeypatch, handler, hands_off: bool) -> None:
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", fx.SWITCH):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, ho.SWITCH, hands_off)


async def _keyframe(monkeypatch, shot_id: str, hands_off: bool, intent: str | None = FOOT_INTENT):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import run_keyframe
    from tests.test_cd109_step5_request import _questions as asked_questions
    from tests.test_s2a_request_fixes import chain

    monkeypatch.setattr(handler.settings, fx.SWITCH, True)
    monkeypatch.setattr(handler.settings, ho.SWITCH, hands_off)
    state, asked = await run_keyframe(monkeypatch, shot_id, "demo", on=True,
                                      prepare=lambda state, _h: with_intent(chain(state.runs.direction), intent))
    return state.runs.frame, state.provider.requests[0][0], asked_questions(asked)


@pytest.mark.asyncio
async def test_the_keyframe_of_the_foot_blocked_door(monkeypatch, registered):
    frame, request, asked = await _keyframe(monkeypatch, "S03_SH07", True)
    assert ho.clause("Jun", ho.FOOT) + "." in frame["stagingBlock"]
    assert ho.STAGING_WINS_DOOR in frame["sentPrompt"] and carry.STAGING_WINS not in frame["sentPrompt"]
    assert ho.clause("Jun", ho.FOOT) in request.prompt and ho.STAGING_WINS_DOOR in request.prompt
    assert any(q.startswith("Are Jun's hands off ") for q in asked)
    s2a, s2a_request, s2a_asked = await _keyframe(monkeypatch, "S03_SH07", False)
    assert ", blocked by Jun." in s2a["stagingBlock"] and carry.STAGING_WINS in s2a["sentPrompt"]
    assert s2a_request.prompt == request.prompt.replace(ho.clause("Jun", ho.FOOT), ", blocked by Jun").replace(
        ho.STAGING_WINS_DOOR, carry.STAGING_WINS)
    assert [q for q in asked if not q.startswith("Are Jun's hands off ")] == s2a_asked


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", ["S03_SH02", "S03_SH06", "S03_SH08"])
async def test_a_keyframe_with_no_blocked_door_at_its_start_is_s2as(monkeypatch, registered, shot_id):
    on, on_request, on_asked = await _keyframe(monkeypatch, shot_id, True)
    off, off_request, off_asked = await _keyframe(monkeypatch, shot_id, False)
    assert on["sentPrompt"] == off["sentPrompt"] and on_request.prompt == off_request.prompt and on_asked == off_asked


@pytest.mark.asyncio
async def test_the_keyframe_with_a_hand_in_the_block_is_s2as(monkeypatch, registered):
    on, on_request, on_asked = await _keyframe(monkeypatch, "S03_SH07", True, HAND_INTENT)
    off, off_request, off_asked = await _keyframe(monkeypatch, "S03_SH07", False, HAND_INTENT)
    assert on["sentPrompt"] == off["sentPrompt"] and on_request.prompt == off_request.prompt and on_asked == off_asked


@pytest.mark.asyncio
async def test_the_storyboard_job_takes_the_hands_off_template(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job
    from tests.test_s2a_request_fixes import chain

    sent = {}
    for hands_off in (False, True):
        state = storyboard_job(monkeypatch, ("room",))
        with_intent(chain(state.runs.direction))
        _switches(monkeypatch, handler, hands_off)
        result = await handler.process_rc3_storyboard("sb-1")
        assert result["status"] == "completed", state.queue.failures
        assert len(state.sent) == 1
        sent[hands_off] = state.sent[0]
    assert sent[True]["template"]["id"] == sent[False]["template"]["id"] + "_handsoff"
    assert sent[False]["template"]["id"].endswith("_doorblock")
    facts = {f["shot_id"]: f for f in sent[True]["payload"]["shot_facts"]}
    assert [d.get(ho.FACTS_KEY) for d in facts["S03_SH07"]["start_frame"]["doors"] if d.get("blocked_by")] == [ho.FOOT]
    assert not ho.in_facts(sent[False]["payload"]["shot_facts"])


@pytest.mark.asyncio
async def test_the_storyboard_job_with_no_instrument_keeps_s2as_template(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job
    from tests.test_s2a_request_fixes import chain

    sent = {}
    for hands_off in (False, True):
        state = storyboard_job(monkeypatch, ("room",))
        with_intent(chain(state.runs.direction), HAND_INTENT)
        _switches(monkeypatch, handler, hands_off)
        await handler.process_rc3_storyboard("sb-1")
        sent[hands_off] = state.sent
    assert sent[True] == sent[False]


@pytest.mark.asyncio
@pytest.mark.parametrize("intent, takes", [(FOOT_INTENT, True), (HAND_INTENT, False)])
async def test_the_video_instruction_job(monkeypatch, registered, intent, takes):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job
    from tests.test_s2a_request_fixes import chain

    sent = {}
    for hands_off in (False, True):
        state = video_job(monkeypatch, True, False)
        runs = state.runs
        runs.direction["direction"]["shots"][0]["shot_id"] = "S03_SH07"  # a shot that starts with the door blocked
        runs.storyboard["storyboard"]["frames"][0]["shot_id"] = "S03_SH07"
        runs.frames[0]["shotId"] = "S03_SH07"
        with_intent(chain(runs.direction), intent)
        _switches(monkeypatch, handler, hands_off)
        result = await handler.process_rc3_video_request("plan-1")
        assert result["status"] == "completed", state.queue.failures
        assert len(state.sent) == 1
        sent[hands_off] = state.sent[0]
    if takes:
        assert sent[True]["template"]["id"] == sent[False]["template"]["id"] + "_handsoff"
        assert ho.in_facts(sent[True]["payload"]["shot_facts"])
    else:
        assert sent[True] == sent[False]


@pytest.mark.parametrize("switch", [True, False])
def test_the_fact_gate_reads_the_facts_as_the_keyframe_does(monkeypatch, switch):
    """Its three reads (before 05, the Direction's check, Step 6) run inside S2-A's context with this switch's flag."""
    from contextlib import contextmanager

    import app.config as config
    from app.services import rc4_fact_gate as service

    seen = []
    real = fx.applied

    @contextmanager
    def spy(on, *, hands_off=False):
        seen.append((on, hands_off))
        with real(on, hands_off=hands_off) as record:
            yield record

    monkeypatch.setattr(fx, "applied", spy)
    monkeypatch.setattr(config, "get_settings", lambda: _settings(**{ho.SWITCH: switch}))
    service.storyboard_shots({}, built=None, refused=None, sources=None, frames=None, keyframe_fixes=False)
    service.direction_facts({}, built=None, refused=None, rooms=None, keyframe_fixes=False)
    service.step6_shots({}, {}, None, built=None, refused=None, sources=None, keyframe_fixes=False)
    assert seen == [(True, switch)] * 3
