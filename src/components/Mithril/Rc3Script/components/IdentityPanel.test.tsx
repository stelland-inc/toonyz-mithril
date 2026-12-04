// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { UseRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel } from './IdentityPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

function identity(list: Rc3IdentityList | null): UseRc3Identity {
  return {
    list,
    listState: list ? 'ready' : 'loading',
    listProject: list ? 'p1' : null,
    lastSaved: null,
    reload: vi.fn(async () => {}),
    busy: [],
    error: null,
    cut: vi.fn(async () => {}),
    decide: vi.fn(async () => {}),
    saveRecord: vi.fn(async () => true),
    forDraw: vi.fn(async () => ({ status: 'unchecked' as const, previous: null })),
  };
}

const LIST: Rc3IdentityList = {
  rows: [
    {
      entityId: 'C_NARIN_CHILD',
      name: 'C_NARIN_CHILD',
      sheetImageRef: 'https://cdn/sheet.png',
      crops: { key: 'k', status: 'auto', crops: { face: 'https://cdn/face.png', body: 'https://cdn/body.png' }, printedText: true },
      usable: true,
      record: null,
    },
  ],
  records: {},
  findings: [{ entityId: 'C_NARIN_CHILD', inheritsFrom: 'C_NARIN', code: 'VARIANT_HAIR_COLOUR', detail: 'black → brown' }],
};

const others = [{ id: 'C_NARIN', label: 'Narin' }];

function renderPanel(id: UseRc3Identity, drawn = true) {
  return render(
    <LanguageProvider>
      <IdentityPanel entityId="C_NARIN_CHILD" drawn={drawn} others={others} identity={id} />
    </LanguageProvider>
  );
}

describe('IdentityPanel (audit P1.3)', () => {
  it('shows the crops, their status and the variant finding, and approves', () => {
    const id = identity(LIST);
    renderPanel(id);
    expect(screen.getAllByRole('img').map((img) => img.getAttribute('src'))).toEqual(['https://cdn/face.png', 'https://cdn/body.png']);
    expect(screen.getByTestId('identity-status-C_NARIN_CHILD').textContent).toBe(t('rc3_identity_status_auto'));
    expect(screen.getByText(t('rc3_identity_printed_text'))).toBeTruthy();
    // Step 3 raw-ID follow-up (E3, owner decision Q5): the backend's colour values in the page's words.
    expect(screen.getByTestId('identity-finding-C_NARIN_CHILD').textContent).toBe(
      interpolate(t('rc3_identity_variant_hair'), { detail: `${t('rc3_identity_colour_black')} → ${t('rc3_identity_colour_brown')}` })
    );
    fireEvent.click(screen.getByText(t('rc3_identity_approve')));
    expect(id.decide).toHaveBeenCalledWith('C_NARIN_CHILD', 'approved');
  });

  it('saves the hidden face and the variant link with its age note', () => {
    const id = identity(LIST);
    renderPanel(id);
    const save = screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-face-hidden-C_NARIN_CHILD'));
    expect(screen.getByRole('option', { name: 'Narin · C_NARIN' })).toBeTruthy();
    fireEvent.change(screen.getByTestId('identity-variant-C_NARIN_CHILD'), { target: { value: 'C_NARIN' } });
    fireEvent.change(screen.getByTestId('identity-age-C_NARIN_CHILD'), { target: { value: 'aged about 8' } });
    fireEvent.click(save);
    expect(id.saveRecord).toHaveBeenCalledWith(
      'C_NARIN_CHILD',
      { inheritsFrom: 'C_NARIN', ageNote: 'aged about 8', constraints: [{ kind: 'face_hidden' }] },
      0,
      expect.any(Function),
      expect.any(Function)
    );
  });

  it('offers to cut crops for a drawn sheet that has none, and nothing before the sheet is drawn', () => {
    const empty: Rc3IdentityList = { ...LIST, rows: [{ ...LIST.rows[0], crops: null, usable: false }], findings: [] };
    const id = identity(empty);
    renderPanel(id);
    fireEvent.click(screen.getByText(t('rc3_identity_cut')));
    expect(id.cut).toHaveBeenCalledWith('C_NARIN_CHILD');
    cleanup();
    renderPanel(identity(empty), false);
    expect(screen.queryByText(t('rc3_identity_cut'))).toBeNull();
    expect(screen.getByTestId('identity-face-hidden-C_NARIN_CHILD')).toBeTruthy();
  });

  it('renders nothing until the list is loaded', () => {
    renderPanel(identity(null));
    expect(screen.queryByTestId('identity-C_NARIN_CHILD')).toBeNull();
  });
});

