// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- test fixtures: Korean labels and story text, not UI strings */
/**
 * Story setup (stage 1) regression tests: a new story is a pending draft until applied, discarding
 * it never touches the applied story, applying stamps a source revision, settings are restored and
 * autosaved, Continue follows the shared gate, and Reset distinguishes its two scopes.
 * Every service, the job orchestrator and the digest are mocked: nothing reaches Firestore, S3 or a model.
 */
import React from "react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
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
  deleteChapter: vi.fn(),
  getStorySplits: vi.fn(),
  saveStorySplits: vi.fn(),
  deleteStorySplits: vi.fn(),
  getBackgrounds: vi.fn(),
  getPendingStory: vi.fn(),
  savePendingStory: vi.fn(),
  deletePendingStory: vi.fn(),
  updateProject: vi.fn(),
}));
vi.mock("../services/firestore", () => svc);

const orchestrator = vi.hoisted(() => ({
  submitGlossaryJob: vi.fn(),
  getJobStatus: vi.fn(),
  cancelJob: vi.fn(),
}));
// The screen's job-update handler, so a test can report a finished glossary job.
const jobUpdates = vi.hoisted(() => ({ send: null as null | ((update: Record<string, unknown>) => void) }));
vi.mock("../IdConverter/hooks/useIdConverterOrchestrator", () => ({
  useIdConverterOrchestrator: (opts: { onJobUpdate: (update: Record<string, unknown>) => void }) => {
    jobUpdates.send = opts.onJobUpdate;
    return orchestrator;
  },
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
// RC3 by default; the old-workflow guards switch this to "text-to-video".
// The test stories are English, so English is stored unless a test changes it (#1122 and #1148 ask otherwise).
const project = vi.hoisted(() => ({
  type: "text-to-video-rc3",
  outputLanguage: "en" as "ko" | "en" | undefined,
}));
vi.mock("@/contexts/ProjectContext", () => ({
  useProject: () => ({
    currentProjectId: "p1",
    currentProject: { projectType: project.type, outputLanguage: project.outputLanguage },
    setCurrentProject: vi.fn(),
  }),
}));

const mithril = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
}));
vi.mock("../MithrilContext", () => ({ useMithril: () => mithril.state }));

import IdConverter from "../IdConverter";
import { loadConvertedText } from "../IdConverter/idConverterChunks";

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
    cancelStorySplit: vi.fn().mockResolvedValue(undefined),
    storySplitter: { isLoading: false, error: null, result: null },
    storyAdaptation: { isGenerating: false, parts: {} },
    goToNextStage: vi.fn(),
    storySetupBlock: "settings_missing",
    setStorySetupSaveState: vi.fn(),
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
  const input = container.querySelector('[data-testid="story-file-input"]') as HTMLInputElement;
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
  project.type = "text-to-video-rc3";
  jobUpdates.send = null;
  svc.deleteChapter.mockResolvedValue(undefined);
  (loadConvertedText as ReturnType<typeof vi.fn>).mockClear();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/mithril/s3/proxy")) {
      const target = decodeURIComponent(url.split("url=")[1] ?? "");
      return new Response(target.includes("pending") ? "draft story text" : APPLIED_TEXT, { status: 200 });
    }
    if (url === "/api/mithril/s3/text") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      if (body.textType === "id-converter-prepared") {
        const key = "mithril/p1/id-converter/file-1/converted.txt";
        return new Response(JSON.stringify({ success: true, url: `https://cdn/${key}`, key }), { status: 200 });
      }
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
    // One story file is the novel path; a new one-chapter project takes its files in the rows (#1175).
    mithril.state = freshMithril({ uploadType: "novel" });
    const { container } = renderStage();
    await screen.findByText(t("story_setup_start_hint"));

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

describe("Story setup: a new project in Single Chapter mode (#1175)", () => {
  // No doc before the PD clicks "one chapter"; after the click, a doc holding only that choice (a reload).
  it.each([null, { uploadType: "chapter" }])("takes several files in order and analyzes them (stored doc: %o)", async (initial) => {
    let stored: Record<string, unknown> | null = initial;
    svc.getIdConverter.mockImplementation(async () => stored);
    svc.updateIdConverter.mockImplementation(async (_id: string, input: Record<string, unknown>) => {
      stored = { ...stored, ...input };
    });
    const { container } = renderStage();
    await screen.findByText(t("id_converter_chapter_dropzone_text"));

    await act(async () => {
      fireEvent.change(container.querySelector('input[type="file"][multiple]') as HTMLInputElement, {
        target: { files: [textFile("ch1.txt", "one"), textFile("ch2.txt", "two")] },
      });
    });
    await waitFor(() => expect(stored?.chapters).toMatchObject([{ fileName: "ch1.txt" }, { fileName: "ch2.txt" }]));
    fireEvent.click(screen.getByRole("button", { name: t("id_converter_chapter_analyze") }));

    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));
    const ids = (stored!.chapters as { id: string }[]).map((c) => c.id);
    expect(orchestrator.submitGlossaryJob.mock.calls[0][0].chapterSources.map((c: { id: string }) => c.id)).toEqual(ids);
  });

  it("picks a running analysis up again after a reload", async () => {
    const chapter = { id: "c1", fileName: "ch1.txt", key: "k/c1.txt", url: "https://cdn/c1.txt", charCount: 3 };
    svc.getIdConverter.mockResolvedValue({ fileName: "", currentStep: "upload", uploadType: "chapter", chapters: [chapter], glossaryJobId: "g1" });
    orchestrator.getJobStatus.mockResolvedValue({ status: "generating" });
    renderStage();

    const analyze = await screen.findByRole("button", { name: t("id_converter_chapter_analyze") });
    await waitFor(() => expect(orchestrator.getJobStatus).toHaveBeenCalledWith("g1"));
    expect((analyze as HTMLButtonElement).disabled).toBe(true);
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

describe("Story setup: video length (Stream B)", () => {
  it("offers 30 to 180 seconds in plain words and saves 120 seconds", async () => {
    renderStage();
    const choices = ["30초", "60초", "90초", "120초", "180초"];
    for (const label of choices) expect(await screen.findByRole("button", { name: label })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "120초" }));

    await waitFor(
      () =>
        expect(mithril.state.setPipelineSettings as ReturnType<typeof vi.fn>).toHaveBeenCalledWith(
          expect.objectContaining({ targetDuration: "120s" })
        ),
      { timeout: 2000 }
    );
  });
});

