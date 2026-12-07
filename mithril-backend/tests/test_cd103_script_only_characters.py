# ruff: noqa: F811 - the fixtures ``on``, ``decides`` and ``plan_env`` are imported by name and requested as test arguments
"""CD-103 (2026-12-07): a character who first appears in the script gets a Step 3 record and a voice profile through the
normal flow, so the planning gate and the voice gate are satisfied by approving them: no override, no Story setup re-run.

Found in a real demo run: the script named a person the glossary did not have (``C_NEW_DREAM_BOY``). The server's runs
were the glossary's only (``rc3_step3_records.project_run`` then, ``rc3_voices.seed_all``), so he was never asked about, had
no record to approve (Direction stopped, 409 ``step3_not_ready``) and no voice profile to approve or acknowledge (the plan
stopped, ``VOICE_NOT_APPROVED``).

Records run on the real M1 Store over the Store tests' in-memory client, through the routes' own access checks; the
project's own data comes from read-only fakes. QA-S1's hand-written cast (P6) with one made-up script-only person. No
provider is called and no network is reached (the conftest guard); no credit is booked.
"""

from __future__ import annotations

import copy
import sys

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_step3_records as route
from app.api.routes import rc3_voice_bible as voice_route
from app.config import get_settings
from app.core import rc3_step3_gate as gate
from app.core import rc3_step3_package as package
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_voice_identity as identity
from app.core import voice_bible
from app.core.voice_assignment import DEFAULT_VOICE_POOL
from app.services import rc3_step3_store as store_module
from app.workers.handlers import rc3_video_request_generation as plan_handler
from app.workers.handlers import rc3_voices
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_first_records import ROOT, Sources, given, record_keys, start
from tests.test_rc3_step3_records_routes import (  # noqa: F401 - ``on`` and ``decides`` are fixtures used by name
    OWNER_USER,
    PROJECT_ID,
    STRANGER,
    answer_body,
    decides,
    on,
    proxied,
    status_of,
)
from tests.test_rc3_step3_store import run
from tests.test_rc3_video_request_handler import _process, generation_reply
from tests.test_rc3_video_request_handler import env as plan_env  # noqa: F401
from tests.test_rc3_voice_bible import USER, Store, flags, wire

BOY = "C_NEW_DREAM_BOY"
BOY_NAME = "꿈속 남자아이"
RUN_ID = "run_cd103"
SCRIPT = {"scenes": [
    {"scene_id": "S1", "source_refs": ["P0001"], "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_HAYUN"], "source_refs": ["P0001"], "text": "누구야?"},
        {"beat_id": "B2", "kind": "dialogue", "actor_refs": [BOY], "source_refs": ["P0001"], "text": "같이 놀자."},
        {"beat_id": "B3", "kind": "action", "actor_refs": ["C_HAYUN", "I_NECKLACE", BOY], "source_refs": ["P0001"],
         "text": "목걸이가 빛난다."},
    ]},
]}
STORY_PACK = {"entities": [
    {"entity_id": "C_HAYUN", "display_name": "하윤", "facts": "열일곱 살 고등학생.", "source_refs": ["P0001"]},
    {"entity_id": BOY, "display_name": BOY_NAME, "facts": "하윤의 꿈에 나오는, 얼굴이 보이지 않는 여덟 살 남자아이.",
     "source_refs": ["P0001"]},
    {"entity_id": "I_NECKLACE", "display_name": "목걸이", "facts": "오래된 목걸이.", "source_refs": ["P0001"]},
]}
RUN_DOC = {"script": SCRIPT, "storyPack": STORY_PACK}
WAS = {"records": 0, "links": 0, "linksRefused": 0, "questions": 0, "places": 0, "otherKind": 0, "unmatched": 0}


def characters():
    from app.core import rc3_script_characters

    return rc3_script_characters


class Project(Sources):
    """QA-S1's project data (read only), with the runs ``get_run`` reads."""

    def __init__(self, *args, runs=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.runs = copy.deepcopy(runs if runs is not None else {RUN_ID: RUN_DOC})

    async def get_run(self, project_id, run_id):
        self.reads.append(f"run:{run_id}")
        return copy.deepcopy(self.runs.get(run_id))


def project(monkeypatch, **kwargs):
    return given(monkeypatch, Project(qa.RUN_1, **kwargs))


def boy_questions(listed):
    return [q for q in listed["questions"] if any(i["id"] == BOY for i in q["ids"])]


def listed(run_id=None):
    if run_id is None:
        return run(route.list_records(PROJECT_ID, OWNER_USER))
    return run(route.list_records(PROJECT_ID, OWNER_USER, run_id=run_id))


def answer_new(run_id=RUN_ID, user=OWNER_USER, ref="proxied"):
    body = answer_body(question_ids=[BOY], reply={"answer": "new"}, run_id=run_id)
    return route.answer_question(body, user, proxied() if ref == "proxied" else ref)


def verdict():
    built = run(package.build_for_episode(route.get_store(), ROOT, script=SCRIPT, paragraphs=[]))
    return gate.evaluate(built)


def required_ids(found):
    return {i for item in found["required"] for i in item["ids"]}


def approve_everything(key):
    record = run(route.read_record(PROJECT_ID, key, OWNER_USER))["record"]
    body = route.Step3ApproveRequest(project_id=PROJECT_ID, record_key=key, request_id=f"page_approve_{key}",
                                     decisions=record["decisions"], version=record["pendingVersion"],
                                     named=record["waiting"])
    assert run(route.approve_record(body, OWNER_USER, proxied()))["outcome"] == "written"


# --- what the script names that the glossary does not (pure) --------------------------------------------------------


def test_the_script_only_characters_are_the_actor_ids_no_glossary_entry_lists():
    found = characters().script_only(SCRIPT, STORY_PACK, qa.RUN_1)
    assert found == [{"id": BOY, "type": "CHARACTER", "name": BOY_NAME}]
    odd = {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_ZED", "L_ROOM", "I_KEY", "?", "", 3, "C_HAYUN"]},
        {"beat_id": "B2", "kind": "action", "actor_refs": ["C_YUL", "C_ZED"]},
        "not a beat"]}, "not a scene"]}
    assert characters().script_only(odd, None, qa.RUN_1) == [
        {"id": "C_ZED", "type": "CHARACTER", "name": ""}, {"id": "C_YUL", "type": "CHARACTER", "name": ""}]
    assert characters().script_only(None, STORY_PACK, None) == []
    assert characters().script_only(SCRIPT, STORY_PACK, [*qa.RUN_1, {"name": BOY_NAME, "type": "CHARACTER",
                                                                     "variants": [{"id": BOY}]}]) == []


def test_the_script_only_speakers_are_the_single_speakers_of_dialogue_beats_no_glossary_lists():
    assert characters().script_only_speakers(SCRIPT, qa.RUN_1) == [BOY]
    two = {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_A", "C_B"]},
        {"beat_id": "B2", "kind": "action", "actor_refs": ["C_C"]},
        {"beat_id": "B3", "kind": "dialogue", "actor_refs": ["?"]},
        {"beat_id": "B4", "kind": "dialogue", "actor_refs": ["C_D"]},
        {"beat_id": "B5", "kind": "dialogue", "actor_refs": ["C_D"]}]}]}
    assert characters().script_only_speakers(two, None) == ["C_D"]


@pytest.mark.parametrize(("text", "age"), [
    ("여덟 살 남자아이", "pre_teen"), ("8살 소년", "pre_teen"), ("8세", "pre_teen"), ("세 살 아기", "young_child"),
    ("열일곱 살", "teenager"), ("an 8-year-old boy", "pre_teen"), ("aged 40", "middle_aged"),
    ("a 17 year old", "teenager"), ("꿈속 남자아이", "pre_teen"), ("아기", "young_child"), ("고등학생", "teenager"),
    ("아이디어가 많은 청년", None), ("아이돌", None), ("나린의 친구", None), ("", None), (None, None),
])
def test_an_age_is_read_from_the_story_packs_own_words(text, age):
    assert characters().age_hint(text) == age


def test_a_voice_draft_is_given_the_name_gender_and_age_the_story_pack_says():
    entity = characters().voice_entity(STORY_PACK, BOY)
    assert entity == {"name": BOY_NAME, "type": "CHARACTER", "role": None,
                      "variants": [{"id": BOY, "gender": "male", "ageCategory": "pre_teen"}]}
    assert characters().voice_entity(None, "C_X") == {"name": "", "type": "CHARACTER", "role": None,
                                                      "variants": [{"id": "C_X", "gender": None, "ageCategory": None}]}


# --- records: the question, the answer, the planning gate ----------------------------------------------------------


def test_after_the_first_records_the_page_is_asked_about_the_script_only_person(decides, monkeypatch):
    project(monkeypatch)
    start()
    with_run = listed(RUN_ID)
    [question] = boy_questions(with_run)
    assert question == {"name": BOY_NAME, "type": "CHARACTER", "role": None, "from": "script",
                        "ids": [{"id": BOY, "ageCategory": None, "why": resolver.NO_MATCH, "candidates": []}]}
    without = listed()
    assert boy_questions(without) == [] and without["records"] == with_run["records"]


