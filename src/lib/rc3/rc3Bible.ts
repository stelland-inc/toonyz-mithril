"use client";

/**
 * RC4 E2-3: the client of the owner's Background Bible review API (E2-2), through the `/api/rc3-bible` proxy.
 *
 * Three calls only: the rooms a project's sheets are bound to, one room's review, and one owner decision. Every
 * decision carries `expectedDecisionVersion` (the review it was made on) and a `requestId` (idempotency): the server
 * refuses a stale decision (409 `decision_conflict`) and replays a repeated request instead of deciding twice.
 *
 * RC4 E2-6 adds four view calls (the room's views; draw and check, both paid and confirmed with the estimate shown;
 * approve or reject a view), each with its own `requestId`, so a repeat is replayed and never paid twice.
 *
 * RC4 E2-4b adds the read (paid, confirmed like a check): an approved view that faces a wall is read into suggestions
 * for the layout, which the owner takes into the wall-order editor (`fromRead`) and saves as before.
 */

export const RC3_BIBLE_CHECKLIST_ITEMS = ["structure", "connectivity", "objects", "spatialConsistency", "views"] as const;
export type Rc3BibleChecklistItem = (typeof RC3_BIBLE_CHECKLIST_ITEMS)[number];

/** The decisions the UI offers. The full-version `propose_change` stays hidden (E2-4 edits objects through
 * `propose_objects` and `edit_draft_objects`); `recommend` is CLI-only. */
export const RC3_BIBLE_UI_ACTIONS = [
  "select_master",
  "approve",
  "approve_change",
  "reject_recommendation",
  "revert",
  "propose_objects",
  "edit_draft_objects",
  "withdraw_change",
] as const;
export type Rc3BibleUiAction = (typeof RC3_BIBLE_UI_ACTIONS)[number];
/** E2-D1: what a frozen room refuses (E2-4: a draft edit moves the current version, so it is frozen too). */
export const RC3_BIBLE_FROZEN_ACTIONS: readonly string[] = [
  "select_master",
  "approve",
  "approve_change",
  "revert",
  "edit_draft_objects",
];

/** RC4 E2-4: a layout object as stored (design §4.5), at the qualitative level: a wall and an order, no coordinates. */
export type Rc3BibleWall = "N" | "E" | "S" | "W";
export interface Rc3BibleObject {
  objectId: string;
  name?: string;
  category?: string;
  description?: string;
  permanence?: string;
  against?: Rc3BibleWall | null;
  order?: number | null;
  continuityEssential?: boolean;
  confidence?: string;
  source?: string;
  evidenceGroup?: string | null;
}

export interface Rc3BibleZone {
  zoneId: string;
  label?: string;
  wall?: string | null;
  anchors?: string[];
  boundary?: boolean;
}

export interface Rc3BibleObjectChange {
  objectId: string;
  change: "added" | "removed" | "moved" | "reordered" | "essential" | "permanence";
  from: unknown;
  to: unknown;
}

/** One object of an E2-4 edit: an existing one by id (wall, order, permanence, essential), or a new one by name. */
export interface Rc3BibleObjectEdit {
  objectId?: string;
  name?: string;
  category?: string;
  description?: string;
  against: Rc3BibleWall | null;
  order: number | null;
  permanence?: string;
  continuityEssential?: boolean;
  /** E2-4 Q8: the owner moved this object (not merely renumbered); a hint for its confidence, never stored. */
  moved?: boolean;
  /** RC4 E2-4b (S-1): taken from a view read's suggestion; checked by the server, never stored. */
  fromRead?: Rc3BibleReadHint;
}

/** RC4 E2-4b: which read and which of its elements an edited object was taken from. */
export interface Rc3BibleReadHint {
  viewId: string;
  readId: string;
  index: number;
}

export type Rc3BibleCheckStatus = "clear" | "open" | "not_computable";

export interface Rc3BibleCheck {
  code: string;
  status: Rc3BibleCheckStatus;
  reason: string;
  items?: Array<Record<string, unknown>>;
  /** RC4 E2-4.2: the reason's stable id and the values its sentence names (absent from older backends). */
  reasonKey?: string;
  params?: Record<string, unknown>;
}

export interface Rc3BibleChecklistEntry {
  status: "ok" | "issue";
  note: string | null;
}

export interface Rc3BibleChecklist {
  version: number;
  items: Record<Rc3BibleChecklistItem, Rc3BibleChecklistEntry>;
  by: string;
  at: string;
}

