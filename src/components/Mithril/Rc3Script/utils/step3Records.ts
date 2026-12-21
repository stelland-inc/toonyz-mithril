/**
 * Stream G wave 1 (S3-201, M1-9): what the character page shows of a Step 3 record. Pure: no I/O.
 *
 * The Step 3 proposal (revision 3), sections 5.3 to 5.5, 11.4, 11.9 and 11.10, and decision D7: a correction is a fact in
 * the person's record, never in a sheet card; a suggestion counts only once the PD confirms it.
 *
 * - **Every value has its origin**, in plain words: from the story, your design, a suggestion, not stated, shared across
 *   ages (your rule), differs from the story, or the story says two things.
 * - **Readiness is per version** (a state). A version is ready to draw only when every field needed for a drawing (5.5)
 *   holds a story fact or a design, its own or shared, with no open conflict. A suggestion does not count.
 * - **What is approved** is named by part: `record` (the name, what is the same at every age) and `state_<key>`.
 * - Nothing here builds or changes a request for a picture.
 */

import required from '../../../../../mithril-backend/app/core/rc3_step3_required_fields.json';
import { containsHangul } from '@/lib/promptTranslate';
import type { Step3Fact, Step3Op, Step3PageRecord, Step3Question, Step3State, Step3Text } from './step3RecordsApi';

/** Section 5.5: the look fields of a version, in the order the page shows them. */
export const LOOK_FIELDS = ['apparentAge', 'hairColour', 'hairStyle', 'eyes', 'build', 'outfit', 'face', 'skin'] as const;
export type LookField = (typeof LOOK_FIELDS)[number];
/**
 * Needed before a sheet may be drawn (5.5). CC-5: one list with the server (`rc3_step3_required_fields.json`), which,
 * with the outfit switch on, refuses to approve a version that lacks one of them.
 */
export const REQUIRED_FIELDS: ReadonlySet<LookField> = new Set(required.required as LookField[]);
/** Lists of facts: each item has its own origin. */
export const LOOK_LISTS = ['marks', 'accessories'] as const;
export type LookList = (typeof LOOK_LISTS)[number];
/**
 * Coordinator decision C4: who the person is drawn as. A fact like the others, kept once for the person ("Same at every
 * age"); a version shows its own only when it has one. Chosen from a fixed list, never typed: the server keeps exactly
 * these texts (`rc3_step3_records.GENDERS`), so a drawing is always told one clear English word. Not needed to draw.
 */
export const GENDER_FIELD = 'gender' as const;
export type GenderField = typeof GENDER_FIELD;
/**
 * World builder (W6): the person's approved height, a fact like gender: "<n> cm" in every language (the server refuses
 * anything else), so the world states one number. A transformation version may change it (a size-changing power). Not
 * needed to draw; never estimated from the build words.
 */
export const HEIGHT_FIELD = 'height' as const;
export type HeightField = typeof HEIGHT_FIELD;

/** A height in centimetres as the record stores it, or null for anything that is no positive height. */
/** Review Low: a height written in metres ("1.58") where centimetres are asked. */
export function heightLooksLikeMetres(centimetres: string): boolean {
  const raw = centimetres.trim().replace(',', '.');
  const n = Number(raw);
  return raw.includes('.') && Number.isFinite(n) && n > 0 && n < 3;
}

export function heightText(centimetres: string): Step3Text | null {
  const raw = centimetres.trim().replace(',', '.');
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0 || n >= 1000) return null;
  if (raw.includes('.') && n < 3) return null; // review Low: "1.58" is metres, never 1.6 cm (see heightLooksLikeMetres)
  const words = `${Math.round(n * 10) / 10} cm`;
  return { ko: words, en: words };
}
export const GENDER_CHOICES: readonly Step3Text[] = [
  { ko: '여성', en: 'female' },
  { ko: '남성', en: 'male' },
];

/**
 * How a row reads. `stated`: from the story. `design`: the PD's. `suggestion`: waiting for the PD. `notStated`: nothing
 * known. `shared`: the version takes the person's shared trait. `fromAge` (CC-5): an outfit takes its age's value.
 * `differs`: the PD's design over a story fact.
 * `conflict`: story statements disagree and nobody chose yet.
 */
