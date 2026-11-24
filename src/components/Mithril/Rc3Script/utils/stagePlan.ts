/**
 * Step 4 StageBoard: where everyone is, shot by shot, from the server's verified blocking plan (`GET /rc3-blocking`).
 *
 * Two sources, never mixed up:
 * - **The verified plan** gives everything physical: the areas and doors, who is where, how they stand, what they face and
 *   hold, what a shot changes and how it ends. The server's own state engine worked it out, so an event it refused or is
 *   still holding for an answer has moved nobody.
 * - **The stored scene graph** (`direction.sceneGraphs`) is what the staging pass wrote. Only what is not physical is read
 *   from it here: the camera, the picture it proposes, the performances and the cut into the shot. No position, movement,
 *   door or held thing is ever taken from it: without a plan there is no position at all.
 *
 * Nothing is invented. A position is an area, never a coordinate; what the plan does not say stays null (shown as unknown).
 *
 * Pure: no React, no fetch.
 */
import type { Rc3BlockingActor, Rc3BlockingChange, Rc3BlockingHeld, Rc3BlockingScene, Rc3BlockingShot, Rc3BlockingView, Rc3Compass } from '@/lib/rc3/rc3Blocking';
import type { Rc3Direction, Rc3SceneGraphEntry } from '../../services/firestore/types';

export interface StageZone {
  id: string;
  /** The plan's own words for it (English); the page may have a better label. */
  label: string;
  /** Beyond an opening, outside the room. */
  outside: boolean;
  wall: Rc3Compass | null;
  anchors: string[];
}

export interface StageOpening {
  id: string;
  label: string;
  /** The two areas it connects. */
  between: string[];
}

export interface StageObject {
  id: string;
  label: string;
  wall: Rc3Compass | null;
  order: number | null;
}

export interface StageActor {
  id: string;
  present: boolean;
  zone: string | null;
  posture: string | null;
  /** `walking` or `running`; null when standing still; undefined when the plan does not say (a shot's end). */
  movement: string | null | undefined;
  /** What they face: an id of a person, an opening, an object or an area, or free words. Null when not known. */
  facing: string | null;
  /** Undefined when the plan does not say (a shot's end). */
  doing: { kind: string; with: string } | null | undefined;
  /** Ids of the things in hand, worn, and in a pocket. */
  holding: string[];
  worn: string[];
  pocket: string[];
}

export interface StageState {
  actors: Record<string, StageActor>;
  /** Each door's state; null when not known at this moment. */
  doors: Record<string, string | null>;
}

export interface StageChange {
  kind: Rc3BlockingChange['kind'];
  verb: string;
  actor: string | null;
  target: string | null;
  from: string | null;
  to: string | null;
  /** False: the engine did not apply it, so it changed nothing. */
  applied: boolean;
  /** Not applied and waiting for an answer. */
  waiting: boolean;
  /** At the cut into the shot: already so in its first frame. */
  atCut: boolean;
}

/** How someone in the plan's first picture is seen. */
export interface StageSeen {
  view: Rc3BlockingView | null;
  /** The closed door they stand behind, seen from the camera's side. */
  behind: string | null;
  /** Comes in during the shot. */
  arriving: boolean;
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

/** What the staging pass proposes for a shot, apart from anyone's position. */
export interface StagedShot {
  shotId: string;
  camera: { size: string | null; angle: string | null; move: string | null; toward: string | null };
  transition: { kind: string; reason: string } | null;
  frame: StageFrameItem[];
  performances: StagePerformance[];
}

/** One scene as staged: readable without a plan, and without a single position. */
export interface StagedScene {
  sceneId: string;
  look: { time: string | null; light: string | null };
  shots: StagedShot[];
  /** Everyone the staging names, in its order. */
  cast: string[];
  /** The staging's own words for what it names by id (never shown as an id). */
  names: Record<string, string>;
  /** Ids of its things. */
  things: string[];
}

/** One shot with its verified state. */
export interface StageShot extends StagedShot {
  start: StageState;
  end: StageState;
  changes: StageChange[];
  seen: Record<string, StageSeen>;
}

/** One scene of the verified plan. */
export interface StageScene {
  sceneId: string;
  /** `room`: a Background Bible room. `areas`: the staging's own areas; which of them share a room is not known. */
  source: 'room' | 'areas';
  roomId: string | null;
  layoutVersion: number | null;
  /** The script's place, for its name. */
  place: string | null;
  zones: StageZone[];
  openings: StageOpening[];
  objects: StageObject[];
  /** What the layout does not know: `NO_ROOM`, `ROOM_NOT_READ`, `NO_WALLS`, `ZONE_WITHOUT_WALL:<zone>`. */
  gaps: string[];
  names: Record<string, string>;
  things: string[];
  /** The scene before it on the same timeline (null for the first), and the fields that differ from that scene's end. */
  start: { mode: string | null; from: string | null; changes: Array<{ entity: string; attribute: string }> };
  /** The scene's first frame. */
  entry: StageState;
  shots: StageShot[];
  cast: string[];
}

const text = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value : null);
const list = <T>(value: T[] | null | undefined): T[] => (Array.isArray(value) ? value : []);

