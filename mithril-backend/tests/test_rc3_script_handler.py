"""#980 step 6 — RC3 script handler: 01 → 02 → checks → views → run doc."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_source_checks as source_checks
from app.core import source_analyzer
from app.models.job import JobStatus, JobType
from app.providers.llm.base import Usage
from app.services import source_corpus
from app.services.credits import get_text_cost
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_script_generation as handler

FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "app" / "prompts" / "rc3" / "tests" / "script_fixture.json"
)
SOURCE = "그녀는 소리쳤다.\n\n도와줘!"
BRIEF = {"package_version": "RC3", "purpose": "series_regular"}


def _story_pack():
    return {
        "entities": [
            {"entity_id": "P1", "source_refs": ["P0001"], "facts": "f", "display_name": "나린"}
        ],
        "locations": [{"location_id": "L1", "source_refs": ["P0001"], "facts": "f"}],
        "events": [
            {
                "event_id": e,
                "source_refs": ["P0001"],
                "cause": "c",
                "result": "r",
                "knowledge_state": "k",
            }
            for e in ("E1", "E2", "E3")
        ],
        "unknowns": [],
    }


def _script():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for scene in data["scenes"]:
        for beat in scene["beats"]:
            beat["source_refs"] = ["P0001"]
    return data


ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}


def story_reply(status="ready"):
    if status == "blocked":
        return {"status": "blocked", "payload": None, "issues": [ISSUE]}
    issues = [ISSUE] if status == "review" else []
    return {"status": status, "payload": _story_pack(), "issues": issues}


def script_reply(status="ready"):
    return {"status": status, "payload": _script(), "issues": [ISSUE] if status == "review" else []}


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append(
            {"model": model, "prompt": prompt, "schema": response_schema, **kwargs}
        )
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply), Usage(10, 20, 30)


class FakeCredits:
    """#1014: records the ledger rows a job books; ``raises`` simulates a ledger outage."""

    def __init__(self, raises=False):
        self.rows = []
        self.raises = raises

    async def record_credit(self, **kwargs):
        if self.raises:
            raise RuntimeError("ledger down")
        self.rows.append(kwargs)


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeRuns:
    def __init__(self):
        self.doc = {}
        self.writes = []

    async def update_run(self, project_id, run_id, fields):
        assert "approval" not in fields
        self.writes.append(fields)
        for key, value in fields.items():
            if "." in key:
                outer, inner = key.split(".", 1)
                self.doc.setdefault(outer, {})[inner] = value
            else:
                self.doc[key] = value


@pytest.fixture
def env(monkeypatch):
    uploads = {}

    async def fake_upload(key, payload, **_):
        uploads[key] = payload

    async def fake_download(key, **_):
        return SOURCE

    async def fake_glossary_doc(project_id, prefix):
        return {
            "glossary": [
                {
                    "name": "나린",
                    "type": "CHARACTER",
                    "variants": [{"id": "NARIN", "description": "주인공"}],
                }
            ]
        }

    job = SimpleNamespace(
        id="job-1",
        project_id="proj-1",
        user_id="user-1",
        type=JobType.RC3_SCRIPT,
        status=JobStatus.PENDING,
        part_index=2,
        rc3_text_s3_key="rc3/proj-1/job-1/source.txt",
        rc3_brief=BRIEF,
        llm_provider=None,
        cancellation_requested=False,
    )
    queue = FakeQueue(job)
    runs = FakeRuns()
    credits = FakeCredits()
    state = SimpleNamespace(
        job=job, queue=queue, runs=runs, uploads=uploads, provider=None, credits=credits
    )
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: state.credits)

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(handler, "download_text_object", fake_download)
    monkeypatch.setattr(handler, "load_id_converter_doc", fake_glossary_doc)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(handler.settings, "story_adaptation_llm_provider", "gemini")
    monkeypatch.setattr(handler.settings, "story_adaptation_llm_model", "gemini-test-pro")
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    return state


async def _run(env, replies):
    env.provider = FakeProvider(replies)
    return await handler.process_rc3_script("job-1")


