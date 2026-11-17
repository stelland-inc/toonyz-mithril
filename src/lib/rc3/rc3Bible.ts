"use client";

/**
 * RC4 E2-3: the client of the owner's Background Bible review API (E2-2), through the `/api/rc3-bible` proxy.
 *
 * Three calls only: the rooms a project's sheets are bound to, one room's review, and one owner decision. Every
 * decision carries `expectedDecisionVersion` (the review it was made on) and a `requestId` (idempotency): the server
 * refuses a stale decision (409 `decision_conflict`) and replays a repeated request instead of deciding twice.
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

export interface Rc3BibleView {
  viewId: string;
  kind?: string;
  evidenceGroup?: string | null;
  imageRef?: string | null;
  faces?: string | null;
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

  constructor(message: string, status: number, code: string | null, currentDecisionVersion: number | null, network = false) {
    super(message);
    this.name = "Rc3BibleError";
    this.status = status;
    this.code = code;
    this.currentDecisionVersion = currentDecisionVersion;
    this.network = network;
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
  };
  if (!response.ok) {
    throw new Rc3BibleError(
      data?.error || "Request failed",
      response.status,
      typeof data?.code === "string" ? data.code : null,
      typeof data?.currentDecisionVersion === "number" ? data.currentDecisionVersion : null
    );
  }
  return data;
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
