# Plan: Send the approved RC3 frame as Seedance's first frame and keep the last frame, behind a gate

Source: intent/rc3-clip-opening-frame-is-only-a-hint/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/models/provider.py | `VideoSubmitRequest.bind_frames`, `.return_last_frame`; `VideoStatusResult.last_frame_url` |
| app/providers/seedance.py | bound request: `first_frame` (+ `last_frame`) items, no references, refused if it carries reference images, video or audio; `return_last_frame: true` when asked; status reads `content.last_frame_url` |
| app/core/rc3_video.py | `frame_mode(request, frame, reference_audio)` → `first_frame` or `omni_reference` with the reason |
| app/core/rc3_binding.py | `bind_first_frame_prompt`: no roster or image numbers, asides removed, tags to names, opening line |
| app/workers/handlers/rc3_clip_generation.py | the gate picks the mode after lip-sync is known; the bound request sends no sheets; `frameMode` and `frameModeReason`; `_poll` returns the status; the shipped render's last frame is copied to `….last.jpg` (fail-open) |
| app/config.py | `rc3_first_frame_mode_enabled: bool = False` |
| tests/test_rc3_first_frame_mode.py (new) | provider payloads and refusals; status; mode rule on the batch 1 cases; prompt binding; handler with the gate on, with the fallback, off, and with a failed last-frame copy |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | roster role `first_frame`; `Rc3Clip.frameMode?`, `frameModeReason?`, `lastFrameKey?`, `lastFrameUrl?` |
| Rc3Script/components/VideoSection.tsx + test | frame label shows the mode and fallback reason; "sheets not sent" note; last-frame thumbnail |
| public/translations.csv (+ generated) | `rc3_video_first_frame_bound`, `rc3_video_reference_mode`, `rc3_video_mode_reason_*` (3), `rc3_video_sheets_not_sent`, `rc3_video_last_frame` |

## Measurement (probe run 2026-11-14, approved by the PD, $1.83)

- **Setup:** three shots of the batch 1 episode, regenerated with `RC3_FIRST_FRAME_MODE_ENABLED` and `RC3_CLIP_CHECKS_ENABLED`, same plan and prompts. Lip-sync was on with the rejected key, so there was no reference audio and first-frame mode applied.
- **Budget:** the plan's cap was raised from $15 to $17.10 for the probe, with the reason recorded on the plan as `budgetRaise`.

| Shot | Batch 1 opening (reference mode) | Probe opening (first-frame mode) | Seen in the clip |
|---|---|---|---|
| S03_SH010 | 0.12, empty room, Narin pops in | **0.85** | opens on the frame; she opens the door and the corridor appears; on-model |
| S03_SH020 | 0.13, restarts the door opening | **0.86** | opens on the impact; the door is not opened again; on-model to the end |
| S01_SH060 | 0.42, much tighter | **0.91** | opens on the wide frame, slow dolly out as directed; the robe keeps its pattern |

**Results:**
- **Clip quality:** no cuts inside any of the three clips and no black frames.
- **Identity:** no visible drift without sheets over 5 s (one close-up, one medium shot, one wide).
- **Last frame:** returned and kept for all three.
- **Cost and time:** $0.61 per clip, 129–187 s each.

**Limits:**
- Three shots only.
- None has two fully visible characters who could drift apart.
- Clips of 8–10 s are untested.
- Text drawn into a frame comes along: S03_SH020 opens with the frame's "퍽" SFX, which then fades out. That is V-04, now in the clip.

Evidence: `docs/test-runs/media/2026-11-14-probe-first-frame-*.png` (gitignored).

## Verification

- Backend: first-frame tests (14 passed); clip handler, lip-sync failures, shot rules, shot budget and provider tests (85 passed, 1 skipped) with the gate off.
- Frontend: Video section tests (61 passed); `tsc` and ESLint clean; translations valid.
