import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

// Voice Design waits for three previews from the provider.
export const maxDuration = 180;

/**
 * The PD's Voice Bible actions (audio V1, intent rc3-voices-have-no-identity). Who acted comes from
 * the session, never from the body.
 */
const PATHS = {
  seed: "seed",
  voice: "voice",
  traits: "traits",
  approve: "approve",
  design: "design",
  pick: "design/pick",
  reference: "reference",
  referenceApprove: "reference/approve",
  lexiconSeed: "lexicon/seed",
  lexiconTerms: "lexicon/terms",
  lexiconSync: "lexicon/sync",
  // Audit P1.6: draft voices the PD lets speak in one run.
  acknowledge: "acknowledge",
} as const;

type Action = keyof typeof PATHS;

interface VoiceBibleRequestBody {
  action: Action;
  projectId: string;
  docId?: string;
  masterId?: string;
  voiceId?: string;
  reason?: string;
  traits?: Record<string, string>;
  languages?: { primary: string; secondary: string[] };
  expressiveness?: string;
  previewText?: string;
  generatedVoiceId?: string;
  lang?: string;
  text?: string;
  assetKey?: string;
  terms?: { term: string; lang: string; alias: string | null; ipa: string | null; source?: string }[];
  runId?: string;
  profiles?: { docId: string; version: number }[];
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: VoiceBibleRequestBody = await request.json();
    if (!body.action || !(body.action in PATHS) || !body.projectId) {
      return NextResponse.json({ error: "A known action and projectId are required" }, { status: 400 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-voice-bible/${PATHS[body.action]}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: body.projectId,
        doc_id: body.docId,
        master_id: body.masterId,
        voice_id: body.voiceId,
        reason: body.reason,
        traits: body.traits,
        languages: body.languages,
        expressiveness: body.expressiveness,
        preview_text: body.previewText,
        generated_voice_id: body.generatedVoiceId,
        lang: body.lang,
        text: body.text,
        asset_key: body.assetKey,
        terms: body.terms,
        run_id: body.runId,
        profiles: body.profiles,
        editor_name: session.displayName || session.email || session.userId,
      }),
    });

    const responseText = await response.text();
    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      const detail = data.detail;
      if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        return NextResponse.json(
          { error: detail.message || detail.code || "Voice Bible action failed", code: detail.code },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: typeof detail === "string" ? detail : "Voice Bible action failed" },
        { status: response.status }
      );
    }

    return NextResponse.json(data);
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error in a Voice Bible action:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Voice Bible action failed" },
      { status: 500 }
    );
  }
}
