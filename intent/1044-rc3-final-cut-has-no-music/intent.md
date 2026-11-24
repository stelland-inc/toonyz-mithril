# Intent: RC3 final cut has no music

- **Author:** Rafi Ramadhan
- **Issue:** #1044 (task 2b of tracker #1031)
- **Type:** feature
- **Status:** accepted
- **Date:** 2026-11-20

## Problem

The PD's RC3 video (feedback 2026-11-17, #1031) had no BGM. #1041 (task 2a) adds dialogue and
effects inside each clip, but deliberately no music: the native prompt says "no music"
(`app/core/rc3_native_audio.py:21-26`). So after #1041 a finished RC3 video still has no music.

Confirmed in code:

- **No music source.** Nothing in the backend generates, stores or picks a music track. RC3
  schemas have no mood or music field.
- **The cut cannot carry music.** `rc3_cut` (`app/core/video_cut.py`, #1017) builds one ffmpeg
  graph from clip audio only: per-clip volume, fades, a silent track for clips with no audio.
  No extra audio input, no ducking.
- **Per clip music would not work.** A track made per clip restarts at every cut; a 17-clip
  video gets 17 separate music beds (design note from the #795 ElevenLabs work). Music has to
  be one track under the whole timeline.
- **Clips already slip music in, despite "no music".** Measured 2026-11-20 on sandbox project
  `WcvhTaxgG2cXu017eqRd` (run `d7456370`, plan `b9f50a4b`, 6 native clips, AudioSet tagger
  AST): SH01 scores Music 0.66 (piano) across every 2 s window; the other five score ≤ 0.13.
  SH01 has no dialogue; of the two no-line clips, one has music (SH03 is water and ambience).
  #1041 only checks the words (STT), so SH01 shipped. A music bed laid over a clip like SH01
  gives two unrelated pieces at once, and the clip's music cuts in and out at its boundaries;
  ducking under speech does not touch it, and it cannot be cleanly removed from the mixed track.

## Proposed outcome

On the RC3 final cut step the PD can turn music on for a cut. When on:

- one generated music track plays under the whole final video, from first frame to last, with
  a fade in and fade out; it never restarts at a clip boundary;
- the music fits the story (genre and mood of this run), not one fixed track for every project;
- music drops automatically under speech, so every line stays clear;
- the PD can mute the music on any clip (all clips on by default): on a muted clip no music is
  heard, it fades out before the clip and back in after it, with no click at either edge; the
  track keeps running underneath, so it does not restart;
- loudness is set by the backend; the PD gets no volume or ducking setting;
- the PD can ask for a new track; earlier tracks stay and can be restored at no cost;
  re-exporting reuses the current track;
- music is off by default; a cut without music is byte-identical to today's cut.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, RC3 only (`webnovel-trailer-rc3`). A pipeline is
  retired.
- Stages: RC3 final cut (`rc3-final-cut`). Reads the story or brief for genre and mood.
- Backend: `rc3_cut` job (`rc3_cut_generation.py`, `app/core/video_cut.py`, `rc3_cut_jobs.py`);
  a new music provider.
- Data: cut docs gain a music choice and the music track it used. Old cut docs must still load.
- Prompts: a new LLM prompt that writes the music prompt from the script (lockfile applies).
- Stages read: the run's script (scene purposes) for the music prompt.

## Constraints

- PD opts in per cut; default OFF. Feature gate default OFF.
- Assumes music-free clips; a clip with stray music is fixed by hand (redraw or per-clip
  mute, Open question 4).
- Agreed 2026-11-20 (Rafi): all sound inside clips comes from Seedance; ElevenLabs is used only
  for voice references inside clips. Music under the cut is a separate layer: ElevenLabs Music
  is tried first (Open question 1).
- Dialogue must stay clear: that was the PD's first complaint (#1030).
- No PD knobs for level or ducking (ease-of-use rule); reasons go to logs. The per-clip mute
  is a creative choice, not a technical threshold, so it is allowed.
- Every music spend on the credits ledger (#1014). `rc3_cut` itself is still unbooked spend.
- Music must be licensed for commercial use of the finished video. MVP runs on the current
  ElevenLabs plan (Rafi, 2026-11-20); the plan is upgraded before music videos are published
  outside the team (Open question 5).
- The cut stays inside today's limits (`MAX_CLIPS = 20`, sandbox max 17 clips / 45 s) and on
  the CPU worker.
- Paid probes need Rafi's go-ahead.

## Out of scope

- Music inside clips (#1041 keeps clips music-free).
- Music that changes per scene or follows beats; one bed only, muted per clip at most.
- A PD library of tracks, PD upload, or PD volume or ducking controls.
- Adding music to cuts already exported (the PD re-exports with music on).
- A pipeline and the stage 39 timeline export.

## Measurement

Baseline: no RC3 video has intended music (PD, 2026-11-17). Stray clip music: 1 of 6 native
clips (1 of 2 no-line clips) on `WcvhTaxgG2cXu017eqRd`, AST Music 0.66 vs ≤ 0.13 for the rest;
the tagger separates them cleanly. Small sample: re-count on the next native runs.

Measure first, before spec:

1. **Free:** read ElevenLabs Music terms and API: commercial use on our plan, longest track
   length, cost per track. **Done 2026-11-20** (Music terms updated 2026-10-09, pricing, compose
   API docs):
   - Technically fits: `POST /v1/music`, `music_length_ms` 3–600 s (exact cut length),
     `force_instrumental` guarantees no vocals, models `music_v1`/`v2`/`v2_5`. Generation time
     not published.
   - Cost: API $0.15 per minute, so a 34 s bed ≈ $0.09. Within the app, 900 credits per minute.
   - **Blocker: plan eligibility.** Starter, Creator and Pro are "For Individual Use Only"; Scale
     is for entities under 10 employees, Business under 50, Enterprise unrestricted. Our account
     is on Creator (memory, #795); a company on an individual plan risks "suspension or
     termination of your account". Our key could not read the plan (401 on
     `/v1/user/subscription`), so the plan is unconfirmed.
   - Self-serve plans exclude "film, TV, radio, and Studio Games". Online promo trailers are not
     named; whether they count as "film" is unclear.
   - Allowed: generating music inside our own product (not a "reseller" while we don't expose
     the model or API); no attribution on paid plans. Not allowed: offering the tracks as a
     library for others to reuse.
2. **Paid, small:** generate 2–3 ElevenLabs Music tracks for `WcvhTaxgG2cXu017eqRd`'s genre and
   mood at the cut's length (~34 s); Rafi listens for fit and quality. Note cost per track and
   time to generate. **Generated 2026-11-20**, `music_length_ms` 33600, `force_instrumental`:
   A `music_v2_5` two-part prompt (seaside romance, then the secret turns it tense), B
   `music_v2_5` one steady melancholic mood, C `music_v1` with A's prompt. All three came back
   at the asked length (33.65 / 33.65 / 33.67 s) in 4.6 / 5.6 / 6.0 s. AST tagger: no singing,
   speech or choir in any 10 s window. Cost ≈ $0.25 for all three at the API rate. Listening
   verdict: pending (Rafi).
3. **Free:** mix one track under the same cut with automatic ducking and one clip muted; run
   STT on the mixed audio and compare to the clip-only audio. Dialogue must score no worse than
   without music; listen for clicks at the mute edges. **Done 2026-11-20** with track B (Rafi's
   pick) under the 6 clips, SH03 muted, ducking keyed on clip audio, `loudnorm` −14:
   - STT (`scribe_v1`) on the 4 dialogue clips: CER 0 with and without music, all four.
   - AST Music per clip: SH03 0.01 with music (mute works); SH02/SH04/SH05 0.72–0.88,
     SH07 0.22 (two lines, ducked most of the clip). Clip-only cut: ≤ 0.07 except SH01.
   - SH01's own piano (0.51 alone) plays under the bed: the clash in Problem, audible.
   - Integrated loudness −12.9 LUFS vs target −14: single-pass `loudnorm` overshoots; two-pass
     is a spec detail.
   - Listening (Rafi): no clicks at the mute edges; music level fine.

## Open questions

1. ~~Where does the bed come from?~~ **Answered 2026-11-20 (Rafi):** one track under the whole
   cut (not Seedance music per clip). Try ElevenLabs Music first; keep or switch after
   measurement 1–2. Fallback candidates: Google Lyria (Vertex AI), Stable Audio, a licensed
   library.
2. ~~Where do genre and mood come from?~~ **Answered 2026-11-20 (Rafi):** an LLM reads the
   run's script (scene purposes) when a track is made and writes the music prompt; no PD step.
   Once #1036 lands, the 영상 구성 genre is added to that prompt. Not chosen: genre field alone
   (waits on #1036, misses mood turns), a Direction music field (Direction prompt change), a
   PD mood picker.
3. ~~Can the PD get a new track?~~ **Answered 2026-11-20 (Rafi):** yes, a "new track" action
   with history: each try is one generation (≈ $0.08 for 34 s, booked on #1014); earlier tracks
   stay listed and restore free, like frame and sheet history (#1019/#1020). Re-exporting a cut
   reuses its current track and never generates. Not chosen: no retry, several tracks up front,
   a hint text box.
4. ~~Where is stray clip music caught?~~ **Answered 2026-11-20 (Rafi):** by hand for the MVP:
   the PD redraws the clip, or mutes the bed on it (per-clip mute). An automatic check in
   #1041 was drafted (spec §8) and deferred; `scripts/count_rc3_clip_music.py` counts the
   rate on each new native run. Step 3 listening
   (Rafi): no clicks at the mute edges, music level fine.
5. ~~ElevenLabs Music licence before building?~~ **Decided 2026-11-20 (Rafi):** MVP proceeds on
   the current plan; the licence is fixed later. Still open, before videos with music are
   published outside the team: move the company account to Scale or higher, and confirm with
   ElevenLabs that online web-novel trailers are not "film". Rafi / CEO.
