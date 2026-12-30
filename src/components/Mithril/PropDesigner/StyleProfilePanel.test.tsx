// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import StyleProfilePanel from './StyleProfilePanel';

const upload = vi.hoisted(() => vi.fn());
vi.mock('../services/s3', () => ({ uploadPropReferenceImage: upload }));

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

describe('StyleProfilePanel save order and leaving', () => {
  it('an older save failing after a newer one landed does not bring its values back', async () => {
    vi.useFakeTimers();
    let failFirst!: (e: Error) => void;
    const onSave = vi
      .fn()
      .mockImplementationOnce(() => new Promise<void>((_, reject) => (failFirst = reject)))
      .mockResolvedValue(undefined);
    render(
      <LanguageProvider>
        <StyleProfilePanel projectId="p" profile={null} onSave={onSave} />
      </LanguageProvider>
    );
    open();
    const box = screen.getByPlaceholderText(t('propdesigner_style_rules_placeholder'));
    fireEvent.change(box, { target: { value: 'first' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    fireEvent.change(box, { target: { value: 'second' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    await act(async () => failFirst(new Error('late')));
    expect(screen.getByTestId('style-saved')).toBeTruthy();
    expect(screen.queryByTestId('style-save-retry')).toBeNull();
  });

  it('leaving after a failed save tries the kept text once more', async () => {
    vi.useFakeTimers();
    const onSave = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(undefined);
    const { unmount } = render(
      <LanguageProvider>
        <StyleProfilePanel projectId="p" profile={null} onSave={onSave} />
      </LanguageProvider>
    );
    open();
    fireEvent.change(screen.getByPlaceholderText(t('propdesigner_style_rules_placeholder')), { target: { value: 'kept' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(screen.getByTestId('style-save-retry')).toBeTruthy();
    unmount();
    expect(onSave).toHaveBeenCalledTimes(2);
    expect(onSave).toHaveBeenLastCalledWith([], 'kept');
  });
});

describe('StyleProfilePanel images', () => {
  it("stores each image under its own name with the project's files, and saves the addresses", async () => {
    upload.mockResolvedValueOnce('https://cdn/a.webp').mockResolvedValueOnce('https://cdn/b.webp');
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { container } = render(
      <LanguageProvider>
        <StyleProfilePanel projectId="p" profile={null} onSave={onSave} defaultOpen />
      </LanguageProvider>
    );
    const files = ['a', 'b'].map((name) => new File([name], `${name}.png`, { type: 'image/png' }));
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files } });
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(['https://cdn/a.webp', 'https://cdn/b.webp'], ''));
    expect(upload.mock.calls.map((call) => call.slice(0, 4))).toEqual([
      ['p', 'style-images', btoa('a'), 'image/png'],
      ['p', 'style-images', btoa('b'), 'image/png'],
    ]);
    expect(upload.mock.calls[0][4]).not.toBe(upload.mock.calls[1][4]);
  });
});
