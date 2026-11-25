# Intent: RC3 performances are generic labels, and witnesses do not react

- **Author:** mizan
- **Issue:** none yet (batch 4 of the production-workflow redesign; design `docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §5–§6; AU-7)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Acting is free text, and it is lost on the way to the clip.**
- Direction (03) writes acting as Korean prose for the beat's actor only. The package rule `ACTING_SCOPE` forbids acting notes for anyone else.
- Prompt 06 compresses the prose to a label. In the batch 1 run, "짜증 → 헙 → 넋을 잃는다" became "annoyed expression that turns to stunned awe".
- The character's intent never reaches the clip.

**Listeners and witnesses get nothing.**
- In the batch 1 run, Narin listens to Eunho's warning in S03_SH130, and nobody plans her reaction.
- When the boy vanishes in S01_SH070, an off-model girl watches without a planned reaction.

**Nothing separates look-alike expressions.**
- A sinister laugh and a genuine one get the same word.
- So does a smile that hides something and a warm one, and crying in pain and crying in grief.

**Nothing carries emotion from shot to shot,** so a character can jump from tears to a smile with no cause.

Seedance's prompt guide asks for physical cues rather than emotion words.

## Proposed outcome

Behind a default-off gate (`RC3_PERFORMANCE_ENABLED`, on top of `RC3_SCENE_GRAPH_ENABLED`):

1. **The staging pass writes a performance for every character in frame,** listeners and witnesses included. It is the same single call per scene, with a template and schema that add the performance fields. Each performance holds:
   - role;
   - intent (what the character wants or hides);
   - nuance, from a closed vocabulary of about 50 entries: laugh, smile, cry, anger, fear and surprise, cognition, social, neutral attention;
   - intensity, 1–5;
   - the nuance at the start and at the end of the shot;
   - gaze;
   - which event it reacts to.

   Events also get a salience: low, mid or high.
2. **A lexicon maps each nuance to concrete face and body cues, plus the cues that tell it from its look-alikes.** For example, a sinister laugh has eyes that do not crinkle, a steady stare and the chin down, and is "NOT eyes closing or the head thrown back". The lexicon is versioned like a prompt.
3. **Code checks the performances:**
   - every character in frame has a performance (`NO_PERFORMANCE`, warning);
   - a high-salience event seen by a present character in the same zone needs that character's reaction in the same shot or the next (`MISSING_REACTION`, error, sent for repair);
   - a character's start nuance follows their previous end nuance unless an event they could see happened in between (`EMOTION_JUMP`, warning).
4. **Code compiles a PERFORMANCE block per shot from the lexicon** and appends it after the STAGING block in frame and clip prompts. Each in-frame character gets one sentence: intent, start cues → end cues, gaze, NOT cues.
5. **The Direction panel's staging section shows each shot's performances.**

## Out of scope

- **TTS emotion tags from performances** (the audio track; WR R3).
- **Model-based checks that a rendered expression reads as planned** (batch 6).
- **Reaction shots added to the shot list automatically.** The pass can only perform reactions inside the shots direction made; adding shots needs direction's budget.