@pytest.mark.asyncio
async def test_ready_path(env):
    result = await _run(env, [story_reply(), script_reply()])

    assert result["status"] == "completed" and result["run_status"] == "ready"
    doc = env.runs.doc
    assert doc["status"] == "ready"
    assert doc["checkErrors"] == []
    assert doc["storyPack"]["entities"][0]["entity_id"] == "P1"
    assert doc["script"]["scenes"][0]["scene_id"] == "SC1"
    assert set(doc["views"]) == {"story", "screenplay", "scriptDigest"}
    assert "나린" in doc["views"]["story"]
    assert doc["model"] == {"provider": "gemini", "model": "gemini-test-pro"}
    assert doc["source"]["paragraphCount"] == 2
    assert doc["source"]["s3Key"] == "rc3/proj-1/job-1/source.txt"
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_each_llm_call_is_booked_at_its_recorded_usage(env):
    await _run(env, [story_reply(), script_reply()])

    rows = env.credits.rows
    assert len(rows) == 2
    expected = get_text_cost("gemini-test-pro", 10, 20)  # unknown model -> default rate
    assert [r["cost_usd"] for r in rows] == [expected, expected]
    assert {r["job_type"] for r in rows} == {"rc3_script"}
    assert {r["provider_id"] for r in rows} == {"gemini_text"}
    assert {(r["user_id"], r["project_id"], r["job_id"]) for r in rows} == {
        ("user-1", "proj-1", "job-1")
    }
    assert all("estimated" not in r or r["estimated"] is False for r in rows)


@pytest.mark.asyncio
async def test_ledger_outage_does_not_change_the_job_result(env):
    env.credits.raises = True
    result = await _run(env, [story_reply(), script_reply()])

    assert result["status"] == "completed" and result["run_status"] == "ready"
    assert env.credits.rows == []


@pytest.mark.asyncio
async def test_no_items_in_glossary_stores_empty_source_item_refs(env):
    await _run(env, [story_reply(), script_reply()])

    assert env.runs.doc["sourceItemRefs"] == {}


@pytest.mark.asyncio
async def test_source_item_refs_stored_per_paragraph_even_when_blocked(env, monkeypatch):
    async def glossary_with_item(project_id, prefix):
        return {
            "glossary": [
                {"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN"}]},
                {"name": "검", "type": "ITEM", "variants": [{"id": "I_SWORD"}]},
            ]
        }

    async def tagged_source(key, **_):
        return "NARIN은 소리쳤다.\n\nI_SWORD를 줘!"

    monkeypatch.setattr(handler, "load_id_converter_doc", glossary_with_item)
    monkeypatch.setattr(handler, "download_text_object", tagged_source)
    await _run(env, [story_reply("blocked")])

    assert env.runs.doc["status"] == "blocked"
    assert env.runs.doc["sourceItemRefs"] == {"P0002": ["I_SWORD"]}


async def _item_glossary(project_id, prefix):
    return {
        "glossary": [
            {"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN"}]},
            {"name": "폰", "type": "ITEM", "variants": [{"id": "I_PHONE"}]},
        ]
    }


async def _web_novel_source(key, **_):
    # One newline between paragraphs: the phone is only in the third line.
    return "NARIN은 꿈을 꾼다.\n꿈속의 들판.\nI_PHONE 알람이 울린다."


@pytest.mark.asyncio
async def test_blank_line_rule_is_recorded_and_ties_items_to_the_whole_block(env, monkeypatch):
    monkeypatch.setattr(handler, "load_id_converter_doc", _item_glossary)
    monkeypatch.setattr(handler, "download_text_object", _web_novel_source)
    monkeypatch.setattr(handler.settings, "rc3_line_paragraphs_enabled", False)
    await _run(env, [story_reply("blocked")])

    assert env.runs.doc["source"]["paragraphSplit"] == "blank"
    assert env.runs.doc["source"]["paragraphCount"] == 1
    assert env.runs.doc["sourceItemRefs"] == {"P0001": ["I_PHONE"]}


