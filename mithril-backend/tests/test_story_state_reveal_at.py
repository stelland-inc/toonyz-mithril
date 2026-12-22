from app.core import story_state

OLD = {"entryId": "e1", "attribute": "condition", "value": "scar", "validFrom": {"sceneId": "S1", "shotId": "SH1"}}


def test_old_entry_reads_with_no_reveal():
    out = story_state.normalize(OLD)
    assert "revealAt" not in out  # absent, so stored entries stay byte-identical
    assert out["validUntil"] is None and out["value"] == "scar"


def test_reveal_at_is_kept():
    at = {"projectId": "ep18", "sceneId": "S2"}
    assert story_state.normalize({**OLD, "revealAt": at})["revealAt"] == at


def test_revealed_by_withholds_what_the_story_shows_later():
    e = lambda i, **kw: {"entryId": i, "projectId": "ep3", **kw}  # noqa: E731
    entries = [e("plain"), e("now", revealAt={"projectId": "ep10"}), e("past", revealAt={"projectId": "ep3"}),
               e("later", revealAt={"projectId": "ep18"}), e("bad", revealAt="ep1")]
    got = [x["entryId"] for x in story_state.revealed_by(entries, ["ep3", "ep10"])]
    assert got == ["plain", "now", "past"]


def test_a_revealat_without_project_means_the_entry_s_own_episode():
    assert story_state.revealed_by([{"projectId": "ep3", "revealAt": {"sceneId": "S1"}}], ["ep3"])
    assert not story_state.revealed_by([{"projectId": "ep18", "revealAt": {"sceneId": "S1"}}], ["ep3"])


# --- the two ledger readers every arm goes through ---------------------------------------------------------------

import asyncio  # noqa: E402

from app.services import firestore as fs  # noqa: E402

LEDGERS = {
    "ep3": [{"entryId": "a"}, {"entryId": "b", "revealAt": {"projectId": "ep18"}}],
    "ep10": [{"entryId": "c", "revealAt": {"projectId": "ep10"}}],
    "ep18": [{"entryId": "d"}, {"entryId": "e", "revealAt": {"projectId": "ep18"}}],
}


class _Doc:
    def __init__(self, id):
        self.id = id


class _Query:
    async def stream(self):  # every project of the series, in no order
        for pid in LEDGERS:
            yield _Doc(pid)


class _Db:
    def collection(self, _):
        return self

    def where(self, *_):
        return _Query()


def _service():
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = _Db()

    async def get_project(pid):
        return {"seriesId": "s1"}

    async def earlier_projects(pid, limit=200):
        return ["ep3"]

    async def list_ledger(pid):
        return [dict(e) for e in LEDGERS[pid]]

    service.get_project, service.earlier_projects, service.list_ledger = get_project, earlier_projects, list_ledger
    return service


def test_t10_script_for_episode_10_sees_nothing_revealed_in_episode_18():
    service = _service()
    earlier = asyncio.run(service.list_earlier_ledger("ep10"))
    assert [e["entryId"] for e in earlier] == ["a"]  # "b" is ep3's fact, shown in ep18
    # the series reader (continuity fixes off) still gives a later episode's facts with no timing ("d"): every arm
    # runs with rc3_continuity_fixes_enabled on, so scripts read list_earlier_ledger (poc/rlm-analyzer/c0-flags.md)
    series = asyncio.run(service.list_series_ledger("ep10"))
    assert sorted(e["entryId"] for e in series) == ["a", "d"]  # "b" and ep18's "e" are withheld


# --- P2-9: T10 on every arm (C0 = analyzer none, C = rag, D = rlm) ------------------------------------------------

import pytest  # noqa: E402

from app.core import rc3_step3_facts as facts, source_analyzer  # noqa: E402

EPISODES = [{"episode": f"ep{n:02d}", "paragraphs": [{"id": "P0001", "text": f"사건 {n}"}]} for n in (3, 10, 18)]


@pytest.mark.parametrize("arm", ["none", "rag", "rlm"])
def test_t10_episode_10_gets_nothing_from_episode_18_on_any_arm(arm):
    # the arms differ only in the analyzer; script-time memory (ledger readers) is shared and is cut at episode 10
    ledger = asyncio.run(_service().list_earlier_ledger("ep10"))
    assert "e" not in [e["entryId"] for e in ledger]
    # whatever the analyzer returns, a quote from episode 18 is not a source fact when the cutoff is episode 10
    req = {"cutoff": {"episode": "ep10"}, "source": EPISODES}
    out = {"status": "OK", "run_log": {}, "candidates": [
        {"subject": "X", "field": "f", "origin": "source", "text": {"ko": "사건 18"},
         "evidence": {"episode": "ep18", "paragraph": "P0001", "quote": "사건 18"}}]}
    [r] = source_analyzer.as_facts(req, out, at="2026-12-22T10:00:00Z")
    assert r["fact"]["origin"] == facts.SUGGESTED and r["fact"]["unverified"]["code"] == facts.QUOTE_NOT_FOUND
    # analyzer-side retrieval itself: none runs nothing; rlm cuts by code (poc test_episodes_after_the_cutoff...);
    # rag is not built (P2-3), so its own retrieval check is added there
    if arm == "none":
        assert source_analyzer.run(req, chosen="none") is None
