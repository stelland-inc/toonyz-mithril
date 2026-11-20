// @vitest-environment jsdom
/**
 * Story setup (stage 1) regression tests: a new story is a pending draft until applied, discarding
 * it never touches the applied story, applying stamps a source revision, settings are restored and
 * autosaved, Continue follows the shared gate, and Reset distinguishes its two scopes.
 * Every service, the job orchestrator and the digest are mocked: nothing reaches Firestore, S3 or a model.
 */
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const svc = vi.hoisted(() => ({
  getIdConverter: vi.fn(),
  saveIdConverter: vi.fn(),
  updateIdConverter: vi.fn(),
  updateIdConverterGlossary: vi.fn(),
  deleteIdConverter: vi.fn(),
  getChapter: vi.fn(),
  saveChapter: vi.fn(),
  getStorySplits: vi.fn(),
  saveStorySplits: vi.fn(),
  deleteStorySplits: vi.fn(),
  getBackgrounds: vi.fn(),
  getPendingStory: vi.fn(),
  savePendingStory: vi.fn(),
  deletePendingStory: vi.fn(),
}));
vi.mock("../services/firestore", () => svc);

const orchestrator = vi.hoisted(() => ({
  submitGlossaryJob: vi.fn(),
  getJobStatus: vi.fn(),
  cancelJob: vi.fn(),
}));
vi.mock("../IdConverter/hooks/useIdConverterOrchestrator", () => ({
  useIdConverterOrchestrator: () => orchestrator,
}));
vi.mock("../IdConverter/ProcessingView", () => ({ ProcessingView: () => <div data-testid="processing" /> }));
vi.mock("../IdConverter/idConverterChunks", () => ({
  joinConvertedText: () => "",
  loadConvertedText: vi.fn().mockResolvedValue("CONVERTED"),
}));
vi.mock("@/lib/rc3/stagedText", () => ({ takeStagedQuickstartText: () => null }));
vi.mock("@/lib/digest", () => ({ sha256Hex: async (text: string) => `rev:${text}` }));
vi.mock("next/image", () => ({ default: () => null }));
vi.mock("../shared/ProjectSeriesNote", () => ({ ProjectSeriesNote: () => null }));
vi.mock("@/contexts/ProjectContext", () => ({
  useProject: () => ({ currentProjectId: "p1", currentProject: { projectType: "text-to-video-rc3" } }),
}));

const mithril = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
}));
vi.mock("../MithrilContext", () => ({ useMithril: () => mithril.state }));

import IdConverter from "../IdConverter";

const APPLIED_TEXT = "applied story text";
const appliedDoc = {
  fileName: "ep1",
  textFileUrl: "https://cdn/source.txt",
  glossary: [],
  chunks: [],
  currentStep: "completed",
  uploadType: "chapter",
  sourceRevision: `rev:${APPLIED_TEXT}`,
  glossaryVersion: 4,
};

const fetchMock = vi.fn();

function freshMithril(overrides: Record<string, unknown> = {}) {
  return {
    customApiKey: "",
    uploadType: "chapter",
    setUploadType: vi.fn(),
    pipelineSettings: {},
    pipelineSettingsLoaded: true,
    setPipelineSettings: vi.fn().mockResolvedValue(undefined),
    startStorySplit: vi.fn(),
    clearStorySplit: vi.fn().mockResolvedValue(undefined),
    refreshStorySplit: vi.fn().mockResolvedValue(undefined),
    storySplitter: { isLoading: false, error: null, result: null },
    storyAdaptation: { isGenerating: false, parts: {} },
    goToNextStage: vi.fn(),
    storySetupBlock: "settings_missing",
    ...overrides,
  };
}

const textFile = (name: string, text: string) => {
  const file = new File([text], name, { type: name.endsWith(".json") ? "application/json" : "text/plain" });
  Object.defineProperty(file, "text", { value: () => Promise.resolve(text) });
  return file;
};

const renderStage = () =>
  render(
    <LanguageProvider>
      <IdConverter />
    </LanguageProvider>
  );

const chooseFile = async (container: HTMLElement, file: File) => {
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  await act(async () => {
    fireEvent.change(input, { target: { files: [file] } });
  });
};

