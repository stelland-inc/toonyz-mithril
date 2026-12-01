import { NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 10;

/**
 * The models a script job runs on (stage 40's AI model picker): the deploy default, and the model each selectable
 * provider resolves to. Read from the backend so the label follows its env config.
 */
export async function GET() {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-script-jobs/models`, {
      headers: {
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
    });
    if (!response.ok) {
      return NextResponse.json({ error: "Failed to read the RC3 script models" }, { status: response.status });
    }
    const data = await response.json();
    return NextResponse.json({ default: data.default ?? null, choices: data.choices ?? {} });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
