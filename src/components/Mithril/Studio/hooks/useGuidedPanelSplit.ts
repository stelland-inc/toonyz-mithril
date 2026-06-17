"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useProject } from "@/contexts/ProjectContext";
import { useMithril } from "../../MithrilContext";
import type { MangaPage } from "../../ImageToVideo/ImageSplitter/types";
import {
  usePanelSplitterOrchestrator,
  type PanelSplitterJobUpdate,
} from "../../ImageToVideo/ImageSplitter/usePanelSplitterOrchestrator";
import {
  getAllProjectPanelSplitterJobs,
} from "../../services/firestore/jobQueue";
import {
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
  saveMangaPage,
  saveMangaPanel,
  saveImageSplitterMeta,
  updateMangaPagePanelCount,
} from "../../services/firestore";
import { uploadI2VPageImage } from "../../services/s3/images";
import { compressImage } from "../../ImageToVideo/ImageToScriptWriter/utils/imageCompression";

// ── Module-scope helpers ──────────────────────────────────────────────────────

function generateId(): string {
  return `page-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
}

function getImageDimensionsFromFile(file: File): Promise<{ w: number; h: number }> {
  return new Promise((resolve) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      resolve({ w: img.naturalWidth, h: img.naturalHeight });
      URL.revokeObjectURL(url);
    };
    img.onerror = () => {
      resolve({ w: 0, h: 0 });
      URL.revokeObjectURL(url);
    };
    img.src = url;
  });
}

// ── Public types ──────────────────────────────────────────────────────────────

export type GuidedPanelSplitPhase =
  | "idle"
  | "uploading"
  | "splitting"
  | "done"
  | "error";

export interface UseGuidedPanelSplit {
  phase: GuidedPanelSplitPhase;
  error: string | null;
  progress: { completed: number; total: number } | null;
  pages: MangaPage[];
  readingDirection: "rtl" | "ltr";
  setReadingDirection: (d: "rtl" | "ltr") => void;
  run: (files: File[]) => Promise<void>;
  reset: () => void;
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useGuidedPanelSplit(): UseGuidedPanelSplit {
  const { currentProjectId } = useProject();
  const { customApiKey } = useMithril();

  const [phase, setPhase] = useState<GuidedPanelSplitPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ completed: number; total: number } | null>(null);
  const [pages, setPages] = useState<MangaPage[]>([]);
  const [readingDirection, setReadingDirection] = useState<"rtl" | "ltr">("rtl");

  // Standard orchestrator refs
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  // Maps pageId → jobId for active jobs
  const activeJobsRef = useRef<Record<string, string>>({});
  const submittedPageCountRef = useRef(0);
  const completedPageCountRef = useRef(0);
  const errorPageCountRef = useRef(0);

  // Keep a ref to pages so callbacks can read current state without stale closures
  const pagesRef = useRef<MangaPage[]>(pages);
  useEffect(() => {
    pagesRef.current = pages;
  }, [pages]);

  // Keep a ref to readingDirection for async operations
  const readingDirectionRef = useRef(readingDirection);
  useEffect(() => {
    readingDirectionRef.current = readingDirection;
  }, [readingDirection]);

  const resetRefs = useCallback(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobsRef.current = {};
    submittedPageCountRef.current = 0;
    completedPageCountRef.current = 0;
    errorPageCountRef.current = 0;
  }, []);

  // ── Completion check ────────────────────────────────────────────────────────

  const checkCompletion = useCallback(() => {
    const completed = completedPageCountRef.current;
    const errored = errorPageCountRef.current;
    const submitted = submittedPageCountRef.current;
    if (submitted === 0) return;
    if (completed + errored >= submitted) {
      setPhase(completed > 0 ? "done" : "error");
      if (completed === 0) {
        setError("All pages failed to process.");
      }
    }
  }, []);

  // ── Persist completed page results ─────────────────────────────────────────

  const persistPageResults = useCallback(
    async (update: PanelSplitterJobUpdate) => {
      const projectId = currentProjectId;
      if (!projectId || !update.panels) return;

      const page = pagesRef.current.find((p) => p.id === update.pageId);
      if (!page) return;

      try {
        await saveMangaPage(projectId, update.pageIndex, {
          fileName: update.fileName,
          imageRef: update.pageImageUrl || "",
          readingDirection: page.readingDirection,
          status: "completed",
          originalPageId: update.pageId,
          width: page.width,
          height: page.height,
        });

        for (let i = 0; i < update.panels.length; i++) {
          const panel = update.panels[i];
          await saveMangaPanel(projectId, update.pageIndex, i, {
            box_2d: panel.box_2d,
            label: panel.label,
            imageRef: panel.imageUrl || "",
          });
        }

        await updateMangaPagePanelCount(projectId, update.pageIndex, update.panels.length);

        // After all pages are done, save global meta
        const completed = completedPageCountRef.current;
        if (completed >= submittedPageCountRef.current) {
          const allPages = pagesRef.current;
          const totalPanels = allPages.reduce((acc, p) => acc + p.panels.length, 0);
          await saveImageSplitterMeta(
            projectId,
            readingDirectionRef.current,
            allPages.length,
            totalPanels
          );
        }
      } catch (err) {
        console.error("[useGuidedPanelSplit] Failed to persist page results:", err);
      }
    },
    [currentProjectId]
  );

  // ── Page update handler ─────────────────────────────────────────────────────

  const handlePageUpdate = useCallback(
    (update: PanelSplitterJobUpdate) => {
      // Gate: only process pages we submitted
      if (!activeJobsRef.current[update.pageId]) return;

      // Dedup: skip if we've already processed this job+status combo
      const dedupeKey = update.jobId + update.status;
      if (processedJobIdsRef.current.has(dedupeKey)) return;

      const terminalStatuses: PanelSplitterJobUpdate["status"][] = [
        "completed",
        "failed",
        "cancelled",
      ];
      const isTerminal = terminalStatuses.includes(update.status);
      if (isTerminal) {
        processedJobIdsRef.current.add(dedupeKey);
      }

      if (update.status === "completed" && update.panels) {
        const mappedPanels = update.panels.map((p) => ({
          id: p.id,
          box_2d: p.box_2d,
          label: p.label,
          imageUrl: p.imageUrl,
        }));

        setPages((prev) =>
          prev.map((p) =>
            p.id === update.pageId
              ? {
                  ...p,
                  panels: mappedPanels,
                  status: "completed" as const,
                  previewUrl: update.pageImageUrl || p.previewUrl,
                }
              : p
          )
        );

        completedPageCountRef.current += 1;
        setProgress((prev) =>
          prev ? { ...prev, completed: completedPageCountRef.current } : null
        );

        void persistPageResults(update);
        checkCompletion();
      } else if (update.status === "failed" || update.status === "cancelled") {
        setPages((prev) =>
          prev.map((p) =>
            p.id === update.pageId ? { ...p, status: "error" as const } : p
          )
        );
        errorPageCountRef.current += 1;
        if (!error) {
          setError(`Page "${update.fileName}" failed to process.`);
        }
        checkCompletion();
      }
    },
    [persistPageResults, checkCompletion, error]
  );

  // ── Orchestrator ────────────────────────────────────────────────────────────

  const { submitBatch, pendingUpdates, clearPendingUpdates } =
    usePanelSplitterOrchestrator({
      projectId: currentProjectId ?? "",
      customApiKey,
      onPageUpdate: handlePageUpdate,
      enabled: !!currentProjectId,
    });

  // ── Drain pending updates once pages are loaded ─────────────────────────────

  useEffect(() => {
    if (pendingUpdates.length === 0) return;
    if (pages.length === 0) return; // consumer not ready
    for (const update of pendingUpdates) {
      handlePageUpdate(update);
    }
    clearPendingUpdates();
  }, [pendingUpdates, pages.length, handlePageUpdate, clearPendingUpdates]);

  // ── Reset on project change ─────────────────────────────────────────────────

  useEffect(() => {
    resetRefs();
    setPhase("idle");
    setError(null);
    setProgress(null);
    setPages([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── initialSnapshotRef flip ─────────────────────────────────────────────────

  useEffect(() => {
    if (!currentProjectId) return;
    initialSnapshotRef.current = true;
    const t = setTimeout(() => {
      initialSnapshotRef.current = false;
    }, 0);
    return () => clearTimeout(t);
  }, [currentProjectId]);

  // ── Firestore resume ────────────────────────────────────────────────────────

  useEffect(() => {
    if (!currentProjectId) return;

    const loadFromFirestore = async () => {
      try {
        const meta = await getImageSplitterMeta(currentProjectId);
        if (!meta) return;

        const firestorePages = await getMangaPages(currentProjectId);
        if (firestorePages.length === 0) return;

        const loadedPages: MangaPage[] = [];
        for (const fp of firestorePages) {
          const firestorePanels = await getMangaPanels(currentProjectId, fp.pageIndex);
          const panels = firestorePanels.map((p) => ({
            id: p.id,
            box_2d: p.box_2d,
            label: p.label,
            imageUrl: p.imageRef,
          }));

          loadedPages.push({
            id: fp.originalPageId || fp.id,
            pageIndex: fp.pageIndex,
            previewUrl: fp.imageRef ? `${fp.imageRef}?t=${Date.now()}` : fp.imageRef,
            fileName: fp.fileName,
            panels,
            status: fp.status as MangaPage["status"],
            readingDirection: fp.readingDirection as "rtl" | "ltr",
            width: fp.width,
            height: fp.height,
          });
        }

        if (loadedPages.length > 0) {
          setPages(loadedPages);
          setReadingDirection(meta.readingDirection as "rtl" | "ltr");

          const hasProcessing = loadedPages.some((p) => p.status === "processing");
          const allDone =
            !hasProcessing &&
            loadedPages.every(
              (p) => p.status === "completed" || p.status === "error"
            );

          if (hasProcessing) {
            // Re-populate activeJobsRef from Firestore job records
            const allJobs = await getAllProjectPanelSplitterJobs(currentProjectId);
            const terminalStatuses = ["completed", "failed", "cancelled"];
            const activeJobs = allJobs.filter(
              (j) => !terminalStatuses.includes(j.status)
            );
            for (const job of activeJobs) {
              if (job.page_id) {
                activeJobsRef.current[job.page_id] = job.id;
              }
            }
            submittedPageCountRef.current = loadedPages.filter(
              (p) => p.status === "processing"
            ).length;
            setPhase("splitting");
          } else if (allDone) {
            const hasCompleted = loadedPages.some((p) => p.status === "completed");
            setPhase(hasCompleted ? "done" : "error");
          }
        }
      } catch (err) {
        console.error("[useGuidedPanelSplit] Failed to load from Firestore:", err);
      }
    };

    void loadFromFirestore();
    // Only run on project change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── run ─────────────────────────────────────────────────────────────────────

  const run = useCallback(
    async (files: File[]) => {
      const projectId = currentProjectId;
      if (!projectId) return;
      if (phase === "uploading" || phase === "splitting") return;
      if (files.length === 0) return;

      resetRefs();
      initialSnapshotRef.current = false; // subscription already warmed up
      setError(null);
      setProgress(null);
      setPhase("uploading");

      try {
        // Build initial page objects with blob preview URLs
        const initialPages: MangaPage[] = await Promise.all(
          files.map(async (file, i) => {
            const dims = await getImageDimensionsFromFile(file);
            return {
              id: generateId(),
              file,
              previewUrl: URL.createObjectURL(file),
              fileName: file.name,
              panels: [],
              status: "pending" as const,
              readingDirection,
              pageIndex: i,
              width: dims.w,
              height: dims.h,
            };
          })
        );

        setPages(initialPages);

        // Save meta (placeholder) so data survives navigation before jobs complete
        await saveImageSplitterMeta(
          projectId,
          readingDirection,
          files.length,
          0
        );

        // Upload each file → S3 + persist to Firestore
        const pagesToSubmit: Array<{
          pageId: string;
          pageIndex: number;
          fileName: string;
          imageUrl: string;
          readingDirection: "rtl" | "ltr";
        }> = [];

        for (let i = 0; i < initialPages.length; i++) {
          const page = initialPages[i];
          if (!page.file) continue;

          const base64 = await compressImage(page.file, 1500, 0.8);
          const imageUrl = await uploadI2VPageImage(
            projectId,
            i,
            base64,
            "image/jpeg"
          );

          await saveMangaPage(projectId, i, {
            fileName: page.fileName,
            imageRef: imageUrl,
            readingDirection: page.readingDirection,
            status: "pending",
            originalPageId: page.id,
            width: page.width,
            height: page.height,
          });

          pagesToSubmit.push({
            pageId: page.id,
            pageIndex: i,
            fileName: page.fileName,
            imageUrl,
            readingDirection: page.readingDirection,
          });
        }

        if (pagesToSubmit.length === 0) {
          setError("No images could be uploaded.");
          setPhase("error");
          return;
        }

        setPhase("splitting");

        // Submit batch to orchestrator
        const result = await submitBatch({
          pages: pagesToSubmit,
          readingDirection,
        });

        if (!result.success || !result.jobs) {
          setError(result.error || "Failed to submit panel detection jobs.");
          setPhase("error");
          return;
        }

        // Map pageId → jobId
        result.jobs.forEach((job, idx) => {
          if (pagesToSubmit[idx]) {
            activeJobsRef.current[pagesToSubmit[idx].pageId] = job.jobId;
          }
        });

        submittedPageCountRef.current = pagesToSubmit.length;
        setProgress({ completed: 0, total: pagesToSubmit.length });

        // Mark pages as processing in Firestore
        for (const page of pagesToSubmit) {
          await saveMangaPage(projectId, page.pageIndex, {
            fileName: page.fileName,
            imageRef: page.imageUrl,
            readingDirection: page.readingDirection,
            status: "processing",
            originalPageId: page.pageId,
          });
        }

        // Update local state to processing
        setPages((prev) =>
          prev.map((p) =>
            pagesToSubmit.some((sp) => sp.pageId === p.id)
              ? { ...p, status: "processing" as const }
              : p
          )
        );
      } catch (err) {
        console.error("[useGuidedPanelSplit] run failed:", err);
        setError(
          err instanceof Error ? err.message : "Failed to start panel detection."
        );
        setPhase("error");
      }
    },
    [currentProjectId, phase, readingDirection, resetRefs, submitBatch]
  );

  // ── reset ───────────────────────────────────────────────────────────────────

  const reset = useCallback(() => {
    // Revoke blob URLs to avoid memory leaks
    pagesRef.current.forEach((p) => {
      if (p.previewUrl?.startsWith("blob:")) {
        URL.revokeObjectURL(p.previewUrl);
      }
    });
    resetRefs();
    setPhase("idle");
    setError(null);
    setProgress(null);
    setPages([]);
  }, [resetRefs]);

  return {
    phase,
    error,
    progress,
    pages,
    readingDirection,
    setReadingDirection,
    run,
    reset,
  };
}
