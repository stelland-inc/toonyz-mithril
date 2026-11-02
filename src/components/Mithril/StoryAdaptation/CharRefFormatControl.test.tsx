// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { CharRefFormatControl } from './CharRefFormatControl';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

type Props = Parameters<typeof CharRefFormatControl>[0];
const base: Props = { isAdmin: true, value: undefined, madeWith: undefined, hasStoryboard: false, disabled: false, onChange: () => {} };
const renderControl = (props: Partial<Props> = {}) =>
  render(<LanguageProvider><CharRefFormatControl {...base} {...props} /></LanguageProvider>);

afterEach(cleanup);

describe('CharRefFormatControl', () => {
  it('renders nothing for a non-admin', () => {
    const { container } = renderControl({ isAdmin: false });
    expect(container.querySelector('select')).toBeNull();
  });

  it('saves the chosen format', () => {
    const onChange = vi.fn();
    renderControl({ onChange });
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'id_only' } });
    expect(onChange).toHaveBeenCalledWith('id_only');
  });

  it('clears the field when Default is chosen', () => {
    const onChange = vi.fn();
    renderControl({ value: 'id_appearance', onChange });
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith(undefined);
  });

  it('is disabled while generating', () => {
    renderControl({ disabled: true });
    expect((screen.getByRole('combobox') as HTMLSelectElement).disabled).toBe(true);
  });

  it('shows what the storyboard was made with and no note when it matches', () => {
    renderControl({ value: 'id_only', madeWith: 'id_only', hasStoryboard: true });
    expect(
      screen.getByText(`${t('story_adaptation_char_ref_format_made_with')}: ${t('story_adaptation_char_ref_format_id_only')}`),
    ).toBeTruthy();
    expect(screen.queryByText(t('story_adaptation_char_ref_format_mismatch_note'))).toBeNull();
  });

  it('shows the mismatch note when the setting differs from the stamp', () => {
    renderControl({ value: 'id_only', madeWith: undefined, hasStoryboard: true });
    expect(screen.getByText(t('story_adaptation_char_ref_format_mismatch_note'))).toBeTruthy();
  });

  it('shows neither label nor note before a storyboard exists', () => {
    renderControl({ value: 'id_only', hasStoryboard: false });
    expect(screen.queryByText(t('story_adaptation_char_ref_format_mismatch_note'))).toBeNull();
    expect(screen.queryByText(new RegExp(t('story_adaptation_char_ref_format_made_with')))).toBeNull();
  });
});
