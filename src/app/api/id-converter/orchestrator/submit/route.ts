import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/** Single Chapter (#1035): ordered chapter files; replaces sourceKey/originalText/chunks. */
interface ChapterSourceRequest {
  id: string;
  key: string;
}

interface GlossarySubmitRequest {
  jobType: "glossary";
  projectId: string;
  sourceKey?: string;
  chapterSources?: ChapterSourceRequest[];
  originalText?: string;
  /** Never forwarded (SR-6): a conversion reads only the project's own story files, so a file URI is dropped here. */
  fileUri?: unknown;
  apiKey?: string;
}

interface BatchSubmitRequest {
  jobType: "batch";
  projectId: string;
  glossary: Array<{
    name: string;
    type: string;
    variants: Array<{ id: string; description: string; tags?: string[] }>;
  }>;
  sourceKey?: string;
  chapterSources?: ChapterSourceRequest[];
  chunks?: Array<{ originalIndex: number; originalText: string }>;
  apiKey?: string;
}

type SubmitRequest = GlossarySubmitRequest | BatchSubmitRequest;

export async function POST(request: NextRequest) {
  try {
    // Validate session
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: SubmitRequest = await request.json();

    // SR-6: a file URI is never forwarded; the backend reads only the project's own story files. Logged on one line
    // (JSON keeps control characters escaped), without the URI's value.
    if ((body as { fileUri?: unknown }).fileUri != null) {
      const who = JSON.stringify({
        userId: session.userId,
        projectId: typeof body.projectId === "string" ? body.projectId.slice(0, 128) : typeof body.projectId,
      });
      console.warn(`[id-converter submit] fileUri dropped: a conversion reads only the project's own story files ${who}`);
    }

    let endpoint: string;
    let payload: Record<string, unknown>;

    if (body.jobType === "glossary") {
      // Glossary analysis job
      endpoint = `${ORCHESTRATOR_URL}/api/v1/id-converter-jobs/submit-glossary`;
      payload = {
        project_id: body.projectId,
        source_key: body.sourceKey,
        chapter_sources: body.chapterSources,
        original_text: body.sourceKey || body.chapterSources ? undefined : body.originalText,
        api_key: body.apiKey,
      };
    } else if (body.jobType === "batch") {
      // Batch conversion job
      endpoint = `${ORCHESTRATOR_URL}/api/v1/id-converter-jobs/submit-batch`;
      payload = {
        project_id: body.projectId,
        glossary: body.glossary,
        source_key: body.sourceKey,
        chapter_sources: body.chapterSources,
        chunks: body.sourceKey || body.chapterSources ? undefined : body.chunks,
        api_key: body.apiKey,
      };
    } else {
      return NextResponse.json(
        { error: "Invalid jobType. Must be 'glossary' or 'batch'" },
        { status: 400 }
      );
    }

    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        // The backend allows only the project's owner or an admin to start a conversion (M1 U3 security).
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify(payload),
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
      return NextResponse.json(
        { error: data.detail || "Failed to submit ID converter job" },
        { status: response.status }
      );
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to ID converter orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
