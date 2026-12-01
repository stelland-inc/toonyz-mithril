# Plan: RC3 eval (phase 1)

Source: intent/1073-rc3-eval/intent.md, spec.md
Issue: #1073
Status: draft
Date: 2026-11-30

## Context

Nothing measures RC3 script quality across stories. Phase 1 adds an offline runner in
`mithril-backend/scripts/rc3_eval/` that:

1. Loads cases from `eval/data/rc3/`. Each case holds the ID-converted text and the glossary it was converted with
   (spec S10), exported from a sandbox project.
2. Writes the case's glossary into a sandbox project owned by an admin, then submits the case as a real RC3 script job
   to the sandbox backend.
3. Reads the finished run from sandbox Firestore.
4. Scores it four ways: audience questions answered by a Gemini judge from the beats alone; contract moments, locked
   lines and the ending; length; and the run's check errors.
5. Writes a report against a committed, scores-only baseline.

No production code changes. Days 2–4 of the 6-day plan shared with #1072. The sandbox setup module from step 1 is
reused by #1072.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/_sandbox.py` (new) | Load `sandbox/.env`, call `sandbox.guard.enforce()` before any `app` import; shared with #1072 | N2 |
| `mithril-backend/scripts/rc3_eval/__init__.py` (new) | Package | S1 |
| `mithril-backend/scripts/rc3_eval/case.py` (new) | `Case` Pydantic model, `load_case`, `load_cases`; glossary, split mode, speaker check | C1–C5, S2, S10, S11 |
| `mithril-backend/app/prompts/rc3_eval_case_draft.py` (new) | `ACTIVE_RC3_EVAL_CASE_DRAFT_PROMPT` `v2` (ID → name list) | D2, S10 |
| `mithril-backend/scripts/rc3_eval/draft_case.py` (new) | Draft a case from a sandbox run (`--from-run`) or from files; names for speakers | D1–D5, S10 |
| `mithril-backend/scripts/rc3_eval/sandbox_client.py` (new) | Eval projects, glossary write, contract priming, submit, poll, read run | S3, S8, S10, N2–N4 |
| `mithril-backend/app/prompts/rc3_eval_answer.py` (new) | `ACTIVE_RC3_EVAL_ANSWER_PROMPT` `v1` | K1, K2, S5 |
| `mithril-backend/app/prompts/rc3_eval_grade.py` (new) | `ACTIVE_RC3_EVAL_GRADE_PROMPT` `v1` | K1 |
| `mithril-backend/scripts/rc3_eval/score.py` (new) | K1–K7; K4 matches speakers by name | K1–K7, S4 |
| `mithril-backend/scripts/rc3_eval/run.py` (new) | CLI: run, record inputs, concurrency, repeats, input check | N1, N5–N7, S6 |
| `mithril-backend/scripts/rc3_eval/report.py` (new) | `results.json`, `report.md`, baseline diff and write | E1, E2, S7 |
| `mithril-backend/app/prompts/registry.py` + `prompts.lock.json` | Register the three templates; `python -m scripts.prompts lock` | P1 |
| `.gitignore` | `mithril-backend/.rc3_eval/`, `eval/data/rc3-private/` | S1, S2 |
| `eval/data/rc3/<case_id>/source.txt`, `glossary.json`, `case.yaml` (new) | The 14 cases of S9 | S9, S10, E3 |
| `eval/data/rc3/baseline.json` (new) | Scores only | S7, E2 |
| `eval/README.md` | Short section: what the RC3 eval is and how to run it | — |

## Order of work

Each step leaves the tree green. After a step that adds a template, run `tests/test_prompt_lockfile.py` and
`tests/test_prompt_version_guard.py`. After every step, run `.venv/bin/ruff check app scripts tests`. Per intent P1,
the scripts get no unit tests. Each step's "Done when" is a manual run.

### Day 2

