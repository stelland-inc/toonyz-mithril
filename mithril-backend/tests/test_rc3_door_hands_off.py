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
    # a foot or body in a clause that names the gap, the doorway or wedging it in
    (["wedge his shoe into the door gap"], ho.FOOT),
    (["jams a foot in the gap"], ho.FOOT),
    (["her FEET wedged in the doorway"], ho.FOOT),
    (["jams the toe of his boot into the gap"], ho.FOOT),
    (["wedges his foot into the doorway"], ho.FOOT),  # the wedge form alone (no "in the gap" to fall back on)
    (["jams his shoe into the crack"], ho.FOOT),
    (["wedges his shoulder into the opening"], ho.BODY),
    (["wedges his shoulder into the gap"], ho.BODY),
    (["leans his whole body into the gap"], ho.BODY),
    (["발을 문틈에 끼워 막는다"], ho.FOOT),
    (["문틈 사이에 구두를 끼워 막는다"], ho.FOOT),
    (["구두 앞코를 문틈에 넣는다"], ho.FOOT),
    (["오른발을 문틈에 끼운다"], ho.FOOT),
    (["발을 문틈에 밀어 넣는다"], ho.FOOT),
    (["발로 문틈을 막는다"], ho.FOOT),
    (["foot in the gap"], ho.FOOT),
    (["his shoe jammed in the gap"], ho.FOOT),
    (["Eunho는 발을 문틈에 끼운다"], ho.FOOT),
    (["어깨를 문틈에 넣어 막는다"], ho.BODY),
    (["몸을 문 사이에 끼운다"], ho.BODY),
    # a hand anywhere: nothing (a hand may be part of the block; review H-1)
    ([HAND_INTENT], None),
    (["holds the handle and keeps a foot in the gap"], None),
    (["foot in the gap", "gripping the edge"], None),
    (["holds the door open, his shoe in the gap"], None),
    (["catches the door and wedges his feet in the gap"], None),
    (["pushes the door back, boots in the gap"], None),
    (["two-handed push and a foot in the gap"], None),
    (["thumb on the latch, foot in the gap"], None),
    (["knuckles on the door, foot in the gap"], None),
    (["with a forearm and his foot in the gap"], None),
    (["with his elbow and a foot in the gap"], None),
    (["wrist against the door, shoe in the gap"], None),
    (["손으로 문을 잡고 발을 끼운다"], None),
    (["문고리를 잡은 채 구두를 끼운다"], None),
    (["오른손으로 문을 잡고 발을 끼운다"], None),
    (["왼손으로 문 모서리를 잡고 구두를 끼운다"], None),
    (["손과 발로 문틈을 막는다"], None),
    (["손가락으로 문틈을 막고 발을 끼운다"], None),
    (["손목을 문틈에 대고 발을 끼운다"], None),
    (["팔꿈치로 문틈을 막고 발을 끼운다"], None),
    (["문을 잡고 발을 문틈에 끼운다"], None),
    (["문을 붙잡고 구두를 문틈에 끼운다"], None),
    (["문을 밀며 발을 문틈에 끼운다"], None),
    # re-review H-a: joined verb forms and more hand words
    (["문을 쥔 채 발을 문틈에 끼운다"], None),
    (["문을 꽉 움켜쥔 채 발을 문틈에 끼운다"], None),
    (["문을 당긴 채 발을 문틈에 끼운다"], None),
    (["문을 누른 채 발을 문틈에 끼운다"], None),
    (["문을 민 채 발을 문틈에 끼운다"], None),
    (["문을 붙든 채 발을 문틈에 끼운다"], None),
    (["주먹으로 문을 막고 발을 문틈에 끼운다"], None),
    (["엄지로 문을 받치고 발을 문틈에 끼운다"], None),
    (["핸들을 쥐고 발을 문틈에 끼운다"], None),
    (["레버 위에 두고 발을 문틈에 끼운다"], None),
    (["shoves the door back, foot in the gap"], None),
    (["yanks the door, foot in the gap"], None),
    (["tugs it, foot in the gap"], None),
    (["touches the door, foot in the gap"], None),
    (["knocks, foot in the gap"], None),
    (["clasps it, foot in the gap"], None),
    (["clamps it, foot in the gap"], None),
    (["braces the door, foot in the gap"], None),
    (["props the door, foot in the gap"], None),
    (["gloved, foot in the gap"], None),
    (["a paw on it, foot in the gap"], None),
    (["the doorlever, foot in the gap"], None),
    (["Eunho의hand on the door, foot in the gap"], None),  # re-review L-a: English glued to Korean
    # a foot or body word with no gap in its clause: nothing (review H-2)
    (["keeps the door from closing"], None),
    (["stops it"], None),
    (["taps his foot impatiently and keeps the door from closing"], None),
    (["spins on his heel and stops the door"], None),
    (["shoulders down, he keeps the door from closing"], None),
    (["glances over his shoulder, then stops the door"], None),
    (["body language tense, he stops the door"], None),
    (["puts her shoulder to the door"], None),
    (["shoulders down", "the door stays ajar in a narrow gap"], None),
    (["발로 문을 막는다"], None),
    (["구두로 경고하며 문을 막는다"], None),
    (["다리를 건너 문틈으로 들어간다"], None),
    (["몸이 굳은 채 문을 막는다"], None),
    (["몸을 떨며 문을 막는다"], None),
    # re-review H-b: a foot or body named near a gap is not one in it
    (["taps his foot while watching the gap"], None),
    (["turns his body toward the gap"], None),
    (["body rigid as he stares at the narrowing gap"], None),
    (["kicks off his shoes in the doorway"], None),
    (["steps over the threshold with one foot"], None),
    (["발을 동동 구르며 문틈을 지켜본다"], None),
    (["몸을 떨며 문틈을 막는다"], None),
    (["몸을 돌려 문틈을 본다"], None),
    (["구두로 경고하며 문틈을 막는다"], None),
    (["문틈 쪽으로 한 발 다가선다"], None),
    (["두 사람 사이에서 몸이 굳은 채 문을 막는다"], None),
    # third review H-2: a stance, a stumble or leaning on the jamb is no block
    (["plants his feet in the doorway, scowling"], None),
    (["his shoe sticks at the threshold and he stumbles"], None),
    (["his heel stuck in a crack in the pavement as he turns to the door"], None),
    (["leans his shoulder against the jamb, bored"], None),
    (["rests his hip against the door jamb"], None),
    # third review M-1, L-1: a denied, failed or tried act, or slipping through, is no block
    (["He does not wedge his shoe into the gap; he lets the door close."], None),
    (["fails to wedge his foot into the gap in time"], None),
    (["without his foot in the gap, the door shuts"], None),
    (["tries to jam his foot in the gap"], None),
    (["wedges his body into the gap and slips through"], None),
    (["발을 문틈에 끼우지 않는다"], None),
    (["발을 문틈에 넣으려다 그만둔다"], None),
    (["발로 문틈을 막지 않는다"], None),
    (["몸을 문 사이로 넣어 빠져나간다"], None),
    # third review H-1: more hand words
    (["backhands the door while wedging his shoe into the gap"], None),
    (["barehanded, wedges his shoe into the gap"], None),
    (["raps on the door, wedges his shoe into the gap"], None),
    (["rattles the door and wedges his shoe into the gap"], None),
    (["wrenches the door, wedges his shoe into the gap"], None),
    (["jerks the door back, wedges his shoe into the gap"], None),
    (["hauls the door, wedges his shoe into the gap"], None),
    (["slaps the door, wedges his shoe into the gap"], None),
    (["clings to the door edge, wedges his shoe into the gap"], None),
    (["pries the door wider, wedges his shoe into the gap"], None),
    (["steadies the door edge, wedges his shoe into the gap"], None),
    (["doorpull; wedges his shoe into the gap"], None),
    (["문을 만지며 발을 문틈에 끼운다"], None),
    (["문을 두드리며 발을 문틈에 끼운다"], None),
    (["노크하며 발을 문틈에 끼운다"], None),
    (["노브를 돌리며 발을 문틈에 끼운다"], None),
    (["장갑 낀 채 발을 문틈에 끼운다"], None),
    (["걸쇠를 풀며 발을 문틈에 끼운다"], None),
    (["빗장을 풀며 발을 문틈에 끼운다"], None),
    (["검지로 문을 건드리며 발을 문틈에 끼운다"], None),
    (["문을 끌어 열며 발을 문틈에 끼운다"], None),
    (["문을 비틀어 열며 발을 문틈에 끼운다"], None),
    (["문을 흔들며 발을 문틈에 끼운다"], None),
    ([None, "", "   "], None),
    ([], None),
    ([{"foot": "gap"}, ["shoe in the gap"], 7], None),  # only text is evidence
    # Korean nouns that only look like 발 / 손 / 몸; English words that only start like one
    (["발견하고 출발한다, 발소리"], None),
    (["문틈에서 발견한다"], None),
    (["손님이 몸짓으로 다리미를"], None),
    (["handsome, a handrail"], None),
    (["footage of a football"], None),
])
def test_classify(texts, want):
    assert ho.classify(texts) == want


