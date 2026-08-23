'use client';

/**
 * Root error boundary for the App Router.
 *
 * Catches React rendering errors thrown above the nearest `error.tsx` —
 * including errors in the root layout itself — and reports them to Sentry.
 * Without this file those errors are never captured; the build warns about it.
 *
 * This component *replaces* the root layout when it renders, so it supplies its
 * own <html>/<body> and cannot rely on `globals.css` being loaded. Styles are
 * inline on purpose.
 */
import * as Sentry from '@sentry/nextjs';
import { useEffect } from 'react';

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <html lang="en" translate="no">
      <body
        style={{
          margin: 0,
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: '#0b0b0f',
          color: '#e8e8ea',
          fontFamily:
            'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
          padding: '2rem',
        }}
      >
        <div style={{ maxWidth: '32rem', textAlign: 'center' }}>
          <h1 style={{ fontSize: '1.5rem', fontWeight: 600, margin: '0 0 0.75rem' }}>
            Something went wrong
          </h1>
          <p style={{ margin: '0 0 1.5rem', lineHeight: 1.6, color: '#a1a1aa' }}>
            The error has been reported. Try again, and if it keeps happening
            send us the reference below.
          </p>

          {/* The digest is what ties this screen to the Sentry event. */}
          {error.digest && (
            <p
              style={{
                margin: '0 0 1.5rem',
                fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                fontSize: '0.8125rem',
                color: '#71717a',
              }}
            >
              Reference: {error.digest}
            </p>
          )}

          <button
            type="button"
            onClick={() => reset()}
            style={{
              padding: '0.625rem 1.25rem',
              borderRadius: '0.5rem',
              border: '1px solid #3f3f46',
              backgroundColor: '#18181b',
              color: '#e8e8ea',
              fontSize: '0.9375rem',
              cursor: 'pointer',
            }}
          >
            Try again
          </button>
        </div>
      </body>
    </html>
  );
}
