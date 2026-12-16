// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean names and model notes standing in for the backend's findings, not UI copy */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { SourceChecks, visibleSourceChecks } from './SourceChecks';
import { RunDetail } from './RunDetail';
import { toRc3Run } from '../../services/firestore/rc3Runs';
import type { Rc3SourceChecks, Rc3SourceFinding } from '../../services/firestore/types';

afterEach(() => {
  cleanup();
  localStorage.removeItem('language_override');
});

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const finding = (over: Partial<Rc3SourceFinding>): Rc3SourceFinding => ({
  code: 'ENDING_LEFT_OUT',
  severity: 'warn',
  stage: 'script',
  subject: 'E01_010',
  beats: [],
  paragraphs: [],
  detail: {},
  ...over,
});

/** What the runtime run of 2026-11-20 (사방신 1화, run 444b36b9) produces, shortened. */
const runtime: Rc3SourceChecks = {
  version: 1,
  purpose: 'series_regular',
  counts: { warn: 2, info: 2 },
  coverage: { contentParagraphs: 87, citedByBeats: 29, declaredOnly: 17, neither: 41 },
  findings: [
    finding({
      code: 'CHARACTER_IDENTITY_INFERRED',
      stage: 'story',
      subject: 'C_BAEK_EUNHO_PRETEEN',
      beats: ['S01_B01', 'S01_B02'],
      paragraphs: ['P0010', 'P0014'],
      detail: { name: '꿈속의 남자아이', glossaryName: '백은호', namedInNarration: [], namedInDialogue: ['P0082'] },
    }),
    finding({
      paragraphs: ['P0087'],
      detail: {
        eventResult: '나린은 생애 처음으로 학교에 지각할 위기에 처했음을 깨닫는다.',
        declared: [{ operation: 'omit', reason: '미스터리한 여운을 유지한다.' }],
      },
    }),
    finding({ code: 'EVENT_LEFT_OUT', severity: 'info', subject: 'E01_001', paragraphs: ['P0003'] }),
    finding({ code: 'STORY_ID_NOT_IN_GLOSSARY', severity: 'info', stage: 'story', subject: 'L_NEW_DREAM', detail: { name: '꿈속 들판' } }),
  ],
};

const renderChecks = (checks: Rc3SourceChecks | null | undefined, shownIds?: Set<string>) =>
  render(
    <LanguageProvider>
      <SourceChecks checks={checks} shownIds={shownIds} />
    </LanguageProvider>
  );

