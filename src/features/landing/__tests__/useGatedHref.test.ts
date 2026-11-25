import { describe, expect, it } from 'vitest';
import { LOGIN_HREF, gatedHref } from '../hooks/useGatedHref';

describe('gatedHref', () => {
  it('sends a visitor known to be signed out straight to the login page', () => {
    expect(gatedHref('/mithril', { isAuthenticated: false, isLoading: false })).toBe(LOGIN_HREF);
    expect(gatedHref('/projects', { isAuthenticated: false, isLoading: false })).toBe('/mithril/login');
  });

  it('keeps the target while the session check is pending, so a signed-in user never lands on the login form', () => {
    expect(gatedHref('/mithril', { isAuthenticated: false, isLoading: true })).toBe('/mithril');
  });

  it('keeps the target for a signed-in user', () => {
    expect(gatedHref('/mithril', { isAuthenticated: true, isLoading: false })).toBe('/mithril');
    expect(gatedHref('/projects', { isAuthenticated: true, isLoading: false })).toBe('/projects');
  });
});