def test_before_the_first_records_no_script_name_is_asked_and_the_start_makes_the_same_records(decides, monkeypatch):
    db = decides
    project(monkeypatch)
    assert boy_questions(listed(RUN_ID)) == []
    assert status_of(answer_new())[0] == 409  # no such question yet: nothing is made before the glossary's records
    assert record_keys(db.docs) == []
    done = start()
    assert done["outcome"] == "written" and done["answer"]["made"] == 4 and done["answer"]["notWritten"] == WAS
    assert len(record_keys(db.docs)) == 4


def test_answering_new_makes_his_record_and_the_planning_gate_passes_once_he_is_approved(decides, monkeypatch):
    db = decides
    project(monkeypatch)
    start()
    before = verdict()
    assert before["status"] == gate.STOP and BOY in required_ids(before)
    [boy_item] = [i for i in before["required"] if BOY in i["ids"]]
    assert boy_item["recordKey"] is None and boy_item["why"] == [gate.NO_RECORD]

    assert run(answer_new())["outcome"] == "written"
    assert len(record_keys(db.docs)) == 5
    assert boy_questions(listed(RUN_ID)) == []

    found = verdict()
    [boy_item] = [i for i in found["required"] if BOY in i["ids"]]
    assert boy_item["recordKey"] is not None and boy_item["why"] == [package.NOT_APPROVED]
    for item in found["required"]:
        approve_everything(item["recordKey"])
    after = verdict()
    assert after["status"] == gate.READY and after["required"] == [] and after["failed"] is None


def test_his_link_is_from_the_script_and_written_by_the_owner(decides, monkeypatch):
    project(monkeypatch)
    start()
    run(answer_new())
    read = run(route.get_store().read_for_package(ROOT))
    [(key, link)] = [(k, link) for k, link in read.links.items() if any(e["id"] == BOY for e in link["ids"])]
    [entry] = link["ids"]
    assert entry["from"] == "script" and entry["by"] == f"owner:{OWNER_USER.uid}" and entry["stateKey"]
    record = run(route.read_record(PROJECT_ID, key, OWNER_USER))["record"]
    assert record["content"]["names"]["display"] == {"ko": BOY_NAME}
    assert record["approvedVersion"] is None  # nothing is approved by the answer


@pytest.mark.parametrize("who", ["stranger", "not_a_writer", "no_session"])
def test_an_answer_about_him_is_refused_to_anyone_but_a_listed_owner_with_a_session(decides, monkeypatch, who):
    db = decides
    project(monkeypatch)
    start()
    before = copy.deepcopy(db.docs)
    if who == "stranger":
        assert status_of(answer_new(user=STRANGER)) == (403, "forbidden")
    elif who == "not_a_writer":
        monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", "someone_else")
        assert status_of(answer_new()) == (403, "not_a_writer")
    else:
        assert status_of(answer_new(ref=None)) == (409, "session_ref")
    assert db.docs == before


def test_a_run_id_that_is_no_document_name_is_refused_before_anything_is_read(decides, monkeypatch):
    sources = project(monkeypatch)
    start()
    sources.reads.clear()
    assert status_of(route.list_records(PROJECT_ID, OWNER_USER, run_id="a/../b")) == (404, "run_unknown")
    assert not any(r.startswith("run:") for r in sources.reads)
    with pytest.raises(ValueError):
        answer_body(question_ids=[BOY], reply={"answer": "new"}, run_id="a/b")
    # a run that is not there: the glossary's run, as before
    assert boy_questions(listed("run_missing")) == []


def test_without_a_run_the_store_is_sent_exactly_what_it_was_before(decides, monkeypatch):
    """The existing flows' Store calls, recorded: the list's questions, an answer and the start carry the glossary's run."""
    sources = project(monkeypatch)
    real = route.get_store()
    seen = []

    class Spy:
        def __getattr__(self, name):
            return getattr(real, name)

        async def questions(self, root, entries):
            seen.append(("questions", copy.deepcopy(entries)))
            return await real.questions(root, entries)

        async def submit_links(self, body, **kwargs):
            seen.append((body["kind"], copy.deepcopy(body["run"])))
            return await real.submit_links(body, **kwargs)

    monkeypatch.setattr(route, "get_store", lambda: Spy())
    glossary_run = resolver.entries(copy.deepcopy(qa.RUN_1))
    start()
    listed()
    sources.glossary = copy.deepcopy(qa.RUN_2)
    listed()
    run(route.answer_question(answer_body(question_ids=["C_TAEO"], reply={"answer": "new"}), OWNER_USER, proxied()))
    assert seen == [("resolve", glossary_run), ("questions", glossary_run), ("questions", qa.run(qa.RUN_2)),
                    ("answer", qa.run(qa.RUN_2))]
    assert not any(r.startswith("run:") for r in sources.reads)