describe('SourceChecks', () => {
  it('renders nothing without findings', () => {
    renderChecks(undefined);
    renderChecks({ ...runtime, findings: [] });
    expect(screen.queryByTestId('rc3-source-checks')).toBeNull();
  });

  it('lists warnings in plain words with names, not IDs, and folds the notes', () => {
    renderChecks(runtime);
    const boy = screen.getByTestId('rc3-source-check-CHARACTER_IDENTITY_INFERRED');
    expect(boy.textContent).toContain('꿈속의 남자아이');
    expect(boy.textContent).toContain('백은호');
    expect(boy.textContent).not.toContain('C_BAEK_EUNHO_PRETEEN');
    // A beat is placed by scene and line, never by its ID.
    expect(boy.textContent).toContain(interpolate(t('rc3_source_checks_line'), { scene: '1', line: '1' }));
    expect(boy.textContent).not.toContain('S01_B01');

    const ending = screen.getByTestId('rc3-source-check-ENDING_LEFT_OUT');
    expect(ending.textContent).toContain(t('rc3_source_check_ENDING_LEFT_OUT'));
    expect(ending.textContent).toContain('지각할 위기');
    expect(ending.textContent).toContain('미스터리한 여운을 유지한다.');
    expect(ending.textContent).toContain('87');
    expect(ending.textContent).not.toContain('P0087');

    const notes = screen.getByTestId('rc3-source-checks-notes');
    expect(notes.tagName).toBe('DETAILS');
    expect(within(notes).getByTestId('rc3-source-check-EVENT_LEFT_OUT')).toBeTruthy();
  });

  it('does not repeat a new name the new-names list already shows', () => {
    renderChecks(runtime, new Set(['L_NEW_DREAM']));
    expect(screen.queryByTestId('rc3-source-check-STORY_ID_NOT_IN_GLOSSARY')).toBeNull();
  });

  it('shows P2 findings in plain words: a changed line with its source, a writer note, and a folded gender note', () => {
    renderChecks({
      ...runtime,
      findings: [
        finding({
          code: 'DIALOGUE_CHANGED',
          subject: 'S03_B12',
          beats: ['S03_B12'],
          paragraphs: ['P0080'],
          detail: { lines: [{ line: '너, 조만간 위험한 일에 휘말릴 거야.', source: '너, 조만간 엄청난 일에 휘말릴거야.' }] },
        }),
        finding({
          code: 'CHANGE_CONTRADICTED',
          layer: 'integrity',
          subject: 'change:3',
          beats: ['S03_B02'],
          paragraphs: ['P0033'],
          detail: { operation: 'omit', reason: '결말은 생략한다.' },
        }),
        finding({ code: 'GENDER_UNKNOWN', severity: 'info', stage: 'story', subject: 'C_MINJAE_PRESENT', detail: { name: '민재' } }),
      ],
    });
    const changed = screen.getByTestId('rc3-source-check-DIALOGUE_CHANGED');
    expect(changed.textContent).toContain('위험한 일에 휘말릴 거야');
    expect(changed.textContent).toContain('엄청난 일에 휘말릴거야');
    const contradicted = screen.getByTestId('rc3-source-check-CHANGE_CONTRADICTED');
    expect(contradicted.textContent).toContain('결말은 생략한다.');
    expect(contradicted.textContent).not.toContain('P0033');
    const notes = screen.getByTestId('rc3-source-checks-notes');
    expect(within(notes).getByTestId('rc3-source-check-GENDER_UNKNOWN').textContent).toContain('민재');
    expect(within(notes).getByTestId('rc3-source-check-GENDER_UNKNOWN').textContent).not.toContain('C_MINJAE');
  });

  it('never shows candidates', () => {
    renderChecks({
      ...runtime,
      findings: [],
      candidates: [finding({ code: 'ACTOR_UNEVIDENCED', severity: 'info', subject: 'S01_B01', detail: { actor: 'C_X' } })],
      counts: { warn: 0, info: 0, candidate: 1 },
    });
    expect(screen.queryByTestId('rc3-source-checks')).toBeNull();
  });

  it('hides results made for an earlier version of the script behind a note', () => {
    const stamped = { ...runtime, scriptDigest: 'd-before-edit' };
    render(
      <LanguageProvider>
        <SourceChecks checks={stamped} scriptDigest="d-after-edit" />
      </LanguageProvider>
    );
    expect(screen.getByTestId('rc3-source-checks-stale').textContent).toContain(t('rc3_source_checks_stale'));
    expect(screen.queryByTestId('rc3-source-check-CHARACTER_IDENTITY_INFERRED')).toBeNull();
    cleanup();
    render(
      <LanguageProvider>
        <SourceChecks checks={stamped} scriptDigest="d-before-edit" />
      </LanguageProvider>
    );
    expect(screen.getByTestId('rc3-source-check-CHARACTER_IDENTITY_INFERRED')).toBeTruthy();
  });

  it('names beats, scenes, people and events from the script and story reading, never by ID', () => {
    const script = {
      scenes: [
        { scene_id: 'SC_A', beats: [{ beat_id: 'X1' }] },
        { scene_id: 'SC_B', beats: [{ beat_id: 'X2' }, { beat_id: 'X3' }] },
      ],
    };
    const storyPack = { entities: [{ entity_id: 'C_SUA_PRESENT', display_name: '수아' }] };
    render(
      <LanguageProvider>
        <SourceChecks
          script={script}
          storyPack={storyPack}
          checks={{
            ...runtime,
            findings: [
              finding({ code: 'ORDER_CHANGED', subject: 'X3', beats: ['X2', 'X3'], detail: { after: 'X2' } }),
              finding({ code: 'SCENE_PLACE_UNSUPPORTED', subject: 'SC_B', beats: ['X2'], detail: { place: '역 사무실' } }),
              finding({ code: 'SCRIPT_UNKNOWN_ID', subject: 'X1', beats: ['X1'], detail: { ids: ['C_GHOST', 'C_NOBODY'], names: ['유령'] } }),
              finding({ code: 'STORY_DUPLICATE_ID', stage: 'story', subject: 'C_SUA_PRESENT', detail: {} }),
              finding({
                code: 'EVENT_DROPPED',
                subject: 'E9',
                paragraphs: ['P0009'],
                detail: { eventResult: '수아가 편지를 태운다.', linkedBeats: ['X2'] },
              }),
            ],
          }}
        />
      </LanguageProvider>
    );
    const order = screen.getByTestId('rc3-source-check-ORDER_CHANGED').textContent ?? '';
    expect(order).toContain(interpolate(t('rc3_source_checks_line'), { scene: '2', line: '2' }));
    expect(order).toContain(interpolate(t('rc3_source_checks_line'), { scene: '2', line: '1' }));
    const place = screen.getByTestId('rc3-source-check-SCENE_PLACE_UNSUPPORTED').textContent ?? '';
    expect(place).toContain(interpolate(t('rc3_script_edit_scene'), { n: '2' }));
    const unknown = screen.getByTestId('rc3-source-check-SCRIPT_UNKNOWN_ID').textContent ?? '';
    expect(unknown).toContain('유령');
    expect(unknown).toContain(interpolate(t('rc3_source_checks_unnamed'), { n: '1' }));
    expect(screen.getByTestId('rc3-source-check-STORY_DUPLICATE_ID').textContent).toContain('수아');
    const dropped = screen.getByTestId('rc3-source-check-EVENT_DROPPED').textContent ?? '';
    expect(dropped).toContain('수아가 편지를 태운다.');
    expect(dropped).toContain(
      interpolate(t('rc3_source_checks_linked'), { beats: interpolate(t('rc3_source_checks_line'), { scene: '2', line: '1' }) })
    );
    const all = screen.getByTestId('rc3-source-checks').textContent ?? '';
    for (const id of ['X1', 'X2', 'X3', 'SC_B', 'C_GHOST', 'C_SUA_PRESENT', 'E9']) expect(all).not.toContain(id);
  });

  it('words a partial omission and a deferral as such, and says where a story-reading finding is', () => {
    renderChecks({
      ...runtime,
      findings: [
        finding({ code: 'CHANGE_CONTRADICTED', severity: 'info', subject: 'change:1', beats: ['S02_B01'], paragraphs: ['P0141'], detail: { variant: 'partial', reason: '커피 장면 생략' } }),
        finding({ code: 'CHANGE_NOT_APPLIED', severity: 'info', subject: 'change:0', paragraphs: ['P0003'], detail: { variant: 'defer', reason: '다음 화로' } }),
        finding({ code: 'RELATION_UNSUPPORTED', stage: 'story', subject: 'C_SUA_PRESENT', detail: { name: '나린', relation: '형', relationKey: 'older_brother', about: '수아' } }),
      ],
    });
    const notes = screen.getByTestId('rc3-source-checks-notes');
    expect(within(notes).getByTestId('rc3-source-check-CHANGE_CONTRADICTED').textContent).toContain(
      interpolate(t('rc3_source_check_CHANGE_CONTRADICTED_partial'), { paragraphs: interpolate(t('rc3_source_checks_paragraph'), { n: '141' }) })
    );
    expect(within(notes).getByTestId('rc3-source-check-CHANGE_NOT_APPLIED').textContent).toContain('다음 화로');
    const relation = screen.getByTestId('rc3-source-check-RELATION_UNSUPPORTED').textContent ?? '';
    expect(relation).toContain('나린의 형');
    expect(relation).toContain(interpolate(t('rc3_source_checks_in_story'), { about: '수아' }));
  });

  it('says a kinship relation in English words on the English page', async () => {
    localStorage.setItem('language_override', 'en');
    renderChecks({
      ...runtime,
      findings: [finding({ code: 'RELATION_UNSUPPORTED', stage: 'story', subject: 'C_SUA_PRESENT', detail: { name: 'Narin', relation: '형', relationKey: 'older_brother' } })],
    });
    const relation = await screen.findByText((content) => content.includes(translate('rc3_source_checks_kin_older_brother', 'en')));
    expect(relation.textContent).not.toContain('형');
  });

  it('says when some checks could not run', () => {
    renderChecks({ ...runtime, failed: ['gender'] });
    expect(screen.getByTestId('rc3-source-checks-failed').textContent).toContain(
      interpolate(t('rc3_source_checks_failed'), { n: '1' })
    );
  });

  it('skips a code it has no wording for', () => {
    renderChecks({ ...runtime, findings: [finding({ code: 'SOMETHING_NEW' })] });
    expect(screen.queryByTestId('rc3-source-checks')).toBeNull();
  });
});

