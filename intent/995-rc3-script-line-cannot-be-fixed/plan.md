# Plan: Let the PD edit an RC3 script beat's text and speaker in the page

Source: intent/995-rc3-script-line-cannot-be-fixed/intent.md, spec.md
Issue: #995 (child 1 of #994)
Status: accepted
Date: 2026-11-02

## Context
RC3 is replacing pipeline A on sandbox (#991). Its script step is read-only, so fixing one
line means a paid 01+02 rerun or a hand edit in Firestore. A hand edit is unsafe today: the
digest is computed only by the job, and storyboard and video read the live `run.script`
without re-checking `direction.scriptDigest`.

This plan adds a synchronous, checked edit route and a beat editor. It also enforces
"direction must match the current script" on the page, in the four downstream creators, and
in their handlers.

**Requirement IDs.** The spec numbers its decisions D1-D10, and the intent's outcomes are
O1-O7. Steps cite both.

## Files that change

**Backend** (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_script.py` | Pure helpers: `apply_beat_edit`, `reset_beat`, `reset_all`, `direction_is_current`, and an `empty_text` guard. No I/O. | D1 D2 D5 D9 O1 |
| `app/models/job.py` | `Rc3ScriptEditRequest` (`project_id`, `run_id`, `base_digest`, `beat_id?`, `text?`, `speaker?`, `reason?`, `reset?`, `editor {id,name}`) and `Rc3ScriptEditResponse` | D2 D3 D10 |
| `app/services/firestore.py` | `Rc3RunService.apply_script_edit`, an async transaction modelled on the one at :2843 (re-read, D3/D8, set `modelScript` once, write `script`/`views`/`checkErrors`/`edited`, `ArrayUnion` `edits`, never `approval`). `create_rc3_{storyboard,frame,video_request,clip}_job` call `direction_is_current` and raise `script_changed`. The `Rc3StoryboardRefused` docstring gets the new reason. | D3 D4 D6 D8 O2 O4 O6 |
| `app/api/routes/rc3_script_jobs.py` | `POST /edit`: read run, S3 source text from `source.s3Key` (`download_text_object`, as in `rc3_script_generation.py:65`), `split_paragraphs`, core edit, `validate("adaptation", contracts.wrap(...))` + `run_check_script`, `render_views`, service write. Maps errors to 404/409/422. | D1 D3 D8 D10 O3 |
| `app/api/routes/rc3_{storyboard,frame,video_request,clip}_jobs.py` | Add `script_changed` to each route's 409 reason set (today they map explicitly, e.g. `rc3_storyboard_jobs.py:62`) | D6 |
| `app/workers/handlers/rc3_{storyboard,frame,video_request,clip}_generation.py` | Re-read run + direction just before the final write; fail `script_changed` if `direction_is_current` is false | D7 |
| `tests/test_rc3_script_core.py` | Core cases | D1 D2 D5 D9 |
| `tests/test_rc3_script_route.py` | Edit route + service cases | D1 D3 D4 D8 D10 |
| `tests/test_rc3_storyboard_route.py`, `test_rc3_video_route.py` (+ frame/clip route cases wherever they live today) | Stale refusal per creator | D6 |
| `tests/test_rc3_{storyboard,frame,video_request,clip}_handler.py` | The digest moves mid-job, so the job fails `script_changed` and nothing is written | D7 |

**Frontend** (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3ScriptEdit`; `Rc3Run` gets optional `modelScript`, `edited`, `edits` | O6 O7 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Run` defaults for the new fields; `isRc3DirectionCurrent(direction, run)`; `isRc3ScriptApprovedEarlier(run)` (an approval exists but its digest doesn't match) | D5 O4 O7 |
| `components/Mithril/services/firestore/__tests__/rc3Runs.test.ts` | Helper + default cases | D5 O7 |
| `app/api/rc3-script/orchestrator/edit/route.ts` (new) | Proxy: `requireRc3Session()`; body gets `editor: {id: session.userId, name: session.displayName}` filled from the session, never from the client; `X-Internal-Secret`, `X-User-Id`, `correlationHeaders()`; status passed through. Same shape as `submit/route.ts`. | D10 |
| `app/api/rc3-script/orchestrator/routes.test.ts` | Edit proxy: 404 with the kill-switch off, 401 with no session, forwarding | D10 |
| `components/Mithril/Rc3Script/hooks/useRc3ScriptEdit.ts` (new) + test | `save(beat, {text, speaker, reason})`, `reset(beatId?)`, `pending`, `errorCodes`, `conflict`. Synchronous POST. The run doc subscription brings the result, so the orchestrator snapshot-race refs aren't needed. | D1 D2 D3 |
| `components/Mithril/Rc3Script/components/ScriptBeatEditor.tsx` (new) + test | Beats grouped by scene; textarea; speaker `<select>` over `storyPack.entities` for dialogue; reason; Save/Cancel; "edited" badge; original disclosure; reset per beat and for the whole script (confirm); 422 codes under the beat; 409 notice; edit log | O1 O3 O6 D9 |
| `components/Mithril/Rc3Script/components/RunDetail.tsx` (+ test) | "Edit beats" tab when `status === 'ready'`; "approved an earlier version, approve again" state | O1 O4 |
| `components/Mithril/Rc3Script/components/DirectionSection.tsx` (+ test) | Label a non-current direction "Stale, script changed"; hide its approve and submit actions | D5 O5 |
| `components/Mithril/Rc3Script/hooks/useRc3Upstream.ts` | Directions predicate becomes approved AND current, so stale directions drop out of stepper pickers | D5 O5 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_script_edit_*` keys (ko + en), regenerated | — |

## Order of work
Backend ships first (additive route + guards). The frontend follows. Each step leaves the tree
green.

1. **Measure the run doc size (read-only, sandbox).** A scratchpad script reads every
   `projects/*/rc3Runs/*` on sandbox and prints the largest encoded size plus the
   `script` / `storyPack` share. Record the number in this plan.
   **Result (2026-11-02, sandbox):** 2 runs. Largest 31.6 KiB total (script 9.5, storyPack
   15.2, views 5.1). Far under 400 KiB, so `modelScript` stays inline; no S3 sub-step.
   Done when: the number is recorded and the branch is chosen. Under ~400 KiB keeps
   `modelScript` inline; over ~400 KiB adds an S3 sub-step to step 3 (spec §7).
2. **Core helpers** (D1, D2, D5, D9). Done when: `pytest tests/test_rc3_script_core.py`
   passes, with these new cases:
   - a text edit changes only that beat;
   - a dialogue speaker sets exactly one actor;
   - a speaker on action/reaction gives `speaker_not_editable`;
   - an unknown entity gives `speaker_unknown`;
   - whitespace-only text gives `empty_text`;
   - no change gives `nothing_to_change`;
   - reset beat and reset all restore the model values;
   - `direction_is_current` handles match, mismatch, and missing.
3. **Models + `apply_script_edit` transaction** (D3, D4, D8). Done when: service tests in
   `test_rc3_script_route.py` (fake Firestore) show:
   - `modelScript` is set once and unchanged by the second edit;
   - `approval` is untouched;
   - a stale `base_digest` raises a conflict;
   - a non-ready run raises `run_not_editable`;
   - two records are appended for a text+speaker save.
4. **`POST /rc3-script-jobs/edit`** (D1, D3, D8, D10, O2, O3). Done when: route tests show:
   - 200 with new digest + views + `checkErrors: []`;
   - 422 `check_failed` with codes (empty text fails the schema `minLength: 1`, a forced
     `DIALOGUE_SPEAKER_COUNT` fails the check) and nothing written;
   - 409 `script_changed` / `run_not_editable`;
   - 404 `run_not_found` / `beat_not_found`;
   - 422 `no_model_script` on reset before any edit;
   - S3 read failure gives 502 and nothing written.
5. **Creator guards** (D6). Add `direction_is_current` to the four creators; add
   `script_changed` to the four routes' 409 sets. Done when: each creator's route test refuses
   a stale direction with 409, and the existing RC3 route tests pass unchanged.
6. **Handler guards** (D7). Done when: each of the four handler tests shows that a digest
   changed between job start and final write fails the job `script_changed` and writes no
   output. Then the full `pytest` passes.
   **Backend PR-able here.**
7. **Frontend types + helpers** (D5, O4, O7). Done when: `npx tsc --noEmit` passes and
   `rc3Runs.test.ts` covers:
   - an old run without the new fields loads;
   - `isRc3DirectionCurrent`;
   - `isRc3ScriptApprovedEarlier`.
8. **Edit proxy** (D10). Done when: `routes.test.ts` edit cases pass and `editor` comes from
   the session even when the client sends one.
9. **`useRc3ScriptEdit` hook** (D1-D3). Done when: hook test covers success, 422 codes, 409
   conflict flag, and network error.
10. **Copy** (i18n). Done when: `npm run i18n:check` and `npm run i18n:generate -- --check`
    pass.
11. **`ScriptBeatEditor` + `RunDetail` tab + approve-again state** (O1, O3, O4, O6, D9).
    Done when: component tests cover:
    - save calls the hook with `baseDigest`;
    - codes under the beat;
    - 409 notice;
    - badge + original only when the value differs from `modelScript`;
    - the speaker select only on dialogue;
    - reset all needs confirmation;
    - the tab is hidden on a non-ready run;
    - approve-again renders.
12. **Stale direction on the page** (D5, O5). Update `DirectionSection` and the
    `useRc3Upstream` predicate. Done when:
    - the DirectionSection test shows a stale label with no approve/submit;
    - `Rc3Steps.test.tsx` shows a stale direction absent from the storyboard/video pickers;
    - `npm run lint` exit 0;
    - `npm run test` passes.
13. **Sandbox check** (intent Measurement 1-7). Deploy backend then frontend to sandbox. On
    one approved run with a direction:
    - edit a line and a speaker;
    - the views and digest change and approval reads "approve again";
    - an invalid edit is blocked with its code;
    - re-approve;
    - the old direction shows stale;
    - a storyboard submit with it via `curl` to the proxy gets 409;
    - the original + edit log are visible.
    One paid 03 rerun to confirm the new direction is current (accepted cost).
    Done when: all 7 are recorded in the plan with the run ID.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: handler guards (step 6)** | They sit in four paid job paths. A false "stale" fails a good job and wastes the call. | `direction_is_current` is false only on a real mismatch. Every direction since #981 has `scriptDigest` (`firestore.py:2097`). Step 2 tests the missing case explicitly. Step 6 keeps the old handler tests green. |
| The 1 MiB run doc limit | `modelScript` roughly doubles the script part | Step 1 measures first; the S3 fallback is pre-designed; `edits` is capped at 500 |
| An edit lands mid-job | The paid call is lost | Accepted (spec D7). The PD started the edit. |
| S3 read latency on each save | The PD waits on every save | One small text object; the proxy has `maxDuration = 30`. If slow, cache paragraph IDs on the run later (not now). |
| Stale directions disappear from the stepper pickers instead of showing a label | Spec §5 said "pickers label". Hiding is simpler because `pickApproved` filters by predicate. | The direction step's `DirectionSection` still lists and labels them. **The spec §5 line is amended in the same commit as step 12.** Flagged for your OK. |
| The PD forgets to re-approve | Downstream stays blocked | The approve-again state; the direction section stays hidden until re-approval (`RunDetail.tsx:170`) |

## Rejected alternatives
- **The page writes `run.script` directly to Firestore.** Checks and digest are Python only
  (`contracts.py`), and a client write can't be trusted to recompute them.
- **Port `check_script` to TypeScript.** It would duplicate the package and need a parity
  test; `contracts.py` must stay as delivered.
- **Revision subcollection.** Rejected at intent. The digest pin already gives staleness.
- **The backend clears `approval` on edit.** It breaks the "backend never writes approval"
  rule; the digest mismatch already invalidates it.
- **Let a running job finish on the old script.** Its output would carry new text under old
  shots, which is the silent mismatch this child exists to stop.
- **A Taskiq job for the edit.** There's no model call; the orchestrator plumbing would be
  pure overhead.

## Proof
- D1 (reject failing edit): `test_rc3_script_route.py` 422 cases + `ScriptBeatEditor` codes test
- D2 (one beat per save, reset): core + hook tests
- D3 (digest lock): service + route 409 tests, hook conflict test
- D4 (approval untouched): service test asserts `approval` unchanged; `isRc3ScriptApprovedEarlier` test
- D5 (current rule): core `direction_is_current` + `isRc3DirectionCurrent` tests
- D6 (creators): four route refusal tests
- D7 (handlers): four handler mid-job tests
- D8 (ready only): service + route `run_not_editable`; editor hidden test
- D9 (speaker): core speaker cases; editor select-only-on-dialogue test
- D10 (access, editor from session): proxy tests
- O1-O7: sandbox check, step 13
- Gates:
  - `npx tsc --noEmit`
  - `npm run lint` (exit code)
  - `npm run test`
  - `npm run i18n:generate -- --check`
  - `cd mithril-backend && pytest`
- Baseline: none. Today 0 RC3 beats can be edited. The doc-size baseline comes from step 1.

## Out of scope
From the intent and spec:
- adding, removing or reordering beats or scenes;
- scene fields, the story pack, `adaptation_changes`;
- direction, storyboard and video editing (children 2-4);
- carrying edits into a new run;
- prod.

Deferred by this plan:
- caching paragraph IDs on the run;
- moving `edits` beyond 500 records to S3. The service refuses the 501st edit with 422
  `edit_limit` (tested in step 3). The S3 overflow path isn't built unless step 1 shows it's
  needed.
