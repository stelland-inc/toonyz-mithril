import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { isAdultRequest } from '@/lib/ai/routing';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { recordTextCredit } from '@/lib/ai/recordCredit';
import { mangaSplitStartEndV1 } from '@/lib/ai/prompts/manga';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3-flash-preview";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "storyboard_writing";
// 12-17: an adult (NSFW) project's pages run on a task pinned to Gemini (OpenAI refuses them); see isAdultRequest.
const NSFW_TASK = "nsfw_analysis";
const STAGE = "manga-split-start-end";

interface Clip {
  story: string;
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  soraVideoPrompt: string;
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
  referenceImageIndex?: number;
  referenceImage?: string;
}

interface Scene {
  sceneTitle: string;
  clips: Clip[];
}

interface SplitRequest {
  /** 12-17: true for an adult (NSFW) project; its pages stay on Gemini. */
  isNsfw?: boolean;
  scenes: Scene[];
  apiKey?: string;
}

interface SplitResult {
  originalPrompt: string;
  startPrompt: string;
  endPrompt: string | null;
}

const MAX_RETRIES = 3;
const INITIAL_RETRY_DELAY = 2000;

// Suffix to append to all image prompts
const IMAGE_PROMPT_SUFFIX = "No vfx or visual effects, no dust particles";

function appendSuffix(prompt: string): string {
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

export async function POST(request: NextRequest) {
  try {
    const body: SplitRequest = await request.json();
    const task = isAdultRequest(request.headers, body) ? NSFW_TASK : TASK;
    const { scenes, apiKey: customApiKey } = body;

    if (!scenes || !Array.isArray(scenes) || scenes.length === 0) {
      return NextResponse.json(
        { error: "scenes is required and must be a non-empty array" },
        { status: 400 }
      );
    }

    const apiKey = textApiKey(task, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(task, MODEL) },
        { status: 500 }
      );
    }

    // Collect all image prompts
    const allClips = scenes.flatMap((s) => s.clips);
    const promptList = allClips.map((c) => c.imagePrompt);

    // Build the master prompt (Korean)
    const masterPrompt = mangaSplitStartEndV1.render();

    const responseSchema = {
      type: Type.ARRAY,
      items: {
        type: Type.OBJECT,
        properties: {
          originalPrompt: { type: Type.STRING },
          startPrompt: { type: Type.STRING },
          endPrompt: { type: Type.STRING, nullable: true },
        },
        required: ["originalPrompt", "startPrompt", "endPrompt"],
      },
    };

    // Generate with retry logic
    let attempt = 0;
    while (attempt < MAX_RETRIES) {
      attempt++;
      try {
        const { response, route, usage, attempts } = await callText(task, {
          geminiApiKey: customApiKey,
          params: {
            model: MODEL,
            contents: `${masterPrompt}\n\n**콘티 데이터:**\n${JSON.stringify(promptList)}`,
            config: {
              responseMimeType: "application/json",
              responseSchema: responseSchema,
            },
          },
          meta: {
            stage: STAGE,
            routeKind: 'direct',
            promptVersion: mangaSplitStartEndV1.version,
          },
        });

        await recordTextCredit({
          model: route.model,
          providerId: route.provider,
          usage,
          attempts,
          usageMetadata: response.usageMetadata,
          jobType: "i2v_split_start_end",
        });

        const responseText = response.text?.trim();
        if (!responseText) {
          throw new Error("Empty response from Gemini API");
        }

        // Clean up markdown code blocks if present
        const jsonText = responseText.replace(/```json|```/g, "").trim();
        const splitData = JSON.parse(jsonText) as SplitResult[];

        // Apply split results to scenes
        const updatedScenes = JSON.parse(JSON.stringify(scenes)) as Scene[];
        let flatIdx = 0;

        for (let sIdx = 0; sIdx < updatedScenes.length; sIdx++) {
          for (let cIdx = 0; cIdx < updatedScenes[sIdx].clips.length; cIdx++) {
            if (splitData[flatIdx]) {
              const original = allClips[flatIdx].imagePrompt;
              const aiStart = splitData[flatIdx].startPrompt;
              const aiEnd = splitData[flatIdx].endPrompt;

              if (aiEnd) {
                // Has motion - use split prompts
                updatedScenes[sIdx].clips[cIdx].imagePrompt = appendSuffix(aiStart);
                updatedScenes[sIdx].clips[cIdx].imagePromptEnd = appendSuffix(aiEnd);
              } else {
                // Static scene - keep original, clear end
                updatedScenes[sIdx].clips[cIdx].imagePrompt = appendSuffix(original);
                updatedScenes[sIdx].clips[cIdx].imagePromptEnd = undefined;
              }
            }
            flatIdx++;
          }
        }

        return NextResponse.json({
          scenes: updatedScenes,
          promptProvenance: buildPromptProvenance(mangaSplitStartEndV1, route.model, STAGE),
        });
      } catch (error: unknown) {
        const errorMessage = String(error);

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

        throw error;
      }
    }

    throw new Error("API call failed after all retries.");
  } catch (error: unknown) {
    console.error("Error in manga/split-start-end API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