export type RowKind = 'stated' | 'design' | 'suggestion' | 'notStated' | 'shared' | 'fromAge' | 'differs' | 'conflict';

export interface FactRow {
  field: LookField | LookList | GenderField | HeightField;
  /** The place of the fact, as the Store names it (`states.<key>.<field>`, `shared.<field>`, `[n]` / `[+]` for lists). */
  where: string;
  required: boolean;
  kind: RowKind;
  /** What the row shows: the value that counts, or the suggestion, or nothing. */
  value: Step3Text | null;
  /** The story's own value, beside a design that differs from it. */
  story: Step3Text | null;
  /** The quote a story fact stands on. */
  quote: string | null;
  /** Why the PD decided against the story. */
  reason: string | null;
  /** The statements to choose from, when the story says two things. */
  choices: Step3Text[];
  /** Whether the row holds what a drawing may use (a story fact or a design, its own or shared, and no conflict). */
  counts: boolean;
}

export type Readiness = 'needsInformation' | 'toReview' | 'ready';
export type Approval = 'approved' | 'changedSinceApproval' | 'notApproved';

export interface VersionView {
  state: Step3State;
  part: string;
  rows: FactRow[];
  lists: FactRow[];
  readiness: Readiness;
  /** The required fields nothing counts for yet, in the page's order. */
  missing: LookField[];
  approval: Approval;
  /** Whether an approval can name this version now (it waits, and a pending version is there). */
  canApprove: boolean;
  /** CC-5 (outfit switch only): the age an outfit belongs to; null otherwise. */
  age: Step3State | null;
  /**
   * CC-5 review H-1 (outfit switch only): the outfit takes a required field from its age while the age has changes not
   * approved yet. An approval of the outfit alone keeps the age as it was approved, so it is approved after its age.
   */
  ageFirst: boolean;
  /**
   * CC-5 spot-check (outfit switch only): the version takes a required field from the person's shared traits, which
   * were approved before and have changes waiting. An approval of the version alone keeps them as approved, so the
   * person's shared traits are approved first (the page's "approve the name and what is the same" button).
   */
  personFirst: boolean;
}

export interface PersonView {
  record: Step3PageRecord;
  shared: FactRow[];
  versions: VersionView[];
  /** The person's own part (`record`) waits for approval. */
  recordWaits: boolean;
  readiness: Readiness;
}

function isFact(value: unknown): value is Step3Fact {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value) && 'origin' in (value as object);
}

export function openConflicts(fact: Step3Fact): Step3Text[] {
  return (fact.others ?? []).filter((o) => !o.settled).map((o) => o.value?.text ?? {});
}

/** The row of one fact at its place. `shared`: the person's trait, read where the version has no value of its own. */
export function factRow(
  field: FactRow['field'],
  where: string,
  fact: Step3Fact | undefined,
  shared?: Step3Fact | undefined
): FactRow {
  const required = (REQUIRED_FIELDS as ReadonlySet<string>).has(field);
  const row: FactRow = { field, where, required, kind: 'notStated', value: null, story: null, quote: null, reason: null, choices: [], counts: false };
  const own = isFact(fact) && fact.origin !== 'unknown' ? fact : null;
  if (!own) {
    // A shared value is the PD's rule for every age: it counts only as a story fact or a design.
    if (isFact(shared) && (shared.origin === 'source' || shared.origin === 'design') && openConflicts(shared).length === 0) {
      return { ...row, kind: 'shared', value: shared.override?.text ?? shared.text, counts: true };
    }
    return row;
  }
  if (own.origin === 'suggested') return { ...row, kind: 'suggestion', value: own.text };
  if (own.origin === 'design') return { ...row, kind: 'design', value: own.text, counts: true };
  // A story fact.
  const quote = own.evidence?.quote ?? null;
  const conflicts = openConflicts(own);
  if (own.override) {
    return { ...row, kind: 'differs', value: own.override.text, story: own.text, quote, reason: own.override.reason || null, counts: true };
  }
  if (conflicts.length > 0) {
    return { ...row, kind: 'conflict', value: null, quote, choices: [own.text ?? {}, ...conflicts] };
  }
  return { ...row, kind: 'stated', value: own.text, quote, counts: true };
}

