/**
 * Test support only (Stream G wave 1): a fake of the K-2 record routes behind `fetch`, faithful to the contract the page
 * builds against and to the M1 rules the page relies on.
 *
 * Read, list and change follow `rc3_step3_versions` as the real Store carries them out (the backend tests run those on the
 * real Store). **Approve and answer are what Store Phases 5 and 3 will do** (coordinator decision of 2026-11-30, option
 * B): the real routes answer 409 `not_available_yet` until then. With `phase5` / `phase3` off, this fake answers the same.
 *
 * Rules kept (each one is the M1 module's):
 * - a change names the decisions its caller read, else 409 `stale`, and nothing is written;
 * - `design` fills a field that is not known or that holds a design; `accept` turns a suggestion into a design (edited
 *   with `text`), keeping who suggested it; `reject` leaves the field not known; `override` is a design beside a story
 *   fact, with a reason, and the story fact stays; `choose` settles a conflict; `[+]` adds an item to a list;
 * - every change opens a pending version on the approved one, or changes the pending one, and the parts it touches wait;
 * - an approval names a pending version and parts that wait: those parts become an approved version with its number, and
 *   whatever else waits goes on as the next pending version. A version is approved with its record's own part, or after
 *   it (`RECORD_FIRST`; found by the browser check against the real planner);
 * - an answer settles the question of one ID: `same` attaches it (a new version where none was named), `new` makes a
 *   person, `not_same` takes that person off the question and the question stays. As the Store does, the question is
 *   found by all of its IDs (`questionIds`), and the reply names the one ID it is about (FR-F1, first records);
 * - first records (`start`, CD-79): the records and questions a test gives (`toStart`) are made, once; a second start
 *   makes nothing new.
 */

import type {
  Step3CastScene,
  Step3Fact,
  Step3CarryOffer,
  Step3Fill,
  Step3PageRecord,
  Step3Question,
  Step3Record,
  Step3StartResult,
  Step3State,
  Step3Text,
} from './step3RecordsApi';

const NOTHING_LEFT: Step3StartResult['answer']['notWritten'] = {
  records: 0,
  links: 0,
  linksRefused: 0,
  questions: 0,
  places: 0,
  otherKind: 0,
  unmatched: 0,
};

export interface FakeApproval {
  recordKey: string;
  version: number;
  parts: string[];
  by: string;
}

export interface FakeAnswer {
  id: string;
  answer: string;
  recordKey: string | null;
  stateKey: string | null;
}

interface Held {
  content: Step3Record;
  approvedVersion: number | null;
  pendingVersion: number | null;
  lastVersion: number;
  decisions: number;
  waiting: Set<string>;
  approvedParts: Set<string>;
}

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const AT = '2026-11-30T00:00:00.000000+00:00';

export function fact(origin: Step3Fact['origin'], text: Step3Text | null, extra: Partial<Step3Fact> = {}): Step3Fact {
  return { text, origin, evidence: null, by: 'script:import', at: AT, suggestedBy: null, override: null, others: [], ...extra };
}

export function storyFact(text: Step3Text, quote: string, extra: Partial<Step3Fact> = {}): Step3Fact {
  return fact('source', text, {
    by: 'model:proposal',
    evidence: { episode: 'e1', paragraph: 'P0001', fingerprint: '0'.repeat(64), quote },
    ...extra,
  });
}

export function ageState(stateKey: string, ageCategory: string | null, appearance: Step3State['appearance'] = {}, sheet: string | null = null): Step3State {
  return {
    stateKey,
    kind: 'age',
    label: { en: ageCategory ?? 'version' },
    ageCategory,
    modifies: null,
    appearance,
    appliesTo: 'ids',
    sheet: sheet ? { cardId: sheet } : null,
  };
}

export function person(recordKey: string, name: Step3Text, states: Step3State[], extra: Partial<Step3Record> = {}): Step3Record {
  return {
    recordKey,
    kind: 'person',
    names: { display: name, aliases: [] },
    role: null,
    shared: {},
    visualReference: null,
    states,
    behaviour: { personality: [], speech: [] },
    ...extra,
  };
}

class Refusal extends Error {
  constructor(
    readonly status: number,
    readonly code: string
  ) {
    super(code);
  }
}

const WHERE = /^(?:(shared)\.([A-Za-z]+)|states\.([A-Za-z0-9_]+)\.([A-Za-z]+))(\[(?:\d+|\+)\])?$/;

