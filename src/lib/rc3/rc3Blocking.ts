"use client";

/**
 * Step 4 blocking (backend `app/core/rc3_blocking.py`): where every actor is, shot by shot, and what does not add up.
 *
 * Read only and advice only. Positions are areas and doors, never metres; a camera has no position in the data, only what
 * it faces. What is not known is null or listed as a gap: the page says so and never fills it in.
 */

export type Rc3BlockingGroup = "position" | "movement" | "camera" | "screen" | "acting";
export type Rc3BlockingView = "front" | "back" | "side" | "unknown";
export type Rc3Distance = "contact" | "same_area" | "same_room" | "across_opening" | "behind_closed" | "unknown";
export type Rc3Compass = "N" | "E" | "S" | "W";

export interface Rc3BlockingHeld {
  id: string;
  label: string;
  carry: string;
}

export interface Rc3BlockingActor {
  id: string;
  present: boolean;
  zone: string | null;
  posture: string | null;
  movement: string | null;
  facing: string | null;
  doing: { kind: string; with: string } | null;
  holding: Rc3BlockingHeld[];
  inFrame: boolean;
  /** Comes in during the shot: not in its first frame. */
  arriving: boolean;
  screen: "left" | "center" | "right" | null;
  depth: "fore" | "mid" | "back" | null;
  /** The closed opening they stand behind when the shot starts, seen from the camera's side: not in its first picture. */
  behind: string | null;
  view: Rc3BlockingView | null;
}

export interface Rc3BlockingRelation {
  a: string;
  b: string;
  distance: Rc3Distance;
  facing: "each_other" | "a_to_b" | "b_to_a" | "neither";
}

export interface Rc3BlockingChange {
  kind: "enter" | "exit" | "move" | "turn" | "reblock" | "posture" | "item" | "door" | "contact" | "other";
  verb: string;
  actor: string | null;
  target: string | null;
  from: string | null;
  to: string | null;
  /** False: the engine did not apply it, so nothing moved. */
  applied: boolean;
  /** Not applied and waiting for the owner's answer; false once it was declined, or when the engine refused it. */
  waiting: boolean;
  /** Part of the cut: already so in the shot's first frame. */
  atCut: boolean;
  /** The script beats it comes from. */
  beats: string[];
  salience?: "low" | "mid" | "high";
  reason?: string | null;
  moves?: { id: string; from: string | null; to: string | null; posture: string | null; facing: string | null }[];
}

export interface Rc3BlockingEnd {
  id: string;
  present: boolean;
  zone: string | null;
  posture: string | null;
  facing: string | null;
  holding: Rc3BlockingHeld[];
}

export interface Rc3BlockingShot {
  shotId: string;
  camera: { size: string | null; angle: string | null; move: string | null; toward: string | null };
  transition: string | null;
  actors: Rc3BlockingActor[];
  relations: Rc3BlockingRelation[];
  doors: Record<string, string | null>;
  changes: Rc3BlockingChange[];
  /** Only the actors whose place, posture, facing or hands differ at the shot's end. */
  end: Rc3BlockingEnd[];
  /** A change of sides the plan explains. */
  axis?: { reason: string; a?: string; b?: string }[];
}

export interface Rc3BlockingZone {
  id: string;
  label: string;
  boundary: boolean;
  anchors: string[];
  outside: boolean;
  wall?: Rc3Compass | null;
}

export interface Rc3BlockingLayout {
  /** `room`: the Background Bible's room. `staging`: the staging's own areas, with no floor plan. */
  source: "room" | "staging";
  roomId: string | null;
  layoutVersion: number | null;
  place: string | null;
  zones: Rc3BlockingZone[];
  openings: { id: string; label: string; between: string[]; state: string | null }[];
  objects: { id: string; label: string; wall: Rc3Compass | null; order: number | null }[];
  gaps: string[];
}

export interface Rc3BlockingScene {
  sceneId: string;
  status: "ok" | "state_unavailable" | "failed";
  layout?: Rc3BlockingLayout;
  /** English names staging wrote; the page prefers its own. */
  names?: Record<string, string>;
  start?: {
    mode: string | null;
    from: string | null;
    changes: { entity: string; attribute: string; from: unknown; to: unknown }[];
    actors: { id: string; present: boolean; zone: string | null; posture: string | null; facing: string | null; holding: Rc3BlockingHeld[] }[];
  };
  shots: Rc3BlockingShot[];
}

export interface Rc3BlockingFinding {
  code: string;
  group: Rc3BlockingGroup;
  sceneId: string;
  shotId: string | null;
  entity: string | null;
  detail?: Record<string, unknown>;
}

export interface Rc3BlockingPlan {
  version: number;
  /** False: the direction changed after it was staged. */
  current: boolean;
  scenes: Rc3BlockingScene[];
  findings: Rc3BlockingFinding[];
  counts: Partial<Record<Rc3BlockingGroup, number>>;
}

export async function fetchRc3Blocking(
  projectId: string,
  runId: string,
  directionId: string,
  signal?: AbortSignal
): Promise<Rc3BlockingPlan> {
  const query = new URLSearchParams({ projectId, runId, directionId });
  const response = await fetch(`/api/rc3-blocking?${query}`, { signal });
  const data = (await response.json().catch(() => ({}))) as Rc3BlockingPlan & { error?: string };
  if (!response.ok || !Array.isArray(data?.scenes)) throw new Error(data?.error || "Request failed");
  return data;
}
