# Plan: RC3 learns from PD corrections (phase 1)

Source: intent/1072-rc3-corrections-are-not-learned/intent.md, spec.md
Issue: #1072
Status: draft
Date: 2026-11-30

## Context

PD corrections to RC3 scripts are stored (`run.modelScript`, `run.edits`) but never read across runs. Phase 1 has
two parts.

**Production change (day 1):** a reason chip on script edits, behind `RC3_CORRECTION_SIGNALS_ENABLED` (default off).

**Offline, read-only scripts on sandbox data (days 5–6):**
1. **Collect** each corrected beat: the model's line against the final line.
2. **Label** it with a category.
3. **Count** categories across projects and PDs.
4. **Draft** a general rule for each recurring category.
5. **Export** accepted rules' corrections as draft #1073 cases.

An admin accepts rules by PR to `rules.yaml`. The scripts reuse `scripts/_sandbox.py` from #1073 step 1.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/config.py` | `rc3_correction_signals_enabled: bool = False` (comment cites #1072) | S1, B1 |
| `mithril-backend/app/api/routes/rc3_approvals.py` | `/config` returns `correctionSignals` | B1 |
| `src/lib/rc3/useRc3Config.ts` | `correctionSignals?: boolean` | B1 |
| `mithril-backend/app/core/rc3_corrections.py` (new) | `CATEGORIES`, `CANDIDATE_EXCLUDED`, `is_category` | S2, B2 |
| `src/lib/rc3/correctionCategories.ts` (new) | Category IDs → literal translation keys | S2, F4 |
| `mithril-backend/app/models/job.py` | `category: str \| None = None` on `Rc3ScriptEditRequest` | B3 |
| `mithril-backend/app/api/routes/rc3_script_jobs.py` | Validate `category`, pass it to `apply_script_edit`; `bad_category` → 400 | B3 |
| `mithril-backend/app/services/firestore.py` | `apply_script_edit(..., category=None)` stamps it beside `reason` | B4 |
| `mithril-backend/tests/test_rc3_script_edit_category.py` (new) | T1 | T1 |
| `src/app/api/rc3-script/orchestrator/edit/route.ts` | Forward `category` | R1 |
| `src/components/Mithril/Rc3Script/hooks/useRc3ScriptEdit.ts` | `category?` on `Rc3ScriptEditInput` | F1 |
| `src/components/Mithril/Rc3Script/components/ScriptBeatEditor.tsx` | Chips under the reason field; category in the edit log | F2, F3 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 15 keys | F4 |
| `mithril-backend/scripts/rc3_corrections/__init__.py` (new) | Package | — |
| `mithril-backend/scripts/rc3_corrections/collect.py` (new) | O1 | O1, S4, S5 |
| `mithril-backend/app/prompts/rc3_correction_label.py` (new) | `ACTIVE_RC3_CORRECTION_LABEL_PROMPT` `v1` | O2, P1 |
| `mithril-backend/scripts/rc3_corrections/label.py` (new) | O2 | O2, S12 |
| `mithril-backend/scripts/rc3_corrections/count.py` (new) | O3 and both reports | O3, S7 |
| `mithril-backend/app/prompts/rc3_rule_draft.py` (new) | `ACTIVE_RC3_RULE_DRAFT_PROMPT` `v1` | O4, P1 |
| `mithril-backend/scripts/rc3_corrections/draft.py` (new) | O4 | O4 |
| `mithril-backend/scripts/rc3_corrections/rules.yaml` (new) | Empty list with a header comment on its fields | S8, S11 |
| `mithril-backend/scripts/rc3_corrections/consent.yaml` (new) | Project IDs with consent; shared with #1073 | S9 |
| `mithril-backend/scripts/rc3_corrections/export.py` (new) | O5 | O5 |
| `mithril-backend/app/prompts/registry.py` + `prompts.lock.json` | Register both templates and relock | P1 |
| `.gitignore` | `mithril-backend/.rc3_corrections/` | S6 |

## Order of work

After each backend step: the touched tests and `.venv/bin/ruff check app scripts tests`. After each frontend step:
`npx tsc --noEmit`. Per intent P1, only T1 and the lockfile tests are added. The scripts are checked by running them.

