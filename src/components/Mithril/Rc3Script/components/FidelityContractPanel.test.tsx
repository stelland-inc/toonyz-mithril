// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- the fidelity contract is about Korean source lines; these are synthetic test data, not UI */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { FidelityContractPanel } from './FidelityContractPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();

const GET = {
  contract: { lockedLines: [{ lineId: 'L1', text: '내일 다시 올게.', sourceRef: 'P0001', speakerName: '소녀' }], requiredMoments: [], dialoguePolicy: 'light_edit', version: 2 },
  candidates: {
    lines: [
      { lineId: 'L001', text: '내일 다시 올게.', sourceRef: 'P0001' },
      { lineId: 'L002', text: '약속이야.', sourceRef: 'P0002' },
    ],
    moments: [{ momentId: 'M-P0003-1', sourceRefs: ['P0003'], description: '늦잠 → 지각' }],
    paragraphs: [
      { id: 'P0001', text: '그날 밤, 소녀가 말했다.' },
      { id: 'P0002', text: '“약속이야.”' },
      { id: 'P0003', text: '아침이 밝았다.' },
    ],
  },
  verbatim: { B1: { class: 'verbatim' }, B2: { class: 'verbatim' }, B3: { class: 'invented' } },
};

beforeEach(() => {
  fetchMock.mockReset();
  // The panel reads the contract again after a save; a test that does not answer that keeps what is shown.
  fetchMock.mockResolvedValue({ ok: false, json: async () => ({}) });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('FidelityContractPanel (audit P1.1)', () => {
  it('shows the stored contract, the run\'s verbatim record, and saves the PD\'s picks', async () => {
    fetchMock
      .mockResolvedValueOnce({ ok: true, json: async () => GET })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 3 } }) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByTestId('fidelity-panel')).toBeTruthy());
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-fidelity?projectId=p1&partIndex=0&runId=run-1');
    // Step 2 UX: the record in plain words, never the server's class names.
    expect(screen.getByTestId('fidelity-verbatim').textContent).toBe(
      `${t('rc3_fidelity_class_lead')} ${interpolate(t('rc3_fidelity_class_verbatim'), { n: '2' })} · ${interpolate(t('rc3_fidelity_class_invented'), { n: '1' })}`
    );
    expect(screen.getByTestId('fidelity-verbatim').textContent).not.toMatch(/verbatim|invented/);
    expect((screen.getByTestId('fidelity-line-L001') as HTMLInputElement).checked).toBe(true);
    // Audit F2: a contract of this story is not flagged.
    expect(screen.queryByTestId('fidelity-stale')).toBeNull();
    expect(screen.getByText(interpolate(t('rc3_fidelity_title'), { lines: '1', moments: '0' }))).toBeTruthy();
    // No made-up line, no voice-over note: nothing is shown without points.
    expect(screen.queryByTestId('fidelity-made-up')).toBeNull();
    expect(screen.queryByTestId('fidelity-voiceover-note')).toBeNull();

    fireEvent.click(screen.getByTestId('fidelity-line-L002'));
    fireEvent.click(screen.getByTestId('fidelity-moment-M-P0003-1'));
    fireEvent.change(screen.getByTestId('fidelity-policy'), { target: { value: 'verbatim_default' } });
    fireEvent.click(screen.getByTestId('fidelity-save'));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe('/api/rc3-fidelity');
    const body = JSON.parse(init.body);
    expect(body.dialoguePolicy).toBe('verbatim_default');
    expect(body.lockedLines.map((l: { text: string }) => l.text)).toEqual(['내일 다시 올게.', '약속이야.']);
    expect(body.lockedLines[0].speakerName).toBe('소녀');
    // A suggestion is copied as a point of its own, with a new ID (#1147 D3).
    expect(body.requiredMoments).toHaveLength(1);
    expect(body.requiredMoments[0]).toMatchObject({ sourceRefs: ['P0003'], description: '늦잠 → 지각' });
    expect(body.requiredMoments[0].momentId).not.toBe('M-P0003-1');
    await waitFor(() =>
      expect(screen.getByTestId('fidelity-message').textContent).toBe(interpolate(t('rc3_fidelity_saved'), { version: '3' }))
    );
  });

  it('says a contract of an earlier story is not in use, and does not show it as the active one (audit F2)', async () => {
    const earlier = {
      ...GET,
      skipped: 'story_changed',
      contract: { ...GET.contract, requiredMoments: [{ momentId: 'M1', sourceRefs: ['P0003'], description: '늦잠' }], dialoguePolicy: 'verbatim_default' },
      restorable: [],
    };
    fetchMock
      .mockResolvedValueOnce({ ok: true, json: async () => earlier })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 3 } }) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByTestId('fidelity-stale')).toBeTruthy());
    const notice = screen.getByTestId('fidelity-stale').textContent ?? '';
    expect(notice).toContain(t('rc3_fidelity_stale_story'));
    expect(notice).toContain(interpolate(t('rc3_fidelity_stale_detail'), { lines: '1', moments: '1' }));
    // Its counts are not shown as the contract in force, its lines are not ticked, its policy is not taken over.
    expect(screen.getByText(interpolate(t('rc3_fidelity_title_stale'), { lines: '0', moments: '0' }))).toBeTruthy();
    expect((screen.getByTestId('fidelity-line-L001') as HTMLInputElement).checked).toBe(false);
    expect((screen.getByTestId('fidelity-policy') as HTMLSelectElement).value).toBe('light_edit');
    expect(screen.queryByTestId('fidelity-restorable')).toBeNull();
    // Saving makes a new contract from this run's picks only.
    fireEvent.click(screen.getByTestId('fidelity-line-L002'));
    fireEvent.click(screen.getByTestId('fidelity-save'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(JSON.parse(fetchMock.mock.calls[1][1].body).lockedLines.map((l: { text: string }) => l.text)).toEqual(['약속이야.']);
  });

  it.each([
    ['part_changed', 'rc3_fidelity_stale_part'],
    ['unverified', 'rc3_fidelity_stale_unverified'],
  ] as const)('words a %s contract as not in use', async (skipped, key) => {
    fetchMock.mockResolvedValueOnce({ ok: true, json: async () => ({ ...GET, skipped }) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByTestId('fidelity-stale')).toBeTruthy());
    expect(screen.getByTestId('fidelity-stale').textContent).toContain(t(key));
  });

  it('renders nothing when the server cannot say', async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, json: async () => ({}) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" />
      </LanguageProvider>
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('fidelity-panel')).toBeNull();
  });

  it('puts a changed locked line back through the script edit route (sandbox QA follow-up)', async () => {
    const restorable = [{ beatId: 'B1', lineIds: ['L1'], from: '내일 올게.', to: '내일 다시 올게.' }];
    fetchMock
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ...GET, restorable }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ script_digest: 'd2' }) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" scriptDigest="d1" />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByTestId('fidelity-restorable')).toBeTruthy());
    fireEvent.click(screen.getByTestId('fidelity-restore-B1'));
    await waitFor(() => expect(screen.getByTestId('fidelity-message').textContent).toBe(t('rc3_fidelity_restored')));
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe('/api/rc3-script/orchestrator/edit');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      runId: 'run-1',
      baseDigest: 'd1',
      beatId: 'B1',
      text: '내일 다시 올게.',
      reason: t('rc3_fidelity_restore_reason'),
    });
  });
});

