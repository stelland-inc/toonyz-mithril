# Intent: RC3 shots with two speakers ship silent, and dialogue has no record

- **Author:** mizan
- **Issue:** none yet (audio phase V6 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10; problem P6, §3.4, §7.3, acceptance tests 7 and 8)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **A plan job whose shots hold lines by two speakers ships with no dialogue at all.** `rc3_dialogue.job_line` returns `multi_speaker`, and the clip renders silent. An ordinary exchange ("Run!" / "Where?") inside one shot loses both lines.
2. **Dialogue is a property of a clip, not of the episode.**
   - Nothing records who speaks each line, to whom, who listens, whether the speaker is on screen, or which line interrupts which.
   - The audit's attribution test (7) has nothing to compare against.
3. **Every pause in a line is flattened.** Each ellipsis becomes a full stop (`calm_pauses`), so hesitations are lost.
4. **Narration is impossible.** The brief sends `allow_voiceover: false`, and the script check refuses voice-over lines. Turning it on is a choice about the product, and nothing in the voice path would play such a line correctly today.

## Proposed outcome

**Behind `RC3_DIALOGUE_DIRECTOR_ENABLED`** (default off):

1. **An episode dialogue record** (audit §7.3) is built by code when the video plan is made, from the script beats, the direction and the scene graph. No model call is made.
   - **Per line, the record holds:**
     - the line id (beat), shot, plan job and order;
     - the speaker, delivery (spoken or voice-over) and language;
     - whether the speaker is on screen, the addressee (V2) and the listeners;
     - whether the line interrupts the one before (it ended on a dash or an ellipsis), and its pauses;
     - its role in the clip.
   - **Listener reactions** to a line are recorded for the vocal layer (V7).
2. **One mouth per shot.** A plan job lip-syncs at most one line: the first line, when its speaker is on screen.
   - **Later lines** are voiced in their speakers' Voice Bible voices and laid after it in order, as off-screen audio. An interruption starts just before the line it cuts off.
   - **When the first line cannot be lip-synced** (an off-screen speaker first, or narration only), the clip renders with every mouth closed and all its lines are laid in order.
   - **A second speaker who is on screen** but whose mouth cannot move is flagged on the record, for the PD to split the shot.
   - **A line that does not fit** before the clip ends is flagged, not cut.
3. **Pauses.** Ellipses are kept as pauses in the laid lines and, with this gate, in the lip-synced line too. Speech timing (batch 10) measures them.
4. **Captions.** Every laid line gets `dialogueTiming`, so captions and J/L cuts (batch 18) see it.
5. **Attribution check (test 7).** When a cut is made, the record is compared with what each clip voiced: the speaker, and a voice from the Voice Bible when V1 is on. Mismatches are listed on the cut.

**Behind `RC3_VOICEOVER_ENABLED`** (default off; a product decision):

6. **Narration.** The brief allows voice-over and the script check accepts it. A voice-over line is narration and never moves a mouth.

## Out of scope

- **Changing the direction prompt** so it never stages two speakers in one shot: the record flags it instead. The prompt change is the audit's riskiest V6 item and needs the PD's view of the flags first.
- **Rendering listener reactions as sounds:** V7.
- **Lengthening a shot** for its laid lines: speech timing still measures the lip-synced line only.
