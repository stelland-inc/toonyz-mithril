// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- fixtures are story text and sample PD input, not UI strings */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3SceneTextEntry } from '@/lib/rc3/sceneText';
import { SceneTextPanel, sceneTextOptions } from './SceneTextPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const beats = [
  { id: 'S02_B03', text: "쪽지에 '아빠, 오늘은 다리로 가지 마세요'라고 적혀 있다" },
  { id: 'S05_B02', text: "쪽지를 펼치자 '고마워요, 서윤 누나.'라고 적혀 있다" },
];
const items = [
  { id: 'I_PAPER_NOTE', name: '종이쪽지' },
  { id: 'I_PHONE', name: '휴대폰' },
];
const entry = (extra: Partial<Rc3SceneTextEntry> = {}): Rc3SceneTextEntry => ({
  id: 'e1',
  beatId: 'S02_B03',
  itemId: 'I_PAPER_NOTE',
  text: '아빠, 오늘은 다리로 가지 마세요',
  source: 'auto',
  ...extra,
});

const renderPanel = (entries: Rc3SceneTextEntry[], onChange = vi.fn()) => {
  render(
    <LanguageProvider>
      <SceneTextPanel entries={entries} beats={beats} items={items} onChange={onChange} />
    </LanguageProvider>
  );
  return onChange;
};

afterEach(cleanup);

describe('SceneTextPanel', () => {
  it('edits the text on blur and marks the row as the PD\'s', () => {
    const onChange = renderPanel([entry()]);
    const input = screen.getAllByLabelText(t('rc3_scene_text_text_label'))[0];
    fireEvent.change(input, { target: { value: '다리로 가지 마세요' } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(input);
    expect(onChange).toHaveBeenCalledWith([entry({ text: '다리로 가지 마세요', source: 'pd' })]);
  });

  it('does not save when the text is unchanged', () => {
    const onChange = renderPanel([entry()]);
    fireEvent.blur(screen.getAllByLabelText(t('rc3_scene_text_text_label'))[0]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('changes the item', () => {
    const onChange = renderPanel([entry()]);
    fireEvent.change(screen.getAllByLabelText(t('rc3_scene_text_item_label'))[0], {
      target: { value: 'I_PHONE' },
    });
    expect(onChange).toHaveBeenCalledWith([entry({ itemId: 'I_PHONE', source: 'pd' })]);
  });

  it('removes a row', () => {
    const other = entry({ id: 'e2', beatId: 'S05_B02', text: '고마워요, 서윤 누나.' });
    const onChange = renderPanel([entry(), other]);
    fireEvent.click(screen.getAllByText(t('rc3_scene_text_remove'))[0]);
    expect(onChange).toHaveBeenCalledWith([other]);
  });

  it('adds a row only with beat, item and text', () => {
    const onChange = renderPanel([]);
    const add = screen.getByText(t('rc3_scene_text_add')) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(`${t('rc3_scene_text_item_label')} (+)`), {
      target: { value: 'I_PAPER_NOTE' },
    });
    fireEvent.change(screen.getByLabelText(`${t('rc3_scene_text_text_label')} (+)`), {
      target: { value: ' 새 글자 ' },
    });
    fireEvent.change(screen.getByLabelText(t('rc3_scene_text_beat_label')), {
      target: { value: 'S05_B02' },
    });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    expect(onChange).toHaveBeenCalledWith([
      { id: 'pd-1', beatId: 'S05_B02', itemId: 'I_PAPER_NOTE', text: '새 글자', source: 'pd' },
    ]);
  });

  it('shows the hint only when the text is not in its beat', () => {
    renderPanel([entry(), entry({ id: 'e2', text: '다른 글자' })]);
    expect(screen.queryByTestId('rc3-scene-text-hint-e1')).toBeNull();
    expect(screen.getByTestId('rc3-scene-text-hint-e2').textContent).toBe(t('rc3_scene_text_beat_missing'));
  });

  it('shows the empty note for no rows', () => {
    renderPanel([]);
    expect(screen.getByText(t('rc3_scene_text_empty'))).toBeTruthy();
  });
});

describe('sceneTextOptions', () => {
  it('lists beats, and items from the script and from the entries', () => {
    const out = sceneTextOptions({
      script: {
        scenes: [{ beats: [{ beat_id: 'B1', text: 'x', actor_refs: ['I_A'] }, { beat_id: 'B2', text: 'y' }] }],
      },
      sourceItemRefs: undefined,
      sceneText: [entry({ itemId: 'I_Z' })],
    });
    expect(out.beats.map((b) => b.id)).toEqual(['B1', 'B2']);
    expect(out.items.map((i) => i.id)).toEqual(expect.arrayContaining(['I_Z']));
  });
});
