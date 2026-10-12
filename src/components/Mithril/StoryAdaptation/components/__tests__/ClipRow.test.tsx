// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => (key.endsWith('_callback_target') ? 'S{scene}C{clip} {kind}' : key) }),
}));

import { ClipRow } from '../ClipRow';
import { buildClipPositionMap } from '../../utils/clipCallback';
import type { AdaptedClip, AdaptedScene } from '../../../services/firestore/types';

afterEach(cleanup);

const base = {
  action: 'She draws the dagger',
  emotionalBeat: '',
  atmosphere: '',
  characterEmotions: {},
  charactersFeatured: [],
} as unknown as AdaptedClip;

const target = { ...base, clipUid: 'target' } as AdaptedClip;
const scenes = [{ clips: [target] }, { clips: [] }] as unknown as AdaptedScene[];
const positions = buildClipPositionMap(scenes);

const renderRow = (clip: AdaptedClip) =>
  render(<ClipRow clip={clip} number={1} onChange={() => {}} clipPositions={positions} />);

describe('ClipRow callback line', () => {
  it('shows kind, live target position and change', () => {
    renderRow({
      ...base,
      callback: { kind: 'mirror', change: 'reaction flips', targetClipUid: 'target', targetSceneUid: 's' },
    });
    const line = screen.getByText(/↩/);
    expect(line.textContent).toContain('S1C1 story_adaptation_callback_kind_mirror');
    expect(line.textContent).toContain('— reaction flips');
  });

  it('warns when the target clip no longer exists', () => {
    renderRow({ ...base, callback: { kind: 'echo', targetClipUid: 'gone', targetSceneUid: 's' } });
    const line = screen.getByText(/story_adaptation_callback_missing/);
    expect(line.textContent).not.toContain('—');
  });

  it('keeps the change text on a missing target so the intent is not lost', () => {
    renderRow({
      ...base,
      callback: { kind: 'echo', change: 'the scar returns', targetClipUid: 'gone', targetSceneUid: 's' },
    });
    const line = screen.getByText(/story_adaptation_callback_missing/);
    expect(line.textContent).toContain('— the scar returns');
  });

  it('renders nothing extra without a callback', () => {
    renderRow(base);
    expect(screen.queryByText(/↩/)).toBeNull();
  });
});