export class FakeStep3Store {
  readonly records = new Map<string, Held>();
  readonly approvals: FakeApproval[] = [];
  readonly answers: FakeAnswer[] = [];
  readonly links = new Map<string, { recordKey: string; stateKey: string | null }>();
  questions: Step3Question[] = [];
  readonly requests: Array<{ path: string; method: string; body: unknown }> = [];
  phase5 = true;
  phase3 = true;
  /** Records a newer version of the program wrote: readable, not changeable (the route's `changeable: false`). */
  readonly newerRules = new Set<string>();
  /** Writes refused with 403 `not_a_writer` (the server's writers list, K-2). */
  notAWriter = false;
  /** S3-207: what `GET /cast` answers, as the route builds it from the run's script (a refusal when set). */
  castScenes: Step3CastScene[] = [];
  castRefusal: { status: number; code: string } | null = null;
  /** First records (CD-79): what `POST /start` makes, and the questions it leaves; a refusal when set. */
  toStart: { records: Step3Record[]; questions: Step3Question[] } = { records: [], questions: [] };
  startRefusal: { status: number; code: string } | null = null;
  /** FRR-5: what the list says of the start (`available.start`); FRR-2: what the next start leaves not written. */
  startAllowed = true;
  startLeaves: Step3StartResult['answer']['notWritten'] = { ...NOTHING_LEFT };
  /** CC-5: approvals refused with 409 `not_ready` (the server's outfit switch: a version that needs information). */
  refuseNotReady = false;
  /** CC-5: the keys the server gave the outfits the page added, in order. */
  readonly outfitKeys: string[] = [];
  /** Owner decisions 2026-12-19: which version each script ID uses, the fill (and its guesses), and the carry offers. */
  uses: Record<string, Record<string, string[]>> | undefined;
  fill: Step3Fill | null = null;
  carried: Record<string, { title?: string | null; episodeNumber?: number | null }> = {};
  carryOffers: Step3CarryOffer[] = [];
  private done = new Map<string, unknown>();

  constructor(readonly owner = 'u1') {}

  /** A record as an import makes it: created, with nothing approved (version 1 pending, every part waiting). */
  add(content: Step3Record, { approved = false }: { approved?: boolean } = {}): this {
    const parts = ['record', ...(content.states ?? []).map((s) => `state_${s.stateKey}`)];
    this.records.set(content.recordKey, {
      content: clone(content),
      approvedVersion: approved ? 1 : null,
      pendingVersion: approved ? null : 1,
      lastVersion: 1,
      decisions: approved ? 2 : 1,
      waiting: new Set(approved ? [] : parts),
      approvedParts: new Set(approved ? parts : []),
    });
    return this;
  }

  pageRecord(key: string): Step3PageRecord {
    const held = this.records.get(key);
    if (!held) throw new Error(`no record ${key}`);
    return {
      recordKey: key,
      readable: true,
      changeable: !this.newerRules.has(key),
      content: clone(held.content),
      approvedVersion: held.approvedVersion,
      pendingVersion: held.pendingVersion,
      decisions: held.decisions,
      waiting: [...held.waiting].sort(),
      approvedParts: [...held.approvedParts].sort(),
    };
  }

  list() {
    return {
      records: [...this.records.keys()].sort().map((k) => this.pageRecord(k)),
      more: false,
      questions: clone(this.questions),
      ...(this.uses ? { uses: clone(this.uses), fill: clone(this.fill), carried: clone(this.carried) } : {}),
      available: { read: true, change: true, approve: this.phase5, answer: this.phase3, start: this.startAllowed },
    };
  }

