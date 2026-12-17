import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { resolveTextRoute } from '@/lib/ai/routing';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import type { Scene } from "@/components/Mithril/StoryboardGenerator/types";
import { splitStartEndFramesV1 } from '@/lib/ai/prompts/misc';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "storyboard_writing";
const STAGE = "split-start-end-frames";

interface SplitRequest {
  scenes: Scene[];
  apiKey?: string;
}

interface SplitFrameResult {
  index: number;
  originalPrompt: string;
  startPrompt: string;
  endPrompt: string | null;
}

const MAX_RETRIES = 3;
const INITIAL_RETRY_DELAY = 2000;

async function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Splits existing image prompts into Start/End pairs for motion-heavy clips using Gemini.
 * This is optimized for Vidu video AI which uses start/end frames for video generation.
 */
async function splitStartEndFramesWithRetry(
  scenes: Scene[],
  clientApiKey?: string
): Promise<Scene[]> {
  const apiKey = textApiKey(TASK, MODEL, clientApiKey);
  if (!apiKey) {
    throw new Error(`${textKeyMissingMessage(TASK, MODEL)}. Please provide an API key.`);
  }


  const masterPrompt = splitStartEndFramesV1.render();

  // Flatten all clips' image prompts with indices for reliable matching
  const indexedPrompts: { index: number; prompt: string }[] = [];
  scenes.forEach((scene) => {
    scene.clips.forEach((clip) => {
      indexedPrompts.push({ index: indexedPrompts.length, prompt: clip.imagePrompt });
    });
  });

  const responseSchema = {
    type: Type.ARRAY,
    items: {
      type: Type.OBJECT,
      properties: {
        index: {
          type: Type.INTEGER,
          description: "The index of the prompt from the input array (0-based).",
        },
        originalPrompt: {
          type: Type.STRING,
          description: "The original image prompt (for verification).",
        },
        startPrompt: {
          type: Type.STRING,
          description:
            "The start frame prompt. For static shots, this is the original prompt unchanged.",
        },
        endPrompt: {
          type: Type.STRING,
          nullable: true,
          description:
            "The end frame prompt. Null for static shots that don't need splitting.",
        },
      },
      required: ["index", "originalPrompt", "startPrompt", "endPrompt"],
    },
  };

  let attempt = 0;
  while (attempt < MAX_RETRIES) {
    attempt++;
    try {
      const promptData = indexedPrompts.map((p) => ({ index: p.index, prompt: p.prompt }));
      const { response } = await callText(TASK, {
        geminiApiKey: clientApiKey,
        params: {
          model: MODEL,
          contents: `${masterPrompt}\n\n**콘티 데이터 (index와 prompt 쌍):**\n${JSON.stringify(promptData)}\n\n각 항목의 index를 결과에 그대로 포함시켜 주세요.`,
          config: {
            responseMimeType: "application/json",
            responseSchema: responseSchema,
          },
        },
        meta: {
          stage: STAGE,
          routeKind: 'direct',
          promptVersion: splitStartEndFramesV1.version,
        },
      });

      const jsonText = response.text?.trim();
      if (!jsonText) {
        throw new Error("Empty response from Gemini API");
      }

      const splitResults: SplitFrameResult[] = JSON.parse(jsonText);

      // Create a map from index to split results
      const indexMap = new Map<number, SplitFrameResult>();
      splitResults.forEach((result) => {
        indexMap.set(result.index, result);
      });

      // Apply split results back to scenes using flat index
      let flatIndex = 0;
      const updatedScenes = scenes.map((scene) => ({
        ...scene,
        clips: scene.clips.map((clip) => {
          const currentIndex = flatIndex++;
          const splitResult = indexMap.get(currentIndex);
          if (splitResult) {
            return {
              ...clip,
              imagePrompt: splitResult.startPrompt,
              imagePromptEnd: splitResult.endPrompt || undefined,
            };
          }
          return clip;
        }),
      }));

      return updatedScenes;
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
}

export async function POST(request: NextRequest) {
  try {
    const body: SplitRequest = await request.json();
    const { scenes, apiKey } = body;

    // Validation
    if (!scenes || !Array.isArray(scenes) || scenes.length === 0) {
      return NextResponse.json(
        { error: "Scenes array is required and must not be empty" },
        { status: 400 }
      );
    }

    const result = await splitStartEndFramesWithRetry(scenes, apiKey);

    return NextResponse.json({
      scenes: result,
      promptProvenance: buildPromptProvenance(splitStartEndFramesV1, resolveTextRoute(TASK, MODEL).model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in split_start_end_frames API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}