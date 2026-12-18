"""Audit P1.1 (STY-01/08/09; intent rc3-every-run-drops-different-moments): the fidelity contract.

Every 2026-11-13 rerun dropped different moments and reworded lines while check_script passed: the
package's locks name beat and event ids the model re-mints each run. The contract is anchored on the
source's line paragraphs. The lines below are synthetic (no client text in the repository).
"""

import json
from types import SimpleNamespace

import pytest

from app.core import rc3_fidelity as fid
from app.core import rc3_workflow
from app.workers.handlers import rc3_script_generation as handler
from tests.test_rc3_script_handler import SOURCE, _run, env, script_reply, story_reply  # noqa: F401

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

PARAGRAPHS = [
    {"id": "P0001", "text": "그날 밤, 소녀가 말했다. “내일 다시 올게.” 소년은 고개를 끄덕였다."},
    {"id": "P0002", "text": "“약속이야.” “응, 약속.”"},
    {"id": "P0003", "text": "아침이 밝았다. 그녀는 늦잠을 잤다."},
]


def _run_doc(revision):
    """The run doc the script job reads its story from (``source.sourceRevision`` is stamped at submit)."""
    async def get_run(project_id, run_id):
        return {"source": {"sourceRevision": revision, "partIndex": 0}}

    return get_run


def beat(beat_id, text, refs, kind="dialogue", actor="A1"):
    return {"beat_id": beat_id, "kind": kind, "text": text, "source_refs": refs,
            "actor_refs": [actor] if kind == "dialogue" else [], "delivery": "spoken" if kind == "dialogue" else "visual"}


def script(*beats):
    return {"scenes": [{"scene_id": "S1", "beats": list(beats)}]}


def test_quoted_lines_and_moments_are_the_candidates():
    pack = {"events": [{"event_id": "E9", "source_refs": ["P0003"], "cause": "늦잠", "result": "지각"}]}
    c = fid.candidates(PARAGRAPHS, pack)
    assert [(x["sourceRef"], x["text"]) for x in c["lines"]] == [
        ("P0001", "내일 다시 올게."), ("P0002", "약속이야."), ("P0002", "응, 약속.")]
    assert c["moments"][0]["sourceRefs"] == ["P0003"] and c["moments"][0]["description"] == "늦잠 → 지각"


def test_the_stored_contract_keeps_only_known_sources():
    contract = fid.clean_contract({
        "lockedLines": [{"text": "내일 다시 올게.", "sourceRef": "P0001"}, {"text": "  "}, {"text": "x", "sourceRef": "P9999"}],
        "requiredMoments": [{"sourceRefs": ["P0003", "P9999"]}, {"sourceRefs": ["P9999"]}],
        "dialoguePolicy": "bogus",
    }, {"P0001", "P0002", "P0003"})
    assert [line["sourceRef"] for line in contract["lockedLines"]] == ["P0001", None]
    assert [m["sourceRefs"] for m in contract["requiredMoments"]] == [["P0003"]]
    assert contract["dialoguePolicy"] == "light_edit" and len(contract["digest"]) == 64


def test_every_dialogue_beat_gets_a_verbatim_record():
    record = fid.verbatim_record(script(
        beat("B1", "내일 다시 올게.", ["P0001"]),
        beat("B2", "내일 다시", ["P0001"]),
        beat("B3", "약속이야. 응, 약속.", ["P0002"]),
        beat("B4", "내일 꼭 다시 올게!", ["P0001"]),
        beat("B5", "전혀 다른 말이다", ["P0001"]),
        beat("B6", "늦었어!", ["P0003"]),
        beat("B7", "아침이다", ["P0003"], kind="action"),
    ), PARAGRAPHS)
    assert {k: v["class"] for k, v in record.items()} == {
        "B1": "verbatim", "B2": "trimmed", "B3": "merged", "B4": "paraphrased", "B5": "invented", "B6": "unquoted"}


def test_a_locked_line_must_survive_word_for_word_with_its_speaker():
    """STY-T01 (in code): locked lines and required moments hold whatever the beat ids are."""
    contract = fid.clean_contract({
        "lockedLines": [{"lineId": "L1", "text": "내일 다시 올게.", "speakerName": "소녀"}],
        "requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0003"]}],
    })
    names = {"A1": "소녀", "A2": "소년"}
    kept = script(beat("X7", "“내일 다시 올게.”", ["P0001"]), beat("X8", "아침", ["P0003"], kind="action"))
    assert fid.check(kept, PARAGRAPHS, contract, names) == ([], {})
    reworded = script(beat("X7", "내일 또 올게.", ["P0001"]), beat("X8", "아침", ["P0003"], kind="action"))
    assert fid.check(reworded, PARAGRAPHS, contract, names)[0] == [fid.LOCKED_LINE_CHANGED]
    wrong_speaker = script(beat("X7", "내일 다시 올게.", ["P0001"], actor="A2"), beat("X8", "아침", ["P0003"], kind="action"))
    assert fid.check(wrong_speaker, PARAGRAPHS, contract, names)[0] == [fid.LOCKED_LINE_CHANGED]
    dropped = script(beat("X1", "다른 장면", ["P0002"], kind="action"))
    codes, where = fid.check(dropped, PARAGRAPHS, contract, names)
    assert codes == [fid.LOCKED_LINE_MISSING, fid.REQUIRED_MOMENT_MISSING]
    assert where == {fid.LOCKED_LINE_MISSING: ["L1"], fid.REQUIRED_MOMENT_MISSING: ["M1"]}


