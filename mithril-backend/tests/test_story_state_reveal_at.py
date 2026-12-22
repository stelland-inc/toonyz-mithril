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


def test_knows_from_answers_per_character_and_carries_across_episodes():
    # fixture T04: 서하 learns in ep06 that 윤오 is 해랑, a fact that began in ep02
    fact = {"projectId": "ep2", "knowsFrom": {"seoha": {"projectId": "ep6"}, "haerang": {"sceneId": "S1"},
                                              "bad": "ep1"}}
    upto = lambda n: [f"ep{i}" for i in range(1, n + 1)]  # noqa: E731
    assert not story_state.knows(fact, "seoha", upto(5))
    assert story_state.knows(fact, "seoha", upto(6)) and story_state.knows(fact, "seoha", upto(8))
    assert story_state.knows(fact, "haerang", upto(2))  # no projectId: the entry's own episode
    assert not story_state.knows(fact, "dogyeong", upto(8)) and not story_state.knows(fact, "bad", upto(8))
    assert not story_state.knows(OLD, "seoha", upto(8))
    assert story_state.normalize({**OLD, **fact})["knowsFrom"] == fact["knowsFrom"]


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

from app.core import rc3_step3_facts as facts, source_analyzer  # noqa: E402

EPISODES = [{"episode": f"ep{n:02d}", "paragraphs": [{"id": "P0001", "text": f"사건 {n}"}]} for n in (3, 10, 18)]


def test_t10_episode_10_gets_nothing_from_episode_18_on_any_arm():
    # the arms differ only in the analyzer; script-time memory (ledger readers) is shared and is cut at episode 10:
    # nothing from ep18 ("e") and nothing revealed in ep18 ("b", an ep3 fact)
    ledger = asyncio.run(_service().list_earlier_ledger("ep10"))
    assert not {"b", "e"} & {e["entryId"] for e in ledger}
    # whatever the analyzer returns, a quote from episode 18 is not a source fact when the cutoff is episode 10
    req = {"cutoff": {"episode": "ep10"}, "source": EPISODES}
    out = {"status": "OK", "run_log": {}, "candidates": [
        {"subject": "X", "field": "f", "origin": "source", "text": {"ko": "사건 18"},
         "evidence": {"episode": "ep18", "paragraph": "P0001", "quote": "사건 18"}}]}
    [r] = source_analyzer.as_facts(req, out, at="2026-12-22T10:00:00Z")
    assert r["fact"]["origin"] == facts.SUGGESTED and r["fact"]["unverified"]["code"] == facts.QUOTE_NOT_FOUND
    # each analyzer's own retrieval is checked where it lives: none runs nothing (test_source_analyzer_switch.py), rlm
    # cuts by code (poc/rlm-analyzer test_episodes_after_the_cutoff_are_never_given), rag with P2-3
