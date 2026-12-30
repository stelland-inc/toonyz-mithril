import { getCurrentSession } from "@/lib/mithrilAuth";

const BACKEND_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/**
 * 12-17 (cost ledger): what the backend's cost ledger records about one call, beyond the cost itself. Every field is
 * optional, so existing callers keep sending exactly the body they sent before.
 *
 * - `taskType`: what the call was for (letters, digits, `_` and `-` only), e.g. `prop_detect`.
 * - `requestId`: the provider's id for the call (OpenAI's `x-request-id`), for reconciliation with its bill.
 * - `operationKey` + `attempt`: the caller's id for this call; a repeated report of the same key and attempt is booked
 *   once. Without a key every report is a new booking, as before.
 * - `status: "failed"`: a call that failed. With no usage it is recorded on the ledger only and never charged; with
 *   usage it was billed and is charged. `httpStatus` / `errorKind` say how it failed.
 */
interface LedgerDetail {
  taskType?: string;
  requestId?: string | null;
  operationKey?: string;
  attempt?: number;
  status?: "completed" | "failed";
  httpStatus?: number | null;
  errorKind?: "timeout" | "connection" | "http" | "invalid_reply" | "refused" | null;
}

/**
 * 12-17: a call's token usage in the backend `Usage` shape (CONTRACTS §2), as `callText` / `callImage` return it
 * (`AiUsage`). Cached and picture input are parts of `input_tokens`; OpenAI reasoning is part of `output_tokens`;
 * Gemini `thinking_tokens` are billed on top. Every key is optional. OpenAI's raw image `usage` (with
 * `input_tokens_details`) is read too.
 */
export interface CreditUsage {
  input_tokens?: number | null;
  output_tokens?: number | null;
  total_tokens?: number | null;
  thinking_tokens?: number | null;
  cached_input_tokens?: number | null;
  reasoning_tokens?: number | null;
  input_image_tokens?: number | null;
  input_text_tokens?: number | null;
  input_images?: number | null;
  input_tokens_details?: {
    text_tokens?: number | null;
    image_tokens?: number | null;
    cached_tokens?: number | null;
  } | null;
  provider?: string | null;
  model?: string | null;
  request_id?: string | null;
}

/** 12-17: one provider attempt (CONTRACTS §6), as `callText` / `callImage` report them (`AiAttempt`). */
export interface CreditAttempt {
  attempt: number;
  provider?: string | null;
  model?: string | null;
  status: "completed" | "failed";
  usage?: CreditUsage | null;
  error?: string | null;
  http_status?: number | null;
  error_kind?: LedgerDetail["errorKind"];
  request_id?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
}

/** @deprecated kept for callers of the first 12-17 draft; same as `CreditUsage`. */
export type OpenAIImageUsage = CreditUsage;

interface RecordTextCreditParams extends LedgerDetail {
  model: string;
  usageMetadata?: {
    promptTokenCount?: number | null;
    candidatesTokenCount?: number | null;
    thoughtsTokenCount?: number | null;
  } | null;
  /** 12-17: the call's usage (`AiUsage`); wins over `usageMetadata` where both give a count. */
  usage?: CreditUsage | null;
  /** 12-17: every attempt of the call (`AiAttempt[]`): one ledger record each, failed ones included. */
  attempts?: CreditAttempt[] | null;
  jobType: string;
  providerId?: string; // default "gemini"
  projectId?: string;
  userId?: string; // if omitted, resolve current session
}

const count = (value: number | null | undefined): number | undefined =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 ? Math.floor(value) : undefined;

/** The optional ledger fields of a body: only the ones the caller gave, so an old call's body is unchanged. */
function ledgerFields(detail: LedgerDetail): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (detail.taskType) out.task_type = detail.taskType;
  if (detail.requestId) out.request_id = detail.requestId;
  if (detail.operationKey) out.operation_key = detail.operationKey;
  if (detail.attempt !== undefined) out.attempt = detail.attempt;
  if (detail.status) out.status = detail.status;
  if (detail.httpStatus !== undefined && detail.httpStatus !== null) out.http_status = detail.httpStatus;
  if (detail.errorKind) out.error_kind = detail.errorKind;
  return out;
}

const MAX_ATTEMPTS = 10;

/** The attempts as the backend reads them: the §6 keys only, counts as whole numbers, at most ten. */
function attemptsField(attempts: CreditAttempt[] | null | undefined): Record<string, unknown>[] | undefined {
  if (!attempts?.length) return undefined;
  return attempts.slice(-MAX_ATTEMPTS).map((a) => {
    const out: Record<string, unknown> = { attempt: a.attempt, status: a.status };
    if (a.provider) out.provider = a.provider;
    if (a.model) out.model = a.model;
    if (a.usage) out.usage = usageField(a.usage);
    if (a.error) out.error = String(a.error).slice(0, 500);
    if (typeof a.http_status === "number") out.http_status = a.http_status;
    if (a.error_kind) out.error_kind = a.error_kind;
    if (a.request_id) out.request_id = a.request_id;
    if (a.started_at) out.started_at = a.started_at;
    if (a.ended_at) out.ended_at = a.ended_at;
    return out;
  });
}

