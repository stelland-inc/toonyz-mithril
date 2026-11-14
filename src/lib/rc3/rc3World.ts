/**
 * W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order and each scene's
 * timeline. Mirrors the backend `RC3_STORY_TIMELINE_ENABLED`; off by default. Every write goes
 * through the backend.
 */
export function isRc3StoryTimelineEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED === 'true';
}

/** W4 (intent rc3-lasting-state-never-reaches-the-picture): mirrors `RC3_STATE_REFS_ENABLED` (needs W3). */
export function isRc3StateRefsEnabled(): boolean {
  return isRc3WorldStateEnabled() && process.env.NEXT_PUBLIC_RC3_STATE_REFS_ENABLED === 'true';
}

/** W4: one lasting state a direction's shots need, and its sheet if drawn. */
export interface Rc3StateSheetRow {
  assetId: string;
  stateKey: string;
  stateText: string;
  destroyed: boolean;
  shots: string[];
  name: string;
  kind: 'character' | 'background' | 'prop';
  baseImageRef: string | null;
  sheetId: string;
  sheet: { status: 'draft' | 'approved' | 'rejected'; imageRef: string | null; stale: boolean } | null;
}

export interface Rc3StateSheetList {
  states: Rc3StateSheetRow[];
  /** One draw (an image edit), in USD. */
  costUsd: number;
}

/** W8 (intent rc3-relationships-and-personas-are-not-data): mirrors `RC3_RELATIONSHIPS_ENABLED` (needs W3). */
export function isRc3RelationshipsEnabled(): boolean {
  return isRc3WorldStateEnabled() && process.env.NEXT_PUBLIC_RC3_RELATIONSHIPS_ENABLED === 'true';
}

export const RC3_RELATIONSHIP_TYPES = [
  'parent',
  'sibling',
  'spouse',
  'partner',
  'friend',
  'enemy',
  'mentor',
  'superior',
  'other',
] as const;

/** W8: "from" is the "type" of "to" (for example the parent of), with the story's own word. */
export interface Rc3RelationshipInput {
  fromName: string;
  toName: string;
  type: (typeof RC3_RELATIONSHIP_TYPES)[number];
  label: string;
  dynamics: string;
  sourceRefs: string[];
}

export interface Rc3Relationship extends Rc3RelationshipInput {
  relationshipId: string;
  fromKey: string;
  toKey: string;
  inverse: string;
  status: 'draft' | 'approved' | 'retired';
  evidenceStatus: 'source' | 'pd';
}

export interface Rc3RelationshipCandidate extends Omit<Rc3RelationshipInput, 'sourceRefs'> {
  evidenceStatus: string;
  quote: string | null;
}

export const RC3_IDENTITY_KINDS = ['persona', 'possession', 'disguise', 'form'] as const;

/** W8: a persona, possession, disguise or form of one body, with its look and optional voice. */
export interface Rc3IdentityStateInput {
  ownerName: string;
  kind: (typeof RC3_IDENTITY_KINDS)[number];
  label: string;
  look: string;
  voiceId: string;
  sourceRefs: string[];
}

export interface Rc3IdentityState extends Omit<Rc3IdentityStateInput, 'voiceId'> {
  stateId: string;
  ownerKey: string;
  voiceId: string | null;
  status: 'draft' | 'approved' | 'retired';
  evidenceStatus: 'source' | 'pd';
}

/** W7 (intent rc3-abilities-have-no-shape): mirrors `RC3_ABILITIES_ENABLED` (needs W3). */
export function isRc3AbilitiesEnabled(): boolean {
  return isRc3WorldStateEnabled() && process.env.NEXT_PUBLIC_RC3_ABILITIES_ENABLED === 'true';
}

/** W7: what the PD writes about an ability. */
export interface Rc3AbilityProfileInput {
  ownerName: string;
  name: string;
  look: string;
  description: string;
  limits: string;
  powerLevel: number | null;
  initiallyAvailable: boolean;
  sourceRefs: string[];
}

export interface Rc3AbilityProfile extends Rc3AbilityProfileInput {
  abilityId: string;
  ownerKey: string;
  status: 'draft' | 'approved' | 'retired';
  evidenceStatus: 'source' | 'pd';
  effectImageRef?: string | null;
  /** The look the effect reference was drawn from; another look makes it stale. */
  effectLook?: string | null;
}

/** W7: a Character Bible attribute that reads like an ability. */
export interface Rc3AbilityCandidate {
  ownerName: string;
  name: string;
  description: string;
  evidenceStatus: string;
  quote: string | null;
}

/** W3 (intent rc3-lasting-facts-cannot-change-or-end): mirrors the backend `RC3_WORLD_STATE_ENABLED`. */
export function isRc3WorldStateEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED === 'true';
}

/** W2 (intent rc3-entities-have-no-series-identity): mirrors the backend `RC3_ENTITY_REGISTRY_MODE`. */
export type Rc3EntityRegistryMode = 'off' | 'shadow' | 'on';

export function rc3EntityRegistryMode(): Rc3EntityRegistryMode {
  const mode = process.env.NEXT_PUBLIC_RC3_ENTITY_REGISTRY_MODE;
  return mode === 'shadow' || mode === 'on' ? mode : 'off';
}