def test_a_script_naming_only_glossary_people_asks_what_the_glossary_asks(decides, monkeypatch):
    plain = {"script": {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_HAYUN"], "source_refs": []}]}]}, "storyPack": STORY_PACK}
    sources = project(monkeypatch, runs={RUN_ID: plain})
    start()
    sources.glossary = copy.deepcopy(qa.RUN_2)
    assert listed(RUN_ID)["questions"] == listed()["questions"] != []


# --- voices: the seed, the voice gate --------------------------------------------------------------------------------


class VoiceStore(Store):
    def __init__(self, *args, runs=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.runs = copy.deepcopy(runs if runs is not None else {RUN_ID: RUN_DOC})
        self.reads = []

    async def get_run(self, project_id, run_id):
        self.reads.append(run_id)
        return copy.deepcopy(self.runs.get(run_id))


class NoCredits:
    def __getattr__(self, name):
        raise AssertionError(f"no credit is booked for a draft voice ({name})")


@pytest.fixture
def voices(monkeypatch, rc3_world_access_allowed):
    from app.services import credits

    store = VoiceStore(series=None)
    wire(monkeypatch, store, glossary=copy.deepcopy(qa.RUN_1), masters=[])
    flags(monkeypatch)
    monkeypatch.setattr(credits, "get_credits_service", lambda: NoCredits())
    return store


def seed(run_id=None):
    return voice_route.seed_profiles(voice_route.SeedRequest(project_id="p1", run_id=run_id), USER)


@pytest.mark.asyncio
async def test_the_seed_with_the_run_drafts_his_voice_with_the_story_packs_hints(voices):
    out = await seed(RUN_ID)
    assert f"name:{BOY}" in out["created"]
    boy = voices.by_key(f"name:{BOY}")
    assert boy["status"] == voice_bible.DRAFT and boy["version"] == 1 and boy["variantIds"] == [BOY]
    assert boy["displayName"] == BOY_NAME and boy["names"] == [BOY_NAME]  # fix pass Low-7: no raw ID among the names
    assert boy["traits"] == {"genderPresentation": "male", "vocalAge": voice_bible.AGE_WORDS["pre_teen"]}
    male = {v["id"] for v in DEFAULT_VOICE_POOL if v["gender"] == "male"}
    assert boy["voice"]["providerVoiceId"] in male and boy["voice"]["origin"] == voice_bible.ORIGIN_PREMADE
    assert boy["source"] == voice_bible.SOURCE_POOL
    # found again the way the gate and the clips find a speaker
    assert (await rc3_voices.lookup("p1", [BOY]))[BOY]["docId"] == boy["docId"]
    assert (await rc3_voices.resolve("p1", BOY)).profile["docId"] == boy["docId"]
    assert (await seed(RUN_ID))["created"] == []  # once


@pytest.mark.asyncio
async def test_the_seed_without_a_run_drafts_the_glossarys_characters_only_as_before(voices):
    out = await voice_route.seed_profiles(voice_route.ProjectRequest(project_id="p1"), USER)
    assert out == {"created": ["name:하윤", "name:미라", "name:도겸"], "existing": 0, "characters": 3}
    assert voices.reads == [] and f"name:{BOY}" not in {p["characterKey"] for p in voices.profiles.values()}


@pytest.mark.asyncio
async def test_a_run_that_is_not_there_is_refused_and_nothing_is_drafted(voices):
    with pytest.raises(HTTPException) as missing:
        await seed("run_missing")
    assert missing.value.status_code == 404 and voices.profiles == {}


@pytest.mark.asyncio
async def test_the_seed_asks_the_projects_access_before_it_reads_the_run(voices, monkeypatch):
    async def refused(project_id, user):
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "no"})

    monkeypatch.setattr(voice_route, "require_project_and_series_access", refused)
    with pytest.raises(HTTPException) as caught:
        await seed(RUN_ID)
    assert caught.value.status_code == 403 and voices.reads == [] and voices.profiles == {}


@pytest.mark.asyncio
async def test_the_voice_gate_passes_once_his_draft_is_approved_or_acknowledged(voices):
    await seed(RUN_ID)
    found = await rc3_voices.lookup("p1", [BOY])
    [blocked] = identity.gate(found, {})
    assert blocked["status"] == identity.DRAFT and blocked["docId"] and blocked["version"] == 1
    ack = {f"name:{BOY}": {"version": 1}}
    assert identity.gate(found, ack) == []
    await voice_route.approve_profile(voice_route.ProfileRequest(project_id="p1", doc_id=blocked["docId"]), USER)
    assert identity.gate(await rc3_voices.lookup("p1", [BOY]), {}) == []


@pytest.fixture
def plan_gate(plan_env, monkeypatch):  # noqa: F811
    from app.services import credits

    monkeypatch.setattr(plan_handler.settings, "rc3_voice_bible_enabled", True)
    monkeypatch.setattr(plan_handler.settings, "rc3_voice_identity_enabled", True)
    plan_env.runs.run["storyPack"] = {"entities": [
        {"entity_id": "P1", "display_name": "꼬마", "facts": "여섯 살 남자아이.", "source_refs": ["SRC1"]}]}
    plan_env.voices = Store(series=None)
    monkeypatch.setattr(credits, "get_credits_service", lambda: NoCredits())
    return plan_env


@pytest.mark.asyncio
async def test_the_plan_gate_drafts_a_script_only_speaker_before_it_judges(plan_gate, monkeypatch):
    wire(monkeypatch, plan_gate.voices, glossary=copy.deepcopy(qa.RUN_1), masters=[])
    await _process(plan_gate, [generation_reply()])
    doc = plan_gate.runs.doc
    assert "VOICE_NOT_APPROVED" in doc["planChecks"] and plan_gate.provider.calls == []
    [blocked] = doc["voiceGate"]["blocked"]
    drafted = plan_gate.voices.by_key("name:P1")
    assert blocked == {"speaker": "P1", "status": identity.DRAFT, "characterKey": "name:P1",
                       "docId": drafted["docId"], "version": 1, "voiceId": drafted["voice"]["providerVoiceId"],
                       "name": "꼬마"}
    # the name's own word (꼬마, a child) comes before the facts' age (fix pass, CD103R-Low-3)
    assert drafted["displayName"] == "꼬마" and drafted["traits"]["vocalAge"] == voice_bible.AGE_WORDS["pre_teen"]

    plan_gate.runs.run["voiceAcknowledged"] = {"name:P1": {"version": 1}}
    plan_gate.runs.doc = {"status": "running", "budgetUsd": 20, "aspectRatio": "16:9", "frameAspectRatio": "16:9"}
    await _process(plan_gate, [generation_reply()])
    assert "VOICE_NOT_APPROVED" not in plan_gate.runs.doc["planChecks"]


@pytest.mark.asyncio
async def test_the_plan_gate_leaves_a_glossary_speaker_without_a_profile_missing_as_before(plan_gate, monkeypatch):
    glossary = [{"name": "피원", "type": "CHARACTER", "variants": [{"id": "P1", "gender": "female"}]}]
    wire(monkeypatch, plan_gate.voices, glossary=glossary, masters=[])
    await _process(plan_gate, [generation_reply()])
    [blocked] = plan_gate.runs.doc["voiceGate"]["blocked"]
    assert blocked["status"] == identity.MISSING and blocked["docId"] is None
    assert plan_gate.voices.profiles == {}


@pytest.mark.asyncio
async def test_a_drafting_error_at_the_plan_gate_leaves_the_gate_as_it_was(plan_gate, monkeypatch):
    wire(monkeypatch, plan_gate.voices, glossary=copy.deepcopy(qa.RUN_1), masters=[])

    async def broken(*args, **kwargs):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(plan_gate.voices, "create_voice_profile", broken)
    await _process(plan_gate, [generation_reply()])
    [blocked] = plan_gate.runs.doc["voiceGate"]["blocked"]
    assert blocked["status"] == identity.MISSING and "VOICE_NOT_APPROVED" in plan_gate.runs.doc["planChecks"]


def test_the_start_is_unchanged_by_a_run_with_script_only_people(on, monkeypatch):
    """The first records' start reads no run: what it makes is the glossary's, as before (M1-5's rule)."""
    sources = project(monkeypatch)
    done = start()
    assert done["answer"]["made"] == 4 and not any(r.startswith("run:") for r in sources.reads)
    assert store_module.WRITTEN == done["stored"]


def test_an_answer_with_the_run_in_a_project_whose_scope_is_closed_is_refused_not_a_server_error(decides, monkeypatch):
    """Found while building: the page's run is read against the episode before the Store takes the answer; a scope the
    Store refuses there is the page's refusal, as the list's is (never a 500)."""
    from app.core import rc3_step3_scope as scope

    db = decides
    project(monkeypatch)
    start()
    db.docs[scope.project_root(PROJECT_ID)] = {"seriesId": "series1"}
    before = copy.deepcopy(db.docs)
    status, code = status_of(answer_new())
    assert status == 409 and code == "series_gate_closed"
    assert db.docs == before


# --- mutation remediation round 1 (targeted campaigns on b08aa0697) ------------------------------------------------


@pytest.mark.parametrize(("words", "years"), [
    ("한 살", 1), ("두 살", 2), ("세 살", 3), ("네 살", 4), ("다섯 살", 5), ("여섯 살", 6), ("일곱 살", 7), ("여덟 살", 8),
    ("아홉 살", 9), ("열 살", 10), ("열한 살", 11), ("스무 살", 20), ("스물두 살", 22), ("서른 살", 30), ("마흔세 살", 43),
    ("쉰 살", 50), ("예순 살", 60), ("일흔 살", 70), ("여든 살", 80), ("아흔아홉 살", 99), ("여덟살", 8),
    ("7살", 7), ("12 세", 12), ("a 9-year-old", 9), ("age 64", 64), ("15 yrs old", 15),
    ("서울에서 살았다", None), ("살짝 웃었다", None), ("19세기", None), ("", None),
])
def test_an_age_in_years_is_read_exactly(words, years):
    assert characters()._years(words) == years


@pytest.mark.parametrize(("years", "stage"), [
    (0, "young_child"), (6, "young_child"), (7, "pre_teen"), (11, "pre_teen"), (12, "teenager"), (17, "teenager"),
    (18, "young_adult"), (29, "young_adult"), (30, "middle_aged"), (55, "middle_aged"), (56, "elderly"), (99, "elderly"),
])
def test_the_stage_of_an_age_is_the_id_converters_range(years, stage):
    assert characters()._stage(years) == stage


def test_what_is_not_an_id_a_glossary_or_a_story_pack_is_read_as_nothing():
    c = characters()
    # fix pass (CD103R-Low-6): an ID is read trimmed and in NFC on every path
    assert [c._id(v) for v in ("C_X", " C_X", "C_X ", "", "  ", None, 3)] == ["C_X", "C_X", "C_X", None, None, None, None]
    glossary = ["x", {"variants": "C_A"}, {"variants": ["C_B", {"id": " C_C"}, {"id": "C_D"}]}, {"name": "no variants"}]
    assert c.glossary_ids(glossary) == {"C_C", "C_D"} and c.glossary_ids({"C_D": 1}) == set()
    pack = {"entities": ["x", {"entity_id": "C_A", "display_name": "가"}, {"entity_id": "C_A", "display_name": "나"},
                         {"entity_id": " C_B", "display_name": "다"}, {"display_name": "라"}]}
    assert c.name_of(pack, "C_A") == "가" and c.name_of(pack, "C_B") == "다" and c.name_of({"entities": "x"}, "C_A") == ""
    script = {"scenes": [{"scene_id": "S1", "beats": "B1"}, {"scene_id": "S2", "beats": [
        {"beat_id": "B2", "kind": "action", "actor_refs": "C_ZED"},
        {"beat_id": "B3", "kind": "action", "actor_refs": ["C_ZED"]}]}]}
    assert c.script_only(script, pack, glossary) == [{"id": "C_ZED", "type": "CHARACTER", "name": ""}]
    assert c.script_only({"scenes": "S1"}, pack, glossary) == []


def test_the_draft_hints_read_the_name_before_the_facts():
    c = characters()
    pack = {"entities": [
        {"entity_id": "C_A", "display_name": "8살 소년", "facts": "40살 여자", "source_refs": []},
        {"entity_id": "C_B", "display_name": "아기", "facts": "고등학생 남자", "source_refs": []},
        {"entity_id": "C_C", "display_name": "옆집", "facts": "고등학생 소녀", "source_refs": []},
        {"entity_id": "C_D", "display_name": "옆집", "facts": "", "source_refs": []}]}
    assert c.voice_entity(pack, "C_A")["variants"] == [{"id": "C_A", "gender": "male", "ageCategory": "pre_teen"}]
    assert c.voice_entity(pack, "C_B")["variants"] == [{"id": "C_B", "gender": "male", "ageCategory": "young_child"}]
    assert c.voice_entity(pack, "C_C")["variants"] == [{"id": "C_C", "gender": "female", "ageCategory": "teenager"}]
    assert c.voice_entity(pack, "C_D")["variants"] == [{"id": "C_D", "gender": None, "ageCategory": None}]


class CountingStore:
    """The route's Store, counting the episode reads the questions make."""

    def __init__(self, real):
        self.real, self.reads = real, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    async def questions(self, root, entries):
        self.reads.append([e["ids"][0]["id"] for e in entries if e["from"] == "script"])
        return await self.real.questions(root, entries)


def counting(monkeypatch):
    spy = CountingStore(route.get_store())
    monkeypatch.setattr(route, "get_store", lambda: spy)
    return spy


def test_the_list_reads_the_episode_once_per_run_it_needs(decides, monkeypatch):
    plain = {"script": {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_HAYUN"], "source_refs": []}]}]}, "storyPack": STORY_PACK}
    project(monkeypatch, runs={RUN_ID: RUN_DOC, "run_plain": plain})
    start()
    spy = counting(monkeypatch)
    listed("run_plain")
    assert spy.reads == [[]]  # no one new in that script: the glossary's run, read once
    spy.reads.clear()
    listed(RUN_ID)
    assert spy.reads == [[], [BOY]]  # the glossary's alone (are its people made?), then the whole run, reused
    spy.reads.clear()
    listed()
    assert spy.reads == [[]]


def test_a_script_id_a_link_holds_is_left_out_and_the_others_are_still_asked(decides, monkeypatch):
    two = copy.deepcopy(RUN_DOC)
    two["script"]["scenes"][0]["beats"].append(
        {"beat_id": "B4", "kind": "dialogue", "actor_refs": ["C_NEW_SHADOW"], "source_refs": ["P0001"], "text": "..."})
    two["storyPack"]["entities"].append({"entity_id": "C_NEW_SHADOW", "display_name": "그림자", "facts": "검은 형체.",
                                         "source_refs": ["P0001"]})
    project(monkeypatch, runs={RUN_ID: two})
    start()
    run(answer_new())
    spy = counting(monkeypatch)
    questions = listed(RUN_ID)["questions"]
    assert [q["ids"][0]["id"] for q in questions] == ["C_NEW_SHADOW"]
    assert spy.reads == [[], [BOY, "C_NEW_SHADOW"], ["C_NEW_SHADOW"]]
    body = answer_body(question_ids=["C_NEW_SHADOW"], reply={"answer": "new"}, run_id=RUN_ID, request_id="page_request_4")
    assert run(route.answer_question(body, OWNER_USER, proxied()))["outcome"] == "written"
    spy.reads.clear()
    assert listed(RUN_ID)["questions"] == [] and spy.reads == [[], [BOY, "C_NEW_SHADOW"]]


def test_only_people_held_back_count_as_not_made_yet_a_new_prop_does_not(decides, monkeypatch):
    sources = project(monkeypatch)
    sources.glossary = [e for e in copy.deepcopy(qa.RUN_1) if e["type"] == "CHARACTER"]
    start()
    sources.glossary = copy.deepcopy(qa.RUN_1)  # Step 1 ran again: the necklace, a prop no record has yet
    assert [q["ids"][0]["id"] for q in boy_questions(listed(RUN_ID))] == [BOY]


def test_refusals_of_the_run_say_what_is_wrong(decides, monkeypatch):
    project(monkeypatch)
    with pytest.raises(HTTPException) as caught:
        run(route.list_records(PROJECT_ID, OWNER_USER, run_id="a/b"))
    assert caught.value.detail == {"code": "run_unknown", "message": "There is no such script"}
    start()
    from app.core import rc3_step3_scope as scope

    route.get_client().docs[scope.project_root(PROJECT_ID)] = {"seriesId": "series1"}
    with pytest.raises(HTTPException) as closed:
        run(answer_new())
    assert closed.value.detail == {"code": "series_gate_closed", "message": "These records cannot be read here"}


def test_an_error_reading_the_run_that_names_no_refusal_is_not_hidden(decides, monkeypatch):
    project(monkeypatch)
    start()

    async def broken(root, entries):
        raise ValueError("not a refusal")

    monkeypatch.setattr(route.get_store(), "questions", broken)
    with pytest.raises(ValueError, match="not a refusal"):
        run(answer_new())


@pytest.mark.asyncio
async def test_a_seeded_glossary_draft_keeps_its_glossary_name_and_the_count_covers_his_voice(voices):
    out = await seed(RUN_ID)
    assert out["characters"] == 4 and out["existing"] == 0 and len(out["created"]) == 4
    hayun = voices.by_key("name:하윤")
    assert hayun["displayName"] == "하윤" and hayun["names"] == ["하윤"]
    again = await seed(RUN_ID)
    assert again == {"created": [], "existing": 4, "characters": 4, "unresolved": 0}


@pytest.mark.asyncio
async def test_a_seed_run_id_is_a_document_name_and_a_missing_run_says_so(voices):
    with pytest.raises(ValueError):
        voice_route.SeedRequest(project_id="p1", run_id="a/b")
    assert voice_route.SeedRequest(project_id="p1").run_id is None
    with pytest.raises(HTTPException) as missing:
        await seed("run_missing")
    assert missing.value.detail == {"code": "not_found", "message": "No such run"}


@pytest.mark.asyncio
async def test_drafting_at_the_gate_reads_nothing_more_for_a_glossary_speaker(voices, monkeypatch):
    reads = []
    real = voices.list_voice_profiles

    async def listing(project_id):
        reads.append(project_id)
        return await real(project_id)

    monkeypatch.setattr(voices, "list_voice_profiles", listing)
    assert await rc3_voices.draft_script_voices("p1", RUN_DOC, ["C_HAYUN"]) == []
    assert reads == [] and voices.profiles == {}
    assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == [f"name:{BOY}"]
    assert reads == ["p1"]


@pytest.mark.asyncio
async def test_drafting_at_the_gate_keeps_to_the_series_the_job_checked(voices, monkeypatch):
    from app.core import series_link

    voices.series = "S2"
    series_link.bind_checked_series("p1", "S1")
    try:
        with pytest.raises(series_link.SeriesLinkChanged):
            await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY])
        assert voices.profiles == {}
        voices.series = "S1"  # the series the job checked: drafted
        assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == [f"name:{BOY}"]
    finally:
        series_link._CHECKED_SERIES.set(None)
    voices.profiles.clear()

    async def no_project(project_id):
        return None

    monkeypatch.setattr(voices, "get_project", no_project)
    assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == [f"name:{BOY}"]


@pytest.mark.asyncio
async def test_the_plan_gate_drafts_nothing_when_every_speaker_has_a_profile(plan_gate, monkeypatch):
    wire(monkeypatch, plan_gate.voices, glossary=copy.deepcopy(qa.RUN_1), masters=[])

    asked = []

    async def never(*args, **kwargs):  # an error here would be logged and swallowed by the gate: record the call instead
        asked.append(args)
        return []

    async def lookup(project_id, speakers):
        return {s: {"characterKey": "name:P1", "docId": "d1", "version": 1, "status": "approved",
                    "voice": {"providerVoiceId": "v1"}} for s in speakers}

    monkeypatch.setattr(rc3_voices, "draft_script_voices", never)
    monkeypatch.setattr(rc3_voices, "lookup", lookup)
    await _process(plan_gate, [generation_reply()])
    assert "VOICE_NOT_APPROVED" not in plan_gate.runs.doc["planChecks"] and asked == []


@pytest.mark.asyncio
async def test_a_drafting_error_at_the_plan_gate_is_logged_with_its_traceback(plan_gate, monkeypatch, caplog):
    wire(monkeypatch, plan_gate.voices, glossary=copy.deepcopy(qa.RUN_1), masters=[])

    async def broken(*args, **kwargs):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(plan_gate.voices, "create_voice_profile", broken)
    with caplog.at_level("WARNING", logger=plan_handler.logger.name):
        await _process(plan_gate, [generation_reply()])
    [record] = [r for r in caplog.records if "no draft voice" in r.getMessage()]
    assert record.getMessage() == "[RC3-VIDEO] plan-1: no draft voice for ['P1']"
    assert record.exc_info and record.exc_info[1].args == ("firestore down",)


# --- fix pass of the independent review (03-review.md), strict xfail on f984c0c1a ------------------------------------

# CD103R-Low-5 stays open: the resolver makes a lone named entry "new" (M1-4), and the resolver is one of the Store's
# ruled modules (test_rc3_step3_store_plan.py::test_case_25: its hash is pinned to RULES). Asking about a lone script
# person needs a Store rules change, which the brief says to report before making. Kept as strict xfail evidence.
LOW5_OPEN = pytest.mark.xfail(strict=True, raises=(AssertionError, ValueError),
                              reason="CD103R-Low-5 open: needs a Store rules change (resolver), reported")
MINA = [{"name": "미나", "type": "CHARACTER", "role": "main",
         "variants": [{"id": "C_MINA", "gender": "female", "ageCategory": "young_adult"}]}]


def mina_profile(variants=("C_MINA",), status="approved", key="name:미나", names=("미나",)):
    return {"characterKey": key, "docId": voice_bible.doc_id(key), "displayName": "미나", "names": list(names),
            "variantIds": list(variants), "role": "main", "status": status, "version": 1,
            "voice": {"provider": "elevenlabs", "providerVoiceId": "v-mina", "origin": "premade", "model": "eleven_v3"},
            "history": [], "references": [], "source": "pool", "traits": {}}


def script_with(speaker, name, facts=""):
    return {"script": {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": [speaker], "source_refs": ["P0001"], "text": "..."}]}]},
            "storyPack": {"entities": [{"entity_id": speaker, "display_name": name, "facts": facts,
                                        "source_refs": ["P0001"]}]}}


def step3_on(monkeypatch, project_id="p1"):
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", project_id)


def mina_episode(answer_same=True, boy_new=False):
    """A Step 3 episode of project p1 with 미나's record; the owner answered that the script's ``C_MINA_CHILD`` (named
    "어린 소녀" in the story pack, not 미나) is 미나 too (a new age state of hers)."""
    from tests import test_rc3_step3_store_links as links

    _, store = links.a_store()
    assert links.resolve(store, 1, MINA).outcome == store_module.WRITTEN
    if answer_same:
        whole = resolver.entries(copy.deepcopy(MINA), [{"id": "C_MINA_CHILD", "type": "CHARACTER", "name": "어린 소녀"}])
        links_now = run(store.read_for_package("projects/p1")).links
        [key] = [k for k, link in links_now.items() if [e["id"] for e in link["ids"]] == ["C_MINA"]]
        body = {"requestId": "answer_mina_1", "kind": "answer", "reason": "the test's", "run": whole,
                "questionIds": ["C_MINA_CHILD"], "reply": {"answer": "same", "recordKey": key, "states": {"C_MINA_CHILD": None}}}
        assert run(store.submit_links(body, root="projects/p1", by=links.OWNER, session_ref=links.REF)).outcome == store_module.WRITTEN
    if boy_new:  # the boy, answered "new": his own record holds only him
        whole = resolver.entries(copy.deepcopy(MINA), [{"id": BOY, "type": "CHARACTER", "name": BOY_NAME}])
        body = {"requestId": "answer_boy_1", "kind": "answer", "reason": "the test's", "run": whole,
                "questionIds": [BOY], "reply": {"answer": "new"}}
        assert run(store.submit_links(body, root="projects/p1", by=links.OWNER, session_ref=links.REF)).outcome == store_module.WRITTEN
        assert any([e["id"] for e in link["ids"]] == [BOY] for link in run(store.read_for_package("projects/p1")).links.values())
    return store


def test_m1_a_speaker_the_owner_answered_is_mina_speaks_with_minas_voice_and_gets_no_draft(voices, monkeypatch):
    """CD103R-Medium-1, scenario 1: the records side says ``C_MINA_CHILD`` is 미나, so no second voice is drafted."""
    step3_on(monkeypatch)
    store = mina_episode()
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.profiles = {voice_bible.doc_id("name:미나"): mina_profile()}
    voices.runs[RUN_ID] = script_with("C_MINA_CHILD", "어린 소녀", "여덟 살 여자아이")
    out = run(seed(RUN_ID))
    assert out["created"] == [] and list(voices.profiles) == [voice_bible.doc_id("name:미나")]
    assert (out["existing"], out["characters"], out["unresolved"]) == (2, 2, 0)  # 미나, and the speaker joined to her
    assert "C_MINA_CHILD" in voices.by_key("name:미나")["variantIds"]
    assert (run(rc3_voices.lookup("p1", ["C_MINA_CHILD"])))["C_MINA_CHILD"]["characterKey"] == "name:미나"


def test_m1_a_speaker_whose_own_record_holds_only_him_is_drafted_as_before(voices, monkeypatch):
    step3_on(monkeypatch)
    store = mina_episode(answer_same=False, boy_new=True)
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.runs[RUN_ID] = script_with(BOY, BOY_NAME, "여덟 살 남자아이")
    assert (run(seed(RUN_ID)))["created"] == ["name:미나", f"name:{BOY}"]


@pytest.mark.asyncio
async def test_m1_when_step3_cannot_be_read_no_script_voice_is_drafted(voices, monkeypatch, caplog):
    step3_on(monkeypatch)

    class Broken:
        async def read_for_package(self, root):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: Broken())
    with caplog.at_level("WARNING"):
        assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == []
    assert voices.profiles == {} and any("script" in r.getMessage() and r.exc_info for r in caplog.records)


@pytest.mark.asyncio
async def test_m1_an_old_id_named_as_mina_with_no_step3_decision_gets_a_flagged_draft_not_her_voice(plan_gate, monkeypatch):
    """Scenario 2 with Step 3 off (second fix pass, FP-High-1): no decision, so no join by her name. The plan gate
    drafts a voice of its own, flagged as maybe 미나, which the PD can acknowledge or approve; hers stays as it is."""
    glossary = [{"name": "미나", "type": "CHARACTER", "variants": [{"id": "C_MINA_PRESENT", "gender": "female"}]}]
    plan_gate.runs.run["storyPack"] = {"entities": [{"entity_id": "P1", "display_name": "미나", "facts": "",
                                                     "source_refs": ["SRC1"]}]}
    plan_gate.voices.profiles = {voice_bible.doc_id("name:미나"): mina_profile(variants=("C_MINA_PRESENT",))}
    wire(monkeypatch, plan_gate.voices, glossary=glossary, masters=[])
    await _process(plan_gate, [generation_reply()])
    assert plan_gate.voices.by_key("name:미나")["variantIds"] == ["C_MINA_PRESENT"]
    [blocked] = plan_gate.runs.doc["voiceGate"]["blocked"]
    assert blocked["status"] == identity.DRAFT and blocked["characterKey"] == "name:P1"
    assert plan_gate.voices.by_key("name:P1")["mayBeSameAs"] == ["미나"]


@pytest.mark.asyncio
async def test_m1_a_name_of_a_glossary_person_with_no_voice_gives_a_flagged_draft(plan_gate, monkeypatch):
    glossary = [{"name": "미나", "type": "CHARACTER", "variants": [{"id": "C_MINA_PRESENT", "gender": "female"}]}]
    plan_gate.runs.run["storyPack"] = {"entities": [{"entity_id": "P1", "display_name": "미나", "facts": "",
                                                     "source_refs": ["SRC1"]}]}
    wire(monkeypatch, plan_gate.voices, glossary=glossary, masters=[])
    await _process(plan_gate, [generation_reply()])
    [blocked] = plan_gate.runs.doc["voiceGate"]["blocked"]
    assert blocked["status"] == identity.DRAFT and plan_gate.voices.by_key("name:P1")["mayBeSameAs"] == ["미나"]


@pytest.mark.asyncio
async def test_m1_a_second_script_id_named_as_the_boy_gets_a_flagged_draft_of_its_own(voices):
    """Scenario 3 with no Step 3 decision: never his voice by a name; a draft that says it may be him."""
    await seed(RUN_ID)
    voices.runs["run_2"] = script_with("C_DREAM_BOY", BOY_NAME)
    assert (await seed("run_2"))["created"] == ["name:C_DREAM_BOY"]
    assert voices.by_key(f"name:{BOY}")["variantIds"] == [BOY]
    assert voices.by_key("name:C_DREAM_BOY")["mayBeSameAs"] == [BOY_NAME]


@pytest.mark.asyncio
async def test_m1_a_name_two_profiles_carry_gives_a_draft_flagged_with_both(voices, monkeypatch):
    wire(monkeypatch, voices, glossary=[], masters=[])
    voices.profiles = {voice_bible.doc_id(k): mina_profile(key=k, variants=(v,)) for k, v in
                       (("name:미나", "C_MINA_A"), ("name:미나 언니", "C_MINA_B"))}
    voices.profiles[voice_bible.doc_id("name:미나 언니")]["names"] = ["미나"]
    voices.profiles[voice_bible.doc_id("name:미나 언니")]["displayName"] = "미나 언니"
    voices.runs[RUN_ID] = script_with("C_MINA_X", "미나")
    assert await rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_MINA_X"]) == ["name:C_MINA_X"]
    assert voices.by_key("name:C_MINA_X")["mayBeSameAs"] == ["미나", "미나 언니"]


@pytest.mark.asyncio
async def test_low4_a_script_draft_never_matches_a_series_master_by_part_of_its_id(voices, monkeypatch):
    voices.series = "S1"
    wire(monkeypatch, voices, glossary=[], masters=[{"id": "M1", "name": "Ann", "aliases": [], "voiceId": "v-ann"}])
    voices.runs[RUN_ID] = script_with("C_ANNA_SISTER", "애나 언니")
    assert await rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_ANNA_SISTER"]) == ["name:C_ANNA_SISTER"]
    drafted = voices.by_key("name:C_ANNA_SISTER")
    assert drafted["masterId"] is None and drafted["voice"]["providerVoiceId"] != "v-ann"


@LOW5_OPEN
def test_low5_a_lone_script_person_with_no_glossary_people_is_asked_and_the_start_is_unchanged(decides, monkeypatch):
    db = decides
    items = [e for e in copy.deepcopy(qa.RUN_1) if e["type"] == "ITEM"]
    sources = project(monkeypatch)
    sources.glossary = items
    lone = script_with(BOY, BOY_NAME)
    sources.runs[RUN_ID] = lone
    [question] = boy_questions(listed(RUN_ID))
    assert question["ids"][0]["why"] == resolver.NO_MATCH
    assert run(answer_new())["outcome"] == "written"
    keys = record_keys(db.docs)
    assert len(keys) == 1
    done = start()  # the start makes the glossary's prop, as it would have
    assert done["answer"]["made"] == 1 and len(record_keys(db.docs)) == 2


@LOW5_OPEN
def test_low5_the_resolver_asks_about_a_lone_named_script_entry():
    plan = resolver.resolve(resolver.entries([], [{"id": BOY, "type": "CHARACTER", "name": BOY_NAME}]), [])
    assert plan["new"] == [] and [q["ids"][0]["why"] for q in plan["questions"]] == [resolver.NO_MATCH]


def test_low6_the_records_path_and_the_voice_path_read_a_script_id_alike():
    import unicodedata

    nfd = unicodedata.normalize("NFD", "C_소년")
    script = {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": [" C_B "]},
        {"beat_id": "B2", "kind": "dialogue", "actor_refs": [nfd]}]}]}
    assert [e["id"] for e in characters().script_only(script, None, [])] == ["C_B", "C_소년"]
    assert characters().script_only_speakers(script, []) == ["C_B", "C_소년"]