/**
 * CC-5: the row of an outfit's field it does not say itself: its age's own value when the age has one that counts
 * (`fromAge`), else the person's shared trait, as the server reads it (`rc3_step3_readiness.field_counts`).
 */
function inheritedRow(
  field: FactRow['field'],
  where: string,
  base: Step3State,
  shared: Step3Fact | undefined
): FactRow {
  const under = base.appearance?.[field];
  if (isFact(under) && under.origin !== 'unknown') {
    const row = factRow(field, where, undefined, under);
    return row.counts ? { ...row, kind: 'fromAge' } : row;
  }
  return factRow(field, where, undefined, shared);
}

function listRows(field: LookList, base: string, items: unknown): FactRow[] {
  const facts = Array.isArray(items) ? items : [];
  return facts.map((fact, n) => factRow(field, `${base}.${field}[${n}]`, isFact(fact) ? fact : undefined));
}

export function readinessOf(rows: FactRow[], lists: FactRow[] = []): { readiness: Readiness; missing: LookField[] } {
  const missing = rows.filter((r) => r.required && !r.counts).map((r) => r.field as LookField);
  if (missing.length > 0) return { readiness: 'needsInformation', missing };
  const waiting = [...rows, ...lists].some((r) => r.kind === 'suggestion' || r.kind === 'conflict');
  return { readiness: waiting ? 'toReview' : 'ready', missing };
}

export function statePart(stateKey: string): string {
  return `state_${stateKey}`;
}

export function approvalOf(part: string, record: Pick<Step3PageRecord, 'approvedParts' | 'waiting'>): Approval {
  if (!record.approvedParts.includes(part)) return 'notApproved';
  return record.waiting.includes(part) ? 'changedSinceApproval' : 'approved';
}

/** CC-5: what the page reads by the outfit switch (none by default: the page as before). */
export interface VersionOptions {
  /** An outfit takes what it does not say from its age, then from the shared traits. */
  outfits?: boolean;
}

/** CC-5: the age a version modifies (an outfit of that age), or null. */
export function ageOf(state: Step3State, record: Pick<Step3PageRecord, 'content'>): Step3State | null {
  if (state.kind === 'age' || !state.modifies) return null;
  return record.content?.states?.find((s) => s.stateKey === state.modifies && s.kind === 'age') ?? null;
}

export function versionView(state: Step3State, record: Step3PageRecord, options: VersionOptions = {}): VersionView {
  const content = record.content;
  const shared = content?.shared ?? {};
  const base = `states.${state.stateKey}`;
  const appearance = state.appearance ?? {};
  const age = options.outfits ? ageOf(state, record) : null;
  const rows = LOOK_FIELDS.map((field) => {
    const own = appearance[field];
    const trait = shared[field];
    if (age && !(isFact(own) && own.origin !== 'unknown')) {
      return inheritedRow(field, `${base}.${field}`, age, isFact(trait) ? trait : undefined);
    }
    return factRow(field, `${base}.${field}`, isFact(own) ? own : undefined, isFact(trait) ? trait : undefined);
  });
  const ownGender = appearance[GENDER_FIELD];
  if (isFact(ownGender)) {
    rows.push(factRow(GENDER_FIELD, `${base}.${GENDER_FIELD}`, ownGender, isFact(shared[GENDER_FIELD]) ? shared[GENDER_FIELD] : undefined));
  }
  // W6: a version's own height when it has one; a transformation version is always offered one (a change of size)
  const ownHeight = appearance[HEIGHT_FIELD];
  if (isFact(ownHeight) || state.kind === 'transformation') {
    rows.push(factRow(HEIGHT_FIELD, `${base}.${HEIGHT_FIELD}`, isFact(ownHeight) ? ownHeight : undefined,
      isFact(shared[HEIGHT_FIELD]) ? shared[HEIGHT_FIELD] : undefined));
  }
  const lists = LOOK_LISTS.flatMap((field) => listRows(field, base, appearance[field]));
  const part = statePart(state.stateKey);
  const { readiness, missing } = readinessOf(rows, lists);
  return {
    state,
    part,
    rows,
    lists,
    readiness,
    missing,
    approval: approvalOf(part, record),
    canApprove: record.pendingVersion !== null && record.waiting.includes(part),
    age,
    ageFirst: age !== null && record.waiting.includes(statePart(age.stateKey))
      && rows.some((r) => r.required && r.kind === 'fromAge'),
    personFirst: options.outfits === true && record.approvedParts.includes('record') && record.waiting.includes('record')
      && rows.some((r) => r.required && r.kind === 'shared'),
  };
}

