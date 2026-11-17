# Plan: RC3 clips ship without their dialogue

Source: intent/rc3-clips-ship-without-dialogue/intent.md, spec.md (accepted 0f75b023)
Issue: #1030 (child of #979)
Status: accepted
Date: 2026-11-17

## Context

PD feedback 2026-11-17: "basic character dialogue is missing." With lip-sync on, multi-speaker
and unknown-speaker clips still ship silent, and long lines are cut off by `-shortest`. Shot
lengths never look at dialogue. Spec D1–D12: one `shot_lines` source, dialogue minimums at plan
time before `fill_to_target`, mux for several speakers and the narrator, stop before spend when a
line cannot fit, fail loudly without a key, voice old clips with a script. RC3 project types
(`text-to-video-rc3`, `webnovel-trailer-rc3`, NSFW variants included), stages `rc3-video`,
`rc3-final-cut`, and `rc3-script` for the link. No new gate, job type or prompt change.

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/rc3_dialogue.py` | `shot_lines` (modes `lipsync` / `mux`), `job_line` on top of it; `LINE_GAP_S`, `MUX_SPEEDUP_MAX`, `MUX_TAIL_S`; `dialogue_need`, `min_length`, `mux_factor` | R1, R3, R4, R10 |
| `app/core/rc3_video.py` | `apply_dialogue_minimums`; `DIALOGUE_TOO_LONG` | R4, R5 |
| `app/core/dialogue_mux.py` | `build_lines_mux_args` (adelay on `anullsrc` bed → wav → atempo → mux) | R1, R3 |
| `app/core/voice_assignment.py` | `NARRATOR_VOICE_ID` (Rachel) | R3 |
| `app/workers/handlers/rc3_lipsync.py` | `measure(...)`, `MuxOnly`, `plain_mux` takes lines + factor | R1–R3 |
| `app/workers/handlers/rc3_video_request_generation.py` | key check, measure dialogue shots, minimums, `dialogueFit` / `dialogueTooLong`, TTS booking | R4, R5, R7 |
| `app/workers/handlers/rc3_clip_generation.py` | key check; `MuxOnly` path; `line_too_long` → speed-up or stop before `submit_job`; `lipsyncSpeedup`, voice list | R1–R3, R6 |
| `scripts/rc3_voice_old_clips.py` (new) | dry run / `--apply`; new draw into `history[]` like the handler does (`rc3_clip_generation.py:547`) | R1, R9 |
| tests: `test_rc3_dialogue.py`, `test_rc3_video_core.py`, `test_dialogue_mux*.py`, `test_rc3_video_request_handler.py`, `test_rc3_clip_handler.py`, `test_rc3_clip_lipsync.py`, `test_rc3_lipsync_tts_booking.py`, `test_voice_assignment.py`, `test_rc3_voice_old_clips.py` (new) | per step | all |

Frontend (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts`, `rc3Runs.ts` | `dialogueFit`, `dialogueTooLong`, `lipsyncSpeedup`, voice list; mapper defaults `null` | R7, R9 |
| `components/Mithril/shared/lipsyncBadge.ts` | `multi_speaker` / `unknown_speaker` read as voiced, not lip-synced; speed-up note | R2, R3 |
| `components/Mithril/Rc3Script/components/VideoSection.tsx` | "N shots lengthened for dialogue", per-shot line vs length row, too-long panel, "Shorten the line" | R7, R8 |
| `MithrilContext` `rc3Selection` + `steps/useRc3Step.ts` | carry a `focusBeatId` with `goToStage(getStageIdByKey(type, "rc3-script"))` | R8 |
| `components/Mithril/Rc3Script/components/ScriptBeatEditor.tsx` | open and scroll to `focusBeatId` on mount, then clear it | R8 |
| `public/translations.csv` → `npm run i18n:generate` | new keys; relabel `rc3_video_lipsync_reason_multi_speaker` / `_unknown_speaker` (lines 2971–2972) as voiced | R2, R3, R8 |
| tests: `VideoSection.test.tsx`, `ScriptBeatEditor.test.tsx`, `lipsyncBadge.test.ts`, mapper tests | per step | R7–R9 |

