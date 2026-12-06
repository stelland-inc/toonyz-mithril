"""Owner decision of 2026-11-25: Step 4's verified blocking plan is on in Sandbox, Staging and Production, with nothing to
configure. Every configuration those environments can have gives the same plan over HTTP; only the RC3 kill-switch, which
every RC3 route is behind, hides it. The staging prompt rules of 3153c3bf, ported by SC-2 / E-01 (owner decision E12,
2026-12-03), have their own switch, off in every environment, development included, and in no profile; the plan never
reads it. Offline, $0: the stored direction is synthetic and nothing can be written."""

from __future__ import annotations

import asyncio
import itertools
import re
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from taskiq import TaskiqState

from app.api import deps, rc3_access
from app.api.rc3_gate import include_rc3_routers
from app.api.routes import rc3_approvals, rc3_blocking as route
from app.config import Settings
from app.core import app_environment, rc3_profiles
from app.core import rc3_scene_graph as sg
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.workers import worker_startup
from tests import rc3_blocking_support as t

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
URL = "/api/v1/rc3-blocking?project_id=p1&run_id=r1&direction_id=d1"
OWNER = {"X-Internal-Secret": "test-secret", "X-User-Id": "owner", "X-User-Role": "user"}
PROFILES = sorted(rc3_profiles.PROFILES)
# What each environment says of itself: the Sandbox stack's, a deployment that names nothing, and production's.
ENVIRONMENTS = {
    "sandbox": {"app_environment": "development", "firebase_project_id": "toonyz-mithril-sandbox", "sentry_environment": "development"},
    "staging": {"app_environment": "", "firebase_project_id": "toonyz-mithril-staging", "sentry_environment": "staging"},
    "production": {"app_environment": "production", "firebase_project_id": "toonyz-mithril", "sentry_environment": "production"},
}


@pytest.fixture(autouse=True)
def _only_what_the_test_sets(monkeypatch):
    for name in Settings.model_fields:
        if name.startswith("rc3_") or name in ENVIRONMENTS["sandbox"]:
            monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.delenv("RC3_BLOCKING_ENABLED", raising=False)
    # The Sandbox guard passed, so "sandbox" below is the Sandbox as it runs, with Step 4's two AI features on. The other
    # two are still not it.
    monkeypatch.setattr(app_environment, "_confirmed_project", "toonyz-mithril-sandbox")
    # A process that registered no v2 reader, as one with ``rc3_state_v2_readers_enabled`` off is.
    monkeypatch.setattr(sg, "_V2_READERS", {})


def _settings(environment: str, **kw) -> Settings:
    base = {"_env_file": None, "internal_service_secret": "test-secret", "rc3_enabled": True}
    return Settings(**{**base, **ENVIRONMENTS[environment], **kw})


class Runs:
    """What the route reads. It has no write method, so a write would raise."""

    def __init__(self):
        self.direction, self.script = t.sample()

    async def get_project(self, project_id):
        return {"ownerId": "owner"}

    async def get_run(self, project_id, run_id):
        return {"script": self.script} if run_id == "r1" else None

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction if direction_id == "d1" else None


@pytest.fixture
def server(monkeypatch):
    """``server(settings)``: the API's RC3 routes under those settings, started as the API starts."""
    runs = Runs()

    async def rooms(_runs, _project_id):
        return t.ROOMS

    def start(settings: Settings) -> TestClient:
        for module in (deps, rc3_approvals, worker_startup):
            monkeypatch.setattr(module, "get_settings", lambda: settings)
        monkeypatch.setattr(deps, "settings", settings)  # the internal secret is read from here
        monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
        monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: runs)
        monkeypatch.setattr(route, "bible_rooms", rooms)
        asyncio.run(worker_startup.register_state_v2_readers(TaskiqState()))
        app = FastAPI()
        include_rc3_routers(app)
        return TestClient(app)

    return start


