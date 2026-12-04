# Spec: RC3 learns from PD corrections (phase 1)

- **Issue:** #1072
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-30

Phase 1 only (intent P1): about 2 of the 6 days shared with #1073. One production change (a category on script
edits, behind a switch, default off). Everything else is offline scripts that only read.

---

## 1. Summary

A PD who edits a script beat can tap one reason chip, such as "Speech level wrong". The chip is stored with the edit.

Offline, by hand, three scripts then run against the edits:

1. **Label** every corrected beat: compare the model's line with the final line, and give it a category.
   - A PD's chip is taken as given.
   - Otherwise an LLM labels the beat from a fixed list of categories, using the source paragraphs the beat cites.
2. **Count** categories across projects and PDs, and list the ones that recur as candidates.
3. **Draft** one general rule per candidate, for a person to accept through a PR to `rules.yaml`.

An accepted rule's corrections can be exported as draft #1073 eval cases.

## 2. Facts (from code, sandbox `11701db45`)

1. **Edit request.** `Rc3ScriptEditRequest` (`app/models/job.py:1885`) has `beat_id`, `text`, `speaker`, `reason`,
   `reset` (`"beat" | "all"`) and `editor`.
2. **Edit route.** `edit_rc3_script` (`app/api/routes/rc3_script_jobs.py:151`) applies the edit to a copy, checks it,
   then calls `apply_script_edit`.
3. **Stored record.** `apply_script_edit` (`app/services/firestore.py`, from about line 6480) stamps each record as
   `{kind, beatId, field, before, after, reason, baseDigest, newDigest, by: {id, name}, at}` and appends it to
   `run.edits` (at most `MAX_SCRIPT_EDITS = 500`). The first edit copies the model's script to `run.modelScript`.
4. **Resets undo the PD's own edits.** `reset_beat` / `reset_all` (`app/core/rc3_script.py`) put the **model's** text
   back. A reset therefore means "my edit wasn't needed". It is not a correction of the model.
   - *The intent counted resets as correction signals. That is wrong, and this spec corrects it.*
   - The thing that does signal a bad draft is a re-run of the script. Re-runs are postponed (intent P1).
5. **Beats can't be added or removed.** An edit only changes a beat's `text`, or a dialogue beat's speaker. So beat IDs
   are the same in `modelScript` and `script`, and the two can be compared beat by beat.
6. **Frontend path.** The edit box is `ScriptBeatEditor.tsx`, which already has a reason field (`:273`) and shows the
   reason in the edit log (`:422`). It calls `useRc3ScriptEdit.save` (`hooks/useRc3ScriptEdit.ts`), which posts to
   `src/app/api/rc3-script/orchestrator/edit/route.ts`. That route builds the backend body field by field
   (`reason: body.reason`), so a new field has to be added there explicitly.
7. **Switches reach the page** through `GET /config` (`app/api/routes/rc3_approvals.py`), read with `useRc3Config`.
8. **Approval.** `approve_script` stores the approved `script_digest`. A run is "approved as it is now" when that
   digest equals `run.views.scriptDigest`.
9. **Source paragraphs.** `run.source.s3Key` holds the run's text, and `rc3_script.split_paragraphs` with
   `paragraph_split_mode(run)` gives the `P0001…` IDs that beats cite in `source_refs`.

## 3. Decisions

From the intent: P1 (phase 1 scope), the "2 projects, 2 PDs" threshold (D1, used as the default here), and that a
person accepts every rule.

New here:

- **S1: One switch.** `rc3_correction_signals_enabled` (`RC3_CORRECTION_SIGNALS_ENABLED`), default off, in no quality
  profile, exposed as `correctionSignals` in `/config`. With the switch off, no chips are shown, a `category` in a
  request is dropped, and stored records are exactly as today. The offline scripts don't depend on the switch.
- **S2: The category list, v1.**

  | ID | Meaning |
  |---|---|
  | `event_missing` | A required event, or its result, isn't in the beats |
  | `promise_terms_missing` | A promise, deal or request is shown without what was promised, to whom or on what condition |
  | `cause_missing` | A reaction or action has lost the action or line that causes it |
  | `order_wrong` | Events, or a character realising something, happen in a different order from the source, or a reveal comes too early |
  | `place_time_merged` | Two places or time layers (dream, flashback, reality) are merged into one |
  | `speaker_wrong` | The line belongs to a different character |
  | `spoken_line_in_action` | A spoken line is hidden inside an action or reaction beat |
  | `speech_level_wrong` | Wrong formality or honorifics for this speaker and listener |
  | `voice_off` | Doesn't sound like this character's way of speaking or personality |
  | `tone_shifted` | The emotion or genre tone has changed, for example annoyance turned into fear |
  | `invented` | Content that isn't in the source |
  | `too_long` | A line or beat is too long for its moment or for the target length |
  | `wording` | A wording preference with no change in meaning |
  | `other` | Anything else |

  `wording` and `other` are never candidates: they're kept apart so that taste isn't counted as error. The list
  lives in `app/core/rc3_corrections.py` (backend) and `src/lib/rc3/correctionCategories.ts` (frontend: ID → literal
  translation key). The backend refuses an ID that isn't on its list, so the two lists can't drift apart without it
  showing.
