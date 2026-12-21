"""12-17 (OpenAI migration): ``app.core.model_routing`` picks provider, model and reasoning effort per task.

No network: every route is computed from a settings stand-in built on the real ``Settings`` (so the declared defaults,
which decide whether a legacy setting is "pinned", are the app's own)."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import model_routing as routing
from app.core.model_routing import (
    ASTRA,
    NEON,
    OWNER_MODELS,
    SOL,
    SUNBURST,
    TASKS,
    TERRA,
    route_for,
    route_for_call,
    route_on,
)


def _settings(**values):
    """A hermetic Settings: no .env file, no process env beyond what conftest pins, ``values`` on top. Only ``values``
    count as set explicitly (``model_fields_set``), as they would from the environment."""
    base = {"ai_default_provider": "auto", "openai_api_key": "", "image_draw_provider": "auto"}
    return Settings.model_construct(_fields_set=set(values),
                                    **{**{k: f.default for k, f in Settings.model_fields.items()}, **base, **values})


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
    "visual_qa": (TERRA, "low"),
    "visual_qa_character": (TERRA, "low"),
    "visual_qa_location": (TERRA, "low"),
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
    assert route_for("visual_qa_critical").model == NEON  # fixed (12-18), not the escalation setting's model
    assert route_for("story_adaptation").reasoning_effort is None  # Gemini has no effort
    assert route_for("keyframe_image").provider == "gemini"


def test_explicit_default_provider_wins_over_the_key(use):
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini")
    assert {route_for(t).provider for t in TASKS} == {"gemini"}


# --- 12-18: Direction, Story Reasoning and Critical Visual QA are fixed on Gemini 4 Neon --------------------------------

FIXED = ("direction_analysis", "story_reasoning", "visual_qa_critical")


@pytest.mark.parametrize("task", FIXED)
@pytest.mark.parametrize("env", [
    {"openai_api_key": "sk-test-not-real"},
    {"openai_api_key": ""},
    {"openai_api_key": "sk-test-not-real", "ai_default_provider": "openai"},
    {"openai_api_key": "sk-test-not-real", "ai_default_provider": "anthropic"},
    {"openai_api_key": "sk-test-not-real", "direction_analysis_llm_provider": "openai",
     "direction_analysis_llm_model": "gpt-6.3-astra"},
    {"direction_analysis_llm_provider": "gemini", "direction_analysis_llm_model": "gemini-3.8-flash",
     "rc3_visual_qa_escalation_model": "gemini-4-hydrogen"},
])
def test_the_high_reasoning_tasks_always_run_on_neon(use, task, env):
    use(**env)
    expected = ("gemini", NEON, None)
    for route in (route_for(task), route_on(task, "openai"), route_for_call(task, "gemini", "gemini-3.8-flash"),
                  route_for_call(task, "openai", ASTRA, legacy=("direction_analysis_llm_provider",))):
        assert (route.provider, route.model, route.reasoning_effort) == expected, task


@pytest.mark.parametrize("task", FIXED)
def test_no_other_model_or_provider_can_be_set_for_a_fixed_task(use, task):
    for env in ({f"{task}_model": "gemini-4-hydrogen"}, {f"{task}_model": "gemini-3.8-flash"},
                {f"{task}_model": ASTRA}, {f"{task}_provider": "openai"}, {f"{task}_provider": "anthropic"}):
        use(openai_api_key="sk-test-not-real", **env)
        with pytest.raises(ValueError, match="always runs on"):
            route_for(task)
    use(**{f"{task}_provider": "gemini", f"{task}_model": NEON})
    assert route_for(task).model == NEON


def test_no_active_task_routes_to_astra(use):
    for env in ({"openai_api_key": "sk-test-not-real"}, {"openai_api_key": ""}, {"ai_default_provider": "openai"}):
        use(**env)
        assert all(route_for(t).model != ASTRA for t in TASKS)
    assert ASTRA not in OWNER_MODELS and NEON in OWNER_MODELS
    assert routing.FIXED_ROUTES == {t: ("gemini", NEON) for t in FIXED}


def test_a_bad_default_provider_raises(use):
    use(ai_default_provider="mistral")
    with pytest.raises(ValueError, match="AI_DEFAULT_PROVIDER"):
        route_for("story_adaptation")


def test_task_env_overrides_provider_model_and_effort(use):
    use(openai_api_key="sk-test-not-real", storyboard_writing_provider="openai", storyboard_writing_model=TERRA,
        storyboard_writing_reasoning_effort="high", story_adaptation_provider="gemini")
    route = route_for("storyboard_writing")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", TERRA, "high")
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
    use(openai_api_key="sk-test-not-real", storyboard_llm_provider="anthropic")
    route = route_for("storyboard_writing")
    assert route.provider == "anthropic" and route.reasoning_effort is None
    use(openai_api_key="sk-test-not-real", story_splitter_llm_model="gemini-pinned-model")
    route = route_for("story_splitting")
    assert (route.provider, route.model) == ("gemini", "gemini-pinned-model")
    # ... but the task's own setting still beats it.
    use(openai_api_key="sk-test-not-real", storyboard_llm_provider="anthropic",
        storyboard_writing_provider="openai")
    assert route_for("storyboard_writing").provider == "openai"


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


# --- round 2 (review of 1562fb8b5..9ccded175) ----------------------------------------------------------------------


def test_anthropic_default_moves_text_only_pictures_and_vision_follow_the_key(use):
    use(openai_api_key="sk-test-not-real", ai_default_provider="anthropic")
    assert route_for("story_adaptation").provider == "anthropic"
    assert route_for("visual_qa").provider == "openai" and route_for("keyframe_image").provider == "openai"
    assert route_for_call("visual_qa_character", "gemini", "gemini-3.5-flash-lite").provider == "openai"
    use(openai_api_key="", ai_default_provider="anthropic")
    assert route_for("visual_qa").provider == "gemini" and route_for("keyframe_image").provider == "gemini"


def test_the_default_provider_is_checked_when_settings_load(monkeypatch):
    monkeypatch.setenv("AI_DEFAULT_PROVIDER", "OpenAI")
    assert Settings(_env_file=None).ai_default_provider == "openai"
    monkeypatch.setenv("AI_DEFAULT_PROVIDER", "mistral")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


STORYBOARD_DERIVE = ("storyboard_derive_llm_provider", "storyboard_derive_llm_model")


def test_another_groups_pin_never_moves_a_call(use):
    # STORYBOARD_LLM_PROVIDER pins the storyboard handler, not the derive stage or i2v (same task, other settings).
    use(ai_default_provider="gemini", storyboard_llm_provider="openai")
    assert route_for("storyboard_writing").provider == "openai"  # the handler that owns the pin
    derive = route_for_call("storyboard_writing", "gemini", "gemini-3.5-flash-lite", legacy=STORYBOARD_DERIVE)
    assert (derive.provider, derive.model) == ("gemini", "gemini-3.5-flash-lite")
    i2v = route_for_call("storyboard_writing", "gemini", "gemini-3.5-flash-lite",
                         legacy=("story_adaptation_llm_provider", "story_adaptation_reasoning_llm_model"))
    assert (i2v.provider, i2v.model) == ("gemini", "gemini-3.5-flash-lite")


def test_a_per_job_openai_choice_uses_the_stages_own_pins(use):
    from app.core.llm_stage_selection import resolve_stage_route

    use(storyboard_llm_provider="openai", storyboard_llm_model="gpt-4.1")
    assert resolve_stage_route("storyboard", "gemini", "g", "openai").model == "gpt-4.1"
    assert resolve_stage_route("storyboard_derive", "gemini", "g", "openai").model == SOL


def test_a_task_model_alone_picks_its_provider(use):
    use(openai_api_key="sk-test-not-real", story_adaptation_model="claude-sonnet-5-5")
    assert (route_for("story_adaptation").provider, route_for("story_adaptation").model) == (
        "anthropic", "claude-sonnet-5-5")
    use(openai_api_key="sk-test-not-real", visual_qa_model="gemini-3.8-flash")
    route = route_for_call("visual_qa", "gemini", "gemini-3.5-flash-lite")
    assert (route.provider, route.model, route.reasoning_effort) == ("gemini", "gemini-3.8-flash", None)
    use(openai_api_key="", keyframe_image_model=SUNBURST)
    assert route_for("keyframe_image").provider == "openai"


def test_a_task_model_of_another_provider_is_a_configuration_error(use):
    use(story_adaptation_provider="openai", story_adaptation_model="gemini-3.8-flash")
    with pytest.raises(ValueError, match="gemini model"):
        route_for("story_adaptation")
    with pytest.raises(ValueError):
        route_for_call("story_adaptation", "gemini", "gemini-3.8-flash")


def test_a_legacy_value_set_explicitly_pins_even_when_it_equals_the_default(use, monkeypatch):
    use(openai_api_key="sk-test-not-real", story_adaptation_llm_provider="gemini")
    route = route_for("story_adaptation")
    assert (route.provider, route.model) == ("gemini", Settings.model_fields["story_adaptation_llm_model"].default)
    call = route_for_call("story_adaptation", "gemini", "gemini-3.8-flash",
                          legacy=("story_adaptation_llm_provider", "story_adaptation_llm_model"))
    assert call.provider == "gemini"
    # The same from the environment: an env value counts as set explicitly.
    monkeypatch.setenv("STORY_ADAPTATION_LLM_PROVIDER", "gemini")
    assert routing._pinned(Settings(_env_file=None), ("story_adaptation_llm_provider",))
    monkeypatch.delenv("STORY_ADAPTATION_LLM_PROVIDER")
    assert not routing._pinned(Settings(_env_file=None), ("story_adaptation_llm_provider",))
    monkeypatch.setenv("IMAGE_DRAW_PROVIDER", "auto")  # "auto" never pins
    assert not routing._pinned(Settings(_env_file=None), ("image_draw_provider",))


def test_picture_order_matches_the_frontend(use):
    # <TASK>_PROVIDER > IMAGE_DRAW_PROVIDER (unless auto) > AI_DEFAULT_PROVIDER (when accepted) > auto.
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini")
    assert route_for("keyframe_image").provider == "gemini"  # the master switch, intended
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini", image_draw_provider="openai")
    assert route_for("keyframe_image").provider == "openai"
    use(openai_api_key="sk-test-not-real", image_draw_provider="openai", keyframe_image_provider="gemini")
    assert route_for("keyframe_image").provider == "gemini"
    use(openai_api_key="sk-test-not-real", keyframe_image_provider="auto", image_draw_provider="gemini")
    assert route_for("keyframe_image").provider == "gemini"  # "auto" falls through
    use(openai_api_key="sk-test-not-real")
    assert route_for("keyframe_image").provider == "openai"


def test_a_pinned_openai_provider_beside_a_gemini_model_gets_the_tasks_openai_model(use):
    use(story_adaptation_llm_provider="openai")  # story_adaptation_llm_model is still its Gemini default
    route = route_for("story_adaptation")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", SOL, "medium")
    use(story_adaptation_llm_provider="openai", story_adaptation_llm_model="gpt-4.1")
    route = route_for("story_adaptation")
    assert (route.provider, route.model, route.reasoning_effort) == ("openai", "gpt-4.1", None)


def test_an_explicit_effort_for_a_model_outside_the_table_is_refused(use):
    use(story_adaptation_provider="openai", story_adaptation_model="gpt-4.1",
        story_adaptation_reasoning_effort="low")
    with pytest.raises(ValueError, match="not known to accept"):
        route_for("story_adaptation")
    with pytest.raises(ValueError):
        routing.check_reasoning_effort("gpt-4o", "low")


# --- 12-17 night: a legacy provider setting of "auto" hands the task to routing ------------------------------------------
# Found on the proof stack: a deploy env with DIRECTION_ANALYSIS_LLM_PROVIDER=auto next to an explicit
# DIRECTION_ANALYSIS_LLM_MODEL=gemini-3.8-flash made route_for raise "provider 'auto' is not one of ...".


def test_a_legacy_provider_of_auto_with_an_explicit_gemini_model_routes_by_the_default(use):
    use(openai_api_key="sk-test-not-real", storyboard_llm_provider="auto",
        storyboard_llm_model="gemini-3.8-flash")
    assert (route_for("storyboard_writing").provider, route_for("storyboard_writing").model) == ("openai", SOL)
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini", storyboard_llm_provider="auto",
        storyboard_llm_model="gemini-3.8-flash")
    assert (route_for("storyboard_writing").provider, route_for("storyboard_writing").model) == (
        "gemini", "gemini-3.8-flash")


def test_route_for_call_treats_a_call_site_provider_of_auto_as_todays_unpinned_call(use):
    use(openai_api_key="sk-test-not-real", story_splitter_llm_provider="auto", story_splitter_llm_model="gemini-3.8-flash")
    route = route_for_call("story_splitting", "auto", "gemini-3.8-flash",
                           legacy=("story_splitter_llm_provider", "story_splitter_llm_model"))
    assert (route.provider, route.model) == ("openai", SOL)
    use(ai_default_provider="gemini", story_splitter_llm_provider="auto", story_splitter_llm_model="gemini-3.8-flash")
    route = route_for_call("story_splitting", "auto", "gemini-3.8-flash",
                           legacy=("story_splitter_llm_provider", "story_splitter_llm_model"))
    assert (route.provider, route.model) == ("gemini", "gemini-3.8-flash")


def test_an_explicit_gemini_legacy_provider_still_pins(use):
    # Unchanged: an explicit "gemini" keeps the task on Gemini under auto (deploys opt in by removing the line or "auto").
    use(openai_api_key="sk-test-not-real", storyboard_llm_provider="gemini",
        storyboard_llm_model="gemini-3.8-flash")
    assert (route_for("storyboard_writing").provider, route_for("storyboard_writing").model) == (
        "gemini", "gemini-3.8-flash")
