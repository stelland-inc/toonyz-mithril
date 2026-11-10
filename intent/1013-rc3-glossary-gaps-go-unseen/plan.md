# Plan: RC3 shows the script characters and places the glossary missed

Source: intent/1013-rc3-glossary-gaps-go-unseen/intent.md, spec.md (885acf16, accepted)
Issue: #1013
Status: accepted
Date: 2026-11-06

## Context

The IdConverter glossary misses some characters and places in a source text. RC3 prompt 01 then gives
them its own IDs, the script uses them, and the stage 41 sheets step shows them as ordinary rows.
The PD cannot see the gap. Sandbox 2026-11-06: 6 such IDs are used by scripts across 11 runs
(의사, 수아의 어머니, 이그니스…); another 11 are lore-only story-pack IDs that must NOT be shown.
Outcome: one pure rule, shown as an amber list on the script step and an amber badge on sheet rows.
Frontend only, warn and view only, computed on load from today's glossary. No backend, prompt,
schema, Firestore field or gate change (sandbox already behind `NEXT_PUBLIC_RC3_ENABLED`).

## Files that change

Frontend only (all under `src/components/Mithril/Rc3Script/` unless noted).

| File | Change | Req |
|------|--------|-----|
| `utils/sheets.ts` | add `Rc3GlossaryGap` type + pure `glossaryGaps()`; `inGlossary` on `Rc3SheetRow`, set in `buildRc3SheetRows` from the same `glossaryIndex` | R1–R4, R6 |
| `utils/sheets.test.ts` | `glossaryGaps` + `inGlossary` cases | R1–R4, R6 |
| `hooks/useRc3Glossary.ts` (new) | read `getIdConverter(projectId)` once per projectId, return `glossary \| null`; failed read → `null` + `console.error` | R6 |
| `hooks/useRc3Glossary.test.ts` (new) | loads, null on missing/failed, refetch on project change only | R6 |
| `components/GlossaryGaps.tsx` (new) | amber section: heading with counts, one line per gap (name, mono ID, one-line facts) | R1, R2, R5 |
| `components/RunDetail.tsx` | new optional prop `glossary`; render `<GlossaryGaps>` below the check-errors block when `run.script` and gaps non-empty | R1, R2, R5 |
| `components/RunDetail.test.tsx` | section shown/hidden; approve button unchanged | R5 |
| `index.tsx` | `useRc3Glossary(currentProjectId)`, pass `glossary` to `RunDetail` | R1, R2 |
| `index.test.tsx` | mock `../services/firestore/idConverter` (`getIdConverter`) | — |
| `steps/Rc3SheetsStep.tsx` | amber "not in glossary" badge (with hint) after `Rc3LanguageFlag` when `row.inGlossary === false` | R4 |
| `steps/Rc3Steps.test.tsx` | badge only on `inGlossary: false` rows | R4 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | new keys (below), ko first | — |

Reused, not rewritten: `scriptRefs`, `glossaryIndex`, `storyPackIndex` (`utils/sheets.ts`),
`getIdConverter` (`services/firestore/idConverter.ts:19`), `interpolate` (`@/lib/i18n`), the amber
style of `Rc3LanguageFlag` (`components/Rc3Reading.tsx:94`). `useRc3Sheets.ts` already reads the
glossary for rows and needs no change (rows gain `inGlossary` via `buildRc3SheetRows`).

New i18n keys: `rc3_glossary_gaps_title` ("In the script, not in the glossary"),
`rc3_glossary_gaps_counts` ("{characters} characters, {places} places, {items} items" — rendered
only for non-zero parts, so three keys `rc3_glossary_gaps_characters|places|items` with `{n}`),
`rc3_glossary_gaps_hint` ("These get sheets but have no glossary entry."),
`rc3_sheets_not_in_glossary` (badge), `rc3_sheets_not_in_glossary_hint` (hover text from spec D7).

## Order of work

