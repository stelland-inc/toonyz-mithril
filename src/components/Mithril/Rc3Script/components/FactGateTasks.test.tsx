// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3FactGate } from '../../services/firestore/types';
import { FACT_WORDS, FactGateTasks, textHeldAtStep5 } from './FactGateTasks';
import { shotLabel } from '../utils/shotLabels';

/**
 * Fact authority (Slice 2): the storyboard's fact check task list. Each task says in plain words what is missing, the
 * step that fixes it and the shots waiting for it; the code and the check's own message stay in the technical fold.
 * Invented data.
 */

const t = (key: TranslationKey) => translate(key, 'ko');
const GATE: Rc3FactGate = {
  status: 'hold',
  held: ['S02_SH01', 'S03_SH02'],
  tasks: [
    { step: 'step3', stepName: 'Step 3 (Characters & Places)', code: 'FACT_PLACE_NOT_APPROVED', level: 'hold',
      subject: 'BG:L_HALL', message: 'The place BG:L_HALL has no approved Step 3 record.', shots: ['S02_SH01', 'S03_SH02'] },
    { step: 'step3', stepName: 'Step 3 (Characters & Places)', code: 'FACT_VIEW_MISSING', level: 'hold',
      subject: 'room_hall', name: 'the hallway', message: 'No approved view looking 90 degrees.', shots: ['S03_SH02'] },
    { step: 'step5', stepName: 'Step 5 (Storyboard)', code: 'FACT_OUTFIT_LATER', level: 'note',
      subject: 'C_MINA', message: 'checked later', shots: ['S02_SH01'] },
  ],
};

const show = (gate: Rc3FactGate | null, onOpenShot?: (id: string) => void) =>
  render(<LanguageProvider><FactGateTasks gate={gate} onOpenShot={onOpenShot} /></LanguageProvider>);

afterEach(cleanup);

