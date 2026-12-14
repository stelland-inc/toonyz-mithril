"""CC-7's open items before its paid check (Phase B review, 2026-12-13), all behind existing switches, off:

- **L-3:** voice attribution finds a line's voice by its speaker, else by the same approved person and life stage, and
  says so when the clip recorded no voice for the speaker (it used to take the first entry: a false
  ``VOICE_SPEAKER_MISMATCH``). A voice of the line's person at another approved state is ``VOICE_STAGE_MISMATCH``.
- **L-5:** a native clip's ``voiceContext`` records the stage whose Voice Bible profile speaks (``voiceStage``) beside
  the record's life stage (``ageCategory``), and its digest covers both.
- **L-7:** a job reads the project's identity records once (``rc4_identity_records.read`` in the job's memo).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging

import pytest

from app.core import rc3_dialogue_record as D  # noqa: N812 - the module under test
from app.core import rc4_cast_context as cast_core
from app.core import rc4_record_voice
from app.services import rc4_cast_context as cast_svc
from app.services import rc4_identity_records as identity
from app.services import rc4_render_pins
from app.workers.handlers import rc3_voices
from tests import test_rc4_fact_gate_step6 as _step6
from tests.test_rc3_voice_bible import Store, wire

registered = _step6.registered  # the shared fixture (offline handlers), bound by name

# --- L-3: attribution by speaker, then by person and life stage ---------------------------------------------------------


def _line(speaker="C_A", record=None, role=D.LIPSYNC):
    return {"lineId": "L1", "role": role, "speaker": speaker, "clipShotId": "SH1",
            **({"record": record} if record is not None else {})}


def _clip(voice):
    return {"shotId": "SH1", "status": "done", "lipsyncVoice": voice}


def _issues(line, voice, bible=False):
    return D.attribution({"lines": [line]}, [_clip(voice)], bible=bible)


A_CHILD = {"recordKey": "chr_a", "stateKey": "st_child"}
A_ADULT = {"recordKey": "chr_a", "stateKey": "st_adult"}
B_ADULT = {"recordKey": "chr_b", "stateKey": "st_adult"}


def test_l3_a_speaker_the_clip_did_not_voice_is_said_not_found_never_the_first_entry():
    voice = [{"speaker": "C_B", "voiceId": "v"}, {"speaker": "C_C", "voiceId": "w"}]
    out = _issues(_line("C_A"), voice)
    assert out == [{"lineId": "L1", "code": D.VOICE_NOT_FOUND,
                    "message": "L1 is C_A's; the clip recorded no voice for them (it voiced C_B, C_C)"}]
    assert _issues(_line("C_A"), voice, bible=True)[0]["code"] == D.VOICE_NOT_FOUND  # before any Bible check


def test_l3_the_speakers_own_entry_is_found_wherever_it_is():
    voice = [{"speaker": "C_B", "voiceId": "v"}, "junk", {"speaker": "C_A", "voiceId": "w", "profile": {"key": "k"}}]
    assert _issues(_line("C_A"), voice, bible=True) == []
    assert D._voice_of(voice, "C_A")["voiceId"] == "w"


def test_l3_a_clip_that_says_nothing_of_its_voices_claims_nothing():
    for voice in (None, [], ["junk"], "text", 3):
        assert _issues(_line("C_A", A_CHILD), voice, bible=True) == []
        assert D._voice_of(voice, "C_A", ("chr_a", "st_child")) == {}


def test_l3_the_same_person_at_the_same_stage_under_another_script_id_is_that_lines_voice():
    voice = [{"speaker": "C_A_ALIAS", "voiceId": "v", "profile": {"key": "k"}, "record": {**A_CHILD, "version": 2}}]
    assert _issues(_line("C_A", A_CHILD), voice, bible=True) == []
    assert _issues(_line("C_A"), voice)[0]["code"] == D.VOICE_NOT_FOUND  # no record on the line: by speaker only
    other_stage = [{**voice[0], "record": A_ADULT}]
    assert _issues(_line("C_A", A_CHILD), other_stage)[0]["code"] == D.VOICE_NOT_FOUND


def test_l3_two_entries_of_the_same_person_and_stage_are_not_guessed_between():
    voice = [{"speaker": "C_X", "voiceId": "v", "record": A_CHILD}, {"speaker": "C_Y", "voiceId": "w", "record": A_CHILD}]
    assert _issues(_line("C_A", A_CHILD), voice) == [{  # fix-pass review, finding 2: says it is ambiguous
        "lineId": "L1", "code": D.VOICE_NOT_FOUND,
        "message": "L1 is C_A's; two or more of its voices (C_X, C_Y) are this person's at this life stage, so which "
                   "one is theirs is not known"}]


AGED_CHILD = {**A_CHILD, "ageCategory": "pre_teen"}


def test_l3_review_finding_1_the_life_stage_not_the_state_is_compared():
    wet = {"recordKey": "chr_a", "stateKey": "st_wet", "ageCategory": "pre_teen"}  # an outfit state of the same age
    own = [{"speaker": "C_A", "voiceId": "v", "profile": {"key": "k"}, "record": {**wet, "version": 2}}]
    assert _issues(_line("C_A", AGED_CHILD), own, bible=True) == []
    alias = [{"speaker": "C_A_WET", "voiceId": "v", "profile": {"key": "k"}, "record": wet}]
    assert _issues(_line("C_A", AGED_CHILD), alias, bible=True) == []
    adult = [{"speaker": "C_A", "voiceId": "v", "record": {**A_ADULT, "ageCategory": "young_adult"}}]
    assert _issues(_line("C_A", AGED_CHILD), adult) == [{
        "lineId": "L1", "code": D.VOICE_STAGE_MISMATCH,
        "message": "L1 is C_A's at the pre_teen life stage; the clip voiced them at the young_adult life stage"}]
    # A record with no life stage is compared by its state, on both sides alike.
    assert D._person({"record": {**A_CHILD, "ageCategory": None}}) == ("chr_a", ("state", "st_child"))
    assert D._person({"record": {**A_CHILD, "ageCategory": ""}}) == ("chr_a", ("state", "st_child"))
    assert D._person({"record": AGED_CHILD}) == ("chr_a", ("age", "pre_teen"))


def test_l3_junk_beside_the_voices_is_not_read_when_none_is_the_speakers():
    out = _issues(_line("C_A", AGED_CHILD), ["junk", {"speaker": "C_B", "voiceId": "v"}, 3])
    assert out == [{"lineId": "L1", "code": D.VOICE_NOT_FOUND,
                    "message": "L1 is C_A's; the clip recorded no voice for them (it voiced C_B)"}]


def test_l3_the_attribution_around_the_change_still_says_what_it_said():
    """The rest of ``attribution`` (unchanged lines in the changed function): a lip-sync map of another speaker, an
    unvoiced line, and the laid lines."""
    assert _issues(_line("C_A"), {"speaker": "C_B", "voiceId": "v"}) == [{
        "lineId": "L1", "code": D.VOICE_SPEAKER_MISMATCH, "message": "L1 is C_A's, the clip voiced C_B"}]
    assert _issues(_line("C_A", role=D.UNVOICED), {"speaker": "C_B"}) == []
    laid = {"shotId": "SH1", "status": "done", "dialogueLayers": {"placed": [
        {"lineId": "L1", "speaker": "C_B", "profile": {"k": 1}}, {"lineId": "L2", "speaker": "C_A", "profile": None},
        {"lineId": "L4", "speaker": "C_A", "profile": {"k": 1}}]}}  # L4: its own voice, a Bible one: nothing to say
    record = {"lines": [{**_line("C_A", role=D.LAYER)}, {**_line("C_A", role=D.LAYER), "lineId": "L2"},
                        {**_line("C_A", role=D.LAYER), "lineId": "L3"},
                        {**_line("C_A", role=D.LAYER), "lineId": "L4"}]}
    assert D.attribution(record, [laid], bible=True) == [
        {"lineId": "L1", "code": D.VOICE_SPEAKER_MISMATCH, "message": "L1 is C_A's, the clip voiced C_B"},
        {"lineId": "L2", "code": D.NO_BIBLE_VOICE, "message": "L2 has no Voice Bible voice"},
        {"lineId": "L3", "code": D.LINE_NOT_VOICED, "message": "L3 was not voiced"}]


def test_l3_the_codes_are_these_words():
    assert (D.VOICE_NOT_FOUND, D.VOICE_STAGE_MISMATCH) == ("VOICE_NOT_FOUND", "VOICE_STAGE_MISMATCH")


def test_l3_the_speakers_entry_at_another_life_stage_is_a_stage_mismatch():
    voice = [{"speaker": "C_A", "voiceId": "v", "profile": {"key": "k"}, "record": A_ADULT}]
    assert _issues(_line("C_A", A_CHILD), voice, bible=True) == [{
        "lineId": "L1", "code": D.VOICE_STAGE_MISMATCH,
        "message": "L1 is C_A's at state st_child; the clip voiced them at state st_adult"}]


def test_l3_the_speakers_entry_of_another_person_is_a_speaker_mismatch():
    voice = [{"speaker": "C_A", "voiceId": "v", "profile": {"key": "k"}, "record": B_ADULT}]
    assert _issues(_line("C_A", A_CHILD), voice, bible=True) == [{
        "lineId": "L1", "code": D.VOICE_SPEAKER_MISMATCH,
        "message": "L1 is C_A's (chr_a), the clip voiced C_A (chr_b)"}]


def test_l3_no_record_on_either_side_compares_speakers_as_before():
    assert _issues(_line("C_A", A_CHILD), [{"speaker": "C_A", "voiceId": "v"}]) == []  # entry without record
    assert _issues(_line("C_A"), [{"speaker": "C_A", "voiceId": "v", "record": A_ADULT}]) == []  # line without
    assert _issues(_line("C_A", A_CHILD), [{"speaker": "C_A", "record": {"recordKey": "chr_a"}}]) == []  # half a record
    # A lip-sync clip's one voice (a map): another speaker's is a mismatch, whatever the line's record.
    assert _issues(_line("C_A", A_CHILD), {"speaker": "C_B"})[0]["code"] == D.VOICE_SPEAKER_MISMATCH
    assert _issues(_line("C_A", A_CHILD), {"speaker": "C_A"}) == []


def test_l3_a_dropped_reference_still_says_dropped():
    voice = [{"speaker": "C_A", "voiceId": "v", "referencesDropped": True}]
    assert _issues(_line("C_A", A_CHILD), voice, bible=True) == [{
        "lineId": "L1", "code": D.NO_BIBLE_VOICE, "message": "L1 has no Voice Bible voice (the voice references were dropped)"}]


def test_l3_person_needs_both_keys():
    assert D._person({"record": A_CHILD}) == ("chr_a", ("state", "st_child"))
    for entry in ({"record": {"recordKey": "chr_a"}}, {"record": {"stateKey": "s"}}, {"record": "x"}, {}, None, "x",
                  {"record": {"recordKey": "", "stateKey": "s"}}):
        assert D._person(entry) is None


def test_l3_build_names_each_lines_record_only_with_the_voice_facts(monkeypatch):
    lines = [{"shotId": "SH1", "speaker": "C_A", "text": "hi", "voiceable": True, "delivery": "dialogue", "onScreen": True},
             {"shotId": "SH1", "speaker": "C_B", "text": "yo", "voiceable": True, "delivery": "dialogue", "onScreen": True}]
    monkeypatch.setattr(D.rc3_dialogue, "job_lines", lambda *a, **k: {"lines": lines, "main": [0], "mode": "mux"})
    monkeypatch.setattr(D.rc3_scene_graph, "in_frame_of", lambda *a: [])
    monkeypatch.setattr(D.rc3_scene_graph, "performances_in", lambda *a: [])
    jobs = [{"job_id": "J1", "shot_ids": ["SH1"]}]
    facts = {"C_A": {**A_CHILD, "version": 3, "gender": "female", "ageCategory": "pre_teen"},
             "C_B": {"recordKey": "chr_b", "stateKey": None}}
    with_facts = D.build(jobs, {}, {}, voices=facts)["lines"]
    # only the person, the state and its life stage, never the version or the gender
    assert with_facts[0]["record"] == {**A_CHILD, "ageCategory": "pre_teen"}
    assert "record" not in with_facts[1]  # a speaker without a whole record names none
    for off in (D.build(jobs, {}, {}), D.build(jobs, {}, {}, voices=None), D.build(jobs, {}, {}, voices={})):
        assert all("record" not in line for line in off["lines"])
    assert D._record_of({5: facts["C_A"]}, 5) == {}  # only a script ID (a string) names a speaker
    assert D._record_of({"C_A": "facts"}, "C_A") == {}


def test_l3_the_plan_gives_the_dialogue_record_the_voice_facts_only_with_cc7_on():
    from app.workers.handlers import rc3_video_request_generation as plan

    source = inspect.getsource(plan)
    assert '**({"voices": voice_facts} if voice_facts else {})' in source
    read = source.index("voice_facts = (await rc4_record_voice_service.facts_for(")
    assert "if rc4_record_voice_service.enabled(settings) else None" in source[read:read + 200]
    assert source.index('"dialogueRecord": rc3_dialogue_record.build(') > read


# --- L-5: the stage whose profile speaks ------------------------------------------------------------------------------


HANA = [{"type": "CHARACTER", "name": "하나", "role": "main", "variants": [
    {"id": "C_HANA_CHILD", "gender": "female", "ageCategory": "pre_teen"},
    {"id": "C_HANA_PRESENT", "gender": "female", "ageCategory": "young_adult"}]},
    {"type": "CHARACTER", "name": "민", "variants": [{"id": "C_MIN", "ageCategory": "young_adult"}]}]


def _facts(age, state="s"):
    return {"recordKey": "chr_hana", "stateKey": state, "version": 1, "digest": "d", "gender": None,
            "ageCategory": age}


@pytest.mark.asyncio
@pytest.mark.parametrize("stages,record_age,stage", [
    (True, "young_adult", "young_adult"),  # the record's age, a stage the character has
    (True, "teenager", "pre_teen"),  # an age the glossary has no stage for: the glossary's stage speaks
    (True, None, "pre_teen"),
    (False, "young_adult", None),  # stages off: the one profile
])
async def test_l5_speaker_stages_is_the_stage_the_voice_resolves_to(monkeypatch, stages, record_age, stage):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", stages)
    store = Store()
    wire(monkeypatch, store, glossary=HANA, masters=[])
    facts = {"C_HANA_CHILD": _facts(record_age), "C_MIN": {**_facts("pre_teen"), "recordKey": "chr_min"}}
    with rc4_record_voice.use(facts):
        found = await rc3_voices.speaker_stages("p1", ["C_HANA_CHILD", "C_MIN", "C_NOBODY"])
    assert found == {"C_HANA_CHILD": stage, "C_MIN": None, "C_NOBODY": None}  # one stage, unknown: one profile
    # The same rule as the voice that speaks (the profile key carries its stage).
    choice = await rc3_voices.resolve("p1", "C_HANA_CHILD", facts["C_HANA_CHILD"])
    assert choice.profile["key"] == ("name:하나" + (f"#age:{stage}" if stage else ""))


@pytest.mark.asyncio
async def test_l5_speaker_stages_reads_the_glossary_once_and_raises_when_it_cannot(monkeypatch):
    reads = []

    async def glossary(project_id):
        reads.append(project_id)
        return HANA

    monkeypatch.setattr(rc3_voices, "_glossary", glossary)
    await rc3_voices.speaker_stages("p1", ["C_HANA_CHILD", "C_MIN"])
    assert reads == ["p1"]

    async def down(project_id):
        raise RuntimeError("down")

    monkeypatch.setattr(rc3_voices, "_glossary", down)
    with pytest.raises(RuntimeError):
        await rc3_voices.speaker_stages("p1", ["C_HANA_CHILD"])


@pytest.fixture
def voice_package(monkeypatch):
    package = {"marker": 1}

    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(cast_core, "_entry", lambda pkg, script_id: (
        ({"recordKey": f"rec_{script_id}"}, {"version": 1, "digest": "d"}) if script_id != "C_NOBODY" else (None, None)))
    return package


@pytest.mark.asyncio
async def test_l5_the_voice_context_records_the_stage_that_speaks_beside_the_records(monkeypatch, voice_package):
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", True)

    async def glossary(project_id):
        return HANA

    monkeypatch.setattr(rc3_voices, "_glossary", glossary)
    lines = [{"speaker": "C_HANA_CHILD", "text": "a"}, {"speaker": "C_NOBODY", "text": "b"}]
    with rc4_record_voice.use({"C_HANA_CHILD": _facts("teenager")}):
        out = await cast_svc.for_voices(None, "p1", "r", lines)
    assert out["stages"] == {"C_HANA_CHILD": {"ageCategory": "teenager", "voiceStage": "pre_teen"}}
    assert out["left"] == ["C_NOBODY"] and "C_NOBODY" not in out["stages"]
    with rc4_record_voice.use({"C_HANA_CHILD": _facts("young_adult")}):
        adult = await cast_svc.for_voices(None, "p1", "r", lines)
    assert adult["stages"]["C_HANA_CHILD"] == {"ageCategory": "young_adult", "voiceStage": "young_adult"}
    # The digest covers the stage that speaks, not only the record's age.
    monkeypatch.setattr(rc3_voices.get_settings(), "rc3_voice_stages_enabled", False)
    with rc4_record_voice.use({"C_HANA_CHILD": _facts("teenager")}):
        unstaged = await cast_svc.for_voices(None, "p1", "r", lines)
    assert unstaged["stages"]["C_HANA_CHILD"] == {"ageCategory": "teenager", "voiceStage": None}
    assert unstaged["digest"] != out["digest"]
    assert unstaged["digest"] == cast_core.of_sent(voice_package, "voice", ["C_HANA_CHILD", "C_NOBODY"], {
        "C_HANA_CHILD": {"gender": None, "ageCategory": "teenager", "voiceStage": None}})["digest"]


@pytest.mark.asyncio
async def test_l5_no_facts_no_glossary_read_and_a_glossary_fault_leaves_only_the_stages_unknown(monkeypatch, caplog,
                                                                                               voice_package):
    async def never(project_id):
        raise AssertionError("no glossary read without facts")

    monkeypatch.setattr(rc3_voices, "_glossary", never)
    with rc4_record_voice.use({}):
        out = await cast_svc.for_voices(None, "p1", "r", [{"speaker": "C_HANA_CHILD"}])
    assert out["stages"] == {} and "refused" not in out and "stagesRefused" not in out

    async def down(project_id):
        raise RuntimeError("down")

    monkeypatch.setattr(rc3_voices, "_glossary", down)
    with rc4_record_voice.use({"C_HANA_CHILD": {**_facts("teenager"), "gender": "female"}}):
        with caplog.at_level(logging.WARNING, logger=cast_svc.logger.name):
            out = await cast_svc.for_voices(None, "p1", "r", [{"speaker": "C_HANA_CHILD"}])
    assert "[RC4-CAST] the voice stages of run r could not be read" in caplog.text and caplog.records[-1].exc_info
    # Fix-pass review, finding 4: the people, versions and digest are still recorded; only the stages are unknown.
    assert out == {**cast_core.of_sent(voice_package, "voice", ["C_HANA_CHILD"], {
        "C_HANA_CHILD": {"gender": "female", "ageCategory": "teenager"}}), "stages": {},
        "stagesRefused": cast_svc.READ_FAILED}


@pytest.mark.asyncio
async def test_l5_a_refused_package_carries_no_stages(monkeypatch):
    async def package_for(runs, project_id, run_id):
        return None, "off"

    async def glossary(project_id):
        return HANA

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(rc3_voices, "_glossary", glossary)
    with rc4_record_voice.use({"C_HANA_CHILD": _facts("teenager")}):
        out = await cast_svc.for_voices(None, "p1", "r", [{"speaker": "C_HANA_CHILD"}])
    assert out == {"schema": cast_core.SCHEMA, "profile": "voice", "refused": "off"}


# --- L-7: identity records, once per job -------------------------------------------------------------------------------


class Runs:
    def __init__(self, records=None, fail=False):
        self.calls: list[str] = []
        self.records = records if records is not None else {"C_A": {"faceHidden": True, "nested": {"k": [1]}}}
        self.fail = fail

    async def list_identity_records(self, project_id):
        self.calls.append(project_id)
        if self.fail:
            raise RuntimeError("store down")
        return self.records


@pytest.mark.asyncio
async def test_l7_outside_a_job_every_read_is_fresh():
    runs = Runs()
    assert cast_core.identity_memo() is None
    first = await identity.read(runs, "p1")
    await identity.read(runs, "p1")
    assert runs.calls == ["p1", "p1"] and first is runs.records  # exactly as before: the store's answer


@pytest.mark.asyncio
async def test_l7_inside_a_job_one_read_per_project_and_each_reader_its_own_copy():
    runs = Runs()
    with cast_core.one_package():
        first = await identity.read(runs, "p1")
        first["C_A"]["nested"]["k"].append(2)  # a reader changing its answer changes no other reader's
        second = await identity.read(runs, "p1")
        other = await identity.read(runs, "p2")
    assert runs.calls == ["p1", "p2"]
    assert second == {"C_A": {"faceHidden": True, "nested": {"k": [1]}}} and other == second
    assert second is not runs.records and runs.records["C_A"]["nested"]["k"] == [1]
    assert cast_core.identity_memo() is None  # closed with the job
    await identity.read(runs, "p1")
    assert runs.calls == ["p1", "p2", "p1"]


@pytest.mark.asyncio
async def test_l7_a_failed_read_is_the_same_failure_for_every_reader_of_the_job():
    runs = Runs(fail=True)
    with cast_core.one_package():
        for _ in range(3):
            with pytest.raises(identity.IdentityRecordsUnreadableError) as caught:
                await identity.read(runs, "p1")
            assert isinstance(caught.value, RuntimeError) and isinstance(caught.value.__cause__, RuntimeError)
        runs.fail = False
        with pytest.raises(identity.IdentityRecordsUnreadableError):
            await identity.read(runs, "p1")  # never a fresh read that might now succeed
    assert runs.calls == ["p1"]
    with pytest.raises(RuntimeError, match="store down"):
        await identity.read(Runs(fail=True), "p1")  # outside a job: the store's own error, as before


@pytest.mark.asyncio
async def test_l7_an_empty_answer_is_remembered_too():
    runs = Runs(records={})
    with cast_core.one_package():
        assert await identity.read(runs, "p1") == {}
        assert await identity.read(runs, "p1") == {}
    assert runs.calls == ["p1"]


@pytest.mark.asyncio
async def test_l7_the_package_memo_and_the_identity_memo_open_and_close_together():
    with cast_core.one_package():
        outer = cast_core.identity_memo()
        assert outer == {} and cast_core.memo() == {}
        with cast_core.one_package():
            assert cast_core.identity_memo() is not outer
        assert cast_core.identity_memo() is outer
    assert cast_core.identity_memo() is None and cast_core.memo() is None


@pytest.mark.parametrize("switch", ["rc4_cast_context_enabled", "rc4_video_plan_look_enabled",
                                    "rc4_record_voices_enabled", "rc4_record_names_enabled",
                                    "rc4_step3_staleness_enabled"])
def test_l7_the_job_scope_opens_it_with_any_phase_b_switch_and_never_with_all_off(monkeypatch, switch):
    settings = cast_svc.get_settings()
    for name in ("rc4_cast_context_enabled", "rc4_video_plan_look_enabled", "rc4_record_voices_enabled",
                 "rc4_record_names_enabled", "rc4_step3_staleness_enabled"):
        monkeypatch.setattr(settings, name, False)
    with cast_svc.job_scope():
        assert cast_core.identity_memo() is None
    monkeypatch.setattr(settings, switch, True)
    with cast_svc.job_scope():
        assert cast_core.identity_memo() == {}


@pytest.mark.asyncio
async def test_l7_the_job_readers_share_the_one_read(monkeypatch):
    """The frame and clip handlers' helpers (fail-open), and the services that refuse, read through the memo."""
    from app.workers.handlers import rc3_clip_generation as clip
    from app.workers.handlers import rc3_frame_generation as frame

    runs = Runs()
    with cast_core.one_package():
        assert await frame._identity_records(runs, "p1") == runs.records
        assert await clip._identity_records(runs, "p1") == runs.records
        assert await frame._identity_records(runs, "p1") == runs.records
    assert runs.calls == ["p1"]
    down = Runs(fail=True)
    with cast_core.one_package():
        assert await frame._identity_records(down, "p1") == {}  # each reader's own failure rule, as before
        assert await clip._identity_records(down, "p1") == {}
    assert down.calls == ["p1"]


