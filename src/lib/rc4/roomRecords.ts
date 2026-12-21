"use client";

/**
 * S3-302: the client of the room page's API (`app/api/routes/rc4_room_records.py`), through the
 * `/api/rc4-room-records` proxy.
 *
 * The page sends intents, never operations: accept one wall, answer one count question with the units kept, approve or
 * discard the pending version with a reason, or bring an existing Bible room in as suggestions. Every write carries the
 * number of decisions the page read (`decisions`): the server refuses a write made on an older reading (409 `STALE`)
 * and works the operations out itself. Every write has its own `requestId` (idempotency).
 */

import { newRequestId } from "@/lib/rc3/rc3Bible";

export { newRequestId };

export type RoomWallId = "N" | "E" | "S" | "W";
export const ROOM_WALLS: readonly RoomWallId[] = ["N", "E", "S", "W"];
export type RoomOrigin = "source" | "design" | "suggested" | "unknown";
/** A word value: its English and Korean text (either may be missing). */
export type RoomText = { en?: string; ko?: string };

/** One value as the page reads it: the decided `value`, what is `stated` (a suggestion included), and its origin. */
export interface RoomValue<T = unknown> {
  value: T | null;
  stated: T | null;
  origin: RoomOrigin;
  differsFromStory: boolean;
}

export interface RoomObject {
  objectId: string;
  kindKey: string;
  category: string;
  inQuestion: boolean;
  decided: boolean;
  name: RoomValue<RoomText>;
  colour: RoomValue<RoomText>;
  look: RoomValue<RoomText>;
  wall: RoomValue<string>;
  order: RoomValue<string>;
  slot: RoomValue<string>;
  mount: RoomValue<string>;
  // Structural objects only.
  kind?: RoomValue<string>;
  glazing?: RoomValue<string>;
  hinge?: RoomValue<string>;
  opens?: RoomValue<string>;
  opening?: RoomValue<string>;
  covering?: RoomValue<string>;
  leadsTo?: RoomValue<string>;
}

export interface RoomWall {
  wallId: RoomWallId;
  label: RoomValue<RoomText>;
  finish: RoomValue<RoomText>;
  objects: RoomObject[];
  /** What "accept this wall" would apply; empty when nothing on the wall is a suggestion. Never sent back. */
  accept: unknown[];
}

export interface RoomCountConstraint {
  constraintId: string;
  type: "count";
  stated: RoomValue<RoomText>;
  kindKey: string;
  equals: number;
  listed: number;
}

export interface RoomRelationConstraint {
  constraintId: string;
  type: "relation";
  stated?: RoomValue<RoomText>;
  a: string;
  is: string;
  b: string;
}

export type RoomConstraint = RoomCountConstraint | RoomRelationConstraint;

export interface RoomQuestion {
  questionId: string;
  kindKey: string;
  objects: string[];
  note?: string;
}

export interface RoomBlock {
  code: string;
  objectId?: string;
  constraintId?: string;
  questionId?: string;
  kindKey?: string;
  equals?: number;
  listed?: number;
  /** World builder: the placement a pack check names (PACK_SIZE_CONFLICT, PACK_NO_DESIGN, PACK_WALL). */
  id?: string;
}

export type RoomPageState = "ready" | "none" | "broken" | "gate_closed";

/** Slice 2: one place pack entry as the page shows it (its origin and when it was written, never who). */
export type RoomPackEntry<T> = T & { origin: "design" | "suggested"; at: string };
export type RoomPackKind = "room" | "openings" | "objects" | "zones" | "bindings" | "views" | "items" | "designs";
export interface RoomPackView {
  viewId: string;
  imageRef: string;
  role: "master" | "view" | "plate";
  faces: string | null;
  /** `back`: how far behind this camera the picture was drawn from (metres). */
  pose: { x: number; y: number; z: number; yaw: number; hfov: number; pitch?: number; back?: number };
  peopleCheck: "pass" | "fail" | null;
  lookOnly: boolean;
  size?: number[] | null;
  crops?: Record<string, number[]>;
  baseImageRef?: string | null;
  /** World builder (W7): the layout and designs the picture was approved against. */
  basis?: { layout: string; designs: Record<string, string> } | null;
}
/** World builder: what an object looks like and how big it is (metres); one design, any number of placements. */
export interface RoomPackDesign {
  designId: string;
  name: string;
  category: "furniture" | "fixture" | "structural" | "prop" | "decor";
  size: { w: number; d: number; h: number } | null;
  material: string | null;
  colour: string | null;
  look: string | null;
  front: string | null;
  back: string | null;
  reference: { kind: "picture"; imageRef: string } | { kind: "crop"; viewId: string; objectId?: string } | null;
}
/** World builder: where one instance stands: its unturned footprint (`box`, centred where it stands), its height range,
 * the compass direction its front faces (`rotation`, 0 = north), how it is fixed, the wall (polygon edge) it hangs on. */
