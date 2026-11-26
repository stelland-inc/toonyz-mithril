// @vitest-environment jsdom
/** #1062: cancelling, clearing and restoring a story split job. Firestore and the routes are mocked. */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const svc = vi.hoisted(() => ({
  markStorySplitJobCancelled: vi.fn(),
  updateStorySplitsJobId: vi.fn(),
  getStorySplits: vi.fn(),
  deleteStorySplits: vi.fn(),
}));
vi.mock("../services/firestore", () => svc);
const queue = vi.hoisted(() => ({ send: null as null | ((jobs: unknown[]) => void) }));
vi.mock("../services/firestore/jobQueue", () => ({
  subscribeToProjectStorySplitterJobs: (_projectId: string, callback: (jobs: unknown[]) => void) => {
    queue.send = callback;
    return () => {};
  },
  mapStorySplitterJobToUpdate: (job: { id: string; status: string }) => ({ jobId: job.id, status: job.status }),
}));

import type { StorySplitterState } from "../MithrilContext";
import { restoreStorySplitJob, useStorySplitJobControl } from "./useStorySplitJobControl";
import { useStorySplitterSubscription } from "./useStorySplitterSubscription";

const fetchMock = vi.fn();

const refs = () => ({
  storySplitterJobIdRef: { current: null as string | null },
  storySplitterPendingTimeoutRef: { current: null as ReturnType<typeof setTimeout> | null },
});
// A setter that keeps the value, so a test can read the resulting state.
function stateOf<T>(initial: T) {
  const box = { value: initial };
  const set = vi.fn((next: T | ((prev: T) => T)) => {
    box.value = typeof next === "function" ? (next as (prev: T) => T)(box.value) : next;
  });
  return { box, set };
}
const running = () => stateOf<StorySplitterState>({ isLoading: true, error: null, result: null });

const renderControl = (projectId = "p1") => {
  const r = refs();
  const splitter = running();
  const setStorySplitterJobId = vi.fn();
  const hook = renderHook(
    ({ currentProjectId }) =>
      useStorySplitJobControl({ currentProjectId, ...r, setStorySplitter: splitter.set, setStorySplitterJobId }),
    { initialProps: { currentProjectId: projectId } }
  );
  return { ...r, splitter, setStorySplitterJobId, hook };
};

const cancelCall = ["/api/story-splitter/orchestrator/cancel", expect.objectContaining({
  method: "POST",
  body: JSON.stringify({ jobId: "j1" }),
})] as const;

