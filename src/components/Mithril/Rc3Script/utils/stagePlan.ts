/**
 * Step 4 staging: where everyone is, shot by shot, read from the stored scene graph (`direction.sceneGraphs`).
 *
 * The graph stores a scene's starting positions and each shot's events; the positions in between are what those events
 * make of the start. This module applies the events the way the backend does (`rc3_scene_graph.walk`, and
 * `rc3_state_v2.walk` for a stamped v4 scene), so the page can show them. Display only: nothing here is sent, stored or
 * checked against, and the backend's own checks stay the authority.
 *
 * Nothing is invented. A position is an area (zone), never a coordinate. A shot's camera has no position in the data,
 * only what it faces. What is missing stays missing (`null`), and an event the engine is holding for an answer changes
 * nothing.
 *
 * Pure: no React, no fetch.
 */
import type { Rc3Direction, Rc3SceneGraphEntry, Rc3StateReviewItem } from '../../services/firestore/types';

export interface StageZone {
  id: string;
  /** The staging's own description; the page may have a better label. */
  description: string;
}

export interface StageOpening {
  id: string;
  description: string;
  /** The two areas it connects, as staging names them. */
  between: string[];
}

export interface StageActor {
  id: string;
  name: string;
  present: boolean;
  zone: string | null;
  posture: string | null;
  /** `walking` or `running` (v4); null when standing still or not stored. */
  movement: string | null;
  /** What they face: an id of a character, an opening, an object or an area, or free words. Null when not stated. */
  facing: string | null;
  doing: { kind: string; with: string } | null;
  /** Prop ids in hand or worn. */
  holding: string[];
}

export interface StageProp {
  id: string;
  description: string;
  holder: string | null;
  zone: string | null;
  inside: string | null;
}

export interface StageDoor {
  id: string;
  state: string | null;
  blockedBy: string | null;
}

export interface StageState {
  actors: Record<string, StageActor>;
  props: Record<string, StageProp>;
  doors: Record<string, StageDoor>;
}

export type StageChangeKind =
  | 'enter'
  | 'exit'
  | 'move'
  | 'cross'
  | 'turn'
  | 'posture'
  | 'reposition'
  | 'item'
  | 'door'
  | 'contact'
  | 'other';

export interface StageChange {
  kind: StageChangeKind;
  verb: string;
  actor: string | null;
  target: string | null;
  from: string | null;
  to: string | null;
  /** False: the engine holds this event for an answer, so it changed nothing. */
  applied: boolean;
  /** At the cut into the shot, before its first frame (a repositioning). */
  atCut: boolean;
}

export interface StageFrameItem {
  id: string;
  screen: string;
  depth: string;
}

export interface StagePerformance {
  id: string;
  intent: string;
  startNuance: string;
  endNuance: string;
  intensity: number | null;
  gaze: string | null;
  role: string | null;
  reactsTo: string | null;
}

export interface StageShot {
  shotId: string;
  camera: { size: string | null; angle: string | null; move: string | null; toward: string | null };
  transition: { kind: string; reason: string } | null;
  frame: StageFrameItem[];
  start: StageState;
  end: StageState;
  changes: StageChange[];
  performances: StagePerformance[];
}

export interface StageScene {
  sceneId: string;
  look: { time: string | null; light: string | null };
  zones: StageZone[];
  openings: StageOpening[];
  /** The scene's first frame. */
  entry: StageState;
  shots: StageShot[];
  /** Everyone the scene's staging names, in its order. */
  cast: string[];
}

interface LooseEvent {
  verb?: string;
  actor?: string | null;
  target?: string | null;
  to?: string | null;
  detail?: string | null;
  characters?: Array<{ entity_id?: string; zone?: string | null; posture?: string | null; facing?: string | null }> | null;
}

const ARRIVE = new Set(['enter', 'appear']);
const LEAVE = new Set(['exit', 'disappear']);
const POSTURE: Record<string, string> = { sit: 'sitting', stand: 'standing', lie: 'lying', fall: 'fallen' };
const ENDS_DOING = new Set(['sit', 'stand', 'lie', 'fall', 'move', 'exit', 'disappear', 'cross']);
const SKIP_KINDS = new Set(['time_skip', 'scene_change', 'dream_exit']);
const KIND: Record<string, StageChangeKind> = {
  enter: 'enter',
  appear: 'enter',
  exit: 'exit',
  disappear: 'exit',
  move: 'move',
  cross: 'cross',
  turn: 'turn',
  sit: 'posture',
  stand: 'posture',
  lie: 'posture',
  fall: 'posture',
  reblock: 'reposition',
  pick_up: 'item',
  put_down: 'item',
  hand_over: 'item',
  open: 'door',
  close: 'door',
  block: 'door',
  unblock: 'door',
  hug: 'contact',
  push: 'contact',
};

