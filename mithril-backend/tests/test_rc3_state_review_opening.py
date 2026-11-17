"""RC4 SA-P4 P4-C-7c-3: P4-D replay of a direction that opened on the previous episode.

Owner decisions U-1 (``stateOpening``), U-7, U-8, P-1, P-4 and Q-A to Q-C: replay recomputes the stored opening with the
engine, gives the first main-timeline scene the record and the opening state, carries the opening state to every
later main-timeline scene with no staged scene before it (Q9), keeps side timelines empty, and follows staging's
``decisionContinuous``; ``summary.opening`` is kept as stored once its reproducible fields match the record; anything
else is refused (409 ``opening_invalid``) or fails to reproduce. The directions are staged by C-7c-2's real
``stage_scenes`` and stored as C-7c-4 will store them. Offline and $0: every staging call is a fake."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from tests import test_rc3_state_review_accept as acc
from tests.rc4_e1_support import HOST, graph, shot
from tests.test_rc3_staging_v4_chain import Calls, _direction, _script, _stage
from tests.test_rc3_staging_v4_opening import FLASH, SECOND, _record, _reply
from tests.test_rc3_state_v2_episode_carry import ELSEWHERE_NOW, NO_EVIDENCE, SAME_PLACE_NOW, _with
from tests.test_rc3_state_v2_episode_entry import ZONES, _host, _previous, _visitor
from tests.test_rc3_state_v2_readers import BACKEND

THIRD = {"scene_id": "S03_NEXT", "location_ref": SAME_PLACE_NOW["location_ref"], "time_context": "직후", "beats": []}
AT = "2026-11-17T12:00:00+00:00"


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    """The derived fields read stamped graphs through the v2 readers; the registry is given back after each test."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def part_of(record, **changes):
    """``summary.opening`` as C-7c-4 writes it for a stored opening (U-9): reproducible fields from the record."""
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    return {"status": "ok", "reason": None, "release": opened["release"], "decision": opened["decision"],
            "predecessor": {"projectId": "p0", "runId": "r0", "directionId": "d0"},
            "exitDigest": record["release"]["exitDigest"], "dropped": copy.deepcopy(opened["dropped"]),
            "releasedCount": len(opened["released"]), **changes}


class Opened:
    """A v4 direction staged by C-7c-2 with ``record`` (or none), stored with its chain, codes, summary, derived fields
    and fingerprint, ``stateOpening`` and ``summary.opening``: what C-7c-4's job will write."""

    def __init__(self, scenes, replies, record, timelines=None, part=None):
        self.script = _script(*scenes)
        self.record, self.timelines = record, timelines
        # The direction's shots: a scene whose call fails still has its shots (its reply is never seen).
        staged = {sid: next((r for r in options if not isinstance(r, Exception)), None) or _reply(sid)
                  for sid, options in replies.items()}
        self.records = asyncio.run(_stage(self.script, _direction(**staged), Calls(replies), timelines,
                                          **({"opening": record} if record else {})))
        self.chain = rs.state_chain(self.script, self.records, timelines)
        self.beats = rs.script_beats(self.script)
        self.run = {"script": self.script}
        self.direction = {"shots": [{**x, "scene_id": sid, "asset_ids": [a["asset_id"] for a in acc.ASSETS]}
                                    for sid, r in self.records.items() if (r or {}).get("graph")
                                    for x in sg._scene(r["graph"])["shots"]]}
        self.part = (part_of(record) if record else None) if part is None else part
        fields, left_out = self.recompute(self.records)
        assert left_out == []
        self.doc = {"status": "ready", "direction": self.direction, "directionDigest": acc.DIGEST, "scriptDigest": "s1",
                    "checkErrors": rs.check_errors([], self.records),
                    "stateValidationSummary": rs.summary(self.records, [], None, self.part),
                    "stateChain": self.chain, "sceneGraphs": self.records, **fields,
                    "derivedInputs": self.fingerprint(fields)}
        if record:
            self.doc[rs.OPENING_KEY] = copy.deepcopy(record)

    def recompute(self, records):
        return rc3_derived.derive(run=self.run, direction=self.direction, graphs=records, assets=acc.ASSETS,
                                  inputs={"worldState": None}, flags=acc.OFF)

    def fingerprint(self, fields=None):
        values = {"worldState": None, "assets": acc.ASSETS, "script": self.script, "timelineOverrides": None,
                  "timelineAnchors": None}
        return rc3_derived.derived_inputs(values, acc._statuses(acc.OFF), acc.OFF, fields or {})

    def derivation(self):
        return rs.Derivation(self.fingerprint(), self.recompute)


