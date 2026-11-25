// @vitest-environment jsdom
/**
 * Story Adaptation's ID-conversion chip (old workflow, simple mode). "Re-run" reads the stored original story through
 * the S3 proxy, uploads it as the project's story again and converts it. Audit D: the proxy now reads that text from
 * storage; when storage can't give it back the proxy answers an error, and the re-run must stop there instead of
 * converting anything else. The Firestore service and the ingest hook are mocked: nothing reaches Firestore, S3 or a model.
 */
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LanguageProvider } from "@/contexts/LanguageContext";
import { translate } from "@/lib/i18n";

const t = (key: Parameters<typeof translate>[0]) => translate(key, "ko");

const svc = vi.hoisted(() => ({ getIdConverter: vi.fn() }));
vi.mock("../../../services/firestore", () => svc);

const ingest = vi.hoisted(() => ({ run: vi.fn(), reset: vi.fn() }));
vi.mock("../../../Studio/hooks/useGuidedIngest", () => ({
  useGuidedIngest: () => ({ phase: "idle", error: null, progress: null, run: ingest.run, reset: ingest.reset }),
}));
vi.mock("../../../MithrilContext", () => ({
  useMithril: () => ({ projectType: "text-to-video", setCurrentStage: vi.fn() }),
}));
vi.mock("@/contexts/ProjectContext", () => ({ useProject: () => ({ currentProjectId: "p1" }) }));

import { IdConversionChip } from "../IdConversionChip";

const SOURCE_URL = "https://cdn.example.net/mithril/p1/id-converter/source.txt";
const PROXY_READ = `/api/mithril/s3/proxy?url=${encodeURIComponent(SOURCE_URL)}`;
const fetchMock = vi.fn();

beforeEach(() => {
  svc.getIdConverter.mockReset();
  svc.getIdConverter.mockResolvedValue({
    fileName: "ep1",
    textFileUrl: SOURCE_URL,
    glossary: [],
    chunks: [],
    currentStep: "completed",
  });
  ingest.run.mockReset();
  ingest.run.mockResolvedValue(undefined);
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const rerun = async () => {
  render(
    <LanguageProvider>
      <IdConversionChip />
    </LanguageProvider>
  );
  // The project's ID-converter record is loaded once the chip says "done".
  await screen.findByText(new RegExp(t("story_adaptation_id_status_done")));
  fireEvent.click(screen.getByRole("button", { name: new RegExp(t("story_adaptation_id_button")) }));
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(t("story_adaptation_id_rerun")) }));
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(t("story_adaptation_id_confirm")) }));
};

describe("Story Adaptation chip, old workflow: re-run reads the stored story (audit D)", () => {
  it("converts the story storage gives back, asking the proxy exactly as before", async () => {
    fetchMock.mockImplementation(async () => new Response("stored story B", { status: 200 }));
    await rerun();

    await waitFor(() => expect(ingest.run).toHaveBeenCalledWith("stored story B", { fileName: "ep1" }));
    // The request is unchanged (no fresh=1, no fetch options): the proxy itself now reads this text from storage.
    expect(fetchMock.mock.calls).toEqual([[PROXY_READ]]);
  });

  it.each([
    [404, { error: "The story text is not in storage.", code: "story_text_not_found" }],
    [502, { error: "The story text could not be read from storage.", code: "story_text_unavailable" }],
  ])("stops when the proxy can't read the story (%i), converting nothing", async (status, body) => {
    fetchMock.mockImplementation(
      async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })
    );
    await rerun();

    expect(await screen.findByText(t("story_adaptation_id_no_source"))).toBeTruthy();
    expect(ingest.run).not.toHaveBeenCalled();
    expect(fetchMock.mock.calls).toEqual([[PROXY_READ]]);
  });
});