const text = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value : null);

function copy(state: StageState): StageState {
  return {
    actors: Object.fromEntries(Object.entries(state.actors).map(([id, a]) => [id, { ...a, holding: [...a.holding] }])),
    props: Object.fromEntries(Object.entries(state.props).map(([id, p]) => [id, { ...p }])),
    doors: Object.fromEntries(Object.entries(state.doors).map(([id, d]) => [id, { ...d }])),
  };
}

// The backend's own words for a real fall (`rc3_scene_graph._FALL_WORDS`).
const FALL_WORDS =
  /\b(?:fall|falls|fell|fallen|falling|trip|trips|tripped|stumbl\w*|collaps\w*|slip|slips|slipped|tumbl\w*|knock\w* (?:down|over)|to the (?:floor|ground)|on the (?:floor|ground)|onto the (?:floor|ground))\b|넘어|쓰러|주저앉|엉덩방아|미끄러|나동그라/i;

/** A `fall` event is a fall unless its detail describes something else, a collision (backend `is_fall`). */
function isFall(detail: unknown): boolean {
  const words = typeof detail === 'string' ? detail.trim() : '';
  if (!words) return true;
  return FALL_WORDS.test(words);
}

/** The graph's starting state as staging wrote it. */
function stagedEntry(entry: Rc3SceneGraphEntry): StageState {
  const scene = entry.graph!.scene;
  const actors: Record<string, StageActor> = {};
  for (const c of scene.entry.characters) {
    const loose = c as typeof c & { movement?: string; interaction?: { kind?: string; with?: string } | null };
    const moving = c.posture === 'walking' || c.posture === 'running' ? c.posture : null;
    actors[c.entity_id] = {
      id: c.entity_id,
      name: c.name || '',
      present: Boolean(c.present),
      zone: c.zone ?? null,
      posture: moving ? 'standing' : text(c.posture),
      movement: loose.movement && loose.movement !== 'stationary' ? loose.movement : moving,
      facing: text(c.facing),
      doing: loose.interaction?.kind && loose.interaction.with ? { kind: loose.interaction.kind, with: loose.interaction.with } : null,
      holding: [...(c.holding ?? [])],
    };
  }
  const props: Record<string, StageProp> = {};
  for (const p of scene.entry.props) {
    const loose = p as typeof p & { contained_in?: string | null };
    props[p.prop_id] = { id: p.prop_id, description: p.description || '', holder: p.holder ?? null, zone: p.zone ?? null, inside: loose.contained_in ?? null };
  }
  const doors: Record<string, StageDoor> = {};
  for (const o of scene.geography.openings) doors[o.opening_id] = { id: o.opening_id, state: null, blockedBy: null };
  for (const o of scene.entry.openings) {
    const loose = o as typeof o & { blocked_by?: string | null };
    doors[o.opening_id] = { id: o.opening_id, state: text(o.state), blockedBy: loose.blocked_by ?? null };
  }
  // A held prop is written on both sides; either one is enough.
  for (const p of Object.values(props)) {
    const holder = p.holder ? actors[p.holder] : undefined;
    if (holder && !holder.holding.includes(p.id)) holder.holding.push(p.id);
  }
  for (const a of Object.values(actors)) {
    for (const id of a.holding) if (props[id] && !props[id].holder) props[id].holder = a.id;
  }
  return { actors, props, doors };
}

const ATTRIBUTES = new Set(['presence', 'zone', 'posture', 'facing', 'movement']);

/** Whether the engine kept the earlier value instead of what staging wrote (an open item, or "keep"). */
function keepsInherited(item: Rc3StateReviewItem): boolean {
  if (item.demoted) return false;
  return item.open || item.answer?.answer === 'keep_inherited';
}

