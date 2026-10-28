# Spec: Character reference format switch for A/B tests in Mithril

- **Issue:** #978
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-28

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
The switch only does anything once #977 is deployed with `COMMON_PROMPT_RULES_ENABLED` ON.

---

## 1. Summary

The CEO and PD want to compare two ways of referring to characters, ID only and ID + appearance,
by running both in Mithril and looking at the frames and videos themselves. This spec builds the
tool for that. It does not judge the results.

What the code showed:

1. **The slot is ready and can be set per call.** `render_common_rules(stage, character_slot)`
   (`app/prompts/common_rules.py:184`) takes the rule 3 slot. With the gate ON, every template
   builds its block at call time: `_common_block` (`storyboard.py:75`),
   `_story_master_system_prompt` / `_video_master_system_prompt` (`direction_analysis.py:215`,
   `:507`), and the derive builder (`storyboard_derive.py:81`). No caller passes a slot yet.
2. **Storyboard starts in Story Adaptation.** In text-to-video, the `storyboard` stage is
   `visibility: 'tool'` (`projectTypes.ts:87`) and is hidden from the stepper. Generation is
   started from `story-adaptation` (`StoryAdaptation/index.tsx:1047` `handleGenerateStoryboard`,
   button at `:1808`). The switch goes there, next to the button. That is the "Storyboard
   stage setting" in practice.
