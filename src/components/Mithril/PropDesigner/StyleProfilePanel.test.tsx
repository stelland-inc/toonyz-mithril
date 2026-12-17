// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import StyleProfilePanel from './StyleProfilePanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const open = () => fireEvent.click(screen.getByRole('button', { name: new RegExp(t('propdesigner_style_profile')) }));

describe('StyleProfilePanel save (handoff P1-7)', () => {
  it('says Saved after a save, and a failed save keeps the text and Try again writes it', async () => {
    vi.useFakeTimers();
    const onSave = vi.fn().mockRejectedValueOnce(new Error('PERMISSION_DENIED')).mockResolvedValue(undefined);
    render(
      <LanguageProvider>
        <StyleProfilePanel projectId="p" profile={null} onSave={onSave} />
      </LanguageProvider>
    );
    open();
    const box = screen.getByPlaceholderText(t('propdesigner_style_rules_placeholder'));
    fireEvent.change(box, { target: { value: 'soft watercolor' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(onSave).toHaveBeenLastCalledWith([], 'soft watercolor');
    expect(screen.getByText(t('style_save_failed'))).toBeTruthy();
    expect(screen.queryByText(/PERMISSION_DENIED/)).toBeNull();
    expect((box as HTMLTextAreaElement).value).toBe('soft watercolor');

    await act(async () => {
      fireEvent.click(screen.getByTestId('style-save-retry'));
    });
    expect(onSave).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('style-saved')).toBeTruthy();
    expect(screen.queryByText(t('style_save_failed'))).toBeNull();
  });

  it('writes an edit still waiting for its save when the panel goes away', async () => {
    vi.useFakeTimers();
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { unmount } = render(
      <LanguageProvider>
        <StyleProfilePanel projectId="p" profile={null} onSave={onSave} />
      </LanguageProvider>
    );
    open();
    fireEvent.change(screen.getByPlaceholderText(t('propdesigner_style_rules_placeholder')), { target: { value: 'ink' } });
    unmount();
    expect(onSave).toHaveBeenCalledWith([], 'ink');
  });
});