def _running(first=SAME_PLACE_NOW, kind="continuous"):
    """The host was running at the end of the previous episode, and staging keeps her running."""
    exit_v2 = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    reply = _reply(characters=[_host(movement="running", zone="z_door"), _visitor(zone="z_bed")],
                   shots=[shot("S01_NEXT_SH1", kind=kind)])
    return Opened([first], {"S01_NEXT": [reply, reply]}, _record(first, exit_v2))


def _entry(direction, scene_id="S01_NEXT"):
    return direction.records[scene_id]["graph"]["stamp"]["reader"]["entry"]


def _replay(direction, doc=None, answers=None):
    doc = doc or direction.doc
    opening, _part = rs.opening_of(doc)
    return rs.replay(doc["sceneGraphs"], doc["stateChain"], direction.beats, answers=answers,
                     digest=doc["directionDigest"], opening=opening)


# --- staging and replay agree: episode_none, episode_positions, U-8 ---------------------------------------------------


@pytest.mark.parametrize(("kind", "movement"), [("continuous", "running"), ("cut_in", "stationary")])
def test_episode_none_replays_exactly_and_movement_follows_staging(kind, movement):
    direction = _running(kind=kind)
    assert _entry(direction)["characters"][HOST]["movement"] == movement
    assert rs.changed_scenes(direction.records, _replay(direction)["records"]) == []
    assert rs.self_check(direction.records, direction.chain, direction.beats, opening=direction.record) == []


def test_an_opened_direction_never_replays_without_its_opening():
    """Its stamp is in an episode mode: replayed with no opening (the record removed, or never read), it is refused."""
    direction = _running()
    problems = rs.self_check(direction.records, direction.chain, direction.beats)
    assert problems == ["S01_NEXT: only the first main-timeline scene opens on the episode opening"]


def test_episode_positions_replays_exactly_and_never_inherits_the_previous_movement():
    exit_v2 = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    reply = _reply(characters=[_host(zone="z_door"), _visitor(zone="z_bed")],
                   shots=[shot("S01_NEXT_SH1", kind="continuous")])
    direction = Opened([ELSEWHERE_NOW], {"S01_NEXT": [reply, reply]}, _record(ELSEWHERE_NOW, exit_v2))
    assert direction.records["S01_NEXT"]["graph"]["stamp"]["reader"]["release"] == "episode_positions"
    assert _entry(direction)["characters"][HOST]["movement"] == "stationary"
    assert rs.self_check(direction.records, direction.chain, direction.beats, opening=direction.record) == []


# --- the chain after the opening: Q9, side timelines, the next main scene ---------------------------------------------


@pytest.mark.parametrize("timelines", [None, {"S01_NEXT": {"timeline": "main"}, "S02_NEXT": {"timeline": "main"}}])
def test_q9_a_failed_opening_scene_s_successor_replays_on_the_opening_state(timelines):
    second = _reply("S02_NEXT")
    direction = Opened([SAME_PLACE_NOW, SECOND], {"S01_NEXT": [RuntimeError("failed")], "S02_NEXT": [second, second]},
                       _record(), timelines)
    assert direction.records["S01_NEXT"]["graph"] is None
    assert [link["inheritsFrom"] for link in direction.chain] == [None, None]
    assert rs.self_check(direction.records, direction.chain, direction.beats, opening=direction.record) == []
    assert rs.self_check(direction.records, direction.chain, direction.beats) == ["S02_NEXT"]  # no opening: released