def test_invented_dialogue_is_an_error_only_under_verbatim_default():
    made_up = script(beat("B5", "전혀 다른 말이다", ["P0001"]))
    assert fid.check(made_up, PARAGRAPHS, fid.clean_contract({"dialoguePolicy": "light_edit"}))[0] == []
    codes, where = fid.check(made_up, PARAGRAPHS, fid.clean_contract({"dialoguePolicy": "verbatim_default"}))
    assert codes == [fid.DIALOGUE_INVENTED] and where[fid.DIALOGUE_INVENTED] == ["B5"]


def test_no_contract_checks_nothing():
    assert fid.check(script(beat("B5", "x", ["P0001"])), PARAGRAPHS, None) == ([], {})
    assert fid.editorial_inputs(None) == {}


def test_every_contract_code_has_a_repair_path():
    for code in fid.CODES:
        assert code in rc3_workflow.REPAIRS


# --- the script run reads and enforces the contract -------------------------------------------

@pytest.mark.asyncio
async def test_the_run_gives_02_the_contract_and_checks_the_script(env, monkeypatch):  # noqa: F811
    # Audit F2: a contract stamped with this run's story (revision and text digest) applies as before.
    contract = fid.clean_contract({
        "lockedLines": [{"lineId": "L1", "text": "이 문장은 대본에 없다", "sourceRef": "P0001"}],
        "requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0001"]}],
        "dialoguePolicy": "light_edit",
    })
    contract = {**contract, **fid.stamp({"sourceRevision": "rev-1", "textDigest": fid.text_digest(SOURCE)})}
    reads = []

    async def get_fidelity_contract(project_id, part_index):
        reads.append((project_id, part_index))
        return {**contract, "version": 3}

    env.runs.get_fidelity_contract = get_fidelity_contract
    env.runs.get_run = _run_doc("rev-1")
    env.job.part_index = 0
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", True)
    await _run(env, [story_reply(), script_reply()])

    payload = json.loads(env.provider.calls[1]["prompt"])
    assert payload["editorial_contract"]["locked_dialogue"] == [
        {"text": "이 문장은 대본에 없다", "speaker": None, "source_ref": "P0001"}]
    assert payload["editorial_contract"]["must_keep_source_refs"][0]["source_refs"] == ["P0001"]
    doc = env.runs.doc
    assert fid.LOCKED_LINE_MISSING in doc["checkErrors"]
    assert doc["checkErrorRefs"][fid.LOCKED_LINE_MISSING] == ["L1"]
    assert doc["fidelity"]["contractVersion"] == 3 and isinstance(doc["fidelity"]["verbatim"], dict)
    assert reads == [("proj-1", 0)]


@pytest.mark.asyncio
async def test_without_the_gate_the_run_is_unchanged(env):  # noqa: F811
    env.runs.get_fidelity_contract = lambda *a: pytest.fail("not read")
    await _run(env, [story_reply(), script_reply()])
    assert "fidelity" not in env.runs.doc and env.runs.doc["checkErrors"] == []


# --- the routes --------------------------------------------------------------------------------

def _allow_access(monkeypatch, route):
    """Phase 0 P0-5: the routes check the project (owner or admin) first; here the check is a recorder that allows,
    and the caller asserts what it was asked. The check itself is tested in ``test_sr3_p0_5_access.py``."""
    asked = []

    async def check(project_id, user):
        asked.append((project_id, user.uid))

    monkeypatch.setattr(route, "require_project_access", check)
    return asked


