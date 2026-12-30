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
| direction_analysis  ! | text   | -                      | -      | gemini-4-neon (fixed)                       | - (ignored)                                                           |
| story_reasoning     ! | text   | -                      | -      | gemini-4-neon (fixed)                       | -                                                                     |
| visual_qa             | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_character   | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_location    | vision | gpt-6.1-terra          | low    | rc3_visual_qa_model                         | -                                                                     |
| visual_qa_critical  ! | vision | -                      | -      | gemini-4-neon (fixed)                       | -                                                                     |
| visual_qa_secondary   | vision | gpt-6.2-sol            | low    | rc3_visual_qa_model                         | -                                                                     |
| keyframe_image        | image  | gpt-image-2.6-sunburst | -      | gemini-3-pro-image                          | image_draw_provider ("openai"/"gemini"/"seedream")                    |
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

``!`` = fixed route (owner, 12-18, after the M-7 Direction trial): Gemini 4 Neon on Gemini, thinking at MEDIUM
(``LEAST_THINKING_LEVEL``), whatever the run's provider, ``AI_DEFAULT_PROVIDER`` or a legacy pin says. No active task
runs on gpt-6.3-astra any more, and none falls back to Hydrogen, 3.8 Flash or another provider: ``<TASK>_PROVIDER`` or
``<TASK>_MODEL`` naming anything else is a configuration error, raised before any call.

``*`` = not in the owner's mapping: the closest owner model, the cheaper one that does the job (Sol for text, Terra
for vision), pending the owner's confirmation. No task ever defaults to a model outside the owner's four.

How a task resolves (``route_for``):

- provider: ``<TASK>_PROVIDER`` (not "auto") > the family of ``<TASK>_MODEL`` > the task's legacy pin when set
  explicitly or to a non-default value (for pictures: the project's choice, ``IMAGE_CHOICE``, then
  ``IMAGE_DRAW_PROVIDER`` unless "auto") > ``AI_DEFAULT_PROVIDER``
  when the task accepts it > auto (OpenAI when ``OPENAI_API_KEY`` is set, else Gemini). So
  ``AI_DEFAULT_PROVIDER=anthropic`` moves text tasks only; pictures and vision follow the key. Pictures resolve in
  the same order on the frontend (``src/lib/ai/routing.ts``): ``<TASK>_PROVIDER`` > ``IMAGE_DRAW_PROVIDER`` >
  ``AI_DEFAULT_PROVIDER`` > auto. ``AI_DEFAULT_PROVIDER=gemini`` is the master switch: every routed task, the RC3
  pictures included, goes back to Gemini (intended).
- model: ``<TASK>_MODEL`` (it must belong to the provider: a mismatch is a configuration error, never a quiet swap) >
  the legacy model setting when the legacy provider setting names the provider and the model belongs to it (so Gemini
  keeps today's model, and a pinned ``*_LLM_PROVIDER=openai`` beside a Gemini model gets the task's OpenAI model) >
  the provider's default above (Anthropic: ``claude-sonnet-5-5``).
- effort: OpenAI only. ``<TASK>_REASONING_EFFORT`` > the default above, checked against what the model accepts
  (``ALLOWED_REASONING_EFFORTS``, the 12-17 live probe); a value it refuses, or any value for a model outside the
  table, raises here, before any call. A model the table does not know gets no default effort.

``route_for_call`` is the form a call site uses when its code already picks a ``(provider, model)`` (its Gemini
default, a per-job choice or an explicit setting). It moves a call only for the task's own settings, the call site's
own legacy pins or the default provider, never for another handler's pins of the same task; on Gemini the call keeps
today's model, so with ``AI_DEFAULT_PROVIDER=gemini`` every call is exactly what it was.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from app.core.image_models import (
    GEMINI_IMAGE_PRO_MODEL,
    OPENAI_IMAGE_MODEL,
    SEEDREAM_5_5_IMAGE_MODEL,
    SEEDREAM_IMAGE_MODEL,
)