- **S3: One category per edit, optional.** A chip is never required, and choosing one doesn't replace the free-text
  reason. Reset requests take no category.
- **S4: The unit is a corrected beat, not an edit.** For each beat, compare `modelScript` with the current `script`.
  - **A corrected beat** has a different final text or speaker from the model's. Intermediate edits and resets don't
    count.
  - **Its PD category** is the category on the latest edit to that beat that carries one.
- **S5: Which runs count.** Runs that have `modelScript` and are approved as they are now (Fact 8). Edited runs that
  aren't approved are labeled too, but marked `unapproved`, and they're left out of counting.
- **S6: Offline and read-only.** The scripts read Firestore and S3 with the sandbox credentials (S10) and never
  write to them. They write to a local output folder that git ignores (`mithril-backend/.rc3_corrections/`). The only
  committed outputs are `rules.yaml` and draft eval cases for projects whose client has agreed (S9).
- **S7: Two reports.**
  - **`cross_project.md`** holds category counts, candidates and rule drafts. It has no quotes, names or source text.
  - **One file per project** (`projects/<projectId>.md`) holds the quoted corrections for that project only.
- **S8: Rules file.** `mithril-backend/scripts/rc3_corrections/rules.yaml`, one entry per decided rule:

  ```yaml
  - id: R001
    status: accepted          # accepted | rejected | withdrawn
    category: speech_level_wrong
    rule: "When a character addresses someone of higher status, keep the formal speech level the source uses."
    exceptions: "A deliberate switch to casual speech in the source (for example, to insult)."
    evidence: { projects: 3, pds: 3, corrections: 9, report: "2026-12-07" }
    decided_by: <admin name>   # S11
    decided_at: 2026-12-08
    check: none               # none | planned | <check code>, once one exists
  ```

  Rejected rules stay in the file so the same draft isn't proposed again. A PR that changes this file needs review
  like any other.
- **S9: Client consent for export.** `mithril-backend/scripts/rc3_corrections/consent.yaml` lists the project IDs
  whose client allows their text to be stored in the repo as eval cases, the same list #1073 uses. Export skips every
  other project.
- **S10: Sandbox only (Q1, 2026-11-30).** The scripts read the sandbox Firestore project and its S3 bucket only.
  Production data is out of date. Like #1073 N2, they read settings from `.env.sandbox` and refuse to start if the
  Firestore project isn't the sandbox one.
- **S11: An admin signs off rules (Q2, intent D2, 2026-11-30).** `decided_by` names an admin, and a PR that changes
  `rules.yaml` is approved by an admin.
- **S12: Confidence floor 0.6 (Q3, intent D4, 2026-11-30).** Model labels below 0.6 don't count toward the threshold
  (O3).

## 4. Requirements

### 4.1 Production change (day 1)

- **B1.** `app/config.py`: `rc3_correction_signals_enabled: bool = False`, with a comment citing #1072. Added to
  `GET /config` as `correctionSignals`.
- **B2.** `app/core/rc3_corrections.py`: `CATEGORIES` (S2) and `is_category(value)`.
- **B3.** `Rc3ScriptEditRequest` gets `category: str | None = None`. The route returns 400 `bad_category` for a value
  that isn't on the list. With the switch off, it drops the value and doesn't check it.
- **B4.** `apply_script_edit` takes `category` and stamps it beside `reason` on each record of that edit, only when
  it's set. Records without it load as before. The signature change keeps every existing caller working.
- **R1.** The proxy route (`rc3-script/orchestrator/edit/route.ts`) accepts `category` and forwards it as
  `category`.
- **F1.** `useRc3ScriptEdit`: `Rc3ScriptEditInput` gets `category?: string`, sent as is.
- **F2.** `ScriptBeatEditor`: when `correctionSignals` is on, a row of single-choice chips sits under the reason field,
  one per category, with none selected by default. Tapping a selected chip clears it. The chips are built from
  `src/ui` primitives and tokens, and use `cn`.
- **F3.** The edit log shows the category label beside the reason, when there is one.
- **F4.** Translations: one key per category (`rc3_correction_cat_<id>`, mapped literally in
  `correctionCategories.ts`, not built with a template string) and one for the chip row's label. All go in
  `public/translations.csv` (KO and EN), followed by `npm run i18n:generate`.
