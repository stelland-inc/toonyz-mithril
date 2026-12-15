"""RC4 SA-P4 P4-C-5: a cut never leaves an earlier cut's end state for the next episode to read as its own.

After a cut completes, ``_keep_end_state`` stores the episode's end state on the project (``rc3EndState``, which the next
episode's script and opening staging read) and proposes ledger entries. When the stamped episode end state cannot be
read (no v2 reader, an unreadable, malformed or tampered stamp: ``StampedGraphError``), the stored end state is cleared
to null, never rebuilt from v1 or any other fallback, and an ERROR names why (QPC5-1, QPC5-2). The ledger proposals are
attempted either way, and a stamped failure there is logged at ERROR on its own (QPC5-3). A scene the engine did not
walk still passes on its inherited exit (QFC-10, kept by QPC5-4). The cut, its job, ``cut.error``, the manifest and the
final video are decided exactly as before; every other failure behaves as before. Offline and free.
"""

from __future__ import annotations

import copy
import logging

import pytest

from app.core import rc3_episode_state
from app.core import rc3_scene_graph as sg
from app.models.job import JobStatus
from app.workers.handlers import rc3_cut_generation as handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests import rc4_e1_support as s
from tests import test_rc3_cut_stamped_state as c4
from tests.test_rc3_cut_stamped_state import registry  # noqa: F401  (fixture)
from tests.test_rc3_state_v2_episode_carry import _doc

END = "The verified scene state of this episode could not be read, so its end state was not kept for the next episode: "
LEDGER = "the verified scene state of this episode could not be read, so no ledger proposals were made: "
CARRY = ("rc3_carry_forward_enabled", "rc3_scene_graph_enabled")
# The stamped failures that leave the episode end state unreadable; each fails closed in its reader.
FAILING = ("missing reader", "unknown state model", "incomplete reader context", "unknown release", "malformed entry")
# Scenes the engine did not walk: the end state passes on the inherited exit (QFC-10); the proposals fail closed.
UNWALKED = ("ROOM_UNAVAILABLE", "ENGINE_ERROR")
STALE = {"version": 1, "note": "an earlier cut", "lastScene": {"sceneId": "OLD"}, "characters": [], "props": [],
         "runId": "run-OLD", "directionId": "dir-OLD", "cutJobId": "cut-OLD"}
PREDECESSOR = {"version": 1, "note": "episode 0", "lastScene": {"sceneId": "EP0"}, "characters": [], "props": [],
               "cutJobId": "cut-EP0"}
JOB = "cut-1234567890"


def _env(monkeypatch, doc: dict, *flags: str, contract: bool = False):
    """The P4-C-4 cut fixture with a project store: ``proj-1`` (this cut's episode, holding an earlier cut's end state),
    ``ep0`` before it and ``ep2`` after it. Every end-state write and proposal is recorded."""
    env = c4._cut_env(monkeypatch, doc, *flags, contract=contract)
    settings = handler.get_settings()
    for flag in ("rc3_continuity_fixes_enabled", "rc3_story_timeline_enabled", "rc3_world_state_enabled"):
        monkeypatch.setattr(settings, flag, False)
    env.projects = {"proj-1": {"predecessorId": "ep0", "rc3EndState": copy.deepcopy(STALE)},
                    "ep0": {"rc3EndState": copy.deepcopy(PREDECESSOR)}, "ep2": {"predecessorId": "proj-1"}}
    env.end_writes, env.proposed = [], []

    async def set_end_state(project_id, state):
        env.end_writes.append((project_id, copy.deepcopy(state)))
        env.projects.setdefault(project_id, {})["rc3EndState"] = state

    async def add_proposals(project_id, entries):
        env.proposed.append((project_id, entries))
        return len(entries)

    env.runs.set_project_rc3_end_state = set_end_state
    env.runs.add_ledger_proposals = add_proposals
    return env


def _stored(env):
    return env.projects["proj-1"]["rc3EndState"]


def _errors(caplog, prefix: str) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.ERROR and r.name == handler.__name__ and prefix in r.getMessage()]


def _warned(caplog) -> bool:
    return any("could not keep the episode end state" in r.getMessage() for r in caplog.records)