### Day 1: the production change

1. **Switch** (S1, B1). Add the setting, `correctionSignals` in `/config` and the config type field.
   Done when: `/config` shows `correctionSignals: false` by default (checked in T1, step 3).

2. **Categories** (S2, B2).
   - `rc3_corrections.py` holds `CATEGORIES`, a tuple of the 14 IDs in the spec's order, plus
     `CANDIDATE_EXCLUDED = {"wording", "other"}` and `is_category`.
   - `correctionCategories.ts` holds `RC3_CORRECTION_CATEGORIES` as an array of `{ id, key }`, where each `key` is a
     literal such as `'rc3_correction_cat_speech_level_wrong'`.

   Done when: both compile, and the lists match by eye.

3. **Edit route** (B3, B4, T1).
   - The request model gets `category`.
   - The route: with the switch on, it refuses a value `is_category` doesn't accept, using
     `_edit_error("bad_category")`, and adds `"bad_category": 400` to `_EDIT_STATUS`. With the switch off, it
     drops the value.
   - It passes `category` to `apply_script_edit`. The new keyword defaults to `None`, so no other caller changes.
   - When `category` is set, the stamped record gets `"category": category`. Otherwise the key is absent.
   - `test_rc3_script_edit_category.py`, following the existing script edit route tests:
     - switch on with a category: the record carries it
     - switch on with an unknown ID: 400 `bad_category`, and nothing written
     - switch off: the record has no `category` key, so it equals today's
     - `/config` default

   Done when: T1 passes.

4. **Proxy and hook** (R1, F1). The route adds `category?: string` to `Rc3ScriptEditBody` and forwards
   `category: body.category`. The hook adds `category?: string` to `Rc3ScriptEditInput`.
   Done when: `npx tsc --noEmit` is clean.

5. **Chips and log** (F2, F3, F4).
   - `ScriptBeatEditor` keeps a `draftCategory` state next to `draftReason`.
   - When `config.correctionSignals` is on, it renders a wrapping row of toggle chips under the reason field. They're
     built from `src/ui` primitives, single choice, and tapping the selected chip clears it.
   - The labels come from `RC3_CORRECTION_CATEGORIES` through `t(key)`.
   - `input.category` is set only when a chip is chosen.
   - The edit log shows `t(key)` beside the reason.
   - Translation keys (KO / EN):

     | Key | KO | EN |
     |---|---|---|
     | `rc3_correction_chips_label` | 수정 이유 유형 | Type of correction |
     | `rc3_correction_cat_event_missing` | 사건 누락 | Event missing |
     | `rc3_correction_cat_promise_terms_missing` | 약속 내용 누락 | Promise terms missing |
     | `rc3_correction_cat_cause_missing` | 원인 누락 | Cause missing |
     | `rc3_correction_cat_order_wrong` | 순서 오류 | Wrong order |
     | `rc3_correction_cat_place_time_merged` | 장소·시간 혼동 | Places or times merged |
     | `rc3_correction_cat_speaker_wrong` | 화자 오류 | Wrong speaker |
     | `rc3_correction_cat_spoken_line_in_action` | 대사가 행동 속에 있음 | Spoken line inside an action |
     | `rc3_correction_cat_speech_level_wrong` | 존댓말·반말 오류 | Wrong speech level |
     | `rc3_correction_cat_voice_off` | 말투·성격 불일치 | Doesn't sound like the character |
     | `rc3_correction_cat_tone_shifted` | 감정·분위기 변화 | Tone changed |
     | `rc3_correction_cat_invented` | 원작에 없는 내용 | Not in the source |
     | `rc3_correction_cat_too_long` | 너무 김 | Too long |
     | `rc3_correction_cat_wording` | 표현 다듬기 | Wording only |
     | `rc3_correction_cat_other` | 기타 | Other |

   - Then run `npm run i18n:generate`.

   Done when: `npm run lint`, `npm run i18n:check` and `npm run i18n:generate -- --check` pass. On sandbox, with the
   switch on and the worker restarted, an edit with a chip shows it in the log and stores it on `run.edits`.

### Day 5: collect, label, count

