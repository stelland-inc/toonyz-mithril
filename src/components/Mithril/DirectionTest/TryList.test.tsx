// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import type { JobQueueDocument } from '../services/firestore/jobQueue';

let push: (jobs: JobQueueDocument[]) => void = () => {};
let stop: () => void = () => {};
const subscribe = vi.fn((_uid: string | null, cb: (jobs: JobQueueDocument[]) => void, onError?: () => void) => {
  push = cb;
  stop = onError ?? (() => {});
  return () => {};
});
vi.mock('../services/firestore/directionTest', () => ({
  subscribeToDirectionTestJobs: (uid: string | null, cb: (jobs: JobQueueDocument[]) => void, onError?: () => void) =>
    subscribe(uid, cb, onError),
}));

import TryList from './TryList';

const job = (over: Partial<JobQueueDocument>): JobQueueDocument =>
  ({
    id: 'j1',
    project_id: 'direction-test',
    prompt: 'a prompt',
    duration: 5,
    aspect_ratio: '16:9',
    status: 'pending',
    created_at: '2026-12-18T00:00:00Z',
    user_id: 'u1',
    ...over,
  }) as JobQueueDocument;

afterEach(() => cleanup());

describe('TryList', () => {
  it('shows a try live and plays the clip once video_url arrives', () => {
    render(
      <LanguageProvider>
        <TryList userId="u1" isAdmin={false} />
      </LanguageProvider>
    );
    expect(subscribe).toHaveBeenLastCalledWith('u1', expect.any(Function), expect.any(Function));
    act(() => push([job({})]));
    expect(screen.getAllByTestId('direction-test-try')).toHaveLength(1);
    expect(screen.queryByTestId('try-video')).toBeNull();
    expect(screen.getByTestId('try-generating')).toBeTruthy();
    act(() => push([job({ status: 'completed', video_url: 'https://cdn/v.mp4' })]));
    expect(screen.getByTestId('try-video').getAttribute('src')).toBe('https://cdn/v.mp4');
    expect(screen.queryByTestId('try-generating')).toBeNull();
  });

  it('shows the error of a failed try, or a fallback when it has none', () => {
    render(
      <LanguageProvider>
        <TryList userId="u1" isAdmin={false} />
      </LanguageProvider>
    );
    act(() => push([job({ status: 'failed', error_message: 'provider said no' })]));
    expect(screen.getByTestId('try-error').textContent).toContain('provider said no');
    expect(screen.queryByTestId('try-generating')).toBeNull();
    act(() => push([job({ status: 'failed', error_message: undefined })]));
    expect(screen.getByTestId('try-error').textContent).not.toBe('');
  });

  it('says so when the live list stops', () => {
    render(
      <LanguageProvider>
        <TryList userId="u1" isAdmin={false} />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('try-list-stopped')).toBeNull();
    act(() => stop());
    expect(screen.getByTestId('try-list-stopped')).toBeTruthy();
  });

  it('subscribes without a user filter for an admin and names other authors', () => {
    render(
      <LanguageProvider>
        <TryList userId="admin1" isAdmin />
      </LanguageProvider>
    );
    expect(subscribe).toHaveBeenLastCalledWith(null, expect.any(Function), expect.any(Function));
    act(() => push([job({ user_id: 'other' })]));
    expect(screen.getByTestId('direction-test-try').textContent).toContain('other');
  });
});
