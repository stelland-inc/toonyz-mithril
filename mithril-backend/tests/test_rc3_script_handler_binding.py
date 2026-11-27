"""M1 U3: the script worker and the binding writer (``app.services.rc3_source_binding``).

**Switch off, nothing changes.** ``GOLDEN`` holds what the worker did in five scenarios **before U3 was added**: every
update of the run document, every S3 read and write, every job-queue call, every ledger row and every model call (its
prompt by digest). It was recorded from the unchanged worker with these same fakes, every setting at its declared
default. The worker is run again here with ``rc3_source_binding_enabled`` off and the binding writer made to fail the
test if it is ever called; what it does must equal the recording exactly.

**Switch on.** The binding is attempted once, after the run's ``source.*`` is recorded and before the first model call;
a failing or slow binding never fails or holds up the run beyond its limit, and the run document is never written by it.

The fakes are those of ``tests/test_rc3_script_handler.py``, which this file does not change.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import Settings
from app.models.job import JobStatus, JobType
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_script_generation as handler
from tests.test_rc3_script_handler import BRIEF, SOURCE, FakeCredits, FakeProvider, FakeQueue, FakeRuns, script_reply, story_reply

GOLDEN = Path(__file__).parent / "fixtures" / "rc3_source_binding" / "worker_switch_off_golden.json"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _plain(value: Any) -> Any:
    """A recorded value as JSON keeps it: enums by value, everything else as it is or by its text."""
    return json.loads(json.dumps(value, default=lambda v: getattr(v, "value", str(v)), sort_keys=True, ensure_ascii=False))


def pin_defaults(monkeypatch) -> None:
    """Every setting at its declared default, so the recording depends on no environment."""
    settings = handler.settings
    for name, field in Settings.model_fields.items():
        monkeypatch.setattr(settings, name, field.get_default(call_default_factory=True))


class Recording:
    """What the worker did, in order."""

    def __init__(self) -> None:
        self.events: list[list[Any]] = []

    def add(self, *event: Any) -> None:
        self.events.append(_plain(list(event)))


class StillClock:
    """``time`` for the call recorder, its clock stopped: a model call's ``latencyMs`` is 0 however busy the machine is
    (the recording holds 0 everywhere; with the real clock a loaded machine could make it 1)."""

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)

    @staticmethod
    def monotonic() -> float:
        return 0.0


def recording_env(monkeypatch, *, source_fails: bool = False) -> SimpleNamespace:
    """The environment of ``tests/test_rc3_script_handler.py``'s ``env`` fixture, with every call recorded."""
    pin_defaults(monkeypatch)
    monkeypatch.setattr(rc3_calls, "time", StillClock())
    rec = Recording()

    async def fake_upload(key, payload, **kwargs):
        rec.add("s3.write", key, payload, kwargs)

    async def fake_download(key, **kwargs):
        rec.add("s3.read", key, kwargs)
        if source_fails:
            raise OSError("S3 is down")
        return SOURCE

    async def fake_glossary_doc(project_id, prefix):
        rec.add("idConverter.read", project_id)
        return {"glossary": [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN", "description": "주인공"}]}]}

    job = SimpleNamespace(id="job-1", project_id="proj-1", user_id="user-1", type=JobType.RC3_SCRIPT, status=JobStatus.PENDING,
                          rc3_text_s3_key="rc3/proj-1/job-1/source.txt", rc3_brief=BRIEF, llm_provider=None,
                          cancellation_requested=False)

    class Queue(FakeQueue):
        async def get_job(self, job_id):
            rec.add("queue.get_job", job_id)
            return await super().get_job(job_id)

        async def update_job_status(self, job_id, status, **kwargs):
            rec.add("queue.status", job_id, status, kwargs)
            await super().update_job_status(job_id, status, **kwargs)

        async def fail_job(self, job_id, code, message, retryable=False):
            rec.add("queue.fail", job_id, code, message, retryable)
            await super().fail_job(job_id, code, message, retryable)

    class Runs(FakeRuns):
        async def update_run(self, project_id, run_id, fields):
            rec.add("run.update", project_id, run_id, fields)
            await super().update_run(project_id, run_id, fields)

    class Credits(FakeCredits):
        async def record_credit(self, **kwargs):
            rec.add("credits", kwargs)
            await super().record_credit(**kwargs)

    class Provider(FakeProvider):
        async def generate_structured(self, model, prompt, response_schema, **kwargs):
            rec.add("model.call", model, _digest(prompt), _digest(json.dumps(response_schema, sort_keys=True)), sorted(kwargs))
            return await super().generate_structured(model, prompt, response_schema, **kwargs)

    queue, runs, credits = Queue(job), Runs(), Credits()
    state = SimpleNamespace(job=job, queue=queue, runs=runs, credits=credits, provider=None, rec=rec, Provider=Provider)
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


# The scenarios of the recording: replies of the two model calls, and whether the source read fails.
SCENARIOS: dict[str, dict[str, Any]] = {
    "ready": {"replies": lambda: [story_reply(), script_reply()]},
    "review": {"replies": lambda: [story_reply("review"), script_reply("review")]},
    "story_blocked": {"replies": lambda: [story_reply("blocked")]},
    "provider_error": {"replies": lambda: [RuntimeError("provider down")]},
    "source_unavailable": {"replies": lambda: [], "source_fails": True},
}


async def record(monkeypatch, name: str) -> dict[str, Any]:
    """One scenario, run through the worker; its recording and the worker's result."""
    scenario = SCENARIOS[name]
    with monkeypatch.context() as patch:
        state = recording_env(patch, source_fails=scenario.get("source_fails", False))
        state.provider = state.Provider(scenario["replies"]())
        result = await handler.process_rc3_script("job-1")
        return {"result": _plain(result), "events": state.rec.events}


async def record_all(monkeypatch) -> dict[str, Any]:
    return {name: await record(monkeypatch, name) for name in SCENARIOS}


GLOSSARY_DOC = {"glossary": [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "NARIN", "description": "주인공"}]}]}
REACHES_SOURCE = ("ready", "review", "story_blocked", "provider_error")  # the scenarios that record the run's source