- **T1.** One backend test: an edit with a category stores it on the record, an unknown ID is refused, and with the
  switch off the record is the same as today. This is the only production route that changes (intent P1).

### 4.2 Offline scripts (days 5–6)

All in `mithril-backend/scripts/rc3_corrections/`, run with `.venv/bin/python -m scripts.rc3_corrections.<name>`.

- **O1. `collect`.** Lists the sandbox projects that have RC3 runs (S10). For each run with `modelScript`, it writes
  the corrected beats (S4) with:
  - `projectId`, `runId`, `beatId`, `kind`
  - the speaker before and after, the text before and after
  - the scene's `location_ref` and `time_context`
  - the beat's `source_refs` and the text of those paragraphs (Fact 9)
  - the PD's category and reason, the editors' IDs, and approved or `unapproved` (S5)

  Optional `--project` filters. It writes `corrections.jsonl`.
- **O2. `label`.** For each corrected beat without a PD category, it calls the registered template
  `app/prompts/rc3_correction_label.py` (`ACTIVE_RC3_CORRECTION_LABEL_PROMPT`, `v1`). The call passes the beat before
  and after, the cited paragraphs, the neighbouring beats and the category list. It returns
  `{category, confidence: 0–1, evidence}`, where `evidence` is one sentence that may quote the cited paragraphs.
  - The reply is checked against the list. An unknown category becomes `other`.
  - Output goes to `labels.jsonl`, and every row records `source: pd | model` and the template version.
  - Re-running skips beats that are already labeled with the current template version.
  - The first run of this script is the backfill.
- **O3. `count`.** It groups approved corrected beats by category.
  - For each category it counts beats, distinct projects and distinct PDs.
  - A category is a **candidate** when it has at least 2 projects and at least 2 PDs, and isn't `wording` or `other`.
  - Model labels below confidence 0.6 (S12) are counted separately and don't count toward the threshold. Both the
    floor and the threshold are flags.
  - It writes `cross_project.md` and the per-project files (S7).
- **O4. `draft`.** For each candidate that isn't already in `rules.yaml`, it calls
  `app/prompts/rc3_rule_draft.py` (`ACTIVE_RC3_RULE_DRAFT_PROMPT`, `v1`) with up to 12 of the candidate's corrections.
  It returns `{rule, exceptions, confidence}`: one general rule that names no character, place or work.
  - A draft containing any entity name from the cases' StoryPacks is thrown away and drafted once more. If it fails
    again, the candidate is reported as "needs a person to word it".
  - Drafts are added to `cross_project.md` with their evidence counts. Nothing is written to `rules.yaml`: a person
    does that in a PR (S8).
- **O5. `export`.** For each `accepted` rule, and each of its corrections in a project listed in `consent.yaml`, it
  adds an item to that project's draft #1073 case (`eval/data/rc3/<case_id>/case.yaml`, with the `draft` flag on).
  - The model's wrong line goes in as a `must_not` item.
  - For `speech_level_wrong` and `voice_off`, the PD's line also goes in as a `characters` note.
  - If no case exists for the project, a draft case is created the way #1073 exports one (#1073 spec S10, D1
    `--from-run`): the run's text as `source.txt`, the project's glossary as `glossary.json`, and the run's
    `source.paragraphSplit` as `paragraph_split`. Without these, the #1073 loader refuses the case.
  - Each item records the rule ID. A PD approves the case as #1073 requires.
- **P1.** Both templates are added to `app/prompts/registry.py` and the lockfile
  (`python -m scripts.prompts lock`). `app/prompts/rc3/` isn't touched.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| The switch being off still changes edits | T1 |
| Front and back category lists drift | The backend refuses unknown IDs (B3), so a mismatch fails visibly when a chip is used |
| Resets counted as model errors | S4 compares the model with the final text, so a reset beat equals the model's and isn't counted |
| Taste counted as error | `wording` / `other` are never candidates; the 2 projects / 2 PDs threshold; a person accepts rules |
| One client's text appears in another's material | S7: the cross-project report has no quotes; O4 drops drafts that contain names; O5 exports only projects with consent |
| Bad model labels | A PD's chip wins; low-confidence labels don't count; where both exist, the report shows how often the model label agrees with the PD chip |
| Too few corrections to find anything | The report says how many runs and beats it read; "no candidates" is a valid result (intent D6) |

Tests to run: T1, `tests/test_prompt_lockfile.py` and `tests/test_prompt_version_guard.py` (CI), `npm run lint`,
`npm run i18n:check`, `npm run i18n:generate -- --check`. The offline scripts have no unit tests in phase 1
(intent P1).

## 6. Open questions

None. Q1–Q3 were settled on 2026-11-30: S10, S11 and S12.