1. **Sandbox setup** (N2). `scripts/_sandbox.py` exposes `prepare(env_file="sandbox/.env")`:
   - It loads the file with `load_dotenv(override=True)`, as `audit_rc3_approval_gaps.py` does, and fails if the file
     is missing.
   - It calls `sandbox.guard.enforce()`, which checks the Firestore project, service account, buckets and the
     `mithril-sandbox` IAM user, before any `app` module is imported.
   - It returns the backend URL (`--backend-url`, default from the root `.env.sandbox` `MITHRIL_BACKEND_URL`), the
     internal secret and `RC3_EVAL_USER_ID`. It refuses a backend URL that equals production's.

   Done when: run with `sandbox/.env`, it prints the sandbox project ID. With a copy of the file whose Firestore
   project is `toonyz-mithril`, it exits with the guard's message.

2. **Case model and loader** (C1–C4, S2).
   - `case.py` holds `Case` and its parts, matching the spec C2 YAML. Defaults for `brief` come from
     `app/prompts/rc3/data/brief.example.json`, overlaid with the case's fields.
   - `load_case(dir)` reads `source.txt` and splits it with `rc3_script.split_paragraphs` (blank-line mode). It
     refuses unknown paragraph refs anywhere in the case, and a case with no questions.
   - `load_cases(roots, ids, include_drafts)` reads both `eval/data/rc3/` and `eval/data/rc3-private/`.

   Done when: a hand-written `narin_ep01` case loads, and a copy with a bad ref or no questions is refused with the
   ref or field named.

3. **Case draft template** (D2, P1). `app/prompts/rc3_eval_case_draft.py`, in the same `PromptTemplate` form as
   `rc3_sheet_edit.py`.
   - `render(paragraphs, labels)` lists the paragraphs as `P0001: …`, and adds the label hints when given.
   - It asks for 3–6 questions a viewer must be able to answer, each with a short answer and refs; 2–5 required
     moments; locked-line candidates quoted exactly; `ending_ref`; and up to 3 wrong readings.
   - The response schema is a module constant, included in `_hash_extra`.
   - Register it and relock.

   Done when: the lockfile tests pass.

4. **Drafting script** (D1, D3).
   - `draft_case.py --source <file> --case-id <id> --genre <g> [--labels <series json>] [--out eval/data/rc3]`.
   - Labels: it picks the scenes whose `scene_id` contains `_EP_001_` and passes their `scene_summary`,
     `must_keep_element`, `evidence` and `viewer_question`.
   - It calls Gemini through `get_llm_provider("gemini").generate_structured(...)` with
     `meta={"stage": "rc3_eval_case_draft", "prompt_version": T.version}`, the model from `--model` (default
     `settings.story_adaptation_llm_model`) and `settings.gemini_api_key`.
   - It drops locked-line candidates that aren't word for word in their paragraph.
   - It writes `source.txt` and `case.yaml` with `draft: true` and `consent.client_agreed: true` (S2).

   Done when: a draft is written for `narin_ep01` and one labeled series, and both load with step 2's loader using
   `--include-drafts`.

   *Steps 1–4 were done on 2026-11-30, with the review fixes (D4 no overwrite, D5 chapter 1 labels, ID speakers left
   empty). Step 4b brings them in line with S10 and S11.*

