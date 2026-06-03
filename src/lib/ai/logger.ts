export interface AICallLog {
  callId: string;
  correlationId: string;
  jobId?: string;
  projectId?: string;
  sessionId?: string;
  stage?: string;
  promptVersion?: string;
  model?: string;
  latencyMs: number;
  inputTokens?: number;
  outputTokens?: number;
  status: 'success' | 'error';
  error?: string;
}

/**
 * Logs a structured AI call record.
 * In development: writes JSON to console.
 * In production: no-op (backend logs are authoritative per issue #166 policy).
 */
export function logAICall(log: AICallLog): void {
  if (process.env.NODE_ENV === 'development') {
    console.log(JSON.stringify({ type: 'ai_call', ...log }));
  }
}

/**
 * Generates a fresh correlation ID using the Web Crypto API.
 */
export function generateCorrelationId(): string {
  return crypto.randomUUID();
}
