"""Glossary handler x series place registry (#985): gate, fail open, rewrite before save."""

import copy
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import Settings
from app.models.job import JobDocument
from app.workers.handlers import id_converter_generation as h
from tests.test_id_converter_character_registry import REPORT, Wiring, entities

PLACE_REPORT = {"joins": [{"name": "카페", "from": "CAFE", "to": "DANANG_CAFE"}],
                "registered": [], "candidates": [], "skipped": []}


def wire(monkeypatch, *, place_gate: bool, series_id: str | None, place_resolve,
         char_gate: bool = False, char_resolve=None):
    w = Wiring(monkeypatch, gate=char_gate, series_id=series_id,
               resolve=char_resolve or AsyncMock(return_value=({}, REPORT)))
    w.places = MagicMock()
    w.places.resolve = place_resolve
    monkeypatch.setattr(h, "get_place_registry_service", lambda: w.places)
    monkeypatch.setattr(h.settings, "place_registry_enabled", place_gate, raising=False)
    return w


def test_gate_defaults_off_and_report_is_additive():
    assert Settings.model_fields["place_registry_enabled"].default is False
    assert JobDocument.model_fields["place_registry_report"].default is None


@pytest.mark.asyncio
@pytest.mark.parametrize("gate,series", [(False, "s1"), (True, None)])
async def test_gate_off_or_no_series_leaves_ids_alone(monkeypatch, gate, series):
    resolve = AsyncMock(return_value=({"L_CAFE": "L_DANANG_CAFE"}, PLACE_REPORT))
    w = wire(monkeypatch, place_gate=gate, series_id=series, place_resolve=resolve)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    resolve.assert_not_called()
    assert w.saved_ids() == w.chained_ids() == ["C_YOORA_PRESENT", "L_CAFE"]
    assert w.completed_kwargs()["place_registry_report"] is None


@pytest.mark.asyncio
async def test_gate_on_saved_and_chained_glossary_hold_rewritten_slugs(monkeypatch):
    resolve = AsyncMock(return_value=({"L_CAFE": "L_DANANG_CAFE"}, PLACE_REPORT))
    w = wire(monkeypatch, place_gate=True, series_id="s1", place_resolve=resolve)
    await h.process_glossary_analysis("job1")
    resolve.assert_awaited_once()
    assert resolve.await_args.args[:2] == ("s1", "p1")
    assert w.saved_ids() == w.chained_ids() == ["C_YOORA_PRESENT", "L_DANANG_CAFE"]
    kwargs = w.completed_kwargs()
    assert kwargs["place_registry_report"] == PLACE_REPORT
    assert kwargs["character_registry_report"] is None
    ids = [v["id"] for e in kwargs["glossary_result"] for v in e["variants"]]
    assert ids == ["C_YOORA_PRESENT", "L_DANANG_CAFE"]


@pytest.mark.asyncio
async def test_both_gates_characters_first_then_places(monkeypatch):
    order: list[str] = []

    async def char_resolve(_sid, _pid, ents):
        order.append("character")
        return {"C_YOORA_PRESENT": "C_YURA_PRESENT"}, REPORT

    async def place_resolve(_sid, _pid, ents):
        order.append("place")
        # sees the character rewrite already applied
        assert ents[0]["variants"][0]["id"] == "C_YURA_PRESENT"
        return {"L_CAFE": "L_DANANG_CAFE"}, PLACE_REPORT

    w = wire(monkeypatch, place_gate=True, char_gate=True, series_id="s1",
             place_resolve=place_resolve, char_resolve=char_resolve)
    await h.process_glossary_analysis("job1")
    assert order == ["character", "place"]
    assert w.saved_ids() == ["C_YURA_PRESENT", "L_DANANG_CAFE"]


@pytest.mark.asyncio
async def test_place_registry_error_fails_open(monkeypatch):
    original = copy.deepcopy(entities())
    resolve = AsyncMock(side_effect=RuntimeError("firestore down"))
    w = wire(monkeypatch, place_gate=True, series_id="s1", place_resolve=resolve)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    assert w.saved_ids() == w.chained_ids() == [v["id"] for e in original for v in e["variants"]]
    assert w.completed_kwargs()["place_registry_report"] == {"error": "RuntimeError"}