export interface Rc3BibleApproval {
  state?: "draft" | "approved";
  by?: string | null;
  at?: string | null;
  version?: number | null;
  reason?: string;
  override?: { reason: string; codes: string[] } | null;
}

export interface Rc3BibleImpact {
  projects?: string[];
  sheets?: string[];
  scenes?: number | null;
  shots?: number | null;
  staleFrames?: number | null;
  staleClips?: number | null;
  resolvesThroughRoom?: boolean;
}

export interface Rc3BibleVersion {
  version: number;
  kind?: string;
  reason?: string;
  basedOn?: number | null;
  approval?: Rc3BibleApproval;
  impact?: Rc3BibleImpact;
  objects?: Rc3BibleObject[];
  zones?: Rc3BibleZone[];
  changes?: Rc3BibleObjectChange[];
}

/** RC4 E2-6: one finding of a view's check against the layout. */
export interface Rc3BibleViewFinding {
  code: 'ENV_VIEW_CONFLICT' | 'ENV_OBJECT_DUPLICATED' | 'ENV_VIEW_EXTRA' | string;
  element?: string;
  expected?: number;
  shown?: number;
  kind?: string;
}

/** RC4 E2-6: a view's newest check (stored in its own document; the server attaches it to the view). */
export interface Rc3BibleViewCheck {
  checkId: string;
  at?: string;
  layoutVersion?: number | null;
  model?: string;
  findings: Rc3BibleViewFinding[];
  people?: number;
  costUsd?: number;
}

export interface Rc3BibleView {
  viewId: string;
  kind?: string;
  evidenceGroup?: string | null;
  imageRef?: string | null;
  faces?: string | null;
  /** RC4 E2-6 (absent from older backends). */
  checkStatus?: string;
  cameraPose?: { standsAt?: string | null; yaw?: number | null; hfov?: number | null; confidence?: string } | null;
  approval?: {
    state?: 'draft' | 'approved' | 'rejected';
    by?: string;
    at?: string;
    reason?: string;
    checkId?: string | null;
    override?: { reason: string; codes: string[] } | null;
  };
  drawn?: { by?: string; at?: string; model?: string; note?: string | null; costUsd?: number } | null;
  latestCheck?: Rc3BibleViewCheck | null;
}

// --- RC4 E2-6: the room's views ------------------------------------------------------------------------------------

export const RC3_BIBLE_WALLS = ['N', 'E', 'S', 'W'] as const;
export type Rc3BibleCoverageState = 'approved' | 'drafted' | 'uncovered';

export interface Rc3BibleViewProposal {
  wall: Rc3BibleWall;
  pose: { standsAt: string; yaw: number; hfov: number; confidence: string };
  expectedObjects: Array<{ objectId: string; name: string; category?: string; order?: number | null }>;
  finish: string | null;
  needsNote: boolean;
}

export interface Rc3BibleRoomViews {
  root: string;
  envId: string;
  roomId: string;
  canDecide: boolean;
  frozen: boolean;
  layoutVersion: number;
  coverage: Record<Rc3BibleWall, { state: Rc3BibleCoverageState; viewIds: string[] }>;
  views: Rc3BibleView[];
  proposals: Rc3BibleViewProposal[];
  masterViewId: string | null;
  models: {
    image: string | null;
    vision: string | null;
    drawUsd: number | null;
    checkUsd: number | null;
    /** RC4 E2-4b (absent from older backends). */
    readUsd?: number | null;
  };
  /** RC4 E2-4b: each read approved view's newest read with its suggestions (absent from older backends). */
  reads?: Record<string, Rc3BibleViewRead>;
}

// --- RC4 E2-4b: reading a view into suggestions --------------------------------------------------------------------

export type Rc3BibleSuggestionKind = 'confirmed' | 'new' | 'conflict' | 'ambiguous';

/** One element a read saw, against the room's current layout (derived by the server, never stored). */
export interface Rc3BibleSuggestion {
  index: number;
  element: string;
  identity: string;
  side: 'far' | 'left' | 'right';
  against: Rc3BibleWall;
  kind: Rc3BibleSuggestionKind;
  /** confirmed and conflict: the layout object it matches. */
  objectId?: string;
  /** new and movable conflict: the order at the end of its wall (D-10). */
  order?: number;
  /** new: the category and description it would get. */
  category?: string;
  description?: string;
  /** conflict: the wall the object stands on now, and whether a zone anchors it (then it cannot move). */
  from?: Rc3BibleWall | null;
  anchored?: boolean;
  /** ambiguous: the objects it could be. */
  candidates?: string[];
}