export interface RoomPackPlacement {
  objectId: string;
  box: number[];
  z: number[];
  designId?: string | null;
  rotation?: number | null;
  anchor?: "floor" | "wall" | "ceiling" | null;
  wall?: number | null;
}
export interface RoomPackOpening {
  openingId: string;
  objectId?: string | null;
  kind: "door" | "arch";
  label: string;
  span: number[][];
  hinge: number[] | null;
  leadsTo: string;
  swingInto: string | null;
  height: number;
  stagingIds: string[];
}
/** Slice 2: the room's place pack: its layout, doorways, zones, pictures and items. */
export interface RoomPack {
  frameId: string;
  room: RoomPackEntry<{ polygon: number[][]; height: number; floor?: string | null; ceiling?: string | null }> | null;
  openings: RoomPackEntry<RoomPackOpening>[];
  objects: RoomPackEntry<RoomPackPlacement>[];
  zones: RoomPackEntry<{ zoneId: string; label: string | null; point: number[] | null; lying?: number[] | null; leadsTo: string | null }>[];
  bindings: RoomPackEntry<{ assetId: string }>[];
  views: RoomPackEntry<RoomPackView>[];
  items: RoomPackEntry<{ objectId: string; itemId: string }>[];
  designs?: RoomPackEntry<RoomPackDesign>[];
  /** How many entries are still suggestions (each must be accepted before the room can be approved). */
  suggested: number;
  /** World builder (W7): pictures approved against an earlier layout: never used until confirmed. */
  staleViews?: string[];
}

/** One room record as the page shows it (schema `rc4.room_page.v1`). */
export interface RoomPage {
  schema?: string;
  state: RoomPageState;
  roomKey: string;
  approved: number | null;
  pending: number | null;
  /** The number of decisions read; sent back with every write. */
  decisions: number;
  /** Slice 2: the place pack, when the room has one (schema v2). */
  pack?: RoomPack;
  shown?: number | null;
  name: RoomValue<RoomText> | null;
  roomType?: string;
  setting?: string;
  walls: RoomWall[];
  unplaced: RoomObject[];
  constraints: RoomConstraint[];
  questions: RoomQuestion[];
  counts?: Record<string, number>;
  blocking: RoomBlock[];
  approvable: boolean;
  /** CD-29: whether approving and discarding are offered on this server yet (absent: not offered). */
  available?: { approve: boolean; discard: boolean };
}

export interface RoomRecordSummary {
  roomKey: string;
  state: RoomPageState;
  name: RoomValue<RoomText> | null;
  approved: number | null;
  pending: number | null;
}

export interface ExistingRoom {
  envId: string;
  roomId: string;
  name: unknown;
  currentVersion: number | null;
}

export interface RoomRecordList {
  records: RoomRecordSummary[];
  rooms: ExistingRoom[];
}

export interface RoomImportResult {
  roomKey: string;
  [key: string]: unknown;
}

/** A refused or failed call. `network` is true when no answer came back (the request may or may not have landed). */
export class RoomRecordsError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly network: boolean;

  constructor(message: string, status: number, code: string | null, network = false) {
    super(message);
    this.name = "RoomRecordsError";
    this.status = status;
    this.code = code;
    this.network = network;
  }
}