  /** A `fetch` that answers the proxy's paths as the routes do. */
  fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = new URL(String(input), 'http://page.test');
    const method = (init?.method ?? 'GET').toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    this.requests.push({ path: url.pathname, method, body });
    const reply = (status: number, data: unknown) =>
      new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
    try {
      if (!url.pathname.startsWith('/api/rc3-step3-records')) throw new Refusal(404, 'unknown');
      const action = url.pathname.replace('/api/rc3-step3-records', '').replace(/^\//, '');
      if (method === 'GET' && action === '') return reply(200, this.list());
      if (method === 'GET' && action === 'cast') {
        if (!url.searchParams.get('runId')) throw new Refusal(404, 'run_unknown');
        if (this.castRefusal) throw new Refusal(this.castRefusal.status, this.castRefusal.code);
        return reply(200, { scenes: clone(this.castScenes) });
      }
      if (method === 'GET' && action === 'carry') return reply(200, { offers: clone(this.carryOffers) });
      if (method !== 'POST') throw new Refusal(404, 'unknown');
      if (this.notAWriter) throw new Refusal(403, 'not_a_writer');
      const repeated = body?.requestId && this.done.get(body.requestId);
      if (repeated) return reply(200, repeated);
      let out: unknown;
      if (action === 'change') out = this.change(body);
      else if (action === 'approve') out = this.approve(body);
      else if (action === 'answer') out = this.answer(body);
      else if (action === 'start') out = this.start();
      else if (action === 'use') out = this.use(body);
      else if (action === 'guesses') out = this.takeGuesses(body);
      else if (action === 'carry') {
        this.carryOffers = [];
        out = { carried: {}, notWritten: {} };
      } else if (action === 'fill') {
        this.fill = { fillId: 'f1', status: 'done', startedAt: AT, error: null, stated: 0, guessed: 0, guesses: {} };
        out = { outcome: 'started', fillId: 'f1', people: this.records.size };
      }
      else throw new Refusal(404, 'unknown');
      if (body?.requestId) this.done.set(body.requestId, out);
      return reply(200, out);
    } catch (error) {
      if (error instanceof Refusal) return reply(error.status, { error: error.code, code: error.code });
      throw error;
    }
  };

  private held(key: string, decisions: number): Held {
    const held = this.records.get(key);
    if (!held) throw new Refusal(409, 'unknown_record');
    if (decisions !== held.decisions) throw new Refusal(409, 'stale');
    return held;
  }

  private change(body: { recordKey: string; decisions: number; ops: Array<Record<string, unknown>>; reason: string }) {
    if (!body.reason?.trim()) throw new Refusal(409, 'reason');
    const held = this.held(body.recordKey, body.decisions);
    const content = clone(held.content);
    const touched = new Set<string>();
    for (const op of body.ops) {
      if (op.op === 'addState') {
        // CC-5: as the route does it: the server names the outfit, and its outfit words are the owner's design.
        const key = `out_fake${this.outfitKeys.length + 1}`;
        this.outfitKeys.push(key);
        content.states = [
          ...(content.states ?? []),
          { stateKey: key, kind: 'outfit', label: op.label as Step3Text, ageCategory: null, modifies: String(op.modifies), appearance: {}, appliesTo: 'ids', sheet: null },
        ];
        const made = content.states[content.states.length - 1];
        made.kind = op.kind as Step3State['kind'];
        for (const [field, text] of Object.entries((op.look ?? {}) as Record<string, Step3Text>)) {
          const list = field === 'marks' || field === 'accessories';
          touched.add(this.apply(content, { op: 'design', where: `states.${key}.${field}${list ? '[+]' : ''}`, text }));
        }
        if (op.outfit) touched.add(this.apply(content, { op: 'design', where: `states.${key}.outfit`, text: op.outfit }));
        touched.add(`state_${key}`);
        continue;
      }
      touched.add(this.apply(content, op));
    }
    held.content = content;
    if (held.pendingVersion === null) held.pendingVersion = held.lastVersion = held.lastVersion + 1;
    touched.forEach((part) => held.waiting.add(part));
    held.decisions += 1;
    return { outcome: 'written', answer: { version: held.pendingVersion, decisions: held.decisions } };
  }

