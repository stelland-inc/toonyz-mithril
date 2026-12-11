// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { RunDetail } from './RunDetail';
import { Rc3ApprovalError, toRc3Run } from '../../services/firestore/rc3Runs';

vi.mock('./DirectionSection', () => ({
  DirectionSection: ({ projectId, run }: { projectId: string; run: { id: string } }) => (
    <div data-testid="direction-section">{projectId}/{run.id}</div>
  ),
}));
const sheetDocs = vi.hoisted(() => ({
  value: { props: [], backgrounds: [], loaded: false } as { props: unknown[]; backgrounds: unknown[]; loaded: boolean },
}));
vi.mock('../hooks/useRc3SheetDocs', () => ({ useRc3SheetDocs: () => sheetDocs.value }));
vi.mock('./ScriptBeatEditor', () => ({
  ScriptBeatEditor: ({ run }: { run: { id: string } }) => <div data-testid="beat-editor">{run.id}</div>,
}));
import type { IdConverterEntity, Rc3Run } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const views = { story: 'SYNOPSIS TEXT', screenplay: 'SCREENPLAY TEXT', scriptDigest: 'd1' };
const readyRun = (extra: Partial<Rc3Run> = {}) =>
  toRc3Run('run-1', { status: 'ready', views, model: { provider: 'gemini', model: 'm1' }, ...extra });

const renderDetail = (
  run: Rc3Run,
  onApprove = vi.fn().mockResolvedValue(undefined),
  glossary: IdConverterEntity[] | null = null
) => {
  render(
    <LanguageProvider>
      <RunDetail run={run} partRuns={[run]} onApprove={onApprove} glossary={glossary} />
    </LanguageProvider>
  );
  return onApprove;
};

beforeEach(() => {
  sheetDocs.value = { props: [], backgrounds: [], loaded: false };
});
afterEach(cleanup);

