# Intent: RC3 lines are voiced with one word of direction

- **Author:** mizan
- **Issue:** none yet (audio phase V2 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10, problem P4)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The staging pass (batch 4) knows a great deal about each speaker in a shot:
- what they want or hide (`intent`);
- how their expression starts and ends (`start_nuance` → `end_nuance`);
- how strongly (`intensity`);
- what they react to (`reacts_to`).

The scene state knows whether they are injured. But the voice gets one tag word for the whole line, from one nuance (`rc3_lipsync.performance_tag`):

1. **No change inside a line.** A line that starts calm and ends in panic is read in one emotion. The start→end shift is unused for audio.
2. **Nothing about how it is said.** Hiding a feeling, whispering, shouting, rushing or being hurt cannot reach the voice.
3. **Not reproducible.** No seed and no `voice_settings` are sent. A re-generated line can sound different, and expressive delivery cannot be bounded per character.

## Proposed outcome

**Behind `RC3_VOICE_PERFORMANCE_ENABLED`** (default off; it needs the batch 4 performance gate and the scene graph):

1. **The staging call adds a `line` field** to each speaker's performance. No new call is made, and the template is versioned. The field holds:
   - `addressee`;
   - `conceal` (the nuance felt but hidden);
   - `pace` (slow, normal or fast);
   - `loudness` (whisper to shout).

   Everyone else gets `line: null`.
2. **Code compiles the delivery of each line:**
   - **Segments.** The line splits into sentences, or into clauses when a single sentence changes emotion.
   - **Emotion.** The start nuance and end nuance are spread over the segments. A reaction (`reacts_to`) changes after the first segment; a gradual shift changes at the middle.
   - **Tags.** Each segment gets inline v3 tags for its emotion, a hidden feeling leaking through, the loudness and a vocal condition from the scene state (injured, out of breath). A segment whose tags equal the previous one's gets none.
   - **Settings.** `speed` comes from pace. `stability` comes from the character's Voice Bible expressiveness (robust, natural or creative), so expressive delivery stays within the bounds the PD set for that character. `voice_settings` is sent only when it differs from the voice's own.
   - **Seed.** The seed is derived from the line's digest, so a line re-generated after a cache miss asks for the same take.
   - **Override.** The PD's delivery tag for a job still wins and replaces all of this, as today.
3. **Speech timing uses the same compiled delivery** (batch 10), so the clip reuses the measured line.
4. **The clip records its delivery** (`lipsyncDelivery`: the tagged text, settings and seed). The staging panel shows each speaker's line fields.

## Out of scope

- **`previous_text` / `next_text`:** request stitching is unavailable on eleven_v3 (audit §9).
- **Measuring delivery or identity similarity:** V5. Acceptance tests 2, 3 and 5 need the paid QA run.
- **Multi-speaker lines and the episode dialogue record:** V6.
