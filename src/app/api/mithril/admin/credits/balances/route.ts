import { NextResponse } from "next/server";
import * as Sentry from "@sentry/nextjs";
import { getCurrentSession } from "@/lib/mithrilAuth";

const BACKEND_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/** GET : every account's granted / used / remaining USD (#1053 S11). Admin session only. */
export async function GET() {
  const session = await getCurrentSession();
  if (!session) return NextResponse.json({ error: "Authentication required" }, { status: 401 });
  if (session.role !== "admin") return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  try {
    const res = await fetch(`${BACKEND_URL}/api/v1/credits/balances`, {
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SECRET,
        "X-User-Id": session.userId,
      },
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const detail = typeof data?.detail === "string" && data.detail ? data.detail : "Failed to load balances";
      return NextResponse.json({ error: detail }, { status: res.status });
    }
    return NextResponse.json({ balances: data?.balances ?? [] });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Failed to load balances" }, { status: 500 });
  }
}
