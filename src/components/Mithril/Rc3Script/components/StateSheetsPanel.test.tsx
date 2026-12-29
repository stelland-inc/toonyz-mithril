// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { resetRc3ConfigForTests } from '@/lib/rc3/useRc3Config';
import type { Rc3StateSheetList } from '@/lib/rc3/rc3World';
import type { Rc3Direction } from '../../services/firestore/types';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { StateSheetsPanel } from './StateSheetsPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const direction = {
  id: 'd1',
  shotStates: { SH1: [{ assetId: 'CHAR:P1', stateKey: 'k1', stateText: 'blind (eyes clouded)', destroyed: false }] },
} as unknown as Rc3Direction;

const LIST: Rc3StateSheetList = {
  costUsd: 0.039,
  states: [
    {
      assetId: 'CHAR:P1', stateKey: 'k1', stateText: 'blind (eyes clouded)', destroyed: false, shots: ['SH1', 'SH2'],
      name: 'P1', kind: 'character', baseImageRef: 'https://cdn/p1.png', sheetId: 's1', sheet: null,
    },
    {
      assetId: 'BG:L1', stateKey: 'k2', stateText: 'burned', destroyed: false, shots: ['SH3'], name: 'Alley',
      kind: 'background', baseImageRef: 'https://cdn/a.png', sheetId: 's2',
      sheet: { status: 'draft', imageRef: 'https://cdn/burned.png', stale: true },
    },
    {
      assetId: 'ITEM:I_SWORD', stateKey: 'k3', stateText: 'destroyed', destroyed: true, shots: ['SH3'], name: 'I_SWORD',
      kind: 'prop', baseImageRef: 'https://cdn/sword.png', sheetId: 's3', sheet: null,
    },
  ],
};

function show(d: Rc3Direction = direction) {
  return render(
    <LanguageProvider>
      <StateSheetsPanel projectId="p1" runId="r1" direction={d} />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
  callRc3World.mockResolvedValue(LIST);
  vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'true');
  vi.stubEnv('NEXT_PUBLIC_RC3_STATE_REFS_ENABLED', 'true');
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe('StateSheetsPanel (W4)', () => {
  it('offers the model switch after a failed draw only (#1200)', async () => {
    resetRc3ConfigForTests();
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ imageModels: { default: 'seedream', seedream: true, frameUsd: {} } })));
    show();
    const draw = await screen.findByTestId('state-sheet-draw-s1');
    expect(screen.queryByTestId('rc3-switch-image-model')).toBeNull();
    callRc3World.mockRejectedValueOnce(new Error('refused'));
    fireEvent.click(draw);
    expect(await screen.findByTestId('rc3-switch-image-model')).toBeTruthy();
    vi.unstubAllGlobals();
    resetRc3ConfigForTests();
  });

  it('lists each needed state with its shots, sheet and the cost of a draw', async () => {
    show();
    const first = await screen.findByTestId('state-sheet-s1');
    expect(callRc3World).toHaveBeenCalledWith('stateSheets', { projectId: 'p1', runId: 'r1', directionId: 'd1', decision: 'list' });
    expect(first.textContent).toContain('blind (eyes clouded)');
    expect(first.textContent).toContain(interpolate(t('rc3_state_sheets_shots'), { shots: 'SH1, SH2' }));
    expect(screen.getByTestId('state-sheet-draw-s1').textContent).toBe(interpolate(t('rc3_state_sheet_draw'), { cost: '0.04' }));
    const second = screen.getByTestId('state-sheet-s2').textContent ?? '';
    expect(second).toContain(t('rc3_state_sheet_draft'));
    expect(second).toContain(t('rc3_state_sheet_stale'));
    expect(screen.getByTestId('state-sheet-image-s2').getAttribute('src')).toBe('https://cdn/burned.png');
    expect(screen.getByTestId('state-sheet-s3').textContent).toContain(t('rc3_state_sheet_destroyed'));
    expect(screen.queryByTestId('state-sheet-draw-s3')).toBeNull();
  });

  it('draws, approves and rejects through the backend, then reloads', async () => {
    show();
    fireEvent.click(await screen.findByTestId('state-sheet-draw-s1'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('stateSheets', {
        projectId: 'p1', runId: 'r1', directionId: 'd1', decision: 'draw', assetId: 'CHAR:P1', stateKey: 'k1',
      })
    );
    await waitFor(() => expect(callRc3World).toHaveBeenCalledTimes(3)); // list, draw, list
    fireEvent.click(screen.getByTestId('state-sheet-approve-s2'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('stateSheets', { projectId: 'p1', decision: 'approve', sheetId: 's2' })
    );
    fireEvent.click(screen.getByTestId('state-sheet-reject-s2'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('stateSheets', { projectId: 'p1', decision: 'reject', sheetId: 's2' })
    );
  });

  it('says when a draw fails', async () => {
    show();
    await screen.findByTestId('state-sheet-draw-s1');
    callRc3World.mockRejectedValueOnce(new Error('quota'));
    fireEvent.click(screen.getByTestId('state-sheet-draw-s1'));
    expect((await screen.findByTestId('state-sheets-error')).textContent).toBe(t('rc3_state_sheet_draw_failed'));
  });

  it('renders nothing without the flags or the shot states', () => {
    show({ ...direction, shotStates: {} } as Rc3Direction);
    expect(screen.queryByTestId('state-sheets')).toBeNull();
    cleanup();
    vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'false');
    show();
    expect(screen.queryByTestId('state-sheets')).toBeNull();
    expect(callRc3World).not.toHaveBeenCalled();
  });
});
