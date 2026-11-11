# Plan: RC3 keeps one ID per place across runs

Source: intent/1016-rc3-place-gets-new-id-each-run/intent.md, spec.md
Issue: #1016
Status: done (steps 1–6; `L_NEW_` badge covered by a unit test, on-screen look optional)
Date: 2026-11-11

## Context

RC3 prompt 01 has no place-ID rule, so the same place gets a different ID per run
(`L_HOSPITAL_ER` vs glossary `L_HOSPITAL_PRESENT`). Spec (accepted): append a Mithril place-ID
block after the #1010 language block, story template only, v2 → v3; probe prompt 01 before/after on
recorded inputs. Backend only, no gate, package files untouched.

The spec numbers its decisions D1–D8 and states pass criteria in §6; it has no `R` list. Steps below
cite D-numbers and §6 instead. Gap: none — every D and the §6 pass line map to a step and a proof.

## Files that change

Backend only (`mithril-backend/`). No frontend change.

| File | Change | Req |
|------|--------|-----|
| `scripts/probe_rc3_place_ids.py` (new) | Reruns 01 from recorded `01_story_understanding.json`, `--prompt recorded\|current`, `--runs`, `--out`; classifies `location_id` as glossary / new / other | §6, D8 |
| `app/prompts/rc3_place_ids.py` (new) | `RC3_PLACE_ID_RULES` constant, spec §4 text verbatim | D1, D2, D3, D4 |
| `app/prompts/rc3_templates.py` | story render appends block after `language_lines(STORY)`; story `version="v3"`; `_hash_extra` += block; docstring | D1, D5 |
| `prompts.lock.json` | relocked `rc3_story_understanding` only | D5 |
| `tests/test_rc3_templates.py` | story render = package + language + place block; story `v3`, others `v2`; block in story hash only | D1, D5 |
| `tests/test_rc3_place_ids.py` (new) | block content checks (header, `L_NEW_`, `source_refs`, `LOCATION`, `facts`), no stage other than story renders it | D2, D4 |
| `tests/test_rc3_script_handler.py:295` | `prompt_version` `"v2"` → `"v3"` | D5 |
| `tests/test_rc3_probe_place_ids.py` (new) | pure classifier: glossary / `L_NEW_` / other; empty glossary | §6 |

Not changed: handler, `rc3_script.py`, `rc3_calls.py`, `app/prompts/registry.py` (already imports
the template object), models, routes, config, package `app/prompts/rc3/**`.

## Order of work

1. **Probe script** (§6). `scripts/probe_rc3_place_ids.py`, pattern from
   `scripts/probe_glossary_item_variance.py` (`--env-file` via `load_dotenv` before `app.config`,
   utf-8 stdout). Reads `projects/{p}/rc3Runs` (read-only), picks the `rc3_story_understanding`
   entry of `calls[]`, downloads its `s3Key` JSON (`request.system`, `request.user`). System text =
   recorded (`--prompt recorded`) or `ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.render()`
   (`--prompt current`). Call via `get_llm_provider("gemini").generate_structured(...)` with the same
   args as `call_stage` (`rc3_calls.py:217`): `rc3_script.gemini_schema("story")`,
   `GEMINI_SCHEMA_FORMAT`, `resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS)`,
   `_thinking_budget_for(model)`, model from the run's `model`. No `CallRecorder` (it writes S3).
   Glossary `LOCATION` IDs via `load_id_converter_doc` + `rc3_script.glossary_entries`. Classifier is
   a pure function in the script, unit-tested. Prints per run: IDs, class, `source_refs`, usage; sums
   cost tokens. `--out` local JSON.
   Done when: `pytest tests/test_rc3_probe_place_ids.py` green; `--help` runs; no Firestore/S3 write
   call in the file (grep `set(|update(|upload_`).
