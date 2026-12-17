"""Gemini 2.5 replacement (D-1..D-13): approved models, thinking (D-5), prices (D-7), limits.

Offline only: every Gemini client here is a fake, nothing reaches Google.
"""

import asyncio
import importlib
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core.llm_stage_selection import _STAGE_PROVIDER_MODELS, resolve_max_output_tokens
from app.providers.llm import gemini as gemini_provider
from app.providers.llm.gemini import (
    LEAST_THINKING_LEVEL,
    generate_structured_with_client,
    generate_text_with_client,
    thinking_config,
)
from app.services import credits
from app.workers.handlers import id_converter_generation as id_conv
from app.workers.handlers import rc3_calls
from app.workers.handlers import story_adaptation_generation as story_adaptation

PRO_CLASS = "gemini-3.8-flash"
FLASH_CLASS = "gemini-3.5-flash-lite"
APP = Path(__file__).resolve().parents[1] / "app"
# Google's model pages (read 2026-11-17): both approved models return at most 65,536 tokens.
GEMINI_OUTPUT_TOKEN_LIMIT = 65_536


@pytest.fixture
def recording_types(monkeypatch):
    """Record the kwargs given to the SDK config classes (other tests leave a mocked ``types``)."""
    import google.genai as genai

    fake = SimpleNamespace(
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(kwargs=kwargs),
        ThinkingConfig=lambda **kwargs: kwargs,
    )
    monkeypatch.setattr(genai, "types", fake, raising=False)


class _FakeClient:
    def __init__(self, text='{"a": "x"}'):
        self.configs = []
        self._text = text
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._call))

    async def _call(self, *, model, contents, config):
        self.configs.append(config)
        return SimpleNamespace(text=self._text, parsed=None, usage_metadata=None)


# --- approved models in defaults and presets -------------------------------------------------

def test_the_settings_defaults_use_the_approved_models():
    s = Settings(_env_file=None)
    pro_class = (
        s.storyboard_llm_model, s.story_splitter_llm_model, s.story_adaptation_llm_model,
        s.direction_analysis_llm_model, s.rc3_visual_qa_escalation_model, s.judge_gate4_model_a_model,
    )
    flash_class = (
        s.story_adaptation_reasoning_llm_model, s.id_converter_llm_model, s.storyboard_derive_llm_model,
        s.rc3_visual_qa_model, s.hard_scene_llm_model,
    )
    assert set(pro_class) == {PRO_CLASS}
    assert set(flash_class) == {FLASH_CLASS}


def test_no_settings_default_is_a_gemini_2_5_text_model():
    s = Settings(_env_file=None)
    for name in Settings.model_fields:
        value = getattr(s, name)
        if isinstance(value, str) and value.startswith("gemini-2.5"):
            pytest.fail(f"{name} defaults to {value}")


def test_the_per_job_gemini_presets_use_the_approved_models():
    gemini = {stage: models["gemini"] for stage, models in _STAGE_PROVIDER_MODELS.items()}
    assert gemini == {
        "story_adaptation": PRO_CLASS,
        "story_adaptation_reasoning": FLASH_CLASS,
        "storyboard": PRO_CLASS,
        "storyboard_derive": FLASH_CLASS,
    }


def test_the_legacy_fixed_model_and_its_stored_label_are_pro_class():
    assert gemini_provider.MODEL_NAME == PRO_CLASS
    from app.services import gemini as legacy

    assert legacy.MODEL_NAME == PRO_CLASS


def test_the_hard_coded_judges_and_detectors_use_the_approved_models():
    from app.api.routes import storyboard_jobs
    from app.core import anchor_ratio_detector, grid_detector, lighting_panels, style_scorer
    from app.workers.handlers import webnovel_trailer_judge

    assert storyboard_jobs.TRAILER_OPTIONS_MODEL == PRO_CLASS
    assert storyboard_jobs.TRAILER_JUDGE_MODEL == FLASH_CLASS
    assert {
        anchor_ratio_detector._JUDGE_MODEL, grid_detector._JUDGE_MODEL, lighting_panels._DETECT_MODEL,
        style_scorer._SCORING_MODEL, webnovel_trailer_judge._SCORING_MODEL,
    } == {FLASH_CLASS}


# --- D-5 thinking -----------------------------------------------------------------------------

def test_the_thinking_table_lists_exactly_the_approved_models():
    assert LEAST_THINKING_LEVEL == {  # 3.8: medium (owner, 2026-11-18); Gemini 4 at the same level (12-18 trial)
        PRO_CLASS: "MEDIUM", FLASH_CLASS: "MINIMAL", "gemini-4-hydrogen": "MEDIUM", "gemini-4-neon": "MEDIUM"}


