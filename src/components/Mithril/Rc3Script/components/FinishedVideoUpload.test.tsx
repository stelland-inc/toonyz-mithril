// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3FinishedVideo } from '../../services/firestore/types';

const jobs = vi.hoisted(() => ({ value: [] as unknown[] }));
vi.mock('../../services/firestore/jobQueue', () => ({
  subscribeToRc3FinishedVideoJobs: (_p: string, _d: string, callback: (read: unknown[]) => void) => {
    callback(jobs.value);
    return () => {};
  },
}));

import FinishedVideoUpload from './FinishedVideoUpload';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();
const video = { videoUrl: 'https://cdn/old.mp4' } as Rc3FinishedVideo;
const job = (status: string, more: object = {}) => {
  const at = new Date().toISOString();
  return { id: 'j1', status, progress: 0.4, created_at: at, updated_at: at, ...more };
};

const renderUpload = (current: Rc3FinishedVideo | null = null) =>
  render(
    <LanguageProvider>
      <FinishedVideoUpload projectId="p1" runId="r1" directionId="d1" video={current} />
    </LanguageProvider>
  );
const pick = (name: string, type: string, size = 10) => {
  const file = new File(['x'], name, { type });
  Object.defineProperty(file, 'size', { value: size });
  fireEvent.change(screen.getByTestId('rc3-demo-file'), { target: { files: [file] } });
};
const button = (key: Parameters<typeof translate>[0]) => screen.getByRole('button', { name: t(key) });

beforeEach(() => {
  jobs.value = [];
  fetchMock.mockReset().mockResolvedValue({
    ok: true,
    json: async () => ({ presignedUrl: 'https://signed', s3VideoUrl: 'https://cdn/new.mp4' }),
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('FinishedVideoUpload', () => {
  it.each([
    ['a.mov', 'video/quicktime', 10, 'rc3_demo_wrong_type'],
    ['a.mp4', 'video/mp4', 512 * 1024 * 1024 + 1, 'rc3_demo_too_large'],
  ] as const)('refuses %s before any request', (name, type, size, message) => {
    renderUpload();
    pick(name, type, size);
    expect(screen.getByRole('alert').textContent).toBe(t(message));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('uploads, then submits the uploaded address', async () => {
    renderUpload();
    pick('a.mp4', 'video/mp4');
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({
      projectId: 'p1', runId: 'r1', directionId: 'd1', s3VideoUrl: 'https://cdn/new.mp4',
    });
  });

  it('shows a job still running after a reload, and offers no second upload', () => {
    jobs.value = [job('generating')];
    renderUpload();
    expect(screen.getByRole('progressbar')).toBeTruthy();
    expect((button('rc3_demo_upload') as HTMLButtonElement).disabled).toBe(true);
  });

  it('lets a new upload replace a job left behind', () => {
    const old = new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString();
    jobs.value = [job('generating', { created_at: old, updated_at: old })];
    renderUpload();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect((button('rc3_demo_upload') as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows a failed job's message and keeps the earlier video", () => {
    jobs.value = [job('failed', { error_message: 'Too short.' })];
    renderUpload(video);
    expect(screen.getByRole('alert').textContent).toBe('Too short.');
    expect(document.querySelector('video')?.getAttribute('src')).toBe(video.videoUrl);
    expect(screen.getByText(t('rc3_demo_uploaded_label'))).toBeTruthy();
  });

  it('asks before replacing a video', async () => {
    renderUpload(video);
    pick('b.mp4', 'video/mp4');
    expect(await screen.findByRole('alertdialog')).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole('button', { name: t('rc3_demo_replace') }).at(-1)!);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
  });
});