@pytest.mark.asyncio
async def test_the_route_stores_a_cleaned_contract(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    stored = []

    async def set_fidelity_contract(project_id, part_index, contract, editor):
        stored.append((project_id, part_index, contract, editor))
        return {**contract, "version": 1}

    async def get_run(project_id, run_id):
        return {"source": {"s3Key": "k"}}

    async def download(key, **_):
        return "\n\n".join(p["text"] for p in PARAGRAPHS)

    service = SimpleNamespace(set_fidelity_contract=set_fidelity_contract, get_run=get_run)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(route, "download_text_object", download)
    asked = _allow_access(monkeypatch, route)
    request = route.Rc3FidelityContractRequest(
        project_id="p", part_index=0, run_id="r",
        locked_lines=[{"text": "내일 다시 올게.", "sourceRef": "P0001"}, {"text": "x", "sourceRef": "P0099"}],
        required_moments=[{"sourceRefs": ["P0003"], "description": "늦잠"}], dialogue_policy="verbatim_default")
    out = await route.put_rc3_fidelity(request, SimpleNamespace(uid="u1"))
    assert out["contract"]["version"] == 1
    _, _, contract, editor = stored[0]
    assert [line["sourceRef"] for line in contract["lockedLines"]] == ["P0001", None]
    assert contract["dialoguePolicy"] == "verbatim_default" and editor["id"] == "u1"
    assert asked == [("p", "u1")]  # always checked, the workflow setting off (P0-5)


# --- follow-up: put the locked line back (sandbox QA 2026-11-15) -----------------------------------

def locked(*pairs, speaker=None):
    return {"lockedLines": [{"lineId": lid, "text": text, "sourceRef": ref, "speakerName": speaker}
                            for lid, text, ref in pairs], "requiredMoments": [], "dialoguePolicy": "light_edit"}


def test_a_trimmed_locked_line_goes_back_into_its_beat_word_for_word():
    contract = locked(("L1", "내일 다시 올게.", "P0001"))
    fixed, repairs = fid.restore_locked_lines(script(beat("B1", "내일 올게.", ["P0001"])), PARAGRAPHS, contract)
    assert repairs == [{"beatId": "B1", "lineIds": ["L1"], "from": "내일 올게.", "to": "내일 다시 올게."}]
    assert fixed["scenes"][0]["beats"][0]["text"] == "내일 다시 올게."
    assert fid.check(fixed, PARAGRAPHS, contract) == ([], {})


def test_a_merged_beat_keeps_every_cited_line_in_source_order():
    """The model merged a locked line with the next one; both come back verbatim."""
    paragraphs = [*PARAGRAPHS, {"id": "P0004", "text": "“그러니까 우리 이제 가자.”"}]
    contract = locked(("L2", "약속이야.", "P0002"))
    fixed, repairs = fid.restore_locked_lines(
        script(beat("B3", "약속… 이제 가자.", ["P0004", "P0002"])), paragraphs, contract)
    assert repairs[0]["to"] == "약속이야. 응, 약속. 그러니까 우리 이제 가자."


def test_a_missing_line_or_another_speakers_beat_is_left_to_the_pd():
    contract = locked(("L1", "내일 다시 올게.", "P0001"))
    untouched = script(beat("B6", "늦었어!", ["P0003"]))
    assert fid.restore_locked_lines(untouched, PARAGRAPHS, contract) == (untouched, [])
    named = locked(("L1", "내일 다시 올게.", "P0001"), speaker="소녀")
    other = script(beat("B1", "내일 올게.", ["P0001"], actor="A2"))
    assert fid.restore_locked_lines(other, PARAGRAPHS, named, {"A2": "소년"})[1] == []
    assert fid.restore_locked_lines(other, PARAGRAPHS, None)[1] == []


def test_a_changed_locked_line_has_an_automatic_repair():
    assert rc3_workflow.repairs_for(fid.LOCKED_LINE_CHANGED)[0] == rc3_workflow.AUTO


# --- audit F2: a contract made for another story is not used -------------------------------------------------------------
#
# The paid E2E check of 2026-11-21 (frozen project IvPq…): a contract saved for story 1 was still given to 02 after the
# PD applied story 2, which raised LOCKED_LINE_MISSING and REQUIRED_MOMENT_MISSING on a script that had no such problem.

STALE_LINE = "이 대사는 앞 이야기의 대사다"  # synthetic: a line of the earlier story, not in SOURCE


def _contract(lines, moments=(), policy="verbatim_default", story=None, version=1):
    contract = fid.clean_contract({"lockedLines": list(lines), "requiredMoments": list(moments), "dialoguePolicy": policy})
    return {**contract, **fid.stamp(story), "version": version}


def _this_story(revision="rev-2", text=None):
    return {"sourceRevision": revision, "textDigest": fid.text_digest(SOURCE if text is None else text)}


EARLIER = _contract([{"lineId": "L1", "text": STALE_LINE, "sourceRef": "P0001"}],
                    [{"momentId": "M9", "sourceRefs": ["P0001"], "description": "앞 이야기의 장면"}],
                    story=_this_story(revision="rev-1", text="앞 이야기의 본문."))


async def _script_run(env, monkeypatch, contract, revision="rev-2"):  # noqa: F811
    async def get_fidelity_contract(project_id, part_index):
        return contract

    env.runs.get_fidelity_contract = get_fidelity_contract
    env.runs.get_run = _run_doc(revision)
    env.job.part_index = 0
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", True)
    await _run(env, [story_reply(), script_reply()])
    return json.loads(env.provider.calls[1]["prompt"])["editorial_contract"], env.runs.doc


def _assert_nothing_of_it_reached_02(editorial):
    assert editorial["locked_dialogue"] == []  # the package's own empty list, not the contract's lines
    assert "must_keep_source_refs" not in editorial and "dialogue_policy" not in editorial
    assert STALE_LINE not in json.dumps(editorial, ensure_ascii=False)


def test_the_selection_rule_on_its_own():
    here = _this_story()
    ok = _contract([{"text": "x", "sourceRef": "P0001"}], story=here)
    assert fid.select_contract(ok, here) == (ok, None)
    assert fid.select_contract(None, here) == (None, None)
    other_story = _contract([{"text": "x", "sourceRef": "P0001"}], story=_this_story(revision="rev-1"))
    other_part = _contract([{"text": "x", "sourceRef": "P0001"}], story=_this_story(text="다른 부분의 본문."))
    legacy = _contract([{"text": "x", "sourceRef": "P0001"}])  # saved before stamping
    reasons = {name: fid.select_contract(c, here)[1]["skipped"]
               for name, c in (("story", other_story), ("part", other_part), ("legacy", legacy))}
    assert reasons == {"story": fid.STORY_CHANGED, "part": fid.PART_CHANGED, "legacy": fid.UNVERIFIED}
    _, record = fid.select_contract(ok, None)
    assert record == {"skipped": fid.STORY_UNKNOWN, "contractVersion": 1, "contractDigest": ok["digest"]}
    # A project made before revisions existed: no revision on either side, the same text, the same contract.
    unrevised = _contract([{"text": "x", "sourceRef": "P0001"}], story=_this_story(revision=None))
    assert fid.select_contract(unrevised, _this_story(revision=None))[0] is unrevised


@pytest.mark.asyncio
async def test_a_contract_of_this_story_still_reaches_02_and_checks_the_script(env, monkeypatch):  # noqa: F811
    here = _contract([{"lineId": "L1", "text": STALE_LINE, "sourceRef": "P0001"}], policy="light_edit",
                     story=_this_story())
    editorial, doc = await _script_run(env, monkeypatch, here)
    assert editorial["locked_dialogue"] == [{"text": STALE_LINE, "speaker": None, "source_ref": "P0001"}]
    assert editorial["dialogue_policy"] == "light_edit"
    assert doc["checkErrorRefs"][fid.LOCKED_LINE_MISSING] == ["L1"]
    assert doc["fidelity"]["contractDigest"] == here["digest"] and "skipped" not in doc["fidelity"]


@pytest.mark.asyncio
async def test_a_contract_of_an_earlier_story_never_reaches_02(env, monkeypatch):  # noqa: F811
    editorial, doc = await _script_run(env, monkeypatch, EARLIER)
    _assert_nothing_of_it_reached_02(editorial)
    assert fid.LOCKED_LINE_MISSING not in doc["checkErrors"] and fid.REQUIRED_MOMENT_MISSING not in doc["checkErrors"]
    assert doc["fidelity"] == {"skipped": fid.STORY_CHANGED, "contractVersion": 1, "contractDigest": EARLIER["digest"]}
    assert "lockedLineRepairs" not in doc


@pytest.mark.asyncio
async def test_a_contract_of_another_part_text_never_reaches_02(env, monkeypatch):  # noqa: F811
    # Same applied story, but the part's text is not the text the contract was made from (a new split, an edit).
    other_part = _contract([{"lineId": "L1", "text": STALE_LINE, "sourceRef": "P0001"}],
                           story=_this_story(text="그녀는 소리쳤다.\n\n도와줘! 그리고 더 있었다."))
    editorial, doc = await _script_run(env, monkeypatch, other_part)
    _assert_nothing_of_it_reached_02(editorial)
    assert doc["fidelity"]["skipped"] == fid.PART_CHANGED


@pytest.mark.asyncio
@pytest.mark.parametrize("line", [
    {"lineId": "L1", "text": STALE_LINE, "sourceRef": "P0001"},  # a line of another story
    {"lineId": "L1", "text": "도와줘!", "sourceRef": "P0002"},  # a line this text does have, at that paragraph
])
async def test_an_unstamped_contract_is_never_used(env, monkeypatch, line):  # noqa: F811
    # Made before stamping: its lines could be checked against the text, but not whether its must-have scenes still
    # mean the same thing, so it fails closed whatever its lines say. Saving it again stamps it.
    legacy = _contract([line], [{"momentId": "M1", "sourceRefs": ["P0001"], "description": "장면"}])
    editorial, doc = await _script_run(env, monkeypatch, legacy)
    assert editorial["locked_dialogue"] == [] and line["text"] not in json.dumps(editorial, ensure_ascii=False)
    assert "must_keep_source_refs" not in editorial and "dialogue_policy" not in editorial
    assert doc["fidelity"] == {"skipped": fid.UNVERIFIED, "contractVersion": 1, "contractDigest": legacy["digest"]}
    assert fid.DIALOGUE_INVENTED not in doc["checkErrors"]  # its verbatim_default policy is not applied either


@pytest.mark.asyncio
async def test_without_the_runs_story_a_contract_is_not_used(env, monkeypatch):  # noqa: F811
    async def broken(project_id, run_id):
        raise RuntimeError("firestore down")

    async def get_fidelity_contract(project_id, part_index):
        return _contract([{"text": STALE_LINE, "sourceRef": "P0001"}], story=_this_story())

    env.runs.get_fidelity_contract = get_fidelity_contract
    env.runs.get_run = broken
    env.job.part_index = 0
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", True)
    await _run(env, [story_reply(), script_reply()])
    _assert_nothing_of_it_reached_02(json.loads(env.provider.calls[1]["prompt"])["editorial_contract"])
    assert env.runs.doc["fidelity"]["skipped"] == fid.STORY_UNKNOWN and env.runs.doc["status"] == "ready"


# --- audit F2: the edit route chooses the same way -------------------------------------------------------------------------

EDIT_SOURCE = "그녀는 소리쳤다. “도와줘!”"


class _EditRuns:
    def __init__(self, run, contract):
        self.run, self.contract, self.edits = run, contract, []

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_fidelity_contract(self, project_id, part_index):
        return self.contract

    async def apply_script_edit(self, *args, **kwargs):
        self.edits.append(kwargs)
        return len(args[5])


def _edit_env(monkeypatch, contract):
    from app.api.routes import rc3_script_jobs as route
    from app.core import rc3_script as core
    from tests.test_rc3_script_route import PACK, _script

    script = _script()
    run = {"status": "ready", "script": script, "storyPack": PACK, "views": core.render_views(script, PACK),
           "source": {"s3Key": "k", "sourceRevision": "rev-2", "partIndex": 0}}
    runs = _EditRuns(run, contract)

    async def download(key, **_):
        return EDIT_SOURCE

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(route, "download_text_object", download)
    monkeypatch.setattr(route.get_settings(), "rc3_fidelity_contract_enabled", True)
    from app.models.job import Rc3ScriptEditRequest

    request = Rc3ScriptEditRequest(project_id="p", run_id="r", editor={"id": "u1", "name": "PD"},
                                   base_digest=run["views"]["scriptDigest"], beat_id="B2", text="살려줘!")
    return route, runs, request


LOCK_HELP = [{"lineId": "L1", "text": "도와줘!", "sourceRef": "P0001"}]  # the line the edit replaces


@pytest.mark.asyncio
async def test_an_edit_is_still_checked_against_this_storys_contract(monkeypatch):
    from fastapi import HTTPException

    here = _contract(LOCK_HELP, policy="light_edit", story={"sourceRevision": "rev-2",
                                                            "textDigest": fid.text_digest(EDIT_SOURCE)})
    route, runs, request = _edit_env(monkeypatch, here)
    with pytest.raises(HTTPException) as refused:
        await route.edit_rc3_script(request, SimpleNamespace(uid="u1"))
    assert refused.value.status_code == 422 and fid.LOCKED_LINE_MISSING in refused.value.detail["errors"]
    assert runs.edits == []


@pytest.mark.asyncio
@pytest.mark.parametrize("contract, reason", [
    (_contract(LOCK_HELP, story={"sourceRevision": "rev-1", "textDigest": fid.text_digest(EDIT_SOURCE)}),
     fid.STORY_CHANGED),
    (_contract(LOCK_HELP, story={"sourceRevision": "rev-2", "textDigest": fid.text_digest("다른 본문.")}),
     fid.PART_CHANGED),
    (_contract([{"lineId": "L1", "text": STALE_LINE, "sourceRef": "P0001"}]), fid.UNVERIFIED),
    (_contract(LOCK_HELP), fid.UNVERIFIED),  # unstamped, even though its line is in this text
])
async def test_an_edit_is_not_checked_against_another_storys_contract(monkeypatch, contract, reason):
    route, runs, request = _edit_env(monkeypatch, contract)
    response = await route.edit_rc3_script(request, SimpleNamespace(uid="u1"))
    assert response.edits_appended == 1
    assert runs.edits[0]["fidelity"] == {"skipped": reason, "contractVersion": 1, "contractDigest": contract["digest"]}


# --- audit F2: the contract route stamps on save and says when the stored one does not apply ---------------------------------


def _route_service(run_source, stored=None, saved=None):
    async def get_run(project_id, run_id):
        return {"source": run_source, "script": script(beat("B1", "약속이에요", ["P0002"])), "storyPack": {"entities": []}}

    async def get_fidelity_contract(project_id, part_index):
        return stored

    async def set_fidelity_contract(project_id, part_index, contract, editor):
        saved.append(contract)
        return {**contract, "version": 2}

    return SimpleNamespace(get_run=get_run, get_fidelity_contract=get_fidelity_contract,
                           set_fidelity_contract=set_fidelity_contract)


@pytest.mark.asyncio
async def test_a_saved_contract_is_stamped_with_the_story_of_its_run(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    text = "\n".join(p["text"] for p in PARAGRAPHS)
    saved = []

    async def download(key, **_):
        return text

    monkeypatch.setattr(route, "get_rc3_run_service",
                        lambda: _route_service({"s3Key": "k", "sourceRevision": "rev-2"}, saved=saved))
    monkeypatch.setattr(route, "download_text_object", download)
    asked = _allow_access(monkeypatch, route)
    request = route.Rc3FidelityContractRequest(project_id="p", run_id="r",
                                               locked_lines=[{"text": "내일 다시 올게.", "sourceRef": "P0001"}])
    await route.put_rc3_fidelity(request, SimpleNamespace(uid="u1"))
    assert asked == [("p", "u1")]
    assert saved[0]["sourceRevision"] == "rev-2" and saved[0]["textDigest"] == fid.text_digest(text)
    # The content digest the runs record is unchanged by the stamp.
    assert saved[0]["digest"] == fid.clean_contract({"lockedLines": [{"text": "내일 다시 올게.", "sourceRef": "P0001"}]},
                                                    {"P0001", "P0002", "P0003"})["digest"]


@pytest.mark.asyncio
async def test_the_page_is_told_when_the_stored_contract_is_for_an_earlier_story(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    text = "\n".join(p["text"] for p in PARAGRAPHS)

    async def download(key, **_):
        return text

    # A contract of an earlier story that locks a line this run changed: it must offer no "put back" repair.
    earlier = _contract([{"lineId": "L1", "text": "약속이야.", "sourceRef": "P0002"}],
                        story={"sourceRevision": "rev-1", "textDigest": fid.text_digest(text)})
    monkeypatch.setattr(route, "get_rc3_run_service",
                        lambda: _route_service({"s3Key": "k", "sourceRevision": "rev-2"}, stored=earlier))
    monkeypatch.setattr(route, "download_text_object", download)
    asked = _allow_access(monkeypatch, route)
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"), run_id="r")
    assert asked == [("p", "u1")]
    assert out["skipped"] == fid.STORY_CHANGED and out["restorable"] == [] and out["contract"] == earlier
    current = {**earlier, "sourceRevision": "rev-2"}
    monkeypatch.setattr(route, "get_rc3_run_service",
                        lambda: _route_service({"s3Key": "k", "sourceRevision": "rev-2"}, stored=current))
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"), run_id="r")
    assert out["skipped"] is None
    assert [r["lineIds"] for r in out["restorable"]] == [["L1"]]  # the same changed line, now offered back


# --- #1147: the API for must-have points ----------------------------------------------------------------------------

def _put(route, **kw):
    return route.Rc3FidelityContractRequest(project_id="p", run_id="r", **kw)


def _point(text="늦잠을 잔다", refs=("P0003",), **kw):
    return {"momentId": "M-1", "description": text, "sourceRefs": list(refs), **kw}


def test_invalid_points_name_each_case_of_d6():
    ids = {"P0001", "P0002", "P0003"}
    many = {f"P{i:04d}" for i in range(1, 52)}
    raw = lambda *moments: {"requiredMoments": list(moments)}  # noqa: E731
    assert fid.invalid_points(raw(_point()), ids) == []
    assert [x["reason"] for x in fid.invalid_points(raw(_point("  ")), ids)] == [fid.EMPTY_TEXT]
    assert [x["reason"] for x in fid.invalid_points(raw(_point("가" * 301)), ids)] == [fid.TEXT_TOO_LONG]
    assert fid.invalid_points(raw(_point("가" * 300)), ids) == []
    assert [x["reason"] for x in fid.invalid_points(raw(_point(refs=())), ids)] == [fid.NO_KNOWN_PARAGRAPH]
    assert [x["reason"] for x in fid.invalid_points(raw(_point(refs=("P9999",))), ids)] == [fid.NO_KNOWN_PARAGRAPH]
    assert [x["reason"] for x in fid.invalid_points(raw(_point(refs=sorted(many))), many)] == [fid.TOO_MANY_PARAGRAPHS]
    ok_50 = sorted(many)[:50]
    assert fid.invalid_points(raw(_point(refs=ok_50)), many) == []
    # The second point is the one named, by its place in the list.
    assert [(x["index"], x["momentId"]) for x in fid.invalid_points(raw(_point(), _point("", momentId="M-2")), ids)] == [(1, "M-2")]
    # Without the run's paragraphs, a point with any paragraph is not judged against them.
    assert fid.invalid_points(raw(_point(refs=("P9999",))), None) == []


def test_a_point_keeps_up_to_50_paragraphs():
    refs = [f"P{i:04d}" for i in range(1, 61)]
    kept = fid.clean_contract({"requiredMoments": [_point(refs=refs)]}, set(refs))["requiredMoments"][0]["sourceRefs"]
    assert kept == refs[:50]


def test_the_suggestions_carry_the_paragraphs_to_pick_from():
    assert fid.candidates(PARAGRAPHS, None)["paragraphs"] == PARAGRAPHS


@pytest.mark.asyncio
@pytest.mark.parametrize("moment,reason", [
    (_point(""), "empty_text"), (_point("가" * 301), "text_too_long"),
    (_point(refs=("P9999",)), "no_known_paragraph"), (_point(refs=()), "no_known_paragraph")])
async def test_an_invalid_point_is_refused_and_nothing_is_stored(monkeypatch, moment, reason):
    from fastapi import HTTPException

    from app.api.routes import rc3_fidelity as route

    saved = []

    async def download(key, **_):
        return "\n\n".join(p["text"] for p in PARAGRAPHS)

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _route_service({"s3Key": "k"}, saved=saved))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    with pytest.raises(HTTPException) as caught:
        await route.put_rc3_fidelity(_put(route, required_moments=[_point(), moment]), SimpleNamespace(uid="u1"))
    assert caught.value.status_code == 422
    assert caught.value.detail["code"] == "invalid_must_have_points"
    assert [(x["index"], x["reason"]) for x in caught.value.detail["points"]] == [(1, reason)]
    assert saved == []  # the stored contract stays as it was


@pytest.mark.asyncio
async def test_two_points_on_the_same_paragraphs_are_both_stored(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    saved = []

    async def download(key, **_):
        return "\n\n".join(p["text"] for p in PARAGRAPHS)

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _route_service({"s3Key": "k"}, saved=saved))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    await route.put_rc3_fidelity(
        _put(route, required_moments=[_point("가", momentId="A"), _point("나", momentId="B")]), SimpleNamespace(uid="u1"))
    assert [(m["momentId"], m["description"]) for m in saved[0]["requiredMoments"]] == [("A", "가"), ("B", "나")]


MADE_UP_SOURCE = "그가 말했다. “약속이야.”\n\n배신자가 있다는 것을 그는 알았다."


def _made_up_service(stored):
    async def get_run(project_id, run_id):
        return {"source": {"s3Key": "k", "sourceRevision": "rev-2"}, "storyPack": {"entities": []},
                "script": script(beat("B1", "약속이야.", ["P0001"]), beat("B2", "우리 중에 배신자가 있어요.", ["P0002"]),
                                {**beat("B3", "배신자가 있다는 것을 그는 알았다.", ["P0002"]), "delivery": "voiceover"})}

    async def get_fidelity_contract(project_id, part_index):
        return stored

    return SimpleNamespace(get_run=get_run, get_fidelity_contract=get_fidelity_contract)


@pytest.mark.asyncio
@pytest.mark.parametrize("moments,expected", [
    ([_point("배신자가 있다", refs=("P0002",))], ["B2"]),  # the made-up spoken line; the source's line and voice-over are not
    ([], []),  # no points: nothing changes
])
async def test_the_page_is_warned_about_made_up_lines_only_with_points(monkeypatch, moments, expected):
    from app.api.routes import rc3_fidelity as route

    async def download(key, **_):
        return MADE_UP_SOURCE

    stored = _contract([], moments, story={"sourceRevision": "rev-2", "textDigest": fid.text_digest(MADE_UP_SOURCE)})
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _made_up_service(stored))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"), run_id="r")
    assert [x["beat_id"] for x in out["madeUpLines"]] == expected
    assert out["candidates"]["paragraphs"][0]["id"] == "P0001"


@pytest.mark.asyncio
async def test_no_warning_when_the_contract_of_another_story_is_not_used(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    async def download(key, **_):
        return MADE_UP_SOURCE

    stored = _contract([], [_point("배신자가 있다", refs=("P0002",))],
                       story={"sourceRevision": "rev-1", "textDigest": fid.text_digest(MADE_UP_SOURCE)})
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _made_up_service(stored))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"), run_id="r")
    assert out["skipped"] == fid.STORY_CHANGED and out["madeUpLines"] == []


@pytest.mark.asyncio
async def test_a_contract_saved_before_this_change_still_loads(monkeypatch):
    """R8: no new field is needed in the stored contract, and the old shape is returned as it was stored."""
    from app.api.routes import rc3_fidelity as route

    old = {"lockedLines": [], "requiredMoments": [{"momentId": "M-P0003-1", "sourceRefs": ["P0003"], "description": ""}],
           "dialoguePolicy": "light_edit", "digest": "d", "version": 3}
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _made_up_service(old))
    _allow_access(monkeypatch, route)
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"))
    assert out["contract"] == old and out["madeUpLines"] == []
    assert fid.editorial_inputs(old)["must_keep_source_refs"] == [{"source_refs": ["P0003"], "moment": ""}]


