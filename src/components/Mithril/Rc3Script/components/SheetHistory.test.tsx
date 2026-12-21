// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3SheetDraw } from '../../services/firestore/types';
import type { Rc3SheetRestoreErrorCode } from '../hooks/useRc3Sheets';
import type { Rc3SheetRow } from '../utils/sheets';
import { drawnFromOlderText, drawnFromRecordVersion, SheetHistory } from './SheetHistory';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const entry = (imageRef: string, drawnAt: number | null, description: string | null = 'Red hair.'): Rc3SheetDraw => ({
  imageRef,
  prompt: `prompt of ${imageRef}`,
  promptSourceKo: null,
  promptBasis: null,
  drawnAt,
  references: [],
  description,
});

const row = (extra: Partial<Rc3SheetRow> = {}): Rc3SheetRow => ({
  kind: 'character',
  id: 'C_MINA',
  label: 'Mina',
  description: 'Red hair.',
  glossaryDescription: null,
  prompt: null,
  promptSourceKo: null,
  promptBasis: null,
  referenceImageRefs: [],
  sheetDrawnAt: 3000,
  docId: 'p1',
  imageRef: 'https://cdn/cur.webp',
  inGlossary: true,
  currentDraw: entry('https://cdn/cur.webp', 3000),
  // Already in S9 order, as `buildRc3SheetRows` gives it.
  history: [
    entry('https://cdn/b.webp', Date.parse('2026-11-12T10:00:00Z')),
    entry('https://cdn/a.webp', Date.parse('2026-11-11T10:00:00Z'), 'Blue hair.'),
    entry('https://cdn/d6.webp', null),
  ],
  ...extra,
});

const show = (
  r: Rc3SheetRow,
  props: { disabled?: boolean; saving?: boolean; errorCode?: Rc3SheetRestoreErrorCode | null } = {},
  onRestore = vi.fn()
) =>
  render(
    <LanguageProvider>
      <SheetHistory
        row={r}
        disabled={props.disabled ?? false}
        saving={props.saving ?? false}
        errorCode={props.errorCode ?? null}
        onRestore={onRestore}
      />
    </LanguageProvider>
  );

const useButton = (imageRef: string) =>
  screen.getByTestId(`sheet-use-C_MINA-${imageRef}`) as HTMLButtonElement;

afterEach(cleanup);

describe('SheetHistory (#1020)', () => {
  it('renders nothing for a sheet drawn once (R1)', () => {
    const { container } = show(row({ history: [] }));
    expect(container.innerHTML).toBe('');
  });

  it('is collapsed, with the entry count in the title (R1)', () => {
    show(row());
    const details = screen.getByTestId('sheet-history-C_MINA') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(details.querySelector('summary')!.textContent).toBe(
      interpolate(t('rc3_sheets_history_title'), { n: '3' })
    );
  });

  it('lists entries in row order with image and drawn time, and the D6 label last (R2)', () => {
    show(row());
    const items = screen.getAllByRole('listitem');
    expect(items.map((li) => li.querySelector('img')!.getAttribute('src'))).toEqual([
      'https://cdn/b.webp',
      'https://cdn/a.webp',
      'https://cdn/d6.webp',
    ]);
    expect(screen.getByTestId('sheet-entry-time-C_MINA-https://cdn/b.webp').textContent).toBe(
      new Date(Date.parse('2026-11-12T10:00:00Z')).toLocaleString('ko')
    );
    expect(screen.getByTestId('sheet-entry-time-C_MINA-https://cdn/d6.webp').textContent).toBe(
      t('rc3_sheets_history_before_kept')
    );
  });

  it('warns on an entry drawn from another description only (S10)', () => {
    show(row({ description: '  Red hair. ' }));
    expect(screen.getByTestId('sheet-entry-older-C_MINA-https://cdn/a.webp').textContent).toBe(
      t('rc3_sheets_history_older_text')
    );
    expect(screen.queryByTestId('sheet-entry-older-C_MINA-https://cdn/b.webp')).toBeNull();
    // A D6 entry compares too; it has the description at the time it was kept.
    expect(screen.queryByTestId('sheet-entry-older-C_MINA-https://cdn/d6.webp')).toBeNull();
  });

  it('restores the clicked entry', () => {
    const onRestore = vi.fn();
    const r = row();
    show(r, {}, onRestore);
    fireEvent.click(useButton('https://cdn/a.webp'));
    expect(onRestore).toHaveBeenCalledWith(r, r.history[1]);
    expect(useButton('https://cdn/a.webp').textContent).toBe(t('rc3_sheets_history_use'));
  });

  it('disables Use this sheet while busy or saving, and without an entry (S7)', () => {
    show(row(), { disabled: true });
    expect(useButton('https://cdn/b.webp').disabled).toBe(true);
    cleanup();
    show(row({ docId: null }));
    expect(useButton('https://cdn/b.webp').disabled).toBe(true);
    cleanup();
    show(row());
    expect(useButton('https://cdn/b.webp').disabled).toBe(false);
  });

  it.each([
    ['sheet_changed', 'rc3_sheets_restore_error_sheet_changed'],
    ['entry_not_found', 'rc3_sheets_restore_error_entry_not_found'],
    ['generic', 'rc3_sheets_restore_error_generic'],
  ] as const)('shows the %s error text (R3)', (code, key) => {
    show(row(), { errorCode: code });
    expect(screen.getByTestId('sheet-restore-error-C_MINA').textContent).toBe(t(key));
  });

  it('keeps the error visible when the reload emptied the list', () => {
    show(row({ history: [] }), { errorCode: 'entry_not_found' });
    expect(screen.queryByTestId('sheet-history-C_MINA')).toBeNull();
    expect(screen.getByTestId('sheet-restore-error-C_MINA').textContent).toBe(
      t('rc3_sheets_restore_error_entry_not_found')
    );
  });
});

