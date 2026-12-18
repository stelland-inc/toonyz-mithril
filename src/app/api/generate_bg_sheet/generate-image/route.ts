import { NextRequest, NextResponse } from "next/server";
import { assertNoPersonAssoc, findPersonAssoc } from "@/lib/ai/personExclusion";
import { bgGenerateImageNegativeV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";
import { recordImageCredit } from "@/lib/ai/recordCredit";
import { fetchImageAsBase64 } from "@/utils/fetchImage";
import { callImage } from "@/lib/ai/imageRouter";
import { FLOW_HEADER, TEXT_TO_VIDEO } from "@/lib/ai/openaiImage";
import { resolveImageRoute } from "@/lib/ai/routing";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { canWriteProject } from "@/lib/projectAccess";
import { checkSpend } from "@/lib/credits/spendCheck";

const MODELSLAB_T2I_URL = "https://modelslab.com/api/v6/images/text2img";
const MODEL_ID = "z-image-turbo";
// 12-17 (OpenAI migration): the text-to-video flow's place sheets are the `location_image` task; its switch
// (LOCATION_IMAGE_PROVIDER, then IMAGE_DRAW_PROVIDER, then AI_DEFAULT_PROVIDER; auto = OpenAI when its key is set)
// says whether OpenAI draws them. Every other caller, and the flow when the switch says Gemini, keeps z-image-turbo
// as before: this route never draws with Gemini.
const FLOW_TASK = "location_image";
// Poll often: a 5s step rounded every image up to the next 5s boundary. Total wait stays 120s.
const POLL_INTERVAL_MS = 2000;
const MAX_POLL_ATTEMPTS = 60;

interface GenerateImageRequest {
  prompt: string;
  aspectRatio?: "1:1" | "16:9" | "9:16" | "4:3" | "3:4";
  customApiKey?: string;
  /** Extra negatives prepended to the base set (e.g. style-aware anti-photoreal terms). */
  negativePrompt?: string;
  /** 12-17: the project the place sheet is for, so its cost is booked on the project (else "unknown"). */
  projectId?: string;
  /** 12-17: the picture of the place this one is part of (its home), so the two read as one home (OpenAI only). */
  homeReferenceUrl?: string;
  /** 12-17: the home's name, for the line that asks to keep it. */
  homeName?: string;
  /** 12-18: "connected": the attached place is another one this opens onto, not the home it is part of. */
  homeRelation?: "connected";
  /** 12-18: the names of the places this one opens onto (OpenAI only). */
  connectedPlaces?: string[];
}

/** 12-18: the line for an attached place that this one opens onto. */
function nextDoorLine(name: string): string {
  return (
    `The attached picture is ${name}, a different place that the place to draw opens directly onto. Keep the two ` +
    "consistent where they meet: the same doors and door frames, matching wall and floor finish, colours and light. " +
    "Do not copy the attached picture's framing or what it shows; show the place described above."
  );
}

/** 12-18: the places this one opens onto, by name; a name the person guard refuses is left out, never sent. */
function connectedLine(names: unknown): string {
  const said = (Array.isArray(names) ? names : [])
    .filter((name): name is string => typeof name === "string" && !!name.trim() && !findPersonAssoc(name))
    .map((name) => name.trim().slice(0, 80))
    .slice(0, 8);
  if (said.length === 0) return "";
  return (
    `\n\nThe place described above opens directly onto: ${said.join("; ")}. A door, doorway or passage in the picture ` +
    "leads there. Show only the place described above, never a second room of its own."
  );
}

/** 12-17: the line that asks for a part of a home drawn from the home's picture. */
function homeLine(homeName: string): string {
  return (
    `The attached picture is ${homeName}. The place to draw is part of that same home: keep exactly the same ` +
    "wall finish and wallpaper, floor, ceiling, doors and door frames, windows, kitchen fittings, colours and light, " +
    "as if the camera turned to look at this part of that home. Do not copy the attached picture's framing or what " +
    "it shows; show the place described above."
  );
}

const BASE_NEGATIVE_PROMPT = bgGenerateImageNegativeV1.render();

function aspectRatioToDimensions(aspectRatio: string): { width: number; height: number } {
  const map: Record<string, { width: number; height: number }> = {
    "1:1":  { width: 1024, height: 1024 },
    "16:9": { width: 1280, height: 720 },
    "9:16": { width: 720,  height: 1280 },
    "4:3":  { width: 1024, height: 768 },
    "3:4":  { width: 768,  height: 1024 },
  };
  return map[aspectRatio] ?? { width: 1280, height: 720 };
}

async function pollForResult(fetchUrl: string, apiKey: string): Promise<string> {
  for (let attempt = 1; attempt <= MAX_POLL_ATTEMPTS; attempt++) {
    await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS));

    console.log(`[bg generate-image] poll attempt ${attempt}`);
    const resp = await fetch(fetchUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: apiKey }),
    });

    const data = await resp.json();
    const status = data?.status;

    if (status === "success" && data.output) {
      return Array.isArray(data.output) ? data.output[0] : data.output;
    }
    if (status === "error") {
      throw new Error(`ModelsLab generation failed: ${data.message ?? JSON.stringify(data)}`);
    }
    // "processing" / "pending" → keep polling
  }
  throw new Error(`ModelsLab timed out after ${(MAX_POLL_ATTEMPTS * POLL_INTERVAL_MS) / 1000}s`);
}

