import { describe, it, expect } from 'vitest';
import { splitProvenanceStatus } from '../lib/splitProvenance';

const at = (millis: number) => ({ toMillis: () => millis });

describe('splitProvenanceStatus (#764)', () => {
  it('matches when the recorded timestamp is the split in Firestore', () => {
    expect(
      splitProvenanceStatus({
        splits: { jobId: 'split-1', generatedAt: at(1000) },
        doc: { sourceSplitJobId: 'split-1', sourceSplitGeneratedAt: at(1000) },
      })
    ).toBe('match');
  });

  it('catches a re-split that reused the job id', () => {
    // The case #764 exists for: same jobId, different split. Job id alone says "match".
    expect(
      splitProvenanceStatus({
        splits: { jobId: 'split-1', generatedAt: at(2000) },
        doc: { sourceSplitJobId: 'split-1', sourceSplitGeneratedAt: at(1000) },
      })
    ).toBe('mismatch');
  });

  it('falls back to the job id when either side has no timestamp', () => {
    expect(
      splitProvenanceStatus({
        splits: { jobId: 'split-2' },
        doc: { sourceSplitJobId: 'split-1', sourceSplitGeneratedAt: at(1000) },
      })
    ).toBe('mismatch');
    expect(
      splitProvenanceStatus({
        splits: { jobId: 'split-1' },
        doc: { sourceSplitJobId: 'split-1' },
      })
    ).toBe('match');
  });

  it('reads a JSON round-tripped timestamp', () => {
    expect(
      splitProvenanceStatus({
        splits: { generatedAt: { seconds: 5, nanoseconds: 500_000_000 } },
        doc: { sourceSplitGeneratedAt: { seconds: 5, nanoseconds: 500_000_000 } },
      })
    ).toBe('match');
  });

  it('is unknown for a document predating the field', () => {
    expect(
      splitProvenanceStatus({
        splits: { jobId: 'split-1', generatedAt: at(1000) },
        doc: {},
      })
    ).toBe('unknown');
  });

  it('is unknown, not a mismatch, when there is no split to compare against', () => {
    // A failed read must not be reported to the writer as "adapted from the wrong split".
    expect(
      splitProvenanceStatus({
        splits: null,
        doc: { sourceSplitJobId: 'split-1', sourceSplitGeneratedAt: at(1000) },
      })
    ).toBe('unknown');
    expect(
      splitProvenanceStatus({
        splits: { generatedAt: null },
        doc: { sourceSplitJobId: 'split-1' },
      })
    ).toBe('unknown');
  });
});