describe("Story setup: continue and reset", () => {
  it("has no second way forward: Next in the step header is the only one", async () => {
    mithril.state = freshMithril({ storySetupBlock: null });
    renderStage();
    await screen.findByText(t("story_setup_change_story"));
    expect(screen.queryByRole("button", { name: new RegExp(t("story_setup_continue")) })).toBeNull();
  });

  it("without a story there is one column: no preview and no Analysis tab that leads nowhere", async () => {
    svc.getIdConverter.mockResolvedValue(null);
    renderStage();
    await screen.findByText(t("story_setup_start_hint"));
    expect(screen.getByTestId("story-setup-layout").dataset.preview).toBe("false");
    expect(screen.queryByText(t("story_reader_title"))).toBeNull();
    expect(screen.queryByRole("button", { name: t("story_reader_view_analysis") })).toBeNull();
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


const OLD_WORKFLOW = "text-to-video";
const draftOnFile = () =>
  svc.getPendingStory.mockResolvedValue({
    fileName: "ep2",
    textFileUrl: "https://cdn/pending.txt",
    charCount: 16,
    textDigest: "rev:draft story text",
    source: "file",
    createdAt: { seconds: 1 },
  });
const applyDraft = async () => {
  renderStage();
  await screen.findByText(t("story_setup_pending_title"));
  fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_apply")) }));
  await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));
};
const proxyCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith("/api/mithril/s3/proxy"));

describe("Story setup: stored story texts are read fresh (audit D, RC3)", () => {
  it("reads the applied story, the draft and the prepared text uncached", async () => {
    draftOnFile();
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));
    await waitFor(() => expect(proxyCalls().length).toBeGreaterThanOrEqual(2));
    // Both caches are skipped: the browser's (no-store) and the proxy server's (fresh=1).
    for (const [url, init] of proxyCalls()) {
      expect(init).toMatchObject({ cache: "no-store" });
      expect(String(url)).toMatch(/&fresh=1$/);
    }

    // The prepared text goes through a reader that also skips both.
    const readPrepared = (loadConvertedText as ReturnType<typeof vi.fn>).mock.calls[0]?.[1] as typeof fetch;
    expect(typeof readPrepared).toBe("function");
    await readPrepared("/api/mithril/s3/proxy?url=x");
    expect(fetchMock).toHaveBeenLastCalledWith("/api/mithril/s3/proxy?url=x&fresh=1", { cache: "no-store" });
  });

  it("the old workflow reads them exactly as before", async () => {
    project.type = OLD_WORKFLOW;
    draftOnFile();
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));
    await waitFor(() => expect(proxyCalls().length).toBeGreaterThanOrEqual(2));
    for (const call of proxyCalls()) {
      expect(call).toHaveLength(1);
      expect(String(call[0])).not.toContain("fresh=1");
    }
    expect((loadConvertedText as ReturnType<typeof vi.fn>).mock.calls[0]?.[1]).toBeUndefined();
  });
});

/** The proxy's answer when storage can't give a story text back: an error, never an older copy (audit D). */
const failReads = (file: string) => {
  const served = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
    String(url).startsWith("/api/mithril/s3/proxy") && decodeURIComponent(String(url)).includes(file)
      ? new Response(
          JSON.stringify({ error: "The story text could not be read from storage.", code: "story_text_unavailable" }),
          { status: 502, headers: { "Content-Type": "application/json" } }
        )
      : served(url, init)
  );
};
const uploads = () => fetchMock.mock.calls.filter(([url]) => url === "/api/mithril/s3/text");

describe.each([
  ["RC3", "text-to-video-rc3"],
  ["the old workflow", OLD_WORKFLOW],
])("Story setup, %s: a story text storage can't give back (audit D)", (_workflow, type) => {
  beforeEach(() => {
    project.type = type;
  });

  it("a draft that can't be read is not applied", async () => {
    draftOnFile();
    failReads("pending.txt");
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));

    fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_apply")) }));

    expect(await screen.findByText(t("story_setup_apply_failed"))).toBeTruthy();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    expect(uploads()).toHaveLength(0);
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();
    expect(svc.deletePendingStory).not.toHaveBeenCalled();
  });

  it("an applied story that can't be read is not shown, and nothing is written back", async () => {
    failReads("source.txt");
    renderStage();

    // Like a project without a stored original: the screen shows the prepared text, labelled as such.
    expect(await screen.findByText(t("story_setup_prepared_text"))).toBeTruthy();
    expect(screen.queryByText(APPLIED_TEXT)).toBeNull();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    expect(svc.updateIdConverter).not.toHaveBeenCalled();
    expect(uploads()).toHaveLength(0);
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();
  });
});

describe("Story setup: places dropped by a new story's glossary (audit F1)", () => {
  const garden = { name: "Garden", type: "LOCATION", variants: [{ id: "L_GARDEN", description: "garden", tags: [] }] };
  const hero = { name: "Hero", type: "CHARACTER", variants: [{ id: "C_HERO", description: "hero", tags: [] }] };
  const oldGlossary = [garden, hero];

  const newStoryDropsTheGarden = async () => {
    let doc: Record<string, unknown> = { ...appliedDoc, glossary: oldGlossary };
    svc.getIdConverter.mockImplementation(async () => doc);
    svc.getBackgrounds.mockResolvedValue([{ id: "bg1", name: "Rose garden", matchedLocationId: "L_GARDEN" }]);
    svc.updateIdConverterGlossary.mockResolvedValue(undefined);
    draftOnFile();
    await applyDraft();
    doc = { ...appliedDoc, sourceRevision: "rev:draft story text", glossary: [hero] };
    await act(async () => {
      jobUpdates.send?.({ jobType: "id_converter_glossary", jobId: "g-new", status: "completed" });
    });
  };

  it("RC3: warns about the backgrounds but never offers the old story's glossary back", async () => {
    await newStoryDropsTheGarden();

    expect(await screen.findByText(t("story_setup_places_removed_title"))).toBeTruthy();
    expect(screen.getByText(/Rose garden/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("id_converter_glossary_revert_confirm") })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: t("story_setup_places_removed_ok") }));
    await waitFor(() => expect(screen.queryByText(t("story_setup_places_removed_title"))).toBeNull());
    expect(svc.updateIdConverterGlossary).not.toHaveBeenCalled();
  });

  it("the old workflow still offers the previous glossary back", async () => {
    project.type = OLD_WORKFLOW;
    await newStoryDropsTheGarden();

    expect(await screen.findByText(t("id_converter_glossary_dropped_title"))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: t("id_converter_glossary_revert_confirm") }));
    await waitFor(() => expect(svc.updateIdConverterGlossary).toHaveBeenCalledWith("p1", oldGlossary));
  });
});

