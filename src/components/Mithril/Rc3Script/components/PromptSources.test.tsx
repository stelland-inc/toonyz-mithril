// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { onFixRequest } from '@/lib/nav/fixTarget';
import { PromptSources, type Rc3PromptSource } from './PromptSources';

/** Owner, 2026-12-19: each picture says which approved card or sentence every part of it comes from. Invented data. */

const t = (key: TranslationKey, values: Record<string, string> = {}) => interpolate(translate(key, 'en'), values);
const SOURCES: Rc3PromptSource[] = [
  { part: 'camera', step: 'step4', approved: true, said: 'From the corridor, at eye level.' },
  { part: 'person', step: 'step3', id: 'CHAR:C_MINA', name: 'Mina', version: 2, approved: true },
  { part: 'place', step: 'step3', id: 'BG:L_ROOM', name: "Mina's room", approved: false },
  { part: 'object', step: 'step3', id: 'ITEM:I_BAG', name: 'small bag', approved: null },
];
const show = (sources?: Rc3PromptSource[]) =>
  render(<LanguageProvider><PromptSources sources={sources} shotId="S1" /></LanguageProvider>);

beforeEach(() => localStorage.setItem('language_override', 'en'));
afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe('PromptSources', () => {
  it('names each part, its step and its own words, and never an ID', () => {
    show(SOURCES);
    fireEvent.click(screen.getByText(t('rc3_src_title_waiting', { n: '1' })));
    expect(screen.getByText('From the corridor, at eye level.')).toBeTruthy();
    expect(screen.getByText("Mina's room")).toBeTruthy();
    expect(screen.getAllByText(t('rc3_pplan_approved'))).toHaveLength(2); // nothing to approve says nothing
    expect(document.body.textContent).not.toMatch(/C_MINA|L_ROOM|I_BAG/);
  });

  it('opens the Step 3 card that waits for a yes', () => {
    const asked = vi.fn();
    const stop = onFixRequest(asked);
    show(SOURCES);
    fireEvent.click(screen.getByText(t('rc3_src_title_waiting', { n: '1' })));
    fireEvent.click(screen.getByRole('button', { name: t('rc3_src_approve') }));
    expect(asked).toHaveBeenCalledWith({ stage: 41, id: 'sheet:L_ROOM' });
    stop();
  });

  it('says when everything is approved, and shows nothing where the server lists nothing', () => {
    show(SOURCES.slice(0, 2));
    expect(screen.getByText(t('rc3_src_title'))).toBeTruthy();
    cleanup();
    expect(show(undefined).container.innerHTML).toBe('');
  });
});
