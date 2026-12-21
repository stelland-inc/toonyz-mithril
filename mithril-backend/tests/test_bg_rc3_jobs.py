"""#1161: an RC3 place drawing runs as a ``background`` job marked ``source: "rc3"``.

Submit (the page route's checks, in order), worker (the page route's text and home picture, no write to the place, the
real provider on the job, one credit) and the callers that do not send ``source`` (unchanged).
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import bg_jobs
from app.core.state_machine import JobStateMachine
from app.models.job import BgJobSubmitRequest, JobDocument, JobStatus, JobType
from app.workers.handlers import bg_generation
from app.workers.handlers.place_text import place_text

CASES = json.loads((Path(__file__).parent / "fixtures" / "place_text_cases.json").read_text())
USER = SimpleNamespace(uid="u1", email=None)


def request(**over):
    fields = {
        "project_id": "proj", "bg_id": "kitchen", "bg_angle": "Medium", "bg_name": "Kitchen",
        "prompt": "A quiet kitchen at dawn.",
    }
    return BgJobSubmitRequest(**{**fields, **over})


def rc3(**over):
    return request(source="rc3", task="location_image", negatives="text, watermark", **over)


# --- the place text -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_place_text_is_what_the_page_route_sent(case):
    given = case["input"]
    text = place_text(
        given["prompt"], given.get("negatives"), given.get("connected_places"), given.get("home"),
        given.get("home_used", False),
    )
    assert text == case["expected"]


# --- submit ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(order=[], created=[], queued=[], refuse=None)

    def refuses(step, status_code):
        if state.refuse == step:
            raise HTTPException(status_code=status_code, detail={"code": step, "message": step})

    async def require_project_access(project_id, user):
        state.order.append("access")
        refuses("access", 403)

    async def refuse_if_running(project_id, job_type, target, **kwargs):
        state.order.append(("running", job_type, target))
        refuses("running", 409)

    async def enforce_spend(uid, job_type, ctx=None):
        state.order.append(("spend", job_type, (ctx or {}).get("count")))
        refuses("spend", 402)

    async def create_once(project_id, job_type, target, create, **kwargs):
        state.order.append(("create_once", job_type, target))
        return await create()

    class Queue:
        async def create_bg_job(self, req, uid, batch_id=None):
            state.created.append(req)
            return SimpleNamespace(id="job-1", status="pending", created_at=datetime.now(UTC))

    class Task:
        @staticmethod
        async def kiq(job_id, api_key):
            state.queued.append(job_id)

    monkeypatch.setattr(bg_jobs, "require_project_access", require_project_access)
    monkeypatch.setattr(bg_jobs, "refuse_if_running", refuse_if_running)
    monkeypatch.setattr(bg_jobs, "enforce_spend", enforce_spend)
    monkeypatch.setattr(bg_jobs, "create_once", create_once)
    monkeypatch.setattr(bg_jobs, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(bg_jobs, "process_bg_job", Task)
    return state


@pytest.mark.asyncio
async def test_an_rc3_place_checks_the_project_then_running_then_the_balance_then_makes_the_job(world):
    await bg_jobs.submit_bg_job(rc3(), USER)
    target = {"bg_id": "kitchen", "bg_angle": "Medium"}
    assert world.order == [
        "access", ("running", "background", target), ("spend", "rc3_image_draw", 1), ("create_once", "background", target),
    ]
    assert len(world.created) == 1 and world.queued == ["job-1"]


@pytest.mark.asyncio
async def test_a_prompt_with_a_person_is_400_with_no_job_and_no_charge(world):
    with pytest.raises(HTTPException) as caught:
        await bg_jobs.submit_bg_job(rc3(prompt="A kitchen with a woman at the stove."), USER)
    assert caught.value.status_code == 400
    assert "woman" in caught.value.detail["message"]
    assert world.order == [] and world.created == [] and world.queued == []  # nothing checked, charged or queued


@pytest.mark.asyncio
async def test_a_connected_name_with_a_person_is_left_out_and_the_job_is_made(world):
    await bg_jobs.submit_bg_job(rc3(connected_places=["Garden", "The Man's Study"]), USER)
    assert world.created[0].connected_places == ["Garden"]
    assert world.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "step,status_code,seen",
    [("access", 403, ["access"]), ("running", 409, ["access", "running"]), ("spend", 402, ["access", "running", "spend"])],
)
async def test_each_refusal_stops_the_later_checks_and_makes_no_job(world, step, status_code, seen):
    world.refuse = step
    with pytest.raises(HTTPException) as caught:
        await bg_jobs.submit_bg_job(rc3(), USER)
    assert caught.value.status_code == status_code
    assert [entry if isinstance(entry, str) else entry[0] for entry in world.order] == seen
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_draw_on_the_users_own_key_is_not_checked_against_the_balance(world):
    await bg_jobs.submit_bg_job(rc3(api_key="own"), USER)
    assert not [entry for entry in world.order if entry[0] == "spend"]


@pytest.mark.asyncio
async def test_a_submit_without_source_runs_none_of_the_checks(world):
    await bg_jobs.submit_bg_job(request(prompt="A kitchen with a woman at the stove."), USER)
    assert world.order == [] and len(world.created) == 1 and world.queued == ["job-1"]


# --- the job document -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_job_stores_the_new_fields_and_an_old_request_stores_them_empty(monkeypatch):
    from app.services import firestore as fs

    stored = []

    class Ref:
        async def set(self, doc):
            stored.append(doc)

    service = fs.JobQueueService.__new__(fs.JobQueueService)
    monkeypatch.setattr(service, "_job_ref", lambda job_id: Ref(), raising=False)
    home = {"url": "https://x/home.png", "name": "Maple House", "relation": "connected"}
    await service.create_bg_job(rc3(connected_places=["Garden"], home=home), "u1")
    await service.create_bg_job(request(), "u1")
    new, old = stored
    assert (new["source"], new["task"], new["negatives"]) == ("rc3", "location_image", "text, watermark")
    assert new["connected_places"] == ["Garden"] and new["home"] == home
    assert (old["source"], old["task"], old["negatives"], old["connected_places"], old["home"]) == (None, None, None, [], None)
    assert old["provider_id"] == "gemini" and old["type"] == "background"


# --- the worker -----------------------------------------------------------------------------------------------------


def job_for(req, job_id="job-1"):
    return JobDocument(
        id=job_id, type=JobType.BACKGROUND, project_id=req.project_id, scene_index=0, clip_index=0,
        provider_id="gemini", prompt=req.prompt, aspect_ratio=req.aspect_ratio, status=JobStatus.PENDING,
        created_at=datetime.now(UTC), updated_at=datetime.now(UTC), user_id="u1", bg_id=req.bg_id,
        bg_angle=req.bg_angle, bg_name=req.bg_name, source=req.source, task=req.task, negatives=req.negatives,
        connected_places=req.connected_places, home=req.home.model_dump() if req.home else None,
    )


@pytest.fixture
def worker(monkeypatch):
    state = SimpleNamespace(
        sent=[], tasks=[], status_writes=[], angle_writes=[], credits=[], drawn_by="openai", downloads=[],
        fail_download=False,
    )

    class Drawer:
        def validate_request(self, req):
            return None

        async def generate_image(self, req, api_key):
            state.sent.append(req)
            return b"png"

    class Queue:
        async def update_job(self, job_id, **fields):
            state.status_writes.append(("update", fields))

        async def update_job_status(self, job_id, status, **fields):
            state.status_writes.append((status, fields))

    class Angles:
        async def update_angle_status(self, **fields):
            state.angle_writes.append(fields)

    class Credits:
        async def record_credit(self, **fields):
            state.credits.append(fields)

    def draw_provider(default, text_to_video=True, task="x"):
        state.tasks.append(task)
        return Drawer()

    def draw_provider_id(default="gemini", text_to_video=True, task="x"):
        return state.drawn_by

    async def download_image(url):
        state.downloads.append(url)
        if state.fail_download:
            raise RuntimeError("gone")
        return b"home-bytes"

    async def upload_image(data, name, mime):
        return f"https://cdn/{name}"

    import app.providers.image.openai as openai_mod
    import app.services.credits as credits_mod

    monkeypatch.setattr(openai_mod, "draw_provider", draw_provider)
    monkeypatch.setattr(openai_mod, "draw_provider_id", draw_provider_id)
    monkeypatch.setattr(credits_mod, "get_credits_service", lambda: Credits())
    monkeypatch.setattr(bg_generation, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(bg_generation, "get_bg_angle_service", lambda: Angles())
    monkeypatch.setattr(bg_generation, "download_image", download_image)
    monkeypatch.setattr(bg_generation, "upload_image", upload_image)
    monkeypatch.setattr(bg_generation.settings, "gemini_api_key", "app-key", raising=False)
    return state


async def run_job(job):
    machine = JobStateMachine(job.id, job.status)
    refs = await bg_generation._stage_prepare(job, machine)
    image = await bg_generation._stage_generate(job, refs, "app-key", machine)
    result = await bg_generation._stage_upload(job, image, machine)
    await bg_generation._stage_complete(job, result, machine)
    return result


HOME = {"url": "https://x/home.png", "name": "Maple House", "relation": "home"}


@pytest.mark.asyncio
@pytest.mark.parametrize("drawn_by", ["openai", "gemini"])
async def test_an_rc3_job_sends_the_route_text_and_the_home_picture_to_whoever_draws(worker, drawn_by):
    worker.drawn_by = drawn_by
    job = job_for(rc3(connected_places=["Garden"], home=HOME))
    await run_job(job)
    sent = worker.sent[0]
    assert worker.tasks == ["location_image"]
    assert sent.prompt == place_text(job.prompt, "text, watermark", ["Garden"], HOME, home_used=True)
    assert sent.reference_images == [b"home-bytes"] and sent.reference_bare
    assert worker.downloads == ["https://x/home.png"]


@pytest.mark.asyncio
async def test_the_provider_sends_the_route_text_and_the_home_picture_with_nothing_between(worker):
    # R1 on the wire: the route sent the place text, then the picture, and nothing else. No reference header and no
    # label line ("NAMED REFERENCE IMAGES", "PROP REFERENCE IMAGES") may come between them.
    from app.providers.image.gemini import SENT_TEXT_SEPARATOR, sent_text
    from app.providers.image.openai import layout

    job = job_for(rc3(connected_places=["Garden"], home=HOME))
    await run_job(job)
    sent = worker.sent[0]
    text = place_text(job.prompt, "text, watermark", ["Garden"], HOME, home_used=True)
    assert layout(sent) == (f"{text} [input image 1]", [(b"home-bytes", "image/jpeg")])
    assert sent_text(sent) == text and SENT_TEXT_SEPARATOR not in sent_text(sent)


def test_a_request_without_bare_references_keeps_its_header():
    from app.providers.image.base import ImageGenerateRequest
    from app.providers.image.gemini import sent_text

    request = ImageGenerateRequest(prompt="A hall.", reference_images=[b"x"])
    assert "PROP REFERENCE IMAGES" in sent_text(request)


@pytest.mark.asyncio
async def test_a_home_picture_that_cannot_be_fetched_is_drawn_without(worker):
    worker.fail_download = True
    job = job_for(rc3(home=HOME))
    await run_job(job)
    sent = worker.sent[0]
    assert sent.reference_images == []
    assert sent.prompt == place_text(job.prompt, "text, watermark", [], HOME, home_used=False)
    assert "attached picture" not in sent.prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("drawn_by", ["openai", "gemini"])
async def test_a_completed_rc3_job_holds_the_picture_the_provider_and_one_credit_and_never_writes_the_place(
    worker, drawn_by
):
    worker.drawn_by = drawn_by
    job = job_for(rc3())
    result = await run_job(job)
    assert worker.angle_writes == []  # R2: nothing under bgSheet/backgrounds
    done = [fields for status, fields in worker.status_writes if status == JobStatus.COMPLETED]
    assert len(done) == 1
    assert done[0]["image_url"] == result["image_url"] and done[0]["provider_id"] == drawn_by
    assert [(c["project_id"], c["provider_id"]) for c in worker.credits] == [("proj", drawn_by)]


@pytest.mark.asyncio
async def test_a_failed_rc3_job_never_writes_the_place_either(worker, monkeypatch):
    job = job_for(rc3())
    error = bg_generation.VideoJobError.invalid_request("nope")
    machine = JobStateMachine(job.id, JobStatus.PREPARING)
    machine.transition_to(JobStatus.GENERATING)

    class Queue:
        async def update_job(self, job_id, **fields): ...
        async def update_job_status(self, job_id, status, **fields): ...
        async def move_to_dlq(self, *args): ...

    monkeypatch.setattr(bg_generation, "get_job_queue_service", lambda: Queue())
    job.retry_count = job.max_retries
    result = await bg_generation._handle_error(job, error, machine)
    assert result["status"] == "failed" and worker.angle_writes == []


@pytest.mark.asyncio
async def test_a_job_without_source_draws_and_writes_the_place_as_before(worker):
    job = job_for(request())
    await run_job(job)
    assert worker.tasks == ["background_image"]
    assert worker.sent[0].prompt == job.prompt and worker.sent[0].reference_images == []
    assert [write["status"] for write in worker.angle_writes] == ["completed"]
    done = [fields for status, fields in worker.status_writes if status == JobStatus.COMPLETED]
    assert "provider_id" not in done[0]
