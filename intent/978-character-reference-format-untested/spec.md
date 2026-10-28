# Spec: A/B test of how image and video prompts refer to characters

- **Issue:** #978
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-28

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
Child 1 (clip count and cost, read-only) gates the rest. The run (child 6) needs #977 deployed to
sandbox with `COMMON_PROMPT_RULES_ENABLED` ON, and #977's own sandbox audit already taken.

---

## 1. Summary

The CEO wants two ways of referring to characters compared on Episode 1, through to video:

- **Arm A, ID only.** Prompts name a character by `C_X` alone.
- **Arm B, ID + appearance.** Prompts carry the ID and a short appearance description.

The PD scores clips with two or more characters, blind, on swapped characters, character count
and sheet match. If A clearly wins, the format switches to A. A tie means B.

Reading the code for this spec turned up seven things that shape the design:

1. **The slot is ready and can be set per call.** `render_common_rules(stage, character_slot)`
   (`app/prompts/common_rules.py:184`) takes the rule 3 slot. With the gate ON, every template
   builds its block at call time: `_common_block` (`storyboard.py:75`),
   `_story_master_system_prompt` / `_video_master_system_prompt` (`direction_analysis.py:215`,
   `:507`) and the derive builder (`storyboard_derive.py:81`). Only the gate-OFF prompts are
   module-level constants. So a per-project arm needs no prompt restructuring, only a value
   passed down. No caller passes one today.
