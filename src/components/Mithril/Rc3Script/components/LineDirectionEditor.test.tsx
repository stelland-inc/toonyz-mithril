// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3DialogueRecord } from '../../services/firestore/types';
import { DialogueRecordPanel } from './DialogueRecordPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

const RECORD = {
  lines: [
    { lineId: 'B2', shotId: 'SH1', speaker: 'C_A', role: 'lipsync', text: 'Go', issues: [] },
    { lineId: 'B3', shotId: 'SH2', speaker: 'C_B', role: 'layer', text: 'Wait', issues: [] },
  ],
  issues: 0,
} as unknown as Rc3DialogueRecord;

function panel(onDirect?: (lineId: string, value: object) => void, direction = {}) {
  render(
    <LanguageProvider>
      <details open>
        <DialogueRecordPanel record={RECORD} names={(id) => id} direction={direction} onDirect={onDirect} />
      </details>
    </LanguageProvider>
  );
}

describe('the PD direction per line (audit P3.1)', () => {
  it('directs only lip-synced lines and saves the tag, loudness and pace', async () => {
    const onDirect = vi.fn();
    panel(onDirect, { B2: { tag: 'tired' } });
    expect(screen.queryByTestId('line-direction-B3')).toBeNull();
    const tag = screen.getByLabelText(t('rc3_line_direction_tag')) as HTMLInputElement;
    expect(tag.value).toBe('tired');
    const save = screen.getByRole('button', { name: t('rc3_line_direction_save') }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(tag, { target: { value: 'voice shaking' } });
    fireEvent.change(screen.getByLabelText(t('rc3_line_direction_loudness')), { target: { value: 'whisper' } });
    fireEvent.change(screen.getByLabelText(t('rc3_line_direction_pace')), { target: { value: 'fast' } });
    fireEvent.click(save);
    await waitFor(() =>
      expect(onDirect).toHaveBeenCalledWith('B2', { tag: 'voice shaking', loudness: 'whisper', pace: 'fast' })
    );
  });

  it('shows no editor without the switch', () => {
    panel(undefined);
    expect(screen.queryByTestId('line-direction-B2')).toBeNull();
  });
});
