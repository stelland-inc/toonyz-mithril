# Spec: One set of common rules for Story Adaptation, Storyboard and Direction Analysis

- **Issue:** #977
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-27

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
Child 1 (baseline + golden renders) gates the rest.

---

## 1. Summary

The CEO's 10/27 "Common Required Rules" asks for one rules block in front of the text-to-video
prompts, with the stage copies removed. The intent narrowed it to rules 1–7 on Story Adaptation,
Storyboard and Direction Analysis (rule 8 went to #973, the character-reference A/B to #978).

Reading the code for this spec found six things that shape the design:

1. **Nine templates, not four.** Stage 4 is the main `story_adaptation` prompt plus five
   sub-prompts; Stage 5 is `storyboard_free_form`, `storyboard_trailer`, `storyboard_slot` and
   (gated) `storyboard_derive`; Direction Analysis is `direction_analysis_story` and
   `direction_analysis_video`. §5.4 decides which get which rules.
2. **A name leaks into an ID field today.** The Stage 4 reasoning prompt asks for
   `primary_focus` "가능하면 캐릭터 이름" (a character name if possible,
   `story_adaptation.py:1105`), and `_seed_focus_character` copies it into every clip's empty
   `focusCharacter` (`core/story_reasoning.py:260-267`). `focusCharacter` must hold an ID (#954;
   the DA roster reads it). Rule 3's base fixes this, so the reasoning prompt is in scope for
   rule 3 only.
3. **The action-script prompt asks for names.** "캐릭터의 이름(NAME)을 문장의 주어로 사용하세요"
   (use the character's NAME as the subject, `story_adaptation.py:1176`, repeated for
   `clip_narrative` at `:1188`). `clip_narrative` is the main input to DA's `narrative_action`. Rule 3 says
   ID. DA then has to turn the ID into appearance text, or a bare ID reaches Seedance through the
   legacy `Action:` line (C4).
4. **Storyboard already has rule 7, in other words.** `EXPRESSION_ENFORCEMENT_RULE`
   (`expression_dictionary.py:109`) bans bare emotion words in `attentionExpression`,
   `imagePromptC` and `videoPrompt`, and leads into the emotion dictionary table. Rule 7 replaces
   the sentence; the table stays.
5. **DA's "no character names" is today's model-facing format, not just a duplicate.** The
   roster block (#965) puts `{C_ID}` only in `beats` and keeps `narrative_action`,
   `static_description` and `dynamic_description_X` appearance-only (`direction_analysis.py:661-674`).
   Deleting "캐릭터 이름 사용 금지" outright, as the CEO's table says, would let names or bare IDs
   into those fields. The rule moves into rule 3's model-facing slot instead (§5.5).
6. **Two linters read the word lists.** `core/direction_analysis_qa.py` and
   `core/series_video_guide.py` import `AGE_BLIND_*`, `ANTISLOP_*` and
   `ANTISLOP_STILLNESS_TERMS_*` from `prompts/direction_analysis.py`. The stillness words sit
   inside `ANTISLOP_EN/KO`. The lists move to the common module; DA keeps re-exporting the same
   names with the same contents and order, so neither linter changes (§5.2).

This spec:

1. takes a read-only baseline and captures golden renders of all nine templates (§5.1)
2. adds `app/prompts/common_rules.py`: the rules, the word lists and a per-stage renderer (§5.2)
3. puts it behind `COMMON_PROMPT_RULES_ENABLED`, default OFF; OFF renders byte-identical to
   today (§5.3)
4. wires each template: block in front, its own copies removed, only when ON (§5.4)
5. defines rule 3 as a base plus a model-facing slot filled with today's formats (§5.5)
6. turns it on in sandbox, measures with the same audit, then prod (§5.7)

### Decisions carried from the intent (2026-10-27)

| Decision | Effect on this spec |
|---|---|
| Rule → stage map: 1, 3, 4 → 4/5/6a/6b; 2 → 4/5; 5, 6, 7 → 5/6a/6b. Stages 1–3, 7, 8, 9, 10 get nothing. | §5.2 renderer map. |
| Rules 5/6 do not apply to text copied verbatim from the source or its translation. | Exemption line in the block wherever rules 5/6 render. |
| Rule 8 dropped → #973. | Not in the module. |
| Delete Stage 4's "자막 한 줄로 압축" line. | §5.4 Stage 4 deletions. |
| Delete 6a/6b "표현 규칙" sections whole. | §5.4; their "no names" line moves into the rule 3 slot (finding 5). |
| Rule 3 = base + slot with today's formats; #978 swaps the slot. | §5.5. The slot is one function argument so #978 can add arms. |
| Gate default OFF (originator suggestion). | §5.3. |

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | No written policy. Controls in code: `X-Internal-Secret`, session cookie. | §8. Backend prompt text only; no new route, field or write path. |
| UX standards | No written standard; `guides/i18n.md`. | No UI in this change. |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`. Measure first, new gates default OFF, QA warn-only, one child at a time. | Followed. Conflicts in C2, C8. |
| Domain rules | CEO's 10/27 block (`basic-prompt-setting.txt`, not in repo); the reference doc it was written against, `docs/prompt-samples-text-to-video-unnie.md` (stand-in outputs, see C12). | Rule text source. |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | With the gate ON, each in-scope template renders the common rules exactly once, at the front, with only the rules mapped to its stage (§5.4 table). | Render tests per template |
| FR2 | With the gate ON, no in-scope template renders a stage copy of a common rule: none of the phrases in §5.4's deletion table appears. | Render tests (phrase grep) |
| FR3 | With the gate ON, Stage 4 contains no instruction to compress anything into a subtitle line. | Render test |
| FR4 | Wherever rules 5/6 render alongside source-copied fields, the exemption for verbatim source text and its translation renders with them. | Render test |
| FR5 | Rule 3 renders as a fixed base plus a stage slot (§5.5). With the slot left at its default, the model-facing formats are today's: bare `C_X` in storyboard image prompts; appearance-only in DA `narrative_action` / `static_description` / `dynamic_description_X`; appearance + `{C_X}` in DA `beats` when a roster exists. | Render tests; audit M3 |
| FR6 | The reasoning prompt asks for `primary_focus` as a character ID, so `focusCharacter` seeding writes IDs. | Render test; audit M5 |
| FR7 | The age, filler and stillness word lists are defined once. `direction_analysis_qa` and `series_video_guide` read lists with the same contents and order as today. | Equality test on the re-exported lists |
| FR8 | With the gate OFF, every in-scope template renders byte-identical to its golden render from child 1. | Golden tests |
| FR9 | Each job that renders an in-scope template records whether the common rules were on. | Handler unit tests |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | One gate, `COMMON_PROMPT_RULES_ENABLED`, default OFF, deploy-wide. |
| NFR2 | No new LLM call, no schema change, no Firestore field beyond the job meta flag (FR9). |
| NFR3 | Every in-scope template gets a version bump and relock; the module's text is in each one's `_hash_extra`. |
| NFR4 | Prompt growth stays small: the block is under ~2,500 Korean characters at its largest (Storyboard). Net growth per template is the block minus what it replaces. |
| NFR5 | Text-to-video types only: `text-to-video(-nsfw)`, `webnovel-trailer(-nsfw)`. Image-to-video storyboard prompts (`i2v_*`, `storyboard_editor`) are not touched. |
| NFR6 | QA stays warn-only. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Hashing | `content_hash` = render function source + `_hash_extra`. A constant the builder interpolates is only covered if listed there. | `prompts/base.py` |
| Gating precedent | `CHARACTER_CANON_ENABLED` adds a block at render time and leaves the prompt byte-identical when off; `STORY_ADAPTATION_SHOT_PLAN_ENABLED` uses a sibling template. | `config.py:557`, `:257` |
| Stage 4 rule copies | "원작에 없는 사건은 절대 창작하지 말 것" `:769`, `:913`; "등장하지 않는 캐릭터를 임의로 생성하지 마세요" `:838`, `:975`; 언어 규칙 `:839`, `:976`; subtitle line `:775`, `:921`; dialogue prefix/ID bullets in `_DIALOGUE_INSTRUCTION` `:657-662` and back-reference in `_ORIGINAL_DIALOGUE_RULE` `:665` | `story_adaptation.py` |
| Stage 4 sub-prompts | action script: names as subject `:1176`, `:1188`, no inventing, same language; reasoning: `primary_focus` as a name `:1105`; emotion progression, Pass B direction, shot plan, global context: analysis/labels only | `story_adaptation.py:1084-1300` |
| Stage 5 rule copies | `_DIALOGUE_PREFIX_RULE`, `_DIALOGUE_ID_RULES` `:26-36`; "[CRITICAL: 절대 창작 금지]" `:264`; vague-reference rules `:253` (free-form), `:499` (trailer), `:672` (slot); only free-form has a "no invention" line; `EXPRESSION_ENFORCEMENT_RULE` via `_hash_extra` | `storyboard.py`, `expression_dictionary.py:109` |
| Stage 5 templates | `free_form` = default single/batched path (V1 and V2 clip-level); `trailer` = trailer mode with a selected trailer script; `slot` = template-driven mode; `derive` = two-stage, gated OFF | `storyboard_generation.py:1462-1575` |
| DA rule copies | story pass: 표현 규칙 `:163-165`, Age-Blind `:167-171`, Antislop `:207-211`; video pass: 표현 규칙 `:454-456`, Age-Blind `:458-462`, Antislop `:464-468`; back-references `:396-397`, `:640`, `:667-668` | `direction_analysis.py` |
| DA rendering | Handlers call the builders directly; the `PromptTemplate`s exist for version and hash. Story and video system prompts are module-level f-strings. | `direction_analysis.py:966-995` |
| Lists | `ANTISLOP_EN/KO` contain the stillness terms; `ANTISLOP_STILLNESS_TERMS_*` mark them for the hold exception. | `direction_analysis.py:42-69` |
| Video binder | Resolves only `{C_…}` / `{I_…}`; bare IDs pass through raw. | `core/reference_binding.py:18` |

---

## 5. Design

### 5.1 Child 1: baseline and golden renders (read-only, free)

**Golden renders.** A test fixture renders each of the nine in-scope templates with fixed inputs
(both Stage 4 modes; Storyboard V1, V2, trailer, slot, derive; DA story and video with and
without a roster) and stores the output under `tests/golden/common_rules/`. Child 1 commits them
from today's code. From child 2 on, the gate-OFF render must equal them byte for byte (FR8).

**Audit.** `scripts/audit_common_rules.py`, same shape as `audit_direction_shots.py`: reads
sandbox projects, writes nothing, prints counts and project IDs.

| ID | Measures | Over |
|---|---|---|
| M1 | Age and filler words (same lists and matching as the DA linter) | Storyboard `imagePrompt`, `imagePromptA-D`, `imagePromptEnd`, `backgroundPrompt` |
| M2 | DA linter age/antislop violation rate | DA job `qa_report` |
| M3 | Bare `C_` IDs and glossary names in model-facing DA fields | `narrative_action`, `static_description`, `dynamic_description_X`, `videoPrompt*` before binding |
| M4 | Dialogue: lines copied verbatim from the `원문 대사` source lines; IDs or speaker prefixes in `dialogue` / `narration` / `*En` | Stage 4 parts, Storyboard clips |
| M5 | `focusCharacter` values that are not a `C_` ID | Stage 4 parts |
| M6 | Vague references ("two people", "a man", "그 남자", …) | Storyboard image prompts |

Korean matching is substring, like the linter, so "아이" also counts "아이고". The audit prints
the matched term so false positives can be read off (C7).

### 5.2 Child 2: the common rules module (no behavior change)

`app/prompts/common_rules.py`:

- **Word lists** moved here: `AGE_WORDS_EN/KO`, `FILLER_WORDS_EN/KO` (today's `ANTISLOP_*` minus
  the stillness terms), `STILLNESS_WORDS_EN/KO`, with the existing exception notes.
  `prompts/direction_analysis.py` keeps `AGE_BLIND_EN/KO`, `ANTISLOP_EN/KO` and
  `ANTISLOP_STILLNESS_TERMS_*` as names built from these, same contents, same order. Neither
  linter changes.
- **Rule texts**, one constant per rule, in Korean like the templates, with the EN/KO word lists
  inline. Content from the CEO's block, with:
  - rule 1 read as "don't contradict the source or invent events, characters, settings,
    relationships, or a look the source contradicts" (C9);
  - rule 2 carrying today's detail: forms of address with their particles, everyday words for
    place IDs, the `C_SUWAN_PRESENT:` prefix example, and `dialogueEn` / `narrationEn` included;
  - the verbatim-source exemption attached to rules 5/6.
- **Renderer** `render_common_rules(stage, character_slot=None) -> str`, with
  `stage ∈ {"story_adaptation", "storyboard", "da_story", "da_video", "reasoning",
  "action_script", "storyboard_derive"}`. It returns a block headed
  "[공통 필수 규칙 — 이 단계의 모든 출력에 적용]" plus "이 단계의 개별 지시와 충돌하면 이 규칙을
  따르세요" (common rules win), then the stage's rules in fixed order, numbered as in the CEO's
  block so the numbers mean the same thing everywhere.
- `COMMON_RULES_HASH_EXTRA`: the module's constants and the renderer source, for each template's
  `_hash_extra`.

Child 2 only adds the module and moves the lists. No template calls it yet, so no version bump.

### 5.3 The gate

`common_prompt_rules_enabled: bool = False` in `config.py`. Each in-scope builder takes
`common_rules: bool = False`; the handler passes `settings.common_prompt_rules_enabled`.

- **OFF:** the builder renders exactly today's text (golden-tested).
- **ON:** the block goes in front; the stage's own copies (§5.4) are left out.

Removed lines become `"" if common_rules else <old text>` at each site. For the DA system prompts,
which are single f-strings, the removable sections are split into named constants so the ON and
OFF strings are assembled from the same parts. Both paths are in the hashed source.

Each handler adds `"common_rules": <bool>` to the meta it already writes with `prompt_version`
(FR9), so a job's prompt text can be traced even though ON and OFF share a version (C2).

### 5.4 Template wiring (children 3–5)

| Template | Version | Rules | Removed when ON |
|---|---|---|---|
| `story_adaptation` (animation + trailer modes) | v20 → v21 | 1, 2, 3, 4 | "원작에 없는 사건은 절대 창작하지 말 것" (`:769`, `:913`); "등장하지 않는 캐릭터를 임의로 생성하지 마세요" (`:838`, `:975`); 언어 규칙 paragraph (`:839`, `:976`); subtitle line (`:775`, `:921`); prefix and ID bullets in `_DIALOGUE_INSTRUCTION` (one-speaker-per-clip bullet stays); "위 dialogue 규칙(…)" in `_ORIGINAL_DIALOGUE_RULE` reworded to "공통 규칙 2". `_CHARACTER_ID_INSTRUCTION` stays: it says which fields hold IDs, which rule 3 doesn't. |
| `story_adaptation_action_script` | v2 → v3 | 1, 3, 4 | "캐릭터의 이름(NAME)을 문장의 주어로" (twice); "클립에 없는 사건을 새로 지어내지 마세요" (twice); the two same-language lines |
| `story_adaptation_reasoning` | v1 → v2 | 3 | `primary_focus` "(가능하면 캐릭터 이름)" → "(인물이면 C_ ID)" |
| `storyboard_free_form` | v9 → v10 | 1, 2, 3, 4, 5, 6, 7 | `_DIALOGUE_PREFIX_RULE`, `_DIALOGUE_ID_RULES`; "[CRITICAL: 절대 창작 금지]" paragraph except its headline (CEO: the headline may stay); vague-reference item `:253`; `EXPRESSION_ENFORCEMENT_RULE` sentence (dictionary table stays, with a one-line lead-in) |
| `storyboard_trailer` | v5 → v6 | same as free-form | dialogue prefix/ID rules; vague-reference item `:499`; `EXPRESSION_ENFORCEMENT_RULE` sentence |
| `storyboard_slot` | v4 → v5 | same as free-form | dialogue prefix/ID rules; vague-reference item `:672`; `EXPRESSION_ENFORCEMENT_RULE` sentence |
| `storyboard_derive` | v2 → v3 | 1, 3, 5, 6, 7 | "등장하지 않는 사건이나 캐릭터를 새로 지어내지 마십시오" |
| `direction_analysis_story` | v3 → v4 | 1, 3, 4, 5, 6, 7 | 표현 규칙 section; Age-Blind section; Antislop section |
| `direction_analysis_video` | v5 → v6 | 1, 3, 4, 5, 6, 7 | 표현 규칙 section; Age-Blind section; Antislop section, replaced by a one-line stillness ban with the intentional-hold exception; "Age-Blind Labeling / Antislop Banlist / … 캐릭터 이름 사용 금지" in narrative_action (`:396-397`) and beats (`:640`) → "공통 규칙과 HARD RULES"; roster block `:667-668` → "공통 규칙 3" |

Not in scope, kept as they are: emotion progression, Pass B direction and shot plan, global
context (analysis and label outputs); stage-specific "don't invent" lines that say what to do when
an input is missing (DA `:130`, `:140`, `:327`, `:399`); the HARD RULES list; 1b, 8b, Stage 10
`Avoid:`. `STORYBOARD_PROMPT_ENGINE_VERSION` v8 → v9 with child 4.

### 5.5 Rule 3: base and slot

**Base** (every stage with rule 3):
- ID-only fields (`charactersFeatured`, `speaker`, `focusCharacter`, `characterEmotions.character`,
  `primary_focus`) hold the `C_` ID exactly as spelled.
- Never a vague reference ("two people", "a man", "그 남자", "the woman" alone).
- Pick the time-period variant (`_PAST` / `_PRESENT` …) that fits the scene.
- Inside dialogue, the source's forms of address (rule 2).
- Narrative fields of Stage 4 and the action script refer to characters by ID.

**Slot** (default = today's format), per stage:

| Stage | Default slot text |
|---|---|
| `storyboard`, `storyboard_derive` | In `imagePrompt*`, name characters by their `C_` ID exactly as spelled; with two or more characters, state each one's left/right position. |
| `da_story` | Describe characters by appearance or role, never by name or ID. |
| `da_video` | Describe characters by appearance or role, never by name or bare ID, in `narrative_action`, `static_description` and `dynamic_description_X`. In `beats[].action`, follow the roster rule: appearance, then `{C_ID}`. |
| others | none |

`render_common_rules(stage, character_slot=None)` uses the default when `character_slot` is
None. #978 passes its arm's text here.

### 5.6 Deploy and turn on (children 6–7)

1. Children 2–5 deploy with the gate OFF. Golden tests prove nothing changed.
2. Sandbox ON. Run 5 new `text-to-video` projects through to video. Trailer and NSFW types share
   the templates but are not measured in this round (Q4).
3. Rerun the audit; compare with child 1.
4. Prod ON if M1/M6 don't rise, M2 doesn't rise, M3 and M5 don't rise, M4 doesn't fall.
5. Two weeks after prod, a cleanup child removes the OFF paths and the golden files (version
   bump, since the hashed source changes).

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| Job meta for the 9 templates | `common_rules: bool` next to `prompt_version` | Missing = OFF |
| `mithril-backend/prompts.lock.json` | 9 bumped entries (§5.4) | — |
| `config.py` | `common_prompt_rules_enabled = False` | — |

No schema change, no migration.

## 7. Deploy order

Backend only. Child 2 (module, no behavior change) → 3 (Stage 4) → 4 (Storyboard) → 5 (DA), all
gate OFF → 6 sandbox ON + audit → 7 prod ON → cleanup.

## 8. Security

- No new route, job type, provider, secret or write path.
- Prompt injection: unchanged. The block adds instructions, not new inputs.
- The audit reads client novels on sandbox: counts, IDs and matched terms only, nothing written,
  output kept out of the repo.

## 9. Testing

| Layer | Tests |
|---|---|
| Golden | Gate OFF: each of the 9 templates equals its child-1 render (FR8) |
| Render | Gate ON: block once, at the front, stage's rules only (FR1); no removed phrase (FR2, FR3); exemption present with rules 5/6 (FR4); default slot texts (FR5); reasoning asks for an ID (FR6) |
| Lists | `ANTISLOP_EN/KO`, `AGE_BLIND_EN/KO`, `ANTISLOP_STILLNESS_TERMS_*` equal today's values in order (FR7); existing `direction_analysis_qa` and `series_video_guide` tests unchanged and green |
| Handler | Meta carries `common_rules` for each template path (FR9) |
| Prompt guards | Backend lockfile and version guard |
| Measurement | Audit M1–M6 before (child 1) and after (child 6) |

## 10. Delivery plan (child issues, one at a time)

1. **Baseline audit + golden renders** (§5.1).
2. **Common rules module + list move** (§5.2). No behavior change.
3. **Stage 4 wiring**: `story_adaptation`, action script, reasoning (§5.4), gate OFF.
4. **Storyboard wiring**: free-form, trailer, slot, derive, gate OFF.
5. **DA wiring**: story, video, gate OFF.
6. **Sandbox ON + audit** (§5.6).
7. **Prod ON**, then cleanup two weeks later.

---

## 11. Concerns and policy conflicts

**C1. No written security or UX policy.** Nothing in this change reaches the UI or adds a write
path.

**C2. Render-time gate against "no runtime prompt selection"** (`guides/prompt-management.md`).
The guide binds text to the deployed commit; a flag means one version string covers two texts.
Precedent: `CHARACTER_CANON_ENABLED`. Mitigation: both paths are hashed, golden tests pin OFF, and
job meta records the flag (FR9). Sibling templates (the shot-plan precedent) would double nine
templates and were rejected for size.

**C3. A name lands in `focusCharacter` today** (finding 2). Rule 3 fixes it for new jobs under the
gate. Old part docs keep their values; `focusCharacter` consumers already have to cope with names
(#954). Audit M5 sizes it.

**C4. IDs flowing into DA.** With rule 3, `clip_narrative` carries IDs where it now carries
names. The DA slot tells the model to rewrite them as appearance outside `beats`, but a model slip
puts a bare ID into the legacy `Action:` line, raw to Seedance. M3 counts it. If it rises, the
fallback is a deterministic strip of bare `C_` tokens from those fields before submit, which is a
separate change.

**C5. Stage 4 keeps filler-prone fields.** Pass B's `directionStyleMood` steers away from
"Beautiful / Breathtaking" on its own (`:1250`, `:1330`) and isn't covered by rule 6, since rules 5/6
aren't mapped to Stage 4. Left as is.

**C6. Storyboard gets three new rules** (5, 6, 7 as rules; 7 replaces a narrower sentence). That
is new behavior, not consolidation, and Storyboard has no linter. M1 and M6 are the only check.

**C7. Korean substring matching.** "아이" matches "아이고", "아이스". It affects the audit and the
existing linter, not the prompt. The audit prints matched terms.

**C8. Eval rule.** The prompt guide wants an eval for wording changes; none covers these
templates. The before/after audit stands in. This is another knowing waiver (after
`id_converter_chunk` v2, #968, #969), recorded on #977 2026-10-27 (Q2).

**C9. Rule 1 "looks".** The CEO's text bans "looks the source does not clearly state".
Storyboard image prompts and character appearance text routinely add outfit and composition
detail the source leaves out. The spec words it as "don't contradict the source". Confirmed by the
CEO 2026-10-27 (Q1).

**C10. A Stage 5 write path outside the backend.** `src/app/api/storyboard/revise-scene` rewrites
a storyboard scene with its own frontend prompt (`src/lib/ai/prompts/storyboard.ts`). It gets no
common rules. Left as is for now (Q3).

**C11. "At the very front."** The CEO asks for the block before everything. Several templates
open with a role line ("당신은 … 전문가입니다"). The spec puts the block first, as asked; moving it
after the role line is a one-line change if outputs suffer.

**C12. The CEO's source doc shows stand-in outputs.** Its Stage 10 sample with bare IDs
contradicts the real DA prompt. The rules are taken from the CEO's block, and the formats from
the code, not from that doc's samples.

---

## 12. Open questions

All answered 2026-10-27.

| # | Question | Who |
|---|---|---|
| Q1 | ~~Rule 1: is "don't contradict the source" the intended meaning of "don't invent looks" (C9)?~~ Yes. | CEO |
| Q2 | ~~Record the eval waiver on #977 (C8)?~~ Yes; no eval. | Rafi |
| Q3 | ~~Is the frontend `storyboard/revise-scene` route in real use (C10)?~~ Leave as is for now. | Rafi |
| Q4 | ~~Is 5 new sandbox projects realistic for §5.6, with one trailer and one NSFW type?~~ Measure `text-to-video` only. | Rafi |

Next step: `plan.md` from this spec, then child 1.
