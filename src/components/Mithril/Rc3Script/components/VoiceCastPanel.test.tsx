// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { TTS_VOICES } from '@/utils/voiceAssignment';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockSet = vi.fn();

vi.mock('../../services/firestore/rc3VoiceCast', () => ({
  subscribeToRc3VoiceCast: (...args: unknown[]) => mockSubscribe(...args),
  setRc3CastVoice: (...args: unknown[]) => mockSet(...args),
}));

import { VoiceCastPanel } from './VoiceCastPanel';

const male = TTS_VOICES.filter((v) => v.gender === 'male');
const cast = [{ key: 'k1', identity: 'Eunho', voiceId: male[0].id, gender: 'male' }];

const show = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }, seriesId: string | null = 's1') =>
  render(
    <LanguageProvider>
      <VoiceCastPanel projectId="p1" seriesId={seriesId} approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  mockSubscribe.mockReset().mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
    cb(cast);
    return () => {};
  });
  mockSet.mockReset().mockResolvedValue(undefined);
});
afterEach(cleanup);

describe('VoiceCastPanel (batch 11)', () => {
  it('lists each cast character with its gender voices and saves the PD pick', async () => {
    show();
    expect(mockSubscribe).toHaveBeenCalledWith('p1', 's1', expect.any(Function));
    const select = screen.getByTestId('voice-cast-Eunho') as HTMLSelectElement;
    expect(select.value).toBe(male[0].id);
    expect(Array.from(select.options).map((o) => o.value)).toEqual(
      TTS_VOICES.filter((v) => !v.gender || v.gender === 'male').map((v) => v.id)
    );
    fireEvent.change(select, { target: { value: male[1].id } });
    await waitFor(() => expect(mockSet).toHaveBeenCalledWith('p1', 's1', 'Eunho', male[1].id, 'PD Kim'));
  });

  it('says when the pick could not be saved, and is read-only without an approver', async () => {
    mockSet.mockRejectedValue(new Error('permission-denied'));
    show();
    fireEvent.change(screen.getByTestId('voice-cast-Eunho'), { target: { value: male[1].id } });
    expect(await screen.findByText(interpolate(t('rc3_voice_cast_save_failed'), { name: 'Eunho' }))).toBeTruthy();
    cleanup();
    show(null);
    expect((screen.getByTestId('voice-cast-Eunho') as HTMLSelectElement).disabled).toBe(true);
  });

  it('renders nothing before any character is cast', () => {
    mockSubscribe.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([]);
      return () => {};
    });
    const { container } = show();
    expect(container.textContent).toBe('');
  });

  it('names and marks an old voice that is no longer offered (owner 2026-12-31)', () => {
    mockSubscribe.mockImplementation((_p: string, _s: string | null, cb: (c: unknown[]) => void) => {
      cb([{ ...cast[0], voiceId: '29vD33N1CtxCmqQRPOHJ' }]);
      return () => {};
    });
    show();
    const select = screen.getByTestId('voice-cast-Eunho') as HTMLSelectElement;
    expect(select.selectedOptions[0].textContent).toBe(interpolate(t('rc3_voice_retired_option'), { name: 'Drew' }));
    expect(screen.getByTestId('voice-cast-retired-Eunho').textContent).toBe(t('rc3_voice_cast_retired_note'));
  });
});
