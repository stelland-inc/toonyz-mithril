'use client';

import { useMithrilAuth } from '@/components/Mithril/auth';

/** Where MithrilAuthGate sends a signed-out visitor (its default `redirectTo`). */
export const LOGIN_HREF = '/mithril/login';

/**
 * Href for a link to a page behind MithrilAuthGate (`/mithril`, `/projects`).
 *
 * A visitor known to be signed out goes straight to the login page. Linking to
 * the gated page instead loads that page's whole bundle (for `/mithril`, the
 * entire studio) only for the gate to redirect to the login page, which then
 * sends the user to `/projects` after sign-in either way. While the session
 * check is still pending, or when signed in, the link keeps its target, so a
 * signed-in user never lands on the login form.
 */
export function gatedHref(target: string, auth: { isAuthenticated: boolean; isLoading: boolean }): string {
  return !auth.isLoading && !auth.isAuthenticated ? LOGIN_HREF : target;
}

export function useGatedHref(target: string): string {
  const { isAuthenticated, isLoading } = useMithrilAuth();
  return gatedHref(target, { isAuthenticated, isLoading });
}