  private apply(content: Step3Record, op: Record<string, unknown>): string {
    const where = String(op.where ?? '');
    const match = WHERE.exec(where);
    if (!match) throw new Refusal(409, 'where');
    const [, sharedGroup, sharedField, stateKey, stateField, item] = match;
    let holder: Record<string, unknown>;
    let field: string;
    let part: string;
    if (sharedGroup) {
      holder = (content.shared ??= {}) as Record<string, unknown>;
      field = sharedField;
      part = 'record';
    } else {
      const state = content.states?.find((s) => s.stateKey === stateKey);
      if (!state) throw new Refusal(409, 'unknown');
      holder = state.appearance as Record<string, unknown>;
      field = stateField;
      part = `state_${stateKey}`;
    }
    const isList = field === 'marks' || field === 'accessories';
    if (Boolean(item) !== isList) throw new Refusal(409, 'where');
    let place: { get: () => Step3Fact | undefined; set: (f: Step3Fact) => void };
    if (isList) {
      const items = ((holder[field] ??= []) as Step3Fact[]);
      if (item === '[+]') {
        place = { get: () => undefined, set: (f) => items.push(f) };
      } else {
        const n = Number(item.slice(1, -1));
        if (n >= items.length) throw new Refusal(409, 'unknown');
        place = { get: () => items[n], set: (f) => (items[n] = f) };
      }
    } else {
      place = { get: () => holder[field] as Step3Fact | undefined, set: (f) => (holder[field] = f) };
    }
    const was = place.get();
    const origin = was?.origin ?? 'unknown';
    const by = `owner:${this.owner}`;
    const text = op.text as Step3Text | undefined;
    switch (op.op) {
      case 'design':
        if (origin !== 'unknown' && origin !== 'design') throw new Refusal(409, 'not_unknown');
        place.set(fact('design', text ?? null, { by }));
        break;
      case 'accept':
        if (origin !== 'suggested' || !was) throw new Refusal(409, 'not_suggested');
        place.set(fact('design', text ?? was.text, { by, suggestedBy: was.by }));
        break;
      case 'reject':
        if (origin !== 'suggested' || !was) throw new Refusal(409, 'not_suggested');
        place.set({ ...fact('unknown', null, { by: null, at: null }), others: [{ kind: 'rejected', value: was, by, at: AT, reason: String(op.reason ?? ''), settled: true }] });
        break;
      case 'override':
        if (origin !== 'source' || !was) throw new Refusal(409, 'override_needs_story_fact');
        if (!String(op.reason ?? '').trim()) throw new Refusal(409, 'reason');
        place.set({ ...was, override: { text: text as Step3Text, by, at: AT, reason: String(op.reason) } });
        break;
      case 'choose': {
        if (origin !== 'source' || !was) throw new Refusal(409, 'no_conflict');
        const open = was.others.filter((o) => !o.settled);
        if (open.length === 0) throw new Refusal(409, 'no_conflict');
        const pick = open.find((o) => JSON.stringify(o.value.text) === JSON.stringify(text));
        const others = was.others.map((o) => ({ ...o, settled: true }));
        place.set(pick ? { ...was, text: pick.value.text, evidence: pick.value.evidence, others } : { ...was, others });
        break;
      }
      default:
        throw new Refusal(422, 'operation');
    }
    return part;
  }

  /** The version this episode uses: every script ID of the person goes to it, as the route does for one age. */
  private use(body: { recordKey: string; stateKey: string }) {
    const held = this.records.get(body.recordKey);
    if (!held?.content.states?.some((s) => s.stateKey === body.stateKey)) throw new Refusal(409, 'unknown');
    const ids = Object.values(this.uses?.[body.recordKey] ?? {}).flat();
    this.uses = { ...this.uses, [body.recordKey]: { [body.stateKey]: ids } };
    return { outcome: 'written' };
  }

  private takeGuesses(body: { recordKey?: string; stateKey?: string }) {
    for (const [key, states] of Object.entries(this.fill?.guesses ?? {})) {
      if (body.recordKey && body.recordKey !== key) continue;
      const held = this.records.get(key)!;
      for (const [stateKey, fields] of Object.entries(states)) {
        const look = held.content.states!.find((s) => s.stateKey === stateKey)!.appearance as Record<string, unknown>;
        fields.forEach((field) => (look[field] = fact('suggested', { en: `guessed ${field}` }, { by: 'model:proposal' })));
        delete states[stateKey];
      }
      held.decisions += 1;
    }
    return { outcome: 'written' };
  }

  private approve(body: { recordKey: string; decisions: number; version: number; named: string[] }) {
    if (!this.phase5) throw new Refusal(409, 'not_available_yet');
    if (this.refuseNotReady) throw new Refusal(409, 'not_ready');
    const held = this.held(body.recordKey, body.decisions);
    if (held.pendingVersion === null || body.version !== held.pendingVersion) throw new Refusal(409, 'not_pending');
    if (body.named.length === 0 || body.named.some((p) => !held.waiting.has(p))) throw new Refusal(409, 'not_waiting');
    // M1-3 RECORD_FIRST: a state is approved with its record's own part, or after it.
    if (!held.approvedParts.has('record') && !body.named.includes('record') && body.named.some((p) => p.startsWith('state_')))
      throw new Refusal(409, 'record_first');
    const version = held.pendingVersion;
    body.named.forEach((p) => {
      held.waiting.delete(p);
      held.approvedParts.add(p);
    });
    held.approvedVersion = version;
    held.pendingVersion = held.waiting.size > 0 ? (held.lastVersion = version + 1) : null;
    held.decisions += 1;
    this.approvals.push({ recordKey: body.recordKey, version, parts: [...body.named].sort(), by: `owner:${this.owner}` });
    return { outcome: 'written', answer: { version, decisions: held.decisions } };
  }

