import { NextRequest, NextResponse } from "next/server";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { fetchImageAsBase64 } from "@/utils/fetchImage";
import { nsfwRevisePromptSystemV1, nsfwRevisePromptUserV1 } from '@/lib/ai/prompts/misc';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash";
const STAGE = "nsfw-revise-prompt";

// Two templates are rendered into one call (system + user). Both ran, so
// both are recorded — attributing the output to one of them would make the
// ledger wrong in the way it exists to prevent (#712).
const PROMPT_PROVENANCE = [
  buildPromptProvenance(nsfwRevisePromptSystemV1, MODEL, STAGE),
  buildPromptProvenance(nsfwRevisePromptUserV1, MODEL, STAGE),
];

interface RequestBody {
  imageUrl: string;       // S3 URL of the finalized image
  currentPrompt: string;  // Video prompt written for Variant A
  variant: "B" | "C";
}


export async function POST(req: NextRequest) {
  try {
    const body: RequestBody = await req.json();
    const { imageUrl, currentPrompt, variant } = body;

    if (!imageUrl || !currentPrompt || !variant) {
      return NextResponse.json({ error: "Missing imageUrl, currentPrompt, or variant" }, { status: 400 });
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json({ error: "GEMINI_API_KEY not configured" }, { status: 500 });
    }

    const { base64, mimeType } = await fetchImageAsBase64(imageUrl);

    const systemInstruction = nsfwRevisePromptSystemV1.render({ variant });

    const response = await callGeminiText({
      apiKey,
      params: {
        model: MODEL,
        config: { systemInstruction },
        contents: [
          {
            role: "user",
            parts: [
              { inlineData: { mimeType, data: base64 } },
              {
                text: nsfwRevisePromptUserV1.render({ currentPrompt, variant }),
              },
            ],
          },
        ],
      },
      meta: {
        stage: STAGE,
        routeKind: 'direct',
        promptVersion: nsfwRevisePromptSystemV1.version,
      },
    });

    const revised = response.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "";
    if (!revised) {
      return NextResponse.json({ error: "No revised prompt returned" }, { status: 500 });
    }

    return NextResponse.json({
      revisedPrompt: revised,
      promptProvenance: PROMPT_PROVENANCE,
    });
  } catch (err: unknown) {
    console.error("[revise-prompt]", err);
    return NextResponse.json({ error: normalizeGeminiError(err) }, { status: 500 });
  }
}
