"""Step 6 check (2026-12-18): the cost limit of a video plan that exists can be changed, so a stopped plan can go on."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import rc3_video_request_jobs as routes
from app.models.job import Rc3PlanBudgetRequest


def body(budget):
    return {"project_id": "p", "run_id": "r", "direction_id": "d", "storyboard_id": "s", "plan_id": "plan",
            "budget_usd": budget}


class Runs:
    def __init__(self, plan):
        self.plan, self.writes = plan, []

    async def get_video_plan(self, *ids):
        return self.plan

    async def update_video_plan(self, *args):
        self.writes.append(args)


@pytest.fixture
def allowed(monkeypatch):
    async def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(routes, "require_project_access", ok)
    monkeypatch.setattr(routes, "require_series_of_project_access", ok)


@pytest.mark.asyncio
async def test_the_limit_alone_changes_and_who_changed_it_is_kept(monkeypatch, allowed):
    runs = Runs({"status": "ready", "budgetUsd": 15.0})
    monkeypatch.setattr(routes, "get_rc3_run_service", lambda: runs)
    answer = await routes.save_rc3_plan_budget(Rc3PlanBudgetRequest(**body(19)), SimpleNamespace(uid="u"))
    assert answer == {"saved": True, "budget_usd": 19}
    [(*ids, fields)] = runs.writes
    assert ids == ["p", "r", "d", "s", "plan"]
    assert set(fields) == {"budgetUsd", "budgetChange"}
    assert fields["budgetUsd"] == 19
    change = fields["budgetChange"]
    assert (change["from"], change["to"], change["by"]) == (15.0, 19, "u")
    assert change["at"]


@pytest.mark.asyncio
async def test_a_plan_that_is_gone_is_404_and_nothing_is_written(monkeypatch, allowed):
    runs = Runs(None)
    monkeypatch.setattr(routes, "get_rc3_run_service", lambda: runs)
    with pytest.raises(HTTPException) as caught:
        await routes.save_rc3_plan_budget(Rc3PlanBudgetRequest(**body(19)), SimpleNamespace(uid="u"))
    assert caught.value.status_code == 404
    assert runs.writes == []


@pytest.mark.parametrize("bad", [0, -1, float("inf"), float("nan"), 10_001])
def test_only_a_real_amount_is_a_limit(bad):
    with pytest.raises(ValidationError):
        Rc3PlanBudgetRequest(**body(bad))
