import { GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import { NextRequest, NextResponse } from "next/server";
import { callImage, imageApiKey, imageKeyMissingMessage } from "@/lib/ai/imageRouter";
import { recordImageCredit } from "@/lib/ai/recordCredit";

// 12-17 (OpenAI migration): the picture task this route draws; src/lib/ai/routing.ts's switch picks its provider
// (auto: OpenAI gpt-image-2.6-sunburst when its key is set) and model.
const TASK = "prop_image";

interface GenerateImageRequest {
  prompt: string;
  referenceImageBase64?: string; // Legacy: single reference image
  referenceImages?: string[]; // NEW: multiple reference images for guided generation
  aspectRatio?: "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
  customApiKey?: string;
}

const IMAGE_PROMPT_SUFFIX = "No vfx or visual effects, no dust particles";

function appendSuffix(prompt: string): string {
  if (!prompt) return prompt;
  const trimmed = prompt.trim();
  if (trimmed.toLowerCase().endsWith(IMAGE_PROMPT_SUFFIX.toLowerCase())) {
    return trimmed;
  }
  const connector = trimmed.endsWith(".") || trimmed.endsWith(",") ? " " : ", ";
  return `${trimmed}${connector}${IMAGE_PROMPT_SUFFIX}`;
}

export async function POST(request: NextRequest) {
  try {
    let body: GenerateImageRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[generate-prop-image] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { prompt, referenceImageBase64, referenceImages, aspectRatio = "16:9", customApiKey } = body;

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "Prompt is required and must be a string" },
        { status: 400 }
      );
    }

    // Use custom API key if provided, otherwise fall back to environment variable
    const apiKey = imageApiKey(TASK, GEMINI_IMAGE_PRO_MODEL, customApiKey);

    if (!apiKey) {
      return NextResponse.json(
        { error: imageKeyMissingMessage(TASK, GEMINI_IMAGE_PRO_MODEL) },
        { status: 500 }
      );
    }

    // Prepare prompt with suffix
    const finalPrompt = appendSuffix(prompt);

    // Collect all reference images (support both legacy single and new multiple)
    const allReferenceImages: string[] = [];
    if (referenceImages && referenceImages.length > 0) {
      allReferenceImages.push(...referenceImages);
    } else if (referenceImageBase64) {
      allReferenceImages.push(referenceImageBase64);
    }


    // Build content parts
    const parts: Array<{ text: string } | { inlineData: { data: string; mimeType: string } }> = [];

    const parseInlineImage = (refImage: string) => {
      if (refImage.startsWith("data:image/")) {
        const match = refImage.match(/^data:(image\/[a-zA-Z0-9+.-]+);base64,(.*)$/);
        if (match) {
          return { data: match[2], mimeType: match[1] };
        }
      }

      if (refImage.includes("base64,")) {
        const [prefix, data] = refImage.split("base64,");
        const mimeMatch = prefix.match(/data:(image\/[a-zA-Z0-9+.-]+);/);
        return {
          data,
          mimeType: mimeMatch?.[1] || "image/png",
        };
      }

      return { data: refImage, mimeType: "image/png" };
    };

    // Add visual continuity instruction if reference images are provided
    if (allReferenceImages.length > 0) {
      const continuityInstruction = `
STRICT VISUAL CONTINUITY REQUIRED:
Use the attached reference images (manga/anime panels or character designs) as the absolute source
for the visual appearance, character features, clothing, and art style.
Interpret the 2D manga/anime material and expand it into the requested multiple views
while maintaining 100% consistency with the source design.
If references are black and white manga, color them according to typical anime standards.
Do not invent features that contradict these references.
Maintain consistent proportions, facial features, and outfit details across all generated views.
`;
      parts.push({ text: continuityInstruction });

      // Add all reference images
      for (const refImage of allReferenceImages) {
        const { data, mimeType } = parseInlineImage(refImage);
        parts.push({
          inlineData: {
            data,
            mimeType,
          },
        });
      }
    }

    // Add final prompt
    parts.push({ text: `Final Request: ${finalPrompt}` });

    const { response, route, usage, attempts } = await callImage(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: GEMINI_IMAGE_PRO_MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: aspectRatio,
            imageSize: "2K",
          },
        },
      },
      meta: { stage: "prop-design-sheet", routeKind: "direct" },
    });

    // Extract image from response
    for (const candidate of response.candidates || []) {
      if (!candidate.content?.parts) continue;
      for (const part of candidate.content.parts) {
        if (part.inlineData && part.inlineData.data) {
          await recordImageCredit({ jobType: "prop_design_sheet", providerId: route.provider, usage, attempts });
          return NextResponse.json({ imageBase64: part.inlineData.data });
        }
      }
    }

    console.error(
      "[generate-prop-image] No image in response. Full response:",
      JSON.stringify(response, null, 2)
    );
    throw new Error("No image was generated by the model.");
  } catch (error: unknown) {
    console.error("Error in generate_prop_sheet/generate-image API:", error);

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