Each step one commit, tree green: `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code),
and `npm run i18n:generate -- --check` on steps that touch the CSV.

1. **Pure rule** in `utils/sheets.ts` (R1–R4, R6; spec D1–D4). `glossaryGaps({ script, storyPack,
   glossary, sourceItemRefs }): Rc3GlossaryGap[]` with `{ kind, id, name, facts }`, in sheet-row
   order (characters, places, items). Empty/missing glossary → `[]` (D3). Name: entity
   `display_name` → ID; place: first sentence of `facts` (split on `.`, `。`, `!`, `?`, newline;
   trimmed) → ID (D4). `buildRc3SheetRows` sets `inGlossary` per row: `true` when the glossary is
   empty (D3), else `glossaryIndex.has(id)`. Done when: `sheets.test.ts` covers fixtures shaped like
   run `1bbaa7c8` (E_DOCTOR_01 + L_DOCTOR_OFFICE_01 listed, story-pack-only E_SANGWOO_01 not), run
   `9eac4edd` (4 lore-only IDs → `[]`), a place without `display_name`, missing glossary, an item
   from `sourceItemRefs` absent from a changed glossary, and `inGlossary` agreeing with
   `glossaryGaps` on the same input. Existing sheets tests unchanged.
2. **i18n keys** (D8). Add the keys to `public/translations.csv` (ko + en), run
   `npm run i18n:generate`. Done when: `i18n:check` and `i18n:generate -- --check` pass.
3. **Glossary hook** `hooks/useRc3Glossary.ts` (R6; D6). `useEffect` on `projectId`: null id →
   `null`; `getIdConverter` → `doc?.glossary ?? null`; catch → `console.error`, `null`. Cancel stale
   result on project change. Done when: `useRc3Glossary.test.ts` passes (load, missing doc, rejected
   read, project switch refetches, run switch does not exist as an input).
4. **Script step** (R1, R2, R5; D5, D6). `components/GlossaryGaps.tsx` renders nothing for `[]`;
   otherwise amber `<section>` (`bg-amber-50`/`text-amber-800` + dark variants) with title, counts,
   hint, and `<ul>` of `name` + mono `id` + truncated `facts`. `RunDetail` gets `glossary?:
   IdConverterEntity[] | null` and renders it below the check errors inside the `run.views` block
   when `run.script` exists, computing `glossaryGaps` with `useMemo`. `index.tsx` calls
   `useRc3Glossary(currentProjectId)` and passes `glossary`. Mock `getIdConverter` in
   `index.test.tsx`. Done when: `RunDetail.test.tsx` shows the section with names and counts for a
   run with gaps, nothing for none or `glossary` null, and the approve button state identical in
   both; `index.test.tsx` green.
5. **Sheets step badge** (R4; D7). In `Rc3SheetsStep.tsx` header (`:129` area), after
   `Rc3LanguageFlag`, render an amber pill `t('rc3_sheets_not_in_glossary')` with `title` =
   hint, `data-testid="row-glossary-flag-${row.id}"`, only when `row.inGlossary === false`. Done
   when: `Rc3Steps.test.tsx` shows the badge on an `inGlossary: false` row and not on others (fixture
   `sheetRow` gains `inGlossary: true`).
6. **Sandbox check** (R1–R3; free, read-only; needs `npm run dev:sandbox` or the sandbox deploy —
   push only on your go). Open project `X4NtOFTyOMlDFSefcvmX` run `1bbaa7c8` and project
   `mJAIrIoSgLEMrrXw3yvl` runs `c49d029e`, `9eac4edd` on `rc3-script` and `rc3-sheets`. Done when:
   lists and badges match R1–R2, and the scratch audit's script-used split (6 IDs over 11 runs)
   matches what the pages show (R3). Record the result in `plan.md`.

   **Result 2026-11-10 (steps 1–5 committed: 01396c19, f8311d2a, bfa40a7a; sandbox deployed by Rafi).**
   - Data check (read-only, sandbox `toonyz-mithril-sandbox`, 11 runs all still present): the rule
     recomputed in Python against each project's current glossary gives 6 distinct script-used IDs and
     0 extra, matching the R3 threshold. `1bbaa7c8`: `E_DOCTOR_01`, `L_DOCTOR_OFFICE_01`; `c49d029e`:
     `E_IGNIS_PRESENT`, `C_MCD_GUARDS_PRESENT`; `b0453a74`: `C_SUAS_MOTHER_UNNAMED`; `3e42fad7`:
     `C_ASCENSIO_FACTION`; `9eac4edd` and the other 5 runs: none. Item gaps unchecked (assumed
     `sourceItemRefs` shape); none appeared.
   - UI (Rafi, sandbox, 2026-11-10): R1 confirmed on `1bbaa7c8` (1 character 의사 `E_DOCTOR_01`, 1 place
     `L_DOCTOR_OFFICE_01`; `E_SANGWOO_01` not shown). R2 confirmed on `c49d029e` (2 characters:
     `E_IGNIS_PRESENT`, `C_MCD_GUARDS_PRESENT`). `9eac4edd`: no box (lore-only case). R4 confirmed on
     `rc3-sheets` for `c49d029e`: the "Not in glossary" badge is on the Ignis and guards rows only (the
     separate "Korean in prompt" badge also shows on Korean-named rows, expected). Cosmetic fix found
     and shipped in 553397f1: a place's facts line repeated its name; the deployed sandbox still has the
     old version until the next deploy.
   - Not viewed in the UI: `b0453a74`, `3e42fad7` and the 5 runs expected empty; R3's "exactly 6 over 11
     runs" rests on the data check above plus the three runs seen. R5/R6 by unit tests only.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Step 4 (riskiest): extra glossary read on the script page** | The IdConverter doc can be near 1 MiB on long novels (#895); the page did not read it before | One read per project mount via the hook, not per run; same doc the sheets step reads. If slow, sharing the read is a later change |
| `inGlossary` default on old callers/fixtures | A missing field reading as falsy would badge every row | Field is always set by `buildRc3SheetRows`; badge checks `=== false`, so `undefined` never shows it |
| Glossary regenerated after a run | A reused ID shows as missing | Accepted in intent Q2 |
| Faction/non-person in `actor_refs` (`C_ASCENSIO_FACTION`) | Listed as a character | Same as how the sheet row already treats it (spec risk) |
| First-sentence split on Korean facts | Odd cut on facts with no sentence end | Fallback to the whole line, truncated by CSS (`truncate`) |

## Rejected alternatives

- **Backend writes the list on the run doc** — freezes it to the glossary at run time; old runs get
  nothing; intent Q2 chose on load.
- **Put gaps in `checkErrors`** — blocks approval; intent says warn only.
- **Show every off-glossary story-pack ID** — 11 of 17 are lore; buries the 6 that matter (intent Q3).
- **Read the glossary inside `RunDetail`** — refetches on every run switch; the page-level hook
  reads once.
- **Reuse `useRc3Sheets` on the script page** — loads props and backgrounds too; far more than the
  glossary is needed.

## Proof

- R1, R2: `utils/sheets.test.ts` fixtures shaped like `1bbaa7c8`, `c49d029e`, `9eac4edd`; sandbox
  step 6 on the real runs.
- R3: sandbox step 6 vs the scratch audit (baseline 6 script-used of 17 off-glossary, 11 runs;
  threshold: exactly 6, 0 extra).
- R4: `steps/Rc3Steps.test.tsx`; `sheets.test.ts` `inGlossary` agreement case.
- R5: `components/RunDetail.test.tsx` approve button unchanged; no change to `checkErrors`, approval
  or downstream code (diff shows none).
- R6: `sheets.test.ts` missing-glossary case; `hooks/useRc3Glossary.test.ts` missing/failed read.
- Always: `npx tsc --noEmit`, `npm run test`, `npm run lint` exit 0, `npm run i18n:generate -- --check`.

## Out of scope

Carried from the intent: improving IdConverter detection; adding/linking glossary entries from RC3
pages; stabilising the model-picked ID; prompt 01 changes; #984/#985 drift; dismissing an entry;
lore-only IDs. Deferred by this plan: sharing one glossary read between the script and sheets steps.
