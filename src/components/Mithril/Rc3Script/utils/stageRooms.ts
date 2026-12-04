/**
 * Step 4 StageBoard: which space each area belongs to, how people go from one to another, and which spaces a shot shows.
 *
 * A space is what the verified plan supports and nothing more:
 * - `room`: the scene's own room (its areas are all in it);
 * - `beyond`: the other side of an opening the plan connects to that room;
 * - `area`: one area of a place with no room model. Which areas share a room is not known, so each stands alone;
 * - `elsewhere`: an area that is not in this scene's layout. Someone is in another room, and the plan says neither which
 *   one nor how it connects, so it is drawn apart and joined to nothing;
 * - `unknown`: no area stated.
 *
 * Pure.
 */
import { sceneEnd, type StageChange, type StageScene, type StageShot, type StageState } from './stagePlan';

export type SpaceKind = 'room' | 'beyond' | 'area' | 'elsewhere' | 'unknown';

export interface StageSpace {
  /** The same key is the same space. */
  key: string;
  kind: SpaceKind;
  zone: string | null;
}

export function spaceOf(scene: StageScene, zone: string | null): StageSpace {
  if (!zone) return { key: 'unknown', kind: 'unknown', zone: null };
  const known = scene.zones.find((z) => z.id === zone);
  const opens = scene.openings.some((o) => o.between.includes(zone));
  if (scene.source === 'areas') return known || opens ? { key: `area:${zone}`, kind: 'area', zone } : { key: `elsewhere:${zone}`, kind: 'elsewhere', zone };
  if (known && !known.outside) return { key: 'room', kind: 'room', zone };
  if (opens) return { key: `beyond:${zone}`, kind: 'beyond', zone };
  return { key: `elsewhere:${zone}`, kind: 'elsewhere', zone };
}

/**
 * The opening between the spaces of two areas, or null when the plan does not say which one (or that there is one). An
 * event that names an opening means that one: when it does not join the two, nothing does. Otherwise only a single joining
 * opening does.
 */
export function joining(scene: StageScene, from: string | null, to: string | null, named?: string | null): string | null {
  const a = spaceOf(scene, from);
  const b = spaceOf(scene, to);
  if (a.key === b.key || [a, b].some((s) => s.kind === 'elsewhere' || s.kind === 'unknown')) return null;
  const found = scene.openings.filter((o) => {
    const sides = new Set(o.between.map((z) => spaceOf(scene, z).key));
    return sides.size === 2 && sides.has(a.key) && sides.has(b.key);
  });
  if (named && scene.openings.some((o) => o.id === named)) return found.some((o) => o.id === named) ? named : null;
  return found.length === 1 ? found[0].id : null;
}

/** A change of place the engine accepted. */
export interface StageStep {
  /** Its place among the shot's changes. */
  index: number;
  actor: string;
  from: string | null;
  to: string | null;
  kind: 'enter' | 'exit' | 'move' | 'reblock';
  target: string | null;
  atCut: boolean;
}

const PLACE_KINDS = new Set<StageChange['kind']>(['enter', 'exit', 'move', 'reblock']);

/**
 * The accepted changes of place of a shot, in order. A refused or waiting event is never one. A repositioning belongs to a
 * cut whatever the plan's engine: nobody is seen walking it.
 */
export function stepsOf(shot: StageShot, actor?: string): StageStep[] {
  return shot.changes.flatMap((c, index) =>
    c.applied && c.actor && PLACE_KINDS.has(c.kind) && c.from !== c.to && (!actor || c.actor === actor)
      ? [{ index, actor: c.actor, from: c.from, to: c.to, kind: c.kind as StageStep['kind'], target: c.target, atCut: c.atCut }]
      : []
  );
}

/**
 * The opening a step passes: one that joins the two spaces, and that the plan shows can be passed. An accepted crossing
 * passes the opening it names. An accepted move passes one only when it is known to be open then: at the shot's start, or
 * opened in the shot before it. Null otherwise: the way is not known.
 */
export function passed(scene: StageScene, shot: StageShot, step: StageStep): string | null {
  if (step.atCut || step.kind === 'reblock') return null;
  const crossing = shot.changes[step.index]?.verb === 'cross';
  if (crossing && step.target && !scene.openings.some((o) => o.id === step.target)) return null;
  const via = joining(scene, step.from, step.to, step.target);
  if (!via || crossing) return via;
  const open = (state: string | null | undefined) => state === 'open' || state === 'ajar';
  let now = open(shot.start.doors[via]);
  for (const c of shot.changes.slice(0, step.index)) if (c.applied && c.target === via && (c.verb === 'open' || c.verb === 'close')) now = c.verb === 'open' || c.to === 'ajar';
  return now ? via : null;
}

/** Someone going from one space to another. */
export interface StageTransition {
  actor: string;
  from: string;
  to: string;
  /** The opening they go through; null when the plan does not connect the two spaces. */
  via: string | null;
  atCut: boolean;
}

/** The moves of a shot that lead from one space to another, in order. */
export function transitions(scene: StageScene, shot: StageShot): StageTransition[] {
  return stepsOf(shot).flatMap((step) => {
    if (!step.from || !step.to || spaceOf(scene, step.from).key === spaceOf(scene, step.to).key) return [];
    return [{ actor: step.actor, from: step.from, to: step.to, via: passed(scene, shot, step), atCut: step.atCut || step.kind === 'reblock' }];
  });
}

