// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/react';

vi.mock('@/contexts/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => key }),
}));

import { TimeFrameBadge } from '../TimeFrameBadge';
import type { AdaptedScene } from '../../../services/firestore/types';

afterEach(cleanup);

const badge = (scene: Pick<AdaptedScene, 'timeFrame' | 'timeLabel'>) =>
  render(<TimeFrameBadge scene={scene} />).container.querySelector('span');

describe('TimeFrameBadge (#942)', () => {
  it('renders nothing for an unmarked or plain present scene', () => {
    expect(badge({})).toBeNull();
    expect(badge({ timeFrame: 'present' })).toBeNull();
    expect(badge({ timeLabel: '   ' })).toBeNull();
  });

  it('prefers the source wording over the frame name', () => {
    const el = badge({ timeFrame: 'earlier', timeLabel: '5 months earlier' });
    expect(el?.textContent).toBe('5 months earlier');
    expect(el?.getAttribute('title')).toBe('story_adaptation_time_frame_title: story_adaptation_time_frame_earlier');
  });

  it('falls back to the frame name without a label', () => {
    expect(badge({ timeFrame: 'dream' })?.textContent).toBe('story_adaptation_time_frame_dream');
  });

  it('shows a label even when the frame is present or missing, as the audit counts it', () => {
    expect(badge({ timeFrame: 'present', timeLabel: 'before that' })?.textContent).toBe('before that');
    expect(badge({ timeLabel: '3 years earlier' })?.textContent).toBe('3 years earlier');
  });
});
