"""Handoff open item: drawing a prop/character sheet checks the project and the balance, like every RC3 draw."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import prop_design_jobs
from app.models.job import PropDesignSheetBatchSubmitRequest, PropDesignSheetJobSubmitRequest

USER = SimpleNamespace(uid="u1", email=None)


def one(**over):
    fields = {"project_id": "proj", "prop_id": "hero", "prop_name": "Hero", "category": "character", "prompt": "a hero"}
    return PropDesignSheetJobSubmitRequest(**{**fields, **over})


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(order=[], created=[], queued=[], refuse_access=False, refuse_spend=False)

    async def require_project_access(project_id, user):
        state.order.append(("access", project_id))
        if state.refuse_access:
            raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "no"})

    async def refuse_if_running(project_id, job_type, target, **kwargs):
        state.order.append(("running", target["prop_id"]))

    async def enforce_spend(uid, job_type, ctx=None):
        state.order.append(("spend", job_type, (ctx or {}).get("count")))
        if state.refuse_spend:
            raise HTTPException(status_code=402, detail={"code": "balance_too_low", "message": "low"})

    async def create_once(project_id, job_type, target, create, **kwargs):
        return await create()

    class Queue:
        async def create_prop_design_sheet_job(self, request, uid, batch_id=None):
            state.created.append(request.prop_id)
            return SimpleNamespace(id=f"job-{request.prop_id}", status="pending", created_at=datetime.now(UTC))

    class Task:
        @staticmethod
        async def kiq(job_id, api_key):
            state.queued.append(job_id)

    monkeypatch.setattr(prop_design_jobs, "require_project_access", require_project_access)
    monkeypatch.setattr(prop_design_jobs, "refuse_if_running", refuse_if_running)
    monkeypatch.setattr(prop_design_jobs, "enforce_spend", enforce_spend)
    monkeypatch.setattr(prop_design_jobs, "create_once", create_once)
    monkeypatch.setattr(prop_design_jobs, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(prop_design_jobs, "process_prop_design_sheet_job", Task)
    return state


@pytest.mark.asyncio
async def test_one_sheet_checks_the_project_then_running_then_the_balance(world):
    await prop_design_jobs.submit_prop_design_sheet_job(one(), USER)
    assert world.order == [("access", "proj"), ("running", "hero"), ("spend", "rc3_image_draw", 1)]
    assert world.created == ["hero"] and world.queued == ["job-hero"]


@pytest.mark.asyncio
async def test_another_users_project_is_refused_before_anything(world):
    world.refuse_access = True
    with pytest.raises(HTTPException) as caught:
        await prop_design_jobs.submit_prop_design_sheet_job(one(), USER)
    assert caught.value.status_code == 403
    assert world.order == [("access", "proj")] and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_low_balance_is_refused_before_a_job_is_made(world):
    world.refuse_spend = True
    with pytest.raises(HTTPException) as caught:
        await prop_design_jobs.submit_prop_design_sheet_job(one(), USER)
    assert caught.value.status_code == 402
    assert world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_sheet_on_the_users_own_key_bills_nothing_to_the_app(world):
    await prop_design_jobs.submit_prop_design_sheet_job(one(api_key="own"), USER)
    assert not [step for step in world.order if step[0] == "spend"]


@pytest.mark.asyncio
async def test_a_batch_checks_once_for_every_billed_sheet_before_any_is_made(world):
    batch = PropDesignSheetBatchSubmitRequest(
        project_id="proj", jobs=[one(prop_id="a"), one(prop_id="b", api_key="own"), one(prop_id="c")]
    )
    await prop_design_jobs.submit_prop_design_sheet_batch(batch, USER)
    assert world.order == [("access", "proj"), ("spend", "rc3_image_draw", 2)]
    world.order.clear()
    world.created.clear()
    world.refuse_spend = True
    with pytest.raises(HTTPException):
        await prop_design_jobs.submit_prop_design_sheet_batch(batch, USER)
    assert world.created == []


@pytest.mark.asyncio
async def test_a_batch_on_another_users_project_is_refused(world):
    world.refuse_access = True
    batch = PropDesignSheetBatchSubmitRequest(project_id="proj", jobs=[one()])
    with pytest.raises(HTTPException) as caught:
        await prop_design_jobs.submit_prop_design_sheet_batch(batch, USER)
    assert caught.value.status_code == 403 and world.created == []


# --- the spend check for draws the page's own server makes (place sheets) --------------------------------------------


@pytest.mark.asyncio
async def test_spend_check_answers_allowed_or_the_same_402(monkeypatch):
    from app.api import rc3_spend
    from app.api.routes import credits
    from app.services import picture_price

    seen = []

    async def enforce_spend(uid, job_type, ctx=None):
        seen.append((uid, job_type, ctx))

    monkeypatch.setattr(rc3_spend, "enforce_spend", enforce_spend)
    body = credits.SpendCheckRequest(job_type="rc3_image_draw", count=2)
    assert await credits.check_spend(body, USER) == {"allowed": True}
    assert seen == [("u1", "rc3_image_draw", {"count": 2, "provider": picture_price.drawn_by(picture_price.PLACE)})]

    async def refused(uid, job_type, ctx=None):
        raise HTTPException(status_code=402, detail={"code": "no_credits", "message": "none"})

    monkeypatch.setattr(rc3_spend, "enforce_spend", refused)
    with pytest.raises(HTTPException) as caught:
        await credits.check_spend(body, USER)
    assert caught.value.status_code == 402


def test_spend_check_takes_only_the_page_servers_draws():
    from pydantic import ValidationError

    from app.api.routes import credits

    for bad in ({"job_type": "rc3_cut"}, {"job_type": "rc3_image_draw", "count": 0},
                {"job_type": "rc3_image_draw", "count": 21}, {"job_type": "rc3_image_draw", "extra": 1}):
        with pytest.raises(ValidationError):
            credits.SpendCheckRequest(**bad)


@pytest.mark.asyncio
async def test_the_balance_check_uses_who_draws_the_sheet(world, monkeypatch):
    """#1200: Seedream draws the flow's sheets; a sheet outside the flow stays on Gemini, the dearer one."""
    from app.providers.image import openai

    monkeypatch.setattr(openai, "drawing_provider",
                        lambda text_to_video=True, task="": "seedream" if text_to_video else "gemini")
    asked = []

    async def enforce_spend(uid, job_type, ctx=None):
        asked.append((ctx["count"], ctx["provider"]))

    monkeypatch.setattr(prop_design_jobs, "enforce_spend", enforce_spend)
    flow = one(prop_id="a", draw_flow="text_to_video")
    await prop_design_jobs.submit_prop_design_sheet_job(flow, USER)
    await prop_design_jobs.submit_prop_design_sheet_batch(
        PropDesignSheetBatchSubmitRequest(project_id="proj", jobs=[flow, one(prop_id="b")]), USER)
    assert asked == [(1, "seedream"), (2, "gemini")]
