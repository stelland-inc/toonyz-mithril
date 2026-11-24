"""Parity harness for the text LLM provider abstraction (#589).

Runs a representative structured-JSON task and a plain-text task through each
selected provider and reports whether the output is schema-valid / non-empty.
Full-pipeline parity (all 5 migrated stages) is out of scope here — this checks
the provider contract with a stage-shaped schema.

Usage:
    python -m scripts.llm_provider_parity \
        --providers gemini openai \
        --gemini-model gemini-3.5-flash-lite \
        --openai-model gpt-4o

Keys are read from settings / env (GEMINI_API_KEY, OPENAI_API_KEY). A provider
with no key is skipped with a note.
"""

import argparse
import asyncio
import os

from app.providers.llm import get_llm_provider

# A storyboard-style structured schema (Gemini uppercase types on purpose —
# exercises the OpenAI provider's schema normalizer).
_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "index": {"type": "INTEGER"},
                    "summary": {"type": "STRING"},
                },
                "required": ["index", "summary"],
            },
        }
    },
    "required": ["scenes"],
}

_STRUCTURED_PROMPT = (
    "Split this micro-story into exactly 2 scenes. Return JSON with a 'scenes' "
    "array; each item has an integer 'index' (starting at 0) and a short 'summary'.\n\n"
    "Story: A knight enters a dark cave. He finds a sleeping dragon and retreats."
)

_TEXT_PROMPT = "Translate to English, one line: '용사가 동굴에 들어갔다.'"


def _key_for(provider_id: str) -> str | None:
    from app.config import get_settings

    s = get_settings()
    if provider_id == "gemini":
        return s.gemini_api_key or os.environ.get("GEMINI_API_KEY")
    if provider_id == "openai":
        return s.openai_api_key or os.environ.get("OPENAI_API_KEY")
    if provider_id == "anthropic":
        return s.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
    return None


async def _run(provider_id: str, model: str) -> None:
    key = _key_for(provider_id)
    if not key:
        print(f"[{provider_id}] SKIP — no API key configured")
        return
    provider = get_llm_provider(provider_id)

    # Structured
    try:
        result, usage = await provider.generate_structured(
            model, _STRUCTURED_PROMPT, _SCHEMA,
            api_key=key, meta={"stage": "parity_structured"},
        )
        scenes = result.get("scenes") if isinstance(result, dict) else None
        ok = isinstance(scenes, list) and all(
            isinstance(s, dict) and "index" in s and "summary" in s for s in scenes
        )
        print(f"[{provider_id}] structured: {'PASS' if ok else 'FAIL'} "
              f"scenes={len(scenes) if isinstance(scenes, list) else 'n/a'} "
              f"tokens={usage.total_tokens}")
    except Exception as e:  # noqa: BLE001
        print(f"[{provider_id}] structured: ERROR {type(e).__name__}: {e}")

    # Plain text
    try:
        text, usage = await provider.generate_text(
            model, _TEXT_PROMPT, api_key=key, meta={"stage": "parity_text"},
        )
        ok = bool(text and text.strip())
        print(f"[{provider_id}] text: {'PASS' if ok else 'FAIL'} "
              f"len={len(text)} tokens={usage.total_tokens}")
    except Exception as e:  # noqa: BLE001
        print(f"[{provider_id}] text: ERROR {type(e).__name__}: {e}")


async def _main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--providers", nargs="+", default=["gemini", "openai"])
    parser.add_argument("--gemini-model", default="gemini-3.5-flash-lite")
    parser.add_argument("--openai-model", default="gpt-4o")
    parser.add_argument("--anthropic-model", default="claude-opus-4-8")
    args = parser.parse_args()

    models = {
        "gemini": args.gemini_model,
        "openai": args.openai_model,
        "anthropic": args.anthropic_model,
    }
    for pid in args.providers:
        await _run(pid, models.get(pid, ""))


if __name__ == "__main__":
    asyncio.run(_main())