def test_l7_no_job_reader_reads_the_store_directly_any_more():
    from app.services import rc4_approved_look, rc4_sheet_from_record, rc4_video_plan_look
    from app.workers.handlers import (
        rc3_clip_generation,
        rc3_frame_generation,
        rc3_storyboard_generation,
    )

    for module in (rc4_approved_look, rc4_sheet_from_record, rc4_video_plan_look, rc3_clip_generation,
                   rc3_frame_generation, rc3_storyboard_generation):
        source = inspect.getsource(module)
        assert "runs.list_identity_records(" not in source, module.__name__
        assert "rc4_identity_records.read(runs, project_id)" in source, module.__name__


class SlowRuns(Runs):
    """A store whose read waits until the test lets it go, so readers are awaited together."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.go = asyncio.Event()

    async def list_identity_records(self, project_id):
        self.calls.append(project_id)
        await self.go.wait()
        if self.fail:
            raise RuntimeError("store down")
        return self.records


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_l7_review_finding_3_readers_awaited_together_share_the_one_read(fail):
    runs = SlowRuns(fail=fail)
    with cast_core.one_package():
        readers = [asyncio.ensure_future(identity.read(runs, "p1")) for _ in range(3)]
        await asyncio.sleep(0)
        runs.go.set()
        answers = await asyncio.gather(*readers, return_exceptions=True)
    assert runs.calls == ["p1"]  # one read, whoever asked first
    if fail:
        assert all(isinstance(a, identity.IdentityRecordsUnreadableError) for a in answers)
        assert str(answers[0]) == "the identity records of p1 could not be read"
    else:
        assert answers == [runs.records] * 3 and len({id(a) for a in answers}) == 3  # each its own copy


@pytest.mark.asyncio
async def test_l7_a_cancelled_reader_does_not_cancel_the_read_for_the_others():
    runs = SlowRuns()
    with cast_core.one_package():
        first = asyncio.ensure_future(identity.read(runs, "p1"))
        second = asyncio.ensure_future(identity.read(runs, "p1"))
        await asyncio.sleep(0)
        first.cancel()
        await asyncio.sleep(0)
        runs.go.set()
        assert await second == runs.records
        with pytest.raises(asyncio.CancelledError):
            await first
        assert await identity.read(runs, "p1") == runs.records
    assert runs.calls == ["p1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("memo", [False, True])
async def test_l7_a_keyframe_reads_the_identity_records_once_in_its_job(monkeypatch, registered, memo):
    """Through the real frame handler (the fact-gate keyframe harness): outside a job memo every reader reads, inside it
    one read serves the whole keyframe."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    reads: list[str] = []

    def prepare(state):
        async def list_identity_records(project_id):
            reads.append(project_id)
            return {}

        async def package_for(runs, project_id, run_id):
            return SCENE_PACKAGE, None

        state.runs.list_identity_records = list_identity_records
        monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
        # The keyframe's identity readers: the identity parts (P1.3), the hidden-face rules (C-01) and the approved look
        # text (C-06, through its service).
        for name in ("rc3_identity_assets_enabled", "rc4_hidden_face_rules_enabled", "rc3_sheet_look_enabled",
                     "rc4_approved_look_text_enabled"):
            monkeypatch.setattr(handler.settings, name, True)

    scope = cast_core.one_package() if memo else contextlib.nullcontext()
    with scope:
        state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    if memo:
        assert len(reads) == 1
    else:
        assert len(reads) == 2, reads  # the frame's own check and C-06's approved look: the readers this memo joins (without it, every one reads, as before)