@pytest.mark.parametrize(("text", "age"), [
    ("8살인 소년", "pre_teen"), ("12살의 소녀", "teenager"), ("8세의 학생", "pre_teen"), ("열 살 많은 형", None),
    ("다섯 살 차이", None), ("아이를 업은 여인", None),
])
def test_low3_more_korean_age_forms(text, age):
    assert characters().age_hint(text) == age


@pytest.mark.parametrize("text", ["8세기", "20세대", "19세기 말"])
def test_low3_a_century_or_a_generation_is_no_age(text):
    assert characters().age_hint(text) is None


@pytest.mark.parametrize(("name", "facts", "gender", "age"), [
    (BOY_NAME, "미나(17세)의 꿈에 나오는 아이", "male", "pre_teen"),  # the name's own words outrank Mina's age
    ("a little boy", "", "male", "pre_teen"), ("the woman", "", "female", None), ("a girl", "", "female", "pre_teen"),
    ("the man", "", "male", None), ("boy and woman", "", None, "pre_teen"),
])
def test_low3_the_name_comes_first_and_english_gender_words_count(name, facts, gender, age):
    pack = {"entities": [{"entity_id": "C_X", "display_name": name, "facts": facts, "source_refs": []}]}
    assert characters().voice_entity(pack, "C_X")["variants"] == [{"id": "C_X", "gender": gender, "ageCategory": age}]