3. **There's a per-project settings doc to reuse.** `projects/{id}/settings/pipeline` is
   merge-written by `savePipelineSettings` (`services/firestore/pipelineSettings.ts:32`) and read
   by the backend through `get_work_genre` (`app/services/firestore.py:2447`, #920).
4. **The storyboard already gets appearance text.** `handleGenerateStoryboard` sends
   `characterAppearances` from the character sheets, plus the series master and override when
   present (`StoryAdaptation/index.tsx:1095-1124`). The prompt renders it as a block
   (`format_character_appearances_block`, `storyboard.py:86`). ID + appearance can use that text
   instead of letting the model invent appearance.
5. **`copyProject` copies `settings/pipeline` but not Story Adaptation** (`projects.ts:350`,
   `:397`). Approval sits on each part doc (`reviewedJobId === jobId`, `storyAdaptation.ts:596`),
   so a straight copy keeps it. Copies would also be counted again by the cross-project reads
   behind `pairs:stats` (`storyAdaptation.ts:576`, `:737`).
6. **The beat video prompt opens with `static_description`** (`assembleSeedancePrompt.ts:23`).
   That field describes people today, so ID only has to keep people out of it.
7. **The binder leaves ID only with no subject.** `resolve_placeholders`
   (`core/reference_binding.py:192`) turns `{C_X}` into `from Image N`, or removes it.

The design in one line: **the format is chosen once, when the storyboard is generated, and
everything downstream inherits it from the storyboard rather than re-reading the setting.**
That way a change to the setting mid-run can't mix formats in one project.

### Decisions (2026-10-28)

| Decision | Effect |
|---|---|
| The switch sits where Storyboard starts | Selector in the Story Adaptation storyboard panel (§5.5). |
| Copy + switch; no paired-copy button, no compare screen | Copy fix (§5.2). Comparison is done by eye in each project. |
| Admin only | Hidden unless `isAdmin` (`MithrilAuthContext.tsx:141`). |
| Temporary | A removal child after the CEO decides (§10). |
| Mithril does not judge | No scoring sheet, blind setup or decision rule. |

---

## 2. Sources and policies applied

There is no skill or written guide for security or UX in this repo. The project skills
(`intent`, `plan`) set process only. These sources were applied:

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | No written policy. Controls in code: `X-Internal-Secret` on frontend→backend, session cookie, `isAdmin` from the session user's role, `getProject(id, user)` in `copyProject`. No `firestore.rules` in the repo. | §8. Allowlisted enum, never put into prompt text. Conflict in C1. |
| UX standards | No written standard. `guides/i18n.md`: typed `t()`, Korean first, `mithril/no-raw-hangul`. Patterns in use: the Story Adaptation panel's status rows and `title` tooltips on disabled buttons (`StoryAdaptation/index.tsx:1797-1815`). | §5.5: new keys in `translations.csv`; the selector, the "made with" label and the mismatch note follow the panel's existing pattern. |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`. Measure first, default OFF, one child at a time. | Followed. Conflicts in C2, C3. |
| Prompt policy | `guides/prompt-management.md:169`: "No runtime prompt selection, no A/B … file an issue if there is something concrete to A/B." | #978 is that issue. Temporary, dated exception (C2). |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | `settings/pipeline.characterRefFormat` ∈ {`id_only`, `id_appearance`}. Missing means Default. Default, unknown values and read errors all render today's prompt. | Backend unit tests |
| FR2 | An admin sees a format selector (Default / ID only / ID + appearance) in the Story Adaptation storyboard panel. A non-admin never sees it. Changing it merge-writes the field. Default deletes the field. | Component tests |
| FR3 | A Storyboard job reads the format once at start and uses it for every part, pass and retry. Each storyboard scene doc it writes is stamped `characterRefFormat`, but only when the format was applied (gate ON and a non-default value). | Handler tests |
| FR4 | Direction Analysis takes the format from the stamp on the storyboard scenes it reads, not from the setting. When those stamps differ, it uses Default and logs a warning (the slot is in the job-wide system prompt; plan.md). Its `directionAnalysis` output is stamped the same way. | Handler tests |
| FR5 | Video submit takes the format from the clip's `directionAnalysis` stamp. The browser sends it on the submit request as `character_ref_format`, validated against the enum (plan.md). In `id_only`, a resolved placeholder becomes `the character from Image N` and an unresolved one becomes `the character`. The video job is stamped. | Binder and handler tests |
| FR6 | With a format applied, the rule 3 slot for `storyboard`, `storyboard_derive` and `da_video` renders that format's text (§5.4). Other stages keep the default. | Render tests |
| FR7 | Without an applied format, every template renders byte-identical to the #977 golden or default-slot renders, and the binder's output is unchanged. | Golden tests; #963 fixtures |
| FR8 | For admins, the panel shows which format the current part's storyboard was made with ("made with"). When that differs from the setting, a note says to regenerate the storyboard to apply it. The video-gen stage shows the same "made with" label per clip. | Component tests |
| FR9 | `copyProject` copies `storyAdaptation/data` and its `parts`, with approval and the S3 prefix rewrite. It stamps `copiedFromProjectId` on the project root and on each copied part, and keeps the source's `characterRefFormat`. | Unit tests |
| FR10 | `pairs:stats`, `listAdaptationSceneCounts` and `listAdaptationDocSummaries` skip copied parts by default. `--include-copies` brings them back. | Unit tests |
| FR11 | LLM job meta records `character_ref_format` and `character_ref_format_applied`. | Handler tests |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No new route, job type, provider or LLM call. |
| NFR2 | The format only selects among fixed constants. Its value never appears in prompt text. |
| NFR3 | Format slot texts are in the `_hash_extra` of the templates that render them: storyboard free-form v10, trailer v6, slot v5, derive, and DA video v6. Each gets a version bump and relock. |
| NFR4 | Projects without the field change in no way. Prod can take the deploy before anyone uses the switch. |
| NFR5 | All new UI copy is typed `t()` keys, Korean first, and passes `npm run i18n:check`, `i18n:generate -- --check` and `npm run lint` (exit code). |
| NFR6 | Warn-only: no format path can fail a job. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Rule 3 slot | `DEFAULT_CHARACTER_SLOT` for `storyboard`, `storyboard_derive`, `da_story`, `da_video`; overridden by `character_slot` | `common_rules.py:143`, `:184-210` |
| Gate read | Once per job in each handler | `storyboard_generation.py:1120`, `:1934`, `:2201`, `:2378`; `direction_analysis_generation.py:279` |
| Job meta | `{"stage", "prompt_version", "common_rules"}` per LLM call | `direction_analysis_generation.py:304`, `:360`; `storyboard_generation.py:1234`, `:1956` |
| Settings doc | Merge-written from the browser; backend reads it, falling back on error | `pipelineSettings.ts:32`; `firestore.py:2447-2466` |
| Storyboard trigger | Story Adaptation panel; needs an approved part; sends `characterAppearances` | `StoryAdaptation/index.tsx:1047-1145`, `:1808` |
| Appearance block | Rendered when `character_appearances` is non-empty | `storyboard.py:86-95`, `:208` |
| Roster | `{C_ID}` after an appearance description, in `beats[].action` only | `direction_analysis.py:705-724`, `:954-991` |
| Beat prompt | `static_description` line, then beats, Camera, Light, Style, Avoid; built in the browser | `assembleSeedancePrompt.ts:23-45` |
| Binder | At video submit, `enabled=settings.seedance_reference_binding_enabled` | `video_generation.py:510-522` |
| Copy | Copies `settings/pipeline`, sheets, storyboard, video clips, frames; not `storyAdaptation` | `projects.ts:350-600` |
| Admin | `isAdmin = user?.role === 'admin'` | `MithrilAuthContext.tsx:141` |

---

## 5. Design

### 5.1 The format value

- `CharacterRefFormat` enum in `app/models/job.py`: `ID_ONLY = "id_only"`,
  `ID_APPEARANCE = "id_appearance"`. Default is the absence of a value.
- `PipelineSettings.characterRefFormat?: 'id_only' | 'id_appearance'` in `types.ts`.
- `JobQueueService.get_character_ref_format(project_id)`, shaped like `get_work_genre`. It returns
  None on a missing doc, an unknown value (with a warning) or a read error.

### 5.2 Copy (frontend)

`copyProject` copies `storyAdaptation/data` and `storyAdaptation/data/parts` the same way as the
other stages, approval included. It stamps `copiedFromProjectId` on the new root and on each copied
part. `characterRefFormat` comes along with `settings/pipeline` as it is: the user changes it on the
copy. The cross-project adaptation reads skip parts with `copiedFromProjectId` (FR10).

This fixes Copy for every user, not just admins (C4).

### 5.3 Who reads the format, and when

| Step | Reads the format from | Stamps |
|---|---|---|
| Storyboard job | `settings/pipeline` (once per job) | each scene doc, job meta |
| Direction Analysis (auto-chained or rerun) | the storyboard scene stamps it reads; Default + warning when they differ | `directionAnalysis.characterRefFormat`, job meta |
| Image gen | nothing; the frame prompt is the storyboard's `imagePrompt*` | — |
| Video submit | the clip's `directionAnalysis` stamp, sent by the browser on the submit request | video job `character_ref_format` |

A format counts as applied only when `common_rules` is ON for that job. With the gate OFF, no stamp
is written, and the meta says `applied: false`.

### 5.4 Format texts

`CHARACTER_REF_FORMAT_SLOTS: dict[CharacterRefFormat, dict[str, str]]` in `common_rules.py`, passed
to `render_common_rules(stage, character_slot=…)`.

| Stage | ID only | ID + appearance |
|---|---|---|
| `storyboard`, `storyboard_derive` | In `imagePrompt*`, name each character by `C_` ID alone, spelled exactly. Don't describe hair, face, build or clothing. The sheet supplies the look. With two or more characters, state each one's left/right position. | In `imagePrompt*`, at a character's first mention in each prompt write `C_ID (appearance)`, taking the appearance from the character appearance block when the character has one, otherwise from the source. Later mentions use `C_ID`. With two or more characters, state each one's left/right position. |
| `da_video` | In `beats[].action`, the subject is `{C_ID}` alone, with no appearance: `{C_HANA_PRESENT} turns toward the door`. `static_description` describes only the setting, with no people. | Today's text: appearance or role in `narrative_action` / `static_description` / `dynamic_description_X`; appearance then `{C_ID}` in `beats[].action`. |

- ID only also swaps the roster block's "describe by appearance" line for a sibling,
  `ROSTER_RULE_TEXT_COMMON_ID_ONLY`, hashed in DA video.
- ID + appearance at video is today's text. The binder needs the braces, and the CEO's
  `C_X (appearance)` without braces would reach Seedance raw. The split between the image and
  video forms was accepted 2026-10-28 (Q1).
- ID + appearance takes its appearance text from the character appearance block, falling back to
  the source only for a character with no saved appearance (Q2).
- The frame legend (`prompts/image.py`) stays identical in all formats, so the only difference
  between projects is the prompt's wording (Q3).

### 5.5 UI (admin only, Story Adaptation storyboard panel)

- **Selector.** A small select next to the generate-storyboard button: Default / ID only /
  ID + appearance. It renders only when `isAdmin`. It is disabled while a storyboard job is
  running. Changing it saves straight away. The change applies to the next storyboard generation.
  It never rewrites an existing storyboard.
- **"Made with" label.** Next to the storyboard status for the selected part, it shows the format
  on that part's scene stamps (Default when none).
- **Mismatch note.** When the setting differs from the part's "made with" value, a one-line note
  appears: the setting applies on the next generation, so regenerate the storyboard. It sits in the
  panel's existing info row style.
- **Video-gen.** Admins see a "made with" chip per clip, from the clip's `directionAnalysis` stamp.
  This helps when they open two copies side by side in two tabs.
- **No "not applied" state from the server.** If the backend gate is OFF, the storyboard comes
  back stamped Default, and the mismatch note shows. That is enough to tell an admin the format
  didn't take.

New keys (Korean authored first, then English) in `public/translations.csv`:
`story_adaptation_char_ref_format`, `_default`, `_id_only`, `_id_appearance`, `_made_with`,
`_mismatch_note`, `video_gen_char_ref_made_with`. Then `npm run i18n:generate`.

### 5.6 Binder

`resolve_placeholders(prompt, ordered, enabled, multi_reference, subject_noun=None)`. With None,
the output is today's. With `"the character"`, a resolved placeholder becomes
`the character from Image N`, and an unresolved or disabled one becomes `the character` instead of
being removed. `_stage_submit` passes the noun only when the clip's stamp is `id_only`.

With two characters and a missing image, ID only can't tell them apart. That is what ID only
means, and it is part of what the CEO is comparing.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| `settings/pipeline` | `characterRefFormat?` | Missing = Default |
| Project root and copied `parts/*` | `copiedFromProjectId?` | Missing = original |
| Storyboard scene docs, `directionAnalysis`, video job | `characterRefFormat?` | Missing = Default |
| LLM job meta | `character_ref_format`, `character_ref_format_applied` | Missing = Default |
| `public/translations.csv` + generated module | 7 keys | — |
| `prompts.lock.json` | 5 bumped entries | — |
| `guides/prompt-management.md:169` | Dated exception for #978 | — |

No migration, no new gate. The field is the switch, and its absence is OFF.

## 7. Deploy order

Child 2 (copy) is frontend and independent. Backend children 3 and 4 deploy before the UI (child 5),
so the selector never writes a value nothing reads. The UI is admin-only, so it can ship to prod as
well. Using it needs #977's gate ON on that server.

## 8. Security

- **No new surface.** No route, job type, provider or secret.
- **Input handling.** The backend checks the value against a two-entry allowlist. Anything else is
  Default. The value picks among constants and is never interpolated into a prompt.
- **Admin only is enforced in the UI, not in data.** The selector hides for non-admins, but
  `settings/pipeline` is written from the browser, and there is no `firestore.rules` in the repo to
  restrict it (C1). A non-admin who wrote the field through the SDK would change prompt wording on a
  project they already have access to, and nothing else. Recorded, not fixed here.
- **Copy** keeps the existing ownership check. The copied approval keeps the original reviewer's ID
  (C4).

## 9. Testing

| Layer | Tests |
|---|---|
| Golden | No format, gate OFF and ON: all 9 #977 templates equal their renders (FR7) |
| Render | Each format × the three stages renders its slot once; other stages unchanged; ID-only roster line only for ID only (FR6) |
| Firestore | Missing, unknown and error cases → None (FR1) |
| Handler | Storyboard: one read per job, stamps only when applied (FR3, FR11). DA: inherits from scene stamps, Default + warning when mixed (FR4). Video: inherits from the DA stamp (FR5) |
| Binder | `subject_noun=None` equals today on the #963 fixtures; ID-only resolved, unresolved, disabled and single-image cases (FR5, FR7) |
| Copy | Stage 35 copied, approval kept, prefixes rewritten, `copiedFromProjectId` set; audits skip copies (FR9, FR10) |
| UI | Selector hidden for non-admin, saves and clears the field, disabled while generating; "made with" label and mismatch note; video-gen chip (FR2, FR8) |
| Guards | Prompt lockfile; `i18n:check`, `i18n:generate -- --check`; `npm run lint` exit code |

## 10. Delivery plan (child issues, one at a time)

1. **Copy Story Adaptation, mark copies, audits skip them** (§5.2). Frontend.
2. **Format value, Storyboard read and stamp, slot texts, version bumps, guide exception** (§5.1, §5.3, §5.4).
3. **DA inherit and stamp; binder subject noun; video inherit and stamp** (§5.3, §5.6).
4. **Admin UI: selector, "made with", mismatch note, video-gen chip, translation keys** (§5.5).
5. **Sandbox check.** One project copied twice, one copy per format, regenerated through video.
   Prompts and stamps confirmed by reading the docs. No judgement of the output.
6. **Removal**, after the CEO picks a format (separate issue). The winner becomes the default slot,
   and the switch, stamps, binder noun and guide exception are removed. The copy fix stays.

---

## 11. Concerns and policy conflicts

**C1. Admin only can't be enforced in data.** There is no security policy and no
`firestore.rules` in the repo, and the settings doc is written from the browser. A proper fix is a
backend write behind an admin check, which is a new route and more than this feature needs. The
damage is limited to wording on a project the user already has access to.

**C2. Per-project prompt selection against `guides/prompt-management.md:169`.** The guide says to
file an issue for a concrete A/B, and #978 is that issue. Mitigation: every format text is hashed
under a bumped version, the meta and the written docs record the format, and the exception is dated
and removed by child 6. The guide's owner (Rafi) approved the exception on 2026-10-28.

**C3. No eval for the new wording.** The guide asks for one; none covers these templates. This
waiver is the same one as #977 C8. The CEO and PD comparing by eye is the only check, and it is not
a measurement. Record it on #978.

**C4. Copy changes for everyone.** Bringing Stage 35 along fixes a real gap for every user. It also
carries approval and the reviewer's ID onto a copy nobody reviewed. The spec keeps approval, because
the content is identical, and without it every copy would need re-approval before its storyboard can
run. Confirmed 2026-10-28 (Q4).

**C5. A regenerated storyboard can drift from the copied sheets.** PropDesigner and BgSheet ran on
the source's storyboard. A rerun in a copy may rename a `backgroundId` or use an ID with no sheet.
The tool doesn't detect this. The person comparing will see it as a missing sheet in a frame, in
either format.

**C6. ID only isn't purely "ID only".** `narrative_action` and `dynamic_description_X` keep
appearance in both formats. They reach the video model only on the legacy non-beat path and the
frame prompt. Scrubbing them would reopen fields #965 fixed on purpose.

**C7. Mithril makes no judgement, so nothing stops a decision from one noisy run.** Storyboard is
an LLM call, and one generation per format mixes the format's effect with chance. That's a process
point for the CEO and PD, and it's out of scope by request.

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | ~~ID + appearance wording: `C_X (appearance)` at the image stage, and today's appearance + `{C_X}` at video (§5.4). Accept the split?~~ Yes, 2026-10-28. | CEO / PD |
| Q2 | ~~Appearance text from the character appearance block, with the source as fallback (proposed), or always the model's own wording?~~ The appearance block, with the source as fallback, 2026-10-28. | PD |
| Q3 | ~~Keep the frame legend the same for all formats?~~ Yes, identical, 2026-10-28. | PD |
| Q4 | ~~Should copies keep Stage 35 approval, including the reviewer's ID (C4)?~~ Yes, 2026-10-28. `copiedFromProjectId` shows where it came from, and regenerating Stage 35 in the copy resets it as usual. | Product owner |
| Q5 | ~~Who signs off the temporary exception to the prompt guide (C2)?~~ Rafi owns the guide and approved it 2026-10-28. The note goes into the guide with child 2, when the code exists. | Rafi |

All answered 2026-10-28. Next step: `plan.md`, then child 1.