  private start() {
    if (this.startRefusal) throw new Refusal(this.startRefusal.status, this.startRefusal.code);
    const made = this.toStart.records.filter((r) => !this.records.has(r.recordKey));
    made.forEach((r) => this.add(r));
    if (made.length > 0) this.questions = clone(this.toStart.questions);
    // PLR-5: a test may leave the counts out (a server of another version); the page reads that as none
    const notWritten = this.startLeaves === undefined ? undefined : { ...this.startLeaves };
    this.startLeaves = { ...NOTHING_LEFT };
    const partial = Object.values(notWritten ?? {}).some((n) => (n as number) > 0);
    const counts = notWritten ? { notWritten } : {};
    return {
      outcome: partial ? 'partial' : made.length > 0 ? 'written' : 'nothing_new',
      answer: { made: made.length, attached: 0, linked: 0, questions: this.questions.length, filled: 0, ...counts },
    };
  }

  private answer(body: {
    questionIds: string[];
    reply: { answer: string; recordKey?: string; states?: Record<string, string | null>; ids?: string[]; name?: Step3Text };
  }) {
    if (!this.phase3) throw new Refusal(409, 'not_available_yet');
    // The Store's rule: a question is found by exactly its IDs, and the reply names the ones it is about.
    const same = (a: string[], b: string[]) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
    const question = this.questions.find((q) => same(q.ids.map((i) => i.id), body.questionIds ?? []));
    if (!question) throw new Refusal(409, 'question_gone');
    const about = body.reply.answer === 'same' ? Object.keys(body.reply.states ?? {}) : body.reply.ids ?? body.questionIds;
    if (about.length !== 1 || !question.ids.some((i) => i.id === about[0])) throw new Refusal(409, 'ids');
    const [id] = about;
    const asked = question.ids.find((i) => i.id === id)!;
    const { reply } = body;
    const drop = () => {
      question.ids = question.ids.filter((i) => i.id !== id);
      this.questions = this.questions.filter((q) => q.ids.length > 0);
    };
    if (reply.answer === 'not_same') {
      asked.candidates = asked.candidates.filter((c) => c.recordKey !== reply.recordKey);
      this.answers.push({ id, answer: 'not_same', recordKey: reply.recordKey ?? null, stateKey: null });
      return { outcome: 'written', answer: {} };
    }
    if (reply.answer === 'new') {
      const key = `chr_new${this.records.size + 1}`;
      const stateKey = `st_new${this.records.size + 1}`;
      this.add(person(key, reply.name ?? { ko: question.name }, [ageState(stateKey, asked.ageCategory)]));
      this.links.set(id, { recordKey: key, stateKey });
      this.answers.push({ id, answer: 'new', recordKey: key, stateKey });
      drop();
      return { outcome: 'written', answer: {} };
    }
    const held = this.records.get(reply.recordKey ?? '');
    if (!held || !asked.candidates.some((c) => c.recordKey === reply.recordKey)) throw new Refusal(409, 'record_unknown');
    let stateKey = reply.states?.[id] ?? null;
    if (stateKey === null) {
      stateKey = `st_${id.toLowerCase().replace(/[^a-z0-9]/g, '')}`;
      held.content.states = [...(held.content.states ?? []), ageState(stateKey, asked.ageCategory)];
      if (held.pendingVersion === null) held.pendingVersion = held.lastVersion = held.lastVersion + 1;
      held.waiting.add(`state_${stateKey}`);
      held.decisions += 1;
    }
    this.links.set(id, { recordKey: reply.recordKey as string, stateKey });
    this.answers.push({ id, answer: 'same', recordKey: reply.recordKey as string, stateKey });
    drop();
    return { outcome: 'written', answer: {} };
  }
}
