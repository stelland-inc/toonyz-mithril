# Plan: RC3 clips name the reference images they send

Source: intent/1005-rc3-clip-images-have-no-names/intent.md, spec.md
Issue: #1005 (child of #979)
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-04

## Context
An RC3 clip sends Seedance the start frame and the shot's sheets as numbered reference images,
but prompt 06's text never says which image is which. Two `ready` sandbox plans also leak raw
`(CHAR:…)` asset IDs into every prompt. This plan does three things at clip submit, and leaves
prompt 06 untouched:

- puts a roster before the prompt (`Image 1 is the opening frame.` / `Image N: <name> (<kind>).`);
- rewrites the tags in the text to `(Image N)`, or removes them;
- stores the sent text as `sentPrompt` beside the unchanged `providerPrompt`.

There is no gate (spec D8). The core logic is built and measured first. The handler is wired only
after the probe says go.

**Requirement IDs.** Spec decisions D1–D11; intent outcomes O1 (each image named), O2 (no raw ID
reaches Seedance), O3 (prompt 06 unchanged; model text and sent text both stored), O4 (opening
frame line when there are no sheets).

**Tree.** The uncommitted `intent/999-*` edits and the `.env.sandbox.example` deletion stay out
of these commits.

**Deviation from the spec.**
- `asset_names` takes asset IDs plus `assetSources`, not the direction's `assets` list. The kind
  comes from the `CHAR:` / `ITEM:` / `BG:` prefix and the entity ref is the rest of the ID
  (`rc3_direction.py:15-17`). This matches what the handler already has, and the test fixture
  has no `assets` list.
- `bind_clip_prompt` takes `language: "en" | "ko"` until the probe picks one. After the go, the
  winning language becomes a module constant and the parameter is dropped.

## Amendment 2026-11-04: paid probe waived
Rafi waived steps 4 and 5's measurement (the paid render, about $11). The dry run (step 3) ran
and was kept. Spec D8 said the change merges only on a probe go; this amendment replaces that with:
- Roster wording is fixed to English now (the pipeline A precedent); `bind_clip_prompt` has no language parameter.
- Step 9 renders 2-3 clips instead of one: one Korean no-tag plan (mJAI `878f0fe7`) and one English tagged plan
  (WUQo `b8431a51`). The PD checks identity and sheet-layout bleed by eye. No blind arms, no go/no-go number.
- Risk accepted: no measured proof the roster helps; stella's #979 A/B runs on an unmeasured change.
  Revert is cheap (no gate, RC3 sandbox only).
- Dry run result on sandbox (4 `ready` plans, 60 jobs): 0 raw tags in sent text, 0 roster/payload mismatches,
  91 sheets, 0 generic-name fallbacks, 0 tags removed.

## Files that change

