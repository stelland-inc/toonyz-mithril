"""RC4 SA-P4 P4-D-0: ``rc3_state_review``, the pure review lifecycle of a v4 direction.

Owner decisions: K-1 (the chain staging used, never ``reevaluate_chain``), K-3 / D-5 (the rejected repair stays an
audit finding with no review item, carried once), D-1 (``keep_inherited`` and ``restage`` change no state), D-3 (every
stamped scene re-evaluated from its stored inputs; unaffected scenes reproduce their records exactly), D-4 (stale
answers), D-6 / D-14 (codes and the B6 summary) and D-12 (the engine loads lazily). Every record here comes from
``stage_scenes``' own v4 path with fake staging calls. Offline and $0."""

import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.test_rc3_staging_v4_chain import (
    SCENES,
    Calls,
    _after,
    _bad_s03,
    _direction,
    _s04,
    _script,
    _stage,
    _unasked,
)

DIGEST = "digest-1"
OWNER = {"uid": "owner-1", "role": "owner"}
B6 = {"status", "reviewScenes", "unstagedScenes", "rejectedRepairs", "staleAnswers"}


def _dream(scene_id: str, suffix: str) -> dict:
    out = copy.deepcopy(s.load("stored_stagings.json")["stored_a"]["S01_DREAM"]["graph"])
    out["scene"]["scene_id"] = scene_id
    for x in out["scene"]["shots"]:
        x["shot_id"] += suffix
    return out


def _dream_scene(scene_id: str) -> dict:
    return {**SCENES["S01_DREAM"], "scene_id": scene_id}


async def _episode(scenes, replies, shapes=None, timelines=None, **v4):
    """Stages ``scenes`` on the v4 path; ``(script, records, chain, beats)``."""
    script = _script(*scenes)
    shapes = {**{sid: next(r for r in rs_ if isinstance(r, dict)) for sid, rs_ in replies.items()
                 if any(isinstance(r, dict) for r in rs_)}, **(shapes or {})}
    order = [x if isinstance(x, str) else x["scene_id"] for x in scenes]
    records = await _stage(script, _direction(**{sid: shapes[sid] for sid in order if sid in shapes}), Calls(replies),
                           timelines=timelines, **v4)
    return script, records, rs.state_chain(script, records, timelines), rs.script_beats(script)


def _answer(item, answer, at="2026-11-16T00:00:00Z", supersedes=None, digest=DIGEST):
    return v2.build_answer_record(item, answer, reason="the owner's own reason", by=OWNER, at=at,
                                  direction_digest=digest, supersedes=supersedes)


def _open(record):
    return [i for i in record["stateValidation"]["reviewItems"] if i["open"]]


def _rejected(record):
    return [f for f in record["stateValidation"]["findings"] if f["rule"] == rs.REPAIR_RULE]


async def _review_s03():
    """S02, S03 with an unmapped move whose repair call failed (review, no rejected repair), S04 after it."""
    return await _episode(("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), RuntimeError("repair failed")],
                           "S04_AFTER": [_s04(), _s04()]})


async def _rejected_s03():
    """S02, S03 whose repair the verifier rejected (P4-C-7a option A), S04 after it."""
    return await _episode(("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), _unasked()],
                           "S04_AFTER": [_s04(), _s04()]})


# --- K-1: the chain staging used ----------------------------------------------------------------------------------

DREAM_MAIN_DREAM = {"S01_DREAM": {"timeline": "dream"}, "S02_MEETING": {"timeline": "main"},
                    "S05_DREAM": {"timeline": "dream"}}


