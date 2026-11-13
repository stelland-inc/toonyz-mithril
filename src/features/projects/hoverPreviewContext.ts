'use client';

import { createContext, useContext, useMemo } from 'react';
import type { ProjectItemProps } from './ProjectItems';

/** What the hover preview needs from a card (shared by the cards and HoverPreview.tsx). */
export type HoverTarget = { rect: DOMRect; props: ProjectItemProps; duration?: number };

export type HoverApi = {
  enter: (element: HTMLElement, props: ProjectItemProps, duration?: number) => void;
  leave: () => void;
};

export const HoverContext = createContext<HoverApi | null>(null);

/** Card side: spread the returned handlers on the card. Inert without a provider or on touch screens. */
export function useHoverPreview(props: ProjectItemProps, duration?: number) {
  const api = useContext(HoverContext);
  return useMemo(
    () =>
      api && !props.selectMode
        ? {
            onMouseEnter: (e: React.MouseEvent<HTMLElement>) => api.enter(e.currentTarget, props, duration),
            onMouseLeave: () => api.leave(),
          }
        : {},
    [api, props, duration],
  );
}

