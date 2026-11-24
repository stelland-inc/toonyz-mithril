"""Owner decision of 2026-11-25: Step 4's short reading and editor pass are on by default in development and off in
production. The settings, every layer above and below them, the compose files that say which environment it is, and the
way from a new direction to the worker's two calls. Deterministic: fake providers, no network, no paid call."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError

from app.config import DIRECTION_READING_PREREQUISITES, Settings, get_settings
from app.core import app_environment, rc3_direction_editor as editor, rc3_env_config, rc3_profiles
from app.core.app_environment import DEVELOPMENT_STANDALONE_SWITCHES, DEVELOPMENT_SWITCHES
from app.models.job import Rc3DirectionJobSubmitRequest
from app.prompts.rc3_direction_editor import EDITOR_VERSION
from app.prompts.rc3_direction_reading import READING_VERSION
from app.prompts.rc3_templates import direction_editor_template, direction_template
from app.services import firestore as fs
from app.workers import tasks
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from sandbox import guard
from tests.test_rc3_direction_editor import _edited, _review
from tests.test_rc3_direction_handler import FakeProvider, _process, direction_reply, env  # noqa: F401 - env is the fixture
from tests.test_rc3_direction_reading import _fixture_extended, _take
from tests.test_rc3_direction_route import APPROVAL, AUTO, REQUEST, USER, _approved_run, _auto_service, _service, route

BACKEND = Path(__file__).resolve().parents[1]
READING, EDITOR = DEVELOPMENT_SWITCHES
PROFILES = sorted(rc3_profiles.PROFILES)
SWITCH_ENV = [name.upper() for name in (*DEVELOPMENT_SWITCHES, *DIRECTION_READING_PREREQUISITES)]


@pytest.fixture(autouse=True)
def _only_what_the_test_sets(monkeypatch):
    """No switch, environment, profile or project from the shell that runs the tests."""
    for name in (*SWITCH_ENV, "APP_ENVIRONMENT", "RC3_QUALITY_PROFILE", "FIREBASE_PROJECT_ID", "SENTRY_ENVIRONMENT"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def booked(monkeypatch):
    """The calls' cost bookings, kept here: no Firestore is reached for."""
    kept = []

    async def book(job, provider, cost):
        kept.append(provider)

    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book)
    return kept


def _settings(**kw):
    return Settings(_env_file=None, **kw)


def _on(settings):
    return [getattr(settings, name) for name in DEVELOPMENT_SWITCHES]


# --------------------------------------------------------------------------- development on, everything else off


def test_the_two_step_4_switches_are_the_development_switches():
    assert DEVELOPMENT_SWITCHES == ("rc3_direction_reading_enabled", "rc3_direction_editor_enabled")
    assert all(Settings.model_fields[name].default is False for name in DEVELOPMENT_SWITCHES)
    assert Settings.model_fields["app_environment"].default == ""