async def _scenario(name):
    if name == "main":
        return await _episode(("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                              {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()],
                               "S04_AFTER": [_s04(), _s04()]})
    if name == "failed main scene (Q9)":
        return await _episode(("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                              {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [RuntimeError("boom")],
                               "S04_AFTER": [_s04(), _s04()]}, shapes={"S03_WARNING": s.ref_s03()},
                              timelines={})
    if name == "dream, main, dream (K-1)":
        return await _episode(("S01_DREAM", "S02_MEETING", _dream_scene("S05_DREAM")),
                              {"S01_DREAM": [_dream("S01_DREAM", ""), _dream("S01_DREAM", "")],
                               "S02_MEETING": [s.ref_s02()],
                               "S05_DREAM": [_dream("S05_DREAM", "B"), _dream("S05_DREAM", "B")]},
                              timelines=DREAM_MAIN_DREAM)
    if name == "a block passes a failed scene through":
        return await _episode(("S01_DREAM", _dream_scene("S06_DREAM"), _dream_scene("S05_DREAM")),
                              {"S01_DREAM": [_dream("S01_DREAM", ""), _dream("S01_DREAM", "")],
                               "S06_DREAM": [RuntimeError("boom")],
                               "S05_DREAM": [_dream("S05_DREAM", "B"), _dream("S05_DREAM", "B")]},
                              shapes={"S06_DREAM": _dream("S06_DREAM", "C")},
                              timelines={k: {"timeline": "dream"} for k in ("S01_DREAM", "S06_DREAM", "S05_DREAM")})
    if name == "a dream, then a flashback":
        return await _episode(("S01_DREAM", _dream_scene("S05_DREAM")),
                              {"S01_DREAM": [_dream("S01_DREAM", ""), _dream("S01_DREAM", "")],
                               "S05_DREAM": [_dream("S05_DREAM", "B"), _dream("S05_DREAM", "B")]},
                              timelines={"S01_DREAM": {"timeline": "dream"}, "S05_DREAM": {"timeline": "flashback"}})
    assert name == "no timelines: one chain"
    return await _episode(("S01_DREAM", "S02_MEETING", _dream_scene("S05_DREAM")),
                          {"S01_DREAM": [_dream("S01_DREAM", ""), _dream("S01_DREAM", "")],
                           "S02_MEETING": [s.ref_s02()],
                           "S05_DREAM": [_dream("S05_DREAM", "B"), _dream("S05_DREAM", "B")]})


CHAINS = {
    "main": [("S02_MEETING", "main", None), ("S03_WARNING", "main", "S02_MEETING"),
             ("S04_AFTER", "main", "S03_WARNING")],
    "failed main scene (Q9)": [("S02_MEETING", "main", None), ("S03_WARNING", "main", "S02_MEETING"),
                               ("S04_AFTER", "main", "S02_MEETING")],
    "dream, main, dream (K-1)": [("S01_DREAM", "dream", None), ("S02_MEETING", "main", None),
                                 ("S05_DREAM", "dream", None)],
    "a block passes a failed scene through": [("S01_DREAM", "dream", None), ("S06_DREAM", "dream", "S01_DREAM"),
                                              ("S05_DREAM", "dream", "S01_DREAM")],
    "a dream, then a flashback": [("S01_DREAM", "dream", None), ("S05_DREAM", "flashback", None)],
    "no timelines: one chain": [("S01_DREAM", "main", None), ("S02_MEETING", "main", "S01_DREAM"),
                                ("S05_DREAM", "main", "S02_MEETING")],
}


@pytest.mark.parametrize("name", list(CHAINS))
@pytest.mark.asyncio
async def test_the_chain_is_staging_s_own_and_reproduces_every_stored_record(name):
    script, records, chain, beats = await _scenario(name)
    assert [(x["sceneId"], x["timeline"], x["inheritsFrom"]) for x in chain] == CHAINS[name]
    assert rs.self_check(records, chain, beats) == []
    stored = json.loads(json.dumps(records))  # as Firestore hands it back: plain JSON values
    assert rs.self_check(stored, json.loads(json.dumps(chain)), beats) == []
    replayed = rs.replay(stored, chain, beats)
    assert rs.changed_scenes(stored, replayed["records"]) == [] and replayed["staleAnswers"] == []


@pytest.mark.asyncio
async def test_k1_reevaluate_chain_would_rewrite_a_re_entered_block_and_a_wrong_chain_is_caught():
    _script_, records, chain, beats = await _scenario("dream, main, dream (K-1)")
    assert records["S05_DREAM"]["graph"]["stamp"]["reader"]["previousCamera"] is None  # staging started it afresh
    episode = []
    for sid in ("S01_DREAM", "S02_MEETING", "S05_DREAM"):
        reader = records[sid]["graph"]["stamp"]["reader"]
        episode.append({"sceneId": sid, "graph": {k: v for k, v in records[sid]["graph"].items() if k != "stamp"},
                        "room": reader["geo"], "beats": beats[sid], "release": reader["release"],
                        "decisionContinuous": reader["release"] == "none",
                        "timeline": DREAM_MAIN_DREAM[sid]["timeline"]})
    engine = {x["sceneId"]: x for x in v2.reevaluate_chain(episode, [])["scenes"]}
    s01_camera = records["S01_DREAM"]["graph"]["scene"]["shots"][-1]["camera"]
    assert engine["S05_DREAM"]["reader"]["previousCamera"] == s01_camera  # the engine chains by timeline name
    assert rs.changed_scenes(records, rs.replay(records, chain, beats)["records"]) == []
    wrong = [dict(x, inheritsFrom="S01_DREAM") if x["sceneId"] == "S05_DREAM" else x for x in chain]
    assert rs.self_check(records, wrong, beats) == ["S05_DREAM"]


