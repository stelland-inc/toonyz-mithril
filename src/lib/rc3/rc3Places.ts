"use client";

/**
 * Audit P1.4 (intent rc3-a-place-is-one-camera-relative-picture): a place as a set.
 *
 * - **Record:** the place's fixed elements by wall, with no positions, as seen from the master
 *   picture's camera.
 * - **Plates:** the PD's views, each tagged with the wall it faces.
 * - **People checks:** run on the master and on each plate.
 */

export const RC3_WALLS = ["far", "left", "right", "behind"] as const;
export type Rc3Wall = (typeof RC3_WALLS)[number];

export interface Rc3PlaceElement {
  element: string;
  identity: string;
  wall: Rc3Wall;
}

export interface Rc3PlaceRecord {
  elements: Rc3PlaceElement[];
  zones: Record<string, Rc3Wall>;
  light: string;
  version?: number;
}

/** #1120: a fixed element drawn more often than the place record has it. */
export interface Rc3Duplicate {
  element: string;
  count: number;
  expected: number;
}

export interface Rc3Plate {
  name: string;
  description: string;
  imageRef: string | null;
  faces?: Rc3Wall | null;
  peopleCheck?: "pass" | "fail" | null;
  stale?: boolean;
}

export interface Rc3PlaceView {
  backgroundId: string;
  mediumImageRef: string | null;
  mediumPeopleCheck: "pass" | "fail" | null;
  record: Rc3PlaceRecord | null;
  plates: Rc3Plate[];
  /** #1120: the master's doubled elements; sent only with the frame-reasons switch on. */
  mediumDuplicates?: Rc3Duplicate[];
  /** The people check just run (the `people` action's answer). */
  check?: { duplicates?: Rc3Duplicate[] };
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/rc3-places${path}`, init);
  const data = (await response.json().catch(() => ({}))) as T & { error?: string };
  if (!response.ok) throw new Error(data?.error || "Request failed");
  return data;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** B-3: one wall a direction's shots face, and whether it has a plate (`far` is the master itself). */
export interface Rc3WallNeed {
  wall: Rc3Wall;
  shots: string[];
  covered: boolean;
}

/** B-3: per background of a direction, the walls its shots face, before keyframes are drawn. */
export interface Rc3PlaceNeeds {
  assetId: string;
  backgroundId: string;
  name: string;
  hasRecord: boolean;
  walls: Rc3WallNeed[];
  /** Shots whose wall is not known (across an opening, no record, or no shot spec): the word match stands. */
  unknown: string[];
}

export function fetchRc3PlaceNeeds(projectId: string, runId: string, directionId: string): Promise<{ backgrounds: Rc3PlaceNeeds[] }> {
  const query = new URLSearchParams({ projectId, runId, directionId });
  return call<{ backgrounds: Rc3PlaceNeeds[] }>(`/needs?${query}`);
}

export function fetchRc3Place(projectId: string, backgroundId: string): Promise<Rc3PlaceView> {
  const query = new URLSearchParams({ projectId, backgroundId });
  return call<Rc3PlaceView>(`?${query}`);
}

export const readRc3Place = (projectId: string, backgroundId: string) =>
  call<Rc3PlaceView>("/read", json("POST", { projectId, backgroundId }));

export const saveRc3PlaceRecord = (projectId: string, backgroundId: string, record: Rc3PlaceRecord) =>
  call<Rc3PlaceView>("/record", json("PUT", { projectId, backgroundId, record }));

export const tagRc3Plate = (projectId: string, backgroundId: string, viewName: string, faces: Rc3Wall | null) =>
  call<Rc3PlaceView>("/faces", json("POST", { projectId, backgroundId, viewName, faces }));

export const checkRc3People = (projectId: string, backgroundId: string, viewName: string | null) =>
  call<Rc3PlaceView>("/people", json("POST", { projectId, backgroundId, viewName }));
