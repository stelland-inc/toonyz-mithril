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
