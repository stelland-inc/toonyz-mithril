# Spec: The same place keeps one location number across a series

- **Issue:** #985 (part of #767)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-30 (amended 2026-11-06)

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
#986 (series picker) is closed, so every child can be checked on sandbox.

> **Amendment 2026-11-06 (Rafi): RC3 is the main pipeline; child 3 is re-scoped onto #984.**
> RC3 keys places on the glossary slug (`BG:` + `location_id`, copied by prompt 01), not on
> storyboard numbers, so a fix that only stabilises numbers does not reach it. Decisions:
> 1. **§5.3 is superseded by §5.6.** No name key inside the location registry and no frontend
>    `numberIds` read. Instead, #984's glossary-time rewrite is extended to places: a
>    single-variant LOCATION entity's slug is rewritten from a series **place registry** keyed on
>    its Korean name. RC3 then gets one ID per place across a series, and the slug-keyed numbers of
>    §5.1 (child 2) become series-stable as a side effect.
> 2. **Child 2's sandbox check is deferred**; `STORYBOARD_LOCATION_BINDING_ENABLED` stays OFF. RC3
>    does not use that path. Run it only if the old pipeline is used again.
> 3. **Own gate and doc for places**: `PLACE_REGISTRY_ENABLED` (default OFF),
>    `series/{id}/placeRegistry/map`; the location numbers doc is untouched.
> 4. The PD panel (§5.4) becomes one panel for both kinds with #984 (`kind` on the answers route),
>    still built only if the sandbox numbers call for it.

---

## 1. Summary

