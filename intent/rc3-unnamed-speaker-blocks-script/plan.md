# Plan: A line with no known speaker becomes a narration beat in the RC3 script

Source: intent/rc3-unnamed-speaker-blocks-script/intent.md, spec.md
Issue: folded into #1013 (RC3 test lane, epic #979)
Status: accepted (Rafi, 2026-11-12; spec D1–D11 accepted with it)
Date: 2026-11-12

## Context

When a line's speaker isn't in the run's entity list (here a doctor, sandbox run `OFfO2U7z…/7c9d5589`, beat
`S04_B06`), prompt 02 writes a dialogue beat with `actor_refs: []`. `check_script` raises
`DIALOGUE_SPEAKER_COUNT`, direction is refused, and the PD has no way out. Baseline: 3 of 4 sandbox runs on this
chapter. Chosen fix (spec, shape A): a deterministic repair in `app/core/rc3_script.py` turns such a beat into an
`action` beat (`visual`, text kept in `“…”`) before the check runs, records what it changed on the run doc, and
the run detail shows a quiet note. No prompt, package, schema or gate change. Sandbox only, behind `RC3_ENABLED`.

## Files that change

Backend:

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_script.py` | new pure `repair_unnamed_speakers(script) -> (script, repairs)`: D1 selection, D2 field changes, D3 quoting; returns a deep copy and `[{beatId, kind, delivery, text}]` (originals, script order) | R1, R2, R3, R4, R5 |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py:186` | `script, repairs = rc3_script.repair_unnamed_speakers(script_reply["payload"])` before `run_check_script`; add `"unnamedSpeakerRepairs": repairs` to the `ready` update | R1, R2, R4 |
| `mithril-backend/tests/test_rc3_script_core.py` | repair unit tests | R1–R5 |
| `mithril-backend/tests/test_rc3_script_handler.py` | handler stores repaired script + record | R1, R2, R4 |
| `mithril-backend/tests/test_rc3_script_route.py` | edit and reset-beat on a repaired beat | R7 |

Frontend:

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` (`Rc3Run`, ~line 3433) | `unnamedSpeakerRepairs?: { beatId: string; kind: string; delivery: string; text: string }[]` with doc comment ("absent on older runs") | R6 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | key `rc3_script_unnamed_speaker_repaired`: KO `화자가 없는 대사를 내레이션으로 표시했습니다: {beats}`, EN `Lines with no known speaker shown as narration: {beats}`; regenerate | R6 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` (~line 148, above `<GlossaryGaps>`) | amber note via `interpolate(t(...), { beats })` when the list is non-empty | R6 |
| `src/components/Mithril/Rc3Script/components/RunDetail.test.tsx` | note shown / hidden | R6 |

Scratch (not committed): `<scratchpad>/probe_repair.py`, read-only Firestore probe (R8).

## Order of work

1. **Offline proof first (R8).** Read-only scratch script (pattern of the earlier `find_s04_b06.py`: sandbox env
   from `Downloads/sandbox-env`, guarded credential load) with a local copy of the repair logic, run on the three
   stored error scripts. Done when: each gives `run_check_script == []`, the death-notice text is present, and the
   count of repaired beats with a matching entity is 0. If any check stays red, stop and revise the spec.
2. **Core repair (R1–R5).** Add `repair_unnamed_speakers` next to `renderable_script`; reuse its "dialogue with no
   actor_refs" test, widened to blank-string refs (D1). Quote rule: wrap in `“…”` unless text starts with `“`, `"`
   or `「` (D3). Unit tests on the `script` fixture: `B2` `actor_refs: []` as `spoken` and as `voiceover` →
   repaired, record holds originals, `run_check_script` clean; unknown-actor and two-actor `B2` untouched with
   errors intact (R3); other beats equal (R4); already-quoted text not re-quoted (R5); clean script → `[]` + equal
   copy. Done when: `pytest tests/test_rc3_script_core.py` green.
3. **Handler (R1, R2, R4).** Call the repair on the validated payload, then run check, refs and views on the
   repaired script; store `unnamedSpeakerRepairs`. Blocked replies untouched (D11). Handler tests: empty-speaker
   reply → `checkErrors == []`, one repair entry, `views.scriptDigest == contracts.digest(stored script)`;
   clean reply → `unnamedSpeakerRepairs == []`. Done when: `pytest -k rc3` green.
4. **Route (R7).** No code change expected (D9). Tests: text edit and `reset="beat"` on a repaired beat return
   200 and keep `kind: "action"`. Done when: `pytest tests/test_rc3_script_route.py` green.
5. **Frontend (R6).** Type field, CSV row (Korean first), `npm run i18n:generate`, note in `RunDetail`, tests.
   Done when: `npx vitest run src/components/Mithril/Rc3Script`, `npx tsc --noEmit`,
   `npm run i18n:generate -- --check` and `npm run lint` all exit 0.
6. **Sandbox (paid, needs go-ahead).** Re-run the script stage on the `OFfO2U7z…` source. Done when:
   `checkErrors` empty, note names the death-notice beat, direction starts.

Steps 2–5 can be one commit or one per step; each leaves the tree green. Update `plan.md` in the same commit if
anything departs from this.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 3 ordering.** Check, refs or views computed on the unrepaired payload | Run would still save with the error, or digest mismatch breaks approval | Rebind `script` once right after the repair; handler test asserts digest over stored script |
| Model ignored a registered speaker; repair hides it | Line misattributed to "nobody" | D5 originals + D7 note; step 1 counts it (baseline 0) |
| Repair widens beyond empty speakers | Silently rewrites legit dialogue | D1 is exact; R3 tests the unknown and two-actor cases stay errors |
| `modelScript` reset expectations | PD expects reset to the model's raw dialogue | Fact 7: reset returns to the repaired beat; raw reply in S3. R7 test pins it |
| i18n generated file stale | CI guard fails | `i18n:generate -- --check` in step 5 |

## Rejected alternatives

- Built-in "Unnamed speaker" entity (E): about 8 touch points across stages 40–44, incl. the sheets Create
  entries writing a bad prop doc. Rafi: too complicated.
- Prompt 02 rule (C): package change, new runs only, still needs A as a safety net.
- "Make it narration" button (B): PD still hits the error first; deferred unless old runs need it.
- Off-screen voice (D): deferred; line is silent today anyway.
- Repair inside the edit route too: D9, the repair is a one-time step on the model reply.

## Proof

- R1, R2, R3, R4, R5: `mithril-backend/tests/test_rc3_script_core.py` (step 2); R1, R2, R4 also
  `tests/test_rc3_script_handler.py` (step 3).
- R6: `src/components/Mithril/Rc3Script/components/RunDetail.test.tsx`; `npm run i18n:generate -- --check`.
- R7: `mithril-backend/tests/test_rc3_script_route.py`.
- R8: step 1 probe. Baseline 3/3 error scripts red → target 3/3 clean, line present 3/3, matching-entity count 0.
- Package untouched: `tests/test_rc3_package.py` (SHA256SUMS) stays green; `git status app/prompts/rc3` empty.
- Lint: `npm run lint` exit code 0.
- Measurement after ship (step 6 + later probe set): runs saving with `DIALOGUE_SPEAKER_COUNT` → 0, line present
  in every run.

## Out of scope

- Voicing the line; a glossary-editing UI; IdConverter changes; prompt changes.
- Repairing old runs (re-run the script stage; no backfill, no button).
- Filing a separate GitHub issue: folded into #1013 instead.
