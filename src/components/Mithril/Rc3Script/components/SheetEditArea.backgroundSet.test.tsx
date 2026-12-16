// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- test fixtures: the PD's Korean description and the stored Korean line, not UI strings */
/** #1121 R13: a background card says what the picture is drawn from, under the description, read-only. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3SheetRow } from '../utils/sheets';
import { SheetEditArea } from './SheetEditArea';

afterEach(cleanup);

const row = (extra: Partial<Rc3SheetRow> = {}): Rc3SheetRow =>
  ({
    kind: 'background', id: 'L_CAFE', label: 'Cafe', docId: 'b1', description: '다낭의 카페', glossaryDescription: null,
    descriptionEn: 'An empty cafe', descriptionEnBasis: '다낭의 카페', descriptionEnMode: 'set:v1', descriptionSetKo: '빈 카페, 담쟁이',
    prompt: null, promptSourceKo: null, promptBasis: null, referenceImageRefs: [], imageRef: null, sheetDrawnAt: null,
    currentDraw: null, history: [], ...extra,
  }) as unknown as Rc3SheetRow;

function card(r: Rc3SheetRow, setText: boolean | undefined, outputLanguage?: 'ko' | 'en') {
  const actions = {
    defaultPrompt: () => 'prompt', nextDrawing: () => null, saveDescription: vi.fn(), descriptionUnchanged: vi.fn(),
    rebuildPrompt: vi.fn(), unsavedPrompt: () => null, addReferences: vi.fn(), removeReference: vi.fn(),
    ...(setText === undefined ? {} : { backgroundSetText: setText }),
    ...(outputLanguage ? { outputLanguage } : {}),
  };
  render(<LanguageProvider><SheetEditArea row={r} actions={actions as never} /></LanguageProvider>);
  fireEvent.click(screen.getByRole('button', { name: new RegExp(translate('rc3_sheets_edit', 'ko')) }));
}

describe('background set line (#1121 D8)', () => {
  it('shows the Korean line and the hint for a current set copy, with no input of its own', async () => {
    card(row(), true);
    const line = await screen.findByTestId('sheet-bg-set-L_CAFE');
    expect(line.textContent).toContain(translate('rc3_sheets_bg_set_line', 'ko').replace('{text}', '빈 카페, 담쟁이'));
    expect(line.textContent).toContain(translate('rc3_sheets_bg_set_hint', 'ko'));
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
  });

  it('shows the English set text on a project that writes in English (#1122 R11)', async () => {
    card(row({ descriptionSetKo: null }), true, 'en');
    const line = await screen.findByTestId('sheet-bg-set-L_CAFE');
    expect(line.textContent).toContain(translate('rc3_sheets_bg_set_line', 'ko').replace('{text}', 'An empty cafe'));
  });

  it('says the fallback for a current literal copy', async () => {
    card(row({ descriptionEnMode: 'literal', descriptionSetKo: null }), true);
    expect((await screen.findByTestId('sheet-bg-set-fallback-L_CAFE')).textContent).toBe(translate('rc3_sheets_bg_set_fallback', 'ko'));
    expect(screen.queryByTestId('sheet-bg-set-L_CAFE')).toBeNull();
  });

  it.each([
    ['no copy', { descriptionEn: null, descriptionEnBasis: null, descriptionEnMode: null, descriptionSetKo: null }],
    ['an outdated copy', { descriptionEnBasis: '다른 설명' }],
    ['a copy with no mode', { descriptionEnMode: null, descriptionSetKo: null }],
  ])('shows nothing for %s', async (_l, extra) => {
    card(row(extra as Partial<Rc3SheetRow>), true);
    await screen.findByLabelText(translate('rc3_sheets_description', 'ko'));
    expect(screen.queryByTestId('sheet-bg-set-L_CAFE')).toBeNull();
    expect(screen.queryByTestId('sheet-bg-set-fallback-L_CAFE')).toBeNull();
  });

  it.each([false, undefined])('shows nothing with the switch off (%s)', async (setText) => {
    card(row(), setText);
    await screen.findByLabelText(translate('rc3_sheets_description', 'ko'));
    expect(screen.queryByTestId('sheet-bg-set-L_CAFE')).toBeNull();
  });

  it('shows nothing on a character or item card', async () => {
    card(row({ kind: 'character' }), true);
    await screen.findByLabelText(translate('rc3_sheets_description', 'ko'));
    expect(screen.queryByTestId('sheet-bg-set-L_CAFE')).toBeNull();
  });
});
