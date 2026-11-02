# Text-to-video prompt templates — Stage 8: BgSheetGenerator

Every variable is written as `{name}`.
Loops (glossary entities, character descriptions, beats) show one iteration plus a `[… repeat …]` note.
Built from one filled sample run (2026-10-27), not generated from the builders — if a builder changes, check it against the code.
Literal braces that are part of the prompt itself stay as-is: JSON examples, and `seg_{episode}_{paragraph}` in stage 4 (an output format the model fills, not a variable).

## Stage 8 — BgSheetGenerator

### 8a. Analyze backgrounds

```text
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about settings for design purposes.

      [EXISTING LOCATION GLOSSARY — check every background against this before treating it as new]
      {locationGlossary}

      Rules:
      1. Identify every distinct background where scenes, dialogues, or actions take place. Cover the specific, physical spaces the characters occupy — indoor rooms as well as outdoor and exterior settings (streets, forests, courtyards, battlefields).
      2. Be highly granular. If characters move between rooms or areas within a larger building (e.g., from a throne room to a corridor), each space must be a separate background entry.
      3. Instead of broad locations like 'a castle', identify specific rooms like 'The King's Study', 'The Grand Hall', or 'Arel's Nursery'.
      4. If a location is not explicitly described, **infer its appearance based on the context of the scene, the characters present, their social status, and the overall world-building.** Provide a rich, detailed description for each inferred or described location.
      5. Use one canonical name per physical space. If the same space recurs later in the text, reuse the exact same name — never emit two entries for the same physical space.
      6. For each background, check whether it matches an entry in the EXISTING LOCATION GLOSSARY above — the same physical space, even if described with different words.
         - If it matches, set "matchedLocationId" to that entry's L_ id and set "isNewLocation" to false.
         - If it is genuinely new (not in the glossary), set "isNewLocation" to true and set "matchedLocationId" to an empty string.
         - The glossary is at a coarser granularity than backgrounds: a glossary "Castle" legitimately splits into several new backgrounds (throne room, corridor). Match only when the physical space is the same; otherwise it is new.
         - When uncertain, prefer matching to an existing id over creating a duplicate.
      7. Output the result in the specified JSON format. Do not include any text outside of the JSON structure.

      Novel Text:
      ---
{text}
      ---
      (Text truncated if too long)
    
```

### 8b. Plan 9 angle prompts

```text
First, look at the background image uploaded as master reference. Please generate a list of 9 prompts (N-1 to N-9). The prompts that get called in should work like below, don't add anything or reword.

[CRITICAL: person-exclusion principle - applies to every output string]
Do not include any word that evokes a person/character in any description or prompt string you output. Banned: person, people, body parts (hands/feet/face, etc.), a person implied via shadow or silhouette, traces implying a person's presence such as footprints or a sat-on impression, anthropomorphic phrasing. Include only pure physical description of architecture, objects, lighting, material, and color. This principle applies to the positive prompt text itself, independent of the negative prompt. When choosing an object for N-3/N-4/N-7/N-8, pick a purely physical object (furniture, fixture, structure) and never describe it in relation to a person.

[CRITICAL: novel-view mandate - applies to every output string]
Every prompt must include this clause verbatim: "Same location seen from a NEW camera position — redraw the scene fully at this angle/distance. Do NOT reproduce the reference/master frame composition." The reference/master image is style-only; the model must not copy its composition.

[CRITICAL: distance band + frame-height ratio - applies to every output string]
Every prompt must state its distance band and anchor-object frame-height percentage, exactly as listed below (relative size, not absolute distance).

For N-1: Make a slight closeup of the background. Distance: mid shot, anchor object at ~35% of frame height. No characters, no people. 2d anime background style.
For N-2: Make a worm's eye view low angle version of the background. Distance: near shot, foreground element at ~50% of frame height. No characters, no people. 2d anime background style.
For N-3 and N-4: detect [LARGE NOTICEABLE OBJECT EYE LEVEL] and make a closeup. Distance: mid shot, object at ~40% of frame height. No characters, no people. 2d anime background style.
For N-5: detect corner of the background and make a closeup. Part of the [CEILING/SKY] should be visible. Distance: mid shot, elements at ~30% of frame height. No characters, no people. 2d anime background style.
For N-6: make high angle almost bird's eye view of the background. Distance: far shot, wide coverage with no dominant object. No characters, no people. 2d anime background style.
For N-7 and N-8: detect [LARGE NOTICEABLE OBJECT EYE LEVEL] and make a closeup. Part of the [CEILING/SKY] should be visible. Distance: mid shot, object at ~40% of frame height. No characters, no people. 2d anime background style.
For N-9: detect the [floor/carpet/ocean etc.] and do a macroshot of it. Distance: near shot, macro framing with no depth cue. No characters, no people. 2d anime background style.

CONDITION: Assigned OBJECT for N-3 and N-4 should be different, and assigned OBJECT for N-7 and N-8 should be different.
CONDITION: none of the 9 output prompt strings may contain any word implying a person (person, people, human, man, woman, child, character, figure, silhouette, face, hand, foot, footprint, body, crowd) other than inside the exact negation clause "No characters, no people".
CONDITION: every one of the 9 output prompt strings must include the novel-view clause verbatim and its distance band + frame-height ratio.

Background Description: {backgroundDesc}

Output ONLY a JSON array of exactly 9 prompt strings, in order from N-1 to N-9. Replace all bracket placeholders with actual objects/materials detected from the image.
```