def test_the_table_levels_are_real_sdk_levels():
    real_types = importlib.import_module("google.genai.types")
    for level in LEAST_THINKING_LEVEL.values():
        assert real_types.ThinkingConfig(thinking_level=level).thinking_level.value == level


@pytest.mark.usefixtures("recording_types")
def test_least_thinking_on_3_8_flash_is_medium_never_off_or_minimal():
    assert thinking_config(PRO_CLASS, 0) == {"thinking_level": "MEDIUM"}


@pytest.mark.usefixtures("recording_types")
def test_least_thinking_on_3_5_flash_lite_is_minimal():
    assert thinking_config(FLASH_CLASS, 0) == {"thinking_level": "MINIMAL"}


@pytest.mark.usefixtures("recording_types")
def test_no_budget_sends_no_thinking_config_and_other_models_keep_the_budget():
    assert thinking_config(PRO_CLASS, None) is None
    assert thinking_config(FLASH_CLASS, None) is None
    assert thinking_config("gemini-2.5-flash", 0) == {"thinking_budget": 0}
    assert thinking_config(FLASH_CLASS, 512) == {"thinking_budget": 512}


@pytest.mark.usefixtures("recording_types")
@pytest.mark.parametrize("model,level", [(PRO_CLASS, "MEDIUM"), (FLASH_CLASS, "MINIMAL")])
def test_the_structured_caller_sends_the_level_on_first_call_and_json_retry(model, level):
    client = _FakeClient(text="not json at all")
    with pytest.raises(Exception):
        asyncio.run(generate_structured_with_client(
            client, model, "p", {"type": "object"}, thinking_budget=0, initial_delay_ms=0,
        ))
    # first call plus the one JSON-repair retry
    assert [c.kwargs["thinking_config"] for c in client.configs] == [{"thinking_level": level}] * 2


@pytest.mark.usefixtures("recording_types")
@pytest.mark.parametrize("model,level", [(PRO_CLASS, "MEDIUM"), (FLASH_CLASS, "MINIMAL")])
def test_the_text_caller_sends_the_level(model, level):
    client = _FakeClient(text="ok")
    asyncio.run(generate_text_with_client(client, model, "p", thinking_budget=0))
    assert client.configs[0].kwargs["thinking_config"] == {"thinking_level": level}


@pytest.mark.parametrize("helper", [story_adaptation._thinking_budget_for, rc3_calls._thinking_budget_for])
def test_story_adaptation_and_rc3_ask_the_approved_models_for_the_least_thinking(helper):
    assert helper(PRO_CLASS) == 0
    assert helper(FLASH_CLASS) == 0
    assert helper("gemini-3.1-pro-preview") is None  # unchanged rule for pro models


@pytest.mark.usefixtures("recording_types")
def test_the_default_story_adaptation_model_never_gets_thinking_off():
    model = Settings(_env_file=None).story_adaptation_llm_model
    sent = thinking_config(model, story_adaptation._thinking_budget_for(model))
    assert sent == {"thinking_level": "MEDIUM"}


def _id_conv(monkeypatch, model, budget=0):
    monkeypatch.setattr(id_conv, "settings", SimpleNamespace(
        id_converter_llm_provider="gemini", id_converter_llm_model=model,
        id_converter_chunk_thinking_budget=budget,
    ))
    monkeypatch.setattr(id_conv, "_thinking_skip_logged", False)


@pytest.mark.parametrize("model", [PRO_CLASS, FLASH_CLASS])
def test_the_id_converter_chunk_budget_0_applies_to_the_approved_models(monkeypatch, model):
    _id_conv(monkeypatch, model)
    assert id_conv._chunk_thinking_kwargs() == {"thinking_budget": 0}


def test_the_id_converter_skips_other_budgets_on_the_approved_models(monkeypatch):
    _id_conv(monkeypatch, FLASH_CLASS, budget=512)
    assert id_conv._chunk_thinking_kwargs() == {}


# --- D-7 prices --------------------------------------------------------------------------------

def test_the_approved_models_have_prices():
    assert credits.TOKEN_PRICING[PRO_CLASS] == (1.50, 7.50)  # the 2027-01-01 rate (D-7)
    assert credits.TOKEN_PRICING[FLASH_CLASS] == (0.30, 2.50)


def test_thinking_tokens_are_billed_at_the_output_rate_on_the_approved_models():
    assert credits.get_text_cost(PRO_CLASS, 1_000_000, 1_000_000, 1_000_000) == pytest.approx(1.50 + 2 * 7.50)
    assert credits.get_text_cost(FLASH_CLASS, 1_000_000, 0, 1_000_000) == pytest.approx(0.30 + 2.50)


