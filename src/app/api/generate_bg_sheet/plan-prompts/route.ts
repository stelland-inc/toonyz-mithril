import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { recordTextCredit } from '@/lib/ai/recordCredit';
import { findPersonAssoc, personAssocMessage } from '@/lib/ai/personExclusion';

const MAX_PLAN_ATTEMPTS = 3;

interface PlanPromptsRequest {
  imageBase64: string;
  backgroundDesc: string;
  customApiKey?: string;
}

// Schema for structured prompt list output
const promptListSchema = {
  type: Type.ARRAY,
  items: { type: Type.STRING },
  description: "Array of 9 prompts for each camera angle",
};

export async function POST(request: NextRequest) {
  try {
    const body: PlanPromptsRequest = await request.json();
    const { imageBase64, backgroundDesc, customApiKey } = body;

    if (!imageBase64 || typeof imageBase64 !== "string") {
      return NextResponse.json(
        { error: "imageBase64 is required and must be a string" },
        { status: 400 }
      );
    }

    if (!backgroundDesc || typeof backgroundDesc !== "string") {
      return NextResponse.json(
        { error: "backgroundDesc is required and must be a string" },
        { status: 400 }
      );
    }

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const masterPrompt = `First, look at the background image uploaded as master reference. Please generate a list of 9 prompts (N-1 to N-9). The prompts that get called in should work like below, don't add anything or reword.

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

Output ONLY a JSON array of exactly 9 prompt strings, in order from N-1 to N-9. Replace all bracket placeholders with actual objects/materials detected from the image.`;

    // Regenerate from the planner when any prompt slips a person-associated
    // word past the master-prompt instruction (PD person-exclusion principle).
    let prompts: string[] | null = null;
    let lastViolation: string | null = null;

    for (let attempt = 1; attempt <= MAX_PLAN_ATTEMPTS; attempt++) {
      const correction = lastViolation
        ? `\n\nYour previous attempt included the banned word "${lastViolation}" in a prompt. Regenerate all 9 prompts with pure physical description only — no person-associated words.`
        : "";

      const response = await callGeminiText({
        apiKey,
        params: {
          model: "gemini-2.5-flash",
          contents: [
            {
              inlineData: {
                mimeType: "image/jpeg",
                data: imageBase64,
              },
            },
            { text: masterPrompt + correction },
          ],
          config: {
            responseMimeType: "application/json",
            responseSchema: promptListSchema,
          },
        },
        meta: { stage: 'bg-plan-prompts', routeKind: 'direct' },
      });

      await recordTextCredit({
        model: "gemini-2.5-flash",
        usageMetadata: response.usageMetadata,
        jobType: "bg_plan_prompts",
      });

      const text = response.text;
      if (!text) {
        throw new Error("No prompts returned from AI");
      }

      const parsed = JSON.parse(text) as string[];

      // Ensure we have exactly 9 prompts
      if (!Array.isArray(parsed) || parsed.length !== 9) {
        throw new Error("Expected exactly 9 prompts from AI");
      }

      const violation = parsed.map((p) => findPersonAssoc(p)).find(Boolean) ?? null;
      if (!violation) {
        prompts = parsed;
        break;
      }
      lastViolation = violation;
      console.warn(
        `[bg-plan-prompts] attempt ${attempt}/${MAX_PLAN_ATTEMPTS} rejected — person-associated keyword: ${violation}`
      );
    }

    if (!prompts) {
      console.warn(
        `[bg-plan-prompts] gave up after ${MAX_PLAN_ATTEMPTS} attempts — last person-associated keyword: ${lastViolation}`
      );
      // lastViolation is always set when prompts is null (loop only leaves it
      // unset on success, which breaks out with prompts populated).
      throw new Error(personAssocMessage(lastViolation ?? "person"));
    }

    return NextResponse.json({ prompts });
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/plan-prompts API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}