describe('RunDetail with source checks', () => {
  const views = { story: 'SYNOPSIS', screenplay: 'SCREENPLAY', scriptDigest: 'd1' };

  it('shows them in the checks panel next to a clean verdict, and approval stays offered', () => {
    const run = toRc3Run('run-1', { status: 'ready', views, model: { provider: 'gemini', model: 'm' }, sourceChecks: runtime });
    render(
      <LanguageProvider>
        <RunDetail run={run} partRuns={[run]} onApprove={async () => undefined} glossary={null} />
      </LanguageProvider>
    );
    expect(screen.getByText(t('rc3_script_check_clean'))).toBeTruthy();
    expect(screen.getByTestId('rc3-source-checks')).toBeTruthy();
    expect(screen.getByRole('button', { name: new RegExp(t('rc3_script_approve').slice(0, 2)) })).toBeTruthy();
  });

  it('shows story findings on a blocked run that has no script', () => {
    const story = { ...runtime, coverage: null, findings: [runtime.findings[0]] };
    const run = toRc3Run('run-2', { status: 'blocked', sourceChecks: story });
    render(
      <LanguageProvider>
        <RunDetail run={run} partRuns={[run]} onApprove={async () => undefined} glossary={null} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('rc3-source-check-CHARACTER_IDENTITY_INFERRED')).toBeTruthy();
  });
});

