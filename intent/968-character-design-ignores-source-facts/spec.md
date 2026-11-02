# Spec: Character design follows source facts (gender, lasting look, present-day IDs)

- **Issue:** #968
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** amended 2026-10-21 (stage 3 is the reporter's screen; see the amendment in §1 and §5.7)
- **Date:** 2026-10-20

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan). Phase 0 (baseline)
gates the rest.

---

## 1. Summary

A user reported three defects in character design output: gender ignores the source pronouns
(그녀/그), one-scene states (wound, sweat) end up in the character's permanent look, and present-day
characters get `_YOUNG` IDs.

Reading the code confirmed all three causes from the intent and found four more that change the
design:

1. **The glossary never records gender.** IdConverter is the only stage that reads the source
   novel, and its schema has no gender field. PropDesigner's detect route only sees storyboard clips
   (`story`, `imagePrompt`), so source pronouns may never reach it.
2. **In the normal pipeline, the detected `gender` never reaches the sheet prompt.** When a
   glossary description exists (it always does after IdConverter), both Easy and Advanced mode
   build the sheet prompt from `csvDescription` + `description` only (`PropDesigner/types.ts:375-378`,
   `:408-415`). `gender` only shows up as a chip on the card. The gender on the sheet comes from
   whatever the model reads into those two strings.
3. **The protagonist-opposite block almost never fires as written.** It looks for a
   `characterDescriptions` entry that starts with "protagonist" (`detect/route.ts:402-406`).
   `characterDescriptions` holds the glossary's variant descriptions (`PropDesigner/index.tsx:432-441`),
   and the glossary prompt requires those to be in Korean, so the match fails. The Easy-mode rule
   "미정의 시 주인공과 반대 성별" stays in the prompt anyway, without a protagonist to be the opposite of,
   so the model guesses.
4. **Re-running detect doesn't fix a character.** Existing values win on merge:
   `gender: existing?.gender || char.gender` (`index.tsx:1511`) and an existing identity-sheet prompt is
   kept (`:1449-1450`). There is also no UI to edit gender.

Also: the glossary prompt's own examples put emotional states into variant descriptions
("후회로 가득 찬 모습", "결의에 찬 모습", `id_converter.py:115-116`), and those descriptions flow straight
into the sheet prompt as `csvDescription`. The `_YOUNG` rule contradicts the prompt's own example:
line 102 maps `_PRESENT` to ages 30-55, while line 116 assigns `C_ELISA_PRESENT` to a 20-year-old.

This spec:

1. takes a baseline with a read-only audit of existing projects; no model calls (§5.1)
2. has the glossary record per-variant gender with a source quote, keep variant descriptions to
   the lasting look, and make the present-day variant `_PRESENT` at any age, behind a gate (§5.2)
3. moves the detect route onto the prompt-management system with no text change (§5.3)
4. makes the glossary gender the only source of a character's gender in detect (unset when the
   source has no cue), puts it into the sheet prompt, and adds the lasting-look rule to detect,
   behind a gate (§5.4)
5. marks a source-backed gender on the character card with its quote; an unset gender stays
   empty (§5.5)
6. turns the gates on in sandbox, measures new projects with the same audit, then prod (§5.6)

### Decisions recorded (2026-10-20, answers to the draft's open questions)

| # | Decision | Effect on this spec |
|---|---|---|
| Q1 | The report named no project. | C8 stands; the audit is the only measure of the failure classes. |
| Q2 | No issue yet; file one from this spec. | Filed as #968. |
| Q3 | A present-day character never uses `_YOUNG`. | FR7 confirmed as written. |
| Q4 | No gender cue in the source → **leave gender unset**. No protagonist-opposite guess for gender. | FR3, §5.4, §5.5 changed. Other protagonist-opposite defaults (hair, eyes, outfit, expression, personality) stay, per the intent. |
| Q5 | Existing projects are ignored. Changes apply to new projects only. | NFR4 kept; C4 resolved; the re-detect merge change (old FR9) dropped. |
| Q6 | No gender edit control. | C5 closed as a non-goal. |
| Q8 | An unset gender shows as an empty value on the card: no label, no hint. The PD reads empty as "not detected". | §5.5 keeps only the "from source" qualifier and the quote line; 2 copy keys instead of 4. |
| Q7 | Budget not calculated yet; decide later. | The free audit is the default path and blocks nothing. The paid fixture run (§5.1 B) stays in the plan, **pending budget approval**, with a cost estimate to decide on. See C7. |

### Amendment 2026-10-21: the reporter's screen is stage 3, and its input has no pronouns

The draft assumed the reporter used PropDesigner (stage 5). The intent had left that open (the
stage was unknown). The PD confirmed on 2026-10-21 that she means **stage 3, "캐릭터 디자인 /
Character Design"** (`CharacterSheetGenerator`). In the stepper, stage 5 (`PropDesigner`) is labelled
"아이템 / Item", so "character design" reads as stage 3. Findings that changed the design:

