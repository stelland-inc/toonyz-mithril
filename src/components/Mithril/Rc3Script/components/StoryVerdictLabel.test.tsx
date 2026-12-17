// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { VisualQaLine } from './VisualQaLine';
import { VisualFactsLine } from './VisualFactsLine';
import type { Rc3VisualFacts, Rc3VisualQa } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

const qa = (over: Partial<Rc3VisualQa>): Rc3VisualQa => ({
  media: 'keyframe', model: 'm', level: 'hard', asked: 6, passed: 5, unsure: 0, ...over,
});

const door = {
  id: 'q2', kind: 'side', severity: 'hard' as const, question: 'Is Mira in the hall, not in the flat?',
  expected: 'yes' as const, seen: 'Mira stands in the flat', correction: 'redraw with Mira in the hall',
};

describe('story verdict (12-18)', () => {
  it('shows "Story: critical" apart from the picture notes, with each finding\'s weight and likely cause', () => {
    render(
      <LanguageProvider>
        <VisualQaLine
          testId="qa"
          check={qa({
            findings: [{ ...door, impact: 'critical', dimension: 'story', likelySource: 'direction' }],
            storySeverity: 'critical', storyReview: true, storyUnverified: [],
            pictureNotes: [{ id: 'q6', kind: 'text', impact: 'major' }],
          })}
        />
      </LanguageProvider>
    );
    expect(screen.getByTestId('qa-verdict-story').textContent).toBe(t('rc3_story_label_critical'));
    expect(screen.getByTestId('qa-verdict-story').getAttribute('title')).toBe(t('rc3_story_label_hint_review'));
    expect(screen.getByTestId('qa-verdict-picture').textContent).toBe(interpolate(t('rc3_picture_notes'), { n: '1' }));
    const item = screen.getByTestId('qa').querySelector('li') as HTMLElement;
    expect(item.textContent).toContain(t('rc3_story_impact_critical'));
    expect(item.textContent).toContain(interpolate(t('rc3_story_cause'), { source: t('rc3_story_source_direction') }));
  });

  it('a clean check shows "Story: OK" beside the usual pass line; an old check shows no label', () => {
    render(
      <LanguageProvider>
        <VisualQaLine testId="ok" check={qa({ level: 'ok', findings: [], storySeverity: 'acceptable', pictureNotes: [] })} />
        <VisualQaLine testId="old" check={qa({ level: 'ok', findings: [] })} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('ok-verdict-story').textContent).toBe(t('rc3_story_label_acceptable'));
    expect(screen.queryByTestId('ok-verdict-picture')).toBeNull();
    expect(screen.queryByTestId('old-verdict')).toBeNull();
  });

  it('the fact check shows "Story: not confirmed" for a critical question left open', () => {
    const facts: Rc3VisualFacts = {
      status: 'owner_review', findings: [], storySeverity: 'unverified', storyReview: true, storyUnverified: ['q2'],
      pictureNotes: [],
    };
    render(
      <LanguageProvider>
        <VisualFactsLine facts={facts} imageKey="img" testId="facts" />
      </LanguageProvider>
    );
    expect(screen.getByTestId('facts-verdict').getAttribute('data-story')).toBe('unverified');
    expect(screen.getByTestId('facts-verdict-story').textContent).toBe(t('rc3_story_label_unverified'));
  });
});

describe('a check that could not run (review 10)', () => {
  it('reads "Story: not checked", never OK', () => {
    const facts: Rc3VisualFacts = {
      status: 'unchecked', error: 'no Gemini API key configured', findings: [], storySeverity: 'unchecked',
      storyReview: true, storyUnverified: [], pictureNotes: [],
    };
    render(
      <LanguageProvider>
        <VisualFactsLine facts={facts} imageKey="img" testId="facts" />
      </LanguageProvider>
    );
    expect(screen.getByTestId('facts-verdict-story').textContent).toBe(t('rc3_story_label_unchecked'));
    expect(screen.getByTestId('facts').textContent).not.toContain(t('rc3_story_label_acceptable'));
  });
});
