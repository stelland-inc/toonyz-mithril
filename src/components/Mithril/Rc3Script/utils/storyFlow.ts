/**
 * Stream C: the story plan's notes on a direction, read for the Direction review (Step 4).
 *
 * - `readStoryFlow`: the story flow notes (`continuity.warnings`, backend `rc4_continuity`), grouped by kind, each with
 *   the scenes and shots it concerns. Advice only: nothing here blocks approval.
 * - `readShotTime`: the time per shot the story plan shared out (`beatAllocation`, backend `rc4_continuity.allocation`),
 *   or the reason it was not shared out (`skipped`).
 *
 * Both are stored only while their backend switch is on; a direction without them (an older one, or the switch off),
 * or with a half-written record, reads as nothing and the page shows nothing. No React, no Firestore.
 */
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3Direction } from '../../services/firestore/types';
import { sceneLabel } from './shotLabels';

type T = (key: TranslationKey) => string;

export type StoryFlowGroup = 'knowledge' | 'emotion' | 'scene_change' | 'setup_payoff' | 'place' | 'other';

/** The order the groups are shown in. */
export const STORY_FLOW_GROUPS: StoryFlowGroup[] = ['knowledge', 'emotion', 'scene_change', 'setup_payoff', 'place', 'other'];

export const STORY_FLOW_GROUP_KEYS: Record<StoryFlowGroup, TranslationKey> = {
  knowledge: 'rc4_flow_group_knowledge',
  emotion: 'rc4_flow_group_emotion',
  scene_change: 'rc4_flow_group_scene_change',
  setup_payoff: 'rc4_flow_group_setup_payoff',
  place: 'rc4_flow_group_place',
  other: 'rc4_flow_group_other',
};

const GROUP_OF: Record<string, StoryFlowGroup> = {
  KNOWLEDGE_BEFORE_LEARNED: 'knowledge',
  EMOTION_WITHOUT_CAUSE: 'emotion',
  TRANSITION_WITHOUT_REASON: 'scene_change',
  PAYOFF_BEFORE_SETUP: 'setup_payoff',
  PAYOFF_SETUP_MISSING: 'setup_payoff',
};

/** The group a note's code belongs to; a place code the backend adds later goes with places, anything else last. */
export function storyFlowGroup(code: string): StoryFlowGroup {
  if (GROUP_OF[code]) return GROUP_OF[code];
  if (/^(PLACE|LOCATION)_/.test(code)) return 'place';
  return 'other';
}