def test_an_unwalked_opening_scene_passes_the_opening_state_on_in_replay():
    reply, second = _reply(), _reply("S02_NEXT")
    record = _record()
    staged = asyncio.run(_stage(_script(SAME_PLACE_NOW, SECOND), _direction(S01_NEXT=reply, S02_NEXT=second),
                                Calls({"S01_NEXT": [reply, reply], "S02_NEXT": [second, second]}), None,
                                opening=record, unavailable=frozenset({SAME_PLACE_NOW["location_ref"]})))
    chain = rs.state_chain(_script(SAME_PLACE_NOW, SECOND), staged)
    assert staged["S01_NEXT"]["graph"]["stamp"]["reader"]["passthrough"] == "ROOM_UNAVAILABLE"
    beats = rs.script_beats(_script(SAME_PLACE_NOW, SECOND))
    assert rs.self_check(staged, chain, beats, opening=record) == []
    assert rs.self_check(staged, chain, beats)[0].startswith("S01_NEXT")


def test_a_side_timeline_never_inherits_the_opening_and_the_next_main_scene_inherits_the_first():
    flash = graph("F01_FLASH", [_host(zone="z_bed")], [shot("F01_FLASH_SH1", kind="scene_change")], zones=ZONES)
    third = _reply("S03_NEXT")
    timelines = {"F01_FLASH": {"timeline": "flashback"}}
    direction = Opened([FLASH, SAME_PLACE_NOW, THIRD],
                       {"F01_FLASH": [flash, flash], "S01_NEXT": [_reply(), _reply()], "S03_NEXT": [third, third]},
                       _record(), timelines)
    assert [(link["sceneId"], link["inheritsFrom"]) for link in direction.chain] == [
        ("F01_FLASH", None), ("S01_NEXT", None), ("S03_NEXT", "S01_NEXT")]
    replayed = _replay(direction)["records"]
    assert rs.changed_scenes(direction.records, replayed) == []
    assert replayed["F01_FLASH"]["graph"]["stamp"]["reader"]["release"] == "all"  # the flashback started empty
    assert _entry(direction, "S03_NEXT") == replayed["S03_NEXT"]["graph"]["stamp"]["reader"]["entry"]


# --- tampering: the record, its scene, the stamp, the summary --------------------------------------------------------


def _tampered():
    direction = _running()
    record = direction.record
    other = _with(record["exit"], lambda e: e["characters"][HOST].update(zone="z_bed"))
    return direction, {
        "a key missing": {rs.OPENING_KEY: {"exit": record["exit"], "release": record["release"]}},
        "an extra key": {rs.OPENING_KEY: {**record, "state": {}}},
        "a tampered exit": {rs.OPENING_KEY: {**record, "exit": {**record["exit"], "stateModel": "v1"}}},
        "a release of another exit": {rs.OPENING_KEY: {**record, "release": v2.episode_release(other, SAME_PLACE_NOW)}},
        "a malformed map": {rs.OPENING_KEY: {**record, "idMap": {HOST: 3}}},
        "an all opening": {rs.OPENING_KEY: _record(NO_EVIDENCE)},
        "an all opening with its own summary": {rs.OPENING_KEY: _record(NO_EVIDENCE),
                                                "summary": part_of(_record(NO_EVIDENCE))},
        "a summary part missing": {"summary": None},
        "a summary that is not ok": {"summary": part_of(record, status="released")},
        "a summary release that is not the record's": {"summary": part_of(record, release="positions")},
        "a summary decision that is not the record's": {"summary": part_of(record, decision="released")},
        "a summary exit digest that is not the record's": {"summary": part_of(record, exitDigest="0" * 20)},
        "a summary released count that is not the record's": {"summary": part_of(record, releasedCount=99)},
        "a summary with an extra dropped ID": {"summary": part_of(
            record, dropped=[{"kind": "character", "id": "C_NOBODY", "reason": "unmapped"}])},
        "an ok summary with no record": {rs.OPENING_KEY: None, "summary": part_of(record)},
        "a carried release with no record": {rs.OPENING_KEY: None,
                                             "summary": {"status": "released", "release": "none"}},
    }


