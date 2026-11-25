# Plan: Audio V4, alignment and the lip-sync decision

Source: intent/rc3-line-timing-is-guessed-by-stt/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_ALIGNMENT_ENABLED` | off | forced alignment is the timing source; STT only checks the words |
| `RC3_CLOSED_MOUTH_FALLBACK_ENABLED` | off | paid: one more render with every mouth closed when a talking render cannot be synced |
| `RC3_CLOSED_MOUTH_LEAD_SEC` | 0.3 | where the line starts over the closed-mouth render |

## Alignment

- **`app/services/alignment.py`** (new):
  - **`align(audio, text, key)`** calls `POST /v1/forced-alignment` (multipart `file` and `text`). It takes the shared rate-limit slot, retries, and returns words with their `loss` plus the overall loss.
  - **`fit(words, text)`** gives the aligned words one-for-one with the text's whitespace words. Tokens with nothing spoken are dropped, and the result is None when the words cannot be matched.
  - **`mean_loss`** averages the word losses.
- **`lipsync_warp.word_check(…, same_count=False)`** checks the character error rate alone. With alignment the timing comes from the known text, so STT only has to show the right words. This removes the word-count half of P3.
- **The loop** (`run_lipsync(align_fn=…)`) works like this with an aligner:
  - **Seedance's audio:** STT checks the line (CER only). It is then aligned to the script for timing, and the STT words are kept in the report as `seed_stt_words`.
  - **The shipped audio:** it is always aligned, since it is the timing source. STT checks it at the sample rate, and a failure is `wrong_line`. `word_errors_ms` compares aligned shipped times with aligned Seedance times.
  - **The result** records `timing_source` (`alignment` or `stt`) and `alignment_loss`.
  - **Failures:** an alignment that fails or cannot be matched keeps STT's times.
- **The TTS line** (`v3_line(align=True)`):
  - STT, cached as before, checks the line said its words (CER only).
  - The times then come from alignment, cached at `{hash}.align` and booked at the STT rate.
  - A failed check keeps STT's words, so a tag read aloud still reaches the loop's mismatch path.
  - `prepare` and `measure_lines` pass the gate. Trailers do not.
- **The fallback line:** `placed_timing` uses `_line_aligner` (alignment of the line's text, else STT).

## Closed-mouth fallback

- **`render(attempt, request=None)`** can render a replacement request. Renders made with every mouth closed are remembered: the refused-audio render (V0) and this one.
- **`_closed_mouth_raw` decides which render the fallback uses:**
  - the shipped raw when it is already closed-mouth;
  - else, with the gate, one more render of `_without_audio(submit, text)`, checked first against cancel and the plan's cap like a regeneration;
  - else None, and the talking fallback (V0) stays. A failed or stopped render also keeps the talking fallback.
- **On a closed-mouth fallback:**
  - the line goes over that render at the lead;
  - the render replaces `{prefix}.raw.mp4` and is the shipped raw, for the last-frame chain;
  - the clip is timed with `placed_timing`, even without the V0 gate.

## Clip record

- **`lipsyncTiming`:** `{source: alignment | stt | placed-alignment | placed-stt, alignmentLoss, onsetErrorMs: {medianMs, p95Ms, words}}`, or None without timing. The onset errors are from the shipped attempt's `word_errors_ms` (acceptance test 6).
- **`lipsyncFallback`:** `talking` or `closed_mouth`, or None when synced.

## UI

- **Clip card:** "Timing: forced alignment · alignment loss 0.12 · word onset error median 30 ms · p95 85 ms", and "Line laid over a closed-mouth render" in amber.

## Probe: `mithril-backend/scripts/probe_lipsync_models.py`

- **Arms:**
  - sync.so lipsync-2: `POST https://api.sync.so/v2/generate`, `x-api-key`, `sync_mode: cut_off`, polling `GET /v2/generate/{id}` for `COMPLETED`, `FAILED` or `REJECTED` and `outputUrl`;
  - Kling lip sync on fal: `POST https://queue.fal.run/fal-ai/kling-video/lipsync/audio-to-video`, `Authorization: Key`, then the `status_url` and `response_url` it returns;
  - the current RC3 clip, when the manifest has it.
- **Phases:**
  - `plan`: free, and the default;
  - `generate`: needs `--run` and the keys; it writes `summary.json`;
  - `report`: a blind page with letters and `ratings.csv`; the letter key is kept in `summary.json`;
  - `decide`: applies the criteria.
- **Criteria, fixed before any run.** Option B wins for a model when all of these hold:
  - mean mouth ≥ 4.0;
  - mean face ≥ 4.0;
  - no face ≤ 2;
  - mean mouth ≥ the current arm's mean + 0.5.
- **Estimate:** sync.so $0.13/s (upper bound); Kling $0.014/s, rounded up to 5 s. 15 items of about 5 s cost about $10 for sync and $1 for Kling, so the audit's $2–5 holds for sync only at its lower price.

## Not done

- **Moving RC3 to option B:** the probe decides first.
- **A vision check of the mouth against word times:** V5.

## Verification

- **Backend:** full suite 3,966 passed; 8 failures, the same known environment failures as before.
  - **`tests/test_audio_v4.py`** (new, 14) covers:
    - the client;
    - `fit` and the loss;
    - the count-free word check;
    - the loop with alignment: STT joins words and the clip still passes; a failed alignment keeps STT; a shipped line STT cannot hear fails;
    - the TTS line aligned once and cached, with the read-aloud tag kept;
    - the onset errors and timing record;
    - the closed-mouth fallback, the already-closed render, the cap, and the gate off;
    - the aligner given to the loop only with its gate.
  - **`tests/test_probe_lipsync_models.py`** (new, 5) covers:
    - the manifest and estimate;
    - the request bodies;
    - sync and Kling polling, rejections and timeout;
    - the blind report and the decision.

  Ruff is clean on the new files.
- **Frontend:** full suite 2,546 passed; `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid):**
  - **Test 6:** clips with alignment on. 100 % of voiced clips have timing, with a median onset error ≤ 80 ms and a 95th percentile ≤ 150 ms.
  - **Closed-mouth fallback:** one forced failure gives one closed-mouth clip, and the PD judges whether it reads better than the talking fallback.
  - **The probe:** 5 frames × 3 Korean lines, about $2–11 by arm. It needs `SYNC_API_KEY` and `FAL_KEY` and the PD's ratings.