def test_a_point_that_is_accepted_is_stored_whole():
    """D6: what ``invalid_points`` lets through, ``clean_contract`` does not cut."""
    ids = {f"P{i:04d}" for i in range(1, 61)}
    refs = sorted(ids)[:50]
    raw = {"requiredMoments": [_point("  " + "가" * 299 + "끝" + "  ", refs=[refs[0]] * 10 + refs)]}
    assert fid.invalid_points(raw, ids) == []
    stored = fid.clean_contract(raw, ids)["requiredMoments"][0]
    assert stored["description"] == "가" * 299 + "끝" and stored["sourceRefs"] == refs


def test_a_suggestion_lists_each_paragraph_once():
    """The page matches a saved point to a suggestion by its paragraphs, so both are stored without repeats."""
    pack = {"events": [{"source_refs": ["P0003", "P0003", "P0001"], "cause": "a", "result": "b"}]}
    moment = fid.candidates(PARAGRAPHS, pack)["moments"][0]
    assert moment["sourceRefs"] == ["P0003", "P0001"]
    assert fid.clean_contract({"requiredMoments": [moment]})["requiredMoments"][0]["sourceRefs"] == moment["sourceRefs"]


@pytest.mark.parametrize("line", ["그 『마도서』를 당장 가져와라.", '그가 "도망쳐라" 하고 외쳤습니다.'])
def test_the_sources_own_line_with_a_quote_inside_gives_no_warning(line):
    source = [{"id": "P0001", "text": f"“{line}”"}, {"id": "P0002", "text": "왕국에 배신자가 있다."}]
    spoken = script(beat("B1", line, ["P0001"]), beat("B2", "왕국에 배신자가 있다.", ["P0002"]))
    assert [x["beat_id"] for x in fid.made_up_lines(spoken, source)] == ["B2"]