@pytest.mark.asyncio
async def test_low7_a_draft_with_no_story_pack_name_shows_no_raw_id(voices):
    voices.runs[RUN_ID]["storyPack"] = {"entities": []}
    await seed(RUN_ID)
    boy = voices.by_key(f"name:{BOY}")
    assert boy["displayName"] == "" and boy["names"] == [] and boy["variantIds"] == [BOY]
    named = await seed(RUN_ID)
    assert named["created"] == []
    [blocked] = identity.gate(await rc3_voices.lookup("p1", [BOY]), {})
    assert blocked["name"] == ""


@pytest.mark.asyncio
async def test_low7_a_named_draft_keeps_only_its_name_among_its_names(voices):
    await seed(RUN_ID)
    boy = voices.by_key(f"name:{BOY}")
    assert boy["names"] == [BOY_NAME] and boy["displayName"] == BOY_NAME
    [blocked] = identity.gate(await rc3_voices.lookup("p1", [BOY]), {})
    assert blocked["name"] == BOY_NAME


@pytest.mark.asyncio
async def test_r1_a_young_script_draft_is_marked_as_only_in_the_script(voices):
    await seed(RUN_ID)
    assert voices.by_key(f"name:{BOY}")["scriptOnly"] is True
    assert "scriptOnly" not in voices.by_key("name:하윤")