def _apply(direction, change):
    doc = copy.deepcopy(direction.doc)
    if rs.OPENING_KEY in change:
        if change[rs.OPENING_KEY] is None:
            doc.pop(rs.OPENING_KEY)
        else:
            doc[rs.OPENING_KEY] = change[rs.OPENING_KEY]
    if "summary" in change:
        if change["summary"] is None:
            doc["stateValidationSummary"].pop("opening")
        else:
            doc["stateValidationSummary"]["opening"] = change["summary"]
    return doc


@pytest.mark.parametrize("case", sorted(_tampered()[1]))
def test_an_opening_that_cannot_be_read_in_full_is_refused_409(case):
    direction, cases = _tampered()
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        rs.opening_of(_apply(direction, cases[case]))
    assert (refused.value.code, refused.value.status) == ("opening_invalid", 409)


def test_the_dropped_ids_follow_the_engine_and_only_its_unmapped_ones_may_be_called_ambiguous():
    exit_v2 = _previous()
    record = _record(exit_v2=exit_v2, id_map={HOST: HOST})  # the visitor and the items have no current ID
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    assert opened["dropped"] and {d["reason"] for d in opened["dropped"]} == {"unmapped"}
    doc = {rs.OPENING_KEY: record, "stateValidationSummary": {"opening": part_of(record)}}
    assert rs.opening_of(doc)[1]["dropped"] == opened["dropped"]
    finer = [{**d, "reason": "ambiguous"} for d in opened["dropped"]]  # the identity map's own reason, never verified
    assert rs.opening_of({**doc, "stateValidationSummary": {"opening": part_of(record, dropped=finer)}})[1]["dropped"] == finer
    for bad in (list(reversed(opened["dropped"])) if len(opened["dropped"]) > 1 else [], opened["dropped"][1:],
                [{**opened["dropped"][0], "reason": "lost"}, *opened["dropped"][1:]]):
        with pytest.raises(rs.StateReviewRefusedError):
            rs.opening_of({**doc, "stateValidationSummary": {"opening": part_of(record, dropped=bad)}})
    collision = _record(exit_v2=exit_v2, id_map={HOST: "C_SAME", "C_VISITOR_PRESENT": "C_SAME"})  # many to one
    engine = v2.episode_opening_state(collision["exit"], collision["release"], collision["idMap"])["dropped"]
    assert {d["reason"] for d in engine if d["kind"] == "character"} == {"ambiguous"}
    unmapped = [{**d, "reason": "unmapped"} for d in engine]
    with pytest.raises(rs.StateReviewRefusedError):  # the engine says ambiguous: so must the summary
        rs.opening_of({rs.OPENING_KEY: collision,
                       "stateValidationSummary": {"opening": part_of(collision, dropped=unmapped)}})


def test_a_released_summary_with_no_record_is_kept_and_none_at_all_reads_as_no_opening():
    released = {"status": "released", "reason": "identity registry not on", "release": "all", "dropped": []}
    assert rs.opening_of({"stateValidationSummary": {"opening": released}}) == (None, released)
    assert rs.opening_of({"stateValidationSummary": {"status": "review"}}) == (None, None)
    assert rs.opening_of({}) == (None, None)


@pytest.mark.parametrize("change", ["the record names another scene", "the opening stamp's release",
                                    "an episode mode on another scene"])
def test_a_record_or_stamp_that_does_not_match_never_reproduces(change):
    direction = _running()
    records, record = copy.deepcopy(direction.records), copy.deepcopy(direction.record)
    if change == "the record names another scene":
        record["release"]["firstSceneId"] = "S09_ELSEWHERE"
        with pytest.raises(rs.StateMismatchError, match="not derived for the first main-timeline scene"):
            rs.replay(records, direction.chain, direction.beats, opening=record)
        return
    if change == "the opening stamp's release":
        records["S01_NEXT"]["graph"]["stamp"]["reader"]["release"] = "none"
        match = "not in the episode opening's mode"
    else:
        second = _reply("S02_NEXT")
        direction = Opened([SAME_PLACE_NOW, SECOND], {"S01_NEXT": [_reply(), _reply()], "S02_NEXT": [second, second]},
                           _record())
        records, record = copy.deepcopy(direction.records), direction.record
        records["S02_NEXT"]["graph"]["stamp"]["reader"]["release"] = "episode_none"
        match = "only the first main-timeline scene opens"
    with pytest.raises(rs.StateMismatchError, match=match):
        rs.replay(records, direction.chain, direction.beats, opening=record)


