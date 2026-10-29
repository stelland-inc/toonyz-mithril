"""#897: chunk-stage Gemini thinking budget, sent only where valid."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import Settings
from app.providers.llm.gemini import generate_text_with_client
from app.workers.handlers import id_converter_generation as h


def _cfg(monkeypatch, *, provider="gemini", model="gemini-2.5-flash", budget=0):
    monkeypatch.setattr(
        h,
        "settings",
        SimpleNamespace(
            id_converter_llm_provider=provider,
            id_converter_llm_model=model,
            id_converter_chunk_thinking_budget=budget,
        ),
    )
    monkeypatch.setattr(h, "_thinking_skip_logged", False)


def test_budget_sent_for_gemini_flash(monkeypatch):
    _cfg(monkeypatch)
    assert h._chunk_thinking_kwargs() == {"thinking_budget": 0}


def test_budget_unset_restores_default(monkeypatch):
    _cfg(monkeypatch, budget=None)
    assert h._chunk_thinking_kwargs() == {}


@pytest.mark.parametrize(
    "provider,model",
    [("gemini", "gemini-2.5-pro"), ("openai", "gpt-5"), ("anthropic", "claude-sonnet-5-5")],
)
def test_budget_skipped_where_invalid(monkeypatch, provider, model):
    _cfg(monkeypatch, provider=provider, model=model)
    assert h._chunk_thinking_kwargs() == {}


def test_skip_logged_once(monkeypatch, caplog):
    _cfg(monkeypatch, model="gemini-2.5-pro")
    with caplog.at_level("WARNING"):
        h._chunk_thinking_kwargs()
        h._chunk_thinking_kwargs()
    assert len([r for r in caplog.records if "not applied" in r.message]) == 1


def test_empty_env_is_none(monkeypatch):
    monkeypatch.setenv("ID_CONVERTER_CHUNK_THINKING_BUDGET", "")
    assert Settings(_env_file=None).id_converter_chunk_thinking_budget is None
    monkeypatch.delenv("ID_CONVERTER_CHUNK_THINKING_BUDGET")
    assert Settings(_env_file=None).id_converter_chunk_thinking_budget == 0


@pytest.mark.asyncio
async def test_generate_text_attaches_thinking_config():
    client = MagicMock()
    client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(text="ok", usage_metadata=None)
    )
    await generate_text_with_client(client, "gemini-2.5-flash", "p", thinking_budget=0)
    cfg = client.aio.models.generate_content.await_args.kwargs["config"]
    assert cfg.thinking_config.thinking_budget == 0

    await generate_text_with_client(client, "gemini-2.5-flash", "p")
    assert client.aio.models.generate_content.await_args.kwargs["config"] is None
