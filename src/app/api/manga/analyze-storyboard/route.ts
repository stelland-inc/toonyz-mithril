import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { isAdultRequest, resolveTextRoute } from '@/lib/ai/routing';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { recordTextCredit } from '@/lib/ai/recordCredit';
import type {
  ShotSize,
  CameraAngle,
  SubjectPlacement,
  ImpliedMovement,
  CutTransition,
  CameraComposition,
} from '@/components/Mithril/ImageToVideo/ImageToScriptWriter/types';
import { mangaAnalyzeStoryboardV1 } from '@/lib/ai/prompts/manga';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.1-pro-preview";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "storyboard_writing";
// 12-17: an adult (NSFW) project's pages run on a task pinned to Gemini (OpenAI refuses them); see isAdultRequest.
const NSFW_TASK = "nsfw_analysis";
const STAGE = "manga-analyze-storyboard";

interface AnalyzeStoryboardRequest {
  image: string; // base64 encoded annotated image with panel boxes
  panels: Array<{ label: string }>;
  panelCrops?: Array<{ label: string; image: string }>;
  apiKey?: string; // Optional custom API key
  isNsfw?: boolean;
}

const SHOT_SIZE_VALUES: ShotSize[] = ['ECU', 'CU', 'MCU', 'MS', 'MLS', 'WS', 'EWS'];
const CAMERA_ANGLE_VALUES: CameraAngle[] = ['low', 'eye-level', 'high', 'birds-eye', 'worms-eye', 'dutch'];
const SUBJECT_PLACEMENT_VALUES: SubjectPlacement[] = ['left', 'center', 'right', 'foreground', 'background'];
const IMPLIED_MOVEMENT_VALUES: ImpliedMovement[] = ['static', 'push-in', 'pull-out', 'pan-left', 'pan-right', 'tilt-up', 'tilt-down', 'handheld', 'whip-pan', 'crane'];
const CUT_TRANSITION_VALUES: CutTransition[] = ['new-setup', 'match-cut', 'continuous', 'reverse', 'jump-cut'];

interface StoryboardResult {
  panels: Array<{
    label: string;
    script: string;
    cameraComposition?: CameraComposition;
  }>;
}

// Above this many panels, a single one-shot call degrades; split into overlapping windows.
const BATCH_THRESHOLD = 20;
const BATCH_SIZE = 15;