@pytest.mark.parametrize("record", ["empty", "all"])
def test_an_unreadable_record_given_to_replay_is_a_mismatch(record):
    direction = _running()
    given = {"exit": {}, "release": {}, "idMap": {}} if record == "empty" else _record(NO_EVIDENCE)
    with pytest.raises(rs.StateMismatchError, match="cannot be read in full"):
        rs.replay(direction.records, direction.chain, direction.beats, opening=given)


def test_only_the_first_main_timeline_scene_is_given_the_opening_record(monkeypatch):
    """What replay hands the engine: the record only with the first main-timeline scene (the engine reads it only in an
    episode mode, so this is checked at the hand-over itself)."""
    flash = graph("F01_FLASH", [_host(zone="z_bed")], [shot("F01_FLASH_SH1", kind="scene_change")], zones=ZONES)
    third = _reply("S03_NEXT")
    direction = Opened([FLASH, SAME_PLACE_NOW, THIRD],
                       {"F01_FLASH": [flash, flash], "S01_NEXT": [_reply(), _reply()], "S03_NEXT": [third, third]},
                       _record(), {"F01_FLASH": {"timeline": "flashback"}})
    seen = []
    real = rs.cal.enforce

    def spy(evaluate, scene, inherited, **kwargs):
        seen.append((scene["sceneId"], "episodeOpening" in scene))
        return real(evaluate, scene, inherited, **kwargs)

    monkeypatch.setattr(rs.cal, "enforce", spy)
    _replay(direction)
    assert seen == [("F01_FLASH", False), ("S01_NEXT", True), ("S03_NEXT", False)]


def test_an_unwalked_side_timeline_scene_never_inherits_the_opening():
    """A flashback whose room cannot be read is passed through: its stored entry is what it inherited, nothing."""
    elsewhere = {**FLASH, "location_ref": "L_SCHOOL"}
    flash = graph("F01_FLASH", [_host(zone="z_bed")], [shot("F01_FLASH_SH1", kind="scene_change")], zones=ZONES)
    record = _record()
    script = _script(elsewhere, SAME_PLACE_NOW)
    staged = asyncio.run(_stage(script, _direction(F01_FLASH=flash, S01_NEXT=_reply()),
                                Calls({"F01_FLASH": [flash, flash], "S01_NEXT": [_reply(), _reply()]}),
                                {"F01_FLASH": {"timeline": "flashback"}}, opening=record,
                                unavailable=frozenset({"L_SCHOOL"})))
    reader = staged["F01_FLASH"]["graph"]["stamp"]["reader"]
    assert reader["passthrough"] == "ROOM_UNAVAILABLE" and reader["entry"] is None
    chain = rs.state_chain(script, staged, {"F01_FLASH": {"timeline": "flashback"}})
    assert rs.self_check(staged, chain, rs.script_beats(script), opening=record) == []


# --- the answer path ----------------------------------------------------------------------------------------------------


def _zone_item_direction():
    """An opened direction whose opening scene has an open item: staging moved the host off her carried zone."""
    reply = _reply(characters=[_host(zone="z_bed"), _visitor(zone="z_bed")])
    direction = Opened([SAME_PLACE_NOW], {"S01_NEXT": [reply, reply]}, _record())
    item = next(i for i in direction.records["S01_NEXT"]["stateValidation"]["reviewItems"]
                if i.get("open") and i.get("attribute") == "zone")
    return direction, item