/** The server's answer that room records are off: the page is hidden entirely. */
export function isRoomRecordsOff(error: unknown): boolean {
  return error instanceof RoomRecordsError && error.status === 404 && error.code === "room_records_off";
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/rc4-room-records${path}`, init);
  } catch (error) {
    throw new RoomRecordsError(error instanceof Error ? error.message : "Network error", 0, null, true);
  }
  const data = (await response.json().catch(() => ({}))) as T & { error?: string; code?: string };
  if (!response.ok) {
    throw new RoomRecordsError(
      data?.error || "Request failed",
      response.status,
      typeof data?.code === "string" ? data.code : null
    );
  }
  return data;
}

const postJson = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** What every write about one record carries. */
export interface RoomWriteBase {
  projectId: string;
  roomKey: string;
  decisions: number;
}

export function fetchRoomRecords(projectId: string): Promise<RoomRecordList> {
  return call<RoomRecordList>(`?${new URLSearchParams({ project_id: projectId })}`);
}

export function fetchRoomRecord(projectId: string, roomKey: string): Promise<RoomPage> {
  return call<RoomPage>(`/record?${new URLSearchParams({ project_id: projectId, room_key: roomKey })}`);
}

/** Bring an existing Bible room in as suggestions (a new record; the existing room is only read). */
export function postImportRoom(body: { projectId: string; envId: string; roomId: string }): Promise<RoomImportResult> {
  const { projectId, envId, roomId } = body;
  return call<RoomImportResult>("/import", postJson({ projectId, envId, roomId, requestId: newRequestId() }));
}

/** Decide every suggestion on one wall (the units of an open count question left out). */
export function postAcceptWall(body: RoomWriteBase & { wall: RoomWallId }): Promise<unknown> {
  const { projectId, roomKey, decisions, wall } = body;
  return call("/accept-wall", postJson({ projectId, roomKey, requestId: newRequestId(), decisions, wall }));
}

/** Answer a count question: the units kept; every other unit it asks about is rejected. */
export function postAnswerCount(body: RoomWriteBase & { questionId: string; keep: string[] }): Promise<unknown> {
  const { projectId, roomKey, decisions, questionId, keep } = body;
  return call(
    "/answer-count",
    postJson({ projectId, roomKey, requestId: newRequestId(), decisions, questionId, keep: [...keep] })
  );
}

/** Slice 2: accept or remove one place pack entry of the pending version, or accept every suggestion. */
export function postPackDecision(
  body: RoomWriteBase & { action: "accept" | "remove" | "accept_all"; kind?: RoomPackKind; entryId?: string }
): Promise<unknown> {
  const { projectId, roomKey, decisions, action, kind = "", entryId = "" } = body;
  return call("/pack", postJson({ projectId, roomKey, requestId: newRequestId(), decisions, action, kind, entryId }));
}

/** Review H5: a measured layout a place pack can be brought in from: its place and its rooms by their names. */
export interface RoomPackSource {
  placeKey: string;
  rooms: { worldRoomId: string; label: string }[];
}

/** Re-review N-2: a story background a place may be (its asset and its sheet's name). */
export interface RoomPackBackground {
  assetId: string;
  name: string;
}

export function fetchPackSources(projectId: string): Promise<{ sources: RoomPackSource[]; backgrounds?: RoomPackBackground[] }> {
  return call<{ sources: RoomPackSource[]; backgrounds?: RoomPackBackground[] }>(
    `/pack-sources?${new URLSearchParams({ project_id: projectId })}`
  );
}

/** Review H5: bring one measured room in as suggestions; `linked` names the record of every connected space. */
export function postPackImport(
  body: RoomWriteBase & { placeKey: string; worldRoomId: string; linked: Record<string, string> }
): Promise<unknown> {
  const { projectId, roomKey, decisions, placeKey, worldRoomId, linked } = body;
  return call(
    "/pack-import",
    postJson({ projectId, roomKey, requestId: newRequestId(), decisions, placeKey, worldRoomId, linked: { ...linked } })
  );
}

/** World builder review H2: an entry written in the same change as another (a design and its placement). */
export interface RoomPackSetEntry {
  kind: RoomPackKind;
  value: Record<string, unknown>;
}

/** Review H5: the owner sets one place pack entry as their own design; `also`: entries written in the same change. */
export function postPackSet(
  body: RoomWriteBase & { kind: RoomPackKind; value: Record<string, unknown>; also?: RoomPackSetEntry[] }
): Promise<unknown> {
  const { projectId, roomKey, decisions, kind, value, also } = body;
  return call("/pack-set", postJson({ projectId, roomKey, requestId: newRequestId(), decisions, kind, value, also: also ?? [] }));
}

/** World builder: the newest Direction's story spots and staging doors of the scenes set in this room's places. */
export interface RoomPackStaging {
  direction: boolean;
  places: string[];
  zones: { zoneId: string; label: string; shots: string[] }[];
  doors: { stagingId: string; label: string; shots: string[] }[];
}

export function fetchPackStaging(projectId: string, roomKey: string, runId: string): Promise<RoomPackStaging> {
  return call<RoomPackStaging>(
    `/pack-staging?${new URLSearchParams({ project_id: projectId, room_key: roomKey, run_id: runId })}`
  );
}

/** World builder (W7): the owner says a stale picture still shows the place as it is now. */
export function postPackConfirm(body: RoomWriteBase & { viewId: string }): Promise<unknown> {
  const { projectId, roomKey, decisions, viewId } = body;
  return call("/pack-confirm", postJson({ projectId, roomKey, requestId: newRequestId(), decisions, viewId }));
}

/** Re-review R-1: start this room's place pack by hand: a layout of its own, or a connected place's (`joinRoomKey`). */
export function postPackStart(body: RoomWriteBase & { joinRoomKey?: string }): Promise<unknown> {
  const { projectId, roomKey, decisions, joinRoomKey = "" } = body;
  return call("/pack-start", postJson({ projectId, roomKey, requestId: newRequestId(), decisions, joinRoomKey }));
}

/** Review H5: a record for a connected space no story background describes (named by the owner). */
export function postNewSpace(body: { projectId: string; name: string }): Promise<{ roomKey: string }> {
  return call<{ roomKey: string }>("/new-space", postJson({ ...body, requestId: newRequestId() }));
}

/** Approve or discard the pending version, with the owner's reason. */
export function postRoomDecision(
  action: "approve" | "discard",
  body: RoomWriteBase & { version: number; reason: string }
): Promise<unknown> {
  const { projectId, roomKey, decisions, version, reason } = body;
  return call(`/${action}`, postJson({ projectId, roomKey, requestId: newRequestId(), decisions, version, reason }));
}
