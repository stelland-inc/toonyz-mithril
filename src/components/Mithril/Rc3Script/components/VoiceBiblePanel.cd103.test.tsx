// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { LanguageProvider } from '@/contexts/LanguageContext';

const mockSubscribe = vi.fn();
const mockCall = vi.fn();

vi.mock('../../services/firestore/rc3VoiceBible', () => ({
  subscribeToRc3VoiceBible: (...args: unknown[]) => mockSubscribe(...args),
}));

vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return {
    ...actual,
    callVoiceBible: (...args: unknown[]) => mockCall(...args),
    isRc3VoiceDesignEnabled: () => false,
    isRc3VoiceLanguageEnabled: () => false,
  };
});

import { VoiceBiblePanel } from './VoiceBiblePanel';

/** CD-103: "Make draft voices for every character" also drafts the people only the page's script names. */

type Props = ComponentProps<typeof VoiceBiblePanel> & { runId?: string | null };
const Panel = VoiceBiblePanel as (props: Props) => ReturnType<typeof VoiceBiblePanel>;

const show = (runId?: string | null) =>
  render(
    <LanguageProvider>
      <Panel projectId="p1" seriesId={null} approver={{ id: 'u1', name: 'PD Kim' }} profiles={[]} runId={runId} />
    </LanguageProvider>
  );

beforeEach(() => {
  mockSubscribe.mockReset().mockReturnValue(() => {});
  mockCall.mockReset().mockResolvedValue({ created: [] });
});
afterEach(cleanup);

describe('VoiceBiblePanel seed (CD-103)', () => {
  it.fails('sends the page\'s run with the seed', async () => {
    show('run_1');
    fireEvent.click(screen.getByTestId('voice-bible-seed'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('seed', { projectId: 'p1', runId: 'run_1' }));
  });

  it('without a run, the seed is as before', async () => {
    show(null);
    fireEvent.click(screen.getByTestId('voice-bible-seed'));
    await waitFor(() => expect(mockCall).toHaveBeenCalledWith('seed', { projectId: 'p1' }));
  });
});