@pytest.mark.asyncio
async def test_the_refusal_message_names_each_point(monkeypatch):
    """The Next.js route passes on only ``message`` and ``code``, so the message itself must say which point."""
    from fastapi import HTTPException

    from app.api.routes import rc3_fidelity as route

    async def download(key, **_):
        return "\n\n".join(p["text"] for p in PARAGRAPHS)

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _route_service({"s3Key": "k"}, saved=[]))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    moments = [_point(), _point("배신자가 있다", refs=("P9999",)), _point("")]
    with pytest.raises(HTTPException) as caught:
        await route.put_rc3_fidelity(_put(route, required_moments=moments), SimpleNamespace(uid="u1"))
    message = caught.value.detail["message"]
    assert "Point 2 (“배신자가 있다”)" in message and "Point 3" in message and "Point 1" not in message


# --- a source that writes glossary IDs instead of names (#1147 D13) ---

ID_NAMES = {"C_LEON_PRESENT": "레온", "C_ELISA_PRESENT": "엘리사 오베른", "L_HALL_PRESENT": "연회장"}
ID_SOURCE = ("“어미가 미안하다, C_LEON_PRESENT.”\n\n“C_ELISA_PRESENT를 L_HALL_PRESENT에서 보았다.”\n\n"
             "C_LEON_PRESENT은 어미를 고쳐 주고 싶었다.")
