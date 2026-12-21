// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3DurationPlan } from '../../services/firestore/types';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import VideoTimelineEditor from '../../VideoTimeline/VideoTimelineEditor';
import { DurationPlanPanel } from './DurationPlanPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

const OVER: Rc3DurationPlan = {
  targetSec: 60,
  toleranceSec: 6,
  solver: 'dp-v1',
  speech: { measuredLines: 0, estimatedLines: 8, totalSec: 65.5 },
  shots: [
    { shotId: 'SH1', kind: 'dialogue', lines: ['B1'], speechSec: 8.2, speechSource: 'estimate', needSec: 10, desiredSec: 8, renderSec: 10, onScreenSec: 10, truncation: false },
  ],
  plannedTotalSec: 84,
  verdict: 'over_infeasible',
  lineTooLong: [],
  remedies: [
    { kind: 'drop_shot', shots: ['SH9'], savesSec: 4 },
    { kind: 'raise_target', toSec: 78, savesSec: 18 },
  ],
};

function renderPanel(duration: Rc3DurationPlan | null) {
  return render(
    <LanguageProvider>
      <DurationPlanPanel duration={duration} />
    </LanguageProvider>
  );
}

describe('DurationPlanPanel (audit P1.5)', () => {
  it('reports an over-target plan with its ranked remedies', () => {
    renderPanel(OVER);
    expect(screen.getByTestId('duration-verdict').textContent).toBe(
      interpolate(t('rc3_duration_over'), { total: 84, target: 60, tol: 6 })
    );
    const items = screen.getByTestId('duration-remedies').querySelectorAll('li');
    expect([...items].map((li) => li.textContent)).toEqual([
      interpolate(t('rc3_duration_remedy_drop'), { shots: 'SH9', sec: 4 }),
      interpolate(t('rc3_duration_remedy_raise'), { sec: 78 }),
    ]);
  });

  it('says a fitting plan fits, and shows nothing without a plan', () => {
    renderPanel({ ...OVER, verdict: 'fits', plannedTotalSec: 58, remedies: [] });
    expect(screen.getByTestId('duration-verdict').textContent).toBe(
      interpolate(t('rc3_duration_fits'), { total: 58, target: 60, tol: 6 })
    );
    expect(screen.queryByTestId('duration-remedies')).toBeNull();
    cleanup();
    renderPanel(null);
    expect(screen.queryByTestId('duration-plan')).toBeNull();
  });
});

describe('the speed lock (audit P1.5, DUR-05)', () => {
  const clips: TimelineClip[] = [
    { id: 'c1', s3ClipUrl: '', label: 'SH1', accentColor: '#888888', sourceDuration: 5, trimIn: 0, trimOut: 5 },
  ];

  it('hides the playback speed control when locked', () => {
    render(
      <LanguageProvider>
        <VideoTimelineEditor initialClips={clips} speedLocked />
      </LanguageProvider>
    );
    expect(screen.queryByTitle(t('video_timeline_speed'))).toBeNull();
    cleanup();
    render(
      <LanguageProvider>
        <VideoTimelineEditor initialClips={clips} />
      </LanguageProvider>
    );
    expect(screen.getByTitle(t('video_timeline_speed'))).toBeTruthy();
  });
});
