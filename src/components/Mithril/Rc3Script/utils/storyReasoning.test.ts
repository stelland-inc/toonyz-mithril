/**
 * Production overhaul (12-18): the Story Reasoning review on the Step 4 review rail. A critical issue is a warning,
 * any other a suggestion; none blocks; a review of an older Direction says so; a failed review is one quiet note.
 * Invented data.
 */
import { describe, expect, it } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3Direction } from '../../services/firestore/types';
import { reviewFindings } from '../components/DirectionReviewRail';
import { readStoryReasoning } from './storyReasoning';

const t = (key: TranslationKey) => translate(key, 'en');

const direction = (storyReasoning: unknown, digest = 'dd') =>
  ({
    id: 'd1',
    status: 'ready',
    direction: { shots: [{ shot_id: 'SH1', scene_id: 'SC1' }, { shot_id: 'SH2', scene_id: 'SC1' }] },
    checkErrors: [],
    directionDigest: digest,
    issues: [],
    unused: [],
    unlinked: [],
    missing: { characters: [], locations: [] },
    storyReasoning,
  }) as unknown as Rc3Direction;

const REVIEW = {
  status: 'ok',
  directionDigest: 'dd',
  issues: [
    { code: 'KNOWLEDGE_LEAK', severity: 'critical', refs: ['B2', 'SH1'], introducedAt: 'direction', why: 'She reacts before she hears it.', fix: 'Move her reaction to SH2.', factRefs: [] },
    { code: 'PACING', severity: 'minor', refs: ['SH2'], introducedAt: 'adaptation', why: 'The ending has no time.', fix: 'Give SH2 more time.', factRefs: [] },
    { code: 'STYLE_NOTE', severity: 'critical', refs: ['SH1'], introducedAt: 'direction', why: 'x', fix: 'y' },
  ],
};

const findings = (d: Rc3Direction) =>
  reviewFindings(t, { direction: d, editable: true, scriptCurrent: true, changedSheets: [], beatTexts: { B2: 'Help!' },
    nameOf: (id) => id, onOpenShot: () => {}, onOpenStaging: () => {} }).filter((i) => i.key.startsWith('story-reasoning'));

describe('story reasoning review', () => {
  it('reads only known codes and keeps the order', () => {
    const view = readStoryReasoning(direction(REVIEW));
    expect(view?.issues.map((i) => i.code)).toEqual(['KNOWLEDGE_LEAK', 'PACING']);
    expect(view?.stale).toBe(false);
  });

  it('shows a critical issue as a warning, the rest as suggestions, in plain words', () => {
    const items = findings(direction(REVIEW));
    expect(items.map((i) => i.severity)).toEqual(['warning', 'suggestion']);
    expect(items[0].title).toBe('Story review: Someone learns something too early');
    expect(items[0].shotId).toBe('SH1');
    expect(items[0].why).toBe('She reacts before she hears it.');
    expect(items[0].action).toBe('Move her reaction to SH2.');
    expect(items.every((i) => i.group === 'story')).toBe(true);
  });

  it('a review of an older Direction never warns', () => {
    const items = findings(direction(REVIEW, 'newer'));
    expect(items.map((i) => i.severity)).toEqual(['suggestion', 'suggestion']);
  });

  it('a failed review is one quiet note; none, nothing', () => {
    expect(findings(direction({ status: 'failed', issues: [] })).map((i) => i.title)).toEqual([
      'The story review could not run. The Direction can still be used.',
    ]);
    expect(findings(direction(undefined))).toEqual([]);
  });
});
