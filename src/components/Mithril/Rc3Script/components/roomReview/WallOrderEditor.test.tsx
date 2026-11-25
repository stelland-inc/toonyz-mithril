// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3BibleVersion } from '@/lib/rc3/rc3Bible';
import { useLayoutEditor, type LayoutEditor } from '../../hooks/useLayoutEditor';
import { WallOrderEditor } from './WallOrderEditor';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const V2: Rc3BibleVersion = {
  version: 2,
  objects: [
    { objectId: 'obj_window', name: 'window', category: 'structural', permanence: 'fixed', against: 'N', order: 1, continuityEssential: true },
    { objectId: 'obj_desk', name: 'desk', category: 'furniture', permanence: 'movable', against: 'N', order: 2, continuityEssential: true },
    { objectId: 'obj_door', name: 'door', category: 'structural', permanence: 'fixed', against: 'N', order: 3, continuityEssential: true },
  ],
  zones: [{ zoneId: 'z_door', anchors: ['obj_door'] }],
};

let latest: LayoutEditor | null = null;
let setBase: (v: Rc3BibleVersion) => void = () => {};

function Harness({ initial }: { initial: Rc3BibleVersion }) {
  const [base, set] = useState<Rc3BibleVersion>(initial);
  setBase = set;
  const editor = useLayoutEditor(base);
  latest = editor;
  return <WallOrderEditor editor={editor} />;
}

function renderEditor(initial = V2) {
  return render(
    <LanguageProvider>
      <Harness initial={initial} />
    </LanguageProvider>
  );
}

const slotNames = (slot: string) =>
  Array.from(screen.getByTestId(`editor-slot-${slot}`).querySelectorAll('[data-testid^="editor-object-"]')).map((el) =>
    el.getAttribute('data-testid')!.replace('editor-object-', '')
  );

afterEach(() => {
  cleanup();
  latest = null;
});

describe('WallOrderEditor (RC4 E2-4)', () => {
  it('lists objects by wall in order, with move buttons disabled at the ends', () => {
    renderEditor();
    expect(slotNames('N')).toEqual(['obj_window', 'obj_desk', 'obj_door']);
    expect((screen.getByLabelText(interpolate(t('rc3_bible_layout_move_up'), { name: 'window' })) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByLabelText(interpolate(t('rc3_bible_layout_move_down'), { name: 'door' })) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('layout-preview').textContent).toBe(t('rc3_bible_layout_no_changes'));
  });

  it('reorders with the keyboard-friendly buttons and previews the change', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_move_up'), { name: 'desk' })));
    expect(slotNames('N')).toEqual(['obj_desk', 'obj_window', 'obj_door']);
    expect(latest!.dirty).toBe(true);
    expect(screen.getByTestId('layout-preview').textContent).toContain(t('rc3_bible_layout_change_reordered'));
  });

  it('moves an object to another wall, but an anchored one keeps its wall and cannot be removed', () => {
    renderEditor();
    fireEvent.change(screen.getByLabelText(interpolate(t('rc3_bible_layout_wall_of'), { name: 'desk' })), { target: { value: 'E' } });
    expect(slotNames('E')).toEqual(['obj_desk']);
    expect(slotNames('N')).toEqual(['obj_window', 'obj_door']);
    expect((screen.getByLabelText(interpolate(t('rc3_bible_layout_wall_of'), { name: 'door' })) as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByLabelText(interpolate(t('rc3_bible_layout_remove'), { name: 'door' })) as HTMLButtonElement).disabled).toBe(true);
  });

  it('sets essential and permanence, removes, and adds an object', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    fireEvent.change(screen.getByLabelText(interpolate(t('rc3_bible_layout_permanence_of'), { name: 'desk' })), {
      target: { value: 'fixed' },
    });
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_remove'), { name: 'window' })));
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_add_name')), { target: { value: 'plant' } });
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_add_category')), { target: { value: 'decor' } });
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_add_wall')), { target: { value: 'S' } });
    fireEvent.click(screen.getByText(t('rc3_bible_layout_add')));
    const kinds = latest!.edits.map((c) => `${c.change}`).sort();
    expect(kinds).toEqual(['added', 'essential', 'permanence', 'removed', 'reordered', 'reordered']);
    expect(slotNames('S')).toHaveLength(1);
    expect(latest!.problems).toEqual([]);
  });

  it('keeps unsaved edits when the base version changes, and says so', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_move_up'), { name: 'desk' })));
    act(() => setBase({ ...V2, version: 4 }));
    expect(slotNames('N')).toEqual(['obj_desk', 'obj_window', 'obj_door']); // kept
    expect(screen.getByTestId('layout-rebased').textContent).toBe(interpolate(t('rc3_bible_layout_rebased'), { n: 2, latest: 4 }));
    // E2-4.1: the latest version changed no object, so the save undoes nothing of it.
    expect(screen.getByTestId('layout-no-overwrites').textContent).toBe(interpolate(t('rc3_bible_layout_no_overwrites'), { n: 2 }));
  });

  it('starts again from a new base when nothing was edited', () => {
    renderEditor();
    act(() => setBase({ ...V2, version: 4, objects: V2.objects!.slice(1) }));
    expect(slotNames('N')).toEqual(['obj_desk', 'obj_door']);
    expect(screen.queryByTestId('layout-rebased')).toBeNull();
  });

  it('stacks the walls on small screens and widens on larger ones', () => {
    renderEditor();
    const grid = screen.getByTestId('editor-slot-N').parentElement as HTMLElement;
    expect(grid.className).toContain('grid-cols-1');
    expect(grid.className).toContain('sm:grid-cols-2');
    expect(grid.className).toContain('lg:grid-cols-4');
  });
});

