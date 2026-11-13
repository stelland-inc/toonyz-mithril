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

## Measurement (paid; needs the PD's go-ahead)

The probe in the design, §14: three shots of the batch 1 episode in first-frame mode, compared with their reference-mode clips from that run. Measures:
- first-frame similarity to the approved frame;
- identity drift over the clip;
- in-clip cuts.

About 3 × $0.61.

## Verification

- Backend: first-frame tests (14 passed); clip handler, lip-sync failures, shot rules, shot budget and provider tests (85 passed, 1 skipped) with the gate off.
- Frontend: Video section tests (61 passed); `tsc` and ESLint clean; translations valid.
