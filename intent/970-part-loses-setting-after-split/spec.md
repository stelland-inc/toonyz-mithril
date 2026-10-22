# Spec: Every scene's place comes from the source

- **Issue:** #970
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-22

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
Phase 0 (baseline) gates the rest.

---

## 1. Summary

A user reported that "the scene in front of Suwan's house became a gallery." The intent reproduced it
on sandbox project `noK2wo54HnGMAfqTWnXA`. Part 2 starts in the middle of a scene Part 1 placed in
Suwan's yard, names no place for 15 lines, and the model wrote `"조용한 갤러리 혹은 전시회 공간."`.
The same Part 2 tags Taeseob's own kitchen as `L_SUWAN_KITCHEN`.

Reading further for this spec found six things that shape the design:

1. **Stage 35 has no structured place.** A scene's place exists only as free text, in clip
   `backgroundContext`. The `location` fields are an enum (`indoor`/`outdoor`/`vehicle`/`mixed`,
   `prompts/story_adaptation.py:94,176`). No code can tell whether "gallery" is a place in the source.
2. **The invented place reaches the background.** Storyboard translation mode tells the model to keep
   "the physical space described in `backgroundContext` ... verbatim" in `backgroundPrompt`
   (`prompts/storyboard_clip_spec.py:231`). Enrichment copied it into `atmosphere` too
   ("...갤러리 공간"). A wrong place at stage 35 becomes a wrong background sheet.
3. **The previous part's place can be read without a model call.** Location tags (`L_...`) stay in the
   split text, and the split is already loaded for the out-of-part check (`_load_other_parts`,
   `story_adaptation_generation.py:1067`). The last `L_` tag in Part 1 is `L_SUWAN_YARD`, the right
   answer. This reads the **split text**, not Part 1's adaptation, so it works whatever order parts run
   in, one at a time or chained (`_continue_part_chain`, `:1311`).
4. **Mid-scene starts are by design.** StorySplitter cuts at cliffhanger sentences
   (`core/story_splitter.py:1-18`), so the fix must live after the split, not in it.
5. **The tagger cannot leave a place untagged.** The tag-only prompt says "ONLY use IDs that already
   exist in the glossary ... Never invent a new ID" (`prompts/id_converter.py:313`) and has no location
   rule. The glossary prompt gives one location example and no rule on granularity or owner
   (`:99,119-120`). With three locations and no kitchen for Taeseob, `L_SUWAN_KITCHEN` was the
   nearest ID.
