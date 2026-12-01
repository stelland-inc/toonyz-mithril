// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { toRc3Run } from '../../services/firestore/rc3Runs';
import type { IdConverterEntity, Rc3Run } from '../../services/firestore/types';

const save = vi.fn();
const reset = vi.fn();
const clearError = vi.fn();
let hookState = {
  pending: false,
  errorCodes: [] as string[],
  errorBeatId: null as string | null,
  conflict: false,
};
const hookArgs = vi.fn();

vi.mock('../hooks/useRc3ScriptEdit', () => ({
  useRc3ScriptEdit: (args: unknown) => {
    hookArgs(args);
    return { save, reset, clearError, ...hookState };
  },
}));

import { ScriptBeatEditor } from './ScriptBeatEditor';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const script = (text: string, speaker = 'P1') => ({
  scenes: [
    {
      scene_id: 'SC1',
      beats: [
        { beat_id: 'B1', kind: 'action', text: 'walks in', actor_refs: ['P1'] },
        { beat_id: 'B2', kind: 'dialogue', text, actor_refs: [speaker] },
      ],
    },
  ],
});

const storyPack = {
  entities: [
    { entity_id: 'P1', display_name: 'Narin' },
    { entity_id: 'P2', display_name: 'Joon' },
  ],
};

const run = (extra: Partial<Rc3Run> = {}) =>
  toRc3Run('run-1', {
    status: 'ready',
    views: { story: 's', screenplay: 'p', scriptDigest: 'd1' },
    script: script('hello'),
    storyPack,
    ...extra,
  });

const renderEditor = (r: Rc3Run) =>
  render(
    <LanguageProvider>
      <ScriptBeatEditor run={r} projectId="p1" />
    </LanguageProvider>
  );

const editButtons = () => screen.getAllByText(t('rc3_script_edit_button'));

beforeEach(() => {
  save.mockReset().mockResolvedValue({ success: true, scriptDigest: 'd2' });
  reset.mockReset().mockResolvedValue({ success: true, scriptDigest: 'd3' });
  clearError.mockReset();
  hookArgs.mockReset();
  hookState = { pending: false, errorCodes: [], errorBeatId: null, conflict: false };
});
afterEach(cleanup);

