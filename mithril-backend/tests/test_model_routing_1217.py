"""12-17 (OpenAI migration): ``app.core.model_routing`` picks provider, model and reasoning effort per task.

No network: every route is computed from a settings stand-in built on the real ``Settings`` (so the declared defaults,
which decide whether a legacy setting is "pinned", are the app's own)."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import model_routing as routing
from app.core.model_routing import (
    ASTRA,
    OWNER_MODELS,
    SOL,
    SUNBURST,
    TASKS,
    TERRA,
    route_for,
    route_for_call,
)


def _settings(**values):
    """A hermetic Settings: no .env file, no process env beyond what conftest pins, ``values`` on top."""
    base = {"ai_default_provider": "auto", "openai_api_key": "", "image_draw_provider": "auto"}
    return Settings.model_construct(**{**{k: f.default for k, f in Settings.model_fields.items()}, **base, **values})


@pytest.fixture
def use(monkeypatch):
    def _use(**values):
        settings = _settings(**values)
        monkeypatch.setattr(routing, "_settings", lambda: settings)
        return settings

    return _use


OWNER_TABLE = {
    "story_understanding": (SOL, "medium"),
    "story_adaptation": (SOL, "medium"),
    "narrative_analysis": (SOL, "medium"),
    "storyboard_writing": (SOL, "medium"),
    "direction_analysis": (ASTRA, "medium"),
    "story_reasoning": (ASTRA, "medium"),
    "visual_qa": (TERRA, "low"),
    "visual_qa_character": (TERRA, "low"),
    "visual_qa_location": (TERRA, "low"),
    "visual_qa_critical": (ASTRA, "medium"),
    "visual_qa_secondary": (SOL, "low"),
}


@pytest.mark.parametrize("task,expected", sorted(OWNER_TABLE.items()))
def test_auto_with_a_key_is_the_owner_mapping(use, task, expected):
    use(openai_api_key="sk-test-not-real")
    route = route_for(task)
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", *expected)


def test_every_task_on_openai_uses_one_of_the_owner_models(use):
    use(openai_api_key="sk-test-not-real")
    for task in TASKS:
        assert route_for(task).model in OWNER_MODELS, task
    assert all(route_for(t).model == SUNBURST for t in TASKS if t.endswith("_image"))
    assert all(route_for(t).reasoning_effort is None for t in TASKS if t.endswith("_image"))


def test_auto_without_a_key_is_todays_gemini(use):
    settings = use(openai_api_key="")
    assert route_for("story_adaptation").provider == "gemini"
    assert route_for("story_adaptation").model == settings.story_adaptation_llm_model
    assert route_for("narrative_analysis").model == settings.story_adaptation_reasoning_llm_model
    assert route_for("visual_qa").model == settings.rc3_visual_qa_model
    assert route_for("visual_qa_critical").model == settings.rc3_visual_qa_escalation_model
    assert route_for("story_adaptation").reasoning_effort is None  # Gemini has no effort
    assert route_for("keyframe_image").provider == "gemini"


def test_explicit_default_provider_wins_over_the_key(use):
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini")
    assert {route_for(t).provider for t in TASKS} == {"gemini"}


def test_a_bad_default_provider_raises(use):
    use(ai_default_provider="mistral")
    with pytest.raises(ValueError, match="AI_DEFAULT_PROVIDER"):
        route_for("story_adaptation")


def test_task_env_overrides_provider_model_and_effort(use):
    use(openai_api_key="sk-test-not-real", direction_analysis_provider="openai", direction_analysis_model=SOL,
        direction_analysis_reasoning_effort="high", story_adaptation_provider="gemini")
    route = route_for("direction_analysis")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", SOL, "high")
    assert route_for("story_adaptation").provider == "gemini"


def test_task_model_alone_applies_to_the_resolved_provider(use):
    use(openai_api_key="sk-test-not-real", story_adaptation_model=ASTRA)
    route = route_for("story_adaptation")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", ASTRA, "medium")


def test_a_bad_effort_raises_before_any_call(use):
    use(openai_api_key="sk-test-not-real", story_adaptation_reasoning_effort="none")  # Sol has no "none"
    with pytest.raises(ValueError):
        route_for("story_adaptation")
    use(openai_api_key="sk-test-not-real", visual_qa_reasoning_effort="none")  # Terra has
    assert route_for("visual_qa").reasoning_effort == "none"
    use(openai_api_key="sk-test-not-real", visual_qa_reasoning_effort="maximum")
    with pytest.raises(ValueError):
        route_for("visual_qa")


def test_check_reasoning_effort():
    assert routing.check_reasoning_effort(SOL, "xhigh") == "xhigh"
    assert routing.check_reasoning_effort(TERRA, "none") == "none"
    assert routing.check_reasoning_effort(SOL, None) is None
    with pytest.raises(ValueError):
        routing.check_reasoning_effort(ASTRA, "none")
    with pytest.raises(ValueError):
        routing.check_reasoning_effort(SOL, "minimal")


def test_a_pinned_legacy_setting_wins_over_auto(use):
    # An explicit non-default legacy pair keeps that task where the deploy put it.
    use(openai_api_key="sk-test-not-real", direction_analysis_llm_provider="anthropic")
    route = route_for("direction_analysis")
    assert route.provider == "anthropic" and route.reasoning_effort is None
    use(openai_api_key="sk-test-not-real", story_splitter_llm_model="gemini-pinned-model")
    route = route_for("story_splitting")
    assert (route.provider, route.model) == ("gemini", "gemini-pinned-model")
    # ... but the task's own setting still beats it.
    use(openai_api_key="sk-test-not-real", direction_analysis_llm_provider="anthropic",
        direction_analysis_provider="openai")
    assert route_for("direction_analysis").provider == "openai"


def test_the_legacy_picture_switch_pins_every_picture_task(use):
    use(openai_api_key="sk-test-not-real", image_draw_provider="gemini")
    assert {route_for(t).provider for t in TASKS if t.endswith("_image")} == {"gemini"}
    use(openai_api_key="", image_draw_provider="openai")
    assert route_for("keyframe_image").provider == "openai"


def test_vision_refuses_anthropic_and_pictures_refuse_text_only_providers(use):
    use(visual_qa_provider="anthropic")
    with pytest.raises(ValueError):
        route_for("visual_qa")
    use(keyframe_image_provider="anthropic")
    with pytest.raises(ValueError):
        route_for("keyframe_image")


def test_an_unknown_task_raises(use):
    use()
    with pytest.raises(ValueError):
        route_for("make_coffee")


def test_tasks_outside_the_owner_mapping_are_listed_and_cheap(use):
    use(openai_api_key="sk-test-not-real")
    assert routing.NEEDS_OWNER_CONFIRMATION <= set(TASKS)
    for task in routing.NEEDS_OWNER_CONFIRMATION:
        assert route_for(task).model == SOL, task


def test_route_for_call_keeps_gemini_when_the_default_is_gemini(use):
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini")
    route = route_for_call("judge", "gemini", "gemini-3.8-flash")
    assert (route.provider, route.model) == ("gemini", "gemini-3.8-flash")


def test_route_for_call_moves_a_default_gemini_call_under_auto(use):
    use(openai_api_key="sk-test-not-real")
    route = route_for_call("judge", "gemini", "gemini-3.8-flash")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", SOL, "low")


def test_route_for_call_keeps_a_pinned_call(use):
    use(openai_api_key="sk-test-not-real", hard_scene_llm_model="gemini-pinned")
    route = route_for_call("scene_tagging", "gemini", "gemini-pinned",
                           legacy=("hard_scene_llm_provider", "hard_scene_llm_model"))
    assert (route.provider, route.model) == ("gemini", "gemini-pinned")


def test_tests_route_to_gemini_whatever_the_env_file_says():
    import os

    assert os.environ["AI_DEFAULT_PROVIDER"] == "gemini"


def test_the_module_docstring_lists_every_task():
    for task in TASKS:
        assert task in routing.__doc__, task
