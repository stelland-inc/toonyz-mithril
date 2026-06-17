"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2, AlertTriangle, X, ImageOff } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useProject } from "@/contexts/ProjectContext";
import {
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
  replaceMangaPanels,
  saveImageSplitterMeta,
} from "../../services/firestore";
import type {
  ImageSplitterDocument,
  SaveMangaPanelInput,
} from "../../services/firestore/types";

type ReviewPanel = {
  panelIndex: number;
  imageRef: string;
  box_2d: number[];
  label: string;
};

type ReviewPage = {
  pageIndex: number;
  fileName: string;
  imageRef: string;
  panels: ReviewPanel[];
};

type Phase = "loading" | "ready" | "empty" | "error";

export default function PanelReviewStep(props: GuidedStepProps) {
  void props;

  const { currentProjectId } = useProject();

  const [phase, setPhase] = useState<Phase>("loading");
  const [error, setError] = useState<string | null>(null);
  const [pages, setPages] = useState<ReviewPage[]>([]);
  const [meta, setMeta] = useState<ImageSplitterDocument | null>(null);

  const loadData = useCallback(async (projectId: string) => {
    setPhase("loading");
    setError(null);
    try {
      const [metaDoc, pagesDocs] = await Promise.all([
        getImageSplitterMeta(projectId),
        getMangaPages(projectId),
      ]);

      if (pagesDocs.length === 0) {
        setPhase("empty");
        return;
      }

      const reviewPages: ReviewPage[] = await Promise.all(
        pagesDocs.map(async (page) => {
          const panelDocs = await getMangaPanels(projectId, page.pageIndex);
          const panels: ReviewPanel[] = panelDocs.map((p) => ({
            panelIndex: p.panelIndex,
            imageRef: p.imageRef ?? "",
            box_2d: p.box_2d,
            label: p.label,
          }));
          return {
            pageIndex: page.pageIndex,
            fileName: page.fileName,
            imageRef: page.imageRef,
            panels,
          };
        })
      );

      setMeta(metaDoc);
      setPages(reviewPages);
      setPhase("ready");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load panels.");
      setPhase("error");
    }
  }, []);

  useEffect(() => {
    if (!currentProjectId) return;
    void loadData(currentProjectId);
  }, [currentProjectId, loadData]);

  const handleRemovePanel = useCallback(
    (pageIndex: number, panelIndex: number) => {
      if (!currentProjectId) return;

      setPages((prev) =>
        prev.map((page) => {
          if (page.pageIndex !== pageIndex) return page;
          return {
            ...page,
            panels: page.panels.filter((p) => p.panelIndex !== panelIndex),
          };
        })
      );

      setPages((updated) => {
        const targetPage = updated.find((p) => p.pageIndex === pageIndex);
        if (!targetPage) return updated;

        const inputs: SaveMangaPanelInput[] = targetPage.panels.map((p) => ({
          box_2d: p.box_2d,
          label: p.label,
          imageRef: p.imageRef,
        }));

        void replaceMangaPanels(currentProjectId, pageIndex, inputs).then(
          () => {
            if (!meta) return;
            const totalPanels = updated.reduce(
              (acc, pg) => acc + pg.panels.length,
              0
            );
            void saveImageSplitterMeta(
              currentProjectId,
              meta.readingDirection,
              updated.length,
              totalPanels
            );
          }
        );

        return updated;
      });
    },
    [currentProjectId, meta]
  );

  const totalPanels = pages.reduce((acc, p) => acc + p.panels.length, 0);

  if (phase === "loading") {
    return (
      <div className="flex flex-col items-center justify-center gap-4 py-24">
        <Loader2 size={32} className="animate-spin text-[#619CD1]" />
        <p className="text-sm text-gray-400">Loading panels...</p>
      </div>
    );
  }

  if (phase === "error") {
    return (
      <div className="flex items-center gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
        <AlertTriangle size={18} className="shrink-0" />
        <span className="text-sm">{error ?? "An error occurred."}</span>
      </div>
    );
  }

  if (phase === "empty") {
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-24 text-gray-500">
        <ImageOff size={40} />
        <p className="text-sm">No pages found. Go back and upload your images.</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">Panel Review</h2>
          <p className="mt-0.5 text-xs text-gray-400">
            Review and remove unwanted panels before scripting
          </p>
        </div>
        <span className="text-xs text-gray-500">
          {pages.length} page{pages.length === 1 ? "" : "s"} · {totalPanels} panel
          {totalPanels === 1 ? "" : "s"}
        </span>
      </div>

      <div className="flex flex-col gap-4">
        {pages.map((page) => (
          <div
            key={page.pageIndex}
            className="rounded-xl border border-white/[0.08] bg-[#14151a]"
          >
            <div className="flex items-center gap-3 border-b border-white/[0.06] px-4 py-2.5">
              <span className="text-xs font-medium text-gray-400">
                Page {page.pageIndex + 1}
              </span>
              <span className="text-xs text-gray-600">{page.fileName}</span>
            </div>

            <div className="flex items-start gap-3 p-3">
              <div className="relative shrink-0 overflow-hidden rounded-lg border border-white/[0.06]">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={page.imageRef}
                  alt={`Page ${page.pageIndex + 1}`}
                  className="h-24 w-16 object-cover"
                />
              </div>

              {page.panels.length === 0 ? (
                <div className="flex flex-1 items-center justify-center py-6 text-xs text-amber-500/80">
                  <AlertTriangle size={13} className="mr-1.5 shrink-0" />
                  All panels removed
                </div>
              ) : (
                <div className="flex flex-1 gap-2 overflow-x-auto pb-1">
                  {page.panels.map((panel) => (
                    <div
                      key={panel.panelIndex}
                      className="group relative shrink-0 overflow-hidden rounded-lg border border-white/[0.06]"
                    >
                      {panel.imageRef ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={panel.imageRef}
                          alt={`Panel ${panel.panelIndex + 1}`}
                          className="h-24 w-16 object-cover"
                        />
                      ) : (
                        <div className="flex h-24 w-16 items-center justify-center bg-[#1c1d22]">
                          <ImageOff size={16} className="text-gray-600" />
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          handleRemovePanel(page.pageIndex, panel.panelIndex)
                        }
                        className="absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-black/70 text-gray-300 opacity-0 transition-opacity hover:bg-red-900/80 hover:text-red-300 group-hover:opacity-100"
                        aria-label={`Remove panel ${panel.panelIndex + 1}`}
                      >
                        <X size={10} />
                      </button>
                      <div className="absolute bottom-0 left-0 right-0 bg-black/50 py-0.5 text-center text-[9px] text-gray-400">
                        {panel.panelIndex + 1}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