describe('ScriptBeatEditor', () => {
  it('locks the hook to the digest the PD is looking at', () => {
    renderEditor(run());
    expect(hookArgs).toHaveBeenCalledWith({ projectId: 'p1', runId: 'run-1', baseDigest: 'd1' });
  });

  it('save sends only the changed text, with the reason', async () => {
    renderEditor(run());
    fireEvent.click(editButtons()[1]);
    fireEvent.change(screen.getByLabelText(t('rc3_script_edit_text')), { target: { value: 'hello there' } });
    fireEvent.change(screen.getByLabelText(t('rc3_script_edit_reason')), { target: { value: 'typo' } });
    fireEvent.click(screen.getByText(t('rc3_script_edit_save')));

    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save).toHaveBeenCalledWith('B2', { text: 'hello there', reason: 'typo' });
    await waitFor(() => expect(screen.queryByLabelText(t('rc3_script_edit_text'))).toBeNull());
  });

  it('save sends the speaker when it changed', async () => {
    renderEditor(run());
    fireEvent.click(editButtons()[1]);
    fireEvent.change(screen.getByLabelText(t('rc3_script_edit_speaker')), { target: { value: 'P2' } });
    fireEvent.click(screen.getByText(t('rc3_script_edit_save')));

    await waitFor(() => expect(save).toHaveBeenCalledWith('B2', { speaker: 'P2' }));
  });

  it('shows a placeholder, not the first entity, for a dialogue beat with no speaker', async () => {
    renderEditor(run({ script: { scenes: [{ scene_id: 'SC1', beats: [{ beat_id: 'B1', kind: 'dialogue', text: 'hi', actor_refs: [] }] }] } }));
    fireEvent.click(editButtons()[0]);
    const select = screen.getByLabelText(t('rc3_script_edit_speaker')) as HTMLSelectElement;
    expect(select.value).toBe('');
    expect(select.selectedOptions[0].textContent).toBe(t('rc3_script_edit_speaker_placeholder'));

    fireEvent.change(select, { target: { value: 'P1' } });
    fireEvent.click(screen.getByText(t('rc3_script_edit_save')));
    await waitFor(() => expect(save).toHaveBeenCalledWith('B1', { speaker: 'P1' }));
  });

  it('saving with nothing changed closes the form without a call', () => {
    renderEditor(run());
    fireEvent.click(editButtons()[1]);
    fireEvent.click(screen.getByText(t('rc3_script_edit_save')));
    expect(save).not.toHaveBeenCalled();
    expect(screen.queryByLabelText(t('rc3_script_edit_text'))).toBeNull();
  });

  it('keeps the form open when the save fails', async () => {
    save.mockResolvedValue({ success: false, code: 'check_failed', errors: ['X'] });
    renderEditor(run());
    fireEvent.click(editButtons()[1]);
    fireEvent.change(screen.getByLabelText(t('rc3_script_edit_text')), { target: { value: 'x' } });
    fireEvent.click(screen.getByText(t('rc3_script_edit_save')));

    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(screen.getByLabelText(t('rc3_script_edit_text'))).toBeTruthy();
  });

  it('shows the speaker select on dialogue only', () => {
    renderEditor(run());
    fireEvent.click(editButtons()[0]);
    expect(screen.getByLabelText(t('rc3_script_edit_text'))).toBeTruthy();
    expect(screen.queryByLabelText(t('rc3_script_edit_speaker'))).toBeNull();
    fireEvent.click(screen.getByText(t('rc3_script_edit_cancel')));

    fireEvent.click(editButtons()[1]);
    expect(screen.getByLabelText(t('rc3_script_edit_speaker'))).toBeTruthy();
  });

  it('shows the codes under the beat they belong to', () => {
    hookState = { ...hookState, errorCodes: ['DIALOGUE_SPEAKER_COUNT', 'empty_text'], errorBeatId: 'B2' };
    renderEditor(run());
    expect(screen.getByText('DIALOGUE_SPEAKER_COUNT')).toBeTruthy();
    expect(screen.getByText(t('rc3_script_edit_error_empty_text'))).toBeTruthy();
    // Under B2 only, not B1.
    const items = screen.getAllByRole('listitem').filter((li) => li.textContent?.includes('B1'));
    expect(items[0].textContent).not.toContain('DIALOGUE_SPEAKER_COUNT');
  });

  it('shows the conflict notice', () => {
    hookState = { ...hookState, conflict: true };
    renderEditor(run());
    expect(screen.getByText(t('rc3_script_edit_conflict'))).toBeTruthy();
  });

  it('shows the badge, original and beat reset only where the value differs from the model script', () => {
    const modelScript = script('hello', 'P1');
    renderEditor(run({ edited: true, modelScript, script: script('hello fixed') }));

    expect(screen.getAllByText(t('rc3_script_edit_badge'))).toHaveLength(1);
    expect(screen.getAllByText(t('rc3_script_edit_reset_beat'))).toHaveLength(1);
    expect(screen.getByText(t('rc3_script_edit_original'))).toBeTruthy();
    expect(screen.getByText(/hello$/)).toBeTruthy();
  });

  it('flags a changed speaker as edited too', () => {
    renderEditor(run({ edited: true, modelScript: script('hello', 'P1'), script: script('hello', 'P2') }));
    expect(screen.getAllByText(t('rc3_script_edit_badge'))).toHaveLength(1);
  });

  it('shows no badge on an unedited run', () => {
    renderEditor(run());
    expect(screen.queryByText(t('rc3_script_edit_badge'))).toBeNull();
    expect(screen.queryByText(t('rc3_script_edit_reset_all'))).toBeNull();
  });

  it('reset beat calls reset with the beat id', async () => {
    renderEditor(run({ edited: true, modelScript: script('hello'), script: script('changed') }));
    fireEvent.click(screen.getByText(t('rc3_script_edit_reset_beat')));
    await waitFor(() => expect(reset).toHaveBeenCalledWith('B2'));
  });

  it('reset all needs a confirmation', async () => {
    renderEditor(run({ edited: true, modelScript: script('hello'), script: script('changed') }));
    fireEvent.click(screen.getByText(t('rc3_script_edit_reset_all')));
    expect(reset).not.toHaveBeenCalled();
    expect(screen.getByText(t('rc3_script_edit_reset_all_confirm'))).toBeTruthy();

    fireEvent.click(screen.getByText(t('rc3_script_edit_reset_all_yes')));
    await waitFor(() => expect(reset).toHaveBeenCalledWith());
  });

  it('cancelling the confirmation does not reset', () => {
    renderEditor(run({ edited: true, modelScript: script('hello'), script: script('changed') }));
    fireEvent.click(screen.getByText(t('rc3_script_edit_reset_all')));
    fireEvent.click(screen.getByText(t('rc3_script_edit_cancel')));
    expect(reset).not.toHaveBeenCalled();
    expect(screen.queryByText(t('rc3_script_edit_reset_all_confirm'))).toBeNull();
  });

  it('lists the edit log with who and why', () => {
    renderEditor(
      run({
        edited: true,
        modelScript: script('hello'),
        script: script('changed'),
        edits: [
          {
            kind: 'edit',
            beatId: 'B2',
            field: 'text',
            before: 'hello',
            after: 'changed',
            reason: 'typo',
            baseDigest: 'd0',
            newDigest: 'd1',
            by: { id: 'u1', name: 'PD Kim' },
            at: null,
          },
        ],
      })
    );
    expect(screen.getByText(/PD Kim/)).toBeTruthy();
    expect(screen.getByText(/typo/)).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_edit_log_empty'))).toBeNull();
  });

  it('says so when there are no edits', () => {
    renderEditor(run());
    expect(screen.getByText(t('rc3_script_edit_log_empty'))).toBeTruthy();
  });
});