// --- RC4 E2-4.1 ----------------------------------------------------------------------------------------------------

const label = (key: string) => t(key as Parameters<typeof translate>[0]);
const optionLabels = (select: HTMLElement) =>
  Array.from((select as HTMLSelectElement).options).map((o) => `${o.value}=${o.textContent}`);
const withV2 = (version: number, edit: (o: NonNullable<Rc3BibleVersion['objects']>[number]) => object): Rc3BibleVersion => ({
  ...V2,
  version,
  objects: V2.objects!.map((o) => ({ ...o, ...edit(o) })),
});

describe('WallOrderEditor names and labels (RC4 E2-4.1 F1, F3, Q3b)', () => {
  it('names a removed object in the preview, and falls back to its id when it has no name', () => {
    renderEditor({ ...V2, objects: [...V2.objects!, { objectId: 'obj_x', name: '', category: 'prop', permanence: 'temporary', against: 'S', order: 1, continuityEssential: false }] });
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_remove'), { name: 'window' })));
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_remove'), { name: '' }).trim()));
    const preview = screen.getByTestId('layout-preview').textContent ?? '';
    expect(preview).toContain(`window${t('rc3_bible_layout_change_removed')}`);
    expect(preview).not.toContain('obj_window');
    expect(preview).toContain(`obj_x${t('rc3_bible_layout_change_removed')}`);
    expect(latest!.edits.filter((c) => c.change === 'removed').map((c) => c.objectId)).toEqual(['obj_window', 'obj_x']); // ids unchanged
  });

  it('labels permanence and category in Korean, keeps the stored values, and shows an unknown value as it is', () => {
    renderEditor({ ...V2, objects: V2.objects!.map((o) => (o.objectId === 'obj_window' ? { ...o, permanence: 'semi-fixed' } : o)) });
    expect(optionLabels(screen.getByLabelText(interpolate(t('rc3_bible_layout_permanence_of'), { name: 'desk' })))).toEqual([
      `fixed=${label('rc3_bible_permanence_fixed')}`,
      `movable=${label('rc3_bible_permanence_movable')}`,
      `temporary=${label('rc3_bible_permanence_temporary')}`,
    ]);
    expect(optionLabels(screen.getByLabelText(t('rc3_bible_layout_add_category')))).toEqual(
      ['decor', 'fixture', 'functional', 'furniture', 'prop', 'structural', 'unclassified'].map((c) => `${c}=${label(`rc3_bible_category_${c}`)}`)
    );
    expect(screen.getByTestId('editor-object-obj_desk').textContent).toContain(label('rc3_bible_permanence_movable'));
    expect(screen.getByTestId('editor-object-obj_desk').textContent).not.toContain('movable');
    const legacy = screen.getByLabelText(interpolate(t('rc3_bible_layout_permanence_of'), { name: 'window' })) as HTMLSelectElement;
    expect(legacy.value).toBe('semi-fixed');
    expect(optionLabels(legacy)[0]).toBe('semi-fixed=semi-fixed');
    expect(screen.getByTestId('editor-object-obj_window').textContent).toContain('semi-fixed');
    fireEvent.change(screen.getByLabelText(interpolate(t('rc3_bible_layout_permanence_of'), { name: 'desk' })), { target: { value: 'fixed' } });
    expect(objectOf('obj_desk')).toMatchObject({ permanence: 'fixed' }); // the value kept is the stored enum
  });

  it('shows the preview values in words, not raw data', () => {
    renderEditor();
    fireEvent.change(screen.getByLabelText(interpolate(t('rc3_bible_layout_wall_of'), { name: 'desk' })), { target: { value: 'E' } });
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'window' })));
    fireEvent.change(screen.getByLabelText(interpolate(t('rc3_bible_layout_permanence_of'), { name: 'window' })), { target: { value: 'temporary' } });
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_add_name')), { target: { value: 'plant' } });
    fireEvent.change(screen.getByLabelText(t('rc3_bible_layout_add_wall')), { target: { value: 'S' } });
    fireEvent.click(screen.getByText(t('rc3_bible_layout_add')));
    const preview = screen.getByTestId('layout-preview').textContent ?? '';
    expect(preview).toContain(`${t('rc3_bible_layout_wall_n')} → ${t('rc3_bible_layout_wall_e')}`);
    expect(preview).toContain(`${t('rc3_bible_yes')} → ${t('rc3_bible_no')}`);
    expect(preview).toContain(`${label('rc3_bible_permanence_fixed')} → ${label('rc3_bible_permanence_temporary')}`);
    expect(preview).toContain(`- → ${interpolate(t('rc3_bible_layout_place'), { wall: t('rc3_bible_layout_wall_s'), order: 1 })}`);
    expect(preview).toContain('3 → 2'); // the door, renumbered on its wall
    expect(preview).not.toMatch(/against:|true|false/);
  });
});

