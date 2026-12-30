"""#1200 Part 2: the project's picture model (``settings/pipeline.imageModel``) decides who draws."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import model_routing
from app.core.model_routing import IMAGE_ADULT, IMAGE_CHOICE, IMAGE_TASKS, route_for
from app.services import picture_price

APP = Path(__file__).resolve().parents[1] / "app"
use_project_model = picture_price.use_project_model  # the real one: conftest switches it off per test


@pytest.fixture(autouse=True)
def _reset():
    token, adult = IMAGE_CHOICE.set(None), IMAGE_ADULT.set(False)
    yield
    IMAGE_CHOICE.reset(token)
    IMAGE_ADULT.reset(adult)


def _settings(**values):
    return SimpleNamespace(**{"image_draw_provider": "seedream", "ai_default_provider": "auto", "openai_api_key": "", **values})


@pytest.mark.parametrize("task", sorted(IMAGE_TASKS))
def test_the_choice_outranks_the_server_for_every_picture_task(task):
    IMAGE_CHOICE.set("nano_banana")
    route = route_for(task, settings=_settings())
    assert (route.provider, route.model) == ("gemini", "gemini-3-pro-image")
    IMAGE_CHOICE.set("seedream")
    route = route_for(task, settings=_settings(image_draw_provider="gemini"))
    assert (route.provider, route.model) == ("seedream", model_routing.SEEDREAM_IMAGE_MODEL)
    IMAGE_CHOICE.set("seedream_5_5")
    route = route_for(task, settings=_settings(image_draw_provider="gemini"))
    assert (route.provider, route.model) == ("seedream", "dola-seedream-5-5-261028")
    IMAGE_CHOICE.set("openai")
    route = route_for(task, settings=_settings())
    assert (route.provider, route.model) == ("openai", model_routing.OPENAI_IMAGE_MODEL)
    # the task's own setting still wins (D5)
    assert route_for(task, settings=_settings(**{f"{task}_provider": "gemini"})).provider == "gemini"


def test_the_page_offers_openai_with_its_key_and_price(monkeypatch):
    from app import config
    from app.core.credit_limit import OPENAI_FRAME_USD, SEEDREAM_5_5_FRAME_USD, SEEDREAM_FRAME_USD
    from app.providers.image import openai

    for key in ("", "k"):
        settings = _settings(ark_api_key="", openai_api_key=key)
        monkeypatch.setattr(config, "get_settings", lambda: settings)
        monkeypatch.setattr(openai, "get_settings", lambda: settings)
        models = picture_price.page_models()
        assert models["openai"] is bool(key) and models["frameUsd"]["openai"] == OPENAI_FRAME_USD
        assert models["frameUsd"]["seedream"] == SEEDREAM_FRAME_USD
        assert models["frameUsd"]["seedream_5_5"] == SEEDREAM_5_5_FRAME_USD


def test_an_unknown_value_is_no_choice():
    IMAGE_CHOICE.set("dall-e")
    assert route_for("keyframe_image", settings=_settings()).provider == "seedream"


def test_a_choice_never_moves_a_text_task():
    IMAGE_CHOICE.set("seedream")
    assert route_for("visual_qa", settings=_settings(rc3_visual_qa_model="gemini-x")).provider == "gemini"


def _projects(monkeypatch, **projects):
    """Each project's ``(projectType, imageModel)``."""
    from app.services import firestore

    async def get_image_model(project_id):
        return projects[project_id][1]

    async def get_project(project_id):
        return {"projectType": projects[project_id][0]}

    monkeypatch.setattr(firestore, "get_rc3_run_service",
                        lambda: SimpleNamespace(get_image_model=get_image_model, get_project=get_project))
    monkeypatch.setattr(picture_price, "use_project_model", use_project_model)


@pytest.mark.asyncio
async def test_use_project_model_reads_the_project(monkeypatch):
    _projects(monkeypatch, p1=("text-to-video-rc3", "nano_banana"))
    await use_project_model("p1")
    assert IMAGE_CHOICE.get() == "nano_banana" and IMAGE_ADULT.get() is False
    await use_project_model(None)
    assert IMAGE_CHOICE.get() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("task", sorted(IMAGE_TASKS))
async def test_an_adult_project_stays_on_gemini_whatever_is_set(monkeypatch, task):
    """D7."""
    _projects(monkeypatch, adult=("text-to-video-nsfw", "seedream"), plain=("text-to-video", None))
    everything = _settings(**{f"{task}_provider": "seedream"})
    await use_project_model("adult")
    assert route_for(task, settings=everything).provider == "gemini"
    await use_project_model("plain")  # the next project in the same context is not adult
    assert route_for(task, settings=everything).provider == "seedream"