def golden() -> dict[str, Any]:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def after_source(events: list[Any], *inserted: list[Any]) -> list[Any]:
    """``events`` with ``inserted`` right after the update that records the run's ``source.*``."""
    at = [i for i, e in enumerate(events) if e[0] == "run.update" and "source.s3Key" in e[3]]
    assert len(at) == 1, at
    return events[: at[0] + 1] + [_plain(list(e)) for e in inserted] + events[at[0] + 1 :]


async def record_with(monkeypatch, name: str, setup) -> dict[str, Any]:
    """``record``, with ``setup(patch, state)`` run on the environment before the worker."""
    scenario = SCENARIOS[name]
    with monkeypatch.context() as patch:
        state = recording_env(patch, source_fails=scenario.get("source_fails", False))
        state.provider = state.Provider(scenario["replies"]())
        setup(patch, state)
        result = await handler.process_rc3_script("job-1")
        return {"result": _plain(result), "events": state.rec.events, "state": state}


def service_env(patch, state, *, run: dict[str, Any] | None = None, wrap_timeout: tuple[float, float] | None = None) -> None:
    """The real binding writer, its run read and its write on fakes: the run service is the worker's own recorded one,
    so any write of the run document would show in the recording. The run job's server record (H-1) names a finished
    conversion that was not span-tagged (so ``bind`` refuses it on its mode, and S3 is never reached)."""
    from app.models.job import JobStatus, JobType
    from app.services import rc3_source_binding as sb
    from tests.test_rc3_source_binding import FakeDb

    patch.setattr(handler.settings, "rc3_source_binding_enabled", True)
    state.db, state.s3_reads, state.outcomes = FakeDb(), [], []
    original = {"kind": "file", "digest": "a" * 64}
    conversion = SimpleNamespace(id="conv-1", project_id="proj-1", type=JobType.ID_CONVERTER_BATCH,
                                 status=JobStatus.COMPLETED, tagging_mode=None, total_chunks=1, source_key="k",
                                 chapter_sources=None, original_text=None, rc3_original=original)
    state.job.rc3_provenance = {"conversionJobId": "conv-1", "original": dict(original), "textDigest": _digest(SOURCE)}
    glossary_read = handler.load_id_converter_doc

    async def glossary_doc(project_id, prefix):
        doc = await glossary_read(project_id, prefix)
        return {**doc, "batchJobId": "conv-1", "sourceRevision": "a" * 64}

    async def get_conversion(job_id):
        state.rec.add("binding.get_job", job_id)
        return conversion

    patch.setattr(handler, "load_id_converter_doc", glossary_doc)
    stored_run = run if run is not None else {"source": {"textDigest": _digest(SOURCE), "sourceRevision": "a" * 64}}

    async def get_run(project_id, run_id):
        state.rec.add("binding.get_run", project_id, run_id)
        if isinstance(stored_run, BaseException):
            raise stored_run
        if getattr(state, "get_run_delay", 0):
            await asyncio.sleep(state.get_run_delay)
        return json.loads(json.dumps(stored_run))

    def no_s3(client_of, bucket, key):  # U3's one S3 call, in its own pool thread
        state.s3_reads.append(key)
        raise AssertionError("no S3 read is expected here")

    patch.setattr(state.runs, "get_run", get_run, raising=False)
    patch.setattr(state.runs, "db", state.db, raising=False)
    patch.setattr(sb, "get_rc3_run_service", lambda: state.runs)
    patch.setattr(sb, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_conversion))
    patch.setattr(sb, "_get_object", no_s3)
    real = sb.bind_run

    async def bind_run(job, **kwargs):
        if wrap_timeout:
            kwargs.update(timeout=wrap_timeout[0], reserve=wrap_timeout[1])
        outcome = await real(job, **kwargs)
        state.rec.add("binding.done", outcome)
        state.outcomes.append(outcome)
        return outcome
    patch.setattr(sb, "bind_run", bind_run)