/** Someone who starts a scene in another space than they ended the scene it carries on from. */
export interface SceneTransition {
  actor: string;
  from: string;
  to: string;
}

/**
 * Who changed space between the end of the scene this one carries on from and its first frame, both from the plan. In one
 * place, only what the plan itself lists as a change of area: staging may word the same area anew. Nothing is said about
 * how they went.
 */
export function sceneTransitions(previous: StageScene | null, scene: StageScene): SceneTransition[] {
  if (!previous || scene.start.from !== previous.sceneId) return [];
  const end = sceneEnd(previous);
  const samePlace = previous.roomId && scene.roomId ? previous.roomId === scene.roomId : previous.place !== null && previous.place === scene.place;
  return scene.cast.flatMap((id) => {
    const was = end.actors[id];
    const now = scene.entry.actors[id];
    if (!was?.present || !now?.present || !was.zone || !now.zone) return [];
    const before = spaceOf(previous, was.zone);
    const moved = scene.start.changes.some((c) => c.entity === id && c.attribute === 'zone');
    if (samePlace && (!moved || before.key === spaceOf(scene, now.zone).key)) return [];
    // The end was outside that scene's layout, and the plan sees no change of area: it is the same place to the plan.
    if (before.kind === 'elsewhere' && was.zone === now.zone && !moved) return [];
    return [{ actor: id, from: was.zone, to: now.zone }];
  });
}

/** The areas anyone is in, goes to or comes from at some point of a scene. */
export function usedZones(scene: StageScene): Set<string> {
  const out = new Set<string>();
  const add = (state: StageState) => Object.values(state.actors).forEach((a) => a.present && a.zone && out.add(a.zone));
  add(scene.entry);
  for (const shot of scene.shots) {
    add(shot.start);
    add(shot.end);
    for (const step of stepsOf(shot)) for (const zone of [step.from, step.to]) if (zone) out.add(zone);
    if (shot.camera.toward) out.add(shot.camera.toward);
  }
  return out;
}

/** A space a shot involves, with who is in it at its start and at its end. */
export interface ShotSpace extends StageSpace {
  start: string[];
  end: string[];
}

/**
 * The spaces of a shot: the scene's own room or areas with people in them, then beyond its openings, then elsewhere. A
 * room is listed even when nobody is in it (the shot is there); an empty area or outside space only when someone passes it.
 */
export function shotSpaces(scene: StageScene, shot: StageShot): ShotSpace[] {
  const found = new Map<string, ShotSpace>();
  const at = (zone: string | null): ShotSpace | null => {
    const space = spaceOf(scene, zone);
    if (space.kind === 'unknown') return null;
    if (!found.has(space.key)) found.set(space.key, { ...space, start: [], end: [] });
    return found.get(space.key)!;
  };
  if (scene.source === 'room') found.set('room', { key: 'room', kind: 'room', zone: null, start: [], end: [] });
  for (const id of scene.cast) {
    const start = shot.start.actors[id];
    const end = shot.end.actors[id];
    if (start?.present) at(start.zone)?.start.push(id);
    if (end?.present) at(end.zone)?.end.push(id);
  }
  for (const step of stepsOf(shot)) for (const zone of [step.from, step.to]) at(zone);
  const rank: Record<SpaceKind, number> = { room: 0, area: 1, beyond: 2, elsewhere: 3, unknown: 4 };
  return [...found.values()].sort((a, b) => rank[a.kind] - rank[b.kind]);
}

/** One line of movement on a map. */
export interface StageLeg {
  from: string;
  to: string;
  /** The opening it passes; null inside one space. */
  via: string | null;
}

export interface StagePath {
  actor: string;
  /** Accepted moves the plan connects: inside one space, or through an opening. */
  legs: StageLeg[];
  /** A change of place with no known way between, or none at all (a repositioning): a mark at each end, never a line. */
  unknown: Array<{ from: string | null; to: string }>;
  /** The areas they come into, and leave, the scene in. */
  enters: string[];
  leaves: Array<string | null>;
}

/** How each person moves during a shot (what the plan has at the cut is already in its first frame). */
export function shotPaths(scene: StageScene, shot: StageShot): StagePath[] {
  return scene.cast.flatMap((actor) => {
    const path: StagePath = { actor, legs: [], unknown: [], enters: [], leaves: [] };
    const steps = stepsOf(shot, actor).filter((step) => !step.atCut);
    for (const step of steps) {
      if (step.kind === 'exit' || !step.to) path.leaves.push(step.from);
      else if (step.kind === 'enter') path.enters.push(step.to);
      else if (!step.from || step.kind === 'reblock') path.unknown.push({ from: step.from, to: step.to });
      else {
        const same = spaceOf(scene, step.from).key === spaceOf(scene, step.to).key;
        const via = same ? null : passed(scene, shot, step);
        if (same || via) path.legs.push({ from: step.from, to: step.to, via });
        else path.unknown.push({ from: step.from, to: step.to });
      }
    }
    return steps.length > 0 ? [path] : [];
  });
}

/** Whether anything about a person or a door changes during a shot, even when it ends as it began. */
export function anyChange(shot: StageShot): boolean {
  return shot.changes.some((c) => c.applied && !c.atCut && c.kind !== 'other');
}