6. **Collect** (O1, S4, S5, S10).
   - `python -m scripts.rc3_corrections.collect [--project …]` calls `scripts._sandbox.prepare()` first.
   - It walks `projects/*/rc3Runs/*` with `get_db()`, skipping runs without `modelScript`.
   - For each beat ID in both `modelScript` and `script`, a beat is corrected when its text or speaker differs.
   - The PD category is the latest edit for that beat with a `category`. The reason is the latest non-empty one.
   - It marks the run approved when `run.approval.scriptDigest == run.views.scriptDigest` (the record
     `rc3_workflow.approve_script` writes).
   - It reads the source with `download_text_object(run.source.s3Key)`, splits it with
     `split_paragraphs(text, paragraph_split_mode(run))` and attaches the cited paragraphs.
   - It writes `.rc3_corrections/corrections.jsonl`, one row per corrected beat, with a stable `correctionId` of the
     form `{projectId}/{runId}/{beatId}`.

   Done when: it runs on sandbox and prints runs read, runs with edits, corrected beats, and how many of those are
   approved.

7. **Label template and script** (O2, S12, P1).
   - `rc3_correction_label.render(before, after, paragraphs, neighbours, categories)` lists the categories with their
     one-line meanings from the spec. The response schema is `{category, confidence, evidence}`. Register it and
     relock.
   - `label.py`:
     - For rows without a PD category and without a label at the current template version, it calls Gemini
       (`generate_structured`, `meta={"stage": "rc3_correction_label", "prompt_version": …}`), 4 at a time.
     - An unknown category becomes `other`.
     - It appends to `labels.jsonl` with `source: "model"` and the version. PD-category rows are written with
       `source: "pd"` and no call.
   - The first run is the backfill.

   Done when: every row in `corrections.jsonl` has a label, and a second run makes no calls.

8. **Count and reports** (O3, S7, S12).
   - `count.py [--min-projects 2] [--min-pds 2] [--floor 0.6]` joins corrections and labels, using approved rows only.
   - Per category it counts beats, projects and PDs. Labels below the floor are counted in a separate column.
   - Candidates are categories that meet both minimums and aren't in `CANDIDATE_EXCLUDED`.
   - `cross_project.md` gets the counts table, the candidates, the PD-vs-model agreement where both exist, and the
     number of runs and beats read. It has no quotes.
   - `projects/<projectId>.md` gets that project's corrections with before and after, the evidence and the category.

   Done when: the reports are written, and the cross-project report contains no text from any `before`, `after` or
   paragraph. Check with a quick script that searches it for those strings.

### Day 6: draft, rules, export

9. **Rule draft template and script** (O4, P1).
   - `rc3_rule_draft.render(category, meaning, cases)` sends up to 12 cases (before, after and cited paragraphs) and
     asks for one rule that names no character, place or work, with exceptions and confidence. Register it and relock.
   - `draft.py`: for each candidate whose category has no `accepted` or `rejected` entry in `rules.yaml`, it calls the
     template.
     - A draft containing any entity name from the cases' StoryPacks (from `rc3_script.entity_names`) is drafted once
       more. If it still contains one, it's reported as "needs a person to word it".
     - Drafts are appended to `cross_project.md` under "Rule drafts", with their evidence counts.

   Done when: candidates (if any) have drafts in the report.
   - *Entity IDs carry romanized names (`C_NARIN_PRESENT`), and the cases' speakers and paragraphs are full of them, so
     `draft.py` swaps each ID for "Character N" / "Place N" / "Item N" (numbered per case) before rendering. The leak
     check also treats any entity ID in a draft as a name. The template text is unchanged.*
   - *Checked on a copy of the report with `--min-projects 1 --min-pds 1`: four candidates, four drafts, none naming a
     character. A failed model call is reported as a failure, not as "no draft".*

10. **Rules and consent files** (S8, S9, S11). `rules.yaml` starts as `[]`, with a header comment listing the fields
    and that an admin approves changes. `consent.yaml` lists the sandbox project IDs with consent; per #1073 D2, that's
    every project we hold. `draft.py` and `export.py` validate `rules.yaml` against the S8 fields, and fail on a
    malformed entry.
    Done when: both files load.
    - *Both load: `rules.yaml` as `[]`, `consent.yaml` with 6 project IDs.*