4b. **ID-converted cases** (S10, S11, C1, C3, C5, D1–D3).
   - **Loader** (`case.py`):
     - `Case` gets `paragraph_split: Literal["blank", "line"] = "blank"` and
       `exported_from: {project, run} | None`.
     - `load_case` reads `glossary.json`, refusing a missing file or one that isn't a list. It splits with
       `split_paragraphs(text, case.paragraph_split)`, and stores the glossary and
       `rc3_source_version.glossary_digest(glossary)` on the case (excluded from the YAML).
     - C5: `LockedLine` gets `speaker_id`. The loader refuses a `speaker_id` that isn't a variant in the glossary, and
       a `speaker` that matches the entity-ID pattern. The pattern lives in `scripts/rc3_eval/ids.py`, which has no
       `app` imports, so `draft_case.py` can import it at the top without loading `app` before the guard.
   - **Template** (`rc3_eval_case_draft.py`):
     - `render(paragraphs, names, labels)`, where `names` is `[(id, type, name, description)]` from
       `glossary_entries`.
     - It adds an ENTITIES block (the text uses these IDs; one person can have several; write names in prose), and asks
       for each locked line's `speaker_id` as the exact variant ID. The response schema has `speaker_id` instead of
       `speaker`.
     - Bump to `v2`, then relock (`guides/prompt-management.md`: text changes bump the version).
   - **Drafting script** (`draft_case.py`):
     - `--from-run <projectId>/<runId>`: after `_sandbox.prepare()`, it reads the run doc, downloads
       `source.s3Key` with `download_text_object`, takes `source.paragraphSplit`, and reads
       `idConverter/data.glossary` with `get_id_converter_service().get_data`. If the glossary's digest differs from
       `source.glossaryDigest`, it prints a warning: the case would then not reproduce that run.
     - `--source --glossary [--paragraph-split]` reads both from files instead. `--source` without `--glossary` is
       refused.
     - It writes `glossary.json` (UTF-8, `ensure_ascii=False`, indent 2), and `paragraph_split` and `exported_from`
       into `case.yaml`.
     - Speakers: a known `speaker_id` is kept, and `readable_names` fills `speaker` from the run's StoryPack, or from
       the glossary name plus the variant's description when names are shared. An unknown ID is left empty with a
       note.
   - Refresh the narin draft with `--from-run 8ZWrQSohL98cZkw0Esuh/979ef9d9-af64-4877-9aa7-d135a717288f --force`.

   Done when: the narin draft has `glossary.json`, `paragraph_split: blank`, and each locked line has the right
   `speaker_id` (the boy's line `C_MYSTERIOUS_BOY_CHILD`, not the grown man's); the loader refuses a copy with an
   unknown `speaker_id`, an ID as `speaker`, or no `glossary.json`; no `app` module loads before the guard; the
   lockfile tests pass at `v2`.

### Day 3

5. **Sandbox client** (S3, S8, N3, N4). `sandbox_client.py`:
   - `ensure_project(case)` creates `projects/{id}` once with `name: eval-<case_id>`,
     `projectType: text-to-video-rc3`, `ownerId: RC3_EVAL_USER_ID`, `currentStage: 1` and timestamps (the fields
     `createProject` writes). The ID goes in `mithril-backend/.rc3_eval/projects.json`.
   - `submit(case)` posts `/api/v1/rc3-script-jobs/submit` with `project_id`, `text`, `brief` and `llm_provider`, plus
     the headers `X-Internal-Secret` and `X-User-Id`. It returns the job ID, which is also the run ID.
   - `wait(project, run_id)` polls the run doc every 10 seconds until `status` is `ready` or failed, for at most 15
     minutes.
   - `write_glossary(case)` sets `projects/{p}/idConverter/data` to `{"glossary": case.glossary}` with `merge=True`,
     and touches no other field. It skips the write when the stored glossary already has the case's digest.
   - `prime(case)`: calls `write_glossary` first. If `projects.json` has no priming for the current
     `(text_digest(source), glossary_digest)` pair, it submits and waits once. Then it puts the contract with `PUT /api/v1/rc3-fidelity`, passing `run_id`, `part_index: 0` and
     `editor_name: "rc3-eval"`. It maps the case contract into the item shapes `rc3_fidelity.clean_contract` expects
     (`lockedLines[].text/sourceRef`, `requiredMoments[].sourceRefs/description`), with `speakerName` left out (K4a).
     It records the digest.

   - After the priming run, `prime` checks the run's `source.paragraphSplit` and `source.glossaryDigest` against the
     case (`input_mismatch`, reused by N7 in step 8) and stops before recording the priming if either differs. The
     backend picks the split from its own setting, not from the request.
   - After the `PUT`, it checks that the stored contract's `digest` equals the local one, and stops without recording
     it if the backend dropped refs.
   - `wait` also stops on a job that is `cancelled` before the run doc exists.

   Done when: checked through the first `run.py` run in step 8 (no throwaway driver). `narin_ep01` primes once, a second
   run doesn't prime again, and the scored run's doc shows `fidelity` applied, not `skipped`, and a
   `source.glossaryDigest` equal to the case's.