@pytest.mark.asyncio
async def test_line_rule_ties_items_to_their_own_line(env, monkeypatch):
    monkeypatch.setattr(handler, "load_id_converter_doc", _item_glossary)
    monkeypatch.setattr(handler, "download_text_object", _web_novel_source)
    monkeypatch.setattr(handler.settings, "rc3_line_paragraphs_enabled", True)
    await _run(env, [story_reply("blocked")])

    assert env.runs.doc["source"]["paragraphSplit"] == "line"
    assert env.runs.doc["source"]["paragraphCount"] == 3
    assert env.runs.doc["sourceItemRefs"] == {"P0003": ["I_PHONE"]}


@pytest.mark.asyncio
async def test_calls_recorded_with_s3_keys_for_01_and_02(env):
    await _run(env, [story_reply(), script_reply()])

    calls = env.runs.doc["calls"]
    assert [c["stage"] for c in calls] == ["rc3_story_understanding", "rc3_adaptation_script"]
    assert [c["s3Key"] for c in calls] == [
        "rc3/proj-1/job-1/01_story_understanding.json",
        "rc3/proj-1/job-1/02_adaptation_script.json",
    ]
    assert all(c["status"] == "ok" for c in calls)
    # Merge #1057: story v8 (sandbox wording), script v7 (sandbox wording + RC3-02 purpose block).
    assert [c["promptVersion"] for c in calls] == ["v10", "v11"]
    assert calls[0]["usage"] == {
        "inputTokens": 10,
        "outputTokens": 20,
        "thinkingTokens": 0,
        "totalTokens": 30,
    }
    saved = env.uploads[calls[0]["s3Key"]]
    assert saved["request"]["system"].startswith("당신은 MITHRIL")
    assert saved["request"]["user"]["source_bundle"]["paragraphs"][0]["id"] == "P0001"
    assert saved["request"]["user"]["source_bundle"]["glossary"][0]["id"] == "NARIN"
    assert saved["request"]["schema"]
    assert saved["response"]["status"] == "ready"


@pytest.mark.asyncio
async def test_02_gets_story_pack_contract_and_paragraphs(env):
    await _run(env, [story_reply(), script_reply()])

    payload = json.loads(env.provider.calls[1]["prompt"])
    assert payload["StoryPack"]["entities"][0]["entity_id"] == "P1"
    assert payload["editorial_contract"]["source_ids"] == ["P0001", "P0002"]
    assert payload["editorial_contract"]["event_ids"] == ["E1", "E2", "E3"]
    assert [p["id"] for p in payload["source"]] == ["P0001", "P0002"]
    assert payload["timing_feedback"] is None


@pytest.mark.asyncio
async def test_gemini_gets_stripped_schema_in_json_schema_format(env):
    await _run(env, [story_reply(), script_reply()])

    call = env.provider.calls[0]
    assert call["schema_format"] == "json_schema"
    assert "allOf" not in call["schema"]
    assert call["meta"] == {"stage": "rc3_story_understanding", "prompt_version": "v10"}  # PD edit 2026-12-04
    assert "temperature" not in call


@pytest.mark.asyncio
async def test_anthropic_gets_full_schema_and_no_schema_format(env):
    env.job.llm_provider = "anthropic"
    await _run(env, [story_reply(), script_reply()])

    call = env.provider.calls[0]
    assert "schema_format" not in call
    assert "allOf" in call["schema"]
    assert env.runs.doc["model"]["provider"] == "anthropic"
    assert env.runs.doc["model"]["model"]


@pytest.mark.asyncio
async def test_openai_run_uses_each_stage_task_model(env):
    """12-17 (OpenAI migration): OpenAI is an RC3 provider now (it was refused before). Each stage takes its own task
    model and effort from ``app.core.model_routing``: story understanding and the script are Sol at medium effort."""
    env.job.llm_provider = "openai"
    result = await _run(env, [story_reply(), script_reply()])

    assert result["status"] != "failed"
    assert [c["model"] for c in env.provider.calls] == ["gpt-6.2-sol", "gpt-6.2-sol"]
    assert [c.get("reasoning_effort") for c in env.provider.calls] == ["medium", "medium"]
    assert "temperature" not in env.provider.calls[0]
    assert env.runs.doc["model"]["provider"] == "openai"