/** A v4 scene's effective start: staging's, except where the engine still holds a change for the owner. */
function effectiveEntry(entry: Rc3SceneGraphEntry): StageState {
  const state = stagedEntry(entry);
  for (const item of entry.stateValidation?.reviewItems ?? []) {
    if (item.kind !== 'departure' || !item.entity || !item.attribute || !ATTRIBUTES.has(item.attribute)) continue;
    const actor = state.actors[item.entity];
    if (!actor || !keepsInherited(item)) continue;
    if (item.attribute === 'presence') actor.present = item.inherited === true;
    else if (item.attribute === 'zone') actor.zone = text(item.inherited);
    else if (item.attribute === 'posture') actor.posture = text(item.inherited);
    else if (item.attribute === 'facing') actor.facing = text(item.inherited);
    else actor.movement = item.inherited === 'stationary' ? null : text(item.inherited);
  }
  return state;
}

/** The events the engine holds for an answer: `shot#index`. They change nothing until then. */
function heldEvents(entry: Rc3SceneGraphEntry): Set<string> {
  const held = new Set<string>();
  for (const item of entry.stateValidation?.reviewItems ?? []) {
    if (item.kind === 'event' && item.shot && typeof item.eventIndex === 'number' && keepsInherited(item)) {
      held.add(`${item.shot}#${item.eventIndex}`);
    }
  }
  return held;
}

function applyEvent(state: StageState, event: LooseEvent, scene: StageScene, stamped: boolean): StageState {
  const next = copy(state);
  const verb = event.verb ?? '';
  const zones = new Set(scene.zones.map((z) => z.id));
  // A stamped scene may name a space beyond an opening ("ext_…") that its zone list does not repeat.
  for (const o of scene.openings) for (const side of o.between) zones.add(side);
  const { target, to } = event;

  if (verb === 'reblock') {
    for (const item of event.characters ?? []) {
      const who = item.entity_id ? next.actors[item.entity_id] : undefined;
      if (!who || !who.present) continue;
      who.doing = null;
      if (item.zone && zones.has(item.zone)) who.zone = item.zone;
      if (item.posture) who.posture = item.posture;
      if (item.facing) who.facing = item.facing;
    }
    return next;
  }

  const actor = event.actor ? next.actors[event.actor] : undefined;
  if (!actor) return next;
  if (!ARRIVE.has(verb) && !actor.present) return next;
  if (ENDS_DOING.has(verb)) actor.doing = null;

  if (ARRIVE.has(verb)) {
    actor.present = true;
    if (to) actor.zone = stamped ? (zones.has(to) ? to : actor.zone) : to;
  } else if (LEAVE.has(verb)) {
    actor.present = false;
    actor.zone = null;
  } else if (verb === 'move') {
    if (to && zones.has(to)) actor.zone = to;
  } else if (verb === 'cross') {
    const opening = scene.openings.find((o) => o.id === target);
    const other = opening && actor.zone ? opening.between.find((side) => side !== actor.zone) : undefined;
    const goes = to && zones.has(to) ? to : opening?.between.includes(actor.zone ?? '') ? other : undefined;
    if (goes) actor.zone = goes;
  } else if (verb === 'turn') {
    actor.facing = target || to || actor.facing;
  } else if (verb === 'fall' && !isFall(event.detail)) {
    // A collision, not a fall.
  } else if (POSTURE[verb]) {
    actor.posture = POSTURE[verb];
  } else if (verb === 'pick_up' && target) {
    const prop = next.props[target];
    if (prop && (!prop.holder || prop.holder === actor.id)) {
      for (const a of Object.values(next.actors)) a.holding = a.holding.filter((id) => id !== target);
      prop.holder = actor.id;
      prop.zone = null;
      prop.inside = null;
      actor.holding.push(target);
    }
  } else if ((verb === 'put_down' || verb === 'hand_over') && target) {
    const prop = next.props[target];
    if (prop && actor.holding.includes(target)) {
      if (verb === 'put_down') {
        actor.holding = actor.holding.filter((id) => id !== target);
        prop.holder = null;
        const container = to && next.props[to] ? to : null;
        prop.inside = container;
        prop.zone = container ? null : to && zones.has(to) ? to : actor.zone;
      } else if (to && next.actors[to]?.present) {
        actor.holding = actor.holding.filter((id) => id !== target);
        next.actors[to].holding.push(target);
        prop.holder = to;
      }
    }
  } else if ((verb === 'open' || verb === 'close') && target && next.doors[target]) {
    const door = next.doors[target];
    if (verb === 'open') door.state = stamped && to === 'ajar' ? 'ajar' : 'open';
    else if (!(door.blockedBy && !(stamped && to === 'ajar'))) door.state = stamped && to === 'ajar' ? 'ajar' : 'closed';
  } else if ((verb === 'block' || verb === 'unblock') && target && next.doors[target]) {
    const door = next.doors[target];
    if (verb === 'block') {
      door.blockedBy = actor.id;
      actor.doing = { kind: 'blocking', with: target };
    } else if (door.blockedBy === actor.id) {
      door.blockedBy = null;
      actor.doing = null;
    }
  }
  return next;
}

