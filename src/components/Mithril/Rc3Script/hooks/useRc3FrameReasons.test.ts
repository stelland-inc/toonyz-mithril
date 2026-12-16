/** @vitest-environment jsdom */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Rc3Frame } from "../../services/firestore/types";
import { useRc3FrameReasons } from "./useRc3FrameReasons";

const frame = (imageKey: string, checkedAt = "t1") =>
  ({ shotId: "S1", status: "done", imageKey, visualQa: { checkedAt }, approval: null }) as unknown as Rc3Frame;

const fetchMock = vi.fn();
const answer = (imageKey: string, code: string) => ({
  ok: true,
  json: async () => ({
    frames: [{ shotId: "S1", imageKey, status: "review", reasons: [{ code, detail: "", source: "" }], acknowledged: [] }],
  }),
});

beforeEach(() => {
  vi.useFakeTimers();
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(answer("k1", "A"));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const settle = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

function render(enabled = true) {
  return renderHook(({ frames }) => useRc3FrameReasons("p", "r", "d", "s", frames, enabled), {
    initialProps: { frames: [frame("k1")] },
  });
}

describe("useRc3FrameReasons", () => {
  it("reads at once, then once more a second after the frames stop changing", async () => {
    const hook = render();
    await settle(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      projectId: "p",
      runId: "r",
      directionId: "d",
      storyboardId: "s",
    });
    hook.rerender({ frames: [frame("k1", "t2")] });
    await settle(500);
    hook.rerender({ frames: [frame("k1", "t3")] });
    await settle(999);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await settle(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("gives reasons only for the picture they are about, and keeps the last answer when a read fails", async () => {
    const hook = render();
    await settle(0);
    expect(hook.result.current.of(frame("k1"))?.reasons[0].code).toBe("A");
    expect(hook.result.current.of(frame("k2"))).toBeUndefined();
    fetchMock.mockResolvedValue({ ok: false });
    hook.rerender({ frames: [frame("k1", "t2")] });
    await settle(1000);
    expect(hook.result.current.of(frame("k1"))?.reasons[0].code).toBe("A");
  });

  it("takes newer reasons from a refusal", async () => {
    const hook = render();
    await settle(0);
    act(() => hook.result.current.update([{ shotId: "S1", imageKey: "k1", reasons: [{ code: "B", detail: "", source: "" }] }]));
    expect(hook.result.current.of(frame("k1"))?.reasons[0].code).toBe("B");
  });

  it("reads nothing while off", async () => {
    render(false);
    await settle(2000);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
