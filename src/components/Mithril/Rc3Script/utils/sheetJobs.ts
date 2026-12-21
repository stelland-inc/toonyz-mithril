import { translate } from '@/lib/i18n';
import { toWorkGenreId, WORK_GENRES } from '../../config/workGenres';
import type { JobQueueDocument } from '../../services/firestore/jobQueue';
import type { Rc3SheetState } from '../hooks/useRc3Sheets';
import type { Rc3SheetRow } from './sheets';

/**
 * Pure helpers for drawing RC3 character / item sheets through the Prop Designer job (#1001).
 * The hook subscribes to every `prop_design_sheet` job of the project; these pick the job that
 * matters per row and decide whether its result still needs writing.
 */

/** Worker `ErrorCode.STYLE_DRIFT`: the style score failed after the retries ran out. */
export const STYLE_DRIFT_CODE = 'style_drift';

const DEFAULT_GENRE = 'Modern';

/** Newest job per prop (by `created_at`), only for the given RC3 prop doc ids. */
export function latestJobByProp(
  jobs: JobQueueDocument[],
  propIds: Iterable<string>
): Map<string, JobQueueDocument> {
  const wanted = new Set(propIds);
  const latest = new Map<string, JobQueueDocument>();
  for (const job of jobs) {
    const propId = job.prop_id;
    if (!propId || !wanted.has(propId)) continue;
    const current = latest.get(propId);
    if (!current || (job.created_at ?? '') > (current.created_at ?? '')) latest.set(propId, job);
  }
  return latest;
}

/**
 * #1161: newest Step 3 place job per place (by `created_at`), only for the given place doc ids. Only jobs marked
 * `source: "rc3"`: the project's other background jobs (Stage 6, the bg tool) are not this step's drawings.
 */
export function latestRc3PlaceJob(
  jobs: JobQueueDocument[],
  bgIds: Iterable<string>
): Map<string, JobQueueDocument> {
  const wanted = new Set(bgIds);
  const latest = new Map<string, JobQueueDocument>();
  for (const job of jobs) {
    const bgId = job.bg_id;
    if (job.source !== 'rc3' || !bgId || !wanted.has(bgId)) continue;
    const current = latest.get(bgId);
    if (!current || (job.created_at ?? '') > (current.created_at ?? '')) latest.set(bgId, job);
  }
  return latest;
}

/**
 * A finished job is written once: only when it has an image, its prop still exists, and it
 * completed after the sheet already on the prop. The stamp written is the job's own
 * `completed_at`, so a replay of an applied job is never newer than itself.
 */
export function shouldApplyCompletion(
  job: JobQueueDocument,
  prop: { sheetDrawnAt: number | null } | null | undefined
): boolean {
  if (job.status !== 'completed' || !job.image_url || !prop) return false;
  const completedAt = Date.parse(job.completed_at ?? '');
  if (Number.isNaN(completedAt)) return false;
  return completedAt > (prop.sheetDrawnAt ?? -1);
}

/** Row draw state implied by a job. `completed` and `cancelled` leave the row idle. */
export function sheetJobState(job: JobQueueDocument): Rc3SheetState {
  switch (job.status) {
    case 'failed':
      return {
        status: 'failed',
        error: job.error_message || 'failed', // `jobFailureText` says it in the page's language
        ...(job.error_code === STYLE_DRIFT_CODE && { styleDrift: true }),
      };
    case 'completed':
    case 'cancelled':
      return { status: 'idle' };
    default:
      return { status: 'generating' };
  }
}

/** The paid request a row's draw sends, as the paid guard knows it (its URL and the body naming the item). */
export function rc3SheetPaidRequest(
  projectId: string,
  row: Pick<Rc3SheetRow, 'kind' | 'docId'>
): { url: string; body: Record<string, unknown> } {
  return row.kind === 'background'
    ? { url: '/api/bg/orchestrator/submit', body: { projectId, bgId: row.docId, source: 'rc3' } }
    : { url: '/api/prop-design/orchestrator/submit', body: { projectId, propId: row.docId, category: row.kind === 'item' ? 'object' : 'character' } };
}

/** When the card's picture landed: its own draw, or a series reuse after it. Null when nothing says. */
export function pictureLandedAt(row: Pick<Rc3SheetRow, 'sheetDrawnAt' | 'seriesReusedAt'>): number | null {
  const times = [row.sheetDrawnAt, row.seriesReusedAt].filter((t): t is number => typeof t === 'number');
  return times.length > 0 ? Math.max(...times) : null;
}

/**
 * The card's state from its newest job (#1182). A failed job is shown only when it is newer than the picture on the
 * card: a picture that landed after it (a series sheet reused, which starts no job) makes it old news. A failed job
 * after the picture is marked `overPicture`: the picture shown is the earlier one.
 */
export function rowJobState(
  job: JobQueueDocument,
  row: Pick<Rc3SheetRow, 'imageRef' | 'sheetDrawnAt' | 'seriesReusedAt'>
): Rc3SheetState {
  const state = sheetJobState(job);
  if (state.status !== 'failed' || !row.imageRef) return state;
  const landed = pictureLandedAt(row);
  const started = Date.parse(job.created_at ?? '');
  if (landed !== null && !Number.isNaN(started) && landed > started) return { status: 'idle' };
  return { ...state, overPicture: true };
}

/**
 * The prompt the PD's draw started from. A style retry rewrites `job.prompt` with `STYLE
 * CORRECTION` text, so the first recorded attempt is the original (#1002).
 */
export function submittedPrompt(job: JobQueueDocument): string {
  return job.style_attempts?.[0]?.prompt ?? job.prompt;
}

/** English label of the work genre for the sheet prompt, or `Modern` when unset / unknown. */
export function rc3GenreLabel(genreHint: string | null | undefined): string {
  const id = toWorkGenreId(genreHint);
  const entry = id ? WORK_GENRES.find((g) => g.id === id) : undefined;
  return (entry && translate(entry.labelKey, 'en')) || DEFAULT_GENRE;
}
