// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";

const updateProject = vi.fn();
vi.mock("../services/firestore", () => ({ updateProject: (...args: unknown[]) => updateProject(...args) }));
const context = {
  currentProjectId: "p1" as string | null,
  currentProject: null as Record<string, unknown> | null,
  setCurrentProject: vi.fn(),
};
vi.mock("@/contexts/ProjectContext", () => ({ useProject: () => context }));

import { useOutputLanguageAsk } from "./useOutputLanguageAsk";

type Ask = ReturnType<typeof useOutputLanguageAsk>;
const answerOf = (dialog: Ask["dialog"]) => (dialog.props as { onAnswer: (a: "ko" | "en" | null) => void }).onAnswer;
const isOpen = (dialog: Ask["dialog"]) => (dialog.props as { open: boolean }).open;

const onSaveError = vi.fn();
const ask = () => renderHook(() => useOutputLanguageAsk(onSaveError));

beforeEach(() => {
  context.currentProject = { id: "p1", projectType: "text-to-video-rc3" };
  updateProject.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("useOutputLanguageAsk (#1122)", () => {
  it("saves the answer, puts it on the project and does not ask again", async () => {
    const { result } = ask();
    let pending!: Promise<boolean>;
    act(() => {
      pending = result.current.ensureLanguage("An English story.");
    });
    expect(isOpen(result.current.dialog)).toBe(true);

    await act(async () => {
      answerOf(result.current.dialog)("en");
      expect(await pending).toBe(true);
    });
    expect(updateProject).toHaveBeenCalledWith("p1", { outputLanguage: "en" });
    expect(context.setCurrentProject).toHaveBeenCalledWith(expect.objectContaining({ outputLanguage: "en" }));
    await expect(result.current.ensureLanguage("Another English story.")).resolves.toBe(true);
    expect(isOpen(result.current.dialog)).toBe(false);
  });

  it("closing resolves false and saves nothing", async () => {
    const { result } = ask();
    let pending!: Promise<boolean>;
    act(() => {
      pending = result.current.ensureLanguage("An English story.");
    });
    await act(async () => {
      answerOf(result.current.dialog)(null);
      expect(await pending).toBe(false);
    });
    expect(updateProject).not.toHaveBeenCalled();
  });

  it("a failed save resolves false and reports the error", async () => {
    updateProject.mockRejectedValue(new Error("refused"));
    const { result } = ask();
    let pending!: Promise<boolean>;
    act(() => {
      pending = result.current.ensureLanguage("An English story.");
    });
    await act(async () => {
      answerOf(result.current.dialog)("ko");
      expect(await pending).toBe(false);
    });
    expect(onSaveError).toHaveBeenCalledWith(expect.objectContaining({ message: "refused" }));
  });

  it.each([
    ["no project", null, "An English story."],
    ["a non-RC3 project", { projectType: "text-to-video" }, "An English story."],
    ["a stored language", { projectType: "text-to-video-rc3", outputLanguage: "ko" }, "An English story."],
    ["a Korean story", { projectType: "text-to-video-rc3" }, "한국어 원고입니다."],
  ])("does not ask for %s", async (_name, project, sample) => {
    context.currentProject = project;
    const { result } = ask();
    await expect(result.current.ensureLanguage(sample)).resolves.toBe(true);
    expect(isOpen(result.current.dialog)).toBe(false);
  });
});
