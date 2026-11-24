import { NextRequest, NextResponse } from "next/server";
import * as Sentry from "@sentry/nextjs";
import { getCurrentSession } from "@/lib/mithrilAuth";

const BACKEND_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/** Admin-session proxies for credit grants (#1053 S11). The backend re-checks the admin role. */
type Session = NonNullable<Awaited<ReturnType<typeof getCurrentSession>>>;

async function adminSession(): Promise<{ session: Session } | { response: NextResponse }> {
  const session = await getCurrentSession();
  if (!session) {
    return { response: NextResponse.json({ error: "Authentication required" }, { status: 401 }) };
  }
  if (session.role !== "admin") {
    return { response: NextResponse.json({ error: "Forbidden" }, { status: 403 }) };
  }
  return { session };
}

function backendHeaders(userId: string) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SECRET,
    "X-User-Id": userId,
  };
}

/** Backend `detail` may be a string or a validation list; always answer with a string. */
function errorBody(data: { detail?: unknown } | null, fallback: string) {
  return { error: typeof data?.detail === "string" && data.detail ? data.detail : fallback };
}

/** GET ?userId= : one account's grant history, newest first. */
export async function GET(request: NextRequest) {
  const gate = await adminSession();
  if ("response" in gate) return gate.response;
  const userId = request.nextUrl.searchParams.get("userId");
  if (!userId) return NextResponse.json({ error: "userId is required" }, { status: 400 });

  try {
    const res = await fetch(
      `${BACKEND_URL}/api/v1/credits/grants?user_id=${encodeURIComponent(userId)}`,
      { headers: backendHeaders(gate.session.userId) }
    );
    const data = await res.json().catch(() => null);
    if (!res.ok) return NextResponse.json(errorBody(data, "Failed to load grants"), { status: res.status });
    return NextResponse.json({ grants: data?.grants ?? [] });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Failed to load grants" }, { status: 500 });
  }
}

/** POST { userId, amountUsd, note } : add (or, if negative, take back) USD on an account. */
export async function POST(request: NextRequest) {
  const gate = await adminSession();
  if ("response" in gate) return gate.response;

  const body = (await request.json().catch(() => null)) as {
    userId?: unknown;
    amountUsd?: unknown;
    note?: unknown;
  } | null;
  if (!body || typeof body.userId !== "string" || !body.userId) {
    return NextResponse.json({ error: "userId is required" }, { status: 400 });
  }
  if (typeof body.amountUsd !== "number" || !Number.isFinite(body.amountUsd) || body.amountUsd === 0) {
    return NextResponse.json({ error: "amountUsd must be a non-zero number" }, { status: 400 });
  }

  try {
    const res = await fetch(`${BACKEND_URL}/api/v1/credits/grants`, {
      method: "POST",
      headers: backendHeaders(gate.session.userId),
      body: JSON.stringify({
        user_id: body.userId,
        amount_usd: body.amountUsd,
        note: typeof body.note === "string" ? body.note : "",
      }),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) return NextResponse.json(errorBody(data, "Failed to grant credits"), { status: res.status });
    return NextResponse.json({ grant: data });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Failed to grant credits" }, { status: 500 });
  }
}