@pytest.mark.asyncio
async def test_every_stored_staging_replays_exactly():
    checked = 0
    for staging in s.load("stored_stagings.json").values():
        replies = {sid: [e["graph"], e["graph"]] for sid, e in staging.items() if (e or {}).get("graph")}
        if not replies:
            continue
        _script_, records, chain, beats = await _episode(tuple(SCENES), replies)
        assert rs.self_check(records, chain, beats) == []
        checked += sum(1 for r in records.values() if r.get("graph"))
    assert checked == 12


@pytest.mark.asyncio
async def test_a_roomless_scene_replays_on_its_own_geography():
    roomless = {**SCENES["S03_WARNING"], "location_ref": "L_NOT_IN_THE_BIBLE"}
    _script_, records, chain, beats = await _episode(("S02_MEETING", roomless),
                                                     {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03(),
                                                                                                    s.ref_s03()]})
    assert records["S03_WARNING"]["graph"]["stamp"]["reader"]["geo"]["roomless"] is True
    assert rs.self_check(records, chain, beats) == []


@pytest.mark.parametrize("change", ["unknown scene", "twice", "forward", "from an unstaged scene", "missing"])
@pytest.mark.asyncio
async def test_a_malformed_chain_is_a_mismatch(change):
    _script_, records, chain, beats = await _scenario("failed main scene (Q9)")
    bad = copy.deepcopy(chain)
    if change == "unknown scene":
        bad.append({"sceneId": "S99", "timeline": "main", "inheritsFrom": None})
    elif change == "twice":
        bad.append(copy.deepcopy(bad[0]))
    elif change == "forward":
        bad[0]["inheritsFrom"] = "S04_AFTER"
    elif change == "from an unstaged scene":
        bad[2]["inheritsFrom"] = "S03_WARNING"
    else:
        bad.pop()
    with pytest.raises(rs.StateMismatchError):
        rs.replay(records, bad, beats)
    assert rs.self_check(records, bad, beats) != []


