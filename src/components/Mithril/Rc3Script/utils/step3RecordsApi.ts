'use client';

/**
 * Stream G wave 1 (M1-9, S3-201): the Step 3 record routes (K-2) the character page calls, through the Next proxy
 * `/api/rc3-step3-records`. Shapes as the M1 Store keeps them (`rc3_step3_records`, `rc3_step3_facts`). Who asks is the
 * session's: no request carries a writer or a time.
 */

export type Step3Origin = 'source' | 'design' | 'suggested' | 'unknown';
export type Step3Text = { ko?: string; en?: string };

export interface Step3Evidence {
  episode: string;
  paragraph: string;
  fingerprint: string;
  quote: string;
}

export interface Step3Other {
  kind: string;
  value: { text: Step3Text | null; origin: Step3Origin; evidence: Step3Evidence | null };
  by: string;
  at: string;
  reason: string;
  settled: boolean;
}

export interface Step3Fact {
  text: Step3Text | null;
  origin: Step3Origin;
  evidence: Step3Evidence | null;
  by: string | null;
  at: string | null;
  suggestedBy: string | null;
  override: { text: Step3Text; by: string; at: string; reason: string } | null;
  others: Step3Other[];
}

export type Step3Facts = Record<string, Step3Fact | Step3Fact[] | undefined>;

export interface Step3State {
  stateKey: string;
  kind: 'age' | 'outfit' | 'transformation' | 'condition';
  label: Step3Text;
  ageCategory: string | null;
  modifies: string | null;
  appearance: Step3Facts;
  appliesTo: string;
  sheet: { cardId: string } | null;
}

export interface Step3Record {
  recordKey: string;
  kind: string;
  names: { display: Step3Text; aliases: unknown[] };
  role?: { value: string; origin: string } | null;
  shared?: Step3Facts;
  visualReference?: string | null;
  states?: Step3State[];
  behaviour?: Record<string, Step3Fact[]>;
}

/** One record as the page reads it (the backend's `page_record`). */
export interface Step3PageRecord {
  recordKey: string;
  readable: boolean;
  changeable: boolean;
  content: Step3Record | null;
  approvedVersion: number | null;
  pendingVersion: number | null;
  decisions: number;
  waiting: string[];
  approvedParts: string[];
}

/** A resolver question (M1-4 `resolve(...)["questions"]`): an entry whose IDs it could not match for certain. */
export interface Step3Question {
  name: string;
  type: string;
  role: string | null;
  from: string;
  ids: Array<{
    id: string;
    ageCategory: string | null;
    why: string;
    candidates: Array<{ recordKey: string; stateKey: string | null; why: string }>;
  }>;
}

export interface Step3Available {
  read: boolean;
  change: boolean;
  approve: boolean;
  answer: boolean;
  /** FRR-5: whether this person may make the first records here (owner, writer, approver; not a series project). */
  start: boolean;
}

/** The cards filled from the story (owner decision 2026-12-19): what the last paid call did, and the guesses it kept. */
export interface Step3Fill {
  fillId: string;
  status: 'running' | 'done' | 'failed';
  startedAt: string | null;
  error: string | null;
  /** How many fields the story stated, and how many the call could only guess. */
  stated: number;
  guessed: number;
  /** The fields still open that a guess is kept for: putting them on the card is free. */
  guesses: Record<string, Record<string, string[]>>;
}

/** A card an earlier episode of the series decided, as it can be brought in here. */
export interface Step3CarryOffer {
  recordKey: string;
  fromProjectId: string;
  title: string | null;
  episodeNumber: number | null;
}

export interface Step3RecordList {
  records: Step3PageRecord[];
  more: boolean;
  questions: Step3Question[];
  available: Step3Available;
  /** Which version of each person this episode uses: `{recordKey: {stateKey: [script ID]}}`. Absent: an older server. */
  uses?: Record<string, Record<string, string[]>>;
  fill?: Step3Fill | null;
  /** The project's objects with the script IDs each stands for. Absent: this server asks no approval for an object. */
  items?: Array<Step3PageRecord & { ids: string[] }>;
  /** The cards that came from an earlier episode, by record. */
  carried?: Record<string, { title?: string | null; episodeNumber?: number | null }>;
}