def _completed(env):
    """The cut and its job completed, as before: one completion write, never failed afterwards."""
    assert env.runs.cut()["status"] == "completed" and env.queue.statuses[-1] == JobStatus.COMPLETED
    assert [w["status"] for w in env.runs.cut_writes if "status" in w].count("completed") == 1
    assert not any(w.get("status") == "failed" for w in env.runs.cut_writes) and env.queue.failures == []
    assert not any("rc3EndState" in w for w in env.runs.cut_writes)  # the cut doc never carries the end state


async def _cut(env, caplog):
    with caplog.at_level(logging.DEBUG):
        return await handler.process_rc3_cut(JOB)


class _NextRuns:
    """The next episode's view of the same project store (``_previous_state`` and ``_opening_state``)."""

    def __init__(self, projects):
        self.projects = projects

    async def get_project(self, project_id):
        return self.projects.get(project_id)

    async def list_earlier_ledger(self, project_id):
        return []

    async def list_series_ledger(self, project_id):
        return []

    async def list_ledger(self, project_id):
        return []


async def _next_episode(env, monkeypatch, fixes: bool = False):
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: _NextRuns(env.projects))
    for flag, value in (*((f, True) for f in CARRY), ("rc3_story_timeline_enabled", False),
                        ("rc3_world_state_enabled", False), ("rc3_continuity_fixes_enabled", fixes)):
        monkeypatch.setattr(script_handler.settings, flag, value)
    monkeypatch.setattr(script_handler.settings, "rc3_entity_registry_mode", "off")
    return await script_handler._previous_state("ep2")


# --- the five stamped failures: cleared, never stale, never a fallback ------------------------------------------------


@pytest.mark.parametrize("case", FAILING)
@pytest.mark.asyncio
async def test_an_unreadable_stamped_end_state_clears_the_stored_one(monkeypatch, registry, caplog, case):  # noqa: F811
    env = _env(monkeypatch, c4._stamped(case, monkeypatch, registry), *CARRY)
    result = await _cut(env, caplog)
    assert result["status"] == "completed"
    _completed(env)
    assert env.end_writes == [("proj-1", None)]  # one write: null, never {} or a rebuilt state
    assert _stored(env) is None
    errors = _errors(caplog, END)
    assert len(errors) == 1 and c4.CASES[case] in errors[0]
    assert not _warned(caplog)
    # The cut is decided as before: no sound layer, no contract -> final, no error on the cut.
    assert env.runs.cut()["error"] is None and env.runs.final == []  # #1105 R2


@pytest.mark.parametrize("case", FAILING)
@pytest.mark.asyncio
async def test_the_next_episode_no_longer_reads_an_earlier_cut_s_end_state(monkeypatch, registry, caplog, case):  # noqa: F811
    env = _env(monkeypatch, c4._stamped(case, monkeypatch, registry), *CARRY)
    await _cut(env, caplog)
    assert await _next_episode(env, monkeypatch) == (None, None)
    monkeypatch.setattr(direction_handler.settings, "rc3_continuity_fixes_enabled", True)
    assert await direction_handler._opening_state("ep2") is None


@pytest.mark.asyncio
async def test_only_this_cut_s_project_is_written(monkeypatch, registry, caplog):  # noqa: F811
    env = _env(monkeypatch, c4._stamped("missing reader", monkeypatch, registry), *CARRY)
    await _cut(env, caplog)
    assert {project for project, _ in env.end_writes} == {"proj-1"}
    assert env.projects["ep0"]["rc3EndState"] == PREDECESSOR and "rc3EndState" not in env.projects["ep2"]


# --- QPC5-3: the ledger proposals stand apart -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_proposals_are_still_attempted_after_an_end_state_failure(monkeypatch, registry, caplog):  # noqa: F811
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY)

    def unreadable(*args, **kwargs):
        raise sg.StampedGraphError("episode_end_state: no v2 reader")

    monkeypatch.setattr(handler.rc3_episode_state, "episode_end_state", unreadable)
    await _cut(env, caplog)
    assert _stored(env) is None and len(_errors(caplog, END)) == 1
    assert len(env.proposed) == 1 and env.proposed[0][0] == "proj-1" and env.proposed[0][1]
    assert _errors(caplog, LEDGER) == []