6. **Answer and grade templates** (K1, K2, S5, P1).
   - `rc3_eval_answer.render(beats, questions, must_not)`. Beats are one line each:
     `[S2-B3] dialogue · 나린: "…"`. The template tells the model to answer only from these lines, and to say
     `not in the script` otherwise. Each `must_not` item becomes "Does the script say or show that …? yes/no".
   - `rc3_eval_grade.render(question, key, answer)` returns `correct`, `partial` or `wrong`, with one reason.
   - Register both and relock.

   Done when: the lockfile tests pass.

7. **Scoring** (K1–K7, S4).
   - `score.py`, `score_run(case, run, judge_model)`:
     - It builds beats from `run.script` and resolves speakers through `rc3_script.entity_names(run.storyPack)`.
     - K1/K2: one answer call, then one grade call per question, both on Gemini with `--judge-model` (default: the
       script model from `GET /api/v1/rc3-script-jobs/models`).
     - K3: refs intersect.
     - K4: uses `rc3_fidelity.normalise`, imported and not copied. A line with a `speaker_id` counts only when that ID
       is in the beat's `actor_refs`.
     - K5: the last 3 beats of the last scene cite `ending_ref`, or a later paragraph.
     - K6: the length ratio, flagged outside 0.8–1.25.
     - K7: the codes in `checkErrors` and `fidelity`.
   - It returns a dict with every score and the judges' reasons. A must-not claim the answerer left out is listed in
     `must_not_unanswered`, not counted as a pass.

   Done when: the scores of the first `run.py` run of `narin_ep01` (step 8) read correctly against the script, checked
   by hand.

   *Steps 5–7 were written on 2026-11-30 and fixed after review on 2026-12-01. Their live checks move to the start of
   day 4: the runner does what a separate driver would, so they run through it.*

### Day 4

8. **Runner** (N1, N5, N6, S6). `run.py [--case …] [--repeats N] [--include-drafts] [--set-baseline]
   [--judge-model …]`.
   - For each case: `ensure_project`, `prime`, then N submits.
   - At most 3 jobs run at a time, through an `asyncio.Semaphore`.
   - A failed or timed-out run is stored with its reason and never scored.
   - N7: before scoring, it compares the run's `source.paragraphSplit` and `source.glossaryDigest` with the case's. On
     a mismatch, the run is stored as `input_mismatch`, naming which one differs, and isn't scored.
   - Inputs recorded (N5): the local git SHA (`git rev-parse HEAD`), `"backend_sha": "unknown"`, a `GET /config`
     snapshot, the prompt versions and model IDs from the run doc, and the judge model.
   - Output goes to `.rc3_eval/runs/<UTC timestamp>/`.

   Done when, in this order:
   1. `run.py --case narin_ep01 --include-drafts` passes step 5's check, and its scores pass step 7's hand check.
   2. Run again, it doesn't prime.
   3. Two cases with `--repeats 2` produce four scored runs.

   Needs `RC3_EVAL_USER_ID` (a sandbox admin) in `.env.sandbox`, and the `localhost:8000` tunnel to be the sandbox
   backend, not a local compose.

   *Checks 1 and 2 were run on 2026-12-01 against project `AqVzCgxMlvS1N8KC0Mae`:*
   - *Check 1 (`20261201T012909Z`) primed once (`bd2f1c55-…`), saved the contract with a matching digest and scored
     run `7e4b6a7c-…`. The run's glossary digest and split matched the case. The contract showed `none`: sandbox's
     `legacy` profile has `rc3_fidelity_contract_enabled` off.*
   - *Production has it on, so `RC3_FIDELITY_CONTRACT_ENABLED=true` was added to `sandbox/.env` and the api and worker
     were recreated. A sandbox without it can't pass step 5's `applied` check.*
   - *Check 2 (`20261201T020552Z`) did not prime again or rewrite the glossary, and run `594f091d-…` shows the
     contract `applied`.*
   - *Step 7 hand check: moments, locked lines (with speaker IDs), ending, length and codes match both scripts. The
     question scores (0.40, then 0.50) are pulled down by the draft key: answers carry details their questions don't
     ask for, and Q1/Q2 ask about "repeated" and "unlike usual", which a trailer has no way to show. The PD review of
     the key (step 10) should trim these before the grade prompt is reconsidered.*
   - *Check 3 (`20261201T021936Z`) ran `narin_ep01` and a temporary copy of it (`narin_ep01_copy`, since removed) with
     `--repeats 2`: four scored runs, all `applied`. The copy primed once in its own project; narin did not prime again.
     Questions scored 0.40/0.50 and 0.50/0.70, so one case spreads by 0.1-0.2 between repeats on the draft key, which
     matters for the 10% noise note. One narin run tripped a must-not (the childhood promise read as real).*
   - *Step 9 check: `report.md` matches `results.json` for every column. With only draft cases, the genre and overall
     sections say no approved case was scored, and there is no baseline file yet, as designed.*