6. **Stage 35 already shows part-seam warnings.** `PartSeamSummary` (#952) lists problems at the join
   between two parts, and `OutOfPartBadge` (#951) marks a scene. The new warnings go into both.
   `saveStoryAdaptation` rewrites the part doc with `setDoc`, so every new backend field needs a
   carry-forward resolver or a director edit drops it (`services/firestore/storyAdaptation.ts:466-509`).

This spec:

1. measures the problem first, read-only, plus one small paid rerun of the repro on the current prompt (§5.1)
2. gives each part the place it starts in, derived from the split text (§5.2)
3. adds a structured `placeId` per scene to the Story Adaptation output, with a rule to stay in the
   carried place until the text names another, behind a gate (§5.3)
4. flags a scene whose place isn't in the source, at stage 35, before storyboard approval, and lets the
   PD pick the right place (§5.4)
5. stops the tagger from putting a scene in another character's place, behind a gate (§5.5)
6. turns the gates on in sandbox, measures, then prod (§5.6)

### Decisions (2026-10-22)

| Decision | Effect on this spec |
|---|---|
| Q1: warn only; approval is not blocked when a scene has no place. | §5.4 badge and tooltip only; the #901 approval gate is unchanged. C2 stays open as a known gap. |
| Q3: the carried place shows as a quiet line in the part header whenever it applies. | §5.4 `CarriedPlaceNote`, neutral styling, outside the amber `PartSeamSummary`. |
| Q4: the glossary place rule goes only into a sibling of the #968 source-facts template. | §5.5 one new glossary template; it applies only with both `ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED` and `ID_CONVERTER_PLACE_TAGS_ENABLED` ON. |
| Planning: the place picker lives in the scene header row (`ScriptTable`, existing `onUpdateScene`), not `SceneDetailPanel`, whose `onSave` saves clips only. | §5.4 updated. |

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | **No written security policy** in the repo or in any available skill. Controls in code: `X-Internal-Secret` proxy auth, the Mithril session cookie, client-SDK Firestore access. The `security-review` skill reviews a branch's pending changes; it can't review a spec. | §8 applies the controls this change touches. `/security-review` is scheduled on the §5.4 PR (new client write). See C1, C11. |
| UX standards | **No written UX standard.** Enforced: `guides/i18n.md` (typed `t()`, `ko` + `en`, `mithril/no-raw-hangul`). Skill: `frontend-design` (loaded for this spec). | i18n is mandatory. From `frontend-design`: name things as users do ("Place", not `placeId`); say what went wrong and what to do next; plain verbs, sentence case; meaning never carried by color alone. Its "distinctive visual identity" brief does not apply to two warnings inside existing panels (C1). |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`, `.claude/skills/plan`. Team practice: measure first, new gates default OFF, deterministic checks, QA warn-only, one child issue at a time. | Followed throughout. Conflicts in C5, C6. |
| Precedent | `intent/969-.../spec.md` (structure, gating of a section inside one template), #951/#952 (seam and out-of-part UI), #968 (sibling IdConverter template). | Reused. |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | For every part after the first, the backend derives the **carried place**: the last location ID in the previous part's split text, with its glossary name. No model call. None when the previous part has no location tag. | Unit tests on the pure function; audit M1 |
| FR2 | *(Gated.)* The Story Adaptation prompt tells the model the carried place, and that the part's opening stays in it until the text names another place. Animation and trailer modes both. | Prompt render test, gate ON and OFF |
| FR3 | *(Gated.)* Each adapted scene carries `placeId`: a location ID from this part's text or the carried place, or null when neither fits. The handler stamps `placeSource`: `text`, `carried`, `outside` (an ID the source doesn't support) or `none`. The model is never asked to invent a place name. | Schema test; handler unit test |
| FR4 | Clip `backgroundContext` for a scene with a `placeId` describes that place. With the gate ON, the prompt says so. | Prompt render test; hand-check in §5.6 |
| FR5 | Stage 35 shows, before approval: (a) on the part-seam notice, which place a part was treated as starting in and why; (b) on each scene whose `placeSource` is `outside` or `none`, a badge saying so. | Component tests |
| FR6 | A PD can set or change a scene's place from the scene header row in the script table, choosing from this part's places and the carried place. The badge reflects the edit immediately. | Component test; contract test on the save path |
| FR7 | *(Gated.)* The tagger uses a location ID only for the exact place the text puts the scene in. A room in a place with no glossary entry of its own gets the owner's broader location if there is one (`L_TAESEOB_HOUSE`), and otherwise stays untagged. It never uses another character's place. | Prompt render test; hand-check M4 |
| FR8 | Director edits keep the new part-doc fields (`placeContext`), the same way `orderLint` and `hookCheck` survive (`storyAdaptation.ts:257-275`). | Contract test |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | New behavior behind gates, default OFF: `STORY_ADAPTATION_PLACE_CONTINUITY_ENABLED` (FR2-FR4) and `ID_CONVERTER_PLACE_TAGS_ENABLED` (FR7). With both OFF, prompts and saved docs are byte-identical to today, except the version bumps in C5. FR1's `placeContext` is written in both states (advisory, like `coverage` in #909). |
| NFR2 | No new LLM call. One extra Firestore read per adaptation job (the IdConverter glossary), cached with the existing original-text read. Story Adaptation latency must not regress beyond noise against the 110s mean baseline. |
| NFR3 | Old docs load: a missing `placeId` or `placeContext` shows no badge and no seam line. No migration, no backfill. |
| NFR4 | All new UI copy goes through `t()`, with `ko` and `en` in `public/translations.csv`, then `npm run i18n:generate`. |
| NFR5 | Every changed prompt gets a version bump and a lockfile entry (§6). |
| NFR6 | Warn-only. No job fails or regenerates because of a place check (#684). |
| NFR7 | Text-to-video types only: `text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`. Image-to-video adaptations and deprecated anime-bg variants are left alone. |
| NFR8 | No source text, glossary name or client data in logs. Logs carry IDs, counts and ratios. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Split | Cuts after cliffhanger sentences, chosen to balance events per part; part text is a slice of the tagged text. | `core/story_splitter.py:1-18`; `workers/handlers/story_splitter_generation.py:514-521,975-986` |
| Part input | Story Adaptation gets only its own part's text. Other parts are loaded only for the out-of-part check, after generation. | `story_adaptation_generation.py:1067-1125,1385-1488` |
| Parts run order | "Generate all parts" chains part N+1 when part N completes; a user can also run one part alone. | `_continue_part_chain`, `:1311` |
| Setting fields | Scene `environment.location` and clip `location` are enums. The place itself is free-text clip `background_context`, optional. | `prompts/story_adaptation.py:91-98,172-188,784,917`; `:724` |
| Downstream | Storyboard clip spec prints `BG context:`; translation mode keeps that space verbatim in `backgroundPrompt`. Background IDs can reuse `L_` codes as a consistency key. | `prompts/storyboard_clip_spec.py:197-198,231`; `storyboard_generation.py:550-615` |
| Location registry | Series-scoped `L_` slug to number registry for background sheets. | `services/firestore.py:3617`; `src/.../locationRegistry.ts` |
| Tagger | Tag-only prompt `id_converter_chunk_tag_only` **v1**, ON by default (#887). No location rule; never invent an ID. | `prompts/id_converter.py:296-343` |
| Glossary | `id_converter_glossary` **v1**, plus gated `id_converter_glossary_source_facts` **v2** (#968). One location example, no granularity rule. | `prompts/id_converter.py:94-141,180-221` |
| Main prompt | `story_adaptation` **v19**. Gated sections (open questions, shots) live in the one template and are hashed via `_hash_extra`. | `prompts/story_adaptation.py:1338-1357`; schema builder `:218` |
| Stage 35 UI | `PartSeamSummary` (amber `role="alert"` notice, seams touching the part on screen), `OutOfPartBadge`, `backgroundContext` editable in `ClipRow` and `SceneDetailPanel`. | `StoryAdaptation/components/*.tsx`; `utils/partSeams.ts` |
| Save path | `saveStoryAdaptation` does `setDoc` (full rewrite); per-field resolvers carry backend reports forward for the same `jobId`. | `services/firestore/storyAdaptation.ts:466-509` |

### Repro facts (sandbox, 2026-10-22, read-only)

| | |
|---|---|
| Project | `noK2wo54HnGMAfqTWnXA`, 2 parts, `story_adaptation@v18` |
| Part 1 | Last location tag `L_SUWAN_YARD`, 18 lines before the end; ends on "내가 그린 거거든" |
| Part 2 | First location tag on line 15 (`L_TAESEOB_HOUSE`); scene 2 clip 1 `backgroundContext` "조용한 갤러리 혹은 전시회 공간." |
| Glossary | Three locations: `L_SUWAN_KITCHEN` (수완의 집 주방), `L_SUWAN_YARD` (수완의 집 마당), `L_TAESEOB_HOUSE` (태섭의 집) |
| Tagging | Original line 150 "주방" (Taeseob's house) tagged `L_SUWAN_KITCHEN` |
| Not involved | No RAG examples; global context `modern_romance` / `monochrome`; "갤러리" in no source text |

Prevalence is unknown: this is one project.

---

## 5. Design

### 5.1 Phase 0: Baseline

**Read-only audit**, `mithril-backend/scripts/audit_adaptation_places.py`, in the style of
`audit_adaptation_order.py` (`--env-file`, `--days`, `--project-id`, `--csv`, UTF-8 console guard).
Reads completed text-to-video `story_adaptation` jobs, their split and the IdConverter glossary.
Writes nothing.

| # | Measure | How |
|---|---|---|
| M1 | Parts that start without a place | Share of parts after the first with no location tag in their first 15% of text; with how many have a carried place available (FR1) |
| M2 | Invented places | Hand-check: 30 scenes from parts counted in M1 and 30 from other parts. For each, is the place in `backgroundContext` stated in or carried from the source? The script prints the IDs and fields to check; the reader marks them. |
| M3 | Untagged projects | Share of projects whose split text has no location tags (FR1 does nothing for them) |
| M4 | Wrong-owner tags | Hand-check: 40 location tags sampled across projects, each with ±1 sentence of tagged and original text. Correct / wrong owner / too broad / too narrow. |
| M5 | Latency | `llm_span` p50 for the main call, from the existing perf log, for §5.6 comparison |

**Paid repro check:** rerun Part 2 of the repro project on the current `story_adaptation@v19`
three times (the model runs at temperature 1.0). Sandbox only, about 2 minutes and one main call per run.
Confirms the bug still happens on the current prompt.

**Exit criterion:** counts and the rerun result posted on #970. They set the §5.6 thresholds.
If M1 × M2 says invented places are rare outside this project, stop after §5.4's display and
re-scope (Q5).

### 5.2 Phase 1a: Carried place (backend, always on)

**Pure function**, `app/core/place_continuity.py` (new):

```python
def carried_place(previous_part_text: str) -> str | None:
    """Last location ID (`L_...`) in the previous part's text, or None."""

def part_place_ids(part_text: str) -> list[str]:
    """Location IDs in this part's text, in order of first appearance."""

def classify_place(place_id: str | None, part_ids: list[str], carried: str | None) -> str:
    """"text" | "carried" | "outside" | "none" (FR3)."""
```

- Reuse `_GLOSSARY_ID` from `core/original_dialogue.py` (ID glued to a Korean particle,
  `L_SUWAN_YARD까지`), restricted to the `L_` prefix.
- Part 1 has no previous part: `carried = None`.

**Handler** (`story_adaptation_generation.py`): before building the prompt, load the split once
(reuse `_load_other_parts`, today called only after generation) and the glossary location names
(IdConverter doc `glossary`, `type == "LOCATION"`). Read the IdConverter doc once and share it with
`load_original_text`. Persist on the part doc:

```json
"placeContext": {
  "carriedPlaceId": "L_SUWAN_YARD",
  "carriedFromPart": 0,
  "partPlaceIds": ["L_SUWAN_KITCHEN", "L_TAESEOB_HOUSE"],
  "placeNames": {"L_SUWAN_YARD": "수완의 집 마당", "L_SUWAN_KITCHEN": "수완의 집 주방", "L_TAESEOB_HOUSE": "태섭의 집"}
}
```

Written whatever the gate says. Fail-open: any load error gives `placeContext: null` and the job runs
as today.

### 5.3 Phase 1b: Place in the adaptation (backend, gated)

Gate: `STORY_ADAPTATION_PLACE_CONTINUITY_ENABLED`, default OFF. With it ON:

**Prompt** (`story_adaptation` v19 → **v20**, both builders): a gated section after the source text.

> 이 파트 앞부분의 장소: 이 파트는 장소를 말하지 않고 시작할 수 있습니다. 직전 파트의 마지막 장소는
> L_SUWAN_YARD (수완의 집 마당)입니다. 원작이 다른 장소를 말하기 전까지의 씬은 이 장소에서 이어집니다.
> 각 씬의 place_id에는 이 파트 본문에 나오는 L_ 장소 ID 또는 위 장소를 쓰세요. 맞는 장소가 없으면 비워
> 두세요. 원작에 없는 장소(예: 미술관, 카페)를 지어내지 마세요. backgroundContext는 place_id의 장소를
> 묘사해야 합니다.

- No carried place (Part 1, untagged split): the first sentence and the carried-place line are left out;
  the rest stays.
- The rendered section is a module constant listed in `_hash_extra` (the #910 rule). With the gate OFF
  the rendered prompt is byte-identical to v19.

**Schema**: `build_story_adaptation_schema` gains a `place_continuity_enabled` flag that adds scene
property `place_id: STRING` (optional), the same way `_OPEN_QUESTION_SCENE_PROPS` are added
(`prompts/story_adaptation.py:218-243`). Gate OFF returns today's schema object.

**Merge**: `_to_camel_case_result` maps `place_id` to scene `placeId`; the handler then stamps
`placeSource` with `classify_place`. An ID that isn't a location (`C_...`) or isn't in the glossary
becomes `outside`, kept as written so the PD sees it. No retry, no rewrite (NFR6).

**Models**: `AdaptedScene` (`models/job.py:1553`) and TS `AdaptedScene` gain optional
`placeId`, `placeSource`.

### 5.4 Phase 2: Show and fix at stage 35 (frontend)

Built from stored data. The badge is computed in the browser from the current scenes and
`placeContext`, so a PD's fix clears it at once.

**Carried-place note (Q3).** A new `CarriedPlaceNote` renders a quiet, neutral line in the part
header, beside `PartSeamSummary`, whenever the part's `placeContext.carriedPlaceId` is set. It is
information, not a problem: it isn't amber, has no `role="alert"`, and `seamHasProblem` is unchanged.

**Scene badge.** Next to `OutOfPartBadge` in `AdaptationOverview` and `ScriptTable`:

| State | Badge | Tooltip (`title` and accessible name) |
|---|---|---|
| `outside` | ko "원작에 없는 장소" / en "Place not in source" | en "This scene is set in {place}, which this part doesn't name and didn't carry over from Part {n}. Check the place before approving." |
| `none` | ko "장소 없음" / en "No place set" | en "The source names no place for this scene. Choose one, or the storyboard will make one up." |
| `text`, `carried` | none | — |

Seam copy: en "Part {to} starts without naming a place. It continues in {place}, the last place in
Part {from}." The `ko` text is authored first in the CSV, per `guides/i18n.md`.

**Fix.** The scene header row in `ScriptTable` gets a "Place" select (`ScenePlaceControl`, in the
`DirectionGoalPatternControl` style): this part's places, then the carried place, then "Not set".
Choosing writes `placeId` and `placeSource` through the existing `onUpdateScene` and
`saveStoryAdaptation`. It doesn't rewrite `backgroundContext`; the PD edits that in the clip row or
`SceneDetailPanel` as today. (`SceneDetailPanel`'s `onSave` saves clips only, so the scene field
doesn't go there.)

**Save path (FR8).** Add `resolvePlaceContext`, the same shape as `resolveHookCheck`.

**UX rules applied** (`frontend-design` copy rules, existing idiom):

- reuse the amber badge and notice classes as they are; no new color or motion
- meaning is in the text, not only the amber color
- the tooltip says what to do next
- `role="alert"` only on the seam notice, as today; badges are plain text
- the select is a native control, so it keeps keyboard focus and a label
- no all-caps; sentence case

### 5.5 Phase 3: Tag places to their own location (IdConverter, gated)

Gate: `ID_CONVERTER_PLACE_TAGS_ENABLED`, default OFF.

- **Tagger:** sibling template `id_converter_chunk_tag_only_places` **v1** (the #968 pattern; the live
  `id_converter_chunk_tag_only` v1 stays byte-identical). It adds a LOCATION section to the ID
  replacement rules:
  - Use a location ID only for the exact place the text puts the scene in.
  - A room or part of a place that has no glossary entry of its own takes the owner's broader
    location ID if one exists, else stays as written.
  - Never use a location that belongs to a different character or building.
  - Example: 태섭의 집 주방 → `L_TAESEOB_HOUSE`, never `L_SUWAN_KITCHEN`.
- **Glossary (Q4):** a LOCATION granularity rule (one entity per physical place a scene happens in,
  owner-qualified: 수완의 집 주방 / 태섭의 집 주방), in **one** sibling of the #968 template,
  `id_converter_glossary_source_facts_places` v1. It applies only when both the source-facts gate and
  this gate are ON. Source facts run only on a project's first conversion
  (`id_converter_generation.py:223`), and so does this rule.
- **QA:** a warn-only item in `core/id_converter_qa.py`: location entities whose name doesn't say
  whose place it is, when two characters' homes appear. A heuristic, reported, never repaired.

New projects only. Existing projects keep their tags until re-converted (C7).

### 5.6 Phase 4: Sandbox ON, measure, then prod

1. Turn both gates ON in sandbox.
2. Rerun the repro project end to end (IdConverter, split, adaptation): Part 2 scene 2 is in
   `L_SUWAN_YARD`, and line 150 is tagged `L_TAESEOB_HOUSE` or untagged.
3. Five new sandbox projects with 2+ parts. Re-measure M1-M5.

**Pass:** the invented-place share (M2) falls against the baseline by an amount set after Phase 0;
`outside` is under 5% of scenes; latency (M5) within noise; no wrong-owner tags in the M4 re-sample
for the new projects. Then prod, and re-measure two weeks after.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| Stage 35 part doc `projects/{pid}/storyAdaptation/data/parts/part_{i}` | `placeContext` (§5.2) | Missing = no seam line |
| Adapted scene (part doc, job result) | `placeId?`, `placeSource?` | Missing = no badge |
| `models/job.py` `AdaptedScene` / TS `AdaptedScene`, `StoryAdaptationDocument` | optional fields above | — |
| `config.py` | `story_adaptation_place_continuity_enabled`, `id_converter_place_tags_enabled` (both `False`) | — |
| `mithril-backend/prompts.lock.json` | `story_adaptation` v20; new `id_converter_chunk_tag_only_places` v1, `id_converter_glossary_source_facts_places` v1 | — |
| `public/translations.csv` + generated module | about 7 keys (§5.4) | — |

Size: under 1 KB per part doc (place names of a part's locations). No migration, no backfill.

## 7. Deploy order

1. Backend 1a (pure functions, `placeContext` write). Safe alone: nothing reads it.
2. Backend 1b (prompt v20, schema, merge, gate OFF).
3. Frontend 2 (types, seam line, badge, select, resolver). Shows nothing until docs carry the fields.
4. Backend 3 (IdConverter siblings, QA item, gate OFF).
5. §5.6 gates in sandbox, then prod. Backend env only.

## 8. Security

- **No new route, endpoint, job type, provider or secret.** All backend work runs in existing Taskiq
  handlers.
- **Prompt injection.** Place names come from the user's own upload, through the glossary, into their
  own project's prompt. The tagged text already carries the same material. `placeId` is validated
  against the glossary on merge; anything else is kept as `outside` and shown, never acted on.
- **Regex.** The `L_` pattern is the existing anchored `_GLOSSARY_ID`, no nested quantifiers. Linear.
- **Rendering.** Place names render as React text nodes, through `interpolate` and `t()`. No
  `dangerouslySetInnerHTML`.
- **New client write (FR6).** The select writes `placeId`/`placeSource` into the part doc the client
  already writes through `saveStoryAdaptation`. It widens nothing. Firestore security rules aren't in
  this repo (`firebase.json` only), so I can't verify that part docs are writable only by project
  members. This is the same gap as #967, #968 and #969. Run `/security-review` on the §5.4 PR.
- **Logs (NFR8).** IDs and counts only, as the existing coverage and order logs do.
- **Client data in the audit.** Sandbox holds client novels. The audit prints IDs, counts and the
  fields a reader must hand-check, to the console only. Hand-check output stays out of the repo.
  Prod reads use read-only credentials.
- **Data from the intent's investigation (C11).** The 2026-10-22 investigation saved the repro
  project's full source, parts, glossary and job results under the session scratchpad
  (`.../scratchpad/nok2`). It's client text outside Firestore and should be deleted once the spec is
  accepted.

## 9. Testing

| Layer | Tests |
|---|---|
| Backend unit | `test_place_continuity.py`: last tag with a particle glued on; no tag → None; order of first appearance; classify: text / carried / outside (a `C_` ID, an unknown `L_`) / none |
| Backend unit | `test_story_adaptation_prompt`: gate OFF renders byte-identical to v19 fixtures; gate ON with and without a carried place; trailer builder too |
| Backend unit | schema builder: gate OFF returns the same object; ON adds `place_id` only |
| Backend unit | handler: `placeContext` written with the gate OFF; null on load failure; `placeSource` stamped |
| Backend unit | IdConverter siblings render the location section; the live templates unchanged; QA item warns on the repro glossary |
| Prompt guards | Backend lockfile and version guard (CI-blocking) |
| Frontend unit | `partSeams.test.ts`: carried-place seam; old docs without `placeContext` |
| Component | Scene badge for `outside`/`none`, none for `text`/`carried`; select lists part places + carried + "Not set"; badge clears after a pick |
| Contract | `saveStoryAdaptation` keeps `placeContext` for the same `jobId`, drops it for a new job |
| i18n | `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul`; `npm run lint` reported by exit code |
| Measurement | §5.1 baseline; §5.6 repro + 5 sandbox projects; prod two weeks after the flip |

## 10. Delivery plan (child issues, one at a time)

1. **Baseline + repro rerun** (§5.1). Gates the rest.
2. **Carried place record** (§5.2).
3. **Place in the adaptation** (§5.3), gate OFF.
4. **Stage 35 badge, seam line, place select** (§5.4).
5. **Place tags** (§5.5), gate OFF.
6. **Sandbox ON, measure, prod** (§5.6).

---

## 11. Concerns and policy conflicts

**C1. No written security policy or UX standard to conform to.** None is in the repo (`guides/` covers
i18n, CI, prompts, character consistency, seeding, the GPU eval gate, competitor notes), and no available
skill holds one. `security-review` reviews diffs, not specs. `frontend-design` is an aesthetic-direction
brief for new pages; its "distinctive identity" direction contradicts the repo rule that new code reads
like the code around it. **Resolution:** the existing amber idiom wins, and the skill's copy and
accessibility rules are applied (§5.4). If written policies exist elsewhere, review this spec against
them before §5.4 ships.

**C2. "Say so instead of inventing" vs. the storyboard contract.** The intent wants the output to say
when the source names no place. The storyboard must give every clip a numeric `backgroundId` and never
`NONE` (`prompts/storyboard.py:140`), and translation mode builds the background from
`backgroundContext`. So a `none` scene still gets a place, invented one stage later. This spec can make
the gap **visible** at stage 35 (badge, select) but can't make it reach the storyboard as "unknown"
without changing the storyboard contract, which the intent puts out of scope. **Needs a PD decision
(Q1):** must the PD pick a place before approving (#901 gate), or is a storyboard-invented place
acceptable when the source is silent?

**C3. The carried place is a heuristic.** The last `L_` tag in the previous part is where the scene
is only if the text was there, not just mentioning it ("L_HOSPITAL에 가야 했다"), and only if no time
skip opens the new part. This is why it's a prompt hint with a "until the text names another place"
rule, labelled on screen, never a hard constraint and never written into `backgroundContext` by code.
M2 after §5.6 measures how often it's wrong.

**C4. The check covers the structured place, not the free text.** `placeSource` judges `placeId`.
A scene could carry `placeId: L_SUWAN_YARD` and still say "gallery" in `backgroundContext`. The prompt
asks for agreement (FR4), but no deterministic check can compare a Korean description to a place name
reliably. Options: accept it (the §5.6 hand-check measures it), add a warn-only judge later, or have
the storyboard read the place name from `placeId` (C9). The spec takes the first.

**C5. Gating against the prompt lockfile.**
- The `story_adaptation` gated section follows the shipped pattern: one template, the section in
  `_hash_extra`, a version bump to v20 even though the gate-OFF output is unchanged. CI requires the
  bump; it doesn't change behavior.
- IdConverter follows #968: sibling templates, so the live prompts stay byte-identical. But #968's gate
  already selects between two glossary templates. Adding a place rule to both makes **four** glossary
  variants (v1, source-facts, and each with places). **Resolved (Q4):** the place rule goes only in the
  source-facts sibling, so there are three glossary variants. The cost: the glossary half of the place
  fix ships only with #968's rollout, and only on a project's first conversion. The tagger half
  (`id_converter_chunk_tag_only_places`) doesn't depend on #968.

**C6. The eval rule.** `guides/prompt-management.md` and `ci-policy.md` want an eval for wording
changes. No eval exists for stage 35 settings or for tagging. The §5.1 audit and hand-checks before
and after on sandbox are the stand-in. That would be the **fourth knowing waiver** (after
`id_converter_chunk` v2, #968 and #969). Record it on #970 so it isn't read as precedent (Q6).

**C7. "New projects only" leaves the repro project's tags wrong.** The intent's constraint means
existing projects keep `L_SUWAN_KITCHEN` on Taeseob's kitchen until re-converted, and re-converting
re-tags the whole novel and invalidates downstream stages. §5.4's select lets a PD fix the scene place
at stage 35 without re-converting. The tag itself stays wrong.

**C8. The tagger rule trades wrong tags for missing tags.** Leaving a place untagged (FR7) is safer
than a wrong owner. But an untagged place gives §5.2 nothing to carry and the storyboard no `L_`
consistency key. M4 must count untagged places as well as wrong ones.

**C9. The storyboard is the next place this could break, and it's out of scope.** Even with a correct
`placeId`, the storyboard reads only `backgroundContext`. Passing `Place: L_SUWAN_YARD (수완의 집 마당)`
into the clip spec would tie backgrounds to the source and the location registry. It touches
"background sheet generation and matching", which the intent excludes. Not in this spec; a follow-up
if §5.6 shows the free text still drifts (Q2).

**C10. One project of evidence.** The design rests on one reproduced case. Phase 0 can show the
problem is rare, in which case only §5.2 and §5.4 are worth shipping (Q5).

**C11. Client data and a credential outside a secret store.** The repro work read sandbox client
data with a service-account file kept in a Downloads folder (with the owner's permission) and saved the
repro project's text in session scratch space. Move the key to the team's secret storage and consider
rotation; delete the scratch copy (§8). The spec doesn't depend on either.

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | ~~When the source names no place, must the PD pick one before approving stage 35 (C2)?~~ Warn only, 2026-10-22. | PD |
| Q2 | Should a follow-up pass `placeId` into the storyboard clip spec, though the intent excludes background matching (C9)? | Rafi / PD |
| Q3 | ~~Show the carried place only next to a seam problem, or always in the part header?~~ Always, quiet line, 2026-10-22. | PD |
| Q4 | ~~Place rule in both glossary templates or only the source-facts sibling (C5)?~~ Source-facts sibling only, 2026-10-22. | Rafi |
| Q5 | If Phase 0 shows invented places are rare, ship only §5.2 + §5.4 (C10)? | Rafi |
| Q6 | Record the eval waiver on #970 (C6)? | Rafi |
| Q7 | Glossary granularity: one location per room a scene happens in (수완의 집 주방 / 태섭의 집 주방), or one per building (intent open question)? FR7's fallback works with either. | PD |

Next step: child 1 (baseline) from [plan.md](plan.md).
