import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { fetchImageAsBase64 } from "@/utils/fetchImage";
import { nsfwRevisePromptSystemV1, nsfwRevisePromptUserV1 } from '@/lib/ai/prompts/misc';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "nsfw_prompt_rewrite";
const STAGE = "nsfw-revise-prompt";

// Two templates are rendered into one call (system + user). Both ran, so
// both are recorded — attributing the output to one of them would make the
// ledger wrong in the way it exists to prevent (#712).
// 12-17: built per call, because the model that answered depends on the task's routing.
const promptProvenanceFor = (model: string) => [
  buildPromptProvenance(nsfwRevisePromptSystemV1, model, STAGE),
  buildPromptProvenance(nsfwRevisePromptUserV1, model, STAGE),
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

    const apiKey = textApiKey(TASK, MODEL);
    if (!apiKey) {
      return NextResponse.json({ error: textKeyMissingMessage(TASK, MODEL) }, { status: 500 });
    }

    const { base64, mimeType } = await fetchImageAsBase64(imageUrl);

    const systemInstruction = nsfwRevisePromptSystemV1.render({ variant });

    const { response, route } = await callText(TASK, {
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
      promptProvenance: promptProvenanceFor(route.model),
    });
  } catch (err: unknown) {
    console.error("[revise-prompt]", err);
    return NextResponse.json({ error: normalizeGeminiError(err) }, { status: 500 });
  }
}