// --- Step 2 UX: the Review summary counts from the same answer, and a finding's line opens in Edit lines ------------------
describe('SourceChecks for the Script step (Step 2 UX)', () => {
  it('visibleSourceChecks: what the list shows, split into warnings and folded notes', () => {
    expect(visibleSourceChecks(null)).toBeNull();
    const shown = visibleSourceChecks(runtime, new Set(['L_NEW_DREAM']));
    expect(shown?.warnings.map((f) => f.code)).toEqual(['CHARACTER_IDENTITY_INFERRED', 'ENDING_LEFT_OUT']);
    expect(shown?.notes.map((f) => f.code)).toEqual(['EVENT_LEFT_OUT']);
    expect(visibleSourceChecks({ ...runtime, scriptDigest: 'old' }, undefined, 'new')?.stale).toBe(true);
  });

  it("offers 'Go to line' for a finding on a script line, only when the page can open it", () => {
    const script = { scenes: [{ scene_id: 'S01', beats: [{ beat_id: 'S01_B01' }, { beat_id: 'S01_B02' }] }] };
    const onGoToBeat = vi.fn();
    render(
      <LanguageProvider>
        <SourceChecks checks={runtime} script={script} onGoToBeat={onGoToBeat} />
      </LanguageProvider>
    );
    const buttons = screen.getAllByTestId('rc3-source-check-go-to-line');
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(onGoToBeat).toHaveBeenCalledWith('S01_B01');
    cleanup();

    renderChecks(runtime);
    expect(screen.queryByTestId('rc3-source-check-go-to-line')).toBeNull();
  });
});

