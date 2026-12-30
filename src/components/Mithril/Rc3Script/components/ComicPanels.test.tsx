// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (key: string) => key }) }));
vi.mock('../hooks/useRc3Sheets', () => ({ MAX_REFERENCES: 4 }));

import type { ComicPanelsState } from '../hooks/useComicPanels';
import type { Rc3SheetRow } from '../utils/sheets';
import { ComicPanels } from './ComicPanels';

const panel = (pageId: string, characterIds: string[]) => ({ pageId, pageImageUrl: `${pageId}.png`, box: [0, 0, 500, 500], characterIds, sfx: [] });
const comic: ComicPanelsState = {
  status: 'ready',
  panels: [panel('a', ['R1']), panel('b', ['R1', 'R2'])],
  roster: [{ id: 'R1', name: 'Aron', description: '', referencePageId: 'a', referenceBox: [0, 0, 500, 500] }],
};
const scenes = [{ beats: [{ actor_refs: ['C_A'], source_refs: ['P0001', 'P0002'] }] }] as never;
const row = (extra: Partial<Rc3SheetRow> = {}) =>
  ({ kind: 'character', id: 'C_A', label: 'Aron', docId: 'd', imageRef: null, referenceImageRefs: [], currentDraw: null, ...extra }) as Rc3SheetRow;
const none = { panels: [], panelsNotSent: [], references: [] };
const actions = { saveComicPicks: vi.fn(), saveComicMatch: vi.fn() };
const show = (props: Partial<Parameters<typeof ComicPanels>[0]> = {}) =>
  render(<ComicPanels row={row()} comic={comic} scenes={scenes} next={none} fromRecord={false} disabled={false} actions={actions} {...props} />);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ComicPanels', () => {
  it('shows nothing outside a webtoon', () => {
    expect(show({ comic: { status: 'off' } }).container.innerHTML).toBe('');
  });

  it('asks who an unmatched character is, and keeps the answer', () => {
    show({ row: row({ label: 'Nox' }) });
    expect(screen.getByText('rc3_comic_panels_who')).toBeTruthy();
    expect(screen.getByText('rc3_comic_panels_none')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Aron' }));
    expect(actions.saveComicMatch).toHaveBeenCalledWith(expect.anything(), 'R1');
  });

  it('says when the panels could not be matched', () => {
    show({ comic: { status: 'unmatched' } });
    expect(screen.getByText('rc3_comic_panels_unmatched')).toBeTruthy();
  });

  it('lists candidates, marks other people, and saves the ticks', () => {
    show();
    fireEvent.click(screen.getByRole('button', { name: 'rc3_comic_panels_change' }));
    expect(screen.getAllByText('rc3_comic_panels_others')).toHaveLength(1);
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes).toHaveLength(3); // "show all" and two panels
    fireEvent.click(boxes[2]);
    fireEvent.click(screen.getByRole('button', { name: 'rc3_comic_panels_use' }));
    expect(actions.saveComicPicks.mock.calls[0][1].map((p: { pageId: string }) => p.pageId)).toEqual(['b']);
  });

  it('says when the picture was made from other panels, and when panels beat a look', () => {
    const pick = { pageId: 'a', box: [0, 0, 500, 500], url: 'u' };
    show({ row: row({ imageRef: 'x', comicPanels: [pick] }), next: { panels: [pick], panelsNotSent: [], references: ['u'] }, fromRecord: true });
    expect(screen.getByText('rc3_comic_panels_changed')).toBeTruthy();
    expect(screen.getByText('rc3_comic_panels_over_look')).toBeTruthy();
  });

  it('does not call the picture outdated for a pick that has no room', () => {
    const picks = ['a', 'b'].map((pageId) => ({ pageId, box: [0, 0, 500, 500], url: pageId }));
    const drawn = row({ imageRef: 'x', comicPanels: picks, currentDraw: { panels: ['a'] } as Rc3SheetRow['currentDraw'] });
    show({ row: drawn, next: { panels: picks, panelsNotSent: [picks[1]], references: ['u1', 'u2', 'u3', 'a'] } });
    expect(screen.queryByText('rc3_comic_panels_changed')).toBeNull();
  });

  it('says so too after the match changed, when no picks are saved', () => {
    show({ row: row({ imageRef: 'x', comicRosterId: '', currentDraw: { panels: ['old'] } as Rc3SheetRow['currentDraw'] }) });
    expect(screen.getByText('rc3_comic_panels_changed')).toBeTruthy();
  });
});