@pytest.mark.asyncio
async def test_a_running_keyframe_is_held_at_its_own_projects_price(monkeypatch):
    from app.core.credit_limit import FRAME_USD, SEEDREAM_FRAME_USD
    from app.services import rc3_inflight
    from tests.test_rc3_inflight import _db, _doc

    _projects(monkeypatch, here=("text-to-video-rc3", "seedream"), other=("text-to-video-rc3", "nano_banana"))
    db, _ = _db([_doc("a", type="rc3_frame", project_id="here"), _doc("b", type="rc3_frame", project_id="other"),
                 _doc("c", type="rc3_frame", project_id="unreadable")])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)
    await use_project_model("here")
    assert await rc3_inflight.committed_usd("u") == pytest.approx(SEEDREAM_FRAME_USD + 2 * FRAME_USD)
    assert IMAGE_CHOICE.get() == "seedream"  # this request's own choice stands


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["frame", "clip"])
async def test_a_job_whose_projects_choice_cannot_be_read_ends_failed(monkeypatch, kind):
    from unittest.mock import AsyncMock, MagicMock

    from app.workers.handlers import rc3_clip_generation, rc3_frame_generation

    handler = {"frame": rc3_frame_generation, "clip": rc3_clip_generation}[kind]
    queue, runs = MagicMock(fail_job=AsyncMock()), MagicMock(upsert_frame=AsyncMock(), upsert_clip=AsyncMock())
    queue.get_job = AsyncMock(return_value=MagicMock(project_id="p", rc3_chain=False, rc3_revoice=False))
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(picture_price, "use_project_model", AsyncMock(side_effect=RuntimeError("store down")))
    process = rc3_frame_generation.process_rc3_frame if kind == "frame" else rc3_clip_generation.process_rc3_clip
    result = await process("j1")
    assert result["status"] == "failed" and "store down" in result["error"]
    queue.fail_job.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_series_room_has_no_choice_and_a_projects_room_has_its_own(monkeypatch):
    from unittest.mock import AsyncMock

    from app.api.routes import rc3_bible

    read = AsyncMock()
    monkeypatch.setattr(picture_price, "use_project_model", read)
    await rc3_bible._use_scope_model("series/S1")
    await rc3_bible._use_scope_model("projects/p1")
    assert [call.args for call in read.await_args_list] == [(None,), ("p1",)]


def test_the_bible_names_and_prices_the_model_that_draws(monkeypatch):
    """Else a paid drawing is refused as ``model_mismatch``."""
    from app.api.routes import rc3_bible

    monkeypatch.setattr(rc3_bible, "get_settings", _settings)
    seedream = rc3_bible._view_models()
    assert seedream["image"] == model_routing.SEEDREAM_IMAGE_MODEL and seedream["drawUsd"] == 0.04
    IMAGE_CHOICE.set("seedream_5_5")
    assert rc3_bible._view_models()["drawUsd"] == 0.028  # one reference picture
    IMAGE_CHOICE.set("nano_banana")
    assert rc3_bible._view_models()["image"] == "gemini-3-pro-image"


# A module that draws or prices a picture reads the project's choice itself, or is listed with why it need not.
NO_READ_NEEDED = {
    "providers/image/openai.py": "the router itself",
    "api/rc3_spend.py": "its callers set the choice",
    "services/picture_price.py": "the reader",
    "services/rc3_background_views.py": "set by the world route and the place plan",
    "services/rc3_bible_views.py": "set by the bible route",
    "services/rc3_keyframe_start.py": "set by the frame routes",
    "services/rc3_inflight.py": "priced inside a route or job that set it",
    "workers/handlers/rc4_close_look.py": "called by the frame and clip jobs",
    "workers/handlers/rc4_end_picture.py": "called by the clip job",
    "api/routes/rc3_approvals.py": "sends every choice's price (page_models)",
    "api/routes/credits.py": "a page-server draw with no project in the call",
    "api/routes/anime_bg.py": "a tool without a project",
    "api/routes/render_3d.py": "a tool without a project",
    "core/lighting_panels.py": "no caller in the app",
}


def test_every_draw_point_reads_the_choice():
    draws = re.compile(r"\b(draw_provider|draw_provider_id|drawn_by|frame_usd|place_picture_usd)\(")
    missed = [name for name, text in ((str(p.relative_to(APP)), p.read_text()) for p in APP.rglob("*.py"))
              if draws.search(text) and "use_project_model(" not in text and name not in NO_READ_NEEDED]
    assert missed == []
