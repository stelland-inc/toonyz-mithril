// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => `${key} {from} {to} {part} {percent} {count}` }),
}));

import { PartSeamSummary } from '../PartSeamSummary';
import type { SeamPart } from '../../utils/partSeams';

afterEach(cleanup);

const gap = (startRatio: number, endRatio: number) => ({ startRatio, endRatio, startChar: 0, endChar: 0, preview: '' });
const part = (gaps: ReturnType<typeof gap>[] = [], quotes: number[] = []): SeamPart => ({
  coverage: { status: gaps.length ? 'partial' : 'full', coveredRatio: 1, gaps, unlocatedSceneCount: 0, locatedSceneCount: 5 },
  orderLint: { scenes: quotes.map((partIndex) => ({ sourceStartRatio: null, outOfPart: { partIndex, sourceStartRatio: 0.5 } })) } as SeamPart['orderLint'],
});

describe('PartSeamSummary', () => {
  it('renders nothing for a clean seam', () => {
    const { container } = render(<PartSeamSummary parts={{ 0: part(), 1: part() }} partIndex={0} />);
    expect(container.innerHTML).toBe('');
  });

  it('reports a tail gap on the seam it belongs to, 1-based', () => {
    render(<PartSeamSummary parts={{ 0: part([gap(0.8, 1)]), 1: part() }} partIndex={0} />);
    const row = screen.getByRole('alert').querySelector('li')!;
    expect(row.textContent).toContain('story_adaptation_seam_label 1 2');
    expect(row.textContent).toContain('story_adaptation_seam_tail');
    expect(row.textContent).toContain('20'); // percent of the ending left out
  });

  it('reports a head gap of the next part', () => {
    render(<PartSeamSummary parts={{ 0: part(), 1: part([gap(0, 0.3)]) }} partIndex={0} />);
    const row = screen.getByRole('alert').querySelector('li')!;
    expect(row.textContent).toContain('story_adaptation_seam_head');
    expect(row.textContent).toContain('2 30');
  });

  it('reports an overlap', () => {
    render(<PartSeamSummary parts={{ 0: part(), 1: part([], [0]) }} partIndex={0} />);
    expect(screen.getByRole('alert').textContent).toContain('story_adaptation_seam_overlap');
  });

  it('shows a seam on both parts it joins', () => {
    const parts = { 0: part([gap(0.8, 1)]), 1: part(), 2: part() };
    render(<PartSeamSummary parts={parts} partIndex={1} />);
    expect(screen.getByRole('alert').textContent).toContain('story_adaptation_seam_label 1 2');
  });

  it('hides a seam that does not touch the part on screen', () => {
    const parts = { 0: part([gap(0.8, 1)]), 1: part(), 2: part(), 3: part() };
    const { container } = render(<PartSeamSummary parts={parts} partIndex={2} />);
    expect(container.innerHTML).toBe('');
  });

  it('lists only the current part seams when several have problems', () => {
    const parts = { 0: part([gap(0.8, 1)]), 1: part(), 2: part([gap(0.9, 1)]), 3: part() };
    render(<PartSeamSummary parts={parts} partIndex={3} />);
    const rows = screen.getByRole('alert').querySelectorAll('li');
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain('story_adaptation_seam_label 3 4');
  });
});