// Schema for structured output
const storyboardSchema = {
  type: Type.OBJECT,
  properties: {
    panels: {
      type: Type.ARRAY,
      description: "Storyboard scripts for each labeled panel",
      items: {
        type: Type.OBJECT,
        properties: {
          label: {
            type: Type.STRING,
            description: "Panel label matching the green box number on the image",
          },
          script: {
            type: Type.STRING,
            description: "Full script text for this panel including VISUAL, DIALOGUE, NARRATION, SFX",
          },
          cameraComposition: {
            type: Type.OBJECT,
            description: "Structured single-panel camera composition, separate from the prose VISUAL line",
            properties: {
              shotSize: {
                type: Type.STRING,
                enum: SHOT_SIZE_VALUES,
                description: "Shot size of the panel",
              },
              angle: {
                type: Type.STRING,
                enum: CAMERA_ANGLE_VALUES,
                description: "Camera angle of the panel",
              },
              framing: {
                type: Type.STRING,
                description: "Framing notes, e.g. 'rule-of-thirds, high headroom'",
              },
              subjectPlacement: {
                type: Type.ARRAY,
                description: "Where the subject sits in the frame",
                items: {
                  type: Type.STRING,
                  enum: SUBJECT_PLACEMENT_VALUES,
                },
              },
              confidence: {
                type: Type.NUMBER,
                description: "Confidence 0..1; lower when the composition is uncertain",
              },
              impliedMovement: {
                type: Type.STRING,
                enum: IMPLIED_MOVEMENT_VALUES,
                description: "Implied camera movement inferred relative to the previous panel in reading order",
              },
              transitionFromPrev: {
                type: Type.STRING,
                enum: CUT_TRANSITION_VALUES,
                description: "Cut transition type from the previous panel in reading order; must be 'new-setup' for the first panel",
              },
            },
            required: ["shotSize", "angle", "framing", "subjectPlacement", "confidence", "impliedMovement", "transitionFromPrev"],
          },
        },
        required: ["label", "script", "cameraComposition"],
      },
    },
  },
  required: ["panels"],
};

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeStoryboardRequest = await request.json();
    const task = isAdultRequest(request.headers, body) ? NSFW_TASK : TASK;
    const { image, panels, panelCrops = [], apiKey: customApiKey, isNsfw = false } = body;

    if (!image || typeof image !== "string") {
      return NextResponse.json(
        { error: "image is required and must be a base64 string" },
        { status: 400 }
      );
    }

    if (!panels || !Array.isArray(panels) || panels.length === 0) {
      return NextResponse.json(
        { error: "panels array is required and must not be empty" },
        { status: 400 }
      );
    }

    const expectedLabels = panels.map((panel) => panel.label);

    const apiKey = textApiKey(task, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(task, MODEL) },
        { status: 500 }
      );
    }

    const fallbackComposition: CameraComposition = {
      shotSize: 'MS',
      angle: 'eye-level',
      framing: '',
      subjectPlacement: [],
      confidence: 0,
      impliedMovement: 'static',
      transitionFromPrev: 'new-setup',
    };

    const analyzeWindow = async (
      windowLabels: string[],
      windowCrops: Array<{ label: string; image: string }>,
      isTrueFirst: boolean
    ): Promise<StoryboardResult['panels']> => {
      const cropLabels = new Set(windowCrops.map((panel) => panel.label));

      const prompt = mangaAnalyzeStoryboardV1.render({
        windowLabels,
        cropLabels,
        isNsfw,
        isTrueFirst,
      });

      const parts: Array<{ text: string } | { inlineData: { data: string; mimeType: string } }> = [
        {
          text: `Full page with green numbered boxes. Required labels: ${windowLabels.join(', ')}.`,
        },
        {
          inlineData: {
            data: image,
            mimeType: 'image/jpeg',
          },
        },
      ];

      for (const panelCrop of windowCrops) {
        parts.push({ text: `Panel ${panelCrop.label} crop:` });
        parts.push({
          inlineData: {
            data: panelCrop.image,
            mimeType: 'image/jpeg',
          },
        });
      }

      parts.push({ text: prompt });

      const { response, route, usage, attempts } = await callText(task, {
        geminiApiKey: customApiKey,
        params: {
          model: MODEL,
          contents: {
            parts,
          },
          config: {
            responseMimeType: "application/json",
            responseSchema: storyboardSchema,
            temperature: 0.2,
          },
        },
        meta: {
          stage: STAGE,
          routeKind: 'direct',
          promptVersion: mangaAnalyzeStoryboardV1.version,
        },
      });

      await recordTextCredit({
        model: route.model,
        providerId: route.provider,
        usage,
        attempts,
        usageMetadata: response.usageMetadata,
        jobType: "i2v_analyze_storyboard",
      });

      const responseText = response.text?.trim();
      if (!responseText) {
        throw new Error("No response text from AI");
      }

      const result: StoryboardResult = JSON.parse(responseText);
      return result.panels || [];
    };

    // Each window (after the first) starts with the last label of the previous window (1-panel overlap),
    // so a batch-first panel still has its true predecessor in context for transitionFromPrev.
    const windows: string[][] = [];
    if (expectedLabels.length <= BATCH_THRESHOLD) {
      windows.push(expectedLabels);
    } else {
      for (let start = 0; start < expectedLabels.length; start += BATCH_SIZE - 1) {
        windows.push(expectedLabels.slice(start, start + BATCH_SIZE));
        if (start + BATCH_SIZE >= expectedLabels.length) break;
      }
    }

    const panelMap = new Map<string, { script: string; cameraComposition: CameraComposition }>();
    for (let w = 0; w < windows.length; w++) {
      const windowLabels = windows[w];
      const windowLabelSet = new Set(windowLabels);
      const windowCrops = panelCrops.filter((crop) => windowLabelSet.has(crop.label));
      const windowPanels = await analyzeWindow(windowLabels, windowCrops, w === 0);
      for (const panel of windowPanels) {
        // First-seen wins: an overlap panel keeps its earlier-window version, where it had a
        // genuine predecessor in context rather than being treated as a batch-first panel.
        if (!panelMap.has(panel.label)) {
          panelMap.set(panel.label, {
            script: panel.script || '',
            cameraComposition: panel.cameraComposition || fallbackComposition,
          });
        }
      }
    }

    const normalizedPanels = expectedLabels.map((label) => {
      const entry = panelMap.get(label);
      return {
        label,
        script: entry?.script || 'VISUAL: [Analysis missing]\nDIALOGUE: \nNARRATION: \nSFX: ',
        cameraComposition: entry?.cameraComposition || fallbackComposition,
      };
    });

    return NextResponse.json({
      success: true,
      panels: normalizedPanels,
      promptProvenance: buildPromptProvenance(mangaAnalyzeStoryboardV1, resolveTextRoute(task, MODEL).model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error analyzing storyboard:", error);
    return NextResponse.json(
      {
        error: "Failed to analyze storyboard",
        details: normalizeGeminiError(error),
      },
      { status: 500 }
    );
  }
}