export interface Rc3BibleViewRead {
  readId: string;
  viewId: string;
  faces: Rc3BibleWall;
  at?: string;
  model?: string;
  promptVersion?: string;
  layoutVersion?: number | null;
  costUsd?: number;
  light?: string | null;
  suggestions: Rc3BibleSuggestion[];
}

export type Rc3BibleViewReadBody = Rc3BibleViewCheckBody;

export interface Rc3BibleViewDrawBody {
  root: string;
  envId: string;
  roomId: string;
  wall: Rc3BibleWall;
  note?: string;
  requestId: string;
  confirmCostUsd: number;
}

export interface Rc3BibleViewCheckBody {
  root: string;
  envId: string;
  roomId: string;
  viewId: string;
  requestId: string;
  confirmCostUsd: number;
}

export type Rc3BibleViewAction = 'approve_view' | 'reject_view';

export interface Rc3BibleViewDecisionBody {
  root: string;
  envId: string;
  roomId: string;
  action: Rc3BibleViewAction;
  viewId: string;
  requestId: string;
  reason: string;
  overrideReason?: string;
}

/** What a paid view action or a view decision answers: a drawing's `viewId`, a check's `findings`, a decision's
 * `approval`; `state` is `done` or `failed` (a replay of a failure); `replayed` when it is a repeat. */
export interface Rc3BibleViewResult {
  action?: string;
  state?: 'done' | 'failed';
  viewId?: string;
  wall?: string;
  checkId?: string;
  findings?: Rc3BibleViewFinding[];
  people?: number;
  /** RC4 E2-4b: a read's id, whether it was answered from an earlier read (no charge), and how many elements. */
  readId?: string;
  cached?: boolean;
  elements?: number;
  costUsd?: number | null;
  error?: string;
  approval?: Rc3BibleView['approval'];
  replayed?: boolean;
}

export interface Rc3BibleDecisionEntry {
  n: number;
  kind: string;
  by: string;
  at: string;
  reason: string;
}

export interface Rc3BibleRecommendation {
  group?: string;
  status?: string;
  reasons?: string[];
}

export interface Rc3BibleRoom {
  roomId: string;
  name?: string | Record<string, string> | null;
  currentVersion?: number;
  pendingVersion?: number | null;
  decisionVersion?: number;
  approval?: Rc3BibleApproval;
  masterSelection?: {
    state?: string;
    group?: string | null;
    viewId?: string | null;
    candidates?: string[];
    recommendation?: Rc3BibleRecommendation | null;
  };
  reviewChecklist?: Rc3BibleChecklist | null;
}

export interface Rc3BibleRoomReview {
  root: string;
  envId: string;
  roomId: string;
  ownerId: string | null;
  canDecide: boolean;
  decisionVersion: number;
  frozen: boolean;
  allowedActions: string[];
  room: Rc3BibleRoom;
  currentVersion: Rc3BibleVersion | null;
  pendingVersion: Rc3BibleVersion | null;
  views: Rc3BibleView[];
  decisions: Rc3BibleDecisionEntry[];
  evidence: Record<string, Record<string, unknown>>;
  checks: { current: Rc3BibleCheck[]; pending: Rc3BibleCheck[] | null };
  reviewChecklist: Rc3BibleChecklist | null;
  approvedBeforeChecklist: boolean;
  impact: Rc3BibleImpact;
  /** RC4 E2-6: whether the view routes answer here (absent from older backends: no views section). */
  viewsEnabled?: boolean;
}

export interface Rc3BibleProjectRoom {
  backgroundId: string;
  root: string;
  envId: string;
  roomId: string;
  bindingId?: string;
  role?: string;
  state?: string;
  verified?: boolean;
  roomApproval?: string;
  roomName?: string | Record<string, string> | null;
}

export interface Rc3BibleProjectRooms {
  projectId: string;
  roots: string[];
  rooms: Rc3BibleProjectRoom[];
}

export interface Rc3BibleDecisionBody {
  root: string;
  envId: string;
  roomId: string;
  action: Rc3BibleUiAction;
  expectedDecisionVersion: number;
  requestId: string;
  reason: string;
  group?: string;
  viewId?: string;
  checklist?: Record<Rc3BibleChecklistItem, "ok" | { status: "issue"; note: string }>;
  overrideReason?: string;
  version?: number;
  to?: number;
  /** RC4 E2-4: every object of the edited layout, and the change kind. */
  objects?: Rc3BibleObjectEdit[];
  kind?: "correction" | "renovation";
}

