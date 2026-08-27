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
 * GET /api/monitoring/provider-metrics?range=60m|6h|24h|7d
 * Admin-only proxy to the mithril-backend per-provider health rollup (#787).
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
  const range = searchParams.get("range") ?? "60m";

  const targetUrl = `${BACKEND_URL}/api/v1/monitoring/provider-metrics?range=${range}`;
  console.log(`[provider-metrics proxy] → ${targetUrl} (userId=${session.userId})`);

  try {
    const res = await fetch(targetUrl, { headers: backendHeaders(session.userId) });

    const text = await res.text();

    let data: unknown;
    try {
      data = JSON.parse(text);
    } catch {
      console.error(`[provider-metrics proxy] non-JSON response (${res.status}):`, text.slice(0, 200));
      return NextResponse.json(
        { error: `Backend error (${res.status}): ${text.slice(0, 200)}` },
        { status: res.ok ? 502 : res.status },
      );
    }

    if (!res.ok) {
      const detail = (data as Record<string, unknown>)?.detail ?? "Backend error";
      console.error(`[provider-metrics proxy] backend returned error:`, data);
      return NextResponse.json({ error: detail }, { status: res.status });
    }

    return NextResponse.json(data);
  } catch (err) {
    Sentry.captureException(err);
    console.error("[provider-metrics proxy] fetch error:", err);
    return NextResponse.json({ error: "Failed to reach backend" }, { status: 502 });
  }
}
