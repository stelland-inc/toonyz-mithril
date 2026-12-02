"""Owner decision of 2026-11-25: Step 4's short reading and AI editor pass are on in the Sandbox and off in Staging and
Production. How a process is known to be the Sandbox (the guard, never a name), every layer above and below the settings,
the compose files, and the way from a new direction to the worker's two calls. Deterministic: fake providers, no network,
no paid call."""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError

from app.config import DIRECTION_READING_PREREQUISITES, Settings, get_settings
from app.core import app_environment, rc3_direction_editor as editor, rc3_env_config, rc3_profiles, step4_report
from app.core.app_environment import SANDBOX_SWITCHES
from app.models.job import Rc3DirectionJobSubmitRequest
from app.prompts.rc3_direction_editor import EDITOR_VERSION
from app.prompts.rc3_direction_reading import READING_VERSION
from app.prompts.rc3_templates import direction_editor_template, direction_template
from app.services import firestore as fs
from app.workers import tasks
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from sandbox import guard, step4
from tests.test_rc3_direction_editor import _edited, _review
from tests.test_rc3_direction_handler import FakeProvider, _process, direction_reply, env  # noqa: F401 - env is the fixture
from tests.test_rc3_direction_reading import _fixture_extended, _take
from tests.test_rc3_direction_route import APPROVAL, AUTO, REQUEST, USER, _approved_run, _auto_service, _service, route

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

BACKEND = Path(__file__).resolve().parents[1]
READING, EDITOR = SANDBOX_SWITCHES
PROFILES = sorted(rc3_profiles.PROFILES)
SWITCH_ENV = [name.upper() for name in (*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES)]
SANDBOX_PROJECT = "toonyz-mithril-sandbox"
# What the guard reads on the Sandbox, nothing real.
SANDBOX_ENV = {
    "FIREBASE_PROJECT_ID": SANDBOX_PROJECT,
    "FIREBASE_SERVICE_ACCOUNT_JSON": base64.b64encode(json.dumps({"project_id": SANDBOX_PROJECT}).encode()).decode(),
    "VIDEOS_BUCKET": "toonyz-mithril-sandbox-media",
    "PICTURES_BUCKET": "toonyz-mithril-sandbox-media",
    "CLOUDFRONT_DOMAIN": "sandbox.example.net",
    "INTERNAL_SERVICE_SECRET": "a" * 64,
    "SENTRY_DSN": "",
    "SENTRY_ENVIRONMENT": "sandbox",
    "APP_ENVIRONMENT": "development",  # what its compose file says
}
# Every other environment, as a deployment would set it. Staging has no file in the repository: both ways it could look.
ELSEWHERE = {
    "staging": {"FIREBASE_PROJECT_ID": "toonyz-mithril-staging", "SENTRY_ENVIRONMENT": "staging"},
    "staging that names nothing": {},
    "staging started with the local compose file": {"APP_ENVIRONMENT": "development", "FIREBASE_PROJECT_ID": "toonyz-mithril-staging"},
    "production": {"APP_ENVIRONMENT": "production", "FIREBASE_PROJECT_ID": "toonyz-mithril", "SENTRY_ENVIRONMENT": "production"},
    "production without its compose file": {"FIREBASE_PROJECT_ID": "toonyz-mithril"},
    "local development": {"APP_ENVIRONMENT": "development"},
    "local development on the Sandbox's project": {"APP_ENVIRONMENT": "development", "FIREBASE_PROJECT_ID": SANDBOX_PROJECT},
}
elsewhere = pytest.mark.parametrize("environment", list(ELSEWHERE))


