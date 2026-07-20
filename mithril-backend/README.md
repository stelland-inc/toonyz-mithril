# Mithril Backend

Async job orchestrator for video generation pipeline.

## Text LLM providers (per-stage, config-only)

Five text stages resolve their LLM provider and model from settings — no UI, no
job-payload override (see issue #585). Each stage defaults to Gemini and reproduces
its current model, so leaving the env unset changes nothing.

### Providers

| Provider ID | SDK | Structured-JSON strategy | API key |
|---|---|---|---|
| `gemini` (default) | `google-genai` | native `response_schema` + JSON repair | `GEMINI_API_KEY` |
| `openai` | `openai` | `response_format` (json_schema) | `OPENAI_API_KEY` |
| `anthropic` | `anthropic` | forced tool-use | `ANTHROPIC_API_KEY` |

Non-Gemini providers resolve their key from settings/env, not from the job payload.

### Per-stage env vars

Each stage takes `<STAGE>_LLM_PROVIDER` (default `gemini`) and `<STAGE>_LLM_MODEL`
(default = current model). Set both to switch a stage; provider + model are
independent per stage (e.g. Storyboard on Claude while IdConverter stays on a cheap
Gemini flash tier).

| Stage | Provider var | Model var | Default model |
|---|---|---|---|
| Story Adaptation | `STORY_ADAPTATION_LLM_PROVIDER` | `STORY_ADAPTATION_LLM_MODEL` | `gemini-2.5-pro` |
| ↳ reasoning passes | (same provider) | `STORY_ADAPTATION_REASONING_LLM_MODEL` | `gemini-2.5-flash` |
| Storyboard | `STORYBOARD_LLM_PROVIDER` | `STORYBOARD_LLM_MODEL` | `gemini-2.5-pro` |
| StorySplitter | `STORY_SPLITTER_LLM_PROVIDER` | `STORY_SPLITTER_LLM_MODEL` | `gemini-2.5-pro` |
| DirectionAnalysis | `DIRECTION_ANALYSIS_LLM_PROVIDER` | `DIRECTION_ANALYSIS_LLM_MODEL` | `gemini-2.5-pro` |
| IdConverter | `ID_CONVERTER_LLM_PROVIDER` | `ID_CONVERTER_LLM_MODEL` | `gemini-2.5-flash` |

Example — run Storyboard on Claude, everything else on Gemini:

```bash
STORYBOARD_LLM_PROVIDER=anthropic
STORYBOARD_LLM_MODEL=claude-opus-4-8
ANTHROPIC_API_KEY=sk-ant-...
```

### Notes / limitations

- **`temperature` is ignored on `anthropic`** — rejected by current Claude tiers
  (Opus 4.8/4.7, Sonnet 5, Fable 5). Steer via prompt.
- **`file_uri` (multimodal) is Gemini-only** — the IdConverter glossary call that
  attaches a source file works only on `gemini`; `openai`/`anthropic` raise
  `NotImplementedError`. The inline-text path works on all three.
- Parity check: `python -m scripts.llm_provider_parity --providers gemini anthropic openai`