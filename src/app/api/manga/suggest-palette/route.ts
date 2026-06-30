import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from "@/lib/ai/gemini";
import { recordTextCredit } from "@/lib/ai/recordCredit";

interface SuggestPaletteCharacter {
  id: string;
  name: string;
  description: string;
  reference_crop: string; // base64 JPEG, no data-URI prefix
}

interface SuggestPaletteRequest {
  characters: SuggestPaletteCharacter[];
  artDirection?: string;
  apiKey?: string;
}

const MANDATORY_ROLES = ["Hair", "Skin", "Eyes", "Outfit"] as const;

const ROLE_FALLBACKS: Record<string, string> = {
  Hair: "#4A3728",
  Skin: "#FDBCB4",
  Eyes: "#4A4A4A",
  Outfit: "#2C3E50",
};

const HEX_RE = /^#[0-9A-Fa-f]{6}$/i;

const paletteSchema = {
  type: Type.OBJECT,
  properties: {
    palettes: {
      type: Type.ARRAY,
      items: {
        type: Type.OBJECT,
        properties: {
          character_id: {
            type: Type.STRING,
            description: "Matches the input character id",
          },
          colors: {
            type: Type.ARRAY,
            items: {
              type: Type.OBJECT,
              properties: {
                role: {
                  type: Type.STRING,
                  description: "Color role e.g. Hair, Skin, Eyes, Outfit, Accent",
                },
                hex: {
                  type: Type.STRING,
                  description: "Hex color value like #RRGGBB",
                },
              },
              required: ["role", "hex"],
            },
          },
        },
        required: ["character_id", "colors"],
      },
    },
  },
  required: ["palettes"],
};

export async function POST(request: NextRequest) {
  try {
    const body: SuggestPaletteRequest = await request.json();
    const { characters, artDirection, apiKey: customApiKey } = body;

    if (!characters || !Array.isArray(characters) || characters.length === 0) {
      return NextResponse.json(
        { error: "characters array is required and must not be empty" },
        { status: 400 }
      );
    }

    for (const c of characters) {
      if (!c.id || !c.name || typeof c.description !== "string" || !c.reference_crop) {
        return NextResponse.json(
          { error: "Each character must have id, name, description, and reference_crop" },
          { status: 400 }
        );
      }
    }

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const prompt = `You are a colorist for a manga adaptation. Assign a distinct, coherent color palette to each character below.
For each character you must output exactly these roles: Hair, Skin, Eyes, Outfit. Optionally add Accent if there's a memorable accessory/highlight color.
Rules:
- Infer plausible hues from the grayscale shading visible in each reference crop (darker values → darker hair/clothing)
- No two characters should share the same Hair color
- The overall cast palette should feel harmonious (genre-appropriate)
${artDirection ? `- Art direction hint: ${artDirection}` : ""}
- All hex values must be valid #RRGGBB format
Respond with JSON only.`;

    const parts: Array<
      { text: string } | { inlineData: { data: string; mimeType: string } }
    > = [];

    for (const character of characters) {
      parts.push({
        inlineData: {
          data: character.reference_crop,
          mimeType: "image/jpeg",
        },
      });
      parts.push({
        text: `Character ID: ${character.id}, Name: ${character.name}, Description: ${character.description}`,
      });
    }

    parts.push({ text: prompt });

    const response = await callGeminiText({
      apiKey,
      params: {
        model: "gemini-3.1-pro-preview",
        contents: { parts },
        config: {
          responseMimeType: "application/json",
          responseSchema: paletteSchema,
          temperature: 0.4,
        },
      },
      meta: { stage: "manga-suggest-palette", routeKind: "direct" },
    });

    await recordTextCredit({
      model: "gemini-3.1-pro-preview",
      usageMetadata: response.usageMetadata,
      jobType: "i2v_suggest_palette",
    });

    const text = response.text?.trim();
    if (!text) throw new Error("Empty response from AI");

    const raw = JSON.parse(text) as {
      palettes: Array<{ character_id: string; colors: { role: string; hex: string }[] }>;
    };

    // Validate and fill fallbacks
    const palettes = raw.palettes.map((entry) => {
      // Validate hex values, replace invalid ones with fallbacks
      const validatedColors = entry.colors.map((c) => ({
        role: c.role,
        hex: HEX_RE.test(c.hex) ? c.hex : (ROLE_FALLBACKS[c.role] ?? "#888888"),
      }));

      // Ensure all 4 mandatory roles exist
      const existingRoles = new Set(validatedColors.map((c) => c.role));
      for (const role of MANDATORY_ROLES) {
        if (!existingRoles.has(role)) {
          validatedColors.push({ role, hex: ROLE_FALLBACKS[role] });
        }
      }

      return { character_id: entry.character_id, colors: validatedColors };
    });

    return NextResponse.json({ success: true, palettes });
  } catch (error: unknown) {
    console.error("Error suggesting palette:", error);
    return NextResponse.json(
      {
        error: "Failed to suggest palette",
        details: normalizeGeminiError(error),
      },
      { status: 500 }
    );
  }
}
