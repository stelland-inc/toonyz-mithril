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