1. **Stage 3 is a different pipeline.** Its Analyze button sends the Stage 1 chapter to
   `/api/generate_character_sheet/analyze` (`characterAnalyzeV1`). Gender is free text ("male, female,
   non-binary") with no pronoun rule and no `unknown`; nothing keeps scene states out of `traits`,
   `appearance` and `clothing`. PropDesigner detect, the override and the card chip (children 3-5)
   do not touch it.
2. **The chapter stage 3 reads is IdConverter output.** Measured on sandbox project
   `rRRgcJen0FO7ATXtAcqt` against its source file: the source has 49 `그녀` and 66 `그는/가/의/를`
   forms; the chapter has 2 and 6. IdConverter replaces nearly every pronoun with an ID tag, so the
   model (and any text-side check) has almost no cues left, which is also why the original defect
   exists. The characters it returns are named with glossary IDs (`C_YOONJAE_PRESENT`).
   **The glossary, which reads the raw source, is the only reliable source of gender after
   IdConverter.** This is why the glossary half matters most.
3. **The `_YOUNG` defect does not occur at stage 3** (no IDs are assigned there). It stays a glossary
   defect, fixed in §5.2.
4. **The guided "Style & Design" step (`useGuidedDesign`) calls the same `/analyze` route**, so it
   gets the stage 3 fix when the gate is on. Guided projects never run PropDesigner character detect
   (guided prop detect sends objects only).

Result: new FR9 and FR10, new §5.7, delivery step 7 (§10), concerns C11-C13 and results in §13.

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | **No written security policy** in the repo or in any available skill. Controls exist in code: `X-Internal-Secret` proxy auth, Mithril session cookie, SSRF allowlist (`app/services/s3.py`). The `security-review` skill reviews a branch's pending changes; it can't review a spec. | §8 applies the controls that touch this change. `/security-review` is scheduled on the Phase 3 and Phase 4 PRs. See C1 and C6. |
| UX standards | **No written UX standard.** Enforced UX rules: `guides/i18n.md` (typed `t()`, both `ko`/`en`, `mithril/no-raw-hangul`). Available skill: `frontend-design`. | i18n rules are mandatory. From `frontend-design`: the copy rules (plain words, name things the way users do, tell people how to fix a problem) and the accessibility floor. Its "distinctive aesthetic" direction is set aside (C2). |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`, `.claude/skills/plan`. Team practice: measure first, new gates default OFF, deterministic gates, judges warn-only, one child issue at a time. | Followed throughout. Conflicts are in C3, C4 and C5. |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | The glossary records `gender` (`female` / `male` / `unknown`) on every CHARACTER variant, plus `genderEvidence`: a quote of at most 40 characters copied from the source, empty when `unknown`. | Backend unit test on the schema; audit evidence check (§5.1) |
| FR2 | Gender comes from the source in this order: 그녀 for the character → `female`; gendered titles and nouns (아가씨, 공주, 황후, 영애 / 왕자, 공자, 도련님) → the matching gender; kinship terms aimed at the character (오빠/형 → male, 언니/누나 → female); 그 used as a personal pronoun for the character → `male`. 그녀 outranks 그. Conflicting evidence with no clear majority → `unknown`. | Audit evidence check; manual read of the sandbox projects (§5.6) |
| FR3 | When a variant's glossary gender is `female` or `male`, the detected character gets that gender, whatever the model returns, and `genderSource = "source"`. When it is `unknown`, or the variant is missing from the glossary, gender is **left unset** (`""`) and `genderSource = "unset"`. The model's own gender answer is never used. | Route unit test on the override |
| FR4 | When `genderSource = "source"`, the gender word reaches the sheet prompt in both Easy and Advanced mode, including when `csvDescription` is present. | Unit test on `withSourceGender` and on both prompt builders |
| FR5 | A glossary variant `description` describes only the lasting look: no emotions, poses, scene states (땀, 술에 취함, 피로) or temporary injuries (피, 멍, 상처). A trait the text marks as lasting (흉터, 의수, 실명) stays. | Audit lint (§5.1) |
| FR6 | Detect's `description`, `characterSheetPrompt` and `variantVisuals` follow the same rule. | Audit lint |
| FR7 | The present-timeline variant of a character is `C_<NAME>_PRESENT` (or a `_PRESENT_<MODE>` split, as today) at any age, and never `_YOUNG`. Age suffixes `_CHILD … _ELDER` go only on variants whose life stage differs from the present-day one. `ageCategory` still records the real bracket (a 25-year-old present variant is `young_adult`). | Audit; warn-only lint (§5.2) |
| FR8 | The PropDesigner character card marks a source-backed gender "from source" and shows the quote. An unset gender shows as an empty value with no label. | `PropListView` component test |
| FR9 | Stage 3 "Character Design" (`/analyze`): a character whose name is a glossary variant ID gets that variant's glossary gender (`female`/`male`), and `""` when the glossary says `unknown`, whatever the model returned. A character with no glossary fact keeps a model gender only when its `genderEvidence` is verbatim in the analyzed text and itself holds an FR2 cue; otherwise `""`. | Route contract tests; sandbox read of stage 3 characters against the source |
| FR10 | Stage 3's `traits`, `appearance` and `clothing` describe the lasting look only (same rule as FR5). | Prompt test; lint over sandbox characters |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | Behind gates, default OFF. With the gates OFF, the glossary request (prompt and response schema) and the detect request are byte-identical to today. |
| NFR2 | No new LLM call. The glossary output grows by about 2 short fields per character variant; detect input grows by one line per character. |
| NFR3 | Old glossaries (no `gender`) and old props (no `genderSource`) still load and render exactly as today. |
| NFR4 | New projects only (decision Q5). A project that already has a glossary keeps today's prompts on re-conversion, so its IDs and props don't change (§5.2). |
| NFR5 | All new UI copy goes through `t()` with keys in `public/translations.csv`, Korean and English both filled in. |
| NFR6 | Every changed prompt has a registered template with a bumped version and a lockfile entry. |
| NFR7 | Original-language dialogue and names stay as in the source (#899). `genderEvidence` is a verbatim quote, never translated. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Glossary schema | Entity: `name`, `type`, `role`; variant: `id`, `description`, `tags`, `ageCategory`. No gender. Entities are untyped dicts end to end (no pydantic model), so an added field passes through to Firestore. | `id_converter_generation.py:444-485`; `job.py:918` (request only) |
| Glossary prompt | `id_converter_glossary` **v1**, registered and locked. Scene states and temporary injuries are excluded from *variants* (`:55-67`) but not from *descriptions*; the examples model the leak (`:115-116`). | `app/prompts/id_converter.py` |
| Age suffix | `_YOUNG` = 18-29; "`_ADULT or _PRESENT` (middle-aged, 30-55)". | `id_converter.py:102` |
| Frontend glossary types | `IdConverterVariant { id, description, tags, ageCategory? }`; zod `VariantSchema` same. | `services/firestore/types.ts:2275`; `lib/ai/validators/idConverter.ts:8` |
| Detect route | Constructs `GoogleGenAI` directly, prompts inline. In `BYPASSING_ROUTES`, frozen by the guard test; **not** in the lockfile. Model `gemini-2.5-flash`. | `detect/route.ts:132,416`; `promptVersionGuard.test.ts:76` |
| Detect input | Clips (`clipId`, `story`, `imagePrompt`, `refFileName`) and `characterDescriptions` = glossary descriptions. No source text. | `route.ts:494-501`; `PropDesigner/index.tsx:1329-1341` |
| Detect callers | Character detect: `PropDesigner/index.tsx:1334` and `:1614`. Guided flow (`useGuidedPropBgDesign.ts:497`) calls objects only. | |
| Sheet prompt | With `csvDescription`, both modes ignore `gender`. Easy mode without it uses `gender` (`types.ts:478`). | `PropDesigner/types.ts:360-489` |
| Merge on re-detect | Existing `gender`, `age`, colors, `role` and identity-sheet prompt win. | `index.tsx:1449,1510-1518` |
| Gender UI | Read-only chip `Gender: {prop.gender}`. No edit control anywhere in PropDesigner. | `PropListView.tsx:1782` |
| Stage 3 analyze | `handleAnalyze` → `startCharacterSheetAnalysis` (`MithrilContext.tsx` ~2392) → `/api/generate_character_sheet/analyze`, `characterAnalyzeV1`: first 30000 chars of the Stage 1 chapter (IdConverter output), gender free text, characters saved to `characterSheet/settings/characters`. An empty gender is dropped by `buildMasterSheetDetails` / `buildProfilePrompt`. | `CharacterSheetGenerator/index.tsx:504`, `prompts.ts` |
| Guided design | `useGuidedDesign.ts` calls the same `/analyze` route on the chapter, then `generate-profile` / `generate-master-sheet`. | `Studio/hooks/useGuidedDesign.ts:420` |

### ID suffix consumers (intent open question, now answered)

No code parses `_YOUNG` to mean an age or a timeline. Moving present-day characters from `_YOUNG` to
`_PRESENT` is safe for every consumer, and better for two:

| Consumer | Uses suffix how | Effect of `_YOUNG` → `_PRESENT` for present-day |
|---|---|---|
| `detect/variantBase.ts:9` `pickBase` | `_PRESENT/_CURRENT/_MAIN/_DEFAULT` marks the family base | **Better**: today a present-day `_YOUNG` loses to the shortest name |
| `shared/sheetMatching.ts:17` `STATE_TAGS` | Strips both `YOUNG` and `PRESENT` to get the base key | None |
| `PropListView.tsx:61`, `index.tsx:1425` | Prefix match on the base name | None |
| `character_canon.py` | Many-to-one token → master, suffix-agnostic | None |
| `core/original_dialogue.py`, `core/id_converter_boundary.py`, `shared/glossaryIds.ts` | Generic token regex | None |
| `prompts/story_adaptation.py:596-599` | Tells the model `_PAST` and `_PRESENT` are different IDs and to pick the clip's timeline | **Better**: matches the new rule |

---

## 5. Design

### 5.1 Phase 0: Baseline

Two parts. **A** is free and always runs. **B** is a small paid run that waits on budget approval
(Q7). Nothing else in the delivery waits on B.

**A. Audit (read-only, no model calls)** — `mithril-backend/scripts/audit_character_source_facts.py`, in the
style of `probe_timeline_variant_scope.py` (read-only, UTF-8 console guard, prints counts and the
per-character breakdown).

Per project (given IDs, or all):

1. Load the IdConverter glossary and PropDesigner props (`category == "character"`).
2. **`_YOUNG` count:** character entities where a `_YOUNG` variant exists, no `_PRESENT*` variant
   exists, and the `_YOUNG` variant is the one most used in storyboard clips (same "primary variant"
   rule as the timeline probe). Also count entities whose `_PRESENT` variant has
   `ageCategory != middle_aged` (correct under the example, wrong under line 102).
3. **Scene-state count:** run `find_transient_state_terms` (new, pure, in
   `app/core/character_facts_lint.py`) over each glossary variant `description` and each prop's
   `description`, `variantVisuals` and `designSheetPrompt`. The term list holds Korean and English
   transient terms (땀, 피, 상처, 멍, 눈물, 흙투성이, 찢어진, sweat, blood, bleeding, wound, bruise, tears,
   torn) and an allowlist for lasting ones (흉터, scar, 의수, prosthetic, 실명, eyepatch). Warn-only
   tool, never a gate.
4. **Gender, baseline:** distribution of prop `gender` values, and how many projects have a
   protagonist (glossary `role == main`) whose description starts with "protagonist". The second
   number checks finding 3.
5. **Gender, after the change** (projects with glossary `gender` fields only). With no ground-truth
   labels, the audit checks what can be checked for free:
   - *evidence holds:* `genderEvidence` appears verbatim in the project's source text (S3
     `source_key`) **and** contains a cue from the FR2 list that matches the recorded gender. A quote
     that isn't in the source, or contains no cue, counts as a failure.
   - *detect follows the glossary:* prop `gender` equals the glossary gender for every known fact, and
     is empty for every `unknown`. Expected 100%, because the §5.4 override is deterministic.
   - *share unset:* the share of character variants with `unknown`. A high share means the rules are
     too strict, or the novels really don't say.

Run on sandbox, then prod with read-only credentials. Post the counts on the issue. **Exit
criterion:** baseline posted. If a defect shows 0 cases in the baseline, keep its part of the
prompt change (cheap, and it is in the same template) but say so on the issue.

**B. Fixture run (paid, pending budget approval)**: `eval/fixtures/character_source_facts/`,
**synthetic passages only** (§8, C6). It measures glossary accuracy directly, including the recall
the audit can't see (C7). 20 short Korean passages, each with expected values:

| Group | n | Expected |
|---|---|---|
| Pronoun 그녀 only | 4 | female |
| Pronoun 그 only (personal pronoun, not 그 + noun) | 3 | male |
| Title or kinship term, no pronoun | 3 | matching gender |
| Mixed: 그녀 for one character, 그 for another | 2 | each correct |
| No gender cue at all | 2 | `unknown`, and gender unset after detect |
| One-scene wound / sweat / tears | 3 | not in any description; one includes a lasting 흉터 that must stay |
| Present-day 18-29 character, with and without a flashback variant | 3 | `_PRESENT` for present-day; age suffix only on the flashback variant |

Runner: `mithril-backend/scripts/probe_character_source_facts.py`. It calls the glossary step
directly (no Firestore writes), then the detect route logic. Arms: **before** (today's prompts) and
**after** (new prompts, gates ON), two seeds each. Per passage it records gender, transient terms
and ID suffixes. Writing the passages and the runner is free and can go ahead; only running it waits
on approval.

**Cost estimate for the decision.** Rates are from `app/services/credits.py:86-87`. Token counts
are assumptions, not measured.

| Item | Value |
|---|---|
| Calls | 20 passages × 2 arms × 2 seeds × (1 glossary + 1 detect) = **160** calls |
| Model | both `gemini-2.5-flash` (IdConverter default, `config.py:83`; detect hardcodes it), $0.30 in / $2.50 out per 1M tokens |
| Per call (assumed) | ~4k input + ~3k output (thinking included) ≈ $0.009 |
| Run total | ≈ **$1.50**; budget **$5** to cover JSON retries and one re-run after a prompt tweak |
| Sandbox end-to-end check (§5.6 step 3) | Not counted: normal sandbox work, including sheet images |

If glossary routing is moved to `gemini-2.5-pro` for the run, the glossary half costs about 4× as
much. The total stays under $10.

### 5.2 Phase 1: Glossary source facts (backend, gated)

**Template.** New sibling template in `app/prompts/id_converter.py`, following the #884 tag-only
precedent (C3):

```python
ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT = PromptTemplate(
    id="id_converter_glossary_source_facts",
    # v1: v1 glossary + per-variant gender from source pronouns, lasting-look-only
    # descriptions, and _PRESENT for the present-timeline variant at any age.
    # Gated by settings.id_converter_glossary_source_facts_enabled, default OFF.
    version="v1",
    model="",
    _render=_render_glossary_source_facts_prompt,
    _hash_extra=(GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,),
)
```

Add it to `ALL_PROMPT_TEMPLATES`, run `python -m scripts.prompts lock`. `id_converter_glossary` v1
stays untouched.

**Prompt changes relative to v1** (draft wording; adjusted after the sandbox audit in §5.6):

1. *Gender section, new.* "For every CHARACTER variant, set `gender` from the source text only, in
   this order: …" (FR2 order). "Copy the shortest phrase that shows it into `genderEvidence`,
   exactly as written, at most 40 characters. If the text gives no cue, or the cues conflict, set
   `unknown` and leave `genderEvidence` empty. Do not guess from name, role or genre."
2. *Description rule, added after the variant rules.* "The `description` of a variant is how the
   character always looks in that variant: age, build, hair, eyes, lasting marks, usual outfit. Do
   not put emotions, poses, scene states, or temporary injuries in it. A mark the text calls lasting
   (흉터, 의수) stays."
3. *Examples rewritten* so they model rule 2:
   `C_ELISA_BEFORE_30` → "30세, 처형 직전 시점, 짧게 자른 흑발, 수수한 죄수복";
   `C_ELISA_PRESENT` → "20세, 회귀 후, 긴 흑발, 귀족 영애의 드레스".
4. *ID rule, rewritten.*
   - "`_PRESENT` names the variant in the story's present timeline, at any age. A 25-year-old in the
     present is `C_NAME_PRESENT` with `ageCategory: young_adult`."
   - "Age suffixes (`_CHILD`, `_PRETEEN`, `_TEEN`, `_YOUNG`, `_ADULT`, `_ELDER`) name only a variant
     whose life stage differs from the present-day variant: a flashback, a time skip, a life before
     regression."
   - "A character who appears in only one timeline has a single base variant, `C_NAME_PRESENT`."
   - "Never use `_YOUNG` for the present-day variant." (decision Q3, stated outright)

   The suffix vocabulary doesn't change (intent constraint); only when `_PRESENT` is used does.

**Schema.** `_analyze_glossary_with_gemini` picks the schema by gate. With the gate ON, the variant
gets:

```python
"gender": {"type": "string", "enum": ["female", "male", "unknown"]},
"genderEvidence": {"type": "string", "description": "Verbatim source quote, max 40 chars; empty if unknown."},
```

Post-processing: drop both for non-CHARACTER entities (like `ageCategory` today); truncate
`genderEvidence` to 40 characters and strip control characters (§8).

**Gate.** `config.py`: `id_converter_glossary_source_facts_enabled: bool = False`
(`ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED`). The new template and schema are used only when the gate
is ON **and** the project has no existing glossary (NFR4, decision Q5). The handler already loads
the IdConverter doc. Record the template used through the existing `meta={"prompt_version": …}` provenance.

**Warn-only lint.** `app/core/character_facts_lint.py` also has `lint_present_variant(entities)`,
which flags character entities with a `_YOUNG` variant and no `_PRESENT*` variant. The handler logs
the result and writes nothing. The audit reuses it.

**Frontend types.** Add `gender?: 'female' | 'male' | 'unknown'` and `genderEvidence?: string` to
`IdConverterVariant` and the zod `VariantSchema` (optional). Add the same to the local type in
`useIdConverterOrchestrator.ts:24`.

### 5.3 Phase 2: Detect route onto the prompt system (frontend, no behavior change)

The intent asked whether detect is in the frontend lockfile. It isn't, and the route bypasses the
wrapper. Changing its text in place would pass CI and break the prompt-management rule (C3). So this
phase is a pure move:

1. New `src/lib/ai/prompts/prop-detect.ts` with `propDetectObjectsV1` and `propDetectCharactersV1`
   (`version: '1.0.0'`), rendering **byte-identical** text to today. Add the module to
   `PROMPT_MODULE_FILES`. Run `npm run prompts:lock`.
2. `generateStructuredArrayWithRetry` calls `callGeminiText` with
   `meta: { stage: 'prop_detect', routeKind: 'direct', promptVersion: <template>.version }`. Keep
   `recordTextCredit` and the 2-attempt JSON retry. Set `maxRetries` so the total attempts match today.
3. Remove `generate_prop_sheet/detect/route.ts` from `BYPASSING_ROUTES`. The guard test enforces
   both properties from then on.
4. Return `promptProvenance` (via `buildPromptProvenance`); both callers record it with
   `recordPromptProvenance`.

**Done when:** a snapshot test shows the rendered prompts equal today's strings for a fixed input, and
the guard test passes with the route off the list.

### 5.4 Phase 3: Source facts in detect and the sheet prompt (frontend, gated)

**Gate:** `NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS`, default OFF. It is read by the PropDesigner
client and by the route, same pattern as the other `NEXT_PUBLIC_USE_*` flags.

**Request.** Add an optional `characterSourceFacts` to `DetectRequest`:

```ts
characterSourceFacts?: Record<string, { gender: 'female' | 'male' | 'unknown'; evidence?: string }>;
```

`PropDesigner/index.tsx` builds it from `idConverterGlossary` next to `idDescriptions` (`:432`), only
when the gate is ON. Old glossaries give `{}` and nothing is sent.

**Route validation (§8):** keys must match `^[A-Za-z0-9_가-힣]{1,80}$` and be in `characterIds`;
`gender` must be in the enum; `evidence` is stripped of control characters and newlines and cut to 40
characters. Invalid entries are dropped, never trusted.

**Prompt.** New `propDetectCharactersV2` (`1.1.0`) in `prop-detect.ts`, used only when facts are
present and the gate is ON. Otherwise V1 is used, so the request is byte-identical (NFR1). Changes:

1. A `[원문 확정 사실 - 반드시 준수]` block listing `ID: gender (원문: "evidence")` for every known fact.
2. The `gender` rule: "위 원문 확정 사실이 있으면 그대로 사용. 없으면 빈 문자열(\"\")로 두고 추측하지
   마십시오." The protagonist block's "성별" item and the Easy-mode line "미정의 시 주인공과 반대 성별"
   are removed from V2 (decision Q4). The other protagonist-opposite defaults (hair, eyes, outfit,
   expression, personality) stay, per the intent.
3. A lasting-look rule for `description`, `characterSheetPrompt` and `variantVisuals` (FR6), with the
   same allow and deny examples as §5.2.
4. Schema: the `gender` description becomes "'Male' or 'Female' only when given in 원문 확정 사실,
   otherwise an empty string". The `variantVisuals` description keeps "scar on face" (lasting).
   Schema text is part of the request, so both are covered by the V2 version.

**Deterministic override (FR3).** After `ensureFamilyHasBase`, a pure
`applySourceGender(characters, facts)` in `detect/sourceFacts.ts` sets
`gender = facts[name].gender === 'female' ? 'Female' : 'Male'` and `genderSource = 'source'` for
every known fact. Everything else gets `gender = ""` and `genderSource = 'unset'`, whatever the model
returned. The prompt asks the model to follow the facts, and the override makes sure it does. The
override runs only on the V2 path, so V1 behavior is unchanged.

Empty gender already works downstream: `getEasyModeCharacterPrompt` drops a missing gender instead of
guessing (`types.ts:418-426`), and the Advanced-mode prompt never used `gender`.

**Sheet prompt (FR4).** Pure `withSourceGender(description, gender)` in `PropDesigner/types.ts`
prepends `Female.` / `Male.` when the description has no English gender word already (a word
regex: `female|male|woman|man|girl|boy`). Both `getCharacterDesignSheetPrompt` and
`getEasyModeCharacterPrompt` (the `csvDescription` branch) apply it when `genderSource === 'source'`.
This changes the *input* to `buildCharacterIdentitySheetPrompt`, not the registered template, so the
`character-sheet.ts` lockfile entry doesn't move. That is an argument against counting it as a prompt
change; it is flagged in C3 anyway.

**Merge.** Unchanged. The existing-value-wins merge at `index.tsx:1510-1518` only matters when detect
is re-run on characters that already exist, and existing projects are out of scope (decision Q5). In
a new project, the first detect already writes the source gender. Carry the two new fields through
the merge the same way as `gender` (`existing?.genderSource || char.genderSource`).

**Data.** `Prop.genderSource?: 'source' | 'unset'` and `Prop.genderEvidence?: string`
(`PropDesigner/types.ts` and the Firestore prop type), saved through the existing save paths (`:709`,
`:751`, `:977`, `:1036`). A missing `genderSource` means an old prop, which renders as today.

### 5.5 Phase 4: Gender basis on the character card (frontend UI)

The card already shows `Gender: Female` in the attribute chips (`PropListView.tsx:1781-1783`). The
change adds a short qualifier, and the quote when there is one:

```
Role: Partner   Age: 25   Gender: Female (from source)   Personality: Calm
원문: "그녀는 창가에 기대어"
```

```
Role: Rival   Age: 30   Gender:   Personality: Fierce
```

- **When:** only for props with `genderSource = 'source'`. An unset gender renders exactly as the
  chip does today with an empty value: no label, no hint (decision Q8). The PD reads an empty gender
  as "not detected". Old props render as today.
- **Copy** (new keys in `public/translations.csv`, Korean first, then `npm run i18n:generate`):

  | key | ko | en |
  |---|---|---|
  | `propdesigner_gender_from_source` | 원문 기준 | from source |
  | `propdesigner_gender_evidence` | 원문: "{quote}" | Source: "{quote}" |

  The quote is user source text rendered as data, so it falls under the `no-raw-hangul` rule's data
  exemption and is never hardcoded.
- **Look:** keep the chip row's idiom: `text-[10px] text-gray-400` prefix, `text-gray-200` bold
  value. The qualifier is plain `text-gray-500`. The quote line is
  `text-[10px] text-gray-500 line-clamp-1` with the full quote in `title`. No new tokens, fonts or
  motion. No middle-dot meta strings, and no all-caps (C2).
- **Accessibility:** the qualifier is text, so meaning never depends on color. The quote line is
  regular DOM text, so touch and screen-reader users get it, not just people who can hover for the
  `title`.
- **No edit control** (decision Q6). The card reports what the source says; it offers no override.

### 5.6 Phase 5: Sandbox ON, measure, then prod

The free path rides on work that already happens: the gates go ON in **sandbox only**, and new
sandbox projects created in normal work are the sample. If the §5.1 B run is approved, its after arm
runs first (step 0), and its thresholds have to hold too.

0. *(If §5.1 B is approved.)* Run the after arm. Thresholds: ≥ 11/12 gendered passages correct at
   glossary level; both no-cue passages `unknown` and unset after detect; 0 transient terms on the 3
   scene-state passages, with the lasting 흉터 kept; 0/3 present-day `_YOUNG`; no fall in entity count
   or role agreement compared with the before arm. If a threshold fails, fix the prompt (bump the
   version) before turning on any gate.

1. Turn both gates ON in sandbox: backend `ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED` first, then
   frontend `NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS`.
2. Wait for at least **5 new sandbox projects** that ran IdConverter and PropDesigner detect. Then
   run the §5.1 audit on them. Pre-registered thresholds:
   - evidence holds for ≥ 95% of variants with a known gender
   - detect gender equals the glossary for 100% of known facts and is empty for 100% of `unknown`
     (deterministic; anything less is a bug)
   - present-day `_YOUNG` (audit step 2): 0
   - transient terms in glossary variant descriptions and prop `description` / `variantVisuals`: below
     the §5.1 baseline rate, and 0 for 피/땀/눈물
   - share of `unknown`: reported, no threshold (decision Q4 makes unset a valid answer)
   - glossary shape compared with the baseline (characters per project, variants per character): no
     drop of more than 20%, which would point to the new prompt dropping entities
3. Manually read the character sheets of 2 of those projects for gender against the source.
4. If the thresholds hold, turn the gates ON in prod (backend first) and re-run the audit two weeks
   later on new prod projects. If they don't hold, change the prompt (bump the version), and repeat
   from step 2.
5. In a later release, delete `id_converter_glossary` v1 and `propDetectCharactersV1` once the gates
   have been ON in prod for a release.

### 5.7 Stage 3 "Character Design" (added 2026-10-21)

**Why a prompt that reads pronouns is not enough.** The chapter has almost no 그녀/그 left (§1
amendment), so telling the model to read pronouns from this text recovers little. The first build did
exactly that, and on sandbox it left 윤재 (plainly "그는" in the source) empty. The glossary is the source.

**Client.** `buildCharacterSourceFacts(glossary)` (`src/components/Mithril/shared/characterSourceFacts.ts`,
shared with PropDesigner) returns `variantId → { gender, evidence? }` for CHARACTER variants that carry a
gender, and `{}` with the gate OFF or on an old glossary. `startCharacterSheetAnalysis` and
`useGuidedDesign` send it as `characterSourceFacts` next to `text`; nothing is sent when it is empty.

**Prompt.** `characterAnalyzeV2` (`1.1.0`, `character-sheet.ts`), used only with the gate on. `gender` is
`female | male | unknown`, decided from FR2 cues with a verbatim `genderEvidence` (≤ 40 chars);
first-person pronouns and neutral job titles are not cues. A lasting-look rule covers `traits`,
`appearance` and `clothing` (FR10). `characterAnalyzeV1` is untouched.

**Route** (`analyze/route.ts`), gate on only, after the model call, per character:

1. Facts are sanitized with `sanitizeSourceFacts` (key pattern, enum, evidence cleaned).
2. A fact for `character.name` is authoritative: `female`/`male` is used, `unknown` gives `""`.
3. With no fact, `enforceSourceGender` keeps the model's gender only if the quote is verbatim in the
   first 30000 characters (what the model saw) **and** holds a cue for that gender
   (`src/lib/ai/sourceGender.ts`, a port of the backend `has_gender_cue`; keep the two cue lists in
   step). Otherwise `""`.
4. `genderEvidence` is removed from the response; the response shape is unchanged.

Gate OFF sends the V1 request byte for byte; a snapshot captured before the change pins it.

**Same gate, no chip.** `NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS` covers stage 3, stage 5 detect and the
guided step (decision 2026-10-21). There is no card chip on stage 3 (decision 2026-10-21): an unset
gender is an empty value, a sourced one is just the value.

**Backend glossary, amended after the first sandbox project.** `AGdBdo78F1XvmhVfctuZ` came back with
gender quotes that were not cues (`나는` twice, `김 검사님`) and two scene states in descriptions
(입원 후 초췌, 깁스). `id_converter_glossary_source_facts` is therefore `v2`: the prompt says the quote
must itself contain a cue and names those examples, and `_postprocess_glossary_entities` sets `gender` to
`unknown` (and empties the quote) whenever the quote holds no cue for that gender, whatever the model
returned. The audit lint gained 깁스/입원/초췌 and stopped flagging `찢어진 눈`.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| IdConverter glossary (`idConverter` doc, `glossary[].variants[]`) | `gender?`, `genderEvidence?` | Missing = `unknown`; no backfill |
| `IdConverterVariant` (TS) + zod `VariantSchema` | Same, optional | — |
| PropDesigner prop doc + `Prop` type | `genderSource?` (`source` / `unset`), `genderEvidence?` | Missing = old prop; card renders as today |
| Detect request (frontend-only, not `job.py`) | `characterSourceFacts?` | Absent = today's behavior |
| `mithril-backend/prompts.lock.json` | `id_converter_glossary_source_facts` v2 (v1 was never relied on) | — |
| `prompts.lock.json` (frontend) | `prop-detect` objects/characters `1.0.0`, characters `1.1.0`; `character-analyze-v2` `1.1.0` | — |
| Analyze request (frontend-only) | `characterSourceFacts?` | Absent = today's behavior |
| `public/translations.csv` | 2 keys (§5.5) | — |
| `eval/fixtures/character_source_facts/` | 20 synthetic passages + expected values (§5.1 B) | — |

No migration, no backfill (intent out of scope). Glossary growth: about 2 short fields per character
variant, far under the 1 MiB doc limit that #895 tracks.

`mithril-backend/app/models/job.py` is **not** touched: the glossary isn't typed there and detect is a
frontend route.

## 7. Deploy order

1. Backend: template, schema switch, lint, gate OFF. Safe alone, because nothing reads the new fields.
2. Frontend Phase 2 (detect move): no behavior change, ships alone.
3. Frontend Phase 3 + 4: types, facts, override, card, gate OFF. The card shows nothing new until props
   carry `genderSource`.
4. Frontend stage 3 (§5.7): V2 prompt, route override, client facts, gate OFF. Needs no backend change.
5. §5.6: sandbox gates ON (backend, then frontend), measure, then prod in the same order. The
   frontend sends facts only when glossaries have them, so either order is safe. Backend first gives
   facts something to send.

## 8. Security

- **Untrusted source text in prompts.** The novel is user-supplied and can contain text written to
  steer the model. The impact stays inside the user's own project (glossary and sheets). This change
  adds two output fields and no new tool, fetch or privilege. Mitigations: `gender` is an enum in
  the response schema, and the route re-validates it; `genderEvidence` is capped at 40 characters
  and has control characters stripped on the backend and again in the route.
- **Facts from the client.** `characterSourceFacts` comes from the browser and could be forged. A
  forged fact only changes the gender label on the caller's own project, the same reach as editing
  the source. The route validates keys (pattern, membership in `characterIds`), enum and length, and
  drops anything invalid. Facts go into a fixed template block and never become instructions; the
  block header says they are data.
- **Rendering.** The quote renders as a React text node (escaped). No `dangerouslySetInnerHTML`.
- **Client text in audit output.** The audit reads source novels to check evidence quotes. It prints
  only counts, project IDs and the ≤ 40-character quotes, writes nothing to Firestore, and its output
  stays out of the repo. The §5.1 B fixtures are tracked and so are **synthetic**. No client novel
  text is committed (C6).
- **Secrets.** No new keys. Scripts use the existing `.env`; the prod audit runs with read-only
  credentials.
- **Existing exposure, not introduced here.** The detect route has no session check (there is no
  `src/middleware.ts`) and falls back to the server `GEMINI_API_KEY` when the body has no
  `customApiKey`. Anyone who can reach the route can spend the server key. Phase 2 touches the route,
  but fixing this is out of scope; see C1.
- **Firestore rules** for the prop and IdConverter docs aren't in this repo, so I can't verify that new
  fields are readable only by project members (same as #967 C5).
- Run `/security-review` on the Phase 3 and Phase 4 PRs.

## 9. Testing

| Layer | Tests |
|---|---|
| Backend unit (pytest) | `test_id_converter_glossary_source_facts.py`: gate OFF uses the v1 prompt and schema byte for byte; gate ON with no existing glossary uses the new prompt and schema; gate ON with an existing glossary uses v1; `genderEvidence` truncation/sanitizing; non-CHARACTER drops the fields |
| Backend unit | `test_character_facts_lint.py`: transient terms found, lasting terms allowed, `_YOUNG` without `_PRESENT` flagged; evidence check (quote in source + matching cue) |
| Prompt guards | backend lockfile + version guard; frontend `promptLockfile` + `promptVersionGuard` with detect off `BYPASSING_ROUTES` (CI-blocking) |
| Frontend unit (vitest) | `prop-detect` render snapshot equals today's text (Phase 2); V2 prompt has no "반대 성별" text; `sourceFacts.test.ts`: known fact overrides the model, `unknown` and missing facts give `""` + `unset` even when the model returned a gender, invalid facts dropped; `withSourceGender` (no double gender word, no-op when unset) |
| Contract | `src/test/routes/`: detect accepts `characterSourceFacts`, silently drops bad keys and enums, byte-identical prompt when absent |
| Component | `PropListView` test: source (qualifier + quote) / unset (empty value, no label) / old prop |
| Stage 3 route | `characterAnalyze.test.ts`: gate-OFF prompt snapshot captured before the change; gate-ON uses V2 and records `character-analyze-v2@1.1.0`; a glossary fact beats the model, `unknown` blanks, no fact falls back to the verified-quote check, invalid facts dropped, gate OFF ignores facts; `sourceGender.test.ts` mirrors the backend cue table |
| i18n | `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul` |
| Measurement | §5.1 A audit: baseline, sandbox after 5 new projects, prod two weeks after the flip. §5.1 B fixture run before and after, if approved |
| Manual | Sheets of 2 new sandbox projects read for gender; cover one SFW and one NSFW text-to-video type |

## 10. Delivery plan (child issues, one at a time)

1. **Baseline**: audit script + baseline run (§5.1 A, free), which gates everything after it. Also
   write the fixture passages and runner (§5.1 B). Run the before arm only once the budget is
   approved; that run doesn't block steps 2-5.
2. **Glossary source facts** (§5.2), backend gate OFF.
3. **Detect onto the prompt system** (§5.3), no behavior change. Can run in parallel with 2 because it
   doesn't depend on it, but ship one at a time.
4. **Facts in detect + sheet prompt** (§5.4), frontend gate OFF.
5. **Card gender basis** (§5.5).
6. **Sandbox ON, measure, prod ON** (§5.6).
7. **Stage 3 Character Design** (§5.7), added after the PD confirmed it is her screen. Children 4 and 5
   serve stage 5 PropDesigner, which the PD does not use; they stay (built, gated, tested) but are not
   the fix she sees.

Covers text-to-video, text-to-video-nsfw, the anime-bg variants (they run IdConverter and
PropDesigner) and webnovel-trailer(-nsfw). Image-to-video types don't run IdConverter and are not
affected.

---

## 11. Concerns and policy conflicts

**C1. There are no written security policies or UX standards to conform to.** No such document is in
the repo (`guides/` covers i18n, CI, prompts, character consistency, seeding, the GPU eval gate and
competitor notes), and no available skill holds one. `security-review` reviews code diffs, not
specs. I couldn't apply policies that don't exist. The spec follows what is enforced: CLAUDE.md, the
guides, existing component styling and the controls in code. If written policies exist elsewhere,
this spec needs review against them before Phase 3 (new request input) and Phase 4 (UI). The detect
route's missing auth and server-key fallback (§8) is a real gap. It predates this work and deserves its
own issue.

**C2. `frontend-design` against the codebase convention.** The skill asks for a distinctive visual
identity and warns against all-caps labels and template chrome. The repo rule is that new code reads
like the code around it, and PropListView uses `uppercase tracking-widest` headings in the same card.
**Resolution:** the card's existing idiom wins for the two words and one line this adds. From the
skill I kept the copy rules ("from source" instead of `genderSource`; a
hint that explains what an unset gender means for the sheet) and the accessibility floor. New text is sentence case. Existing
all-caps labels are left alone.

**C3. The prompt-management rules pull in three directions.**
- *The intent says "bump `v1` to `v2`"; the team rule says new behavior defaults OFF.* A version bump in
  place can't be OFF. The guide also says there is "no runtime prompt selection". **Resolution:** a
  sibling template with its own id, selected by a config gate. The precedent is #884
  (`id_converter_chunk_tag_only`). Both templates are registered and locked, so the guard's purpose
  holds. Cost: two glossary prompts until the cleanup in §5.6.4.
- *Detect is outside the lockfile.* Editing it in place passes CI and breaks the guide. Phase 2 moves it
  first, with no text change, and takes it off the frozen `BYPASSING_ROUTES` list. That is extra scope
  (one child issue), and it serves #719's closing criterion.
- *`withSourceGender` changes what reaches the sheet model without moving any lockfile entry*, because
  it edits the template's input, not its text. That follows the guard's letter. If the team counts it
  as a prompt change, move the gender line into `character-sheet.ts` as a template parameter and bump
  that template instead.
- *ci-policy wants an eval for wording changes; no eval exists for IdConverter or detect* (the same gap
  that was waived for `id_converter_chunk` v2, #724). The §5.1 B fixture run is that eval for these
  three behaviors (not a general quality eval for the glossary). If its budget isn't approved, the
  sandbox audit stands in for it, and that would be a second knowing waiver of the eval rule. Record
  that on the issue so it isn't read as precedent.

**C4. ID changes on re-conversion. Resolved by decision Q5.** The new rule renames a present-day
character from `C_X_YOUNG` to `C_X_PRESENT`, which would break props, storyboard tokens and
character-master links on an existing project that re-converts (glossary versioning only pairs
LOCATION renames, #771 B2-b). The new template runs only on a project's first conversion, and existing
projects keep today's behavior, gender included. Nothing in an existing project changes.

**C5. Unset gender and the sheet. Mostly resolved by decisions Q4, Q6 and Q8.** With no cue, gender
is left blank and the card shows an empty value, which the PD reads as "not detected", so nothing is
a hidden guess. What remains: the image model still draws *some* gender for a character whose
description doesn't give one, so an unset character can come out either way from one sheet generation
to the next. That follows from Q4. Watch the share of `unknown` in §5.6; if it's high and the sheets
swing, the PD may want to revisit Q4.

**C6. Real novels in measurement.** The audit has to read source novels to check evidence quotes. It
keeps output to counts and short quotes, outside the repo (§8). The fixtures are synthetic, because
`eval/` is tracked. Synthetic passages can't prove the reporter's case is fixed (C8).

**C7. Budget not decided yet (Q7).** The §5.1 B estimate is about $1.50 per full before/after run;
asking for $5 covers retries and one re-run. Until it's approved, measurement is the free path alone,
and that path is weaker. Measure-first is the team rule. Without the paid run:
- The baseline is the audit of existing projects, which covers `_YOUNG` and scene states well, but
  only shows the *distribution* of gender, not whether it is correct.
- The after-measure checks **precision** for gender (is each recorded gender backed by a real source
  quote with a real cue?), not **recall**: a character the source does gender but the glossary marks
  `unknown` isn't caught, apart from the manual read in §5.6 step 3.
- The sample is whatever new sandbox projects normal work produces, so the timing of §5.6 depends on
  that pace. If 5 projects take too long, lower the bar and say so on the issue; don't flip prod on
  fewer than 3.
The §5.1 B run closes the recall gap. Recommendation: approve it before the sandbox flip, because it
costs less than one storyboard run.

**C8. The reporter's case can't be reproduced.** *(Partly answered 2026-10-21: the screen is stage 3. Still no project or novel from her.)* The report named no project, character or stage (Q1).
The audit measures the failure classes. They can't confirm these are what the reporter saw, and
"wound in permanent features" could also come from the storyboard `imagePrompt` text that detect
reads, which this spec only addresses through the detect rule.

**C9. The 그 pronoun is weak evidence.** Older or literary Korean prose sometimes uses 그 for women,
and 그 is also a demonstrative (그 남자, 그 순간). The rules rank 그녀 above 그, require 그 to be a
personal pronoun for the character, and fall back to `unknown` on conflict. Expect the residual
errors here, and split the audit's evidence check by cue type so 그 is read separately.

**C10. Gender-change stories.** Gender sits on the variant, not the entity, so a gender-swap story
(성전환물) can give each variant its own value. If the source switches pronouns at the transformation,
FR2 handles it. If it doesn't, the variant gets `unknown` and its gender is left unset.

**C11. Pronouns are gone downstream of IdConverter.** Any stage that reads the converted chapter or the
storyboard clips sees ID tags where 그녀/그 were. Gender for those stages has to come from the glossary or
stay unset. This is the root of the defect and applies to stages this spec does not touch (for example
`generate-profile` and storyboard text). Fixing gender at the glossary and passing it down is the pattern;
each new stage needs its own wiring.

**C12. One gate covers three surfaces, and one is untested on real data.** Turning on
`NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS` also enables PropDesigner detect V2 (stage 5) and the guided step.
Stage 5 has route tests but has not run on a real project, because the PD does not use that screen.
Options: accept, or split the flag. Recorded for the prod flip.

**C13. The cue list is strict on purpose.** Characters known only by 남자, 여자, 아버지, 어머니, 아내 or 남편
come back `unknown` because those are not in the FR2 list. 민희 (a friend, no cue in the text) and
금발머리 남자 are examples on sandbox. If the PD finds too many empty genders, widen the list in both
`character_facts_lint.py` and `sourceGender.ts` together (and the two prompts).

---

## 12. Open questions

Q1 is answered (stage 3, 2026-10-21), Q2-Q6 and Q8 are answered and Q7 is deferred; see the decisions table in §1. What's left:

| # | Question | Who |
|---|---|---|
| Q7 | Approve the §5.1 B fixture run (~$1.50 a run, $5 requested)? Needed before its before arm runs; nothing else waits on it. | Rafi |
| Q9 | Is 5 new sandbox projects a realistic sample within a few weeks, or should §5.6 use 3? (C7) Two exist; the PD's own project could be the third. | Rafi |
| Q10 | Does the PD confirm stage 3 gender, scene states and `_YOUNG` on a fresh project of hers, gates on? | PD via Rafi |
| Q11 | Accept the shared gate, or split a flag for stage 5 (C12)? | Rafi |

Next step: the remaining sandbox and prod steps in `plan.md`.

---

## 13. Results so far (sandbox, 2026-10-20 to 21)

| Measure | Result |
|---|---|
| Baseline, 45 existing sandbox projects (old lint) | 65 of 380 characters `_YOUNG` with no `_PRESENT`; 87 `_PRESENT` variants not middle-aged; 4% of descriptions with a transient term; no character props, so no gender baseline |
| First new project `AGdBdo78F1XvmhVfctuZ` (source-facts v1) | 12 of 13 variants gendered; 0 `_YOUNG`; quotes `나는` ×2 and `김 검사님` are not cues (9/12 pass the cue rule); 2 scene-state descriptions the old lint missed. Led to glossary prompt v2 and the cue check. |
| Second new project `rRRgcJen0FO7ATXtAcqt` (source-facts v2) | 5 characters; 2 known genders, 3 unknown; evidence holds 2/2 against the real source; 0 `_YOUNG`, 3 young adults as `_PRESENT`; 0 transient terms |
| Stage 3 on `rRRgcJen0FO7ATXtAcqt`, text-only V2 | Only 수아 gendered; 윤재 empty (the chapter has 2 of 49 그녀 and 6 of 66 그는-forms) |
| Stage 3 on `rRRgcJen0FO7ATXtAcqt`, with glossary facts | 수아 female, 윤재 male, the other three empty; 0 transient terms in `traits`/`appearance`/`clothing` |

Sample: two new projects with the new glossary prompt, one novel, one SFW type. Below the §5.6 minimum of
three. Not measured: PropDesigner detect on real data (the PD does not use it), the card UI, a second
novel, the PD's own project. The paid fixture run was not done.
