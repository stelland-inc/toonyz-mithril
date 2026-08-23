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
 * GET /api/monitoring/qa-report?range=7d&job_type=&scan_limit=
 * Admin-only proxy to the mithril-backend non-blocking QA report rollup (#657/#664).
 */
export async function GET(request: NextRequest) {
  const session = await getCurrentSession();
  if (!session) {
    return NextResponse.json({ error: "Authentication required" }, { status: 401 });
  }

  if (session.role !== "admin") {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const { searchParams } = request.nextUrl;
  const range = searchParams.get("range") ?? "7d";
  const jobType = searchParams.get("job_type");
  const scanLimit = searchParams.get("scan_limit");

  const params = new URLSearchParams({ range });
  if (jobType) params.set("job_type", jobType);
  if (scanLimit) params.set("scan_limit", scanLimit);

  const targetUrl = `${BACKEND_URL}/api/v1/monitoring/qa-report?${params.toString()}`;
  console.log(`[qa-report proxy] → ${targetUrl} (userId=${session.userId})`);

  try {
    const res = await fetch(targetUrl, { headers: backendHeaders(session.userId) });

    const text = await res.text();

    let data: unknown;
    try {
      data = JSON.parse(text);
    } catch {
      console.error(`[qa-report proxy] non-JSON response (${res.status}):`, text.slice(0, 200));
      return NextResponse.json(
        { error: `Backend error (${res.status}): ${text.slice(0, 200)}` },
        { status: res.ok ? 502 : res.status },
      );
    }

    if (!res.ok) {
      const detail = (data as Record<string, unknown>)?.detail ?? "Backend error";
      console.error(`[qa-report proxy] backend returned error:`, data);
      return NextResponse.json({ error: detail }, { status: res.status });
    }

    return NextResponse.json(data);
  } catch (err) {
    Sentry.captureException(err);
    console.error("[qa-report proxy] fetch error:", err);
    return NextResponse.json({ error: "Failed to reach backend" }, { status: 502 });
  }
}
