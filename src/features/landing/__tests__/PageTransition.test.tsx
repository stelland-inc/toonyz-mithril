// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }), usePathname: () => '/' }));
// Full motion: the closing transition is what used to hang.
vi.mock('motion/react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('motion/react')>()),
  useReducedMotion: () => false,
}));

import { isSamePage, PageTransitionProvider, TransitionLink } from '../motion/PageTransition';

beforeEach(() => {
  push.mockReset();
  vi.useFakeTimers();
  window.history.replaceState(null, '', '/');
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
});

afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

function renderLink(href: string) {
  render(
    <PageTransitionProvider>
      <TransitionLink href={href}>go</TransitionLink>
    </PageTransitionProvider>,
  );
  return screen.getByRole('link', { name: 'go' });
}

describe('PageTransition', () => {
  it('a link to the page on screen scrolls to the top and never closes the bars', () => {
    fireEvent.click(renderLink('/'));
    act(() => {
      vi.advanceTimersByTime(1000);
    });

    expect(push).not.toHaveBeenCalled();
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, behavior: 'smooth' });
    expect(document.querySelector('[aria-hidden].pointer-events-auto')).toBeNull();
  });

  it('a link to another page closes the bars, then navigates', () => {
    fireEvent.click(renderLink('/mithril'));
    expect(push).not.toHaveBeenCalled();
    expect(document.querySelector('[aria-hidden].pointer-events-auto')).not.toBeNull();

    act(() => {
      vi.advanceTimersByTime(450);
    });
    expect(push).toHaveBeenCalledWith('/mithril');
  });

  it('isSamePage compares path and query, not the hash', () => {
    const here = new URL('http://localhost/?a=1') as unknown as Location;
    expect(isSamePage('/?a=1', here)).toBe(true);
    expect(isSamePage('/?a=1#how', here)).toBe(true);
    expect(isSamePage('/', here)).toBe(false);
    expect(isSamePage('/mithril', here)).toBe(false);
  });
});