export interface Rc3BibleDecisionResult {
  decision: { n: number; kind: string; by: string; at: string; reason: string } | null;
  decisionVersion: number;
  unchanged: boolean;
  roomPath: string;
  replayed: boolean;
  written: string[];
}

/** A refused or failed call. `network` is true when no answer came back (the request may or may not have landed). */
export class Rc3BibleError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly currentDecisionVersion: number | null;
  readonly network: boolean;
  /** RC4 E2-6: the current estimate of a refused paid action (`cost_changed`), and what a failed one already cost. */
  readonly estimateUsd: number | null;
  readonly costUsd: number | null;

  constructor(
    message: string,
    status: number,
    code: string | null,
    currentDecisionVersion: number | null,
    network = false,
    extra: { estimateUsd?: number | null; costUsd?: number | null } = {}
  ) {
    super(message);
    this.name = "Rc3BibleError";
    this.status = status;
    this.code = code;
    this.currentDecisionVersion = currentDecisionVersion;
    this.network = network;
    this.estimateUsd = typeof extra.estimateUsd === "number" ? extra.estimateUsd : null;
    this.costUsd = typeof extra.costUsd === "number" ? extra.costUsd : null;
  }
}

/** The documented "the review is not available here" answer of the E2-2 gate: 404 with code `not_found`. */
export function isReviewUnavailable(error: unknown): boolean {
  return error instanceof Rc3BibleError && error.status === 404 && error.code === "not_found";
}

/** A fresh idempotency key, within the server's `^[A-Za-z0-9_-]{8,64}$`. */
export function newRequestId(): string {
  const random =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 14)}`;
  return `rq_${random}`.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 64);
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/rc3-bible${path}`, init);
  } catch (error) {
    throw new Rc3BibleError(error instanceof Error ? error.message : "Network error", 0, null, null, true);
  }
  const data = (await response.json().catch(() => ({}))) as T & {
    error?: string;
    code?: string;
    currentDecisionVersion?: number;
    estimateUsd?: number;
    costUsd?: number;
  };
  if (!response.ok) {
    throw new Rc3BibleError(
      data?.error || "Request failed",
      response.status,
      typeof data?.code === "string" ? data.code : null,
      typeof data?.currentDecisionVersion === "number" ? data.currentDecisionVersion : null,
      false,
      { estimateUsd: data?.estimateUsd, costUsd: data?.costUsd }
    );
  }
  return data;
}

const postJson = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** RC4 E2-6: the room's coverage per wall, views with their newest check, proposals, models and estimates. */
export function fetchRoomViews(root: string, envId: string, roomId: string): Promise<Rc3BibleRoomViews> {
  return call<Rc3BibleRoomViews>(`/views?${new URLSearchParams({ root, envId, roomId })}`);
}

/** RC4 E2-6: draw one uncovered wall (paid). `confirmCostUsd` must be the estimate the owner was shown. */
export function postViewDraw(body: Rc3BibleViewDrawBody): Promise<Rc3BibleViewResult> {
  return call<Rc3BibleViewResult>("/views/draw", postJson(body));
}

/** RC4 E2-6: check one draft view against the layout (paid). */
export function postViewCheck(body: Rc3BibleViewCheckBody): Promise<Rc3BibleViewResult> {
  return call<Rc3BibleViewResult>("/views/check", postJson(body));
}

/** RC4 E2-4b: read one approved view into suggestions (paid; an image read before is answered at no charge). */
export function postViewRead(body: Rc3BibleViewReadBody): Promise<Rc3BibleViewResult> {
  return call<Rc3BibleViewResult>("/views/read", postJson(body));
}

/** RC4 E2-6: approve or reject one draft view. */
export function postViewDecision(body: Rc3BibleViewDecisionBody): Promise<Rc3BibleViewResult> {
  return call<Rc3BibleViewResult>("/views/decision", postJson(body));
}

export function fetchProjectRooms(projectId: string): Promise<Rc3BibleProjectRooms> {
  return call<Rc3BibleProjectRooms>(`/project-rooms?${new URLSearchParams({ projectId })}`);
}

export function fetchRoomReview(root: string, envId: string, roomId: string): Promise<Rc3BibleRoomReview> {
  return call<Rc3BibleRoomReview>(`/room?${new URLSearchParams({ root, envId, roomId })}`);
}

export function postRoomDecision(body: Rc3BibleDecisionBody): Promise<Rc3BibleDecisionResult> {
  return call<Rc3BibleDecisionResult>("/decisions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
