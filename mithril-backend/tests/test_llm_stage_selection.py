"""Tests for the per-job LLM provider override (#860)."""

import pytest

from app.core.llm_stage_selection import (
    SUPPORTED_LLM_PROVIDERS,
    resolve_max_output_tokens,
    resolve_stage_llm,
)
from app.services.credits import TOKEN_PRICING


class TestResolveStageLlm:
    def test_no_override_passes_env_config_through(self):
        assert resolve_stage_llm(
            "storyboard", "gemini", "gemini-2.5-pro", None
        ) == ("gemini", "gemini-2.5-pro")

    def test_override_matching_default_keeps_env_model(self):
        # The deploy model wins over the preset when the provider is unchanged,
        # so an explicit "gemini" submit is byte-identical to omitting the field.
        assert resolve_stage_llm(
            "storyboard", "gemini", "gemini-3.1-pro-preview", "gemini"
        ) == ("gemini", "gemini-3.1-pro-preview")

    # 12-17 (OpenAI migration): the OpenAI choice is the owner's model for the stage's task (app.core.model_routing):
    # Sol writes the story and the storyboard (it was gpt-5.6-terra/luna, outside the owner's four models).
    @pytest.mark.parametrize(
        "stage,provider,expected_model",
        [
            ("story_adaptation", "openai", "gpt-6.2-sol"),
            ("story_adaptation", "anthropic", "claude-sonnet-5-5"),
            ("story_adaptation_reasoning", "openai", "gpt-6.2-sol"),
            ("story_adaptation_reasoning", "anthropic", "claude-haiku-5-5"),
            ("storyboard", "openai", "gpt-6.2-sol"),
            ("storyboard", "anthropic", "claude-sonnet-5-5"),
            ("storyboard_derive", "openai", "gpt-6.2-sol"),
            ("storyboard_derive", "anthropic", "claude-haiku-5-5"),
        ],
    )
    def test_override_swaps_in_the_stage_preset(self, stage, provider, expected_model):
        assert resolve_stage_llm(stage, "gemini", "gemini-2.5-pro", provider) == (
            provider,
            expected_model,
        )

    def test_unknown_provider_raises(self):
        with pytest.raises(ValueError, match="Unsupported llm_provider"):
            resolve_stage_llm("storyboard", "gemini", "gemini-2.5-pro", "mistral")

    def test_stage_without_a_preset_raises(self):
        with pytest.raises(ValueError, match="No preset model"):
            resolve_stage_llm("story_splitter", "gemini", "gemini-2.5-pro", "openai")

    def test_every_preset_model_is_priced(self):
        # A preset missing from TOKEN_PRICING silently bills at the flat default.
        for stage in ("story_adaptation", "story_adaptation_reasoning", "storyboard", "storyboard_derive"):
            for provider in SUPPORTED_LLM_PROVIDERS:
                _, model = resolve_stage_llm(stage, "__none__", "__none__", provider)
                assert model in TOKEN_PRICING, f"{stage}/{provider} -> {model}"


class TestResolveMaxOutputTokens:
    def test_gemini_models_pass_through_untouched(self):
        assert resolve_max_output_tokens("gemini-2.5-pro", 65536) == 65536
        assert resolve_max_output_tokens("gemini-2.5-flash", None) is None

    @pytest.mark.parametrize(
        "model,cap",
        [
            ("gpt-4.1", 32768),
            ("gpt-4.1-mini", 32768),
            ("gpt-5.6-terra", 128000),
            ("gpt-5.6-luna", 128000),
            ("claude-haiku-5-5", 128000),
            ("claude-sonnet-5-5", 128000),
        ],
    )
    def test_request_is_clamped_to_the_provider_ceiling(self, model, cap):
        assert resolve_max_output_tokens(model, 65536) == min(65536, cap)

    def test_absent_request_gets_the_model_ceiling(self):
        # Anthropic requires max_tokens; without this it falls back to 8192 and
        # truncates a long structured response mid-JSON.
        assert resolve_max_output_tokens("claude-sonnet-5-5", None) == 128000
        assert resolve_max_output_tokens("claude-haiku-5-5", None) == 128000

    def test_a_smaller_request_is_left_alone(self):
        assert resolve_max_output_tokens("gpt-4.1", 4096) == 4096

    def test_the_storyboard_request_fits_every_preset(self):
        # 65536 is what the storyboard paths ask for; every preset must come back
        # with a value its provider actually accepts, never the raw request.
        for model, cap in (
            ("gpt-5.6-terra", 128000), ("gpt-5.6-luna", 128000),
            ("claude-sonnet-5-5", 128000), ("claude-haiku-5-5", 128000),
        ):
            assert resolve_max_output_tokens(model, 65536) <= cap