SOL = "gpt-6.2-sol"
ASTRA = "gpt-6.3-astra"  # retired from routing 12-18 (kept for prices and the effort probe of old records)
TERRA = "gpt-6.1-terra"
NEON = "gemini-4-neon"  # the id the M-7 trial sent (job e10a23b5…, booked $1.7788), thinking MEDIUM
SUNBURST = OPENAI_IMAGE_MODEL
OWNER_MODELS = frozenset({SOL, TERRA, NEON, SUNBURST})
ANTHROPIC_DEFAULT_MODEL = "claude-sonnet-5-5"

# #1200 D5: the project's picture model (``settings/pipeline.imageModel``). A job or route sets it once
# (``picture_price.use_project_model``); every draw, price and booking after that reads it through ``route_for``.
IMAGE_CHOICES = {"seedream": ("seedream", SEEDREAM_IMAGE_MODEL),
                 "seedream_5_5": ("seedream", SEEDREAM_5_5_IMAGE_MODEL), "nano_banana": ("gemini", GEMINI_IMAGE_PRO_MODEL),
                 "openai": ("openai", OPENAI_IMAGE_MODEL)}
IMAGE_CHOICE: ContextVar[str | None] = ContextVar("project_image_model", default=None)
# #1200 D7: an adult project's pictures stay on Gemini, whatever any setting or choice says.
IMAGE_ADULT: ContextVar[bool] = ContextVar("project_is_adult", default=False)

PROVIDERS = frozenset({"openai", "gemini", "anthropic"})
IMAGE_PROVIDERS = frozenset({"openai", "gemini", "seedream"})  # "seedream" is never a default or auto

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
    fixed: tuple[str, str] | None = None  # (provider, model) every call of the task runs on, whatever else is set


def _text(openai_model: str, effort: str, gemini: str, *, literal: bool = False,
          legacy: tuple[str, str] | None = None) -> _Spec:
    provider, model = legacy or (None, None)
    return _Spec("text", openai_model, effort, gemini, literal, provider, model)


def _vision(openai_model: str, effort: str, gemini_attr: str) -> _Spec:
    return _Spec("vision", openai_model, effort, gemini_attr)


def _fixed(kind: str) -> _Spec:
    """A task that always runs on Gemini 4 Neon (see ``FIXED_ROUTES``)."""
    return _Spec(kind, "", None, NEON, True, fixed=("gemini", NEON))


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
    "direction_analysis": _fixed("text"),
    "story_reasoning": _fixed("text"),
    "visual_qa": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_character": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_location": _vision(TERRA, "low", "rc3_visual_qa_model"),
    "visual_qa_critical": _fixed("vision"),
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
FIXED_ROUTES: dict[str, tuple[str, str]] = {t: s.fixed for t, s in TASKS.items() if s.fixed}
NEEDS_OWNER_CONFIRMATION = frozenset(
    {"id_conversion", "story_splitting", "content_review", "judge", "series_guide", "scene_tagging"})


DEFAULT_PROVIDER_CHOICES = frozenset({"auto", *PROVIDERS})


def _settings() -> Any:
    from app.config import get_settings

    return get_settings()


def _field_default(attr: str) -> Any:
    """The setting's declared default (``Settings``'s, whatever object holds the values: tests use stand-ins)."""
    from app.config import Settings

    field = Settings.model_fields.get(attr)
    return field.default if field is not None else None


def _value(settings: Any, attr: str) -> str:
    return str(getattr(settings, attr, "") or "").strip()


def _explicitly_set(settings: Any, attr: str) -> bool:
    """Whether ``attr`` was set explicitly (env, .env or init), even to its default value. A stand-in without
    ``model_fields_set`` counts nothing as explicit."""
    fields_set = getattr(settings, "model_fields_set", None)
    return isinstance(fields_set, set | frozenset) and attr in fields_set