11. **Export** (O5). `export.py`:
    - For each `accepted` rule, and each correction in its category from a project in `consent.yaml`, it finds or
      creates the draft case `eval/data/rc3/<projectId>_<runId[:8]>/`, using #1073's `case.py` model. A new case is
      created through #1073's `draft_case --from-run` logic, so it gets `source.txt`, `glossary.json` and
      `paragraph_split` (#1073 S10, S11).
    - It adds the model's line to `must_not`, and for `speech_level_wrong` / `voice_off` adds the PD's line as a
      `characters` note. Each item is tagged with the rule ID, and `draft: true` is kept.

    Done when: with a test entry in a local copy of `rules.yaml`, the export writes a draft case that #1073's loader
    reads with `--include-drafts`.
    - *Changed: items carry no rule tag. #1073's grader asks "Does the script say or show that `<must_not>`?", so a tag
      would end up in its question. Each case gets a `corrections.yaml` beside `case.yaml` recording rule, correction
      and item (`load_case` ignores it). A key listed there is never added again, so a PD's deletion sticks. The model's
      line goes in as a statement, `the script has the line "…" (word for word or nearly)`, so the grader looks for the
      line rather than its meaning. Whether a `must_not` suits `speech_level_wrong` / `voice_off` at all is still open.*
    - *Checked with a test R001 on a scratch copy of `narin_ep01`: 2 items added, the project without consent skipped, a
      second run added nothing, and `load_case` reads the result. The case is checked against `Case` before it's
      written.*

12. **Sandbox run.** Run collect → label → count → draft on sandbox. Attach `cross_project.md` to the PR. It's safe
    to share because it has no quotes.
    - *Ran 2026-12-01: 74 runs read, 9 with `modelScript`, 8 with edits; 10 corrected beats in 7 runs (6 projects), all
      approved and labeled. **No candidates**: every correction is from one PD, so no category reaches 2 PDs (intent
      D6). `draft` wrote "No candidate needs a draft". The report has no Korean text.*
    - *Tried `--min-pds 1` on a copy: `order_wrong` (2 projects) and `too_long` (3) were drafted. Neither should be
      accepted on one PD's evidence. The `too_long` draft ("only the single most essential statement") would also
      work against the `promise_terms_missing` correction, where the PD put a promise's terms back.*
    - *Open: if production has one PD editing most scripts, the D1 threshold will rarely produce a candidate. One option
      is a stricter single-PD route (at least 3 projects, marked "single PD" in the report). That changes D1 and O3, so
      it's an admin decision.*

## Risks

- **Few corrections on sandbox.** Counting may find no candidates (intent D6). The report says how much it read, and
  that result is valid.
- **Old edits carry `reason` text but no `category`.** They're labeled by the model and count normally. The PD's
  reason is passed to the label template as a hint.
- **The worker and API not restarted on sandbox.** The API reloads, but the edit route runs in the API, so step 5's
  sandbox check needs only the API. The switch must be set in `sandbox/.env`.
- **Drafts leak a name the StoryPack doesn't list,** such as a nickname. An admin reads every draft before it goes
  into `rules.yaml` (S11).

## Rejected alternatives

- **Count edits instead of corrected beats.** Resets and edit-then-re-edit would double count or count undone work
  (spec S4).
- **Write labels back to Firestore.** That would be a production write from an offline script. Local files are enough
  in phase 1.
- **A page for accepting rules.** Two or three days of UI for a few admin decisions a month. A PR gives review and
  history for free.

## Proof

- `.venv/bin/python -m pytest tests/test_rc3_script_edit_category.py tests/test_prompt_lockfile.py
  tests/test_prompt_version_guard.py -q`, then the script edit route's existing tests
- `npm run lint`, `npm run i18n:check`, `npm run i18n:generate -- --check`, `npx tsc --noEmit`
- Manual: step 5's sandbox check, then step 12's report in the PR.

## Out of scope

Signals from re-runs, abandoned runs, 07 findings and comments; a review page; the scheduled job; the repair pass;
rules passed into 02; and unit tests for the offline scripts (intent P1).
