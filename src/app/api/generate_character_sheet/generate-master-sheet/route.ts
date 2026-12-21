import { GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callImage, imageApiKey, imageKeyMissingMessage } from '@/lib/ai/imageRouter';
import { validateCharacterSheetOutput } from '@/lib/ai/validators/characterSheet';
import { AIOutputError } from '@/lib/ai/errors';
import { characterMasterSheetV1 } from "@/lib/ai/prompts/character-sheet";
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";
import { recordImageCredit } from "@/lib/ai/recordCredit";
import { appendStyleLock } from "@/lib/ai/styleLock";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = GEMINI_IMAGE_PRO_MODEL;
// 12-17 (OpenAI migration): the picture task this route draws; src/lib/ai/routing.ts's switch picks its provider
// (auto: OpenAI gpt-image-2.6-sunburst when its key is set) and model.
const TASK = "character_sheet_image";
const STAGE = "character-master-sheet";

interface GenerateMasterSheetRequest {
  characterName: string;
  prompt: string;
  profileImageBase64: string;
  styleReferenceBase64?: string;
  /** User-uploaded references and picked mannequin templates, in send order. */
  referenceImagesBase64?: string[];
  /** Hidden world/genre rules derived from the story; appended to the prompt, never shown in the UI. */
  styleLock?: string;
  customApiKey?: string;
}

interface Part {
  inlineData?: { data: string; mimeType: string };
  text?: string;
}

/**
 * Generate a character master sheet (16:9, 4 views)
 *
 * Required: Profile image as reference for facial consistency
 * Optional: Style reference for art style
 *
 * Output: 16:9 character sheet with:
 * - Full body front view
 * - Face closeup front view
 * - Face closeup side view
 * - Face closeup 3/4 view (or back view)
 */
export async function POST(request: NextRequest) {
  try {
    let body: GenerateMasterSheetRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[generate-master-sheet] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { characterName, prompt, profileImageBase64, styleReferenceBase64, referenceImagesBase64, styleLock, customApiKey } = body;

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "Prompt is required and must be a string" },
        { status: 400 }
      );
    }

    if (!characterName || typeof characterName !== "string") {
      return NextResponse.json(
        { error: "characterName is required and must be a string" },
        { status: 400 }
      );
    }

    if (!profileImageBase64 || typeof profileImageBase64 !== "string") {
      return NextResponse.json(
        { error: "profileImageBase64 is required for master sheet generation" },
        { status: 400 }
      );
    }

    const apiKey = imageApiKey(TASK, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: imageKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const parts: Part[] = [];

    // Add profile image as the primary reference (first image)
    parts.push({
      inlineData: {
        data: profileImageBase64,
        mimeType: "image/png",
      },
    });
    parts.push({
      text: "Use the provided profile image as the PRIMARY visual reference for the character design. Maintain exact consistency with the hair style, hair color, eye color, and facial features shown.",
    });

    // Additional references: user uploads first, mannequin templates last. The
    // profile above stays the identity anchor — these only inform outfit, pose and
    // proportions, so they must not override the face.
    for (const referenceBase64 of referenceImagesBase64 || []) {
      if (!referenceBase64) continue;
      parts.push({
        inlineData: {
          data: referenceBase64,
          mimeType: "image/png",
        },
      });
    }
    if ((referenceImagesBase64 || []).length > 0) {
      parts.push({
        text: "Use the above additional images as references for outfit, silhouette, pose and proportions only. The face and hair must follow the profile image, not these references.",
      });
    }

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

    // Build the master sheet prompt
    parts.push({ text: characterMasterSheetV1.render({ characterName, characterDetails: appendStyleLock(prompt, styleLock) }) });


    const { response, route, usage, attempts } = await callImage(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: "16:9", // Wide for character sheet
            imageSize: "2K", // Higher resolution for detail
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: characterMasterSheetV1.version },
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
          await recordImageCredit({ jobType: "character_sheet_master", providerId: route.provider, usage, attempts });
          return NextResponse.json({
            imageBase64,
            promptProvenance: buildPromptProvenance(characterMasterSheetV1, route.model, STAGE),
          });
        }
      }
    }

    console.error("[generate-master-sheet] No image in response");
    throw new Error("No master sheet was generated by the model.");
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/generate-master-sheet API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}