// --- Step 2 UX: a line asked for by the Review panel, and the Save row kept in view -------------------------------------
describe('ScriptBeatEditor: going to a line (Step 2 UX)', () => {
  const renderAt = (r: Rc3Run, props: { focusBeatId?: string | null; focusNonce?: number; stickyActions?: boolean }) =>
    render(
      <LanguageProvider>
        <ScriptBeatEditor run={r} projectId="p1" {...props} />
      </LanguageProvider>
    );

  it('scrolls to the asked-for line, focuses and marks it, and unmarks it a moment later', async () => {
    vi.useFakeTimers();
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    try {
      const view = renderAt(run(), { focusBeatId: 'B2', focusNonce: 1 });
      await act(async () => {
        vi.advanceTimersByTime(20); // the next frame
      });
      const line = document.querySelector('[data-beat-id="B2"]') as HTMLElement;
      expect(scroll).toHaveBeenCalledWith({ block: 'center' });
      expect(document.activeElement).toBe(line);
      expect(line.dataset.marked).toBe('true');
      await act(async () => {
        vi.advanceTimersByTime(2500);
      });
      expect(line.dataset.marked).toBeUndefined();
      // Asking again (a new nonce) marks it again.
      view.rerender(
        <LanguageProvider>
          <ScriptBeatEditor run={run()} projectId="p1" focusBeatId="B2" focusNonce={2} />
        </LanguageProvider>
      );
      expect((document.querySelector('[data-beat-id="B2"]') as HTMLElement).dataset.marked).toBe('true');
    } finally {
      vi.useRealTimers();
    }
  });

  it('does nothing without a request, or for a line the script does not have', () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    renderAt(run(), {});
    renderAt(run(), { focusBeatId: 'B9', focusNonce: 1 });
    expect(scroll).not.toHaveBeenCalled();
    expect(document.querySelector('[data-marked]')).toBeNull();
  });

  it('keeps the Save row of the line being edited in view only when asked (the Script step)', () => {
    renderAt(run(), { stickyActions: true });
    fireEvent.click(screen.getAllByText(t('rc3_script_edit_button'))[1]);
    const row = screen.getByTestId('beat-edit-actions');
    expect(row.className).toContain('sticky');
    expect(within(row).getByText(t('rc3_script_edit_save'))).toBeTruthy();
    cleanup();

    renderAt(run(), {});
    fireEvent.click(screen.getAllByText(t('rc3_script_edit_button'))[1]);
    expect(screen.queryByTestId('beat-edit-actions')).toBeNull();
    expect(screen.getByText(t('rc3_script_edit_save'))).toBeTruthy();
  });
});


