// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ClipJoinLine } from './ClipJoinLine';

vi.mock('@/contexts/LanguageContext', () => ({ useLanguage: () => ({ t: (key: string) => key }) }));
vi.mock('@/lib/i18n', () => ({ interpolate: (text: string, values: Record<string, string>) => `${text} ${Object.values(values).join('')}` }));

const check = { previousShot: 'SH1', previousFrameKey: 'v1', changed: [], error: null };

afterEach(cleanup);

describe('ClipJoinLine (Step 6 story audit)', () => {
  it('names what changed over the cut in plain words', () => {
    render(<ClipJoinLine check={{ ...check, changed: ['hands', 'door'] }} beforeFrameKey="v1" testId="join" />);
    expect(screen.getByTestId('join').textContent).toBe('rc3_video_join_changed rc3_video_join_hands, rc3_video_join_door');
  });

  it('says a good join and one that could not be checked apart', () => {
    const { rerender } = render(<ClipJoinLine check={check} beforeFrameKey="v1" testId="join" />);
    expect(screen.getByTestId('join').textContent).toBe('rc3_video_join_ok');
    rerender(<ClipJoinLine check={{ ...check, error: 'no key' }} beforeFrameKey="v1" testId="join" />);
    expect(screen.getByTestId('join').textContent).toBe('rc3_video_join_not_checked');
  });

  it('shows nothing without a check or when the clip before was made again since', () => {
    const { rerender } = render(<ClipJoinLine check={null} beforeFrameKey="v1" testId="join" />);
    expect(screen.queryByTestId('join')).toBeNull();
    rerender(<ClipJoinLine check={check} beforeFrameKey="v2" testId="join" />);
    expect(screen.queryByTestId('join')).toBeNull();
  });
});
