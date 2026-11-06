"""Storyboard handler: glossary places numbered before the model, clips bound after (#985, gate 1)."""

import asyncio
import importlib
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.location_binding import previous_part_numbers
from app.models.job import JobDocument, JobStatus, JobType
from app.services.firestore import LocationRegistryService
from app.workers.handlers import storyboard_generation as _sg

ROWS = [
    {"id": "L_SUWAN_HOUSE", "name": "수완의 집", "description": "a"},
    {"id": "L_NARU_POLICE_BOX", "name": "나루 파출소", "description": "b"},
]


class _FakeRegistry:
    """In-memory stand-in running the real pure rules: `_apply` and `_reserve`."""

    def __init__(self, doc: dict | None = None):
        self.doc: dict = doc or {}
        self.reserve_calls = 0

    @property
    def slugs(self) -> dict:
        return self.doc.get("slugs", {})

    async def allocate(self, series_id, raw_keys):
        keys = [k for k in dict.fromkeys(raw_keys) if k and not k.isdigit()]
        if not series_id or not keys:
            return {}
        result, update = LocationRegistryService._apply(self.doc, keys)
        if update is not None:
            self.doc.update(update)
        return result

    async def reserve(self, series_id, count):
        self.reserve_calls += 1
        if not series_id or count <= 0:
            return []
        numbers, update = LocationRegistryService._reserve(self.doc, count)
        self.doc.update(update)
        return numbers


def _job(**kwargs) -> JobDocument:
    now = datetime.now(timezone.utc)
    defaults = dict(
        id=str(uuid.uuid4()),
        type=JobType.STORYBOARD,
        project_id="proj-985",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="",
        aspect_ratio="16:9",
        status=JobStatus.PENDING,
        created_at=now,
        updated_at=now,
        user_id="user-985",
        source_text="Some story text",
        clip_count=3,
        skip_rag=True,
        detected_locations=ROWS,
    )
    defaults.update(kwargs)
    return JobDocument(**defaults)


def _clip(tag: str, at: str, bg: str, prompt: str = "alley") -> dict:
    return {"story": tag, "imagePrompt": f"p-{tag}", "length": "8s", "accumulatedTime": at,
            "backgroundPrompt": prompt, "backgroundId": bg}


def _result(*bgs: str) -> dict:
    clips = [_clip(f"c{i}", f"00:{8 * (i + 1):02d}", bg, prompt=f"place {bg}") for i, bg in enumerate(bgs)]
    return {"scenes": [{"sceneTitle": "s0", "clips": clips}], "voicePrompts": [],
            "characterIdSummary": [], "genre": "drama"}


def _ids(result: dict) -> list[str]:
    return [c["backgroundId"] for s in result["scenes"] for c in s["clips"]]


def _run(monkeypatch, job: JobDocument, generated: list[dict], registry, gate: bool):
    """Run `process_storyboard`; return (generate mock, saved result, COMPLETED kwargs)."""
    svc = MagicMock()
    svc.get_job = AsyncMock(return_value=job)
    svc.get_character_ref_format = AsyncMock(return_value=None)
    svc.update_job = AsyncMock()
    svc.update_job_status = AsyncMock()
    svc.create_direction_analysis_job = AsyncMock(return_value=MagicMock(id="da-job"))

    usage = MagicMock(prompt_token_count=0, candidates_token_count=0, input_tokens=0, output_tokens=0)
    generate = AsyncMock(side_effect=[(r, usage) for r in generated])
    saved = AsyncMock()

    monkeypatch.setattr(_sg, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(_sg, "_generate_storyboard_with_gemini", generate)
    monkeypatch.setattr(_sg, "_save_storyboard", saved)
    monkeypatch.setattr(_sg, "check_cancellation", AsyncMock())
    monkeypatch.setattr(_sg, "get_location_registry_service", lambda: registry)
    monkeypatch.setattr(_sg, "load_series_video_guide", AsyncMock(return_value=None))
    monkeypatch.setattr(_sg.settings, "storyboard_location_binding_enabled", gate)
    monkeypatch.setattr("app.services.firestore.get_storyboard_service", lambda: MagicMock(save_storyboard_part=AsyncMock()))
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: MagicMock(record_credit=AsyncMock()))
    tasks = importlib.import_module("app.workers.tasks")
    monkeypatch.setattr(tasks.run_live_eval_job, "kiq", AsyncMock())
    monkeypatch.setattr(tasks.process_direction_analysis_job, "kiq", AsyncMock())

    out = asyncio.run(_sg.process_storyboard(job.id, custom_api_key="test-key"))
    assert out.get("status") == "completed", out
    completed = [c for c in svc.update_job_status.await_args_list if c.args[1] == JobStatus.COMPLETED][0]
    return generate, saved.await_args.args[1], completed.kwargs


