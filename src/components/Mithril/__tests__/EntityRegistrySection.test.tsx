// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3EntityReport } from '@/lib/rc3/rc3World';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import EntityRegistrySection from '../EntityRegistrySection';
import { Rc3WorldError } from '@/lib/rc3/rc3World';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

// Names are romanized here; the real report carries the glossary's Korean names.
const REPORT: Rc3EntityReport = {
  seriesId: 's1',
  projectId: 'p2',
  projects: ['p1', 'p2'],
  summary: { entities: 6, recurring: 2, episodeOnly: 3, projects: 2 },
  issues: [
    { code: 'MAYBE_SAME', kind: 'C', names: ['Suwan', 'Lee Suwan'], entityKeys: ['C:Suwan', 'C:LeeSuwan'] },
    { code: 'SAME_NAME_ITEM', kind: 'I', name: 'Necklace', key: 'Necklace', projects: ['p1', 'p2'] },
    { code: 'ID_DRIFT', entityKey: 'C:Yura', name: 'Yura', ids: { p1: ['C_YOORA_PRESENT'], p2: ['C_YURA_PRESENT'] } },
    { code: 'ID_COLLISION', id: 'C_MOM', entityKeys: ['C:Mom#p1', 'C:Mom#p2'], names: ['Mom', 'Mom'] },
  ],
  entities: [
    {
      entityKey: 'C:Yura', kind: 'C', key: 'Yura', name: 'Yura', names: ['Yura', 'Yu Ra'], scope: 'series', reason: 'series',
      projects: { p1: ['C_YOORA_PRESENT'], p2: ['C_YURA_PRESENT'] }, projectNames: { p1: 'Yura', p2: 'Yu Ra' },
    },
    {
      entityKey: 'I:Ring', kind: 'I', key: 'Ring', name: 'Ring', names: ['Ring'], scope: 'series', reason: 'series',
      projects: { p1: ['I_RING'], p2: ['I_RING'] }, projectNames: { p1: 'Ring', p2: 'Ring' },
    },
    {
      entityKey: 'C:Mom#p1', kind: 'C', key: 'Mom', name: 'Mom', names: ['Mom'], scope: 'episode', reason: 'generic',
      projects: { p1: ['C_MOM'] }, projectNames: { p1: 'Mom' },
    },
  ],
  aliases: { C: { LeeSuwan2: 'Suwan' }, L: {}, I: {} },
  splits: { C: [], L: ['Office'], I: [] },
};

function show() {
  return render(
    <LanguageProvider>
      <EntityRegistrySection projectId="p2" />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
});
afterEach(cleanup);

describe('EntityRegistrySection (W2)', () => {
  it('shows the summary, the issues and the recurring entities', async () => {
    callRc3World.mockResolvedValue(REPORT);
    show();
    expect((await screen.findByTestId('entity-registry-summary')).textContent).toBe(
      interpolate(t('entity_registry_summary'), { recurring: 2, episodeOnly: 3, projects: 2 })
    );
    expect(callRc3World).toHaveBeenCalledWith('entities', { projectId: 'p2' });
    expect(screen.getByTestId('entity-issue-ID_DRIFT').textContent).toContain('C_YOORA_PRESENT · C_YURA_PRESENT');
    expect(screen.getByTestId('entity-issue-ID_COLLISION').textContent).toContain('C_MOM');
    expect(screen.getByTestId('entity-row-C:Yura').textContent).toContain('Yura / Yu Ra');
    expect(screen.queryByTestId('entity-row-C:Mom#p1')).toBeNull(); // one episode only: not listed as recurring
    expect(screen.getByTestId('entity-alias-LeeSuwan2').textContent).toContain('LeeSuwan2 → Suwan');
    expect(screen.getByTestId('entity-splitted-Office')).toBeTruthy();
  });

  it('sends each decision with names, never keys, and shows the new report', async () => {
    callRc3World.mockResolvedValue(REPORT);
    show();
    await screen.findByTestId('entity-link-Lee Suwan');
    fireEvent.click(screen.getByTestId('entity-link-Lee Suwan'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('entityDecision', {
        projectId: 'p2', decision: 'link', kind: 'C', name: 'Lee Suwan', canonical: 'Suwan',
      })
    );
    fireEvent.click(screen.getByTestId('entity-confirm-Necklace'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('entityDecision', {
        projectId: 'p2', decision: 'confirm_item', kind: 'I', name: 'Necklace', canonical: undefined,
      })
    );
    // a split uses the name this episode's glossary used
    fireEvent.click(screen.getByTestId('entity-split-C:Yura'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('entityDecision', {
        projectId: 'p2', decision: 'split', kind: 'C', name: 'Yu Ra', canonical: undefined,
      })
    );
    fireEvent.click(screen.getByTestId('entity-unconfirm-I:Ring'));
    await waitFor(() => expect(callRc3World.mock.lastCall?.[1].decision).toBe('unconfirm_item'));
  });

  it('says when the project is not in a series, and when a decision fails', async () => {
    callRc3World.mockRejectedValueOnce(new Rc3WorldError('not in a series', 'no_series'));
    show();
    expect((await screen.findByTestId('entity-registry-error')).textContent).toBe(t('entity_registry_no_series'));
    cleanup();
    callRc3World.mockResolvedValueOnce(REPORT).mockRejectedValueOnce(new Error('down'));
    show();
    fireEvent.click(await screen.findByTestId('entity-confirm-Necklace'));
    expect((await screen.findByTestId('entity-registry-error')).textContent).toBe(t('entity_registry_save_failed'));
  });
});