# --- switch off --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_switch_off_the_worker_does_exactly_what_it_did_before_u3(monkeypatch):
    from app.services import rc3_source_binding as sb

    calls: list[Any] = []

    async def must_not_run(*args, **kwargs):
        calls.append(args)
        raise AssertionError("the binding writer ran with its switch off")

    monkeypatch.setattr(sb, "bind_run", must_not_run)
    for method in ("_prepare", "_write"):
        monkeypatch.setattr(sb, method, must_not_run)
    recorded = await record_all(monkeypatch)
    assert calls == []
    assert recorded == golden()


@pytest.mark.asyncio
async def test_switch_off_is_what_every_scenario_ran_with(monkeypatch):
    seen = []

    def setup(patch, state):
        seen.append(handler.settings.rc3_source_binding_enabled)
    for name in SCENARIOS:
        await record_with(monkeypatch, name, setup)
    assert seen == [False] * len(SCENARIOS)


def test_the_golden_was_recorded_before_u3_and_is_complete():
    recorded = golden()
    assert sorted(recorded) == sorted(SCENARIOS)
    kinds = {e[0] for r in recorded.values() for e in r["events"]}
    assert kinds == {"queue.get_job", "queue.status", "queue.fail", "s3.read", "s3.write", "idConverter.read", "run.update",
                     "credits", "model.call"}
    assert not any(e[0].startswith("binding") for r in recorded.values() for e in r["events"])


