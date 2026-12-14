/**
 * CC-14 (character consistency audit 2026-12-11): what the Step 3 page tells the writer about what an approval there
 * changes later. Two sources, both read from the server, none guessed here:
 *
 * - the switches that run (`step3Effects` in `/api/rc3-config`, plus `picturePins` and `approvedCrops`), which decide
 *   which plain lines the page shows at all; off, the page is as before;
 * - CC-3's verdict on the Step 4 direction later steps use (`/api/rc4-step3-impact`): up to date, out of date (and which
 *   people changed), or not known, with the approved version of each person the direction was made from.
 */

import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';

/** CC-3's verdict, as the server says it. */
export type Step3ImpactStatus = 'current' | 'changed' | 'unknown';

export interface Step3Impact {
  status: Step3ImpactStatus;
  /** The record keys approved again since the direction was made (only with `changed`). */
  changed: string[];
  /** Each record key the direction was made from, with the approved version it used. */
  used: Record<string, number>;
}

/** The character-identity effects that run here, each true only while its switch is on. */
export interface Step3Effects {
  /** CC-1: drawing uses the picture approved for each look; a shot with a look without one waits. */
  pins: boolean;
  /** CC-2: drawing uses the approved crops (or the whole picture); without either the shot waits. */
  crops: boolean;
  /** CC-3: a direction made before a person was approved again cannot go on. */
  staleness: boolean;
  /** CC-7: the approved gender and life stage choose the voice. */
  voices: boolean;
  /** CC-6: the video plan describes people by their approved look. */
  videoPlanLook: boolean;
  /** CC-11: an age word in picture labels for one person at two ages. */
  labels: boolean;
  /** CC-8: only the people placed in a shot are drawn in it. */
  castIntegrity: boolean;
}

/**
 * CC-14 review M-1: what the page knows about the Step 4 direction later steps use. `reading`: the directions are
 * not read yet (nothing is said); `dropped`: an approved direction exists but later steps leave it out (the script
 * or a design sheet changed after it was made); `none`: no approved direction.
 */
export type Step3DirectionState = 'inUse' | 'none' | 'dropped' | 'reading';

export const NO_EFFECTS: Step3Effects = {
  pins: false, crops: false, staleness: false, voices: false, videoPlanLook: false, labels: false, castIntegrity: false,
};

/**
 * The effects the page may speak of: only with the Step 3 records page on (`step3Records`), and each only when the
 * server says its switch runs. A missing or unreadable config says none.
 */
export function step3EffectsOf(config: Rc3ServerConfig | null | undefined): Step3Effects {
  if (!config?.step3Records) return NO_EFFECTS;
  const said = (config.step3Effects ?? {}) as Partial<Record<keyof Step3Effects, unknown>>;
  const pins = config.picturePins === true;
  return {
    pins,
    crops: pins && config.approvedCrops === true,
    staleness: said.staleness === true,
    voices: said.voices === true,
    videoPlanLook: said.videoPlanLook === true,
    labels: said.labels === true,
    castIntegrity: said.castIntegrity === true,
  };
}

export function anyEffect(effects: Step3Effects): boolean {
  return Object.values(effects).some(Boolean);
}

const ID = /^[A-Za-z0-9_-]{1,128}$/;

/** The backend query for the page's query, or null when a project, a run or a direction is missing or malformed. */
export function step3ImpactBackendQuery(params: URLSearchParams): string | null {
  const project = params.get('projectId');
  const run = params.get('runId');
  const direction = params.get('directionId');
  if (!project || project.length > 128 || !run || !ID.test(run) || !direction || !ID.test(direction)) return null;
  return new URLSearchParams({ project_id: project, run_id: run, direction_id: direction }).toString();
}

/** The server's answer as the page uses it; anything unreadable is "not known", never "up to date". */
export function parseStep3Impact(value: unknown): Step3Impact {
  const v = (value ?? {}) as Record<string, unknown>;
  const status: Step3ImpactStatus = v.status === 'current' || v.status === 'changed' ? v.status : 'unknown';
  const changed =
    status === 'changed' && Array.isArray(v.changed) ? v.changed.filter((k): k is string => typeof k === 'string') : [];
  const used: Record<string, number> = {};
  if (v.used && typeof v.used === 'object' && !Array.isArray(v.used)) {
    for (const [key, version] of Object.entries(v.used as Record<string, unknown>)) {
      if (typeof version === 'number' && Number.isInteger(version) && version >= 1) used[key] = version;
    }
  }
  return { status, changed, used };
}

export class Step3ImpactError extends Error {
  constructor(readonly status: number) {
    super(`status ${status}`);
    this.name = 'Step3ImpactError';
  }
}

export async function getStep3Impact(projectId: string, runId: string, directionId: string): Promise<Step3Impact> {
  const query = new URLSearchParams({ projectId, runId, directionId }).toString();
  const response = await fetch(`/api/rc4-step3-impact?${query}`);
  if (!response.ok) throw new Step3ImpactError(response.status);
  return parseStep3Impact(await response.json().catch(() => null));
}

/**
 * What the page says of one person beside the direction:
 * - `changed`: approved again after the direction was made, so it cannot go on;
 * - `wouldChange`: the direction was made from this person, and an approval now waits: approving it makes the
 *   direction out of date;
 * - `used`: the direction was made from this person as approved now;
 * - `none`: the direction was not made from this person (or nothing is known).
 */
export type PersonImpact =
  | { kind: 'changed' }
  | { kind: 'wouldChange'; version: number }
  | { kind: 'used'; version: number }
  | { kind: 'none' };

export function personImpact(impact: Step3Impact | null, recordKey: string, approvalWaits: boolean): PersonImpact {
  if (!impact) return { kind: 'none' };
  if (impact.status === 'changed' && impact.changed.includes(recordKey)) return { kind: 'changed' };
  const version = impact.used[recordKey];
  // A direction whose verdict is not known says nothing per person: the page never warns on a guess.
  if (version === undefined || impact.status === 'unknown') return { kind: 'none' };
  return approvalWaits ? { kind: 'wouldChange', version } : { kind: 'used', version };
}
