"""Glossary handler x series character registry (#984): gate, fail open, rewrite before save."""

import copy
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.character_registry import apply_rewrites
from app.models.job import JobStatus
from app.workers.handlers import id_converter_generation as h


def entities() -> list[dict]:
    return [
        {"name": "유라", "type": "CHARACTER", "role": "main",
         "variants": [{"id": "C_YOORA_PRESENT", "description": "d"}]},
        {"name": "카페", "type": "LOCATION", "role": "extra",
         "variants": [{"id": "L_CAFE", "description": "d"}]},
    ]


def test_apply_rewrites_in_place():
    data = entities()
    assert apply_rewrites(data, {"C_YOORA_PRESENT": "C_YURA_PRESENT"}) == 1
    assert data[0]["variants"][0]["id"] == "C_YURA_PRESENT"
    assert data[1]["variants"][0]["id"] == "L_CAFE"


class Wiring:
    def __init__(self, monkeypatch, *, gate: bool, series_id: str | None, resolve):
        now = datetime.now(UTC)
        self.job = SimpleNamespace(
            id="job1", project_id="p1", series_id=series_id, status=JobStatus.PENDING,
            user_id="u", file_uri=None, source_key=None, original_text="text",
            type=SimpleNamespace(value="id_converter_glossary"),
            created_at=now, updated_at=now,
        )
        self.queue = MagicMock()
        self.queue.get_job = AsyncMock(return_value=self.job)
        self.queue.update_job = AsyncMock()
        self.queue.update_job_status = AsyncMock()
        self.converter = MagicMock()
        self.converter.update_glossary = AsyncMock()
        self.registry = MagicMock()
        self.registry.resolve = resolve
        self.chained = AsyncMock()
        monkeypatch.setattr(h, "get_job_queue_service", lambda: self.queue)
        monkeypatch.setattr(h, "get_id_converter_service", lambda: self.converter)
        monkeypatch.setattr(h, "get_character_registry_service", lambda: self.registry)
        monkeypatch.setattr(h, "bind_job_context", lambda _job: None)
        monkeypatch.setattr(h, "_get_api_key", lambda *_a: "key")
        monkeypatch.setattr(h, "check_cancellation", AsyncMock())
        monkeypatch.setattr(h, "_load_source_text", AsyncMock(return_value="text"))
        monkeypatch.setattr(h, "_is_first_conversion", AsyncMock(return_value=False))
        monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
        monkeypatch.setattr(h, "_analyze_glossary_with_gemini",
                            AsyncMock(side_effect=lambda *a, **k: (entities(), MagicMock())))
        monkeypatch.setattr(h, "_chain_batch_conversion", self.chained)
        monkeypatch.setattr(h.settings, "character_registry_enabled", gate, raising=False)
        # S3-006: the handler reads the project's type. A project with no type (not RC3) runs as before, and no
        # test reaches a real Firestore.
        self.runs = MagicMock()
        self.runs.get_project = AsyncMock(return_value={})
        monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: self.runs)
        # The job's credit record too: its service would build a real Firestore client (S3-006 review RV-4).
        monkeypatch.setattr("app.services.credits.get_credits_service",
                            lambda: MagicMock(record_credit=AsyncMock()))
        # Phase 0 P0C-SW-2: the job's series is used only while its user may use it. Here every series is owned by the
        # job's user ("u"); ``test_p0c_sw2_job_series.py`` tests the refusals.
        self.series_owner = "u"

        async def series_owner(series_id):
            return self.series_owner

        monkeypatch.setattr("app.api.rc3_access.get_rc3_run_service",
                            lambda: SimpleNamespace(series_owner=series_owner))

    def completed_kwargs(self) -> dict:
        call = next(c for c in self.queue.update_job_status.call_args_list
                    if c.args[1] == JobStatus.COMPLETED)
        return call.kwargs

    def saved_ids(self) -> list[str]:
        return [v["id"] for e in self.converter.update_glossary.call_args.kwargs["glossary"]
                for v in e["variants"]]

    def chained_ids(self) -> list[str]:
        return [v["id"] for e in self.chained.call_args.args[1] for v in e["variants"]]


REPORT = {"joins": [{"name": "유라", "from": "YOORA", "to": "YURA"}], "registered": [],
          "candidates": [], "skipped": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("gate,series", [(False, "s1"), (True, None)])
async def test_gate_off_or_no_series_leaves_ids_alone(monkeypatch, gate, series):
    resolve = AsyncMock(return_value=({"C_YOORA_PRESENT": "C_YURA_PRESENT"}, REPORT))
    w = Wiring(monkeypatch, gate=gate, series_id=series, resolve=resolve)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    resolve.assert_not_called()
    assert w.saved_ids() == w.chained_ids() == ["C_YOORA_PRESENT", "L_CAFE"]
    assert w.completed_kwargs()["character_registry_report"] is None


@pytest.mark.asyncio
async def test_gate_on_saved_and_chained_glossary_hold_rewritten_ids(monkeypatch):
    resolve = AsyncMock(return_value=({"C_YOORA_PRESENT": "C_YURA_PRESENT"}, REPORT))
    w = Wiring(monkeypatch, gate=True, series_id="s1", resolve=resolve)
    await h.process_glossary_analysis("job1")
    resolve.assert_awaited_once()
    assert resolve.await_args.args[:2] == ("s1", "p1")
    assert w.saved_ids() == w.chained_ids() == ["C_YURA_PRESENT", "L_CAFE"]
    assert w.completed_kwargs()["character_registry_report"] == REPORT
    # glossary_result on the job doc carries the same rewritten IDs
    ids = [v["id"] for e in w.completed_kwargs()["glossary_result"] for v in e["variants"]]
    assert ids == ["C_YURA_PRESENT", "L_CAFE"]


@pytest.mark.asyncio
async def test_registry_error_fails_open(monkeypatch):
    original = copy.deepcopy(entities())
    resolve = AsyncMock(side_effect=RuntimeError("firestore down"))
    w = Wiring(monkeypatch, gate=True, series_id="s1", resolve=resolve)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    assert w.saved_ids() == w.chained_ids() == [v["id"] for e in original for v in e["variants"]]
    assert w.completed_kwargs()["character_registry_report"] == {"error": "RuntimeError"}