describe('drawnFromOlderText (S10)', () => {
  it('compares trimmed descriptions and never warns on an unknown one', () => {
    expect(drawnFromOlderText(entry('x', 1, 'Red hair.'), ' Red hair. ')).toBe(false);
    expect(drawnFromOlderText(entry('x', 1, 'Red hair.'), 'Blue hair.')).toBe(true);
    expect(drawnFromOlderText(entry('x', 1, null), 'Blue hair.')).toBe(false);
    expect(drawnFromOlderText(null, 'Blue hair.')).toBe(false);
  });
});


// --- C-12 review C12-R-M4: a picture drawn from the approved record is never "drawn from an older description" -------

const FROM = (version: unknown) => ({
  schema: 'rc4.sheet_from_record.v1',
  source: { recordKey: 'rec_1', stateKey: 'st_age', version, digest: 'd', faceHiddenBy: [] },
  fallback: null,
}) as Rc3SheetDraw['fromRecord'];
const LOOK = 'hair silver; wearing a long red coat.';

describe('C-12: drawn from the approved record', () => {
  it('a record-drawn picture is never compared with the card line; a card-drawn one is, as before', () => {
    expect(drawnFromOlderText({ ...entry('x', 1, LOOK), fromRecord: FROM(4) }, 'Red hair.')).toBe(false);
    expect(drawnFromOlderText(entry('x', 1, LOOK), 'Red hair.')).toBe(true);
    // A draw that recorded only why it fell back to the card line is compared, as before.
    const fellBack = { ...entry('x', 1, 'Blue hair.'), fromRecord: { schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'not_approved' } };
    expect(drawnFromOlderText(fellBack, 'Red hair.')).toBe(true);
  });

  it('reads the version only from a source with a whole number', () => {
    expect(drawnFromRecordVersion({ fromRecord: FROM(4) })).toBe(4);
    for (const odd of [null, '4', 1.5, undefined]) expect(drawnFromRecordVersion({ fromRecord: FROM(odd) })).toBeNull();
    expect(drawnFromRecordVersion({ fromRecord: { schema: 's', source: null, fallback: 'x' } })).toBeNull();
    expect(drawnFromRecordVersion({ fromRecord: null })).toBeNull();
    expect(drawnFromRecordVersion({})).toBeNull();
    expect(drawnFromRecordVersion(null)).toBeNull();
  });

  for (const lang of ['ko', 'en'] as const) {
    it(`${lang}: a record-drawn entry says so, with its version, and no older warning; a card-drawn entry is as before`, () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const recordEntry = { ...entry('https://cdn/r.webp', 5, LOOK), fromRecord: FROM(4) };
      show(row({ history: [recordEntry, entry('https://cdn/a.webp', 4, 'Blue hair.')] }));
      expect(screen.getByTestId('sheet-entry-record-C_MINA-https://cdn/r.webp').textContent).toBe(
        interpolate(translate('rc3_sheets_history_from_record', lang), { version: '4' })
      );
      expect(screen.queryByTestId('sheet-entry-older-C_MINA-https://cdn/r.webp')).toBeNull();
      expect(screen.queryByTestId('sheet-entry-record-C_MINA-https://cdn/a.webp')).toBeNull();
      expect(screen.getByTestId('sheet-entry-older-C_MINA-https://cdn/a.webp').textContent).toBe(
        translate('rc3_sheets_history_older_text', lang)
      );
      localStorage.clear();
    });
  }

  it('the note is plain words in Korean and in English, naming the version', () => {
    for (const lang of ['ko', 'en'] as const) {
      const note = interpolate(translate('rc3_sheets_history_from_record', lang), { version: '7' });
      expect(note).toContain('7');
      expect(note).not.toMatch(/fromRecord|rc4|recordKey|\{version\}/);
    }
  });
});
