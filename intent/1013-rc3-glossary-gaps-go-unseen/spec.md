# Spec: RC3 shows the script characters and places the glossary missed

- **Issue:** #1013 (child of #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-06

Sandbox only, behind the RC3 kill-switch (`NEXT_PUBLIC_RC3_ENABLED`). Frontend only. No backend,
prompt, schema, Firestore field or gate changes.

---

## 1. Summary

One pure function works out, for a run, which IDs the script uses that are not in the project's
glossary. The sheets step marks those rows with a "not in glossary" badge. The script step lists the
same IDs, by name, in an amber note under the check errors. Both read the stored story pack and
script and today's glossary; nothing is written.

## 2. Facts (from code, 2026-11-06)

1. Sheet rows come from `scriptRefs` (`Rc3Script/utils/sheets.ts:137`): characters = every beat
   `actor_refs` ID, places = every scene `location_ref`, items = IDs found through
   `sourceItemRefs` for the paragraphs the beats cite. `buildRc3SheetRows` (`:181`) turns each into a
   row. These are exactly the "IDs the script uses" in the intent.
2. `glossaryIndex` (`sheets.ts:94`) already maps every glossary variant ID to its entity name. A row
   label falls back to the story-pack `display_name` (characters) or the raw ID (places) when the
   glossary has no entry (`:205`, `:222`).
3. **Reached items are always glossary IDs.** `sourceItemRefs` is built by
   `item_refs_by_paragraph` (`rc3_script.py:72`), which only matches glossary `ITEM` IDs, and
   unreached item rows are taken from the glossary itself (`sheets.ts:236`). An item row can be
   off-glossary only if the glossary changed after the run.
4. Story-pack places have no `display_name`; only `location_id`, `facts`, `source_refs`
   (`story.schema.json`). Entities have `display_name` and `facts`.
5. The sheets step already loads the glossary (`useRc3Sheets.ts:150`, `getIdConverter`). The script
   page (`Rc3Script/index.tsx`, `RunDetail.tsx`) does not.
