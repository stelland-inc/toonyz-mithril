"""#1209 part 3: an RC3 webtoon place drawn from its comic panels, or with a style picture."""

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api.routes import bg_jobs
from app.core.errors import VideoJobError
from app.models.job import BgBatchSubmitRequest
from app.services import s3
from app.workers.handlers.place_text import place_text
from tests.test_bg_rc3_jobs import HOME, USER, rc3, run_job, worker, world  # noqa: F401  (fixtures)
from tests.test_bg_rc3_jobs import job_for as old_job

CASES = json.loads((Path(__file__).parent / "fixtures" / "place_text_comic_cases.json").read_text())
PANELS = ["https://cdn.test/mithril/proj/backgrounds/kitchen/a.webp", "https://cdn.test/mithril/proj/backgrounds/kitchen/b.webp"]
STYLE = "https://cdn.test/props/proj/style-anchors/anchor.png"


def job_for(req):
    return old_job(req).model_copy(update={"panel_urls": req.panel_urls, "style_url": req.style_url})


@pytest.fixture(autouse=True)
def own_hosts(monkeypatch):
    monkeypatch.setattr(s3, "_get_trusted_hostnames", lambda: {"cdn.test", "storage.googleapis.com"})


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_words_are_those_of_the_page(case):
    assert place_text(**{"negatives": None, **case["input"]}) == case["expected"]


def test_only_the_apps_own_addresses_have_a_key():
    assert s3.stored_key(STYLE) == "props/proj/style-anchors/anchor.png"
    for url in ["http://cdn.test/a.png", "https://evil.test/a.png", "https://storage.googleapis.com/projects/proj/a.png",
                "https://cdn.test/a.png?x=1", "https://user@cdn.test/a.png", "https://cdn.test/"]:
        assert s3.stored_key(url) is None, url


@pytest.mark.asyncio
async def test_the_projects_own_panels_are_taken_and_the_style_picture_is_dropped(world):
    await bg_jobs.submit_bg_job(rc3(panel_urls=PANELS, style_url=STYLE), USER)
    assert world.created[0].panel_urls == PANELS and world.created[0].style_url is None


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [
    {"panel_urls": [PANELS[0].replace("/proj/", "/other/")]},
    {"style_url": STYLE.replace("/proj/", "/other/")},
    {"style_url": "https://evil.test/props/proj/a.png"},
])
async def test_a_picture_that_is_not_the_projects_is_refused_before_any_job(world, over):
    with pytest.raises(HTTPException) as caught:
        await bg_jobs.submit_bg_job(rc3(**over), USER)
    assert caught.value.status_code == 403 and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_prompt_with_a_person_is_still_refused_with_panels(world):
    with pytest.raises(HTTPException) as caught:
        await bg_jobs.submit_bg_job(rc3(prompt="A woman in a hall.", panel_urls=PANELS), USER)
    assert caught.value.status_code == 400 and world.created == []


@pytest.mark.asyncio
async def test_a_batch_carries_no_pictures(world, monkeypatch):
    async def none(project_id):
        return {}

    monkeypatch.setattr(bg_jobs, "get_bg_angle_service", lambda: type("A", (), {"list_background_names": staticmethod(none)}))
    batch = BgBatchSubmitRequest(project_id="proj", jobs=[rc3(panel_urls=PANELS, style_url=STYLE)])
    await bg_jobs.submit_bg_batch(batch, USER)
    assert world.created[0].panel_urls == [] and world.created[0].style_url is None


@pytest.mark.asyncio
async def test_the_panels_go_first_then_the_home_picture(worker):
    await run_job(job_for(rc3(panel_urls=PANELS, home=HOME)))
    assert worker.downloads == [*PANELS, HOME["url"]]
    sent = worker.sent[0]
    assert len(sent.reference_images) == 3
    assert "The first 2 attached pictures are panels" in sent.prompt and "Attached picture 3 is Maple House" in sent.prompt


@pytest.mark.asyncio
async def test_a_style_picture_goes_last(worker):
    await run_job(job_for(rc3(style_url=STYLE, home=HOME)))
    assert worker.downloads == [HOME["url"], STYLE]
    prompt = worker.sent[0].prompt
    assert "Attached picture 1 is Maple House" in prompt and prompt.endswith("not what it shows.")


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [{"panel_urls": PANELS}, {"style_url": STYLE}])
async def test_a_picture_that_cannot_be_loaded_draws_nothing(worker, over):
    worker.fail_download = True
    with pytest.raises(VideoJobError):
        await run_job(job_for(rc3(**over)))
    assert worker.sent == [] and worker.credits == []
