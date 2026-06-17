"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { v4 as uuidv4 } from "uuid";
import { useProject } from "@/contexts/ProjectContext";
import { ProcessingStatus, AspectRatio, AppConfig } from "../../StyleConverter/types";
import { GUIDED_STYLES, type GuidedStyleId } from "../styleConfig";
import {
  getStyleConverterMeta,
  saveStyleConverterMeta,
  saveStyleConverterPanel,
  updateStyleConverterPanel,
} from "../../services/firestore/styleConverter";
import {
  getMangaPages,
  getMangaPanels,
} from "../../services/firestore/imageSplitter";
import { updateMetadata } from "../../services/firestore/metadata";
import {
  useModelsLabStyleConverterOrchestrator,
} from "../../ModelsLabStyleConverter/useModelsLabStyleConverterOrchestrator";
import type { GuidedSettings } from "../../services/firestore/types";

// ── Public types ──────────────────────────────────────────────────────────────

export type GuidedStyleConvertPhase =
  | "idle"
  | "loading"
  | "converting"
  | "done"
  | "error";

export interface GuidedStylePanel {
  id: string;
  panelIndex: number;
  originalImageRef: string;
  previewUrl: string;
  resultUrl?: string;
  status: ProcessingStatus;
  error?: string;
  progress?: number;
}

