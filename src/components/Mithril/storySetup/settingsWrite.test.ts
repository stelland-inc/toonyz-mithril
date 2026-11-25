import { describe, expect, it, vi } from "vitest";
import { newSettingsWriteCounter, writePipelineSettings } from "./settingsWrite";

const deferred = () => {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

describe("writePipelineSettings: the old workflow (unchanged)", () => {
  it("shows the new value before the save finishes", async () => {
    const save = deferred();
    const apply = vi.fn();
    const done = writePipelineSettings({ targetDuration: "90s" }, {
      savedFirst: false,
      counter: newSettingsWriteCounter(),
      save: () => save.promise,
      apply,
    });
    expect(apply).toHaveBeenCalledWith({ targetDuration: "90s" });
    save.resolve();
    await done;
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("keeps the new value when the save fails, and reports the failure", async () => {
    const apply = vi.fn();
    await expect(
      writePipelineSettings({ targetDuration: "90s" }, {
        savedFirst: false,
        counter: newSettingsWriteCounter(),
        save: () => Promise.reject(new Error("offline")),
        apply,
      })
    ).rejects.toThrow("offline");
    expect(apply).toHaveBeenCalledWith({ targetDuration: "90s" });
  });
});

describe("writePipelineSettings: RC3 (audit F8)", () => {
  it("shows the new value only once it is saved", async () => {
    const save = deferred();
    const apply = vi.fn();
    const done = writePipelineSettings({ targetDuration: "90s" }, {
      savedFirst: true,
      counter: newSettingsWriteCounter(),
      save: () => save.promise,
      apply,
    });
    await Promise.resolve();
    expect(apply).not.toHaveBeenCalled();
    save.resolve();
    await done;
    expect(apply).toHaveBeenCalledWith({ targetDuration: "90s" });
  });

  it("never shows a value whose save failed", async () => {
    const apply = vi.fn();
    await expect(
      writePipelineSettings({ targetDuration: "90s" }, {
        savedFirst: true,
        counter: newSettingsWriteCounter(),
        save: () => Promise.reject(new Error("denied")),
        apply,
      })
    ).rejects.toThrow("denied");
    expect(apply).not.toHaveBeenCalled();
  });

  it("keeps the newest save when two finish out of order", async () => {
    const counter = newSettingsWriteCounter();
    const first = deferred();
    const second = deferred();
    const apply = vi.fn();
    const a = writePipelineSettings({ targetDuration: "90s" }, { savedFirst: true, counter, save: () => first.promise, apply });
    const b = writePipelineSettings({ targetDuration: "180s" }, { savedFirst: true, counter, save: () => second.promise, apply });
    second.resolve();
    await b;
    first.resolve();
    await a;
    expect(apply.mock.calls).toEqual([[{ targetDuration: "180s" }]]);
  });

  it("shows an earlier save that worked when the later one failed", async () => {
    const counter = newSettingsWriteCounter();
    const first = deferred();
    const second = deferred();
    const apply = vi.fn();
    const a = writePipelineSettings({ targetDuration: "90s" }, { savedFirst: true, counter, save: () => first.promise, apply });
    const b = writePipelineSettings({ targetDuration: "180s" }, { savedFirst: true, counter, save: () => second.promise, apply });
    second.reject(new Error("denied"));
    await expect(b).rejects.toThrow("denied");
    first.resolve();
    await a;
    expect(apply.mock.calls).toEqual([[{ targetDuration: "90s" }]]);
  });
});