@pytest.mark.asyncio
async def test_privacy_the_seed_log_names_no_user(voices, caplog):
    with caplog.at_level("INFO"):
        await seed(RUN_ID)
    lines = [r.getMessage() for r in caplog.records if "[RC3-VOICES] seeded" in r.getMessage()]
    assert lines == ["[RC3-VOICES] seeded 4 profiles in p1"] and all(USER.uid not in line for line in lines)


def test_low2_accepted_a_resent_answer_about_a_script_person_is_refused_not_repeated(decides, monkeypatch):
    """CD103R-Low-2, accepted: the page makes a new request ID per press and never resends one. Pinned as it is."""
    project(monkeypatch)
    start()
    assert run(answer_new())["outcome"] == "written"
    assert status_of(answer_new()) == (409, "request_mismatch")


def test_m1_a_join_that_cannot_be_noted_leaves_the_speaker_missing_and_drafts_nothing(voices, monkeypatch, caplog):
    step3_on(monkeypatch)
    store = mina_episode()
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.profiles = {voice_bible.doc_id("name:미나"): mina_profile()}
    voices.runs[RUN_ID] = script_with("C_MINA_CHILD", "어린 소녀")

    async def broken(*args, **kwargs):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(voices, "note_voice_profile_use", broken)
    before = copy.deepcopy(voices.profiles)
    with caplog.at_level("WARNING"):
        assert run(rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_MINA_CHILD"])) == []
    assert voices.profiles == before
    [record] = [r for r in caplog.records if "could not add" in r.getMessage()]
    assert record.getMessage() == "[RC3-VOICES] could not add C_MINA_CHILD to name:미나" and record.exc_info


# --- fix pass, mutation remediation (targeted campaigns on 96df230e9) ----------------------------------------------


def resolution(speaker="C_X", name="", glossary=(), profiles=(), held=None):
    return rc3_voices._script_resolution(speaker, name, list(glossary), [copy.deepcopy(p) for p in profiles],
                                         held or {})


def voice(key, variants=(), names=(), display=""):
    return {"characterKey": key, "docId": voice_bible.doc_id(key), "displayName": display, "names": list(names),
            "variantIds": list(variants)}


def test_m1_how_a_script_speaker_is_resolved():
    """Second fix pass: a join only by the owner's Step 3 decision; everything else a draft, flagged when it may be
    someone; missing only for a record of glossary people with no voice yet."""
    boy = voice(f"name:{BOY}", [BOY], [BOY_NAME], BOY_NAME)
    mina = voice("name:미나", ["C_MINA"], ["미나"], "미나")
    kid = voice("name:미나#age:young_child", ["C_MINA_KID"], ["미나"], "미나")
    adult = voice("name:미나#age:young_adult", ["C_MINA"], ["미나"], "미나")

    def held(others, same=()):
        return {"C_K": {"others": list(others), "sameState": list(same)}}

    assert resolution(BOY, BOY_NAME, profiles=[boy]) == ("own", boy)
    assert resolution(BOY, "", profiles=[voice(f"name:{BOY}")])[0] == "own"
    assert resolution(BOY, "", profiles=[voice("name:other", [BOY])])[0] == "own"
    assert resolution(BOY, "", profiles=[kid | {"variantIds": [BOY]}])[0] == "own"  # a stage profile speaks for it
    # the owner's decisions
    assert resolution("C_K", "미나", profiles=[mina], held=held([])) == ("draft", [])  # made new: never hers, no flag
    assert resolution("C_K", "", profiles=[mina], held=held(["C_MINA"])) == ("join", mina)
    assert resolution("C_K", "", profiles=[boy, mina], held=held(["C_MINA"])) == ("join", mina)  # only hers
    assert resolution("C_K", "", profiles=[kid, adult], held=held(["C_MINA_KID", "C_MINA"], ["C_MINA_KID"])) == ("join", kid)
    assert resolution("C_K", "", profiles=[kid, adult], held=held(["C_MINA_KID", "C_MINA"])) == ("draft", ["미나"])
    assert resolution("C_K", "", profiles=[mina, kid], held=held(["C_MINA", "C_MINA_KID"], ["C_MINA_KID"])) == ("join", mina)
    assert resolution("C_K", "", profiles=[mina, voice("name:b", ["C_MINA_B"], display="미나 언니")],
                      held=held(["C_MINA", "C_MINA_B"])) == ("draft", ["미나", "미나 언니"])
    assert resolution("C_K", "", glossary=MINA, held=held(["C_MINA"])) == ("missing", None)  # the seed makes hers first
    assert resolution("C_K", BOY_NAME, profiles=[], held=held(["C_Q"])) == ("draft", [])  # only script IDs: nobody yet
    assert resolution("C_K", "", profiles=[boy], held=held(["C_Q"])) == ("draft", [])
    # no decision: a draft, flagged by a voice's or a glossary person's name, never joined
    assert resolution("C_K", "") == ("draft", [])
    assert resolution("C_K", "미나", profiles=[mina]) == ("draft", ["미나"])
    assert resolution("C_K", "미나", profiles=[voice("name:a", names=["미나"])]) == ("draft", ["미나"])
    assert resolution("C_K", " 미 나 ", profiles=[mina, voice("name:b", names=["미나"], display="미나 언니")]) == (
        "draft", ["미나", "미나 언니"])
    assert resolution("C_K", "미나", glossary=MINA) == ("draft", ["미나"])
    assert resolution("C_K", "다른 사람", glossary=MINA, profiles=[mina]) == ("draft", [])
    unnamed = [{"name": "", "type": "CHARACTER", "variants": [{"id": "C_Z"}]}]
    assert resolution("C_K", "", glossary=unnamed) == ("draft", [])


def test_m1_two_script_ids_of_one_record_get_one_voice(voices, monkeypatch):
    """The boy answered new, then ``C_DREAM_BOY`` answered as him: one draft, and the second ID joins it."""
    step3_on(monkeypatch)
    from tests import test_rc3_step3_store_links as links

    _, store = links.a_store()
    whole = resolver.entries([], [{"id": BOY, "type": "CHARACTER", "name": BOY_NAME},
                                  {"id": "C_DREAM_BOY", "type": "CHARACTER", "name": "그 아이"}])
    body = {"requestId": "answer_two_1", "kind": "answer", "reason": "the test's", "run": whole, "questionIds": [BOY],
            "reply": {"answer": "new"}}
    assert run(store.submit_links(body, root="projects/p1", by=links.OWNER, session_ref=links.REF)).outcome == store_module.WRITTEN
    [key] = list(run(store.read_for_package("projects/p1")).links)
    body = {**body, "requestId": "answer_two_2", "questionIds": ["C_DREAM_BOY"],
            "reply": {"answer": "same", "recordKey": key, "states": {"C_DREAM_BOY": None}}}
    assert run(store.submit_links(body, root="projects/p1", by=links.OWNER, session_ref=links.REF)).outcome == store_module.WRITTEN
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=[], masters=[])
    both = script_with(BOY, BOY_NAME)
    both["script"]["scenes"][0]["beats"].append(
        {"beat_id": "B4", "kind": "dialogue", "actor_refs": ["C_DREAM_BOY"], "source_refs": ["P0001"], "text": "..."})
    both["storyPack"]["entities"].append({"entity_id": "C_DREAM_BOY", "display_name": "그 아이", "facts": "",
                                          "source_refs": ["P0001"]})
    voices.runs[RUN_ID] = both
    out = run(seed(RUN_ID))
    assert out["created"] == [f"name:{BOY}"] and out["existing"] == 1
    assert voices.by_key(f"name:{BOY}")["variantIds"] == [BOY, "C_DREAM_BOY"] and len(voices.profiles) == 1