The registry (#769) exists so one place keeps one number, and so one set of plates, in every
episode of a series. It almost never gets the chance. The storyboard model numbers places itself,
and the registry ignores numbers. When it does see a place, it keys on an English slug that changes
every run.

What the code and the 2026-10-30 audit showed:

1. **Clips don't point at glossary places.** The template tells the model that `backgroundId` is
   `"{장소번호}-{앵글번호}"` with an integer place number it assigns itself
   (`app/prompts/storyboard.py:253-259`, `:285-286`). The injected glossary block says it *may*
   use the glossary IDs or its own numbering (`storyboard_generation.py:2118`). It picks its own
   numbering almost every time: 220 of 223 clip location numbers in 39 of 40 sandbox storyboards
   sit above the glossary's range.
2. **Model numbers are renumbered locally.** `_normalize_background_ids` gives the glossary IDs
   their numbers first (`:601-605`), then a model number that is already taken goes to the next free
   number (`:591-596`). The registry skips plain numbers (`firestore.py:3709`). On the one sandbox
   project in a series, the registry holds 1–5 and the clips use 6–12.
3. **Local numbers can collide with the series.** The local fallback picks the next number free *in
   this job* (`used_numbers` holds only this job's map, `:584`). Another episode may already own it
   in the registry. #769 B1-b closed that hole for conflict splits only.
4. **Conflict splits mint a key that can merge across projects.** `_fix_background_id_conflicts`
   turns a numeric `3-2` into `3__SPLIT1-2` (`:707`). The registry stores that as a slug
   (`_apply` skips only pure digits), so `3__SPLIT1` in another episode, which is a different room,
   gets the same number. This is harmless today only because the registry rarely runs.
5. **Slugs drift, names mostly don't.** 63 same-name cases across projects of an IP; identical
   slugs in 2. A name key joins all 63 by construction. Shared slugs between two different names
   (14) look like real same-place pairs; one name inside another (82) is mostly part-of
   (수완의 집 ⊃ 수완의 집 주방).
6. **One entity can hold several places.** 5 of 332 glossary entities have more than one variant,
   and some variants are different places (one 공항 holds `L_DA_NANG_AIRPORT` and
   `L_SEOUL_AIRPORT`; 튜토리얼 타워 holds six floors). The storyboard receives every variant as its
   own row with the entity's name (`idConverter.ts:123-131`).
7. **Cross-project plate reuse isn't built.** `getBackgroundsByLocationId` (`bgSheet.ts:90`) has
   no caller (#775). A series-stable number is the precondition for it, not a user-visible result
   on its own today.
8. **Batches and parts carry numbers forward.** Batches pass raw model numbers to the next batch
   (`_extract_continuation_context`, `:905`), and the merged result is normalized once. Parts pass
   the previous parts' saved, already-normalized numbers through `prev_part_context` and tell the
   model to start after the last one (`:2146`).

The design in one line: **number the glossary places from the registry before the model runs, show
the model those numbers, treat any other number as a new place, and key glossary places on their
Korean name.**

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Measure first | `CLAUDE.md`, memory: gates warn-only and measure-first | Child 1 is a paid probe on sandbox before any default changes. The panel (child 4) is built only if child 3's numbers justify it. |
| Prompt management | `guides/prompt-management.md`: version bump with every text change, lockfile CI guard | The new text goes in a sibling template with its own version; gate off = byte-identical prompt (§5.5). |
| Feature gates | New gates default OFF | Two gates, both default OFF (§5.5). |
| Data safety | Intent: a wrong merge is worse than a missed one; numbers only climb (#769) | Different names never join without a PD answer. Multi-variant entities never key on the name alone. New places never reuse a series number. |
| Security | No `firestore.rules`; registry writes are backend-only | The PD answer goes through a backend route behind `X-Internal-Secret` (§8). |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | Before the storyboard model runs, each glossary location row gets a number: from the registry when the job has a series, locally (1..N in glossary order) when it doesn't. | Unit tests |
| FR2 | With binding on, the prompt lists each glossary place with its number and tells the model to use that number for that place, and numbers from a stated start for a place not listed. | Prompt test; lockfile |
| FR3 | After generation, a clip's place number that is in the known set (glossary numbers plus the previous parts' numbers) is kept. Any other number is a new place. | Unit tests |
| FR4 | A new place gets a number that no other place in the series has used: reserved from the registry's `nextNumber` when the job has a series, the next number above every known number otherwise. Repeated use of one model number within a job maps to one new number. | Unit tests, concurrency test |
| FR5 | Conflict splits get a reserved number the same way, not a `__SPLIT` slug key. Not gated: this applies with binding off too (Q3). | Unit tests |
| FR6 | With the name key on, a glossary place whose entity has exactly one variant is looked up by its Korean name (whitespace removed), then by a PD-confirmed name alias, then by slug. An entity with several variants is looked up by slug only. | Unit tests |
| FR7 | Two different names never share a number unless a PD confirmed them. A shared slug alone never joins two different names. | Unit tests |
| FR8 | Existing registry numbers keep resolving: a slug already in the registry keeps its number, and the frontend can still turn a number into an `L_` ID for `matchedLocationId`. | Unit tests; `resolveLocationSlug` test |
| FR9 | Each storyboard job records how its clips were bound: clip places on glossary numbers, on previous-part numbers, new places, and splits. | Job-doc field test |
| FR10 | *(Child 4, conditional.)* In IdConverter, a project in a series shows which glossary places joined an earlier episode's place and which look like one (shared slug, different name). The PD answers "same place" or "different place". Unanswered means different. | Component tests |
| FR11 | *(Child 4, or child 5 if child 4 is not built.)* A "different place" answer on an exact-name join makes that name a new place for this project only. Required before the name key goes on in prod. | Unit tests |
| FR12 | Gate off: the storyboard prompt, the registry doc and the numbers are what they are today. | Byte-identical prompt test; unit tests |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No extra LLM call. The prompt grows by the number column only. |
| NFR2 | Registry updates stay transactional; a job that fails after reserving numbers only wastes them (they are never reused). |
| NFR3 | Projects already rendered keep their numbers and plates; nothing rewrites saved storyboards or background docs. |
| NFR4 | Trailer mode, image-to-video and video-to-video are untouched. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Template | Place number is an integer the model assigns; glossary IDs "우선 활용" | `app/prompts/storyboard.py:244-259`, `:285-286` |
| Glossary block | Lists `[id] name — description`; allows own numbering | `storyboard_generation.py:2098-2119` |
| Continuation | Previous parts' `{location: prompt}`; "start after last number" | `:2129-2152`, `:905-937` |
| Allocation | After generation, over glossary IDs + clip keys | `:1564-1568`, `:1612-1616` |
| Normalization | Glossary IDs first, then clip keys; taken number → next free in job | `:554-619` |
| Conflict split | Mints `<loc>__SPLIT<n>` slug | `:649-732` |
| Duplicate merge | Exact `backgroundPrompt` match, majority vote | `:735-` |
| Registry | `slugs`, `aliases`, `rawVariants`, `nextNumber`; skips digits | `firestore.py:3642-3844` |
| Rename aliases | From glossary diffs within one project | `firestore.py:3342-3362` |
| Frontend read | Number → slug → `L_` ID, for `matchedLocationId` | `locationRegistry.ts:47-61`, `useLocationRegistry.ts` |
| Location rows | One per variant, entity name repeated | `idConverter.ts:120-131` |
| Reuse lookup | No caller | `bgSheet.ts:90` (#775) |

---

## 5. Design

### 5.1 Number the glossary places first

A new pure step builds the place list before the model call:

```python
@dataclass
class BoundPlace:
    glossary_id: str      # variant id, e.g. "L_SUWAN_HOUSE_PRESENT"
    name: str             # entity name, e.g. "수완의 집"
    single_variant: bool  # entity has exactly one variant
    number: int
```

- **With a series:** `LocationRegistryService.bind_places(series_id, project_id, rows)` resolves
  every row in one transaction (§5.3) and returns the numbers. This replaces the post-generation
  `allocate` call when binding is on.
- **Without a series:** numbers 1..N in glossary order, the same numbers today's normalization
  gives the glossary IDs.
- `single_variant` comes from counting rows per name in `detected_locations`. A name on several
  rows is a multi-variant entity.

The batched path binds once, before the first batch, so every batch sees the same list.

### 5.2 What the model sees and what happens after

**Prompt (binding on).** The glossary block becomes a numbered table and the rule is one sentence:

```
[ID 컨버터 장소 목록 — 장소번호 고정]
  3  수완의 집 (L_SUWAN_HOUSE_PRESENT) — 수완이 나루에 돌아와 지내는 오래된 단독 주택
  7  나루 파출소 (L_NARU_POLICE_BOX) — …
목록의 장소는 반드시 위 장소번호를 사용하십시오. 목록에 없는 새 장소만 {first_new}번부터 번호를 매기십시오.
```

- `first_new` is one above the highest known number (glossary plus previous parts), so the model's
  new numbers never look like a known place.
- The template's step 2 ("backgroundId 사전 할당") and field 3 keep their structure; the sibling
  template replaces "ID 컨버터 목록이 제공된 경우 해당 ID를 우선 활용합니다" with "목록의 장소번호를
  그대로 사용합니다", and drops the "번호 체계를 적용할 수 있습니다" option from the block.
- Previous parts' places stay in the continuation block, already as series numbers.

**After generation** (`_bind_clip_numbers`, pure, runs where normalization runs today):

1. Known set = glossary numbers ∪ previous-part numbers.
2. A clip place number in the known set is kept.
3. A glossary ID written as the place (`L_X-3`) maps to that ID's number. The model may still do
   this; it costs nothing to accept.
4. Anything else is a new place. Each distinct model value gets one new number (FR4).
5. Conflict splits (§1 item 4) run before this step and produce new places, not slugs (FR5).
6. `_merge_duplicate_background_locations` runs after, as today. Its majority vote already prefers
   the consistent variant number.

**New numbers.** `LocationRegistryService.reserve(series_id, count) -> list[int]` bumps
`nextNumber` in a transaction and records nothing else. A reserved number has no slug, so
`resolveLocationSlug` returns null for it, which is the honest answer: the place is not in the
glossary (#770's `matchedLocationUnresolved` path). Without a series, new numbers continue above the
highest known number.

A rerun of the same storyboard reserves fresh numbers for its new places. A model's "9" in one run
and "9" in the next are not known to be the same room, so reusing the earlier number could put an
old plate on a different place.

### 5.3 Registry keyed on the Korean name — *superseded by §5.6 (2026-11-06)*

New fields on `series/{seriesId}/locationRegistry/map`, all optional:

```
names:        { "수완의집": 3 }                 # name key -> number
nameAliases:  { "이수완의집": "수완의집" }        # PD-confirmed, append-only
nameSplits:   { "<projectId>": ["카페"] }       # PD said "different place" for this project
numberIds:    { "3": "L_SUWAN_HOUSE_PRESENT" }   # first glossary id per number, for the frontend
nameOrigins:  { "수완의집": "<projectId>" }      # which project first used the name (panel copy)
```

`bind_places` per row:

| Row | Lookup | On miss |
|---|---|---|
| Single variant, name not split for this project | `names[alias(name)]`, then `slugs[normalize(slug)]` | New number; write `names`, `slugs`, `numberIds` |
| Single variant, name split for this project | `slugs` only | New number; write `slugs`, `numberIds` (not `names`) |
| Multi-variant entity | `slugs` only (today's rule) | New number; write `slugs`, `numberIds` |

- **A slug hit on a single-variant row also writes `names`,** so the first run under the new key
  carries the old numbers forward. A slug already mapped to a *different* number than the name hit
  is left alone and logged; the name wins for this row.
- **A name hit writes the row's slug** to `slugs` and `rawVariants` when that slug is unmapped, so
  `resolveLocationSlug` keeps working. The frontend reads `numberIds` first, then falls back to
  today's slug inversion (FR8).
- A shared slug between two *different* names never joins them (FR7). It only produces a suggestion
  for the panel.

Gate off: `bind_places` is not called; `allocate` runs as today and never touches the new fields.

### 5.4 PD review panel (child 4, built only if child 3 justifies it)

In the IdConverter glossary view, for a project in a series whose registry exists:

- **Joined by name:** "수완의 집 → 장소 #3 (earlier episode)". Action: "different place" (FR11).
- **Looks like one place:** a glossary name with no registry match whose slug key matches a
  registered place with another name. "식당 — same as 현지 식당 (#5)?" Actions: "same place" (writes
  `nameAliases`), "different place" (no write; hides the suggestion).
- One name inside another is **not** offered (82 pairs on sandbox, mostly part-of).
- Nothing blocks the next step. Unanswered = different place. Answers after the storyboard has run
  apply to the next storyboard run only; the panel says so.
- Writes go through `POST /api/v1/location-registry/{series_id}/answers` (backend, transactional,
  append-only aliases as in #771), proxied by `/api/location-registry/answers`.
- All copy as `t()` keys, Korean first.

Whether this panel should also carry #984's character merges is left to #984's spec; the route
takes a `kind` so it can.

### 5.6 Place IDs at the glossary step (2026-11-06, replaces §5.3)

Built on #984's `app/core/character_registry.py` with `kind="location"`, called from
`process_glossary_analysis` after #984's character call and before `update_glossary`, fail open.

| Rule | Places | Why |
|---|---|---|
| Which entities | `type == LOCATION` with exactly one variant | One entry can hold different places (공항 = `L_DA_NANG_AIRPORT` + `L_SEOUL_AIRPORT`; 튜토리얼 타워 = six floors) |
| Name key | Korean `name`, NFC, no spaces/`·` (same as #984), and a possessive `의` ending a word before a space is dropped (`유라의 대표실` = `유라 대표실`); nouns that end in 의 (회의, 강의, ...) are kept | §4 finding 5: names drift far less than slugs (63/63 vs 2/63). The possessive rule was added 2026-11-10 after the step-11 sandbox run, where the same office came back as both spellings |
| What is rewritten | The whole slug after `L_` (no suffix split; `_PRESENT` kept as written) | A place has no age variants; `_PRESENT` removal stays out of scope |
| Hit / miss | Hit → registry slug; miss → register the model's slug, unique per series | Same as #984 |
| Containment | Never joined, never a candidate | §4 finding 5: 82 pairs, mostly part-of (수완의 집 ⊃ 수완의 집 주방) |
| PD answers | `nameAliases` / `nameSplits` read from the start; written only by the shared panel (§5.4) | FR10, FR11 |
| Seeding | From the series' existing glossaries, oldest first, once | As #984 D9 |

Gate `PLACE_REGISTRY_ENABLED` (default OFF). Doc `series/{id}/placeRegistry/map`. Report on the glossary
job as `place_registry_report`. FR6–FR8 are met by the glossary holding stable slugs: the registry's
`slugs` map and `resolveLocationSlug` keep working unchanged.

### 5.5 Gates and prompts

| Gate | Default | Controls |
|---|---|---|
| `STORYBOARD_LOCATION_BINDING_ENABLED` | OFF | §5.1, §5.2: pre-numbering, sibling template, `_bind_clip_numbers`, reserved new numbers and splits |
| ~~`LOCATION_REGISTRY_NAME_KEY_ENABLED`~~ | — | Dropped with §5.3 (2026-11-06). |
| `PLACE_REGISTRY_ENABLED` | OFF | §5.6: place slug rewrite at the glossary step. Independent of binding. |

- Sibling template `storyboard_free_form_location_bound` (backend bare version `v1`), registered in
  `ALL_PROMPT_TEMPLATES`, then `python -m scripts.prompts lock`. The glossary block text moves into
  `app/prompts/storyboard.py` with it, so the lockfile covers it.
- Binding on without the name key gives series-stable numbers keyed on slugs, which is #769 as
  designed, plus clips that actually use them. The name key is the second step.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| `series/{id}/locationRegistry/map` | None (§5.3 fields dropped 2026-11-06) | Unchanged |
| `series/{id}/placeRegistry/map` (new, §5.6) | `names`, `nameAliases`, `nameSplits`, `nameOrigins` | Missing = seeded on first use |
| Glossary job doc | `place_registry_report` (§5.6) | Missing = gate off |
| Storyboard job doc | `location_binding` stats (FR9) | Missing = job ran with binding off |
| Storyboard clips | No shape change; numbers come from §5.2 | Saved storyboards untouched |
| `public/translations.csv` | `location_review_*` keys (child 4 only) | — |

No migration. The first storyboard run of a series with the name key on fills `names` from the
slugs it hits.

## 7. Deploy order

Backend only for children 1–3. Each gate is flipped on sandbox first, measured, then prod. Child 4
adds a frontend panel and proxy after the backend route. Turning binding on for a series that
already has saved storyboards doesn't change them; the next storyboard run of a part uses the
registry numbers, and its backgrounds may be regenerated under the new numbers. PD should know
before the gate goes on in prod (C2).

## 8. Security

- The registry stays backend-written. The panel's answers go through the frontend proxy, which
  checks the session and project access as other orchestrator proxies do, then the backend route
  with `X-Internal-Secret`.
- The route checks that the project belongs to the series before writing, and only appends
  (`nameAliases`) or adds a project-scoped split; it can't renumber or delete.
- The audit and probe scripts are read-only apart from the probe's storyboard jobs, which run on
  sandbox only.

## 9. Testing

| Layer | Tests |
|---|---|
| Pure helpers | Pre-numbering without a series; `_bind_clip_numbers` keeps known, maps `L_` IDs, makes new places, one model value → one number; splits become new places; previous-part numbers count as known |
| Registry | `bind_places` lookup order table (§5.3); slug hit fills `names`; name hit fills free slug; slug conflict logged; multi-variant never by name; `nameSplits` per project; `reserve` climbs and never reuses; concurrent `bind_places` and `reserve` (parallel submits) |
| Prompt | Gate off byte-identical; gate on lists numbers and `first_new`; lockfile check |
| Frontend | `resolveLocationSlug` prefers `numberIds`, falls back to slug inversion; panel (child 4) |
| Audit | `audit_location_names.py` extended with a "clips on glossary numbers" count (FR9 stats, or the saved-number proxy for old jobs) |
| Guards | `pytest`, the backend prompt lockfile guard, `npx tsc --noEmit`, `npm run test`, `npm run lint` exit code |

## 10. Delivery plan (child issues, one at a time)

1. **Probe.** On sandbox, rerun the storyboard on about 6 projects across 3 IP groups with the
   sibling template and pre-numbering hard-wired in a probe script (no deploy). Count clip places on
   glossary numbers (baseline 3/223) and look at new-place numbers. Paid; budget in Q4. Decides
   whether the prompt change works before anything ships.
2. **Bind clips to numbered places** (gate 1). §5.1, §5.2, `reserve`, FR9 stats, plus the split fix
   ungated (FR5). Ships with slug keys, so it is #769 working as designed.
   *Status 2026-11-06: child 1 done (GO, arm B 50–59%); child 2 code committed, its sandbox check
   deferred with the gate OFF (amendment).*
3. **Place IDs at the glossary step** (`PLACE_REGISTRY_ENABLED`), re-scoped 2026-11-06: §5.6, on
   #984's core and after #984's glossary wiring. Sandbox check: two new RC3 projects in one series
   from the same source (can share #984's), IdConverter + one RC3 run each; count same-ID places in
   glossaries and story packs, and wrong merges.
4. **PD review panel** (decided after child 3, Q2; one panel with #984, `kind` on the route). Only if child 3 leaves enough shared-slug pairs
   and exact-name joins PD needs to see. Otherwise close it with the numbers.
5. **Prod flip** of `PLACE_REGISTRY_ENABLED` (binding only if the old pipeline is used again), after child 3's sandbox numbers and a PD heads-up. The name key goes
   on in prod only with a "different place" undo in place (FR11, C1). If child 4 is not built, this
   child adds a minimal undo: the joined-by-name list and its "different place" action, without the
   shared-slug suggestions.

---

## 11. Concerns and policy conflicts

**C1. An exact name joins automatically (accepted, Q1).** This spec joins the exact same Korean name
(single-variant entities only) without asking. Asking for every one would put about 9 questions per
IP group in front of the PD on sandbox numbers (63 cases, 7 groups), nearly all "yes", and a run of
yes-questions gets rubber-stamped, so the rare different place would slip through anyway. Most of
the paired descriptions that were checked read as the same place (one, 카페, is ambiguous). The
guard is the "different place" undo before the storyboard runs. The intent's outcome was amended to
match (2026-10-30). On sandbox (child 3) there is no undo yet, and wrong merges are checked by hand
from the review list; prod needs the undo (child 5).

**C2. Turning binding on renumbers the next run.** A series whose earlier parts were numbered
locally gets registry numbers on its next storyboard run. Plates generated under the old numbers
stay on the old storyboard; the new storyboard's backgrounds are new docs. That is the intended
direction but costs plate regeneration once per project.

**C3. The model may still ignore the numbers.** Child 1 measures it. If the share is low, the fallback
is to ask for the glossary ID as the place key (`L_X-3`), which the binding step already accepts.

**C4. New places never join the series.** A place the glossary doesn't list gets a fresh number in
every project, as today. Upserting model-invented places back into the glossary is #767's B1-c, out
of scope.

**C5. The latent split bug ships ungated.** `__SPLIT` slugs reach the registry for jobs in a series,
and now that #986 sends `seriesId` they can merge two rooms across projects. FR5 is fixed in child 2
without a gate (Q3). It changes numbers only for split clips in jobs that have a series, all of which
are new since #986.

**C6. Variant granularity drifts.** One run lists 다낭 (the city), another 다낭 공항. A name key can't
fix granularity; those stay two places unless the PD links them.

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | ~~Exact same Korean name across projects of a series: join automatically, or offer it as a suggestion?~~ Join automatically with a "different place" undo before the storyboard, 2026-10-30 (C1). Prod needs the undo. | Product owner |
| Q2 | ~~Build the PD panel (child 4), or decide after child 3's numbers?~~ Decide after child 3, 2026-10-30. | Product owner / Rafi |
| Q3 | ~~Fix the `__SPLIT` key ungated in child 2 (C5)?~~ Yes, 2026-10-30. FR5 is ungated. | Rafi |
| Q4 | ~~Budget for the child 1 probe?~~ Approved, 2026-10-30: about 12 storyboard runs on sandbox (6 projects, binding on and off). | Rafi |

All answered 2026-10-30. Next step: `plan.md`, then child 1.