// --- Step 2 UX: on the Script step the form opens in a modal, with Save at its foot ---------------------------------------
describe('FidelityContractPanel as a modal (Step 2 UX)', () => {
  it('shows one summary row; the form opens in a modal and saves as before', async () => {
    fetchMock
      .mockResolvedValueOnce({ ok: true, json: async () => GET })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 3 } }) });
    render(
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" presentation="dialog" />
      </LanguageProvider>
    );
    const open = await screen.findByTestId('fidelity-open');
    expect(open.textContent).toContain(interpolate(t('rc3_fidelity_title'), { lines: '1', moments: '0' }));
    // Nothing of the long form is on the page until it is opened.
    expect(screen.queryByTestId('fidelity-line-L001')).toBeNull();

    fireEvent.click(open);
    const dialog = await screen.findByRole('dialog');
    expect(dialog.textContent).toContain(t('rc3_fidelity_modal_title'));
    expect(screen.getByTestId('fidelity-dialog-footer').className).toContain('sticky');
    fireEvent.click(screen.getByTestId('fidelity-line-L002'));
    fireEvent.click(screen.getByTestId('fidelity-save'));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const body = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(body.lockedLines.map((l: { text: string }) => l.text)).toEqual(['내일 다시 올게.', '약속이야.']);
    await waitFor(() =>
      expect(within(screen.getByTestId('fidelity-dialog-footer')).getByTestId('fidelity-message').textContent).toBe(
        interpolate(t('rc3_fidelity_saved'), { version: '3' })
      )
    );
  });

  describe('must-have points (#1147)', () => {
    const POINT = { momentId: 'M-old', sourceRefs: ['P0001'], description: '소녀가 약속한다' };
    const withPoints = (extra = {}) => ({
      ...GET,
      contract: { ...GET.contract, requiredMoments: [POINT] },
      ...extra,
    });
    const renderPanel = (props = {}) =>
      render(
        <LanguageProvider>
          <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" {...props} />
        </LanguageProvider>
      );

    it('lists a saved point the run does not suggest, and lets the PD edit, re-pick paragraphs and save it', async () => {
      fetchMock
        .mockResolvedValueOnce({ ok: true, json: async () => withPoints() })
        .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 4 } }) });
      renderPanel();
      const text = (await screen.findByTestId('fidelity-point-text-M-old')) as HTMLTextAreaElement;
      expect(text.value).toBe('소녀가 약속한다');
      fireEvent.change(text, { target: { value: '소녀가 내일 돌아오겠다고 약속한다' } });
      fireEvent.click(screen.getByTestId('fidelity-point-pick-M-old'));
      fireEvent.click(screen.getByTestId('fidelity-point-paragraph-M-old-P0002'));
      fireEvent.click(screen.getByTestId('fidelity-save'));
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
      expect(JSON.parse(fetchMock.mock.calls[1][1].body).requiredMoments).toEqual([
        { momentId: 'M-old', sourceRefs: ['P0001', 'P0002'], description: '소녀가 내일 돌아오겠다고 약속한다' },
      ]);
    });

    it('adds a point in the PD\'s own words, and two points can share paragraphs', async () => {
      fetchMock
        .mockResolvedValueOnce({ ok: true, json: async () => withPoints() })
        .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 4 } }) });
      renderPanel();
      await screen.findByTestId('fidelity-point-text-M-old');
      fireEvent.click(screen.getByTestId('fidelity-point-add'));
      const added = screen.getAllByRole('textbox', { name: t('rc3_fidelity_point_text') });
      expect(added).toHaveLength(2);
      fireEvent.change(added[1], { target: { value: '둘째 내용' } });
      // The picker of the new point is open; it takes the same paragraph as the first one.
      const box = screen.getAllByRole('checkbox').find((el) => el.getAttribute('data-testid')?.endsWith('-P0001') && !el.getAttribute('data-testid')?.includes('M-old'));
      fireEvent.click(box as HTMLElement);
      fireEvent.click(screen.getByTestId('fidelity-save'));
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
      const sent = JSON.parse(fetchMock.mock.calls[1][1].body).requiredMoments;
      expect(sent.map((m: { sourceRefs: string[] }) => m.sourceRefs)).toEqual([['P0001'], ['P0001']]);
      expect(new Set(sent.map((m: { momentId: string }) => m.momentId)).size).toBe(2);
    });

    it('removes a point', async () => {
      fetchMock
        .mockResolvedValueOnce({ ok: true, json: async () => withPoints() })
        .mockResolvedValueOnce({ ok: true, json: async () => ({ contract: { version: 4 } }) });
      renderPanel();
      fireEvent.click(await screen.findByTestId('fidelity-point-remove-M-old'));
      expect(screen.getByText(t('rc3_fidelity_points_empty'))).toBeTruthy();
      fireEvent.click(screen.getByTestId('fidelity-save'));
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
      expect(JSON.parse(fetchMock.mock.calls[1][1].body).requiredMoments).toEqual([]);
    });

    it.each([
      ['', ['P0001'], 'rc3_fidelity_error_empty_text'],
      ['...', ['P0001'], 'rc3_fidelity_error_empty_text'],
      ['가'.repeat(301), ['P0001'], 'rc3_fidelity_error_text_too_long'],
      ['내용', [], 'rc3_fidelity_error_no_known_paragraph'],
      ['내용', ['P9999'], 'rc3_fidelity_error_no_known_paragraph'],
    ] as const)('blocks Save for an invalid point (%#)', async (description, sourceRefs, key) => {
      fetchMock.mockResolvedValueOnce({
        ok: true,
        json: async () => withPoints({ contract: { ...GET.contract, requiredMoments: [{ ...POINT, description, sourceRefs: [...sourceRefs] }] } }),
      });
      renderPanel();
      expect((await screen.findByTestId('fidelity-point-error-M-old')).textContent).toBe(t(key));
      expect((screen.getByTestId('fidelity-save') as HTMLButtonElement).disabled).toBe(true);
      fireEvent.click(screen.getByTestId('fidelity-save'));
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('allows 50 paragraphs for a point, not 51', async () => {
      const many = Array.from({ length: 51 }, (_, i) => ({ id: `Q${i}`, text: `${i}` }));
      fetchMock.mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          ...GET,
          candidates: { ...GET.candidates, paragraphs: many },
          contract: { ...GET.contract, requiredMoments: [{ ...POINT, sourceRefs: many.map((p) => p.id) }] },
        }),
      });
      renderPanel();
      expect((await screen.findByTestId('fidelity-point-error-M-old')).textContent).toBe(t('rc3_fidelity_error_too_many_paragraphs'));
      expect((screen.getByTestId('fidelity-save') as HTMLButtonElement).disabled).toBe(true);
      fireEvent.click(screen.getByTestId('fidelity-point-pick-M-old'));
      fireEvent.click(screen.getByTestId('fidelity-point-paragraph-M-old-Q50'));
      expect(screen.queryByTestId('fidelity-point-error-M-old')).toBeNull();
      expect((screen.getByTestId('fidelity-save') as HTMLButtonElement).disabled).toBe(false);
    });

    it('shows the voice-over note only with a point and voice-over off', async () => {
      fetchMock.mockResolvedValue({ ok: true, json: async () => withPoints() });
      renderPanel({ voiceoverAllowed: false });
      expect((await screen.findByTestId('fidelity-voiceover-note')).textContent).toBe(t('rc3_fidelity_voiceover_note'));
      cleanup();
      renderPanel({ voiceoverAllowed: true });
      await screen.findByTestId('fidelity-point-text-M-old');
      expect(screen.queryByTestId('fidelity-voiceover-note')).toBeNull();
      cleanup();
      fetchMock.mockResolvedValue({ ok: true, json: async () => GET });
      renderPanel({ voiceoverAllowed: false });
      await screen.findByTestId('fidelity-panel');
      expect(screen.queryByTestId('fidelity-voiceover-note')).toBeNull();
    });

    it('warns about each made-up spoken line, as advice that blocks nothing', async () => {
      fetchMock.mockResolvedValueOnce({
        ok: true,
        json: async () => withPoints({ madeUpLines: [{ beat_id: 'B7', text: '우리 중에 배신자가 있어요.' }] }),
      });
      renderPanel();
      const warning = await screen.findByTestId('fidelity-made-up');
      expect(warning.textContent).toContain(interpolate(t('rc3_fidelity_madeup_title'), { n: '1' }));
      expect(warning.textContent).toContain('B7');
      expect(warning.textContent).toContain('우리 중에 배신자가 있어요.');
      expect((screen.getByTestId('fidelity-save') as HTMLButtonElement).disabled).toBe(false);
    });

    const MADE_UP = { madeUpLines: [{ beat_id: 'B7', text: '우리 중에 배신자가 있어요.' }] };
    /** Answers like the server: the warning follows the points saved now (R12). */
    const statefulServer = (initial: Array<typeof POINT>) => {
      let saved = initial;
      fetchMock.mockImplementation(async (_url: string, init?: { method?: string; body: string }) => {
        if (init?.method === 'PUT') {
          saved = JSON.parse(init.body).requiredMoments;
          return { ok: true, json: async () => ({ contract: { version: 4 } }) };
        }
        const now = saved;
        return {
          ok: true,
          json: async () => ({ ...GET, contract: { ...GET.contract, requiredMoments: now }, ...(now.length ? MADE_UP : {}) }),
        };
      });
    };
    const panel = (props = {}) => (
      <LanguageProvider>
        <FidelityContractPanel projectId="p1" partIndex={0} runId="run-1" editorName="PD" scriptDigest="d1" {...props} />
      </LanguageProvider>
    );

    it('says on the Script step, before the form is opened, that there are made-up lines', async () => {
      statefulServer([POINT]);
      render(panel({ presentation: 'dialog' }));
      expect((await screen.findByTestId('fidelity-made-up-summary')).textContent).toBe(
        interpolate(t('rc3_fidelity_madeup_title'), { n: '1' })
      );
      expect(screen.queryByTestId('fidelity-made-up')).toBeNull();
    });

    it('hides the warning once the last point is removed and saved, and shows it once one is added', async () => {
      statefulServer([POINT]);
      render(panel());
      await screen.findByTestId('fidelity-made-up');
      fireEvent.click(screen.getByTestId('fidelity-point-remove-M-old'));
      fireEvent.click(screen.getByTestId('fidelity-save'));
      await waitFor(() => expect(screen.queryByTestId('fidelity-made-up')).toBeNull());
      fireEvent.click(screen.getByTestId('fidelity-moment-M-P0003-1'));
      fireEvent.click(screen.getByTestId('fidelity-save'));
      await screen.findByTestId('fidelity-made-up');
    });

    it('keeps unsaved changes when the script changes, and takes the new run\'s points when the run does', async () => {
      statefulServer([POINT]);
      const view = render(panel());
      const value = () => (screen.getByTestId('fidelity-point-text-M-old') as HTMLTextAreaElement).value;
      fireEvent.change(await screen.findByTestId('fidelity-point-text-M-old'), { target: { value: '쓰는 중' } });
      view.rerender(panel({ scriptDigest: 'd2' }));
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
      await act(async () => undefined);
      expect(value()).toBe('쓰는 중');
      view.rerender(panel({ scriptDigest: 'd2', runId: 'run-2' }));
      await waitFor(() => expect(value()).toBe(POINT.description));
    });

    it('keeps what is typed while a save is under way', async () => {
      statefulServer([POINT]);
      render(panel());
      fireEvent.change(await screen.findByTestId('fidelity-point-text-M-old'), { target: { value: '첫 번째' } });
      fireEvent.click(screen.getByTestId('fidelity-save'));
      fireEvent.change(screen.getByTestId('fidelity-point-text-M-old'), { target: { value: '두 번째' } });
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
      await act(async () => undefined);
      expect((screen.getByTestId('fidelity-point-text-M-old') as HTMLTextAreaElement).value).toBe('두 번째');
    });
  });
});

