// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { VisualFactsLine } from './VisualFactsLine';
import type { Rc3VisualFacts } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const show = (facts: Rc3VisualFacts | null, onAccept?: (reason: string) => Promise<string | null>, imageKey = 'k1') =>
  render(
    <LanguageProvider>
      <VisualFactsLine facts={facts} imageKey={imageKey} testId="vf" onAccept={onAccept} />
    </LanguageProvider>
  );

const FAILED: Rc3VisualFacts = {
  status: 'owner_review',
  findings: [
    { id: 'q4', kind: 'fact_hair_colour', severity: 'hard', seen: 'Mina has brown hair', correction: "draw Mina's hair black" },
    { id: 'q7', kind: 'fact_door_hinge', severity: 'hard', question: 'Which side is the hinge on?' },
  ],
};

afterEach(cleanup);

describe('VisualFactsLine (Slice 5 on the storyboard card)', () => {
  it('shows nothing without a fact check, and a quiet line when it passed', () => {
    show(null);
    expect(screen.queryByTestId('vf')).toBeNull();
    cleanup();
    show({ status: 'passed', findings: [] });
    expect(screen.getByTestId('vf').textContent).toBe(t('rc3_facts_check_passed'));
  });

  it('says a failed check holds the video and lists what is seen and the fix', () => {
    show(FAILED);
    const box = screen.getByTestId('vf');
    expect(box.dataset.status).toBe('owner_review');
    expect(box.textContent).toContain(interpolate(t('rc3_facts_check_failed'), { n: '2' }));
    expect(box.textContent).toContain(interpolate(t('rc3_facts_check_seen'), { seen: 'Mina has brown hair' }));
    expect(box.textContent).toContain(interpolate(t('rc3_visual_qa_fix'), { fix: "draw Mina's hair black" }));
    expect(box.textContent).toContain('Which side is the hinge on?'); // no "seen": its question
    expect(screen.queryByTestId('vf-accept')).toBeNull(); // nobody to accept with
  });

  it('a check that could not run says why; a redraw under way offers no acceptance', () => {
    show({ status: 'unchecked', error: 'no key' }, async () => null);
    expect(screen.getByTestId('vf').textContent).toContain(interpolate(t('rc3_facts_check_unchecked'), { error: 'no key' }));
    expect(screen.getByTestId('vf-accept')).toBeTruthy();
    cleanup();
    show({ status: 'redraw', findings: [] }, async () => null);
    expect(screen.getByTestId('vf').textContent).toContain(t('rc3_facts_check_redraw'));
    expect(screen.queryByTestId('vf-accept')).toBeNull();
  });

  it('accepts only with a reason, sends it trimmed and shows the error it gets back', async () => {
    const onAccept = vi.fn(async () => 'This is no longer the shot\'s current picture');
    show(FAILED, onAccept);
    const button = screen.getByTestId('vf-accept') as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('vf-reason'), { target: { value: '  the hair is fine for a wide shot ' } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe("This is no longer the shot's current picture"));
    expect(onAccept).toHaveBeenCalledWith('the hair is fine for a wide shot');
  });

  it('an acceptance of this very picture replaces the warning; one of an older picture does not', () => {
    const accepted = { ...FAILED, ownerAccepted: { imageKey: 'k1', reason: 'fine as it is' } };
    show(accepted, async () => null);
    expect(screen.getByTestId('vf').textContent).toBe(interpolate(t('rc3_facts_accepted'), { reason: 'fine as it is' }));
    cleanup();
    show(accepted, async () => null, 'k2');
    expect(screen.getByTestId('vf').dataset.status).toBe('owner_review');
  });
});
