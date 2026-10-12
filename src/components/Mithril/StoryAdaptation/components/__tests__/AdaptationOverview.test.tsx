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