# --- available everywhere ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("environment", "profile"), list(itertools.product(ENVIRONMENTS, PROFILES)))
def test_the_plan_is_served_in_every_environment_under_every_profile(environment, profile, server):
    settings = _settings(environment, rc3_quality_profile=profile)
    assert settings.rc3_state_v2_readers_enabled is False  # not configured either
    answer = server(settings).get(URL, headers=OWNER)
    assert answer.status_code == 200
    plan = answer.json()
    assert [(s["sceneId"], s["status"], len(s["shots"])) for s in plan["scenes"]] == [("S01_VISIT", "ok", 7), ("S02_YARD", "ok", 1)]
    assert any(sg._stamped(r["graph"]) for r in Runs().direction["sceneGraphs"].values())  # v4 scenes, not only v1's


def test_every_environment_gives_the_same_plan(server):
    plans = [server(_settings(e, rc3_quality_profile=p, **extra)).get(URL, headers=OWNER).json()
             for e, p in itertools.product(ENVIRONMENTS, PROFILES)
             for extra in ({}, {"rc3_state_v2_readers_enabled": True})]
    assert len(plans) == 2 * len(ENVIRONMENTS) * len(PROFILES) and all(p == plans[0] for p in plans)


@pytest.mark.parametrize("environment", ENVIRONMENTS)
@pytest.mark.parametrize("value", ["false", "0", "", "true"])
def test_an_old_variable_left_in_an_environment_changes_nothing(environment, value, server, monkeypatch):
    monkeypatch.setenv("RC3_BLOCKING_ENABLED", value)
    assert server(_settings(environment)).get(URL, headers=OWNER).status_code == 200


@pytest.mark.parametrize("path", ["docker-compose.yml", "docker-compose.override.yml", "docker-compose.prod.yml", "sandbox/docker-compose.yml"])
def test_the_compose_files_need_to_say_nothing(path, server):
    service = yaml.safe_load((BACKEND / path).read_text(encoding="utf-8"))["services"].get("api") or {}
    entries = service.get("environment") or []
    said = entries if isinstance(entries, dict) else dict(e.split("=", 1) for e in entries)
    assert "RC3_BLOCKING_ENABLED" not in said
    settings = Settings(_env_file=None, internal_service_secret="test-secret", rc3_enabled=True,
                        app_environment=said.get("APP_ENVIRONMENT", ""))
    assert server(settings).get(URL, headers=OWNER).status_code == 200


# --- no switch of its own ----------------------------------------------------------------------------------------------


PROMPT_SWITCH = "rc3_blocking_prompt_enabled"  # SC-2 / E-01 (E12): the staging prompt rules' own switch, off everywhere


def test_there_is_no_blocking_switch_to_configure_anywhere():
    """The plan has no switch. The only blocking setting is the staging prompt rules' (E12), which no environment, compose
    file, example env file, profile or page sets, and which only the settings and the direction job read."""
    assert [name for name in Settings.model_fields if "blocking" in name] == [PROMPT_SWITCH]
    assert not [key for profile in rc3_profiles.PROFILES.values() for key in profile if "blocking" in key]
    code = [*(BACKEND / "app").rglob("*.py")]
    found, said, readers = [], [], []
    for path in [*BACKEND.glob("*.yml"), *BACKEND.glob("sandbox/*"), *BACKEND.glob(".env*example"), *code,
                 *(p for p in (REPO / "src").rglob("*.ts*") if ".test." not in p.name)]:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"rc3_blocking_enabled", text, re.IGNORECASE):
            found.append(str(path.relative_to(REPO)))
        if path not in code and re.search(PROMPT_SWITCH, text, re.IGNORECASE):
            said.append(str(path.relative_to(REPO)))  # an environment, compose file or page that sets or reads it
        if path in code and re.search(rf"\.{PROMPT_SWITCH}\b|^\s*{PROMPT_SWITCH}\s*:", text, re.MULTILINE):
            readers.append(str(path.relative_to(BACKEND)))  # the field, or an attribute read of it
    assert found == [] and said == []
    assert sorted(readers) == ["app/config.py", "app/workers/handlers/rc3_direction_generation.py"]
    # Review SC2-R-L5: a string-based read (a defaults tuple, getattr, an env name) would pass the check above; the name
    # appears in app code only in these files: the field and its warning, the job, and three docstrings or comments.
    named = sorted(str(p.relative_to(BACKEND)) for p in code if PROMPT_SWITCH in p.read_text(encoding="utf-8").lower())
    assert named == ["app/config.py", "app/core/rc3_direction_reading.py", "app/core/rc3_staging.py",
                     "app/prompts/rc3_staging.py", "app/workers/handlers/rc3_direction_generation.py"]