export interface StoryFlowNote {
  key: string;
  code: string;
  group: StoryFlowGroup;
  sceneIds: string[];
  shotIds: string[];
  detail: Record<string, unknown>;
  message: { ko: string; en: string };
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const text = (value: unknown): string => (typeof value === 'string' ? value : '');
const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((x): x is string => typeof x === 'string' && x.length > 0) : [];
const num = (value: unknown): number | null => (typeof value === 'number' && Number.isFinite(value) ? value : null);
const unique = (values: string[]): string[] => [...new Set(values)];

type ShotLike = { shot_id?: unknown; scene_id?: unknown; primary_beat_ids?: unknown };

/** Story flow notes of a direction, in the backend's order; none when the record is missing or unreadable. */
export function readStoryFlow(direction: Pick<Rc3Direction, 'continuity' | 'direction'>): StoryFlowNote[] {
  const record: unknown = direction.continuity;
  if (!isRecord(record) || !Array.isArray(record.warnings)) return [];
  const shots: ShotLike[] = Array.isArray(direction.direction?.shots) ? (direction.direction!.shots as ShotLike[]) : [];
  // Where each plan beat is on screen, for notes that name only the beat (older records).
  const beatScenes = new Map<string, string[]>();
  for (const item of Array.isArray(record.emotions) ? record.emotions : []) {
    if (isRecord(item) && typeof item.beatId === 'string') beatScenes.set(item.beatId, strings(item.sceneIds));
  }
  const shotIds = new Set(shots.map((s) => text(s.shot_id)).filter(Boolean));
  const shotsWithBeat = (beatId: string) =>
    shots.filter((s) => strings(s.primary_beat_ids).includes(beatId)).map((s) => text(s.shot_id)).filter(Boolean);

  const out: StoryFlowNote[] = [];
  record.warnings.forEach((raw, index) => {
    if (!isRecord(raw) || typeof raw.code !== 'string' || !raw.code) return;
    const code = raw.code;
    const detail = isRecord(raw.detail) ? raw.detail : {};
    const ref = text(raw.ref);
    const message = isRecord(raw.message) ? { ko: text(raw.message.ko), en: text(raw.message.en) } : { ko: '', en: '' };
    let sceneIds: string[] = [];
    let shotList: string[] = [];
    switch (code) {
      case 'KNOWLEDGE_BEFORE_LEARNED':
        sceneIds = strings([detail.sceneId]);
        shotList = detail.source === 'direction' ? strings([ref]).filter((id) => shotIds.has(id)) : ref ? shotsWithBeat(ref) : [];
        break;
      case 'TRANSITION_WITHOUT_REASON':
        sceneIds = strings([detail.to ?? ref]);
        break;
      case 'PAYOFF_BEFORE_SETUP':
      case 'PAYOFF_SETUP_MISSING':
      case 'EMOTION_WITHOUT_CAUSE':
        sceneIds = strings(detail.sceneIds).length > 0 ? strings(detail.sceneIds) : beatScenes.get(ref) ?? [];
        break;
      default:
        sceneIds = unique([...strings([detail.sceneId]), ...strings(detail.sceneIds)]);
        shotList = unique([...strings([detail.shotId]), ...(shotIds.has(ref) ? [ref] : [])]);
    }
    out.push({ key: `${code}-${index}`, code, group: storyFlowGroup(code), sceneIds: unique(sceneIds), shotIds: unique(shotList), detail, message });
  });
  return out;
}

/**
 * One plain sentence for a note: the page's own wording when the record has what it needs, else the backend's sentence
 * in the reader's language; empty when neither (the note is then not shown, never as a code).
 */
export function storyFlowText(t: T, note: StoryFlowNote, language: string): string {
  const d = note.detail;
  const own = (() => {
    switch (note.code) {
      case 'KNOWLEDGE_BEFORE_LEARNED':
        return text(d.name) && text(d.fact) ? interpolate(t('rc4_flow_knowledge'), { name: text(d.name), fact: text(d.fact) }) : '';
      case 'PAYOFF_BEFORE_SETUP':
      case 'PAYOFF_SETUP_MISSING':
        return text(d.setupEvent) && text(d.payoffEvent)
          ? interpolate(t(note.code === 'PAYOFF_BEFORE_SETUP' ? 'rc4_flow_payoff_early' : 'rc4_flow_payoff_missing'), {
              setup: text(d.setupEvent),
              payoff: text(d.payoffEvent),
            })
          : '';
      case 'EMOTION_WITHOUT_CAUSE':
        return text(d.event) ? interpolate(t('rc4_flow_emotion'), { event: text(d.event) }) : '';
      case 'TRANSITION_WITHOUT_REASON':
        return note.sceneIds[0] ? interpolate(t('rc4_flow_scene_change'), { scene: sceneLabel(t, note.sceneIds[0]) }) : '';
      default:
        return '';
    }
  })();
  if (own) return own;
  return language === 'ko' ? note.message.ko || note.message.en : note.message.en || note.message.ko;
}

/** The notes with a sentence, by group, in the page's group order; empty groups left out. */
export function groupStoryFlow(t: T, notes: StoryFlowNote[], language: string): Array<{ group: StoryFlowGroup; notes: Array<StoryFlowNote & { text: string }> }> {
  const shown = notes.map((note) => ({ ...note, text: storyFlowText(t, note, language) })).filter((note) => note.text);
  return STORY_FLOW_GROUPS.map((group) => ({ group, notes: shown.filter((note) => note.group === group) })).filter((g) => g.notes.length > 0);
}

// ------------------------------------------------------------------------------------------------ time per shot

export type StoryPart = 'setup' | 'inciting_incident' | 'rising_action' | 'turning_point' | 'climax' | 'falling_action' | 'resolution';

export const STORY_PART_KEYS: Record<StoryPart, TranslationKey> = {
  setup: 'rc3_story_plan_part_setup',
  inciting_incident: 'rc3_story_plan_part_inciting_incident',
  rising_action: 'rc3_story_plan_part_rising_action',
  turning_point: 'rc3_story_plan_part_turning_point',
  climax: 'rc3_story_plan_part_climax',
  falling_action: 'rc3_story_plan_part_falling_action',
  resolution: 'rc3_story_plan_part_resolution',
};

export interface ShotTimeRow {
  key: string;
  sceneId: string;
  /** The shot's place in its scene, from 1. */
  number: number;
  seconds: number;
  moment: string;
  part: StoryPart | null;
  climax: boolean;
  resolution: boolean;
}

export type ShotTime =
  | { kind: 'skipped'; reason: string; targetSec: number | null }
  | { kind: 'plan'; rows: ShotTimeRow[]; totalSec: number; targetSec: number | null; verdict: 'fits' | 'over' | 'under' | null; deltaSec: number | null };

const PART_ORDER: StoryPart[] = ['climax', 'resolution', 'turning_point', 'inciting_incident', 'rising_action', 'falling_action', 'setup'];

/** The time per shot of a direction; null when there is none or nothing readable in it. */
export function readShotTime(direction: Pick<Rc3Direction, 'beatAllocation'>): ShotTime | null {
  const record: unknown = direction.beatAllocation;
  if (!isRecord(record)) return null;
  const targetSec = num(record.targetSec);
  if (typeof record.skipped === 'string' && record.skipped) return { kind: 'skipped', reason: record.skipped, targetSec };
  if (!Array.isArray(record.shots)) return null;
  const roles = new Map<string, string>();
  for (const beat of Array.isArray(record.beats) ? record.beats : []) {
    if (isRecord(beat) && typeof beat.beatId === 'string' && typeof beat.role === 'string') roles.set(beat.beatId, beat.role);
  }
  const climaxBeat = isRecord(record.climax) ? text(record.climax.beatId) : '';
  const perScene = new Map<string, number>();
  const rows: ShotTimeRow[] = [];
  record.shots.forEach((raw, index) => {
    if (!isRecord(raw)) return;
    const sceneId = text(raw.sceneId);
    const seconds = num(raw.seconds);
    if (!sceneId || seconds === null || seconds <= 0) return;
    const beatIds = strings(raw.beatIds);
    const shotRoles = new Set(beatIds.map((id) => roles.get(id)).filter((r): r is string => Boolean(r)));
    const part = PART_ORDER.find((p) => shotRoles.has(p)) ?? null;
    const number = (perScene.get(sceneId) ?? 0) + 1;
    perScene.set(sceneId, number);
    rows.push({
      key: text(raw.slot) || `${sceneId}-${index}`,
      sceneId,
      number,
      seconds,
      moment: text(raw.now),
      part,
      climax: raw.climax === true || shotRoles.has('climax') || (climaxBeat !== '' && beatIds.includes(climaxBeat)),
      resolution: shotRoles.has('resolution'),
    });
  });
  if (rows.length === 0) return null;
  const totalSec = num(record.totalSec) ?? rows.reduce((sum, row) => sum + row.seconds, 0);
  const verdict = record.verdict === 'fits' || record.verdict === 'over' || record.verdict === 'under' ? record.verdict : null;
  return { kind: 'plan', rows, totalSec, targetSec, verdict, deltaSec: targetSec === null ? null : Math.round((totalSec - targetSec) * 10) / 10 };
}

/** "Scene 1 · shot 2" for a row. */
export function shotTimeLabel(t: T, row: ShotTimeRow): string {
  return interpolate(t('rc4_shot_time_shot'), { scene: sceneLabel(t, row.sceneId), n: row.number });
}

/** The verdict line under the total: fits, or how far over or under; empty without a target. */
export function shotTimeVerdict(t: T, time: Extract<ShotTime, { kind: 'plan' }>): string {
  if (time.targetSec === null || time.deltaSec === null) return '';
  const verdict = time.verdict ?? (time.deltaSec === 0 ? 'fits' : time.deltaSec > 0 ? 'over' : 'under');
  if (verdict === 'fits') return t('rc4_shot_time_fits');
  return interpolate(t(verdict === 'over' ? 'rc4_shot_time_over' : 'rc4_shot_time_under'), { sec: Math.abs(time.deltaSec) });
}