describe('IdentityPanel: the story says the face is hidden (S3-004b CP4.3, owner decision O-12)', () => {
  const renderWith = (id: UseRc3Identity, faceHiddenInStory?: boolean) =>
    render(
      <LanguageProvider>
        <IdentityPanel entityId="C_NARIN_CHILD" drawn others={others} identity={id} faceHiddenInStory={faceHiddenInStory} />
      </LanguageProvider>
    );
  const box = () => screen.getByTestId('identity-face-hidden-C_NARIN_CHILD') as HTMLInputElement;

  it('suggests the box, and pressing it only ticks the box in the form: nothing is saved until the PD saves', () => {
    const id = identity(LIST);
    renderWith(id, true);
    const note = screen.getByTestId('identity-face-hidden-suggest-C_NARIN_CHILD');
    expect(note.textContent).toContain(t('rc3_identity_face_hidden_suggest'));
    expect(box().checked).toBe(false);
    fireEvent.click(screen.getByTestId('identity-face-hidden-suggest-tick-C_NARIN_CHILD'));
    expect(box().checked).toBe(true);
    expect(id.saveRecord).not.toHaveBeenCalled();
    // Ticked: the suggestion has done its job and goes; the form is unsaved until the PD saves.
    expect(screen.queryByTestId('identity-face-hidden-suggest-C_NARIN_CHILD')).toBeNull();
    fireEvent.click(screen.getByText(t('rc3_identity_save')));
    // Exactly the record a tick by hand saves (the existing constraint the crops and the keyframes read).
    expect(id.saveRecord).toHaveBeenCalledWith(
      'C_NARIN_CHILD',
      { inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }] },
      0,
      expect.any(Function),
      expect.any(Function)
    );
  });

  it('a tick by hand saves the same record, and the manual box works as before with no suggestion', () => {
    const id = identity(LIST);
    renderWith(id);
    expect(screen.queryByTestId('identity-face-hidden-suggest-C_NARIN_CHILD')).toBeNull();
    fireEvent.click(box());
    fireEvent.click(screen.getByText(t('rc3_identity_save')));
    expect(id.saveRecord).toHaveBeenCalledWith(
      'C_NARIN_CHILD',
      { inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }] },
      0,
      expect.any(Function),
      expect.any(Function)
    );
  });

  it('says nothing once the face is saved as hidden, or while the PD has the box ticked', () => {
    const saved: Rc3IdentityList = {
      ...LIST,
      records: { C_NARIN_CHILD: { inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }] } },
    };
    renderWith(identity(saved), true);
    expect(box().checked).toBe(true);
    expect(screen.queryByTestId('identity-face-hidden-suggest-C_NARIN_CHILD')).toBeNull();
    // The PD unticks a saved box: the saved record still says hidden, so the panel does not argue.
    fireEvent.click(box());
    expect(screen.queryByTestId('identity-face-hidden-suggest-C_NARIN_CHILD')).toBeNull();
  });

  it('the wording, in Korean and English, asks for a save and never says it is already set', () => {
    for (const lang of ['ko', 'en'] as const) {
      expect(translate('rc3_identity_face_hidden_suggest', lang)).toMatch(lang === 'en' ? /Nothing changes until you save/ : /저장하기 전에는 아무것도 바뀌지 않습니다/);
    }
  });
});