describe("Story setup: a settings save that fails (audit F8)", () => {
  const typeExtra = async (value: string) => {
    const extra = await screen.findByPlaceholderText(t("story_setup_extra_placeholder"));
    fireEvent.change(extra, { target: { value } });
    return extra as HTMLTextAreaElement;
  };
  const saveStates = () =>
    (mithril.state.setStorySetupSaveState as ReturnType<typeof vi.fn>).mock.calls.map(([state]) => state);

  it("RC3: undoes the change, says so, and holds Next until the producer answers", async () => {
    mithril.state = freshMithril({
      pipelineSettings: { customInstruction: "Keep the outfit" },
      setPipelineSettings: vi.fn().mockRejectedValue(new Error("permission-denied")),
    });
    renderStage();
    expect(await screen.findByDisplayValue("Keep the outfit")).toBeTruthy();
    const extra = await typeExtra("Focus on the duel");

    // The save status shows in both settings panels (narrow and wide layouts).
    expect((await screen.findAllByText(t("story_setup_save_undone"), undefined, { timeout: 2000 })).length).toBeGreaterThan(0);
    expect(extra.value).toBe("Keep the outfit");
    expect(saveStates()).toContain("saving");
    expect(saveStates().at(-1)).toBe("failed");

    fireEvent.click(screen.getAllByRole("button", { name: t("story_setup_save_keep_saved") })[0]);
    await waitFor(() => expect(screen.queryAllByText(t("story_setup_save_undone"))).toHaveLength(0));
    expect(saveStates().at(-1)).toBe("idle");
    expect(extra.value).toBe("Keep the outfit");
  });

  it("RC3: Try again puts the change back and saves it", async () => {
    const setPipelineSettings = vi.fn().mockRejectedValueOnce(new Error("unavailable")).mockResolvedValue(undefined);
    mithril.state = freshMithril({ setPipelineSettings });
    renderStage();
    const extra = await typeExtra("Focus on the duel");
    await screen.findAllByText(t("story_setup_save_undone"), undefined, { timeout: 2000 });
    expect(extra.value).toBe("");

    fireEvent.click(screen.getAllByRole("button", { name: t("story_setup_save_retry") })[0]);
    expect(extra.value).toBe("Focus on the duel");
    await waitFor(() => expect(setPipelineSettings).toHaveBeenCalledTimes(2), { timeout: 2000 });
    expect(setPipelineSettings.mock.calls[1][0]).toMatchObject({ customInstruction: "Focus on the duel" });
    await waitFor(() => expect(saveStates().at(-1)).toBe("idle"));
    expect(screen.queryAllByText(t("story_setup_save_undone"))).toHaveLength(0);
  });

  it("the old workflow keeps the typed value with its retry, and reports no save state", async () => {
    project.type = OLD_WORKFLOW;
    mithril.state = freshMithril({ setPipelineSettings: vi.fn().mockRejectedValue(new Error("offline")) });
    renderStage();
    const extra = await typeExtra("Focus on the duel");

    expect((await screen.findAllByText(t("story_setup_save_failed"), undefined, { timeout: 2000 })).length).toBeGreaterThan(0);
    expect(extra.value).toBe("Focus on the duel");
    expect(screen.queryAllByText(t("story_setup_save_undone"))).toHaveLength(0);
    expect(mithril.state.setStorySetupSaveState).not.toHaveBeenCalled();
  });
});

