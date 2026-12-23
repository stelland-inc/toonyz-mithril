// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3FinishedVideo, Rc3Run } from '../../services/firestore/types';
import { FakeIntersectionObserver, installFakeIntersectionObserver } from './fakeIntersectionObserver';
import FinishedVideoStoryboard from './FinishedVideoStoryboard';

const run = {
  script: {
    scenes: [{ beats: [
      { beat_id: 'B1', text: 'Who is there?', kind: 'dialogue', actor_refs: ['A'] },
      { beat_id: 'B2', text: 'The door opens.', kind: 'action', actor_refs: [] },
    ] }],
  },
} as unknown as Rc3Run;
const shot = (shot_id: string, beat: string) => ({
  shot_id, primary_beat_ids: [beat], camera_movement: `move ${shot_id}`, composition: 'wide', acting: [],
});
const direction = {
  directionDigest: 'd1',
  assetSources: {},
  direction: { shots: [shot('SH2', 'B1'), shot('SH1', 'B2')] },
} as unknown as Rc3Direction;
const video = {
  videoUrl: 'https://cdn/v.mp4', durationSec: 10, cuts: [4], directionDigest: 'd1',
} as Rc3FinishedVideo;

const show = (more: Partial<Rc3FinishedVideo> = {}) => {
  render(
    <LanguageProvider>
      <FinishedVideoStoryboard run={run} direction={direction} video={{ ...video, ...more }} />
    </LanguageProvider>
  );
  act(() => FakeIntersectionObserver.fireAll());
};
const sources = () => [...document.querySelectorAll('video')].map((v) => v.getAttribute('src'));
const notice = translate('rc3_demo_direction_changed', 'ko');

beforeEach(installFakeIntersectionObserver);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('FinishedVideoStoryboard', () => {
  it("shows one row per shot in the direction's order, with dialogue only where there is some", () => {
    show();
    const rows = screen.getAllByRole('listitem');
    expect(rows.map((r) => r.dataset.testid)).toEqual(['demo-row-SH2', 'demo-row-SH1']);
    expect(rows[0].textContent).toContain('Who is there?');
    expect(rows[1].textContent).not.toContain('The door opens.');
    expect(rows[1].textContent).not.toContain(translate('rc3_shot_line', 'ko'));
    expect(screen.queryByText(notice)).toBeNull();
  });

  it('pauses each picture at the middle of its piece, or the chosen position', () => {
    show({ picks: { SH1: 0.1 } });
    expect(sources()).toEqual(['https://cdn/v.mp4#t=2.000', 'https://cdn/v.mp4#t=4.600']);
  });

  it('says so when the direction was edited after the video was added', () => {
    show({ directionDigest: 'older' });
    expect(screen.getByText(notice)).toBeTruthy();
  });
});