/**
 * What "Approve this version" names. M1-3's rule (`RECORD_FIRST`): a version is approved with its record's own part, or
 * after it. So while the person's own part (the name, what is the same at every age) was never approved, it is approved
 * together with the version, and the page says so beforehand (`withPerson`).
 */
export function approvalNames(view: VersionView, record: Pick<Step3PageRecord, 'approvedParts' | 'waiting'>) {
  const withPerson = !record.approvedParts.includes('record') && record.waiting.includes('record');
  return { named: withPerson ? ['record', view.part] : [view.part], withPerson };
}

/**
 * The person's shared traits that hold a fact: "Same at every age". The gender row comes first and is always there, so
 * it can be chosen before anything is stated (C4).
 */
export function sharedRows(record: Step3PageRecord): FactRow[] {
  const shared = record.content?.shared ?? {};
  const gender = shared[GENDER_FIELD];
  const height = shared[HEIGHT_FIELD];
  const rows = LOOK_FIELDS.filter((field) => isFact(shared[field])).map((field) =>
    factRow(field, `shared.${field}`, shared[field] as Step3Fact)
  );
  return [
    factRow(GENDER_FIELD, `shared.${GENDER_FIELD}`, isFact(gender) ? gender : undefined),
    factRow(HEIGHT_FIELD, `shared.${HEIGHT_FIELD}`, isFact(height) ? height : undefined),
    ...rows,
    ...LOOK_LISTS.flatMap((field) => listRows(field, 'shared', shared[field])),
  ];
}

/** The choice a gender row's text is, by its English word, or null (none, or a text the list does not hold). */
export function genderChoice(text: Step3Text | null | undefined): Step3Text | null {
  return GENDER_CHOICES.find((choice) => choice.en === text?.en) ?? null;
}

const RANK: Record<Readiness, number> = { needsInformation: 0, toReview: 1, ready: 2 };

/** A card per person: the persons the page draws (people, creatures, unnamed persons), each with its versions. */
export function personViews(records: Step3PageRecord[], options: VersionOptions = {}): PersonView[] {
  return records
    .filter((r) => r.readable && r.content && ['person', 'creature', 'placeholder'].includes(r.content.kind))
    .map((record) => {
      const versions = (record.content?.states ?? []).map((state) => versionView(state, record, options));
      // The card reads as its least ready version; a person with no version needs information.
      const readiness = versions.reduce<Readiness>(
        (worst, v) => (RANK[v.readiness] < RANK[worst] ? v.readiness : worst),
        versions.length > 0 ? 'ready' : 'needsInformation'
      );
      return { record, shared: sharedRows(record), versions, recordWaits: record.waiting.includes('record'), readiness };
    });
}

/** A text in the page's language, else in the other one; never a key. */
export function textIn(text: Step3Text | null | undefined, language: string): string {
  if (!text) return '';
  const first = language === 'ko' ? text.ko : text.en;
  return (first ?? (language === 'ko' ? text.en : text.ko) ?? '').trim();
}

/**
 * Names that tell a person's versions apart: a name that repeats gets its place among those of that name, "(1)", "(2)",
 * so two versions of one life stage never read the same.
 */
