"""#980 step 6 — RC3 script route and run service guards."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_script_jobs as route
from app.models.job import JobStatus, JobType, Rc3ScriptJobSubmitRequest
from app.services.firestore import Rc3RunService

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")


def _request(**overrides):
    return Rc3ScriptJobSubmitRequest(
        project_id="p", text="본문", brief={"package_version": "RC3"}, **overrides
    )


class _Queue:
    def __init__(self, job=None):
        self.created = []
        self.job = job

    async def create_rc3_script_job(self, request, user_id):
        self.created.append((request, user_id))
        return SimpleNamespace(
            id="job-1", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc)
        )

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def queue(monkeypatch):
    q = _Queue()
    task = _Task()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: q)
    monkeypatch.setattr(route, "process_rc3_script_job", task)
    q.task = task
    return q


@pytest.mark.asyncio
async def test_submit_creates_and_queues(queue):
    response = await route.submit_rc3_script_job(_request(), USER)

    assert response.job_id == "job-1"
    assert queue.created[0][1] == "u1"
    assert queue.task.queued == ["job-1"]


@pytest.mark.asyncio
async def test_submit_accepts_openai(queue):
    await route.submit_rc3_script_job(_request(llm_provider="openai"), USER)
    assert queue.task.queued == ["job-1"]


@pytest.mark.asyncio
async def test_submit_refuses_an_unknown_provider_and_empty_text(queue):
    # 12-17 (OpenAI migration): OpenAI is accepted now (test_submit_accepts_openai); a provider outside the list is
    # refused by the request model itself (a 422 before the route runs).
    with pytest.raises(ValueError):
        _request(llm_provider="mistral")

    empty = Rc3ScriptJobSubmitRequest(project_id="p", text="  \n", brief={})
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(empty, USER)
    assert exc.value.status_code == 400
    assert queue.created == [] and queue.task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Queue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_script_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.STORY_ADAPTATION, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Queue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_script_job_status("j", USER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_backend_never_writes_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_run("p", "r", {"approval": {"approvedBy": "x"}})


# --------------------------------------------------------------------------- #995 apply_script_edit

from app.services import firestore as firestore_module  # noqa: E402
from app.services.firestore import Rc3ScriptEditRefused  # noqa: E402

OLD_SCRIPT = {"scenes": [{"beats": [{"beat_id": "B1", "text": "old"}]}]}
NEW_SCRIPT = {"scenes": [{"beats": [{"beat_id": "B1", "text": "new"}]}]}
NEWER_SCRIPT = {"scenes": [{"beats": [{"beat_id": "B1", "text": "newer"}]}]}
EDITOR = {"id": "u1", "name": "PD"}


class _Snap:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return self._data


class _Ref:
    def __init__(self, data):
        self.data = data

    async def get(self, transaction=None):
        assert transaction is not None, "run must be read inside the transaction"
        return _Snap(self.data)


class _Txn:
    def __init__(self, ref):
        self.ref = ref

    def update(self, ref, fields):
        for key, value in fields.items():
            if isinstance(value, firestore_module.firestore.ArrayUnion):
                self.ref.data[key] = list(self.ref.data.get(key) or []) + list(value.values)
            else:
                self.ref.data[key] = value


def _run(**overrides):
    run = {
        "status": "ready",
        "script": OLD_SCRIPT,
        "views": {"scriptDigest": "d0"},
        "approval": {"scriptDigest": "d0", "approvedBy": "x"},
        "checkErrors": ["stale"],
    }
    run.update(overrides)
    return run


@pytest.fixture
def run_service(monkeypatch):
    monkeypatch.setattr(firestore_module.firestore, "async_transactional", lambda fn: fn)
    svc = Rc3RunService.__new__(Rc3RunService)
    ref = _Ref(_run())
    svc.db = type("Db", (), {"transaction": lambda self: _Txn(ref)})()
    monkeypatch.setattr(svc, "_doc_ref", lambda p, r: ref)
    svc.ref = ref
    return svc


def _records(*fields):
    return [
        {"kind": "edit", "beatId": "B1", "field": f, "before": "a", "after": "b"} for f in fields
    ]


async def _edit(svc, base, script, digest, records, reason=None):
    return await svc.apply_script_edit(
        "p", "r", base, script, {"scriptDigest": digest}, records, EDITOR, reason
    )


@pytest.mark.asyncio
async def test_accepted_edit_writes_script_views_and_record(run_service):
    approval = dict(run_service.ref.data["approval"])
    n = await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"), "typo")

    data = run_service.ref.data
    assert n == 1
    assert data["script"] == NEW_SCRIPT and data["views"] == {"scriptDigest": "d1"}
    assert data["checkErrors"] == [] and data["edited"] is True
    assert data["approval"] == approval  # D4: untouched
    (record,) = data["edits"]
    assert record["baseDigest"] == "d0" and record["newDigest"] == "d1"
    assert record["reason"] == "typo" and record["by"] == EDITOR and record["at"]


@pytest.mark.asyncio
async def test_source_checks_are_replaced_only_when_given(run_service):
    """Audit P2: the edit writes the rechecked ``sourceChecks``; without them the old ones stay (shown as stale)."""
    run_service.ref.data["sourceChecks"] = {"scriptDigest": "d0", "findings": ["old"]}
    await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"))
    assert run_service.ref.data["sourceChecks"] == {"scriptDigest": "d0", "findings": ["old"]}
    fresh = {"scriptDigest": "d2", "findings": []}
    await run_service.apply_script_edit("p", "r", "d1", NEWER_SCRIPT, {"scriptDigest": "d2"}, _records("text"),
                                        EDITOR, None, source_checks=fresh)
    assert run_service.ref.data["sourceChecks"] == fresh


@pytest.mark.asyncio
async def test_model_script_is_set_once(run_service):
    await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"))
    assert run_service.ref.data["modelScript"] == OLD_SCRIPT
    await _edit(run_service, "d1", NEWER_SCRIPT, "d2", _records("text"))
    assert run_service.ref.data["modelScript"] == OLD_SCRIPT
    assert len(run_service.ref.data["edits"]) == 2


@pytest.mark.asyncio
async def test_text_and_speaker_append_two_records(run_service):
    assert await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text", "speaker")) == 2
    edits = run_service.ref.data["edits"]
    assert [e["field"] for e in edits] == ["text", "speaker"]
    assert {e["newDigest"] for e in edits} == {"d1"}


@pytest.mark.asyncio
async def test_stale_base_digest_conflicts_and_writes_nothing(run_service):
    before = dict(run_service.ref.data)
    with pytest.raises(Rc3ScriptEditRefused) as exc:
        await _edit(run_service, "other", NEW_SCRIPT, "d1", _records("text"))
    assert exc.value.reason == "script_changed"
    assert run_service.ref.data == before


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "blocked", "failed"])
async def test_non_ready_run_is_not_editable(run_service, status):
    run_service.ref.data["status"] = status
    with pytest.raises(Rc3ScriptEditRefused) as exc:
        await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"))
    assert exc.value.reason == "run_not_editable"
    assert "edits" not in run_service.ref.data


@pytest.mark.asyncio
async def test_missing_run_is_not_found(run_service):
    run_service.ref.data = None
    with pytest.raises(Rc3ScriptEditRefused) as exc:
        await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"))
    assert exc.value.reason == "run_not_found"


@pytest.mark.asyncio
async def test_501st_edit_is_refused(run_service):
    run_service.ref.data["edits"] = [{}] * Rc3RunService.MAX_SCRIPT_EDITS
    with pytest.raises(Rc3ScriptEditRefused) as exc:
        await _edit(run_service, "d0", NEW_SCRIPT, "d1", _records("text"))
    assert exc.value.reason == "edit_limit"


# --------------------------------------------------------------------------- #995 POST /edit

import copy  # noqa: E402
import json  # noqa: E402
from pathlib import Path  # noqa: E402

from app.core import rc3_script as core  # noqa: E402
from app.models.job import Rc3ScriptEditRequest  # noqa: E402

FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "app" / "prompts" / "rc3" / "tests" / "script_fixture.json"
)
PACK = {
    "entities": [
        {"entity_id": e, "source_refs": ["P0001"], "facts": "f", "display_name": e}
        for e in ("P1", "P2")
    ],
    "locations": [{"location_id": "L1", "source_refs": ["P0001"], "facts": "f"}],
    "events": [
        {"event_id": e, "source_refs": ["P0001"], "cause": "c", "result": "r", "knowledge_state": "k"}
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


class _EditService:
    def __init__(self, run):
        self.run = run
        self.calls = []
        self.kwargs = []
        self.refuse = None

    async def get_run(self, project_id, run_id):
        return self.run

    async def apply_script_edit(self, *args, **kwargs):
        if self.refuse:
            raise Rc3ScriptEditRefused(self.refuse, self.refuse)
        self.calls.append(args)
        self.kwargs.append(kwargs)
        return len(args[5])


@pytest.fixture
def edit_env(monkeypatch):
    script = _script()
    run = {
        "status": "ready",
        "script": script,
        "storyPack": PACK,
        "source": {"s3Key": "k"},
        "views": core.render_views(script, PACK),
    }
    service = _EditService(run)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)

    async def fake_download(key):
        return "그녀는 소리쳤다."

    monkeypatch.setattr(route, "download_text_object", fake_download)
    service.download = fake_download
    return service


def _edit_request(service, **overrides):
    fields = dict(
        project_id="p", run_id="r", editor={"id": "u1", "name": "PD"},
        base_digest=(service.run or {"views": {}})["views"].get("scriptDigest", "x"),
        beat_id="B2", text="살려줘!",
    )
    fields.update(overrides)
    return Rc3ScriptEditRequest(**fields)


async def _refusal(service, **overrides):
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_script(_edit_request(service, **overrides), USER)
    return exc.value


@pytest.mark.asyncio
async def test_edit_accepted_returns_new_digest_and_views(edit_env):
    old = edit_env.run["views"]["scriptDigest"]
    response = await route.edit_rc3_script(_edit_request(edit_env), USER)

    assert response.script_digest != old
    assert "살려줘!" in response.views["story"]
    assert response.edits_appended == 1
    base, new_script, views, records, editor, reason = (
        edit_env.calls[0][2], edit_env.calls[0][3], edit_env.calls[0][4],
        edit_env.calls[0][5], edit_env.calls[0][6], edit_env.calls[0][7],
    )
    assert base == old and views["scriptDigest"] == response.script_digest
    assert editor == {"id": "u1", "name": "PD"} and records[0]["field"] == "text"


@pytest.mark.asyncio
async def test_edit_failing_the_check_is_422_and_writes_nothing(edit_env):
    # B1 is an action beat, so a speaker is refused before any check
    error = await _refusal(edit_env, beat_id="B1", text=None, speaker="P2")
    assert error.status_code == 422 and error.detail["code"] == "speaker_not_editable"
    # empty text is refused by the core; whitespace too
    assert (await _refusal(edit_env, text="  ")).detail["code"] == "empty_text"
    # text that breaks check_script: a source ref the paragraphs do not have
    edit_env.run["script"]["scenes"][0]["beats"][1]["source_refs"] = ["P0099"]
    edit_env.run["views"] = core.render_views(edit_env.run["script"], PACK)
    error = await _refusal(edit_env)
    assert error.status_code == 422 and error.detail["code"] == "check_failed"
    assert "UNKNOWN_SOURCE" in error.detail["errors"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_re_splits_with_the_rule_the_run_was_made_with(edit_env, monkeypatch):
    async def two_lines(key):
        return "그녀는 소리쳤다.\n도와줘!"

    monkeypatch.setattr(route, "download_text_object", two_lines)
    edit_env.run["script"]["scenes"][0]["beats"][1]["source_refs"] = ["P0002"]
    edit_env.run["views"] = core.render_views(edit_env.run["script"], PACK)

    # An older run (no recorded rule) splits on blank lines: one paragraph, so P0002 is unknown.
    error = await _refusal(edit_env)
    assert error.detail["code"] == "check_failed" and "UNKNOWN_SOURCE" in error.detail["errors"]

    # A run made with the line rule re-splits the same way and accepts the edit.
    edit_env.run["source"]["paragraphSplit"] = "line"
    response = await route.edit_rc3_script(_edit_request(edit_env), USER)
    assert response.edits_appended == 1


@pytest.mark.asyncio
async def test_edit_stale_digest_and_non_ready_are_409(edit_env):
    error = await _refusal(edit_env, base_digest="old")
    assert error.status_code == 409 and error.detail["code"] == "script_changed"
    edit_env.run["status"] = "blocked"
    error = await _refusal(edit_env)
    assert error.status_code == 409 and error.detail["code"] == "run_not_editable"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_lost_race_in_transaction_is_409(edit_env):
    edit_env.refuse = "script_changed"
    error = await _refusal(edit_env)
    assert error.status_code == 409 and error.detail["code"] == "script_changed"


@pytest.mark.asyncio
async def test_edit_missing_run_or_beat_is_404(edit_env):
    assert (await _refusal(edit_env, beat_id="B99")).status_code == 404
    edit_env.run = None
    error = await _refusal(edit_env, base_digest="x")
    assert error.status_code == 404 and error.detail["code"] == "run_not_found"


@pytest.mark.asyncio
async def test_reset_before_any_edit_is_422_no_model_script(edit_env):
    for reset in ("beat", "all"):
        error = await _refusal(edit_env, reset=reset, text=None)
        assert error.status_code == 422 and error.detail["code"] == "no_model_script"


@pytest.mark.asyncio
async def test_reset_all_restores_model_script(edit_env):
    original = copy.deepcopy(edit_env.run["script"])
    edit_env.run["modelScript"] = original
    edit_env.run["script"]["scenes"][0]["beats"][1]["text"] = "살려줘!"
    edit_env.run["views"] = core.render_views(edit_env.run["script"], PACK)

    response = await route.edit_rc3_script(_edit_request(edit_env, reset="all", text=None), USER)

    assert edit_env.calls[0][3] == original
    assert response.script_digest == core.render_views(original, PACK)["scriptDigest"]
    assert edit_env.calls[0][5][0]["kind"] == "reset_all"


def _repaired_run(edit_env):
    """A run whose B2 had no speaker, stored repaired (the handler's output)."""
    raw = _script()
    next(b for sc in raw["scenes"] for b in sc["beats"] if b["beat_id"] == "B2").update(
        actor_refs=[], delivery="voiceover"
    )
    repaired, repairs = core.repair_unnamed_speakers(raw)
    assert len(repairs) == 1
    edit_env.run.update(script=repaired, views=core.render_views(repaired, PACK))
    return repaired


@pytest.mark.asyncio
async def test_text_edit_on_a_repaired_beat_keeps_it_an_action_beat(edit_env):
    _repaired_run(edit_env)
    response = await route.edit_rc3_script(_edit_request(edit_env, text="부고입니다."), USER)

    new_script = edit_env.calls[0][3]
    beat = next(b for sc in new_script["scenes"] for b in sc["beats"] if b["beat_id"] == "B2")
    assert beat["kind"] == "action" and beat["text"] == "부고입니다."
    assert response.edits_appended == 1


@pytest.mark.asyncio
async def test_reset_beat_on_a_repaired_beat_returns_to_the_repaired_beat(edit_env):
    repaired = copy.deepcopy(_repaired_run(edit_env))
    edit_env.run["modelScript"] = copy.deepcopy(repaired)
    next(
        b for sc in edit_env.run["script"]["scenes"] for b in sc["beats"] if b["beat_id"] == "B2"
    )["text"] = "고쳤다"
    edit_env.run["views"] = core.render_views(edit_env.run["script"], PACK)

    await route.edit_rc3_script(_edit_request(edit_env, reset="beat", text=None), USER)

    new_script = edit_env.calls[0][3]
    beat = next(b for sc in new_script["scenes"] for b in sc["beats"] if b["beat_id"] == "B2")
    original = next(
        b for sc in repaired["scenes"] for b in sc["beats"] if b["beat_id"] == "B2"
    )
    assert beat["kind"] == "action" and beat["text"] == original["text"]


@pytest.mark.asyncio
async def test_edit_s3_failure_is_502_and_writes_nothing(edit_env, monkeypatch):
    async def boom(key):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(route, "download_text_object", boom)
    error = await _refusal(edit_env)
    assert error.status_code == 502 and error.detail["code"] == "source_text_unavailable"
    assert edit_env.calls == []


# --------------------------------------------------------------------------- audit P2: source checks after an edit

from app.core import rc3_source_checks  # noqa: E402

P2_GLOSSARY = [{"name": "P1", "type": "CHARACTER", "variants": [{"id": "P1", "gender": "female"}]}]


def _checked(service, glossary=P2_GLOSSARY):
    """Give the run source checks as the job would have written them, made with ``glossary``."""
    run = service.run
    paragraphs = core.split_paragraphs("그녀는 소리쳤다.", core.paragraph_split_mode(run))
    result = rc3_source_checks.check(run["storyPack"], run["script"], paragraphs, glossary, run.get("brief"))
    run["sourceChecks"] = rc3_source_checks.stamp(result, run["views"]["scriptDigest"], glossary)


@pytest.fixture
def p2_env(edit_env, monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_source_checks_enabled", True)
    holder = SimpleNamespace(glossary=P2_GLOSSARY)

    class _IdConverter:
        async def get_data(self, project_id):
            return {"glossary": holder.glossary}

    monkeypatch.setattr(route, "get_id_converter_service", lambda: _IdConverter())
    _checked(edit_env)
    edit_env.holder = holder
    return edit_env


@pytest.mark.asyncio
async def test_an_edit_redoes_the_source_checks_with_the_runs_glossary(p2_env):
    old = p2_env.run["sourceChecks"]
    response = await route.edit_rc3_script(_edit_request(p2_env), USER)
    fresh = p2_env.kwargs[0]["source_checks"]
    assert fresh["scriptDigest"] == response.script_digest != old["scriptDigest"]
    assert fresh["glossaryDigest"] == old["glossaryDigest"]
    assert fresh["rules"] == rc3_source_checks.RULES


@pytest.mark.asyncio
async def test_a_changed_glossary_leaves_the_old_checks_to_show_as_stale(p2_env):
    p2_env.holder.glossary = P2_GLOSSARY + [{"name": "새 인물", "type": "CHARACTER", "variants": [{"id": "C_NEW"}]}]
    await route.edit_rc3_script(_edit_request(p2_env), USER)
    assert "source_checks" not in p2_env.kwargs[0]


@pytest.mark.asyncio
async def test_no_recheck_with_the_switch_off_or_on_a_run_without_checks(p2_env, monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_source_checks_enabled", False)
    await route.edit_rc3_script(_edit_request(p2_env), USER)
    monkeypatch.setattr(route.get_settings(), "rc3_source_checks_enabled", True)
    del p2_env.run["sourceChecks"]
    p2_env.run["views"] = core.render_views(p2_env.run["script"], PACK)
    await route.edit_rc3_script(_edit_request(p2_env, text="또 바꿈"), USER)
    # The check errors are always passed (the workflow contract); no source checks are.
    assert len(p2_env.kwargs) == 2 and not any("source_checks" in kwargs for kwargs in p2_env.kwargs)


@pytest.mark.asyncio
async def test_a_failing_recheck_never_refuses_the_edit(p2_env, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("check crashed")

    monkeypatch.setattr(rc3_source_checks, "check", boom)
    response = await route.edit_rc3_script(_edit_request(p2_env), USER)
    assert response.edits_appended == 1 and "source_checks" not in p2_env.kwargs[0]


@pytest.mark.asyncio
async def test_models_names_the_default_and_each_choice(monkeypatch):
    settings = SimpleNamespace(story_adaptation_llm_provider="gemini", story_adaptation_llm_model="gemini-x")
    monkeypatch.setattr(route, "get_settings", lambda: settings)

    models = await route.get_rc3_script_models(USER)

    assert models["default"] == {"provider": "gemini", "model": "gemini-x"}
    assert models["choices"]["gemini"] == "gemini-x"
    assert models["choices"]["anthropic"].startswith("claude-")