describe('IdentityPanel: versions of one person (Step 3 M0, S3-005; fix pass 3: the PD chooses the base)', () => {
  // Realistic: every version of Narin has the glossary name "Narin" as its raw label (as the page passes `others`);
  // only the page's display names tell them apart.
  const othersRaw = [
    { id: 'C_NARIN_PRESENT', label: 'Narin' },
    { id: 'C_NARIN_TEEN', label: 'Narin' },
    { id: 'C_NARIN_CHILD', label: 'Narin' },
  ];
  const names = { C_NARIN_CHILD: 'Narin (child)', C_NARIN_TEEN: 'Narin (teen)', C_NARIN_PRESENT: 'Narin (now)' };
  const ALL = Object.keys(names);
  const hint = (self: string, drawn: string[] = ALL) => ({
    otherVersionIds: ALL.filter((id) => id !== self),
    drawnIds: drawn.filter((id) => id !== self),
    names,
  });
  type Records = Rc3IdentityList['records'];
  const link = (inheritsFrom: string) => ({ inheritsFrom, ageNote: '', constraints: [] });
  const list = (records: Records = {}): Rc3IdentityList => ({ ...LIST, findings: [], records });
  const card = (entityId: string, id: UseRc3Identity, sameEntity?: ReturnType<typeof hint> | null) =>
    render(
      <LanguageProvider>
        <IdentityPanel entityId={entityId} drawn others={othersRaw.filter((o) => o.id !== entityId)} identity={id} sameEntity={sameEntity} />
      </LanguageProvider>
    );
  const block = (entityId: string) => screen.getByTestId(`identity-same-person-${entityId}`).textContent ?? '';
  const linksText = (entityId: string) => screen.queryByTestId(`identity-same-person-links-${entityId}`)?.textContent ?? '';
  const choices = (entityId: string) =>
    screen.queryAllByTestId(new RegExp(`^identity-same-person-use-${entityId}-`)).map((b) => b.getAttribute('data-testid')!.split(`${entityId}-`)[1]);
  const variantHint = (entityId: string) => screen.queryByTestId(`identity-variant-hint-${entityId}`)?.textContent ?? '';

  it('shows nothing without the Step 3 switch', () => {
    card('C_NARIN_PRESENT', identity(list()), undefined);
    expect(screen.queryByTestId('identity-same-person-C_NARIN_PRESENT')).toBeNull();
  });

  it('no saved links: lists the versions and offers every drawn one as a choice, none ranked or suggested', () => {
    card('C_NARIN_PRESENT', identity(list()), hint('C_NARIN_PRESENT'));
    expect(block('C_NARIN_PRESENT')).toContain(
      interpolate(t('rc3_identity_same_person_versions'), { others: 'Narin (child), Narin (teen)' })
    );
    expect(choices('C_NARIN_PRESENT')).toEqual(['C_NARIN_CHILD', 'C_NARIN_TEEN']);
    expect(linksText('C_NARIN_PRESENT')).toBe('');
  });

  it('a version with no sheet is listed, not offered', () => {
    card('C_NARIN_PRESENT', identity(list()), hint('C_NARIN_PRESENT', ['C_NARIN_CHILD']));
    expect(choices('C_NARIN_PRESENT')).toEqual(['C_NARIN_CHILD']);
    expect(block('C_NARIN_PRESENT')).toContain(interpolate(t('rc3_identity_same_person_not_drawn'), { names: 'Narin (teen)' }));
  });

  it('a choice only fills the form and is shown as not saved; only Save links it', () => {
    const id = identity(list());
    card('C_NARIN_PRESENT', id, hint('C_NARIN_PRESENT'));
    const use = screen.getByTestId('identity-same-person-use-C_NARIN_PRESENT-C_NARIN_CHILD');
    expect(use.textContent).toBe(interpolate(t('rc3_identity_same_person_use'), { reference: 'Narin (child)' }));
    fireEvent.click(use);
    expect((screen.getByTestId('identity-variant-C_NARIN_PRESENT') as HTMLSelectElement).value).toBe('C_NARIN_CHILD');
    expect(variantHint('C_NARIN_PRESENT')).toBe(interpolate(t('rc3_identity_variant_hint_unsaved'), { base: 'Narin (child)' }));
    expect(linksText('C_NARIN_PRESENT')).toBe('');
    expect(choices('C_NARIN_PRESENT')).toEqual([]);
    expect(id.saveRecord).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText(t('rc3_identity_save')));
    expect(id.saveRecord).toHaveBeenCalledWith('C_NARIN_PRESENT', { inheritsFrom: 'C_NARIN_CHILD', ageNote: '', constraints: [] }, 0, expect.any(Function), expect.any(Function));
  });

  it('adult saved as linked to the child: the adult says so, offers nothing; the child names the adult', () => {
    const records = { C_NARIN_PRESENT: link('C_NARIN_CHILD') };
    card('C_NARIN_PRESENT', identity(list(records)), hint('C_NARIN_PRESENT'));
    expect(linksText('C_NARIN_PRESENT')).toBe(interpolate(t('rc3_identity_same_person_saved_base'), { base: 'Narin (child)' }));
    expect(choices('C_NARIN_PRESENT')).toEqual([]);
    expect(variantHint('C_NARIN_PRESENT')).toBe(interpolate(t('rc3_identity_variant_hint'), { base: 'Narin (child)' }));
    cleanup();
    card('C_NARIN_CHILD', identity(list(records)), hint('C_NARIN_CHILD'));
    expect(linksText('C_NARIN_CHILD')).toBe(interpolate(t('rc3_identity_same_person_saved_here'), { names: 'Narin (now)' }));
    // The child is the adult's base: it is never offered the adult as its own base (that would be a loop).
    expect(choices('C_NARIN_CHILD')).toEqual(['C_NARIN_TEEN']);
  });

  it('a card whose base is itself linked elsewhere shows both saved links, directly', () => {
    const records = { C_NARIN_PRESENT: link('C_NARIN_TEEN'), C_NARIN_TEEN: link('C_NARIN_CHILD') };
    card('C_NARIN_PRESENT', identity(list(records)), hint('C_NARIN_PRESENT'));
    expect(linksText('C_NARIN_PRESENT')).toBe(
      interpolate(t('rc3_identity_same_person_saved_base'), { base: 'Narin (teen)' }) +
        interpolate(t('rc3_identity_same_person_base_linked'), { base: 'Narin (teen)', next: 'Narin (child)' })
    );
  });

  it('never offers a base that already leads back to this card, directly or through others', () => {
    card('C_NARIN_PRESENT', identity(list({ C_NARIN_TEEN: link('C_NARIN_CHILD'), C_NARIN_CHILD: link('C_NARIN_PRESENT') })), hint('C_NARIN_PRESENT'));
    expect(choices('C_NARIN_PRESENT')).toEqual([]);
    expect(linksText('C_NARIN_PRESENT')).toBe(interpolate(t('rc3_identity_same_person_saved_here'), { names: 'Narin (child)' }));
  });

  it('shows the same saved state after the records reload, and no choice comes back', () => {
    const records = { C_NARIN_PRESENT: link('C_NARIN_CHILD') };
    const view = card('C_NARIN_PRESENT', identity(list(records)), hint('C_NARIN_PRESENT'));
    const before = block('C_NARIN_PRESENT');
    view.rerender(
      <LanguageProvider>
        <IdentityPanel
          entityId="C_NARIN_PRESENT"
          drawn
          others={othersRaw.filter((o) => o.id !== 'C_NARIN_PRESENT')}
          identity={identity(list(JSON.parse(JSON.stringify(records))))}
          sameEntity={hint('C_NARIN_PRESENT')}
        />
      </LanguageProvider>
    );
    expect(block('C_NARIN_PRESENT')).toBe(before);
    expect(choices('C_NARIN_PRESENT')).toEqual([]);
  });

  it('names separate entities that share a display name apart (never merged)', () => {
    const kim = { C_KIM_A: 'Kim · C_KIM_A', C_KIM_A_CHILD: 'Kim · C_KIM_A_CHILD' };
    render(
      <LanguageProvider>
        <IdentityPanel
          entityId="C_KIM_A"
          drawn
          others={[{ id: 'C_KIM_A_CHILD', label: 'Kim' }, { id: 'C_KIM_B', label: 'Kim' }]}
          identity={identity(list())}
          sameEntity={{ otherVersionIds: ['C_KIM_A_CHILD'], drawnIds: ['C_KIM_A_CHILD'], names: kim }}
        />
      </LanguageProvider>
    );
    expect(block('C_KIM_A')).toContain('Kim · C_KIM_A_CHILD');
    expect(block('C_KIM_A')).not.toContain('C_KIM_B');
    expect(choices('C_KIM_A')).toEqual(['C_KIM_A_CHILD']);
  });

  it('no text says a sheet was drawn on another face, or that the next draw is sure to use it', () => {
    for (const lang of ['ko', 'en'] as const) {
      for (const key of [
        'rc3_identity_same_person_versions',
        'rc3_identity_same_person_saved_base',
        'rc3_identity_same_person_base_linked',
        'rc3_identity_same_person_saved_here',
        'rc3_identity_same_person_not_drawn',
        'rc3_identity_same_person_note',
        'rc3_identity_variant_hint',
        'rc3_identity_variant_hint_unsaved',
        'rc3_identity_variant_hint_unlink',
        'rc3_identity_variant_unavailable',
        'rc3_identity_variant_unavailable_unsaved',
        'rc3_identity_variant_loop',
      ] as const) {
        const text = translate(key, lang);
        expect(text).not.toMatch(/is drawn on|was drawn on|그려지고|그려졌|will (use|anchor)|guarante|보장|기준으로 삼/);
      }
    }
    // S3-005 final pass (replaces CP1.3's "when {base}'s picture is available, the next drawing sends it"): the panel
    // never decides whether the base's picture can be sent; it points to the card above, which shows that from the
    // project's identity list, for a saved base on this page's list and for one that is not.
    for (const key of ['rc3_identity_variant_hint', 'rc3_identity_variant_unavailable'] as const) {
      expect(translate(key, 'en')).toContain("Whether {base}'s picture goes with the next drawing is shown above.");
      expect(translate(key, 'ko')).toMatch(/다음 그리기에 \{base\}의 그림이 쓰이는지는 위에 표시됩니다\./);
      expect(translate(key, 'en')).not.toMatch(/does not mean|may not|not use it/);
      expect(translate(key, 'ko')).not.toMatch(/반드시 쓰인다는 뜻은 아닙니다|쓰이지 않을 수 있습니다/);
    }
    // A: a saved base this page's list cannot offer is never said to have no sheet: it may be renamed, or outside this
    // run's cast, with a sheet the project's identity list still has. The saved link stays.
    for (const key of [
      'rc3_identity_variant_unavailable',
      'rc3_identity_variant_unavailable_unsaved',
      'rc3_identity_variant_option_unavailable',
    ] as const) {
      expect(translate(key, 'en')).not.toMatch(/no sheet|has no|without the identity reference/);
      expect(translate(key, 'ko')).not.toMatch(/시트가 없|설정화가 없|보내지 못/);
    }
    expect(translate('rc3_identity_variant_unavailable', 'en')).toContain("isn't one of the drawn characters on this page");
    expect(translate('rc3_identity_variant_unavailable', 'en')).toContain('the saved link stays');
    expect(translate('rc3_identity_variant_unavailable', 'ko')).toMatch(/이 페이지에서 그린 인물이 아니어서/);
    expect(translate('rc3_identity_variant_unavailable', 'ko')).toMatch(/저장된 연결은 그대로/);
  });
});

