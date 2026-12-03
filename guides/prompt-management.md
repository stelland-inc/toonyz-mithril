# Prompt Management

How to add or edit an AI prompt, and how to find out which prompt version produced a given output.

Delivered by epic #713. There is no UI — this is a workflow plus a Firestore query.

---

## The rule

**A prompt's text and its declared version can never disagree.** Editing prompt text without bumping the version used to be invisible; it now fails CI on both sides of the codebase.

This is enforced by a content hash recorded in a lockfile, regenerated only when you ask for it.

---

## Where prompts live

| | directory | registry to update | lockfile | version format |
|---|---|---|---|---|
| Frontend | `src/lib/ai/prompts/*.ts` | `src/lib/ai/prompts/lockRegistry.ts` | `prompts.lock.json` | `1.0.0` (semver) |
| Backend | `mithril-backend/app/prompts/*.py` | `mithril-backend/app/prompts/registry.py` | `mithril-backend/prompts.lock.json` | `v1` (bare) |

The two version formats differ deliberately and neither normalizes to the other — both are established and internally consistent. New templates match the side they live on. Nothing spans both lockfiles, and the one place it could matter (a cross-language parity test) compares hashes rather than version strings.

---

## Editing an existing prompt

```bash
# 1. Edit the template text AND bump its `version` field.
#      frontend:  version: '1.0.0'  ->  '1.1.0'
#      backend:   version="v1"      ->  "v2"

# 2. Regenerate the lockfile for the side you touched.
npm run prompts:lock                                    # frontend
cd mithril-backend && python -m scripts.prompts lock    # backend

# 3. Verify before pushing.
npm run prompts:lock:check
cd mithril-backend && python -m pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py -q
```

Step 2 is never automatic — not on build, not on test. Running it is the conscious act that says "yes, I meant to change this prompt."

**If you forget the version bump**, the lockfile check fails and names the template. That is the guard working. Bump the version and regenerate — do not regenerate on its own to make the red go away, which relocks the new text under the old version and is exactly the lie the guard exists to catch.

Behaviourally identical rewrites (whitespace, comment) still need a bump, because the hash covers the source. Cheaper to bump than to argue.

**Line endings do not affect the hash.** `hashPromptModule` normalizes CRLF to LF before hashing, so a lockfile written on Windows is valid on Linux CI. This was not always true — it caused a CI failure reporting *every* template as "source changed" when nothing had. If you ever see a guard failure naming templates you did not touch, suspect the hash function before suspecting the prompts. `promptLockfile.test.ts` has a regression test pinning this.

---

## Adding a new prompt

Inline prompt literals in `src/app/api/*` are rejected by the guard test, and the deferred-migration list is empty and asserted empty — there is nowhere to park one.

**Frontend**

1. Define the `PromptTemplate` in `src/lib/ai/prompts/<family>.ts` (`bg-sheet`, `character-sheet`, `manga`, `misc`, `storyboard`, `storyboard-editor`, `trailer`, or a new module).
2. If you created a new module, add it to `PROMPT_MODULE_FILES` in `lockRegistry.ts`. A module missing from that list sits outside the guard entirely.
3. Call through `callGeminiText` / `callGeminiImage` from `@/lib/ai/gemini`. Constructing `GoogleGenAI` directly in a route fails the guard.
4. Pass `promptVersion` in the call `meta` as a template attribute access (`myPromptV1.version`), not a string literal. The guard rejects literals.
5. `npm run prompts:lock`.

**Backend**

1. Define the `PromptTemplate` in `mithril-backend/app/prompts/<stage>.py` as `ACTIVE_<STAGE>_PROMPT`.
2. Import it into `ALL_PROMPT_TEMPLATES` in `app/prompts/registry.py`. Same trap as above — a template not in that list is unguarded.
3. `python -m scripts.prompts lock`.

---

## Recording provenance

So that a bad output can be traced back to the prompt that made it. Field names are identical on both sides — `promptId`, `promptVersion`, `promptHash`, `promptModel`, `stage`, `promptStamp` — so one query shape reads both.

**Backend (orchestrated jobs).** The handler appends to the job doc via `JobQueueService.append_prompt_provenance`.

**Frontend (direct routes).** A direct route has no job doc, so provenance rides back in the response body and the client writes it to a per-project ledger.

```ts
// in the route
import { buildPromptProvenance } from '@/lib/ai/prompts/provenance';

return NextResponse.json({
  ...payload,
  promptProvenance: buildPromptProvenance(mangaSuggestPaletteV1, MODEL, STAGE),
});
```

```ts
// in the caller (MithrilContext or the stage component)
import { recordPromptProvenance } from '@/components/Mithril/services/firestore';

await recordPromptProvenance(currentProjectId, data.promptProvenance);
```

`resolvedModel` must be the same variable handed to the provider call — **never** `template.model`. Several routes hardcode a model different from the one the template declares, so the declared default would be a lie.

`promptHash` is read from `prompts.lock.json` rather than computed at runtime, because a `render.toString()` hash changes under minification and would differ between dev and a production build. The lockfile is CI-guarded against the source, so reading it is equivalent.

---

## Finding out what a bad prompt version touched

The payoff. "v1.1.0 shipped a regression — which projects got it?"

```ts
query(
  collectionGroup(db, 'promptProvenance'),
  where('promptStamp', '==', 'character-analyze-v1@1.0.0'),
)
```

