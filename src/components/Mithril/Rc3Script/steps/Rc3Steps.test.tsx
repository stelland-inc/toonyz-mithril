// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const upstream = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
const enabled = vi.hoisted(() => ({ value: true }));

vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: enabled.value,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage: vi.fn(),
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: vi.fn(),
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => upstream.value }));
vi.mock('../hooks/useRc3Sheets', () => ({
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: [
      { kind: 'character', id: 'C_MINA', label: 'Mina', description: '', docId: 'p1', imageRef: null },
      { kind: 'background', id: 'L_CAFE', label: 'Cafe', description: '', docId: null, imageRef: null },
      { kind: 'item', id: 'I_SWORD', label: 'Moon Sword', description: '', docId: 'p2', imageRef: null, reached: true },
      { kind: 'item', id: 'I_CAKE', label: 'Homemade Cake', description: '', docId: null, imageRef: null, reached: false },
    ],
    loading: false,
    creating: false,
    error: null,
    states: {},
    refresh: vi.fn(),
    createEntries: vi.fn(),
    draw: vi.fn(),
  }),
}));
vi.mock('../components/DirectionSection', () => ({
  DirectionSection: (p: { nested?: boolean }) => <div data-testid="direction" data-nested={String(p.nested)} />,
}));
vi.mock('../components/StoryboardSection', () => ({
  StoryboardSection: (p: { nested?: boolean }) => <div data-testid="storyboard" data-nested={String(p.nested)} />,
}));
vi.mock('../components/VideoSection', () => ({ VideoSection: () => <div data-testid="video" /> }));

import Rc3DirectionStep from './Rc3DirectionStep';
import Rc3SheetsStep from './Rc3SheetsStep';
import Rc3StoryboardStep from './Rc3StoryboardStep';
import Rc3VideoStep from './Rc3VideoStep';

const run = { id: 'run00001' } as Rc3Run;
const direction = { id: 'dir00001' } as Rc3Direction;
const storyboard = { id: 'sb000001' } as Rc3Storyboard;
const empty = { runs: [], run: null, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };

const wrap = (node: React.ReactNode) => render(<LanguageProvider>{node}</LanguageProvider>);

beforeEach(() => {
  enabled.value = true;
  upstream.value = empty;
});
afterEach(cleanup);

describe('RC3 stepper steps', () => {
  it('direction step: nothing approved shows the script prompt, no section', () => {
    wrap(<Rc3DirectionStep />);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    expect(screen.queryByTestId('direction')).toBeNull();
  });

  it('direction step: one approved run hosts the section un-nested', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3DirectionStep />);
    expect(screen.getByTestId('direction').getAttribute('data-nested')).toBe('false');
  });

  it('storyboard step: run but no approved direction asks for a direction', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3StoryboardStep />);
    expect(screen.getByText(t('rc3_step_approve_direction_first'))).toBeTruthy();
    expect(screen.queryByTestId('storyboard')).toBeNull();
  });

  it('storyboard step: approved direction hosts the section un-nested', () => {
    upstream.value = { ...empty, runs: [run], run, directions: [direction], direction };
    wrap(<Rc3StoryboardStep />);
    expect(screen.getByTestId('storyboard').getAttribute('data-nested')).toBe('false');
  });

  it('video step: no approved storyboard asks for one', () => {
    upstream.value = { ...empty, runs: [run], run, directions: [direction], direction };
    wrap(<Rc3VideoStep />);
    expect(screen.getByText(t('rc3_step_approve_storyboard_first'))).toBeTruthy();
    expect(screen.queryByTestId('video')).toBeNull();
  });

  it('video step: approved storyboard shows the video section', () => {
    upstream.value = {
      ...empty,
      runs: [run],
      run,
      directions: [direction],
      direction,
      storyboards: [storyboard],
      storyboard,
    };
    wrap(<Rc3VideoStep />);
    expect(screen.getByTestId('video')).toBeTruthy();
  });

  it('sheets step: nothing approved shows the script prompt only', () => {
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_sheets_create'))).toBeNull();
  });

  it('sheets step: lists rows and the drawn count, and enables Draw only with an entry', () => {
    upstream.value = { ...empty, runs: [run], run };
    wrap(<Rc3SheetsStep />);
    expect(screen.getByText('Mina')).toBeTruthy();
    expect(screen.getByText('Cafe')).toBeTruthy();
    expect(screen.getAllByText(t('rc3_sheets_no_entry'))).toHaveLength(2);
    expect(screen.getByText(interpolate(t('rc3_sheets_drawn_count'), { drawn: 0, total: 4 }))).toBeTruthy();
    const draws = screen.getAllByText(t('rc3_sheets_draw')).map((el) => el.closest('button') as HTMLButtonElement);
    expect(draws.map((b) => b.disabled)).toEqual([false, true, false, true]);
    expect(screen.getByText(t('rc3_sheets_items'))).toBeTruthy();
    expect(screen.getByText('Moon Sword')).toBeTruthy();
    // only the unreached item carries the badge
    expect(screen.getByText('Homemade Cake')).toBeTruthy();
    expect(screen.getAllByText(t('rc3_sheets_item_not_in_script'))).toHaveLength(1);
  });

  it('every step shows the disabled note when the kill-switch is off', () => {
    enabled.value = false;
    for (const Step of [Rc3SheetsStep, Rc3DirectionStep, Rc3StoryboardStep, Rc3VideoStep]) {
      const { unmount } = wrap(<Step />);
      expect(screen.getByText(t('rc3_script_disabled'))).toBeTruthy();
      unmount();
    }
  });
});