# --- unwalked scenes: carried as stored -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unreadable_room_is_carried_and_unverified():
    _script_, records, chain, beats = await _episode(("S02_MEETING", "S03_WARNING"),
                                                     {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
                                                     unavailable=frozenset({"L_HOST_STUDIO_APARTMENT"}))
    assert {r["graph"]["stamp"]["reader"]["passthrough"] for r in records.values()} == {"ROOM_UNAVAILABLE"}
    assert rs.self_check(records, chain, beats) == []
    codes = rs.state_codes(records)
    assert codes == ["STATE_REVIEW:S02_MEETING:ROOM_UNAVAILABLE", "STATE_REVIEW:S03_WARNING:ROOM_UNAVAILABLE",
                     "STATE_UNVERIFIED:S02_MEETING", "STATE_UNVERIFIED:S03_WARNING"]


@pytest.mark.asyncio
async def test_an_engine_error_is_carried_while_what_it_inherits_is_unchanged(monkeypatch):
    real = v2._evaluate

    def boom(scene, *a, **k):
        if scene.get("sceneId") == "S03_WARNING":
            raise KeyError("broken")
        return real(scene, *a, **k)
    with monkeypatch.context() as patch:
        patch.setattr(v2, "_evaluate", boom)
        _script_, records, chain, beats = await _episode(
            ("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
            {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()], "S04_AFTER": [_s04(), _s04()]})
    assert records["S03_WARNING"]["graph"]["stamp"]["reader"]["passthrough"] == "ENGINE_ERROR"
    assert rs.self_check(records, chain, beats) == []  # never re-evaluated: the engine is healthy again here
    assert "STATE_UNVERIFIED:S03_WARNING" in rs.state_codes(records)
    tampered = copy.deepcopy(records)
    tampered["S03_WARNING"]["graph"]["stamp"]["reader"]["entry"] = {"characters": {}}
    with pytest.raises(rs.StateMismatchError, match="did not walk"):
        rs.replay(tampered, chain, beats)


# --- D-1: keep_inherited and restage --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_keep_inherited_closes_the_items_and_changes_no_state():
    _script_, records, chain, beats = await _review_s03()
    s03 = records["S03_WARNING"]
    items = _open(s03)
    assert items and all(i["answers"] == ["keep_inherited", "restage"] for i in items)
    answers = [_answer(i, "keep_inherited", at=f"2026-11-16T00:00:0{n}Z") for n, i in enumerate(items)]
    out = rs.replay(records, chain, beats, answers=answers, digest=DIGEST)
    now = out["records"]
    assert rs.changed_scenes(records, now) == ["S03_WARNING"]  # S02 and S04 reproduce byte for byte
    validation = now["S03_WARNING"]["stateValidation"]
    assert validation["status"] == "accepted" and not _open(now["S03_WARNING"])
    assert [a["answerId"] for a in validation["answers"]] == [a["answerId"] for a in answers]
    for key in ("findings", "departures", "effectiveExit", "repairs"):
        assert validation[key] == s03["stateValidation"][key], key
    assert now["S03_WARNING"]["violations"] == s03["violations"]
    before, after = s03["graph"]["stamp"]["reader"], now["S03_WARNING"]["graph"]["stamp"]["reader"]
    assert {k: v for k, v in after.items() if k != "answers"} == {k: v for k, v in before.items() if k != "answers"}
    assert v2.effective_states(now["S03_WARNING"]["graph"]) == v2.effective_states(s03["graph"])
    assert not any(c.startswith("STATE_REVIEW:S03_WARNING:") for c in rs.state_codes(now))
    assert any(c.startswith("STATE_REVIEW:S03_WARNING:") for c in rs.state_codes(records))
    assert "S03_WARNING" not in rs.summary(now, out["staleAnswers"])["reviewScenes"]
    assert "S03_WARNING" in rs.summary(records)["reviewScenes"] and out["staleAnswers"] == []


@pytest.mark.asyncio
async def test_restage_records_the_intent_and_keeps_the_item_open():
    _script_, records, chain, beats = await _review_s03()
    item = _open(records["S03_WARNING"])[0]
    out = rs.replay(records, chain, beats, answers=[_answer(item, "restage")], digest=DIGEST)
    after = {i["id"]: i for i in out["records"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]]
    assert after["open"] is True and after["answer"]["answer"] == "restage"
    assert out["records"]["S03_WARNING"]["stateValidation"]["status"] == "review"
    assert any(c.startswith("STATE_REVIEW:S03_WARNING:") for c in rs.state_codes(out["records"]))


@pytest.mark.asyncio
async def test_the_latest_answer_along_its_supersedes_chain_wins():
    _script_, records, chain, beats = await _review_s03()
    item = _open(records["S03_WARNING"])[0]
    first = _answer(item, "restage", at="2026-11-16T00:00:01Z")
    second = _answer(item, "keep_inherited", at="2026-11-16T00:00:02Z", supersedes=first["answerId"])
    for answers, still_open in (([first, second], False), ([second, first], False)):
        out = rs.replay(records, chain, beats, answers=answers, digest=DIGEST)
        after = {i["id"]: i for i in out["records"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]]
        assert after["open"] is still_open and after["answer"]["answerId"] == second["answerId"]
    third = _answer(item, "restage", at="2026-11-16T00:00:03Z", supersedes=second["answerId"])
    out = rs.replay(records, chain, beats, answers=[first, second, third], digest=DIGEST)
    assert {i["id"]: i for i in out["records"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]]["open"]


@pytest.mark.parametrize("change", ["fork", "missing link", "cycle", "duplicate id", "another item", "no item"])
@pytest.mark.asyncio
async def test_answers_that_do_not_form_one_chain_per_item_are_a_mismatch(change):
    _script_, records, chain, beats = await _review_s03()
    one, two = _open(records["S03_WARNING"])[:2]
    a = _answer(one, "restage", at="2026-11-16T00:00:01Z")
    b = _answer(one, "keep_inherited", at="2026-11-16T00:00:02Z", supersedes=a["answerId"])
    if change == "fork":
        answers = [a, b, _answer(one, "restage", at="2026-11-16T00:00:03Z", supersedes=a["answerId"])]
    elif change == "missing link":
        answers = [b]
    elif change == "cycle":
        answers = [{**a, "supersedes": b["answerId"]}, b]
    elif change == "duplicate id":
        answers = [a, dict(a)]
    elif change == "another item":
        answers = [a, _answer(two, "restage", at="2026-11-16T00:00:04Z", supersedes=a["answerId"])]
    else:
        answers = [{**a, "itemId": None}]
    why = {"fork": "do not form one chain", "missing link": "do not form one chain", "cycle": "cycle",
           "duplicate id": "unique answerId", "another item": "do not form one chain", "no item": "unique answerId"}
    with pytest.raises(rs.StateMismatchError, match=why[change]):
        rs.replay(records, chain, beats, answers=answers, digest=DIGEST)


# --- D-4: stale answers ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["another digest", "changed values", "no such item", "another scene"])
@pytest.mark.asyncio
async def test_a_stale_answer_is_listed_and_leaves_its_item_open_and_blocking(kind):
    _script_, records, chain, beats = await _review_s03()
    item = _open(records["S03_WARNING"])[0]
    answer = _answer(item, "keep_inherited")
    if kind == "another digest":
        answer = _answer(item, "keep_inherited", digest="digest-0")
    elif kind == "changed values":
        answer = {**answer, "inheritedValue": "z_somewhere_else"}
    elif kind == "no such item":
        answer = {**answer, "itemId": "0000000000000000"}
    else:
        answer = {**answer, "sceneId": "S02_MEETING"}
    out = rs.replay(records, chain, beats, answers=[answer], digest=DIGEST)
    assert out["staleAnswers"] == [{"sceneId": answer["sceneId"], "itemId": answer["itemId"],
                                    "answerId": answer["answerId"]}]
    after = {i["id"]: i for i in out["records"]["S03_WARNING"]["stateValidation"]["reviewItems"]}[item["id"]]
    assert after["open"] is True
    assert any(c.startswith("STATE_REVIEW:S03_WARNING:") for c in rs.state_codes(out["records"]))
    assert rs.summary(out["records"], out["staleAnswers"])["staleAnswers"] == out["staleAnswers"]
    assert rs.changed_scenes(records, out["records"]) in ([], ["S03_WARNING"])
    assert rs.changed_scenes({k: v for k, v in records.items() if k != "S03_WARNING"},
                             {k: v for k, v in out["records"].items() if k != "S03_WARNING"}) == []


# --- D-5: the rejected repair ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_rejected_repair_survives_every_re_evaluation_once_and_stays_auditable():
    _script_, records, chain, beats = await _rejected_s03()
    stored = records["S03_WARNING"]
    reasons = stored["stateValidation"]["repairs"]["model"]["rejectedFor"]
    assert reasons and [f["message"] for f in _rejected(stored)] == reasons
    assert not any(rs.REPAIR_RULE in i["rules"] for i in stored["stateValidation"]["reviewItems"])
    answers = [_answer(i, "keep_inherited", at=f"2026-11-16T00:00:0{n}Z") for n, i in enumerate(_open(stored))]
    current = records
    for _ in range(3):  # each output becomes the stored state of the next answer
        current = rs.replay(current, chain, beats, answers=answers, digest=DIGEST)["records"]
        s03 = current["S03_WARNING"]
        assert len(_rejected(s03)) == len(reasons)
        assert [v for v in s03["violations"] if v["code"] == rs.REPAIR_RULE] == \
            [v for v in stored["violations"] if v["code"] == rs.REPAIR_RULE]
        assert s03["stateValidation"]["repairs"] == stored["stateValidation"]["repairs"]
    # K-3: every ordinary item answered, the scene is accepted with the finding kept as audit, and no code for it.
    assert s03["stateValidation"]["status"] == "accepted"
    assert not any(rs.REPAIR_RULE in i["rules"] for i in s03["stateValidation"]["reviewItems"])
    assert not any("S03_WARNING" in c for c in rs.state_codes(current))
    assert rs.summary(current)["rejectedRepairs"] == ["S03_WARNING"]
    assert "S03_WARNING" not in rs.summary(current)["reviewScenes"]
    again = rs.replay(current, chain, beats, answers=answers, digest=DIGEST)["records"]
    assert rs.changed_scenes(current, again) == []  # a fixed point: nothing grows


@pytest.mark.parametrize("change", ["message", "duplicated", "finding missing", "violation missing", "no repairs",
                                    "said accepted", "an unrecorded finding"])
@pytest.mark.asyncio
async def test_a_rejected_repair_that_does_not_match_its_record_is_a_mismatch(change):
    _script_, records, chain, beats = await _rejected_s03()
    bad = copy.deepcopy(records)
    s03 = bad["S03_WARNING"]
    found = [f for f in s03["stateValidation"]["findings"] if f["rule"] == rs.REPAIR_RULE]
    if change == "message":
        found[0]["message"] = "something else"
    elif change == "duplicated":
        s03["stateValidation"]["findings"].append(copy.deepcopy(found[0]))
    elif change == "finding missing":
        s03["stateValidation"]["findings"].remove(found[0])
    elif change == "violation missing":
        s03["violations"] = [v for v in s03["violations"] if v["code"] != rs.REPAIR_RULE]
    elif change == "no repairs":
        del s03["stateValidation"]["repairs"]
    elif change == "said accepted":
        s03["stateValidation"]["repairs"]["model"]["accepted"] = True
    else:
        s03["stateValidation"]["repairs"]["model"]["rejectedFor"] = []
    with pytest.raises(rs.StateMismatchError):
        rs.replay(bad, chain, beats)


# --- codes and the summary ------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_codes_keep_every_other_code_in_order_and_recompute_the_state_codes():
    _script_, records, chain, beats = await _scenario("failed main scene (Q9)")
    previous = ["UNKNOWN_ASSET:a1", "STATE_REVIEW:S9:CT07", "STAGING_FAILED:S9", "STATE_UNVERIFIED:S9", "SCHEMA:x"]
    assert rs.check_errors(previous, records) == ["UNKNOWN_ASSET:a1", "SCHEMA:x", *rs.state_codes(records)]
    assert rs.state_codes(records)[-1:] == ["STAGING_FAILED:S03_WARNING"]
    assert rs.summary(records) == {"status": "review", "reviewScenes": sorted(
        sid for sid, r in records.items() if (r.get("stateValidation") or {}).get("status") == "review"),
        "unstagedScenes": ["S03_WARNING"], "rejectedRepairs": [], "staleAnswers": []}
    assert set(rs.summary({})) == B6 and rs.summary({})["status"] == "empty"


# --- isolation and purity -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_v1_state_function_runs_during_a_replay(monkeypatch):
    _script_, records, chain, beats = await _rejected_s03()
    answers = [_answer(i, "keep_inherited", at=f"2026-11-16T00:00:0{n}Z")
               for n, i in enumerate(_open(records["S03_WARNING"]))]
    called = []
    for name in ("walk", "apply_event", "check", "end_state", "initial_state", "errors", "compile_staging"):
        real = getattr(sg, name)
        monkeypatch.setattr(sg, name, lambda *a, _n=name, _r=real, **k: called.append(_n) or _r(*a, **k))
    rs.replay(records, chain, beats, answers=answers, digest=DIGEST)
    assert called == []


def test_importing_the_module_never_loads_the_engine():
    code = ("import sys, app.core.rc3_state_review; "
            "assert 'app.core.rc3_state_v2' not in sys.modules, 'the engine was loaded'; print('isolated')")
    done = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(__file__)),
                          capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", done.stderr


def test_a_scene_with_no_graph_and_no_record_of_its_own():
    """A scene record with no graph (a failed staging call) is kept exactly, and no other scene inherits from it."""
    records = {"S1": {"graph": None, "violations": [], "repaired": False, "error": "boom", "model": None}}
    chain = [{"sceneId": "S1", "timeline": "main", "inheritsFrom": None}]
    assert rs.replay(records, chain, {})["records"] == records
    assert rs.state_codes(records) == ["STAGING_FAILED:S1"]
    # Nothing verified and nothing in review: an unstaged scene alone keeps the direction in review (B6).
    assert rs.summary(records) == {"status": "review", "reviewScenes": [], "unstagedScenes": ["S1"],
                                   "rejectedRepairs": [], "staleAnswers": []}
