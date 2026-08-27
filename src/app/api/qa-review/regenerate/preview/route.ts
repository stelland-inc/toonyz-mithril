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
 * POST /api/qa-review/regenerate/preview
 * Admin-only proxy to the mithril-backend QA regenerate preview endpoint (#696).
 * Read-only: returns eligibility + estimated cost, no side effects.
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

  const targetUrl = `${BACKEND_URL}/api/v1/qa-review/regenerate/preview`;
  console.log(`[qa-review regenerate preview proxy] → ${targetUrl} (userId=${session.userId})`);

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
      console.error(`[qa-review regenerate preview proxy] non-JSON response (${res.status}):`, text.slice(0, 200));
      return NextResponse.json(
        { error: `Backend error (${res.status}): ${text.slice(0, 200)}` },
        { status: res.ok ? 502 : res.status },
      );
    }

    if (!res.ok) {
      const detail = (data as Record<string, unknown>)?.detail ?? "Backend error";
      console.error(`[qa-review regenerate preview proxy] backend returned error:`, data);
      return NextResponse.json({ error: detail }, { status: res.status });
    }

    return NextResponse.json(data);
  } catch (err) {
    Sentry.captureException(err);
    console.error("[qa-review regenerate preview proxy] fetch error:", err);
    return NextResponse.json({ error: "Failed to reach backend" }, { status: 502 });
  }
}