def test_classify_is_linear_on_long_runs():
    """Third review M-2: no pattern rescans a run of letters from every position (it took 23 s on 40 000 Hangul)."""
    import time

    for text in ("가" * 40000, "1" * 40000, "_" * 40000, "발을문틈에" * 8000, "x" * 40000, "the " * 10000):
        start = time.perf_counter()
        ho.classify([text])
        assert time.perf_counter() - start < 1.0, text[:10]


def _instrument(scene, index, opening_id, actor_id, **kw):
    """``ho.instrument`` with each shot's own events as the applied ones, unless ``applied`` is given."""
    kw.setdefault("applied", lambda shot: shot.get("events") or [])
    return ho.instrument(scene, index, opening_id, actor_id, **kw)


def _shot(shot_id: str, events=(), performances=()) -> dict:
    return {"shot_id": shot_id, "events": list(events), "performances": list(performances)}


def _block(verb: str = "block", actor: str = "C_A", target: str = "o_1", detail=None) -> dict:
    return {"verb": verb, "actor": actor, "target": target, "detail": detail}


def _perf(intent: str, who: str = "C_A", cues=()) -> dict:
    return {"entity_id": who, "intent": intent, "nuance_path": [{"cue": c} for c in cues]}


def test_instrument_reads_the_block_before_the_shot():
    scene = {"shots": [_shot("1", [_block()], [_perf("wedges her foot in the gap")]), _shot("2"), _shot("3")]}
    assert _instrument(scene, 1, "o_1", "C_A") == ho.FOOT
    assert _instrument(scene, 2, "o_1", "C_A") == ho.FOOT
    assert _instrument(scene, 0, "o_1", "C_A") is None  # the shot's own block is after its start
    assert _instrument(scene, -1, "o_1", "C_A") is None
    assert _instrument(scene, 1, "o_2", "C_A") is None  # another door
    assert _instrument(scene, 1, "o_1", "C_B") is None  # another person
    assert _instrument(scene, 1, None, "C_A") is None and _instrument(scene, 1, "o_1", None) is None
    assert _instrument(None, 1, "o_1", "C_A") is None and _instrument({}, 1, "o_1", "C_A") is None


