import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";

import * as Sentry from "@sentry/nextjs";
const BACKEND_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

function backendHeaders(userId: string) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SECRET,
    "X-User-Id": userId,
  };
}

/**
 * POST /api/qa-review/regenerate/promote
 * Admin-only proxy to the mithril-backend QA regenerate promote endpoint (#696).
 * Only wired for gate4_story_adaptation_break — writes a completed regen result
 * into the authoritative storyAdaptation/data doc, guarded on no downstream
 * storyboard work existing yet.
 */
export async function POST(request: NextRequest) {
  const session = await getCurrentSession();
  if (!session) {
    return NextResponse.json({ error: "Authentication required" }, { status: 401 });
  }

  if (session.role !== "admin") {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  const targetUrl = `${BACKEND_URL}/api/v1/qa-review/regenerate/promote`;
  console.log(`[qa-review regenerate promote proxy] → ${targetUrl} (userId=${session.userId})`);

  try {
    const res = await fetch(targetUrl, {
      method: "POST",
      headers: backendHeaders(session.userId),
      body: JSON.stringify(body),
    });

    const text = await res.text();

    let data: unknown;
    try {
      data = JSON.parse(text);
    } catch {
      console.error(`[qa-review regenerate promote proxy] non-JSON response (${res.status}):`, text.slice(0, 200));
      return NextResponse.json(
        { error: `Backend error (${res.status}): ${text.slice(0, 200)}` },
        { status: res.ok ? 502 : res.status },
      );
    }

    if (!res.ok) {
      const detail = (data as Record<string, unknown>)?.detail ?? "Backend error";
      console.error(`[qa-review regenerate promote proxy] backend returned error:`, data);
      return NextResponse.json({ error: detail }, { status: res.status });
    }

    return NextResponse.json(data);
  } catch (err) {
    Sentry.captureException(err);
    console.error("[qa-review regenerate promote proxy] fetch error:", err);
    return NextResponse.json({ error: "Failed to reach backend" }, { status: 502 });
  }
}