2. **There is a per-project setting to copy.** `get_work_genre` (`app/services/firestore.py:2447`)
   reads `genreHint` from `projects/{id}/settings/pipeline` once per job (#920). The arm uses
   the same document and the same read pattern.
3. **`copyProject` copies `settings/pipeline` but not Story Adaptation** (`projects.ts:350`,
   `:397`). An arm set on the source would carry into both copies. Story Adaptation lives at
   `storyAdaptation/data` + `storyAdaptation/data/parts/part_N` (`storyAdaptation.ts:45-51`).
   Approval (#901) is on the part doc itself (`reviewedJobId === jobId`, `:596`), so a straight
   copy keeps approval and the storyboard gate stays open.
4. **Copied part docs would be counted twice.** `pairs:stats` and the adaptation audits read
   every project's parts through `collectionGroup('parts')` / `collectionGroup('storyAdaptation')`
   (`storyAdaptation.ts:576`, `:737`). Two copies of a reviewed project triple its cases in the
   #733 first-pass rate.
5. **PropDesigner reads the storyboard.** Detection takes the storyboard scenes as input
   (`api/generate_prop_sheet/detect/route.ts:31`). This is why the intent copies after
   `bg-sheet` and reruns `storyboard` in each copy. The rerun may assign different
   `backgroundId`s or character IDs than the sheets were made for.
6. **The beat video prompt opens with `static_description`.** `assembleBeatPrompt`
   (`VideoGenerator/utils/assembleSeedancePrompt.ts:23`) writes
   `"<static_description>, one continuous shot."` before the beats. That field is
   appearance-only today, so arm A's video prompt would still describe people unless the arm
   changes that field too.
7. **The binder leaves Arm A with no subject.** `resolve_placeholders`
   (`core/reference_binding.py:192`) turns `{C_X}` into `from Image N`, or removes it when the
   gate is off, the provider is single-image, or the ID has no image. `{C_X} turns` becomes
   `from Image 2 turns`, or just `turns`.

This spec:

1. counts the clips, checks their sheets and prices the run (§5.1)
2. makes `copyProject` copy Story Adaptation and mark the copy, so audits can leave it out (§5.2)
3. adds a per-project `characterRefArm` that picks the rule 3 slot text for Storyboard, Storyboard
   derive and Direction Analysis video, and stamps the arm on what each job writes (§5.3, §5.4)
4. gives the binder a subject noun for Arm A (§5.5)
5. adds scripts that set the arm, check the copies, export a blind scoring sheet and tally it
   (§5.6)
6. runs the test on sandbox and records the decision on #978 (§5.7)

### Decisions carried from the intent (2026-10-28)

| Decision | Effect on this spec |
|---|---|
| Two arms only, no arm for today's mixed format. A tie means B. | Two arm values; today's slot stays the default for every project without an arm. |
| Copy after `bg-sheet`, then rerun `storyboard` + `direction-analysis` in each copy. | §5.7 run order; ID drift is checked before frames are made (§5.6, C3). |
| Sandbox only, on the client's Episode 1 project. | No prod deploy of the arm reader is needed; it is harmless there (no arm set = today). |
| No cost cap. | Frames and video for every clip with two or more characters, in each arm. Child 1 still prints the estimate. |

---

## 2. Sources and policies applied

There is no skill or guide for security or UX in this repo. The two project skills (`intent`,
`plan`) set the process this spec follows. The rules applied come from these sources:

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | No written policy. Controls in code: `X-Internal-Secret` on frontend→backend, Mithril session cookie, `getProject(id, user)` ownership check in `copyProject`. No `firestore.rules` in the repo. | §8. No new route. The arm is an allowlisted enum and is never put into prompt text. The scoring export holds client content and stays out of the repo. Conflict in C1. |
| UX standards | No written standard; `guides/i18n.md` (typed `t()`, `mithril/no-raw-hangul`). | No UI in this change: the arm is set by script and is deliberately not shown, so scoring stays blind (C2). |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`. New gates default OFF, measure first, one child at a time. | Followed. Conflicts in C4 and C5. |
| Prompt policy | `guides/prompt-management.md:169`: "No runtime prompt selection, no A/B … file an issue if there is something concrete to A/B." | #978 is that issue. The guide gets an amendment for this one case (C4). |
| Domain rules | CEO decision 10/27 (on #978), #977 spec §5.5 (rule 3 base + slot), #965 roster format. | Arm slot texts (§5.4). |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | `copyProject` copies `storyAdaptation/data` and every `storyAdaptation/data/parts/*` doc, including approval fields, with S3 prefixes rewritten like the other copied stages. | Unit test on the copy helper; manual copy on sandbox |
| FR2 | Every copied project root and copied part doc carries `copiedFromProjectId`. `pairs:stats`, `listAdaptationSceneCounts` and `listAdaptationDocSummaries` leave copied parts out by default. | Unit tests |
| FR3 | `copyProject` does not carry `characterRefArm` into the copy. | Unit test |
| FR4 | `projects/{id}/settings/pipeline.characterRefArm` ∈ {`id_only`, `id_appearance`}. Missing, empty or unknown means no arm. An unknown value logs a warning and is treated as no arm. | Backend unit tests |
| FR5 | Each Storyboard, Storyboard derive and Direction Analysis job reads the arm once at start and uses it on every pass, part and retry of that job. | Handler unit tests |
| FR6 | With the common rules gate ON and an arm set, the rule 3 slot for `storyboard`, `storyboard_derive` and `da_video` renders that arm's text (§5.4). `da_story` and every other stage keep the default. | Render tests |
| FR7 | With no arm, or with the common rules gate OFF, every template renders byte-identical to today (the #977 golden files on the OFF path, the default slot on the ON path). | Golden tests |
| FR8 | Each job's meta records `character_ref_arm` (null when none) and whether it was applied. Storyboard scene docs, `directionAnalysis` and video job docs written under an arm carry `characterRefArm`. | Handler unit tests |
| FR9 | In Arm A, a resolved placeholder becomes `the character from Image N`, and an unresolved one becomes `the character`. Without an arm, the binder output is unchanged. | Binder unit tests |
| FR10 | The video job reads the arm of its own project at submit. | Handler unit test |
| FR11 | Scripts: set the arm (refuses to change an arm already set unless `--force`); check a copy (ID drift, stale clips); export a blind scoring sheet; unblind and tally. | Script tests on fixtures |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No new route, job type, provider or LLM call. |
| NFR2 | The arm only selects among fixed constants. Its value never appears in prompt text. |
| NFR3 | Arm slot texts are hashed into the `_hash_extra` of the templates that render them (storyboard free-form v10, trailer v6, slot v5, derive, DA video v6). Those templates get a version bump and relock. The other four #977 templates don't change. |
| NFR4 | Text-to-video only. The arm is set only on the test's two sandbox copies. |
| NFR5 | No UI and no translation keys. Scoring happens in a sheet the scripts produce. |
| NFR6 | Warn-only throughout: no arm path can fail a job. A failed arm read means no arm. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Rule 3 slot | `DEFAULT_CHARACTER_SLOT` holds today's text for `storyboard`, `storyboard_derive`, `da_story`, `da_video`; `render_common_rules(stage, character_slot)` replaces it when given | `common_rules.py:143`, `:184-210` |
| Gate read | Each handler reads `settings.common_prompt_rules_enabled` once per job | `storyboard_generation.py:1120`, `:1934`, `:2201`, `:2378`; `direction_analysis_generation.py:279` |
| Job meta | `{"stage", "prompt_version", "common_rules"}` already written per LLM call | `direction_analysis_generation.py:304`, `:360`; `storyboard_generation.py:1234`, `:1956` |
| Per-project read | `get_work_genre(project_id, fallback)` reads `settings/pipeline`, returns the fallback on any error | `firestore.py:2447-2466` |
| Roster | DA writes `{C_ID}` after an appearance description, in `beats[].action` only, for clips with a `character_roster` | `direction_analysis.py:705-724`, `:954-991` |
| Placeholder-free fields | `narrative_action`, `static_description`, `dynamic_description_a-d` must carry no placeholder (warn-only validator) | `reference_binding.py:72-92` |
| Beat video prompt | `static_description` line, then beats, Camera, Light, Style, Avoid; assembled in the browser, submitted as `job.prompt` | `assembleSeedancePrompt.ts:23-45` |
| Binder | Called once at video submit with `enabled=settings.seedance_reference_binding_enabled` and `multi_reference=provider.id == "seedance"` | `video_generation.py:510-522` |
| Copy | Copies `settings/pipeline`, character/prop/bg sheets, storyboard scenes, video clips, frames; not `storyAdaptation`. Client-side, behind `getProject(sourceProjectId, user)` | `projects.ts:350-600` |
| Approval | `reviewed = reviewedJobId === jobId` on each part doc | `storyAdaptation.ts:596`, `:638` |
| Cross-project reads | `collectionGroup('parts')` + `collectionGroup('storyAdaptation')`, filtered by grandparent | `storyAdaptation.ts:576`, `:737`; `scripts/adaptation-pairs-stats.ts:85` |
| Frame legend | Sheets are labelled by role ("sheet", "background", "earlier frame"); the image prompt names characters by `C_ID` | `prompts/image.py:22-50` |

---

## 5. Design

### 5.1 Child 1: clip list, sheet check and cost (read-only, free)

A backend script reads the source project's Stage 35 parts and lists every clip whose
`charactersFeatured` holds two or more `C_` IDs. Per clip it prints the stable key
(part, scene index, clip index), the IDs, whether each ID has a character sheet, and the
clip's seconds. Totals: clip count, clips with a missing sheet, and an estimated cost. The
estimate counts two storyboard and DA runs, two frames per listed clip, and two Seedance
renders per listed clip at $0.60984 per 5 s (`reference_video_cost_formula`).

If fewer than about 8 clips qualify, the run is too small to say anything. The CEO decides
whether to add Episode 2 (Q1) before any code is written.

### 5.2 Child 2: copy Story Adaptation and mark copies (frontend)

`copyProject` gains:

- `copyDocumentIfExists(storyAdaptation/data)` and
  `copyCollectionWithNested(storyAdaptation/data/parts)`, through the same S3 prefix rewrite as
  the other stages. Approval fields (`reviewedJobId`, `reviewedAt`, `reviewedBy`) are copied
  as they are. The content is identical, and the storyboard gate (#901) needs them.
- `copiedFromProjectId: <source id>` on the new project root and on each copied part doc.
- `characterRefArm` removed from the copied `settings/pipeline`.

`listAdaptationSceneCounts`, `listAdaptationDocSummaries` and `pairs:stats` skip parts with
`copiedFromProjectId`. `pairs:stats --include-copies` brings them back.

This changes Copy for every user, not just the test (C6).

### 5.3 Child 3: the arm field and how jobs read it (backend)

- `CharacterRefArm` enum in `app/models/job.py`: `ID_ONLY = "id_only"`,
  `ID_APPEARANCE = "id_appearance"`.
- `JobQueueService.get_character_ref_arm(project_id) -> CharacterRefArm | None`, shaped like
  `get_work_genre`: one read of `settings/pipeline`, returning None on a missing doc, an unknown
  value (with a warning) or any read error.
- Each Storyboard and DA job reads it once, next to the existing `common_rules` read, and passes
  `character_ref_arm` down to the builders the same way `common_rules` goes today. When
  `common_rules` is False the arm is ignored, and the meta records
  `character_ref_arm_applied: false`.
- Meta gets `character_ref_arm` and `character_ref_arm_applied` on every LLM call in those jobs.
- The written docs get `characterRefArm`: each storyboard scene doc, each `directionAnalysis`
  map, and the video job doc (§5.5). Old docs don't have it, which means none.

DA auto-chains from Storyboard as it does today. Both jobs read the same project, so they read
the same arm. A flag flipped between runs can no longer mix arms.

### 5.4 Arm slot texts

The slots live in `common_rules.py` as `CHARACTER_REF_ARM_SLOTS: dict[CharacterRefArm, dict[str, str]]`,
for the three stages below. `render_common_rules(stage, character_slot=…)` gets the text; the
signature stays as #977 left it.

| Stage | Arm A, `id_only` | Arm B, `id_appearance` |
|---|---|---|
| `storyboard`, `storyboard_derive` | In `imagePrompt*`, name each character by `C_` ID alone, spelled exactly. Don't describe hair, face, build or clothing. The character sheet supplies the look. With two or more characters, state each one's left/right position. | In `imagePrompt*`, at a character's first mention in each prompt write `C_ID (appearance)`: a short description of hair, build and outfit, taken from the source and consistent with the sheet. Later mentions use `C_ID`. With two or more characters, state each one's left/right position. |
| `da_video` | In `beats[].action`, the subject is `{C_ID}` alone, with no appearance description: `{C_HANA_PRESENT} turns toward the door`. `static_description` describes only the setting, with no people. `narrative_action` and `dynamic_description_X` stay as today. | Today's rule: in `narrative_action`, `static_description` and `dynamic_description_X`, describe characters by appearance or role, never by name or bare ID. In `beats[].action`, appearance first, then `{C_ID}`. |

Notes:

- Arm B at video is today's default, word for word. The roster format (#965) has braces and
  the binder needs them. The CEO's `C_X (appearance)` with no braces would reach Seedance raw.
  At the image stage the image model has no binder, so B follows the CEO's wording (Q2).
- Arm A clears `static_description` of people because it opens the beat prompt (finding 6).
  It is also what the legacy `Action:` path and the frame prompt read, but only in the two
  test copies.
- Arm B's appearance comes from the source text, as DA already writes it, not from the sheet
  description. The storyboard prompt doesn't receive sheet descriptions today, and adding them
  would be a second change inside the arm (Q3).
- The frame legend (`prompts/image.py`) stays the same in both arms (Q4).
- The roster block's "describe by appearance" line (`direction_analysis.py:707`) contradicts
  Arm A. In Arm A, the roster rule text renders a sibling line, `ROSTER_RULE_TEXT_COMMON_ID_ONLY`.
  It is in the DA video `_hash_extra`.

### 5.5 Child 4: subject noun in the binder (backend)

`resolve_placeholders(prompt, ordered, enabled, multi_reference, subject_noun=None)`:

- `subject_noun=None`: today's behavior, unchanged (existing tests pin it).
- `subject_noun="the character"`: a resolved placeholder becomes
  `the character from Image N`, and an unresolved or disabled one becomes `the character`
  instead of being removed. The opening-frame line stays as it is.

`_stage_submit` (`video_generation.py:500`) reads the project's arm once and passes
`"the character"` for `id_only` only. It stores `character_ref_arm` on the video job doc next
to `resolved_prompt`. The arm decides only the noun. It never decides whether binding is on.

"The character" is the same for everyone in the clip, so with two characters and a missing
image, Arm A can't tell them apart. That isn't a bug in the binder. It is what Arm A means,
and the score should show it. Clips where an ID has no image are flagged in the export (§5.6),
so the PD can see why.

### 5.6 Child 5: scripts (backend `scripts/`, sandbox service account)

| Script | Does |
|---|---|
| `set_character_ref_arm.py <project> <arm\|none>` | Writes the field. Refuses to overwrite an existing arm without `--force`. Prints the project name, so a copy-paste slip is visible. |
| `check_ab_copy.py <source> <copy>` | After the rerun storyboard: for each child 1 clip, prints whether its key still exists, whether every `charactersFeatured` ID and its `backgroundId` still have a sheet (ID drift, C3), and whether its storyboard and DA docs carry this copy's arm (stale-clip guard). Exits non-zero if any listed clip fails. |
| `export_ab_scoring.py <copyA> <copyB> --out <dir>` | For each listed clip in both copies: frame URL, video URL, the clip's source excerpt and the sheet images. Arms are relabelled `X`/`Y` at random per clip, and rows are shuffled. Writes a scoring `.xlsx` for the PD (columns: swapped, count, sheet match, ID in dialogue, banned word; each O/X) and a separate key file. Leaves out clips whose frame predates the copy's storyboard rerun, or whose docs lack the arm stamp. |
| `tally_ab_scoring.py <sheet> <key>` | Unblinds and prints the per-clip table and per-arm totals, with the ID-in-dialogue and banned-word counts computed from the docs, not by hand. |

The export and key file hold client frames, excerpts and URLs. They go to the scratch or
sandbox output folder, never the repo, and the key file goes only to the engineer who
tallies it (§8).

### 5.7 Child 6: the run (sandbox)

1. The source project is the client's Episode 1, run through `bg-sheet` with the #977 gate ON
   and binding ON (`SEEDANCE_REFERENCE_BINDING_ENABLED`). No arm is set.
2. An engineer, not the PD, copies it twice with neutral names (`Ep1 – 1`, `Ep1 – 2`) and sets
   the arms by script. The key stays with the engineer (C2).
3. Rerun `storyboard` in each copy; `direction-analysis` auto-chains.
4. `check_ab_copy.py` on both. If ID drift is above the threshold in Q5, stop and decide before
   spending on frames.
5. Generate frames, then video, for the listed clips only, in both copies. Nobody edits a
   prompt by hand (#931's editable tab) during the run. Any edit takes that clip out of the
   score.
6. Export, the PD scores blind, tally.
7. Post the table and the decision on #978, using the Q6 threshold.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| `projects/{id}/settings/pipeline` | `characterRefArm?: "id_only" \| "id_appearance"` | Missing = no arm |
| `projects/{id}` and `storyAdaptation/data/parts/*` | `copiedFromProjectId?: string`, on copies only | Missing = original |
| Storyboard scene docs, `directionAnalysis`, video job doc | `characterRefArm?` | Missing = none |
| Job meta (Storyboard, derive, DA) | `character_ref_arm`, `character_ref_arm_applied` | Missing = none |
| `prompts.lock.json` | 5 bumped entries (NFR3) | — |
| `guides/prompt-management.md:169` | Amendment for #978 (C4) | — |

No schema migration, no new gate. The arm field is itself the switch, and its default (missing)
is OFF.

## 7. Deploy order

The frontend copy change (child 2) is independent and goes first. Backend children 3 and 4 deploy
to sandbox. Nothing turns on until an arm is written, so prod can take them too, with no effect.
Child 5 scripts are not deployed. Child 6 runs after #977's sandbox audit.

## 8. Security

- **No new surface.** No route, job type, provider or secret. The arm is written by a script
  with the sandbox service account, not through the app.
- **Input handling.** The backend reads the arm against a two-value allowlist. Anything else
  counts as no arm. The value picks among constants and is never interpolated into a prompt, so
  a hostile value can't inject text.
- **Who can write the field.** `settings/pipeline` is written from the browser today
  (`genreHint`), and there is no `firestore.rules` in the repo to say who may write it (C1).
  The worst case is a user changing their own project's arm, which changes prompt wording on
  their own project and nothing else. Recorded, not fixed here.
- **Copy.** It keeps the existing ownership check. Copied approval fields keep the original
  reviewer's ID, which reads as a review of the copy (C6).
- **Client data.** The client's novel, frames and videos stay in the sandbox project and the
  scratch folder. The scoring sheet goes to the PD and the CEO only. Nothing is committed.
- **Cost.** No cap was set. Child 1 prints the estimate before anything is spent.

## 9. Testing

| Layer | Tests |
|---|---|
| Golden | No arm, gate OFF and ON: all 9 #977 templates equal their golden or default-slot renders (FR7) |
| Render | Per arm × the three stages: the slot text renders, appears once, and the other stages don't change (FR6); Arm A roster line used only in Arm A |
| Firestore | `get_character_ref_arm`: missing doc, missing field, unknown value, read error → None (FR4) |
| Handler | One read per job across retries; meta and doc stamps; `applied: false` with the gate OFF (FR5, FR8) |
| Binder | `subject_noun=None` equals today on the #963 fixtures; Arm A resolved, unresolved, disabled and single-image cases (FR9) |
| Video | Arm read at submit, stored on the job (FR10) |
| Copy | Stage 35 data and parts copied, prefixes rewritten, approval kept, `copiedFromProjectId` set, arm dropped (FR1–FR3); audits skip copies (FR2) |
| Scripts | Fixture-based: `check_ab_copy` drift and stale detection; the export's blinding (no arm text in the sheet) and shuffle; tally round trip (FR11) |
| Prompt guards | Backend lockfile and version guard |
| Lint | `npm run lint` exit code (copy change) |

## 10. Delivery plan (child issues, one at a time)

1. **Clip list, sheet check and cost** (§5.1). Read-only.
2. **Copy Story Adaptation, mark copies, audits skip them** (§5.2). Frontend.
3. **Arm field, per-job read, slot texts, stamps, version bumps, guide amendment** (§5.3, §5.4).
4. **Binder subject noun and video arm stamp** (§5.5).
5. **Scripts: set, check, export, tally** (§5.6).
6. **Sandbox run, scoring, decision on #978** (§5.7).
7. **Follow-up after the decision**, a separate issue: make the winning format the default slot
   (prod rollout, out of scope here), then remove the arm code, so the guide's "no runtime A/B"
   holds again.

---

## 11. Concerns and policy conflicts

**C1. No security policy and no Firestore rules in the repo.** I can't check who may write
`settings/pipeline`. The design limits the damage to an allowlist that picks fixed text on the
writer's own project. Closing that gap is out of scope.

**C2. The intent has the PD both running and scoring the test. Those two can't both be true
and still be blind.** Whoever runs the pipeline sees the prompts, and the prompts reveal the
arm: Arm B carries appearance text, Arm A doesn't. The spec moves the running to an engineer
and leaves only the scoring to the PD, with neutral project names and a shuffled, relabelled
sheet. If the PD has to run it, the score is not blind, and the result should say so (Q7).

**C3. Rerunning Storyboard may break the sheets the copies inherited.** PropDesigner and
BgSheet ran on the source project's storyboard. A rerun can rename a `backgroundId` or reach
for an ID with no sheet. Both arms rerun, so the damage is symmetric but adds noise.
`check_ab_copy.py` measures it before money is spent. The threshold is Q5.

**C4. Per-project prompt selection goes against `guides/prompt-management.md:169`** ("no
runtime prompt selection, no A/B"). The same guide says to file an issue for a concrete A/B,
and #978 is one. The mitigation is the #977 one (C2 there): every arm text is hashed under a
bumped version, and the job meta and the written docs record the arm, so one version string
covering two texts can still be told apart. The guide gets a dated amendment scoped to #978,
and child 7 removes the code. If the guide's owner won't allow even a temporary exception, the
fallback is two deploys with a deploy-wide flag. That brings back the arm-mixing risk the
intent lists.

**C5. No eval for the new wording.** The guide asks for one, and none covers these templates.
The A/B is the measurement. This is another knowing waiver, after #977 C8. It should be
recorded on #978.

**C6. Copy changes for everyone.** Copying Stage 35 fixes what every user gets, which is a
copy missing its adaptation. But it also carries approval and the reviewer's ID onto a project
nobody reviewed. The content is identical, so the spec keeps approval. Blocking it would make
every copy re-approve before its storyboard can run. Product owner to confirm (Q8).

**C7. Arm A isn't purely "ID only".** `narrative_action` and `dynamic_description_X` keep
appearance in both arms. Those fields reach the video model only on the legacy non-beat path
and in the frame prompt. Scrubbing them too would widen the change into fields #965 fixed on
purpose. Clips that fall back to the legacy path are flagged in the export.

**C8. One run per arm.** Storyboard is an LLM call, so part of any gap is sampling noise. With
about 10 clips, a single swap decides a lot. The intent already calls this directional. The Q6
threshold should be set before scoring, not after.

**C9. `static_description` in Arm A.** Removing people from it could also change composition
in the legacy and frame paths. That only happens in the Arm A copy, and it is the price of
keeping appearance out of the beat prompt.

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | If child 1 finds fewer than ~8 clips with two or more characters, add Episode 2, or run anyway? | CEO |
| Q2 | Test B wording: `C_X (appearance)` at the image stage, today's appearance + `{C_X}` at video (§5.4). Accept the split? | CEO / PD |
| Q3 | Arm B's appearance text: from the source, as proposed, or from the sheet description? The second adds a new input to the storyboard. | PD |
| Q4 | Keep the frame legend identical in both arms? | PD |
| Q5 | What ID-drift rate after the rerun stops the run before frames are made? Proposed: more than 1 listed clip with a missing sheet. | Rafi / PD |
| Q6 | What is "clearly wins"? Proposed: A ahead by 3 or more clips on swapped + count combined, and no worse on sheet match. Fix it before scoring. | CEO |
| Q7 | Can an engineer run the pipeline so the PD scores blind (C2)? | Rafi |
| Q8 | Should copies keep Stage 35 approval (C6)? | Product owner |
| Q9 | Who owns `guides/prompt-management.md` and signs off the #978 amendment (C4)? | Rafi |

Next step: answer Q1–Q9, then `plan.md`, then child 1.
