# Intent: RC3 script quality can't be measured, so prompt and check changes are judged on one or two stories by eye

- **Author:** Rafi Ramadhan
- **Issue:** #1073 (needed by #1072)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

When an RC3 prompt or check changes, the only way to judge it is to run one or two stories and read the output.
Nothing measures RC3 adaptation quality across stories (checked on `sandbox`, 16a41f4cf):

- **No eval covers RC3.** `evals/` (root, `npm run eval`) checks frontend prompt regressions. `eval/` (Python) has
  Gate 0 (dataset QA) and Gate 1 (BERTScore against a human reference) for Pipeline A job types
  (`story_adaptation`, `storyboard`, `story_splitter`). Nothing in either calls RC3 01, 02 or 07.
- **Gate 1 measures the wrong thing for RC3.** BERTScore rewards wording close to a reference. A good adaptation
  is one that keeps what the audience needs (events, causes, promises, voice, ending) in fewer words. That's what PDs
  correct.
- **The labeled series can't be used as they are.** `eval/data/episodes/` holds 579 scene labels across about 35
  files. None include the source text (only offsets like `"source_range": "char:1-497"`). All are
  `labeler_status: ai_draft` and `pd_decision: pending`. `ep01`–`ep20` are placeholders. The labels describe
  short-form potential (hook strength, format role), not what an adaptation must keep. Some fields
  (`must_keep_element`, `evidence`, `viewer_question`) are useful seeds.
- **The cost of not measuring is visible.** `02_adaptation_script.txt` and `07_semantic_review.txt` hold rules written
  for a single test story (a dream of a younger self, a pinky promise to marry, a hug before a push). With no way to
  run other stories, nobody could see what those rules did to other genres.
- **#1072 depends on it.** That issue turns recurring PD corrections into rules and checks. It can't show a rule
  helped, or keep the error from coming back, without a fixed set of cases to run before and after.

## Proposed outcome

An offline eval that runs RC3 script generation on a fixed set of cases and scores the results on adaptation
quality. It runs on demand, outside production, like `npm run eval`.

1. **Cases.** One folder per case under `eval/data/rc3/<case_id>/` (location per D1):
   - `source.txt`: the episode text, paragraphs separated by blank lines, split by RC3's own `split_paragraphs` into
     `P0001`, `P0002`…
   - `case.yaml`: `brief` (same fields as the RC3 brief), `contract` (same shape as the RC3 fidelity contract:
     `required_moments`, `locked_lines`, dialogue policy), and an `answer_key` the eval alone reads:
     `audience_questions` (question, short correct answer, source refs), optional `characters` (voice, speech level),
     `ending_ref`, optional `must_not` (known wrong readings), plus `labeled_by` / `checked_by`.
   - A case counts only when a person has written or approved its answer key. AI-drafted keys are marked as drafts and
     excluded from scores.
2. **First set.** 10–15 episodes across at least 5 genres, taken from series whose source text the team holds and may
   use (D2). The dream and pinky-promise story is one of them.
3. **Drafting help.** A script drafts `case.yaml` from the source and the existing labels (`must_keep_element` →
   moments, `evidence` → candidate locked lines, `viewer_question` → audience questions). A PD corrects it.
4. **Run.** For each case: 01 story understanding, then 02 script, then `check_script` and the fidelity check, and
   optionally 07 semantic review. The run uses the production templates, model settings and checks, not copies of them.
5. **Score**, per case and per genre:
   - **Audience questions:** a separate model answers each question from the script's beats only, then its answer is
     compared with the key. Score is the share answered correctly.
   - **Contract:** required moments present, locked lines exact with the right speaker, the last beat covers
     `ending_ref`, no `must_not` reading.
   - **Structure:** `check_script` and fidelity error codes, unchanged from production.
   - **Length:** sum of `estimated_duration_sec` against `target_duration_sec`.
   - **07, when run:** findings by severity (reported, not scored, until 07 is calibrated against PD judgment).
6. **Report.** A per-run summary (JSON and a readable table) with per-case and per-genre scores, compared with a stored
   baseline. Each run records the prompt versions, model IDs and switch settings it used, so two runs can be compared
   fairly.
7. **Repeats.** Each case runs N times (D4), and scores are reported as a mean with a spread, so a change is judged
   against normal model variation and not a single lucky run.

## Affected users and systems

- Users: developers and the quality owner who change RC3 prompts, checks or switches; `rc3/` package authors (who get
  results as evidence); PDs (who approve answer keys).
- Pipelines: RC3 only (`text-to-video-rc3`, `webnovel-trailer-rc3`). Script stage only (01, 02, checks, optionally
  07).
- Code: a new runner that calls the RC3 template rendering, model call and checks used by
  `app/workers/handlers/rc3_script_generation.py`, without Firestore, S3 or credits (D3). Scoring in `eval/` or
  `mithril-backend/scripts/` (D1).
