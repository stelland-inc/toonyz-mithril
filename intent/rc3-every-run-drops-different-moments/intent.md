# Intent: every run drops different moments

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P1.1 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers STY-01 and STY-09 (P0) and part of STY-03 and STY-08, and client issue 1.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-15
- **Approval:** the PD asked to start Phase 1 ("Mulai Phase 1"). Behind `RC3_FIDELITY_CONTRACT_ENABLED`, in the new `rc3.v2` profile.

## Problem

On 2026-11-13 each script rerun lost different things:

- the prologue;
- the "오빠보다…" hook;
- the prophecy line;
- the comic ending.

It also rewrote or invented lines, while `check_script` passed every time. `required_events` and `locked_dialogue` were hard-coded empty, and only what the PD typed into free-text "production conditions" was protected.

The package's own locks cannot fix this across reruns: they name a `beat_id` and 01's event ids, and the model re-mints both on every run.

## Proposed outcome

1. **A fidelity contract per project part,** anchored on the source's line paragraphs (`P0001…`), which do not change for the same text:
   - **Locked lines:** a quoted source line that must appear in the script word for word (quotes and spacing normalised), with its speaker when the PD names one.
   - **Required moments:** source paragraphs that at least one beat must cite. They are picked from 01's events of a run, by their source refs.
   - **Dialogue policy:** `verbatim_default` makes invented dialogue an error; `light_edit` and `free` only record it.
2. **02 reads the contract** (`editorial_contract.locked_dialogue`, `must_keep_source_refs`, `dialogue_policy`).
3. **The script check enforces it,** after the run and on every edit, with four codes in the workflow repair table:
   - `LOCKED_LINE_MISSING` and `LOCKED_LINE_CHANGED`: edit or override;
   - `REQUIRED_MOMENT_MISSING`: override or rerun;
   - `DIALOGUE_INVENTED`: edit or override.
4. **Every dialogue beat gets a verbatim record:** `verbatim`, `trimmed`, `merged`, `paraphrased`, `invented` or `unquoted`.
5. **The script page has a "Fidelity contract" panel,** shown where the server runs it. The panel:
   - lists the run's quoted lines and moments to pick from;
   - shows the run's verbatim counts;
   - saves a new version (owner or admin, with the workflow contract).

## Out of scope

- **Reusing 01** when the source is unchanged (STY-08).
- **Restoring paraphrased lines** to the source wording.
- **Showing the cited text beside each beat** (STY-03).
- **The narrator entity** (STY-05).
- **The ID converter's fidelity guard** (STY-11).
- **Extending the QA-S1 oracle** (STY-15).
