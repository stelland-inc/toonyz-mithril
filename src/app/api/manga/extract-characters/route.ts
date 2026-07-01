import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from "@/lib/ai/gemini";
import { recordTextCredit } from "@/lib/ai/recordCredit";

// The client sends one window (~12 panels) per request, so each call is a single
// vision request to Gemini. Give it headroom — vision calls can run 30-60s.
export const maxDuration = 120;

interface RosterMember {
  id: string;
  name: string;
  description: string;
  reference_panel_id: string;
}

interface InputPanel {
  panel_id: string;
  crop_url?: string; // S3/CloudFront URL of the panel crop (preferred — keeps the request body small)
  crop_image?: string; // low-res base64 fallback for panels without an S3 crop
  script_text: string;
}

// Panel with its crop already resolved to inline bytes, ready for Gemini.
interface ResolvedPanel {
  panel_id: string;
  data: string; // base64
  mime_type: string;
  script_text: string;
}

interface PanelAssignment {
  panel_id: string;
  character_ids: string[];
}

interface ExtractCharactersRequest {
  roster_so_far: RosterMember[];
  panels: InputPanel[];
  apiKey?: string;
}

interface WindowResult {
  roster: RosterMember[];
  panel_assignments: PanelAssignment[];
}

const windowSchema = {
  type: Type.OBJECT,
  properties: {
    roster: {
      type: Type.ARRAY,
      description: "Full accumulated character roster after processing this window",
      items: {
        type: Type.OBJECT,
        properties: {
          id: {
            type: Type.STRING,
            description: "Stable unique ID like CHAR_001, CHAR_002, etc.",
          },
          name: {
            type: Type.STRING,
            description: "Short descriptive name for the character based on visual traits",
          },
          description: {
            type: Type.STRING,
            description: "Visual description: hair, clothing, distinguishing features",
          },
          reference_panel_id: {
            type: Type.STRING,
            description: "panel_id where this character appears large, clear, and isolated",
          },
        },
        required: ["id", "name", "description", "reference_panel_id"],
      },
    },
    panel_assignments: {
      type: Type.ARRAY,
      description: "Character assignment for every panel in this window",
      items: {
        type: Type.OBJECT,
        properties: {
          panel_id: {
            type: Type.STRING,
            description: "Matches the input panel_id",
          },
          character_ids: {
            type: Type.ARRAY,
            description: "IDs from the roster that appear in this panel",
            items: { type: Type.STRING },
          },
        },
        required: ["panel_id", "character_ids"],
      },
    },
  },
  required: ["roster", "panel_assignments"],
};

const WINDOW_SIZE = 12;

