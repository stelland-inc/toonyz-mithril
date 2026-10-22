// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({
    language: 'en',
    t: (key: string) => (key.endsWith('_callback_target') ? 'S{scene}C{clip} {kind}' : key),
  }),
}));
vi.mock('../../../services/firestore/storyboard', () => ({ loadStoryboardPart: vi.fn() }));

import { AdaptationOverview } from '../AdaptationOverview';
import type { AdaptedScene } from '../../../services/firestore/types';

afterEach(cleanup);

const scenes = [
  { sceneTitle: 'Opening', clips: [{ clipUid: 'target', action: 'Her eyes widen in shock' }] },
  {
    sceneTitle: 'Confession',
    clips: [
      {
        clipUid: 'src',
        action: 'His face collapses into despair',
        callback: { kind: 'mirror', change: 'the reaction flips', targetClipUid: 'target', targetSceneUid: 's1' },
      },
    ],
  },
] as unknown as AdaptedScene[];

describe('AdaptationOverview callback line (#929)', () => {
  it('shows the bookend line in the default view once its scene is opened', () => {
    render(<AdaptationOverview scenes={scenes} projectId="p" partIndex={0} hasStoryboard={false} />);

    expect(screen.queryByText(/↩/)).toBeNull(); // scene 2 starts collapsed

    fireEvent.click(screen.getByText('Confession'));

    const line = screen.getByText(/↩/);
    expect(line.textContent).toContain('S1C1 story_adaptation_callback_kind_mirror');
    expect(line.textContent).toContain('— the reaction flips');
  });
});

describe('AdaptationOverview source-order flag (#944)', () => {
  const ordered = [
    { sceneUid: 'h', sceneTitle: 'Hook', clips: [] },
    { sceneUid: 'a', sceneTitle: 'Late', clips: [] },
    { sceneUid: 'b', sceneTitle: 'Early', clips: [] },
    { sceneUid: 'c', sceneTitle: 'Middle', clips: [] },
  ] as unknown as AdaptedScene[];
  const orderLint = {
    scenes: [
      { sceneUid: 'h', sourceStartRatio: 0.9 },
      { sceneUid: 'a', sourceStartRatio: 0.7 },
      { sceneUid: 'b', sourceStartRatio: 0.1 },
      { sceneUid: 'c', sourceStartRatio: 0.4 },
    ],
    displacedSceneUids: ['a'],
    inversions: 2,
    backwardJumps: [],
  };

  it('flags the displaced scene in the default view, never the hook', () => {
    render(<AdaptationOverview scenes={ordered} projectId="p" partIndex={0} hasStoryboard={false} orderLint={orderLint} />);
    expect(screen.getAllByText('story_adaptation_order_displaced')).toHaveLength(1);
    expect(screen.getByRole('status').textContent).toBe('story_adaptation_order_count');
    const badge = screen.getByText('story_adaptation_order_displaced');
    expect(badge.closest('button')?.textContent).toContain('Late');
  });

  it('shows nothing without a lint', () => {
    render(<AdaptationOverview scenes={ordered} projectId="p" partIndex={0} hasStoryboard={false} />);
    expect(screen.queryByText('story_adaptation_order_displaced')).toBeNull();
    expect(screen.queryByRole('status')).toBeNull();
  });
});

