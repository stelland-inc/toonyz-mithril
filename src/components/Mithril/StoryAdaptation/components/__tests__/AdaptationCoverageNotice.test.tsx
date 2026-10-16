// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

// The key plus its placeholders, so `interpolate` output shows which gap label was chosen.
vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => `${key} {percent} {start} {end}` }),
}));

import { AdaptationCoverageNotice, coverageMayBeStale } from '../AdaptationCoverageNotice';
import type { AdaptationCoverage, AdaptedScene } from '../../../services/firestore/types';

afterEach(cleanup);

function coverage(overrides: Partial<AdaptationCoverage> = {}): AdaptationCoverage {
  return {
    status: 'partial',
    coveredRatio: 0.8,
    gaps: [
      { startRatio: 0.8, endRatio: 1, startChar: 800, endChar: 1000, preview: 'Episode 9 begins here' },
    ],
    unlocatedSceneCount: 0,
    locatedSceneCount: 5,
    ...overrides,
  };
}

describe('AdaptationCoverageNotice', () => {
  it('renders nothing for a full report', () => {
    const { container } = render(
      <AdaptationCoverageNotice coverage={coverage({ status: 'full', gaps: [] })} projectType="text-to-video" />
    );
    expect(container.innerHTML).toBe("");
  });

  it.each([undefined, null])('renders nothing when there is no report (%s)', (value) => {
    const { container } = render(<AdaptationCoverageNotice coverage={value} projectType="text-to-video" />);
    expect(container.innerHTML).toBe("");
  });

  it('warns on partial and names the tail gap with its preview', () => {
    render(<AdaptationCoverageNotice coverage={coverage()} projectType="text-to-video" />);

    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('story_adaptation_coverage_partial_title');
    expect(alert.textContent).toContain('story_adaptation_coverage_gap_tail');
    expect(alert.textContent).toContain('20');
    expect(alert.textContent).toContain('Episode 9 begins here');
    expect(alert.textContent).toContain('story_adaptation_coverage_internal_note');
  });

  it('labels a head gap and a middle gap', () => {
    render(
      <AdaptationCoverageNotice
        coverage={coverage({
          gaps: [
            { startRatio: 0, endRatio: 0.3, startChar: 0, endChar: 300, preview: 'a' },
            { startRatio: 0.4, endRatio: 0.6, startChar: 400, endChar: 600, preview: 'b' },
          ],
        })}
        projectType="text-to-video"
      />
    );

    const text = screen.getByRole('alert').textContent ?? '';
    expect(text).toContain('story_adaptation_coverage_gap_head');
    expect(text).toContain('story_adaptation_coverage_gap_middle');
  });

  it('shows unverified as a muted note, never an alert', () => {
    render(
      <AdaptationCoverageNotice coverage={coverage({ status: 'unverified', gaps: [] })} projectType="text-to-video" />
    );

    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('note').textContent).toContain('story_adaptation_coverage_unverified');
  });

  it('shows partial as info with trailer copy in trailer mode', () => {
    render(<AdaptationCoverageNotice coverage={coverage()} projectType="webnovel-trailer" />);

    expect(screen.queryByRole('alert')).toBeNull();
    const note = screen.getByRole('note');
    expect(note.textContent).toContain('story_adaptation_coverage_partial_trailer');
    expect(note.textContent).not.toContain('story_adaptation_coverage_internal_note');
  });

  it('stays hidden for image-to-video sources, where excerpts are prose and cannot be located', () => {
    const { container } = render(
      <AdaptationCoverageNotice coverage={coverage({ status: 'unverified', gaps: [] })} projectType="manga-to-video" />
    );
    expect(container.innerHTML).toBe("");
  });

  it('labels the report as the AI draft once the director has changed the scenes', () => {
    const draft = [scene('ep1'), scene('ep2')];
    render(
      <AdaptationCoverageNotice
        coverage={coverage()}
        projectType="text-to-video"
        originalScenes={draft}
        adaptedScenes={[...draft, scene('ep9 added by the director')]}
      />
    );
    expect(screen.getByRole('alert').textContent).toContain('story_adaptation_coverage_draft_note');
  });

  it('adds no draft label while the scenes still match the draft', () => {
    const draft = [scene('ep1'), scene('ep2')];
    render(
      <AdaptationCoverageNotice
        coverage={coverage()}
        projectType="text-to-video"
        originalScenes={draft}
        adaptedScenes={[...draft].reverse()}
      />
    );
    expect(screen.getByRole('alert').textContent).not.toContain('story_adaptation_coverage_draft_note');
  });
});

function scene(sourceExcerpt: string): AdaptedScene {
  return { sourceExcerpt } as AdaptedScene;
}

describe('coverageMayBeStale', () => {
  const draft = [scene('a'), scene('b')];

  it.each([
    ['unchanged', draft, false],
    ['reordered', [scene('b'), scene('a')], false],
    ['scene added', [...draft, scene('c')], true],
    ['scene deleted', [scene('a')], true],
    ['excerpt changed', [scene('a'), scene('b2')], true],
  ])('%s', (_label, current, expected) => {
    expect(coverageMayBeStale(current as AdaptedScene[], draft)).toBe(expected);
  });

  it('is false without a frozen draft to compare against', () => {
    expect(coverageMayBeStale(draft, undefined)).toBe(false);
  });
});
