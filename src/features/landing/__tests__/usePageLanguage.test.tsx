// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import LanguageSetter from '@/components/LanguageSetter';
import { LanguageProvider, useLanguage } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { usePageLanguage } from '../hooks/usePageLanguage';

type Page = 'home' | 'studio';

function Screen({ language, choose, text }: { language: string; choose: (next: 'ko' | 'en') => void; text: string }) {
  return (
    <>
      <p data-testid="language">{language}</p>
      <p data-testid="text">{text}</p>
      <button onClick={() => choose('en')}>en</button>
      <button onClick={() => choose('ko')}>ko</button>
    </>
  );
}
function Home() {
  const { language, switchLanguage, t } = usePageLanguage();
  return <Screen language={language} choose={switchLanguage} text={t('mithril_home_nav_sign_in')} />;
}
function Studio() {
  const { language, setLanguageOverride, t } = useLanguage();
  return <Screen language={language} choose={setLanguageOverride} text={t('mithril_home_nav_sign_in')} />;
}

// As in the root layout: in-app navigation swaps the page and keeps the provider mounted.
const app = (page: Page) => (
  <LanguageProvider>
    <LanguageSetter />
    {page === 'home' ? <Home key="home" /> : <Studio key="studio" />}
  </LanguageProvider>
);
const choose = (language: 'ko' | 'en') => act(async () => screen.getByText(language, { selector: 'button' }).click());
const expectLanguage = (language: 'ko' | 'en') => {
  expect(screen.getByTestId('language').textContent).toBe(language);
  expect(screen.getByTestId('text').textContent).toBe(translate('mithril_home_nav_sign_in', language));
};

beforeEach(() => localStorage.clear());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('usePageLanguage follows the site-wide language (#1150)', () => {
  it.each([
    ['home', 'studio', 'ko', 'en'],
    ['home', 'studio', 'en', 'ko'],
    ['studio', 'home', 'ko', 'en'],
    ['studio', 'home', 'en', 'ko'],
  ] as const)('a change on %s holds on %s without a reload (%s -> %s)', async (from, to, before, after) => {
    localStorage.setItem('language_override', before);
    const view = render(app(from));
    expectLanguage(before);
    await choose(after);
    expectLanguage(after);
    view.rerender(app(to));
    expectLanguage(after);
  });

  it.each(['home', 'studio'] as const)('a choice on the homepage survives a reload on %s', async (page) => {
    localStorage.setItem('language_override', 'ko');
    const view = render(app('home'));
    await choose('en');
    view.unmount();
    render(app(page));
    expectLanguage('en');
  });

  it.each([
    ['en-US', 'en'],
    ['ko-KR', 'ko'],
  ] as const)('with nothing chosen and a %s browser, both show %s', (browser, language) => {
    vi.spyOn(navigator, 'language', 'get').mockReturnValue(browser);
    const view = render(app('home'));
    expectLanguage(language);
    view.rerender(app('studio'));
    expectLanguage(language);
    expect(localStorage.getItem('language_override')).toBeNull();
  });

  it('a choice still applies when storage is unavailable', async () => {
    localStorage.setItem('language_override', 'ko');
    const view = render(app('home'));
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    await choose('en');
    view.rerender(app('studio'));
    expectLanguage('en');
  });
});
