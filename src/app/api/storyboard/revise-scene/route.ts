import { NextRequest, NextResponse } from "next/server";
import { callGeminiText, normalizeGeminiError } from "@/lib/ai/gemini";
import type { Scene, Continuity } from "@/components/Mithril/StoryboardGenerator/types";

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

    const apiKey = bodyApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const systemPrompt = `You are a storyboard revision assistant. Revise the provided scene clips according to the instruction.
Return a JSON object with a "clips" array (same length as input).
For each clip return ONLY these fields: story, imagePrompt, videoPrompt, dialogue, dialogueEn, narration, narrationEn, sfx, sfxEn, backgroundPrompt.
Preserve exact values for anything not affected by the instruction.
Apply the instruction coherently across ALL clips in the scene.
Output valid JSON only — no markdown fences.`;

    const userPrompt = `Instruction: "${instruction}"

Scene clips (${scene.clips.length} clips):
${JSON.stringify(
  scene.clips.map((c) => ({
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
  null,
  2
)}`;

    const response = await callGeminiText({
      apiKey,
      params: {
        model: "gemini-2.5-flash",
        contents: [{ role: "user", parts: [{ text: userPrompt }] }],
        config: {
          systemInstruction: { parts: [{ text: systemPrompt }] },
        },
      },
      meta: { stage: "storyboard-revise-scene", routeKind: "direct" },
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

    return NextResponse.json({ revisedScene });
  } catch (error: unknown) {
    console.error("[storyboard/revise-scene] Error:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
