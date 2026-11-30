# Spec: RC3 eval (phase 1)

- **Issue:** #1073
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-30

Phase 1 only (intent P1): about 4 of the 6 days shared with #1072. No production code changes. The runner sends real
RC3 script jobs to the sandbox backend and scores what comes back.

---

## 1. Summary

A case is an episode's text as RC3 receives it in production (after ID conversion, S10), the glossary it was converted
with, and a `case.yaml` holding:

- the brief
- the fidelity contract
- an answer key: questions a viewer must be able to answer, the ending, and known wrong readings

The runner works in a sandbox project made for each case:

1. It writes the case's glossary into the project, saves the contract, submits an RC3 script job (01 → 02 → checks)
   and waits for the run.
2. It scores the script four ways:
   - **Questions:** a separate model answers the questions from the script's beats alone, and the answers are graded
     against the key.
   - **Contract:** required moments, locked lines and the ending, checked mechanically.
   - **Check errors:** the run's own check error codes.
   - **Length:** the script's estimated length against the target.
3. It writes a report by case and genre, compared with a stored baseline.

## 2. Facts (from code, sandbox `11701db45`)

1. **Submit.** `POST /api/v1/rc3-script-jobs/submit` (`app/api/routes/rc3_script_jobs.py:65`) takes
   `Rc3ScriptJobSubmitRequest` (`app/models/job.py:1847`): `project_id`, `part_index`, `text`, `brief`, `llm_provider`
   (`gemini` / `anthropic`) and `source_revision`.
   - It authenticates with `X-Internal-Secret` + `X-User-Id`, as the Next.js proxies do.
   - It calls `enforce_spend(user, "rc3_script")`. An admin account has no spending limit (S8).
2. **Refusals.** `create_rc3_script_job` refuses a text that doesn't match the project's current story part or
   chapter, when the project has one (`_rc3_current_source_digests`). A project with no applied story is "not known",
   and the submit goes ahead.
3. **Result.** The run is the doc `projects/{projectId}/rc3Runs/{jobId}`. A ready run holds:
   - `storyPack`, `script` and `views` (including `scriptDigest`)
   - `checkErrors`, `fidelity` and `brief`
   - `source.s3Key`

   The status endpoint only reports progress. The script itself is read from the run doc.
4. **Contract.** `PUT /api/v1/rc3-fidelity` (`app/api/routes/rc3_fidelity.py:79`) needs the project's owner or an
   admin (`require_project_decider`).
   - A contract is **stamped** with a story only when it's saved with a `run_id`: the run's text digest and
     `sourceRevision`.
   - `select_contract` applies a stamped contract only to runs with the same digest and revision.
   - So a contract reaches 02 only after one run of that exact text exists.
5. **What 02 reads from the contract.** `editorial_inputs`: `locked_dialogue` (text, speaker, source ref),
   `must_keep_source_refs` (refs and description) and `dialogue_policy`.
6. **Brief shape.** `app/prompts/rc3/data/brief.example.json`: `purpose`, `target_duration_sec`, `fps`,
   `dialogue_language`, `allow_voiceover`, `style` and others.
7. **Script shape.** `adaptation.schema.json`:
   - scenes have `scene_id`, `location_ref`, `time_context`, `purpose`, `estimated_duration_sec` and `beats`
   - beats have `kind`, `delivery`, `text`, `actor_refs` and `source_refs`
   - there are also `adaptation_changes`, and `issues` with codes
8. **Paragraph IDs.** `rc3_script.split_paragraphs` gives `P0001…`. Cases and contracts refer to these IDs.
9. **Existing labels.** `eval/data/episodes/*.json`: 579 scene labels, all `ai_draft`, with no source text.
   `must_keep_element`, `evidence` and `viewer_question` can seed drafts.
10. **Sandbox guard.** `.env.sandbox` holds the sandbox project's settings. `npm run dev:sandbox` refuses production
    values. The runner needs the same guard.
11. **RC3 reads text and glossary together** (`app/workers/handlers/rc3_script_generation.py`, about lines 301–338).
    - The text it receives has entity IDs instead of names. The narin run's text has `C_NARIN_PRESENT` 46 times.
    - Before any model call, the handler loads the glossary from `projects/{p}/idConverter/data` (field `glossary`),
      and fails the job with `glossary_unavailable` if the read fails.
    - The glossary drives the series canon (which also picks the 01 and 02 prompt variant), the per-paragraph item tags,
      the place-ID repair after 01 and the source checks. The run records `source.glossaryDigest`
      (`rc3_source_version.glossary_digest`).
    - Each entry is `{name, role, type, variants}`. `rc3_script.glossary_entries(glossary)` flattens it into one
      `{id, type, name, description}` row per variant, and the variant ID is the ID the text uses.