// --- the staging's proposal --------------------------------------------------------------------------------------------

/** What the staging wrote for a scene, without any position; null when it was never staged. */
export function stagedScene(sceneId: string, entry: Rc3SceneGraphEntry | null | undefined): StagedScene | null {
  const source = entry?.graph?.scene;
  if (!source) return null;
  const names: Record<string, string> = {};
  const name = (id: string | undefined, words: unknown) => {
    const value = text(words);
    if (id && value) names[id] = value;
  };
  for (const z of list(source.geography?.zones)) name(z.zone_id, z.description);
  for (const o of list(source.geography?.openings)) name(o.opening_id, o.description);
  for (const p of list(source.entry?.props)) name(p.prop_id, p.description);
  for (const c of list(source.entry?.characters)) name(c.entity_id, c.name);
  return {
    sceneId,
    look: { time: text(source.look?.time_of_day), light: text(source.look?.light) },
    cast: list(source.entry?.characters).map((c) => c.entity_id),
    things: list(source.entry?.props).map((p) => p.prop_id),
    names,
    shots: list(source.shots).map((shot) => ({
      shotId: shot.shot_id,
      camera: {
        size: text(shot.camera?.size),
        angle: text(shot.camera?.angle),
        move: text(shot.camera?.move),
        toward: text(shot.camera?.toward),
      },
      transition: shot.transition_in?.kind ? { kind: shot.transition_in.kind, reason: shot.transition_in.reason || '' } : null,
      frame: list(shot.in_frame).map((f) => ({ id: f.entity_id, screen: f.screen, depth: f.depth })),
      performances: list(shot.performances).map((p) => ({
        id: p.entity_id,
        intent: p.intent || '',
        startNuance: p.start_nuance || '',
        endNuance: p.end_nuance || '',
        intensity: typeof p.intensity === 'number' ? p.intensity : null,
        gaze: text(p.gaze),
        role: text(p.role),
        reactsTo: text(p.reacts_to),
      })),
    })),
  };
}

// --- the verified plan -------------------------------------------------------------------------------------------------

/** What someone has on them: in hand, worn, or in a pocket. Only the first is held. */
function held(items: Rc3BlockingHeld[] | null | undefined): Pick<StageActor, 'holding' | 'worn' | 'pocket'> {
  const of = (carry: (value: string) => boolean) => list(items).filter((h) => carry(h.carry)).map((h) => h.id);
  return { holding: of((c) => c !== 'worn' && c !== 'pocket'), worn: of((c) => c === 'worn'), pocket: of((c) => c === 'pocket') };
}

const absent = (id: string): StageActor => ({ id, present: false, zone: null, posture: null, movement: undefined, facing: null, doing: undefined, holding: [], worn: [], pocket: [] });

function actorAtStart(a: Rc3BlockingActor): StageActor {
  return {
    id: a.id,
    present: Boolean(a.present),
    zone: text(a.zone),
    posture: text(a.posture),
    movement: a.movement === 'stationary' ? null : text(a.movement),
    facing: text(a.facing),
    doing: a.doing ?? null,
    ...held(a.holding),
  };
}