describe('ScriptBeatEditor focus (#1030 R8)', () => {
  it('opens the focused beat in edit mode and clears the focus once', () => {
    const done = vi.fn();
    render(
      <LanguageProvider>
        <ScriptBeatEditor run={run({ script: script('a very long line') })} projectId="p1" openBeatId="B2" onOpenDone={done} />
      </LanguageProvider>
    );
    expect(screen.getByDisplayValue('a very long line')).toBeTruthy();
    expect(screen.getByText(t('rc3_script_edit_save'))).toBeTruthy();
    expect(done).toHaveBeenCalledTimes(1);
  });

  it('a beat the script no longer has only clears the focus', () => {
    const done = vi.fn();
    render(
      <LanguageProvider>
        <ScriptBeatEditor run={run()} projectId="p1" openBeatId="B404" onOpenDone={done} />
      </LanguageProvider>
    );
    expect(screen.queryByText(t('rc3_script_edit_save'))).toBeNull();
    expect(done).toHaveBeenCalledTimes(1);
  });
});

describe('ScriptBeatEditor rows (#1070)', () => {
  const glossary = [{ name: 'Station', type: 'LOCATION', variants: [{ id: 'L_ST' }] }] as unknown as IdConverterEntity[];
  const rowsScript = (text = 'hello') => ({
    scenes: [{ ...script(text).scenes[0], location_ref: 'L_ST', time_context: 'night', purpose: 'They meet.', estimated_duration_sec: 14.4 }],
  });
  const renderRows = (r: Rc3Run, props: { readOnly?: boolean; openBeatId?: string } = {}) =>
    render(
      <LanguageProvider>
        <ScriptBeatEditor run={r} projectId="p1" variant="rows" glossary={glossary} {...props} />
      </LanguageProvider>
    );
  const label = (n: number) => t('rc3_script_row_label').replace('{s}', '1').replace('{n}', String(n));
  const edited = () => run({ edited: true, modelScript: rowsScript(), script: rowsScript('changed') });

  it('heads a scene with its place, time, purpose and length, and labels each line, speakers by name', () => {
    renderRows(run({ script: rowsScript() }));
    const scene = screen.getByTestId('script-rows-scene-SC1');
    expect(within(scene).getByTestId('script-rows-slug').textContent).toBe('Station — night');
    expect(within(scene).getByText('They meet.')).toBeTruthy();
    expect(within(scene).getByText(t('rc3_screenplay_duration').replace('{n}', '14'))).toBeTruthy();
    expect(within(scene).getByText(label(1))).toBeTruthy();
    expect(within(scene).getByText(label(2))).toBeTruthy();
    expect(within(scene).getAllByText('Narin')).toHaveLength(2);
    expect(scene.textContent).not.toContain('P1');
  });

  it('marks a voice-over line', () => {
    const beat = { beat_id: 'B1', kind: 'dialogue', text: 'hi', actor_refs: ['P1'], delivery: 'voiceover' };
    renderRows(run({ script: { scenes: [{ scene_id: 'SC1', beats: [beat] }] } }));
    expect(document.querySelector('[data-beat-id="B1"]')!.textContent).toContain(t('rc3_screenplay_voiceover'));
  });

  it('edits a line in its row, saves it, and resets a changed line', async () => {
    renderRows(edited());
    fireEvent.click(editButtons()[1]);
    const row = document.querySelector('[data-beat-id="B2"]') as HTMLElement;
    fireEvent.change(within(row).getByLabelText(t('rc3_script_edit_text')), { target: { value: 'again' } });
    fireEvent.click(within(row).getByText(t('rc3_script_edit_save')));
    await waitFor(() => expect(save).toHaveBeenCalledWith('B2', { text: 'again' }));
    await waitFor(() => expect(screen.queryByLabelText(t('rc3_script_edit_text'))).toBeNull());
    fireEvent.click(screen.getByText(t('rc3_script_edit_reset_beat')));
    await waitFor(() => expect(reset).toHaveBeenCalledWith('B2'));
  });

  it('keeps the edit log in a closed disclosure', () => {
    renderRows(run({ script: rowsScript() }));
    const toggle = screen.getByRole('button', { name: t('rc3_script_edit_log') });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
  });

  it('read-only: the lines with no edit, reset or reset-all control, even when a line is asked for', () => {
    renderRows(edited(), { readOnly: true, openBeatId: 'B2' });
    expect(screen.getByText('changed')).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_edit_button'))).toBeNull();
    expect(screen.queryByText(t('rc3_script_edit_reset_beat'))).toBeNull();
    expect(screen.queryByText(t('rc3_script_edit_reset_all'))).toBeNull();
    expect(screen.queryByLabelText(t('rc3_script_edit_text'))).toBeNull();
  });
});