/**
 * S3-207 (G-03): one scene of a run's script with the records in it, in the order its lines name them, and the versions
 * (states) its IDs stand for (`GET /rc3-step3-records/cast`). No script ID is in it.
 */
export interface Step3CastScene {
  sceneId: string;
  /** The scene's place in the script, from 1. */
  number: number;
  cast: Array<{ recordKey: string; stateKeys: string[] }>;
}

export interface Step3Cast {
  scenes: Step3CastScene[];
}

/** The PD's own operations (the backend's `PAGE_OPERATIONS`). */
export type Step3Op =
  | { op: 'design'; where: string; text: Step3Text }
  | { op: 'accept'; where: string; text?: Step3Text }
  | { op: 'reject'; where: string; reason?: string }
  | { op: 'override'; where: string; text: Step3Text; reason: string }
  | { op: 'choose'; where: string; text: Step3Text; reason?: string }
  /** CC-5 (outfit switch): one more outfit for an age; the server makes the state. */
  | { op: 'addState'; kind: 'outfit'; modifies: string; label: Step3Text; outfit?: Step3Text }
  /** Owner decision 2026-12-19: the same person in another condition (cut hair, a bandaged leg); `look`: what differs. */
  | { op: 'addState'; kind: Step3VersionKind; modifies: string; label: Step3Text; look: Record<string, Step3Text> };

export type Step3VersionKind = 'outfit' | 'condition' | 'transformation';

export type Step3Reply =
  | { answer: 'same'; recordKey: string; states: Record<string, string | null> }
  | { answer: 'new'; ids?: string[] }
  | { answer: 'not_same'; recordKey: string; ids?: string[] };

/** A refusal the page words itself: the route's `code` and the HTTP status. */
export class Step3RecordsError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined
  ) {
    super(code || `status ${status}`);
    this.name = 'Step3RecordsError';
  }
}

const BASE = '/api/rc3-step3-records';

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  const data = (await response.json().catch(() => ({}))) as T & { code?: string };
  if (!response.ok) throw new Step3RecordsError(response.status, (data as { code?: string })?.code);
  return data;
}

const post = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

/** A request ID for one action: the Store does a request sent twice once. */
export function newRequestId(random: () => string = () => crypto.randomUUID()): string {
  return `page_${random().replace(/[^A-Za-z0-9_-]/g, '')}`.slice(0, 128);
}

/**
 * The project's records and open questions. CD-103: with the page's run, the questions also ask about the people its
 * script names that the glossary does not (once the glossary's own records are made).
 */
export function listStep3Records(projectId: string, runId: string | null = null): Promise<Step3RecordList> {
  const run = runId ? `&runId=${encodeURIComponent(runId)}` : '';
  return call<Step3RecordList>(`?projectId=${encodeURIComponent(projectId)}${run}`);
}

/** S3-207: which records share which scenes of the run's script. Read only. */
export function readStep3Cast(projectId: string, runId: string): Promise<Step3Cast> {
  return call<Step3Cast>(`/cast?projectId=${encodeURIComponent(projectId)}&runId=${encodeURIComponent(runId)}`);
}

export function changeStep3Record(
  projectId: string,
  record: Pick<Step3PageRecord, 'recordKey' | 'decisions'>,
  ops: Step3Op[],
  reason: string,
  requestId: string = newRequestId()
) {
  return call<{ outcome: string }>(
    '/change',
    post({ projectId, recordKey: record.recordKey, requestId, decisions: record.decisions, ops, reason })
  );
}