## Order of work

Backend first (additive fields), bottom-up. Run `pytest` on the touched tests each step.

0. **Baseline (free, read-only, sandbox).** Scratch script over sandbox `rc3Runs` video plans:
   dialogue jobs by outcome (lip-synced, fallback, cut off, silent by reason), and with cached TTS
   lengths where present, how many shots D4 would lengthen or fail. Done when: counts are recorded
   in this plan.

   **Result 2026-11-17** (`scripts/audit_rc3_dialogue_baseline.py --env-file <sandbox env>`,
   `toonyz-mithril-sandbox`; counts are per plan job, so a shot re-planned N times counts N):
   132 dialogue jobs: 122 `lipsync`, 7 `multi_speaker`, 3 `unknown_speaker`. Outcomes: 98 no clip,
   4 failed, 10 `skipped:prepare_failed`, 9 `skipped:auth_failed` (an older reason string, no
   longer in the code), 4 silent (no flag), 3 lip-synced, 2 `skipped:line_too_long`, 2 fallback.
   Only 9 of 34 done dialogue clips were lip-synced or muxed. 23 `lipsync` jobs have both v3 and
   v2 cached; 0 plain-mux clips cut off (every cached v2 line fits its clip); D4 keeps 18 at their
   length and lengthens 5 (all `YDZRdOBl S01_SH01`, v3 4.34 s on 5 s → 8 s); none too long. The
   long lines (`mJAIrIoS S01_SH03` 62 chars, `S03_SH04` 66) have no cache, so step 11 measures them.
1. **`shot_lines` + `job_line` on it** (R1, R3, R10). Done when: `test_rc3_dialogue.py` covers
   no dialogue, one speaker, two speakers, unknown alone, known + unknown, ellipsis; `job_line`
   output unchanged on every existing fixture.
2. **Fit math** (R4, R5). `dialogue_need`, `min_length`, `mux_factor` in `rc3_dialogue.py`;
   `apply_dialogue_minimums` + `DIALOGUE_TOO_LONG` in `rc3_video.py`. Done when: tests cover the
   5/8/10 boundaries both modes, v2 longer than v3 decides, minimums reduce `fill_to_target`
   padding, total ≥ target.
3. **Narrator + multi-line mux** (R3). `NARRATOR_VOICE_ID`; `build_lines_mux_args`. Done when:
   arg tests show lines at 0 and +gap on a bed, atempo only when factor > 1; one local ffmpeg run
   on a fixture video gives the expected duration and audio `start_time` 0.
4. **`rc3_lipsync.measure` / `MuxOnly` / `plain_mux(lines, factor)`** (R1–R3). Done when:
   `test_rc3_clip_lipsync.py` + `test_rc3_lipsync_tts_booking.py` show cache hits book nothing,
   fresh lines book once, narrator used for unknown.
5. **Plan job** (R4, R5, R7). Key check, measure with concurrency 5, minimums, write
   `dialogueFit`, fail `DIALOGUE_TOO_LONG` without calling 06. Done when:
   `test_rc3_video_request_handler.py` asserts 06 not called on too-long, `dialogueFit` shape,
   TTS booked on the plan job.
6. **Clip job** (R1–R3, R6). Key check before provider; `MuxOnly` → all lines in
   `speak_prompt`, `generate_audio=False`, mux; `line_too_long` → D6 or `ClipStopped` before
   `submit_job`; write `lipsyncSpeedup`, voice list. Done when: `test_rc3_clip_handler.py` covers
   each path and the provider mock is never called on stop or missing key. **Riskiest step.**