describe('RunDetail', () => {
  it('shows the synopsis first and the screenplay on the other tab', () => {
    renderDetail(readyRun());
    expect(screen.getByText('SYNOPSIS TEXT')).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_script_view_screenplay')));
    expect(screen.getByText('SCREENPLAY TEXT')).toBeTruthy();
    expect(screen.queryByText('SYNOPSIS TEXT')).toBeNull();
  });

  it('says the script continued from the previous episode, and nothing otherwise (batch 8)', () => {
    renderDetail(readyRun({ previousStateFrom: 'ep1' }));
    expect(screen.getByTestId('run-previous-state').textContent).toBe(t('rc3_script_previous_state'));
    cleanup();
    renderDetail(readyRun());
    expect(screen.queryByTestId('run-previous-state')).toBeNull();
  });

  it('approve calls onApprove with the run', async () => {
    const onApprove = renderDetail(readyRun());
    fireEvent.click(screen.getByText(t('rc3_script_approve')));
    await waitFor(() => expect(onApprove).toHaveBeenCalledTimes(1));
    expect(onApprove.mock.calls[0][0].id).toBe('run-1');
  });

  it('asks for a reason when the server refuses over errors that may be overridden (audit P0.3)', async () => {
    const onApprove = vi
      .fn()
      .mockRejectedValueOnce(
        new Rc3ApprovalError('1 check error(s) remain (UNKNOWN_SOURCE); approve anyway only with a reason',
          'override_reason_required', ['UNKNOWN_SOURCE'], { UNKNOWN_SOURCE: ['override', 'rerun'] })
      )
      .mockResolvedValueOnce(undefined);
    renderDetail(readyRun({ checkErrors: ['UNKNOWN_SOURCE'] }), onApprove);

    fireEvent.click(screen.getByText(t('rc3_script_approve')));
    await waitFor(() => expect(screen.getByTestId('script-approve-anyway')).toBeTruthy());
    expect(screen.getByText(/approve anyway only with a reason/)).toBeTruthy();
    const button = screen.getByTestId('script-approve-anyway-button') as HTMLButtonElement;
    expect(button.disabled).toBe(true);

    fireEvent.change(screen.getByTestId('script-approve-anyway-reason'), { target: { value: 'P012 was renumbered by the converter' } });
    fireEvent.click(button);
    await waitFor(() => expect(onApprove).toHaveBeenCalledTimes(2));
    expect(onApprove.mock.calls[1][1]).toBe('P012 was renumbered by the converter');
  });

  it('shows a plain refusal, in the producer\'s language, without offering a reason (#1091 R10)', async () => {
    const onApprove = vi.fn().mockRejectedValue(
      new Rc3ApprovalError('Fix 1 check error(s) first: DUPLICATE_BEAT', 'check_errors', ['DUPLICATE_BEAT'], {})
    );
    renderDetail(readyRun({ checkErrors: ['DUPLICATE_BEAT'] }), onApprove);
    fireEvent.click(screen.getByText(t('rc3_script_approve')));
    await waitFor(() => expect(screen.getByText(t('rc3_script_approve_refused_check_errors'))).toBeTruthy());
    expect(screen.queryByText(/Fix 1 check error/)).toBeNull();
    expect(screen.queryByTestId('script-approve-anyway')).toBeNull();
  });

  it.each([
    ['script_source_outdated', 'rc3_script_outdated_no_approve'],
    ['script_glossary_outdated', 'rc3_script_outdated_glossary_no_approve'],
  ] as const)('says why the server refused a script of an earlier story or glossary (audit N4): %s', async (code, key) => {
    const onApprove = vi.fn().mockRejectedValue(
      new Rc3ApprovalError('This script was written from an earlier story (story_changed).', code, [], {})
    );
    renderDetail(readyRun(), onApprove);
    fireEvent.click(screen.getByText(t('rc3_script_approve')));
    await waitFor(() => expect(screen.getByText(t(key))).toBeTruthy());
    expect(screen.queryByText(/earlier story \(story_changed\)/)).toBeNull();
    expect(screen.queryByTestId('script-approve-anyway')).toBeNull();
  });

  it('hides the button and shows the approver once approved', () => {
    renderDetail(
      readyRun({
        approval: {
          scriptDigest: 'd1',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date('2026-10-29T10:00:00Z') } as never,
        },
      })
    );
    expect(screen.queryByText(t('rc3_script_approve'))).toBeNull();
    expect(screen.getByText(/PD Kim/)).toBeTruthy();
  });

  it('shows the direction section for an approved run, but not when nested is false (#991 D5)', () => {
    const approved = readyRun({
      approval: {
        scriptDigest: 'd1',
        approvedBy: { id: 'u1', name: 'PD Kim' },
        approvedAt: { toDate: () => new Date() } as never,
      },
    });
    const ui = (nested?: boolean) => (
      <LanguageProvider>
        <RunDetail run={approved} partRuns={[approved]} onApprove={vi.fn()} projectId="p1" nested={nested} />
      </LanguageProvider>
    );
    const first = render(ui());
    expect(screen.getByTestId('direction-section')).toBeTruthy();
    first.unmount();
    render(ui(false));
    expect(screen.queryByTestId('direction-section')).toBeNull();
  });

  it('offers approval again when the stored approval is for a different script', () => {
    renderDetail(
      readyRun({
        approval: {
          scriptDigest: 'old',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      })
    );
    expect(screen.getByText(t('rc3_script_approve'))).toBeTruthy();
  });

  it('shows an error and keeps the button when saving the approval fails', async () => {
    const onApprove = vi.fn().mockRejectedValue(new Error('denied'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderDetail(readyRun(), onApprove);
    fireEvent.click(screen.getByText(t('rc3_script_approve')));
    await waitFor(() => expect(screen.getByText(t('rc3_script_approve_failed'))).toBeTruthy());
    expect(screen.getByText(t('rc3_script_approve'))).toBeTruthy();
  });

  describe('auto-start of direction (#1023)', () => {
    const fetchMock = vi.fn();
    beforeEach(() => {
      fetchMock.mockReset();
      vi.stubGlobal('fetch', fetchMock);
    });
    const renderWithProject = (onApprove = vi.fn().mockResolvedValue(undefined)) => {
      render(
        <LanguageProvider>
          <RunDetail run={readyRun()} partRuns={[readyRun()]} onApprove={onApprove} projectId="p1" />
        </LanguageProvider>
      );
      return onApprove;
    };

    it('says it starts direction, approves, then starts direction once with the run id', async () => {
      fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({ jobId: 'j1' }) });
      const onApprove = renderWithProject();
      fireEvent.click(screen.getByText(t('rc3_approve_and_start_direction')));
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
      expect(onApprove).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-direction/orchestrator/submit');
      expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
        projectId: 'p1',
        runId: 'run-1',
        auto: { trigger: 'script_approval' },
      });
    });

    it('keeps the plain label and starts nothing without a project', async () => {
      const onApprove = renderDetail(readyRun());
      expect(screen.queryByText(t('rc3_approve_and_start_direction'))).toBeNull();
      fireEvent.click(screen.getByText(t('rc3_script_approve')));
      await waitFor(() => expect(onApprove).toHaveBeenCalled());
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('shows the failure line when the start is refused, approval kept', async () => {
      fetchMock.mockResolvedValue({ ok: false, status: 422, json: async () => ({ error: 'The script is not approved yet', code: 'script_not_approved' }) });
      const onApprove = renderWithProject();
      fireEvent.click(screen.getByText(t('rc3_approve_and_start_direction')));
      const msg = await screen.findByRole('alert');
      expect(msg.textContent).toContain('The script is not approved yet'); // the reason, not just the code (UX-08)
      expect(onApprove).toHaveBeenCalledTimes(1);
      expect(screen.queryByText(t('rc3_script_approve_failed'))).toBeNull();
    });

    it('says direction waits for the sheets when none is drawn yet (batch 2)', async () => {
      fetchMock.mockResolvedValue({ ok: false, status: 409, json: async () => ({ error: 'x', code: 'sheets_missing' }) });
      const onApprove = renderWithProject();
      fireEvent.click(screen.getByText(t('rc3_approve_and_start_direction')));
      const line = await screen.findByTestId('direction-waits-for-sheets');
      expect(line.textContent).toBe(t('rc3_auto_start_waits_for_sheets'));
      expect(onApprove).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('shows no line for already_started / already_exists', async () => {
      fetchMock.mockResolvedValue({ ok: false, status: 409, json: async () => ({ error: 'x', code: 'already_started' }) });
      renderWithProject();
      fireEvent.click(screen.getByText(t('rc3_approve_and_start_direction')));
      await waitFor(() => expect(fetchMock).toHaveBeenCalled());
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('starts nothing when saving the approval fails', async () => {
      const onApprove = renderWithProject(vi.fn().mockRejectedValue(new Error('x')));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      fireEvent.click(screen.getByText(t('rc3_approve_and_start_direction')));
      await screen.findByText(t('rc3_script_approve_failed'));
      expect(onApprove).toHaveBeenCalledTimes(1);
      expect(fetchMock).not.toHaveBeenCalled();
    });
  });

  describe('script approval waits for sheets (#1025)', () => {
    const fetchMock = vi.fn();
    beforeEach(() => {
      fetchMock.mockReset();
      vi.stubGlobal('fetch', fetchMock);
    });
    const scripted = () =>
      readyRun({
        script: { scenes: [{ location_ref: 'L_HALL', beats: [{ actor_refs: ['C_A', 'C_B'] }] }] },
      });
    const renderScripted = (onApprove = vi.fn().mockResolvedValue(undefined)) => {
      render(
        <LanguageProvider>
          <RunDetail run={scripted()} partRuns={[scripted()]} onApprove={onApprove} projectId="p1" />
        </LanguageProvider>
      );
      return onApprove;
    };
    const needsSheets = (count: number) => t('rc3_approve_needs_sheets').replace('{count}', String(count));

    it('says how many sheets are needed once the docs are loaded', () => {
      sheetDocs.value = { props: [], backgrounds: [], loaded: true };
      renderScripted();
      expect(screen.getByText(needsSheets(3))).toBeTruthy();
      expect(screen.queryByText(t('rc3_approve_and_start_direction'))).toBeNull();
    });

    it('keeps the #1023 label while the sheet docs load', () => {
      renderScripted();
      expect(screen.getByText(t('rc3_approve_and_start_direction'))).toBeTruthy();
    });

    it('after sheets_missing: approval saved, amber waiting line, no error', async () => {
      sheetDocs.value = { props: [], backgrounds: [], loaded: true };
      fetchMock.mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({
          error: 'wait',
          code: 'sheets_missing',
          jobId: null,
          missing: { characters: ['C_A', 'C_B'], locations: ['L_HALL'] },
        }),
      });
      const onApprove = renderScripted();
      fireEvent.click(screen.getByText(needsSheets(3)));
      const line = await screen.findByRole('status');
      expect(line.textContent).toBe(t('rc3_direction_waits_for_sheets').replace('{count}', '3'));
      expect(onApprove).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('alert')).toBeNull();
      expect(screen.queryByText(t('rc3_script_approve_failed'))).toBeNull();
    });
  });

  it('never offers approval for a run that is not ready or has no views', () => {
    renderDetail(toRc3Run('r', { status: 'blocked', storyIssues: [{ code: 'MISSING', path: 'source', message: 'no source', repair_owner: 'input' }] }));
    expect(screen.queryByText(t('rc3_script_approve'))).toBeNull();
    // #1093: the reason is in the blocked panel, code and path together.
    expect(screen.getByTestId('rc3-blocked-panel').textContent).toContain('MISSING · source');
  });

  it('names the beats behind a check error, and shows a bare code when none are known', () => {
    renderDetail(
      readyRun({
        checkErrors: ['DIALOGUE_SPEAKER_COUNT', 'VOICEOVER_DISABLED', 'SCHEMA:x'],
        checkErrorRefs: { DIALOGUE_SPEAKER_COUNT: ['S04_B06'], VOICEOVER_DISABLED: ['S04_B06', 'S05_B01'] },
      })
    );
    const chip = (code: string) => screen.getByText(code).closest('li')!.textContent;
    expect(chip('DIALOGUE_SPEAKER_COUNT')).toBe('DIALOGUE_SPEAKER_COUNT · S04_B06');
    expect(chip('VOICEOVER_DISABLED')).toBe('VOICEOVER_DISABLED · S04_B06, S05_B01');
    expect(chip('SCHEMA:x')).toBe('SCHEMA:x');
    cleanup();

    // A run saved before checkErrorRefs existed.
    renderDetail(readyRun({ checkErrors: ['DIALOGUE_SPEAKER_COUNT'] }));
    expect(screen.getByText('DIALOGUE_SPEAKER_COUNT').closest('li')!.textContent).toBe('DIALOGUE_SPEAKER_COUNT');
  });

  it('notes the beats shown as narration, and nothing when none were repaired', () => {
    const note = (beats: string) => t('rc3_script_unnamed_speaker_repaired').replace('{beats}', beats);
    renderDetail(
      readyRun({
        unnamedSpeakerRepairs: [
          { beatId: 'S04_B06', kind: 'dialogue', delivery: 'voiceover', text: 'death notice' },
          { beatId: 'S05_B01', kind: 'dialogue', delivery: 'spoken', text: 'yes' },
        ],
      })
    );
    expect(screen.getByText(note('S04_B06, S05_B01'))).toBeTruthy();
    cleanup();

    for (const run of [readyRun({ unnamedSpeakerRepairs: [] }), readyRun()]) {
      renderDetail(run);
      expect(screen.queryByText(note('').split('{')[0].trim(), { exact: false })).toBeNull();
      cleanup();
    }
  });

  it('shows check errors instead of the clean note, and a failed run error', () => {
    renderDetail(readyRun({ checkErrors: ['UNKNOWN_ACTOR'] }));
    expect(screen.getByText('UNKNOWN_ACTOR')).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_check_clean'))).toBeNull();
    cleanup();

    renderDetail(toRc3Run('r', { status: 'failed', error: { stage: 'rc3_adaptation_script', message: 'schema broke' } }));
    // #1100 R9: the raw error is kept for support under "Details", not in a red box.
    expect(within(screen.getByTestId('rc3-failed-details')).getByText(/schema broke/)).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_view_story'))).toBeNull();
  });

  describe('Direction section (#981)', () => {
    const approval = {
      scriptDigest: 'd1',
      approvedBy: { id: 'u1', name: 'PD Kim' },
      approvedAt: { toDate: () => new Date('2026-10-29T10:00:00Z') } as never,
    };
    const renderWithProject = (run: Rc3Run) =>
      render(
        <LanguageProvider>
          <RunDetail run={run} partRuns={[run]} onApprove={vi.fn()} projectId="p1" approver={{ id: 'u1', name: 'PD Kim' }} />
        </LanguageProvider>
      );

    it('shows no Direction section while the script is not approved', () => {
      renderWithProject(readyRun());
      expect(screen.queryByTestId('direction-section')).toBeNull();
    });

    it('shows no Direction section when the approval is for a different script', () => {
      renderWithProject(readyRun({ approval: { ...approval, scriptDigest: 'old' } }));
      expect(screen.queryByTestId('direction-section')).toBeNull();
    });

    it('shows the Direction section for the approved run once the project is known', () => {
      renderWithProject(readyRun({ approval }));
      expect(screen.getByTestId('direction-section').textContent).toBe('p1/run-1');
    });

    it('shows no Direction section without a project id', () => {
      renderDetail(readyRun({ approval }));
      expect(screen.queryByTestId('direction-section')).toBeNull();
    });
  });

  it('lists calls with their stage and prompt version', () => {
    renderDetail(
      readyRun({
        calls: [
          { stage: 'rc3_story_understanding', s3Key: 'rc3/p/r/01.json', promptVersion: 'v1', usage: { inputTokens: 1, outputTokens: 2, totalTokens: 3 }, latencyMs: 1500, status: 'ok' },
          { stage: 'rc3_adaptation_script', s3Key: 'rc3/p/r/02.json', promptVersion: 'v1', usage: null, latencyMs: 900, status: 'failed' },
        ],
      })
    );
    expect(screen.getByText(t('rc3_script_call_story'))).toBeTruthy();
    expect(screen.getByText(t('rc3_script_call_script'))).toBeTruthy();
    // #1100: a failed call is yellow, like the run's "Didn't finish", never red.
    expect(screen.getByText(t('rc3_script_call_failed')).className).toContain('text-status-draft');
  });
});

describe('RunDetail editing (#995)', () => {
  const withScript = (extra: Partial<Rc3Run> = {}) => readyRun({ script: { scenes: [] }, ...extra });
  const renderWithProject = (run: Rc3Run) =>
    render(
      <LanguageProvider>
        <RunDetail run={run} partRuns={[run]} onApprove={vi.fn()} projectId="p1" />
      </LanguageProvider>
    );

  it('shows the edit tab on a ready run and opens the beat editor', () => {
    renderWithProject(withScript());
    expect(screen.queryByTestId('beat-editor')).toBeNull();
    fireEvent.click(screen.getByText(t('rc3_script_edit_tab')));
    expect(screen.getByTestId('beat-editor')).toBeTruthy();
  });

  it('hides the edit tab on a run that is not ready', () => {
    renderWithProject(withScript({ status: 'blocked' }));
    expect(screen.queryByText(t('rc3_script_edit_tab'))).toBeNull();
  });

  it('hides the edit tab without a project', () => {
    renderDetail(withScript());
    expect(screen.queryByText(t('rc3_script_edit_tab'))).toBeNull();
  });

  it('asks for approval again when an earlier version was approved', () => {
    renderWithProject(
      withScript({
        approval: {
          scriptDigest: 'old',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      })
    );
    expect(screen.getByText(t('rc3_script_edit_approve_again'))).toBeTruthy();
    expect(screen.getByText(t('rc3_approve_and_start_direction'))).toBeTruthy();
    expect(screen.queryByTestId('direction-section')).toBeNull();
  });

  describe('which version is approved (#1104)', () => {
    const at = (ms: number) => ({ toMillis: () => ms, toDate: () => new Date(ms) }) as never;
    const edit = (base: string, next: string, ms: number) =>
      ({ kind: 'edit', beatId: 'B1', field: 'text', before: 'a', after: 'b', baseDigest: base, newDigest: next, at: at(ms), by: { id: 'u1', name: 'PD Kim' } }) as never;
    const approvedBy = (digest: string, ms: number) => ({
      scriptDigest: digest,
      approvedBy: { id: 'u1', name: 'PD Kim' },
      approvedAt: at(ms),
    });
    const fmt = (key: Parameters<typeof translate>[0], v: Record<string, string | number>) =>
      Object.entries(v).reduce((acc, [k, x]) => acc.replace(`{${k}}`, String(x)), t(key));

    it('R8: names the approved and current versions after two edits', () => {
      renderWithProject(
        withScript({
          views: { ...views, scriptDigest: 'd3' },
          edits: [edit('d1', 'd2', 200), edit('d2', 'd3', 300)],
          approval: approvedBy('d1', 100),
        })
      );
      expect(screen.getByTestId('script-version').textContent).toBe('v3');
      const box = screen.getByTestId('script-approved-earlier');
      expect(box.textContent).toContain('v1');
      expect(box.textContent).toContain('v3');
      expect(box.textContent).toContain('PD Kim');
      expect(box.textContent).toContain(t('rc3_script_approve_to_use'));
      expect(screen.queryByText(t('rc3_script_edit_approve_again'))).toBeNull();
    });

    it('R9: an approved, never edited script is v1 approved', () => {
      renderWithProject(withScript({ approval: approvedBy('d1', 100) }));
      expect(screen.getByTestId('script-version').textContent).toBe('v1');
      expect(
        screen.getByText((text) => text.startsWith(fmt('rc3_version_approved_by', { n: 1, name: 'PD Kim', time: '' }).split(' · ')[0]))
      ).toBeTruthy();
    });

    it('R10: a broken log shows no numbers and today\'s sentence with the approver', () => {
      renderWithProject(
        withScript({
          views: { ...views, scriptDigest: 'd3' },
          edits: [edit('d1', 'd2', 150), edit('x', 'd3', 200)],
          approval: approvedBy('d1', 100),
        })
      );
      expect(screen.queryByTestId('script-version')).toBeNull();
      expect(screen.queryByTestId('script-approved-earlier')).toBeNull();
      expect(screen.getByText(t('rc3_script_edit_approve_again'), { exact: false })).toBeTruthy();
      expect(screen.getByText((text) => text.includes('PD Kim'))).toBeTruthy();
    });
  });

  it('shows no approve-again notice on a never-approved run', () => {
    renderWithProject(withScript());
    expect(screen.queryByText(t('rc3_script_edit_approve_again'))).toBeNull();
  });

  describe('glossary gaps (#1013)', () => {
    const gapScript = {
      scenes: [{ location_ref: 'L_CLINIC', beats: [{ beat_id: 'B1', actor_refs: ['C_MINA', 'E_DOCTOR_01'] }] }],
    };
    const gapPack = {
      entities: [{ entity_id: 'E_DOCTOR_01', display_name: 'Doctor', facts: 'A town doctor.' }],
      locations: [{ location_id: 'L_CLINIC', facts: 'Cramped clinic. Smells of antiseptic.' }],
    };
    const glossary = [
      { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'Mina.', tags: [] }] },
    ] as unknown as IdConverterEntity[];
    const gapRun = () => readyRun({ script: gapScript, storyPack: gapPack } as Partial<Rc3Run>);

    it('lists the script IDs the glossary missed, with counts', () => {
      renderDetail(gapRun(), undefined, glossary);
      expect(screen.getByTestId('rc3-glossary-gaps')).toBeTruthy();
      expect(screen.getByText('Doctor')).toBeTruthy();
      expect(screen.getByText('E_DOCTOR_01')).toBeTruthy();
      expect(screen.getByTestId('rc3-glossary-gap-L_CLINIC')).toBeTruthy();
      // The place is named by its first sentence, so the facts line must not repeat it.
      const place = screen.getByTestId('rc3-glossary-gap-L_CLINIC');
      expect(place.textContent).toContain('Cramped clinic.');
      expect(place.textContent?.match(/Cramped clinic\./g)).toHaveLength(1);
      expect(place.textContent).toContain('Smells of antiseptic.');
      expect(screen.getByTestId('rc3-glossary-gaps-counts').textContent).toBe(
        `${translate('rc3_glossary_gaps_characters', 'ko').replace('{n}', '1')}, ${translate('rc3_glossary_gaps_places', 'ko').replace('{n}', '1')}`
      );
    });

    it('shows nothing without a glossary, or when no ID is missing', () => {
      renderDetail(gapRun(), undefined, null);
      expect(screen.queryByTestId('rc3-glossary-gaps')).toBeNull();
      cleanup();
      renderDetail(readyRun({ script: { scenes: [] }, storyPack: gapPack } as Partial<Rc3Run>), undefined, glossary);
      expect(screen.queryByTestId('rc3-glossary-gaps')).toBeNull();
    });

    it('does not change whether the script can be approved', () => {
      renderDetail(gapRun(), undefined, glossary);
      const withGaps = (screen.getByText(t('rc3_script_approve')).closest('button') as HTMLButtonElement).disabled;
      cleanup();
      renderDetail(gapRun(), undefined, null);
      const without = (screen.getByText(t('rc3_script_approve')).closest('button') as HTMLButtonElement).disabled;
      expect(withGaps).toBe(without);
      expect(withGaps).toBe(false);
    });
  });

  describe('#1093 R8: the tool page shows a blocked run\'s panel too', () => {
    const issue = (code: string, message: string) => ({ code, path: 'StoryPack.locations', message, repair_owner: 'storypack' });
    const renderStacked = (run: Rc3Run, onRunAgain = vi.fn()) => {
      render(
        <LanguageProvider>
          <RunDetail run={run} partRuns={[run]} onApprove={vi.fn()} onRunAgain={onRunAgain} />
        </LanguageProvider>
      );
      return onRunAgain;
    };

    it('stopped at the script writer: panel and action; the aside keeps the reading\'s notes only', () => {
      const onRunAgain = renderStacked(
        toRc3Run('b', {
          status: 'blocked',
          storyPack: { locations: [], unknowns: ['the place name'] },
          storyIssues: [issue('READ_NOTE', 'reading note')],
          scriptIssues: [issue('MISSING_LOCATION_DATA', 'no places')],
        })
      );
      const panel = screen.getByTestId('rc3-blocked-panel');
      expect(panel.dataset.step).toBe('script');
      expect(screen.getAllByText('MISSING_LOCATION_DATA', { exact: false })).toHaveLength(1);
      expect(screen.getByText(t('rc3_script_story_issues'))).toBeTruthy();
      expect(screen.queryByText(t('rc3_script_script_issues'))).toBeNull();
      fireEvent.click(screen.getByTestId('rc3-review-run-again'));
      expect(onRunAgain).toHaveBeenCalledTimes(1);
    });

    it('stopped at the story reading: panel and action; the aside does not repeat the reason', () => {
      renderStacked(toRc3Run('s', { status: 'blocked', storyIssues: [issue('NO_STORY', 'nothing to read')] }));
      expect(screen.getByTestId('rc3-blocked-panel').dataset.step).toBe('story');
      expect(screen.getAllByText('NO_STORY', { exact: false })).toHaveLength(1);
      expect(screen.queryByText(t('rc3_script_story_issues'))).toBeNull();
      expect(screen.getByTestId('rc3-review-run-again')).toBeTruthy();
    });
  });

  describe('#1100: a run that did not finish, on the tool page', () => {
    const failedRun = () =>
      toRc3Run('f', { status: 'failed', error: { stage: 'rc3_adaptation_script', message: 'schema broke' } });
    const stoppedRun = () => toRc3Run('s', { status: 'failed', error: { stage: null, message: 'cancelled' } });
    const renderStacked = (run: Rc3Run, props: { onRunAgain?: () => void; runAgainDisabled?: boolean } = {}) =>
      render(
        <LanguageProvider>
          <RunDetail run={run} partRuns={[run]} onApprove={vi.fn()} {...props} />
        </LanguageProvider>
      );

    it('R9: a failed run reads "Didn\'t finish" in yellow, says so plainly and keeps the error under Details', () => {
      const { container } = renderStacked(failedRun(), { onRunAgain: vi.fn() });
      const pill = screen.getByText(t('rc3_script_status_failed'));
      expect(pill.className).toContain('text-status-draft');
      const panel = screen.getByTestId('rc3-failed-panel');
      expect(panel.dataset.kind).toBe('failed');
      expect(panel.textContent).toContain(t('rc3_failed_title'));
      expect(panel.textContent).toContain(t('rc3_failed_body'));
      expect(within(panel).getByTestId('rc3-review-run-again')).toBeTruthy();
      const details = screen.getByTestId('rc3-failed-details') as HTMLDetailsElement;
      expect(details.open).toBe(false);
      expect(details.textContent).toContain('schema broke');
      expect(details.textContent).toContain('rc3_adaptation_script');
      expect(container.querySelector('[class*="status-failed"]')).toBeNull();
    });

    it('R10: a stopped run reads "Stopped" in grey, with no details and no "cancelled"', () => {
      renderStacked(stoppedRun(), { onRunAgain: vi.fn() });
      const pill = screen.getByText(t('rc3_script_status_stopped'));
      expect(pill.className).toContain('text-ink-muted');
      const panel = screen.getByTestId('rc3-failed-panel');
      expect(panel.dataset.kind).toBe('stopped');
      expect(panel.textContent).toContain(t('rc3_stopped_title'));
      expect(panel.textContent).toContain(t('rc3_stopped_body'));
      expect(within(panel).getByTestId('rc3-review-run-again')).toBeTruthy();
      expect(screen.queryByTestId('rc3-failed-details')).toBeNull();
      expect(screen.queryByText(/cancelled/)).toBeNull();
    });

    it('a failed run whose call failed shows nothing red, the calls list included', () => {
      const run = toRc3Run('f', {
        status: 'failed',
        error: { stage: 'rc3_adaptation_script', message: 'schema broke' },
        calls: [{ stage: 'rc3_adaptation_script', s3Key: 'rc3/p/f/02.json', promptVersion: 'v1', usage: null, latencyMs: 900, status: 'failed' }],
      });
      const { container } = renderStacked(run, { onRunAgain: vi.fn() });
      expect(screen.getByText(t('rc3_script_call_failed'))).toBeTruthy();
      expect(container.querySelector('[class*="status-failed"]')).toBeNull();
    });

    it('R1b: a run the reaper ended (plain string error) shows its text under Details', () => {
      renderStacked(toRc3Run('l', { status: 'failed', error: 'The worker running this job stopped 3 times' }));
      expect(screen.getByTestId('rc3-failed-details').textContent).toContain('The worker running this job stopped 3 times');
    });

    it('R11: the action calls onRunAgain once per press, follows runAgainDisabled, and is absent without a handler', () => {
      const onRunAgain = vi.fn();
      renderStacked(failedRun(), { onRunAgain });
      fireEvent.click(screen.getByTestId('rc3-review-run-again'));
      expect(onRunAgain).toHaveBeenCalledTimes(1);
      cleanup();

      renderStacked(stoppedRun(), { onRunAgain, runAgainDisabled: true });
      expect((screen.getByTestId('rc3-review-run-again') as HTMLButtonElement).disabled).toBe(true);
      cleanup();

      renderStacked(failedRun());
      expect(screen.queryByTestId('rc3-review-run-again')).toBeNull();
      expect(screen.getByTestId('rc3-failed-panel').textContent).toContain(t('rc3_failed_title'));
    });
  });
});
