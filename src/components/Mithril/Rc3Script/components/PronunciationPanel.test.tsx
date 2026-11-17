// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockCall = vi.fn();

vi.mock('../../services/firestore/rc3VoiceBible', () => ({
  subscribeToRc3Lexicon: (...args: unknown[]) => mockSubscribe(...args),
}));

vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return { ...actual, callVoiceBible: (...args: unknown[]) => mockCall(...args) };
});

import { VoiceBibleError } from '@/lib/rc3/rc3VoiceBible';
import { PronunciationPanel } from './PronunciationPanel';

const lexicon = {
  version: 3,
  terms: [
    { term: 'Sabangsin', lang: 'en', alias: null, ipa: null, source: 'glossary' },
    { term: 'Eunho', lang: 'en', alias: 'Eun-ho', ipa: null, source: 'pd' },
  ],
  provider: { elevenlabs: { dictionaryId: 'pd1', versionId: 'ver2', syncedVersion: 2, rulesCount: 1 } },
};

let current: unknown = lexicon;
const show = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <PronunciationPanel projectId="p1" seriesId="s1" approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  current = lexicon;
  mockSubscribe.mockReset().mockImplementation((_p: string, _s: string | null, cb: (l: unknown) => void) => {
    cb(current);
    return () => {};
  });
  mockCall.mockReset().mockResolvedValue({});
});
afterEach(cleanup);

describe('PronunciationPanel (audio V3)', () => {
  it('shows each term and whether the provider copy is behind', () => {
    show();
    expect(mockSubscribe).toHaveBeenCalledWith('p1', 's1', expect.any(Function));
    expect(screen.getByTestId('lexicon-status').textContent).toBe(
      interpolate(t('rc3_lexicon_behind'), { synced: 2, version: 3 })
    );
    expect((screen.getByTestId('lexicon-alias-1') as HTMLInputElement).value).toBe('Eun-ho');
    cleanup();
    current = { ...lexicon, provider: { elevenlabs: { ...lexicon.provider.elevenlabs, syncedVersion: 3 } } };
    show();
    expect(screen.getByTestId('lexicon-status').textContent).toBe(
      interpolate(t('rc3_lexicon_synced'), { version: 3, rules: 1 })
    );
  });

  it('saves edited terms, and syncs only when nothing is unsaved', async () => {
    show();
    fireEvent.change(screen.getByTestId('lexicon-alias-0'), { target: { value: 'Sa-bang-sin' } });
    expect((screen.getByTestId('lexicon-sync') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('lexicon-add'));
    fireEvent.click(screen.getByTestId('lexicon-remove-2'));
    fireEvent.click(screen.getByTestId('lexicon-save'));
    await waitFor(() =>
      expect(mockCall).toHaveBeenCalledWith('lexiconTerms', {
        projectId: 'p1',
        terms: [{ ...lexicon.terms[0], alias: 'Sa-bang-sin' }, lexicon.terms[1]],
      })
    );
    cleanup();
    show();
    fireEvent.click(screen.getByTestId('lexicon-sync'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('lexiconSync', { projectId: 'p1' }));
  });

  it('seeds the glossary names and explains an empty sync', async () => {
    current = null;
    mockCall.mockRejectedValueOnce(new VoiceBibleError('No term has an alias or IPA yet', 'nothing_to_sync'));
    show();
    expect(screen.getByText(t('rc3_lexicon_empty'))).toBeTruthy();
    expect((screen.getByTestId('lexicon-sync') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('lexicon-seed'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('lexiconSeed', { projectId: 'p1' }));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_lexicon_nothing_to_sync'));
  });

  it('is read-only without an approver', () => {
    show(null);
    expect((screen.getByTestId('lexicon-seed') as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId('lexicon-alias-0') as HTMLInputElement).disabled).toBe(true);
  });
});
