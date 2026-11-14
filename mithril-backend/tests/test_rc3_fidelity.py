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
from tests.test_rc3_script_handler import _run, env, script_reply, story_reply  # noqa: F401

PARAGRAPHS = [
    {"id": "P0001", "text": "그날 밤, 소녀가 말했다. “내일 다시 올게.” 소년은 고개를 끄덕였다."},
    {"id": "P0002", "text": "“약속이야.” “응, 약속.”"},
    {"id": "P0003", "text": "아침이 밝았다. 그녀는 늦잠을 잤다."},
]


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
    contract = fid.clean_contract({
        "lockedLines": [{"lineId": "L1", "text": "이 문장은 대본에 없다", "sourceRef": "P0001"}],
        "requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0001"]}],
        "dialoguePolicy": "light_edit",
    })
    reads = []

    async def get_fidelity_contract(project_id, part_index):
        reads.append((project_id, part_index))
        return {**contract, "version": 3}

    env.runs.get_fidelity_contract = get_fidelity_contract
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

@pytest.mark.asyncio
async def test_the_route_stores_a_cleaned_contract(monkeypatch):
    from app.api import rc3_access
    from app.api.routes import rc3_fidelity as route

    stored = []

    async def set_fidelity_contract(project_id, part_index, contract, editor):
        stored.append((project_id, part_index, contract, editor))
        return {**contract, "version": 1}

    async def get_run(project_id, run_id):
        return {"source": {"s3Key": "k"}}

    async def download(key, **_):
        return "\n".join(p["text"] for p in PARAGRAPHS)

    service = SimpleNamespace(set_fidelity_contract=set_fidelity_contract, get_run=get_run)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(route, "download_text_object", download)
    monkeypatch.setattr(rc3_access.get_settings(), "rc3_workflow_contract_enabled", False)
    request = route.Rc3FidelityContractRequest(
        project_id="p", part_index=0, run_id="r",
        locked_lines=[{"text": "내일 다시 올게.", "sourceRef": "P0001"}, {"text": "x", "sourceRef": "P0099"}],
        required_moments=[{"sourceRefs": ["P0003"]}], dialogue_policy="verbatim_default")
    out = await route.put_rc3_fidelity(request, SimpleNamespace(uid="u1"))
    assert out["contract"]["version"] == 1
    _, _, contract, editor = stored[0]
    assert [line["sourceRef"] for line in contract["lockedLines"]] == ["P0001", None]
    assert contract["dialoguePolicy"] == "verbatim_default" and editor["id"] == "u1"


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
