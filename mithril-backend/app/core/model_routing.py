"""Model routing: which provider, model and reasoning effort answer each AI task (CONTRACTS §1, 2026-12-17).

The owner's mapping (MODEL_MAPPING_OWNER.md) is the default whenever a task runs on OpenAI. Gemini stays the
choice the environment can make, with today's models. Nothing here fails over from one provider to the other:
a task runs on the provider it resolves to, or the call fails (a silent switch would substitute a model and
could pay twice).

Default table (OpenAI column = the owner's models; Gemini column = today's model, read from the named setting):

| task                  | kind   | OpenAI model           | effort | Gemini model (today)                        | legacy pin (wins when non-default)                                    |
|-----------------------|--------|------------------------|--------|---------------------------------------------|-----------------------------------------------------------------------|
| story_understanding   | text   | gpt-6.2-sol            | medium | story_adaptation_llm_model                  | story_adaptation_llm_provider / _model                                |
| story_adaptation      | text   | gpt-6.2-sol            | medium | story_adaptation_llm_model                  | story_adaptation_llm_provider / _model                                |
| narrative_analysis    | text   | gpt-6.2-sol            | medium | story_adaptation_reasoning_llm_model        | story_adaptation_llm_provider / story_adaptation_reasoning_llm_model  |
| storyboard_writing    | text   | gpt-6.2-sol            | medium | storyboard_llm_model                        | storyboard_llm_provider / _model                                      |
| direction_analysis    | text   | gpt-6.3-astra          | medium | direction_analysis_llm_model                | direction_analysis_llm_provider / _model                              |
| story_reasoning       | text   | gpt-6.3-astra          | medium | gemini-3.8-flash                            | -                                                                     |
| visual_qa             | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_character   | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_location    | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_critical    | vision | gpt-6.3-astra          | medium | rc3_visual_qa_escalation_model              | -                                                                     |
| visual_qa_secondary   | vision | gpt-6.2-sol            | low    | rc3_visual_qa_model                         | -                                                                     |
| keyframe_image        | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider ("openai"/"gemini")                               |
| character_sheet_image | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| location_image        | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| prop_image            | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| background_image      | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| thumbnail_image       | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| final_asset_image     | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider                                                   |
| id_conversion *       | text   | gpt-6.2-sol            | low    | id_converter_llm_model                      | id_converter_llm_provider / _model                                    |
| story_splitting *     | text   | gpt-6.2-sol            | low    | story_splitter_llm_model                    | story_splitter_llm_provider / _model                                  |
| content_review *      | text   | gpt-6.2-sol            | medium | rc3_semantic_review_llm_model               | rc3_semantic_review_llm_provider / _model                             |
| judge *               | text   | gpt-6.2-sol            | low    | gemini-3.8-flash                            | -                                                                     |
| series_guide *        | text   | gpt-6.2-sol            | low    | story_adaptation_reasoning_llm_model        | story_adaptation_llm_provider / story_adaptation_reasoning_llm_model  |
| scene_tagging *       | text   | gpt-6.2-sol            | low    | hard_scene_llm_model                        | hard_scene_llm_provider / _model                                      |

``*`` = not in the owner's mapping: the closest owner model, the cheaper one that does the job (Sol for text, Terra
for vision), pending the owner's confirmation. No task ever defaults to a model outside the owner's four.

How a task resolves (``route_for``):

- provider: ``<TASK>_PROVIDER`` > the legacy pin when it is set to a non-default value > for pictures a non-"auto"
  ``IMAGE_DRAW_PROVIDER`` > ``AI_DEFAULT_PROVIDER`` ("auto" = OpenAI when ``OPENAI_API_KEY`` is set, else Gemini).
- model: ``<TASK>_MODEL`` (whatever the provider) > the legacy model setting when the provider is the legacy one
  (so Gemini keeps today's model) > the provider's default above (Anthropic: ``claude-sonnet-5-5``).
- effort: OpenAI only. ``<TASK>_REASONING_EFFORT`` > the default above, checked against what the model accepts
  (``ALLOWED_REASONING_EFFORTS``, the 12-17 live probe); a value it refuses raises here, before any call. A model the
  table does not know gets no default effort.

``route_for_call`` is the form a call site uses when its code already picks a ``(provider, model)`` (its Gemini
default, a per-job choice or an explicit setting): only a call that would run on the Gemini default moves, so with
``AI_DEFAULT_PROVIDER=gemini`` every call is exactly what it was.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.image_models import GEMINI_IMAGE_PRO_MODEL, OPENAI_IMAGE_MODEL

SOL = "gpt-6.2-sol"
ASTRA = "gpt-6.3-astra"
TERRA = "gpt-6.1-terra"
SUNBURST = OPENAI_IMAGE_MODEL
OWNER_MODELS = frozenset({SOL, ASTRA, TERRA, SUNBURST})
ANTHROPIC_DEFAULT_MODEL = "claude-sonnet-5-5"

PROVIDERS = frozenset({"openai", "gemini", "anthropic"})
IMAGE_PROVIDERS = frozenset({"openai", "gemini"})

# API_PROBE.md (12-17): what each model's Chat Completions endpoint accepts. "max" is in the docs but refused by the
# endpoint, so xhigh is the top; Sol and Astra refuse "none".
ALLOWED_REASONING_EFFORTS: dict[str, frozenset[str]] = {
    SOL: frozenset({"low", "medium", "high", "xhigh"}),
    ASTRA: frozenset({"low", "medium", "high", "xhigh"}),
    TERRA: frozenset({"none", "low", "medium", "high", "xhigh"}),
}


@dataclass(frozen=True)
class Route:
    task: str  # canonical task id
    provider: str  # "openai" | "gemini" | "anthropic"
    model: str
    reasoning_effort: str | None  # None for Gemini, or for a model without the setting
    max_output_tokens: int | None


@dataclass(frozen=True)
class _Spec:
    kind: str  # "text" | "vision" | "image"
    openai_model: str
    effort: str | None
    gemini_model: str  # a Settings attribute name, or a literal model id when ``gemini_literal``
    gemini_literal: bool = False
    legacy_provider: str | None = None  # Settings attribute of an explicit pin (``*_llm_provider``)
    legacy_model: str | None = None  # Settings attribute of the pinned model (``*_llm_model``)


def _text(openai_model: str, effort: str, gemini: str, *, literal: bool = False,
          legacy: tuple[str, str] | None = None) -> _Spec:
    provider, model = legacy or (None, None)
    return _Spec("text", openai_model, effort, gemini, literal, provider, model)


def _vision(openai_model: str, effort: str, gemini_attr: str) -> _Spec:
    return _Spec("vision", openai_model, effort, gemini_attr)


_IMAGE = _Spec("image", SUNBURST, None, GEMINI_IMAGE_PRO_MODEL, True, "image_draw_provider", None)

_STORY = ("story_adaptation_llm_provider", "story_adaptation_llm_model")
_STORY_REASONING = ("story_adaptation_llm_provider", "story_adaptation_reasoning_llm_model")

TASKS: dict[str, _Spec] = {
    # the owner's mapping
    "story_understanding": _text(SOL, "medium", "story_adaptation_llm_model", legacy=_STORY),
    "story_adaptation": _text(SOL, "medium", "story_adaptation_llm_model", legacy=_STORY),
    "narrative_analysis": _text(SOL, "medium", "story_adaptation_reasoning_llm_model", legacy=_STORY_REASONING),
    "storyboard_writing": _text(SOL, "medium", "storyboard_llm_model",
                                legacy=("storyboard_llm_provider", "storyboard_llm_model")),
    "direction_analysis": _text(ASTRA, "medium", "direction_analysis_llm_model",
                                legacy=("direction_analysis_llm_provider", "direction_analysis_llm_model")),
    "story_reasoning": _text(ASTRA, "medium", "gemini-3.8-flash", literal=True),
    "visual_qa": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_character": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_location": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_critical": _vision(ASTRA, "medium", "rc3_visual_qa_escalation_model"),
    "visual_qa_secondary": _vision(SOL, "low", "rc3_visual_qa_model"),
    "keyframe_image": _IMAGE,
    "character_sheet_image": _IMAGE,
    "location_image": _IMAGE,
    "prop_image": _IMAGE,
    "background_image": _IMAGE,
    "thumbnail_image": _IMAGE,
    "final_asset_image": _IMAGE,
    # not in the owner's mapping (needs the owner's confirmation): the cheaper owner model that does the job
    "id_conversion": _text(SOL, "low", "id_converter_llm_model",
                           legacy=("id_converter_llm_provider", "id_converter_llm_model")),
    "story_splitting": _text(SOL, "low", "story_splitter_llm_model",
                             legacy=("story_splitter_llm_provider", "story_splitter_llm_model")),
    "content_review": _text(SOL, "medium", "rc3_semantic_review_llm_model",
                            legacy=("rc3_semantic_review_llm_provider", "rc3_semantic_review_llm_model")),
    "judge": _text(SOL, "low", "gemini-3.8-flash", literal=True),
    "series_guide": _text(SOL, "low", "story_adaptation_reasoning_llm_model", legacy=_STORY_REASONING),
    "scene_tagging": _text(SOL, "low", "hard_scene_llm_model",
                           legacy=("hard_scene_llm_provider", "hard_scene_llm_model")),
}

IMAGE_TASKS = frozenset(t for t, s in TASKS.items() if s.kind == "image")
NEEDS_OWNER_CONFIRMATION = frozenset(
    {"id_conversion", "story_splitting", "content_review", "judge", "series_guide", "scene_tagging"})


def _settings() -> Any:
    from app.config import get_settings

    return get_settings()


def _field_default(settings: Any, attr: str) -> Any:
    """The setting's declared default (``Settings``'s, whatever object holds the values: tests use stand-ins)."""
    from app.config import Settings

    field = Settings.model_fields.get(attr)
    return field.default if field is not None else None


def _value(settings: Any, attr: str) -> str:
    return str(getattr(settings, attr, "") or "").strip()


def _pinned(settings: Any, attrs: tuple[str | None, ...]) -> bool:
    """Whether any of the legacy settings ``attrs`` is set to a value other than its default."""
    for attr in attrs:
        if attr and _value(settings, attr) and _value(settings, attr) != str(_field_default(settings, attr) or ""):
            return True
    return False


def _task_setting(settings: Any, task: str, suffix: str) -> str:
    return _value(settings, f"{task}_{suffix}")


def _spec(task: str) -> _Spec:
    spec = TASKS.get(task)
    if spec is None:
        raise ValueError(f"Unknown AI task {task!r}. Known: {sorted(TASKS)}")
    return spec


def default_provider(settings: Any | None = None) -> str:
    """``AI_DEFAULT_PROVIDER``: "auto" (or empty) is OpenAI when ``OPENAI_API_KEY`` is set, Gemini otherwise."""
    settings = settings or _settings()
    choice = _value(settings, "ai_default_provider").lower() or "auto"
    if choice == "auto":
        return "openai" if _value(settings, "openai_api_key") else "gemini"
    if choice not in PROVIDERS:
        raise ValueError(f"AI_DEFAULT_PROVIDER must be auto, openai, gemini or anthropic, not {choice!r}")
    return choice


def check_reasoning_effort(model: str, effort: str | None) -> str | None:
    """``effort`` when ``model`` accepts it; raises ValueError when it does not. A model the table does not know is
    not checked (the API answers for it)."""
    if effort is None:
        return None
    allowed = ALLOWED_REASONING_EFFORTS.get(model)
    if allowed is not None and effort not in allowed:
        raise ValueError(f"{model} does not accept reasoning_effort={effort!r}; it accepts {sorted(allowed)}")
    return effort


def _effort(settings: Any, task: str, spec: _Spec, provider: str, model: str) -> str | None:
    if provider != "openai" or spec.kind == "image":
        return None
    explicit = _task_setting(settings, task, "reasoning_effort").lower()
    if explicit:
        return check_reasoning_effort(model, explicit)
    if model not in ALLOWED_REASONING_EFFORTS:
        return None  # e.g. an explicitly pinned gpt-4o: no effort the model might refuse
    return check_reasoning_effort(model, spec.effort)


def _provider_default_model(settings: Any, spec: _Spec, provider: str) -> str:
    if provider == "openai":
        return spec.openai_model
    if provider == "gemini":
        return spec.gemini_model if spec.gemini_literal else _value(settings, spec.gemini_model)
    return ANTHROPIC_DEFAULT_MODEL


def _check_provider(task: str, spec: _Spec, provider: str) -> str:
    allowed = IMAGE_PROVIDERS if spec.kind == "image" else PROVIDERS
    if provider not in allowed:
        raise ValueError(f"{task}: provider {provider!r} is not one of {sorted(allowed)}")
    if spec.kind == "vision" and provider == "anthropic":
        raise ValueError(f"{task}: the anthropic provider takes no pictures here; use openai or gemini")
    return provider


def route_on(task: str, provider: str, settings: Any | None = None) -> Route:
    """``task``'s route on ``provider`` (chosen by the caller, e.g. a run's provider or a per-job choice): the model is
    ``<TASK>_MODEL`` when it names that provider's model family, else the provider's default for the task."""
    settings = settings or _settings()
    spec = _spec(task)
    _check_provider(task, spec, provider)
    explicit_provider = _task_setting(settings, task, "provider").lower()
    explicit_model = _task_setting(settings, task, "model")
    if explicit_model and (explicit_provider == provider or (not explicit_provider and _family(explicit_model) == provider)):
        model = explicit_model
    elif spec.legacy_provider and spec.legacy_model and _value(settings, spec.legacy_provider) == provider:
        model = _value(settings, spec.legacy_model)
    else:
        model = _provider_default_model(settings, spec, provider)
    return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)


def _family(model: str) -> str | None:
    """The provider a model id belongs to, by its name (None when it cannot be told)."""
    name = model.lower()
    if name.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    if name.startswith("gemini"):
        return "gemini"
    if name.startswith("claude"):
        return "anthropic"
    return None


def route_for(task: str, *, settings: Any | None = None) -> Route:
    """The provider, model and reasoning effort for ``task`` (raises ValueError for an unknown task or setting).

    ``settings``: the settings object to read (default: the process's ``get_settings()``)."""
    settings = settings or _settings()
    spec = _spec(task)

    provider = _task_setting(settings, task, "provider").lower()
    if not provider and spec.legacy_provider and _pinned(settings, (spec.legacy_provider, spec.legacy_model)):
        provider = _value(settings, spec.legacy_provider).lower()
        if spec.kind == "image" and provider == "auto":
            provider = ""
    if not provider:
        provider = default_provider(settings)
    _check_provider(task, spec, provider)

    explicit_model = _task_setting(settings, task, "model")
    if explicit_model:
        model = explicit_model
    elif spec.legacy_provider and spec.legacy_model and _value(settings, spec.legacy_provider).lower() == provider:
        model = _value(settings, spec.legacy_model)  # Gemini keeps today's model; a pinned provider its pinned model
    else:
        model = _provider_default_model(settings, spec, provider)
    if not model:
        raise ValueError(f"{task}: no model for provider {provider!r}; set {task.upper()}_MODEL")
    return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)