@pytest.fixture(autouse=True)
def _only_what_the_test_sets(monkeypatch):
    """No switch, environment, profile or project from the shell that runs the tests, and no guard that passed."""
    for name in (*SWITCH_ENV, *SANDBOX_ENV, "RC3_QUALITY_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(app_environment, "_confirmed_project", "")
    monkeypatch.setattr(guard, "iam_problem", lambda *a: None)  # the real one makes an STS call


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


def _in(monkeypatch, environment):
    """Put this process in ``environment``: its variables, and the guard itself where its entry points run it."""
    for name, value in (SANDBOX_ENV if environment == "sandbox" else ELSEWHERE[environment]).items():
        monkeypatch.setenv(name, value)
    if environment == "sandbox":
        guard.enforce()


@pytest.fixture
def sandbox(monkeypatch):
    _in(monkeypatch, "sandbox")


def _on(settings):
    return [getattr(settings, name) for name in SANDBOX_SWITCHES]


# --------------------------------------------------------------------------- the Sandbox on, everything else off


def test_the_two_step_4_switches_are_the_sandbox_switches_and_off_by_default():
    assert SANDBOX_SWITCHES == ("rc3_direction_reading_enabled", "rc3_direction_editor_enabled")
    assert all(Settings.model_fields[name].default is False for name in SANDBOX_SWITCHES)
    assert Settings.model_fields["app_environment"].default == ""


@pytest.mark.parametrize("profile", PROFILES)
def test_the_sandbox_turns_both_on_under_every_profile(sandbox, profile):
    s = _settings(rc3_quality_profile=profile)
    assert app_environment.is_sandbox(s) and _on(s) == [True, True]
    assert all(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert [rc3_env_config.source_of(s, name) for name in SANDBOX_SWITCHES] == ["sandbox", "sandbox"]
    # A prerequisite the profile already turns on is still the profile's.
    expected = "sandbox" if profile == "legacy" else "profile"
    assert {rc3_env_config.source_of(s, name) for name in DIRECTION_READING_PREREQUISITES} == {expected}


@elsewhere
@pytest.mark.parametrize("profile", PROFILES)
def test_no_other_environment_turns_anything_on_under_any_profile(monkeypatch, environment, profile):
    _in(monkeypatch, environment)
    s = _settings(rc3_quality_profile=profile)
    assert not app_environment.is_sandbox(s) and _on(s) == [False, False]
    assert [rc3_env_config.source_of(s, name) for name in SANDBOX_SWITCHES] == ["default", "default"]
    for name in DIRECTION_READING_PREREQUISITES:  # nor a prerequisite the profile does not turn on
        assert getattr(s, name) is rc3_profiles.PROFILES[profile].get(name, False)


@elsewhere
@pytest.mark.parametrize("profile", PROFILES)
def test_no_other_environment_has_one_setting_changed(monkeypatch, environment, profile):
    # What these settings were without this module's defaults at all, every field of them.
    _in(monkeypatch, environment)
    now = _settings(rc3_quality_profile=profile).model_dump()
    monkeypatch.setattr(app_environment, "apply_sandbox_defaults", lambda *a: None)
    assert now == _settings(rc3_quality_profile=profile).model_dump()


def test_the_sandbox_changes_these_switches_and_nothing_else(sandbox, monkeypatch):
    legacy, v4 = (_settings(rc3_quality_profile=profile).model_dump() for profile in ("legacy", "rc3.v4"))
    monkeypatch.setattr(app_environment, "apply_sandbox_defaults", lambda *a: None)
    for profile, dumped, touched in (("legacy", legacy, {*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES}),
                                     ("rc3.v4", v4, set(SANDBOX_SWITCHES))):
        plain = _settings(rc3_quality_profile=profile).model_dump()
        assert {key for key in plain if plain[key] != dumped[key]} == touched


# --------------------------------------------------------------------------- how the Sandbox is known


@pytest.mark.parametrize("value", ["development", " Development ", "DEVELOPMENT"])
def test_the_label_turns_nothing_on(monkeypatch, value):
    monkeypatch.setenv("APP_ENVIRONMENT", value)
    assert _on(_settings()) == _on(_settings(firebase_project_id=SANDBOX_PROJECT)) == [False, False]


@pytest.mark.parametrize("value", ["dev", "prod", "sandbox", "true"])
def test_an_unknown_label_is_refused_not_guessed(value):
    with pytest.raises(ValidationError, match="app_environment"):
        _settings(app_environment=value)


@pytest.mark.parametrize("label", ["", "development"])
def test_the_sandbox_does_not_need_its_label(monkeypatch, label):
    _in(monkeypatch, "sandbox")
    monkeypatch.setenv("APP_ENVIRONMENT", label)
    assert _on(_settings()) == [True, True]


def test_the_sentry_default_means_nothing():
    # It is "development" on every deployment that leaves it unset, production included.
    assert Settings.model_fields["sentry_environment"].default == "development"
    assert _on(_settings(sentry_environment="development")) == [False, False]


@pytest.mark.parametrize("sentry", ["", "sandbox", "development"])
def test_the_sandbox_is_known_under_each_sentry_tag_it_may_carry(monkeypatch, sentry):
    _in(monkeypatch, "sandbox")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", sentry)
    assert _on(_settings()) == [True, True]


@pytest.mark.parametrize(
    "said, reason",
    [
        ({"APP_ENVIRONMENT": "production"}, "APP_ENVIRONMENT is production"),
        ({"SENTRY_ENVIRONMENT": "production"}, "SENTRY_ENVIRONMENT is production"),
        ({"SENTRY_ENVIRONMENT": " Staging "}, "SENTRY_ENVIRONMENT is staging"),
        ({"FIREBASE_PROJECT_ID": "toonyz-mithril"}, "FIREBASE_PROJECT_ID is production's"),
        ({"FIREBASE_PROJECT_ID": "toonyz-mithril-staging"}, "not the Sandbox's Firebase project"),
        ({"FIREBASE_PROJECT_ID": ""}, "not the Sandbox's Firebase project"),
    ],
)
def test_after_the_guard_anything_that_says_another_environment_wins_and_is_logged(monkeypatch, caplog, said, reason):
    _in(monkeypatch, "sandbox")
    for name, value in said.items():
        monkeypatch.setenv(name, value)
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        s = _settings()
    assert _on(s) == [False, False] and not any(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert reason in caplog.text


@pytest.mark.parametrize("project", ["toonyz-mithril-staging", "toonyz-mithril-sandbox-2", "toonyz-mithril-sandbo"])
def test_a_guard_that_passed_on_another_project_is_not_the_sandbox(monkeypatch, project):
    # The guard refuses production's project; a staging stack that copied the guard passes it on its own project.
    for name, value in SANDBOX_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FIREBASE_PROJECT_ID", project)
    monkeypatch.setenv("FIREBASE_SERVICE_ACCOUNT_JSON", json.dumps({"project_id": project}))
    guard.enforce()
    assert _on(_settings()) == [False, False]
    assert _on(_settings(firebase_project_id=SANDBOX_PROJECT)) == [False, False]  # the project it confirmed, no other


@pytest.mark.parametrize(
    "broken",
    [{"FIREBASE_SERVICE_ACCOUNT_JSON": "not-json"}, {"VIDEOS_BUCKET": "toonyzvideosbucket"}, {"PICTURES_BUCKET": "toonyzbucket"},
     {"CLOUDFRONT_DOMAIN": guard.PROD_CLOUDFRONT_DOMAIN}, {"INTERNAL_SERVICE_SECRET": "short"}, {"FIREBASE_PROJECT_ID": "toonyz-mithril"}],
)
def test_a_guard_that_refused_confirms_nothing(monkeypatch, broken):
    for name, value in {**SANDBOX_ENV, **broken}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit):
        guard.enforce()
    assert app_environment._confirmed_project == ""


def test_the_aws_user_is_part_of_it(monkeypatch):
    for name, value in SANDBOX_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(guard, "iam_problem", lambda *a: "AWS credentials resolve to staging's user")
    with pytest.raises(SystemExit, match="staging's user"):
        guard.enforce()
    assert _on(_settings()) == [False, False]


def test_checking_another_environment_confirms_nothing_about_this_one():
    guard.enforce(SANDBOX_ENV)
    assert app_environment._confirmed_project == ""


def test_nothing_but_the_guard_confirms():
    said = [
        path.relative_to(BACKEND).as_posix()
        for root in ("app", "sandbox", "scripts")
        for path in sorted((BACKEND / root).rglob("*.py"))
        if re.search(r"confirm_sandbox\(|_confirmed_project", path.read_text(encoding="utf-8"))
    ]
    assert said == ["app/core/app_environment.py", "sandbox/guard.py"]


def test_the_projects_are_the_ones_the_guard_and_the_stack_name():
    assert app_environment.PROD_FIREBASE_PROJECT_ID == guard.PROD_FIREBASE_PROJECT_ID
    assert f"FIREBASE_PROJECT_ID={app_environment.SANDBOX_FIREBASE_PROJECT_ID}\n" in (BACKEND / "sandbox/.env.example").read_text()


def test_the_guard_confirms_before_the_settings_are_read():
    # In a process of its own: importing what confirms loads no settings, so none can be kept from before.
    code = "import sys, app.core.app_environment; sys.exit('app.config' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=BACKEND, check=False).returncode == 0


def _entry_point(module, said):
    """A process started as ``module`` starts it, with the guard's AWS call stubbed and no network reached for."""
    code = (
        "import sandbox.guard\n"
        "sandbox.guard.iam_problem = lambda *a: None\n"
        f"import {module}\n"
        "from app.config import get_settings\n"
        "from app.core.step4_report import summary\n"
        "import json\n"
        "print('RESULT ' + json.dumps(summary(get_settings())))\n"
    )
    environment = {k: v for k, v in os.environ.items() if not k.startswith("RC3_")}
    run = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env={**environment, **said}, capture_output=True, text=True,
                         timeout=180, check=False)
    found = [line for line in run.stdout.splitlines() if line.startswith("RESULT ")]
    return run, json.loads(found[0].removeprefix("RESULT ")) if found else None


@pytest.mark.parametrize("module", ["sandbox.main", "sandbox.broker"])
def test_the_api_and_the_worker_of_the_sandbox_resolve_to_on(module):
    run, found = _entry_point(module, SANDBOX_ENV)
    assert found, run.stderr[-2000:]
    assert found["sandbox"] and all(switch["on"] for switch in found["switches"].values())
    assert {found["switches"][name]["from"] for name in SANDBOX_SWITCHES} == {"sandbox"}


@pytest.mark.parametrize("module", ["app.main", "app.workers.broker"])
@pytest.mark.parametrize("environment", ["staging", "production", "local development on the Sandbox's project"])
def test_the_api_and_the_worker_of_every_other_environment_resolve_to_off(module, environment):
    run, found = _entry_point(module, ELSEWHERE[environment])
    assert found, run.stderr[-2000:]
    assert not found["sandbox"] and not any(switch["on"] for switch in found["switches"].values())


def test_the_sandbox_entry_point_does_not_start_with_productions_settings():
    run, found = _entry_point("sandbox.main", {**SANDBOX_ENV, "FIREBASE_PROJECT_ID": "toonyz-mithril"})
    assert found is None and "sandbox guard: refusing to start" in run.stderr


def test_productions_image_has_no_sandbox_package():
    copied = re.findall(r"^COPY (.+)$", (BACKEND / "Dockerfile").read_text(encoding="utf-8"), re.MULTILINE)
    assert copied and not any("sandbox" in line or line.startswith(". ") for line in copied)


# --------------------------------------------------------------------------- what a process says about itself


def test_the_report_names_switches_only(sandbox):
    found = step4_report.summary(_settings())
    assert set(found) == {"sandbox", "switches", "rc3Enabled", "qualityProfile", "spendLimitOn"}
    assert set(found["switches"]) == {*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES}
    assert found["spendLimitOn"] is False
    text = json.dumps(found)
    assert not any(value in text for value in SANDBOX_ENV.values() if len(value) > 12)


def test_refused_settings_are_told_without_the_environment(sandbox, monkeypatch, capsys):
    monkeypatch.setenv("RC3_SHOT_BUDGET_ENABLED", "false")
    get_settings.cache_clear()
    try:
        assert step4_report.main() == 1
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert "would not start" in out and "rc3_shot_budget_enabled" in out
    assert "input_value" not in out and SANDBOX_PROJECT not in out and "a" * 64 not in out


def test_a_sandbox_process_logs_what_it_uses_and_warns_when_it_is_not_one(sandbox, monkeypatch, caplog):
    for confirmed, level in ((SANDBOX_PROJECT, logging.INFO), ("", logging.WARNING)):
        caplog.clear()
        monkeypatch.setattr(app_environment, "_confirmed_project", confirmed)
        get_settings.cache_clear()
        try:
            with caplog.at_level(logging.INFO, logger=step4.__name__):
                step4.announce()
        finally:
            get_settings.cache_clear()
        (line,) = [record for record in caplog.records if record.name == step4.__name__]
        assert line.levelno == level and "[STEP4]" in line.getMessage() and READING in line.getMessage()


# --------------------------------------------------------------------------- precedence: nothing turns them off in silence


def test_no_profile_names_a_sandbox_switch():
    assert not set(SANDBOX_SWITCHES) & {key for profile in rc3_profiles.PROFILES.values() for key in profile}


@pytest.mark.parametrize("profile", PROFILES)
def test_a_profile_that_said_off_would_not_turn_one_off(sandbox, monkeypatch, profile):
    off = {**rc3_profiles.PROFILES[profile], **dict.fromkeys((*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES), False)}
    monkeypatch.setitem(rc3_profiles.PROFILES, profile, off)
    s = _settings(rc3_quality_profile=profile)
    assert _on(s) == [True, True] and all(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert {rc3_env_config.source_of(s, name) for name in (*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES)} == {"sandbox"}


@pytest.mark.parametrize("off", SANDBOX_SWITCHES)
def test_an_explicit_off_is_obeyed_warned_about_and_recorded(sandbox, monkeypatch, caplog, off):
    monkeypatch.setenv(off.upper(), "false")
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        s = _settings()
    other = next(name for name in SANDBOX_SWITCHES if name != off)
    assert getattr(s, off) is False and getattr(s, other) is True
    assert rc3_env_config.source_of(s, off) == "env" and rc3_env_config.source_of(s, other) == "sandbox"
    assert off.upper() in caplog.text and other.upper() not in caplog.text


def test_nothing_is_warned_about_when_nothing_is_turned_off(sandbox, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger=app_environment.__name__):
        _settings()
        monkeypatch.setattr(app_environment, "_confirmed_project", "")
        for environment in ELSEWHERE:
            _in(monkeypatch, environment)
            _settings()
    assert caplog.text == ""


def test_with_both_off_the_prerequisites_are_left_alone(sandbox):
    s = _settings(**dict.fromkeys(SANDBOX_SWITCHES, False))
    assert not any(getattr(s, name) for name in DIRECTION_READING_PREREQUISITES)
    assert {rc3_env_config.source_of(s, name) for name in DIRECTION_READING_PREREQUISITES} == {"default"}


@pytest.mark.parametrize("prerequisite", DIRECTION_READING_PREREQUISITES)
@pytest.mark.parametrize("profile", ["legacy", "rc3.v4"])
def test_a_prerequisite_turned_off_stops_startup_instead_of_dropping_the_feature(monkeypatch, prerequisite, profile):
    assert _on(_settings(rc3_quality_profile=profile, **{prerequisite: False})) == [False, False]  # elsewhere it is fine
    _in(monkeypatch, "sandbox")
    with pytest.raises(ValidationError, match=f"needs {prerequisite} on .*RC3_DIRECTION_READING_ENABLED=false"):
        _settings(rc3_quality_profile=profile, **{prerequisite: False})


@elsewhere
def test_outside_the_sandbox_the_prerequisites_rule_is_what_it_was(monkeypatch, environment):
    # An explicit on still needs all three there, and turns none of them on.
    _in(monkeypatch, environment)
    with pytest.raises(ValidationError, match="rc3_direction_editor_enabled needs rc3_one_framing_enabled"):
        _settings(rc3_quality_profile="legacy", rc3_direction_editor_enabled=True)


# --------------------------------------------------------------------------- the files that start each environment


def _compose(path, service):
    return yaml.safe_load((BACKEND / path).read_text(encoding="utf-8"))["services"].get(service) or {}


def _environment(path, service):
    entries = _compose(path, service).get("environment")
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


def test_only_the_sandbox_stack_starts_the_guarded_entry_points():
    started = {
        (path, service): _compose(path, service).get("command", "")
        for path in ("docker-compose.yml", "docker-compose.override.yml", "docker-compose.prod.yml", "docker-compose.gpu.yml",
                     "docker-compose.gpu.device.yml", "sandbox/docker-compose.yml")
        for service in ("api", "worker")
    }
    assert {key for key, command in started.items() if "sandbox." in command} == {
        ("sandbox/docker-compose.yml", "api"), ("sandbox/docker-compose.yml", "worker"),
    }
    assert "sandbox.main:app" in started["sandbox/docker-compose.yml", "api"]
    assert "sandbox.broker:broker" in started["sandbox/docker-compose.yml", "worker"]


def test_the_example_env_files_turn_neither_switch_on_or_off():
    for path in (".env.example", "sandbox/.env.example"):
        lines = (BACKEND / path).read_text(encoding="utf-8").splitlines()
        active = {line.split("=", 1)[0].strip() for line in lines if "=" in line and not line.lstrip().startswith("#")}
        assert not active & {"APP_ENVIRONMENT", *(name.upper() for name in SANDBOX_SWITCHES)}, path


# --------------------------------------------------------------------------- every new direction, with nothing per run


def _environment_settings(monkeypatch, environment, profile="rc3.v4", **kw):
    """What the API process of ``environment`` creates directions with."""
    _in(monkeypatch, environment)
    settings = _settings(rc3_quality_profile=profile, **kw)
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
async def test_every_new_direction_in_the_sandbox_is_marked_for_both(monkeypatch, profile, automatic):
    _environment_settings(monkeypatch, "sandbox", profile)
    service, runs, _ = (_auto_service if automatic else _service)(monkeypatch, _approved_run(approval=APPROVAL))
    await service.create_rc3_direction_job(AUTO if automatic else REQUEST, "u1")
    data = runs.created[0][3]
    assert data["directionReading"] == READING_VERSION == 3 and data["directionEditor"] == EDITOR_VERSION == 1
    # The direction's own record says what was on and that the Sandbox turned it on.
    stamped = fs._with_profile(data)  # what Firestore is given
    assert (stamped["directionReading"], stamped["directionEditor"]) == (READING_VERSION, EDITOR_VERSION)
    assert [stamped["envConfig"]["switches"][name] for name in SANDBOX_SWITCHES] == [True, True]
    assert [stamped["envConfig"]["sources"][name] for name in SANDBOX_SWITCHES] == ["sandbox", "sandbox"]


@pytest.mark.asyncio
@elsewhere
@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("automatic", [False, True], ids=["started by hand", "started after the approval"])
async def test_no_new_direction_outside_the_sandbox_is_marked(monkeypatch, environment, profile, automatic):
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
async def test_in_the_sandbox_the_worker_reads_then_edits(monkeypatch, env, booked):  # noqa: F811
    await _new_direction(monkeypatch, env, "sandbox")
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
        _environment_settings(patch, "sandbox")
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
async def test_in_the_sandbox_the_editor_gets_the_facts_code_measured(monkeypatch, env, booked):  # noqa: F811
    env.runs.run = copy.deepcopy(env.runs.run)
    # A line no clip can hold, and a reaction the draft's camera does not see.
    env.runs.run["script"]["scenes"][0]["beats"][1]["text"] = "가" * 70
    await _new_direction(monkeypatch, env, "sandbox")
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
async def test_in_the_sandbox_the_draft_survives_the_editor(
    monkeypatch, env, booked, second, outcome, reason,  # noqa: F811
):
    await _new_direction(monkeypatch, env, "sandbox")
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
    await _new_direction(monkeypatch, env, "sandbox")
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
@elsewhere
async def test_outside_the_sandbox_the_worker_makes_one_call_and_stores_no_step_4_field(monkeypatch, env, booked, environment):  # noqa: F811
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


def test_the_test_process_itself_is_not_the_sandbox():
    # The suite runs no guard, so every other test still covers the switches off.
    assert not app_environment.is_sandbox(get_settings()) and _on(get_settings()) == [False, False]
