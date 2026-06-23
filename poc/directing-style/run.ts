import { GoogleGenAI } from "@google/genai";
import * as fs from "fs";
import * as path from "path";
import * as dotenv from "dotenv";

import { WKW_PRESET } from "./preset";
import { ALL_CARDS, ITMFL_CARD, CHUNGKING_CARD, Card } from "./cards";
import { SCENES, Scene } from "./scenes";
import { assemble, translateForGemini, resolveAspect } from "./translate";
import { validate } from "./validate";

dotenv.config();

const OUT_DIR = path.join(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1")), "out");

function ensureOutDir(): void {
  if (!fs.existsSync(OUT_DIR)) {
    fs.mkdirSync(OUT_DIR, { recursive: true });
  }
}

function timestamp(): string {
  return new Date().toISOString().replace(/[:.]/g, "-").replace("T", "_").slice(0, 19);
}

function getCard(cardId: string): Card {
  const card = ALL_CARDS.find((c) => c.id === cardId);
  if (!card) {
    console.error(`Unknown card id: "${cardId}". Available: ${ALL_CARDS.map((c) => c.id).join(", ")}`);
    process.exit(1);
  }
  return card;
}

function getScene(sceneId: string): Scene {
  const scene = SCENES.find((s) => s.id === sceneId);
  if (!scene) {
    console.error(`Unknown scene id: "${sceneId}". Available: ${SCENES.map((s) => s.id).join(", ")}`);
    process.exit(1);
  }
  return scene;
}

function buildPrompt(card: Card, scene: Scene, baseline: boolean): string {
  if (baseline) {
    const blob =
      "anime style, hand-drawn animation, Wong Kar-wai animated film, Christopher Doyle cinematography reimagined in anime, 35mm anamorphic, practical tungsten light, amber-emerald split-tone, off-centre composition, heavy grain, halation bloom, shallow 85mm depth of field, cheongsam textures, narrow corridor, melancholic atmosphere";
    return `${blob} — Subject: ${scene.subject}. Location: ${scene.location}. Action: ${scene.action}.`;
  }

  const raw = assemble(WKW_PRESET, card, scene);
  return translateForGemini(raw);
}

function printValidation(prompt: string): void {
  const { passed, warnings } = validate(prompt);
  console.log(`\nValidation: ${passed.length}/10 non-negotiables present`);
  if (warnings.length > 0) {
    console.warn("  Warnings:");
    for (const w of warnings) {
      console.warn(`    - ${w}`);
    }
  } else {
    console.log("  All non-negotiables satisfied.");
  }
}

async function runImage(
  client: GoogleGenAI,
  prompt: string,
  outputBasePath: string
): Promise<string> {
  console.log(`\nGenerating image...`);
  console.log(`Prompt (${prompt.length} chars):\n  ${prompt.slice(0, 200)}...`);

  const promptPath = outputBasePath.replace(/\.png$/, "_prompt.txt");
  fs.writeFileSync(promptPath, prompt, "utf-8");
  console.log(`Prompt saved: ${promptPath}`);

  const response = await client.models.generateContent({
    model: "gemini-3.1-flash-image-preview",
    contents: { parts: [{ text: prompt }] },
    config: {
      responseModalities: ["IMAGE"],
      imageConfig: { aspectRatio: "16:9" },
    },
  });

  const candidate = response.candidates?.[0];
  let imageData: string | undefined;
  if (candidate?.content?.parts) {
    for (const part of candidate.content.parts) {
      if (part.inlineData?.data) {
        imageData = part.inlineData.data;
        break;
      }
    }
  }

  if (!imageData) {
    if (response.promptFeedback?.blockReason) {
      throw new Error(`Request blocked: ${response.promptFeedback.blockReason}`);
    }
    throw new Error("No image returned from gemini-3.1-flash-image-preview.");
  }

  const buffer = Buffer.from(imageData, "base64");
  fs.writeFileSync(outputBasePath, buffer);
  console.log(`Image saved: ${outputBasePath}`);
  return imageData;
}

async function runVideo(
  client: GoogleGenAI,
  prompt: string,
  outputBasePath: string,
  imageBase64?: string,
): Promise<void> {
  console.log(`\nGenerating video (Veo 3)${imageBase64 ? " [image-to-video]" : " [text-to-video]"}...`);
  console.log(`Prompt (${prompt.length} chars):\n  ${prompt.slice(0, 200)}...`);

  const promptPath = outputBasePath.replace(/\.mp4$/, "_prompt.txt");
  fs.writeFileSync(promptPath, prompt, "utf-8");
  console.log(`Prompt saved: ${promptPath}`);

  const apiKey = process.env.GEMINI_API_KEY!;
  const VEO3_API_BASE = "https://generativelanguage.googleapis.com/v1beta";

  const instance: Record<string, unknown> = { prompt };
  if (imageBase64) {
    instance.image = { bytesBase64Encoded: imageBase64, mimeType: "image/png" };
  }

  const submitRes = await fetch(`${VEO3_API_BASE}/models/veo-3.1-fast-generate-preview:predictLongRunning?key=${apiKey}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      instances: [instance],
      parameters: { aspectRatio: "16:9", durationSeconds: 4 },
    }),
  });

  if (!submitRes.ok) {
    const err = await submitRes.text();
    throw new Error(`Veo 3 submit failed: ${submitRes.status} ${err}`);
  }

  const operation = await submitRes.json() as { name: string };
  const jobId = operation.name;
  console.log(`Polling video operation: ${jobId}`);

  const POLL_TIMEOUT_MS = 10 * 60 * 1000;
  const deadline = Date.now() + POLL_TIMEOUT_MS;

  let done = false;
  let operationData: Record<string, unknown> = {};
  while (!done) {
    if (Date.now() > deadline) throw new Error("Veo 3 poll timed out after 10 minutes.");
    await new Promise((res) => setTimeout(res, 10000));

    const pollRes = await fetch(`${VEO3_API_BASE}/${jobId}?key=${apiKey}`);
    operationData = await pollRes.json() as Record<string, unknown>;
    done = Boolean(operationData.done);
    console.log(`  Status: ${done ? "done" : "pending"}`);
  }

  if (operationData.error) {
    throw new Error(`Veo 3 generation failed: ${JSON.stringify(operationData.error)}`);
  }

  const samples = (operationData.response as Record<string, unknown>)
    ?.generateVideoResponse as Record<string, unknown>;
  const videoUri = ((samples?.generatedSamples as unknown[])?.[0] as Record<string, unknown>)
    ?.video as Record<string, unknown>;
  const uri = videoUri?.uri as string;

  if (!uri) throw new Error("No video URI in Veo 3 response.");

  const downloadUrl = uri.includes("key=") ? uri : `${uri}&key=${apiKey}`;
  const videoRes = await fetch(downloadUrl);
  if (!videoRes.ok) throw new Error(`Failed to download video: ${videoRes.status}`);

  const buffer = Buffer.from(await videoRes.arrayBuffer());
  fs.writeFileSync(outputBasePath, buffer);
  console.log(`Video saved: ${outputBasePath}`);
}

async function runOne(
  client: GoogleGenAI,
  card: Card,
  scene: Scene,
  opts: { baseline: boolean; video: boolean; i2v: boolean }
): Promise<void> {
  const prompt = buildPrompt(card, scene, opts.baseline);
  printValidation(prompt);

  ensureOutDir();
  const ts = timestamp();
  const suffix = opts.baseline ? "baseline" : card.id;

  if (opts.i2v) {
    // Generate image first, then feed it into Veo 3 as start frame
    const imgFile = path.join(OUT_DIR, `${suffix}_${scene.id}_${ts}.png`);
    const imageBase64 = await runImage(client, prompt, imgFile);
    const vidFile = path.join(OUT_DIR, `${suffix}_${scene.id}_${ts}_i2v.mp4`);
    await runVideo(client, prompt, vidFile, imageBase64);
  } else if (opts.video) {
    const outFile = path.join(OUT_DIR, `${suffix}_${scene.id}_${ts}.mp4`);
    await runVideo(client, prompt, outFile);
  } else {
    const outFile = path.join(OUT_DIR, `${suffix}_${scene.id}_${ts}.png`);
    await runImage(client, prompt, outFile);
  }
}

async function runMatrix(client: GoogleGenAI): Promise<void> {
  console.log("\n=== MATRIX RUN ===");
  const sceneA = SCENES.find((s) => s.id === "scene-a")!;
  const sceneB = SCENES.find((s) => s.id === "scene-b")!;
  const sceneC = SCENES.find((s) => s.id === "scene-c")!;

  const jobs: Array<{ card: Card; scene: Scene; baseline: boolean; label: string }> = [
    { card: ITMFL_CARD, scene: sceneA, baseline: true, label: "scene-a / baseline" },
    { card: ITMFL_CARD, scene: sceneA, baseline: false, label: "scene-a / ITMFL" },
    { card: CHUNGKING_CARD, scene: sceneA, baseline: false, label: "scene-a / Chungking" },
    { card: ITMFL_CARD, scene: sceneB, baseline: false, label: "scene-b / ITMFL" },
    { card: ITMFL_CARD, scene: sceneC, baseline: false, label: "scene-c / ITMFL" },
  ];

  for (const job of jobs) {
    console.log(`\n--- ${job.label} ---`);
    await runOne(client, job.card, job.scene, { baseline: job.baseline, video: false, i2v: false });
  }

  console.log("\n=== MATRIX COMPLETE ===");
}

async function main(): Promise<void> {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    console.error("Error: GEMINI_API_KEY is not set. Copy .env.example to .env and fill in your key.");
    process.exit(1);
  }

  const client = new GoogleGenAI({ apiKey });

  const args = process.argv.slice(2);
  const isMatrix = args.includes("--matrix");
  const isBaseline = args.includes("--baseline");
  const isVideo = args.includes("--video");
  const isI2V = args.includes("--i2v");

  if (isMatrix) {
    await runMatrix(client);
    return;
  }

  const positional = args.filter((a) => !a.startsWith("--"));
  const cardId = positional[0];
  const sceneId = positional[1];

  if (!cardId || !sceneId) {
    console.error(
      "Usage:\n" +
        "  npx tsx run.ts <card-id> <scene-id> [--baseline] [--video]\n" +
        "  npx tsx run.ts -- --matrix\n\n" +
        "Card IDs:  " + ALL_CARDS.map((c) => c.id).join(", ") + "\n" +
        "Scene IDs: " + SCENES.map((s) => s.id).join(", ")
    );
    process.exit(1);
  }

  const card = getCard(cardId);
  const scene = getScene(sceneId);

  console.log(`\nCard: ${card.filmTitle}`);
  console.log(`Scene: ${scene.id} — ${scene.subject}`);
  console.log(`Mode: ${isBaseline ? "baseline" : "layered preset"}${isVideo ? " + video" : ""}`);

  await runOne(client, card, scene, { baseline: isBaseline, video: isVideo, i2v: isI2V });
}

main().catch((err) => {
  console.error("Fatal error:", err);
  process.exit(1);
});