def _pinned(settings: Any, attrs: tuple[str | None, ...]) -> bool:
    """Whether any of the legacy settings ``attrs`` pins its task: set explicitly (an explicit
    ``STORY_ADAPTATION_LLM_PROVIDER=gemini`` keeps the task on Gemini under auto) or to a non-default value. "auto"
    (the picture switch's own default meaning) never pins, and a pair whose provider setting is "auto" does not pin
    through its model setting either: ``DIRECTION_ANALYSIS_LLM_PROVIDER=auto`` next to an explicit
    ``DIRECTION_ANALYSIS_LLM_MODEL=gemini-3.8-flash`` leaves the task to routing (the model is used only on Gemini)."""
    if attrs and attrs[0] and _value(settings, attrs[0]).lower() == "auto":
        return False
    for attr in attrs:
        if not attr:
            continue
        value = _value(settings, attr)
        if not value or value.lower() == "auto":
            continue
        if _explicitly_set(settings, attr) or value != str(_field_default(attr) or ""):
            return True
    return False


def _task_setting(settings: Any, task: str, suffix: str) -> str:
    return _value(settings, f"{task}_{suffix}")


def _task_provider(settings: Any, task: str) -> str:
    """``<TASK>_PROVIDER``, lower-cased; "auto" counts as unset (falls through, as on the frontend)."""
    provider = _task_setting(settings, task, "provider").lower()
    return "" if provider == "auto" else provider


def _spec(task: str) -> _Spec:
    spec = TASKS.get(task)
    if spec is None:
        raise ValueError(f"Unknown AI task {task!r}. Known: {sorted(TASKS)}")
    return spec


def fixed_route(task: str, settings: Any | None = None) -> Route | None:
    """The fixed route of ``task`` (``FIXED_ROUTES``), or None for a task that is routed. ``<TASK>_PROVIDER`` /
    ``<TASK>_MODEL`` may only name the fixed provider and model: anything else raises (never a quiet swap)."""
    spec = _spec(task)
    if spec.fixed is None:
        return None
    settings = settings or _settings()
    provider, model = spec.fixed
    explicit_provider = _task_provider(settings, task)
    if explicit_provider and explicit_provider != provider:
        raise ValueError(f"{task} always runs on {provider} ({model}); {task.upper()}_PROVIDER={explicit_provider!r} "
                         f"is not allowed (owner decision 12-18). Unset it.")
    explicit_model = _task_setting(settings, task, "model")
    if explicit_model and explicit_model != model:
        raise ValueError(f"{task} always runs on {model}; {task.upper()}_MODEL={explicit_model!r} is not allowed "
                         f"(owner decision 12-18: no Hydrogen, 3.8 Flash or Astra for this task). Unset it.")
    return Route(task, provider, model, None, None)


def check_default_provider(value: str) -> str:
    """The normalized ``AI_DEFAULT_PROVIDER``; raises ValueError for a value outside auto/openai/gemini/anthropic
    (``Settings`` calls this at load, so a typo stops the process instead of every call)."""
    choice = (value or "").strip().lower() or "auto"
    if choice not in DEFAULT_PROVIDER_CHOICES:
        raise ValueError(f"AI_DEFAULT_PROVIDER must be auto, openai, gemini or anthropic, not {value!r}")
    return choice


def _auto_provider(settings: Any) -> str:
    return "openai" if _value(settings, "openai_api_key") else "gemini"


def default_provider(settings: Any | None = None) -> str:
    """``AI_DEFAULT_PROVIDER``: "auto" (or empty) is OpenAI when ``OPENAI_API_KEY`` is set, Gemini otherwise."""
    settings = settings or _settings()
    choice = check_default_provider(_value(settings, "ai_default_provider"))
    return _auto_provider(settings) if choice == "auto" else choice


def _accepts(spec: _Spec, provider: str) -> bool:
    """Whether a task of this kind can run on ``provider`` (pictures: OpenAI or Gemini; vision: not Anthropic)."""
    if spec.kind == "image":
        return provider in IMAGE_PROVIDERS
    if spec.kind == "vision":
        return provider in ("openai", "gemini")
    return provider in PROVIDERS


def _default_for(settings: Any, spec: _Spec) -> str:
    """``AI_DEFAULT_PROVIDER`` when the task accepts it, else the auto rule (``AI_DEFAULT_PROVIDER=anthropic`` moves
    text to Anthropic; pictures and vision then follow the key, as under auto)."""
    provider = default_provider(settings)
    return provider if _accepts(spec, provider) else _auto_provider(settings)


