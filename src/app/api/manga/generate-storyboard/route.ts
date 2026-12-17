import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { resolveTextRoute } from "@/lib/ai/routing";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { fetchImageAsBase64 } from "@/utils/fetchImage";
import { mangaGenerateStoryboardV1 } from '@/lib/ai/prompts/manga';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model passed to the SDK and the model reported as
// resolved in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "storyboard_writing";
const STAGE = "manga-generate-storyboard";

interface MangaPanel {
  id: string;
  imageBase64?: string; // Base64 encoded panel image
  imageUrl?: string; // URL to fetch image from (S3, etc.)
  label: string;
}

interface StoryboardRequest {
  panels: MangaPanel[];
  sourceText?: string; // Optional context text
  storyCondition: string;
  imageCondition: string;
  videoCondition: string;
  soundCondition: string;
  imageGuide?: string;
  videoGuide?: string;
  apiKey?: string; // Optional custom API key
}

interface Part {
  inlineData?: { data: string; mimeType: string };
  text?: string;
}

interface Clip {
  story: string;
  imagePrompt: string;
  videoPrompt: string;
  soraVideoPrompt?: string;
  dialogue: string;
  dialogueEn: string;
  sfx: string;
  sfxEn: string;
  bgm: string;
  bgmEn: string;
  length: string;
  accumulatedTime: string;
  backgroundPrompt: string;
  backgroundId: string;
  referenceImageIndex: number;
}

interface Scene {
  sceneTitle: string;
  clips: Clip[];
}

interface GenerationResult {
  scenes: Scene[];
  voicePrompts: { promptKo: string; promptEn: string }[];
}

const MAX_RETRIES = 3;
const INITIAL_RETRY_DELAY = 2000;

// Suffix to append to all image prompts for cleaner generation
const IMAGE_PROMPT_SUFFIX = "No vfx or visual effects, no dust particles";

function appendImagePromptSuffix(prompt: string): string {
  if (!prompt) return prompt;
  const trimmed = prompt.trim();
  const suffixLower = IMAGE_PROMPT_SUFFIX.toLowerCase();
  const promptLower = trimmed.toLowerCase();

  if (promptLower.endsWith(suffixLower) || promptLower.endsWith(suffixLower + '.')) {
    return trimmed;
  }

  const connector = (trimmed.endsWith('.') || trimmed.endsWith(',')) ? " " : ", ";
  return `${trimmed}${connector}${IMAGE_PROMPT_SUFFIX}`;
}

async function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}


/**
 * Resolve a panel's image data: use existing base64 or fetch from URL.
 */
async function resolvePanelImage(panel: MangaPanel): Promise<string> {
  if (panel.imageBase64) {
    return panel.imageBase64;
  }
  if (panel.imageUrl) {
    const { base64 } = await fetchImageAsBase64(panel.imageUrl);
    return base64;
  }
  throw new Error(`Panel ${panel.id} has no image data or URL`);
}

// Parse required clip count from beginning of source text
// Looks for a number followed by 개/클립/패널/panels/clips in the first 800 chars
function extractRequiredClipCount(text: string): number | null {
  if (!text) return null;
  const prefix = text.slice(0, 800);
  const match = prefix.match(/(\d+)\s*(?:개|클립|패널|panels?|clips?)/i);
  if (match) return parseInt(match[1], 10);
  return null;
}

