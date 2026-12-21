import { cache } from "react";
import { headers } from "next/headers";

export const CORRELATION_HEADER = "X-Correlation-ID";
export const IDEMPOTENCY_HEADER = "Idempotency-Key";

/**
 * The correlation ID for the current request.
 *
 * Wrapped in React's `cache` so it is memoised per request: a proxy that makes
 * several backend calls sends one ID, not one per fetch.
 *
 * Reads the incoming header when the caller supplied one, otherwise mints a
 * UUID here. The backend mints its own as a last resort, so a missing ID never
 * breaks a job — minting at the proxy just means the ID also covers whatever
 * the proxy itself logs or throws.
 */
export const currentCorrelationId = cache((): string => {
  const incoming = headers().get(CORRELATION_HEADER);
  return incoming || crypto.randomUUID();
});

/**
 * Spread into a `fetch` header object to propagate the ID to the orchestrator:
 *
 *   headers: {
 *     "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
 *     ...correlationHeaders(),
 *   }
 */
export function correlationHeaders(): Record<string, string> {
  // UI/UX handoff P0-2: every proxy spreads these headers, so the browser's Idempotency-Key
  // (set once per confirmed paid request) reaches the backend's replay guard too.
  const idempotencyKey = headers().get(IDEMPOTENCY_HEADER);
  return {
    [CORRELATION_HEADER]: currentCorrelationId(),
    ...(idempotencyKey ? { [IDEMPOTENCY_HEADER]: idempotencyKey } : {}),
  };
}
