// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { FrameReferenceSnapshot } from '../services/firestore/types';
import FrameReferenceStrip from './FrameReferenceStrip';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const SHEET: FrameReferenceSnapshot = {
  url: 'https://cdn/taeuk.png',
  label: 'C_TAEUK_PRESENT (Taeuk)',
  role: 'sheet',
  loaded: true,
};
const BACKGROUND: FrameReferenceSnapshot = {
  url: 'https://cdn/throne.png',
  label: 'Background: Throne room',
  role: 'background',
  loaded: true,
};
const PRIOR: FrameReferenceSnapshot = {
  url: 'https://cdn/2a.png',
  label: 'Frame 2A',
  role: 'prior_frame',
  loaded: true,
};

function renderStrip(props: Partial<React.ComponentProps<typeof FrameReferenceStrip>> = {}) {
  const onOpenImage = vi.fn();
  const utils = render(
    <LanguageProvider>
      <FrameReferenceStrip onOpenImage={onOpenImage} {...props} />
    </LanguageProvider>
  );
  return { ...utils, onOpenImage };
}

const toggle = () => screen.getByRole('button', { expanded: false });

afterEach(cleanup);

describe('FrameReferenceStrip', () => {
  it('renders nothing for a frame with no recorded references and no missing sheets', () => {
    const { container } = renderStrip();
    expect(container.innerHTML).toBe("");
  });

  it('is collapsed to a one-line header with the count', () => {
    renderStrip({ references: [SHEET, BACKGROUND] });
    const header = toggle();
    expect(header.getAttribute('aria-expanded')).toBe('false');
    expect(header.textContent).toContain(interpolate(t('imagegen_refs_title'), { n: 2 }));
    expect(screen.queryByRole('button', { name: /Taeuk/ })).toBeNull();
  });

  it('shows each reference with its role and name once opened', () => {
    renderStrip({ references: [SHEET, BACKGROUND] });
    fireEvent.click(toggle());
    expect(screen.getByRole('button', { expanded: true })).toBeTruthy();
    expect(screen.getByRole('button', { name: `${t('imagegen_refs_role_sheet')}: Taeuk` })).toBeTruthy();
    expect(screen.getByRole('button', { name: `${t('imagegen_refs_role_background')}: Throne room` })).toBeTruthy();
  });

  it('opens the image modal for the clicked reference', () => {
    const { onOpenImage } = renderStrip({ references: [SHEET, BACKGROUND] });
    fireEvent.click(toggle());
    fireEvent.click(screen.getByRole('button', { name: /Throne room/ }));
    expect(onOpenImage).toHaveBeenCalledWith(BACKGROUND.url);
  });

  it('names an earlier frame by its role line, with the frame label', () => {
    renderStrip({ references: [PRIOR] });
    fireEvent.click(toggle());
    const earlier = interpolate(t('imagegen_refs_role_prior_frame'), { label: '2A' });
    expect(screen.getByRole('button', { name: earlier })).toBeTruthy();
  });

  it('marks a reference the backend could not load, and does not make it openable', () => {
    const { onOpenImage } = renderStrip({ references: [SHEET, { ...BACKGROUND, loaded: false }] });
    fireEvent.click(toggle());
    expect(screen.getByText(t('imagegen_refs_not_loaded'))).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Throne room/ })).toBeNull();
    expect(screen.getByRole('img', { name: new RegExp(t('imagegen_refs_not_loaded')) })).toBeTruthy();
    expect(onOpenImage).not.toHaveBeenCalled();
  });

  it('treats a reference whose fetch result is not recorded yet as loaded', () => {
    const { loaded: _loaded, ...pending } = SHEET;
    renderStrip({ references: [pending] });
    fireEvent.click(toggle());
    expect(screen.queryByText(t('imagegen_refs_not_loaded'))).toBeNull();
  });

  it('says so when no references were sent', () => {
    renderStrip({ references: [] });
    fireEvent.click(toggle());
    expect(screen.getByText(t('imagegen_refs_none'))).toBeTruthy();
  });

  it('shows labels only for a job from before roles', () => {
    renderStrip({ references: [{ url: 'https://cdn/old.png', label: 'C_ELISA_PRESENT (Elisa)' }] });
    fireEvent.click(toggle());
    expect(screen.getByRole('button', { name: 'Elisa' })).toBeTruthy();
  });

  it('ignores a role it does not know instead of inventing an instruction label', () => {
    renderStrip({ references: [{ url: 'https://cdn/x.png', label: 'Mystery', role: 'something_new' }] });
    fireEvent.click(toggle());
    expect(screen.getByRole('button', { name: 'Mystery' })).toBeTruthy();
  });

  it('warns about a character with no sheet, and keeps the warning visible while collapsed', () => {
    renderStrip({ references: [BACKGROUND], missingSheets: ['C_ELISA_PRESENT'] });
    const warning = screen.getByText(interpolate(t('imagegen_refs_missing_sheet'), { name: 'Elisa' }));
    expect(warning.closest('[hidden]')).toBeNull();
  });

  it('warns even for a frame with no recorded references', () => {
    renderStrip({ missingSheets: ['C_ELISA_PRESENT'] });
    expect(screen.getByText(interpolate(t('imagegen_refs_missing_sheet'), { name: 'Elisa' }))).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