@pytest.mark.asyncio
async def test_an_unknown_provider_is_refused_without_a_provider_call(env):
    env.job.llm_provider = "mistral"
    result = await _run(env, [])

    assert result["status"] == "failed"
    assert env.provider.calls == []
    assert env.runs.doc["status"] == "failed"
    assert env.queue.failures and env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_01_blocked_stops_before_02(env):
    result = await _run(env, [story_reply("blocked")])

    assert result["run_status"] == "blocked"
    assert len(env.provider.calls) == 1
    assert env.runs.doc["status"] == "blocked"
    assert env.runs.doc["storyIssues"] == [ISSUE]
    assert env.runs.doc.get("script") is None
    assert env.queue.statuses[-1] == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_01_review_continues_and_keeps_issues(env):
    result = await _run(env, [story_reply("review"), script_reply()])

    assert result["run_status"] == "ready"
    assert len(env.provider.calls) == 2
    assert env.runs.doc["storyIssues"] == [ISSUE]


@pytest.mark.asyncio
async def test_02_review_keeps_script_issues(env):
    await _run(env, [story_reply(), script_reply("review")])

    assert env.runs.doc["status"] == "ready"
    assert env.runs.doc["scriptIssues"] == [ISSUE]


@pytest.mark.asyncio
async def test_02_blocked_is_blocked_run(env):
    blocked = {"status": "blocked", "payload": None, "issues": [ISSUE]}
    result = await _run(env, [story_reply(), blocked])

    assert result["run_status"] == "blocked"
    assert env.runs.doc["status"] == "blocked"
    assert env.runs.doc["scriptIssues"] == [ISSUE]
    assert "views" not in env.runs.doc


@pytest.mark.asyncio
async def test_invalid_02_reply_fails_run_keeps_raw_reply_and_shows_no_views(env):
    bad = script_reply()
    del bad["payload"]["adaptation_changes"]
    result = await _run(env, [story_reply(), bad])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed"
    assert "SCHEMA:" in doc["error"]["message"]
    assert doc["error"]["stage"] == "rc3_adaptation_script"
    assert doc.get("script") is None and doc.get("views") is None
    assert doc["calls"][1]["status"] == "failed"
    saved = env.uploads["rc3/proj-1/job-1/02_adaptation_script.json"]
    assert saved["response"]["payload"]["scenes"]
    assert saved["error"]
    assert env.queue.failures


@pytest.mark.asyncio
async def test_invalid_01_reply_stops_before_02(env):
    bad = story_reply()
    del bad["payload"]["unknowns"]
    result = await _run(env, [bad])

    assert result["status"] == "failed"
    assert len(env.provider.calls) == 1
    assert env.runs.doc["status"] == "failed"


@pytest.mark.asyncio
async def test_provider_exception_fails_run_and_records_the_call(env):
    result = await _run(env, [RuntimeError("400 schema rejected")])

    assert result["status"] == "failed"
    assert "400 schema rejected" in env.runs.doc["error"]["message"]
    assert env.runs.doc["calls"][0]["status"] == "failed"
    saved = env.uploads["rc3/proj-1/job-1/01_story_understanding.json"]
    assert saved["response"] is None and "400 schema rejected" in saved["error"]


@pytest.mark.asyncio
async def test_check_errors_are_shown_not_hidden(env):
    script = script_reply()
    script["payload"]["scenes"][0]["beats"][0]["actor_refs"] = ["GHOST"]
    await _run(env, [story_reply(), script])

    assert env.runs.doc["status"] == "ready"
    assert "UNKNOWN_ACTOR" in env.runs.doc["checkErrors"]
    beat_id = script["payload"]["scenes"][0]["beats"][0]["beat_id"]
    assert env.runs.doc["checkErrorRefs"]["UNKNOWN_ACTOR"] == [beat_id]
    assert set(env.runs.doc["checkErrorRefs"]) <= set(env.runs.doc["checkErrors"])


