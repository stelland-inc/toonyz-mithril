/**
 * Owner decisions 2026-12-19: one card per person and version, filled and approved before that person is drawn. Pure.
 *
 * - The card of a script's character is the version of the person its ID stands for (`uses` of the records list).
 * - A card is **done** once its version is approved; where nobody can approve here, once everything a drawing needs is
 *   on it. A person with no card (a question still open, a project with no records) is never held back by one.
 * - "Approve" takes every suggestion of the card first: what is approved is what the card shows.
 */

import { containsHangul } from '@/lib/promptTranslate';
import { acceptAllOps, ageOf, personName, personViews, statePart, type FactRow, type LookField, type LookList, type PersonView, type VersionView } from './step3Records';
import type { Step3Op, Step3PageRecord, Step3RecordList, Step3State, Step3Text, Step3VersionKind } from './step3RecordsApi';

const OUTFITS = { outfits: true } as const;

export interface CharacterCard {
  person: PersonView;
  view: VersionView;
  done: boolean;
}

/** The card of each script ID that has one. */
export function cardsByScriptId(list: Step3RecordList | null): Map<string, CharacterCard> {
  const found = new Map<string, CharacterCard>();
  if (!list) return found;
  const people = new Map(personViews(list.records, OUTFITS).map((p) => [p.record.recordKey, p]));
  for (const [recordKey, states] of Object.entries(list.uses ?? {})) {
    const person = people.get(recordKey);
    for (const [stateKey, ids] of Object.entries(states)) {
      const view = person?.versions.find((v) => v.state.stateKey === stateKey);
      if (person && view) ids.forEach((id) => found.set(id, { person, view, done: isDone(view, list.available.approve) }));
    }
  }
  return found;
}

/** A story sentence as a reader knows it: the story text names people by their script ID, the card by their name. */
export function readableQuote(quote: string, cards: Map<string, CharacterCard>, language: string): string {
  return quote.replace(/\b[A-Z]+_[A-Z0-9_]*[A-Z0-9]/g, (id) => {
    const person = cards.get(id)?.person;
    return (person && personName(person.record, language)) || id;
  });
}

export function isDone(view: VersionView, approvals: boolean): boolean {
  return approvals ? view.approval === 'approved' : view.readiness !== 'needsInformation';
}

/** What nobody decided and nothing suggests yet, of what a drawing needs. */
export function openFields(view: VersionView): LookField[] {
  return view.rows.filter((r) => r.required && !r.counts && r.kind !== 'suggestion').map((r) => r.field as LookField);
}

/** Every suggestion of a version, its age and the person: what one "Approve" accepts first. */
export function cardOps(record: Step3PageRecord, stateKey: string): Step3Op[] {
  const person = personViews([record], OUTFITS)[0];
  const view = person?.versions.find((v) => v.state.stateKey === stateKey);
  if (!person || !view) return [];
  const age = view.age ? person.versions.find((v) => v.state.stateKey === view.age?.stateKey) : undefined;
  const shared: Step3Op[] = person.shared
    .filter((row) => row.kind === 'suggestion')
    .map((row) => ({ op: 'accept', where: row.where }));
  return [...shared, ...(age ? acceptAllOps(age) : []), ...acceptAllOps(view)];
}

/** The parts one "Approve" names: the person's own part and the age first when they wait, then the version. */
export function approvalPlan(record: Step3PageRecord, stateKey: string): string[] {
  const state = record.content?.states?.find((s) => s.stateKey === stateKey);
  if (!state) return [];
  const age = ageOf(state, record);
  return ['record', ...(age ? [statePart(age.stateKey)] : []), statePart(stateKey)].filter((part) => record.waiting.includes(part));
}

/** What a typed value is stored as: in the language it is written in, whatever the page's language is. */
export function writtenText(value: string): Step3Text | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  return containsHangul(trimmed) ? { ko: trimmed } : { en: trimmed };
}

/** The age a new version stands on. */
export function versionBase(state: Step3State): string {
  return state.kind === 'age' || !state.modifies ? state.stateKey : state.modifies;
}

/** Clothes make an outfit; anything else that differs (hair, an injury) makes a condition. */
export function versionKind(field: FactRow['field'], state: Step3State): Step3VersionKind {
  return (field === 'outfit' || field === 'accessories') && state.kind === 'age' ? 'outfit' : 'condition';
}

/**
 * The change that would make a new version, or null when it belongs on the card itself (what is the same at every age,
 * a suggestion taken or dropped). A version of a version keeps what the first one already changed.
 */
export function versionOf(view: VersionView, ops: Step3Op[], label: Step3Text): Extract<Step3Op, { op: 'addState' }> | null {
  const base = `states.${view.state.stateKey}.`;
  const op = ops.length === 1 ? ops[0] : null;
  if (!op || !('where' in op) || !op.where.startsWith(base) || !('text' in op) || !op.text) return null;
  const field = op.where.slice(base.length).replace(/\[.*\]$/, '') as FactRow['field'];
  const own = view.state.kind === 'age' ? [] : view.rows.filter((r) => r.counts && r.kind !== 'fromAge' && r.kind !== 'shared' && r.value);
  const lists = view.state.kind === 'age' ? [] : view.lists.filter((r) => r.counts && r.value);
  const look: Record<string, Step3Text> = {};
  for (const row of [...own, ...lists]) look[row.field] = look[row.field] ? joined(look[row.field], row.value as Step3Text) : (row.value as Step3Text);
  const list = (['marks', 'accessories'] as LookList[]).includes(field as LookList);
  look[field] = list && look[field] ? joined(look[field], op.text) : op.text;
  return { op: 'addState', kind: versionKind(field, view.state), modifies: versionBase(view.state), label, look };
}

function joined(a: Step3Text, b: Step3Text): Step3Text {
  const part = (lang: 'ko' | 'en') => [a[lang], b[lang]].filter(Boolean).join(', ');
  return { ...(part('ko') ? { ko: part('ko') } : {}), ...(part('en') ? { en: part('en') } : {}) };
}

/** The order sheets are drawn in: a person's oldest age first, because the others are drawn on that face. */
const AGES = ['elderly', 'middle_aged', 'young_adult', 'teenager', 'pre_teen', 'young_child'];
export function drawOrder<T>(items: T[], cardOf: (item: T) => CharacterCard | undefined): T[][] {
  const groups = new Map<string, T[]>();
  items.forEach((item, n) => {
    const key = cardOf(item)?.person.record.recordKey ?? `alone:${n}`;
    groups.set(key, [...(groups.get(key) ?? []), item]);
  });
  const age = (item: T) => {
    const view = cardOf(item)?.view;
    const at = AGES.indexOf((view?.age ?? view?.state)?.ageCategory ?? '');
    return at < 0 ? AGES.length : at;
  };
  return [...groups.values()].map((group) => [...group].sort((a, b) => age(a) - age(b)));
}