def task_configured(task: str, settings: Any | None = None) -> bool:
    """Whether ``<TASK>_PROVIDER`` or ``<TASK>_MODEL`` is set: the task's own setting wins at every call site."""
    settings = settings or _settings()
    _spec(task)
    return bool(_task_setting(settings, task, "provider") or _task_setting(settings, task, "model"))


def route_for_call(task: str, provider: str, model: str, *, legacy: tuple[str, ...] = ()) -> Route:
    """The route of a call site that picks ``(provider, model)`` today.

    - The task's own ``<TASK>_PROVIDER``/``<TASK>_MODEL`` win.
    - A call on Gemini whose legacy settings ``legacy`` (Settings attribute names) are not pinned to a non-default
      value goes where ``route_for(task)`` sends it; when that is Gemini it keeps today's model exactly.
    - Anything else (a pinned Gemini model, an explicit non-Gemini provider, a per-job choice) is kept as it is, with
      the task's reasoning effort when it is an owner model on OpenAI.
    """
    settings = _settings()
    spec = _spec(task)
    if task_configured(task, settings):
        return route_for(task, settings=settings)
    if provider == "gemini" and not _pinned(settings, legacy):
        route = route_for(task, settings=settings)
        if route.provider != "gemini":
            return route
    return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)


def effort_for(task: str, provider: str, model: str) -> str | None:
    """The reasoning effort a ``task`` call on ``(provider, model)`` carries: ``<TASK>_REASONING_EFFORT`` or the task's
    default, on OpenAI's owner models only (None elsewhere)."""
    settings = _settings()
    return _effort(settings, task, _spec(task), provider, model)
