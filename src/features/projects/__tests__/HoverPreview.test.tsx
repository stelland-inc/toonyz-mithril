// @vitest-environment jsdom
/**
 * Hover preview timing: it opens only after the pointer rests on a card for a moment,
 * closes as soon as the pointer leaves, and never opens while the page is scrolling.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { HoverPreviewProvider } from '../HoverPreview';
import { useHoverPreview } from '../hoverPreviewContext';
import type { ProjectItemProps } from '../ProjectItems';

vi.hoisted(() => {
  // A mouse: the preview only exists where hovering is possible.
  window.matchMedia = ((query: string) => ({
    matches: query.includes('hover: hover'),
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
});

const t = (key: TranslationKey) => translate(key, 'en');
const props: ProjectItemProps = {
  project: { id: 'p1', name: 'Preview Me', projectType: 'text-to-video', currentStage: 3, ownerId: 'u1' } as ProjectMetadata,
  category: 'novel-to-video',
  t,
  language: 'en',
  selectMode: false,
  selected: false,
  busy: null,
  onOpen: vi.fn(),
  onToggleSelect: vi.fn(),
  onWatch: vi.fn(),
  onSettings: vi.fn(),
  onCopy: vi.fn(),
  onDelete: vi.fn(),
};

let cardProps: ProjectItemProps = props;

function Card() {
  const hover = useHoverPreview(cardProps);
  return (
    <div data-testid="card" {...hover}>
      card
    </div>
  );
}

const preview = () => document.querySelector('.fixed.z-\\[80\\]');

beforeEach(() => {
  // Only the hover timers are faked; animation frames stay real so exits can finish.
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  // jsdom lays nothing out: give the card a real size to grow from.
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
    x: 100, y: 300, left: 100, top: 300, width: 280, height: 157.5, right: 380, bottom: 457.5, toJSON: () => ({}),
  } as DOMRect);
  render(
    <HoverPreviewProvider>
      <Card />
    </HoverPreviewProvider>,
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  cardProps = props;
});

describe('HoverPreview', () => {
  it('opens after the pointer rests on a card, not before', () => {
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(250));
    expect(preview()).toBeNull();
    act(() => vi.advanceTimersByTime(200));
    expect(preview()).not.toBeNull();
  });

  it('leaving before it opens cancels it', () => {
    const card = screen.getByTestId('card');
    fireEvent.mouseEnter(card);
    act(() => vi.advanceTimersByTime(200));
    fireEvent.mouseLeave(card);
    act(() => vi.advanceTimersByTime(1000));
    expect(preview()).toBeNull();
  });

  it('closes as soon as the pointer leaves it', async () => {
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(450));
    fireEvent.mouseLeave(preview()!);
    act(() => vi.advanceTimersByTime(0));
    // The short exit animation runs on real frames.
    vi.useRealTimers();
    await waitFor(() => expect(preview()).toBeNull(), { timeout: 400 });
  });

  it('does not open while the page is scrolling', () => {
    fireEvent.scroll(window);
    expect('scrolling' in document.documentElement.dataset).toBe(true);
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(1000));
    expect(preview()).toBeNull();
    expect('scrolling' in document.documentElement.dataset).toBe(false);
  });

  it('scrolling closes an open preview', async () => {
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(450));
    expect(preview()).not.toBeNull();
    fireEvent.scroll(window);
    vi.useRealTimers();
    await waitFor(() => expect(preview()).toBeNull(), { timeout: 400 });
  });
});

describe('HoverPreview — delete is unavailable (D-4)', () => {
  it('shows Delete disabled, with the reason, and never calls it', () => {
    cleanup();
    const onDelete = vi.fn();
    cardProps = { ...props, onDelete, deleteUnavailable: true };
    render(
      <HoverPreviewProvider>
        <Card />
      </HoverPreviewProvider>,
    );
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(450));
    const button = screen.getByTitle(t('mithril_projects_delete_unavailable')) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(screen.queryByTitle(t('mithril_projects_action_delete'))).toBeNull();
    fireEvent.click(button);
    expect(onDelete).not.toHaveBeenCalled();
  });

  it('keeps Delete as before when it is available', () => {
    fireEvent.mouseEnter(screen.getByTestId('card'));
    act(() => vi.advanceTimersByTime(450));
    expect((screen.getByTitle(t('mithril_projects_action_delete')) as HTMLButtonElement).disabled).toBe(false);
  });
});