- Prompts: one new registered, versioned, locked template for the question-answering judge. `app/prompts/rc3/` is not
  touched.
- Data: new case folders. Existing `eval/data/episodes/` files are read as drafting seeds and left as they are.
- CI: none at first (non-blocking, like `npm run eval`).

## Constraints

- **Same code as production.** If the runner renders prompts or applies checks differently from the worker, scores
  mean nothing. Phase 1 runs real jobs on the sandbox backend (P1). If that is replaced later, the handler's logic is
  moved into `app/core/` and called from both, not copied.
- **Client IP.** Source text from a client's work is stored and sent to the model provider only with that client's
  agreement. Cases without it stay out of the repo (D2).
- **No production effect.** The eval never touches the production project. In phase 1 it writes only to sandbox
  projects made for eval cases, and spends only sandbox credits (P1).
- **Reproducible.** Prompt versions, model IDs and switches are pinned per run and recorded in the report.
- **Judge separate from generator.** The question-answering judge is a separate call that sees only the beats, not
  the source, the story view or 02's prompt. It may use the same Gemini model (D5).
- **Cost stays small.** Text calls only. Roughly 2–3 generation calls per case per repeat, plus one judge call per
  question.

## Out of scope

- Direction, sheets, storyboard, frames, clips, audio.
- Pipeline A (covered by `eval/` Gate 1).
- Running in CI or blocking a merge.
- Changing any RC3 prompt. The eval supplies evidence; changes go through their own issues and the package authors.
- Converting all 579 existing labels. Only the episodes picked for the first set are drafted.
- The quality of ID conversion. Cases hold already converted text, so converter mistakes are part of the case.

## Measurement

- **Ready:** at least 10 cases with approved answer keys across at least 5 genres, and one baseline run on the current
  sandbox prompts.
- **Stable:** with nothing changed, two baseline runs differ by less than the threshold set in D4 on every score.
- **Agrees with PDs:** on at least 5 cases, a PD rates two scripts (the better- and worse-scored) without seeing the
  scores, and prefers the better-scored one in most cases.
- **Useful:** the next RC3 prompt or check change is shipped with an eval comparison in its PR.

## Decisions

- **P1 (2026-11-30): Phase 1 scope, about 4 days of a 6-day plan shared with #1072.**
  - **In:** the case format and loader; the drafting script; a runner that submits each case as a real RC3 script
    job to the **sandbox backend** and reads the finished run; the judge template; question, contract, length and
    check-error scores; the report against a baseline; the first cases and one baseline run.
  - **Runner through sandbox, not a refactor.** This settles D3 for phase 1: running the jobs on sandbox uses the
    production code itself, so nothing moves into `app/core/` yet. Cost: sandbox must be up, runs use sandbox
    credits and take minutes per case, and each case needs a sandbox project.
  - **Tests:** only what CI enforces (registering and locking the judge template). The runner and scoring are offline
    and are not unit-tested in phase 1.
  - **Postponed:** repeats per case and the stability threshold (D4); until then, score changes under about 10% are
    treated as noise. The blind PD comparison. Moving the handler's logic into `app/core/`, if sandbox runs become
    too slow or costly.
  - **Schedule:** day 2 case format and drafting script; day 3 runner and scoring; day 4 report, first cases and
    baseline. Day 4 depends on source text the clients allow us to use (D2).
- **D2 (2026-11-30):** The team has client consent for every episode it holds. The first set is 14 chapter-1 episodes
  across 10 sub-genres (spec S9). Their text has to be supplied, because the labels don't include it.
- **D5 (2026-11-30):** The judge uses Gemini, because Anthropic isn't configured on sandbox. Independence comes from
  separate calls with no shared context (spec S4, S5).
- **Eval user (2026-11-30):** An admin runs the eval with an admin account, which has no spending limit.
- **Cases use ID-converted text (2026-11-30):** A case holds the text as RC3 receives it in production, after ID
  conversion, plus the glossary it was converted with, because RC3 reads both (spec S10). Each episode goes through
  story setup and ID conversion once in a sandbox project, and the case is exported from it. The eval therefore
  measures RC3 given a correct ID conversion; ID converter quality is out of scope.
- **D1 (2026-11-30):** The runner lives in `mithril-backend/scripts/rc3_eval/`, and cases stay in `eval/data/rc3/`
  (spec S1).
- **D3 (2026-11-30):** Not needed in phase 1: the runner goes through the sandbox backend (P1). It comes back only if
  the handler's logic is later moved into `app/core/`.
- **Backend version (2026-11-30):** The backend doesn't report its version. Runs record the runner's checkout SHA and
  the config snapshot instead, and no version endpoint is added in phase 1.

## Open questions

- **D4:** How many repeats per case, and what spread counts as "stable"?
- **D6:** Who approves answer keys, and how much PD time is available? (About 15–20 minutes per episode.)
