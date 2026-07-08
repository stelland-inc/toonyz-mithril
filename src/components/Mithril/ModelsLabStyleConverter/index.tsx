"use client";

import React, { useState, useCallback, useRef, useEffect } from 'react';
import { v4 as uuidv4 } from 'uuid';
import JSZip from 'jszip';
import { ControlBar } from '../StyleConverter/ControlBar';
import { FileLibrary } from '../StyleConverter/FileLibrary';
import { PanelCard } from '../StyleConverter/PanelCard';
import { PanelData, AppConfig, AspectRatio, ProcessingStatus } from '../StyleConverter/types';
import type { RosterEntry } from '../StyleConverter/PanelCard';
import { useMithril } from '@/components/Mithril/MithrilContext';
import { useMithrilAuth } from '@/components/Mithril/auth/MithrilAuthContext';
import {
  subscribeToSessionModelsLabStyleConverterJobs,
  mapStyleConverterJobToUpdate,
} from '@/components/Mithril/services/firestore/jobQueue';
import {
  clearStyleConverterData,
  deleteStyleConverterPanel,
  getStyleConverterMeta,
  getStyleConverterPanels,
  saveStyleConverterMeta,
  saveStyleConverterPanel,
  updateStyleConverterPanel,
} from '@/components/Mithril/services/firestore/styleConverter';
import { getPanelColorizerMeta } from '@/components/Mithril/services/firestore/panelColorizer';
import { getPanelEditorPanels } from '@/components/Mithril/services/firestore/panelEditor';
import { getMangaPages, getMangaPanels } from '@/components/Mithril/services/firestore/imageSplitter';
import {
  deleteI2VPanelEditorImage,
  uploadI2VPanelEditorImage,
  overwriteS3Image,
} from '@/components/Mithril/services/s3/images';
import { compressImage } from '@/components/Mithril/ImageToVideo/ImageToScriptWriter/utils/imageCompression';

const DEFAULT_IMAGE_WEIGHT = 0.26;
const MIN_IMAGE_WEIGHT = 0;
const MAX_IMAGE_WEIGHT = 1;

function clampImageWeight(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_IMAGE_WEIGHT;
  return Math.min(MAX_IMAGE_WEIGHT, Math.max(MIN_IMAGE_WEIGHT, Number(value.toFixed(2))));
}

function getLatestJobsByPanel(
  jobs: Parameters<typeof mapStyleConverterJobToUpdate>[0][],
) {
  const latestJobs = new Map<string, typeof jobs[number]>();

  for (const job of jobs) {
    const panelId = job.panel_id || '';
    if (!panelId) continue;

    const current = latestJobs.get(panelId);
    if (!current) {
      latestJobs.set(panelId, job);
      continue;
    }

    const currentTime = Date.parse(current.updated_at || current.created_at || '');
    const nextTime = Date.parse(job.updated_at || job.created_at || '');
    if (Number.isNaN(currentTime) || nextTime >= currentTime) {
      latestJobs.set(panelId, job);
    }
  }

  return Array.from(latestJobs.values());
}

// ── Helpers ───────────────────────────────────────────────────────────────────
const DEBUG = false;
const log = (...args: unknown[]) => DEBUG && console.log('[ModelsLabStyleConverter]', ...args);
const warn = (...args: unknown[]) => DEBUG && console.warn('[ModelsLabStyleConverter:WARN]', ...args);
const normalizePanelFileName = (value?: string) => (value || '').trim().toLowerCase();
const fileToBase64DataUri = (file: File): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.readAsDataURL(file);
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
  });

const base64ToFile = (base64: string, filename: string, mimeType: string): File => {
  const arr = base64.split(',');
  const bstr = atob(arr[1]);
  let n = bstr.length;
  const u8arr = new Uint8Array(n);
  while (n--) u8arr[n] = bstr.charCodeAt(n);
  return new File([u8arr], filename, { type: mimeType });
};

// Map backend job status to UI ProcessingStatus
function mapBackendStatus(status: string): ProcessingStatus {
  switch (status) {
    case 'completed': return ProcessingStatus.Success;
    case 'failed':
    case 'cancelled': return ProcessingStatus.Error;
    default: return ProcessingStatus.Pending; // pending, preparing, generating, uploading, retrying
  }
}