@pytest.mark.parametrize("profile", PROFILES)
def test_development_turns_both_on_under_every_profile(profile):
    s = _settings(app_environment="development", rc3_quality_profile=profile)
    assert _on(s) == [True, True]
    assert all(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert [rc3_env_config.source_of(s, name) for name in DEVELOPMENT_SWITCHES] == ["development", "development"]
    # A prerequisite the profile already turns on is still the profile's.
    expected = "development" if profile == "legacy" else "profile"
    assert {rc3_env_config.source_of(s, name) for name in DIRECTION_READING_PREREQUISITES} == {expected}


@pytest.mark.parametrize("environment", ["", "production"])
@pytest.mark.parametrize("profile", PROFILES)
def test_production_and_an_unnamed_environment_turn_neither_on_under_any_profile(environment, profile):
    s = _settings(app_environment=environment, rc3_quality_profile=profile)
    assert _on(s) == [False, False]
    assert [rc3_env_config.source_of(s, name) for name in DEVELOPMENT_SWITCHES] == ["default", "default"]
    for name in DIRECTION_READING_PREREQUISITES:  # nor a prerequisite the profile does not turn on
        assert getattr(s, name) is rc3_profiles.PROFILES[profile].get(name, False)


@pytest.mark.parametrize("value", ["development", " Development ", "DEVELOPMENT"])
def test_the_environment_variable_is_enough(monkeypatch, value):
    monkeypatch.setenv("APP_ENVIRONMENT", value)
    assert _on(_settings()) == [True, True]


@pytest.mark.parametrize("value", ["dev", "prod", "sandbox", "true"])
def test_an_unknown_environment_is_refused_not_guessed(value):
    with pytest.raises(ValidationError, match="app_environment"):
        _settings(app_environment=value)


def test_the_sentry_default_never_means_development():
    # It is "development" on every deployment that leaves it unset, production included.
    assert Settings.model_fields["sentry_environment"].default == "development"
    assert _on(_settings(sentry_environment="development")) == [False, False]


@pytest.mark.parametrize(
    "production",
    [{"firebase_project_id": "toonyz-mithril"}, {"firebase_project_id": " toonyz-mithril "},
     {"sentry_environment": "production"}, {"sentry_environment": "Production"}],
)
def test_production_wins_over_a_development_label_and_says_so(caplog, production):
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        s = _settings(app_environment="development", **production)
    assert _on(s) == [False, False] and not app_environment.is_development(s)
    assert not any(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert "this is production" in caplog.text


def test_the_production_project_is_the_one_the_sandbox_guard_refuses():
    assert app_environment.PROD_FIREBASE_PROJECT_ID == guard.PROD_FIREBASE_PROJECT_ID
    assert _on(_settings(app_environment="development", firebase_project_id="toonyz-mithril-sandbox")) == [True, True]


# --------------------------------------------------------------------------- precedence: nothing turns them off in silence


def test_no_profile_names_a_development_switch():
    assert not set(DEVELOPMENT_SWITCHES) & {key for profile in rc3_profiles.PROFILES.values() for key in profile}


@pytest.mark.parametrize("profile", PROFILES)
def test_a_profile_that_said_off_would_not_turn_one_off(monkeypatch, profile):
    off = {**rc3_profiles.PROFILES[profile], **dict.fromkeys((*DEVELOPMENT_SWITCHES, *DIRECTION_READING_PREREQUISITES), False)}
    monkeypatch.setitem(rc3_profiles.PROFILES, profile, off)
    s = _settings(app_environment="development", rc3_quality_profile=profile)
    assert _on(s) == [True, True] and all(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert {rc3_env_config.source_of(s, name) for name in (*DEVELOPMENT_SWITCHES, *DIRECTION_READING_PREREQUISITES)} == {"development"}


@pytest.mark.parametrize("off", DEVELOPMENT_SWITCHES)
def test_an_explicit_off_is_obeyed_warned_about_and_recorded(monkeypatch, caplog, off):
    monkeypatch.setenv("APP_ENVIRONMENT", "development")
    monkeypatch.setenv(off.upper(), "false")
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        s = _settings()
    other = next(name for name in DEVELOPMENT_SWITCHES if name != off)
    assert getattr(s, off) is False and getattr(s, other) is True
    assert rc3_env_config.source_of(s, off) == "env" and rc3_env_config.source_of(s, other) == "development"
    assert off.upper() in caplog.text and other.upper() not in caplog.text


def test_nothing_is_warned_about_when_nothing_is_turned_off(caplog):
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        _settings(app_environment="development")
        _settings(app_environment="production")
        _settings()
    assert caplog.text == ""


def test_with_both_off_the_prerequisites_are_left_alone():
    s = _settings(app_environment="development", **dict.fromkeys(DEVELOPMENT_SWITCHES, False))
    assert not any(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert {rc3_env_config.source_of(s, name) for name in DIRECTION_READING_PREREQUISITES} == {"default"}


@pytest.mark.parametrize("prerequisite", DIRECTION_READING_PREREQUISITES)
@pytest.mark.parametrize("profile", ["legacy", "rc3.v4"])
def test_a_prerequisite_turned_off_stops_startup_instead_of_dropping_the_feature(prerequisite, profile):
    with pytest.raises(ValidationError, match=f"needs {prerequisite} on .*RC3_DIRECTION_READING_ENABLED=false"):
        _settings(app_environment="development", rc3_quality_profile=profile, **{prerequisite: False})
    assert _on(_settings(rc3_quality_profile=profile, **{prerequisite: False})) == [False, False]  # as before elsewhere


def test_the_settings_outside_development_are_what_they_were(monkeypatch):
    # Every other setting: the development defaults touch these switches and nothing else.
    plain = _settings(rc3_quality_profile="legacy").model_dump()
    development = _settings(rc3_quality_profile="legacy", app_environment="development").model_dump()
    changed = {key for key in plain if plain[key] != development[key]}
    touched = {"app_environment", *DEVELOPMENT_SWITCHES, *DEVELOPMENT_STANDALONE_SWITCHES}
    assert changed == {*touched, *DIRECTION_READING_PREREQUISITES}
    v4, v4_development = _settings(rc3_quality_profile="rc3.v4"), _settings(rc3_quality_profile="rc3.v4", app_environment="development")
    assert {k for k, v in v4.model_dump().items() if v != v4_development.model_dump()[k]} == touched


# --------------------------------------------------------------------------- the files that say which environment it is


def _environment(path, service):
    entries = (yaml.safe_load((BACKEND / path).read_text(encoding="utf-8"))["services"].get(service) or {}).get("environment")
    if isinstance(entries, dict):
        return {str(k): str(v) for k, v in entries.items()}
    return dict(entry.split("=", 1) for entry in entries or [])


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize(
    "path, expected",
    [
        ("docker-compose.override.yml", "development"),
        ("sandbox/docker-compose.yml", "development"),
        ("docker-compose.prod.yml", "production"),
        ("docker-compose.yml", None),
    ],
)
def test_each_compose_file_names_its_environment_for_the_api_and_the_worker(path, service, expected):
    # `environment:` beats `env_file:`, so a copied .env cannot change what a compose file says.
    environment = _environment(path, service)
    assert environment.get("APP_ENVIRONMENT") == expected
    assert not set(SWITCH_ENV) & set(environment)  # the switches themselves are in no compose file


def test_only_the_two_development_stacks_say_development():
    saying = []
    for path in sorted([*BACKEND.glob("docker-compose*.yml"), *BACKEND.glob("sandbox/*.yml"), *BACKEND.glob("Dockerfile*"),
                        *BACKEND.glob("sandbox/Dockerfile*"), BACKEND / ".env.example", BACKEND / "sandbox/.env.example"]):
        if re.search(r"^[^#\n]*APP_ENVIRONMENT[=:]\s*[\"']?development", path.read_text(encoding="utf-8"), re.MULTILINE):
            saying.append(str(path.relative_to(BACKEND)))
    assert saying == ["docker-compose.override.yml", "sandbox/docker-compose.yml"]


def test_the_example_env_files_turn_neither_switch_on_or_off():
    for path in (".env.example", "sandbox/.env.example"):
        lines = (BACKEND / path).read_text(encoding="utf-8").splitlines()
        active = {line.split("=", 1)[0].strip() for line in lines if "=" in line and not line.lstrip().startswith("#")}
        names = (*DEVELOPMENT_SWITCHES, *DEVELOPMENT_STANDALONE_SWITCHES)
        assert not active & {"APP_ENVIRONMENT", *(name.upper() for name in names)}, path


# --------------------------------------------------------------------------- every new direction, with nothing per run


def _environment_settings(monkeypatch, environment, profile="rc3.v4", **kw):
    """What the API process creates directions with."""
    settings = _settings(app_environment=environment, rc3_quality_profile=profile, **kw)
    monkeypatch.setattr(fs, "get_settings", lambda: settings)
    return settings


def test_a_request_carries_nothing_that_could_turn_one_off():
    assert set(Rc3DirectionJobSubmitRequest.model_fields) == {"project_id", "run_id", "auto"}


def test_directions_are_created_in_one_place():
    calls = [
        (path.relative_to(BACKEND).as_posix(), number)
        for path in (BACKEND / "app").rglob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if re.search(r"\.create_direction\(", line)
    ]
    assert [path for path, _ in calls] == ["app/services/firestore.py"]


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("automatic", [False, True], ids=["started by hand", "started after the approval"])
async def test_every_new_direction_in_development_is_marked_for_both(monkeypatch, profile, automatic):
    _environment_settings(monkeypatch, "development", profile)
    service, runs, _ = (_auto_service if automatic else _service)(monkeypatch, _approved_run(approval=APPROVAL))
    await service.create_rc3_direction_job(AUTO if automatic else REQUEST, "u1")
    data = runs.created[0][3]
    assert data["directionReading"] == READING_VERSION == 3 and data["directionEditor"] == EDITOR_VERSION == 1
    # The direction's own record says what was on and that development turned it on.
    stamped = fs._with_profile(data)  # what Firestore is given
    assert (stamped["directionReading"], stamped["directionEditor"]) == (READING_VERSION, EDITOR_VERSION)
    assert [stamped["envConfig"]["switches"][name] for name in DEVELOPMENT_SWITCHES] == [True, True]
    assert [stamped["envConfig"]["sources"][name] for name in DEVELOPMENT_SWITCHES] == ["development", "development"]


@pytest.mark.asyncio
@pytest.mark.parametrize("environment", ["", "production"])
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("automatic", [False, True], ids=["started by hand", "started after the approval"])
async def test_no_new_direction_outside_development_is_marked(monkeypatch, environment, profile, automatic):
    _environment_settings(monkeypatch, environment, profile)
    service, runs, _ = (_auto_service if automatic else _service)(monkeypatch, _approved_run(approval=APPROVAL))
    await service.create_rc3_direction_job(AUTO if automatic else REQUEST, "u1")
    assert not {"directionReading", "directionEditor"} & set(runs.created[0][3])


# --------------------------------------------------------------------------- from a new direction to the worker's calls


async def _new_direction(monkeypatch, env, environment):  # noqa: F811
    """A direction made by the API in ``environment``, given to the worker exactly as the API wrote it."""
    with monkeypatch.context() as patch:
        _environment_settings(patch, environment)
        service, runs, _ = _service(patch, env.runs.run)
        await service.create_rc3_direction_job(REQUEST, "u1")
    env.runs.doc = {**env.runs.doc, **runs.created[0][3], "assets": env.runs.doc["assets"]}
    assert env.runs.doc["status"] == "running"
    return env.runs.doc


def _cut_off_edit():
    """One more measured fact than the draft: a sentence that stops in the middle."""
    reply = _edited(takes=True)
    reply["payload"]["shots"][0]["audio_intent"] = "꿈속 어린 은호의 "
    return reply


def _uncovered_edit():
    reply = _edited(takes=True)
    reply["payload"]["shots"][0]["primary_beat_ids"] = ["B1", "B2"]
    reply["payload"]["shots"][0]["acting"] = []
    return reply


@pytest.mark.asyncio
async def test_in_development_the_worker_reads_then_edits(monkeypatch, env, booked):  # noqa: F811
    await _new_direction(monkeypatch, env, "development")
    # The worker follows the direction, not its own switches: they are off in this process.
    assert not handler.settings.rc3_direction_reading_enabled and not handler.settings.rc3_direction_editor_enabled
    result = await _process(env, [_fixture_extended(), _edited(takes=True)])

    assert result["status"] == "completed" and env.queue.failures == []
    first, second = env.provider.calls  # two calls, in this order, and no third
    assert first["system_instruction"] == direction_template(True, True, True).render()
    assert second["system_instruction"] == direction_editor_template(True).render()
    assert (first["meta"], second["meta"]) == (
        {"stage": "rc3_direction", "prompt_version": "v3"},
        {"stage": "rc3_direction_editor", "prompt_version": "v1"},
    )
    assert list(first["schema"]["properties"])[0] == "reading" and list(second["schema"]["properties"])[0] == "review"
    sent = json.loads(second["prompt"])
    assert sent["draft_direction"]["shots"][0]["composition"] == direction_reply()["payload"]["shots"][0]["composition"]
    assert sent["reading"] == _fixture_extended()["reading"]  # the edit knows what the draft was for
    doc = env.runs.doc
    assert [call["stage"] for call in doc["calls"]] == ["rc3_direction", "rc3_direction_editor"]
    assert booked == ["gemini_text", "gemini_text"]  # both calls are booked
    assert doc["status"] == "ready" and doc["editorPass"]["outcome"] == "edited"
    assert doc["direction"]["shots"][0]["composition"].startswith("편집된 구도")
    assert doc["reading"]["viewer_question"] == "누가 구하는가?" and doc["reading"]["shots"][0]["take"]["path"] == "push_in"


@pytest.mark.asyncio
async def test_from_the_submit_route_to_the_worker_task_with_nothing_configured_per_run(monkeypatch, env, booked):  # noqa: F811
    # The API's route and job creation, then the task the queue runs. Only the stores and the model are fakes.
    with monkeypatch.context() as patch:
        _environment_settings(patch, "development")
        service, runs, _ = _service(patch, env.runs.run)
        queued = []
        patch.setattr(route, "get_job_queue_service", lambda: service)
        patch.setattr(route, "process_rc3_direction_job", SimpleNamespace(kiq=lambda job_id: _queue(queued, job_id)))
        response = await route.submit_rc3_direction_job(REQUEST, USER)
    ((_, _, direction_id, data),) = runs.created
    assert queued == [response.job_id] == [direction_id]
    env.runs.doc = {**env.runs.doc, **data, "assets": env.runs.doc["assets"]}
    env.job.id = direction_id
    env.provider = FakeProvider([_fixture_extended(), _edited(takes=True)])
    result = await tasks.process_rc3_direction_job(direction_id)

    assert result["status"] == "completed"
    assert [call["meta"]["stage"] for call in env.provider.calls] == ["rc3_direction", "rc3_direction_editor"]
    assert env.runs.doc["editorPass"]["outcome"] == "edited" and env.runs.doc["reading"]["viewer_question"]


async def _queue(queued, job_id):
    queued.append(job_id)


@pytest.mark.asyncio
async def test_in_development_the_editor_gets_the_facts_code_measured(monkeypatch, env, booked):  # noqa: F811
    env.runs.run = copy.deepcopy(env.runs.run)
    # A line no clip can hold, and a reaction the draft's camera does not see.
    env.runs.run["script"]["scenes"][0]["beats"][1]["text"] = "가" * 70
    await _new_direction(monkeypatch, env, "development")
    draft = _fixture_extended(faces=["P2"])
    await _process(env, [draft, _edited(takes=True)])

    sent = json.loads(env.provider.calls[1]["prompt"])["code_found"]
    named = copy.deepcopy(direction_reply()["payload"])
    named["shots"][0]["shot_id"] = "S01_SH01"
    measured = editor.code_facts(named, env.runs.run["script"], env.runs.run.get("brief"), draft["reading"],
                                 [{"shot_id": "S01_SH01", "take": _take(["P2"])}])
    assert sent == measured == env.runs.doc["editorPass"]["facts"]  # measured on the draft, sent whole, recorded whole
    assert {fact["code"] for fact in sent} == {"LINES_TOO_LONG", "REACTION_UNSEEN", "KEY_CROWDED"}
    assert all(fact["detail"] and fact["shot_id"] == "S01_SH01" for fact in sent)
    # The edit sees P1, so one fact is gone; the facts left are recorded too.
    assert {fact["code"] for fact in env.runs.doc["editorPass"]["factsAfter"]} == {"LINES_TOO_LONG", "KEY_CROWDED"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "second, outcome, reason",
    [
        (RuntimeError("provider down"), "failed", "call_failed"),
        ({"review": [], "status": "ready", "payload": {"shots": [{"nonsense": 1}]}, "issues": []}, "failed", "call_failed"),
        ("not an object", "failed", "call_failed"),
        (TimeoutError("the provider gave up"), "failed", "call_failed"),
        ("hang", "failed", "timed_out"),
        (_edited(status="blocked", review=[]), "kept_draft", "blocked"),
        (_uncovered_edit(), "kept_draft", "new_check_errors"),
        (_cut_off_edit(), "kept_draft", "more_facts"),
        (_edited(takes=False), "kept_draft", "takes_lost"),
    ],
    ids=["call fails", "invalid reply", "not an object", "provider timeout", "hangs", "blocked", "breaks a check",
         "more facts", "drops its takes"],
)
async def test_in_development_the_draft_survives_the_editor(
    monkeypatch, env, booked, second, outcome, reason,  # noqa: F811
):
    await _new_direction(monkeypatch, env, "development")
    alone = await _draft_alone(monkeypatch, env)
    if second == "hang":
        monkeypatch.setattr(editor, "TIMEOUT_SEC", 0.05)
        real = handler.call_stage

        async def stuck(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction_editor":
                await asyncio.sleep(30)
            return await real(recorder, **kwargs)

        monkeypatch.setattr(handler, "call_stage", stuck)
    result = await _process(env, [_fixture_extended(), second])

    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready" and not doc.get("error")
    assert env.queue.failures == []
    assert (doc["editorPass"]["outcome"], doc["editorPass"]["reason"]) == (outcome, reason)
    assert doc["editorPass"]["review"] == []  # nothing the editor said is shown as applied
    # Everything the page and the later steps read is what the draft alone gives.
    for field in ("direction", "modelDirection", "directionDigest", "checkErrors", "issues", "reading", "directionAdvice", "status"):
        assert doc.get(field) == alone.get(field), field


async def _draft_alone(monkeypatch, env):  # noqa: F811
    """The same direction without the editor: what the draft stores on its own."""
    doc = copy.deepcopy(env.runs.doc)
    env.runs.doc = {k: v for k, v in copy.deepcopy(doc).items() if k != "directionEditor"}
    await _process(env, [_fixture_extended()])
    alone, env.runs.doc = env.runs.doc, doc
    env.queue.failures, env.queue.statuses, env.job.status = [], [], type(env.job.status).PENDING
    return alone


@pytest.mark.asyncio
async def test_an_edit_that_keeps_its_takes_is_still_kept(monkeypatch, env, booked):  # noqa: F811
    await _new_direction(monkeypatch, env, "development")
    await _process(env, [_fixture_extended(), _edited(takes=True)])
    assert env.runs.doc["editorPass"]["outcome"] == "edited"
    assert env.runs.doc["editorPass"]["review"] == [_review("S01_SH01")]


def test_dropping_takes_is_not_an_improvement():
    shots = {"shots": [{"shot_id": "A"}, {"shot_id": "B"}]}
    assert editor.shots_without_take(shots, [{"shot_id": "A", "take": _take()}]) == 1
    assert editor.shots_without_take(shots, [{"shot_id": "A"}]) == 2
    assert editor.shots_without_take(shots, []) == 2 and editor.shots_without_take(None, None) == 0
    args = {"draft_errors": [], "edited_errors": [], "draft_facts": [1], "edited_facts": []}
    assert editor.choose(shots, **args, draft_unmeasured=0, edited_unmeasured=1) == (editor.KEPT_DRAFT, "takes_lost")
    assert editor.choose(shots, **args, draft_unmeasured=1, edited_unmeasured=1) == (editor.EDITED, None)
    assert editor.choose(shots, **args) == (editor.EDITED, None)  # a direction without the reading has no takes


@pytest.mark.asyncio
@pytest.mark.parametrize("environment", ["", "production"])
async def test_outside_development_the_worker_makes_one_call_and_stores_no_step_4_field(monkeypatch, env, booked, environment):  # noqa: F811
    before = copy.deepcopy(env.runs.doc)
    await _new_direction(monkeypatch, env, environment)
    await _process(env, [direction_reply()])
    (call,) = env.provider.calls
    assert call["meta"]["stage"] == "rc3_direction"
    assert "연출 해석" not in call["system_instruction"] and "초안을 고쳐" not in call["system_instruction"]
    doc = env.runs.doc
    assert not {"reading", "directionAdvice", "editorPass", "directionReading", "directionEditor"} & set(doc)
    assert [c["stage"] for c in doc["calls"]] == ["rc3_direction"] and booked == ["gemini_text"]
    assert doc["direction"]["shots"][0]["shot_id"] == "SH1"  # not even a shot is renamed
    assert before["assets"] == doc["assets"]


def test_the_test_process_itself_is_not_development():
    # The suite runs with no APP_ENVIRONMENT, so every other test still covers the switches off.
    assert get_settings().app_environment == "" and _on(get_settings()) == [False, False]
