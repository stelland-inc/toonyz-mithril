// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { etaText, Rc3Progress } from './Rc3Progress';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

describe('Rc3Progress (audit P2.2, PERF-20)', () => {
  it('reads the time left in seconds or minutes, and nothing once past', () => {
    const now = Date.parse('2026-11-15T12:00:00Z');
    expect(etaText('2026-11-15T12:00:40Z', now)).toEqual({ n: 40, unit: 's' });
    expect(etaText('2026-11-15T12:03:00Z', now)).toEqual({ n: 3, unit: 'min' });
    expect(etaText('2026-11-15T11:59:00Z', now)).toBeNull();
    expect(etaText(null, now)).toBeNull();
  });

  it('shows the phase of a busy job, with its ETA when there is one', () => {
    const later = new Date(Date.now() + 3 * 60 * 1000).toISOString();
    render(
      <LanguageProvider>
        <Rc3Progress busy progress={{ phase: 'drawing', phaseStartedAt: '', etaAt: later }} testId="p" />
      </LanguageProvider>
    );
    expect(screen.getByTestId('p').textContent).toBe(
      interpolate(t('rc3_phase_eta_min'), { phase: t('rc3_phase_drawing'), n: 3 })
    );
  });

  it('shows nothing for a job that is not running', () => {
    render(
      <LanguageProvider>
        <Rc3Progress busy={false} progress={{ phase: 'drawing', phaseStartedAt: '', etaAt: null }} testId="p" />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('p')).toBeNull();
  });
});