def check_reasoning_effort(model: str, effort: str | None) -> str | None:
    """``effort`` when ``model`` is known to accept it; raises ValueError otherwise (a model outside the probed table
    takes no effort: the API could refuse it after the request was built)."""
    if effort is None:
        return None
    allowed = ALLOWED_REASONING_EFFORTS.get(model)
    if allowed is None:
        raise ValueError(f"{model} is not known to accept reasoning_effort (only {sorted(ALLOWED_REASONING_EFFORTS)} "
                         f"are); remove the effort setting or choose one of them")
    if effort not in allowed:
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
    if provider == "seedream":
        return SEEDREAM_IMAGE_MODEL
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


def _family(model: str) -> str | None:
    """The provider a model id belongs to, by its name (None when it cannot be told)."""
    name = model.lower()
    if name.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    if name.startswith(("gemini", "imagen")):
        return "gemini"
    if name.startswith("claude"):
        return "anthropic"
    if name.startswith(("seedream", "dola-seedream")):
        return "seedream"
    return None


def _fits(model: str, provider: str) -> bool:
    """Whether ``model`` can be sent to ``provider`` (a model whose family cannot be told is taken as given)."""
    family = _family(model)
    return family is None or family == provider


def _task_model(settings: Any, task: str, provider: str) -> str:
    """``<TASK>_MODEL`` for ``provider``; raises when it names another provider's model (a configuration error, never
    a quiet swap; the frontend refuses the same)."""
    model = _task_setting(settings, task, "model")
    if model and not _fits(model, provider):
        raise ValueError(f"{task.upper()}_MODEL={model!r} is a {_family(model)} model, but {task} runs on {provider}; "
                         f"set {task.upper()}_PROVIDER={_family(model)} or a {provider} model")
    return model


def _explicit_provider(settings: Any, task: str, spec: _Spec) -> str:
    """The provider the task's own settings name: ``<TASK>_PROVIDER``, else the family of ``<TASK>_MODEL`` (when the
    task accepts it), else ""."""
    provider = _task_provider(settings, task)
    if provider:
        return provider
    family = _family(_task_setting(settings, task, "model"))
    return family if family and _accepts(spec, family) else ""


def _legacy_model(settings: Any, legacy: tuple[str | None, str | None], provider: str) -> str:
    """The legacy model setting, when the legacy provider setting names ``provider`` and the model belongs to it (a
    pinned ``*_LLM_PROVIDER=openai`` next to the default Gemini model gets the task's OpenAI model instead)."""
    provider_attr, model_attr = legacy
    if not (provider_attr and model_attr) or _value(settings, provider_attr).lower() != provider:
        return ""
    model = _value(settings, model_attr)
    return model if model and _fits(model, provider) else ""


def route_on(task: str, provider: str, settings: Any | None = None, *,
             legacy: tuple[str | None, str | None] | None = None) -> Route:
    """``task``'s route on ``provider`` (chosen by the caller, e.g. a run's provider or a per-job choice): the model is
    ``<TASK>_MODEL`` when it belongs to that provider, else the ``legacy`` model setting (default: the task's own pair;
    ``()`` for none) when it does, else the provider's default for the task."""
    settings = settings or _settings()
    fixed = fixed_route(task, settings)
    if fixed is not None:
        return fixed  # the caller's provider does not move a fixed task
    spec = _spec(task)
    _check_provider(task, spec, provider)
    legacy_pair = (spec.legacy_provider, spec.legacy_model) if legacy is None else (tuple(legacy) + (None, None))[:2]
    explicit_model = _task_setting(settings, task, "model")
    explicit_provider = _task_provider(settings, task)
    if explicit_model and _fits(explicit_model, provider) and explicit_provider in ("", provider):
        model = explicit_model
    else:
        model = _legacy_model(settings, legacy_pair, provider) or _provider_default_model(settings, spec, provider)
    return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)