@pytest.mark.asyncio
async def test_empty_speaker_dialogue_is_repaired_before_the_check(env):
    from app.core import rc3_script
    from app.prompts.rc3 import contracts

    script = script_reply()
    beats = script["payload"]["scenes"][0]["beats"]
    target = next(b for b in beats if b["kind"] == "dialogue")
    target.update(actor_refs=[], delivery="voiceover")
    original = target["text"]
    await _run(env, [story_reply(), script])

    doc = env.runs.doc
    assert doc["status"] == "ready"
    assert doc["checkErrors"] == [] and doc["checkErrorRefs"] == {}
    assert doc["unnamedSpeakerRepairs"] == [
        {
            "beatId": target["beat_id"],
            "kind": "dialogue",
            "delivery": "voiceover",
            "text": original,
        }
    ]
    stored = next(
        b for sc in doc["script"]["scenes"] for b in sc["beats"] if b["beat_id"] == target["beat_id"]
    )
    assert (stored["kind"], stored["delivery"]) == ("action", "visual")
    assert stored["text"] == f"“{original}”"
    assert doc["views"]["scriptDigest"] == contracts.digest(doc["script"])
    assert doc["views"]["scriptDigest"] != contracts.digest(script["payload"])
    assert rc3_script.run_check_script(
        doc["script"], rc3_script.split_paragraphs(SOURCE), doc["storyPack"]
    ) == []


@pytest.mark.asyncio
async def test_clean_reply_stores_an_empty_repair_list(env):
    await _run(env, [story_reply(), script_reply()])
    assert env.runs.doc["unnamedSpeakerRepairs"] == []


@pytest.mark.asyncio
async def test_unexpected_crash_fails_job_and_run_instead_of_hanging(env, monkeypatch):
    # The task wrapper only logs; a crash past the provider calls used to leave the job
    # GENERATING and the run doc running, so stage 40 loaded forever.
    def boom(script, story_pack):
        raise IndexError("list index out of range")

    monkeypatch.setattr(handler.rc3_script, "render_views", boom)
    result = await _run(env, [story_reply(), script_reply()])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert "IndexError" in env.runs.doc["error"]["message"]
    assert env.queue.failures == [("internal_error", "IndexError: list index out of range")]


@pytest.mark.asyncio
async def test_cancellation_between_01_and_02(env, monkeypatch):
    class CancelAfterFirst(FakeQueue):
        async def get_job(self, job_id):
            if self.statuses:
                self.job.cancellation_requested = True
            return self.job

    queue = CancelAfterFirst(env.job)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    result = await _run(env, [story_reply(), script_reply()])

    assert result["status"] == "cancelled"
    assert len(env.provider.calls) == 1
    assert queue.statuses[-1] == JobStatus.CANCELLED


# --- Audit RC3-06 / RC3-13: source checks (warn-only, behind rc3_source_checks_enabled) ---------------------------------