async function downloadAsBase64(url: string): Promise<string> {
  const MAX_ATTEMPTS = 20;
  const RETRY_DELAY_MS = 2000;
  const FETCH_TIMEOUT_MS = 20000;

  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
    console.log(`[bg generate-image] download attempt ${attempt}: ${url}`);
    try {
      const resp = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) });
      if (resp.status === 404 && attempt < MAX_ATTEMPTS) {
        await new Promise((r) => setTimeout(r, RETRY_DELAY_MS));
        continue;
      }
      if (!resp.ok) throw new Error(`Failed to download image: ${resp.status}`);
      const buffer = await resp.arrayBuffer();
      return Buffer.from(buffer).toString("base64");
    } catch (err) {
      if (attempt === MAX_ATTEMPTS) throw err;
      console.warn(`[bg generate-image] download attempt ${attempt} failed: ${String(err)}`);
      await new Promise((r) => setTimeout(r, RETRY_DELAY_MS));
    }
  }
  throw new Error(`Failed to download image after ${MAX_ATTEMPTS} attempts`);
}

export async function POST(request: NextRequest) {
  try {
    let body: GenerateImageRequest;
    try {
      body = await request.json();
    } catch {
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { prompt, aspectRatio = "16:9", negativePrompt } = body;
    const projectId = typeof body.projectId === "string" && body.projectId.trim() ? body.projectId.trim() : undefined;

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "Prompt is required and must be a string" },
        { status: 400 }
      );
    }

    // Handoff open item: this route draws on the app's own keys, so it needs a signed-in user; a sheet for a project
    // needs the project's owner (or an admin), as every file route does; and the balance is checked first (#1053).
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }
    if (projectId !== undefined && !(await canWriteProject(session, projectId))) {
      return NextResponse.json({ error: "You cannot draw for this project.", code: "forbidden" }, { status: 403 });
    }
    const spend = await checkSpend(session.userId, session.email);
    if (!spend.allowed) {
      return NextResponse.json(spend.body, { status: 402 });
    }

    // Person-exclusion guard (PD): positive prompt must not evoke a person.
    // z-image's negative prompt does NOT reliably override an affirmative
    // person word in the positive prompt, so reject before dispatch.
    try {
      assertNoPersonAssoc(prompt);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "person-exclusion violation";
      console.warn(`[bg generate-image] person-exclusion rejected prompt: ${msg}`);
      return NextResponse.json({ error: msg }, { status: 400 });
    }

    const negatives = negativePrompt?.trim()
      ? `${negativePrompt.trim()}, ${BASE_NEGATIVE_PROMPT}`
      : BASE_NEGATIVE_PROMPT;

    // 12-17: the text-to-video flow's place sheets are drawn by OpenAI (only that flow: its page sends the
    // X-Mithril-Flow header). It has no negative prompt, so the same negatives are sent as a line the picture must
    // avoid. One attempt, no retry.
    if (request.headers.get(FLOW_HEADER) === TEXT_TO_VIDEO && resolveImageRoute(FLOW_TASK, MODEL_ID).provider === "openai") {
      const text = `${prompt}${connectedLine(body.connectedPlaces)}\n\nDo not include any of these: ${negatives}`;
      let home: { base64: string; mimeType: string } | null = null;
      const homeName = typeof body.homeName === "string" && body.homeName.trim() ? body.homeName.trim() : "the home";
      if (typeof body.homeReferenceUrl === "string" && body.homeReferenceUrl) {
        try {
          home = await fetchImageAsBase64(body.homeReferenceUrl);
        } catch (err) {
          // Drawn without it, as before; the log says so.
          console.warn("[bg generate-image] home picture not used:", err);
        }
      }
      const { response, route, usage, attempts } = await callImage(FLOW_TASK, {
        params: {
          model: MODEL_ID,
          contents: home
            ? { parts: [{ text: `${text}\n\n${body.homeRelation === "connected" ? nextDoorLine(homeName) : homeLine(homeName)}` }, { inlineData: { data: home.base64, mimeType: home.mimeType } }] }
            : text,
          config: { imageConfig: { aspectRatio } },
        },
        meta: { stage: "bg-generate-image", routeKind: "direct", promptVersion: bgGenerateImageNegativeV1.version },
      });
      const imageBase64 = response.candidates?.[0]?.content?.parts?.[0]?.inlineData?.data;
      if (!imageBase64) throw new Error(`No image returned from ${route.model}`);
      await recordImageCredit({ jobType: "background", providerId: route.provider, usage, attempts, projectId });
      return NextResponse.json({
        imageBase64,
        ...(body.homeReferenceUrl ? { homeReference: home ? "used" : "not_used" } : {}),
        promptProvenance: buildPromptProvenance(bgGenerateImageNegativeV1, route.model, 'bg-generate-image'),
      });
    }

    const apiKey = process.env.MODELSLAB_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "MODELSLAB_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const { width, height } = aspectRatioToDimensions(aspectRatio);

    const payload = {
      key: apiKey,
      model_id: MODEL_ID,
      prompt,
      negative_prompt: negatives,
      width,
      height,
      samples: "1",
      num_inference_steps: "31",
      guidance_scale: 7.5,
      safety_checker: false,
      base64: false,
    };

    console.log(`[bg generate-image] initial POST to ${MODELSLAB_T2I_URL}`);
    const resp = await fetch(MODELSLAB_T2I_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(`ModelsLab API error ${resp.status}: ${text}`);
    }

    const data = await resp.json();
    const status = data?.status;

    if (status === "error") {
      throw new Error(`ModelsLab API error: ${data.message ?? JSON.stringify(data)}`);
    }

    let imageUrl: string;

    if (status === "success" && data.output) {
      imageUrl = Array.isArray(data.output) ? data.output[0] : data.output;
    } else if (status === "processing") {
      const fetchUrl = data.fetch_result;
      if (!fetchUrl) throw new Error("ModelsLab returned 'processing' but no fetch_result URL");
      imageUrl = await pollForResult(fetchUrl, apiKey);
    } else {
      throw new Error(`Unexpected ModelsLab response: ${JSON.stringify(data)}`);
    }

    const imageBase64 = await downloadAsBase64(imageUrl);
    await recordImageCredit({ jobType: "background", providerId: "z_image_turbo", projectId });
    return NextResponse.json({
      imageBase64,
      // Not a Gemini wrapper call, so there is no `meta` to carry a version --
      // but the negative prompt is authored template text that shapes the
      // output, so it belongs in the ledger like any other (#712).
      promptProvenance: buildPromptProvenance(bgGenerateImageNegativeV1, MODEL_ID, 'bg-generate-image'),
    });
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/generate-image API:", error);
    if (error instanceof Error) {
      console.error("[bg generate-image] cause:", error.cause);
      console.error("[bg generate-image] stack:", error.stack);
    }

    const errorMessage = String(error);
    if (
      errorMessage.includes("503") ||
      errorMessage.includes("overloaded") ||
      errorMessage.includes("UNAVAILABLE")
    ) {
      return NextResponse.json(
        { error: "The AI model is currently overloaded. Please try again in a few moments." },
        { status: 503 }
      );
    }

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