describe("Story setup: Create episodes waits for the settings to be saved (audit N5)", () => {
  const savedSettings = { targetDuration: "90s", genreHint: "romance_fantasy", episodeCount: 8 };
  const novelReady = (setPipelineSettings: ReturnType<typeof vi.fn>) => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel", convertedTextUrl: "https://cdn/converted.txt" });
    svc.getChapter.mockResolvedValue({ content: "CONVERTED", uploadType: "novel" });
    svc.getStorySplits.mockResolvedValue(null);
    mithril.state = freshMithril({ uploadType: "novel", storySetupBlock: null, pipelineSettings: savedSettings, setPipelineSettings });
  };
  const createButton = async () => {
    const create = await screen.findByRole("button", { name: t("id_converter_generate_story_adaptation") });
    await waitFor(() => expect(create.hasAttribute("disabled")).toBe(false));
    return create;
  };
  const oneMoreEpisode = () =>
    fireEvent.click(screen.getAllByRole("button", { name: t("mithril_home_quickstart_episode_increase") })[0]);
  const split = () => mithril.state.startStorySplit as ReturnType<typeof vi.fn>;

  it("RC3: a change whose save fails at the click is not split; it is undone and the button waits", async () => {
    const setPipelineSettings = vi.fn().mockRejectedValue(new Error("unavailable"));
    novelReady(setPipelineSettings);
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    onTestFinished(() => quiet.mockRestore());
    renderStage();
    const create = await createButton();

    oneMoreEpisode(); // 8 -> 9, not saved yet
    await act(async () => {
      fireEvent.click(create); // before the autosave: flush() saves now, and the save fails
    });

    await waitFor(() => expect(setPipelineSettings).toHaveBeenCalledWith(expect.objectContaining({ episodeCount: 9 })));
    expect((await screen.findAllByText(t("story_setup_save_undone"))).length).toBeGreaterThan(0);
    expect(split()).not.toHaveBeenCalled();
    expect(create.hasAttribute("disabled")).toBe(true);

    // Keeping the saved settings frees it again, and the split uses the saved count.
    fireEvent.click(screen.getAllByRole("button", { name: t("story_setup_save_keep_saved") })[0]);
    await waitFor(() => expect(create.hasAttribute("disabled")).toBe(false));
    await act(async () => {
      fireEvent.click(create);
    });
    await waitFor(() => expect(split()).toHaveBeenCalledTimes(1));
    expect(split().mock.calls[0][2]).toBe(8);
  });

  it("RC3: a change saved at the click is split with the saved values, after the save", async () => {
    const setPipelineSettings = vi.fn().mockResolvedValue(undefined);
    novelReady(setPipelineSettings);
    renderStage();
    const create = await createButton();

    oneMoreEpisode();
    await act(async () => {
      fireEvent.click(create);
    });

    await waitFor(() => expect(split()).toHaveBeenCalledTimes(1));
    expect(setPipelineSettings).toHaveBeenCalledWith(expect.objectContaining({ episodeCount: 9 }));
    expect(setPipelineSettings.mock.invocationCallOrder[0]).toBeLessThan(split().mock.invocationCallOrder[0]);
    expect(split().mock.calls[0][0]).toBe("CONVERTED");
    expect(split().mock.calls[0][2]).toBe(9);
  });

  it("RC3: the episode count shown (8) counts as chosen: Create episodes works untouched and saves it first", async () => {
    const setPipelineSettings = vi.fn().mockResolvedValue(undefined);
    novelReady(setPipelineSettings);
    // Length and genre were saved; the episode count never was.
    mithril.state = { ...mithril.state, pipelineSettings: { targetDuration: "90s", genreHint: "romance_fantasy" } };
    renderStage();
    const create = await createButton();
    expect(screen.queryAllByText(t("id_converter_video_config_required"))).toHaveLength(0);

    await act(async () => {
      fireEvent.click(create);
    });

    await waitFor(() => expect(split()).toHaveBeenCalledTimes(1));
    expect(split().mock.calls[0][2]).toBe(8);
    expect(setPipelineSettings).toHaveBeenCalledWith({ episodeCount: 8 });
    const saveOrder = setPipelineSettings.mock.invocationCallOrder[setPipelineSettings.mock.calls.findIndex((c) => c[0]?.episodeCount === 8)];
    expect(saveOrder).toBeLessThan(split().mock.invocationCallOrder[0]);
  });

  it("RC3: an untouched episode count whose save fails is not split", async () => {
    const setPipelineSettings = vi.fn().mockRejectedValue(new Error("unavailable"));
    novelReady(setPipelineSettings);
    mithril.state = { ...mithril.state, pipelineSettings: { targetDuration: "90s", genreHint: "romance_fantasy" } };
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    onTestFinished(() => quiet.mockRestore());
    renderStage();
    const create = await createButton();

    await act(async () => {
      fireEvent.click(create);
    });

    await waitFor(() => expect(setPipelineSettings).toHaveBeenCalledWith({ episodeCount: 8 }));
    expect(split()).not.toHaveBeenCalled();
  });

  it("the old workflow splits with the typed values even when their save fails, as before", async () => {
    project.type = OLD_WORKFLOW;
    const setPipelineSettings = vi.fn().mockRejectedValue(new Error("offline"));
    novelReady(setPipelineSettings);
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    onTestFinished(() => quiet.mockRestore());
    renderStage();
    const create = await createButton();

    oneMoreEpisode();
    await act(async () => {
      fireEvent.click(create);
    });

    await waitFor(() => expect(split()).toHaveBeenCalledTimes(1));
    expect(split().mock.calls[0][2]).toBe(9);
    expect((await screen.findAllByText(t("story_setup_save_failed"))).length).toBeGreaterThan(0);
    expect(create.hasAttribute("disabled")).toBe(false);
  });
});

describe("Story setup: applying a story clears the old chapter text (audit F10a)", () => {
  it("RC3: the old chapter text is removed when the new story is applied", async () => {
    draftOnFile();
    await applyDraft();
    expect(svc.deleteChapter).toHaveBeenCalledWith("p1");
    expect(svc.deleteChapter.mock.invocationCallOrder[0]).toBeGreaterThan(svc.saveIdConverter.mock.invocationCallOrder[0]);
  });

  it("the old workflow keeps it, as before", async () => {
    project.type = OLD_WORKFLOW;
    draftOnFile();
    await applyDraft();
    expect(svc.deleteChapter).not.toHaveBeenCalled();
  });
});

describe("Story setup: loading a project file resets the split (audit F10b)", () => {
  const projectFile = textFile(
    "saved.json",
    JSON.stringify({
      fileName: "saved",
      originalFullText: "saved story",
      glossary: [],
      chunks: [],
      convertedText: "SAVED CONVERTED",
      currentStep: "completed",
      uploadType: "chapter",
    })
  );

  it("RC3: drops the old split and chapter, then rebuilds them from the loaded story", async () => {
    svc.getIdConverter.mockResolvedValue(null);
    svc.getChapter.mockResolvedValue(null);
    svc.getStorySplits.mockResolvedValue(null);
    svc.saveChapter.mockResolvedValue(undefined);
    svc.saveStorySplits.mockResolvedValue(undefined);
    const { container } = renderStage();
    await screen.findByText(t("story_setup_start_hint"));

    await chooseFile(container, projectFile);

    await waitFor(() => expect(mithril.state.refreshStorySplit).toHaveBeenCalled());
    expect(mithril.state.clearStorySplit).toHaveBeenCalled();
    expect(svc.deleteChapter).toHaveBeenCalledWith("p1");
    expect(svc.saveChapter).toHaveBeenCalledWith("p1", expect.objectContaining({ content: "SAVED CONVERTED", uploadType: "chapter" }));
    expect(svc.saveStorySplits).toHaveBeenCalledWith("p1", { guidelines: "", parts: [{ text: "SAVED CONVERTED", cliffhangers: [] }] });
  });

  it("the old workflow loads it as before, keeping the split", async () => {
    project.type = OLD_WORKFLOW;
    svc.getIdConverter.mockResolvedValue(null);
    const { container } = renderStage();
    await screen.findByText(t("story_setup_start_hint"));

    await chooseFile(container, projectFile);

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(mithril.state.clearStorySplit).not.toHaveBeenCalled();
    expect(svc.deleteChapter).not.toHaveBeenCalled();
    // Audit N6 is RC3 only: the old workflow stores no prepared text and writes the doc exactly as before.
    expect(textUploads().map((body) => body.textType)).toEqual(["id-converter"]);
    expect(svc.saveIdConverter.mock.calls[0][1]).not.toHaveProperty("convertedTextUrl");
    expect(svc.saveIdConverter.mock.calls[0][1]).not.toHaveProperty("convertedTextKey");
  });
});