/** The opening an event means: by its id or, as the server's own engine reads it, by its name. */
function openingOf(openings: StageOpening[], target: string | null): string | null {
  if (!target) return null;
  const words = target.trim().toLowerCase();
  return (openings.find((o) => o.id === target) ?? openings.find((o) => o.label.trim().toLowerCase() === words))?.id ?? null;
}

function changesOf(shot: Rc3BlockingShot, openings: StageOpening[]): StageChange[] {
  return list(shot.changes).flatMap((c): StageChange[] => {
    const base = { kind: c.kind, verb: text(c.verb) ?? '', applied: Boolean(c.applied), waiting: Boolean(c.waiting), atCut: Boolean(c.atCut) };
    if (c.kind === 'reblock') return list(c.moves).map((m) => ({ ...base, actor: text(m.id), target: null, from: text(m.from), to: text(m.to) }));
    const target = text(c.target);
    return [{ ...base, actor: text(c.actor), target: openingOf(openings, target) ?? target, from: text(c.from), to: text(c.to) }];
  });
}

function doorStates(shot: Rc3BlockingShot): Record<string, string | null> {
  return Object.fromEntries(Object.entries(shot.doors ?? {}).map(([id, state]) => [id, text(state)]));
}

/**
 * A shot's end: the start with the plan's own end values over it. The plan lists only the people who differ. How someone is
 * moving and what they are doing at the end is not in it. A door's state at the end is the one the next shot starts with
 * (nothing happens to a door at a cut); in a scene's last shot, a door an accepted event touched is not known, and no door
 * is when an event touched one the plan does not name.
 */
function endState(start: StageState, shot: Rc3BlockingShot, next: Rc3BlockingShot | undefined, changes: StageChange[], openings: StageOpening[]): StageState {
  const actors: Record<string, StageActor> = Object.fromEntries(
    Object.entries(start.actors).map(([id, a]) => [id, { ...a, movement: undefined, doing: undefined }])
  );
  for (const e of list(shot.end)) {
    actors[e.id] = { ...absent(e.id), present: Boolean(e.present), zone: text(e.zone), posture: text(e.posture), facing: text(e.facing), ...held(e.holding) };
  }
  const touched = changes.filter((c) => c.applied && c.kind === 'door').map((c) => c.target);
  const unnamed = touched.some((target) => !openings.some((o) => o.id === target));
  const doors = next
    ? { ...start.doors, ...doorStates(next) }
    : Object.fromEntries(Object.entries(start.doors).map(([id, state]) => [id, unnamed || touched.includes(id) ? null : state]));
  return { actors, doors };
}

