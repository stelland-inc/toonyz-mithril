"""#1200 Part 2: the project's picture model (``settings/pipeline.imageModel``) decides who draws."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import model_routing
from app.core.model_routing import IMAGE_CHOICE, IMAGE_TASKS, route_for
from app.services import picture_price

APP = Path(__file__).resolve().parents[1] / "app"
use_project_model = picture_price.use_project_model  # the real one: conftest switches it off per test


@pytest.fixture(autouse=True)
def _reset():
    token = IMAGE_CHOICE.set(None)
    yield
    IMAGE_CHOICE.reset(token)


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
    # the task's own setting still wins (D5)
    assert route_for(task, settings=_settings(**{f"{task}_provider": "gemini"})).provider == "gemini"


def test_an_unknown_value_is_no_choice():
    IMAGE_CHOICE.set("dall-e")
    assert route_for("keyframe_image", settings=_settings()).provider == "seedream"


def test_a_choice_never_moves_a_text_task():
    IMAGE_CHOICE.set("seedream")
    assert route_for("visual_qa", settings=_settings(rc3_visual_qa_model="gemini-x")).provider == "gemini"


@pytest.mark.asyncio
async def test_use_project_model_reads_the_project(monkeypatch):
    from app.services import firestore

    async def get_image_model(project_id):
        return "nano_banana"

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: SimpleNamespace(get_image_model=get_image_model))
    await use_project_model("p1")
    assert IMAGE_CHOICE.get() == "nano_banana"
    await use_project_model(None)
    assert IMAGE_CHOICE.get() is None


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
