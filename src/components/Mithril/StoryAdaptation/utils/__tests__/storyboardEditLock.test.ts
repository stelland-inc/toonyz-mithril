import { describe, expect, it } from "vitest";
import { editLockKey } from "../storyboardEditLock";

describe("editLockKey", () => {
  it("is null when the storyboard is not generating", () => {
    expect(editLockKey(false)).toBeNull();
  });

  it("locks every field while the storyboard generates", () => {
    expect(editLockKey(true)).toBe("sbv_edit_locked_generating");
  });
});