# --- switch on -------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(SCENARIOS))
async def test_switch_on_binds_once_after_the_source_and_before_any_model_call(monkeypatch, name):
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        patch.setattr(handler.settings, "rc3_source_binding_enabled", True)

        async def bind_run(job, *, text, split, id_converter_doc):
            state.rec.add("binding.start", job.id, job.project_id, _digest(text), split, id_converter_doc)
            await asyncio.sleep(0.05)  # nothing else of the run goes on meanwhile
            state.rec.add("binding.done", sb.WRITTEN)
            return sb.WRITTEN
        patch.setattr(sb, "bind_run", bind_run)

    recorded = await record_with(monkeypatch, name, setup)
    expected = golden()[name]
    assert recorded["result"] == expected["result"]
    if name in REACHES_SOURCE:
        assert recorded["events"] == after_source(
            expected["events"], ["binding.start", "job-1", "proj-1", _digest(SOURCE), "blank", GLOSSARY_DOC],
            ["binding.done", sb.WRITTEN])
    else:  # the source could not be read: the run stops before its source is recorded, and nothing is bound
        assert recorded["events"] == expected["events"]


@pytest.mark.asyncio
async def test_switch_on_the_binding_comes_before_the_previous_episodes_state(monkeypatch):
    """The owner's position: after ``source.*``, before ``_previous_state`` (which records nothing with its gates off,
    so it is made visible here)."""
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        patch.setattr(handler.settings, "rc3_source_binding_enabled", True)
        real = handler._previous_state

        async def previous_state(project_id):
            state.rec.add("previous_state", project_id)
            return await real(project_id)

        async def bind_run(job, **kwargs):
            state.rec.add("binding.done", sb.WRITTEN)
            return sb.WRITTEN
        patch.setattr(handler, "_previous_state", previous_state)
        patch.setattr(sb, "bind_run", bind_run)

    recorded = await record_with(monkeypatch, "ready", setup)
    assert recorded["events"] == after_source(golden()["ready"]["events"], ["binding.done", sb.WRITTEN],
                                              ["previous_state", "proj-1"])