12. **Paragraph split mode.** The handler splits by blank lines, or by single lines when
    `rc3_line_paragraphs_enabled` is on (set by a quality profile in `app/core/rc3_profiles.py`). The run records the
    mode as `source.paragraphSplit`. Sandbox used `blank` for the narin run.

## 3. Decisions

From the intent: P1 (phase 1 scope, the runner goes through sandbox, minimal tests).

New here:

- **S1: Where it lives (settles D1 for phase 1).** Runner and scoring in `mithril-backend/scripts/rc3_eval/`, so it
  shares the backend's environment, templates and `split_paragraphs`. Cases stay in `eval/data/rc3/`, as in the
  intent. Results go to `mithril-backend/.rc3_eval/runs/<timestamp>/`, which git ignores.
- **S2: Case consent (settles D2, Q3, 2026-11-30).** The team has client consent for every episode we hold, so all
  phase 1 cases live in `eval/data/rc3/` and are committed. `case.yaml` still records
  `consent: {client_agreed, by, date}`. `eval/data/rc3-private/` (git-ignored, same layout) stays for any future work
  without consent, and the runner reads both. Both #1073 and #1072 export read
  `mithril-backend/scripts/rc3_corrections/consent.yaml` (#1072 S9).
- **S3: One sandbox project per case, kept between runs.**
  - The runner creates it once, owned by the eval admin (S8), named `eval-<case_id>`. It has no story applied (Fact 2), and
    its ID is recorded in `mithril-backend/.rc3_eval/projects.json`.
  - **Priming:** the first time a case runs, or after its `source.txt` changes, the runner makes one priming run and
    then saves the contract with that run's ID, so the contract is stamped (Fact 4). The priming run isn't scored.
  - Later runs of the same text get the contract, as a PD's runs do.
- **S4: The judge is Gemini too (settles D5, Q2, 2026-11-30).** Anthropic isn't configured on sandbox. The script runs
  on the backend's script model (`GET /api/v1/rc3-script-jobs/models`, today `gemini-3.8-flash`). The answer and
  grade calls run on Gemini with `--judge-model`, which defaults to the same model. The judge stays independent from
  the writer in other ways:
  - It's a separate call that never sees the writer's prompt, the source, the story view or scene purposes (S5).
  - The answer call never sees the key, and the grade call never sees the script.
  - Both model IDs are recorded in every run, so a later switch to another judge model is visible in the report.
- **S5: The answerer sees only the beats.** It gets a numbered list of beats (scene ID, kind, speaker name, text) and
  the questions. It doesn't get the source, the story view, scene purposes or the key. Grading is a second call that
  sees the answer and the key, but not the script.
- **S6: Repeats.** `--repeats N`, default 1 in phase 1. With N > 1 the report shows mean and spread. With N = 1 it
  says that changes under 10% are treated as noise (intent P1).
- **S7: Baseline.** `eval/data/rc3/baseline.json` holds scores only, with no text, and is committed. `--set-baseline`
  writes it from the current run. Every run is compared with it.
- **S8: The eval runs as an admin (Q1, 2026-11-30).** An admin runs the eval with an admin account. It has no
  spending limit, and as owner and admin it can save contracts (Fact 4). The account's user ID is read from
  `.env.sandbox` (`RC3_EVAL_USER_ID`).
- **S9: The first set (Q3, 2026-11-30).** 14 episodes, each the first episode (chapter 1) of its series, chosen for
  sub-genre spread and for what each one stresses:

  | Case | Series file | Sub-genre | What it stresses |
  |---|---|---|---|
  | `narin_ep01` | (the dream and pinky-promise story) | romance-fantasy, comedy | Dream vs. reality, a promise's terms, an echoed word, "ordinary" tone |
  | `anicenter_ep01` | `anicenter_001-010.json` | romance-fantasy | Misunderstanding; a jump back 6 months |
  | `galatea_ep01` | `galatea_01-10.json` | modern romance | A stranger watching; tension with little dialogue |
  | `unnie_ep01` | `unnie_01-010.json` | romance drama | Hidden identity; a flashback ("5 months earlier") |
  | `youhateme_ep01` | `youhateme_01-010.json` | palace romance-fantasy | Reputation vs. reality; hidden motive; a flashback |
  | `guest_ep01` | `guest_01-010.json` | historical romance | Archaic speech and speech levels; death and disappearance |
  | `suwan_ep01` | `suwan_15_00pr.json` | dark romance | A turn into threat; tone must not be softened or pushed further |
  | `devilhunt_ep01` | `devilhunt_001-010.json` | martial arts | Time jumps (ages 6, 16, 17); a name's meaning |
  | `geomma_ep01` | `geomma1_01-10.json` | martial arts, return | Homecoming after 40 years; a young face doubted |
  | `grf_ep01` | `grf_01-010.json` | war, return | 21 years compressed; resolve and longing |
  | `see_ghost_ep01` | `see_ghost_01-10.json` | occult horror | Fear that should stay fear; dying and the spirit state |
  | `quest_ep01` | `quest_01-010.json` | game fantasy | On-screen system messages vs. speech; banter |
  | `surgeon_ep01` | `surgeon1_01-010.json` | medical drama | Workplace speech levels; jargon |
  | `forest_ep01` | `forest_01-10.json` | fantasy | Little dialogue; a discovery shown, not said |

  The labels have no text, so each episode is first taken through story setup and ID conversion in a sandbox project,
  and the case is exported from that project (S10, D1). For series files labeled as one long episode, only chapter 1
  is used. Each case is drafted with D1 and approved by a PD before it counts (C4).
- **S10: Cases hold the ID-converted text and its glossary (2026-11-30).** The eval measures what RC3 receives in
  production (Fact 11), not raw text.
  - `source.txt` is the text after ID conversion, as the RC3 run received it.
  - `glossary.json` is a snapshot of the glossary it was converted with.
  - The runner writes that glossary into the eval project before priming, so the handler finds it as in production.
  - Questions, answers, moments and wrong readings are written with **names**, not IDs. The draft prompt gets an
    ID → name list built from the glossary, with each variant's description.
  - Locked-line speakers are stored as the **variant ID** (`speaker_id`), with a readable `speaker` beside it (C5).
  - **Scope limit:** the eval measures RC3 *given a correct ID conversion*. ID converter mistakes are baked into the
    case, not detected. A good score says nothing about the ID converter.
- **S11: Paragraph split mode is part of the case (review, 2026-11-30).** `case.yaml` records `paragraph_split`
  (`blank` or `line`). The loader splits with it, and the runner refuses to score a run whose `source.paragraphSplit`
  differs (N7). This keeps refs from silently pointing at different text if sandbox's profile changes.
## 4. Requirements

### 4.1 Case format and loader (day 2)

- **C1.** `eval/data/rc3/<case_id>/` holds three files:
  - `source.txt`: the ID-converted episode text, exactly as the RC3 run received it (S10)
  - `glossary.json`: the glossary snapshot, in the stored shape (`[{name, role, type, variants}]`)
  - `case.yaml` (C2)
- **C2.** `case.yaml`, as a Pydantic model in `scripts/rc3_eval/case.py`:

  ```yaml
  case_id: narin_ep01
  genre: romance-fantasy
  media_type: webnovel
  draft: true                     # true until a person approves the answer key
  labeled_by: null
  checked_by: null
  consent: { client_agreed: false, by: null, date: null }
  provider: gemini                # script provider (S4)
  paragraph_split: blank          # blank | line (S11); must match the run's source.paragraphSplit
  exported_from: { project: "...", run: "..." }   # where source.txt and glossary.json came from, if exported
  brief:                          # RC3 brief fields (Fact 6); defaults from brief.example.json
    purpose: trailer
    target_duration_sec: 60
    allow_voiceover: false
  contract:                       # saved with PUT /rc3-fidelity (Fact 4)
    required_moments: [{ id: M1, source_refs: [P0012, P0013], description: "..." }]
    locked_lines: [{ text: "...", speaker_id: C_NARIN_PRESENT, speaker: "나린", source_ref: P0013 }]  # C5
    dialogue_policy: null
  answer_key:
    questions: [{ id: Q1, q: "...", a: "...", source_refs: [P0013] }]
    ending_ref: P0041
    must_not: ["..."]
    characters: [{ name: "...", voice: "..." }]
  ```

- **C3.** The loader splits `source.txt` with `split_paragraphs(text, paragraph_split)` and refuses a case whose
  `source_refs`, `ending_ref` or contract refs name a paragraph that doesn't exist. It also refuses a case with no
  questions, and a case whose `glossary.json` is missing or isn't a list. It computes the glossary digest with
  `rc3_source_version.glossary_digest`.
- **C5. Speakers are variant IDs.** A locked line has `speaker_id`, the variant ID of the one who says it (for
  example `C_MYSTERIOUS_BOY_CHILD`), and `speaker`, a readable name for the PD only.
  - *Why not names:* the glossary names whole entities, so the boy and the grown man are both 미스터리한 남자. Each run's
    StoryPack names variants its own way (미스터리한 남자아이). Neither name is stable enough to match on.
  - The loader refuses a `speaker_id` that isn't a variant in `glossary.json`, and a `speaker` that is an ID.
  - `speaker` comes from the source run's StoryPack when exported with `--from-run`. Otherwise it's the glossary name,
    plus the start of the variant's description when two variants share a name.
- **C4.** `draft: true` cases run only with `--include-drafts`. They're never scored into the report's totals or the
  baseline.

### 4.2 Drafting script (day 2)

- **D1.** `scripts/rc3_eval/draft_case.py --case-id <id> --genre <g> [--labels <episodes json>]`, with the input from
  one of:
  - `--from-run <projectId>/<runId>`: reads, read-only from sandbox, the run's text (`source.s3Key`), its
    `source.paragraphSplit`, and the project's glossary (`idConverter/data.glossary`). It warns when the glossary's
    digest differs from the run's `source.glossaryDigest`, since the glossary has changed since that run.
  - `--source <file> --glossary <file> [--paragraph-split blank|line]`: the same, from files. The split mode
    defaults to `blank`, because a file doesn't record it.

  It writes `source.txt`, `glossary.json` and a draft `case.yaml` (with `paragraph_split` and `exported_from`).
- **D2.** It calls one registered template, `app/prompts/rc3_eval_case_draft.py` (`v2`), with:
  - the paragraphs
  - an ID → name list from `glossary_entries`, telling the model to write names, never IDs
  - when given, the existing labels for that episode (`must_keep_element`, `evidence`, `viewer_question`)

  It returns 3–6 questions with answers and refs, 2–5 required moments, the locked-line candidates quoted exactly from
  the paragraphs with the speaker's variant ID, `ending_ref`, and up to 3 `must_not` items.
- **D3.** A locked-line candidate that doesn't appear word for word in its paragraph is dropped. A `speaker_id` that
  isn't a known variant ID is left empty with a note. The readable `speaker` is filled in per C5. The case is always
  written with `draft: true`.
- **D4.** It refuses to replace an existing `case.yaml` unless `--force` is given, before any model call.
- **D5.** With `--labels`, only chapter 1's scenes are used: the episode-1 scenes up to where the `source_range` offset
  first goes back, and that start within the text.

### 4.3 Runner (day 3)

- **N1.** `scripts/rc3_eval/run.py [--case <id>…] [--repeats N] [--include-drafts] [--set-baseline]`.
- **N2. Sandbox guard.** The runner reads the backend URL, internal secret, eval admin's user ID (S8) and Firestore
  project from `.env.sandbox`. It refuses to start if the Firestore project isn't the sandbox one, or if the backend URL isn't the
  sandbox backend.
- **N3.** For each case, it ensures the case's project, then:
  1. Writes the case's glossary to `projects/{p}/idConverter/data` as `{glossary: [...]}`, merged, and nothing else.
     It's written only when the stored glossary's digest differs from the case's.
  2. Primes (S3). It primes again when the text digest or the glossary digest changed since the last priming.
  3. Submits `repeats` script jobs with `text`, `brief` and `llm_provider`. `part_index` and `source_revision` are
     left unset.
- **N4.** It polls the status endpoint until the job is done or failed. The time limit is 15 minutes per job, and a
  job that runs out of time is recorded as `timeout`. It then reads the run doc (Fact 3) with the sandbox credentials.
- **N5.** It records each run's inputs:
  - the git SHA of the checkout the runner runs from, labeled as such
  - the sandbox backend's SHA as `unknown`, because the backend doesn't report its version (Q4)
  - a `GET /config` snapshot
  - the prompt versions and model IDs as the run doc records them
  - the judge model (S4)

  Prompt versions and the config snapshot are what make two runs comparable. A version endpoint isn't added in
  phase 1.
- **N6.** Jobs run up to 3 at a time. A failed or timed-out job is reported as such and never scored as zero.
- **N7. Input check before scoring.** A run is scored only when its `source.paragraphSplit` equals the case's
  `paragraph_split` and its `source.glossaryDigest` equals the case glossary's digest. Otherwise it's reported as
  `input_mismatch`, naming which one differs, and isn't scored.

### 4.4 Scoring (day 3)

- **K1. Questions.**
  - The answer call uses `app/prompts/rc3_eval_answer.py` (`v1`), with the beats only (S5) and all of the case's
    questions. It returns one answer per question, or `not in the script`.
  - The grade call uses `app/prompts/rc3_eval_grade.py` (`v1`), with the question, the key answer and the given answer.
    It returns `correct`, `partial` or `wrong`, with one reason.
  - Score: correct = 1, partial = 0.5, wrong = 0, averaged over the case's questions.
- **K2. Must-not.** In the same answer call, each `must_not` item is asked as a yes/no question ("Does the script say
  or show that …?"). A `yes` is a violation.
- **K3. Required moments.** A moment is covered when at least one beat's `source_refs` shares a ref with the
  moment's `source_refs`.
- **K4. Locked lines.** A locked line is kept when a dialogue beat contains the line's normalised text and, when the
  line has a `speaker_id`, that ID is in the beat's `actor_refs`. No names are compared (C5). This uses
  `rc3_fidelity.normalise`, imported rather than copied.
- **K4a. Contract sent to the backend.** Locked lines are sent with `speakerName` empty, so the backend's fidelity
  check matches on the text alone, and a run's StoryPack naming can't cause a false failure. The speaker is checked by
  K4 instead.
- **K5. Ending.** The ending is kept when one of the last 3 beats of the last scene cites `ending_ref`, or a later
  paragraph.
- **K6. Length.** `sum(estimated_duration_sec) / brief.target_duration_sec`, reported as a ratio. A ratio outside
  0.8–1.25 is flagged.
- **K7. Check errors.** The codes in `checkErrors` and in `fidelity`, listed per case and counted per code.

### 4.5 Report and baseline (day 4)

- **E1.** Each run writes `results.json` (every case, repeat and score, with the judges' reasons) and `report.md`:
  - a header stating the S10 scope limit (RC3 given a correct ID conversion)
  - a table per case (question score, must-not violations, moments, locked lines, ending, length, error codes)
  - mean per genre
  - overall means
  - a diff against `baseline.json`, with changes over 10% marked
- **E2.** `--set-baseline` writes the overall and per-case scores to `baseline.json`, with the run's inputs (N5).
  It refuses when any case failed or timed out.
- **E3.** Day 4 also drafts the first cases with D1 and makes one baseline run with the approved ones.
- **P1.** The three templates (`rc3_eval_case_draft` at `v2`, `rc3_eval_answer`, `rc3_eval_grade`) are added to
  `registry.py` and the lockfile. `app/prompts/rc3/` is not touched.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| The eval writes to production | N2 refuses non-sandbox settings; projects are created only under the eval user (S3) |
| The answer judge reads more than the beats | S5: the answer template takes only beats and questions; the key goes only to the grade call |
| The same model writes and grades, and favours its own style | S4/S5: separate calls with no shared context; the answerer sees beats only; the grader never sees the script. The blind PD comparison (postponed) is the real check |
| The contract doesn't reach 02 | S3 priming; the report records per run whether `fidelity` shows the contract applied or skipped |
| A runner on a different checkout from the sandbox backend | N5 records both, and the report warns that the backend SHA is unknown |
| Score noise read as change | S6: with one repeat, changes under 10% are marked as noise |
| A failed job counted as a bad script | N6: failures and timeouts are reported apart and never scored |
| Client text committed without consent | S2: consent is recorded per case; work without consent goes to the git-ignored folder |
| Drafted keys treated as truth | C4: drafts are never in totals or the baseline |
| A run made with another glossary or split mode is scored | N7 refuses it as `input_mismatch` |
| The glossary isn't in the eval project, so the handler fails with `glossary_unavailable` or runs without it | N3 writes it before priming; a `glossary_unavailable` run is a failed run (N6), not a zero |
| ID converter mistakes hidden inside a good score | S10 scope limit: stated in the report header and the intent; ID conversion is out of scope |
| Locked lines fail because of how a speaker is named | C5 stores variant IDs; K4 matches IDs; K4a sends no speaker name to the backend |

Tests to run: `tests/test_prompt_lockfile.py` and `tests/test_prompt_version_guard.py` (CI). The runner and scoring
have no unit tests in phase 1 (intent P1). The first baseline run is checked by reading its report against the
scripts.

## 6. Open questions

None. Q1–Q4 were settled on 2026-11-30: S8, S4, S9 with S2, and N5.