/** W6 (intent rc3-flashbacks-carry-the-present): mirrors `RC3_TIMELINE_STATE_ENABLED` (needs W1). */
export function isRc3TimelineStateEnabled(): boolean {
  return isRc3StoryTimelineEnabled() && process.env.NEXT_PUBLIC_RC3_TIMELINE_STATE_ENABLED === 'true';
}

/** W6: a flashback's "as of": before the series, or an episode and maybe a scene. */
export type Rc3TimelineAnchor = { start: true } | { projectId: string; sceneId?: string | null };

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

/** W2: C character, L place, I item. */
export type Rc3EntityKind = 'C' | 'L' | 'I';

export interface Rc3Entity {
  entityKey: string;
  kind: Rc3EntityKind;
  key: string;
  name: string;
  names: string[];
  /** `series`: one identity across episodes; `episode`: this name stays in its episode. */
  scope: 'series' | 'episode';
  reason: string;
  /** The IDs each episode used, by project id. */
  projects: Record<string, string[]>;
  /** The name each episode used, by project id. */
  projectNames: Record<string, string>;
}

export type Rc3EntityIssue =
  | { code: 'ID_DRIFT'; entityKey: string; name: string; ids: Record<string, string[]> }
  | { code: 'ID_COLLISION'; id: string; entityKeys: string[]; names: string[] }
  | { code: 'MAYBE_SAME'; kind: 'C'; names: [string, string]; entityKeys: [string, string] }
  | { code: 'SAME_NAME_ITEM'; kind: 'I'; name: string; key: string; projects: string[] };

export interface Rc3EntityReport {
  seriesId: string;
  projectId: string;
  projects: string[];
  summary: { entities: number; recurring: number; episodeOnly: number; projects: number };
  issues: Rc3EntityIssue[];
  /** Recurring entities first, by kind. */
  entities: Rc3Entity[];
  /** The PD's links by kind: name key -> the name key it joins. */
  aliases: Record<Rc3EntityKind, Record<string, string>>;
  /** Name keys the PD marked as different in this episode, by kind. */
  splits: Record<Rc3EntityKind, string[]>;
}

export type Rc3EntityDecision = 'link' | 'unlink' | 'split' | 'unsplit' | 'confirm_item' | 'unconfirm_item';

/** W3: what the PD does to a ledger fact. */
export type Rc3LedgerDecision = 'approve' | 'retire' | 'edit' | 'end' | 'add';

export type Rc3WorldAction =
  | 'episodes'
  | 'order'
  | 'timeline'
  | 'entities'
  | 'entityDecision'
  | 'ledger'
  | 'stateSheets'
  | 'abilities'
  | 'relationships'
  | 'identityStates'
  | 'backgroundViews';

export interface Rc3WorldBody {
  projectId: string;
  order?: string[];
  runId?: string;
  sceneId?: string;
  /** null clears the PD's override. */
  timeline?: Rc3Timeline | null;
  /** W6: a flashback's anchor; {} clears it, absent keeps it. */
  asOf?: Rc3TimelineAnchor | Record<string, never>;
  /** W2: one identity decision; the backend computes the keys from the names. W3: a ledger decision. */
  decision?:
    | Rc3EntityDecision
    | Rc3LedgerDecision
    | 'list'
    | 'draw'
    | 'reject'
    | 'save'
    | 'draw_effect'
    | 'candidates'
    | 'describe'
    | 'remove';
  kind?: Rc3EntityKind;
  name?: string;
  canonical?: string;
  /** W3: the ledger fact, its correction, its end, or a new fact. */
  entryId?: string;
  value?: string;
  detail?: string;
  permanence?: 'permanent' | 'lasting' | 'temporary' | 'scene';
  untilSceneId?: string;
  entityId?: string;
  attribute?: string;
  key?: string;
  sourceRefs?: string[];
  /** W4: the state sheet to list, draw or decide on. */
  directionId?: string;
  assetId?: string;
  stateKey?: string;
  sheetId?: string;
  /** W7: the ability to save or decide on, and its profile. W8: a relationship's or identity state's. */
  abilityId?: string;
  profile?: Rc3AbilityProfileInput | Rc3RelationshipInput | Rc3IdentityStateInput;
  relationshipId?: string;
  stateId?: string;
  /** Intent rc3-one-background-for-every-zone: the background, its view and what the view shows. */
  backgroundId?: string;
  viewName?: string;
  description?: string;
}

/** Intent rc3-one-background-for-every-zone: per-zone background views. */
export function isRc3ZoneViewsEnabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_ZONE_VIEWS_ENABLED === 'true';
}

/** One view of a background for another zone of its place (the hallway outside the door). */
export interface Rc3BackgroundView {
  name: string;
  /** What it shows, in English as staging names the zone; frames match on it. */
  description: string;
  imageRef: string | null;
  drawnAt: number | null;
  /** The background itself was redrawn after this view was drawn from it. */
  stale: boolean;
}

export interface Rc3BackgroundViewList {
  backgroundId: string;
  mediumImageRef: string | null;
  views: Rc3BackgroundView[];
  costUsd: number;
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
