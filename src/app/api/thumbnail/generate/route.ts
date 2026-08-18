import { Part } from "@google/genai";
import { NextRequest, NextResponse } from "next/server";
import { callGeminiImage, normalizeGeminiError } from '@/lib/ai/gemini';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';
import { thumbnailGenerateV1 } from '@/lib/ai/prompts/misc';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-2.5-flash-image";
const STAGE = "thumbnail-generate";

interface RequestBody {
  sceneContext: string;
  sceneTitle: string;
  referenceBase64?: string | null;
  referenceUrl?: string | null;
  aspectRatio: "16:9" | "9:16";
  customPrompt?: string;
  customApiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    let body: RequestBody;
    try {
      body = await request.json();
    } catch {
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { sceneTitle, sceneContext, referenceBase64, referenceUrl, aspectRatio, customPrompt, customApiKey } = body;

    if (!sceneContext && !customPrompt) {
      return NextResponse.json(
        { error: "sceneContext or customPrompt is required" },
        { status: 400 }
      );
    }

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const parts: Part[] = [];

    // Resolve reference image: prefer inline base64, fall back to fetching the URL
    let resolvedBase64 = referenceBase64 ?? null;
    let resolvedMimeType = resolvedBase64?.startsWith("/9j/") ? "image/jpeg" : "image/webp";
    if (!resolvedBase64 && referenceUrl) {
      try {
        const imgRes = await fetch(referenceUrl);
        if (imgRes.ok) {
          const buffer = await imgRes.arrayBuffer();
          resolvedBase64 = Buffer.from(buffer).toString("base64");
          resolvedMimeType = imgRes.headers.get("content-type") || resolvedMimeType;
        }
      } catch {
        // Non-fatal — proceed without reference
      }
    }

    parts.push({
      text: thumbnailGenerateV1.render({
        sceneTitle,
        sceneContext,
        hasReference: !!resolvedBase64,
        customPrompt,
      }),
    });

    if (resolvedBase64) {
      parts.push({
        inlineData: {
          data: resolvedBase64,
          mimeType: resolvedMimeType,
        },
      });
    }

    const response = await callGeminiImage({
      apiKey,
      params: {
        model: MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: aspectRatio || "16:9",
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: thumbnailGenerateV1.version },
    });

    const candidate = response.candidates?.[0];
    if (candidate?.content?.parts) {
      for (const part of candidate.content.parts) {
        if (part.inlineData?.data) {
          const imageBase64 = part.inlineData.data;
          try {
            validateImageOutput({ imageBase64 });
          } catch (err) {
            if (err instanceof AIOutputError) {
              return NextResponse.json(
                { error: err.reason, stage: err.stage },
                { status: 422 }
              );
            }
            throw err;
          }
          return NextResponse.json({
            imageBase64,
            promptProvenance: buildPromptProvenance(thumbnailGenerateV1, MODEL, STAGE),
          });
        }
      }
    }

    if (response.promptFeedback?.blockReason) {
      return NextResponse.json(
        { error: `Request blocked: ${response.promptFeedback.blockReason}` },
        { status: 400 }
      );
    }

    if (response.text) {
      return NextResponse.json(
        { error: `Model returned text instead of image: ${response.text}` },
        { status: 500 }
      );
    }

    return NextResponse.json(
      { error: "No image returned from model" },
      { status: 500 }
    );
  } catch (error: unknown) {
    console.error("Thumbnail generate error:", error);
    return NextResponse.json({ error: normalizeGeminiError(error) }, { status: 500 });
  }
}
