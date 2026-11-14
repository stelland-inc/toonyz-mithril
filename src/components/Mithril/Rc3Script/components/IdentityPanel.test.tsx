// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { UseRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel } from './IdentityPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

function identity(list: Rc3IdentityList | null): UseRc3Identity {
  return {
    list,
    busy: null,
    error: null,
    cut: vi.fn(async () => {}),
    decide: vi.fn(async () => {}),
    saveRecord: vi.fn(async () => {}),
  };
}

const LIST: Rc3IdentityList = {
  rows: [
    {
      entityId: 'C_NARIN_CHILD',
      name: 'C_NARIN_CHILD',
      sheetImageRef: 'https://cdn/sheet.png',
      crops: { key: 'k', status: 'auto', crops: { face: 'https://cdn/face.png', body: 'https://cdn/body.png' }, printedText: true },
      usable: true,
      record: null,
    },
  ],
  records: {},
  findings: [{ entityId: 'C_NARIN_CHILD', inheritsFrom: 'C_NARIN', code: 'VARIANT_HAIR_COLOUR', detail: 'black → brown' }],
};

const others = [{ id: 'C_NARIN', label: 'Narin' }];

function renderPanel(id: UseRc3Identity, drawn = true) {
  return render(
    <LanguageProvider>
      <IdentityPanel entityId="C_NARIN_CHILD" drawn={drawn} others={others} identity={id} />
    </LanguageProvider>
  );
}

describe('IdentityPanel (audit P1.3)', () => {
  it('shows the crops, their status and the variant finding, and approves', () => {
    const id = identity(LIST);
    renderPanel(id);
    expect(screen.getAllByRole('img').map((img) => img.getAttribute('src'))).toEqual(['https://cdn/face.png', 'https://cdn/body.png']);
    expect(screen.getByTestId('identity-status-C_NARIN_CHILD').textContent).toBe(t('rc3_identity_status_auto'));
    expect(screen.getByText(t('rc3_identity_printed_text'))).toBeTruthy();
    expect(screen.getByTestId('identity-finding-C_NARIN_CHILD').textContent).toBe(
      interpolate(t('rc3_identity_variant_hair'), { detail: 'black → brown' })
    );
    fireEvent.click(screen.getByText(t('rc3_identity_approve')));
    expect(id.decide).toHaveBeenCalledWith('C_NARIN_CHILD', 'approved');
  });

  it('saves the hidden face and the variant link with its age note', () => {
    const id = identity(LIST);
    renderPanel(id);
    const save = screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-face-hidden-C_NARIN_CHILD'));
    expect(screen.getByRole('option', { name: 'Narin · C_NARIN' })).toBeTruthy();
    fireEvent.change(screen.getByTestId('identity-variant-C_NARIN_CHILD'), { target: { value: 'C_NARIN' } });
    fireEvent.change(screen.getByTestId('identity-age-C_NARIN_CHILD'), { target: { value: 'aged about 8' } });
    fireEvent.click(save);
    expect(id.saveRecord).toHaveBeenCalledWith('C_NARIN_CHILD', {
      inheritsFrom: 'C_NARIN',
      ageNote: 'aged about 8',
      constraints: [{ kind: 'face_hidden' }],
    });
  });

  it('offers to cut crops for a drawn sheet that has none, and nothing before the sheet is drawn', () => {
    const empty: Rc3IdentityList = { ...LIST, rows: [{ ...LIST.rows[0], crops: null, usable: false }], findings: [] };
    const id = identity(empty);
    renderPanel(id);
    fireEvent.click(screen.getByText(t('rc3_identity_cut')));
    expect(id.cut).toHaveBeenCalledWith('C_NARIN_CHILD');
    cleanup();
    renderPanel(identity(empty), false);
    expect(screen.queryByText(t('rc3_identity_cut'))).toBeNull();
    expect(screen.getByTestId('identity-face-hidden-C_NARIN_CHILD')).toBeTruthy();
  });

  it('renders nothing until the list is loaded', () => {
    renderPanel(identity(null));
    expect(screen.queryByTestId('identity-C_NARIN_CHILD')).toBeNull();
  });
});
