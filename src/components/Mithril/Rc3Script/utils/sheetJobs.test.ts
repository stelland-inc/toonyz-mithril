import { describe, expect, it } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';
import { latestJobByProp, latestRc3PlaceJob, pictureLandedAt, rc3GenreLabel, rowJobState, shouldApplyCompletion, sheetJobState, submittedPrompt } from './sheetJobs';

const job = (extra: Partial<JobQueueDocument> = {}) =>
  ({ id: 'j1', prop_id: 'p1', status: 'completed', created_at: '2026-11-04T10:00:00Z', ...extra }) as JobQueueDocument;

describe('latestJobByProp', () => {
  it('keeps the newest job per prop, so a style retry supersedes its parent', () => {
    const jobs = [
      job({ id: 'a', created_at: '2026-11-04T10:00:00Z', status: 'failed' }),
      job({ id: 'b', created_at: '2026-11-04T10:05:00Z', status: 'generating' }),
    ];
    expect(latestJobByProp(jobs, ['p1']).get('p1')?.id).toBe('b');
  });

  it('ignores props that are not RC3 rows and jobs with no prop', () => {
    const jobs = [job({ id: 'x', prop_id: 'other' }), job({ id: 'y', prop_id: undefined })];
    expect(latestJobByProp(jobs, ['p1']).size).toBe(0);
  });
});

describe('latestRc3PlaceJob (#1161)', () => {
  const place = (extra: Partial<JobQueueDocument> = {}) =>
    job({ type: 'background', prop_id: undefined, bg_id: 'b1', source: 'rc3', ...extra });

  it('keeps the newest RC3 job per place', () => {
    const jobs = [
      place({ id: 'a', created_at: '2026-11-04T10:00:00Z', status: 'failed' }),
      place({ id: 'b', created_at: '2026-11-04T10:05:00Z', status: 'generating' }),
    ];
    expect(latestRc3PlaceJob(jobs, ['b1']).get('b1')?.id).toBe('b');
  });

  it("ignores the project's other background jobs, other places and jobs with no place", () => {
    const jobs = [
      place({ id: 'stage6', source: undefined, created_at: '2026-11-04T11:00:00Z' }),
      place({ id: 'other', bg_id: 'b2' }),
      place({ id: 'none', bg_id: undefined }),
    ];
    expect(latestRc3PlaceJob(jobs, ['b1']).size).toBe(0);
  });
});

describe('submittedPrompt (#1002)', () => {
  const attempt = (n: number, prompt: string) => ({
    attempt_number: n,
    prompt,
    output_url: `u${n}`,
    style_score: 0,
    style_pass: false,
    drift_description: '',
  });

  it('is the job prompt when there were no style attempts', () => {
    expect(submittedPrompt(job({ prompt: 'orig' }))).toBe('orig');
    expect(submittedPrompt(job({ prompt: 'orig', style_attempts: [] }))).toBe('orig');
  });

  it('is the first attempt prompt once a retry rewrote the job prompt', () => {
    const retried = job({
      prompt: 'orig\n\nSTYLE CORRECTION: flatter',
      style_attempts: [attempt(1, 'orig'), attempt(2, 'orig\n\nSTYLE CORRECTION: flatter')],
    });
    expect(submittedPrompt(retried)).toBe('orig');
    expect(submittedPrompt(job({ prompt: 'x\n\nSTYLE CORRECTION: y', style_attempts: [attempt(1, 'x')] }))).toBe('x');
  });
});

describe('shouldApplyCompletion', () => {
  const done = job({ image_url: 'https://cdn/s.webp', completed_at: '2026-11-04T10:10:00Z' });
  const at = Date.parse('2026-11-04T10:10:00Z');

  it('applies a newer completion, and one for a never-drawn prop', () => {
    expect(shouldApplyCompletion(done, { sheetDrawnAt: at - 1 })).toBe(true);
    expect(shouldApplyCompletion(done, { sheetDrawnAt: null })).toBe(true);
  });

  it('skips an equal or older completion: a replay never re-stamps', () => {
    expect(shouldApplyCompletion(done, { sheetDrawnAt: at })).toBe(false);
    expect(shouldApplyCompletion(done, { sheetDrawnAt: at + 1 })).toBe(false);
  });

  it('skips a missing prop, a missing image, a bad timestamp and a non-completed job', () => {
    expect(shouldApplyCompletion(done, null)).toBe(false);
    expect(shouldApplyCompletion({ ...done, image_url: undefined }, { sheetDrawnAt: null })).toBe(false);
    expect(shouldApplyCompletion({ ...done, completed_at: undefined }, { sheetDrawnAt: null })).toBe(false);
    expect(shouldApplyCompletion({ ...done, status: 'failed' }, { sheetDrawnAt: null })).toBe(false);
  });
});