def test_gate_off_calls_the_model_as_before_and_records_nothing(monkeypatch):
    registry = _FakeRegistry()
    generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1"), [_result("L_NARU_POLICE_BOX-1", "7-1", "7-2")], registry, gate=False
    )

    kwargs = generate.await_args.kwargs
    assert "bound_places" not in kwargs and "first_new_place_number" not in kwargs
    assert "location_binding" not in completed
    # today's numbering: glossary ids take their registry numbers, the model's own "7" keeps itself
    assert _ids(saved) == ["2-1", "7-1", "7-2"]
    assert registry.reserve_calls == 0


def test_gate_on_series_job_binds_to_registry_numbers(monkeypatch):
    registry = _FakeRegistry()
    generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1"),
        [_result("L_NARU_POLICE_BOX-1", "2-3", "9-1")], registry, gate=True,
    )

    kwargs = generate.await_args.kwargs
    assert [(p.glossary_id, p.number) for p in kwargs["bound_places"]] == [("L_SUWAN_HOUSE", 1), ("L_NARU_POLICE_BOX", 2)]
    assert kwargs["first_new_place_number"] == 3
    # glossary id -> its number, a listed number stays, the model's own "9" becomes a reserved number
    assert _ids(saved) == ["2-1", "2-3", "3-1"]
    assert completed["location_binding"] == {
        "glossary": 1, "previous_part": 0, "new": 1, "split": 0, "total": 2, "series": True,
    }
    assert registry.slugs == {"SUWAN_HOUSE": 1, "NARU_POLICE_BOX": 2}  # the new place has no slug
    assert registry.doc["nextNumber"] == 4


def test_gate_on_second_project_of_a_series_reuses_numbers_and_reserves_new_ones(monkeypatch):
    registry = _FakeRegistry({"slugs": {"NARU_POLICE_BOX": 5}, "nextNumber": 6})
    rows = [{"id": "L_NARU_POLICE_BOX", "name": "나루 파출소", "description": "b"},
            {"id": "L_ROOFTOP", "name": "옥상", "description": "c"}]
    generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1", detected_locations=rows),
        [_result("5-1", "6-2", "99-1")], registry, gate=True,
    )

    assert [(p.glossary_id, p.number) for p in generate.await_args.kwargs["bound_places"]] == [
        ("L_NARU_POLICE_BOX", 5), ("L_ROOFTOP", 6)]
    assert generate.await_args.kwargs["first_new_place_number"] == 7
    assert _ids(saved) == ["5-1", "6-2", "7-1"]
    assert completed["location_binding"]["glossary"] == 2


def test_gate_on_job_without_series_numbers_locally(monkeypatch):
    registry = _FakeRegistry()
    generate, saved, completed = _run(
        monkeypatch, _job(), [_result("L_SUWAN_HOUSE-4", "8-1", "8-2", "9-1")], registry, gate=True,
    )

    assert generate.await_args.kwargs["first_new_place_number"] == 3
    assert _ids(saved) == ["1-4", "3-1", "3-2", "4-1"]
    assert completed["location_binding"]["series"] is False
    assert registry.doc == {}  # nothing written for a job without a series