export interface UseGuidedStyleConvert {
  phase: GuidedStyleConvertPhase;
  error: string | null;
  panels: GuidedStylePanel[];
  styleId: string | null;
  doneCount: number;
  totalCount: number;
  selectStyle: (id: GuidedStyleId) => void;
  convertAll: () => Promise<void>;
  cancelAll: () => Promise<void>;
  resubmitPanel: (panelId: string) => Promise<void>;
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useGuidedStyleConvert(): UseGuidedStyleConvert {
  const { currentProjectId, currentProject, setCurrentProject } = useProject();

  const [phase, setPhase] = useState<GuidedStyleConvertPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [panels, setPanels] = useState<GuidedStylePanel[]>([]);
  const [styleId, setStyleId] = useState<string | null>(
    currentProject?.guidedSettings?.styleId ?? null,
  );
  const [sessionId, setSessionId] = useState<string>("");

  // Stable ref for the session ID (avoids stale closures in async load)
  const sessionIdRef = useRef<string>("");

  // ── Panel update handler ───────────────────────────────────────────────────

  const applyPanelUpdate = useCallback((
    panelId: string,
    update: {
      uiStatus: ProcessingStatus;
      imageUrl?: string;
      error?: string;
      progress?: number;
      jobId?: string;
    },
  ) => {
    setPanels((prev) =>
      prev.map((p) => {
        if (p.id !== panelId) return p;
        const next: GuidedStylePanel = {
          ...p,
          status: update.uiStatus,
          progress: update.progress,
          error: update.error,
        };
        if (update.uiStatus === ProcessingStatus.Success && update.imageUrl) {
          next.resultUrl = update.imageUrl;
          next.error = undefined;
        }
        if (update.uiStatus === ProcessingStatus.Error && update.error) {
          next.error = update.error;
        }
        if (update.uiStatus !== ProcessingStatus.Success) {
          next.resultUrl = undefined;
        }
        return next;
      })
    );
  }, []);

  // ── Orchestrator ──────────────────────────────────────────────────────────

  const config: AppConfig = { targetAspectRatio: AspectRatio.Portrait };

  const {
    submitSinglePanel,
    cancelAll: cancelAllJobs,
    pendingUpdates,
    clearPendingUpdates,
    setRestoredWithResult,
  } = useModelsLabStyleConverterOrchestrator({
    projectId: currentProjectId,
    sessionId,
    config,
    onPanelUpdate: applyPanelUpdate,
    onFirestorePersist: (panelId, update) => {
      if (currentProjectId) {
        void updateStyleConverterPanel(currentProjectId, panelId, {
          status: update.status,
          ...(update.resultImageRef ? { resultImageRef: update.resultImageRef } : {}),
          error: update.error,
        });
      }
    },
  });

  // ── Drain pendingUpdates once panels are loaded ────────────────────────────

  useEffect(() => {
    if (pendingUpdates.length === 0 || panels.length === 0) return;
    for (const update of pendingUpdates) {
      applyPanelUpdate(update.panelId, {
        uiStatus: update.uiStatus,
        imageUrl: update.imageUrl,
        error: update.error,
        progress: update.progress,
        jobId: update.jobId,
      });
    }
    clearPendingUpdates();
  }, [pendingUpdates, panels.length, applyPanelUpdate, clearPendingUpdates]);

  // ── Phase derivation from panels ──────────────────────────────────────────

  useEffect(() => {
    if (panels.length === 0) return;
    const hasConverting = panels.some((p) => p.status === ProcessingStatus.Pending);
    if (hasConverting) {
      setPhase("converting");
      return;
    }
    const hasSuccess = panels.some((p) => p.status === ProcessingStatus.Success);
    const allTerminal = panels.every(
      (p) =>
        p.status === ProcessingStatus.Success ||
        p.status === ProcessingStatus.Error ||
        p.status === ProcessingStatus.Idle,
    );
    if (allTerminal && hasSuccess) {
      setPhase("done");
    }
  }, [panels]);

  // ── Reset on project change ───────────────────────────────────────────────

  useEffect(() => {
    setPhase("idle");
    setError(null);
    setPanels([]);
    setStyleId(currentProject?.guidedSettings?.styleId ?? null);
    setSessionId("");
    sessionIdRef.current = "";
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Mount effect: load panels from imageSplitter + restore styleConverter ──

  useEffect(() => {
    const projectId = currentProjectId;
    if (!projectId) return;

    let cancelled = false;

    const load = async () => {
      setPhase("loading");
      try {
        // Load manga pages + panels from imageSplitter
        const pages = await getMangaPages(projectId);
        if (cancelled) return;

        if (pages.length === 0) {
          setPhase("idle");
          return;
        }

        // Build flat ordered panel list
        const allPanels: GuidedStylePanel[] = [];
        let globalIndex = 0;
        for (const page of pages) {
          const mangaPanels = await getMangaPanels(projectId, page.pageIndex);
          if (cancelled) return;
          for (const mp of mangaPanels) {
            if (!mp.imageRef) continue;
            const panelId = `panel-${page.pageIndex}-${mp.panelIndex}`;
            allPanels.push({
              id: panelId,
              panelIndex: globalIndex++,
              originalImageRef: mp.imageRef,
              previewUrl: `/api/mithril/s3/proxy?url=${encodeURIComponent(mp.imageRef)}`,
              status: ProcessingStatus.Idle,
            });
          }
        }

        if (allPanels.length === 0) {
          setPhase("idle");
          return;
        }

        // Restore styleConverter session + results
        const meta = await getStyleConverterMeta(projectId);
        if (cancelled) return;
        const restoredSessionId = meta?.sessionId ?? uuidv4();
        sessionIdRef.current = restoredSessionId;

        // Restore existing results from styleConverter panels
        // We don't call getStyleConverterPanels here since panel IDs are
        // deterministic — we just use the meta sessionId to start the subscription.
        // If result data is needed per-panel, the subscription will re-fire with
        // completed jobs and populate via pendingUpdates.

        // Panel IDs are deterministic so we don't pre-populate restoredWithResult.
        // Completed job results will arrive via the subscription / pendingUpdates drain.
        setRestoredWithResult(new Set<string>());

        if (cancelled) return;
        setPanels(allPanels);

        // Start subscription AFTER panels are populated
        setSessionId(restoredSessionId);
        setPhase("idle");
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load panels.");
        setPhase("error");
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── selectStyle ───────────────────────────────────────────────────────────

  const selectStyle = useCallback(
    (id: GuidedStyleId) => {
      setStyleId(id);
      const projectId = currentProjectId;
      if (!projectId || !currentProject) return;

      // Persist styleId on the project doc (mirror useGuidedDesign pattern)
      const existing = currentProject.guidedSettings;
      const defaultOutputType: GuidedSettings["outputType"] =
        currentProject?.projectType === "webtoon-to-video" ? "webtoon-to-video" : "trailer";
      const guidedSettings: GuidedSettings = {
        outputType: existing?.outputType ?? defaultOutputType,
        durationSeconds: existing?.durationSeconds ?? 15,
        ...(existing?.genre ? { genre: existing.genre } : {}),
        ...(existing?.aspectRatio ? { aspectRatio: existing.aspectRatio } : {}),
        styleId: id,
        stylePrompt: GUIDED_STYLES[id]?.stylePrompt ?? "",
      };
      void updateMetadata(projectId, { guidedSettings });
      setCurrentProject({ ...currentProject, guidedSettings });
    },
    [currentProjectId, currentProject, setCurrentProject],
  );

  // ── convertAll ────────────────────────────────────────────────────────────

  const convertAll = useCallback(async () => {
    const projectId = currentProjectId;
    if (!projectId) return;
    if (panels.length === 0) return;

    const resolvedStyleId = styleId ?? currentProject?.guidedSettings?.styleId ?? "anime-2d";
    const prompt =
      GUIDED_STYLES[resolvedStyleId as GuidedStyleId]?.stylePrompt ??
      "masterpiece, best quality, detailed illustration, anime style";

    setPhase("converting");
    setError(null);

    // Ensure styleConverter meta exists with the session
    const sid = sessionIdRef.current || uuidv4();
    sessionIdRef.current = sid;
    await saveStyleConverterMeta(projectId, {
      sessionId: sid,
      targetAspectRatio: AspectRatio.Portrait,
      totalPanels: panels.length,
    });
    if (!sessionId) {
      setSessionId(sid);
    }

    // Persist each panel to styleConverter collection before submitting
    for (let i = 0; i < panels.length; i++) {
      const panel = panels[i];
      await saveStyleConverterPanel(projectId, panel.id, {
        panelIndex: panel.panelIndex,
        fileName: `panel-${panel.panelIndex}.jpg`,
        originalImageRef: panel.originalImageRef,
        status: ProcessingStatus.Pending,
        prompt,
      });
    }

    // Mark panels as pending in state
    setPanels((prev) =>
      prev.map((p) =>
        p.status === ProcessingStatus.Idle || p.status === ProcessingStatus.Error
          ? { ...p, status: ProcessingStatus.Pending, error: undefined, resultUrl: undefined }
          : p,
      )
    );

    // Submit each panel
    const DELAY_MS = 2000;
    for (const panel of panels) {
      if (panel.status !== ProcessingStatus.Idle && panel.status !== ProcessingStatus.Error) continue;
      await submitSinglePanel(panel.id, {
        originalImageRef: panel.originalImageRef,
        fileName: `panel-${panel.panelIndex}.jpg`,
        prompt,
      });
      await new Promise((r) => setTimeout(r, DELAY_MS));
    }
  }, [
    currentProjectId,
    currentProject,
    panels,
    sessionId,
    styleId,
    submitSinglePanel,
  ]);

  // ── cancelAll ─────────────────────────────────────────────────────────────

  const cancelAll = useCallback(async () => {
    await cancelAllJobs();
    setPanels((prev) =>
      prev.map((p) =>
        p.status === ProcessingStatus.Pending ? { ...p, status: ProcessingStatus.Idle } : p,
      )
    );
    setPhase("idle");
  }, [cancelAllJobs]);

  // ── resubmitPanel ─────────────────────────────────────────────────────────

  const resubmitPanel = useCallback(
    async (panelId: string) => {
      const panel = panels.find((p) => p.id === panelId);
      if (!panel) return;

      const resolvedStyleId = styleId ?? currentProject?.guidedSettings?.styleId ?? "anime-2d";
      const prompt =
        GUIDED_STYLES[resolvedStyleId as GuidedStyleId]?.stylePrompt ??
        "masterpiece, best quality, detailed illustration, anime style";

      setPanels((prev) =>
        prev.map((p) =>
          p.id === panelId
            ? { ...p, status: ProcessingStatus.Pending, error: undefined, resultUrl: undefined }
            : p,
        )
      );

      await submitSinglePanel(panelId, {
        originalImageRef: panel.originalImageRef,
        fileName: `panel-${panel.panelIndex}.jpg`,
        prompt,
      });
    },
    [panels, styleId, currentProject, submitSinglePanel],
  );

  // ── Derived counts ────────────────────────────────────────────────────────

  const doneCount = panels.filter((p) => p.status === ProcessingStatus.Success).length;
  const totalCount = panels.length;

  return {
    phase,
    error,
    panels,
    styleId,
    doneCount,
    totalCount,
    selectStyle,
    convertAll,
    cancelAll,
    resubmitPanel,
  };
}