def _answer(direction, doc, item, answer, derived=None, stored=()):
    return rs.answer_item(doc, scene_id="S01_NEXT", item_id=item["id"], answer=answer, reason=acc.REASON,
                          supersedes=None, direction_digest=acc.DIGEST, beats=direction.beats, script_current=True,
                          replaced=False, stored_answers=list(stored), by=acc.OWNER, at=AT, ids={}, derived=derived)


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_an_owner_answer_on_an_opened_direction_replays_and_keeps_the_summary_opening(answer):
    direction, item = _zone_item_direction()
    record, fields = _answer(direction, direction.doc, item, answer)
    assert fields["stateValidationSummary"]["opening"] == direction.part
    after = {**direction.doc, **fields}
    assert rs.changed_scenes(fields["sceneGraphs"], _replay(direction, after, [record])["records"]) == []


def test_accepting_the_staged_value_takes_the_full_path_with_the_opening():
    direction, item = _zone_item_direction()
    assert "accept_staged" in item["answers"]
    record, fields = _answer(direction, direction.doc, item, "accept_staged", derived=direction.derivation())
    assert record["answer"] == "accept_staged" and fields["stateValidationSummary"]["opening"] == direction.part
    taken = {i["id"]: i for i in fields["sceneGraphs"]["S01_NEXT"]["stateValidation"]["reviewItems"]}[item["id"]]
    assert taken["answer"]["answerId"] == record["answerId"] and not taken["open"]
    assert fields["sceneGraphs"]["S01_NEXT"]["graph"]["stamp"]["reader"]["entry"]["characters"][HOST]["zone"] == "z_bed"
    after = {**direction.doc, **fields}
    assert rs.changed_scenes(fields["sceneGraphs"], _replay(direction, after, [record])["records"]) == []


@pytest.mark.parametrize("case", ["a tampered exit", "an ok summary with no record", "a summary released count that is "
                                  "not the record's"])
def test_an_answer_on_a_direction_whose_opening_cannot_be_read_is_refused_409_before_anything(case):
    direction, item = _zone_item_direction()
    _, cases = _tampered()
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        _answer(direction, _apply(direction, cases[case]), item, "keep_inherited")
    assert (refused.value.code, refused.value.status) == ("opening_invalid", 409)


def test_without_its_opening_an_opened_direction_is_never_answered():
    direction, item = _zone_item_direction()
    doc = _apply(direction, {rs.OPENING_KEY: None, "summary": None})
    with pytest.raises(rs.StateMismatchError):
        _answer(direction, doc, item, "keep_inherited")


# --- nothing else changes -----------------------------------------------------------------------------------------------


def test_a_direction_with_no_opening_replays_and_summarises_exactly_as_before():
    direction = Opened([SAME_PLACE_NOW, SECOND], {"S01_NEXT": [_reply(), _reply()],
                                                  "S02_NEXT": [_reply("S02_NEXT"), _reply("S02_NEXT")]}, None)
    assert rs.OPENING_KEY not in direction.doc and "opening" not in direction.doc["stateValidationSummary"]
    assert rs.opening_of(direction.doc) == (None, None)
    plain = rs.replay(direction.records, direction.chain, direction.beats)
    assert json.dumps(rs.replay(direction.records, direction.chain, direction.beats, opening=None), sort_keys=True) \
        == json.dumps(plain, sort_keys=True)
    assert rs.changed_scenes(direction.records, plain["records"]) == []
    assert rs.summary(direction.records, [], None, None) == rs.summary(direction.records)
    assert set(rs.summary(direction.records)) == {"status", "reviewScenes", "unstagedScenes", "rejectedRepairs",
                                                  "staleAnswers"}


_SEED_RUN = """
import json
from tests.test_rc3_state_review_opening import _replay, _running
direction = _running()
print(json.dumps(_replay(direction), sort_keys=True, ensure_ascii=False, default=str))
"""


def test_the_replay_of_an_opened_direction_does_not_depend_on_the_hash_seed():
    outputs = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", _SEED_RUN], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        outputs.add(done.stdout)
    assert len(outputs) == 1
