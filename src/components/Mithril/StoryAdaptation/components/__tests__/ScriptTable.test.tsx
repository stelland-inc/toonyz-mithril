// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ language: 'en', t: (key: string) => key }),
}));

import { ScriptTable } from '../ScriptTable';
import type { AdaptedScene } from '../../../services/firestore/types';

afterEach(cleanup);

const scenes = [
  { sceneUid: 'a', sceneTitle: 'First', hookType: 'escalation', directionArchetype: 'duel', clips: [] },
  { sceneUid: 'b', sceneTitle: 'Second', hookType: 'opening_hook', clips: [] },
] as unknown as AdaptedScene[];

const base = { scenes, openSceneIndex: null, onToggleScene: vi.fn(), onSaveSceneClips: vi.fn() };

describe('ScriptTable hook editing (#945)', () => {
  it('shows no selects without the edit callbacks', () => {
    render(<ScriptTable {...base} />);
    expect(screen.queryByRole('combobox', { name: 'story_adaptation_hook_select_label' })).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'story_adaptation_archetype_select_label' })).toBeNull();
  });

  it('saves the hook type and the archetype patch', () => {
    const onChangeHookType = vi.fn();
    const onUpdateScene = vi.fn();
    render(<ScriptTable {...base} onChangeHookType={onChangeHookType} onUpdateScene={onUpdateScene} />);

    fireEvent.change(screen.getAllByLabelText('story_adaptation_hook_select_label')[0], {
      target: { value: 'opening_hook' },
    });
    expect(onChangeHookType).toHaveBeenCalledWith(0, 'opening_hook');

    fireEvent.change(screen.getAllByLabelText('story_adaptation_archetype_select_label')[0], {
      target: { value: 'impact' },
    });
    expect(onUpdateScene).toHaveBeenCalledWith(0, { directionArchetype: 'impact' });
  });

  it('applies a hint label on click and warns about a misplaced hook', () => {
    const onChangeHookType = vi.fn();
    render(<ScriptTable {...base} onChangeHookType={onChangeHookType} hintSceneUids={new Set(['a'])} />);

    expect(screen.getByText('story_adaptation_hook_warn_not_first')).toBeTruthy();
    fireEvent.click(screen.getByText('story_adaptation_hint_set_first_action'));
    expect(onChangeHookType).toHaveBeenCalledWith(0, 'opening_hook');
  });
});

describe('ScriptTable place (#970)', () => {
  const placeContext = {
    carriedPlaceId: 'L_SUWAN_YARD',
    carriedFromPart: 0,
    partPlaceIds: ['L_TAESEOB_HOUSE'],
    placeNames: { L_SUWAN_YARD: 'Suwan yard', L_TAESEOB_HOUSE: 'Taeseob house' },
  };
  const placed = [
    { sceneUid: 'a', sceneTitle: 'Text', hookType: 'escalation', placeId: 'L_TAESEOB_HOUSE', placeSource: 'text', clips: [] },
    { sceneUid: 'b', sceneTitle: 'Carried', hookType: 'escalation', placeId: 'L_SUWAN_YARD', placeSource: 'carried', clips: [] },
    { sceneUid: 'c', sceneTitle: 'Outside', hookType: 'escalation', placeId: 'L_GALLERY', placeSource: 'outside', clips: [] },
    { sceneUid: 'd', sceneTitle: 'None', hookType: 'escalation', placeId: null, placeSource: 'none', clips: [] },
  ] as unknown as AdaptedScene[];
  const props = { ...base, scenes: placed, placeContext };

  it('badges only the scenes whose place is outside the source or missing', () => {
    render(<ScriptTable {...props} />);
    expect(screen.getAllByText('story_adaptation_place_outside')).toHaveLength(1);
    expect(screen.getAllByText('story_adaptation_place_none')).toHaveLength(1);
  });

  it('shows nothing on an old draft with no place data', () => {
    render(<ScriptTable {...base} placeContext={placeContext} onUpdateScene={vi.fn()} />);
    expect(screen.queryByText('story_adaptation_place_outside')).toBeNull();
    expect(screen.queryByText('story_adaptation_place_none')).toBeNull();
    expect(screen.queryByLabelText('story_adaptation_place_label')).toBeNull();
  });

  it('shows nothing without a place context', () => {
    render(<ScriptTable {...base} scenes={placed} onUpdateScene={vi.fn()} />);
    expect(screen.queryByText('story_adaptation_place_outside')).toBeNull();
    expect(screen.queryByLabelText('story_adaptation_place_label')).toBeNull();
  });

  it('has no select without the edit callback', () => {
    render(<ScriptTable {...props} />);
    expect(screen.queryByLabelText('story_adaptation_place_label')).toBeNull();
  });

  it('saves a pick through the scene patch, and the badge goes once the scene carries it', () => {
    const onUpdateScene = vi.fn();
    const { rerender } = render(<ScriptTable {...props} onUpdateScene={onUpdateScene} />);

    fireEvent.change(screen.getAllByLabelText('story_adaptation_place_label')[2], {
      target: { value: 'L_SUWAN_YARD' },
    });
    expect(onUpdateScene).toHaveBeenCalledWith(2, { placeId: 'L_SUWAN_YARD', placeSource: 'carried' });

    const fixed = placed.map((s, i) =>
      i === 2 ? { ...s, placeId: 'L_SUWAN_YARD', placeSource: 'carried' } : s,
    ) as AdaptedScene[];
    rerender(<ScriptTable {...props} scenes={fixed} onUpdateScene={onUpdateScene} />);
    expect(screen.queryByText('story_adaptation_place_outside')).toBeNull();
    expect(screen.getAllByText('story_adaptation_place_none')).toHaveLength(1);
  });
});
