// @vitest-environment jsdom
/**
 * Audit N2: the studio rebuilds the chapter text when the story is prepared, on whatever step the producer is.
 * The rebuild itself is mocked here (see conversionOutputs.test.ts); this checks when it runs.
 */
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const rebuild = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("./conversionOutputs", () => ({ rebuildConversionOutputs: rebuild.fn }));

import { fetchNoStore } from "../IdConverter/fetchNoStore";
import type { IdConverterStep } from "../services/firestore/types";
import { useConversionOutputsRebuild } from "./useConversionOutputsRebuild";

type Props = { projectId: string | null; enabled: boolean; loaded: boolean; step: IdConverterStep | null };
const onRebuilt = vi.fn();
const setup = (initialProps: Props) =>
  renderHook((props: Props) => useConversionOutputsRebuild({ ...props, onRebuilt }), { initialProps });

beforeEach(() => {
  rebuild.fn.mockReset();
  rebuild.fn.mockResolvedValue(true);
  onRebuilt.mockReset();
});

describe("useConversionOutputsRebuild", () => {
  it("the story finishes preparing while the producer is elsewhere: one `completed` rebuild, then the split is re-read", async () => {
    const view = setup({ projectId: "p1", enabled: true, loaded: true, step: "processing" });
    expect(rebuild.fn).not.toHaveBeenCalled();

    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(onRebuilt).toHaveBeenCalledTimes(1));
    expect(rebuild.fn).toHaveBeenCalledTimes(1);
    expect(rebuild.fn.mock.calls[0][0]).toBe("p1");
    expect(rebuild.fn.mock.calls[0][1]).toBe("completed");
    expect(rebuild.fn.mock.calls[0][2].fetchImpl).toBe(fetchNoStore);

    // Later snapshots of the same prepared story do not run it again.
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    expect(rebuild.fn).toHaveBeenCalledTimes(1);
  });

  it("the project opens with the story already prepared: one `opened` rebuild", async () => {
    setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    expect(rebuild.fn.mock.calls[0][1]).toBe("opened");
  });

  it("waits for the status listener's first answer", async () => {
    const view = setup({ projectId: "p1", enabled: true, loaded: false, step: null });
    expect(rebuild.fn).not.toHaveBeenCalled();
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    expect(rebuild.fn.mock.calls[0][1]).toBe("opened");
  });

  it("a new story applied and prepared again: a second `completed` rebuild", async () => {
    const view = setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "upload" });
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "processing" });
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(2));
    expect(rebuild.fn.mock.calls[1][1]).toBe("completed");
  });

  it("the old workflow (not enabled) never rebuilds", () => {
    const view = setup({ projectId: "p1", enabled: false, loaded: true, step: "processing" });
    view.rerender({ projectId: "p1", enabled: false, loaded: true, step: "completed" });
    expect(rebuild.fn).not.toHaveBeenCalled();
  });

  it("a rebuild that wrote nothing does not re-read the split", async () => {
    rebuild.fn.mockResolvedValue(false);
    setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    expect(onRebuilt).not.toHaveBeenCalled();
  });

  it("a rebuild still running when the story changes is no longer current", async () => {
    let finish!: (wrote: boolean) => void;
    rebuild.fn.mockImplementation(() => new Promise<boolean>((resolve) => (finish = resolve)));
    const view = setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    const { isCurrent } = rebuild.fn.mock.calls[0][2];
    expect(isCurrent()).toBe(true);
    view.rerender({ projectId: "p1", enabled: true, loaded: true, step: "upload" });
    expect(isCurrent()).toBe(false);
    finish(true);
    await Promise.resolve();
    expect(onRebuilt).not.toHaveBeenCalled();
  });

  it("another project starts over", async () => {
    const view = setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(1));
    view.rerender({ projectId: "p2", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(rebuild.fn).toHaveBeenCalledTimes(2));
    expect(rebuild.fn.mock.calls[1].slice(0, 2)).toEqual(["p2", "opened"]);
  });

  it("a failed rebuild is reported, not thrown", async () => {
    rebuild.fn.mockRejectedValue(new Error("permission-denied"));
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    setup({ projectId: "p1", enabled: true, loaded: true, step: "completed" });
    await waitFor(() => expect(spy).toHaveBeenCalled());
    spy.mockRestore();
    expect(onRebuilt).not.toHaveBeenCalled();
  });
});