9. **Report and baseline** (E1, E2, S7).
   - `report.py` writes `results.json` and `report.md`:
     - a table per case, means per genre and overall
     - mean and spread when N > 1, otherwise the noise note
     - a diff against `eval/data/rc3/baseline.json`, with changes over 10% marked
     - a warning that the backend SHA is unknown
     - a header line with the S10 scope limit (RC3 given a correct ID conversion)
   - `--set-baseline` refuses if any run failed, and writes scores and inputs only, with no text.

   Done when: a report is readable and its numbers match `results.json`.

10. **First set and baseline** (S9, E3).
    - For each of the 13 labeled series, create a sandbox project, run story setup and ID conversion on the chapter 1
      text, and run the RC3 script once. narin already has this
      (`8ZWrQSohL98cZkw0Esuh/979ef9d9-af64-4877-9aa7-d135a717288f`).
    - Draft each case with step 4b's `--from-run` and `--labels`.
    - A PD corrects each draft and sets `draft: false`, `labeled_by` and `checked_by`.
    - Run all approved cases, then `--set-baseline`.
    - Commit the cases and `baseline.json`.

    Done when: at least 10 approved cases, from at least 5 sub-genres, are in the baseline (intent Measurement).

## Risks

- **A glossary edited after export.** If the team edits a source project's glossary later, a new export would differ
  from the committed case. The case keeps its own snapshot, so scores stay comparable. Re-export on purpose only.
- **The ID conversion is wrong in a case.** It's baked in, and the eval can't see it (S10 scope limit). A PD approving
  the answer key should also glance at `glossary.json`.
- **Preparing 13 projects takes time.** Story setup and ID conversion are manual steps in the studio. It's about 13 runs
  of those stages, and is the main time cost of step 10.

- **Contract priming doesn't take.** If the run's `sourceRevision` and the contract's stamp differ (for example, if
  the project ever gets an applied story), `select_contract` skips the contract. Step 5 checks `fidelity` on the first
  scored run. The report shows the skip per run.
- **The run doc is ready before the job reports done, or the other way around.** Step 5 waits on the run doc's
  `status`, which is what the page reads, not on the job.
- **The sandbox deploy is behind the checkout.** Prompts on sandbox may not be the ones in the local tree. N5 records
  the prompt versions from the run doc itself, which is the truth. Compare those, not the local SHA.
- **Gemini rate limits.** Three jobs at a time, each making several calls, plus the judge calls. If a run hits 429s,
  lower the limit with `--concurrency`.
- **Judge bias toward Gemini's own style.** It's accepted for phase 1 (spec S4). The blind PD comparison is postponed.
- **Chapter 1 text not supplied in time.** Step 10 waits for it. Steps 1–9 can be done with `narin_ep01` alone.

## Rejected alternatives

- **Refactor the handler into `app/core/` and run in-process.** That's 1–2 more days, plus a production change.
  Sandbox runs use the production code as deployed (intent P1).
- **Call 01 and 02 directly from the script with the templates.** It would skip `check_script`, fidelity, place
  remapping and series canon in the handler, so scores wouldn't describe what PDs see.
- **One judge call that both answers and grades.** The answerer would see the key.

## Proof

- `.venv/bin/python -m pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py -q`
- `.venv/bin/ruff check app scripts tests`
- Manual: steps 1, 5 and 7 as above. Then the first baseline report, attached to the PR.

## Out of scope

Unit tests for the scripts, repeats and the stability threshold (D4), the blind PD comparison, any production code
change, CI, and stages after the script.
