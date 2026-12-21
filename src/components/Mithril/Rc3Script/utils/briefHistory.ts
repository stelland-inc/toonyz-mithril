import type { Rc3BriefLogEntry, Rc3SavedBrief } from '../../services/firestore/types';
import { clampTargetDuration, readSavedBrief, savedBriefDiffers } from './brief';

/**
 * The script settings' history (owner, 18 Dec 2026). The settings on the page are the only ones a script is written
 * from: the newest replace the older ones, so the writer never reads two notes that disagree. Nothing is lost: every
 * version is kept here with its time, and the producer can bring back all of it or only its notes.
 */

/** Edits closer together than this by one person are one version (the fields save while they are typed in). */
export const SAME_EDIT_MS = 5 * 60 * 1000;
export const BRIEF_LOG_MAX = 30;

export function readBriefLog(value: unknown): Rc3BriefLogEntry[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((raw) => {
    if (!raw || typeof raw !== 'object') return [];
    const brief = fullBrief((raw as { brief?: unknown }).brief);
    const { at, by } = raw as { at?: unknown; by?: unknown };
    return brief && typeof at === 'string' ? [{ brief, at, by: typeof by === 'string' ? by : '' }] : [];
  });
}

function fullBrief(value: unknown): Rc3SavedBrief | null {
  const saved = readSavedBrief(value);
  if (!saved || saved.targetDurationSec === undefined) return null;
  return {
    targetDurationSec: saved.targetDurationSec,
    style: saved.style ?? '',
    productionConditions: saved.productionConditions ?? '',
    allowVoiceover: saved.allowVoiceover ?? false,
  };
}

/** The settings a stored run was written with, in the page's shape; null when its record has no length. */
export function briefOfRun(brief: Record<string, unknown> | null | undefined): Rc3SavedBrief | null {
  if (!brief || typeof brief.target_duration_sec !== 'number') return null;
  return {
    targetDurationSec: clampTargetDuration(brief.target_duration_sec),
    style: typeof brief.style === 'string' ? brief.style : '',
    productionConditions: typeof brief.production_conditions === 'string' ? brief.production_conditions : '',
    allowVoiceover: brief.allow_voiceover === true,
  };
}

/**
 * The log after `brief` is saved. `previous` is what the page had before the first change, logged once so it can be
 * brought back. A version a script was written with (`used`) is never folded into the next one.
 */
export function nextBriefLog(
  log: Rc3BriefLogEntry[],
  brief: Rc3SavedBrief,
  { at, by, previous, used }: { at: string; by: string; previous?: Rc3SavedBrief | null; used?: (b: Rc3SavedBrief) => boolean }
): Rc3BriefLogEntry[] {
  const start = log.length === 0 && previous && savedBriefDiffers(previous, brief) ? [{ brief: previous, at, by: '' }] : log;
  const last = start[start.length - 1];
  if (last && !savedBriefDiffers(last.brief, brief)) return start;
  const sameEdit =
    !!last && last.by !== '' && last.by === by && Date.parse(at) - Date.parse(last.at) < SAME_EDIT_MS && !used?.(last.brief);
  const kept = sameEdit ? start.slice(0, -1) : start;
  return [...kept, { brief, at, by }].slice(-BRIEF_LOG_MAX);
}

export interface BriefVersion extends Rc3BriefLogEntry {
  /** Runs written with exactly these settings. */
  runIds: string[];
}

/** Every known version, newest first: the log, and the runs whose settings it does not hold (older projects). */
export function briefVersions(
  log: Rc3BriefLogEntry[],
  runs: { id: string; brief?: Record<string, unknown> | null; createdAt?: string | null }[]
): BriefVersion[] {
  const versions: BriefVersion[] = log.map((entry) => ({ ...entry, runIds: [] }));
  for (const run of runs) {
    const brief = briefOfRun(run.brief);
    if (!brief) continue;
    const same = [...versions].reverse().find((v) => !savedBriefDiffers(v.brief, brief));
    if (same) same.runIds.push(run.id);
    else versions.push({ brief, at: run.createdAt ?? '', by: '', runIds: [run.id] });
  }
  return versions.sort((a, b) => b.at.localeCompare(a.at));
}

/** What differs in the notes, line by line: kept out of the way when only one side has text. */
export function noteLines(notes: string): string[] {
  return notes.split('\n').map((line) => line.trim()).filter(Boolean);
}

/** The notes with the lines of an earlier version they do not already have. */
export function addNotes(current: string, earlier: string): string {
  const have = new Set(noteLines(current));
  const missing = noteLines(earlier).filter((line) => !have.has(line));
  return missing.length === 0 ? current : [current.trimEnd(), ...missing].filter(Boolean).join('\n');
}