describe('WallOrderEditor conflict review (RC4 E2-4.1 F2, option A+)', () => {
  it('lists what a save would undo in the latest version, by name', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    act(() => setBase(withV2(4, (o) => (o.objectId === 'obj_window' ? { permanence: 'movable' } : {}))));
    const list = screen.getByTestId('layout-overwrites-list').textContent ?? '';
    expect(list).toContain(`window${t('rc3_bible_layout_change_permanence')}`);
    expect(list).toContain(`${label('rc3_bible_permanence_movable')} → ${label('rc3_bible_permanence_fixed')}`);
    expect(list).not.toContain('desk'); // the owner's own edit is saved, not listed
    expect(latest!.overwrites).toHaveLength(1);
  });

  it('names an object the latest version removed, blocks the save, and clears once it is removed here', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    act(() => setBase({ ...V2, version: 4, objects: V2.objects!.filter((o) => o.objectId !== 'obj_window').map((o) => ({ ...o, order: o.order! - 1 })) }));
    expect(screen.getByTestId('layout-stale').textContent).toContain(interpolate(t('rc3_bible_layout_stale_title'), { n: 4 }));
    expect(screen.getByTestId('layout-stale').textContent).toContain('window');
    expect(screen.getByTestId('editor-stale-obj_window').textContent).toBe(interpolate(t('rc3_bible_layout_stale_chip'), { n: 4 }));
    expect(latest!.problems).toEqual(['stale']);
    expect(screen.getByTestId('layout-problems').textContent).toBe(t('rc3_bible_layout_problem_stale'));
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_remove'), { name: 'window' })));
    expect(screen.queryByTestId('layout-stale')).toBeNull();
    expect(latest!.problems).toEqual([]);
    expect(latest!.dirty).toBe(true); // the desk edit is still there
  });

  it('starts again from the latest version only when asked', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_move_up'), { name: 'desk' })));
    act(() => setBase(withV2(4, (o) => (o.objectId === 'obj_door' ? { permanence: 'movable' } : {}))));
    expect(slotNames('N')).toEqual(['obj_desk', 'obj_window', 'obj_door']); // nothing discarded on its own
    const restart = screen.getByTestId('layout-restart');
    expect(restart.textContent).toBe(interpolate(t('rc3_bible_layout_restart'), { n: 4 }));
    fireEvent.click(restart);
    expect(slotNames('N')).toEqual(['obj_window', 'obj_desk', 'obj_door']);
    expect(screen.queryByTestId('layout-rebase-review')).toBeNull();
    expect(latest!.dirty).toBe(false);
    expect(latest!.objects.find((o) => o.objectId === 'obj_door')?.permanence).toBe('movable');
  });

  it('compares a repeated conflict against the version of the last save attempt, never the first one', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    act(() => latest!.markSent()); // the owner saves on v2 …
    const v4 = withV2(4, (o) => (o.objectId === 'obj_door' ? { permanence: 'movable' } : {}));
    act(() => setBase(v4)); // … and the conflict reload brings v4
    expect(latest!.rebasedFrom).toBe(2);
    expect(latest!.overwrites.map((c) => c.objectId)).toEqual(['obj_door']);
    act(() => latest!.markSent()); // the owner confirms and saves on v4 …
    act(() => setBase({ ...v4, version: 6, objects: v4.objects!.map((o) => (o.objectId === 'obj_window' ? { ...o, permanence: 'movable' } : o)) }));
    // … and the next conflict brings v6: compared with v4, the door (seen and confirmed on v4) is not listed again.
    expect(latest!.rebasedFrom).toBe(4);
    expect(latest!.overwrites.map((c) => c.objectId)).toEqual(['obj_window']);
    expect(screen.getByTestId('layout-rebased').textContent).toBe(interpolate(t('rc3_bible_layout_rebased'), { n: 4, latest: 6 }));
  });

  it('keeps listing an unconfirmed change when a new version arrives without a save attempt', () => {
    renderEditor();
    fireEvent.click(screen.getByLabelText(interpolate(t('rc3_bible_layout_essential_of'), { name: 'desk' })));
    const v4 = withV2(4, (o) => (o.objectId === 'obj_door' ? { permanence: 'movable' } : {}));
    act(() => setBase(v4));
    act(() => setBase({ ...v4, version: 6, objects: v4.objects!.map((o) => (o.objectId === 'obj_window' ? { ...o, permanence: 'movable' } : o)) }));
    expect(latest!.rebasedFrom).toBe(2);
    expect(latest!.overwrites.map((c) => c.objectId)).toEqual(['obj_door', 'obj_window']);
  });
});

function objectOf(objectId: string) {
  return latest!.objects.find((o) => o.objectId === objectId);
}
