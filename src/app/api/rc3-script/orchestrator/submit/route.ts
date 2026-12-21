import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3Session";
import { submitError } from "../autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface Rc3ScriptSubmitRequest {
  projectId: string;
  text: string;
  partIndex?: number;
  brief: Record<string, unknown>;
  // Same per-job override Story Adaptation takes; the backend refuses "openai".
  llmProvider?: "gemini" | "openai" | "anthropic";
  /** Audit RC3-03: the applied story the page read the text from; the backend refuses a stale one. */
  sourceRevision?: string | null;
  /** Step 3 M1 H-1: the conversion the page names; a reference the backend checks, never a source of truth. */
  conversionJobId?: string | null;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3ScriptSubmitRequest = await request.json();

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-script-jobs/submit`, {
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
        text: body.text,
        part_index: body.partIndex,
        brief: body.brief,
        llm_provider: body.llmProvider,
        source_revision: body.sourceRevision ?? null,
        conversion_job_id: body.conversionJobId ?? null,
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
      // Audit N3: the backend names a refusal in `X-Rc3-Refusal` (e.g. `source_preparing`), for the page's own wording.
      // #1053: a 402 spend refusal arrives as {code, message, balanceUsd, ...} in `detail`.
      const code = response.headers?.get("x-rc3-refusal");
      const body = submitError(data.detail, "Failed to submit RC3 script job");
      return NextResponse.json(code && !body.code ? { ...body, code } : body, { status: response.status });
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to RC3 script orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