export function approveStep3Record(
  projectId: string,
  record: Pick<Step3PageRecord, 'recordKey' | 'decisions' | 'pendingVersion'>,
  named: string[],
  reason: string,
  requestId: string = newRequestId()
) {
  return call<{ outcome: string }>(
    '/approve',
    post({
      projectId,
      recordKey: record.recordKey,
      requestId,
      decisions: record.decisions,
      version: record.pendingVersion,
      named,
      reason,
    })
  );
}

/** What the first records' start did (`POST /rc3-step3-records/start`), in counts only. */
export interface Step3StartResult {
  /** `partial` (FRR-2): something of it was not written (`notWritten`); a fill or a link is done by the next start. */
  outcome: 'written' | 'partial' | 'nothing_new';
  answer: {
    made: number;
    attached: number;
    /** IDs of older sheets linked to records (FR-D1, CD-81). */
    linked: number;
    questions: number;
    filled: number;
    /**
     * Counts only, each with its own reason (CD-81, review PLR-2, PLR-3). The next start does `records` (sheets or notes
     * not added yet) and `links` (links to older sheets not carried over yet); it cannot do `linksRefused` (links the
     * records do not allow), `questions` (about older sheets, not asked here yet), `places` (places that need a
     * decision this page cannot take yet), `otherKind` (older sheets the earlier script names as something else) or
     * `unmatched` (records made from an earlier script, FRR-6). The page reads a missing count as none (PLR-5).
     */
    notWritten: {
      records: number;
      links: number;
      linksRefused: number;
      questions: number;
      places: number;
      otherKind: number;
      unmatched: number;
    };
  };
}

/** First records (M1V-D1, CD-79): the project's first records, made by the server from what the project already has. */
export function startStep3Records(projectId: string) {
  return call<Step3StartResult>('/start', post({ projectId }));
}

/**
 * An answer to one ID of a question. The Store finds the question by all of its IDs (`questionIds`), and the reply says
 * which of them it is about (`states` for `same`, `ids` otherwise), so a question with several IDs is answered one ID at
 * a time (FR-F1).
 */
export function answerStep3Question(
  projectId: string,
  questionIds: string[],
  reply: Step3Reply,
  requestId: string = newRequestId(),
  /** CD-103: the run the question was listed with (its script's people are asked about against it). */
  runId: string | null = null
) {
  return call<{ outcome: string }>(
    '/answer',
    post({ projectId, requestId, questionIds, reply, ...(runId ? { runId } : {}) })
  );
}

/** Which version of a person this episode uses from now on (owner decision 2026-12-19). */
export function chooseStep3Version(projectId: string, recordKey: string, stateKey: string, requestId: string = newRequestId()) {
  return call<{ outcome: string }>('/use', post({ projectId, recordKey, stateKey, requestId }));
}

/** Who an earlier episode of the series decided already. [] for a project in no series. */
export function readStep3Carry(projectId: string) {
  return call<{ offers: Step3CarryOffer[] }>(`/carry?projectId=${encodeURIComponent(projectId)}`);
}

/** Bring the cards of earlier episodes in: all that are offered, or the named ones. Nothing here is overwritten. */
export function carryStep3Records(projectId: string, recordKeys?: string[]) {
  return call<{ carried: unknown; notWritten: unknown }>('/carry', post({ projectId, ...(recordKeys ? { recordKeys } : {}) }));
}

/**
 * Fill the cards from the story: one paid AI call (the page's paid guard asks first). `guess`: what the story does not
 * say is put on the cards as suggestions too; without it the guesses are kept for `takeStep3Guesses`.
 */
export function fillStep3Records(projectId: string, options: { runId?: string | null; recordKeys?: string[]; guess: boolean }) {
  return call<{ outcome: string; fillId: string; people: number }>('/fill', post({ projectId, ...options }));
}

/** Put the kept guesses on a card (or on every card) as suggestions. Free. */
export function takeStep3Guesses(projectId: string, recordKey?: string, stateKey?: string) {
  return call<{ outcome: string }>('/guesses', post({ projectId, recordKey, stateKey }));
}
