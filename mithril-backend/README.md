# Mithril Backend

Async job orchestrator for video generation pipeline.

## Running the tests

The dev extras (`pip install -e ".[dev]"`) include pytest-asyncio and pytest-xdist.

- **The whole suite** (the full regression at the end of a phase, once per seed 0, 1 and 12345) is two runs. Together they run every test:
  - everything but the slow tests, on four workers:

    ```
    PYTHONHASHSEED=0 python -m pytest tests -n 4 --dist loadfile -p no:cacheprovider -m "not slow"
    ```

  - the slow tests (`@pytest.mark.slow`: real timeouts, real concurrency), on their own in one process. CPU from other workers breaks what they measure, so they never share a run with the workers (decision X-B2):

    ```
    PYTHONHASHSEED=0 python -m pytest tests -p no:cacheprovider -m slow
    ```

  - Always set `PYTHONHASHSEED` with `-n`: every worker must collect the same test IDs.
  - `--dist loadfile` runs each file whole and in order on one worker.
  - Use at most four workers, and only one heavy run per machine at a time (testing policy, section D).
  - Without `-n 4` the suite runs in one process. That gives the same results, about 2.6× slower.
- **Tests of the modules you changed, and undo/mutation runs:** one process, without `-n`. Starting workers costs more than it saves on a few files.
- **Emulator tests** (`FIRESTORE_EMULATOR_HOST`) **and tests that depend on timing:** one process.
- **Changes to `tests/conftest.py`:** pytest loads it for CI's prompt-guard job too, which installs only `pytest pydantic jsonschema`. Check that job with those packages alone.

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

## Prompt content-hash lockfile (#715)

`PromptTemplate.content_hash` (`app/prompts/base.py`) hashes the `_render` builder's
source, plus any module-level constants it pulls in (declared per-template via
`_hash_extra=(...)`). `prompts.lock.json` pins `(version, hash)` for every template
in `app/prompts/registry.py`; CI (`.github/workflows/ci.yml` → `prompt-lockfile` job)
fails if a builder's source changes without a version bump.

```bash
python -m scripts.prompts lock    # regenerate prompts.lock.json — run after a deliberate version bump
python -m scripts.prompts check   # same check CI runs
```

New template: add it to `ALL_PROMPT_TEMPLATES` in `app/prompts/registry.py`, then
run `lock`. If its render body reads a module-level constant by name, pass that
constant's value via `_hash_extra=(...)` — otherwise the hash won't move when the
constant's text changes.

The frontend equivalent lives in `src/lib/ai/prompts/` (`lockHash.ts` +
`lockRegistry.ts`), with its own root-level `prompts.lock.json`: `npm run
prompts:lock` / `npm run prompts:lock:check`, guarded by
`src/lib/ai/prompts/__tests__/promptLockfile.test.ts` (part of `npm test`).

## Prompt provenance on job docs (#716)

Every handler that renders a registered `PromptTemplate` calls
`record_prompt_call(job_queue_service, job_id, TEMPLATE, resolved_model)`
(`app/services/prompt_provenance.py`) right after that LLM call succeeds.
`JobQueueService.append_prompt_provenance` (`app/services/firestore.py`) then
`ArrayUnion`s one entry onto the job doc per call — this is why multi-call
stages (story_adaptation: 6 calls, storyboard/story_splitter: several) end up
with one entry per call instead of the last call's stamp overwriting the rest:

```json
{
  "promptProvenance": [
    {"promptId": "story_adaptation", "promptVersion": "v1", "promptHash": "a3f9c21e88b0", "promptModel": "gemini-2.5-pro"}
  ],
  "promptStamps": ["story_adaptation@v1"]
}
```

`promptModel` is always the **resolved** model — the local variable actually
passed to `provider.generate_structured(...)`, which may be a
`{STAGE}_LLM_MODEL` override — never `PromptTemplate.model` (the declared
default). Same camelCase field family as the #566 artifact-provenance work,
even on otherwise snake_case job docs, since these fields are consumed
frontend-side (#712) alongside other camelCase `result` fields.

Stamping is best-effort: every call site wraps `record_prompt_call` in its own
`try/except`, so a Firestore hiccup logs a warning and never fails the job.

Query "every artifact produced by prompt X at version Y":

```python
db.collection("jobs").where("promptStamps", "array_contains", "story_adaptation@v1")
```

No backfill — documents written before this shipped simply lack the fields;
consumers must tolerate their absence.

## Migrating inline prompts into app/prompts (#717)

Every backend handler making an LLM call now renders from a registered
`PromptTemplate` in `app/prompts/` — no inline prompt text left in a handler
body. Each migration was a **pure move**: same text, `v1`, verified
byte-identical against the pre-move function (either an existing test that
already asserted on the rendered text, or an inline before/after string
comparison run during the move).

Two call conventions both count as "making an LLM call" for this purpose:
- `provider.generate_structured(...)` / `provider.generate_text(...)` — pass
  `meta={"stage": ..., "prompt_version": ACTIVE_X_PROMPT.version}`.
- A raw `genai.Client(...).models.generate_content(...)` call that bypasses
  the provider abstraction (most image-generation handlers) — call
  `log_ai_call(stage=ACTIVE_X_PROMPT.id, prompt_version=ACTIVE_X_PROMPT.version,
  model=..., latency_ms=..., status=...)` (`app/providers/llm/gemini.py`,
  same convention `app/providers/image/gemini.py` already used) right after
  the call succeeds.

`tests/test_prompt_version_guard.py` statically (AST, not a mock) asserts
every `generate_structured`/`generate_text`/`call_gemini` call site in
`app/workers/handlers/*.py` has a `meta={"prompt_version": ...}` literal —
CI fails immediately if a new handler adds an LLM call without one. The
allowlist is empty; a real gap should get a template, not an allowlist entry.

Two calls not in the issue's original grep-derived handler list were caught
by this guard while it was being written: `storyboard_generation.py`'s
`storyboard_derive` two-stage call (bare `"prompt_version": "v1"` literal
disconnected from any template) and two judges'
`call_gemini(...)` calls (`character_labeling_judge.py`,
`episode_split_judge.py` — `call_gemini` isn't `provider.generate_structured`,
so an AST check that only matched the latter would have missed them).