ID_LINES = script(beat("B1", "어미가 미안하다, 레온.", ["P0001"]), beat("B2", "엘리사를 연회장에서 보았다.", ["P0002"]),
                  beat("B3", "엘리사 오베른을 연회장에서 보았다.", ["P0002"]), beat("B4", "레온은 어미를 고쳐 주고 싶었다.", ["P0003"]))


def test_a_name_the_source_writes_as_an_id_gives_no_warning():
    paragraphs = [{"id": f"P{n:04d}", "text": t} for n, t in enumerate(ID_SOURCE.split("\n\n"), 1)]
    found = [x["beat_id"] for x in fid.made_up_lines(ID_LINES, paragraphs, ID_NAMES)]
    assert found == ["B4"]  # narration; B3 only changes a particle
    assert "B2" in [x["beat_id"] for x in fid.made_up_lines(ID_LINES, paragraphs)]  # without the names


@pytest.mark.asyncio
async def test_the_page_reads_the_names_of_a_source_with_ids(monkeypatch):
    from app.api.routes import rc3_fidelity as route

    async def download(key, **_):
        return ID_SOURCE

    async def get_run(project_id, run_id):
        return {"source": {"s3Key": "k", "sourceRevision": "rev-2"}, "storyPack": {"entities": []}, "script": ID_LINES}

    async def get_data(project_id):
        return {"glossary": [{"name": name, "type": "CHARACTER", "variants": [{"id": i}]} for i, name in ID_NAMES.items()]}

    stored = _contract([], [_point(refs=("P0003",))],
                       story={"sourceRevision": "rev-2", "textDigest": fid.text_digest(ID_SOURCE)})
    service = _made_up_service(stored)
    service.get_run = get_run
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(route, "get_id_converter_service", lambda: SimpleNamespace(get_data=get_data))
    monkeypatch.setattr(route, "download_text_object", download)
    _allow_access(monkeypatch, route)
    out = await route.get_rc3_fidelity("p", SimpleNamespace(uid="u1"), run_id="r")
    assert [x["beat_id"] for x in out["madeUpLines"]] == ["B4"]


