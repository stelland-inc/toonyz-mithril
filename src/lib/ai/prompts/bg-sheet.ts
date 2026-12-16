import { GEMINI_IMAGE_PRO_MODEL } from '../imageModels';
import { promptTranslateV1 } from './prompt-translate';
import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// generate_bg_sheet/analyze
// ---------------------------------------------------------------------------

export interface BgGlossaryLocation {
  id: string;
  name: string;
  description?: string;
}

export interface BgAnalyzeVars {
  text: string;
  locationGlossary: BgGlossaryLocation[];
}

function renderBgGlossary(locations: BgGlossaryLocation[]): string {
  if (!locations.length) {
    return "(empty — no locations known yet; treat every background as new)";
  }
  return locations
    .map(
      (l) =>
        `- ${l.id} | ${l.name}${l.description ? ` | ${l.description}` : ""}`
    )
    .join("\n");
}

export const bgAnalyzeV1: PromptTemplate<BgAnalyzeVars> = {
  id: 'bg-analyze-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ text, locationGlossary }) => {
    const glossaryHasEntries = locationGlossary.length > 0;
    return `
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about settings for design purposes.

      [EXISTING LOCATION GLOSSARY — check every background against this before treating it as new]
      ${renderBgGlossary(locationGlossary)}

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
         - When uncertain, prefer matching to an existing id over creating a duplicate.${
           glossaryHasEntries
             ? ""
             : "\n         - The glossary is empty, so set isNewLocation to true and matchedLocationId to an empty string for every background."
         }
      7. Output the result in the specified JSON format. Do not include any text outside of the JSON structure.

      Novel Text:
      ---
      ${text.substring(0, 30000)}
      ---
      (Text truncated if too long)
    `;
  },
};

// ---------------------------------------------------------------------------
// generate_bg_sheet/analyze-consistency
// ---------------------------------------------------------------------------

export const bgAnalyzeConsistencyV1: PromptTemplate = {
  id: 'bg-analyze-consistency-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: () => `
      Analyze this background image for the purpose of 3D reconstruction and consistency.
      List the FIXED physical elements that must remain identical in other angles.

      Output Format:
      - ARCHITECTURE: (Style, wall color, floor material, ceiling type, window shape/location)
      - KEY FURNITURE: (List specific items, their exact colors, and their fixed positions relative to each other)
      - LIGHTING: (Source of light, color temperature, shadows)
      - DECOR: (Rugs, curtains, wall art - describe specific patterns/colors)

      Do NOT describe the camera angle. Only describe the static physical reality of the room.
    `,
};

// ---------------------------------------------------------------------------
// generate_bg_sheet/analyze-reference
// ---------------------------------------------------------------------------

export const bgAnalyzeReferenceV1: PromptTemplate = {
  id: 'bg-analyze-reference-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: () => `
      Analyze this background image to identify specific spatial elements for 3D reconstruction and multi-view generation.

      Identify the following:
      - Floor/ground type and material
      - Objects on the left side of the scene
      - Objects on the right side of the scene
      - Objects in the rear/back of the scene
      - Ceiling or sky elements
      - Objects in the top-left diagonal area
      - Objects in the top-right diagonal area

      Be specific about materials, colors, and positions. This will be used to maintain consistency across different camera angles.
    `,
};

// ---------------------------------------------------------------------------
// generate_bg_sheet/plan-prompts
// ---------------------------------------------------------------------------

export interface BgPlanPromptsVars {
  backgroundDesc: string;
}

export const bgPlanPromptsV1: PromptTemplate<BgPlanPromptsVars> = {
  id: 'bg-plan-prompts-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ backgroundDesc }) => `First, look at the background image uploaded as master reference. Please generate a list of 9 prompts (N-1 to N-9). The prompts that get called in should work like below, don't add anything or reword.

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

Background Description: ${backgroundDesc}

Output ONLY a JSON array of exactly 9 prompt strings, in order from N-1 to N-9. Replace all bracket placeholders with actual objects/materials detected from the image.`,
};

// ---------------------------------------------------------------------------
// generate_bg_sheet/generate-from-sketch
// ---------------------------------------------------------------------------

export interface BgFromSketchVars {
  prompt: string;
}

export const bgFromSketchV1: PromptTemplate<BgFromSketchVars> = {
  id: 'bg-from-sketch-v1',
  version: '1.0.0',
  model: GEMINI_IMAGE_PRO_MODEL,
  render: ({ prompt }) => `
        [SYSTEM INSTRUCTION]
        You are an expert digital artist.

        INPUTS:
        - Image 1 (First image provided): Content/Structure Reference. Maintain the pose, composition, and objects from this image exactly.
        - Image 2 (Second image provided): Style Reference. Use the color palette, art style, lighting, and texture from this image.

        TASK:
        Redraw Image 1 using the art style of Image 2.

        RULES:
        1. **IGNORE Image 2's Content**: Do NOT copy the background, characters, or scene details from Image 2. Only copy the *aesthetic*.
        2. **PRESERVE Image 1's Layout**: The output must look like Image 1 in terms of composition.
        3. **Sketch Cleanup**: If Image 1 contains rough sketch lines, refine them into finished art.

        User Description: ${prompt}
      `,
};

// ---------------------------------------------------------------------------
// rc3-background-set (#1121)
//
// Rewrites a background's description (story text) into a set-only description
// the picture is drawn from: the place and what stands in it, with no people,
// names, actions or story. Returns the English for the prompt and a Korean
// rendering for the card. The route checks the output (backgroundSet.ts).
// ---------------------------------------------------------------------------

export const rc3BackgroundSetV1: PromptTemplate<{ description: string }> = {
  id: 'rc3-background-set-v1',
  version: '1.0.0',
  model: promptTranslateV1.model,
  render: ({ description }) => `Rewrite the description of a place as a set description for an AI background image. The picture must show the empty place only. The description may be Korean, English, or a mix, and it often contains story text.

Rules:
1. KEEP: the type of place, its architecture, its fixed elements and their materials, props that belong to the set, light, weather and time of day.
2. DROP: people, character names, actions, dialogue, sounds, events, crowd cues, and story history (for example "the place where ... happened").
3. END with one short phrase saying the place is empty, for example "empty tables and chairs, deserted".
4. "en" is at most 80 words of plain English, written as a single description with no lists. It contains no Korean.
5. "ko" is the same text as "en" in natural Korean.
6. Output only JSON in this shape: {"en": "...", "ko": "..."}

Example of a good "en": "An outdoor resort beach pub with ivy vines on a wooden frame, bar counter with stools, string lights, palm trees, sunset sky fading into night over the sea, empty stools, deserted."

Example input whose story parts must go: "A downtown cafe in Da Nang decorated with ivy, where a lot of Korean is heard. The place where Suah drank condensed milk coffee, talked on the phone with Minhee, and observed Yoonjae for the first time." Keep the downtown cafe decorated with ivy. Drop the Korean being heard, Suah, the coffee drinking, the phone call, Minhee and Yoonjae.

Description:
"""
${description}
"""`,
};

// ---------------------------------------------------------------------------
// generate_bg_sheet/generate-image (ModelsLab z-image-turbo negative prompt)
// ---------------------------------------------------------------------------

export const bgGenerateImageNegativeV1: PromptTemplate = {
  id: 'bg-generate-image-negative-v1',
  version: '1.0.0',
  model: 'z-image-turbo',
  render: () =>
    "text, speech bubbles, word balloons, captions, watermarks, borders, panel borders, letterbox bars, people, person, human, humans, man, woman, child, character, characters, face, faces, body, bodies, figure, figures, silhouette, silhouettes",
};