@pytest.mark.parametrize(("environment", "profile"), list(itertools.product(ENVIRONMENTS, PROFILES)))
def test_the_staging_prompt_rules_are_off_in_every_environment_under_every_profile(environment, profile):
    assert getattr(_settings(environment, rc3_quality_profile=profile), PROMPT_SWITCH) is False


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_the_page_is_told_of_no_blocking_switch(environment, server):
    config = server(_settings(environment)).get("/api/v1/rc3-approvals/config", headers=OWNER)
    assert config.status_code == 200 and "blocking" not in config.json()


# --- what still holds --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_only_the_rc3_kill_switch_hides_it(environment, server):
    assert server(_settings(environment, rc3_enabled=False)).get(URL, headers=OWNER).status_code == 404


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_it_is_for_the_project_s_owner_or_an_admin_and_for_a_direction_that_exists(environment, server):
    client = server(_settings(environment))
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={**OWNER, "X-Internal-Secret": "wrong"}).status_code == 401
    assert client.get(URL, headers={**OWNER, "X-User-Id": "someone"}).status_code == 403
    assert client.get(URL, headers={**OWNER, "X-User-Id": "someone", "X-User-Role": "admin"}).status_code == 200
    assert client.get(URL.replace("d1", "d9"), headers=OWNER).status_code == 404
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(URL, headers=OWNER).status_code == 405


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_reading_it_changes_nothing_stored_and_registers_no_reader(environment, server, monkeypatch):
    runs = Runs()
    before = t.copy.deepcopy((runs.direction, runs.script))
    client = server(_settings(environment))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    assert client.get(URL, headers=OWNER).status_code == 200
    assert (runs.direction, runs.script) == before and sg._V2_READERS == {}


def test_the_staging_prompt_rules_are_only_the_v4_blocking_variants():
    """SC-2 / E-01 (E12): the rules exist only as the twenty ``*_constrained_v4_blocking`` templates, which only the v4
    staging path with its own switch picks (tests/test_rc3_blocking_wiring.py)."""
    from app.prompts import rc3_staging as prompts

    assert sorted(name for name in dir(prompts) if "BLOCKING" in name.upper()) == [
        "BLOCKING_STAGING_PROMPTS", "RC3_BLOCKING_TEXT", "_blocking_variant"]
    ids = sorted(template.id for template in ALL_PROMPT_TEMPLATES if "blocking" in template.id)
    # E-04 (S3-206): each also has its Step 3 variant (``*_blocking_step3``: the same rules with the APPROVED OUTFITS
    # block after them), picked only on that same path, and only for a payload carrying approved outfits.
    blocking = sorted(f"{base}_blocking" for base in prompts.CONSTRAINED_V4_STAGING_PROMPTS.values() for base in [base.id])
    # PV12-F2b (CD-92, CD-96): and each of those its conditions variant (``*_conditions``: the same template with the
    # CONDITIONS THAT CONTINUE block), picked only on that same path with Step 3 planning on and inherited conditions.
    step3 = [f"{b}_step3" for b in blocking]
    assert ids == sorted([*blocking, *step3, *(f"{t}_conditions" for t in (*blocking, *step3))])
    assert len(blocking) == 20
