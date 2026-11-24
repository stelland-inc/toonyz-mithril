// @vitest-environment jsdom
/**
 * The toast layer: the calling API is unchanged; success and failure are told apart
 * (kind label, and status vs alert); toasts close by themselves, but not while the stack
 * is hovered; repeats fold into one card; past five, toasts wait in a queue with Clear all.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import { ToastProvider, useToast } from '../use-toast';

vi.hoisted(() => {
  if (typeof window !== 'undefined' && !window.matchMedia) {
    window.matchMedia = ((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
  }
});

const t = (key: TranslationKey) => translate(key, 'ko');
let api: ReturnType<typeof useToast>;
function Grab() {
  api = useToast();
  return null;
}

const stack = () => screen.getByRole('region', { name: t('toast_region') });
const list = () => stack().querySelector('ol')!;

beforeEach(() => {
  // Only the toast timers are faked; animation frames stay real so exits can finish.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] });
  render(
    <LanguageProvider>
      <ToastProvider>
        <Grab />
      </ToastProvider>
    </LanguageProvider>,
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('toasts', () => {
  it('tells success and failure apart', () => {
    act(() => {
      api.toast({ variant: 'success', title: 'Saved' });
      api.toast({ variant: 'destructive', title: 'Could not save' });
    });
    const ok = screen.getByRole('status');
    expect(within(ok).getByText(t('toast_kind_success'))).toBeTruthy();
    expect(within(ok).getByText('Saved')).toBeTruthy();
    const failed = screen.getByRole('alert');
    expect(within(failed).getByText(t('toast_kind_error'))).toBeTruthy();
    expect(within(failed).getByText('Could not save')).toBeTruthy();
  });

  it('closes by itself after its duration, but not while the stack is hovered', async () => {
    act(() => {
      api.toast({ variant: 'success', title: 'Saved', duration: 1000 });
    });
    fireEvent.mouseEnter(list());
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.queryByText('Saved')).not.toBeNull();

    fireEvent.mouseLeave(list());
    act(() => vi.advanceTimersByTime(1100));
    vi.useRealTimers();
    await waitFor(() => expect(screen.queryByText('Saved')).toBeNull(), { timeout: 1000 });
  });

  it('folds an identical toast into the one on screen with a count', () => {
    let first = '';
    let second = '';
    act(() => {
      first = api.toast({ variant: 'destructive', title: 'Network error' });
      second = api.toast({ variant: 'destructive', title: 'Network error' });
    });
    expect(second).toBe(first);
    expect(screen.getAllByText('Network error')).toHaveLength(1);
    expect(screen.getByText('×2')).toBeTruthy();
  });

  it('queues toasts beyond five and clears them all', async () => {
    act(() => {
      for (let i = 1; i <= 8; i++) api.toast({ title: `Note ${i}` });
    });
    expect(screen.queryByText('Note 3')).toBeNull();
    expect(screen.getByText('Note 8')).toBeTruthy();
    fireEvent.mouseEnter(list());
    const more = translate('toast_more', 'ko').replace('{count}', '3');
    expect(screen.getByText(more)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: t('toast_clear_all') }));
    expect(api.toasts).toHaveLength(0);
  });

  it('dismisses from the close button', async () => {
    act(() => {
      api.toast({ title: 'Heads up', duration: 0 });
    });
    fireEvent.click(screen.getByRole('button', { name: t('toast_close') }));
    vi.useRealTimers();
    await waitFor(() => expect(screen.queryByText('Heads up')).toBeNull(), { timeout: 1000 });
  });
});