@pytest.mark.asyncio
async def test_source_checks_are_not_written_while_the_switch_is_off(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", False)
    await _run(env, [story_reply(), script_reply()])
    assert "sourceChecks" not in env.runs.doc


@pytest.mark.asyncio
async def test_source_checks_are_written_beside_the_verdict_and_never_change_it(env, monkeypatch):
    await _run(env, [story_reply(), script_reply()])
    verdict = (env.runs.doc["status"], env.runs.doc["checkErrors"])
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    env.runs.doc.clear()
    await _run(env, [story_reply(), script_reply()])
    checks = env.runs.doc["sourceChecks"]
    assert checks["version"] == source_checks.VERSION and checks["purpose"] == "series_regular"
    assert {"findings", "counts", "coverage", "evidence", "candidates"} <= set(checks)
    assert (env.runs.doc["status"], env.runs.doc["checkErrors"]) == verdict


@pytest.mark.asyncio
async def test_a_failing_source_check_leaves_the_run_ready_without_it(env, monkeypatch):
    from app.core import rc3_source_checks

    def boom(*args, **kwargs):
        raise RuntimeError("check crashed")

    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    monkeypatch.setattr(rc3_source_checks, "check", boom)
    result = await _run(env, [story_reply(), script_reply()])
    assert result["run_status"] == "ready"
    assert env.runs.doc["status"] == "ready" and "sourceChecks" not in env.runs.doc


@pytest.mark.asyncio
async def test_a_blocked_02_still_gets_the_story_checks(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    blocked = {"status": "blocked", "payload": None, "issues": [ISSUE]}
    await _run(env, [story_reply(), blocked])
    assert env.runs.doc["status"] == "blocked"
    assert env.runs.doc["sourceChecks"]["coverage"] is None


# --- Audit F6a and F5: the glossary a run is made with ---------------------------------------------------------------

ENV_GLOSSARY = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN", "description": "주인공"}]}]


@pytest.mark.asyncio
async def test_a_failed_glossary_read_stops_the_job_before_any_model_call(env, monkeypatch):
    async def unreadable(project_id, prefix):
        return None  # what load_id_converter_doc answers when the read failed (shared loader, unchanged)

    monkeypatch.setattr(handler, "load_id_converter_doc", unreadable)
    result = await _run(env, [story_reply(), script_reply()])
    assert result["status"] == "failed"
    assert [code for code, _ in env.queue.failures] == ["glossary_unavailable"]
    assert env.runs.doc["status"] == "failed"
    assert "glossary" in env.runs.doc["error"]["message"]
    assert env.provider.calls == []  # R1 never received an empty glossary


@pytest.mark.asyncio
async def test_a_project_with_no_glossary_document_still_runs(env, monkeypatch):
    async def none_yet(project_id, prefix):
        return {}  # read fine, nothing stored: not a failure

    monkeypatch.setattr(handler, "load_id_converter_doc", none_yet)
    result = await _run(env, [story_reply(), script_reply()])
    assert result["status"] == "completed" and env.queue.failures == []


@pytest.mark.asyncio
async def test_the_run_records_the_glossary_it_was_made_with(env):
    from app.core import rc3_source_version

    await _run(env, [story_reply(), script_reply()])
    assert env.runs.doc["source"]["glossaryDigest"] == rc3_source_version.glossary_digest(ENV_GLOSSARY)


# --- Audit F10c: the run's brief says what the run really used ---------------------------------------------------------


@pytest.mark.asyncio
async def test_the_run_records_a_narration_request_that_was_not_allowed(env):
    env.job.rc3_brief = {**BRIEF, "allow_voiceover": True}  # the narration feature is off in tests by default
    await _run(env, [story_reply(), script_reply()])
    assert env.runs.doc["brief"]["allow_voiceover"] is False  # what the run used, for edits and Direction
    assert env.runs.doc["briefOverrides"] == {"allow_voiceover": {"asked": True, "used": False}}


@pytest.mark.asyncio
async def test_a_brief_used_as_sent_is_not_rewritten(env):
    await _run(env, [story_reply(), script_reply()])
    assert "briefOverrides" not in env.runs.doc
    assert all("brief" not in write for write in env.runs.writes)


# --- Audit F6b (owner-approved Option A): gender to R1, genre to R1 and R2 -----------------------------------------------


@pytest.mark.asyncio
async def test_r1_gets_known_genders_and_both_steps_get_the_genre(env, monkeypatch):
    async def gendered_glossary(project_id, prefix):
        return {
            "glossary": [
                {"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN", "description": "주인공", "gender": "female"}]},
                {"name": "은호", "type": "CHARACTER", "variants": [{"id": "EUNHO", "description": "d", "gender": "unknown"}]},
            ]
        }

    monkeypatch.setattr(handler, "load_id_converter_doc", gendered_glossary)
    env.job.rc3_brief = {**BRIEF, "genre": "romance_fantasy"}
    await _run(env, [story_reply(), script_reply()])

    r1 = env.uploads[env.runs.doc["calls"][0]["s3Key"]]["request"]["user"]
    r2 = env.uploads[env.runs.doc["calls"][1]["s3Key"]]["request"]["user"]
    assert r1["source_bundle"]["glossary"] == [
        {"id": "NARIN", "type": "CHARACTER", "name": "나린", "description": "주인공", "gender": "female"},
        {"id": "EUNHO", "type": "CHARACTER", "name": "은호", "description": "d"},
    ]
    assert r1["brief"]["genre"] == "romance_fantasy"
    assert r2["brief"]["genre"] == "romance_fantasy"


