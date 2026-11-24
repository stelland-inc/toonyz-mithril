// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// GSAP's ScrollTrigger (registered when motion/Kit is imported) needs matchMedia at
// import time, before beforeAll runs.
vi.hoisted(() => {
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    onchange: null,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
});

const auth = {
  user: null as null | { id: string; email: string; displayName: string; role: string },
  isAuthenticated: false,
  isLoading: false,
  logout: vi.fn(),
};
vi.mock('@/components/Mithril/auth', () => ({ useMithrilAuth: () => auth }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => '/' }));

import { StudioHeader } from '../components/StudioHeader';
import { PageTransitionProvider } from '../motion/PageTransition';

const t = (key: string) => key;

beforeAll(() => {
  // jsdom lacks these; the header's scroll spy and Radix menu positioning use them.
  class Observer {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal('IntersectionObserver', Observer);
  vi.stubGlobal('ResizeObserver', Observer);
  window.scrollTo = () => {};
});

beforeEach(() => {
  auth.user = null;
  auth.isAuthenticated = false;
  auth.logout = vi.fn().mockResolvedValue(undefined);
});

afterEach(cleanup);

function renderHeader() {
  return render(
    <PageTransitionProvider>
      <StudioHeader t={t as never} language="en" onLanguageChange={() => {}} />
    </PageTransitionProvider>,
  );
}

describe('StudioHeader account entry', () => {
  it('signed out: shows Sign in and no account menu', () => {
    renderHeader();
    expect(screen.getByRole('link', { name: 'mithril_home_nav_sign_in' }).getAttribute('href')).toBe('/mithril/login');
    expect(screen.queryByRole('button', { name: 'mithril_home_account_menu' })).toBeNull();
  });

  it('signed in: a Studio button links to /mithril and the avatar is a menu trigger, not a link', () => {
    auth.user = { id: 'u1', email: 'pd@example.test', displayName: 'Narin', role: 'user' };
    auth.isAuthenticated = true;
    renderHeader();

    expect(screen.getByRole('link', { name: /mithril_home_footer_studio/ }).getAttribute('href')).toBe('/mithril');
    const trigger = screen.getByRole('button', { name: 'mithril_home_account_menu' });
    expect(trigger.getAttribute('aria-haspopup')).toBe('menu');
    expect(trigger.closest('a')).toBeNull();
  });

  it('mobile: the menu holds the language switch, while Studio and the avatar stay in the bar', async () => {
    auth.user = { id: 'u1', email: 'pd@example.test', displayName: 'Narin', role: 'user' };
    auth.isAuthenticated = true;
    renderHeader();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'mithril_home_menu_open' }));
    });
    const menu = document.getElementById('landing-mobile-menu')!;
    expect(within(menu).getByRole('group', { name: 'language' })).toBeTruthy();
    expect(within(menu).queryByRole('link', { name: /mithril_home_footer_studio|mithril_home_nav_sign_in/ })).toBeNull();

    // Outside the menu: the Studio link and the avatar trigger.
    const bar = menu.closest('header')!;
    const outside = [...bar.querySelectorAll('a, button')].filter((el) => !menu.contains(el));
    expect(outside.some((el) => el.getAttribute('href') === '/mithril')).toBe(true);
    expect(outside.some((el) => el.getAttribute('aria-label') === 'mithril_home_account_menu')).toBe(true);
  });

  it('the account menu shows who is signed in and signs out', async () => {
    auth.user = { id: 'u1', email: 'pd@example.test', displayName: 'Narin', role: 'user' };
    auth.isAuthenticated = true;
    renderHeader();

    const trigger = screen.getByRole('button', { name: 'mithril_home_account_menu' });
    await act(async () => {
      trigger.focus();
      fireEvent.keyDown(trigger, { key: 'Enter' });
    });

    expect(await screen.findByText('mithril_home_signed_in_as')).toBeTruthy();
    expect(screen.getByText('Narin')).toBeTruthy();
    expect(screen.getByText('pd@example.test')).toBeTruthy();

    const signOut = screen.getByRole('menuitem', { name: 'logout' });
    await act(async () => {
      fireEvent.click(signOut);
    });
    expect(auth.logout).toHaveBeenCalledTimes(1);
  });
});