Direct-route provenance lives at `projects/{projectId}/promptProvenance`, one doc per (project, prompt version), with a `callCount`. Orchestrated jobs carry `promptProvenance` / `promptStamps` on the job doc.

**Granularity is per project, not per artifact.** This answers "which projects got the bad version", not "which frame is poisoned."

---

## What the guards actually check

Frontend — `src/lib/ai/prompts/__tests__/promptVersionGuard.test.ts` and the lockfile check:

- every Gemini wrapper call declares a template-derived `promptVersion`
- no new route bypasses the `@/lib/ai/gemini` wrapper
- exemption lists are not stale, and the deferred-migration list is empty
- lockfile matches the source, with no missing or orphaned entries

Backend — `tests/test_prompt_lockfile.py`, `tests/test_prompt_version_guard.py`:

- every LLM call declares a prompt version, and hardcoded literals are rejected
- every registered template is locked, with no orphans
- the guard's allowlist is empty

Both run in CI (`.github/workflows/ci.yml`, job `prompt-guards` for the backend).

---

## Known exemptions

Five routes still call Gemini directly and so reach no logger: `datasets/evaluate`, `datasets/repair`, `generate_prop_sheet/detect`, `generate_prop_sheet/generate-image`, `manga/generate-storyboard`. (`nano_banana` is a passthrough with no authored prompt and is separately exempt.)

They are frozen in `BYPASSING_ROUTES` in the guard test — the list is asserted against the source, so it cannot grow. Do not add to it. `manga/generate-storyboard` has no frontend caller and is a deletion candidate rather than a migration one.

---

## Cross-language duplication

Five prompts once existed on both sides with nothing asserting they agreed. Four were resolved by deleting the frontend copy; one — `storyboard-editor/remix-image` — is kept on both sides because its live callers (`PanelEditor`, `ModelsLabStyleConverter`) have no backend job type.

That pair is held by `src/lib/ai/prompts/__tests__/storyboardEditorParity.test.ts`, which reads `mithril-backend/app/prompts/storyboard_editor.py` at run time rather than comparing against a checked-in snapshot — the failure mode being guarded is someone editing the Python prompt without knowing a TS copy exists.

**If you edit either side of that pair, you must edit both.** The test will tell you.

---

## Wording changes want an eval run

A prompt whose wording changed should be measured, not just relocked — see [ci-policy.md](ci-policy.md) for the eval workflow and baseline rules.

This constraint has been waived once, knowingly: the id-converter chunk prompt (`v1` → `v2`) shipped without an eval because no eval exists for that stage. It is unmeasured in both versions. Do not treat that as precedent — #724 tracks making the constraint satisfiable there.

---

## What this does not do

No runtime prompt selection, no A/B, no rollback without a deploy. Prompt text is bound to the deployed commit by design. That capability was scoped and deliberately not built — file an issue if there is something concrete to A/B.

**Temporary exception (#978, approved 2026-10-28).** Storyboard, Storyboard derive and Direction Analysis (video pass) pick one of two fixed character-reference slot texts per project from `settings/pipeline.characterRefFormat` (`id_only` / `id_appearance`; absent = the default text). It exists so the CEO and PD can compare the two formats by eye. Each slot text is hashed into the templates that render it (`CHARACTER_REF_FORMAT_HASH_EXTRA`, bumped and relocked), the chosen format is stamped on the storyboard scenes and recorded in the LLM call meta, and the value only selects among constants, never appearing in prompt text. No eval covers the new wording (same waiver as #977 C8). The switch is removed by the follow-up issue once a format is chosen; do not copy this pattern for other prompts.

**Temporary exception (#979, approved 2026-10-29).** The RC3 package's prompts run next to the current prompts on the same deploy, so the PD can compare the current pipeline (A) with RC3 (B) on copies of one project. The package sits in `mithril-backend/app/prompts/rc3/` byte-for-byte as delivered (`SHA256SUMS.txt` checks it; its `.gitattributes` stops CRLF conversion). RC3 prompts are never edited in this repo: a wording change comes from the package authors as a new RC3 release, with a version bump and relock. Each RC3 prompt is registered as its own template and locked like any other. RC3 runs only on its own admin-only path; no current template changes, and nothing chooses between RC3 and current text inside one call. No eval covers RC3 (same waiver as #978). The code lives on branch `rc3-test`; if RC3 is not adopted, the branch is dropped and this exception goes with it. Do not copy this pattern for other prompts.

**Amendment (#1077, package authors agreed 2026-12-03).** Two things are allowed next to the RC3 package, outside `app/prompts/rc3/`. First, Mithril-owned blocks: `LEARNED_RULES` (`rc3_learned_rules.py`) is appended after `RC3_PURPOSE_RULES` in both 02 variants, and `REVIEW_ITEMS` (`rc3_review_items.py`) is appended to 07. Each block starts empty, holds at most 15 lines and 2,000 characters, and every line carries an accepted rule ID. The package authors review every line before it ships and may reword it. A shipped line bumps the template version and is relocked. Second, sandbox-only candidates: with `RC3_CANDIDATES_ENABLED`, which refuses to start outside the sandbox, an eval project's `rc3Candidate` selects a registered, locked candidate 02 template. The package files themselves are still never edited here. See `intent/1077-rc3-accepted-rules-are-never-tried/spec.md` S2–S5.
