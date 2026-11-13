/**
 * W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order and each scene's
 * timeline. Mirrors the backend `RC3_STORY_TIMELINE_ENABLED`; off by default. Every write goes
 * through the backend.
 */
export function isRc3StoryTimelineEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED === 'true';
}

export const RC3_TIMELINES = ['main', 'flashback', 'dream', 'imagined', 'alternate'] as const;
export type Rc3Timeline = (typeof RC3_TIMELINES)[number];

export interface Rc3EpisodeEntry {
  projectId: string;
  name: string;
  predecessorId: string | null;
  /** Null when neither the PD nor the predecessor links place it. */
  order: number | null;
  source: 'pd' | 'chain' | null;
}

export type Rc3EpisodeProblemCode = 'SEVERAL_STARTS' | 'FORK' | 'DUPLICATE_ORDER' | 'CYCLE' | 'NOT_ORDERED';

export interface Rc3EpisodeProblem {
  code: Rc3EpisodeProblemCode;
  projectIds: string[];
  message: string;
}

export interface Rc3EpisodeOrder {
  seriesId: string;
  /** Numbered episodes first, then the unplaced ones by name. */
  episodes: Rc3EpisodeEntry[];
  problems: Rc3EpisodeProblem[];
}

export type Rc3WorldAction = 'episodes' | 'order' | 'timeline';

export interface Rc3WorldBody {
  projectId: string;
  order?: string[];
  runId?: string;
  sceneId?: string;
  /** null clears the PD's override. */
  timeline?: Rc3Timeline | null;
}

/** A refused action: `code` is the backend's reason (e.g. `no_series`). */
export class Rc3WorldError extends Error {
  constructor(
    message: string,
    readonly code: string | null
  ) {
    super(message);
  }
}

export async function callRc3World<T = Record<string, unknown>>(action: Rc3WorldAction, body: Rc3WorldBody): Promise<T> {
  const response = await fetch('/api/rc3-world/orchestrator', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, ...body }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Rc3WorldError(data.error || `Story world ${action} failed`, data.code ?? null);
  }
  return data as T;
}