@pytest.mark.asyncio
async def test_a_brief_without_genre_reaches_both_steps_as_before(env):
    await _run(env, [story_reply(), script_reply()])
    r1 = env.uploads[env.runs.doc["calls"][0]["s3Key"]]["request"]["user"]
    r2 = env.uploads[env.runs.doc["calls"][1]["s3Key"]]["request"]["user"]
    assert r1["brief"] == BRIEF and r2["brief"] == BRIEF
    assert r1["source_bundle"]["glossary"] == [{"id": "NARIN", "type": "CHARACTER", "name": "나린", "description": "주인공"}]

def _script_with_written_line():
    script = _script()
    beat = script["scenes"][0]["beats"][0]
    beat["text"] = "책상 위 쪽지에는 '오늘 밤 정원에서 기다릴게'라고 적혀 있다."
    return {"status": "ready", "payload": script, "issues": []}


@pytest.mark.asyncio
async def test_scene_text_gate_on_writes_auto_entries(env, monkeypatch):
    await _run(env, [story_reply(), _script_with_written_line()])

    entries = env.runs.doc["sceneText"]
    assert [(e["text"], e["source"]) for e in entries] == [("오늘 밤 정원에서 기다릴게", "auto")]
    assert entries[0]["beatId"] == env.runs.doc["script"]["scenes"][0]["beats"][0]["beat_id"]


@pytest.mark.asyncio
async def test_scene_text_gate_on_without_lines_writes_empty_list(env, monkeypatch):
    await _run(env, [story_reply(), script_reply()])

    assert env.runs.doc["sceneText"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("chosen", ["rag", "rlm"])
async def test_analyzer_facts_reach_01_and_02(env, monkeypatch, chosen):
    """RLM PoC P2-12: only quote-checked facts are sent, to both calls, with their rule block."""
    paragraphs = [{"id": "P0001", "text": "나린은 섬주인의 딸이다."}]
    seen = []

    async def corpus(project_id, text, part_index):
        seen.append((text, part_index))
        return {"source": [{"episode": "proj-0", "paragraphs": paragraphs},
                           {"episode": project_id, "paragraphs": paragraphs}], "textDigests": {}}

    def fake(request, *, chosen):
        evidence = {"episode": "proj-0", "paragraph": "P0001", "quote": "섬주인의 딸"}
        candidate = {"subject": "나린", "field": "identity", "origin": "source", "text": {"ko": "섬주인의 딸"}}
        return {"status": "OK", "run_log": {}, "candidates": [
            {**candidate, "evidence": evidence},
            {**candidate, "text": {"ko": "지어낸 말"}, "evidence": {**evidence, "quote": "없는 문장"}},
            {**candidate, "origin": "suggested", "text": {"ko": "추측"}},
        ]}

    monkeypatch.setattr(handler.settings, "source_analyzer", chosen)
    monkeypatch.setattr(source_corpus, "load_series", corpus)
    monkeypatch.setattr(source_analyzer, "run", fake)
    result = await _run(env, [story_reply(), script_reply()])

    assert result["run_status"] == "ready"
    assert seen == [(SOURCE, 2)]
    sent = [{"episode": 1, "subject": "나린", "field": "identity", "text": {"ko": "섬주인의 딸"}}]
    for call in env.provider.calls:
        assert json.loads(call["prompt"])["source_facts"] == sent
    saved = [env.uploads[c["s3Key"]]["request"] for c in env.runs.doc["calls"]]
    assert all("source_facts) 규칙" in request["system"] for request in saved)
    assert [c["promptVersion"] for c in env.runs.doc["calls"]] == ["v10.facts-v1", "v11.facts-v1"]
    assert env.runs.doc["sourceAnalyzer"]["status"] == "OK"


@pytest.mark.asyncio
async def test_a_failed_analyzer_leaves_the_script_requests_unchanged(env, monkeypatch):
    async def broken(*_):
        raise ValueError("no text")

    monkeypatch.setattr(handler.settings, "source_analyzer", "rag")
    monkeypatch.setattr(source_corpus, "load_series", broken)
    result = await _run(env, [story_reply(), script_reply()])

    assert result["run_status"] == "ready"
    assert all("source_facts" not in json.loads(c["prompt"]) for c in env.provider.calls)
    assert [c["promptVersion"] for c in env.runs.doc["calls"]] == ["v10", "v11"]
    assert env.runs.doc["sourceAnalyzer"]["status"] == "FAILED"