const textUploads = () =>
  fetchMock.mock.calls
    .filter(([url]) => url === "/api/mithril/s3/text")
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)) as { textType: string; text: string });

describe("Story setup: a loaded project file keeps its prepared text (audit N6)", () => {
  const PREPARED_KEY = "mithril/p1/id-converter/file-1/converted.txt";
  const novelFile = (overrides: Record<string, unknown> = {}) =>
    textFile(
      "saved.json",
      JSON.stringify({
        fileName: "saved",
        originalFullText: "saved story",
        glossary: [],
        chunks: [],
        convertedText: "SAVED CONVERTED",
        currentStep: "completed",
        uploadType: "novel",
        ...overrides,
      })
    );
  const loadInto = async (file: File) => {
    svc.getIdConverter.mockResolvedValue(null);
    svc.getChapter.mockResolvedValue(null);
    svc.getStorySplits.mockResolvedValue(null);
    svc.saveChapter.mockResolvedValue(undefined);
    mithril.state = freshMithril({ uploadType: "novel", storySetupBlock: null });
    const { container } = renderStage();
    await screen.findByText(t("story_setup_start_hint"));
    await chooseFile(container, file);
  };

  it("RC3: stores the prepared text at its own address before the doc, and the doc records it", async () => {
    await loadInto(novelFile());

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(textUploads()).toEqual([
      expect.objectContaining({ textType: "id-converter", text: "saved story" }),
      expect.objectContaining({ textType: "id-converter-prepared", text: "SAVED CONVERTED" }),
    ]);
    const preparedUpload = fetchMock.mock.invocationCallOrder[
      fetchMock.mock.calls.findIndex(([url, init]) => url === "/api/mithril/s3/text" && String((init as RequestInit).body).includes("id-converter-prepared"))
    ];
    expect(preparedUpload).toBeLessThan(svc.saveIdConverter.mock.invocationCallOrder[0]);
    expect(svc.saveIdConverter.mock.calls[0][1]).toMatchObject({
      currentStep: "completed",
      convertedTextUrl: `https://cdn/${PREPARED_KEY}`,
      convertedTextKey: PREPARED_KEY,
    });
  });

  it("RC3: after a reload, the stored doc gives the prepared text back and episodes can be created", async () => {
    await loadInto(novelFile());
    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    const stored = svc.saveIdConverter.mock.calls[0][1];
    cleanup();

    // A fresh visit reads what the load stored. The real loader reads the address (idConverterChunks tests); here
    // the mock answers the same way: the text when the doc has an address, nothing when it has none.
    const mocked = loadConvertedText as ReturnType<typeof vi.fn>;
    try {
      mocked.mockImplementation(async (doc: { convertedTextUrl?: string | null } | null) =>
        doc?.convertedTextUrl ? "SAVED CONVERTED" : ""
      );
      svc.getIdConverter.mockResolvedValue({ ...stored, generatedAt: null });
      svc.getStorySplits.mockResolvedValue(null);
      mithril.state = freshMithril({
        uploadType: "novel",
        storySetupBlock: null,
        pipelineSettings: { targetDuration: "90s", genreHint: "romance_fantasy", episodeCount: 8 },
      });
      renderStage();
      const create = await screen.findByRole("button", { name: t("id_converter_generate_story_adaptation") });
      await waitFor(() => expect(create.hasAttribute("disabled")).toBe(false));
      expect(mocked).toHaveBeenCalledWith(expect.objectContaining({ convertedTextUrl: `https://cdn/${PREPARED_KEY}` }), expect.anything());
    } finally {
      mocked.mockReset();
      mocked.mockResolvedValue("CONVERTED");
    }
  });

  it("RC3: a failed upload of the prepared text is an error and stores nothing", async () => {
    const plainFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url === "/api/mithril/s3/text" && String(init?.body).includes("id-converter-prepared")
        ? new Response(JSON.stringify({ success: false, url: "", error: "Failed to upload text to S3" }), { status: 500 })
        : plainFetch(url, init)
    );
    await loadInto(novelFile());

    expect(await screen.findByText("Failed to upload text to S3")).toBeTruthy();
    expect(screen.queryByText(t("id_converter_invalid_json"))).toBeNull();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
  });

  it("RC3: a file whose story was not prepared yet stores no prepared text", async () => {
    await loadInto(novelFile({ currentStep: "analysis", convertedText: "" }));

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(textUploads().map((body) => body.textType)).toEqual(["id-converter"]);
    expect(svc.saveIdConverter.mock.calls[0][1]).not.toHaveProperty("convertedTextUrl");
  });
});

describe("Story setup: Single Chapter rows only for a story doc with chapters (merge of #1035)", () => {
  const chapter = {
    id: "c1",
    fileName: "ep1.txt",
    key: "mithril/p1/id-converter/chapters/c1.txt",
    url: "https://cdn/c1.txt",
    charCount: 18,
  };

  it("shows the chapter rows, not the story card, when the doc already has chapters", async () => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, chapters: [chapter], analyzedChapterIds: ["c1"], analyzedUploadType: "chapter" });
    renderStage();

    expect(await screen.findByText(t("id_converter_chapter_analyze"))).toBeTruthy();
    expect(screen.getByText("ep1.txt")).toBeTruthy();
    expect(screen.queryByText(t("story_setup_change_story"))).toBeNull();
  });

  it("keeps the story card in chapter mode when the doc has no chapters", async () => {
    renderStage();

    expect(await screen.findByText(t("story_setup_change_story"))).toBeTruthy();
    expect(screen.queryByText(t("id_converter_chapter_analyze"))).toBeNull();
  });
});

