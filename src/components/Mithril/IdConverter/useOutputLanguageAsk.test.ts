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
    ["a story in the stored ko", { projectType: "text-to-video-rc3", outputLanguage: "ko" }, "한국어 원고입니다."],
    ["a story in the stored en", { projectType: "text-to-video-rc3", outputLanguage: "en" }, "An English story."],
    [
      "a kept language",
      { projectType: "text-to-video-rc3", outputLanguage: "ko", outputLanguageKept: "ko" },
      "An English story.",
    ],
    ["a Korean story", { projectType: "text-to-video-rc3" }, "한국어 원고입니다."],
  ])("does not ask for %s", async (_name, project, sample) => {
    context.currentProject = project;
    const { result } = ask();
    await expect(result.current.ensureLanguage(sample)).resolves.toBe(true);
    expect(isOpen(result.current.dialog)).toBe(false);
  });
});

describe("a story that disagrees with the stored language (#1148)", () => {
  const EN = "An English story.";
  const KO = "한국어 원고입니다.";
  const storedIn = (dialog: Ask["dialog"]) => (dialog.props as { stored: "ko" | "en" | null }).stored;
  const rc3 = (fields: Record<string, unknown>) => ({ id: "p1", projectType: "text-to-video-rc3", ...fields });

  async function askAndAnswer(result: { current: Ask }, sample: string, answer: "ko" | "en" | null) {
    let pending!: Promise<boolean>;
    act(() => {
      pending = result.current.ensureLanguage(sample);
    });
    expect(isOpen(result.current.dialog)).toBe(true);
    let started!: boolean;
    await act(async () => {
      answerOf(result.current.dialog)(answer);
      started = await pending;
    });
    return started;
  }

  it.each([
    ["ko", EN, "ko", { outputLanguageKept: "ko" }],
    ["ko", EN, "en", { outputLanguage: "en" }],
    ["en", KO, "en", { outputLanguageKept: "en" }],
    ["en", KO, "ko", { outputLanguage: "ko" }],
  ] as const)("stored %s, story %s, answer %s: saves it and does not ask again", async (stored, sample, answer, updates) => {
    context.currentProject = rc3({ outputLanguage: stored });
    const { result, rerender } = ask();
    await expect(askAndAnswer(result, sample, answer)).resolves.toBe(true);
    expect(storedIn(result.current.dialog)).toBe(stored);
    expect(updateProject).toHaveBeenCalledWith("p1", updates);
    expect(context.setCurrentProject).toHaveBeenCalledWith(rc3({ outputLanguage: stored, ...updates }));

    // Before the project context has the answer, and after.
    await expect(result.current.ensureLanguage(sample)).resolves.toBe(true);
    context.currentProject = rc3({ outputLanguage: stored, ...updates });
    rerender();
    await expect(result.current.ensureLanguage(sample)).resolves.toBe(true);
    expect(updateProject).toHaveBeenCalledTimes(1);
  });

  it("Korean for an unset project counts as kept", async () => {
    const { result } = ask();
    await askAndAnswer(result, EN, "ko");
    expect(storedIn(result.current.dialog)).toBeNull();
    expect(updateProject).toHaveBeenCalledWith("p1", { outputLanguage: "ko", outputLanguageKept: "ko" });
  });

  it("asks when the kept language is no longer the stored one", async () => {
    context.currentProject = rc3({ outputLanguage: "en", outputLanguageKept: "ko" });
    const { result } = ask();
    await expect(askAndAnswer(result, KO, null)).resolves.toBe(false);
    expect(updateProject).not.toHaveBeenCalled();
  });

  it("an answer for one project does not silence another", async () => {
    context.currentProject = rc3({ outputLanguage: "ko" });
    const { result, rerender } = ask();
    await askAndAnswer(result, EN, "ko");
    context.currentProjectId = "p2";
    context.currentProject = { ...rc3({ outputLanguage: "ko" }), id: "p2" };
    rerender();
    await askAndAnswer(result, EN, null);
    context.currentProjectId = "p1";
  });
});
