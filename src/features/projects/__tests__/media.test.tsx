// @vitest-environment jsdom
/**
 * Preview sound: on by default; when the browser refuses audible autoplay the video plays
 * muted, and sound comes back on by itself at the first interaction. The sound button is
 * the person's own choice and wins.
 */
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { formatDuration, playPreview, setPreviewMuted, usePreviewMuted } from '../media';

function Probe() {
  return <span data-testid="muted">{String(usePreviewMuted())}</span>;
}

const fakeVideo = (play: () => Promise<void>) => ({ muted: false, play: vi.fn(play) }) as unknown as HTMLVideoElement;
const notAllowed = () => Promise.reject(Object.assign(new Error('blocked'), { name: 'NotAllowedError' }));

afterEach(() => {
  cleanup();
  act(() => setPreviewMuted(false));
});

describe('preview sound', () => {
  it('plays with sound when the browser allows it', async () => {
    render(<Probe />);
    const video = fakeVideo(() => Promise.resolve());
    await expect(playPreview(video)).resolves.toBe(true);
    expect(video.muted).toBe(false);
    expect(screen.getByTestId('muted').textContent).toBe('false');
  });

  it('falls back to muted when sound is refused, and turns sound on at the first interaction', async () => {
    render(<Probe />);
    let calls = 0;
    const video = fakeVideo(() => (calls++ === 0 ? notAllowed() : Promise.resolve()));
    await act(async () => {
      await expect(playPreview(video)).resolves.toBe(true);
    });
    expect(video.muted).toBe(true);
    expect(screen.getByTestId('muted').textContent).toBe('true');

    act(() => {
      fireEvent.pointerDown(window);
    });
    expect(screen.getByTestId('muted').textContent).toBe('false');
  });

  it('keeps sound off once the person mutes it', async () => {
    render(<Probe />);
    act(() => setPreviewMuted(true));
    const video = fakeVideo(() => Promise.resolve());
    await playPreview(video);
    expect(video.muted).toBe(true);
    act(() => {
      fireEvent.pointerDown(window);
    });
    expect(screen.getByTestId('muted').textContent).toBe('true');
  });

  it('formats lengths', () => {
    expect(formatDuration(75)).toBe('1:15');
    expect(formatDuration(3725)).toBe('1:02:05');
    expect(formatDuration(undefined)).toBe('');
  });
});