function usageField(usage: CreditUsage): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const key of ["input_tokens", "output_tokens", "total_tokens", "thinking_tokens", "cached_input_tokens",
    "reasoning_tokens", "input_image_tokens", "input_text_tokens", "input_images"] as const) {
    const value = count(usage[key]);
    if (value !== undefined) out[key] = value;
  }
  const details = usage.input_tokens_details;
  if (out.input_image_tokens === undefined && count(details?.image_tokens) !== undefined) {
    out.input_image_tokens = count(details?.image_tokens);
  }
  if (out.input_text_tokens === undefined && count(details?.text_tokens) !== undefined) {
    out.input_text_tokens = count(details?.text_tokens);
  }
  if (out.cached_input_tokens === undefined && count(details?.cached_tokens) !== undefined) {
    out.cached_input_tokens = count(details?.cached_tokens);
  }
  if (usage.provider) out.provider = usage.provider;
  if (usage.model) out.model = usage.model;
  if (usage.request_id) out.request_id = usage.request_id;
  return out;
}

/** The body `recordTextCredit` posts (exported for tests). */
export function textCreditBody(params: RecordTextCreditParams): Record<string, unknown> {
  const usage = params.usage ?? {};
  const body: Record<string, unknown> = {
    // The model that really answered (the router may have sent the call to another provider than the call site names).
    model: usage.model || params.model,
    input_tokens: count(usage.input_tokens) ?? params.usageMetadata?.promptTokenCount ?? 0,
    output_tokens: count(usage.output_tokens) ?? params.usageMetadata?.candidatesTokenCount ?? 0,
    job_type: params.jobType,
    provider_id: params.providerId ?? "gemini",
    project_id: params.projectId,
  };
  // The provider that really answered, when the router says (the stats label stays the call site's `providerId`).
  if (usage.provider) body.provider = usage.provider;
  const thinking = count(usage.thinking_tokens) ?? count(params.usageMetadata?.thoughtsTokenCount);
  if (thinking) body.thinking_tokens = thinking;
  const cached = count(usage.cached_input_tokens);
  if (cached) body.cached_input_tokens = cached;
  const reasoning = count(usage.reasoning_tokens);
  if (reasoning) body.reasoning_tokens = reasoning;
  const pictures = count(usage.input_image_tokens);
  if (pictures) body.input_image_tokens = pictures;
  const requestId = params.requestId ?? usage.request_id;
  const attempts = attemptsField(params.attempts);
  if (attempts) body.attempts = attempts;
  return { ...body, ...ledgerFields({ ...params, requestId }) };
}

async function post(userId: string | undefined, body: Record<string, unknown>): Promise<void> {
  let uid = userId;
  if (!uid) {
    const session = await getCurrentSession();
    uid = session?.userId;
  }
  if (!uid) {
    return;
  }
  await fetch(`${BACKEND_URL}/api/v1/credits/record`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Internal-Secret": INTERNAL_SECRET,
      "X-User-Id": uid,
    },
    body: JSON.stringify(body),
  });
}

/**
 * Server-side, fire-and-forget credit reporting helper.
 *
 * Reports token usage from a direct model call to the mithril-backend
 * credits endpoint so it can compute and record the cost. This NEVER throws
 * and never blocks the user-facing response on failure — all errors are
 * swallowed with a console.warn. Safe to `await` from a route handler.
 */
export async function recordTextCredit(params: RecordTextCreditParams): Promise<void> {
  try {
    await post(params.userId, textCreditBody(params));
  } catch (err) {
    console.warn("[recordTextCredit] failed to record credit usage:", err);
  }
}

interface RecordImageCreditParams extends LedgerDetail {
  jobType: string;
  providerId?: string; // default "gemini"
  projectId?: string;
  userId?: string; // if omitted, resolve current session
  /** 12-17: the model that drew the picture, e.g. `gpt-image-2.6-sunburst`. */
  model?: string;
  /** 12-17: the call's usage (`AiUsage`, or OpenAI's raw image `usage`); with it the picture is priced from its
   * tokens, not the flat per-image price. */
  usage?: CreditUsage | null;
  /** 12-17: every attempt of the call (`AiAttempt[]`): one ledger record each, failed ones included. */
  attempts?: CreditAttempt[] | null;
}

/** The body `recordImageCredit` posts (exported for tests). */
export function imageCreditBody(params: RecordImageCreditParams): Record<string, unknown> {
  const usage = params.usage ? usageField(params.usage) : undefined;
  const body: Record<string, unknown> = {
    job_type: params.jobType,
    provider_id: params.providerId ?? "gemini",
    project_id: params.projectId,
    cost_kind: "image",
  };
  if (usage?.provider) body.provider = usage.provider;
  const model = (usage?.model as string | undefined) || params.model;
  if (model) body.model = model;
  if (model && usage && usage.output_tokens !== undefined) {
    body.image_input_tokens_total = usage.input_tokens ?? 0;
    body.image_output_tokens = usage.output_tokens;
    if (usage.input_image_tokens !== undefined) body.input_image_tokens = usage.input_image_tokens;
    if (usage.input_text_tokens !== undefined) body.input_text_tokens = usage.input_text_tokens;
    if (usage.cached_input_tokens) body.cached_input_tokens = usage.cached_input_tokens;
  }
  const requestId = params.requestId ?? (usage?.request_id as string | undefined);
  const attempts = attemptsField(params.attempts);
  if (attempts) body.attempts = attempts;
  return { ...body, ...ledgerFields({ ...params, requestId }) };
}

/**
 * Same fire-and-forget contract as recordTextCredit, but for a direct
 * (non-orchestrated) image generation call. Without `usage` the backend looks
 * up a flat per-image cost by (jobType, providerId), as before; with OpenAI's
 * `usage` and the `model` it prices the picture from its tokens.
 */
export async function recordImageCredit(params: RecordImageCreditParams): Promise<void> {
  try {
    await post(params.userId, imageCreditBody(params));
  } catch (err) {
    console.warn("[recordImageCredit] failed to record credit usage:", err);
  }
}