describe('FactGateTasks', () => {
  it('lists each hold with its plain title, the step that owns it and the shots waiting for it', () => {
    show(GATE);
    const rows = screen.getAllByTestId('fact-gate-task');
    expect(rows.map((r) => r.dataset.level)).toEqual(['hold', 'hold', 'note']);
    expect(within(rows[0]).getByText(t('rc3_fact_place_not_approved'))).toBeTruthy();
    expect(within(rows[0]).getByText(t('rc3_fact_step_characters_places'))).toBeTruthy();
    expect(within(rows[0]).getByText(shotLabel(t, 'S02_SH01'))).toBeTruthy();
    expect(within(rows[0]).getByText(shotLabel(t, 'S03_SH02'))).toBeTruthy();
    expect(within(rows[1]).getByText(t('rc3_fact_view_missing'))).toBeTruthy();
    expect(rows[1].textContent).toContain('the hallway');  // review M6: which place, by its name
    expect(screen.getByText(t('rc3_fact_tasks_hint'))).toBeTruthy();
  });

  it('keeps the codes, subjects and messages out of the surface, inside the technical fold', () => {
    show(GATE);
    for (const row of screen.getAllByTestId('fact-gate-task')) {
      const surface = Array.from(row.childNodes).filter((n) => (n as Element).tagName !== 'DETAILS').map((n) => n.textContent).join(' ');
      for (const raw of ['FACT_', 'BG:L_HALL', 'room_hall', 'C_MINA', 'degrees']) expect(surface).not.toContain(raw);
      expect(row.querySelector('details')?.textContent).toContain('FACT_');
    }
  });

  it('opens a shot when the storyboard can show it, and only lists it otherwise', () => {
    const open = vi.fn();
    show(GATE, open);
    fireEvent.click(within(screen.getAllByTestId('fact-gate-task')[1]).getByText(shotLabel(t, 'S03_SH02')));
    expect(open).toHaveBeenCalledWith('S03_SH02');
    cleanup();
    show(GATE);
    expect(within(screen.getAllByTestId('fact-gate-task')[1]).queryByRole('button')).toBeNull();
  });

  it('says nothing is held when only notes remain, and renders nothing without tasks', () => {
    show({ status: 'pass', tasks: GATE.tasks!.filter((x) => x.level === 'note') });
    expect(screen.getByText(t('rc3_fact_tasks_notes_only'))).toBeTruthy();
    cleanup();
    const { container } = show({ status: 'pass', tasks: [] });
    expect(container.textContent).toBe('');
    cleanup();
    expect(show(null).container.textContent).toBe('');
  });

  it('has a plain title for every code the backend can raise, and a fallback for an unknown one', () => {
    const codes = ['SOURCE_UNAVAILABLE', 'PLACE_NOT_APPROVED', 'PLACE_NO_REFERENCE', 'PLACE_LAYOUT_UNAPPROVED',
      'CAST_NOT_APPROVED', 'CAST_NO_REFERENCE', 'PROP_UNLINKED', 'PROP_NOT_APPROVED', 'PROP_NO_REFERENCE', 'DOOR_CONFLICT',
      'OUTFIT_CONFLICT', 'STALE', 'PICTURE_CHANGED', 'PICTURE_NOT_APPROVED', 'PROP_DRESSING_UNLINKED', 'OUTFIT_LATER',
      'REFERENCE_NOT_APPROVED', 'REFERENCE_UNTRACED', 'SHEET_NOT_STEP3_CARD', 'KEYFRAME_UNCHECKED', 'KEYFRAME_STALE',
      'WORLD_UNPLACED', 'VIEW_MISSING', 'ANCHOR_LEFT_OUT', 'DOOR_UNCONFIRMED',
      // 2026-12-17: these had no words, so a held shot's reason read only "something else"
      'OBJECT_DESIGN_MISSING', 'HEIGHT_UNKNOWN', 'VIEWPOINT_MISSING', 'VIEWPOINT_UNKNOWN', 'VIEWPOINT_CONFLICT', 'FIRST_MOMENT',
      'OBJECT_CONFLICT',
      // G2 (2026-12-19): the picture of another version of the person
      'SHEET_OTHER_VERSION'].map((c) => `FACT_${c}`);
    // Slice 4: the render contract's codes
    codes.push(...['OBJECT_REFERENCE_MISSING', 'OBJECT_REFERENCE_STALE', 'REFERENCE_BUDGET', 'KEYFRAME_UNCOMPILED',
      'KEYFRAME_STALE', 'PROSE_CAMERA', 'PROSE_NOT_IN_VIEW', 'PROSE_ORIENTATION', 'PROSE_FINISH', 'PROSE_LOOK',
      'UNAPPROVED_BLOCK', 'CONTRACT_UNAVAILABLE', 'DESIGN_NOT_SHOWN'].map((c) => `RC_${c}`));
    // Story-world audit (2026-12-17): people in frame with no approved intent
    codes.push('RC_NO_STORY');
    // Slice 5: a clip waits for a keyframe that passed its hard fact checks
    codes.push('VF_KEYFRAME_FAILED', 'VF_KEYFRAME_UNCHECKED');
    // Starting keyframes: a rule about the shot itself (KeyframeStartPanel)
    codes.push('background_binding', 'shot_input_changed', 'staging_stale');
    expect(Object.keys(FACT_WORDS).sort()).toEqual([...codes].sort());
    for (const lang of ['ko', 'en'] as const) for (const key of Object.values(FACT_WORDS)) expect(translate(key, lang)).not.toBe(key);
    show({ status: 'hold', tasks: [{ ...GATE.tasks![0], code: 'FACT_SOMETHING_NEW' }] });
    expect(screen.getByText(t('rc3_fact_other'))).toBeTruthy();
  });
});

describe('textHeldAtStep5 (Slice 4)', () => {
  const task = (step: string, code: string, level: 'hold' | 'note' = 'hold') =>
    ({ step, code, level, subject: 's', message: 'm', shots: ['SH1'] });
  it('is true only for a Step 5 hold of the storyboard text itself', () => {
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step5', 'FACT_FIRST_MOMENT')] } as never)).toBe(true);
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step5', 'FACT_DOOR_CONFLICT')] } as never)).toBe(true);
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step5', 'FACT_OBJECT_CONFLICT')] } as never)).toBe(true);
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step4', 'FACT_FIRST_MOMENT')] } as never)).toBe(false);
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step5', 'FACT_VIEW_MISSING')] } as never)).toBe(false);
    expect(textHeldAtStep5({ status: 'hold', tasks: [task('step5', 'FACT_FIRST_MOMENT', 'note')] } as never)).toBe(false);
    expect(textHeldAtStep5(null)).toBe(false);
  });
});

describe('what one press on a Step 3 card settles', () => {
  it('opens that card from the task', () => {
    const asked = vi.fn();
    window.addEventListener('mithril:fix-request', (e) => asked((e as CustomEvent).detail), { once: true });
    show(GATE);
    const buttons = screen.getAllByRole('button', { name: t('rc3_src_approve') });
    expect(buttons).toHaveLength(1); // only the place that waits for a yes
    fireEvent.click(buttons[0]);
    expect(asked).toHaveBeenCalledWith({ stage: 41, id: 'sheet:L_HALL' });
  });
});
