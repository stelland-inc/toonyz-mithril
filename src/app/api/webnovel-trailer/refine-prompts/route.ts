import { NextRequest, NextResponse } from "next/server";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { fetchImageAsBase64 } from "@/utils/fetchImage";

interface ClipInput {
  clipId: string;
  imageUrl?: string;        // S3/CDN URL
  imageBase64?: string;     // data URL (e.g. "data:image/jpeg;base64,...")
  currentPrompt: string;
}

interface RefineResult {
  clipId: string;
  action: "kept" | "refined";
  originalPrompt: string;
  refinedPrompt: string;
  reason: string;
}


const systemInstruction = `You are a video prompt alignment specialist for animated story clips.

You will receive:
1. A reference image (the start frame for a video clip)
2. The current video generation prompt written for that clip

Your task:
- Analyze the reference image: identify the PRIMARY subject/focal point (character, object, landscape, etc.), composition, and mood.
- Compare with the text prompt's described subject and action.
- Decide: does the prompt's main subject match what is actually shown in the image?

IMPORTANT: The reference image is a single frame — the clip's "starting moment." The prompt describes multiple shots/actions that continue on from that starting moment. It is normal and expected for the prompt to describe action or additional shots that happen after the image — that is NOT a mismatch.

MATCH criteria (keep prompt unchanged):
- The character described in the prompt is the same character shown in the image (same person = match)
- The prompt's starting state (its first shot) does not physically contradict the image
- The prompt describes action/additional shots that happen after the moment shown in the image (this is the whole point of this system, so it always counts as MATCH)

MISMATCH criteria (rewrite prompt) — ONLY these:
- The image is a B-roll/insert shot (landscape, object close-up, abstract) but the prompt describes a specific character performing an action that could not follow from this starting frame
- The image shows Character A but the prompt describes Character B as the main subject
- A random subject/object not visible anywhere in the image appears as the prompt's STARTING subject (elements that appear later in the prompt's progression are exempt — they don't need to be visible in the image)

If MISMATCH, rewrite the prompt following these rules:
1. Describe what is ACTUALLY visible in the image as the STARTING subject
2. Preserve the mood, tone, emotional atmosphere, camera mode, shot size, AND motion amplitude labels from the original prompt — do not strip or simplify them
3. Keep any camera movement instructions (pan, zoom, dolly, tracking shot, etc.) from the original prompt — they MUST appear at the start
4. Do NOT introduce a STARTING subject not visible in the image (elements that appear later in the prompt's progression are exempt)
5. Do not limit sentence count — preserve the full shot sequence DirectionAnalysis designed

Respond with EXACTLY this JSON format (no markdown, no code fences):
{"action": "kept" | "refined", "refinedPrompt": "...", "reason": "..."}

If kept, set refinedPrompt to the exact original prompt text.
The reason should be one brief sentence explaining your decision.`;

export async function POST(req: NextRequest) {
  try {
    const { clips } = (await req.json()) as { clips: ClipInput[] };

    if (!clips || !Array.isArray(clips) || clips.length === 0) {
      return NextResponse.json({ error: "Missing or empty clips array" }, { status: 400 });
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json({ error: "GEMINI_API_KEY not configured" }, { status: 500 });
    }

    const results: RefineResult[] = [];

    for (const clip of clips) {
      try {
        if (!clip.imageUrl && !clip.imageBase64) {
          throw new Error("No image provided");
        }

        let base64: string;
        let mimeType: string;

        if (clip.imageBase64) {
          // data URL format: "data:<mimeType>;base64,<data>"
          const match = clip.imageBase64.match(/^data:([^;]+);base64,(.+)$/);
          if (!match) throw new Error("Invalid imageBase64 format");
          mimeType = match[1];
          base64 = match[2];
        } else {
          ({ base64, mimeType } = await fetchImageAsBase64(clip.imageUrl!));
        }

        const response = await callGeminiText({
          apiKey,
          params: {
            model: "gemini-2.5-pro",
            config: { systemInstruction },
            contents: [
              {
                role: "user",
                parts: [
                  { inlineData: { mimeType, data: base64 } },
                  {
                    text: `Current video prompt:\n"${clip.currentPrompt}"\n\nAnalyze the reference image above and determine if the prompt's main subject matches what is actually shown. If mismatched, rewrite the prompt to align with the image while preserving mood and camera movement.`,
                  },
                ],
              },
            ],
          },
          meta: { stage: 'webnovel-trailer-refine-prompts', routeKind: 'direct' },
        });

        const raw = (response.candidates?.[0]?.content?.parts?.[0]?.text ?? "")
          .trim()
          .replace(/^```(?:json)?\s*/i, "")
          .replace(/\s*```$/, "");
        const parsed = JSON.parse(raw);

        results.push({
          clipId: clip.clipId,
          action: parsed.action === "refined" ? "refined" : "kept",
          originalPrompt: clip.currentPrompt,
          refinedPrompt: parsed.refinedPrompt || clip.currentPrompt,
          reason: parsed.reason || "",
        });
      } catch (clipErr: unknown) {
        const clipErrMsg = clipErr instanceof Error ? clipErr.message : String(clipErr);
        console.error(`[refine-prompts] clip ${clip.clipId}:`, clipErrMsg);
        results.push({
          clipId: clip.clipId,
          action: "kept",
          originalPrompt: clip.currentPrompt,
          refinedPrompt: clip.currentPrompt,
          reason: `Error: ${clipErrMsg}`,
        });
      }
    }

    return NextResponse.json({ results });
  } catch (err: unknown) {
    console.error("[refine-prompts]", err);
    return NextResponse.json({ error: normalizeGeminiError(err) }, { status: 500 });
  }
}