/** What one event says changed, with where from and to when it is a change of place. */
function changeOf(event: LooseEvent, before: StageState, after: StageState, applied: boolean, atCut: boolean): StageChange[] {
  const verb = event.verb ?? '';
  const kind = KIND[verb] ?? 'other';
  if (verb === 'reblock') {
    return (event.characters ?? [])
      .filter((item): item is { entity_id: string } & typeof item => Boolean(item.entity_id))
      .map((item) => ({
        kind,
        verb,
        actor: item.entity_id,
        target: null,
        from: before.actors[item.entity_id]?.zone ?? null,
        to: after.actors[item.entity_id]?.zone ?? null,
        applied,
        atCut,
      }));
  }
  const actor = event.actor ?? null;
  const travels = kind === 'move' || kind === 'cross' || kind === 'enter' || kind === 'exit';
  return [
    {
      kind,
      verb,
      actor,
      target: event.target ?? null,
      from: travels && actor ? before.actors[actor]?.zone ?? null : null,
      to: travels && actor ? after.actors[actor]?.zone ?? null : event.to ?? null,
      applied,
      atCut,
    },
  ];
}

/** One scene, shot by shot; null when it was never staged. */
export function stageScene(sceneId: string, entry: Rc3SceneGraphEntry | null | undefined): StageScene | null {
  const source = entry?.graph?.scene;
  if (!entry || !source) return null;
  const stamped = Boolean(entry.graph?.stamp);
  const start = stamped ? effectiveEntry(entry) : stagedEntry(entry);
  const held = heldEvents(entry);
  const scene: StageScene = {
    sceneId,
    look: { time: text(source.look?.time_of_day), light: text(source.look?.light) },
    zones: source.geography.zones.map((z) => ({ id: z.zone_id, description: z.description || '' })),
    openings: source.geography.openings.map((o) => ({ id: o.opening_id, description: o.description || '', between: [...(o.between ?? [])] })),
    entry: start,
    shots: [],
    cast: source.entry.characters.map((c) => c.entity_id),
  };
  let state = copy(start);
  source.shots.forEach((shot, index) => {
    const kind = shot.transition_in?.kind;
    const changes: StageChange[] = [];
    if (stamped && index > 0 && kind !== 'continuous') {
      // Walking or running ends at any cut that is not continuous (v4).
      state = copy(state);
      for (const a of Object.values(state.actors)) a.movement = null;
    }
    const events = (shot.events ?? []) as LooseEvent[];
    let i = 0;
    const take = (atCut: boolean) => {
      const applied = !held.has(`${shot.shot_id}#${i}`);
      const after = applied ? applyEvent(state, events[i], scene, stamped) : state;
      changes.push(...changeOf(events[i], state, after, applied, atCut));
      state = after;
      i += 1;
    };
    // v4: repositionings (and an outfit change opening a skip) happen at the cut, before the first frame.
    while (stamped && i < events.length && (events[i].verb === 'reblock' || (events[i].verb === 'change_outfit' && SKIP_KINDS.has(kind ?? '')))) take(true);
    const first = state;
    while (i < events.length) take(false);
    scene.shots.push({
      shotId: shot.shot_id,
      camera: {
        size: text(shot.camera?.size),
        angle: text(shot.camera?.angle),
        move: text(shot.camera?.move),
        toward: text(shot.camera?.toward),
      },
      transition: shot.transition_in?.kind ? { kind: shot.transition_in.kind, reason: shot.transition_in.reason || '' } : null,
      frame: (shot.in_frame ?? []).map((f) => ({ id: f.entity_id, screen: f.screen, depth: f.depth })),
      start: first,
      end: state,
      changes,
      performances: (shot.performances ?? []).map((p) => ({
        id: p.entity_id,
        intent: p.intent || '',
        startNuance: p.start_nuance || '',
        endNuance: p.end_nuance || '',
        intensity: typeof p.intensity === 'number' ? p.intensity : null,
        gaze: text(p.gaze),
        role: text(p.role),
        reactsTo: text(p.reacts_to),
      })),
    });
  });
  return scene;
}