describe('IdentityPanel: loops and an unavailable base (Step 3 M0, S3-005, fix pass 4)', () => {
  const people = [
    { id: 'C_P', label: 'Pia (now)' },
    { id: 'C_T', label: 'Pia (teen)' },
    { id: 'C_C', label: 'Pia (child)' },
  ];
  type Records = Rc3IdentityList['records'];
  const link = (inheritsFrom: string, ageNote = '') => ({ inheritsFrom, ageNote, constraints: [] });
  const list = (records: Records = {}): Rc3IdentityList => ({ ...LIST, findings: [], records });
  const panel = (entityId: string, id: UseRc3Identity, others = people.filter((o) => o.id !== entityId)) => (
    <LanguageProvider>
      <IdentityPanel entityId={entityId} drawn others={others} identity={id} />
    </LanguageProvider>
  );
  const optionValues = (entityId: string) =>
    Array.from((screen.getByTestId(`identity-variant-${entityId}`) as HTMLSelectElement).options)
      .filter((o) => !o.disabled)
      .map((o) => o.value);
  const select = (entityId: string) => screen.getByTestId(`identity-variant-${entityId}`) as HTMLSelectElement;
  const save = () => screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
  const hintText = (entityId: string) => screen.queryByTestId(`identity-variant-hint-${entityId}`)?.textContent ?? '';

  it('the list never offers a base whose saved links lead back here, directly or through others', () => {
    render(panel('C_P', identity(list({ C_C: link('C_P') }))));
    expect(optionValues('C_P')).toEqual(['', 'C_T']);
    cleanup();
    render(panel('C_P', identity(list({ C_T: link('C_C'), C_C: link('C_P') }))));
    expect(optionValues('C_P')).toEqual(['']);
    cleanup();
    // Unrelated links do not hide anything.
    render(panel('C_P', identity(list({ C_T: link('C_C') }))));
    expect(optionValues('C_P')).toEqual(['', 'C_T', 'C_C']);
  });

  it('a form that becomes a loop after another card saves cannot be saved, and says why', () => {
    const id = identity(list());
    const view = render(panel('C_P', id));
    fireEvent.change(select('C_P'), { target: { value: 'C_T' } });
    expect(save().disabled).toBe(false);
    // Another card saves C_T → C_P; the list reloads and this form's choice now loops.
    view.rerender(panel('C_P', identity(list({ C_T: link('C_P') }))));
    expect(select('C_P').value).toBe('C_T');
    expect(screen.getByTestId('identity-variant-held-C_P').textContent).toBe(
      interpolate(t('rc3_identity_variant_option_loop'), { base: 'Pia (teen) · C_T' })
    );
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_loop'), { base: 'Pia (teen) · C_T' }));
    expect(save().disabled).toBe(true);
    fireEvent.click(save());
    expect(id.saveRecord).not.toHaveBeenCalled();
  });

  it('saved links that already loop load as they are and are never rewritten; other fields can still be saved (fix pass 5)', () => {
    const id = identity(list({ C_P: { ...link('C_C', 'adult'), version: 3 }, C_C: link('C_P') }));
    render(panel('C_P', id));
    expect(select('C_P').value).toBe('C_C');
    expect(screen.getByTestId('identity-variant-held-C_P').textContent).toBe(
      interpolate(t('rc3_identity_variant_option_loop_saved'), { base: 'Pia (child) · C_C' })
    );
    // Said as stored, not as something that "would" happen.
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_loop_saved'), { base: 'Pia (child) · C_C' }));
    expect(id.saveRecord).not.toHaveBeenCalled();
    fireEvent.change(screen.getByTestId('identity-age-C_P'), { target: { value: 'adult, 30' } });
    expect(save().disabled).toBe(false);
    fireEvent.click(save());
    expect(id.saveRecord).toHaveBeenLastCalledWith('C_P', { inheritsFrom: 'C_C', ageNote: 'adult, 30', constraints: [] }, 3, expect.any(Function), expect.any(Function));
    // Removing the link is the PD's own choice.
    fireEvent.change(select('C_P'), { target: { value: '' } });
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_hint_unlink'), { base: 'Pia (child) · C_C' }));
    fireEvent.click(save());
    expect(id.saveRecord).toHaveBeenLastCalledWith('C_P', { inheritsFrom: null, ageNote: 'adult, 30', constraints: [] }, 3, expect.any(Function), expect.any(Function));
  });

  it('a saved base with no sheet on this page is shown as such, never as None beside a "linked" line', () => {
    const id = identity(list({ C_P: link('C_GONE') }));
    render(panel('C_P', id));
    expect(select('C_P').value).toBe('C_GONE');
    expect(screen.getByTestId('identity-variant-held-C_P').textContent).toBe(
      interpolate(t('rc3_identity_variant_option_unavailable'), { base: 'C_GONE' })
    );
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_unavailable'), { base: 'C_GONE' }));
    expect(hintText('C_P')).not.toBe(interpolate(t('rc3_identity_variant_hint'), { base: 'C_GONE' }));
    // The saved link is kept as it is; the other fields can still be saved with it.
    fireEvent.click(screen.getByTestId('identity-face-hidden-C_P'));
    fireEvent.click(save());
    expect(id.saveRecord).toHaveBeenCalledWith('C_P', { inheritsFrom: 'C_GONE', ageNote: '', constraints: [{ kind: 'face_hidden' }] }, 0, expect.any(Function), expect.any(Function));
  });

  it('a base chosen here that loses its sheet before Save cannot be saved', () => {
    const view = render(panel('C_P', identity(list())));
    fireEvent.change(select('C_P'), { target: { value: 'C_T' } });
    view.rerender(panel('C_P', identity(list()), people.filter((o) => o.id === 'C_C')));
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_unavailable_unsaved'), { base: 'C_T' }));
    expect(save().disabled).toBe(true);
  });

  it('words a refused save in plain language', () => {
    for (const [refusal, key] of [
      ['loop', 'rc3_identity_error_loop'],
      ['unknown_base', 'rc3_identity_error_unknown_base'],
      ['changed', 'rc3_identity_error_changed'],
      ['busy', 'rc3_identity_error_busy'],
    ] as const) {
      render(panel('C_P', { ...identity(list()), error: { entityId: 'C_P', message: 'INHERITS_FROM_LOOP', refusal } }));
      expect(screen.getByTestId('identity-error-C_P').textContent).toBe(t(key));
      cleanup();
    }
  });

  it('the "nothing is linked until you save" note shows only while nothing is saved; a saved base is not listed as undrawn', () => {
    const versions = { otherVersionIds: ['C_T', 'C_C'], drawnIds: ['C_C'], names: { C_T: 'Pia (teen)', C_C: 'Pia (child)', C_P: 'Pia (now)' } };
    render(
      <LanguageProvider>
        <IdentityPanel entityId="C_P" drawn others={people.filter((o) => o.id === 'C_C')} identity={identity(list())} sameEntity={versions} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('identity-same-person-C_P').textContent).toContain(t('rc3_identity_same_person_note'));
    cleanup();
    render(
      <LanguageProvider>
        <IdentityPanel
          entityId="C_P"
          drawn
          others={people.filter((o) => o.id === 'C_C')}
          identity={identity(list({ C_P: link('C_T') }))}
          sameEntity={versions}
        />
      </LanguageProvider>
    );
    const block = screen.getByTestId('identity-same-person-C_P').textContent ?? '';
    expect(block).not.toContain(t('rc3_identity_same_person_note'));
    expect(block).not.toContain(t('rc3_identity_same_person_not_drawn').split('{names}')[0] + 'Pia (teen)');
    expect(hintText('C_P')).toBe(interpolate(t('rc3_identity_variant_unavailable'), { base: 'Pia (teen)' }));
  });
});

