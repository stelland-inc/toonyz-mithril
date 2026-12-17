import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from "@/lib/ai/gemini";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import type { Scene, Continuity } from "@/components/Mithril/StoryboardGenerator/types";
import { storyboardReviseSceneSystemV1, storyboardReviseSceneUserV1 } from '@/lib/ai/prompts/storyboard';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "storyboard_writing";
const STAGE = "storyboard-revise-scene";

// Two templates are rendered into one call (system + user). Both ran, so
// both are recorded — attributing the output to one of them would make the
// ledger wrong in the way it exists to prevent (#712).
// 12-17: built per call, because the model that answered depends on the task's routing.
const promptProvenanceFor = (model: string) => [
  buildPromptProvenance(storyboardReviseSceneSystemV1, model, STAGE),
  buildPromptProvenance(storyboardReviseSceneUserV1, model, STAGE),
];

export const maxDuration = 60;

interface ReviseSceneRequest {
  projectId: string;
  sceneIndex: number;
  scene: Scene;
  instruction: string;
  apiKey?: string;
}

type RevisedClipFields = Pick<
  Continuity,
  | "story"
  | "imagePrompt"
  | "videoPrompt"
  | "dialogue"
  | "dialogueEn"
  | "narration"
  | "narrationEn"
  | "sfx"
  | "sfxEn"
  | "backgroundPrompt"
>;

export async function POST(request: NextRequest) {
  try {
    let body: ReviseSceneRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[storyboard/revise-scene] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { scene, instruction, apiKey: bodyApiKey } = body;

    if (!scene || !Array.isArray(scene.clips)) {
      return NextResponse.json(
        { error: "scene with clips array is required" },
        { status: 400 }
      );
    }

    if (!instruction || typeof instruction !== "string" || !instruction.trim()) {
      return NextResponse.json(
        { error: "instruction is required" },
        { status: 400 }
      );
    }

    const apiKey = textApiKey(TASK, MODEL, bodyApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const systemPrompt = storyboardReviseSceneSystemV1.render();

    const userPrompt = storyboardReviseSceneUserV1.render({
      instruction,
      clips: scene.clips.map((c) => ({
        story: c.story,
        imagePrompt: c.imagePrompt,
        videoPrompt: c.videoPrompt,
        dialogue: c.dialogue,
        dialogueEn: c.dialogueEn,
        narration: c.narration,
        narrationEn: c.narrationEn,
        sfx: c.sfx,
        sfxEn: c.sfxEn,
        backgroundPrompt: c.backgroundPrompt,
      })),
    });

    const { response, route } = await callText(TASK, {
      geminiApiKey: bodyApiKey,
      params: {
        model: MODEL,
        contents: [{ role: "user", parts: [{ text: userPrompt }] }],
        config: {
          systemInstruction: { parts: [{ text: systemPrompt }] },
        },
      },
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: storyboardReviseSceneSystemV1.version,
      },
    });

    const rawText = response.candidates?.[0]?.content?.parts?.[0]?.text;
    if (!rawText) {
      throw new Error("No response text from AI");
    }

    const cleanedText = rawText.replace(/```json|```/g, "").trim();
    const parsed = JSON.parse(cleanedText) as { clips: RevisedClipFields[] };

    if (!Array.isArray(parsed.clips)) {
      throw new Error("AI response did not contain a clips array");
    }

    if (parsed.clips.length !== scene.clips.length) {
      return NextResponse.json(
        {
          error: `Clip count mismatch: expected ${scene.clips.length}, got ${parsed.clips.length}`,
        },
        { status: 422 }
      );
    }

    const revisedClips: Continuity[] = scene.clips.map((original, i) => ({
      ...original,
      ...(parsed.clips[i] as Partial<Continuity>),
      // Hard-guard fields that must never change
      imageRef: original.imageRef,
      backgroundId: original.backgroundId,
      length: original.length,
      accumulatedTime: original.accumulatedTime,
    }));

    const revisedScene: Scene = {
      sceneTitle: scene.sceneTitle,
      clips: revisedClips,
    };

    return NextResponse.json({
      revisedScene,
      promptProvenance: promptProvenanceFor(route.model),
    });
  } catch (error: unknown) {
    console.error("[storyboard/revise-scene] Error:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