2. **Baseline, paid — ask Rafi first** (§6 step 1). `python scripts/probe_rc3_place_ids.py
   --env-file sandbox/.env --project 7cgUYuQ2rWZ4i2vJcahj --project UP4g0O8q5aE1Tos2SPUB
   --prompt recorded --runs 3 --out <scratch>/baseline.json`. 6 calls, ~$0.5–0.75.
   Done when: table of 6 runs recorded in `plan.md` §Proof (other-count, hospital ID, alley ID).
3. **Place block** (D1–D4). New `app/prompts/rc3_place_ids.py` with §4 text verbatim; docstring
   mirrors `rc3_language.py` (why outside package, removal when RC3 ships its own rule). Tests in
   `tests/test_rc3_place_ids.py`. Not wired yet.
   Done when: `pytest tests/test_rc3_place_ids.py tests/test_rc3_templates.py` green (templates
   untouched still green).
4. **Wire + v3 + relock** (D1, D5). `rc3_templates.py`: `_render_story_understanding` returns
   `_system_text(STORY_UNDERSTANDING_TEXT, STORY) + "\n\n" + RC3_PLACE_ID_RULES`; version `v3`;
   `_hash_extra` adds the block. Update `test_rc3_templates.py` (render, versions, hash moves when the
   block changes) and `test_rc3_script_handler.py:295`. Then `python -m scripts.prompts lock`.
   Done when: `git diff prompts.lock.json` touches only `rc3_story_understanding`;
   `python -m scripts.prompts check` green; `pytest tests/` green;
   `test_prompt_files_match_delivered_checksums` green (package bytes unchanged).
5. **After, paid — ask Rafi first** (§6 step 2). Same command, `--prompt current`, `--out
   <scratch>/after.json`. Rafi reads every extra `L_NEW_` entry.
   Done when: §6 pass holds on all 6 runs, recorded in `plan.md` §Proof. On fail: one §4 wording
   change → step 4 again with a bump to v4 (never relock new text under v3) → step 5 once. Second fail: stop, back to intent.
6. **Sandbox deploy + one normal RC3 run** (§6 end-to-end look). Push to `sandbox`, run RC3 on one
   part of `UP4g0O8q5aE1Tos2SPUB` (paid at normal run cost — ask first). Done when: run doc
   `calls[0].promptVersion == "v3"`, script places ⊆ {glossary, `L_NEW_*`}, sheets step shows
   `L_NEW_` place with #1013's "not in glossary" badge.

Each step is one commit (2 and 5 commit only the `plan.md` Proof update).

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 4/5 — rule last after long prompt is ignored** | outcome fails, wasted paid runs | probe on recorded inputs isolates prompt effect; one wording retry budgeted |
| Recorded `request.system` ≠ what v2 renders today | baseline not comparable | both recorded runs are v2 (`calls[].promptVersion`); probe prints the recorded version and refuses non-v2 for `recorded` mode |
| Relock touches other templates | relock-without-bump failure CI guards against | Done-when check: lock diff only on story key |
| Wording retry reuses v3 | locks new text under old version | step 5 rule: any retry bumps to v4 |
| Probe drifts from handler call args | after-numbers not what prod does | probe imports the handler's constants/helpers, not copies |
| Gemini nondeterminism with n=3 | pass could be luck | accepted in intent (3 runs each); pass needs all 6, not a share |

## Rejected alternatives

