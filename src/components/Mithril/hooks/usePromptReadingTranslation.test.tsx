// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StrictMode, useState } from 'react';
import { act, cleanup, render, screen, fireEvent } from '@testing-library/react';
import { LanguageProvider, useLanguage } from '@/contexts/LanguageContext';
import { usePromptReadingTranslation } from './usePromptReadingTranslation';

const ENGLISH = 'Medium shot at the window, warm afternoon light.';
// eslint-disable-next-line mithril/no-raw-hangul -- test fixture standing in for model output, not UI copy
const KOREAN = '창가의 미디엄 샷, 따뜻한 오후 햇살.';

/**
 * jsdom has no IntersectionObserver. This stub records live instances and lets
 * a test fire intersections for whatever is currently observed — so "was this
 * element actually observed?" becomes an assertion rather than a guess.
 */
class FakeIntersectionObserver {
  static instances: FakeIntersectionObserver[] = [];
  targets = new Set<Element>();
  disconnected = false;

  constructor(private cb: IntersectionObserverCallback) {
    FakeIntersectionObserver.instances.push(this);
  }
  observe(el: Element) {
    this.targets.add(el);
  }
  unobserve(el: Element) {
    this.targets.delete(el);
  }
  disconnect() {
    this.targets.clear();
    this.disconnected = true;
  }
  /** Simulate the browser's async "these are on screen" callback. */
  fire() {
    const entries = [...this.targets].map(
      (target) => ({ target, isIntersecting: true }) as IntersectionObserverEntry
    );
    if (entries.length) this.cb(entries, this as unknown as IntersectionObserver);
  }
  static fireAll() {
    for (const o of FakeIntersectionObserver.instances) o.fire();
  }
  /** Every element observed by any instance that has not been disconnected. */
  static observedCount() {
    return FakeIntersectionObserver.instances.reduce((n, o) => n + o.targets.size, 0);
  }
}

function Harness({ projectId = 'p1' }: { projectId?: string }) {
  const read = usePromptReadingTranslation(projectId);
  const { setLanguageOverride } = useLanguage();
  const display = read.active
    ? read.getDisplay(ENGLISH, null)
    : { text: ENGLISH, isTranslated: false, isLoading: false };
  return (
    <div>
      <div
        ref={(el) => read.registerNode(el, ENGLISH, 'image')}
        data-testid="cell"
        data-loading={String(display.isLoading)}
      >
        {display.text}
      </div>
      <button onClick={() => setLanguageOverride('en')}>to-en</button>
      <button onClick={() => setLanguageOverride('ko')}>to-ko</button>
    </div>
  );
}

/** Mounts a card that appears only after the language has already resolved. */
function LateHarness() {
  const [mounted, setMounted] = useState(false);
  return (
    <div>
      <button onClick={() => setMounted(true)}>load-frames</button>
      {mounted && <Harness />}
    </div>
  );
}

/** Let the debounce timer, the fetch promise and the resulting re-render land. */
async function settle() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 300));
  });
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  FakeIntersectionObserver.instances = [];
  vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver);
  fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({
      results: [{ text: KOREAN, cached: false, translated: true }],
    }),
  }));
  vi.stubGlobal('fetch', fetchMock);
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('usePromptReadingTranslation registration (#804)', () => {
  it('translates on a plain first load in Korean', async () => {
    render(
      <LanguageProvider>
        <Harness />
      </LanguageProvider>
    );
    await act(async () => {});
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  it('translates a card that mounts after the language resolved', async () => {
    render(
      <LanguageProvider>
        <LateHarness />
      </LanguageProvider>
    );
    await act(async () => {});
    fireEvent.click(screen.getByText('load-frames'));
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  // Next 14 defaults reactStrictMode: true, so dev mounts, unmounts and
  // remounts every component. Refs survive that cycle; the DOM node and the
  // observer must end up consistent with each other anyway.
  it('translates on a first load under StrictMode', async () => {
    render(
      <StrictMode>
        <LanguageProvider>
          <Harness />
        </LanguageProvider>
      </StrictMode>
    );
    await act(async () => {});
    expect(FakeIntersectionObserver.observedCount()).toBeGreaterThan(0);
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  // The real shape of stage 7: frames arrive from Firestore long after the
  // language resolved, so the card's first ever registration happens with
  // `active` already true — and StrictMode then tears that registration down.
  it('translates a card that mounts late under StrictMode', async () => {
    render(
      <StrictMode>
        <LanguageProvider>
          <LateHarness />
        </LanguageProvider>
      </StrictMode>
    );
    await act(async () => {});
    fireEvent.click(screen.getByText('load-frames'));
    await act(async () => {});
    expect(FakeIntersectionObserver.observedCount()).toBeGreaterThan(0);
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  it('translates after a ko -> en -> ko round trip', async () => {
    render(
      <StrictMode>
        <LanguageProvider>
          <Harness />
        </LanguageProvider>
      </StrictMode>
    );
    await act(async () => {});
    fireEvent.click(screen.getByText('to-en'));
    await act(async () => {});
    fireEvent.click(screen.getByText('to-ko'));
    await act(async () => {});
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  // A caller's loading affordance is only real if something re-renders
  // between queueing the request and its reply.
  it('reports isLoading while a request is in flight', async () => {
    render(
      <LanguageProvider>
        <Harness />
      </LanguageProvider>
    );
    await act(async () => {});
    expect(screen.getByTestId('cell').dataset.loading).toBe('false');

    act(() => FakeIntersectionObserver.fireAll());
    expect(screen.getByTestId('cell').dataset.loading).toBe('true');
    expect(screen.getByTestId('cell').textContent).toBe(ENGLISH);

    await settle();
    expect(screen.getByTestId('cell').dataset.loading).toBe('false');
    expect(screen.getByTestId('cell').textContent).toBe(KOREAN);
  });

  it('issues no request while the language is English', async () => {
    localStorage.setItem('language_override', 'en');
    render(
      <LanguageProvider>
        <Harness />
      </LanguageProvider>
    );
    await act(async () => {});
    act(() => FakeIntersectionObserver.fireAll());
    await settle();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByTestId('cell').textContent).toBe(ENGLISH);
  });
});
