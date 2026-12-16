# Plan: An RC3 part is adapted with what happened in the parts before it

Source: intent/1143-rc3-parts-forget-the-part-before/intent.md, spec.md
Issue: #1143
Status: draft
Date: 2026-12-16

## Context

Each part of a chapter is adapted without the parts before it. The spec adds an `earlier_parts` block to 01 and 02, in one of
two forms: the earlier text whole (`text`), or a short record (`memory`). A trial on real text picks the form before the
handler is connected.

The work is in two stages with a decision between them:
- **Stage A (steps 1 to 5):** the builder, the prompts and the trial. Nothing in the app uses them.
- **Stage B (steps 6 to 9):** connect the chosen form, off by default. Only if the trial says it helps.

## Files that change

All in `mithril-backend/`.

| File | Change | Req | Stage |
|---|---|---|---|
| `app/core/rc3_earlier_parts.py` (new) | Pure: choose runs, build both blocks, size limits, record | R1–R8 | A |
| `app/prompts/rc3_earlier_parts.py` (new) | `EARLIER_PARTS_RULE`, apart from the builder because CI's prompt job installs almost nothing | R10 | A |
| `app/prompts/rc3_templates.py`, `registry.py` | Four variants: 01 and 02, each with and without canon; a function that picks one | R10, R11, R15 | A |
| `prompts.lock.json` | Entries for the four variants and their automatic English siblings (`python -m scripts.prompts lock`) | R15 | A |
| `app/core/rc3_script_step.py` | `ScriptInputs.earlier_parts` (default None), added to both payloads when set | R9–R11 | A |
| `scripts/rc3_earlier_parts_trial.py` (new) | The trial (spec §6) | — | A |
| `tests/test_rc3_earlier_parts.py` (new) | R1–R8, and the payloads and templates | R1–R11, R15 | A |
| `app/config.py` | `rc3_earlier_parts_mode`, default `off` (D1) | R9 | B |
| `app/core/rc3_switches.py` | The setting in `HANDLER_SIDE` | R9 | B |
| `app/services/firestore.py` | `list_part_runs(project_id)`: every run, only the fields D4 needs | R4, R12 | B |
| `app/workers/handlers/rc3_script_generation.py` | Read, build, pick templates, record, fail open | R9–R14 | B |
| `tests/contracts/switch_matrix/` | Register the setting; teach the fake the new read | R9 | B |
| `tests/test_rc3_earlier_parts_handler.py` (new) | R9–R14 | R9–R14 | B |

Not changed: the PD's prompt `.txt` files, the schemas, the existing templates, `rc3_profiles.py` and the frontend.

## Stage A: build and try

Each step leaves the tests green. One commit per step. Run with `.venv/bin/python -m pytest`.

1. **Builder** (`rc3_earlier_parts.py`), tests first. No I/O: it takes the part texts, the part's index, the run docs, the
   glossary and the current story revision, and returns the block and its record. It reuses `source_match`, `part_digests` and
   `location_ids`. Tests use short made-up text, not the client's story.
   Done when: R1–R8 pass.
2. **Templates.** The rule goes after the canon rule when both apply. Update the prompt lock.
   Done when: R15 passes, the existing lock entries are unchanged, and the two prompt-guard tests that CI runs pass.
3. **Script step.** Add the field to `ScriptInputs` and the block to both payloads.
   Done when: the payload parts of R9–R11 pass, and the replay goldens are unchanged.
4. **Trial script.** Sandbox guard, read only. It checks the split job ID, runs the three arms through the eval's limits and
   budget, and writes the numbered scripts, a scoring sheet and a separate key file that says which arm each came from.
   Done when: a dry run with a fake model writes all files and shows 45 planned calls.
5. **Run the trial.** Agree the budget first, because the calls are paid. rafiisakh-io scores, in place of the PD; then
   open the key file.
   Done when: results and decision are written in `trial.md` in this folder, without story text.

**Decision point.** Neither form helps: stop, record it on #1143, and do not start stage B. One helps: go on with it. The
other form's code is removed before stage B, and D1's setting becomes a plain on/off switch.

## Stage B: connect it

6. **Setting.** Add it with a comment, to `HANDLER_SIDE` and to the switch matrix.
   Done when: `tests/test_rc3_switches.py` and the switch matrix tests pass.
7. **Reads.** Add `list_part_runs`, and read the split texts through `_rc3_split_texts`.
   Done when: a test shows that only the needed fields are read, and runs beyond the latest five are included.
8. **Handler.** After the canon is chosen: skip for mode `off` or a candidate; else read, build, pick the variant and record
   `earlierParts`. The reads are inside one fail-open block. Nothing is read when the mode is off.
   Done when: R9–R14 pass.
9. **Full check.** The full backend suite, compared with the failures that exist before the change. Lint the changed files.
   On sandbox, with the setting on: adapt Parts 1 to 4 in order and check `earlierParts` on each run. Then turn it off and
   check that a run is as before.

## Risks

| Risk | Handling |
|---|---|
| Earlier events are adapted again | The rule; scoring item 5; the count of dialogue found only in earlier parts |
| A wrong source reference | IDs that restart are removed (D6, R3) |
| Prompt text goes out of step with later PD edits | The variants are built from the same base text; only the rule is added |
| The test project is split again | The trial stops on another split job ID. **Please do not re-split it** |
| Five runs are read as proof | The spec says smoke test; a second project is needed before a profile |

## Needed before work starts

| What | From | Needed for |
|---|---|---|
| A1 and A2 confirmed, or changed | PD | Before a quality profile. Until then the working decisions in the spec are used |
| The Korean rule text checked | rafiisakh-io, then the PD | Step 5, then before a quality profile |
| The decision rule confirmed | rafiisakh-io | Done 2026-12-16 |
| Budget for the paid calls | Owner | Step 5 |