@pytest.mark.parametrize("case", UNWALKED)
@pytest.mark.asyncio
async def test_an_unwalked_scene_keeps_its_inherited_exit_and_fails_only_the_proposals(
        monkeypatch, registry, caplog, case):  # noqa: F811
    """QFC-10 unchanged (QPC5-4): the inherited exit is the end state; the proposals fail closed (QF3-3) on their own."""
    doc = c4._stamped(case, monkeypatch, registry)
    expected = rc3_episode_state.episode_end_state(doc, None, frozenset())
    env = _env(monkeypatch, doc, *CARRY)
    await _cut(env, caplog)
    _completed(env)
    assert env.end_writes == [("proj-1", {**expected, "runId": "run-1", "directionId": "dir-1", "cutJobId": JOB})]
    assert _stored(env)["stateModel"] == "rc4.1" and _stored(env)["lastScene"]["sceneId"] == "S03_WARNING"
    assert env.proposed == [] and _errors(caplog, END) == []
    ledger = _errors(caplog, LEDGER)
    assert len(ledger) == 1 and "has no verified shot states" in ledger[0]
    assert not _warned(caplog)


@pytest.mark.asyncio
async def test_the_proposals_are_attempted_when_clearing_fails(monkeypatch, registry, caplog):  # noqa: F811
    env = _env(monkeypatch, c4._stamped("missing reader", monkeypatch, registry), *CARRY)

    async def down(project_id, state):
        raise RuntimeError("firestore down")

    env.runs.set_project_rc3_end_state = down
    monkeypatch.setattr(handler.rc3_ledger, "proposals_from_graphs", lambda *a, **k: [{"entryId": "E1"}])
    result = await _cut(env, caplog)
    assert result["status"] == "completed"
    _completed(env)
    assert len(_errors(caplog, END)) == 1 and _errors(caplog, "could not clear the episode end state")
    assert env.proposed == [("proj-1", [{"entryId": "E1"}])]
    assert _stored(env) == STALE  # the write never happened: logged at ERROR above, the only record there can be


# --- everything else as before ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_readable_stamped_episode_stores_its_end_state_and_proposals(monkeypatch, registry, caplog):  # noqa: F811
    registry()
    doc = c4._stamped_doc(None, monkeypatch)
    expected = rc3_episode_state.episode_end_state(doc, None, frozenset())
    env = _env(monkeypatch, doc, *CARRY)
    await _cut(env, caplog)
    _completed(env)
    assert env.end_writes == [("proj-1", {**expected, "runId": "run-1", "directionId": "dir-1", "cutJobId": JOB})]
    assert _stored(env)["stateModel"] == "rc4.1" and len(env.proposed) == 1
    assert _errors(caplog, END) == [] and _errors(caplog, LEDGER) == [] and not _warned(caplog)
    state, predecessor = await _next_episode(env, monkeypatch)
    assert predecessor == "proj-1" and state["cutJobId"] == JOB


@pytest.mark.asyncio
async def test_an_unstamped_episode_is_unchanged(monkeypatch, caplog):
    doc = _doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03()))
    env = _env(monkeypatch, doc, *CARRY)
    await _cut(env, caplog)
    (project, state), = env.end_writes
    assert project == "proj-1" and state["cutJobId"] == JOB and "stateModel" not in state
    assert _errors(caplog, END) == [] and _errors(caplog, LEDGER) == []


@pytest.mark.parametrize("text", ["StampedGraphError: ROOM_UNAVAILABLE (a text, not the type)", "firestore down"])
@pytest.mark.asyncio
async def test_a_generic_failure_still_only_warns_and_clears_nothing(monkeypatch, registry, caplog, text):  # noqa: F811
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY)

    def broken(*args, **kwargs):
        raise RuntimeError(text)

    monkeypatch.setattr(handler.rc3_episode_state, "episode_end_state", broken)
    await _cut(env, caplog)
    _completed(env)
    assert env.end_writes == [] and _stored(env) == STALE and env.proposed == []  # as before: the one try ends
    assert _warned(caplog) and _errors(caplog, END) == []


@pytest.mark.asyncio
async def test_a_generic_proposal_failure_still_only_warns(monkeypatch, registry, caplog):  # noqa: F811
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY)

    def broken(*args, **kwargs):
        raise RuntimeError("ledger rules exploded")

    monkeypatch.setattr(handler.rc3_ledger, "proposals_from_graphs", broken)
    await _cut(env, caplog)
    _completed(env)
    assert _stored(env)["cutJobId"] == JOB and env.proposed == []
    assert _warned(caplog) and _errors(caplog, LEDGER) == []


