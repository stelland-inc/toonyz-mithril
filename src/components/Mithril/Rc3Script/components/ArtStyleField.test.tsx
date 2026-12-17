// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import ArtStyleField from './ArtStyleField';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const onSave = vi.fn();
const page = (saved: string, effective: string) => (
  <LanguageProvider>
    <ArtStyleField saved={saved} effective={effective} onSave={onSave} />
  </LanguageProvider>
);
const input = () => screen.getByRole('textbox') as HTMLInputElement;
const apply = () => screen.getByTestId('rc3-art-style-apply') as HTMLButtonElement;

afterEach(() => {
  cleanup();
  onSave.mockReset();
});

describe('ArtStyleField (#1156)', () => {
  it('shows the style in use when none is saved, and writes nothing on open', () => {
    render(page('', 'WEBTOON'));
    expect(input().value).toBe('WEBTOON');
    expect(onSave).not.toHaveBeenCalled();
  });

  it('lets the prefilled style be applied as it is', async () => {
    onSave.mockResolvedValue(undefined);
    render(page('', 'WEBTOON'));
    fireEvent.click(apply());
    await waitFor(() => expect(onSave).toHaveBeenCalledWith('WEBTOON'));
  });

  it('enables Apply only when the text differs from the saved style', () => {
    render(page('INK', 'INK'));
    expect(apply().disabled).toBe(true);
    fireEvent.change(input(), { target: { value: 'WATERCOLOUR' } });
    expect(apply().disabled).toBe(false);
  });

  it('has nothing to apply when there is no style at all', () => {
    render(page('', ''));
    expect(apply().disabled).toBe(true);
  });

  it('follows the style in use again after a save, also after clearing it', async () => {
    onSave.mockResolvedValue(undefined);
    const view = render(page('INK', 'INK'));
    fireEvent.change(input(), { target: { value: '' } });
    fireEvent.click(apply());
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(''));
    view.rerender(page('', 'WEBTOON'));
    await waitFor(() => expect(input().value).toBe('WEBTOON'));
  });

  it('keeps the typed text and says so when the save fails', async () => {
    onSave.mockRejectedValue(new Error('denied'));
    render(page('', 'WEBTOON'));
    fireEvent.change(input(), { target: { value: 'INK' } });
    fireEvent.click(apply());
    expect(await screen.findByText(t('rc3_sheets_art_style_failed'))).toBeTruthy();
    expect(input().value).toBe('INK');
  });
});