**Backend** (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/reference_binding.py` | Factor `_remove`'s spacing rules into `remove_matches(prompt, pattern)`; `_remove` calls it with `_PLACEHOLDER`. No behavior change. | D3 |
| `app/core/rc3_binding.py` (new) | `asset_names(asset_ids, asset_sources, glossary, story_pack) -> {asset_id: (name \| None, kind)}` (D5, D6). `bind_clip_prompt(prompt, request, names, language) -> {sent_prompt, roster, unbound_tags}`: numbers images with `ordered_references(start_url, None, ref_urls, ref_asset_ids)` (D2); roster block (D4, D7); tag rewrite with `\(?(CHAR\|ITEM\|BG):[^\s(),.;]+\)?`, known IDs to `(Image N)`, the rest removed via `remove_matches` (D3). Pure. | D2–D7 D11 O1 O2 O4 |
| `tests/test_rc3_binding.py` (new) | Roster for 0, 1, 3 and 9 sheets; skipped sheet; tag kept or removed, with and without parentheses; mid-sentence spacing; duplicate names get the variant cue; name fallbacks; no ID in output; `n` matches payload position | D2–D7 O1 O2 O4 |
| `scripts/probe_rc3_image_binding.py` (new) | `--dry-run`: static check over every `ready` plan with references (no writes, no spend). `--render`: the 6 shots × 3 arms of spec §6, submitted through `SeedanceProvider`, saved to S3 `rc3-probe/1005/` with a blind-label CSV. Credential loads guarded; never prints env values. | §6 |
| `app/workers/handlers/rc3_clip_generation.py` | After `clip_request` (:232): read the glossary (`get_id_converter_service().get_data`, a failed read means none), build names, bind, submit `sent_prompt`. Add `sentPrompt`, `imageRoster`, `unboundTags`, `imageBinding: true` to the `submitting` update. | D1 D9 O3 |
| `tests/test_rc3_clip_handler.py` | Fixture gets a fake id-converter service. `test_done_writes…` asserts the roster-prefixed `request.prompt`, an unchanged `providerPrompt`, and the new fields. New: tag in prompt is rewritten; glossary read fails gracefully; redo after a #998 edit binds the edited text. | D9 D10 O3 |

**Frontend** (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3ClipRosterEntry`; `Rc3Clip` gains optional `sentPrompt`, `imageRoster`, `unboundTags`, `imageBinding` | D9 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Clip` (:619): `sentPrompt` defaults to `providerPrompt`, `imageRoster` to `[]`, `unboundTags` to `[]` | D9 |
| `.../firestore/__tests__/rc3Runs.test.ts` | Defaults on an old clip doc; `isRc3ClipCurrent` unaffected by `sentPrompt` | D10 |
| `components/Mithril/Rc3Script/components/VideoSection.tsx` (+ test) | "Sent to Seedance" disclosure when `sentPrompt !== providerPrompt` (roster list + text); muted "removed" line for `unboundTags`; image number on each reference thumbnail, frame = 1 (`:205-240`) | O1 O3 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_video_binding_*` keys (ko + en), regenerated | — |

## Order of work
Backend core first, then measurement, then wiring. Each step leaves the tree green.

1. **Shared spacing helper** (D3). Done when `pytest tests/test_reference_binding.py` passes
   unchanged and `remove_matches` has its own cases.
2. **Binding core** (D2–D7, D11). Done when `pytest tests/test_rc3_binding.py` passes, including:
   - no output ever matches `(CHAR|ITEM|BG):`;
   - each roster `n` equals the image's index in `ordered_references` + 1;
   - a shot with no sheets yields only `Image 1 is the opening frame.` plus the prompt.
3. **Probe, dry run** (§6 static check). Done when `python scripts/probe_rc3_image_binding.py
   --dry-run --env-file sandbox/.env` over the 43 jobs reports 0 raw tags in sent text, 0
   number mismatches, and the count of generic-name fallbacks. That count is reviewed with Rafi
   before the render.
4. **Probe, render — paid, needs Rafi's say-so** (§6). About $11 for 18 clips, plus about $7 if
   no seed. Done when the PD has judged the blind CSV and the go/no-go is recorded in the
   intent folder (`probe.md`). **No-go stops the plan here.** Step 2's core stays committed
   and unused, or is reverted, per Rafi.
5. **Fix the roster language** (D4). Set the winning language as a constant and drop the
   parameter. Done when step 2's tests are updated and pass.
6. **Wire the handler** (D1, D9, O3). Done when `pytest tests/test_rc3_clip_handler.py` passes
   with the updated and new cases, and `pytest tests/test_rc3_video_core.py
   tests/test_rc3_video_route.py` still pass.
7. **Types and converter** (D9, D10). Done when `npx vitest run
   src/components/Mithril/services/firestore/__tests__/rc3Runs.test.ts` and `npx tsc --noEmit`
   pass.
8. **Stage 44 display + copy** (O1, O3). Done when the `VideoSection.test.tsx` cases pass
   (disclosure only when the texts differ, roster list, removed tags, thumbnail numbers),
   `npm run i18n:generate -- --check` passes, and `npm run lint` exits 0.
9. **Sandbox check — one paid clip, needs say-so.** Deploy the sandbox worker and Redo one mJAI
   `878f0fe7` multi-character shot. Done when the clip doc has `imageBinding: true`, the S3
   submit JSON prompt starts with the roster, and the stage 44 page shows it.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Step 4 is the riskiest: the probe can't separate arms** | 6 shots is small, and Seedance is noisy, so a tie tells us nothing | Seeded, or two repeats; judge per character, not per clip; a tie counts as no-go for Korean roster vs English (keep English, the pipeline A precedent) |
| Glossary names missing for this project | Roster falls back to "a character sheet", which binds nothing | Step 3 counts fallbacks before any spend |
| The tag regex eats real text | A line like `BG: night` in the prompt would be removed | Known IDs are matched first; unknown matches are listed in `unboundTags` and shown in the page, so it's visible; step 3 reviews every removal |
| The roster changes the clip in unwanted ways (sheet layout copied in) | Worse clips than today | Probe arm (a) vs (b)/(c) covers it; no-go stops before wiring |
| The handler test fixture hits real Firestore through the glossary read | Flaky or slow tests | Fake id-converter service in the fixture (step 6) |
| A #998 edit and the clip-current rule | Writing bound text into `providerPrompt` would mark every clip stale | Bound text only goes in `sentPrompt`; a step 7 test pins `isRc3ClipCurrent` unchanged |

## Rejected alternatives
- **Env gate (`RC3_IMAGE_BINDING_ENABLED`).** RC3 is sandbox-only; the probe needs no switch, and
  a gate means two paths and config drift (spec D8).
- **Reusing `resolve_placeholders` as-is.** It matches only `{C_…}` / `{I_…}`; RC3 text carries
  `(CHAR:…)` or no IDs at all (spec finding 2). Only `ordered_references` and the spacing rules
  are shared.
- **Binding at plan time (in the 06 handler).** Sheets with no image are skipped only at submit,
  so numbers fixed at plan time could be wrong. It would also change `generation`, the package
  output.
- **Names from `storyPack.display_name` first.** It covers only `_PRESENT` entities (11 on mJAI,
  no `_BEFORE_YOUNG`); the glossary entry covers every variant (spec finding 4).

## Proof
- D2 / O1: `test_rc3_binding.py` numbering cases; step 3 dry run reports 0 mismatches over 43 jobs.
- D3 / O2: `test_rc3_binding.py` no-raw-ID property; dry run reports 0 raw tags.
- D4: probe result recorded in `probe.md`; constant matches it.
- D5 / D6: `test_rc3_binding.py` fallback and duplicate-name cases; dry run fallback count.
- D7 / O4: `test_rc3_binding.py` no-sheet case.
- D9 / O3: `test_rc3_clip_handler.py` (sent vs provider prompt, new fields); the prompt-lockfile
  guard stays green (`python -m scripts.prompts check`); `rc3_templates.py` is untouched in the diff.
- D10: `rc3Runs.test.ts` current-rule case.
- D11: no lockfile change in the diff.
- UI: `VideoSection.test.tsx`; `npm run lint` exit code 0; `npx tsc --noEmit`.
- Measurement: baseline is none. Threshold: a bound arm beats today's text on per-character
  identity correct-rate, with no arm worse on motion (PD-judged, blind).

## Out of scope
Carried from the intent: timed motion beats in prompt 06, choosing the prompt's language,
blocking direction approval on missing sheets, locking a true first frame, pipeline A binding.
Deferred by this plan: the per-run `imageBinding` choice (spec §8), only if stella objects.