@pytest.mark.asyncio
async def test_a_failed_end_state_write_still_only_warns(monkeypatch, registry, caplog):  # noqa: F811
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY)

    async def down(project_id, state):
        raise RuntimeError("firestore down")

    env.runs.set_project_rc3_end_state = down
    await _cut(env, caplog)
    _completed(env)
    assert _warned(caplog) and env.proposed == [] and _errors(caplog, END) == []


@pytest.mark.asyncio
async def test_no_end_state_writes_nothing_and_clears_nothing(monkeypatch, registry, caplog):  # noqa: F811
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY)
    monkeypatch.setattr(handler.rc3_episode_state, "episode_end_state", lambda *a, **k: None)
    await _cut(env, caplog)
    assert env.end_writes == [] and _stored(env) == STALE and len(env.proposed) == 1
    assert _errors(caplog, END) == [] and not _warned(caplog)


@pytest.mark.asyncio
async def test_a_direction_that_is_not_current_writes_nothing(monkeypatch, caplog):
    doc = {**c4._stamped_doc(None, monkeypatch), "sceneGraphDigest": "older"}
    env = _env(monkeypatch, doc, *CARRY)  # no reader registered: nothing may read the stamps either
    await _cut(env, caplog)
    assert env.end_writes == [] and _stored(env) == STALE and env.proposed == []
    assert _errors(caplog, END) == [] and not _warned(caplog)


@pytest.mark.asyncio
async def test_without_carry_forward_nothing_is_read_or_written(monkeypatch, registry, caplog):  # noqa: F811
    env = _env(monkeypatch, c4._stamped("missing reader", monkeypatch, registry), "rc3_scene_graph_enabled")
    await _cut(env, caplog)
    _completed(env)
    assert env.end_writes == [] and _stored(env) == STALE and env.proposed == []
    assert _errors(caplog, END) == [] and not _warned(caplog)


@pytest.mark.asyncio
async def test_a_paid_sound_failure_still_keeps_the_end_state(monkeypatch, registry, caplog):  # noqa: F811
    """The 401 case: the sound ships unmixed (fail-open), the cut is final and the end state is stored as before."""
    registry()
    env = _env(monkeypatch, c4._stamped_doc(None, monkeypatch), *CARRY, "rc3_sound_bed_enabled")

    async def broken(**kwargs):
        raise RuntimeError("ElevenLabs /sound-generation answered 401")

    monkeypatch.setattr(handler.rc3_sound, "lay_sound", broken)
    await _cut(env, caplog)
    cut = env.runs.cut()
    assert cut["soundBed"]["mixed"] is False and "401" in cut["soundBed"]["error"] and cut["error"] is None
    assert env.runs.final == [] and _stored(env)["cutJobId"] == JOB and _errors(caplog, END) == []


@pytest.mark.asyncio
async def test_a_re_cut_restores_the_end_state(monkeypatch, registry, caplog):  # noqa: F811
    env = _env(monkeypatch, c4._stamped("missing reader", monkeypatch, registry), *CARRY)
    await _cut(env, caplog)
    assert _stored(env) is None
    registry()
    env.runs.cut_writes.clear()
    await _cut(env, caplog)
    assert _stored(env)["cutJobId"] == JOB and _stored(env)["stateModel"] == "rc4.1"
    assert (await _next_episode(env, monkeypatch))[1] == "proj-1"


# --- with P4-C-4: the end state never changes what the cut is ---------------------------------------------------------


@pytest.mark.parametrize("contract,sound,final,code,blocking", [
    (False, False, True, None, None),
    (False, True, False, "state_unavailable", None),
    (True, False, True, None, []),
    (True, True, False, None, ["state_unavailable"]),
])
@pytest.mark.asyncio
async def test_the_end_state_is_cleared_whatever_the_cut_s_verdict(
        monkeypatch, registry, caplog, contract, sound, final, code, blocking):  # noqa: F811
    flags = (*CARRY, "rc3_sound_bed_enabled") if sound else CARRY
    env = _env(monkeypatch, c4._stamped("missing reader", monkeypatch, registry), *flags, contract=contract)
    await _cut(env, caplog)
    _completed(env)
    cut = env.runs.cut()
    assert (cut["error"] or {}).get("code") == code
    assert (cut["manifest"]["blocking"] if contract else None) == blocking
    assert env.runs.final == []  # #1105 R2: no cut writes finalVideoUrl, whatever the verdict
    assert env.end_writes == [("proj-1", None)] and len(_errors(caplog, END)) == 1
    assert env.paid == []
