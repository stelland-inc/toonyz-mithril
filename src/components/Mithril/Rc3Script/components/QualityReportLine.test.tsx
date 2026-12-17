// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { QualityReportLine } from './QualityReportLine';
import type { Rc3Frame } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

// Invented shots and people only.
const frameWith = (over: Record<string, unknown>): Rc3Frame =>
  ({ shotId: 'S01_SH02', status: 'done', imageKey: 'k2', ...over }) as unknown as Rc3Frame;

const hairFacts = (colour: string) => ({
  status: colour === 'black' ? 'passed' : 'owner_review',
  items: [{ id: 'q1', kind: 'fact_hair_colour', subject: 'C_MINA' }],
  answers: [{ id: 'q1', choice: colour }],
  findings:
    colour === 'black'
      ? []
      : [{ id: 'q1', kind: 'fact_hair_colour', severity: 'hard', question: "What colour is Mina's hair?", seen: `Mina has ${colour} hair` }],
});

const show = (frame: Rc3Frame, scene: { shotId: string; frame: Rc3Frame | undefined }[] = []) =>
  render(
    <LanguageProvider>
      <QualityReportLine frame={frame} scene={scene} nameOf={(id) => (id === 'C_MINA' ? 'Mina' : id)} testId="q" />
    </LanguageProvider>
  );

afterEach(cleanup);

describe('QualityReportLine (story-world audit on the storyboard card)', () => {
  it('shows nothing before a check is stored', () => {
    show(frameWith({}));
    expect(screen.queryByTestId('q')).toBeNull();
  });

  it('says FAIL for wrong hair and for a change from another shot of the scene, apart from the drawing status', () => {
    const before = frameWith({ shotId: 'S01_SH01', imageKey: 'k1', visualFacts: hairFacts('black') });
    show(frameWith({ visualFacts: hairFacts('brown') }), [{ shotId: 'S01_SH01', frame: before }]);
    const box = screen.getByTestId('q');
    expect(box.dataset.overall).toBe('fail');
    expect(box.textContent).toContain(t('rc3_quality_status_fail'));
    expect(box.querySelector('[data-category="character"]')).not.toBeNull();
    expect(box.querySelector('[data-category="continuity"]')).not.toBeNull();
    fireEvent.click(screen.getByTestId('q-toggle'));
    const continuity = box.querySelector('[data-category="continuity"]') as HTMLElement;
    expect(continuity.dataset.status).toBe('fail');
    expect(continuity.textContent).toContain('S01_SH01');
    expect(continuity.textContent).toContain('Mina');
    // Picture quality is never checked by the app: the card says to look.
    const visual = box.querySelector('[data-category="visual"]') as HTMLElement;
    expect(visual.dataset.status).toBe('needs_review');
    expect(visual.textContent).toContain(t('rc3_quality_not_checked'));
  });

  it('passes a picture whose checks all passed', () => {
    show(frameWith({ visualFacts: hairFacts('black') }));
    expect(screen.getByTestId('q').dataset.overall).toBe('pass');
  });
});
