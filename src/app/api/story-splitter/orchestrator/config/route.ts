import { NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Report which StorySplitter mode this deploy runs (Gate 2, #679).
 *
 * Episode mode is selected by the backend's EPISODE_AUTO_SPLIT_ENABLED flag, not
 * by the user, so the UI has to ask before it knows which controls are
 * meaningful. Falls back to episode mode OFF on any error — that renders the
 * classic Number-of-Parts control, which is valid on every deploy.
 */
export async function GET() {
  const fallback = {
    episodeModeEnabled: false,
    episodeMinChars: 0,
    episodeMaxChars: 0,
    maxBatchChars: 0,
  };

  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/story-splitter-jobs/config`, {
      method: "GET",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      cache: "no-store",
    });

    if (!response.ok) {
      console.warn("Story splitter config fetch failed:", response.status);
      return NextResponse.json(fallback);
    }

    const data = await response.json();

    return NextResponse.json({
      episodeModeEnabled: data.episode_mode_enabled ?? false,
      episodeMinChars: data.episode_min_chars ?? 0,
      episodeMaxChars: data.episode_max_chars ?? 0,
      maxBatchChars: data.max_batch_chars ?? 0,
    });
  } catch (error) {
    console.error("Error getting story splitter config:", error);
    return NextResponse.json(fallback);
  }
}
