/**
 * Browser-side Sentry init.
 *
 * Session replay is deliberately NOT enabled: 8 of the 15 project types are
 * NSFW, and replay would ship user-generated adult imagery and story text to
 * Sentry. If it is ever turned on it needs blanket media masking first.
 */
import * as Sentry from '@sentry/nextjs';

const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN;

// Skipped in local dev (set NEXT_PUBLIC_SENTRY_IN_DEV=1 to test the integration locally).
const sentryEnabled =
  !!dsn && (process.env.NODE_ENV !== 'development' || process.env.NEXT_PUBLIC_SENTRY_IN_DEV === '1');

if (sentryEnabled) {
  Sentry.init({
    dsn: dsn as string,
    environment: process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT ?? process.env.NODE_ENV,
    tracesSampleRate: 0,
    sendDefaultPii: false,
  });
  Sentry.setTag('service', 'next-client');
}

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
