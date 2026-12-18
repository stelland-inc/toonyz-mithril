# Plan: The PD writes must-have points, and 02 keeps them

Source: intent/1147-rc3-must-have-points-cannot-be-written/intent.md, spec.md
Issue: #1147
Status: draft
Date: 2026-12-16

Base branch: `sandbox`. No code from #1143 is needed.

## Files that change

| File | Change | Req |
|---|---|---|
| `mithril-backend/app/prompts/rc3_must_have.py` (new) | `MUST_HAVE_RULE` | R2 |
| `mithril-backend/app/prompts/rc3_templates.py`, `registry.py` | Two variants of 02 (with and without canon), and a function that picks one | R1–R3 |
| `mithril-backend/prompts.lock.json` | Entries for the variants and their English versions | R3 |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py` | Pick the variant when the contract that applies has points | R1, R2 |
| `mithril-backend/app/core/rc3_fidelity.py` | Paragraphs in `candidates`; a function that lists invalid points; 50 paragraphs | R5, R7, R8 |
| `mithril-backend/app/api/routes/rc3_fidelity.py` | Refuse invalid points with 422 | R7 |
| `src/components/Mithril/Rc3Script/components/FidelityContractPanel.tsx` | Two lists, editor, paragraph picker, voice-over note | R4–R6, R8–R10 |
| `public/translations.csv`, then `npm run i18n:generate` | New page text | R11 |
| `mithril-backend/scripts/rc3_must_have_trial.py` (new) | The trial | — |
| Tests beside each | | R1–R11 |

Not changed: the package's `.txt` prompts, the schemas, 01, the Next.js route and the stored shape.

## Steps

Tests first. Each step leaves the tests green. One commit per step.

1. **Rule and templates.**
   Done when: R2 and R3 pass, and so do the two prompt-guard tests that CI runs.
2. **Script trial, before any page work.** Copy what is needed from the #1143 trial scripts: loading the part, the spending
   ledger, resume and blind scripts. Leave out the earlier-parts code. Add the count of new spoken lines.
   Checked on the saved scripts: it finds new lines in all five K scripts and none in A, V and L.
   Done when: a dry run with a fake model writes every file and makes 50 calls.
3. **Run the trial.** Agree the budget first. A Korean reader marks the scripts.
   Done when: the result is in `trial.md` in this folder, without story text.

   Part 4 can run first (N1, W1, W3). The second story (S0, S1) is added later with `--second`; marks already made are kept.

   **Decision point.**
   - It passes: go on.
   - Only N1 fails, and only because a point is neither clear nor named in `issues`: go on, and the page asks for voice-over.
   - W1 or S1 has new spoken dialogue made from narration, N1 has it in more than 1 of 5 scripts, or W1 or S1 fails for
     another reason: change the rule once and try again, or stop and say so on #1147. The retry uses a new `--out` folder,
     because the script skips runs that are already saved.

   **Part 4 result (2026-12-16; 15 new scripts, $1.55).** N1 fails the first pass rule: 1 of 5 scripts has a
   made-up spoken line. The other 4 name the point in `issues`. W1: clear in 5 of 5, no new dialogue. W3: all three points clear in 5 of 5, no new dialogue.

   **Decided instead of a retry (2026-12-16, spec question 5):** keep the rule as it is, accept this in N1, and warn the PD
   about such lines (spec D13). S0 and S1 still have to be run. Details are in [trial.md](trial.md).
4. **Handler.** Pick the variant from the contract that applies, not from one that was skipped. A candidate keeps its own text.
   Done when: R1 passes, with the feature off, with no points, with a skipped contract and with a candidate.
5. **API.** Return the paragraphs and refuse invalid points. Also return the warning for made-up lines (D13).
   Done when: R7, R8 and R12 pass. The warning finds the lines in the five K scripts and N1-5, and none in the
   other 19 scripts of the trial.
6. **Panel.** It also shows the warning (D13).
   Done when: R4, R5, R6, R9, R10 and R11 pass, including a saved point that the new run does not suggest.
7. **Full check.** The backend and frontend suites, compared with the failures that exist before the change. Then on sandbox:
   write a point on the page for Part 4, rerun, and check that the script keeps it.
8. **Release.** Steps 5 and 6 go out together: the old panel cannot edit a point that step 5 refuses.
   Turn on `rc3_voiceover_enabled` if W1 passed (agreed 2026-12-16). Check the must-have feature's setting in production, and
   turn it on only if the owner says so.
   Done when: both settings are as decided, and the PR says what they are.

## Risks

| Risk | Handling |
|---|---|
| 02 still turns narration into dialogue to keep a point | The rule forbids it; the trial counts it; any case in W1 or S1, or more than 1 of 5 in N1, fails the trial; the page warns the PD (D13) |
| A point found only in narration cannot be kept without voice-over | 02 reports it; the panel says so (D12); voice-over is turned on at release if W1 passes (step 8) |
| The rule does worse than voice-over alone | W1 is compared with V |
| Points already saved change the next script where the feature is on | Intended (D1); say so in the PR |
| Production moves from `gemini-2.5-pro`, the trial's model, to another one | Run N1 and W1 again on the new model before the switch |
| Many points do not fit in 60 seconds | W3 shows it; 02 must report it, not drop a point |

## Needed from others

| What | From | Needed for |
|---|---|---|
| The Korean rule text checked | Done 2026-12-16 | Step 3 |
| The second story and its point | PD | Step 3 |
| Budget for about 50 paid calls | Owner | Step 3 |
| Whether a rare made-up line with a warning is acceptable (spec question 5) | Done 2026-12-16: yes | Step 4 |
| Whether the must-have feature is on in production | Owner | Step 8 |
