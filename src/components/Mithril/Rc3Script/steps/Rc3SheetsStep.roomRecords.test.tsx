// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { Rc3SheetRow } from '../utils/sheets';
import fixture from '../components/roomRecords/roomPage.fixture.json';

/**
 * S3-302: the sheets step's background row. With the server's `roomRecords` switch off (or the config unread), it shows
 * the three room panels exactly as before and never asks for a room record; with it on, the room page replaces them.
 * The stand-ins are those of the M1-8 page test (`Rc3SheetsStep.names.test.tsx`); the three panels are stubs, the room
 * page is the real one.
 */

const page = vi.hoisted(() => ({
  rows: [] as unknown[],
  config: null as Record<string, unknown> | null,
}));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => page.config, useRc3ProjectConfig: () => page.config };
});
vi.mock('../hooks/useRc3Identity', () => ({
  useRc3Identity: () => ({ list: null, busy: [], error: null, cut: async () => {}, decide: async () => {}, saveRecord: async () => {} }),
}));
vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: true,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-sheets': 41, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage: () => {},
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: () => {},
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({
  useRc3Upstream: () => ({
    runs: [{ id: 'run00001' }], run: { id: 'run00001' }, runTags: {}, directions: [], direction: null, storyboards: [],
    storyboard: null, frames: [],
  }),
}));
vi.mock('../hooks/useRc3Sheets', () => ({
  MAX_REFERENCES: 4,
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: page.rows,
    loading: false,
    creating: false,
    error: null,
    states: {},
    styleText: 'webtoon style',
    refresh: async () => {},
    createEntries: async () => {},
    draw: async () => {},
    defaultPrompt: () => 'default prompt',
    nextDrawing: (row: { referenceImageRefs: string[] }) => ({
      promptText: 'default prompt', edited: false, prompt: 'default prompt', references: row.referenceImageRefs, anchor: null,
      identity: { status: 'none' }, notSent: [],
    }),
    saveDescription: async () => {},
    descriptionUnchanged: () => true,
    savePrompt: async () => {},
    rebuildPrompt: async () => {},
    unsavedPrompt: () => null,
    addReferences: async () => {},
    removeReference: async () => {},
    removeAndDraw: async () => {},
    restore: async () => {},
    restoring: null,
    restoreError: null,
    linkOrphan: async () => {},
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => null }));
vi.mock('../hooks/useRc3Voices', () => ({
  useRc3Voices: () => ({ picks: {}, loaded: true, voiceFor: () => ({ voiceId: 'v1', picked: false }), pick: () => {} }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => ({ assets: null, busy: null, error: null, offerFor: () => null, reuseFor: () => null, referenceFor: () => null, apply: async () => false }),
}));
vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return { ...actual, isRc3VoiceBibleEnabled: () => false };
});
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => [] }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { backgroundId: string }) => <div data-testid={`room-review-${p.backgroundId}`} />,
}));
vi.mock('../components/BackgroundViewsPanel', () => ({
  BackgroundViewsPanel: (p: { backgroundId: string }) => <div data-testid={`background-views-${p.backgroundId}`} />,
}));
vi.mock('../components/PlaceSetPanel', () => ({
  PlaceSetPanel: (p: { backgroundId: string }) => <div data-testid={`place-set-${p.backgroundId}`} />,
}));

import Rc3SheetsStep from './Rc3SheetsStep';

const background: Rc3SheetRow = {
  kind: 'background', id: 'L_ROOM', label: 'Studio room', description: 'A small studio.', glossaryDescription: null,
  prompt: null, promptSourceKo: null, promptBasis: null, referenceImageRefs: [], sheetDrawnAt: 1000, docId: 'bg1',
  imageRef: 'https://cdn.test/p1/room.png', inGlossary: true, currentDraw: null, history: [],
};

const fetchMock = vi.fn();
const roomRequests = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc4-room-records'));

function show(config: Record<string, unknown> | null) {
  page.config = config;
  page.rows = [background];
  return render(
    <LanguageProvider>
      <Rc3SheetsStep />
    </LanguageProvider>
  );
}

beforeEach(() => {
  installFakeIntersectionObserver();
  window.localStorage.clear();
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string) => {
    const body = String(url).startsWith('/api/rc4-room-records/record?')
      ? { ...fixture.imported, available: { approve: false, discard: false } }
      : String(url).startsWith('/api/rc4-room-records?')
        ? fixture.list
        : {};
    return Promise.resolve({ ok: true, status: 200, json: async () => body });
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Rc3SheetsStep: the room page switch (S3-302)', () => {
  it.each([
    ['off', { qualityProfile: 'rc3.v4', placeSets: true, roomRecords: false }],
    ['absent', { qualityProfile: 'rc3.v4', placeSets: true }],
    ['unread (no config)', null],
  ])('with roomRecords %s, shows the old panels and asks for no room record', async (_label, config) => {
    show(config);
    expect(screen.getByTestId('room-review-bg1')).toBeTruthy();
    expect(screen.getByTestId('background-views-bg1')).toBeTruthy();
    if (config) expect(screen.getByTestId('place-set-bg1')).toBeTruthy();
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('room-record-page')).toBeNull();
    expect(roomRequests()).toHaveLength(0);
  });

  it('with roomRecords on, shows the room page in place of the three panels', async () => {
    show({ qualityProfile: 'rc3.v4', placeSets: true, roomRecords: true });
    await waitFor(() => expect(screen.getByTestId('room-record-page')).toBeTruthy());
    expect(screen.queryByTestId('room-review-bg1')).toBeNull();
    expect(screen.queryByTestId('background-views-bg1')).toBeNull();
    expect(screen.queryByTestId('place-set-bg1')).toBeNull();
    expect(roomRequests()[0][0]).toBe('/api/rc4-room-records?project_id=proj1');
  });

  it('with roomRecords on and several backgrounds, shows the one project room page once', async () => {
    page.config = { qualityProfile: 'rc3.v4', roomRecords: true };
    page.rows = [background, { ...background, id: 'L_HALL', label: 'Hall', docId: 'bg2' }];
    render(
      <LanguageProvider>
        <Rc3SheetsStep />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getAllByTestId('room-record-page')).toHaveLength(1));
    expect(roomRequests().filter(([url]) => String(url).startsWith('/api/rc4-room-records?'))).toHaveLength(1);
  });
});