beforeEach(() => {
  Object.values(svc).forEach((fn) => fn.mockReset());
  Object.values(orchestrator).forEach((fn) => fn.mockReset());
  svc.getIdConverter.mockResolvedValue(appliedDoc);
  svc.getPendingStory.mockResolvedValue(null);
  svc.savePendingStory.mockResolvedValue(undefined);
  svc.deletePendingStory.mockResolvedValue(undefined);
  svc.saveIdConverter.mockResolvedValue(undefined);
  svc.updateIdConverter.mockResolvedValue(undefined);
  svc.deleteIdConverter.mockResolvedValue(undefined);
  svc.getChapter.mockResolvedValue({ content: "CONVERTED", uploadType: "chapter" });
  svc.getStorySplits.mockResolvedValue({ parts: [{ text: "CONVERTED", cliffhangers: [] }] });
  orchestrator.submitGlossaryJob.mockResolvedValue({ success: true, jobId: "g-new" });
  orchestrator.cancelJob.mockResolvedValue({ success: true });
  orchestrator.getJobStatus.mockResolvedValue({ status: "completed" });
  mithril.state = freshMithril();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/mithril/s3/proxy")) {
      const target = decodeURIComponent(url.split("url=")[1] ?? "");
      return new Response(target.includes("pending") ? "draft story text" : APPLIED_TEXT, { status: 200 });
    }
    if (url === "/api/mithril/s3/text") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      const name = body.textType === "id-converter-pending" ? "pending.txt" : "source.txt";
      return new Response(JSON.stringify({ success: true, url: `https://cdn/${name}` }), { status: 200 });
    }
    if (url.startsWith("/api/story-splitter/orchestrator/config")) {
      return new Response(JSON.stringify({ episodeModeEnabled: false }), { status: 200 });
    }
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Story setup: replacing the story", () => {
  it("keeps a new file as a pending draft and leaves the applied story untouched", async () => {
    const { container } = renderStage();
    await screen.findByText(t("story_setup_change_story"));

    await chooseFile(container, textFile("ep2.txt", "draft story text"));

    await waitFor(() => expect(svc.savePendingStory).toHaveBeenCalledTimes(1));
    expect(svc.savePendingStory.mock.calls[0][1]).toMatchObject({
      fileName: "ep2",
      textFileUrl: "https://cdn/pending.txt",
      textDigest: "rev:draft story text",
      source: "file",
    });
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();
    expect(await screen.findByText(t("story_setup_pending_title"))).toBeTruthy();
    expect(screen.getByText(t("story_setup_pending_body"))).toBeTruthy();
  });

  it("discarding the draft deletes only the draft", async () => {
    svc.getPendingStory.mockResolvedValue({
      fileName: "ep2",
      textFileUrl: "https://cdn/pending.txt",
      charCount: 16,
      textDigest: "rev:draft story text",
      source: "file",
      createdAt: { seconds: 1 },
    });
    renderStage();
    // A saved draft is back after a reload.
    await screen.findByText(t("story_setup_pending_title"));

    fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_discard")) }));

    await waitFor(() => expect(svc.deletePendingStory).toHaveBeenCalledWith("p1"));
    expect(svc.deleteIdConverter).not.toHaveBeenCalled();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByText(t("story_setup_pending_title"))).toBeNull());
  });

  it("applying the draft makes it the source, stamps its revision and clears the old split", async () => {
    svc.getPendingStory.mockResolvedValue({
      fileName: "ep2",
      textFileUrl: "https://cdn/pending.txt",
      charCount: 16,
      textDigest: "rev:draft story text",
      source: "file",
      createdAt: { seconds: 1 },
    });
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));

    fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_apply")) }));

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(svc.saveIdConverter.mock.calls[0][1]).toMatchObject({
      fileName: "ep2",
      textFileUrl: "https://cdn/source.txt",
      currentStep: "upload",
      sourceRevision: "rev:draft story text",
      previousSourceRevision: `rev:${APPLIED_TEXT}`,
      glossaryVersion: 4,
    });
    expect((mithril.state.clearStorySplit as ReturnType<typeof vi.fn>)).toHaveBeenCalled();
    expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(svc.deletePendingStory).toHaveBeenCalledWith("p1"));
  });

  it("the same story again changes nothing", async () => {
    const { container } = renderStage();
    await screen.findByText(t("story_setup_change_story"));

    await chooseFile(container, textFile("ep1-again.txt", APPLIED_TEXT));

    expect(await screen.findByText(t("story_setup_same_story"))).toBeTruthy();
    expect(svc.savePendingStory).not.toHaveBeenCalled();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
  });

  it("applies the first story of a fresh project directly", async () => {
    svc.getIdConverter.mockResolvedValue(null);
    const { container } = renderStage();
    await screen.findByText(t("story_reader_empty_title"));

    await chooseFile(container, textFile("ep1.txt", "first story"));

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(svc.saveIdConverter.mock.calls[0][1]).toMatchObject({ sourceRevision: "rev:first story", previousSourceRevision: null });
    expect(svc.savePendingStory).not.toHaveBeenCalled();
  });

  it("asks before a project file replaces the current story", async () => {
    const { container } = renderStage();
    await screen.findByText(t("story_setup_change_story"));

    await chooseFile(container, textFile("saved.json", JSON.stringify({ fileName: "x", originalFullText: "y" })));

    expect(await screen.findByText(t("story_setup_json_title"))).toBeTruthy();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
  });
});

