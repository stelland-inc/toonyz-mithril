# Plan: Audio V6, the Dialogue Director

Source: intent/rc3-shots-with-two-speakers-ship-silent/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_DIALOGUE_DIRECTOR_ENABLED` | off | the dialogue record on the plan; one lip-synced speaker per job, other lines laid; pauses kept; the cut's attribution check |
| `RC3_LAYER_PAUSE_SEC` / `RC3_INTERRUPT_OVERLAP_SEC` | 0.3 / 0.15 | gap between laid lines; how early an interrupting line starts |
| `RC3_VOICEOVER_ENABLED` / `NEXT_PUBLIC_RC3_VOICEOVER_ENABLED` | off | **a product decision:** the brief allows voice-over and the script check accepts it |

## The one-mouth rule: `rc3_dialogue.job_lines`

**Each of a plan job's dialogue lines records:**
- line id, shot, speaker and delivery;
- the text as voiced (with V6, ellipses stay as "…" pauses);
- whether the speaker is on screen (from the scene graph's `in_frame`; unknown counts as on screen, as before);
- the line it interrupts (the previous speaker's line ended on a dash or an ellipsis);
- its number of pauses;
- whether it is voiceable (one known speaker).

**Mode:**
- **`lipsync`:** used when the first line is voiceable, spoken (not voice-over) and its speaker is not off screen.
  - That line and the following lines by the same speaker are the lip-synced line (`main_line`, in `job_line`'s shape).
  - Every other voiceable line is laid after it, in order.
- **`layers`:** used otherwise (an off-screen speaker first, narration first, an unknown speaker first). Every voiceable line is laid over a closed-mouth render.
- **`none`:** used when there is nothing voiceable.

**Voicing (`rc3_lipsync`):**
- **`find_line`** chooses between this and `job_line`, depending on the gate. `prepare` and `measure_lines` both use it.
- **`prepare`** returns `Prepared(extras=…)`, or `Skipped("layered", layers=…)`. A layered job has no prepared line, so mouth rules send `NOBODY_SPEAKS`.
- **`voice_layer`** voices a laid line exactly as a lip-synced one: the Voice Bible voice, language and dictionary (V3), delivery (V2), and word times (V4 alignment).
- **`layer_plan`** decides placement:
  - lines follow each other with the pause;
  - an interruption starts the overlap early;
  - the first laid line starts after the lip-synced line's last word, or at the closed-mouth lead (0.3 s);
  - once a line would end within 0.1 s of the clip end, it and every later line are left out, so the order is never changed.
- **`dialogue_mux.build_layer_args`** builds the mix: `adelay` per line, then `amix` with `normalize=0` over the clip's own audio when it has any, then `apad`, cut to the clip.

**Clip handler (`_lay_dialogue`):**
- It runs before upload and adds `dialogueTiming` per laid line, so captions and J/L see them, and sets `dialogueAudio: voice`.
- It records `dialogueLayers {mode: after_lipsync | closed_mouth, placed[{lineId, speaker, voiceId, profile, delivery, startSec, endSec}], overflow[{lineId, speaker, reason}], error}`.
- A lip-synced job with no timing has no anchor, so its lines are listed as `no_anchor`.
- It is fail-open: an error keeps the clip as it was.

## The record: `app/core/rc3_dialogue_record.py`

- **`build(plan_jobs, direction_doc, script)`** runs on the plan with the gate, in episode order. **Each line holds:**
  - **from `job_lines`:** the line's fields;
  - **its place:** `order`, `jobId`, `clipShotId`;
  - **`role`:** `lipsync`, `offscreen`, `layer`, `narration` or `unvoiced`;
  - **`language`, and `addressee`** (from the V2 line field);
  - **`listeners`:** the others in frame;
  - **`reactions`:** listeners, reactors and witnesses at intensity ≥ 3 in surprise, fear, laugh, cry or anger, recorded for V7;
  - **`issues`:**
    - `SECOND_SPEAKER_ON_SCREEN`: a laid line whose speaker is on screen, so their mouth stays closed and the PD should split the shot;
    - `UNKNOWN_SPEAKER`.
- **`attribution(record, clips, bible)`** (test 7), stored on the cut as `dialogueCheck {lines, issues}` with the gate:
  - **`VOICE_SPEAKER_MISMATCH`:** a lip-synced line whose clip voiced another speaker, or a laid line voiced by the wrong speaker;
  - **`LINE_NOT_VOICED`:** a laid line neither placed nor reported as not fitting;
  - **`NO_BIBLE_VOICE`:** with V1, a voiced line with no Voice Bible profile.

## Voice-over (decided 2026-11-14: optional per run)

- **Backend:** `rc3_script.voiceover_allowed(brief)` is true only when `RC3_VOICEOVER_ENABLED` is on **and** the run's brief asks for it.
  - `run_check_script` and `run_check_error_refs` take the run's brief.
  - The script job turns `allow_voiceover` off in the brief it sends when the feature is off.
- **Frontend:** with the public flag, the brief form has an "Allow narration" checkbox, off by default. The brief sends `allow_voiceover` only when it is ticked.
- **Narration:** a voice-over line is narration, never moves a mouth, and is laid.

## UI

- **Plan:** a collapsible dialogue record. Each line shows shot, speaker → addressee, role, text, which line it cuts off, and its issues.
- **Clip card:** "Also heard: B2 (C_B) 1.7–2.7 s", "Did not fit: B3", and any error.
- **Cut card:** "All N lines match the record", or the differing lines.

## Decisions left open

- **Voice-over:** decided on 2026-11-14. It is supported and optional per run, never required for every episode.
- **The direction prompt rule** ("never stage two speakers in one shot"): the audit's riskiest V6 item. The record flags it first (`SECOND_SPEAKER_ON_SCREEN`), so the PD can see how often it happens before the prompt changes.

## Not done

- **Rendering listener reactions as sounds:** V7. They are recorded here.
- **Lengthening a shot for its laid lines:** speech timing measures the lip-synced line only, and lines that do not fit are listed.

## Verification

- **Backend:** full suite 3,991 passed; 8 failures, the same known environment failures as before. `tests/test_audio_v6.py` (new, 14) covers:
  - the one-mouth rule;
  - layered jobs (off-screen first, narration, unknown speaker, none, no graph);
  - interruptions and pauses;
  - the record (roles, addressee, listeners, reactions, issues);
  - attribution;
  - `layer_plan`;
  - the mix arguments;
  - `prepare` with and without the gate;
  - lines laid after a lip-synced one (timing and mix);
  - a layered job with closed mouths and a silent render;
  - no anchor and errors;
  - the plan record with the gate;
  - the cut's check;
  - voice-over in the check.
- **Real ffmpeg 7.1:**
  - **Silent 5 s clip:** two lines laid at 0.3 s and 1.6 s were measured at 0.3–1.3 s and 1.6–2.8 s, with audio and video both 5.0 s.
  - **Clip with a line at 0–1.0 s:** a laid line was measured at 1.3–2.5 s.
- **Frontend:** full suite 2,553 passed; `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid), audit §11:**
  - **Test 7:** the ep.1 cut's `dialogueCheck` has no issues, and 0 lines are voiced by a non-Bible voice.
  - **Test 8:** the vision check finds no moving mouths for non-speakers, now including laid lines.
  - **Multi-speaker shots:** an S03 shot with an exchange plays both lines in order.