describe('sheetJobState', () => {
  it.each(['pending', 'submitted', 'polling', 'preparing', 'generating', 'uploading'] as const)(
    '%s is drawing',
    (status) => {
      expect(sheetJobState(job({ status }))).toEqual({ status: 'generating' });
    }
  );

  it('completed and cancelled are idle', () => {
    expect(sheetJobState(job({ status: 'completed' }))).toEqual({ status: 'idle' });
    expect(sheetJobState(job({ status: 'cancelled' }))).toEqual({ status: 'idle' });
  });

  it('failed carries the message, and flags a style drift', () => {
    expect(sheetJobState(job({ status: 'failed', error_message: 'boom' }))).toEqual({
      status: 'failed',
      error: 'boom',
    });
    expect(sheetJobState(job({ status: 'failed', error_code: 'style_drift', error_message: 'x' }))).toMatchObject({
      status: 'failed',
      styleDrift: true,
    });
  });
});

describe('rc3GenreLabel', () => {
  it('gives the English label of a known genre, including old spellings', () => {
    expect(rc3GenreLabel('romance_fantasy')).toBe('Romance Fantasy');
    expect(rc3GenreLabel('Romance Fantasy')).toBe('Romance Fantasy');
  });

  it('falls back to Modern when unset or unknown', () => {
    expect(rc3GenreLabel(undefined)).toBe('Modern');
    expect(rc3GenreLabel('')).toBe('Modern');
    expect(rc3GenreLabel('Fantasy')).toBe('Modern');
  });
});

describe('rowJobState (#1182): a failed job is judged against the picture on the card', () => {
  const failed = job({ status: 'failed', error_message: 'provider_quota', created_at: '2026-12-21T10:00:00Z' });
  const at = (iso: string) => Date.parse(iso);
  const card = (extra: { imageRef?: string | null; sheetDrawnAt?: number | null; seriesReusedAt?: number } = {}) =>
    ({ imageRef: 'https://cdn/sheet.webp', sheetDrawnAt: null, ...extra });

  it('shows the failure on a card with no picture, as before', () => {
    expect(rowJobState(failed, card({ imageRef: null }))).toEqual({ status: 'failed', error: 'provider_quota' });
  });

  it('hides it once a series sheet was reused after it, though the copied draw time is older', () => {
    const reused = card({ sheetDrawnAt: at('2026-12-01T00:00:00Z'), seriesReusedAt: at('2026-12-21T10:05:00Z') });
    expect(rowJobState(failed, reused)).toEqual({ status: 'idle' });
  });

  it('hides it once a later draw landed', () => {
    expect(rowJobState(failed, card({ sheetDrawnAt: at('2026-12-21T10:03:00Z') }))).toEqual({ status: 'idle' });
  });

  it('keeps a failed redraw over an earlier picture, marked as such', () => {
    const earlier = card({ sheetDrawnAt: at('2026-12-20T09:00:00Z') });
    expect(rowJobState(failed, earlier)).toEqual({ status: 'failed', error: 'provider_quota', overPicture: true });
  });

  it('keeps it, marked, when nothing says when the picture landed', () => {
    expect(rowJobState(failed, card())).toMatchObject({ status: 'failed', overPicture: true });
    expect(rowJobState(job({ status: 'failed', created_at: undefined }), card({ sheetDrawnAt: 1 }))).toMatchObject({ overPicture: true });
  });

  it('leaves every other state as sheetJobState gives it', () => {
    expect(rowJobState(job({ status: 'generating' }), card())).toEqual({ status: 'generating' });
    expect(rowJobState(job({ status: 'completed' }), card())).toEqual({ status: 'idle' });
  });

  it('pictureLandedAt takes the later of the draw and the reuse', () => {
    expect(pictureLandedAt({ sheetDrawnAt: 5, seriesReusedAt: 9 })).toBe(9);
    expect(pictureLandedAt({ sheetDrawnAt: 5 })).toBe(5);
    expect(pictureLandedAt({ sheetDrawnAt: null })).toBeNull();
  });
});
