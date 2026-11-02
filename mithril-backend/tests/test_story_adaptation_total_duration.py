"""The model is not asked for a total duration; the handler fills it from the final clip total."""

import inspect

from app.prompts.story_adaptation import STORY_ADAPTATION_SCHEMA, build_story_adaptation_schema
from app.workers.handlers import story_adaptation_generation as handler


def test_schema_does_not_ask_the_model_for_a_total_duration():
    for schema in (STORY_ADAPTATION_SCHEMA, build_story_adaptation_schema(True, True)):
        assert "estimated_total_duration" not in schema["properties"]
        assert "estimated_total_duration" not in schema["required"]


def test_handler_sets_it_as_mm_ss_from_the_computed_total():
    src = inspect.getsource(handler)
    assert 'raw.get("estimated_total_duration"' not in src
    assert 'f"{total_seconds // 60:02d}:{total_seconds % 60:02d}"' in src
    assert src.index('result["estimatedTotalDuration"] =') > src.index("apply_clip_durations(result")