/** One scene of the plan for the page; null when the plan has no verified state for it. */
export function verifiedScene(plan: Rc3BlockingScene | null | undefined, staged: StagedScene): StageScene | null {
  const layout = plan?.layout;
  if (!plan || plan.status !== 'ok' || !layout) return null;
  const opening = list(plan.start?.actors);
  // Staging's order first, then anyone only the plan names.
  const known = [...opening.map((a) => a.id), ...list(plan.shots).flatMap((s) => list(s.actors).map((a) => a.id))];
  const cast = [...new Set([...staged.cast.filter((id) => known.includes(id)), ...known])];
  const start = (shot: Rc3BlockingShot): StageState => {
    const here = new Map(list(shot.actors).map((a) => [a.id, actorAtStart(a)]));
    // The plan lists a shot's people; someone it does not list is not in the scene at that point.
    return { actors: Object.fromEntries(cast.map((id) => [id, here.get(id) ?? absent(id)])), doors: doorStates(shot) };
  };
  const planned = list(plan.shots);
  const openings = list(layout.openings).map((o) => ({ id: o.id, label: o.label || '', between: list(o.between) }));
  const proposal = new Map(staged.shots.map((s) => [s.shotId, s]));
  const shots = planned.map((shot, index): StageShot => {
    const from = start(shot);
    const changes = changesOf(shot, openings);
    const own = proposal.get(shot.shotId);
    return {
      shotId: shot.shotId,
      camera: { size: text(shot.camera?.size), angle: text(shot.camera?.angle), move: text(shot.camera?.move), toward: text(shot.camera?.toward) },
      transition: shot.transition ? { kind: shot.transition, reason: own?.transition?.reason ?? '' } : null,
      frame: own?.frame ?? [],
      performances: own?.performances ?? [],
      start: from,
      end: endState(from, shot, planned[index + 1], changes, openings),
      // "Closed partway" only where the door is not known to be closed after it (an older engine closes it).
      changes: changes.map((c) => (c.verb === 'close' && c.to === 'ajar' && c.target && text(planned[index + 1]?.doors?.[c.target]) === 'closed' ? { ...c, to: null } : c)),
      seen: Object.fromEntries(list(shot.actors).filter((a) => a.inFrame).map((a) => [a.id, { view: a.view ?? null, behind: text(a.behind), arriving: Boolean(a.arriving) }])),
    };
  });
  const things = new Set(staged.things);
  for (const shot of planned) for (const a of [...list(shot.actors), ...list(shot.end)]) for (const h of list(a.holding)) things.add(h.id);
  const names: Record<string, string> = { ...staged.names, ...(plan.names ?? {}) };
  for (const a of [...opening, ...planned.flatMap((s) => list(s.actors))]) for (const h of list(a.holding)) if (text(h.label)) names[h.id] ??= h.label;
  return {
    sceneId: plan.sceneId,
    source: layout.source === 'room' ? 'room' : 'areas',
    roomId: text(layout.roomId),
    layoutVersion: typeof layout.layoutVersion === 'number' ? layout.layoutVersion : null,
    place: text(layout.place),
    zones: list(layout.zones).map((z) => ({ id: z.id, label: z.label || '', outside: Boolean(z.outside), wall: z.wall ?? null, anchors: list(z.anchors) })),
    openings,
    objects: list(layout.objects).map((o) => ({ id: o.id, label: o.label || '', wall: o.wall ?? null, order: typeof o.order === 'number' ? o.order : null })),
    gaps: list(layout.gaps),
    names,
    things: [...things],
    start: {
      mode: plan.start?.mode ?? null,
      from: text(plan.start?.from),
      changes: list(plan.start?.changes).map((c) => ({ entity: c.entity, attribute: c.attribute })),
    },
    entry: {
      actors: Object.fromEntries(
        cast.map((id) => {
          const a = opening.find((x) => x.id === id);
          return [id, a ? { ...absent(id), present: Boolean(a.present), zone: text(a.zone), posture: text(a.posture), facing: text(a.facing), ...held(a.holding) } : absent(id)];
        })
      ),
      doors: Object.fromEntries(list(layout.openings).map((o) => [o.id, text(o.state)])),
    },
    shots,
    cast,
  };
}

/** Where the plan leaves a scene: the end of its last shot, or its first frame when it has none. */
export function sceneEnd(scene: StageScene): StageState {
  return scene.shots[scene.shots.length - 1]?.end ?? scene.entry;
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
  // Movement is compared only where the plan says it at both moments.
  const moving = before.movement !== undefined && after.movement !== undefined && before.movement !== after.movement;
  if (before.posture !== after.posture || moving) out.push('posture');
  if (before.facing !== after.facing) out.push('facing');
  const things = (a: StageActor) => JSON.stringify([a.holding, a.worn, a.pocket].map((ids) => [...ids].sort()));
  if (things(before) !== things(after)) out.push('holding');
  return out;
}

/** What the plan does not say about a shot, listed instead of filled in. */
export type StageGap = 'camera_position' | 'zone' | 'facing' | 'camera_toward' | 'things' | 'connection' | 'doors';

export function shotGaps(scene: StageScene, shot: StageShot): StageGap[] {
  const gaps: StageGap[] = ['camera_position'];
  const known = new Set([...scene.zones.map((z) => z.id), ...scene.openings.flatMap((o) => o.between)]);
  const people = (state: StageState) => Object.values(state.actors).filter((a) => a.present);
  const present = people(shot.start);
  if ([...present, ...people(shot.end)].some((a) => !a.zone)) gaps.push('zone');
  if (present.some((a) => !a.facing)) gaps.push('facing');
  if (!shot.camera.toward) gaps.push('camera_toward');
  if (scene.things.length > 0) gaps.push('things');
  if ([...present, ...people(shot.end)].some((a) => a.zone && !known.has(a.zone))) gaps.push('connection');
  if (Object.values(shot.end.doors).some((state) => state === null)) gaps.push('doors');
  return gaps;
}