@pytest.mark.asyncio
async def test_m1_a_package_that_is_refused_drafts_nothing_and_says_why(voices, monkeypatch, caplog):
    step3_on(monkeypatch)
    from tests import test_rc3_step3_store_links as links

    _, store = links.a_store()
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    bad = copy.deepcopy(RUN_DOC)
    bad["script"]["scenes"][0]["source_refs"] = ["not a paragraph"]
    with caplog.at_level("WARNING"):
        assert await rc3_voices.draft_script_voices("p1", bad, [BOY]) == []
    assert voices.profiles == {}
    assert [r.getMessage() for r in caplog.records if "package was refused" in r.getMessage()] == [
        "[RC3-VOICES] no script voice drafted in p1: the Step 3 package was refused (SCRIPT)"]


@pytest.mark.asyncio
async def test_m1_a_series_scope_has_no_records_so_the_speaker_is_drafted(voices, monkeypatch):
    step3_on(monkeypatch)
    from app.core import rc3_step3_scope as scope
    from tests import test_rc3_step3_store_links as links

    _, store = links.a_store({scope.project_root("p1"): {"seriesId": "series1"}})
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == [f"name:{BOY}"]


@pytest.mark.asyncio
async def test_m1_a_refusal_that_is_not_a_scope_drafts_nothing(voices, monkeypatch, caplog):
    step3_on(monkeypatch)

    class Refusing:
        async def read_for_package(self, root):
            err = ValueError("HISTORY: a record that does not hold")
            err.code = "HISTORY"
            raise err

    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: Refusing())
    with caplog.at_level("WARNING"):
        assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == []
    [record] = [r for r in caplog.records if "refused the read" in r.getMessage()]
    assert record.getMessage() == "[RC3-VOICES] no script voice drafted in p1: Step 3 refused the read" and record.exc_info
    assert voices.profiles == {}


def test_m1_the_store_for_the_package_is_made_on_the_servers_client(monkeypatch):
    from app.services import firestore

    client = object()
    monkeypatch.setattr(firestore, "get_db", lambda: client)
    made = rc3_voices._step3_store()
    assert isinstance(made, store_module.Rc3Step3Store) and made._client is client


@pytest.mark.asyncio
async def test_a_run_whose_script_adds_no_speaker_counts_the_glossary_only_and_reads_no_step3(voices, monkeypatch):
    step3_on(monkeypatch)
    made = []  # an error here would be swallowed (no drafts), so the reads are recorded instead
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: made.append(1))
    voices.runs[RUN_ID] = script_with("C_HAYUN", "하윤")
    assert await seed(RUN_ID) == {"created": ["name:하윤", "name:미라", "name:도겸"], "existing": 0, "characters": 3,
                                  "unresolved": 0}
    assert made == []


def test_a_join_returns_the_joined_profiles_key(voices, monkeypatch):
    step3_on(monkeypatch)
    store = mina_episode()
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.profiles = {voice_bible.doc_id("name:미나"): mina_profile()}
    voices.runs[RUN_ID] = script_with("C_MINA_CHILD", "어린 소녀")
    assert run(rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_MINA_CHILD"])) == ["name:미나"]


def test_low7_a_speaker_with_no_profile_has_no_name_at_the_gate():
    [blocked] = identity.gate({"P1": None}, {})
    assert blocked["name"] is None and blocked["status"] == identity.MISSING


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["SERIES_GATE_CLOSED", "NO_PROJECT", "SERIES_ID", "SCOPE_MOVED", "PIN_STORED"])
async def test_m1_every_scope_refusal_means_no_records_there(voices, monkeypatch, code):
    step3_on(monkeypatch)

    class Scoped:
        async def read_for_package(self, root):
            err = ValueError(code)
            err.code = code
            raise err

    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: Scoped())
    assert await rc3_voices.draft_script_voices("p1", RUN_DOC, [BOY]) == [f"name:{BOY}"]


# --- second fix pass (05-spot-check.md, NOT READY), strict xfail on 7aebf9f5c --------------------------------------

SOLDIER = [{"name": "병사", "type": "CHARACTER", "variants": [{"id": "C_SOLDIER", "gender": "male"}]}]


def owner_answer(store, n, glossary, script_ids, question_id, reply):
    from tests import test_rc3_step3_store_links as links

    whole = resolver.entries(copy.deepcopy(glossary), script_ids)
    body = {"requestId": f"answer_fp_{n}", "kind": "answer", "reason": "the test's", "run": whole,
            "questionIds": [question_id], "reply": reply}
    assert run(store.submit_links(body, root="projects/p1", by=links.OWNER, session_ref=links.REF)).outcome == store_module.WRITTEN


def held_record(store, script_id):
    links_now = run(store.read_for_package("projects/p1")).links
    return next((k, link) for k, link in links_now.items() if any(e["id"] == script_id for e in link["ids"]))


def test_fp_high1_a_person_the_owner_made_new_gets_a_draft_never_minas_approved_voice(voices, monkeypatch):
    """Probe 1: the owner answered "new" for ``C_OTHER_MINA``, also named 미나. Never 미나's voice."""
    step3_on(monkeypatch)
    store = mina_episode(answer_same=False)
    owner_answer(store, 1, MINA, [{"id": "C_OTHER_MINA", "type": "CHARACTER", "name": "미나"}], "C_OTHER_MINA",
                 {"answer": "new"})
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.profiles = {voice_bible.doc_id("name:미나"): mina_profile()}
    voices.runs[RUN_ID] = script_with("C_OTHER_MINA", "미나")
    out = run(seed(RUN_ID))
    assert out["created"] == ["name:C_OTHER_MINA"]
    mina = voices.by_key("name:미나")
    assert mina["variantIds"] == ["C_MINA"] and mina["status"] == "approved"
    other = voices.by_key("name:C_OTHER_MINA")
    assert other["status"] == "draft" and other["displayName"] == "미나" and "mayBeSameAs" not in other  # the owner decided
    assert run(rc3_voices.lookup("p1", ["C_OTHER_MINA"]))["C_OTHER_MINA"]["characterKey"] == "name:C_OTHER_MINA"


@pytest.mark.asyncio
async def test_fp_high1_a_second_soldier_with_step3_off_gets_his_own_flagged_draft(voices, monkeypatch):
    """Probe 2: no Step 3 decision. A name, even a generic one, never joins a voice; the draft says who it may be."""
    wire(monkeypatch, voices, glossary=copy.deepcopy(SOLDIER), masters=[])
    soldier = mina_profile(variants=("C_SOLDIER",), key="name:병사", names=("병사",))
    soldier["displayName"] = "병사"
    voices.profiles = {soldier["docId"]: soldier}
    voices.runs[RUN_ID] = script_with("C_SOLDIER_2", "병사")
    assert await rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_SOLDIER_2"]) == ["name:C_SOLDIER_2"]
    assert voices.by_key("name:병사")["variantIds"] == ["C_SOLDIER"] and voices.by_key("name:병사")["status"] == "approved"
    second = voices.by_key("name:C_SOLDIER_2")
    assert second["status"] == "draft" and second["mayBeSameAs"] == ["병사"]