- **Edit `01_story_understanding.txt`** — breaks `SHA256SUMS.txt` / package test; spec D1.
- **Put the rule inside `rc3_language.py`** — couples two removals (#1010 D10); spec D1.
- **Probe via `call_stage` with a stub recorder** — `CallRecorder.record_call` uploads to S3;
  stubbing it in a script hides that; calling the provider directly is shorter and plainly write-free.
- **Rerun the full handler (01+02) for measurement** — doubles cost; fact 4 makes the story pack
  bound the script.
- **Code rewrite of non-glossary IDs to a parent** — out of scope (intent).

## Proof

- D1/D5 render + version + hash: `pytest tests/test_rc3_templates.py tests/test_rc3_script_handler.py`.
- D2–D4 block text: `pytest tests/test_rc3_place_ids.py`.
- Package untouched: `test_prompt_files_match_delivered_checksums`; `git diff --stat app/prompts/rc3/` empty.
- Lockfile: `python -m scripts.prompts lock` then `python -m scripts.prompts check`; diff only on `rc3_story_understanding`.
- Probe classifier: `pytest tests/test_rc3_probe_place_ids.py`.
- §6 measurement — baseline (from intent, 1 run each): `other` = 1 (`L_HOSPITAL_ER`), hospital on
  glossary 1/2, alley `L_NEW_` 0/1. Threshold (all 6 v3 runs): `other` = 0; hospital
  `L_HOSPITAL_PRESENT` 6/6; expected glossary IDs used; `UP4g…` alley `L_NEW_*` 3/3; extra `L_NEW_`
  read by Rafi. Results table filled in at steps 2 and 5.
- **Baseline (step 2, 2026-11-11, v2 recorded prompt, gemini-2.5-pro, 3 runs per project):**

  | Project | Run | glossary | new | other | Hospital | Alley |
  |---|---|---|---|---|---|---|
  | `7cgUYuQ2…` | 0 | 3 | 0 | 0 | `L_HOSPITAL_PRESENT` | `L_ACCIDENT_ALLEY_PRESENT` |
  | `7cgUYuQ2…` | 1 | 3 | 0 | 0 | `L_HOSPITAL_PRESENT` | `L_ACCIDENT_ALLEY_PRESENT` |
  | `7cgUYuQ2…` | 2 | 3 | 0 | 0 | `L_HOSPITAL_PRESENT` | `L_ACCIDENT_ALLEY_PRESENT` |
  | `UP4g0O8q…` | 0 | 0 | 0 | 3 | `l-hospital` | `l-alley` (home: `l-newlywed-home`) |
  | `UP4g0O8q…` | 1 | 2 | 0 | 1 | `L_HOSPITAL_PRESENT` | `l-alley-near-apartment` |
  | `UP4g0O8q…` | 2 | 2 | 0 | 1 | `L_HOSPITAL_PRESENT` | `L_ALLEYWAY_NEAR_HOME` |

  Runs with any `other` ID: 0/3 on `7cgUYuQ2…`, 3/3 on `UP4g0O8q…` (5 `other` IDs in all). Hospital on glossary 5/6. `UP4g…` alley `L_NEW_*` 0/3. `new` = 0 everywhere,
  so no run marks a missing place. Cost: 82,143 input + 18,090 output tokens. Raw JSON in the session
  scratchpad (`baseline.json`), not committed.
  Note: run 0 of `UP4g…` coined lowercase-kebab IDs for all three places, a worse miss than the intent saw.
- **After (step 5, 2026-11-11, v3 current prompt, gemini-2.5-pro, 3 runs per project):**

  | Project | Run | glossary | new | other | Extra `L_NEW_` (beyond expected alley) |
  |---|---|---|---|---|---|
  | `7cgUYuQ2…` | 0 | 3 | 1 | 0 | `L_NEW_UNKNOWN_PRESENT_DAY_LOCATION` (P0001, P0002) |
  | `7cgUYuQ2…` | 1 | 3 | 0 | 0 | |
  | `7cgUYuQ2…` | 2 | 3 | 0 | 0 | |
  | `UP4g0O8q…` | 0 | 2 | 2 | 0 | `L_NEW_UNSPECIFIED_PROLOGUE_LOCATION` (P0002, P0003, P0006, P0007) |
  | `UP4g0O8q…` | 1 | 2 | 1 | 0 | |
  | `UP4g0O8q…` | 2 | 2 | 2 | 0 | `L_NEW_HONG_KONG` (P0020, P0021, P0027) |

  Mechanical pass line: `other` 0 on 6/6 (baseline 3 of 6 runs had some). Hospital
  `L_HOSPITAL_PRESENT` 6/6 (baseline 5/6). Expected home/alley glossary IDs used 6/6. `UP4g…` alley
  `L_NEW_ALLEY_NEAR_HOME` 3/3 (baseline 0/3), refs among P0211/P0212/P0230/P0268 as expected.
  Pending Rafi's read: the 3 extra `L_NEW_` entries above (2 look like vague "unknown/prologue
  location" placeholders, 1 a named city). Cost: 84,081 input + 22,841 output tokens.
- **After, v4 retry (step 5 retry, 2026-11-11):** v3 produced placeholder places
  (`L_NEW_UNKNOWN_PRESENT_DAY_LOCATION`, `L_NEW_UNSPECIFIED_PROLOGUE_LOCATION`, both citing paragraphs
  that name no place), so the §4 last bullet got two sentences (only named or clearly shown places;
  no placeholder for an unnamed place) and the story template went to v4 (relocked, 085d18e21911).
  Same probe, `--prompt current --runs 3`:

  | Project | Runs | glossary per run | new per run | other |
  |---|---|---|---|---|
  | `7cgUYuQ2…` | 3 | 3, 3, 3 | 0, 0, 0 | 0 |
  | `UP4g0O8q…` | 3 | 2, 2, 2 | 1, 1, 1 (`L_NEW_ALLEY_NEAR_HOME` each) | 0 |

  Pass line holds on 6/6: `other` 0; hospital `L_HOSPITAL_PRESENT` 6/6; expected home and alley
  glossary IDs 6/6; `UP4g…` alley `L_NEW_ALLEY_NEAR_HOME` 3/3. No extra `L_NEW_` entry in any run: both
  placeholders and `L_NEW_HONG_KONG` are gone. Cost: 84,399 input + 27,410 output tokens. v4 is the
  version that ships; v3 is not used.
- **Sandbox end-to-end (step 6, 2026-11-11):** `UP4g0O8q…` was deleted, so Rafi ran one normal RC3
  job in a new project, `OFfO2U7z0zypHCxTz8sG`, job `7c9d5589-ff17-4dbf-a274-1e443fa11779` (status
  `ready`, gemini-2.5-pro). Read-only check of the run doc:
  - `calls`: `rc3_story_understanding` `v4` ok, `rc3_adaptation_script` `v2` ok.
  - Story-pack `locations[]` (4): all glossary LOCATION IDs (`L_TAEWOOK_HANGYEOUL_APARTMENT`,
    `L_ALLEY_ACCIDENT_SITE`, `L_HOSPITAL`, `L_HOSPITAL_EMERGENCY_ROOM`). `other` 0, `L_NEW_` 0.
  - Script `scenes[].location_ref`: apartment 2, alley 1, ER 1, all in the story pack.
  - Gap: the new glossary already lists the alley, so no `L_NEW_` place arose and the sheets-step
    "not in glossary" badge (#1013) was not exercised. The probe's `L_NEW_ALLEY_NEAR_HOME` 3/3 is the
    only `L_NEW_` evidence.
  - Badge covered by a unit test instead: #1013 is on `origin/sandbox` (since 2026-11-10), and
    `sheets.test.ts` ("flags an L_NEW_ place (#1016)…") shows a non-empty glossary plus an
    `L_NEW_ALLEY_NEAR_HOME` place gives a `glossaryGaps` entry and `inGlossary: false` on its row. Seeing
    the badge on screen is optional.
  - `checkErrors` = `DIALOGUE_SPEAKER_COUNT`, `VOICEOVER_DISABLED` (script-stage dialogue checks, not
    place IDs; not compared against a v2/v3 run of this project).
- Full suite: `cd mithril-backend && pytest` green. No frontend change, so no tsc/lint/i18n step.
- Verified on sandbox only. No prod data, no paid call without Rafi's go-ahead.

## Out of scope

From intent: characters and items; making two glossaries agree (#985); code rewrite of IDs; post-call
check (ships with #1013); Pipeline A place IDs. Deferred by plan: IdConverter's wrong inline tag
("L_ACCIDENT_ALLEY_PRESENT 앞 골목", #985).