def test_gate_on_without_a_glossary_keeps_todays_path(monkeypatch):
    registry = _FakeRegistry()
    generate, _saved, completed = _run(
        monkeypatch, _job(series_id="series-1", detected_locations=None), [_result("1-1", "2-1")], registry, gate=True,
    )

    assert "bound_places" not in generate.await_args.kwargs
    assert "location_binding" not in completed


def test_gate_on_previous_part_numbers_count_as_known(monkeypatch):
    registry = _FakeRegistry({"slugs": {"SUWAN_HOUSE": 1, "NARU_POLICE_BOX": 2}, "nextNumber": 11})
    ctx = {"background_registry": {"9": "a lane", "10": "a market"}}
    generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1", prev_part_context=ctx, part_index=1),
        [_result("9-1", "10-2", "1-1", "12-1")], registry, gate=True,
    )

    assert generate.await_args.kwargs["first_new_place_number"] == 11
    assert _ids(saved)[:3] == ["9-1", "10-2", "1-1"]
    assert completed["location_binding"]["previous_part"] == 2
    assert completed["location_binding"]["new"] == 1


def test_gate_on_conflict_split_gets_a_reserved_number(monkeypatch):
    registry = _FakeRegistry()
    _generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1"), [_result("1-1", "__NEW_SPLIT1-2")], registry, gate=True,
    )

    assert _ids(saved) == ["1-1", "3-2"]
    assert completed["location_binding"]["split"] == 1
    assert not any("SPLIT" in slug for slug in registry.slugs)


def test_gate_on_batched_job_binds_once_and_merges(monkeypatch):
    registry = _FakeRegistry()
    panels = "".join(f"[PANEL {i:03d}] text\n" for i in range(_sg.BATCH_SIZE + 1))
    generate, saved, completed = _run(
        monkeypatch, _job(series_id="series-1", source_text=panels, clip_count=2),
        [_result("L_SUWAN_HOUSE-1", "5-1"), _result("2-1", "5-2")], registry, gate=True,
    )

    assert generate.await_count == 2  # one generation per batch, no extra call (NFR1)
    first, second = (c.kwargs for c in generate.await_args_list)
    assert first["bound_places"] == second["bound_places"]
    assert first["first_new_place_number"] == second["first_new_place_number"] == 3
    # the model's "5" is one new place across both batches: one reserved number
    assert _ids(saved) == ["1-1", "3-1", "2-1", "3-2"]
    assert completed["location_binding"]["new"] == 1


def test_split_keys_stay_distinct_across_batches():
    batch1 = _result("__NEW_SPLIT1-1", "__NEW_SPLIT2-3")
    batch2 = _result("__NEW_SPLIT1-2")
    merged = _sg._merge_batch_results([batch1, batch2])
    assert _ids(merged) == ["__NEW_SPLIT1-1", "__NEW_SPLIT2-3", "__NEW_SPLIT3-2"]


def test_batch_offset_ignores_clips_without_split_keys():
    batch1 = _result("1-1", "__NEW_SPLIT1-1")
    batch2 = _result("2-1")
    assert _ids(_sg._merge_batch_results([batch1, batch2])) == ["1-1", "__NEW_SPLIT1-1", "2-1"]


def test_previous_part_numbers_reads_numeric_keys_only():
    ctx = {"background_registry": {"9": "x", "L_OLD": "y", "10": "z"}}
    assert previous_part_numbers(ctx) == {9, 10}
    assert previous_part_numbers(None) == set()
    assert previous_part_numbers({}) == set()


def test_provenance_names_the_template_used():
    binding = MagicMock()
    assert _sg._free_form_prompt_version(binding) == "v1"
    assert _sg._free_form_prompt_version(None) == "v12"


@pytest.mark.parametrize("flag", [False, True])
def test_trailer_jobs_are_never_bound(monkeypatch, flag):
    monkeypatch.setattr(_sg.settings, "storyboard_location_binding_enabled", flag)
    job = _job(series_id="series-1", is_trailer_mode=True, selected_trailer_script="1. line")
    assert asyncio.run(_sg._prepare_location_binding(job)) is None
