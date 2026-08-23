/**
 * Next.js instrumentation hook — initialises Sentry for the server and edge
 * runtimes. The browser half lives in `src/instrumentation-client.ts`.
 *
 * No DSN means no init, so an unconfigured deploy behaves exactly as before.
 */
import * as Sentry from '@sentry/nextjs';

export async function register() {
  const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;
  if (!dsn) return;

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