// Resolve a single input panel's crop to inline base64 bytes. Prefers fetching
// the S3 crop URL server-side (so the request body stays tiny); falls back to an
// inline base64 crop when no URL is available.
async function resolvePanel(panel: InputPanel): Promise<ResolvedPanel | null> {
  if (panel.crop_url) {
    try {
      const res = await fetch(panel.crop_url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = Buffer.from(await res.arrayBuffer());
      const mime = res.headers.get("content-type") || "image/webp";
      return {
        panel_id: panel.panel_id,
        data: buf.toString("base64"),
        mime_type: mime,
        script_text: panel.script_text,
      };
    } catch (e) {
      console.warn(`[extract-characters] Failed to fetch crop for ${panel.panel_id}:`, e);
      // fall through to inline crop if present
    }
  }
  if (panel.crop_image) {
    return {
      panel_id: panel.panel_id,
      data: panel.crop_image,
      mime_type: "image/jpeg",
      script_text: panel.script_text,
    };
  }
  return null;
}

async function processWindow(
  apiKey: string,
  rosterSoFar: RosterMember[],
  panels: ResolvedPanel[]
): Promise<WindowResult> {
  const rosterJson = JSON.stringify(rosterSoFar, null, 2);
  const panelSummaries = panels
    .map((p) => `panel_id=${p.panel_id}\nscript:\n${p.script_text}`)
    .join("\n\n---\n\n");

  const prompt = `You are building a stable character roster for a manga chapter.

## Current Roster (${rosterSoFar.length} members)
${rosterSoFar.length === 0 ? "(empty — this is the first window)" : rosterJson}

## Your Task
Analyze the ${panels.length} panels in this window. For each panel:
1. Match characters to existing roster members using visual traits and [Visual Subject] tags in the script.
2. Only add a NEW roster entry when a genuinely new **recurring** character appears (not a one-off background figure).
3. Suppress extras and crowd members (they may appear once and never recur — omit them or set recurring=false logic).
4. Set reference_panel_id to the panel where the character is best visible (large, clear, isolated).
5. Keep IDs stable — never rename or re-ID an existing member.
6. New IDs must follow the pattern CHAR_NNN (e.g., CHAR_001, CHAR_002, continuing from the highest existing ID).
7. Every input panel_id must appear in panel_assignments exactly once.

## Panel Scripts
${panelSummaries}

Return the complete updated roster plus one assignment entry per panel.`;

  const parts: Array<
    { text: string } | { inlineData: { data: string; mimeType: string } }
  > = [];

  for (const panel of panels) {
    parts.push({ text: `Panel ${panel.panel_id} crop:` });
    parts.push({
      inlineData: {
        data: panel.data,
        mimeType: panel.mime_type,
      },
    });
  }

  parts.push({ text: prompt });

  const response = await callGeminiText({
    apiKey,
    params: {
      model: "gemini-3.1-pro-preview",
      contents: { parts },
      config: {
        responseMimeType: "application/json",
        responseSchema: windowSchema,
        temperature: 0.1,
      },
    },
    meta: { stage: "manga-extract-characters", routeKind: "direct" },
  });

  await recordTextCredit({
    model: "gemini-3.1-pro-preview",
    usageMetadata: response.usageMetadata,
    jobType: "i2v_extract_characters",
  });

  const text = response.text?.trim();
  if (!text) throw new Error("Empty response from AI");
  return JSON.parse(text) as WindowResult;
}

export async function POST(request: NextRequest) {
  try {
    const body: ExtractCharactersRequest = await request.json();
    const { roster_so_far = [], panels, apiKey: customApiKey } = body;

    if (!panels || !Array.isArray(panels) || panels.length === 0) {
      return NextResponse.json(
        { error: "panels array is required and must not be empty" },
        { status: 400 }
      );
    }

    for (const p of panels) {
      if (!p.panel_id || (!p.crop_url && !p.crop_image) || typeof p.script_text !== "string") {
        return NextResponse.json(
          { error: "Each panel must have panel_id, a crop (crop_url or crop_image), and script_text" },
          { status: 400 }
        );
      }
    }

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    // Resolve every panel crop to inline bytes (fetch S3 URLs server-side). Bound
    // the concurrency so a large chapter doesn't open hundreds of sockets at once.
    const resolved: ResolvedPanel[] = [];
    const FETCH_CONCURRENCY = 8;
    for (let i = 0; i < panels.length; i += FETCH_CONCURRENCY) {
      const batch = panels.slice(i, i + FETCH_CONCURRENCY);
      const settled = await Promise.all(batch.map(resolvePanel));
      for (const r of settled) {
        if (r) resolved.push(r);
      }
    }

    if (resolved.length === 0) {
      return NextResponse.json(
        { error: "No panel crops could be resolved" },
        { status: 400 }
      );
    }

    let currentRoster: RosterMember[] = [...roster_so_far];
    const allAssignments: PanelAssignment[] = [];

    for (let i = 0; i < resolved.length; i += WINDOW_SIZE) {
      const window = resolved.slice(i, i + WINDOW_SIZE);
      const result = await processWindow(apiKey, currentRoster, window);

      currentRoster = result.roster;

      const windowPanelIds = new Set(window.map((p) => p.panel_id));
      const assignedIds = new Set(
        result.panel_assignments.map((a) => a.panel_id)
      );

      for (const panelId of windowPanelIds) {
        if (!assignedIds.has(panelId)) {
          result.panel_assignments.push({ panel_id: panelId, character_ids: [] });
        }
      }

      allAssignments.push(...result.panel_assignments);
    }

    const inputPanelIds = new Set(panels.map((p) => p.panel_id));
    const seen = new Set<string>();
    const deduped: PanelAssignment[] = [];
    for (const a of allAssignments) {
      if (inputPanelIds.has(a.panel_id) && !seen.has(a.panel_id)) {
        seen.add(a.panel_id);
        deduped.push(a);
      }
    }

    return NextResponse.json({
      success: true,
      roster: currentRoster,
      panel_assignments: deduped,
    });
  } catch (error: unknown) {
    console.error("Error extracting characters:", error);
    return NextResponse.json(
      {
        error: "Failed to extract characters",
        details: normalizeGeminiError(error),
      },
      { status: 500 }
    );
  }
}