describe("Story setup: a comic (#1209 R14)", () => {
  const chapter = (id: string) => ({ id, fileName: `${id}.txt`, key: `k/${id}`, url: `https://cdn/${id}.txt`, charCount: 3 });
  const show = async (analyzedChapterIds: string[]) => {
    project.type = "webtoon-to-video-rc3";
    svc.getIdConverter.mockResolvedValue({
      ...appliedDoc, chapters: [chapter("c1"), chapter("c2")], analyzedChapterIds, analyzedUploadType: "chapter",
    });
    const view = renderStage();
    await screen.findByText("c1.txt");
    return view;
  };

  it("shows the episodes' files with analysis and the link to Comic, and no other way to give a text", async () => {
    const { container } = await show(["c1", "c2"]);
    expect(screen.getByText("c2.txt")).toBeTruthy();
    expect(screen.getByRole("button", { name: t("id_converter_chapter_analyze") })).toBeTruthy();
    expect(screen.getByRole("button", { name: t("rc3_comic_back") })).toBeTruthy();
    // The story card's hidden input stays, with nothing on the page to open it.
    expect(container.querySelector('input[type="file"]:not([data-testid="story-file-input"])')).toBeNull();
    expect(screen.queryByText(t("story_setup_change_story"))).toBeNull();
    for (const key of ["id_converter_chapter_add_row", "id_converter_chapter_remove_row", "story_setup_reset"] as const) {
      expect(screen.queryByRole("button", { name: t(key) })).toBeNull();
    }
    expect(screen.queryByText(t("upload_type_label"))).toBeNull();
    expect(screen.queryByText(t("id_converter_chapter_stale"))).toBeNull();
  });

  it("says the analysis is old after an episode's file was replaced", async () => {
    await show(["c1", "old"]);
    expect(await screen.findByText(t("id_converter_chapter_stale"))).toBeTruthy();
  });
});

describe("Story setup: cancelling a split (#1062)", () => {
  const cancelButton = () => screen.queryByRole("button", { name: t("id_converter_cancel_split") });
  const novel = (isLoading: boolean) => freshMithril({ uploadType: "novel", storySplitter: { isLoading, error: null, result: null } });

  beforeEach(() => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel" });
  });

  it("offers Cancel while a split runs", async () => {
    mithril.state = novel(true);
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: t("id_converter_cancel_split") }));

    expect(mithril.state.cancelStorySplit).toHaveBeenCalledTimes(1);
  });

  it("has no Cancel once nothing is running, and offers Create episodes again", async () => {
    mithril.state = novel(false);
    renderStage();

    expect(await screen.findByRole("button", { name: t("id_converter_generate_story_adaptation") })).toBeTruthy();
    expect(cancelButton()).toBeNull();
  });
});

const clearSplit = () => mithril.state.clearStorySplit as ReturnType<typeof vi.fn>;
const failSourceUpload = () => {
  const served = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
    url === "/api/mithril/s3/text"
      ? new Response(JSON.stringify({ success: false, url: "", error: "Failed to upload text to S3" }), { status: 500 })
      : served(url, init)
  );
};
const quietErrors = () => {
  const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
  onTestFinished(() => quiet.mockRestore());
};

describe.each([
  ["RC3", "text-to-video-rc3"],
  ["the old workflow", OLD_WORKFLOW],
])("Story setup, %s: a failed apply changes nothing (#1063)", (_workflow, type) => {
  beforeEach(() => {
    project.type = type;
    quietErrors();
    draftOnFile();
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel" });
    mithril.state = freshMithril({ uploadType: "novel" });
  });

  const apply = async () => {
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));
    await screen.findByText(APPLIED_TEXT);
    fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_apply")) }));
  };
  const nothingChanged = () => {
    expect(clearSplit()).not.toHaveBeenCalled();
    expect(svc.deleteChapter).not.toHaveBeenCalled();
    expect(svc.updateIdConverter).not.toHaveBeenCalled();
    expect(svc.deletePendingStory).not.toHaveBeenCalled();
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();
    // The screen shows the applied story again, and the draft is still there.
    expect(screen.getByText(APPLIED_TEXT)).toBeTruthy();
    expect(screen.getByText(t("story_setup_pending_title"))).toBeTruthy();
  };

  it("a failed upload", async () => {
    failSourceUpload();
    await apply();

    expect(await screen.findByText("Failed to upload text to S3")).toBeTruthy();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    nothingChanged();
  });

  it("a failed save also puts the applied story's file back", async () => {
    svc.saveIdConverter.mockRejectedValue(new Error("write refused"));
    await apply();

    expect(await screen.findByText("write refused")).toBeTruthy();
    // source.txt has a fixed address, so the new text had already replaced the applied one there.
    expect(textUploads()).toEqual([
      expect.objectContaining({ textType: "id-converter", text: "draft story text" }),
      expect.objectContaining({ textType: "id-converter", text: APPLIED_TEXT }),
    ]);
    nothingChanged();
  });

  it("a failed save puts back the story the screen showed when its stored copy cannot be read", async () => {
    svc.saveIdConverter.mockRejectedValue(new Error("write refused"));
    renderStage();
    await screen.findByText(t("story_setup_pending_title"));
    await screen.findByText(APPLIED_TEXT);
    // From now on the applied story's stored copy cannot be read.
    const served = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith("/api/mithril/s3/proxy") && decodeURIComponent(url).includes("source.txt")
        ? new Response("gone", { status: 500 })
        : served(url, init)
    );
    vi.spyOn(console, "warn").mockImplementation(() => {});
    fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_setup_pending_apply")) }));

    expect(await screen.findByText("write refused")).toBeTruthy();
    // Not the new text: the screen already showed it while the apply ran.
    expect(textUploads()).toEqual([
      expect.objectContaining({ textType: "id-converter", text: "draft story text" }),
      expect.objectContaining({ textType: "id-converter", text: APPLIED_TEXT }),
    ]);
    nothingChanged();
  });
});

