# Spec: RC3 clip sound is made apart from the picture

- **Issue:** #1041 (replaces task 2a, covers task 4 of #1031; sub-issue of #979)
- **Intent:** `intent.md` (accepted 2026-11-20)
- **Status:** accepted
- **Date:** 2026-11-20


> **Revised 2026-11-20 (Rafi): Seedance owns everything.** The first build kept the #1009 warp,
> the CER-0 transcript gate, the plain mux and a stripped-audio fallback, and only ran with
> `rc3_dialogue_lipsync_enabled` also on; sandbox clips stayed silent. Now, with
> `RC3_NATIVE_AUDIO_ENABLED` alone, every clip is one Seedance render with `generate_audio`,
> shipped as is: no warp, no mux, no strip, no ElevenLabs measuring, no transcript gate. Known
> speakers (at most 3) send the PD-picked voice as `reference_audio`; narrator lines and
> no-dialogue clips are native too. The only fallback: a refusal with references re-renders once
> without them (`nativeReason: "refused"`), still Seedance audio. Speech-to-text runs once for
> caption timing and never blocks. D2-D5, D7, D8 below are superseded by this.

## 1. Summary

Behind `RC3_NATIVE_AUDIO_ENABLED` (default OFF), every new RC3 clip is rendered by Seedance with
`generate_audio` on, and Seedance's own soundtrack (dialogue, effects, room sound) is what ships,
when it passes one check: speech-to-text of the clip hears exactly the script's lines (CER 0),
and nothing else. Each speaker's voice is steered by that speaker's PD-picked ElevenLabs line,
sent as a `reference_audio`, one per speaker. A clip that fails falls back, without failing, to
what ships today: the #1009 warp on the same render, else a regeneration, else the plain mux. A
clip with no dialogue ships Seedance's effects when no speech is heard. Old clips are untouched
and stay current. BGM is not here (task 2b).

Facts this rests on (read 2026-11-20):

1. The lip-sync path already renders with `generate_audio=True` and the v2 line as
   `reference_audio` (`rc3_clip_generation.py:414-416`, `rc3_lipsync.prepare`). It then throws
   Seedance's audio away and swaps in the warped v3 line (`lipsync_dialogue._check_attempt`). The
   native path keeps the audio that is already paid for.
2. Every other clip renders silent (`generate_audio=False`) and gets the plain mux
   (`rc3_lipsync.plain_mux`). A mux clip's prompt names every line (`speak_prompt`, #1030 D7).
3. The provider sends at most one audio item (`providers/seedance.py:138-158`). The 2026-11-17
   probe built a two-speaker request by hand, one `reference_audio` per speaker plus
   `Audio 1: …` / `Audio 2: …` roster lines; both lines came out exact.
4. Probe (`docs/probes/2026-11-17-seedance-native-audio/`): a tight clip said its line exactly, a
   10 s clip of a 6 s line added words; with a reference, Taewook's voice held across two shots
   (ECAPA 0.710) and one clip scored 0.884 against its reference. Seedance's audio copyright
   filter refused 2 of 5 reference-audio tasks.
5. A provider refusal today ends the lip-sync loop with no video, so the clip fails
   (`rc3_clip_generation.py:539-540`). The intent forbids that for this path.
6. Audio-on renders cost the same as silent ones (probe, $0.61 / 5 s, $0.973 / 8 s).
7. Captions in the final cut come from `dialogueTiming` (`finalCut.ts:121`), made by
   `lipsync_warp.beat_timing(beats, words)` from shipped-audio word times.
