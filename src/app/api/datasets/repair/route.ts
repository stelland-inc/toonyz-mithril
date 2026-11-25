import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI, Type } from "@google/genai";
import { recordTextCredit } from "@/lib/ai/recordCredit";

import * as Sentry from "@sentry/nextjs";
interface RepairRequest {
  sourceText: string;
  adaptedScenes: { sceneTitle: string; narrativeBeat: string; charactersFeatured: string[] }[];
  characters: { name: string; description: string }[];
}

export async function POST(request: NextRequest) {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    return NextResponse.json({ error: "GEMINI_API_KEY is not configured" }, { status: 500 });
  }

  const body: RepairRequest = await request.json();
  const { sourceText, adaptedScenes, characters } = body;

  if (characters.length === 0) {
    return NextResponse.json({ repairs: [] });
  }

  const ai = new GoogleGenAI({ apiKey });

  const systemInstruction = `You are fixing character arc fields in a storyboard dataset.

For each character, provide corrected values for:
- want: The character's primary external goal — what they are actively trying to achieve in this story. One concise sentence, specific and grounded in the source text.
- need: The character's psychological gap or internal flaw — what they truly need to grow, meaningfully different from their want. One concise sentence.

If there is not enough information in the source text to determine a field, return an empty string.`;

  const scenesSummary = adaptedScenes
    .map(
      s =>
        `- ${s.sceneTitle}: ${s.narrativeBeat}${s.charactersFeatured.length ? ` (characters: ${s.charactersFeatured.join(", ")})` : ""}`,
    )
    .join("\n") || "(none)";

  const charactersList = characters
    .map(c => `Name: ${c.name}\nDescription: ${c.description}`)
    .join("\n\n");

  const contents = `SOURCE TEXT (excerpt):
${sourceText.slice(0, 2500)}

ADAPTED SCENES SUMMARY:
${scenesSummary}

CHARACTERS TO REPAIR:
${charactersList}

Return corrected want and need for each character.`;

  const responseSchema = {
    type: Type.OBJECT,
    properties: {
      repairs: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            name: { type: Type.STRING },
            want: { type: Type.STRING },
            need: { type: Type.STRING },
          },
          required: ["name", "want", "need"],
        },
      },
    },
    required: ["repairs"],
  };

  try {
    const response = await ai.models.generateContent({
      model: "gemini-3.8-flash",
      contents,
      config: {
        systemInstruction,
        responseMimeType: "application/json",
        responseSchema,
      },
    });

    await recordTextCredit({
      model: "gemini-3.8-flash",
      usageMetadata: response.usageMetadata,
      jobType: "dataset_repair",
    });

    const text = response.text?.trim();
    if (!text) {
      return NextResponse.json({ error: "Empty response from Gemini API" }, { status: 500 });
    }

    const data = JSON.parse(text) as { repairs: { name: string; want: string; need: string }[] };
    return NextResponse.json({ repairs: data.repairs ?? [] });
  } catch (err) {
    Sentry.captureException(err);
    console.error("[datasets/repair] Gemini error:", err);
    return NextResponse.json({ error: "Repair failed" }, { status: 500 });
  }
}