def test_instrument_evidence_is_the_blockers_own_words_in_the_blocks_shot():
    detail = {"shots": [_shot("1", [_block(detail="one shoulder wedged in the gap")], [_perf("stays calm")]),
                        _shot("2")]}
    assert _instrument(detail, 1, "o_1", "C_A") == ho.BODY
    cue = {"shots": [_shot("1", [_block()], [_perf("stays calm", cues=("his shoe jammed in the gap",))]), _shot("2")]}
    assert _instrument(cue, 1, "o_1", "C_A") == ho.FOOT
    other = {"shots": [_shot("1", [_block()], [_perf("stays calm"), _perf("her foot in the gap", who="C_B")]),
                       _shot("2")]}
    assert _instrument(other, 1, "o_1", "C_A") is None  # someone else's foot is no evidence
    later = {"shots": [_shot("1", [_block()], [_perf("stays calm")]),
                       _shot("2", [], [_perf("keeps his foot in the gap")]), _shot("3")]}
    assert _instrument(later, 2, "o_1", "C_A") is None  # only a block's own shot counts


def test_an_unblock_after_the_block_means_the_state_is_not_from_it_and_a_new_block_counts():
    shots = [_shot("1", [_block()], [_perf("wedges a foot in the gap")]), _shot("2", [_block("unblock")]),
             _shot("3", [_block()], [_perf("keeps the edge in a hand")]), _shot("4")]
    assert _instrument({"shots": shots}, 2, "o_1", "C_A") is None
    assert _instrument({"shots": shots}, 3, "o_1", "C_A") is None  # the new block's own words name a hand
    shots[2]["performances"] = [_perf("wedges his shoulder into the gap")]
    assert _instrument({"shots": shots}, 3, "o_1", "C_A") == ho.BODY


def test_every_block_of_the_run_counts_and_a_hand_in_any_vetoes():
    # review M-1: a re-block of the same continuing block does not override an earlier block's hand words
    shots = [_shot("1", [_block()], [_perf("grabs the door edge")]),
             _shot("2", [_block()], [_perf("wedges his foot in the gap")]), _shot("3")]
    assert _instrument({"shots": shots}, 3, "o_1", "C_A") is None
    shots[0]["performances"] = [_perf("stays calm")]
    assert _instrument({"shots": shots}, 3, "o_1", "C_A") == ho.FOOT


def test_any_other_verb_of_the_blocker_on_the_door_ends_the_run():
    # review M-1: after the blocker opens or closes the door, the state is not simply the block's
    for verb in ("open", "close"):
        shots = [_shot("1", [_block()], [_perf("wedges a foot in the gap")]), _shot("2", [_block(verb)]), _shot("3")]
        assert _instrument({"shots": shots}, 1, "o_1", "C_A") == ho.FOOT, verb
        assert _instrument({"shots": shots}, 2, "o_1", "C_A") is None, verb
        assert _instrument({"shots": shots}, 3, "o_1", "C_A") is None, verb
    # the blocker's verb on another door does not
    shots = [_shot("1", [_block()], [_perf("wedges a foot in the gap")]), _shot("2", [_block("close", target="o_2")]),
             _shot("3")]
    assert _instrument({"shots": shots}, 3, "o_1", "C_A") == ho.FOOT


@pytest.mark.parametrize("event", [_block("block", actor="C_B"), _block("unblock", actor="C_B"),
                                   _block("open", actor="C_B"), _block("close", actor=None)])
def test_anyone_elses_event_on_the_door_ends_the_run(event):
    # re-review M-a: C_A's foot in shot 1, someone else's event on the door in shot 2, C_A blocks again in shot 3 with
    # no instrument: the state at shot 4 comes from shot 3's block, whose instrument is unknown
    shots = [_shot("1", [_block()], [_perf("wedges his foot in the gap")]), _shot("2", [event]),
             _shot("3", [_block()], [_perf("stays calm")]), _shot("4")]
    assert _instrument({"shots": shots}, 4, "o_1", "C_A") is None
    assert _instrument({"shots": shots}, 2, "o_1", "C_A") is None