beforeEach(() => {
  Object.values(svc).forEach((fn) => fn.mockReset().mockResolvedValue(undefined));
  fetchMock.mockReset().mockResolvedValue(new Response("{}"));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("cancelStorySplit", () => {
  it("cancels the job, forgets it and releases the screen", async () => {
    vi.useFakeTimers();
    const c = renderControl();
    const onTimeout = vi.fn();
    c.hook.result.current.trackStorySplitJob("p1", "j1");
    c.storySplitterPendingTimeoutRef.current = setTimeout(onTimeout, 45_000) as unknown as ReturnType<typeof setTimeout>;

    await act(() => c.hook.result.current.cancelStorySplit());
    vi.advanceTimersByTime(60_000);

    expect(fetchMock).toHaveBeenCalledWith(...cancelCall);
    expect(svc.markStorySplitJobCancelled).toHaveBeenCalledWith("p1", "j1", { clearJobId: true });
    expect(c.storySplitterJobIdRef.current).toBeNull();
    expect(c.setStorySplitterJobId).toHaveBeenLastCalledWith(null);
    expect(c.splitter.box.value.isLoading).toBe(false);
    expect(onTimeout).not.toHaveBeenCalled();
  });

  it("releases the screen even when the cancel request fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    fetchMock.mockRejectedValue(new Error("offline"));
    const c = renderControl();
    c.hook.result.current.trackStorySplitJob("p1", "j1");

    await act(() => c.hook.result.current.cancelStorySplit());

    expect(c.splitter.box.value).toMatchObject({ isLoading: false, error: null });
    expect(svc.markStorySplitJobCancelled).toHaveBeenCalled();
  });

  it("marks a run still being submitted as overtaken", async () => {
    const c = renderControl();
    const isOvertaken = c.hook.result.current.beginStorySplitRun();
    expect(isOvertaken()).toBe(false);

    await act(() => c.hook.result.current.cancelStorySplit());

    expect(isOvertaken()).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never cancels another project's job", async () => {
    const c = renderControl();
    c.hook.result.current.trackStorySplitJob("p1", "j1");
    c.hook.rerender({ currentProjectId: "p2" });

    await act(() => c.hook.result.current.cancelStorySplit());

    expect(fetchMock).not.toHaveBeenCalled();
    expect(svc.markStorySplitJobCancelled).not.toHaveBeenCalled();
  });
});

describe("discardStorySplit (clearing a split)", () => {
  it("cancels a running job, recording it after the saved split is deleted", async () => {
    const c = renderControl();
    c.hook.result.current.trackStorySplitJob("p1", "j1");

    await act(() => c.hook.result.current.discardStorySplit());

    expect(fetchMock).toHaveBeenCalledWith(...cancelCall);
    expect(svc.deleteStorySplits).toHaveBeenCalledWith("p1");
    expect(svc.markStorySplitJobCancelled.mock.invocationCallOrder[0]).toBeGreaterThan(
      svc.deleteStorySplits.mock.invocationCallOrder[0]
    );
    expect(c.splitter.box.value).toEqual({ isLoading: false, error: null, result: null });
  });

  it("only deletes when nothing is running", async () => {
    const c = renderControl();

    await act(() => c.hook.result.current.discardStorySplit());

    expect(svc.deleteStorySplits).toHaveBeenCalledWith("p1");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("restoreStorySplitJob", () => {
  const restore = async (status: Record<string, unknown>) => {
    fetchMock.mockImplementation(async () => new Response(JSON.stringify(status)));
    const c = renderControl();
    await restoreStorySplitJob({
      projectId: "p1",
      jobId: "j1",
      storySplitterJobIdRef: c.storySplitterJobIdRef,
      trackStorySplitJob: c.hook.result.current.trackStorySplitJob,
      setStorySplitter: c.splitter.set,
      setStageResults: vi.fn(),
    });
    return c;
  };

  it("does not leave a cancelled job loading, and forgets it", async () => {
    const c = await restore({ status: "cancelled" });

    expect(c.splitter.box.value).toMatchObject({ isLoading: false, error: null });
    expect(c.storySplitterJobIdRef.current).toBeNull();
    expect(svc.updateStorySplitsJobId).toHaveBeenCalledWith("p1", null);
  });

  it("keeps following a job that is still generating", async () => {
    const c = await restore({ status: "generating" });

    expect(c.splitter.box.value.isLoading).toBe(true);
    expect(c.storySplitterJobIdRef.current).toBe("j1");
  });

  it("cancels a job that was never picked up", async () => {
    const c = await restore({ status: "pending", createdAt: "2020-01-01T00:00:00Z" });

    expect(c.splitter.box.value.isLoading).toBe(false);
    expect(fetchMock).toHaveBeenCalledWith(...cancelCall);
  });
});

describe("story splitter subscription", () => {
  it("treats a cancelled update as finished", () => {
    vi.useFakeTimers();
    const r = refs();
    r.storySplitterJobIdRef.current = "j1";
    const onTimeout = vi.fn();
    r.storySplitterPendingTimeoutRef.current = setTimeout(onTimeout, 45_000) as unknown as ReturnType<typeof setTimeout>;
    const splitter = running();
    const setStorySplitterJobId = vi.fn();
    renderHook(() =>
      useStorySplitterSubscription({
        currentProjectId: "p1",
        ...r,
        setStorySplitter: splitter.set,
        setStorySplitterJobId,
        setLastStorySplitterJobId: vi.fn(),
        setStageResults: vi.fn(),
      })
    );

    act(() => queue.send?.([{ id: "j1", status: "cancelled", project_id: "p1" }]));
    vi.advanceTimersByTime(60_000);

    expect(splitter.box.value).toMatchObject({ isLoading: false, error: null });
    expect(r.storySplitterJobIdRef.current).toBeNull();
    expect(r.storySplitterPendingTimeoutRef.current).toBeNull();
    expect(setStorySplitterJobId).toHaveBeenCalledWith(null);
    expect(svc.updateStorySplitsJobId).toHaveBeenCalledWith("p1", null);
    expect(onTimeout).not.toHaveBeenCalled();
  });
});