SPOKEN_SOURCE = [
    {"id": "P0001", "text": "“이 어미는 조금도 안 부끄러운데? 실수는 누구나 할 수 있는 거다.”"},
    {"id": "P0002", "text": "“심장의 반만 달라고요. 친구에게 부탁할 거예요.”"},
    {"id": "P0003", "text": "아이는 망가진 어미의 몸을 고칠 수 있을 거라 여긴 것이다."},
]


@pytest.mark.parametrize("line,warned", [
    ("이 어미는 조금도 안 부끄러워. 실수는 누구나 할 수 있는 거란다.", False),  # other endings
    ("친구에게 심장의 반만 달라고 부탁할 거예요.", False),  # two lines joined
    ("친구에게 심장의 반만 달라고 해서 아픈 어머니를 고쳐 드릴 거예요.", True),  # the source's line with a made-up end
    ("망가진 몸을 고칠 수 있어요.", True),  # narration
    ("배신자다!", True),  # one word, and the source never says it
])
def test_only_a_line_that_adds_something_is_warned_about(line, warned):
    assert bool(fid.made_up_lines(script(beat("B1", line, ["P0002"])), SPOKEN_SOURCE)) is warned


def test_a_reworded_english_line_gives_no_warning():
    source = [{"id": "P0001", "text": "“I never blamed you for anything, Leon.” He was the traitor in the palace."}]
    lines = script(beat("B1", "Leon, I have never blamed you.", ["P0001"]), beat("B2", "The traitor is in the palace.", ["P0001"]))
    assert [x["beat_id"] for x in fid.made_up_lines(lines, source)] == ["B2"]
