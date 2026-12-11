// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';
import { Step3DirectionMark, Step3StoryboardMark } from './Step3PlanningMarks';

const config: { value: Partial<Rc3ServerConfig> | null } = { value: null };
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => config.value }));

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const names: Record<string, string> = { C_HAYUN: 'Hayun', C_MIRA: 'Mira' };
// As the page does: an ID the story does not name is spelled out, never shown raw.
const nameOf = (id: string) => names[id] ?? 'a person the story has not named';
const REASON = 'The owner checked <b>these</b> looks by hand.\nSecond line.';
const OVERRIDDEN = { status: 'STOP', auto: false, override: { at: {}, reason: REASON, ids: ['C_MIRA', 'C_UNKNOWN'] } };
const CHANGED = { refused: null, directionPackage: { status: 'changed', changed: ['chr_x'], ids: ['C_HAYUN'], reason: null } };

beforeEach(() => {
  config.value = { step3Planning: true };
});
afterEach(cleanup);

const show = (node: React.ReactNode) => render(<LanguageProvider>{node}</LanguageProvider>);

describe('E-04c Step3DirectionMark', () => {
  it('marks a direction started past the check, with the names and the reason as plain text', () => {
    show(<Step3DirectionMark step3Gate={OVERRIDDEN} nameOf={nameOf} />);
    expect(screen.getByText(t('rc3_step3_mark_unapproved_title'))).toBeTruthy();
    expect(screen.getByTestId('step3-direction-mark-names').textContent).toBe(
      interpolate(t('rc3_step3_mark_unapproved_names'), { names: 'Mira, a person the story has not named' })
    );
    const reason = screen.getByTestId('step3-direction-mark-reason');
    expect(reason.textContent).toBe(REASON);
    expect(reason.querySelector('b')).toBeNull();
    expect(screen.getByTestId('step3-direction-mark').textContent).not.toMatch(/C_MIRA|C_UNKNOWN|STOP|override/);
  });

  it('shows nothing while the switch is off or the server cannot say, whatever the direction holds', () => {
    for (const value of [null, {}, { step3Planning: false }]) {
      config.value = value;
      const { container } = show(<Step3DirectionMark step3Gate={OVERRIDDEN} nameOf={nameOf} />);
      expect(container.textContent).toBe('');
      cleanup();
    }
  });

  it('shows nothing for a start that overrode nothing', () => {
    for (const gate of [undefined, { status: 'READY', auto: true, override: null }, { status: 'WARN', override: null }]) {
      const { container } = show(<Step3DirectionMark step3Gate={gate} nameOf={nameOf} />);
      expect(container.textContent).toBe('');
      cleanup();
    }
  });
});

describe('E-04c Step3StoryboardMark', () => {
  it('marks a storyboard whose characters changed since its direction, by name', () => {
    show(<Step3StoryboardMark step3Planning={CHANGED} nameOf={nameOf} />);
    expect(screen.getByText(t('rc3_step3_mark_changed_title'))).toBeTruthy();
    expect(screen.getByText(t('rc3_step3_mark_changed_hint'))).toBeTruthy();
    expect(screen.getByTestId('step3-storyboard-mark-names').textContent).toBe(
      interpolate(t('rc3_step3_mark_changed_names'), { names: 'Hayun' })
    );
    expect(screen.getByTestId('step3-storyboard-mark').textContent).not.toMatch(/chr_x|C_HAYUN|changed/);
  });

  it('says it without names when none are known', () => {
    show(<Step3StoryboardMark step3Planning={{ directionPackage: { status: 'changed', ids: [] } }} nameOf={nameOf} />);
    expect(screen.getByTestId('step3-storyboard-mark')).toBeTruthy();
    expect(screen.queryByTestId('step3-storyboard-mark-names')).toBeNull();
  });

  it('says quietly that the characters could not be checked when the comparison failed', () => {
    for (const reason of ['NOT_BUILT', 'READ_FAILED', 'UNREADABLE', 'MISSING', 'OTHER_PACKAGE']) {
      show(<Step3StoryboardMark step3Planning={{ refused: null, directionPackage: { status: 'unknown', reason } }} nameOf={nameOf} />);
      expect(screen.getByTestId('step3-storyboard-unchecked').textContent).toBe(t('rc3_step3_mark_unchecked'));
      expect(screen.queryByTestId('step3-storyboard-mark')).toBeNull();
      expect(document.body.textContent).not.toContain(reason);
      cleanup();
    }
    show(<Step3StoryboardMark step3Planning={{ refused: 'read_failed', directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } }} nameOf={nameOf} />);
    expect(screen.getByTestId('step3-storyboard-unchecked')).toBeTruthy();
  });

  it('says nothing for a direction planned before the switch, an expected unknown, or a closed gate', () => {
    for (const planning of [
      { directionPackage: { status: 'unknown', reason: 'NOT_PLANNED' } },
      { directionPackage: { status: 'unknown', reason: 'TOO_LARGE' } },
      { directionPackage: { status: 'unknown', reason: 'INPUTS_CHANGED' } },
      { refused: 'OFF', directionPackage: { status: 'unknown', reason: 'NO_PACKAGE' } },
    ]) {
      const { container } = show(<Step3StoryboardMark step3Planning={planning} nameOf={nameOf} />);
      expect(container.textContent).toBe('');
      cleanup();
    }
  });

  it('shows nothing for a current or unknown comparison, or while the switch is off', () => {
    for (const status of ['current', 'unknown']) {
      const { container } = show(<Step3StoryboardMark step3Planning={{ directionPackage: { status, ids: ['C_HAYUN'] } }} nameOf={nameOf} />);
      expect(container.textContent).toBe('');
      cleanup();
    }
    for (const value of [null, {}, { step3Planning: false }]) {
      config.value = value;
      const { container } = show(
        <Step3StoryboardMark step3Planning={{ refused: null, directionPackage: { status: 'unknown', reason: 'READ_FAILED' } }} nameOf={nameOf} />
      );
      expect(container.textContent).toBe('');
      cleanup();
    }
    config.value = { step3Planning: true };
    for (const value of [null, {}, { step3Planning: false }]) {
      config.value = value;
      const { container } = show(<Step3StoryboardMark step3Planning={CHANGED} nameOf={nameOf} />);
      expect(container.textContent).toBe('');
      cleanup();
    }
  });
});