def route_for(task: str, *, settings: Any | None = None) -> Route:
    """The provider, model and reasoning effort for ``task`` (raises ValueError for an unknown task or setting).

    ``settings``: the settings object to read (default: the process's ``get_settings()``)."""
    settings = settings or _settings()
    fixed = fixed_route(task, settings)
    if fixed is not None:
        return fixed
    spec = _spec(task)
    legacy = (spec.legacy_provider, spec.legacy_model)

    if spec.kind == "image" and IMAGE_ADULT.get():
        return Route(task, "gemini", GEMINI_IMAGE_PRO_MODEL, None, None)
    provider = _explicit_provider(settings, task, spec)
    if not provider and spec.kind == "image" and (chosen := IMAGE_CHOICES.get(IMAGE_CHOICE.get())):
        return Route(task, *chosen, None, None)  # D5: the task's own settings > the project's choice > the server's
    if not provider and spec.legacy_provider and _pinned(settings, legacy):
        provider = (_value(settings, spec.legacy_provider) or str(_field_default(spec.legacy_provider) or "gemini")).lower()
    if not provider:
        provider = _default_for(settings, spec)
    _check_provider(task, spec, provider)

    model = (_task_model(settings, task, provider) or _legacy_model(settings, legacy, provider)
             or _provider_default_model(settings, spec, provider))
    if not model:
        raise ValueError(f"{task}: no model for provider {provider!r}; set {task.upper()}_MODEL")
    return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)


def task_configured(task: str, settings: Any | None = None) -> bool:
    """Whether ``<TASK>_PROVIDER`` (not "auto") or ``<TASK>_MODEL`` is set: the task's own setting wins at every call
    site."""
    settings = settings or _settings()
    _spec(task)
    return bool(_task_provider(settings, task) or _task_setting(settings, task, "model"))


def route_for_call(task: str, provider: str, model: str, *, legacy: tuple[str, ...] = ()) -> Route:
    """The route of a call site that picks ``(provider, model)`` today.

    Only the call site's own settings move it, never another group's pins (the task table's legacy pair belongs to
    one handler; ``storyboard_derive`` or i2v share the task but not the pair):

    1. ``<TASK>_PROVIDER`` / the family of ``<TASK>_MODEL``: that provider, with ``<TASK>_MODEL``, else today's model
       when it stays on the call's Gemini, else the provider's default for the task.
    2. ``legacy`` (Settings attribute names) pinned: the call as it is.
    3. A call that is not on Gemini (an explicit provider, a per-job choice): as it is.
    4. Otherwise ``AI_DEFAULT_PROVIDER`` (when the task accepts it, else the auto rule). On Gemini the call keeps
       today's model exactly, so ``AI_DEFAULT_PROVIDER=gemini`` changes nothing.

    Kept calls carry the task's reasoning effort when they run on an owner model on OpenAI.
    """
    settings = _settings()
    fixed = fixed_route(task, settings)
    if fixed is not None:
        return fixed  # neither the call's own (provider, model) nor its legacy pins move a fixed task
    spec = _spec(task)
    if str(provider or "").strip().lower() == "auto":
        # A legacy provider setting of "auto" hands the call to routing: treated as today's Gemini call, unpinned.
        provider = "gemini"
    target = _explicit_provider(settings, task, spec)
    if not target:
        if _pinned(settings, tuple(legacy)) or provider != "gemini":
            return Route(task, provider, model, _effort(settings, task, spec, provider, model), None)
        target = _default_for(settings, spec)
    _check_provider(task, spec, target)
    chosen = _task_model(settings, task, target)
    if not chosen and target == provider and model and _fits(model, target) and target == "gemini":
        chosen = model  # today's Gemini model, exactly
    chosen = chosen or _provider_default_model(settings, spec, target)
    if not chosen:
        raise ValueError(f"{task}: no model for provider {target!r}; set {task.upper()}_MODEL")
    return Route(task, target, chosen, _effort(settings, task, spec, target, chosen), None)


def effort_for(task: str, provider: str, model: str) -> str | None:
    """The reasoning effort a ``task`` call on ``(provider, model)`` carries: ``<TASK>_REASONING_EFFORT`` or the task's
    default, on OpenAI's owner models only (None elsewhere)."""
    settings = _settings()
    return _effort(settings, task, _spec(task), provider, model)
