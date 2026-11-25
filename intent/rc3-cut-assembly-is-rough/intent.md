# Intent: the cut's assembly is rough

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.4 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** fix (gated: `RC3_ASSEMBLY_ENABLED`, on in `rc3.v3`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **DUR-08: J/L cuts never fired from the page, and an L cut could land after the line.**
  - The final cut page sends every clip with `trimIn 0` and `trimOut` equal to its length. The planner took any trim as the PD's edit, so it never planned an overlap.
  - When the overlap was capped at 2 s, the picture cut moved to 2 s before the clip's end, which can be after the line has ended.
- **DUR-09: captions had no timing rules.** A cue lasted exactly as long as its aligned words. A short line flashed for a fraction of a second, and a long one could not be read in its time.
- **DUR-10: only two joins dipped.** The cut dipped through black at time skips and dream exits only. A scene change was a hard cut.
- **DUR-12: the export was forced to 30 fps.** Seedance renders at 24 fps, so the export repeated frames and juddered.
- **VOX-15: speech text stayed in silent renders.**
  - Mouth rules were off by default.
  - The closed-mouth render stripped only the `speaks: {…}` suffix. A quoted copy of the line elsewhere in the provider prompt stayed.

## Proposed outcome

1. **J/L cuts fire from the page.**
   - A trim within 0.15 s of the clip's own edge counts as untouched.
   - An L cut keeps the picture cut inside the line (`cutAt`). Only the rest of the line plus 0.3 s is laid over the listener.
   - If the listener's own line would cut the speaker off, there is no L cut.
2. **Captions are held long enough to read.**
   - Each cue lasts at least 0.83 s, and long enough to read at 12 characters a second (spaces not counted).
   - A cue first grows into the gap after it, then into the gap before it. It never overlaps another cue or runs past the clip's trim.
   - A cue that still cannot fit is kept as it is and reported on the cut (`assembly.captionsTooShort`). It is never cut.
3. **A scene change dips through black,** as a time skip and a dream exit already do.
4. **The export keeps the clips' frame rate.** It reads the first clip's rate and falls back to 30.
5. **Silent renders are not asked to speak.**
   - `rc3.v3` turns on mouth rules, transitions and J/L cuts.
   - With the switch on, the closed-mouth render also replaces every quoted copy of the line, and every bare copy of a line of six characters or more, with a neutral mark.

## Deviations

- **No structured `speech` field.** The audit's permanent fix for VOX-15 is a structured `speech` field written by the 06 prompt. That field changes the client prompt pack and is not done here. The closing rule is still appended by the handler, and its visual effect is unverified until a paid render.
- **Whole-clip captions are unchanged.** A clip that has one caption and no timed cues keeps it for the whole clip.
- **The caption report is not yet shown on the page.**

## Out of scope

- Cross-dissolves, and any transition other than the dip.
- Re-timing the J lead (0.4 s) and the L lead (0.6 s).