def test_applied_and_resolve():
    shots = [_shot("1", [_block()], [_perf("grabs the door edge")]),
             _shot("2", [_block(target="The Front Door")], [_perf("wedges his foot in the gap")]), _shot("3")]
    resolve = {"o_1": "o_1", "The Front Door": "o_1"}.get
    assert _instrument({"shots": shots}, 3, "o_1", "C_A", resolve=resolve) is None  # both blocks, a hand in one
    # the walk rejected shot 2's block (or it awaits the owner's answer): only shot 1's counts
    applied = lambda shot: [] if shot["shot_id"] == "2" else shot["events"]  # noqa: E731
    assert _instrument({"shots": shots}, 3, "o_1", "C_A", applied=applied, resolve=resolve) is None
    # the walk rejected shot 1's: only shot 2's, named by the door's name
    applied = lambda shot: [] if shot["shot_id"] == "1" else shot["events"]  # noqa: E731
    assert _instrument({"shots": shots}, 3, "o_1", "C_A", applied=applied, resolve=resolve) == ho.FOOT
    assert _instrument({"shots": shots}, 3, "o_1", "C_A", applied=applied) is None  # unresolved: another target


def test_only_text_is_evidence():
    scene = {"shots": [_shot("1", [_block()], [{"entity_id": "C_A", "intent": "stays calm",
                                                 "nuance_path": ["a shoe in the gap", {"cue": "a foot in the gap"}]}]),
                       _shot("2")]}
    assert _instrument(scene, 1, "o_1", "C_A") == ho.FOOT


def test_malformed_shots_and_events_are_skipped():
    scene = {"shots": [_shot("1", [_block(), "x", None]), "not a shot", _shot("2")]}
    scene["shots"][0]["performances"] = [_perf("wedges a foot in the gap"), "x"]
    assert _instrument(scene, 3, "o_1", "C_A") == ho.FOOT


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
    missing = vars(_settings())
    del missing[ho.SWITCH]
    assert ho.enabled(SimpleNamespace(**missing)) is False  # a missing switch counts as off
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
    assert ho.clause("Jun", ho.FOOT) == (", blocked by Jun: foot in the gap, hands off the door (while Jun blocks it, "
                                         "Jun's hands touch neither the door, its edge nor its handle)")
    assert ho.clause("Jun", ho.BODY).startswith(", blocked by Jun: body in the gap, hands off the door (while Jun ")
    assert ho.hands_off_item("Jun", "the front door", ho.FOOT) == (
        "Are Jun's hands off the front door, its edge and its handle?",
        "redraw with Jun's foot in the gap and both hands off the front door, its edge and its handle")
    assert ho.hands_off_item("Jun", "the door", ho.BODY)[1].startswith("redraw with Jun's body in the gap and ")
    assert ho.STAGING_WINS_DOOR.replace(", whether a door is open, how a door is blocked or what touches it",
                                        " or whether a door is open") == carry.STAGING_WINS


def test_the_staging_wins_line_changes_only_while_active_and_said():
    line = "Door is ajar at the start" + ho.clause("Jun", ho.FOOT) + "."
    assert ho.wins_line(line, carry.STAGING_WINS) == carry.STAGING_WINS  # off: always the base, whatever the text
    with fx.applied(True, hands_off=True):
        assert ho.wins_line(line, carry.STAGING_WINS) == ho.STAGING_WINS_DOOR
        assert ho.wins_line("Door is ajar at the start, blocked by Jun.", carry.STAGING_WINS) == carry.STAGING_WINS
        assert ho.wins_line(None, carry.STAGING_WINS) == carry.STAGING_WINS
        # review L-3: only the door line's own words, never "hands off the door" elsewhere in the request
        assert ho.wins_line("Jun: keeps his hands off the door.", carry.STAGING_WINS) == carry.STAGING_WINS
        assert ho.wins_line("Door" + ho.clause("Jun", ho.BODY), carry.STAGING_WINS) == ho.STAGING_WINS_DOOR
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
    # = "(while {name} blocks it,) {name}'s hands touch neither the door, its edge nor its handle" (review L-1: whose hands)
    assert "막고 있는 동안에는 그 인물의 손이 문, 문의 모서리, 손잡이 어디에도 닿지 않는다" in rule
    assert "'문을 막는 몸의 부분이나 방법(손, 발, 어깨)을 새로 정하지 않는다'" in rule
    assert "문을 막는 몸의 부분이나 방법(손, 발, 어깨)을 새로 정하지 " in prompts.RC3_FACTS_DOOR_BLOCK_RULES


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
    assert len(added) == 1 and added[0].startswith("Are Jun's hands off ") and added[0].endswith(", its edge and its handle?")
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