7. **Old-clip script** (R1, R9). Done when: `test_rc3_voice_old_clips.py` shows dry run writes
   nothing, apply adds one history entry and sets the new `videoKey`, `chosenVideoKey: null`,
   lines over 1.15× listed and skipped. Full `pytest` green except the 2 known
   `test_id_converter_s3_895` failures.
8. **Frontend data** (R7, R9). Types + mappers. Done when: mapper tests on old and new docs;
   `npx tsc --noEmit` clean.
9. **Badge + i18n** (R2, R3). Done when: `lipsyncBadge` tests; `npm run i18n:check` and
   `npm run i18n:generate -- --check` pass.
10. **Plan UI + link** (R7, R8). Done when: `VideoSection.test.tsx` shows the lengthened row,
    the too-long panel and that the link calls `goToStage` with the script stage and the beat;
    `ScriptBeatEditor.test.tsx` opens that beat. `npm run lint` exit 0, `npx tsc --noEmit` clean.
11. **Sandbox deploy + free check.** Backend first, then frontend. New plan on `WUQoQT` and
    `mJAIrIoS`: `dialogueFit` as expected, totals shown, link works. Plan-time latency recorded.
12. **Paid check (needs Rafi's go-ahead).** Render `WUQoQT S02_SHOT03` (multi-speaker),
    `mJAIrIoS S03_SH04` and `S01_SH03` (long lines). Every line heard in full, right voices,
    badges right. Then old-clip script dry run, then apply, on one project. Rafi listens to one
    final cut.

### Progress (2026-11-17)

Steps 0–10 done, uncommitted. Full `pytest` 3813 passed, only the 2 known
`test_id_converter_s3_895` failures; `npm run test` 2561 passed; `npx tsc --noEmit` clean;
`npm run lint` exit 0; i18n check and `--check` pass. Old-clip dry run on the sandbox lists the 4
silent clips (`4YAoUFG5`, SH02/04/07/08) that the step 0 baseline counted.

Changes from the plan as written:
- `dialogueFit` rows also carry `minSec` (the dialogue's own minimum). `lengthSec` can be higher
  because the target fill may lengthen the same shot, so the page shows "lengthened for dialogue"
  only when `minSec > plannedSec`.
- Clip stop codes: `LINE_TOO_LONG` (D6) and `ELEVENLABS_KEY_MISSING` (D9), job error
  `invalid_request`. A missing key ends the chain and fails the queued shots, a stop does not.
- `plain_mux` works out the speed-up again on the real clip length and returns it, which is
  where `lipsyncSpeedup` comes from. Every mux, a single line included, now goes through the
  bed + WAV + swap path (`dialogue_mux.mux_lines`).
- The old-clip script marks a voiced clip `lipsyncStatus: "fallback"` with its mux reason, or
  `old_clip` for a single speaker, so a second run skips it. New label key
  `rc3_video_lipsync_reason_old_clip`. Fresh TTS is booked to the user who rendered the clip.
- `REASON_NO_VOICE` was removed: unknown speakers take the narrator, so it can no longer happen.
  The frontend label stays for old docs.
- `focusBeat` is optional on `Rc3Selection`, so existing selection literals stay valid.

### Step 11 result (2026-11-17, sandbox, backend redeployed by Rafi)

Both #1030 commits were already on `origin/sandbox`. Plans submitted through the sandbox
backend (SSH tunnel) with the internal secret.

- `WUQoQT` is an orphan: `projects/WUQoQTHu…` has no project doc (subcollections only), so the UI
  cannot open it. A plan job there still ran: `ready`, 80 s vs 60 target, 5 dialogue shots,
  `S02_SHOT03` `mode: "mux"` (3.83 s line in 5 s), `dialogueTooLong` null. `4YAoUFG5` is orphaned
  too.
- `mJAIrIoS` and `OFfO2U7z` first refused with 409 (`script changed after this direction was
  made`; `A sheet changed after this direction was made`), the #1025 stale guard working. Rafi
  re-ran the Direction and storyboard on `mJAIrIoS` (run `c49d029e`, direction `d0c91299`,
  storyboard `482af324`) and approved the frames.
- Plan job `03a0e36c` on that storyboard: `ready`, 158 s vs 60 target, `dialogueTooLong` null.
  7 dialogue shots, all `lipsync`; 4 lengthened by dialogue alone (`minSec` = `lengthSec`):
  `S02_SH04` 5.15 s line 5→8 s, `S04_SH03` 6.11 s, `S01_SH08` 6.02 s, `S05_SH03` 6.26 s 5→10 s.
  The 06 model call took 84.6 s; total plan time is not recorded (plan doc has no `updatedAt`).
- UI (Rafi): header "4 shots lengthened for dialogue", per-shot line vs length rows matching
  the Firestore values, "The plan passed its checks". "Shorten the line instead" link works.

Not covered: the too-long panel and its "Shorten the line" (no too-long shot exists), and a
mux row in the UI (no live project has a multi-speaker shot). Both stay covered by unit tests
only; step 12 should cover mux.

Step 12 targets change: `S03_SH04` and `S01_SH03` are not in the live run. Use `S01_SH08` and
`S05_SH03` (6 s lines in 10 s shots) for long lines. There is no live multi-speaker shot, so
the mux render needs one made first (edit a script beat to two speakers, then re-run Direction).

### Step 12 progress (2026-11-17, sandbox, Rafi's go-ahead)

Done:
- **Long line through the pipeline, `mJAIrIoS S01_SH08`** (6 s line, 10 s shot, plan `03a0e36c`).
  First job: Seedance refused the task ("output audio may be related to copyright restrictions"),
  no video, so the clip failed `provider_error` ("Lip-sync produced no clip (cost_unknown)"; a
  failed render has no token usage, so no cost). Retry: attempts 1 and 2 rendered with CER 0.0
  (every word right) but lip-sync rejected both (`stretch_out_of_range`, tempos up to 2.29;
  attempt 2 also `sync_over_80ms`), attempt 3 hit the same copyright refusal. The clip shipped
  voiced as `fallback` (reason `error`) from the attempt 2 raw render: the whole line heard, not
  cut off. Cost $2.43. Lip-sync is #1009's, not #1030's.
- **Multi-speaker mux, `OFfO2U7z S02_SH03`** (current plan `d86f509e`, job `dea18ec2`, 8 s,
  $0.973): `done`, `lipsyncStatus: fallback`, `lipsyncReason: multi_speaker`, no speed-up,
  `lipsyncVoice` lists both speakers, `generateAudio: false`. Shipped file: audio and video both
  start at 0.0, audio 8.03 s, line 1 at 0–1.35 s, a 0.62 s gap, line 2 at 1.97–6.39 s. Rafi: both
  lines heard in full.
- **Old-clip script dry run** (whole sandbox): 4 to voice, 0 need a redraw, 0 failed. All four are
  the silent clips of `4YAoUFG5M1rfoUe7hMJN` (SH02/04/07/08), a project with no project doc (the
  UI cannot open it). **`--apply` skipped by Rafi's decision**: it would exercise the write path
  on an orphan only. The apply path stays covered by `test_rc3_voice_old_clips.py`.

Finding (not #1030): `OFfO2U7z`'s glossary gender is `unknown` for 한여름 and 한겨울 (only 태욱
is `male`), so the voice falls back to the full pool by hash: Yeoreum got Josh (a male voice) in
the mux clip. Designed behavior (#968/#1030); voice by gender and age is the planned task after
#1027.

Not done:
- `S05_SH03` (6.3 s line in a 10 s shot) was not rendered through the pipeline, and the
  `S01_SH08` run above came back as a fallback, not a lip-sync pass.
- Badge look in the UI for the `multi_speaker` and the old-clip labels was not confirmed by
  Rafi; the mux clip's data is right.
- Rafi has not listened to a final cut (`rc3_cut`).
- The "0 dialogue jobs silent or cut off" measure was not re-run after step 12.

Side work, outside the plan: Seedance-only and reference-audio voice probes, about $6.57 on top of
the clips above, scratch scripts not committed. Results and caveats are in memory
(`project_seedance_only_voice_probe`); they feed a possible #1009 direction, not #1030.

**Step 12 closed by Rafi on 2026-11-17 as satisfied.** Not confirmed: the UI badges for the
`multi_speaker` and old-clip labels, a final cut listen, `S05_SH03`, the old-clip `--apply`, and the
final "0 dialogue jobs silent or cut off" measure. A Seedance-voice direction is being considered
under #1009; it is not decided, and the ElevenLabs mux stays as the fallback either way. If that
direction is taken, the badge and final-cut checks need doing again then. Before deciding, measure
it: 10–15 real shots per variant, exact-words check by speech-to-text (the scratch STT call
returned 401; find out why first), the copyright-filter refusal rate, voice similarity.

Status: #1030 steps 0–12 done.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Step 6 clip handler rewiring | Hot path for every RC3 clip; three audio paths now | Keep `Prepared` path untouched; new branches only for `MuxOnly` and `line_too_long`; handler tests assert provider not called on stops |
| ffmpeg multi-line mux | #1009 saw `start_time` corruption and early `amix` | Same pattern as the warp: `anullsrc` bed, wav first, then mux; step 3 local run checks `start_time` |
| Plan-time latency | v3 + STT + v2 per dialogue shot before 06 | Concurrency 5, cache reuse; measured in step 11 |
| v3 line non-determinism | Measure and render must hear the same audio | Both read the same S3 cache key (`lipsync_cache_hash`), so render reuses the measured audio |
| Delivery tag changed after plan | Line can outgrow the planned length | D6 speed-up, else stop before render with `line_too_long` |
| `job_line` regression | Lip-sync path depends on its output | R10 parity test on all fixtures (step 1) |

## Rejected alternatives

- Trim padded no-dialogue shots after `fill_to_target`: unneeded once minimums run first (D2).
- Fit at render time by resizing the clip: breaks the plan owning the timing (#1009 D17).
- Seedance reference audio for multi-speaker: one reference is one voice; mouths would follow it.
- Narrator excluded from the character hash: changes every existing voice and the TS/Python
  parity fixture; task 3 replaces the hash anyway.

## Proof

- R1: `test_rc3_clip_handler.py` (each path ships audio); step 12 listening.
- R2: `test_rc3_clip_lipsync.py` (pass → applied, fail → mux).
- R3: `test_rc3_dialogue.py`, `test_dialogue_mux*.py`, step 12 `S02_SHOT03`.
- R4: `test_rc3_video_core.py` (minimums + fill, total ≥ target).
- R5: `test_rc3_video_request_handler.py` (06 not called).
- R6: `test_rc3_clip_handler.py` (provider mock untouched on stop / no key).
- R7: handler test on `dialogueFit`; `VideoSection.test.tsx`.
- R8: `VideoSection.test.tsx`, `ScriptBeatEditor.test.tsx`; step 11 click-through.
- R9: mapper tests on old docs; `test_rc3_voice_old_clips.py`.
- R10: `test_rc3_dialogue.py` parity.
- Lint `npm run lint` exit 0, `npx tsc --noEmit`, i18n checks, full `pytest`.
- Measured: step 0 baseline; after step 12, 0 dialogue jobs silent or cut off.

## Out of scope

As in the intent: voice by age, lip-sync tuning and per-speaker lip-sync, SFX, BGM, note text,
the A pipeline, AI shortening. Deferred here: re-fitting a plan automatically when a delivery tag
changes (D6 stops the clip instead).