describe('IdentityPanel: the form is kept apart from what is saved (Step 3 M0, S3-005, fix pass 5)', () => {
  const people = [
    { id: 'C_P', label: 'Pia (now)' },
    { id: 'C_T', label: 'Pia (teen)' },
    { id: 'C_C', label: 'Pia (child)' },
  ];
  type Records = Rc3IdentityList['records'];
  const rec = (inheritsFrom: string | null, ageNote: string, version: number) => ({
    inheritsFrom,
    ageNote,
    constraints: [] as Array<{ kind: 'face_hidden' }>,
    version,
  });
  const list = (records: Records): Rc3IdentityList => ({ ...LIST, findings: [], records });
  const panel = (id: UseRc3Identity) => (
    <LanguageProvider>
      <IdentityPanel entityId="C_P" drawn others={people.filter((o) => o.id !== 'C_P')} identity={id} />
    </LanguageProvider>
  );
  const age = () => screen.getByTestId('identity-age-C_P') as HTMLInputElement;
  const select = () => screen.getByTestId('identity-variant-C_P') as HTMLSelectElement;
  const save = () => screen.getByText(t('rc3_identity_save')) as HTMLButtonElement;
  const hint = () => screen.queryByTestId('identity-variant-hint-C_P')?.textContent ?? '';
  const saved = { C_P: rec('C_T', 'adult', 3) };

  it('the fix pass 4 failure: a failed save and the re-read that follows keep the PD\'s edits', () => {
    const id = identity(list(saved));
    const view = render(panel(id));
    fireEvent.change(age(), { target: { value: 'NEW EDIT' } });
    fireEvent.click(screen.getByTestId('identity-face-hidden-C_P'));
    fireEvent.click(save());
    expect(id.saveRecord).toHaveBeenCalledWith('C_P', { inheritsFrom: 'C_T', ageNote: 'NEW EDIT', constraints: [{ kind: 'face_hidden' }] }, 3, expect.any(Function), expect.any(Function));
    // The save failed (network, 500, a refusal) and the list was read again: the same record, as new arrays.
    view.rerender(panel({ ...identity(list(JSON.parse(JSON.stringify(saved)))), error: { entityId: 'C_P', message: 'Request failed' } }));
    expect(age().value).toBe('NEW EDIT');
    expect((screen.getByTestId('identity-face-hidden-C_P') as HTMLInputElement).checked).toBe(true);
    expect(save().disabled).toBe(false);
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
    expect(screen.getByTestId('identity-error-C_P').textContent).toBe('Request failed');
  });

  it('a successful save updates what is saved and the form follows it (no unsaved mark, no conflict)', () => {
    const view = render(panel(identity(list(saved))));
    fireEvent.change(age(), { target: { value: ' aged 30 ' } });
    expect(screen.queryByText(t('studio_form_unsaved'))).not.toBeNull();
    // The server stored it (trimmed) as version 4.
    view.rerender(panel(identity(list({ C_P: rec('C_T', 'aged 30', 4) }))));
    expect(age().value).toBe('aged 30');
    expect(save().disabled).toBe(true);
    expect(screen.queryByText(t('studio_form_unsaved'))).toBeNull();
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
  });

  it('settings saved elsewhere while editing: the edits stay, the form says so, and only the PD decides', () => {
    const id = identity(list(saved));
    const view = render(panel(id));
    fireEvent.change(age(), { target: { value: 'mine' } });
    view.rerender(panel(id));
    const newer = identity(list({ C_P: rec('C_C', 'from tab 2', 4) }));
    view.rerender(panel(newer));
    expect(age().value).toBe('mine');
    expect(select().value).toBe('C_T');
    const conflict = screen.getByTestId('identity-conflict-C_P').textContent ?? '';
    expect(conflict).toContain('Pia (child) · C_C');
    expect(conflict).toContain('from tab 2');
    // Save would overwrite newer settings with an older form: it waits for the PD's choice.
    expect(save().disabled).toBe(true);
    fireEvent.click(screen.getByTestId('identity-conflict-keep-C_P'));
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
    expect(save().disabled).toBe(false);
    fireEvent.click(save());
    // The form now builds on version 4, so the server can tell this is the PD's decision, not a stale form.
    expect(newer.saveRecord).toHaveBeenCalledWith('C_P', { inheritsFrom: 'C_T', ageNote: 'mine', constraints: [] }, 4, expect.any(Function), expect.any(Function));
    cleanup();
    const again = render(panel(identity(list(saved))));
    fireEvent.change(age(), { target: { value: 'mine' } });
    again.rerender(panel(identity(list({ C_P: rec('C_C', 'from tab 2', 4) }))));
    fireEvent.click(screen.getByTestId('identity-conflict-discard-C_P'));
    expect(age().value).toBe('from tab 2');
    expect(select().value).toBe('C_C');
    expect(save().disabled).toBe(true);
  });

  it('fix pass 6: while the list is not loaded, the form is never compared with an empty placeholder', () => {
    // The PD removes the only saved setting (the link): the form now equals an empty record.
    const view = render(panel(identity(list(saved))));
    fireEvent.change(age(), { target: { value: '' } });
    fireEvent.change(select(), { target: { value: '' } });
    // A hook may still hand the panel no list for a moment (fix pass 5's hook did on every re-read).
    view.rerender(panel({ ...identity(null) }));
    view.rerender(panel(identity(list(JSON.parse(JSON.stringify(saved))))));
    expect(select().value).toBe('');
    // With no base chosen the age field is not shown (as always); the cleared note is part of the kept draft.
    expect(screen.queryByTestId('identity-age-C_P')).toBeNull();
    expect(save().disabled).toBe(false);
  });

  it('with no edits of its own, the form simply shows a newer saved record', () => {
    const view = render(panel(identity(list(saved))));
    view.rerender(panel(identity(list({ C_P: rec('C_C', 'from tab 2', 4) }))));
    expect(age().value).toBe('from tab 2');
    expect(screen.queryByTestId('identity-conflict-C_P')).toBeNull();
  });

  it('a new choice beside a saved link says the saved link stays until Save replaces it (F2)', () => {
    render(panel(identity(list(saved))));
    fireEvent.change(select(), { target: { value: 'C_C' } });
    expect(hint()).toBe(
      interpolate(t('rc3_identity_variant_hint_replace'), { saved: 'Pia (teen) · C_T', base: 'Pia (child) · C_C' })
    );
    // Nothing on the panel says nothing is linked while a link is saved.
    const nothingLinked = translate('rc3_identity_variant_hint_unsaved', 'ko').split('{base}. ')[1];
    expect(screen.getByTestId('identity-C_P').textContent).not.toContain(nothingLinked);
    for (const [lang, stays] of [['en', /stays until you save; saving replaces it/], ['ko', /저장하기 전까지는 .+ 그대로이며, 저장하면/]] as const) {
      expect(translate('rc3_identity_variant_hint_replace', lang)).toMatch(stays);
    }
  });

  it('every saved/unsaved state names the saved link and the choice apart (no contradiction)', () => {
    const states: Array<[string, Records, string | null, string]> = [
      ['nothing saved, nothing chosen', {}, null, ''],
      ['nothing saved, a choice', {}, 'C_T', interpolate(t('rc3_identity_variant_hint_unsaved'), { base: 'Pia (teen) · C_T' })],
      ['saved, unchanged', saved, 'C_T', interpolate(t('rc3_identity_variant_hint'), { base: 'Pia (teen) · C_T' })],
      ['saved, another choice', saved, 'C_C', interpolate(t('rc3_identity_variant_hint_replace'), { saved: 'Pia (teen) · C_T', base: 'Pia (child) · C_C' })],
      ['saved, being removed', saved, '', interpolate(t('rc3_identity_variant_hint_unlink'), { base: 'Pia (teen) · C_T' })],
    ];
    for (const [name, records, choice, expected] of states) {
      render(panel(identity(list(records))));
      if (choice !== null) fireEvent.change(select(), { target: { value: choice } });
      expect(hint(), name).toBe(expected);
      cleanup();
    }
  });
});
