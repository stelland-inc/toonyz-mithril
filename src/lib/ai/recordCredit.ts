import { getCurrentSession } from "@/lib/mithrilAuth";
import { drawProvider } from "@/lib/ai/openaiImage";

const BACKEND_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

interface RecordTextCreditParams {
  model: string;
  usageMetadata?: {
    promptTokenCount?: number | null;
    candidatesTokenCount?: number | null;
  } | null;
  jobType: string;
  providerId?: string; // default "gemini"
  projectId?: string;
  userId?: string; // if omitted, resolve current session
}

/**
 * Server-side, fire-and-forget credit reporting helper.
 *
 * Reports token usage from a direct Gemini call to the mithril-backend
 * credits endpoint so it can compute and record the cost. This NEVER throws
 * and never blocks the user-facing response on failure — all errors are
 * swallowed with a console.warn. Safe to `await` from a route handler.
 */
export async function recordTextCredit(params: RecordTextCreditParams): Promise<void> {
  try {
    let userId = params.userId;
    if (!userId) {
      const session = await getCurrentSession();
      userId = session?.userId;
    }
    if (!userId) {
      return;
    }

    await fetch(`${BACKEND_URL}/api/v1/credits/record`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SECRET,
        "X-User-Id": userId,
      },
      body: JSON.stringify({
        model: params.model,
        input_tokens: params.usageMetadata?.promptTokenCount ?? 0,
        output_tokens: params.usageMetadata?.candidatesTokenCount ?? 0,
        job_type: params.jobType,
        provider_id: params.providerId ?? "gemini",
        project_id: params.projectId,
      }),
    });
  } catch (err) {
    console.warn("[recordTextCredit] failed to record credit usage:", err);
  }
}

interface RecordImageCreditParams {
  jobType: string;
  providerId?: string; // default "gemini"
  projectId?: string;
  userId?: string; // if omitted, resolve current session
}

/**
 * Same fire-and-forget contract as recordTextCredit, but for a direct
 * (non-orchestrated) image generation call. These routes have no token
 * usage to report, so the backend looks up a flat per-image cost by
 * (jobType, providerId) instead of computing it from tokens.
 */
/** The provider a picture is booked under: "openai" when OpenAI drew in Gemini's place, else the route's own. */
export function imageProviderId(providerId?: string): string {
  const id = providerId ?? "gemini";
  return id === "gemini" && drawProvider() === "openai" ? "openai" : id;
}

export async function recordImageCredit(params: RecordImageCreditParams): Promise<void> {
  // 12-17: a picture OpenAI drew (IMAGE_DRAW_PROVIDER=openai) is booked as OpenAI's
  params = { ...params, providerId: imageProviderId(params.providerId) };
  try {
    let userId = params.userId;
    if (!userId) {
      const session = await getCurrentSession();
      userId = session?.userId;
    }
    if (!userId) {
      return;
    }

    await fetch(`${BACKEND_URL}/api/v1/credits/record`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SECRET,
        "X-User-Id": userId,
      },
      body: JSON.stringify({
        job_type: params.jobType,
        provider_id: params.providerId ?? "gemini",
        project_id: params.projectId,
        cost_kind: "image",
      }),
    });
  } catch (err) {
    console.warn("[recordImageCredit] failed to record credit usage:", err);
  }
}
