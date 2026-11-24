import { GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import { NextRequest, NextResponse } from "next/server";
import { callGeminiImage, normalizeGeminiError } from '@/lib/ai/gemini';
import { characterModeV1 } from '@/lib/ai/prompts/character-sheet';
import { validateCharacterSheetOutput } from '@/lib/ai/validators/characterSheet';
import { AIOutputError } from '@/lib/ai/errors';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = GEMINI_IMAGE_PRO_MODEL;
const STAGE = "character-generate-mode";

interface GenerateModeRequest {
  prompt: string;
  masterSheetImageBase64: string;
  modeName: string;
  modeDescription: string;
  styleReferenceBase64?: string;
  customApiKey?: string;
}

interface Part {
  inlineData?: { data: string; mimeType: string };
  text?: string;
}

/**
 * Generate a character mode variation (16:9)
 *
 * Required: Master sheet image as reference for facial consistency
 * Required: Mode name and description
 * Optional: Style reference for art style
 *
 * Output: 16:9 mode sheet showing the character in a different outfit, age, or situation
 * while maintaining facial consistency with the master sheet
 */
export async function POST(request: NextRequest) {
  try {
    let body: GenerateModeRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[generate-mode] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const {
      prompt,
      masterSheetImageBase64,
      modeName,
      modeDescription,
      styleReferenceBase64,
      customApiKey,
    } = body;

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "Prompt is required and must be a string" },
        { status: 400 }
      );
    }

    if (!masterSheetImageBase64 || typeof masterSheetImageBase64 !== "string") {
      return NextResponse.json(
        { error: "masterSheetImageBase64 is required for mode generation" },
        { status: 400 }
      );
    }

    if (!modeName || !modeDescription) {
      return NextResponse.json(
        { error: "modeName and modeDescription are required" },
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

    const parts: Part[] = [];

    // Add master sheet as the primary reference (first image)
    parts.push({
      inlineData: {
        data: masterSheetImageBase64,
        mimeType: "image/png",
      },
    });
    parts.push({
      text: "Use the provided master sheet as the PRIMARY reference for the character. Maintain EXACT consistency with the facial features, hair style, and hair color shown. This is the character's canonical appearance.",
    });

    // Add style reference if provided
    if (styleReferenceBase64) {
      parts.push({
        inlineData: {
          data: styleReferenceBase64,
          mimeType: "image/png",
        },
      });
      parts.push({
        text: "Use the above image as a Style Reference for the art style (stroke, shading, lighting). Do NOT copy the character design from this reference.",
      });
    }

    // Build the mode prompt
    parts.push({
      text: characterModeV1.render({
        modeName,
        modeDescription,
        characterDetails: prompt,
      }),
    });


    const response = await callGeminiImage({
      apiKey,
      params: {
        model: MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: "16:9", // Wide for mode sheet
            imageSize: "1K", // 1K for faster generation
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: characterModeV1.version },
    });

    // Extract image from response
    for (const candidate of response.candidates || []) {
      if (!candidate.content?.parts) continue;
      for (const part of candidate.content.parts) {
        if (part.inlineData && part.inlineData.data) {
          const imageBase64 = part.inlineData.data;
          try {
            validateCharacterSheetOutput({ imageBase64 });
          } catch (err) {
            if (err instanceof AIOutputError) {
              return NextResponse.json(
                { error: err.reason, stage: err.stage },
                { status: 422 }
              );
            }
            throw err;
          }
          return NextResponse.json({
            imageBase64,
            promptProvenance: buildPromptProvenance(characterModeV1, MODEL, STAGE),
          });
        }
      }
    }

    console.error("[generate-mode] No image in response");
    throw new Error("No mode image was generated by the model.");
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/generate-mode API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}