def test_every_default_gemini_text_model_is_priced():
    s = Settings(_env_file=None)
    models = {getattr(s, n) for n in Settings.model_fields if n.endswith("_model")}
    gemini_text = {m for m in models if isinstance(m, str) and m.startswith("gemini-") and "image" not in m}
    assert gemini_text and gemini_text <= set(credits.TOKEN_PRICING)


def test_past_2_5_records_stay_priceable():
    assert credits.TOKEN_PRICING["gemini-2.5-pro"] == (1.25, 10.00)
    assert credits.TOKEN_PRICING["gemini-2.5-flash"] == (0.30, 2.50)


# --- token limits ------------------------------------------------------------------------------

@pytest.mark.parametrize("model", [PRO_CLASS, FLASH_CLASS])
def test_the_largest_storyboard_request_passes_through(model):
    assert resolve_max_output_tokens(model, GEMINI_OUTPUT_TOKEN_LIMIT) == GEMINI_OUTPUT_TOKEN_LIMIT
    assert resolve_max_output_tokens(model, None) is None


def test_no_backend_request_asks_for_more_than_the_approved_models_return():
    """Every literal output ceiling: ``max_output_tokens=N``, ``resolve_max_output_tokens(m, N)``
    and ``*MAX_OUTPUT_TOKENS = N`` constants (storyboard and RC3 ask for 65,536)."""
    pattern = re.compile(
        r"max_output_tokens=(\d[\d_]*)|resolve_max_output_tokens\([^,()]+,\s*(\d[\d_]*)\)"
        r"|MAX_OUTPUT_TOKENS\s*=\s*(\d[\d_]*)"
    )
    found = []
    for path in APP.rglob("*.py"):
        for m in pattern.finditer(path.read_text(encoding="utf-8")):
            found.append((path.name, int(next(g for g in m.groups() if g).replace("_", ""))))
    assert ("rc3_calls.py", GEMINI_OUTPUT_TOKEN_LIMIT) in found
    assert ("storyboard_generation.py", GEMINI_OUTPUT_TOKEN_LIMIT) in found
    assert [f for f in found if f[1] > GEMINI_OUTPUT_TOKEN_LIMIT] == []


# --- static guard ------------------------------------------------------------------------------

# Allowed: 2.5 price rows (past records) and the ID converter's branch for an env that still pins 2.5 Flash.
_ALLOWED = {
    ("services/credits.py", '"gemini-2.5-pro"'),
    ("services/credits.py", '"gemini-2.5-flash"'),
    ("workers/handlers/id_converter_generation.py", '"gemini-2.5-flash"'),
}


def test_no_gemini_2_5_text_model_literal_is_left_in_backend_code():
    literal = re.compile(r"""["'](gemini-2\.5-(?:pro|flash))["']""")
    left = set()
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        for m in literal.finditer(path.read_text(encoding="utf-8")):
            hit = (rel, f'"{m.group(1)}"')
            if hit not in _ALLOWED:
                left.add(hit)
    assert left == set()


@pytest.mark.parametrize("model,price", [("gemini-4-hydrogen", (1.50, 7.50)), ("gemini-4-neon", (3.00, 15.00))])
def test_the_gemini_4_trial_models_think_at_medium_and_have_prices(model, price):
    """12-18: a Direction call on Gemini 4 asks for the same thinking as 3.8 Flash and is booked at its real rate."""
    from app.services.credits import TOKEN_PRICING
    from app.workers.handlers.rc3_calls import _thinking_budget_for

    assert _thinking_budget_for(model) == 0
    assert thinking_config(model, 0).thinking_level.name == "MEDIUM"
    assert TOKEN_PRICING[model] == price


def test_neon_thinks_at_medium_even_when_the_caller_sends_no_budget():
    """12-18: Direction, Story Reasoning and Critical QA run on Neon at the M-7 trial's level (MEDIUM), also from call
    sites that send no thinking budget (the legacy Direction handler, the visual checks)."""
    from app.providers.llm import gemini

    assert gemini.effective_thinking_budget("gemini-4-neon", None) == 0
    assert gemini.thinking_config("gemini-4-neon", 0).thinking_level.name == "MEDIUM"
    assert gemini.effective_thinking_budget("gemini-4-neon", 2048) == 2048  # an explicit budget is sent as given
    assert gemini.effective_thinking_budget("gemini-3.8-flash", None) is None  # other models unchanged
    assert gemini.effective_thinking_budget("gemini-4-hydrogen", None) is None