@pytest.mark.asyncio
async def test_switch_on_the_binding_takes_the_runs_split_rule(monkeypatch):
    from app.services import rc3_source_binding as sb

    splits = []

    def setup(patch, state):
        patch.setattr(handler.settings, "rc3_source_binding_enabled", True)
        patch.setattr(handler.settings, "rc3_line_paragraphs_enabled", True)

        async def bind_run(job, *, text, split, id_converter_doc):
            splits.append(split)
            return sb.WRITTEN
        patch.setattr(sb, "bind_run", bind_run)

    await record_with(monkeypatch, "ready", setup)
    assert splits == ["line"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", REACHES_SOURCE)
async def test_switch_on_the_real_writer_never_writes_the_run_document(monkeypatch, name):
    from app.services import rc3_source_binding as sb

    recorded = await record_with(monkeypatch, name, lambda patch, state: service_env(patch, state))
    state, expected = recorded["state"], golden()[name]
    assert recorded["result"] == expected["result"]
    assert recorded["events"] == after_source(expected["events"], ["binding.get_run", "proj-1", "job-1"],
                                              ["binding.get_job", "conv-1"], ["binding.done", sb.WRITTEN])
    assert [e for e in recorded["events"] if e[0] == "run.update"] == [e for e in expected["events"] if e[0] == "run.update"]
    assert state.db.writes == ["projects/proj-1/rc3Runs/job-1/textBinding/v1"] and state.s3_reads == []
    stored = state.db.docs["projects/proj-1/rc3Runs/job-1/textBinding/v1"]
    assert stored["writer"] == sb.WRITER and stored["reason"] == "NOT_SPAN_TAGGED"
    assert stored["conversion"] == {"jobId": "conv-1", "mode": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["run_read", "binding", "write", "service"])
async def test_switch_on_a_failing_binding_never_fails_the_run(monkeypatch, failure):
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        service_env(patch, state, run=RuntimeError("firestore down") if failure == "run_read" else None)
        if failure == "binding":
            patch.setattr(sb.text_context, "bind", lambda **_: (_ for _ in ()).throw(RuntimeError("bug")))
        if failure == "write":
            state.db.create_error = RuntimeError("firestore down")
        if failure == "service":
            real = sb.get_rc3_run_service
            calls = iter([real, lambda: (_ for _ in ()).throw(RuntimeError("no service"))])
            patch.setattr(sb, "get_rc3_run_service", lambda: next(calls)())

    for name in REACHES_SOURCE:
        recorded = await record_with(monkeypatch, name, setup)
        expected, state = golden()[name], recorded["state"]
        assert recorded["result"] == expected["result"], failure
        lookup = [] if failure == "run_read" else [["binding.get_job", "conv-1"]]
        assert recorded["events"] == after_source(expected["events"], ["binding.get_run", "proj-1", "job-1"], *lookup,
                                                  ["binding.done", sb.FAILED]), failure
        assert state.db.docs == {} and state.outcomes == [sb.FAILED]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", REACHES_SOURCE)
async def test_switch_on_a_writer_that_raises_never_fails_the_run(monkeypatch, name):
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        patch.setattr(handler.settings, "rc3_source_binding_enabled", True)

        async def bind_run(job, **kwargs):
            state.rec.add("binding.start")
            raise RuntimeError("a bug in the writer")
        patch.setattr(sb, "bind_run", bind_run)

    recorded = await record_with(monkeypatch, name, setup)
    expected = golden()[name]
    assert recorded["result"] == expected["result"]
    assert recorded["events"] == after_source(expected["events"], ["binding.start"])


@pytest.mark.asyncio
async def test_switch_on_a_writer_that_cannot_be_imported_never_fails_the_run(monkeypatch, caplog):
    import app.services
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        patch.setattr(handler.settings, "rc3_source_binding_enabled", True)

        async def reached(*args, **kwargs):  # never reached; should the import succeed, it shows in the recording
            state.rec.add("binding.reached")
        patch.setattr(sb, "bind_run", reached)
        patch.delattr(app.services, "rc3_source_binding", raising=False)
        patch.setitem(sys.modules, "app.services.rc3_source_binding", None)  # as if the module were not deployed

    with caplog.at_level("WARNING"):
        recorded = await record_with(monkeypatch, "ready", setup)
    assert recorded["result"] == golden()["ready"]["result"] and recorded["events"] == golden()["ready"]["events"]
    assert "the text binding was skipped" in caplog.text and "ModuleNotFoundError" in caplog.text


@pytest.mark.asyncio
async def test_switch_on_a_slow_binding_holds_the_run_no_longer_than_its_limit(monkeypatch):
    from app.services import rc3_source_binding as sb

    def setup(patch, state):
        service_env(patch, state, wrap_timeout=(0.3, 0.1))
        state.get_run_delay = 1.0

    started = time.monotonic()
    recorded = await record_with(monkeypatch, "ready", setup)
    elapsed = time.monotonic() - started
    expected, state = golden()["ready"], recorded["state"]
    assert recorded["result"] == expected["result"] and elapsed < 0.9
    assert recorded["events"] == after_source(expected["events"], ["binding.get_run", "proj-1", "job-1"],
                                              ["binding.done", sb.TIMED_OUT])  # the read never answered in time
    await asyncio.sleep(1.0)  # the read would have answered by now
    assert state.db.docs == {} and state.db.writes == []


def test_the_default_limit_is_the_owners_twenty_seconds():
    import inspect

    from app.services import rc3_source_binding as sb

    defaults = inspect.signature(sb.bind_run).parameters
    assert defaults["timeout"].default == 20.0 and defaults["reserve"].default == 5.0


# --- the switch, and where the writer is reached from ------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile_or_environment_default():
    import app.config as config_module
    from app.core import app_environment
    from app.core.rc3_profiles import PROFILES

    name = "rc3_source_binding_enabled"
    assert Settings.model_fields[name].default is False
    assert getattr(Settings(_env_file=None), name) is False
    # No list of switches an environment turns on (``DEVELOPMENT_SWITCHES``, called ``SANDBOX_SWITCHES`` on the
    # integration branch) and no list of prerequisites names it, whatever they are called.
    lists = {f"{m.__name__}.{k}": v for m in (config_module, app_environment) for k, v in vars(m).items()
             if isinstance(v, (tuple, list, set, frozenset)) and v and all(isinstance(x, str) for x in v)}
    assert any("SWITCHES" in k for k in lists) and not [k for k, v in lists.items() if name in v]
    for profile in PROFILES:
        assert name not in PROFILES[profile]
        assert getattr(Settings(_env_file=None, rc3_quality_profile=profile), name) is False
        assert getattr(Settings(_env_file=None, rc3_quality_profile=profile, app_environment="development"), name) is False
    for env_file in (Path(__file__).parents[1] / ".env.example", Path(__file__).parents[1] / "DEPLOYMENT.md"):
        assert name.upper() not in env_file.read_text(encoding="utf-8")


@pytest.mark.parametrize("value,expected", [("false", False), ("0", False), ("true", True), ("1", True)])
def test_the_environment_variable_turns_it_off_or_on_whatever_the_default(monkeypatch, value, expected):
    """The emergency override: ``RC3_SOURCE_BINDING_ENABLED`` wins over the default (today's ``False``, and a future
    ``True``, simulated by a subclass), over every quality profile and over the development defaults."""
    from app.core.rc3_profiles import PROFILES

    class DefaultOn(Settings):
        rc3_source_binding_enabled: bool = True

    monkeypatch.setenv("RC3_SOURCE_BINDING_ENABLED", value)
    for settings_class in (Settings, DefaultOn):
        assert settings_class(_env_file=None).rc3_source_binding_enabled is expected
        assert settings_class(_env_file=None, app_environment="development").rc3_source_binding_enabled is expected
        for profile in PROFILES:
            assert settings_class(_env_file=None, rc3_quality_profile=profile).rc3_source_binding_enabled is expected
    monkeypatch.delenv("RC3_SOURCE_BINDING_ENABLED")
    assert DefaultOn(_env_file=None).rc3_source_binding_enabled is True  # the subclass is a real default-on


def test_the_worker_reaches_the_writer_only_inside_its_guarded_branch():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(handler))
    guards = [n for n in ast.walk(tree) if isinstance(n, ast.If) and ast.unparse(n.test) == "settings.rc3_source_binding_enabled"]
    assert len(guards) == 1 and not guards[0].orelse
    (block,) = guards[0].body
    assert isinstance(block, ast.Try) and not block.orelse and not block.finalbody
    assert [ast.unparse(s) for s in block.body] == [
        "from app.services import rc3_source_binding",
        "await rc3_source_binding.bind_run(job, text=text, split=split_mode, id_converter_doc=id_converter_doc)"]
    (handler_,) = block.handlers
    assert ast.unparse(handler_.type) == "Exception" and len(handler_.body) == 1  # one log line, and the run goes on
    assert ast.unparse(handler_.body[0]).startswith("logger.warning(")
    inside = {id(n) for n in ast.walk(guards[0])}
    around = {id(n) for n in ast.walk(tree) if guards[0] in ast.walk(n)}  # the guard and what holds it
    mentions = [n for n in ast.walk(tree) if isinstance(n, ast.expr | ast.stmt | ast.alias) and id(n) not in around
                and "rc3_source_binding" in ast.unparse(n)]
    assert mentions and all(id(n) in inside for n in mentions)


def test_the_worker_alone_never_loads_the_writer():
    import subprocess

    code = ("import sys, app.workers.handlers.rc3_script_generation as w; "
            "print('app.services.rc3_source_binding' in sys.modules)")
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "False"


if __name__ == "__main__":  # Writes the golden: run once, from the worker as it was before U3.
    async def _write() -> None:
        patch = pytest.MonkeyPatch()
        try:
            recorded = await record_all(patch)
        finally:
            patch.undo()
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(recorded, sort_keys=True, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {GOLDEN} ({GOLDEN.stat().st_size} bytes)", file=sys.stderr)
    asyncio.run(_write())
