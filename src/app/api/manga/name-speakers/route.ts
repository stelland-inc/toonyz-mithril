/** #1209: one comic page per request. Returns what happens in each panel and who says each line. */
import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from "@/lib/ai/gemini";
import { isAdultRequest, resolveTextRoute } from "@/lib/ai/routing";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { mangaNameSpeakersV1 } from "@/lib/ai/prompts/manga";
import { LINE_KINDS } from "@/components/Mithril/Comic/comicText";
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

const MODEL = "gemini-3.1-pro-preview";
const TASK = "image_analysis";
const NSFW_TASK = "nsfw_analysis";
const STAGE = "manga-name-speakers";
const GROUP_SIZE = 20; // more panels than this in one call degrades, as in analyze-storyboard
const KINDS: readonly string[] = LINE_KINDS;

export const maxDuration = 300;

interface NameSpeakersRequest {
  image: string; // base64 JPEG of the page with numbered panel boxes
  panels: Array<{ crop: string; reading: string }>; // in box-number order
  characters: Array<{ id: string; name: string; description: string }>;
  language: string;
  apiKey?: string;
  isNsfw?: boolean;
}

interface Reply {
  panels: Array<{ number: number; action: string; lines: Array<{ kind: string; speakerId: string; text: string }> }>;
  characterNames: Array<{ id: string; name: string }>;
}

const text = { type: Type.STRING };
const object = (properties: Record<string, object>) => ({ type: Type.OBJECT, properties, required: Object.keys(properties) });
const list = (items: object) => ({ type: Type.ARRAY, items });
const schema = object({
  panels: list(object({
    number: { type: Type.INTEGER },
    action: text,
    lines: list(object({ kind: { type: Type.STRING, enum: [...KINDS] }, speakerId: text, text })),
  })),
  characterNames: list(object({ id: text, name: text })),
});

export async function POST(request: NextRequest) {
  try {
    const body: NameSpeakersRequest = await request.json();
    const task = isAdultRequest(request.headers, body) ? NSFW_TASK : TASK;
    const { image, panels, characters = [], language, apiKey: customApiKey } = body;

    if (!image || !language || !Array.isArray(panels) || panels.length === 0) {
      return NextResponse.json({ error: "image, language and panels are required" }, { status: 400 });
    }
    if (!textApiKey(task, MODEL, customApiKey)) {
      return NextResponse.json({ error: textKeyMissingMessage(task, MODEL) }, { status: 500 });
    }

    const known = new Set(characters.map((c) => c.id));
    const results: Array<{ action: string; missing: boolean; lines: Array<{ kind: string; speakerId?: string; text: string }> }> = [];
    const names: Record<string, string> = {};

    for (let start = 0; start < panels.length; start += GROUP_SIZE) {
      const group = panels.slice(start, start + GROUP_SIZE);
      const prompt = mangaNameSpeakersV1.render({ language, characters, readings: group.map((p) => p.reading) });
      // Numbers in the prompt start at 1 in every group; the page picture keeps the page's own numbers.
      const parts = [
        { text: `Full page. This request covers the boxes numbered ${start + 1} to ${start + group.length}; call them 1 to ${group.length}.` },
        { inlineData: { data: image, mimeType: "image/jpeg" } },
        ...group.flatMap((p, i) => [{ text: `Panel ${i + 1} crop:` }, { inlineData: { data: p.crop, mimeType: "image/jpeg" } }]),
        { text: prompt },
      ];

      const { response, route, usage, attempts } = await callText(task, {
        geminiApiKey: customApiKey,
        params: {
          model: MODEL,
          contents: { parts },
          config: { responseMimeType: "application/json", responseSchema: schema, temperature: 0.1 },
        },
        meta: { stage: STAGE, routeKind: "direct", promptVersion: mangaNameSpeakersV1.version },
      });
      await recordTextCredit({
        model: route.model,
        providerId: route.provider,
        usage,
        attempts,
        usageMetadata: response.usageMetadata,
        jobType: "i2v_name_speakers",
      });

      const reply = JSON.parse(response.text?.trim() || "") as Reply;
      group.forEach((_, i) => {
        const panel = reply.panels.find((p) => p.number === i + 1);
        // A panel the reply left out comes back empty and `missing`, so the client marks it to check.
        results.push({
          missing: !panel,
          action: panel?.action ?? "",
          lines: (panel?.lines ?? []).map((line) => ({
            kind: KINDS.includes(line.kind) ? line.kind : "speech",
            ...(known.has(line.speakerId) ? { speakerId: line.speakerId } : {}),
            text: line.text,
          })),
        });
      });
      for (const c of reply.characterNames ?? []) if (known.has(c.id) && c.name.trim()) names[c.id] = c.name.trim();
    }

    return NextResponse.json({
      success: true,
      panels: results,
      characterNames: names,
      promptProvenance: buildPromptProvenance(mangaNameSpeakersV1, resolveTextRoute(task, MODEL).model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error naming speakers:", error);
    return NextResponse.json({ error: "Failed to name speakers", details: normalizeGeminiError(error) }, { status: 500 });
  }
}