describe('AdaptationOverview hook editing (#945)', () => {
  const list = [
    { sceneUid: 'a', sceneTitle: 'First', hookType: 'escalation', directionArchetype: 'duel', clips: [] },
    { sceneUid: 'b', sceneTitle: 'Second', hookType: 'opening_hook', clips: [] },
  ] as unknown as AdaptedScene[];

  it('is read-only without the edit callbacks', () => {
    render(<AdaptationOverview scenes={list} projectId="p" partIndex={0} hasStoryboard={false} />);
    expect(screen.queryByRole('combobox')).toBeNull();
  });

  it('saves a hook type and an archetype through the callbacks', () => {
    const onChangeHookType = vi.fn();
    const onUpdateScene = vi.fn();
    render(
      <AdaptationOverview
        scenes={list}
        projectId="p"
        partIndex={0}
        hasStoryboard={false}
        onChangeHookType={onChangeHookType}
        onUpdateScene={onUpdateScene}
      />,
    );

    fireEvent.change(screen.getAllByLabelText('story_adaptation_hook_select_label')[0], {
      target: { value: 'opening_hook' },
    });
    expect(onChangeHookType).toHaveBeenCalledWith(0, 'opening_hook');

    fireEvent.change(screen.getAllByLabelText('story_adaptation_archetype_select_label')[0], {
      target: { value: 'pursuit' },
    });
    expect(onUpdateScene).toHaveBeenCalledWith(0, { directionArchetype: 'pursuit' });
  });

  it('hints after a move to position 1 and applies the label on click', () => {
    const onChangeHookType = vi.fn();
    render(
      <AdaptationOverview
        scenes={list}
        projectId="p"
        partIndex={0}
        hasStoryboard={false}
        onChangeHookType={onChangeHookType}
        hintSceneUids={new Set(['a', 'b'])}
      />,
    );

    fireEvent.click(screen.getByText('story_adaptation_hint_set_first_action'));
    expect(onChangeHookType).toHaveBeenCalledWith(0, 'opening_hook');

    fireEvent.click(screen.getByText('story_adaptation_hint_unset_first_action'));
    expect(onChangeHookType).toHaveBeenCalledWith(1, 'escalation');
  });

  it('warns when two scenes are opening hooks or the hook is not first', () => {
    const two = [
      { sceneUid: 'a', sceneTitle: 'A', hookType: 'opening_hook', clips: [] },
      { sceneUid: 'b', sceneTitle: 'B', hookType: 'opening_hook', clips: [] },
    ] as unknown as AdaptedScene[];
    const { unmount } = render(<AdaptationOverview scenes={two} projectId="p" partIndex={0} hasStoryboard={false} />);
    expect(screen.getByText('story_adaptation_hook_warn_multiple')).toBeTruthy();
    unmount();

    render(<AdaptationOverview scenes={[list[0], list[1]]} projectId="p" partIndex={0} hasStoryboard={false} />);
    expect(screen.getByText('story_adaptation_hook_warn_not_first')).toBeTruthy();
  });
});

describe('AdaptationOverview place (#970)', () => {
  const placeContext = {
    carriedPlaceId: 'L_SUWAN_YARD',
    carriedFromPart: 0,
    partPlaceIds: ['L_TAESEOB_HOUSE'],
    placeNames: { L_SUWAN_YARD: 'Suwan yard', L_TAESEOB_HOUSE: 'Taeseob house' },
  };
  const placed = [
    { sceneUid: 'a', sceneTitle: 'Text', placeId: 'L_TAESEOB_HOUSE', placeSource: 'text', clips: [] },
    { sceneUid: 'b', sceneTitle: 'Outside', placeId: 'L_GALLERY', placeSource: 'outside', clips: [] },
    { sceneUid: 'c', sceneTitle: 'None', placeId: null, placeSource: 'none', clips: [] },
  ] as unknown as AdaptedScene[];

  it('badges the default view for a place outside the source or missing', () => {
    render(<AdaptationOverview scenes={placed} projectId="p" partIndex={1} hasStoryboard={false} placeContext={placeContext} />);
    expect(screen.getAllByText('story_adaptation_place_outside')).toHaveLength(1);
    expect(screen.getAllByText('story_adaptation_place_none')).toHaveLength(1);
  });

  it('shows no badge on an old draft', () => {
    const old = [{ sceneUid: 'a', sceneTitle: 'Old', clips: [] }] as unknown as AdaptedScene[];
    render(<AdaptationOverview scenes={old} projectId="p" partIndex={1} hasStoryboard={false} placeContext={placeContext} />);
    expect(screen.queryByText('story_adaptation_place_none')).toBeNull();
  });

  it('lets the place be changed beside the header', () => {
    const onUpdateScene = vi.fn();
    render(
      <AdaptationOverview
        scenes={placed}
        projectId="p"
        partIndex={1}
        hasStoryboard={false}
        placeContext={placeContext}
        onUpdateScene={onUpdateScene}
      />,
    );
    fireEvent.change(screen.getAllByLabelText('story_adaptation_place_label')[1], {
      target: { value: 'L_TAESEOB_HOUSE' },
    });
    expect(onUpdateScene).toHaveBeenCalledWith(1, { placeId: 'L_TAESEOB_HOUSE', placeSource: 'text' });
  });
});
