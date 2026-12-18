// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { VisualQaLine } from './VisualQaLine';
import type { Rc3VisualQa } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const show = (check: Rc3VisualQa | null) =>
  render(
    <LanguageProvider>
      <VisualQaLine check={check} testId="qa" />
    </LanguageProvider>
  );

const base: Rc3VisualQa = { media: 'keyframe', model: 'gemini-2.5-flash', level: 'ok', findings: [], asked: 9, passed: 8, unsure: 1 };

afterEach(cleanup);

describe('VisualQaLine (batch 6)', () => {
  it('says how many checks passed when nothing failed', () => {
    show(base);
    expect(screen.getByTestId('qa').textContent).toBe(
      interpolate(t('rc3_visual_qa_ok'), { passed: '8', asked: '9', unsure: '1' })
    );
  });

  it('lists each mismatch with what was expected, what was seen and the fix, hard ones marked', () => {
    show({
      ...base,
      level: 'hard',
      findings: [
        {
          id: 'q1', kind: 'crowd', severity: 'hard', question: 'Are there exactly 1 person?', expected: 'yes',
          seen: 'two people', correction: 'redraw the keyframe with nobody else in the frame',
        },
        {
          id: 'q4', kind: 'outfit', severity: 'soft', question: 'Is Mira wearing a grey hoodie?', expected: 'yes',
          seen: 'a cardigan', correction: 'redraw with Mira in a grey hoodie',
        },
      ],
    });
    const box = screen.getByTestId('qa');
    expect(box.getAttribute('data-level')).toBe('hard');
    const items = box.querySelectorAll('li');
    expect(items[0].getAttribute('data-severity')).toBe('hard');
    expect(items[0].textContent).toBe(
      `Are there exactly 1 person? ${interpolate(t('rc3_visual_qa_expected_seen'), { expected: 'yes', seen: 'two people' })} ` +
        interpolate(t('rc3_visual_qa_fix'), { fix: 'redraw the keyframe with nobody else in the frame' })
    );
    expect(items[1].getAttribute('data-severity')).toBe('soft');
  });

  it('says the check could not run, and renders nothing without a check', () => {
    show({ ...base, level: null, error: 'quota' });
    expect(screen.getByTestId('qa').textContent).toBe(interpolate(t('rc3_visual_qa_not_run'), { error: t('error_provider_quota') }));
    cleanup();
    const { container } = show(null);
    expect(container.textContent).toBe('');
  });
});