export function numberedNames(names: string[]): string[] {
  const seen = new Map<string, number>();
  return names.map((name) => {
    if (names.filter((other) => other === name).length < 2) return name;
    const n = (seen.get(name) ?? 0) + 1;
    seen.set(name, n);
    return `${name} (${n})`;
  });
}

/** A typed value, stored in the language it is written in: Korean words are never kept as the English ones. */
export function typedText(value: string, language: string): Step3Text | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (containsHangul(trimmed)) return { ko: trimmed };
  return language === 'ko' ? { ko: trimmed, en: trimmed } : { en: trimmed };
}

/** What each button of a row sends: the PD's own operation, at the row's place. */
export const rowOps = {
  decide: (row: FactRow, text: Step3Text): Step3Op => ({ op: 'design', where: row.where, text }),
  accept: (row: FactRow): Step3Op => ({ op: 'accept', where: row.where }),
  edit: (row: FactRow, text: Step3Text): Step3Op => ({ op: 'accept', where: row.where, text }),
  reject: (row: FactRow): Step3Op => ({ op: 'reject', where: row.where }),
  differ: (row: FactRow, text: Step3Text, reason: string): Step3Op => ({ op: 'override', where: row.where, text, reason }),
  choose: (row: FactRow, text: Step3Text): Step3Op => ({ op: 'choose', where: row.where, text }),
  add: (field: LookList, base: string, text: Step3Text): Step3Op => ({ op: 'design', where: `${base}.${field}[+]`, text }),
};

/**
 * CC-5 (D-CC-1): one more outfit for an age, with its name and, when given, what is worn. The server makes the outfit
 * (its key, no picture) and the owner's design of what it wears; it is approved like any version, never by itself.
 */
export function addOutfitOp(age: Step3State, label: Step3Text, outfit: Step3Text | null): Step3Op {
  return { op: 'addState', kind: 'outfit', modifies: age.stateKey, label, ...(outfit ? { outfit } : {}) };
}

/** Which buttons a row offers. A story fact is never edited in place: a different design is stored beside it. */
export function rowActions(row: FactRow): Array<'accept' | 'edit' | 'reject' | 'decide' | 'change' | 'differ' | 'choose'> {
  switch (row.kind) {
    case 'suggestion':
      return ['accept', 'edit', 'reject'];
    case 'notStated':
      return ['decide'];
    case 'shared':
    case 'fromAge':
      return ['decide'];
    case 'design':
      return ['change'];
    case 'stated':
      return ['differ'];
    case 'conflict':
      return ['choose'];
    default:
      return [];
  }
}

/** Every suggestion of one version, accepted together (11.10: one version of one character at a time). */
export function acceptAllOps(view: VersionView): Step3Op[] {
  return [...view.rows, ...view.lists].filter((r) => r.kind === 'suggestion').map(rowOps.accept);
}

/** A person's name as the page shows it. */
export function personName(record: Step3PageRecord, language: string): string {
  return textIn(record.content?.names?.display, language);
}

/** One question about one ID, with the persons it may be (by their names and versions, never by key). */
export interface QuestionOffer {
  question: Step3Question;
  id: string;
  ageCategory: string | null;
  candidates: Array<{ record: Step3PageRecord; stateKey: string | null; state: Step3State | null }>;
}

/** The resolver's questions, one per ID, each with the records this project has that it may be. */
export function questionOffers(questions: Step3Question[], records: Step3PageRecord[]): QuestionOffer[] {
  const byKey = new Map(records.map((r) => [r.recordKey, r]));
  return questions.flatMap((question) =>
    question.ids.map((asked) => ({
      question,
      id: asked.id,
      ageCategory: asked.ageCategory,
      candidates: asked.candidates
        .map((c) => {
          const record = byKey.get(c.recordKey);
          if (!record) return null;
          const state = record.content?.states?.find((s) => s.stateKey === c.stateKey) ?? null;
          return { record, stateKey: c.stateKey, state };
        })
        .filter((c): c is NonNullable<typeof c> => c !== null),
    }))
  );
}