6. `getIdConverter` reads one Firestore doc (`services/firestore/idConverter.ts:19`). It can be large
   on long novels (up to the 1 MiB doc limit, #895).
7. Check errors render as a red block in `RunDetail.tsx:117`, only when `run.views` exists. An amber
   warn badge already exists for #1010 (`Rc3LanguageFlag`, `components/Rc3Reading.tsx:94`).
8. The sheet row header is `label` + mono `id` (`Rc3SheetsStep.tsx:129`), followed by the #1010
   language flag.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Accepted by Rafi 2026-11-06 as recommended.* | | |
| D1 | One rule | New pure `glossaryGaps({ script, storyPack, glossary, sourceItemRefs })` in `utils/sheets.ts`: runs `scriptRefs`, returns `{ kind, id, name, facts }[]` for every ID not in `glossaryIndex`, in sheet-row order. `buildRc3SheetRows` sets a new `inGlossary: boolean` on each row from the same index. | Intent: one set shown in two places. Fact 1: same refs the rows use, so the list and the badges cannot disagree. |
| D2 | Which IDs | Characters, places and items from `scriptRefs`. No story-pack-only IDs. | Intent Q3. Items kept for the glossary-changed case (fact 3), so in practice only characters and places show. |
| D3 | No glossary | IdConverter doc missing, or glossary empty or unreadable → `glossaryGaps` returns `[]` and every row has `inGlossary: true`. No message. | Without a glossary every ID would be flagged: noise, not a gap. RC3 runs always start after IdConverter (stage order), so this is a broken-project case. |
| D4 | Name shown | Characters: story-pack `display_name`, else the ID. Places: the first sentence of story-pack `facts` (fact 4), else the ID. The ID always follows in small mono text. | Intent: name first. Places have no name field. |
| D5 | Script step | Amber section below the check errors, shown when `run.script` exists and `glossaryGaps` is non-empty. Heading with counts ("In the script, not in the glossary: 2 characters, 1 place"), one line per entry: name, ID, facts (one line, truncated). Read-only. | Intent Q1. Amber, not red: warn-only. Shown before approval so the PD sees it at the script step. |
| D6 | Script step glossary read | `Rc3Script/index.tsx` reads the glossary once per page mount with `getIdConverter(currentProjectId)` and passes it to `RunDetail`. A failed read logs and acts as D3. Not refetched on run switch. | Fact 5/6: one read, not one per run. Same freshness as the sheets step (read on mount). |
| D7 | Sheets step | Rows with `inGlossary === false` get an amber "not in glossary" badge after the language flag, with a hover hint ("The script uses this, but the glossary has no entry. Add it to the glossary in IdConverter, or draw its sheet here."). No other row change. | Intent Q1. Fact 8: existing header slot; same visual as `Rc3LanguageFlag` (fact 7). |
| D8 | i18n | New keys in `public/translations.csv` (ko first, en), regenerated module, `t()` only. Plural counts use `interpolate` like `rc3_script_source_part`. | `mithril/no-raw-hangul`; CLAUDE.md i18n rule. |
| D9 | Approval and downstream | Unchanged. `checkErrors`, approval, direction, storyboard, video do not read the new field. | Intent: warn and view only. |

## 4. Requirements

- R1. On run `1bbaa7c8` (project `X4NtOFTyOMlDFSefcvmX`), the list is exactly `E_DOCTOR_01` (의사) and
  `L_DOCTOR_OFFICE_01`; `E_SANGWOO_01` (story pack only) is not listed.
- R2. On run `c49d029e` (`mJAIrIoSgLEMrrXw3yvl`): `E_IGNIS_PRESENT` and `C_MCD_GUARDS_PRESENT`.
  On run `9eac4edd` (same project): nothing, although its story pack has 4 off-glossary IDs, all
  lore-only.
- R3. On the 11 sandbox runs together: the 6 script-used IDs from the intent baseline and no others.
- R4. A sheet row whose ID is in the glossary never has the badge; one whose ID is listed in R1–R2
  always has it, on the run whose script is shown.
- R5. Approval, the approve button state and every downstream step behave exactly as before.
- R6. A project with no IdConverter doc shows no list and no badges, and the page does not error.

## 5. Risks and proof

- **Risk: glossary regenerated after a run** marks a reused ID as missing. Accepted in the intent
  (Q2). It shows as a normal entry; the PD sees the current state.
- **Risk: large glossary read on the script page** (fact 6). One read per mount, the same doc the
  sheets step already reads. If it proves slow, a later change can share the read; not designed here.
- **Risk: a non-character in `actor_refs`** (e.g. `C_ASCENSIO_FACTION`, a faction) shows as a
  character entry. That is how the sheets step already treats it (fact 1); the entry tells the PD
  the truth about the row.

Proof:

1. Unit (`utils/sheets.test.ts`): `glossaryGaps` with fixtures shaped like R1/R2 (script-used vs
   story-pack-only IDs, a place without `display_name`); empty and missing glossary (D3); item from
   `sourceItemRefs` absent from a changed glossary (D2); `inGlossary` on `buildRc3SheetRows` rows
   matches `glossaryGaps` for the same input (D1).
2. Component: `RunDetail.test.tsx` shows the amber section with counts and names when gaps exist,
   nothing when none, and the approve button unchanged (R5); `Rc3Steps.test.tsx` shows the badge
   only on `inGlossary: false` rows (R4).
3. `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code), `npm run i18n:generate -- --check`.
4. Sandbox, free: open runs `1bbaa7c8`, `c49d029e`, `9eac4edd` on both steps and compare with R1–R2;
   R3 by rerunning the scratch audit's script-used split against what the pages show.

## 6. Open questions

Answered 2026-11-06 (Rafi):

1. D4: places show the first sentence of `facts` as their name, ID in small text after it.
2. D5: the script-step section is always open, never collapsed (baseline max is 2 entries per run).

None open.
