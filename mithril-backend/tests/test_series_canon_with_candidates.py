"""P0C-SW-2's series comparison in ``_series_canon`` on both paths after the merge of #1077 (sandbox sync, 2026-12-05):
the project read inside ``_series_canon`` (``rc3_candidates_enabled`` off) and the project document the candidate
lookup read and passed in (switch on). Adopted from the sync review's probe (SYNC-R-L1). Offline."""

from __future__ import annotations

import asyncio

import pytest

from app.core.series_link import bind_checked_series
from app.workers.handlers import rc3_script_generation as handler
from app.workers.handlers import rc3_voices
from tests.test_p0c_sw2_job_series import OWNER, _attempt, _checked_then, access, env  # noqa: F401 (env: fixture)
from tests.test_rc3_script_handler import _run, script_reply, story_reply
from tests.test_rc3_script_handler import env as script_env  # noqa: F401 (fixture)

GLOSSARY = [{"name": "에이", "type": "CHARACTER", "variants": [{"id": "C_A"}]}]


def _job(project_id):
    from types import SimpleNamespace

    return SimpleNamespace(id="j1", project_id=project_id, user_id="u1")


# --- unit level: _series_canon with the project document passed in (the candidate path) --------------------------------


def _canon_with_doc(monkeypatch, project_id, doc_reader):
    monkeypatch.setattr(handler, "get_rc3_run_service", access.get_rc3_run_service)

    async def read():
        doc = await doc_reader()
        return await handler._series_canon(_job(project_id), GLOSSARY, doc)

    return read


@pytest.mark.asyncio
async def test_passed_doc_of_the_checked_series_reads_that_series_only(env, monkeypatch):
    store = access.get_rc3_run_service()
    canon = await _attempt(_checked_then("own-series", OWNER,
                                         _canon_with_doc(monkeypatch, "own-series",
                                                         lambda: store.get_project("own-series"))))
    assert canon and env.masters_read == ["s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("moved_to", ["s-theirs", "s-own2", None, ""])
async def test_passed_doc_read_after_the_link_moved_reads_no_master(env, monkeypatch, moved_to):
    """The candidate lookup read the project after the job's check and after the link moved: refused, no master."""
    store = access.get_rc3_run_service()
    canon = await _attempt(_checked_then("own-series", OWNER,
                                         _canon_with_doc(monkeypatch, "own-series",
                                                         lambda: store.get_project("own-series")),
                                         moved_to=moved_to))
    assert canon == [] and env.masters_read == []


@pytest.mark.asyncio
async def test_passed_doc_read_before_the_link_moved_reads_only_the_checked_series(env, monkeypatch):
    """The window the reuse could open: the doc was read, then the link moved, then canon ran on the stale doc. The
    series read is still the checked one (never the new link), so nothing outside the check is reached."""
    store = access.get_rc3_run_service()

    async def stale_then_move():
        doc = await store.get_project("own-series")
        store.projects["own-series"]["seriesId"] = "s-theirs"
        return doc

    canon = await _attempt(_checked_then("own-series", OWNER, _canon_with_doc(monkeypatch, "own-series",
                                                                              stale_then_move)))
    assert env.masters_read == ["s-own"] and canon


@pytest.mark.asyncio
async def test_passed_doc_naming_a_series_after_a_no_series_check_reads_no_master(env, monkeypatch):
    async def forged():
        return {"ownerId": "u1", "seriesId": "s-theirs"}

    canon = await _attempt(_checked_then("solo", OWNER, _canon_with_doc(monkeypatch, "solo", forged)))
    assert canon == [] and env.masters_read == []


# --- handler level: the whole script job, switch on and off ----------------------------------------------------------


def _handler_world(script_env, monkeypatch, series_id, *, candidates):
    reads, masters = [], []

    async def get_project(project_id):
        reads.append(project_id)
        return {"rc3Candidate": "no_purpose_rules", "seriesId": series_id}

    async def load_masters(sid):
        masters.append(sid)
        return []

    monkeypatch.setattr(script_env.runs, "get_project", get_project, raising=False)
    monkeypatch.setattr(rc3_voices, "load_masters", load_masters)
    monkeypatch.setattr(handler.settings, "rc3_candidates_enabled", candidates)
    monkeypatch.setattr(handler.settings, "rc3_series_canon_enabled", True)
    return reads, masters


async def _checked_job(script_env, checked):
    async def body():
        bind_checked_series("proj-1", checked)  # what may_run records for the job's task
        return await _run(script_env, [story_reply(), script_reply()])

    return await asyncio.create_task(body())


@pytest.mark.asyncio
@pytest.mark.parametrize("candidates", [False, True], ids=["switch-off", "switch-on"])
async def test_handler_reads_no_master_of_a_series_other_than_the_checked_one(script_env, monkeypatch, candidates):
    reads, masters = _handler_world(script_env, monkeypatch, "s-theirs", candidates=candidates)
    result = await _checked_job(script_env, "s-own")
    assert result["status"] == "completed"
    assert masters == []
    assert len(reads) == 1  # one project read on either path
    assert ("candidate" in script_env.runs.doc) is candidates


@pytest.mark.asyncio
@pytest.mark.parametrize("candidates", [False, True], ids=["switch-off", "switch-on"])
async def test_handler_reads_the_checked_series(script_env, monkeypatch, candidates):
    reads, masters = _handler_world(script_env, monkeypatch, "s-own", candidates=candidates)
    result = await _checked_job(script_env, "s-own")
    assert result["status"] == "completed"
    assert masters == ["s-own"] and len(reads) == 1