const savedProject =(overrides: Record<string, unknown> = {}) =>
  textFile(
    "saved.json",
    JSON.stringify({
      fileName: "saved",
      originalFullText: "saved story",
      glossary: [],
      chunks: [],
      convertedText: "SAVED CONVERTED",
      currentStep: "completed",
      uploadType: "novel",
      ...overrides,
    })
  );

describe("Story setup: loading a project file (#1063)", () => {
  const storedChapters = [{ id: "c1", fileName: "1.txt", key: "k1", url: "https://cdn/1.txt", charCount: 3 }];

  beforeEach(() => {
    quietErrors();
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel", chapters: storedChapters });
    svc.saveChapter.mockResolvedValue(undefined);
    mithril.state = freshMithril({ uploadType: "novel" });
  });

  const load = async (file: File) => {
    const { container } = renderStage();
    await screen.findByText(APPLIED_TEXT);
    await chooseFile(container, file);
    await act(async () => {
      fireEvent.click(await screen.findByRole("button", { name: t("story_setup_json_confirm") }));
    });
  };
  const nothingChanged = () => {
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    expect(clearSplit()).not.toHaveBeenCalled();
    expect(svc.deleteChapter).not.toHaveBeenCalled();
    expect(screen.getByText(APPLIED_TEXT)).toBeTruthy();
  };

  it.each([
    ["is not JSON", textFile("saved.json", "{ not json")],
    ["is not a project file", textFile("saved.json", JSON.stringify({ name: "a package.json" }))],
  ])("a file that %s reads as invalid and touches nothing", async (_what, file) => {
    await load(file);

    expect(await screen.findByText(t("id_converter_invalid_json"))).toBeTruthy();
    expect(orchestrator.cancelJob).not.toHaveBeenCalled();
    expect(textUploads()).toHaveLength(0);
    nothingChanged();
  });

  it("a failed upload shows the upload error", async () => {
    failSourceUpload();
    await load(savedProject());

    expect(await screen.findByText("Failed to upload text to S3")).toBeTruthy();
    expect(screen.queryByText(t("id_converter_invalid_json"))).toBeNull();
    nothingChanged();
  });

  it("a failed save shows the write error and puts the applied story's file back", async () => {
    svc.saveIdConverter.mockRejectedValue(new Error("write refused"));
    await load(savedProject());

    expect(await screen.findByText("write refused")).toBeTruthy();
    expect(textUploads().filter((body) => body.textType === "id-converter").map((body) => body.text)).toEqual([
      "saved story",
      APPLIED_TEXT,
    ]);
    expect(clearSplit()).not.toHaveBeenCalled();
    expect(svc.deleteChapter).not.toHaveBeenCalled();
    expect(screen.getByText(APPLIED_TEXT)).toBeTruthy();
  });

  it("a good file keeps the revision history, the glossary version and the chapter files", async () => {
    await load(savedProject());

    await waitFor(() => expect(svc.saveIdConverter).toHaveBeenCalledTimes(1));
    expect(svc.saveIdConverter.mock.calls[0][1]).toMatchObject({
      sourceRevision: "rev:saved story",
      previousSourceRevision: `rev:${APPLIED_TEXT}`,
      glossaryVersion: 4,
      chapters: storedChapters,
    });
    await waitFor(() => expect(svc.deleteChapter).toHaveBeenCalledWith("p1"));
    expect(clearSplit().mock.invocationCallOrder[0]).toBeGreaterThan(svc.saveIdConverter.mock.invocationCallOrder[0]);
    expect(svc.deleteChapter.mock.invocationCallOrder[0]).toBeGreaterThan(svc.saveIdConverter.mock.invocationCallOrder[0]);
    await waitFor(() =>
      expect(svc.saveChapter).toHaveBeenCalledWith("p1", expect.objectContaining({ filename: "saved", content: "SAVED CONVERTED" }))
    );
  });
});

describe("Story setup: an older one-chapter project switched to Novel (#1063)", () => {
  // From before #1035: no chapters and no analyzedUploadType.
  it("removes the one-part split, so the producer cuts episodes", async () => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, convertedTextUrl: "https://cdn/converted.txt" });
    svc.saveChapter.mockResolvedValue(undefined);
    renderStage();

    fireEvent.click(await screen.findByText(t("upload_type_novel")));

    await waitFor(() => expect(clearSplit()).toHaveBeenCalled());
    expect(svc.saveStorySplits).not.toHaveBeenCalled();
  });

  it("keeps the episodes of a novel whose type is clicked again", async () => {
    svc.getIdConverter.mockResolvedValue({ ...appliedDoc, uploadType: "novel", convertedTextUrl: "https://cdn/converted.txt" });
    svc.getChapter.mockResolvedValue({ content: "CONVERTED", uploadType: "novel" });
    mithril.state = freshMithril({ uploadType: "novel" });
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: t("upload_type_novel") }));

    await waitFor(() => expect(mithril.state.refreshStorySplit).toHaveBeenCalled());
    expect(clearSplit()).not.toHaveBeenCalled();
  });
});

