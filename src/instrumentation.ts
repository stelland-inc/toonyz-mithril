/**
 * Next.js instrumentation hook — initialises Sentry for the server and edge
 * runtimes. The browser half lives in `src/instrumentation-client.ts`.
 *
 * No DSN means no init, so an unconfigured deploy behaves exactly as before.
 */
export async function register() {
  const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;
  if (!dsn) return;
  // Local dev: no error reporting (it slows cold starts and files local errors under production).
  // Set SENTRY_IN_DEV=1 to test the integration locally.
  if (process.env.NODE_ENV === 'development' && process.env.SENTRY_IN_DEV !== '1') return;

  // Loaded only when a DSN exists: the static import made every dev cold start compile the
  // whole @sentry/node + OpenTelemetry tree even with Sentry switched off.
  const Sentry = await import('@sentry/nextjs');

  if (
    process.env.NEXT_RUNTIME === 'nodejs' ||
    process.env.NEXT_RUNTIME === 'edge'
  ) {
    Sentry.init({
      dsn,
      environment: process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT ?? process.env.NODE_ENV,
      // Errors only. Performance tracing stays off until we decide we need
      // latency attribution — it is the expensive half of the event bill.
      tracesSampleRate: 0,
      sendDefaultPii: false,
    });
    Sentry.setTag('service', `next-${process.env.NEXT_RUNTIME}`);
  }
}