export async function POST(request: NextRequest) {
  try {
    const body: StoryboardRequest = await request.json();
    const {
      panels,
      sourceText,
      storyCondition,
      imageCondition,
      videoCondition,
      soundCondition,
      imageGuide,
      videoGuide,
      apiKey: customApiKey,
    } = body;

    // Validation
    if (!panels || !Array.isArray(panels) || panels.length === 0) {
      return NextResponse.json(
        { error: "panels is required and must be a non-empty array" },
        { status: 400 }
      );
    }

    if (!textApiKey(TASK, MODEL, customApiKey)) {
      return NextResponse.json(
        { error: textKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const totalPanels = panels.length;
    const requiredClipCount = extractRequiredClipCount(sourceText || '') ?? totalPanels;

    // Build parts array with images and prompt
    const parts: Part[] = [];

    // Resolve all panel images (fetch URLs server-side, use base64 as-is)
    const resolvedImages = await Promise.all(
      panels.map((panel) => resolvePanelImage(panel))
    );

    // Add all panel images
    for (let i = 0; i < resolvedImages.length; i++) {
      parts.push({
        inlineData: {
          data: resolvedImages[i],
          mimeType: "image/jpeg",
        },
      });
    }

    // Build the prompt (Korean detailed prompt matching the reference implementation)
    const prompt = mangaGenerateStoryboardV1.render({
      totalPanels,
      requiredClipCount,
      storyCondition,
      imageCondition,
      imageGuide,
      videoCondition,
      videoGuide,
      soundCondition,
      sourceText,
    });

    parts.push({ text: prompt });

    // Response schema
    const responseSchema = {
      type: Type.OBJECT,
      properties: {
        scenes: {
          type: Type.ARRAY,
          items: {
            type: Type.OBJECT,
            properties: {
              sceneTitle: { type: Type.STRING },
              clips: {
                type: Type.ARRAY,
                items: {
                  type: Type.OBJECT,
                  properties: {
                    story: { type: Type.STRING },
                    imagePrompt: { type: Type.STRING },
                    videoPrompt: {
                      type: Type.STRING,
                      description:
                        "Seedance/default I2V prompt. Preserve the reference image and describe only motion, one camera instruction, lighting/style, and constraints.",
                    },
                    dialogue: { type: Type.STRING },
                    dialogueEn: { type: Type.STRING },
                    sfx: { type: Type.STRING },
                    sfxEn: { type: Type.STRING },
                    bgm: { type: Type.STRING },
                    bgmEn: { type: Type.STRING },
                    length: { type: Type.STRING },
                    accumulatedTime: { type: Type.STRING },
                    backgroundPrompt: { type: Type.STRING },
                    backgroundId: { type: Type.STRING },
                    referenceImageIndex: {
                      type: Type.NUMBER,
                      description: "0-indexed reference to source panel",
                    },
                  },
                  required: [
                    "story",
                    "imagePrompt",
                    "videoPrompt",
                    "dialogue",
                    "dialogueEn",
                    "sfx",
                    "sfxEn",
                    "bgm",
                    "bgmEn",
                    "length",
                    "accumulatedTime",
                    "backgroundPrompt",
                    "backgroundId",
                    "referenceImageIndex",
                  ],
                },
              },
            },
            required: ["sceneTitle", "clips"],
          },
        },
        voicePrompts: {
          type: Type.ARRAY,
          items: {
            type: Type.OBJECT,
            properties: {
              promptKo: { type: Type.STRING },
              promptEn: { type: Type.STRING },
            },
            required: ["promptKo", "promptEn"],
          },
        },
      },
      required: ["scenes", "voicePrompts"],
    };

    // Generate with retry logic
    let attempt = 0;
    while (attempt < MAX_RETRIES) {
      attempt++;
      try {
        // One provider attempt per pass: this loop is the route's only retry layer, as before the move.
        const { response } = await callText(TASK, {
          geminiApiKey: customApiKey,
          params: {
            model: MODEL,
            contents: {
              parts: parts,
            },
            config: {
              responseMimeType: "application/json",
              responseSchema: responseSchema,
            },
          },
          maxRetries: 1,
          meta: { stage: STAGE, routeKind: "direct", promptVersion: mangaGenerateStoryboardV1.version },
        });

        const responseText = response.text?.trim();
        if (!responseText) {
          throw new Error("Empty response from Gemini API");
        }

        // Clean up markdown code blocks if present
        const jsonText = responseText.replace(/```json|```/g, "").trim();
        const result = JSON.parse(jsonText) as GenerationResult;

        // Post-process: Append suffix to all imagePrompts
        result.scenes.forEach((scene) => {
          scene.clips.forEach((clip) => {
            clip.imagePrompt = appendImagePromptSuffix(clip.imagePrompt);
          });
        });

        return NextResponse.json({
          ...result,
          promptProvenance: buildPromptProvenance(mangaGenerateStoryboardV1, resolveTextRoute(TASK, MODEL).model, STAGE),
        });
      } catch (error: unknown) {
        const errorMessage = String(error);

        // Check for transient errors that should be retried
        if (
          errorMessage.includes("503") ||
          errorMessage.includes("overloaded") ||
          errorMessage.includes("UNAVAILABLE") ||
          errorMessage.includes("RESOURCE_EXHAUSTED")
        ) {
          if (attempt < MAX_RETRIES) {
            const delay = INITIAL_RETRY_DELAY * Math.pow(2, attempt - 1);
            console.warn(
              `Attempt ${attempt} failed due to model overload. Retrying in ${delay}ms...`
            );
            await sleep(delay);
            continue;
          }
        }

        // Don't retry on non-transient errors
        throw error;
      }
    }

    throw new Error("API call failed after all retries.");
  } catch (error: unknown) {
    console.error("Error in manga/generate-storyboard API:", error);

    const errorMessage = String(error);

    if (
      errorMessage.includes("503") ||
      errorMessage.includes("overloaded") ||
      errorMessage.includes("UNAVAILABLE")
    ) {
      return NextResponse.json(
        {
          error:
            "The AI model is currently overloaded. Please try again in a few moments.",
        },
        { status: 503 }
      );
    }

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