/** The scenes of a direction in script order (the stored map has no order of its own). */
export function sceneOrder(direction: Rc3Direction, script: unknown): string[] {
  const staged = Object.keys(direction.sceneGraphs ?? {});
  const scenes = Array.isArray((script as { scenes?: unknown })?.scenes) ? ((script as { scenes: unknown[] }).scenes as Array<{ scene_id?: unknown }>) : [];
  const known = scenes.map((s) => s?.scene_id).filter((id): id is string => typeof id === 'string');
  const shots = (direction.direction?.shots ?? []).map((s) => s.scene_id);
  const order = [...known, ...shots];
  const rank = (id: string) => {
    const at = order.indexOf(id);
    return at < 0 ? order.length : at;
  };
  return [...staged].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
}

export type ActorField = 'presence' | 'zone' | 'posture' | 'facing' | 'holding';

/** How an actor differs between two moments, for "what changed since the previous shot". */
export function actorDiff(before: StageActor | undefined, after: StageActor | undefined): ActorField[] {
  if (!before || !after) return [];
  if (before.present !== after.present) return ['presence'];
  if (!after.present) return [];
  const out: ActorField[] = [];
  if (before.zone !== after.zone) out.push('zone');
  if (before.posture !== after.posture || before.movement !== after.movement) out.push('posture');
  if (before.facing !== after.facing) out.push('facing');
  if ([...before.holding].sort().join() !== [...after.holding].sort().join()) out.push('holding');
  return out;
}

/**
 * Where a scene's start differs from how the scene before it ended, for the people both scenes name. Only areas that
 * mean the same place are compared: a place both scenes name with the same area id.
 */
export function sceneStartChanges(previous: StageScene | null, scene: StageScene): Array<{ actor: string; fields: ActorField[]; before: StageActor; after: StageActor }> {
  if (!previous || previous.shots.length === 0) return [];
  const end = previous.shots[previous.shots.length - 1].end;
  const zonesBefore = new Set(previous.zones.map((z) => z.id));
  const samePlace = scene.zones.some((z) => zonesBefore.has(z.id));
  if (!samePlace) return [];
  const out: Array<{ actor: string; fields: ActorField[]; before: StageActor; after: StageActor }> = [];
  for (const id of scene.cast) {
    const before = end.actors[id];
    const after = scene.entry.actors[id];
    const fields = actorDiff(before, after);
    if (fields.length > 0) out.push({ actor: id, fields, before, after });
  }
  return out;
}

/** People whose side of the frame flips from one shot to the next (left to right), with nothing staged to explain it. */
export function screenFlips(previous: StageShot | undefined, shot: StageShot): string[] {
  if (!previous) return [];
  const kind = shot.transition?.kind ?? '';
  if (['establishing', 'time_skip', 'scene_change', 'dream_exit'].includes(kind)) return [];
  if (['pan', 'track', 'handheld'].includes(shot.camera.move ?? '')) return [];
  const moved = new Set(
    [...previous.changes, ...shot.changes.filter((c) => c.atCut)]
      .filter((c) => c.applied && ['move', 'cross', 'enter', 'exit', 'reposition', 'turn', 'contact'].includes(c.kind))
      .map((c) => c.actor)
  );
  const side = new Map(previous.frame.map((f) => [f.id, f.screen]));
  return shot.frame
    .filter((f) => {
      const was = side.get(f.id);
      return ((was === 'left' && f.screen === 'right') || (was === 'right' && f.screen === 'left')) && !moved.has(f.id);
    })
    .map((f) => f.id);
}

/** People staged in frame who are not in the scene at that point (and do not come in during the shot). */
export function framedButAbsent(shot: StageShot): string[] {
  const arriving = new Set(shot.changes.filter((c) => c.kind === 'enter').map((c) => c.actor));
  return shot.frame.filter((f) => shot.start.actors[f.id] && !shot.start.actors[f.id].present && !arriving.has(f.id)).map((f) => f.id);
}

/** What the data does not say about a shot, listed instead of filled in. */
export type StageGap = 'camera_position' | 'zone' | 'facing' | 'camera_toward' | 'floor_plan';

export function shotGaps(shot: StageShot, hasPlan: boolean): StageGap[] {
  const gaps: StageGap[] = ['camera_position'];
  const present = Object.values(shot.start.actors).filter((a) => a.present);
  if (present.some((a) => !a.zone)) gaps.push('zone');
  if (present.some((a) => !a.facing)) gaps.push('facing');
  if (!shot.camera.toward) gaps.push('camera_toward');
  if (!hasPlan) gaps.push('floor_plan');
  return gaps;
}