@pytest.mark.asyncio
async def test_the_clip_job_of_the_foot_blocked_door(monkeypatch, registered):
    """Review test gap: the clip job with the switch on (its context flag and its STAGING-wins line)."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, clip_env
    from tests.test_rc3_door_hands_off_off_baseline import _foot

    async def clip(hands_off: bool) -> dict:
        state = clip_env(monkeypatch, "S03_SH07")
        _foot(state.runs.direction)
        for name in DEMO_ON:
            monkeypatch.setattr(handler.settings, name, True)
        _switches(monkeypatch, handler, hands_off)
        monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
        result = await handler.process_rc3_clip("clip-SH1")
        assert result["status"] == "completed", state.queue.failures
        return state.runs.clips["S03_SH07"]

    on, s2a = await clip(True), await clip(False)
    assert ho.clause("Jun", ho.FOOT) + "." in on["stagingBlock"]
    assert ho.STAGING_WINS_DOOR in on["sentPrompt"] and carry.STAGING_WINS not in on["sentPrompt"]
    assert ", blocked by Jun." in s2a["stagingBlock"] and carry.STAGING_WINS in s2a["sentPrompt"]
    assert s2a["sentPrompt"] == on["sentPrompt"].replace(ho.clause("Jun", ho.FOOT), ", blocked by Jun").replace(
        ho.STAGING_WINS_DOOR, carry.STAGING_WINS)


@pytest.mark.asyncio
async def test_the_render_contract_keyframe_takes_its_staging_wins_line_from_wins_line(monkeypatch, registered):
    """Review test gap: with the render contract on, the rules' STAGING-wins line is ``wins_line``'s, on STAGING."""
    from app.config import get_settings
    from app.core import rc4_render_contract
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _fake_places
    from tests.test_rc4_slice4_render_contract_jobs import _draw

    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")  # as test_rc4_fact_gate's ``registered``
    _fake_places(monkeypatch)

    calls, rules = [], []
    real_text = rc4_render_contract.keyframe_text

    def wins(staging, base):
        calls.append((staging, base))
        return "WINS-LINE-UNDER-TEST"

    def text(**kw):
        rules.append(kw.get("rules"))
        return real_text(**kw)

    monkeypatch.setattr(handler.rc3_door_hands_off, "wins_line", wins)
    monkeypatch.setattr(handler.rc4_render_contract, "keyframe_text", text)
    state, _asked, result, _reads, _paid = await _draw(monkeypatch)
    assert result["status"] == "completed", state.queue.failures
    assert rules and all("WINS-LINE-UNDER-TEST" in r for r in rules)
    assert calls and all(base == carry.STAGING_WINS and staging and staging.startswith("STAGING") for staging, base in calls)
    assert "WINS-LINE-UNDER-TEST" in state.runs.frame["sentPrompt"]


def test_the_stamped_reader_asks_only_of_an_ajar_door_and_the_walks_applied_events(registered, monkeypatch):
    """Review M-1 / L-4: ``rc3_state_v2._hands_off_how`` (the readers' one way in) answers only for an ajar door, only
    while active, and only from the events the verified walk applied."""
    from app.core import rc3_state_v2 as v2

    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    index = _index(doc, "S03_SH07")
    assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") is None  # not active
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") == ho.FOOT
        for position in ("open", "closed", None):
            assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", position) is None, position
        assert v2._hands_off_how(graph, reader, index, FRONT, None, "ajar") is None
        seen = []
        real = v2._applied_in

        def applied(ctx, rdr, shot):
            seen.append(shot.get("shot_id"))
            return [] if shot.get("shot_id") == "S03_SH06" else real(ctx, rdr, shot)  # SH06's block not applied

        monkeypatch.setattr(v2, "_applied_in", applied)
        fx.prime(doc)  # D-7: the answer above is kept for the job; priming again starts a fresh walk
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") is None
        assert "S03_SH06" in seen


def test_the_check_item_is_a_soft_opening_question_answered_yes(registered):
    """Mutation (state-v2 L4754): the hands-off item's kind, severity and expected answer."""
    doc = _doc()
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        items = vq.keyframe_checklist(doc, "S03_SH07", conditions=True, sheet_look=True, keyframe_fixes=True)
    item = next(i for i in items if i["question"].startswith("Are Jun's hands off "))
    assert (item["kind"], item["severity"], item["expect"]) == ("opening", vq.SOFT, "yes")
    assert item["correction"].startswith("redraw with Jun's foot in the gap and both hands off ")


def test_a_scene_the_engine_did_not_walk_gets_nothing(registered, monkeypatch):
    """Mutation (state-v2 L3053): no walk context (a passthrough scene): None, never a crash."""
    from app.core import rc3_state_v2 as v2

    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        monkeypatch.setattr(v2, "_rewalk", lambda g: ([], None, None, reader))
        assert v2._hands_off_how(graph, reader, _index(doc, "S03_SH07"), FRONT, "C_JUN", "ajar") is None


def test_the_ko_rule_text_and_version_are_pinned():
    """Mutation (rc3_shot_facts): the KO block's exact text and version (the lockfile test cannot run on the tool's
    unparsed copy). A deliberate change of the text updates this digest and bumps HANDS_OFF_VERSION."""
    import hashlib

    from app.prompts import rc3_shot_facts as prompts

    assert prompts.HANDS_OFF_VERSION == "handsoff-v1"
    assert hashlib.sha256(prompts.RC3_FACTS_HANDS_OFF_RULES.encode()).hexdigest() == (
        "23bb3519670c4c414caca61dccc315df6ffdc7fbc5253cce680d889e3c713749")
    assert prompts.RC3_FACTS_HANDS_OFF_RULES.startswith("## 발이나 몸으로 문을 막는 인물 (shot_facts의 blocked_with)\n- ")


# --- D-6 (owner 2026-12-15): whose words -------------------------------------------------------------------------------

CAST = {"C_A": "Eunho", "C_B": "Mina", "C_K": "강은호", "C_L": "미나"}


@pytest.mark.parametrize("detail, actor, want", [
    # the owner's case: the foot is Mina's, so nothing is said of Eunho's
    ("Mina wedges her foot into the gap while Eunho watches", "C_A", None),
    ("Eunho wedges his foot into the gap while Mina watches", "C_A", ho.FOOT),
    ("Mina wedges her foot into the gap while Eunho watches", "C_B", ho.FOOT),  # the same words, Mina blocking
    # another person's hand or failed act is theirs: it no longer vetoes the blocker's own words
    ("Mina grabs the handle while Eunho wedges his foot into the gap", "C_A", ho.FOOT),
    ("Mina tries to shut the door while Eunho wedges his foot into the gap", "C_A", ho.FOOT),
    ("Mina pushes the door, then Eunho jams his shoulder into the gap", "C_A", ho.BODY),
    # the blocker's own hand still vetoes
    ("Eunho grabs the handle while Mina wedges her foot into the gap", "C_A", None),
    # who cannot be told: unknown, never the blocker by default
    ("wedges a foot into the gap as Mina watches", "C_A", None),  # no subject, someone else named
    ("Eunho wedges Mina's foot into the gap", "C_A", None),  # another person's body part
    ("Eunho jams his shoulder into the gap. She tries to shut it", "C_A", None),  # a pronoun: the subject before it
    # no one else named: the block's own actor, as before
    ("wedges a shoe into the gap", "C_A", ho.FOOT),
    # Korean, and a three-syllable name read without its family name (강은호: 은호)
    ("미나가 발을 문틈에 끼우고 은호는 지켜본다", "C_K", None),
    ("은호가 발을 문틈에 끼우고 미나는 지켜본다", "C_K", ho.FOOT),
    ("은호가 미나의 발을 문틈에 끼운다", "C_K", None),
    ("미나가 문고리를 잡고 은호는 발을 문틈에 끼운다", "C_K", ho.FOOT),
])
def test_the_detail_is_credited_clause_by_clause(detail, actor, want):
    scene = {"shots": [_shot("1", [_block(actor=actor, detail=detail)]), _shot("2")]}
    assert _instrument(scene, 1, "o_1", actor, names=CAST) == want


@pytest.mark.parametrize("intent, want", [
    ("wedges his shoe into the gap while Mina grabs the handle", ho.FOOT),  # the performer's foot, Mina's hand
    ("Mina wedges her foot into the gap", None),  # the performer's own text, but Mina's act
    ("wedges his shoe into the gap beside Mina", ho.FOOT),  # Mina only named, not her body part
])
def test_the_blockers_own_performance_is_theirs_unless_it_names_another_subject(intent, want):
    scene = {"shots": [_shot("1", [_block()], [_perf(intent)]), _shot("2")]}
    assert _instrument(scene, 1, "o_1", "C_A", names={"C_A": "Eunho", "C_B": "Mina"}) == want


def test_without_names_every_clause_is_its_texts_own_person():
    scene = {"shots": [_shot("1", [_block(detail="Mina wedges her foot into the gap while Eunho watches")]),
                       _shot("2")]}
    assert _instrument(scene, 1, "o_1", "C_A") == ho.FOOT
    assert _instrument(scene, 1, "o_1", "C_A", names={}) == ho.FOOT


def test_attribute_keeps_one_persons_clauses_as_written():
    cast = ho.people(CAST)
    assert ho.attribute("jams his foot, firmly, into the gap", "C_A", cast) == [
        ("C_A", "jams his foot, firmly, into the gap")]
    assert ho.attribute("발을 문틈에 끼우고 있다", "C_K", cast) == [("C_K", "발을 문틈에 끼우고 있다")]
    assert ho.attribute("Mina waits. Eunho wedges his foot into the gap", "C_A", cast) == [
        ("C_B", "Mina waits"), ("C_A", ". Eunho wedges his foot into the gap")]
    assert ho.attribute(None, "C_A", cast) == [] and ho.attribute("  ", "C_A", cast) == []


@pytest.mark.parametrize("name, text, named", [
    ("Kang Eunho", "Eunho wedges his foot", True),
    ("Kang Eunho", "Kang Eunho wedges his foot", True),
    ("강은호", "은호가 발을 끼운다", True),
    ("미나", "세미나에서 발을 끼운다", False),  # a word that contains the name
    ("Will", "will wedge his foot", False),  # names are whole and case-sensitive
    ("Will", "Willow wedges a foot", False),
    ("Mina", "Mina's foot", True),
])
def test_a_name_is_read_whole(name, text, named):
    assert ho.names_another(text, "C_X", ho.people({"C_N": name})) is named


def test_people_skips_a_character_without_a_usable_name():
    assert [e for e, *_ in ho.people({"C_A": "Eunho", "C_B": "", "C_C": None, "C_D": 7, "C_E": "  "})] == ["C_A"]
    assert ho.people(None) == []


def test_the_stamped_reader_credits_words_by_the_verified_entrys_names(registered):
    """D-6 through ``rc3_state_v2._hands_off_how``: the names are the verified entry's (Jun, Mina)."""
    from app.core import rc3_state_v2 as v2

    for intent, want in (("Mina wedges her foot into the gap while Jun watches", None),
                         ("Jun wedges his shoe into the gap while Mina watches", ho.FOOT)):
        doc = _doc(intent)
        graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
        with fx.applied(True, hands_off=True):
            fx.prime(doc)
            assert v2._hands_off_how(graph, v2.reader_context(graph), _index(doc, "S03_SH07"), FRONT, "C_JUN",
                                     "ajar") == want, intent


# --- D-7 (owner 2026-12-15): one walk per job --------------------------------------------------------------------------


def _count_hands_off_walks(monkeypatch) -> list[str]:
    """Each ``_rewalk`` that ``_hands_off_how`` makes (the readers' own walks are not counted)."""
    import sys

    from app.core import rc3_state_v2 as v2

    calls: list[str] = []
    real = v2._rewalk

    def rewalk(graph):
        if sys._getframe(1).f_code.co_name == "_hands_off_how":
            calls.append(graph["scene"]["shots"][0]["shot_id"])
        return real(graph)

    monkeypatch.setattr(v2, "_rewalk", rewalk)
    return calls


def test_a_job_walks_the_scene_once_for_every_reader_and_door(registered, monkeypatch):
    """STAGING, the keyframe check and the facts' starts and ends of every shot: one walk for the scene, where each
    blocked ajar door at each call site walked it before."""
    from app.core import rc3_state_v2 as v2

    walks = _count_hands_off_walks(monkeypatch)
    asked = []
    real_how = v2._hands_off_how
    monkeypatch.setattr(v2, "_hands_off_how", lambda *a: asked.append(a[2:]) or real_how(*a))
    on = _on_read(_doc())
    assert len(walks) == 1
    assert len(asked) > 3  # the cache answered the rest
    assert ho.MARKER in on["staging"]  # and the answer is the same as without it
    assert [d.get(ho.FACTS_KEY) for d in on["facts"]["S03_SH07"]["start_frame"]["doors"] if d.get("blocked_by")] == [
        ho.FOOT]
    assert any(q.startswith("Are Jun's hands off ") for q in on["questions"])


def test_the_cached_answers_equal_fresh_ones(registered):
    from app.core import rc3_state_v2 as v2

    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    asks = [(i, FRONT, who, "ajar") for i in range(len(_scene(doc)["shots"]) + 1) for who in ("C_JUN", "C_MINA")]
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        fresh = []
        for ask in asks:
            fx.prime(doc)  # an empty cache before each
            fresh.append(v2._hands_off_how(graph, reader, *ask))
        fx.prime(doc)
        cached = [v2._hands_off_how(graph, reader, *ask) for ask in asks]
        again = [v2._hands_off_how(graph, reader, *ask) for ask in asks]
    assert cached == fresh == again and ho.FOOT in fresh


def test_off_or_not_ajar_walks_nothing(registered, monkeypatch):
    from app.core import rc3_state_v2 as v2

    walks = _count_hands_off_walks(monkeypatch)
    digests = []
    monkeypatch.setattr(v2, "_graph_digest", lambda g: digests.append(1) or "k")
    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    index = _index(doc, "S03_SH07")
    assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") is None  # no fixes at all
    with fx.applied(True, hands_off=False):
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") is None  # S2-A without hands-off
    with fx.applied(True, hands_off=True):
        for position in ("open", "closed", None):
            assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", position) is None
        assert v2._hands_off_how(graph, reader, index, FRONT, None, "ajar") is None
    assert walks == [] and digests == []
    _off = _read(_doc())  # the readers off: no hands-off walk either
    assert walks == [] and digests == []


def test_priming_or_a_changed_graph_walks_again(registered, monkeypatch):
    from app.core import rc3_state_v2 as v2

    walks = _count_hands_off_walks(monkeypatch)
    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    index = _index(doc, "S03_SH07")
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") == ho.FOOT
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") == ho.FOOT
        assert len(walks) == 1
        fx.prime(doc)  # a new direction: the cache starts empty
        assert v2._hands_off_how(graph, reader, index, FRONT, "C_JUN", "ajar") == ho.FOOT
        assert len(walks) == 2
        with_intent(doc, "Mina wedges her foot into the gap while Jun watches")  # the same graph object, changed
        assert v2._hands_off_how(graph, v2.reader_context(graph), index, FRONT, "C_JUN", "ajar") is None
        assert len(walks) == 3  # a changed graph is never answered from a stale walk
    with fx.applied(True, hands_off=True):  # a new job: a new record, a new cache
        fx.prime(doc)
        v2._hands_off_how(graph, v2.reader_context(graph), index, FRONT, "C_JUN", "ajar")
        assert len(walks) == 4


def test_the_cache_lives_in_the_hands_off_record_only():
    assert fx.hands_off_cache() is None
    with fx.applied(False, hands_off=True):
        assert fx.hands_off_cache() is None
    with fx.applied(True):
        assert fx.hands_off_cache() is None
    with fx.applied(True, hands_off=True) as record:
        cache = fx.hands_off_cache()
        assert cache == {} and fx.hands_off_cache() is cache
        cache["k"] = 1
        assert fx.dropped() == []  # never one of A3's transient records
        fx.prime({})
        assert fx.hands_off_cache() == {} and "k" not in fx.hands_off_cache()
        assert record is not None
    assert fx.hands_off_cache() is None


def test_a_name_part_two_characters_share_names_neither():
    cast = ho.people({"C_A": "Kang Eunho", "C_B": "Kang Mina", "C_C": "Jo Wu"})
    assert not ho.names_another("Kang wedges a foot into the gap", "C_X", cast)
    assert ho.names_another("Mina waits", "C_A", cast) and ho.names_another("Eunho waits", "C_B", cast)
    assert ho.names_another("Jo waits", "C_X", cast)  # a two-letter part is a name
    assert ho.attribute("Kang wedges a foot into the gap", "C_A", cast) == [("C_A", "Kang wedges a foot into the gap")]
    assert [e for e, *_ in ho.people({"C_A": "Twin", "C_B": "Twin"})] == []  # the same name twice: neither


def test_only_a_three_syllable_korean_name_loses_its_family_name():
    assert not ho.names_another("ina waits", "C_X", ho.people({"C_N": "Mina"}))
    assert ho.names_another("은호가 기다린다", "C_X", ho.people({"C_N": "강은호"}))
    assert ho.names_another("은호가 기다린다", "C_X", ho.people({"C_N": "강 은호"}))  # spaced: its parts
    assert not ho.names_another("강이 기다린다", "C_X", ho.people({"C_N": "강 은호"}))  # a one-letter part is not


def test_an_unknown_clause_still_vetoes_the_blockers_own_foot():
    """D-6: a hand whose owner cannot be told may be the blocker's: no line."""
    scene = {"shots": [_shot("1", [_block(detail="grabs the handle as Mina watches")],
                             [_perf("wedges his shoe into the gap")]), _shot("2")]}
    assert _instrument(scene, 1, "o_1", "C_A", names={"C_A": "Eunho", "C_B": "Mina"}) is None
    scene["shots"][0]["events"][0]["detail"] = "Mina grabs the handle"  # Mina's own hand: hers
    assert _instrument(scene, 1, "o_1", "C_A", names={"C_A": "Eunho", "C_B": "Mina"}) == ho.FOOT


def test_many_asks_in_a_job_walk_once_and_each_answer_is_worked_out_once(registered, monkeypatch):
    """D-7: the walk is kept for every shot, door and blocker of the scene, and each answer for its own ask."""
    from app.core import rc3_state_v2 as v2

    walks = _count_hands_off_walks(monkeypatch)
    worked = []
    real = ho.instrument
    monkeypatch.setattr(ho, "instrument", lambda *a, **k: worked.append(a[1:4]) or real(*a, **k))
    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = v2.reader_context(graph)
    asks = [(i, FRONT, who, "ajar") for i in range(len(_scene(doc)["shots"]) + 1) for who in ("C_JUN", "C_MINA")]
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        first = [v2._hands_off_how(graph, reader, *ask) for ask in asks]
        again = [v2._hands_off_how(graph, reader, *ask) for ask in asks]
    assert first == again and ho.FOOT in first
    assert len(walks) == 1
    assert len(worked) == len(asks)  # the second round came from the cache


def test_a_malformed_name_fails_closed_and_says_which_reader(registered):
    from app.core import rc3_state_v2 as v2

    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    reader = copy.deepcopy(v2.reader_context(graph))
    reader["entry"]["characters"]["C_JUN"]["name"] = 7
    with fx.applied(True, hands_off=True):
        fx.prime(doc)
        with pytest.raises(v2.StampedGraphError, match=r"^hands off the door: the name of 'C_JUN' is not text: 7$"):
            v2._hands_off_how(graph, reader, _index(doc, "S03_SH07"), FRONT, "C_JUN", "ajar")


@pytest.mark.parametrize("characters, message", [
    (None, "x: the verified entry's characters are malformed"),
    ({"C_A": "Jun"}, "x: character 'C_A' is malformed"),
    ({"C_A": {"name": ["Jun"]}}, "x: the name of 'C_A' is not text: ['Jun']"),
])
def test_entry_names_messages(characters, message):
    from app.core import rc3_state_v2 as v2

    with pytest.raises(v2.StampedGraphError) as err:
        v2._entry_names({"entry": {"characters": characters}}, "x")
    assert str(err.value) == message
    assert v2._entry_names({"entry": {"characters": {"C_A": {"name": "Jun"}, "C_B": {"name": ""}, "C_C": {}}}},
                           "x") == {"C_A": "Jun"}