export default function ModelsLabStyleConverter() {
  const { currentProjectId } = useMithril();
  const { refreshSession } = useMithrilAuth();

  const [fileLibrary, setFileLibrary] = useState<Record<string, File>>({});
  const [panels, setPanels] = useState<PanelData[]>([]);
  const [config, setConfig] = useState<AppConfig>({ targetAspectRatio: AspectRatio.Portrait });
  const [globalProcessing, setGlobalProcessing] = useState(false);
  const [sessionId, setSessionId] = useState<string>('');
  const [roster, setRoster] = useState<RosterEntry[]>([]);

  // Stable session ID restored from Firestore when available
  const sessionIdRef = useRef<string>('');
  // Map panelId → jobId for cancellation
  const activeJobsRef = useRef<Map<string, string>>(new Map());
  // Set of jobIds explicitly cancelled — suppresses all Firestore updates for those jobs
  const cancelledJobsRef = useRef<Set<string>>(new Set());
  // Stable ref for reading current panels in callbacks without stale closures
  const panelsRef = useRef<PanelData[]>(panels);
  panelsRef.current = panels;
  const isLoadingRef = useRef(false);
  // Tracks panel IDs that were restored from storage with an existing result.
  // Prevents the Firestore subscription from overwriting a remixed resultUrl
  // with the original job's imageUrl when the subscription re-fires on navigation back.
  const restoredWithResultRef = useRef<Set<string>>(new Set());
  // Character sheet linkage maps (built once on load):
  // resultRef → panelEditorOriginalRef → mangaImageRef → characterIds → sheetS3Url
  const sheetByCharIdRef = useRef<Map<string, string>>(new Map()); // characterId → sheetS3Url
  const castByResultRefRef = useRef<Map<string, string[]>>(new Map()); // panelEditorResultRef → characterIds

  const persistMeta = useCallback(async (
    nextSessionId: string = sessionIdRef.current,
    nextConfig: AppConfig = config,
    totalPanels: number = panelsRef.current.length,
  ) => {
    if (!currentProjectId || !nextSessionId) return;
    await saveStyleConverterMeta(currentProjectId, {
      sessionId: nextSessionId,
      targetAspectRatio: nextConfig.targetAspectRatio,
      totalPanels,
    });
  }, [config, currentProjectId]);

  const persistPanel = useCallback(async (panel: PanelData, panelIndex: number) => {
    if (!currentProjectId) return;

    if (panel._fromStorage && panel.originalImageRef) {
      log(`SKIP persistPanel: panel="${panel.fileName}" (id=${panel.id.slice(0, 8)}...) - already in storage`);
      return;
    }

    log(`START persistPanel: panel="${panel.fileName}" (id=${panel.id.slice(0, 8)}...) _fromStorage=${panel._fromStorage} hasImageRef=${!!panel.originalImageRef}`);

    let originalImageRef = panel.originalImageRef;
    if (!originalImageRef) {
      if (!panel.file) return;
      log(`  uploading to S3...`);
      const dataUri = await fileToBase64DataUri(panel.file);
      originalImageRef = await uploadI2VPanelEditorImage(
        currentProjectId,
        panel.id,
        dataUri.split(',')[1],
        panel.file.type || 'image/jpeg',
      );
      log(`  S3 upload done: ${originalImageRef}`);
      setPanels((prev) => prev.map((current) => (
        current.id === panel.id ? { ...current, originalImageRef } : current
      )));
    }

    log(`  saving to Firestore...`);
    await saveStyleConverterPanel(currentProjectId, panel.id, {
      panelIndex,
      fileName: panel.fileName ?? panel.file?.name ?? '',
      originalImageRef,
      imageWeight: panel.imageWeight,
      resultImageRef: panel.resultUrl,
      status: panel.status,
      error: panel.error,
      prompt: panel.prompt,
      category: panel.category,
      characterIdOverrides: panel.characterIdOverrides,
    });
    log(`DONE persistPanel: panel="${panel.fileName ?? panel.file?.name}"`);
  }, [currentProjectId]);

  const clearPersistedWorkspace = useCallback(async () => {
    if (!currentProjectId) return;

    const persistedPanels = await getStyleConverterPanels(currentProjectId).catch(() => []);
    await Promise.all(
      persistedPanels.map((panel) =>
        deleteI2VPanelEditorImage(currentProjectId, panel.id).catch(() => undefined)
      )
    );
    await clearStyleConverterData(currentProjectId).catch(() => undefined);
  }, [currentProjectId]);

  useEffect(() => {
    if (!currentProjectId || isLoadingRef.current) return;
    isLoadingRef.current = true;

    const load = async () => {
      try {
        log(`MOUNT LOAD: starting load for project=${currentProjectId.slice(0, 8)}...`);
        const meta = await getStyleConverterMeta(currentProjectId);
        const restoredSessionId = meta?.sessionId || uuidv4();
        sessionIdRef.current = restoredSessionId;
        // NOTE: setSessionId is called later, after restoredWithResultRef is populated.
        // This ensures the Firestore job subscription never fires before we know which
        // panels already have a persisted result (e.g. a remixed image), preventing
        // the subscription from overwriting those results with stale job data.
        log(`  sessionId restored: ${restoredSessionId.slice(0, 8)}...`);

        if (meta?.targetAspectRatio) {
          setConfig({ targetAspectRatio: meta.targetAspectRatio as AspectRatio });
        }

        const savedPanels = await getStyleConverterPanels(currentProjectId);
        log(`  found ${savedPanels.length} panels in Firestore`);
        if (savedPanels.length === 0) {
          log(`MOUNT LOAD: no panels to restore`);
          // No panels to protect — safe to start the subscription now.
          setSessionId(restoredSessionId);
          return;
        }

        const sortedPanels = [...savedPanels].sort((left, right) => (left.fileName ?? '').localeCompare(right.fileName ?? '', undefined, { numeric: true, sensitivity: 'base' }));
        const uniqueByFileName = new Map<string, typeof sortedPanels[number]>();
        const duplicatePanels: typeof sortedPanels = [];

        for (const panel of sortedPanels) {
          const normalized = normalizePanelFileName(panel.fileName);
          if (!normalized) {
            uniqueByFileName.set(panel.id, panel);
            continue;
          }
          if (uniqueByFileName.has(normalized)) {
            duplicatePanels.push(panel);
            continue;
          }
          uniqueByFileName.set(normalized, panel);
        }

        if (duplicatePanels.length > 0) {
          warn(
            `  found ${duplicatePanels.length} duplicate persisted panels (same fileName). Cleaning duplicates...`,
            duplicatePanels.map((panel) => `${panel.fileName}#${panel.id.slice(0, 8)}...`),
          );
          await Promise.all(
            duplicatePanels.map(async (panel) => {
              await deleteStyleConverterPanel(currentProjectId, panel.id).catch(() => undefined);
              await deleteI2VPanelEditorImage(currentProjectId, panel.id).catch(() => undefined);
            }),
          );
        }

        const dedupedPanels = Array.from(uniqueByFileName.values());
        log(`  deduped to ${dedupedPanels.length} unique panels by fileName`);

        // Build panels immediately — File blobs are fetched lazily when processing starts
        const loadedPanels: PanelData[] = dedupedPanels
          .filter((savedPanel) => {
            if (!savedPanel.originalImageRef) {
              warn(`  skipping panel ${savedPanel.id}: no originalImageRef`);
              return false;
            }
            return true;
          })
          .map((savedPanel) => ({
            id: savedPanel.id,
            fileName: savedPanel.fileName,
            previewUrl: `/api/mithril/s3/proxy?url=${encodeURIComponent(savedPanel.originalImageRef)}`,
            status: (savedPanel.status as ProcessingStatus) || ProcessingStatus.Idle,
            imageWeight: clampImageWeight(savedPanel.imageWeight ?? DEFAULT_IMAGE_WEIGHT),
            resultUrl: savedPanel.resultImageRef,
            error: savedPanel.error,
            prompt: savedPanel.prompt,
            category: savedPanel.category,
            originalImageRef: savedPanel.originalImageRef,
            characterIdOverrides: savedPanel.characterIdOverrides,
            _fromStorage: true,
          }));

        log(`MOUNT LOAD: setting ${loadedPanels.length} panels to state`);
        // Populate the ref before calling setSessionId so the job subscription
        // (which starts on the next render after setSessionId) always sees the
        // correct set of panels-with-results and never overwrites a remixed image.
        restoredWithResultRef.current = new Set(
          loadedPanels.filter((p) => !!p.resultUrl).map((p) => p.id),
        );
        setPanels(loadedPanels);
        setSessionId(restoredSessionId);

        // Build character sheet linkage maps for webtoon-to-video pipelines.
        // Safe for non-webtoon projects: returns empty maps when no data exists.
        void (async () => {
          try {
            const [colorizerMeta, panelEditorPanels, mangaPages] = await Promise.all([
              getPanelColorizerMeta(currentProjectId),
              getPanelEditorPanels(currentProjectId),
              getMangaPages(currentProjectId),
            ]);

            // Map characterId → sheetS3Url and build roster for UI
            const sheetByCharId = new Map<string, string>();
            const rosterEntries: RosterEntry[] = [];
            for (const palette of colorizerMeta?.characterPalettes ?? []) {
              if (palette.id) {
                rosterEntries.push({ id: palette.id, name: palette.name, sheetS3Url: palette.sheetS3Url });
                if (palette.sheetS3Url) sheetByCharId.set(palette.id, palette.sheetS3Url);
              }
            }
            sheetByCharIdRef.current = sheetByCharId;
            setRoster(rosterEntries);

            // Map mangaImageRef → characterIds
            const charsByImageRef = new Map<string, string[]>();
            await Promise.all(
              mangaPages.map(async (page) => {
                const panels = await getMangaPanels(currentProjectId, page.pageIndex);
                for (const panel of panels) {
                  if (panel.imageRef && panel.characterIds?.length) {
                    charsByImageRef.set(panel.imageRef, panel.characterIds);
                  }
                }
              }),
            );

            // Map panelEditorResultRef → characterIds (via panelEditorOriginalRef → mangaImageRef)
            const castByResultRef = new Map<string, string[]>();
            for (const editorPanel of panelEditorPanels) {
              if (!editorPanel.resultImageRef || !editorPanel.originalImageRef) continue;
              const charIds = charsByImageRef.get(editorPanel.originalImageRef);
              if (charIds?.length) {
                castByResultRef.set(editorPanel.resultImageRef, charIds);
              }
            }
            castByResultRefRef.current = castByResultRef;
            log(`Character linkage: ${sheetByCharId.size} sheets, ${castByResultRef.size} panel→cast links`);
          } catch (err) {
            warn('Failed to build character sheet linkage:', err);
          }
        })();
      } finally {
        isLoadingRef.current = false;
      }
    };

    load();
  }, [currentProjectId]);

  // ── Firestore subscription ──────────────────────────────────────────────────

  useEffect(() => {
    if (!sessionId) return;
    log(`JOB SUBSCRIPTION: subscribing to jobs for sessionId=${sessionId.slice(0, 8)}...`);
    const unsubscribe = subscribeToSessionModelsLabStyleConverterJobs(sessionId, (jobs) => {
      const latestJobs = getLatestJobsByPanel(jobs);
      log(`JOB UPDATE: received ${jobs.length} jobs, latest=${latestJobs.length}`);
      latestJobs.forEach((job) => {
        const update = mapStyleConverterJobToUpdate(job);
        const uiStatus = mapBackendStatus(update.status);
        const trackedJobId = activeJobsRef.current.get(update.panelId);
        const isCancelled = cancelledJobsRef.current.has(update.jobId);
        console.log('[ModelsLabStyleConverter] Firestore update:', { panelId: update.panelId, jobId: update.jobId, trackedJobId, status: update.status, uiStatus, isCancelled });
        log(`  job panelId=${update.panelId.slice(0,8)}... status=${update.status} uiStatus=${uiStatus}`);

        // Guard: skip all updates for explicitly cancelled jobs
        if (isCancelled) {
          return;
        }
        // Guard: skip stale job updates (e.g., old job firing after a new job was submitted)
        if (trackedJobId && trackedJobId !== update.jobId) {
          return;
        }

        if (update.panelId && update.jobId) {
          activeJobsRef.current.set(update.panelId, update.jobId);
        }

        // If this panel was restored from storage with an existing result (e.g. a remixed
        // image), don't let the subscription overwrite it with the original job's imageUrl.
        // This ref is only populated for panels loaded in the mount useEffect that already
        // had a resultUrl persisted. Once a user submits a new job the resultUrl is cleared
        // by submitSinglePanel, making hasRestoredResult false for subsequent updates.
        const hasRestoredResult = restoredWithResultRef.current.has(update.panelId);

        setPanels((prev) =>
          prev.map((p) => {
            if (p.id !== update.panelId) return p;
            const result: PanelData = {
              ...p,
              status: uiStatus,
              progress: update.progress,
              jobId: update.jobId,
              _fromStorage: false,
            };
            if (uiStatus === ProcessingStatus.Success && update.imageUrl && !hasRestoredResult) {
              result.resultUrl = update.imageUrl;
              result.error = undefined;
            }
            if (uiStatus === ProcessingStatus.Error && update.error) {
              result.error = update.error;
            }
            if (uiStatus !== ProcessingStatus.Success) {
              result.resultUrl = undefined;
            }
            return result;
          })
        );

        if (currentProjectId) {
          log(`    persisting job update to Firestore...`);
          void updateStyleConverterPanel(currentProjectId, update.panelId, {
            status: uiStatus,
            ...(!hasRestoredResult && update.imageUrl ? { resultImageRef: update.imageUrl } : {}),
            error: update.error,
          });
        }
      });

      const activeStatuses = ['pending', 'preparing', 'generating', 'uploading', 'retrying'];
      const hasActive = latestJobs.some((j) => activeStatuses.includes(j.status));
      if (!hasActive) {
        setGlobalProcessing(false);
      }
    });

    return () => unsubscribe();
  }, [currentProjectId, sessionId]);

  // ── Library / panel management ──────────────────────────────────────────────

  const handleFilesAddedToLibrary = useCallback((files: File[]) => {
    log(`handleFilesAddedToLibrary: ${files.length} files added`, files.map(f => f.name));

    setFileLibrary((prev) => {
      const next = { ...prev };
      files.forEach((f) => { next[f.name] = f; });
      return next;
    });

    setPanels((prev) => {
      log(`  current panels: ${prev.length}`, prev.map(p => `"${p.fileName ?? p.file?.name}" (id=${p.id.slice(0,8)}... _fromStorage=${p._fromStorage})`));
      const existingNames = new Set(prev.map((p) => normalizePanelFileName(p.fileName ?? p.file?.name ?? '')));
      const incomingSeenNames = new Set<string>();
      const duplicateFiles: File[] = [];
      const newFiles: File[] = [];

      for (const file of files) {
        const normalized = normalizePanelFileName(file.name);
        if (existingNames.has(normalized) || incomingSeenNames.has(normalized)) {
          duplicateFiles.push(file);
          continue;
        }
        incomingSeenNames.add(normalized);
        newFiles.push(file);
      }

      if (duplicateFiles.length > 0) {
        log(`  skipping ${duplicateFiles.length} duplicates:`, duplicateFiles.map(f => f.name));
      }

      const newPanels: PanelData[] = newFiles.map((file) => ({
        id: uuidv4(),
        file,
        fileName: file.name,
        previewUrl: URL.createObjectURL(file),
        status: ProcessingStatus.Idle,
        imageWeight: DEFAULT_IMAGE_WEIGHT,
      }));

      log(`  creating ${newPanels.length} new panels:`, newPanels.map(p => `"${p.fileName ?? p.file?.name}"`));
      newPanels.forEach((panel, index) => {
        log(`  persisting panel ${index}: "${panel.fileName ?? panel.file?.name}"`);
        void persistPanel(panel, prev.length + index);
      });
      void persistMeta(sessionIdRef.current || uuidv4(), config, prev.length + newPanels.length);
      return [...prev, ...newPanels];
    });
  }, [config, persistMeta, persistPanel]);

  const handleApplyPrompts = useCallback(
    (promptsData: { filename: string; prompt: string; category?: string }[]): number => {
      let matchCount = 0;
      setPanels((prev) => {
        matchCount = 0;
        return prev.map((panel) => {
          const match = promptsData.find(
            (p) => p.filename.toLowerCase() === (panel.fileName ?? panel.file?.name ?? '').toLowerCase(),
          );
          if (!match) return panel;
          matchCount++;
          const updatedPanel = { ...panel, prompt: match.prompt, category: match.category, _fromStorage: false };
          if (currentProjectId) {
            void updateStyleConverterPanel(currentProjectId, panel.id, {
              prompt: match.prompt,
              category: match.category,
            });
          }
          return updatedPanel;
        });
      });
      return matchCount;
    },
    [currentProjectId],
  );

  const removePanel = useCallback((id: string) => {
    setPanels((prev) => {
      const panel = prev.find((p) => p.id === id);
      if (panel?.previewUrl?.startsWith('blob:')) URL.revokeObjectURL(panel.previewUrl);
      const nextPanels = prev.filter((p) => p.id !== id);
      if (currentProjectId) {
        void deleteI2VPanelEditorImage(currentProjectId, id).catch(() => undefined);
        void deleteStyleConverterPanel(currentProjectId, id);
        void persistMeta(sessionIdRef.current, config, nextPanels.length);
      }
      return nextPanels;
    });
  }, [config, currentProjectId, persistMeta]);

  const handleUpdatePrompt = useCallback((id: string, newPrompt: string) => {
    setPanels((prev) => prev.map((p) => (p.id === id ? { ...p, prompt: newPrompt, _fromStorage: false } : p)));
    if (currentProjectId) {
      void updateStyleConverterPanel(currentProjectId, id, { prompt: newPrompt });
    }
  }, [currentProjectId]);

  const handleUpdateImageWeight = useCallback((id: string, imageWeight: number) => {
    const nextImageWeight = clampImageWeight(imageWeight);
    setPanels((prev) => prev.map((p) => (
      p.id === id ? { ...p, imageWeight: nextImageWeight, _fromStorage: false } : p
    )));
    if (currentProjectId) {
      void updateStyleConverterPanel(currentProjectId, id, { imageWeight: nextImageWeight });
    }
  }, [currentProjectId]);

  const handleUpdateCharacterOverrides = useCallback((id: string, overrides: string[] | null) => {
    setPanels((prev) => prev.map((p) => (
      p.id === id ? { ...p, characterIdOverrides: overrides, _fromStorage: false } : p
    )));
    if (currentProjectId) {
      void updateStyleConverterPanel(currentProjectId, id, { characterIdOverrides: overrides });
    }
  }, [currentProjectId]);

  // ── Processing ─────────────────────────────────────────────────────────────

  const submitSinglePanel = useCallback(
    async (id: string) => {
      const panel = panelsRef.current.find((p) => p.id === id);
      if (!panel) return;

      // Panel is being actively submitted — allow the subscription to update its
      // result URL once the job completes (even if it was previously remixed).
      restoredWithResultRef.current.delete(id);

      setPanels((prev) =>
        prev.map((p) => (p.id === id ? {
          ...p,
          status: ProcessingStatus.Pending,
          resultUrl: undefined,
          error: undefined,
          progress: 0,
          jobId: undefined,
          _fromStorage: false,
        } : p)),
      );

      if (currentProjectId) {
        void updateStyleConverterPanel(currentProjectId, id, {
          status: ProcessingStatus.Pending,
          resultImageRef: undefined,
          error: undefined,
        });
      }

      try {
        // Lazily fetch the File blob if not loaded at startup (restored panels skip blob fetch)
        let file = panel.file;
        if (!file) {
          if (!panel.originalImageRef) return;
          const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(panel.originalImageRef)}`);
          if (!res.ok) throw new Error('Failed to fetch panel image');
          const blob = await res.blob();
          file = new File([blob], panel.fileName ?? '', { type: blob.type || 'image/jpeg' });
          setPanels((prev) => prev.map((p) => p.id === id ? { ...p, file } : p));
        }

        const imageBase64 = await compressImage(file, 1500, 0.8);
        const mimeType = 'image/jpeg';
        const prompts = panel.prompt?.trim() || 'masterpiece, best quality, detailed illustration, anime style';

        // Resolve character sheet URLs — override takes priority over auto-resolved.
        // override=null → auto; override=[] → no sheets; override=[...ids] → explicit cast
        const isOverridden = panel.characterIdOverrides !== undefined && panel.characterIdOverrides !== null;
        const charIds = isOverridden
          ? panel.characterIdOverrides!
          : (panel.originalImageRef ? (castByResultRefRef.current.get(panel.originalImageRef) ?? []) : []);
        const referenceImageUrls = charIds.flatMap((cid) => {
          const url = sheetByCharIdRef.current.get(cid);
          return url ? [url] : [];
        });

        const response = await fetch('/api/modelslab-style-converter/orchestrator/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            projectId: currentProjectId || 'default',
            sessionId: sessionIdRef.current,
            panelId: id,
            fileName: panel.fileName ?? file.name,
            imageBase64,
            mimeType,
            prompts,
            targetAspectRatio: config.targetAspectRatio,
            ...(referenceImageUrls.length > 0 ? { referenceImageUrls } : {}),
          }),
        });

        const responseText = await response.text();
        let data: { jobId?: string; error?: string };
        try {
          data = JSON.parse(responseText);
        } catch {
          throw new Error(responseText || `Submit failed (${response.status})`);
        }
        if (response.status === 401) {
          await refreshSession();
          throw new Error('Session expired. Please log in again.');
        }
        if (!response.ok) throw new Error(data.error || `Submit failed (${response.status})`);

        if (data.jobId) {
          console.log('[ModelsLabStyleConverter] submitSinglePanel: tracking new jobId:', data.jobId, 'for panelId:', id);
          activeJobsRef.current.set(id, data.jobId);
        }
        if (currentProjectId) {
          void updateStyleConverterPanel(currentProjectId, id, {
            status: ProcessingStatus.Pending,
            resultImageRef: undefined,
            error: undefined,
          });
        }
      } catch (error: unknown) {
        const message = error instanceof Error ? error.message : 'Unknown error';
        setPanels((prev) =>
          prev.map((p) => (p.id === id ? { ...p, status: ProcessingStatus.Error, error: message } : p)),
        );
        if (currentProjectId) {
          void updateStyleConverterPanel(currentProjectId, id, {
            status: ProcessingStatus.Error,
            error: message,
          });
        }
      }
    },
    [config.targetAspectRatio, currentProjectId, refreshSession],
  );

  const cancelBatchRef = useRef(false);

  const handleProcessAll = useCallback(async () => {
    cancelBatchRef.current = false;
    setGlobalProcessing(true);

    const BATCH_LIMIT = 10;
    const DELAY_MS = 3000;

    const pending = panelsRef.current
      .filter((p) => p.status === ProcessingStatus.Idle || p.status === ProcessingStatus.Error)
      .slice(0, BATCH_LIMIT);

    for (const panel of pending) {
      if (cancelBatchRef.current) break;
      await submitSinglePanel(panel.id);
      await new Promise((resolve) => setTimeout(resolve, DELAY_MS));
    }
  }, [submitSinglePanel]);

  const handleCancelAll = useCallback(async () => {
    cancelBatchRef.current = true;

    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(
        fetch('/api/modelslab-style-converter/orchestrator/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ jobId }),
        }).then(() => undefined).catch(() => undefined)
      );
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    setPanels((prev) =>
      prev.map((p) =>
        p.status === ProcessingStatus.Pending ? { ...p, status: ProcessingStatus.Idle } : p,
      ),
    );
    setGlobalProcessing(false);
  }, []);

  const handleClearAll = useCallback(async () => {
    if (panelsRef.current.length === 0 && Object.keys(fileLibrary).length === 0) {
      return;
    }

    const confirmed = window.confirm('Clear the ModelsLab Style Converter workspace? This removes all local and persisted panel data for this project.');
    if (!confirmed) {
      return;
    }

    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(
        fetch('/api/modelslab-style-converter/orchestrator/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ jobId }),
        }).then(() => undefined).catch(() => undefined)
      );
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    panelsRef.current.forEach((panel) => {
      if (panel.previewUrl?.startsWith('blob:')) {
        URL.revokeObjectURL(panel.previewUrl);
      }
    });

    await clearPersistedWorkspace();

    const nextSessionId = uuidv4();
    sessionIdRef.current = nextSessionId;
    setSessionId(nextSessionId);
    setFileLibrary({});
    setPanels([]);
    setGlobalProcessing(false);
  }, [clearPersistedWorkspace, fileLibrary]);

  const handleCancelPanel = useCallback((id: string) => {
    const jobId = activeJobsRef.current.get(id);
    console.log('[ModelsLabStyleConverter] handleCancelPanel:', { id, jobId, hasJob: !!jobId });
    if (jobId) {
      cancelledJobsRef.current.add(jobId);
      fetch('/api/modelslab-style-converter/orchestrator/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jobId }),
      }).catch(() => undefined);
      activeJobsRef.current.delete(id);
    }
    setPanels((prev) =>
      prev.map((p) => (p.id === id && p.status === ProcessingStatus.Pending ? { ...p, status: ProcessingStatus.Idle } : p)),
    );
  }, []);

  const handleRetry = useCallback(
    (id: string) => {
      submitSinglePanel(id);
    },
    [submitSinglePanel],
  );

  const handleRemix = useCallback(async (id: string, remixPrompt: string) => {
    const panel = panelsRef.current.find((p) => p.id === id);
    if (!panel?.resultUrl) return;

    // Get result image as base64
    let imageBase64: string;
    if (panel.resultUrl.startsWith('data:')) {
      imageBase64 = panel.resultUrl.split(',')[1];
    } else {
      const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`;
      const res = await fetch(proxyUrl);
      if (!res.ok) throw new Error('Failed to fetch result image');
      const blob = await res.blob();
      imageBase64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.readAsDataURL(blob);
        reader.onload = () => resolve((reader.result as string).split(',')[1]);
        reader.onerror = reject;
      });
    }

    // Map AspectRatio to what the remix API accepts
    const ratioMap: Partial<Record<AspectRatio, '1:1' | '16:9' | '9:16'>> = {
      [AspectRatio.Square]: '1:1',
      [AspectRatio.Landscape]: '16:9',
      [AspectRatio.Portrait]: '9:16',
    };
    const aspectRatio = ratioMap[config.targetAspectRatio];

    const response = await fetch('/api/storyboard-editor/remix-image', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        originalImage: imageBase64,
        remixPrompt,
        originalContext: panel.prompt || '',
        ...(aspectRatio ? { aspectRatio } : {}),
      }),
    });
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error((err as { error?: string }).error || `Remix failed (${response.status})`);
    }
    const { imageBase64: remixedBase64 } = await response.json() as { imageBase64: string };

    // Overwrite the existing result object in S3 so the URL stays the same.
    // Append ?v=timestamp to bust the browser/CDN cache so the new content is displayed,
    // and persist this versioned URL to Firestore so it survives navigation.
    const panelForOverwrite = panelsRef.current.find((p) => p.id === id)!;
    const baseResultUrl = panelForOverwrite.resultUrl!.split('?')[0];
    const resultS3Key = new URL(baseResultUrl).pathname.slice(1);
    await overwriteS3Image(currentProjectId!, resultS3Key, remixedBase64, 'image/jpeg');
    const versionedUrl = `${baseResultUrl}?v=${Date.now()}`;

    setPanels((prev) =>
      prev.map((p) => (p.id === id ? { ...p, resultUrl: versionedUrl, _fromStorage: false } : p)),
    );
    if (currentProjectId) {
      void updateStyleConverterPanel(currentProjectId, id, { resultImageRef: versionedUrl });
    }
  }, [config.targetAspectRatio, currentProjectId]);

  const handleRemoveFileFromLibrary = useCallback((fileName: string) => {
    setFileLibrary((prev) => {
      const next = { ...prev };
      delete next[fileName];
      return next;
    });
    const panel = panelsRef.current.find(
      (p) => normalizePanelFileName(p.fileName ?? p.file?.name ?? '') === normalizePanelFileName(fileName),
    );
    if (panel) removePanel(panel.id);
  }, [removePanel]);

  // ── Download ZIP ───────────────────────────────────────────────────────────

  const handleDownloadAll = useCallback(async () => {
    const successful = panelsRef.current.filter(
      (p) => p.status === ProcessingStatus.Success && p.resultUrl,
    );
    if (successful.length === 0) return;

    const zip = new JSZip();
    const usedNames = new Set<string>();

    await Promise.all(
      successful.map(async (panel) => {
        let fileName = panel.fileName ?? panel.file?.name ?? panel.id;
        if (usedNames.has(fileName)) {
          const parts = fileName.split('.');
          const ext = parts.pop();
          const base = parts.join('.');
          let counter = 1;
          while (usedNames.has(fileName)) { fileName = `${base} (${counter++}).${ext}`; }
        }
        usedNames.add(fileName);

        const url = panel.resultUrl!;
        if (url.startsWith('data:')) {
          const base64Data = url.split(',')[1];
          zip.file(fileName, base64Data, { base64: true });
        } else {
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(url)}`;
          const res = await fetch(proxyUrl);
          const blob = await res.blob();
          zip.file(fileName, blob);
        }
      })
    );

    try {
      const content = await zip.generateAsync({ type: 'blob' });
      const url = URL.createObjectURL(content);
      const a = document.createElement('a');
      a.href = url;
      a.download = `modelslab-style-converter-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch {
      alert('Failed to generate ZIP.');
    }
  }, []);

  // ── Save / Load project JSON ───────────────────────────────────────────────

  const handleSaveProject = async () => {
    if (panels.length === 0) return;
    try {
      const serializable = await Promise.all(
        panels.map(async (p) => {
          let file = p.file;
          if (!file && p.originalImageRef) {
            const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(p.originalImageRef)}`);
            if (res.ok) {
              const blob = await res.blob();
              file = new File([blob], p.fileName ?? '', { type: blob.type || 'image/jpeg' });
            }
          }
          return {
            id: p.id,
            status: p.status,
            imageWeight: p.imageWeight,
            resultUrl: p.resultUrl,
            error: p.error,
            prompt: p.prompt,
            category: p.category,
            originalData: file ? await fileToBase64DataUri(file) : '',
            originalName: p.fileName ?? file?.name ?? '',
            originalType: file?.type ?? 'image/jpeg',
          };
        }),
      );

      const blob = new Blob(
        [JSON.stringify({ version: 1, createdAt: new Date().toISOString(), config, panels: serializable })],
        { type: 'application/json' },
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `modelslab-style-converter-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch {
      alert('Failed to save project.');
    }
  };

  const handleLoadProject = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (ev) => {
      try {
        log(`handleLoadProject: loading "${file.name}"`);
        const json = JSON.parse(ev.target?.result as string);
        if (json.config) setConfig(json.config);
        if (json.panels && Array.isArray(json.panels)) {
          log(`  found ${json.panels.length} panels in JSON`);
          const loaded: PanelData[] = json.panels.map((p: {
            id?: string;
            originalData: string;
            originalName: string;
            originalType: string;
            status: ProcessingStatus;
            imageWeight?: number;
            resultUrl?: string;
            error?: string;
            prompt?: string;
            category?: string;
          }) => {
            const f = base64ToFile(p.originalData, p.originalName, p.originalType);
            return {
              id: p.id || uuidv4(),
              file: f,
              fileName: f.name,
              previewUrl: URL.createObjectURL(f),
              status: p.status,
              imageWeight: clampImageWeight(p.imageWeight ?? DEFAULT_IMAGE_WEIGHT),
              resultUrl: p.resultUrl,
              error: p.error,
              prompt: p.prompt,
              category: p.category,
            };
          });
          if (currentProjectId) {
            log(`  clearing persisted workspace...`);
            await clearPersistedWorkspace();
            const restoredSessionId = sessionIdRef.current || uuidv4();
            sessionIdRef.current = restoredSessionId;
            setSessionId(restoredSessionId);
            log(`  persisting ${loaded.length} panels...`);
            await Promise.all(loaded.map((panel, index) => persistPanel(panel, index)));
            await persistMeta(restoredSessionId, json.config || config, loaded.length);
            log(`  persisting meta done`);
          }
          setFileLibrary(Object.fromEntries(loaded.filter((p) => p.file).map((panel) => [panel.file!.name, panel.file!])));
          setPanels(loaded);
          log(`handleLoadProject: complete`);
        }
      } catch (e) {
        warn(`handleLoadProject error: ${e instanceof Error ? e.message : String(e)}`);
        alert('Invalid project file.');
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  // ── Render ─────────────────────────────────────────────────────────────────

  const topRef = useRef<HTMLDivElement>(null);
  const successCount = panels.filter((p) => p.status === ProcessingStatus.Success).length;

  return (
    <div className="flex flex-col bg-gray-900 text-gray-100">
      <ControlBar
        config={config}
        onConfigChange={(c) => {
          const nextConfig = { ...config, ...c };
          setConfig(nextConfig);
          void persistMeta(sessionIdRef.current, nextConfig, panelsRef.current.length);
        }}
        onProcessAll={handleProcessAll}
        onCancel={handleCancelAll}
        onClearAll={handleClearAll}
        onDownloadAll={handleDownloadAll}
        onSaveProject={handleSaveProject}
        onLoadProject={handleLoadProject}
        isProcessing={globalProcessing}
        panelCount={panels.length}
        successCount={successCount}
      />

      <div ref={topRef} />
      <main className="w-full max-w-7xl mx-auto p-4 md:p-6 lg:p-8 flex flex-col gap-8">
        {/* Data Storage + CSV import */}
        <section>
          <FileLibrary
            files={fileLibrary}
            onFilesAdded={handleFilesAddedToLibrary}
            onApplyPrompts={handleApplyPrompts}
            onRemoveFile={handleRemoveFileFromLibrary}
            onClearStorage={handleClearAll}
          />
        </section>

        {/* Workspace */}
        <section className="flex flex-col gap-6 pb-20">
          <div className="flex items-center gap-2 pb-2 border-b border-gray-800">
            <h2 className="text-lg font-semibold text-gray-300">Workspace</h2>
            <span className="text-xs bg-gray-800 text-gray-500 px-2 py-0.5 rounded-full">
              {panels.length} items
            </span>
            {successCount > 0 && (
              <span className="text-xs bg-green-900/40 text-green-400 border border-green-500/30 px-2 py-0.5 rounded-full">
                {successCount} done
              </span>
            )}
          </div>

          {panels.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-20 text-gray-600">
              <p className="text-sm">Add images in the Data Storage above to get started.</p>
            </div>
          ) : (
            <div className="flex flex-col gap-6">
              {panels.map((panel) => (
                <PanelCard
                  key={panel.id}
                  panel={panel}
                  onRemove={removePanel}
                  onCancel={handleCancelPanel}
                  onRetry={handleRetry}
                  onUpdatePrompt={handleUpdatePrompt}
                  onUpdateImageWeight={handleUpdateImageWeight}
                  onUpdateCharacterOverrides={handleUpdateCharacterOverrides}
                  onRemix={handleRemix}
                  targetRatio={config.targetAspectRatio}
                  roster={roster}
                  resolvedCharacterIds={
                    panel.originalImageRef
                      ? (castByResultRefRef.current.get(panel.originalImageRef) ?? [])
                      : []
                  }
                />
              ))}
            </div>
          )}
          <div className="sticky bottom-2 flex justify-end">
            <button
              onClick={() => topRef.current?.scrollIntoView({ behavior: 'smooth' })}
              className="flex items-center gap-1.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-sm font-medium px-4 py-2.5 rounded-full shadow-lg transition-colors"
            >
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 11l7-7 7 7M5 19l7-7 7 7" />
              </svg>
              Top
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}
