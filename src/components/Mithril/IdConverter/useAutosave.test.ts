// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAutosave } from "./useAutosave";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const setup = (save: (value: { v: number }) => Promise<void>, enabled = true) =>
  renderHook(({ value, on }) => useAutosave(value, save, { enabled: on, delay: 500 }), {
    initialProps: { value: { v: 1 }, on: enabled },
  });

describe("useAutosave", () => {
  it("never writes the value it starts from (restoring saved settings is not a change)", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    setup(save);
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    expect(save).not.toHaveBeenCalled();
  });

  it("writes only the latest value, once, after changes stop", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { result, rerender } = setup(save);
    rerender({ value: { v: 2 }, on: true });
    await act(async () => {
      vi.advanceTimersByTime(300);
    });
    rerender({ value: { v: 3 }, on: true });
    expect(result.current.pending).toBe(true);
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ v: 3 });
    expect(result.current.state).toBe("saved");
    expect(result.current.pending).toBe(false);
  });

  it("keeps a failed value pending and saves it on retry", async () => {
    const save = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(undefined);
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result, rerender } = setup(save);
    rerender({ value: { v: 2 }, on: true });
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(result.current.state).toBe("error");
    expect(result.current.pending).toBe(true);
    await act(async () => {
      await result.current.retry();
    });
    expect(save).toHaveBeenLastCalledWith({ v: 2 });
    expect(result.current.state).toBe("saved");
  });

  it("writes a pending change when the stage unmounts before the delay", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { rerender, unmount } = setup(save);
    rerender({ value: { v: 9 }, on: true });
    unmount();
    expect(save).toHaveBeenCalledWith({ v: 9 });
  });

  it("flush() writes now instead of waiting", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { result, rerender } = setup(save);
    rerender({ value: { v: 5 }, on: true });
    await act(async () => {
      await result.current.flush();
    });
    expect(save).toHaveBeenCalledWith({ v: 5 });
  });

  it("does nothing until enabled, then takes the enabled value as the baseline", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { rerender } = setup(save, false);
    rerender({ value: { v: 4 }, on: false });
    rerender({ value: { v: 4 }, on: true });
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    expect(save).not.toHaveBeenCalled();
  });
});
