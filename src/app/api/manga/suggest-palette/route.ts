import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from "@/lib/ai/gemini";
import { isAdultRequest } from "@/lib/ai/routing";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { mangaSuggestPaletteV1 } from '@/lib/ai/prompts/manga';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.1-pro-preview";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "image_analysis";
// 12-17: an adult (NSFW) project's pages run on a task pinned to Gemini (OpenAI refuses them); see isAdultRequest.
const NSFW_TASK = "nsfw_analysis";
const STAGE = "manga-suggest-palette";

interface SuggestPaletteCharacter {
  id: string;
  name: string;
  description: string;
  reference_crop: string; // base64 JPEG, no data-URI prefix
}

interface SuggestPaletteRequest {
  /** 12-17: true for an adult (NSFW) project; its pages stay on Gemini. */
  isNsfw?: boolean;
  characters: SuggestPaletteCharacter[];
  artDirection?: string;
  apiKey?: string;
}

// Identity anchors — always present. Garments are named per-character (Robe, Cape,
// Sash, …) so each color binds to a specific visible region; a generic "Outfit"
// lets the model re-guess which pixels are which per panel, causing cross-panel drift.
const MANDATORY_ROLES = ["Hair", "Skin", "Eyes"] as const;

const ROLE_FALLBACKS: Record<string, string> = {
  Hair: "#4A3728",
  Skin: "#FDBCB4",
  Eyes: "#4A4A4A",
};

// Used when the model returns no garment role at all.
const GARMENT_FALLBACK = { role: "Robe", hex: "#2C3E50" };

// Generic roles we explicitly reject in favor of garment-specific names.
const GENERIC_GARMENT_ROLES = new Set(["outfit", "accent", "clothing", "clothes"]);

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
                  description:
                    "Body part or SPECIFIC garment name the color applies to: Hair, Skin, Eyes, then one role per visible garment named after that garment (Robe, Cape, Sash, Collar, Hat, Armor, Gloves, Belt). Never use generic 'Outfit' or 'Accent'.",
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
    const task = isAdultRequest(request.headers, body) ? NSFW_TASK : TASK;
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

    const apiKey = textApiKey(task, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(task, MODEL) },
        { status: 500 }
      );
    }

    const prompt = mangaSuggestPaletteV1.render({ artDirection });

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

    const { response, route, usage, attempts } = await callText(task, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: { parts },
        config: {
          responseMimeType: "application/json",
          responseSchema: paletteSchema,
          temperature: 0.4,
        },
      },
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: mangaSuggestPaletteV1.version,
      },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: "i2v_suggest_palette",
    });

    const text = response.text?.trim();
    if (!text) throw new Error("Empty response from AI");

    const raw = JSON.parse(text) as {
      palettes: Array<{ character_id: string; colors: { role: string; hex: string }[] }>;
    };

    // Validate and fill fallbacks
    const identityRoles = new Set<string>(MANDATORY_ROLES);
    const palettes = raw.palettes.map((entry) => {
      // Validate hex values, replace invalid ones with fallbacks
      const validatedColors = entry.colors.map((c) => ({
        role: c.role,
        hex: HEX_RE.test(c.hex) ? c.hex : (ROLE_FALLBACKS[c.role] ?? "#888888"),
      }));

      // Ensure identity roles (Hair/Skin/Eyes) always exist
      const existingRoles = new Set(validatedColors.map((c) => c.role));
      for (const role of MANDATORY_ROLES) {
        if (!existingRoles.has(role)) {
          validatedColors.push({ role, hex: ROLE_FALLBACKS[role] });
        }
      }

      // Guarantee at least one garment role (any role that isn't an identity
      // anchor and isn't a rejected generic label). If the model gave none,
      // fall back to a single Robe so downstream color-region mapping has an
      // explicit garment to bind to.
      const hasGarment = validatedColors.some(
        (c) => !identityRoles.has(c.role) && !GENERIC_GARMENT_ROLES.has(c.role.trim().toLowerCase())
      );
      if (!hasGarment) {
        validatedColors.push({ ...GARMENT_FALLBACK });
      }

      return { character_id: entry.character_id, colors: validatedColors };
    });

    return NextResponse.json({
      success: true,
      palettes,
      promptProvenance: buildPromptProvenance(mangaSuggestPaletteV1, route.model, STAGE),
    });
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