8. `word_check` allows CER 0.15 on purpose because STT mishears the odd syllable
   (`lipsync_warp.py:63-70`).

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Gate.** `rc3_native_audio_enabled: bool = False` (`RC3_NATIVE_AUDIO_ENABLED`). Acts only when `rc3_dialogue_lipsync_enabled` is also on (prod: on). Off: every request, prompt and clip field byte-identical to today. | New behaviour default OFF; the reference voices need the dialogue path. |
| D2 | **Which path.** From `rc3_dialogue.shot_lines`: no line → **native effects** (D7). One known speaker → **native single** (D4). Several known speakers, ≤ 3 of them → **native multi** (D5). Any line by `UNKNOWN_SPEAKER` (narrator), or > 3 speakers → today's path unchanged. | Intent: multi-speaker native. A narrator is off screen: a native render would put the narration in a character's mouth. Seedance takes at most 3 audio references (third-party doc claim, fact 3). |
| D3 | **Exact check.** `native_check(expected_lines, words)`: normalized text (`lipsync_warp._norm`, spaces and punctuation dropped) of the clip's transcript equals the script lines joined in order, and the word count matches. CER must be 0. Result on the clip: `nativeCheck: {heard, cer, ok}` per attempt in the lip-sync report. | Intent: exact match (Rafi). Fact 8: strict CER will reject some good clips; for single speaker the reject costs nothing (D4 falls to the warp on the same render); for multi it costs a regeneration. Logged, so the rate is visible. |
| D4 | **Native single.** Same request as today's lip-sync path (fact 1), plus a fixed suffix (D6). Per attempt: transcribe once; D3 passes → ship the render as is (`audioSource: "native"`); D3 fails → today's warp checks on the **same render and transcript** (CER 0.15, warp, swap); warp passes → ship warped (`audioSource: "warp"`); both fail → regenerate, as today (`lipsync_max_regenerations`, budget and cancel checked). Last attempt fails → plain mux on the raw render (`audioSource: "mux"`). | No extra render over today; today's result is the floor. The warp stays untuned (intent: task 4 closes). |
| D5 | **Native multi.** Each speaker gets one reference: their lines' v2 audio in script order, 0.3 s apart, padded to 1.8 s, uploaded beside the TTS cache. `VideoSubmitRequest.reference_audio_urls: list[str]` replaces the single URL in the provider (single stays a list of one); the roster gets `Audio N: {speaker name} (voice).` per speaker; the prompt names every line in order with its speaker (`speak_lines_prompt`, code constant). Check D3; fail → regenerate (same limit, budget, cancel); last fails → plain mux of every line on the raw render, as today. | Fact 3 is the shape the probe proved. Code constants are not LLM prompts (same as `speak_prompt`), so no lockfile. |
| D6 | **Fixed suffix** on every native prompt: `Sound: natural sound effects and ambience of the scene; no music; no speech other than the lines above.` (no-dialogue clips: `…; no music; no speech.`). Code constant. `audio_intent` is **not** sent. | Music belongs to task 2b. `audio_intent` is often Korean or mixed (#1010 measured 25–65 %); sending it would trip the provider text check. Revisit after the sandbox run. |
| D7 | **Native effects (no dialogue).** Render with `generate_audio=True`, no reference audio, D6 suffix. Transcribe; no word heard → ship (`audioSource: "native"`). Any word heard → **one** regeneration (budget and cancel checked first); its check passes → ship it; heard again, or the regeneration is vetoed → strip the audio of the last render and ship silent, as today (`audioSource: "silent"`, `nativeReason: "invented_speech"`). | Rafi 2026-11-20: one re-render. Floor is today's silent clip; at most one extra render per no-dialogue clip. |
| D8 | **Refusal.** A provider refusal (moderation) on a native render re-renders **once** as today's silent request (no reference, `generate_audio=False`) and muxes (`nativeReason: "refused"`). Counted against the cap like any render. | Fact 5 + intent: a refusal must fall back, not fail. |
| D9 | **Captions.** A shipped native clip gets `dialogueTiming = beat_timing(beats, transcript words)`; warp and mux keep today's timing. | Fact 7: the final cut times captions from it. |
| D10 | **Clip doc.** New fields: `audioSource: "native" \| "warp" \| "mux" \| "silent"`, `nativeReason?: "check_failed" \| "invented_speech" \| "refused"`, `referenceAudio: [{speaker, voiceId, url}]` (native single/multi). Native single and multi set `lipsyncStatus: "applied"` (mouth follows the line) and record `lipsyncVoice` as a list and `voiceList`, as #1033 does. `generateAudio` true for every native render. | Keeps the badge, voice-impact and #1033 currency code working without a new status. |
| D11 | **Currency.** The audio path is **not** a clip input: turning the gate on or off stales nothing; old clips stay current (intent). Voice currency unchanged (#1033 rule via `lipsyncVoice`). | Intent: old clips stay as they are. |
| D12 | **Plan timing unchanged.** The video plan keeps #1030 D2–D4 (lengths from measured lines). | Fact 4 says tight lengths keep the words exact; the #1030 lengths are already tight. A change waits for sandbox data. |
| D13 | **PD view.** The Video step's lip-sync badge shows `Seedance 음성` for `audioSource: "native"`; warp and mux badges unchanged; a `silent` / `invented_speech` clip shows `효과음 없음`. New i18n keys; no new controls. | Ease of use: no knobs, reasons visible. |

## 3. Requirements

- R1 Gate off: requests, prompts and clip docs byte-identical to today (golden test on the submit JSON).
- R2 Native single: a D3 pass ships Seedance's audio untouched; a D3 fail on the same render runs the warp with no new render.
- R3 Native multi: one `reference_audio` per speaker, in speaker order, roster `Audio N` lines, every line in the prompt.
- R4 > 3 speakers or any narrator line: today's path, unchanged.
- R5 No-dialogue clip: audio kept when STT hears no word; any word heard → one re-render, then stripped and silent if heard again.
- R6 A refusal re-renders once silent and muxes; the clip never fails for it.
- R7 Every render booked on the ledger; the cap and cancel are checked before every regeneration and the D8 re-render.
- R8 A native clip has `dialogueTiming`; its captions land on the spoken words in the final cut.
- R9 Old clips (no `audioSource`) load, play, and stay current with the gate on.
- R10 The badge (D13) shows for each `audioSource`.

## 4. Data

`.../videoPlans/{planId}/clips/{shotId}`: `audioSource`, `nativeReason`, `referenceAudio` (D10).
Existing fields reused: `generateAudio`, `lipsyncStatus`, `lipsyncVoice`, `voiceList`,
`dialogueTiming`, `lipsyncReportKey` (the report gains `native` per attempt). Reference audio at
`projects/{project}/audio-embed/revoice-ref/{hash}.mp3` (same place as today's padded reference).
No migration; missing fields read as today's clip.

## 5. Out of scope

BGM (task 2b). Re-rendering old clips. Tuning the warp. Sending `audio_intent`. Detecting music
automatically (judged by ear on the sandbox run). Narrator lines in native audio. Changing plan
lengths.

## 6. Proof

- Unit: D2 routing table, D3 exact check (incl. an STT mishearing that fails at CER 0 but passes
  the warp's 0.15), D5 request body with two references, D7 one re-render then strip, D8 re-render, R1
  golden.
- Sandbox run, gate on, paid (go-ahead needed): one run of at least 8 shots covering single,
  multi and no-dialogue. Recorded per clip: `audioSource`, D3 pass rate, refusals, cost. Rafi
  judges by ear: effects present and on the motion, no music, voices match picks. Then the final
  cut with captions.

## 7. Open questions

None. Answered 2026-11-20 (Rafi): D7 gets one re-render; D2 narrator lines stay on today's path.
