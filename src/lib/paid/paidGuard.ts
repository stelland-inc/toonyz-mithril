/**
 * The one gate every paid browser request passes (handoff §4.1, §4.2; P0-1, P0-2).
 *
 * `installPaidFetchGuard` wraps `window.fetch` once. A request that `matchPaidRequest` recognises
 * is held until the user confirms it in the dialog the provider renders. Nothing reaches the
 * network before that. While one request for the same work (same endpoint and targets) is in
 * flight, a second one is refused locally, so a double click never makes two paid jobs.
 *
 * Callers need no change: a cancelled or refused request resolves to an ordinary non-OK
 * `Response` whose JSON carries `code`, `error`, `detail` and `message`, the fields every RC3
 * hook already reads. Each confirmed request carries an `Idempotency-Key` header.
 *
 * Testing without spending: in development, `window.__MITHRIL_PAID_MOCK__ = true` makes a
 * confirmed request answer `{ jobId: "mock-…" }` locally instead of calling the provider, and
 * every confirmed request is recorded in `window.__MITHRIL_PAID_LOG__`.
 */

import { withPlainServerErrors } from '@/lib/api/plainServerErrors';
import { submitFailureText } from '@/lib/credits/refusal';
import { matchPaidRequest, totalOf, type PaidActionInfo } from './paidActions';

export type PaidConfirmer = (info: PaidActionInfo) => Promise<boolean>;

export const PAID_CANCELLED_CODE = 'paid_action_cancelled';
export const PAID_DUPLICATE_CODE = 'paid_action_in_progress';
export const PAID_NO_CONFIRMER_CODE = 'paid_action_unconfirmed';

declare global {
  interface Window {
    __MITHRIL_PAID_MOCK__?: boolean;
    __MITHRIL_PAID_LOG__?: { endpoint: string; kind: string; at: number }[];
    __mithrilPaidGuardInstalled__?: boolean;
  }
}

let confirmer: PaidConfirmer | null = null;

/** One paid request as the Activity panel shows it (handoff §4.2 job states). */
export type PaidActivityState = 'confirming' | 'submitting' | 'started' | 'refused' | 'cancelled' | 'unknown';
export interface PaidActivity {
  id: number;
  kind: PaidActionInfo['kind'];
  endpoint: string;
  dedupeKey: string;
  state: PaidActivityState;
  at: number;
  jobId?: string;
  message?: string;
}
const ACTIVITY_LIMIT = 20;
let activity: PaidActivity[] = [];
let activitySeq = 0;
const listeners = new Set<() => void>();
function emit() {
  listeners.forEach((l) => l());
}
function track(info: PaidActionInfo): number {
  const id = ++activitySeq;
  activity = [{ id, kind: info.kind, endpoint: info.endpoint, dedupeKey: info.dedupeKey, state: 'confirming' as const, at: Date.now() }, ...activity].slice(0, ACTIVITY_LIMIT);
  emit();
  return id;
}
function update(id: number, patch: Partial<PaidActivity>) {
  activity = activity.map((a) => (a.id === id ? { ...a, ...patch } : a));
  emit();
}
export function subscribePaidActivity(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}
export function getPaidActivity(): PaidActivity[] {
  return activity;
}
/** A second press of the same paid work: the panel opens on the request already in progress. */
type FocusListener = (dedupeKey: string) => void;
const focusListeners = new Set<FocusListener>();
export function onPaidActivityFocus(cb: FocusListener): () => void {
  focusListeners.add(cb);
  return () => focusListeners.delete(cb);
}

/** What a refused request says; the provider replaces these with the user's language. */
export interface PaidGuardMessages {
  cancelled: string;
  inProgress: string;
  unconfirmed: string;
}
let messages: PaidGuardMessages = {
  cancelled: 'Not started. Nothing was charged.',
  inProgress: 'This is already starting. Wait for it to finish.',
  unconfirmed: 'Not started: this needs your confirmation first. Reload the page and try again.',
};

export function setPaidGuardMessages(next: PaidGuardMessages): void {
  messages = next;
}
const inFlight = new Set<string>();
/** Work the person already said yes to (`askPaidAhead`): its request goes without a second dialog. */
const granted = new Set<string>();
let originalFetch: typeof fetch | null = null;

function refusal(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ code, error: message, detail: message, message, success: false }), {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Mithril-Paid-Guard': code },
  });
}