describe("Story setup: settings", () => {
  it("shows the saved settings again after leaving and coming back", async () => {
    mithril.state = freshMithril({
      pipelineSettings: { targetDuration: "90s", genreHint: "romance_fantasy", customInstruction: "Keep the outfit" },
    });
    const first = renderStage();
    expect(await screen.findByDisplayValue("Keep the outfit")).toBeTruthy();
    first.unmount();

    renderStage();
    // Visible, not folded away: the field is in the document and filled.
    expect(await screen.findByDisplayValue("Keep the outfit")).toBeTruthy();
    expect(svc.getIdConverter).toHaveBeenCalled();
  });

  it("saves a change on its own, without any button", async () => {
    renderStage();
    const extra = await screen.findByPlaceholderText(t("story_setup_extra_placeholder"));

    fireEvent.change(extra, { target: { value: "Focus on the duel" } });

    await waitFor(
      () =>
        expect(mithril.state.setPipelineSettings as ReturnType<typeof vi.fn>).toHaveBeenCalledWith(
          expect.objectContaining({ customInstruction: "Focus on the duel" })
        ),
      { timeout: 2000 }
    );
  });
});

describe("Story setup: continue and reset", () => {
  it("Continue follows the shared gate", async () => {
    const view = renderStage();
    const blocked = await screen.findByRole("button", { name: new RegExp(t("story_setup_continue")) });
    expect((blocked as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(t("story_setup_block_settings_missing"))).toBeTruthy();
    view.unmount();

    mithril.state = freshMithril({ storySetupBlock: null });
    renderStage();
    const ready = await screen.findByRole("button", { name: new RegExp(t("story_setup_continue")) });
    expect((ready as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(ready);
    expect(mithril.state.goToNextStage).toHaveBeenCalledTimes(1);
  });

  it("Start over clears Story setup but keeps the settings and every later output", async () => {
    renderStage();
    fireEvent.click(await screen.findByRole("button", { name: new RegExp(t("story_setup_reset")) }));
    expect(await screen.findByText(t("story_setup_reset_title"))).toBeTruthy();
    // Without a draft, only "Start over" can be chosen.
    expect((screen.getByRole("radio", { name: new RegExp(t("story_setup_reset_draft_title")) }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${t("story_setup_reset_all_confirm")}$`) }));

    await waitFor(() => expect(svc.deleteIdConverter).toHaveBeenCalledWith("p1"));
    expect(mithril.state.clearStorySplit).toHaveBeenCalled();
    expect(mithril.state.setPipelineSettings).not.toHaveBeenCalled();
  });
});

describe("Story setup: switching a split novel to one chapter (audit RC3-03)", () => {
  const novelWithEpisodes = () => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel", convertedTextUrl: "https://cdn/converted.txt" });
    svc.getChapter.mockResolvedValue({ content: "CONVERTED", uploadType: "novel" });  // the mocked converted text
    svc.getStorySplits.mockResolvedValue({ parts: [{ text: "PART A", cliffhangers: [] }, { text: "PART B", cliffhangers: [] }] });
    svc.saveChapter.mockResolvedValue(undefined);
    svc.saveStorySplits.mockResolvedValue(undefined);
    mithril.state = freshMithril({
      uploadType: "novel",
      storySetupBlock: null,
      storySplitter: {
        isLoading: false,
        error: null,
        result: { parts: [{ text: "PART A", cliffhangers: [] }, { text: "PART B", cliffhangers: [] }] },
      },
    });
  };

  it("asks first, then replaces the episodes with the whole story as one part", async () => {
    novelWithEpisodes();
    renderStage();
    fireEvent.click(await screen.findByText(t("upload_type_chapter")));

    expect(await screen.findByText(t("story_setup_switch_chapter_title"))).toBeTruthy();
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText(t("story_setup_switch_chapter_confirm")));

    // The one part is exactly the chapter text the Script step reads, so a new script's digest is a current part.
    await waitFor(() =>
      expect(svc.saveStorySplits).toHaveBeenCalledWith("p1", { guidelines: "", parts: [{ text: "CONVERTED", cliffhangers: [] }] })
    );
    expect(mithril.state.refreshStorySplit).toHaveBeenCalled();
  });

  it("keeps the episodes when the user cancels", async () => {
    novelWithEpisodes();
    renderStage();
    fireEvent.click(await screen.findByText(t("upload_type_chapter")));
    fireEvent.click(await screen.findByText(t("cancel")));
    await waitFor(() => expect(screen.queryByText(t("story_setup_switch_chapter_title"))).toBeNull());
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
    expect(svc.updateIdConverter).not.toHaveBeenCalledWith("p1", { uploadType: "chapter" });
  });
});

