import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { recordTextCredit } from '@/lib/ai/recordCredit';

// One canonical location the model can match against.
// id = L_ prefixed variant id from the Stage-01 ID glossary.
interface GlossaryLocation {
  id: string;
  name: string;
  description?: string;
}

interface AnalyzeRequest {
  text: string;
  locationGlossary?: GlossaryLocation[];
}

const analysisSchema = {
  type: Type.OBJECT,
  properties: {
    backgrounds: {
      type: Type.ARRAY,
      description: "List of all distinct settings/locations.",
      items: {
        type: Type.OBJECT,
        properties: {
          name: {
            type: Type.STRING,
            description: "Name of the location or setting.",
          },
          description: {
            type: Type.STRING,
            description: "Detailed description of the setting.",
          },
          isNewLocation: {
            type: Type.BOOLEAN,
            description:
              "true if this background does NOT correspond to any entry in the existing location glossary; false if it matches one.",
          },
          matchedLocationId: {
            type: Type.STRING,
            description:
              "When isNewLocation is false, the L_ id of the matched glossary entry. Empty string when isNewLocation is true.",
          },
        },
        required: ["name", "description", "isNewLocation", "matchedLocationId"],
      },
    },
  },
};

function renderGlossary(locations: GlossaryLocation[]): string {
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

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeRequest = await request.json();
    const { text, locationGlossary = [] } = body;

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
        { status: 400 }
      );
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const glossaryHasEntries = locationGlossary.length > 0;

    const prompt = `
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about settings for design purposes.

      [EXISTING LOCATION GLOSSARY — check every background against this before treating it as new]
      ${renderGlossary(locationGlossary)}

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

    const response = await callGeminiText({
      apiKey,
      params: {
        model: "gemini-2.5-flash",
        contents: prompt,
        config: {
          responseMimeType: "application/json",
          responseSchema: analysisSchema,
        },
      },
      meta: { stage: 'bg-analyze', routeKind: 'direct' },
    });

    await recordTextCredit({
      model: "gemini-2.5-flash",
      usageMetadata: response.usageMetadata,
      jobType: "bg_analyze",
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("No response text from AI");
    }

    // Clean up markdown code blocks if present
    const jsonText = responseText.replace(/```json|```/g, "").trim();
    const result = JSON.parse(jsonText);

    return NextResponse.json(result);
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/analyze API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