function newKey(): string {
  const c = (globalThis as { crypto?: Crypto }).crypto;
  return c?.randomUUID ? c.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function requestParts(input: RequestInfo | URL, init?: RequestInit): { url: string; method: string; body: unknown } {
  if (typeof input === 'string' || input instanceof URL) {
    return { url: String(input), method: init?.method ?? 'GET', body: init?.body };
  }
  return { url: input.url, method: init?.method ?? input.method, body: init?.body };
}

function isMockMode(): boolean {
  return process.env.NODE_ENV !== 'production' && typeof window !== 'undefined' && window.__MITHRIL_PAID_MOCK__ === true;
}

/** The provider registers how to ask the user. Returns the unregister function. */
export function setPaidConfirmer(next: PaidConfirmer | null): () => void {
  confirmer = next;
  return () => {
    if (confirmer === next) confirmer = null;
  };
}

/** The guarded fetch, exported for tests. `base` is the real fetch. */
export function createGuardedFetch(base: typeof fetch): typeof fetch {
  return async function guardedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const { url, method, body } = requestParts(input, init);
    const info = matchPaidRequest(url, method, body);
    if (!info) return base(input, init);

    if (inFlight.has(info.dedupeKey)) {
      focusListeners.forEach((l) => l(info.dedupeKey));
      return refusal(409, PAID_DUPLICATE_CODE, messages.inProgress);
    }
    inFlight.add(info.dedupeKey);
    const entry = track(info);
    try {
      if (!confirmer) {
        // Fail closed: no dialog to ask with means no paid request.
        update(entry, { state: 'cancelled' });
        return refusal(428, PAID_NO_CONFIRMER_CODE, messages.unconfirmed);
      }
      const ok = granted.has(info.dedupeKey) || (await confirmer(info));
      if (!ok) {
        update(entry, { state: 'cancelled' });
        return refusal(499, PAID_CANCELLED_CODE, messages.cancelled);
      }
      update(entry, { state: 'submitting', at: Date.now() });

      if (typeof window !== 'undefined') {
        (window.__MITHRIL_PAID_LOG__ ??= []).push({ endpoint: info.endpoint, kind: info.kind, at: Date.now() });
      }
      let response: Response;
      if (isMockMode()) {
        await new Promise((r) => setTimeout(r, 400));
        response = new Response(JSON.stringify({ success: true, jobId: `mock-${newKey()}`, mocked: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json', 'X-Mithril-Paid-Mock': '1' },
        });
      } else {
        const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
        if (!headers.has('Idempotency-Key')) headers.set('Idempotency-Key', newKey());
        try {
          response = await base(input, { ...init, headers });
        } catch (error) {
          // The request may or may not have reached the server: say so, never "failed".
          update(entry, { state: 'unknown' });
          throw error;
        }
      }
      if (response.ok) granted.delete(info.dedupeKey);
      void readOutcome(response, entry);
      return response;
    } finally {
      inFlight.delete(info.dedupeKey);
    }
  };
}

async function readOutcome(response: Response, entry: number): Promise<void> {
  try {
    const data = (await response.clone().json()) as Record<string, unknown>;
    if (response.ok) {
      update(entry, { state: 'started', jobId: typeof data.jobId === 'string' ? data.jobId : undefined });
    } else {
      // The refusal in plain words (a spend refusal, already running, ...); a developer's line is left out (handoff §4.3).
      const message = submitFailureText(data as Parameters<typeof submitFailureText>[0], '') || undefined;
      update(entry, { state: response.status >= 500 ? 'unknown' : 'refused', message });
    }
  } catch {
    update(entry, { state: response.ok ? 'started' : response.status >= 500 ? 'unknown' : 'refused' });
  }
}

/**
 * Ask before work that leads up to a paid request and itself uses AI (a sheet's description is put into English before
 * the sheet is drawn): nothing may run before the yes. `body` names the same item as the request that follows, which
 * then goes without asking again. Null when the person said no; else call the returned function when the work is over,
 * so an unused yes never covers a later press.
 */
export async function askPaidAhead(url: string, body: Record<string, unknown>): Promise<(() => void) | null> {
  const info = matchPaidRequest(url, 'POST', JSON.stringify(body));
  if (!info || typeof window === 'undefined' || !window.__mithrilPaidGuardInstalled__) return () => {};
  // Said yes to together with others already (`askPaidTogether`): not asked a second time.
  if (!granted.has(info.dedupeKey) && (!confirmer || !(await confirmer(info)))) return null;
  granted.add(info.dedupeKey);
  return () => {
    granted.delete(info.dedupeKey);
  };
}

/**
 * One yes for several paid requests of the same kind (every character's drawing): the dialog names their number and
 * their total. Each request then goes without asking again; a yes is used up by its own request. False: nothing may run.
 */
export async function askPaidTogether(requests: { url: string; body: Record<string, unknown> }[]): Promise<boolean> {
  if (typeof window === 'undefined' || !window.__mithrilPaidGuardInstalled__) return true;
  const infos = requests
    .map(({ url, body }) => matchPaidRequest(url, 'POST', JSON.stringify(body)))
    .filter((info): info is PaidActionInfo => info !== null);
  if (infos.length === 0) return true;
  if (!confirmer || !(await confirmer(totalOf(infos)))) return false;
  infos.forEach((info) => granted.add(info.dedupeKey));
  return true;
}

/**
 * Withdraw the yes `askPaidTogether` gave requests that were never sent (a batch stopped, or an entry it skipped), so a
 * later press of the same work asks again. A yes already used up is gone anyway; nothing else changes.
 */
export function revokePaidTogether(requests: { url: string; body: Record<string, unknown> }[]): void {
  for (const { url, body } of requests) {
    const info = matchPaidRequest(url, 'POST', JSON.stringify(body));
    if (info) granted.delete(info.dedupeKey);
  }
}

/** Wrap `window.fetch` once per page. Safe to call more than once. */
export function installPaidFetchGuard(): void {
  if (typeof window === 'undefined' || window.__mithrilPaidGuardInstalled__) return;
  originalFetch = window.fetch.bind(window);
  window.fetch = createGuardedFetch(withPlainServerErrors(originalFetch));
  window.__mithrilPaidGuardInstalled__ = true;
}

/** True for the guard's own refusals, so a page can skip showing them as errors. */
export function isPaidGuardRefusal(code: unknown): boolean {
  return code === PAID_CANCELLED_CODE || code === PAID_DUPLICATE_CODE || code === PAID_NO_CONFIRMER_CODE;
}

/** Test hook: forget in-flight keys and the confirmer. */
export function __resetPaidGuardForTests(): void {
  inFlight.clear();
  granted.clear();
  confirmer = null;
  activity = [];
}
