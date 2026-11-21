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

  // Audit N5: a caller that must not go on with an unsaved value (RC3's "Create episodes") reads flush()'s answer.
  it("flush() answers whether the latest value is saved, and never throws", async () => {
    const save = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("unavailable"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result, rerender } = setup(save);
    let answer: boolean | undefined;

    await act(async () => {
      answer = await result.current.flush(); // nothing pending
    });
    expect(answer).toBe(true);
    expect(save).not.toHaveBeenCalled();

    rerender({ value: { v: 2 }, on: true });
    await act(async () => {
      answer = await result.current.flush(); // saved
    });
    expect(answer).toBe(true);

    rerender({ value: { v: 3 }, on: true });
    await act(async () => {
      answer = await result.current.flush(); // the save fails
    });
    expect(answer).toBe(false);
    expect(result.current.state).toBe("error");
    expect(result.current.pending).toBe(true);

    save.mockResolvedValueOnce(undefined);
    await act(async () => {
      answer = await result.current.retry();
    });
    expect(answer).toBe(true);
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

  // Audit F8: RC3's Story setup undoes a change whose save failed.
  it("tells onError which value failed, and clearError() puts the status back to idle", async () => {
    const save = vi.fn().mockRejectedValue(new Error("denied"));
    const onError = vi.fn();
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result, rerender } = renderHook(
      ({ value }) => useAutosave(value, save, { enabled: true, delay: 500, onError }),
      { initialProps: { value: { v: 1 } } }
    );
    rerender({ value: { v: 2 } });
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(onError).toHaveBeenCalledWith({ v: 2 });
    // The caller undoes the change: back to the saved value, nothing pending.
    rerender({ value: { v: 1 } });
    expect(result.current.pending).toBe(false);
    act(() => result.current.clearError());
    expect(result.current.state).toBe("idle");
  });

  it("without onError a failure is reported only through the status, as before", async () => {
    const save = vi.fn().mockRejectedValue(new Error("offline"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { result, rerender } = setup(save);
    rerender({ value: { v: 2 }, on: true });
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(result.current.state).toBe("error");
    expect(result.current.pending).toBe(true);
  });
});