describe("Story setup: asking the content language of an English story (#1122 R13–R15)", () => {
  const chapter = {
    id: "c1",
    fileName: "ep1.txt",
    key: "mithril/p1/id-converter/chapters/c1.txt",
    url: "https://cdn/c1.txt",
    charCount: 18,
  };
  const title = () => screen.queryByText(t("mithril_output_language_ask_title"));
  const click = async (name: string) => {
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name }));
    });
  };

  beforeEach(() => {
    project.outputLanguage = undefined;
    svc.updateProject.mockResolvedValue(undefined);
  });
  afterEach(() => {
    project.outputLanguage = "en";
  });

  /** A fresh project: the chosen file is applied, and analyzed, at once. */
  async function uploadFirstStory(text: string) {
    svc.getIdConverter.mockResolvedValue(null);
    mithril.state = freshMithril({ uploadType: "novel" });
    const view = renderStage();
    await waitFor(() => expect(view.container.querySelector('input[type="file"]')).not.toBeNull());
    await chooseFile(view.container, textFile("ep1.txt", text));
    return view;
  }

  async function analyzeChapters() {
    svc.getIdConverter.mockResolvedValue({
      ...appliedDoc,
      chapters: [chapter],
      analyzedChapterIds: ["c1"],
      analyzedUploadType: "chapter",
    });
    renderStage();
    fireEvent.click(await screen.findByText(t("id_converter_chapter_analyze")));
  }

  it.each([
    ["mithril_output_language_ask_ko", { outputLanguage: "ko", outputLanguageKept: "ko" }],
    ["mithril_output_language_ask_en", { outputLanguage: "en" }],
  ] as const)("a story file: %s is saved, then the job starts", async (label, updates) => {
    await uploadFirstStory("She opened the door.");
    expect(await screen.findByText(t("mithril_output_language_ask_title"))).toBeTruthy();
    expect(document.activeElement?.textContent).toBe(t("mithril_output_language_ask_ko"));
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();

    await click(t(label));

    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));
    expect(svc.updateProject).toHaveBeenCalledWith("p1", updates);
    expect(svc.updateProject.mock.invocationCallOrder[0]).toBeLessThan(
      orchestrator.submitGlossaryJob.mock.invocationCallOrder[0]
    );
  });

  it("chapter files: asks before anything is cancelled, and only once", async () => {
    // The first job is refused, so the button stays for a second try.
    orchestrator.submitGlossaryJob.mockResolvedValueOnce({ success: false, error: "busy" });
    await analyzeChapters();
    expect(await screen.findByText(t("mithril_output_language_ask_title"))).toBeTruthy();
    expect(orchestrator.cancelJob).not.toHaveBeenCalled();
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();

    await click(t("mithril_output_language_ask_en"));
    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));

    // The same button again, before the project context has the answer: no second question.
    expect(await screen.findByText("busy")).toBeTruthy();
    await act(async () => {
      fireEvent.click(await screen.findByText(t("id_converter_chapter_analyze")));
    });
    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(2));
    expect(svc.updateProject).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a Korean story", "그녀는 문을 열었다.", undefined, "text-to-video-rc3"],
    ["a stored ko", "그녀는 문을 열었다.", "ko", "text-to-video-rc3"],
    ["a stored en", "She opened the door.", "en", "text-to-video-rc3"],
    ["a non-RC3 project", "She opened the door.", undefined, "text-to-video"],
  ] as const)("does not ask for %s", async (_name, text, stored, type) => {
    project.outputLanguage = stored;
    project.type = type;

    await uploadFirstStory(text);

    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));
    expect(title()).toBeNull();
    expect(svc.updateProject).not.toHaveBeenCalled();
  });

  it.each([
    ["ko", "She opened the door.", "mithril_output_language_keep_ko", { outputLanguageKept: "ko" }],
    ["ko", "She opened the door.", "mithril_output_language_switch_en", { outputLanguage: "en" }],
    ["en", "그녀는 문을 열었다.", "mithril_output_language_keep_en", { outputLanguageKept: "en" }],
    ["en", "그녀는 문을 열었다.", "mithril_output_language_switch_ko", { outputLanguage: "ko" }],
  ] as const)("a stored %s and %s: asks, %s is saved, then the job starts (#1148)", async (stored, text, label, updates) => {
    project.outputLanguage = stored;
    await uploadFirstStory(text);
    expect(await screen.findByText(t(`mithril_output_language_mismatch_${stored}_title`))).toBeTruthy();
    nothingStarted();

    await click(t(label));

    await waitFor(() => expect(orchestrator.submitGlossaryJob).toHaveBeenCalledTimes(1));
    expect(svc.updateProject).toHaveBeenCalledWith("p1", updates);
    expect(svc.updateProject.mock.invocationCallOrder[0]).toBeLessThan(
      orchestrator.submitGlossaryJob.mock.invocationCallOrder[0]
    );
  });

  it("chapter files: a story that disagrees with the stored language is asked about; closing starts nothing (#1148)", async () => {
    project.outputLanguage = "ko";
    await analyzeChapters();
    await screen.findByText(t("mithril_output_language_mismatch_ko_title"));

    await click(t("mithril_projects_close"));

    nothingStarted();
    expect(svc.updateProject).not.toHaveBeenCalled();
  });

  const nothingStarted = () => {
    expect(orchestrator.submitGlossaryJob).not.toHaveBeenCalled();
    expect(orchestrator.cancelJob).not.toHaveBeenCalled();
    expect(svc.saveIdConverter).not.toHaveBeenCalled();
    expect(svc.updateIdConverter).not.toHaveBeenCalled();
  };

  it("closing the question starts nothing and changes nothing", async () => {
    await uploadFirstStory("She opened the door.");
    await screen.findByText(t("mithril_output_language_ask_title"));

    await click(t("mithril_projects_close"));

    nothingStarted();
    expect(svc.updateProject).not.toHaveBeenCalled();
  });

  it("a failed save shows the error and starts nothing", async () => {
    svc.updateProject.mockRejectedValue(new Error("save refused"));
    await uploadFirstStory("She opened the door.");
    await screen.findByText(t("mithril_output_language_ask_title"));

    await click(t("mithril_output_language_ask_en"));

    expect(await screen.findByText("save refused")).toBeTruthy();
    nothingStarted();
  });
});

describe("Story setup: the stored story cannot be read", () => {
  it("says so instead of 'No story yet', saves no project file without it, and opens it on a second try", async () => {
    const served = fetchMock.getMockImplementation()!;
    let broken = true;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      broken && String(url).startsWith("/api/mithril/s3/proxy") ? new Response("{}", { status: 502 }) : served(url, init)
    );
    (loadConvertedText as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("502")).mockRejectedValueOnce(new Error("502"));
    const createObjectURL = vi.fn(() => "blob:x");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL }));
    renderStage();

    await screen.findByText(t("story_reader_unread_title"));
    expect(screen.queryByText(t("story_reader_empty_title"))).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: t("id_converter_save_project") }));
    expect(await screen.findByText(t("story_reader_unread_no_file"))).toBeTruthy();
    expect(createObjectURL).not.toHaveBeenCalled();

    broken = false;
    fireEvent.click(screen.getByRole("button", { name: t("error_try_again") }));
    await waitFor(() => expect(screen.queryByText(t("story_reader_unread_title"))).toBeNull());
    expect(screen.queryByText(t("story_reader_unread_no_file"))).toBeNull();
  });
});
