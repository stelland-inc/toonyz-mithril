import { describe, expect, it } from "vitest";

import { DA_STALE_JOB_MS, isDirectionAnalysisJobLive } from "./useDirectionAnalysisSubscription";
import type { JobQueueDocument } from "../services/firestore/jobQueue";

const NOW = Date.parse("2026-10-13T12:00:00Z");
const ago = (ms: number) => new Date(NOW - ms).toISOString();
const job = (status: string, updatedAgoMs: number | null, createdAgoMs = 60_000) =>
  ({
    id: "j",
    status,
    created_at: ago(createdAgoMs),
    updated_at: updatedAgoMs === null ? undefined : ago(updatedAgoMs),
  }) as unknown as JobQueueDocument;

describe("isDirectionAnalysisJobLive", () => {
  it("is live for a recently updated pending or generating job", () => {
    expect(isDirectionAnalysisJobLive(job("pending", 1_000), NOW)).toBe(true);
    expect(isDirectionAnalysisJobLive(job("generating", 1_000), NOW)).toBe(true);
  });

  it("is never live once terminal", () => {
    for (const status of ["completed", "failed", "cancelled"]) {
      expect(isDirectionAnalysisJobLive(job(status, 1_000), NOW)).toBe(false);
    }
  });

  it("treats a job with no progress past the threshold as orphaned", () => {
    expect(isDirectionAnalysisJobLive(job("generating", DA_STALE_JOB_MS - 1_000), NOW)).toBe(true);
    expect(isDirectionAnalysisJobLive(job("generating", DA_STALE_JOB_MS + 1_000), NOW)).toBe(false);
  });

  it("falls back to created_at when updated_at is missing", () => {
    expect(isDirectionAnalysisJobLive(job("pending", null, 1_000), NOW)).toBe(true);
    expect(isDirectionAnalysisJobLive(job("pending", null, DA_STALE_JOB_MS + 1_000), NOW)).toBe(false);
  });
});