@pytest.mark.asyncio
async def test_fp_high1_two_script_soldiers_get_two_drafts(voices, monkeypatch):
    """Probe 3."""
    wire(monkeypatch, voices, glossary=[], masters=[])
    two = script_with("C_S1", "병사")
    two["script"]["scenes"][0]["beats"].append(
        {"beat_id": "B2", "kind": "dialogue", "actor_refs": ["C_S2"], "source_refs": ["P0001"], "text": "..."})
    two["storyPack"]["entities"].append({"entity_id": "C_S2", "display_name": "병사", "facts": "", "source_refs": ["P0001"]})
    assert await rc3_voices.draft_script_voices("p1", two, ["C_S1", "C_S2"]) == ["name:C_S1", "name:C_S2"]
    assert voices.by_key("name:C_S1")["variantIds"] == ["C_S1"] and voices.by_key("name:C_S2")["variantIds"] == ["C_S2"]
    assert voices.by_key("name:C_S2")["mayBeSameAs"] == ["병사"]


STAGED_MINA = [{"name": "미나", "type": "CHARACTER", "role": "main", "variants": [
    {"id": "C_MINA_KID", "gender": "female", "ageCategory": "young_child"},
    {"id": "C_MINA", "gender": "female", "ageCategory": "young_adult"}]}]


def staged_mina(voices, monkeypatch, state_of):
    """미나 with a voice per stage (VS on), and an episode where the owner said ``C_MINA_FLASH`` is 미나: at the state of
    ``state_of`` (an ID of hers), or at a new state of hers (None)."""
    from tests import test_rc3_step3_store_links as links

    step3_on(monkeypatch)
    monkeypatch.setattr(get_settings(), "rc3_voice_stages_enabled", True)
    _, store = links.a_store()
    assert links.resolve(store, 1, STAGED_MINA).outcome == store_module.WRITTEN
    key, link = held_record(store, "C_MINA")
    state = None if state_of is None else next(e["stateKey"] for e in link["ids"] if e["id"] == state_of)
    owner_answer(store, 2, STAGED_MINA, [{"id": "C_MINA_FLASH", "type": "CHARACTER", "name": "어린 소녀"}], "C_MINA_FLASH",
                 {"answer": "same", "recordKey": key, "states": {"C_MINA_FLASH": state}})
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(STAGED_MINA), masters=[])
    run(seed())  # 미나's stage voices, as the seed makes them with VS on
    assert sorted(voices.by_key(k)["characterKey"] for k in ("name:미나#age:young_child", "name:미나#age:young_adult"))
    voices.runs[RUN_ID] = script_with("C_MINA_FLASH", "어린 소녀")
    return store


def seed_without_run():
    return voice_route.seed_profiles(voice_route.ProjectRequest(project_id="p1"), USER)


def test_fp_medium1_a_staged_person_speaks_with_the_stage_of_the_record_state(voices, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "seed", lambda run_id=None: seed_without_run() if run_id is None else
                        voice_route.seed_profiles(voice_route.SeedRequest(project_id="p1", run_id=run_id), USER))
    staged_mina(voices, monkeypatch, "C_MINA_KID")
    out = run(seed(RUN_ID))
    assert out["created"] == [] and "C_MINA_FLASH" in voices.by_key("name:미나#age:young_child")["variantIds"]
    found = run(rc3_voices.lookup("p1", ["C_MINA_FLASH"]))["C_MINA_FLASH"]
    assert found["characterKey"] == "name:미나#age:young_child"


def test_fp_medium1_a_staged_person_at_a_new_state_gets_a_flagged_draft_never_missing(voices, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "seed", lambda run_id=None: seed_without_run() if run_id is None else
                        voice_route.seed_profiles(voice_route.SeedRequest(project_id="p1", run_id=run_id), USER))
    staged_mina(voices, monkeypatch, None)
    out = run(seed(RUN_ID))
    assert out["created"] == ["name:C_MINA_FLASH"]
    assert voices.by_key("name:C_MINA_FLASH")["mayBeSameAs"] == ["미나"]


def test_fp_medium1_two_profiles_of_one_record_give_a_flagged_draft_never_missing():
    mina = {"characterKey": "name:미나", "displayName": "미나", "names": ["미나"], "variantIds": ["C_MINA"]}
    other = {"characterKey": "name:미나2", "displayName": "미나 언니", "names": ["미나 언니"], "variantIds": ["C_MINA_B"]}
    held = {"C_K": {"others": ["C_MINA", "C_MINA_B"], "sameState": []}}
    assert rc3_voices._script_resolution("C_K", "", [], [mina, other], held) == ("draft", ["미나", "미나 언니"])


def test_fp_medium1_a_glossary_person_with_no_voice_yet_waits_for_the_seed_which_joins_him(voices, monkeypatch):
    step3_on(monkeypatch)
    store = mina_episode()
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: store)
    wire(monkeypatch, voices, glossary=copy.deepcopy(MINA), masters=[])
    voices.runs[RUN_ID] = script_with("C_MINA_CHILD", "어린 소녀")
    assert run(rc3_voices.draft_script_voices("p1", voices.runs[RUN_ID], ["C_MINA_CHILD"])) == []  # the gate: seed first
    out = run(seed(RUN_ID))  # the seed makes 미나's voice, then the speaker joins it
    assert out["created"] == ["name:미나"] and "C_MINA_CHILD" in voices.by_key("name:미나")["variantIds"]


def test_fp_low1_the_gate_finds_the_record_of_a_padded_or_nfd_script_id(monkeypatch):
    import unicodedata

    from tests import test_rc3_step3_store_links as links

    step3_on(monkeypatch)
    _, store = links.a_store()
    boy = {"name": "소년", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_소년", "ageCategory": "pre_teen"}]}
    assert links.resolve(store, 1, [*qa.RUN_1, boy]).outcome == store_module.WRITTEN
    script = {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": [" C_HAYUN "], "source_refs": []},
        {"beat_id": "B2", "kind": "dialogue", "actor_refs": [unicodedata.normalize("NFD", "C_소년")], "source_refs": []}]}]}
    built = run(package.build_for_episode(store, "projects/p1", script=script, paragraphs=[]))
    assert [m["recordKey"] is not None for m in built["scenes"]["S1"]["cast"]] == [True, True]


def test_fp_low3_the_seed_counts_unresolved_script_speakers_apart(voices, monkeypatch):
    step3_on(monkeypatch)

    class Broken:
        async def read_for_package(self, root):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: Broken())
    out = run(seed(RUN_ID))
    assert out == {"created": ["name:하윤", "name:미라", "name:도겸"], "existing": 0, "characters": 4, "unresolved": 1}


@pytest.mark.asyncio
async def test_fp_low3_a_drafted_script_speaker_is_not_unresolved(voices):
    out = await seed(RUN_ID)
    assert out["unresolved"] == 0 and out["characters"] == 4



# --- second fix pass, mutation remediation (campaigns on 64bd8a5a3) ------------------------------------------------


def test_fp_the_stage_fallback_is_for_script_speakers_only():
    base = voice("name:미나", [], ["미나"], "미나")
    kid = voice("name:미나#age:young_child", ["C_MINA_KID"], ["미나"], "미나")
    entity = STAGED_MINA[0]
    # a glossary speaker (VS off: the base key) keeps the base profile, as before
    assert rc3_voices._find_profile([base, kid], "name:미나", "C_MINA_KID", "미나", entity) is base
    # a script speaker joined to a stage profile is found there
    assert rc3_voices._find_profile([base, kid | {"variantIds": ["C_FLASH"]}], "name:C_FLASH", "C_FLASH", "C_FLASH",
                                    None)["characterKey"] == "name:미나#age:young_child"
    assert rc3_voices._find_profile([kid, voice("name:x#age:teenager", ["C_FLASH"])] + [kid | {"variantIds": ["C_FLASH"]}],
                                    "name:C_FLASH", "C_FLASH", "C_FLASH", None) is None  # two: none


def test_fp_the_flag_names_only_the_records_people_and_never_an_unnamed_voice():
    kid = voice("name:미나#age:young_child", ["C_MINA_KID"], ["미나"], "미나")
    suwan = voice("name:수완#age:teenager", ["C_SUWAN_YOUNG"], ["수완"], "수완")
    held = {"C_K": {"others": ["C_MINA_KID"], "sameState": []}}
    people = [*STAGED_MINA, {"name": "수완", "type": "CHARACTER", "variants": [{"id": "C_SUWAN_YOUNG"}]}]
    assert resolution("C_K", "", glossary=people, profiles=[kid, suwan], held=held) == ("draft", ["미나"])
    unnamed = voice("name:C_OLD", ["C_MINA_B"])  # an unnamed script draft serving the record
    named_person = [{"name": "미나 본인", "type": "CHARACTER", "variants": [{"id": "C_MINA"}]},
                    {"type": "CHARACTER", "variants": [{"id": "C_MINA_B"}]}]
    two = {"C_K": {"others": ["C_MINA", "C_MINA_B"], "sameState": []}}
    assert resolution("C_K", "", glossary=named_person, profiles=[voice("name:미나", ["C_MINA"], display="미나"), unnamed],
                      held=two) == ("draft", ["미나", "미나 본인"])
    assert resolution("C_K", "미나", profiles=[voice("name:a", display="미나")]) == ("draft", ["미나"])  # its shown name


def test_fp_low1_a_blank_actor_id_is_no_script_the_package_reads():
    script = {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "kind": "dialogue", "actor_refs": ["  "]}]}]}
    with pytest.raises(package.PackageError) as refused:
        package.scenes_of(script)
    assert refused.value.code == package.SCRIPT and str(refused.value) == "SCRIPT: scene S1: an actor ID is blank"
