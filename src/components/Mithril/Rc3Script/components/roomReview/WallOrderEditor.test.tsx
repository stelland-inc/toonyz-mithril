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
    expect(screen.getByTestId('layout-rebased').textContent).toBe(interpolate(t('rc3_bible_layout_rebased'), { n: 2 }));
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
