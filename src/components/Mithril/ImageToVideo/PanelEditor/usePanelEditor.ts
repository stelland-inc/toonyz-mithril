import { useReducer, useCallback, useRef, useEffect, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import { panelEditorReducer, initialState } from './reducer';
import {
  PanelData,
  PanelEditorConfig,
  AspectRatio,
  ProcessingStatus,
} from './types';
import { usePanelOrchestrator, PanelUpdate } from './usePanelOrchestrator';
import { useMithril } from '../../MithrilContext';
import { compressImage } from '../ImageToScriptWriter/utils/imageCompression';
import { getMangaPages, getMangaPanels } from '../../services/firestore/imageSplitter';
import {
  getPanelEditorMeta,
  savePanelEditorMeta,
  getPanelEditorPanels,
  savePanelEditorPanel,
  updatePanelEditorPanelResult,
  updatePanelEditorPanelBackground,
  updatePanelEditorPanelStatus,
  deletePanelEditorPanel,
  clearPanelEditorData,
} from '../../services/firestore/panelEditor';
import {
  uploadI2VPanelEditorImage,
  overwriteS3Image,
  deleteI2VPanelEditorImage,
  deleteRawS3Image,
} from '../../services/s3/images';

interface UsePanelEditorOptions {
  projectId: string;  // Project ID from MithrilContext for S3 storage
}

function getProjectScopedS3KeyFromUrl(url: string | undefined, projectId: string): string | null {
  if (!url || !projectId || url.startsWith('data:') || url.startsWith('blob:')) return null;

  try {
    const parsed = new URL(url.split('?')[0]);
    const key = decodeURIComponent(parsed.pathname.replace(/^\/+/, ''));
    return key.startsWith(`mithril/${projectId}/`) ? key : null;
  } catch {
    return null;
  }
}

export function usePanelEditor({ projectId }: UsePanelEditorOptions) {
  const [state, dispatch] = useReducer(panelEditorReducer, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;
  const cancelProcessingRef = useRef(false);
  const isMountedRef = useRef(true);
  const isLoadingRef = useRef(false);

  // Session ID: loaded from Firestore if exists, otherwise generated fresh
  const [sessionId, setSessionId] = useState<string>('');
  const sessionIdRef = useRef<string>('');

  // Use the global API key from MithrilContext (same field shown in the top-right key input)
  const { customApiKey, splitterCropUpdates } = useMithril();

  // Provider selection
  const [provider, setProvider] = useState<'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev'>('gemini');

  // Loading state for pre-populating file library from ImageSplitter results
  const [isLoadingSplitterPanels, setIsLoadingSplitterPanels] = useState(false);

  // Loading state for restoring panels from Firestore
  const [isLoadingPanels, setIsLoadingPanels] = useState(false);

  // Track active jobs: panelId -> jobId mapping
  const activeJobsRef = useRef<Map<string, string>>(new Map());

  // Track active background-extraction jobs separately so a panel can have a main
  // job and a background job running concurrently without collision.
  const activeBackgroundJobsRef = useRef<Map<string, string>>(new Map());

  // Tracks panel IDs restored from storage that already have a result.
  // Prevents pendingUpdates from overwriting a remixed resultUrl with stale job data.
  const restoredWithResultRef = useRef<Set<string>>(new Set());

  // Cleanup on unmount
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      activeJobsRef.current.clear();
      activeBackgroundJobsRef.current.clear();
    };
  }, []);

  // ── Load persisted data from Firestore on mount ──────────────────────
  useEffect(() => {
    if (!projectId || isLoadingRef.current) return;
    isLoadingRef.current = true;

    const load = async () => {
      setIsLoadingPanels(true);
      try {
        // 1. Load meta (sessionId, config, provider)
        const meta = await getPanelEditorMeta(projectId);
        let sid: string;
        if (meta?.sessionId) {
          sid = meta.sessionId;
          if (meta.targetAspectRatio) {
            dispatch({ type: 'SET_CONFIG', config: { targetAspectRatio: meta.targetAspectRatio as AspectRatio } });
          }
          if (meta.provider) {
            setProvider(meta.provider as 'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev');
          }
        } else {
          sid = uuidv4();
        }
        sessionIdRef.current = sid;
        // NOTE: setSessionId is deferred until after panels (and restoredWithResultRef) are
        // set, so the Firestore job subscription never fires before we know which panels
        // already have a result (e.g. a remixed image).

        // 2. Load saved panels
        const savedPanels = await getPanelEditorPanels(projectId);
        if (savedPanels.length > 0 && isMountedRef.current) {
          // Build panels immediately — File blobs are fetched lazily when processing starts
          const panels: PanelData[] = savedPanels
            .filter((saved) => !!saved.originalImageRef)
            .map((saved) => ({
              id: saved.id,
              previewUrl: `/api/mithril/s3/proxy?url=${encodeURIComponent(saved.originalImageRef)}`,
              fileName: saved.fileName,
              status: (saved.status as ProcessingStatus) || ProcessingStatus.Idle,
              resultUrl: saved.resultImageRef,
              error: saved.error,
              originalImageRef: saved.originalImageRef,
              backgroundUrl: saved.backgroundImageRef,
              backgroundStatus: saved.backgroundStatus as ProcessingStatus | undefined,
              backgroundError: saved.backgroundError,
            }));

          if (panels.length > 0 && isMountedRef.current) {
            restoredWithResultRef.current = new Set(
              panels.filter((p) => !!p.resultUrl).map((p) => p.id),
            );
            dispatch({ type: 'ADD_PANELS', panels });
          }
          setSessionId(sid);
        } else {
          // No saved panels yet — pre-populate file library from ImageSplitter results
          setIsLoadingSplitterPanels(true);
          try {
            const pages = await getMangaPages(projectId);

            if (pages.length > 0) {
              const files: File[] = [];

              const sortedPages = [...pages].sort((a, b) => a.pageIndex - b.pageIndex);
              for (const page of sortedPages) {
                const panels = await getMangaPanels(projectId, page.pageIndex);
                const sortedPanels = [...panels].sort((a, b) => a.panelIndex - b.panelIndex);

                for (const panel of sortedPanels) {
                  if (!panel.imageRef) continue;

                  try {
                    const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.imageRef)}`;
                    const response = await fetch(proxyUrl);
                    if (!response.ok) continue;

                    const blob = await response.blob();
                    const mimeType = blob.type || 'image/jpeg';
                    const ext = mimeType.split('/')[1] || 'jpg';
                    const fileName = `page${page.pageIndex + 1}_panel${panel.panelIndex + 1}.${ext}`;
                    // Attach the S3 URL as a custom property so we can use it as originalImageRef
                    const file = new File([blob], fileName, { type: mimeType });
                    (file as File & { _s3Url?: string })._s3Url = panel.imageRef;
                    files.push(file);
                  } catch {
                    // Skip panels that fail to load
                  }
                }
              }

              if (files.length > 0 && isMountedRef.current) {
                dispatch({ type: 'ADD_FILES_TO_LIBRARY', files });
              }
            }
          } catch {
            // Silently skip if no ImageSplitter data exists for this project
          } finally {
            if (isMountedRef.current) {
              setIsLoadingSplitterPanels(false);
            }
          }
          // No panels with results to protect — safe to start the subscription now.
          setSessionId(sid);
        }
      } catch {
        // First visit — no data yet, generate fresh sessionId
        const sid = uuidv4();
        sessionIdRef.current = sid;
        setSessionId(sid);
      } finally {
        isLoadingRef.current = false;
        if (isMountedRef.current) {
          setIsLoadingPanels(false);
        }
      }
    };

    load();
  }, [projectId]);

  // ── Refresh workspace panels when ImageSplitter saves a re-crop ──────
  const processedCropTsRef = useRef<Set<number>>(new Set());
  useEffect(() => {
    // Wait until panels have finished loading from Firestore before processing
    if (!splitterCropUpdates.length || !isMountedRef.current || isLoadingPanels) return;

    const process = async () => {
      for (const update of splitterCropUpdates) {
        if (processedCropTsRef.current.has(update.ts)) {
          continue;
        }

        // If panels haven't loaded yet, skip without marking as processed so we retry
        if (stateRef.current.panels.length === 0) {
          continue;
        }

        // Mark as processed only once we have panels to match against
        processedCropTsRef.current.add(update.ts);

        // Find workspace panels by filename (page{N}_panel{N}.*) — more reliable
        // than matching by URL since originalImageRef may be CloudFront while
        // the crop event carries a direct S3 URL for the same object.
        const expectedFilePrefix = `page${update.pageIndex + 1}_panel${update.panelIndex + 1}.`;
        const allRefs = stateRef.current.panels.map(p => ({ id: p.id, fileName: p.fileName, originalImageRef: p.originalImageRef }));

        const matches = stateRef.current.panels.filter(
          (p) => p.fileName.startsWith(expectedFilePrefix)
        );
        if (matches.length === 0) {
          continue;
        }

        try {
          // Re-fetch the new cropped image through S3 proxy
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(update.s3Url)}&t=${update.ts}`;
          const response = await fetch(proxyUrl);
          if (!response.ok) continue;

          const blob = await response.blob();
          const mimeType = blob.type || 'image/jpeg';

          for (const panel of matches) {
            if (!isMountedRef.current) return;
            // Revoke stale blob URL
            if (panel.previewUrl?.startsWith('blob:')) {
              URL.revokeObjectURL(panel.previewUrl);
            }
            const newFile = new File([blob], panel.fileName, { type: mimeType });
            const newPreviewUrl = URL.createObjectURL(newFile);
            dispatch({
              type: 'UPDATE_PANEL',
              id: panel.id,
              updates: { file: newFile, previewUrl: newPreviewUrl },
            });
          }
        } catch (err) {
          console.error('Proxy fetch failed:', err);
        }
      }
    };

    process();
    // isLoadingPanels in deps: when Firestore load completes, re-run and process
    // any crop events that arrived before panels were ready
  }, [splitterCropUpdates, isLoadingPanels]);
  const persistNewPanel = useCallback(async (panel: PanelData) => {
    if (!projectId) return;

    try {
      let originalImageRef = panel.originalImageRef;

      // If no S3 URL yet, upload original to S3
      if (!originalImageRef) {
        if (!panel.file) return;
        const base64 = await compressImage(panel.file, 1500, 0.8);
        originalImageRef = await uploadI2VPanelEditorImage(projectId, panel.id, base64, 'image/jpeg');
        // Update in-memory panel with the S3 URL
        dispatch({
          type: 'UPDATE_PANEL',
          id: panel.id,
          updates: { originalImageRef },
        });
      }

      // Save to Firestore
      await savePanelEditorPanel(projectId, panel.id, {
        panelIndex: stateRef.current.panels.findIndex((p) => p.id === panel.id),
        fileName: panel.fileName,
        originalImageRef,
        resultImageRef: panel.resultUrl,
        status: panel.status,
        backgroundImageRef: panel.backgroundUrl,
        backgroundStatus: panel.backgroundStatus,
        backgroundError: panel.backgroundError,
      });

      // Save/update meta
      await savePanelEditorMeta(projectId, {
        sessionId: sessionIdRef.current,
        targetAspectRatio: stateRef.current.config.targetAspectRatio,
        provider,
        totalPanels: stateRef.current.panels.length,
      });
    } catch (err) {
      console.error('Failed to persist panel:', err);
    }
  }, [projectId, provider]);

  // ── Handle panel updates from Firestore ──────────────────────────────
  const handlePanelUpdate = useCallback((update: PanelUpdate) => {
    if (!isMountedRef.current) return;

    // ── Background-extraction lane ─────────────────────────────────────
    // Routed entirely separately from the main result lane so it never
    // touches resultUrl / status.
    if (update.refinementMode === 'background') {
      const trackedBgJobId = activeBackgroundJobsRef.current.get(update.panelId);
      if (!trackedBgJobId || trackedBgJobId !== update.jobId) {
        return;
      }

      let bgStatus: ProcessingStatus;
      switch (update.status) {
        case 'completed':
          bgStatus = ProcessingStatus.Success;
          break;
        case 'failed':
        case 'cancelled':
          bgStatus = ProcessingStatus.Error;
          break;
        case 'pending':
        case 'preparing':
        case 'generating':
        case 'uploading':
        case 'retrying':
          bgStatus = ProcessingStatus.Pending;
          break;
        default:
          bgStatus = ProcessingStatus.Idle;
      }

      dispatch({
        type: 'UPDATE_PANEL',
        id: update.panelId,
        updates: {
          backgroundStatus: bgStatus,
          backgroundUrl: update.imageUrl || undefined,
          backgroundError: update.error,
        },
      });

      // Persist to Firestore on terminal states
      if (update.status === 'completed' && update.imageUrl && projectId) {
        updatePanelEditorPanelBackground(projectId, update.panelId, update.imageUrl, ProcessingStatus.Success)
          .catch((err) => console.error('Failed to persist panel background:', err));
      } else if ((update.status === 'failed' || update.status === 'cancelled') && projectId) {
        updatePanelEditorPanelBackground(projectId, update.panelId, '', ProcessingStatus.Error, update.error)
          .catch((err) => console.error('Failed to persist panel background status:', err));
      }

      // Clean up tracking on terminal states
      if (update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled') {
        activeBackgroundJobsRef.current.delete(update.panelId);
      }
      return;
    }

    // Only process updates for panels we're tracking
    const trackedJobId = activeJobsRef.current.get(update.panelId);
    console.log('[PanelEditor] handlePanelUpdate:', { panelId: update.panelId, jobId: update.jobId, trackedJobId, status: update.status, accepted: !!trackedJobId && trackedJobId === update.jobId });
    if (!trackedJobId || trackedJobId !== update.jobId) {
      return;
    }

    // Map orchestrator status to ProcessingStatus
    let status: ProcessingStatus;
    switch (update.status) {
      case 'completed':
        status = ProcessingStatus.Success;
        break;
      case 'failed':
      case 'cancelled':
        status = ProcessingStatus.Error;
        break;
      case 'pending':
      case 'preparing':
      case 'generating':
      case 'uploading':
      case 'retrying':
        status = ProcessingStatus.Pending;
        break;
      default:
        status = ProcessingStatus.Idle;
    }

    dispatch({
      type: 'UPDATE_PANEL',
      id: update.panelId,
      updates: {
        status,
        resultUrl: update.imageUrl || undefined,
        error: update.error,
      },
    });

    // Persist result to Firestore on terminal states
    if (update.status === 'completed' && update.imageUrl && projectId) {
      updatePanelEditorPanelResult(projectId, update.panelId, update.imageUrl, ProcessingStatus.Success)
        .catch((err) => console.error('Failed to persist panel result:', err));
    } else if ((update.status === 'failed' || update.status === 'cancelled') && projectId) {
      updatePanelEditorPanelStatus(projectId, update.panelId, ProcessingStatus.Error, update.error)
        .catch((err) => console.error('Failed to persist panel status:', err));
    }

    // Clean up tracking on terminal states
    if (update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled') {
      activeJobsRef.current.delete(update.panelId);
    }
  }, [projectId]);

  // Use the panel orchestrator hook (only enable after sessionId is loaded)
  const { submitJob, cancelJob, pendingUpdates, clearPendingUpdates } = usePanelOrchestrator({
    sessionId: sessionId || null,
    onPanelUpdate: handlePanelUpdate,
    enabled: !!sessionId,
  });

  // Apply pending updates from initial Firestore snapshot
  useEffect(() => {
    if (pendingUpdates.length === 0) return;

    pendingUpdates.forEach((update) => {
      // Route into the correct lane based on refinementMode.
      if (update.refinementMode === 'background') {
        // Re-track so handlePanelUpdate's background guard accepts the update.
        activeBackgroundJobsRef.current.set(update.panelId, update.jobId);
        handlePanelUpdate(update);
        // handlePanelUpdate already deletes terminal jobs from activeBackgroundJobsRef
        return;
      }

      // Always set activeJobsRef so handlePanelUpdate's guard doesn't filter out the update.
      // For in-flight jobs this also re-tracks them for subsequent snapshots.
      activeJobsRef.current.set(update.panelId, update.jobId);

      // Guard: don't overwrite a panel that was restored from storage with an existing
      // result (e.g. a remixed image) using stale job data from the initial snapshot.
      if (update.status === 'completed' && restoredWithResultRef.current.has(update.panelId)) {
        return;
      }

      handlePanelUpdate(update);
      // handlePanelUpdate already deletes terminal jobs from activeJobsRef
    });
    clearPendingUpdates();
  }, [pendingUpdates, handlePanelUpdate, clearPendingUpdates]);

  // ── Add files to library ─────────────────────────────────────────────
  const addFilesToLibrary = useCallback((files: File[]) => {
    dispatch({ type: 'ADD_FILES_TO_LIBRARY', files });
  }, []);

  // ── Remove a single file from library ────────────────────────────────
  const removeFileFromLibrary = useCallback((fileName: string) => {
    dispatch({ type: 'REMOVE_FILE_FROM_LIBRARY', fileName });
  }, []);

  // ── Clear Data Storage (file library only) ──────────────────────────
  const clearFileLibrary = useCallback(() => {
    dispatch({ type: 'CLEAR_FILE_LIBRARY' });
  }, []);

  // ── Import a single file from library to workspace ───────────────────
  const importFileFromLibrary = useCallback((fileName: string) => {
    const file = (state.fileLibrary[fileName]) as (File & { _s3Url?: string }) | undefined;
    if (!file) return;
    const panel: PanelData = {
      id: uuidv4(),
      file,
      previewUrl: URL.createObjectURL(file),
      fileName: file.name,
      status: ProcessingStatus.Idle,
      originalImageRef: file._s3Url,
    };
    dispatch({ type: 'ADD_PANELS', panels: [panel] });
    persistNewPanel(panel);
  }, [state.fileLibrary, persistNewPanel]);

  // ── Import all files from library to workspace ───────────────────────
  const importAllFromLibrary = useCallback(() => {
    const libraryFiles = Object.values(state.fileLibrary) as (File & { _s3Url?: string })[];
    if (libraryFiles.length === 0) return;
    const newPanels: PanelData[] = libraryFiles.map((file) => ({
      id: uuidv4(),
      file,
      previewUrl: URL.createObjectURL(file),
      fileName: file.name,
      status: ProcessingStatus.Idle,
      originalImageRef: file._s3Url,
    }));
    dispatch({ type: 'ADD_PANELS', panels: newPanels });
    // Persist each panel in background
    newPanels.forEach((p) => persistNewPanel(p));
  }, [state.fileLibrary, persistNewPanel]);

  // ── Add files from manifest to processing queue ──────────────────────
  const addPanelsFromManifest = useCallback((files: File[]) => {
    const newPanels: PanelData[] = files.map((file) => ({
      id: uuidv4(),
      file,
      previewUrl: URL.createObjectURL(file),
      fileName: file.name,
      status: ProcessingStatus.Idle,
    }));
    dispatch({ type: 'ADD_PANELS', panels: newPanels });
    newPanels.forEach((p) => persistNewPanel(p));
  }, [persistNewPanel]);

  // ── Add files directly to panels (for direct upload) ─────────────────
  const addPanels = useCallback((files: File[]) => {
    const newPanels: PanelData[] = files.map((file) => ({
      id: uuidv4(),
      file,
      previewUrl: URL.createObjectURL(file),
      fileName: file.name,
      status: ProcessingStatus.Idle,
    }));
    dispatch({ type: 'ADD_PANELS', panels: newPanels });
    newPanels.forEach((p) => persistNewPanel(p));
  }, [persistNewPanel]);

  // ── Load pre-constructed panels (for project restore from JSON) ──────
  const loadPanels = useCallback(async (panels: PanelData[], config?: Partial<PanelEditorConfig>) => {
    // Cancel active jobs and clear existing panels
    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    // Clear Firestore data for this project
    if (projectId) {
      await clearPanelEditorData(projectId).catch(console.error);
    }

    dispatch({ type: 'CLEAR_ALL_DATA' });
    if (config) dispatch({ type: 'SET_CONFIG', config });
    dispatch({ type: 'ADD_PANELS', panels });
    panels.forEach((p) => persistNewPanel(p));
  }, [cancelJob, projectId, persistNewPanel]);

  // ── Remove a panel ───────────────────────────────────────────────────
  const removePanel = useCallback((id: string) => {
    const panel = stateRef.current.panels.find((p) => p.id === id);

    // Cancel any active job for this panel
    const jobId = activeJobsRef.current.get(id);
    if (jobId) {
      cancelJob({ jobId }).catch(console.error);
      activeJobsRef.current.delete(id);
    }
    const backgroundJobId = activeBackgroundJobsRef.current.get(id);
    if (backgroundJobId) {
      cancelJob({ jobId: backgroundJobId }).catch(console.error);
      activeBackgroundJobsRef.current.delete(id);
    }
    dispatch({ type: 'REMOVE_PANEL', id });
    // Remove from Firestore
    if (projectId) {
      deleteI2VPanelEditorImage(projectId, id).catch((err) =>
        console.warn(`Failed to delete panel editor image ${id} from S3:`, err)
      );

      const backgroundKey = getProjectScopedS3KeyFromUrl(panel?.backgroundUrl, projectId);
      if (backgroundKey) {
        deleteRawS3Image(projectId, backgroundKey).catch((err) =>
          console.warn(`Failed to delete panel background image ${id} from S3:`, err)
        );
      }

      deletePanelEditorPanel(projectId, id).catch(console.error);
    }
  }, [cancelJob, projectId]);

  // ── Update config ────────────────────────────────────────────────────
  const updateConfig = useCallback((config: Partial<PanelEditorConfig>) => {
    dispatch({ type: 'SET_CONFIG', config });
    // Persist updated config
    if (projectId && sessionIdRef.current) {
      savePanelEditorMeta(projectId, {
        sessionId: sessionIdRef.current,
        targetAspectRatio: config.targetAspectRatio || stateRef.current.config.targetAspectRatio,
        provider,
        totalPanels: stateRef.current.panels.length,
      }).catch(console.error);
    }
  }, [projectId, provider]);

  // ── Process single panel via orchestrator ─────────────────────────────
  const processSinglePanel = useCallback(
    async (id: string, refinementMode: 'default' | 'zoom' | 'expand' = 'default') => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel) return;

      // Panel is being actively submitted — allow the subscription to update its
      // result URL once the job completes (even if it was previously remixed).
      restoredWithResultRef.current.delete(id);

      // Cancel any existing job for this panel
      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try {
          await cancelJob({ jobId: existingJobId });
        } catch {
          // Ignore cancel errors
        }
        activeJobsRef.current.delete(id);
      }

      // Update status to pending
      dispatch({
        type: 'UPDATE_PANEL',
        id,
        updates: { status: ProcessingStatus.Pending, error: undefined },
      });

      try {
        // Lazily fetch the File blob if it wasn't loaded at startup (restored panels skip blob fetch)
        let file = panel.file;
        if (!file) {
          if (!panel.originalImageRef) return;
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.originalImageRef)}`;
          const res = await fetch(proxyUrl);
          if (!res.ok) throw new Error('Failed to fetch panel image');
          const blob = await res.blob();
          file = new File([blob], panel.fileName, { type: blob.type || 'image/jpeg' });
          dispatch({ type: 'UPDATE_PANEL', id, updates: { file } });
        }

        // Compress image to stay within Firestore's ~1MB document size limit
        const imageBase64 = await compressImage(file, 1500, 0.8);

        // Submit job to orchestrator
        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: panel.id,
          fileName: panel.fileName,
          imageBase64,
          mimeType: 'image/jpeg',
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          refinementMode,
          apiKey: customApiKey || undefined,
          provider,
        });

        // Track this job
        console.log('[PanelEditor] processSinglePanel: job submitted, tracking jobId:', response.jobId, 'for panelId:', id);
        activeJobsRef.current.set(id, response.jobId);

        // Status updates will come via Firestore subscription
      } catch (error: unknown) {
        if (!isMountedRef.current) return;

        if (cancelProcessingRef.current) {
          dispatch({
            type: 'UPDATE_PANEL',
            id,
            updates: { status: ProcessingStatus.Idle },
          });
          return;
        }

        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            status: ProcessingStatus.Error,
            error: error instanceof Error ? error.message : 'Processing failed',
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob]
  );

  // ── Extract background plate from a panel ─────────────────────────────
  const extractBackground = useCallback(
    async (id: string) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel) return;

      // Cancel any existing background job for this panel
      const existingJobId = activeBackgroundJobsRef.current.get(id);
      if (existingJobId) {
        try {
          await cancelJob({ jobId: existingJobId });
        } catch {
          // Ignore cancel errors
        }
        activeBackgroundJobsRef.current.delete(id);
      }

      // Set the independent background spinner/status
      dispatch({
        type: 'UPDATE_PANEL',
        id,
        updates: { backgroundStatus: ProcessingStatus.Pending, backgroundError: undefined },
      });

      try {
        // Source image: prefer the generated result, else fall back to the
        // original panel image (mirror processSinglePanel's lazy blob fetch).
        let file: File | undefined;
        if (panel.resultUrl) {
          const proxyUrl = panel.resultUrl.startsWith('data:')
            ? panel.resultUrl
            : `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.resultUrl)}`;
          const res = await fetch(proxyUrl);
          if (!res.ok) throw new Error('Failed to fetch panel result image');
          const blob = await res.blob();
          file = new File([blob], panel.fileName, { type: blob.type || 'image/jpeg' });
        } else {
          file = panel.file;
          if (!file) {
            if (!panel.originalImageRef) return;
            const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.originalImageRef)}`;
            const res = await fetch(proxyUrl);
            if (!res.ok) throw new Error('Failed to fetch panel image');
            const blob = await res.blob();
            file = new File([blob], panel.fileName, { type: blob.type || 'image/jpeg' });
          }
        }

        // Compress image to stay within Firestore's ~1MB document size limit
        const imageBase64 = await compressImage(file, 1500, 0.8);

        // Submit background-extraction job to orchestrator
        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: panel.id,
          fileName: panel.fileName,
          imageBase64,
          mimeType: 'image/jpeg',
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          refinementMode: 'background',
          apiKey: customApiKey || undefined,
          provider,
        });

        // Track this background job in its own lane
        activeBackgroundJobsRef.current.set(id, response.jobId);
      } catch (error: unknown) {
        if (!isMountedRef.current) return;
        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            backgroundStatus: ProcessingStatus.Error,
            backgroundError: error instanceof Error ? error.message : 'Background extraction failed',
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob]
  );

  // ── Process all panels ───────────────────────────────────────────────
  const processAllPanels = useCallback(async () => {
    cancelProcessingRef.current = false;
    dispatch({ type: 'SET_PROCESSING', isProcessing: true });

    const pendingPanels = stateRef.current.panels.filter(
      (p) => p.status === ProcessingStatus.Idle || p.status === ProcessingStatus.Error
    );

    // ModelsLab providers (z_image_turbo, flux2_dev) have strict rate limits
    // (~0.5 req/s) — process sequentially to avoid 429 errors
    const isModelsLab = provider === 'z_image_turbo' || provider === 'flux2_dev';
    const concurrency = isModelsLab ? 1 : 2;
    // ModelsLab rate limit is ~0.5 req/s — wait longer between submissions
    const delayMs = isModelsLab ? 3000 : 500;
    const BATCH_LIMIT = 10;
    const queue = [...pendingPanels].slice(0, BATCH_LIMIT);

    const worker = async () => {
      while (queue.length > 0) {
        if (cancelProcessingRef.current) break;
        const panel = queue.shift();
        if (panel) {
          if (cancelProcessingRef.current) break;
          await processSinglePanel(panel.id);
          // Delay between submissions to avoid overwhelming the backend
          await new Promise((resolve) => setTimeout(resolve, delayMs));
        }
      }
    };

    const workers = Array(concurrency)
      .fill(null)
      .map(() => worker());
    await Promise.all(workers);

    if (cancelProcessingRef.current) {
      // Read current state to avoid resetting panels that already completed
      stateRef.current.panels.forEach((p) => {
        if (p.status === ProcessingStatus.Pending) {
          dispatch({
            type: 'UPDATE_PANEL',
            id: p.id,
            updates: { status: ProcessingStatus.Idle },
          });
        }
      });
    }

    dispatch({ type: 'SET_PROCESSING', isProcessing: false });
    cancelProcessingRef.current = false;
  }, [processSinglePanel, provider]);

  // ── Cancel processing ────────────────────────────────────────────────
  const cancelProcessing = useCallback(async () => {
    cancelProcessingRef.current = true;

    // Cancel all active jobs
    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    activeBackgroundJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();
    activeBackgroundJobsRef.current.clear();

    // Read current state to avoid resetting panels that already completed
    stateRef.current.panels.forEach((p) => {
      if (p.status === ProcessingStatus.Pending) {
        dispatch({
          type: 'UPDATE_PANEL',
          id: p.id,
          updates: { status: ProcessingStatus.Idle },
        });
      }
    });
    dispatch({ type: 'SET_PROCESSING', isProcessing: false });
  }, [cancelJob]);

  // ── Cancel individual panel ──────────────────────────────────────────
  const cancelPanel = useCallback((id: string) => {
    const jobId = activeJobsRef.current.get(id);
    console.log('[PanelEditor] cancelPanel:', { id, jobId, hasJob: !!jobId });
    if (jobId) {
      cancelJob({ jobId }).catch(console.error);
      activeJobsRef.current.delete(id);
    }
    dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Idle } });
  }, [cancelJob]);

  // ── Retry / Refine ───────────────────────────────────────────────────
  const retryPanel = useCallback(
    (id: string) => {
      processSinglePanel(id, 'default');
    },
    [processSinglePanel]
  );

  const refinePanel = useCallback(
    (id: string, mode: 'zoom' | 'expand') => {
      processSinglePanel(id, mode);
    },
    [processSinglePanel]
  );

  // ── Inpaint panel region ─────────────────────────────────────────────
  const inpaintPanel = useCallback(
    async (id: string, maskDataUrl: string, inpaintPrompt: string, strength: number, width: number, height: number) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel) return;

      // Determine the source image URL (prefer result, fall back to original)
      const sourceUrl = panel.resultUrl || panel.originalImageRef;
      if (!sourceUrl) return;

      // Panel is being actively submitted — allow the subscription to update its result URL.
      restoredWithResultRef.current.delete(id);

      // Cancel any existing job for this panel
      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try {
          await cancelJob({ jobId: existingJobId });
        } catch {
          // Ignore cancel errors
        }
        activeJobsRef.current.delete(id);
      }

      dispatch({
        type: 'UPDATE_PANEL',
        id,
        updates: { status: ProcessingStatus.Pending, error: undefined },
      });

      try {
        // Extract mask base64 — backend will upload it to S3 with proper CloudFront URL
        // so ModelsLab can fetch it (frontend bucket may not be publicly accessible)
        const maskBase64 = maskDataUrl.split(',')[1];
        console.log('[PanelEditor] inpaintPanel — panelId:', id);
        console.log('[PanelEditor] inpaintPanel — reference image (sourceUrl):', sourceUrl);
        console.log('[PanelEditor] inpaintPanel — mask base64 length:', maskBase64?.length, '| dimensions:', width, 'x', height);
        console.log('[PanelEditor] inpaintPanel — prompt:', inpaintPrompt, '| strength:', strength);

        // Submit inpaint job (no imageBase64 needed — uses URLs / maskBase64)
        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: panel.id,
          fileName: panel.fileName,
          mimeType: 'image/png',
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          refinementMode: 'inpaint',
          apiKey: customApiKey || undefined,
          provider,
          inpaintPrompt,
          inpaintMaskBase64: maskBase64,
          inpaintSourceUrl: sourceUrl,
          inpaintStrength: strength,
          inpaintWidth: width,
          inpaintHeight: height,
        });

        console.log('[PanelEditor] inpaintPanel: job submitted, tracking jobId:', response.jobId, 'for panelId:', id);
        activeJobsRef.current.set(id, response.jobId);
      } catch (error: unknown) {
        if (!isMountedRef.current) return;
        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            status: ProcessingStatus.Error,
            error: error instanceof Error ? error.message : 'Inpaint failed',
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob]
  );

  // ── Clear all panels ─────────────────────────────────────────────────
  const clearPanels = useCallback(async () => {
    const panelsToDelete = [...stateRef.current.panels];

    // Cancel all active jobs first
    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    dispatch({ type: 'CLEAR_ALL_DATA' });

    // Delete panel editor originals and background plates from S3 (best-effort)
    if (projectId && panelsToDelete.length > 0) {
      await Promise.all(
        panelsToDelete.flatMap((panel) => {
          const deletions: Promise<void>[] = [
            deleteI2VPanelEditorImage(projectId, panel.id).catch((err) =>
              console.warn(`Failed to delete panel editor image ${panel.id} from S3:`, err)
            ),
          ];

          const backgroundKey = getProjectScopedS3KeyFromUrl(panel.backgroundUrl, projectId);
          if (backgroundKey) {
            deletions.push(
              deleteRawS3Image(projectId, backgroundKey).catch((err) =>
                console.warn(`Failed to delete panel background image ${panel.id} from S3:`, err)
              )
            );
          }

          return deletions;
        })
      );
    }

    // Clear Firestore data
    if (projectId) {
      clearPanelEditorData(projectId).catch(console.error);
    }
  }, [cancelJob, projectId]);

  // ── Remix panel result ───────────────────────────────────────────────
  const remixPanel = useCallback(
    async (id: string, remixPrompt: string) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel?.resultUrl) return;

      // Fetch result image as base64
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

      const ratioMap: Partial<Record<AspectRatio, '1:1' | '16:9' | '9:16'>> = {
        [AspectRatio.Square]: '1:1',
        [AspectRatio.Landscape]: '16:9',
        [AspectRatio.Portrait]: '9:16',
      };
      const aspectRatio = ratioMap[stateRef.current.config.targetAspectRatio];

      const response = await fetch('/api/storyboard-editor/remix-image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          originalImage: imageBase64,
          remixPrompt,
          originalContext: '',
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
      const baseResultUrl = panel.resultUrl!.split('?')[0];
      const resultS3Key = new URL(baseResultUrl).pathname.slice(1);
      await overwriteS3Image(projectId, resultS3Key, remixedBase64, 'image/jpeg');
      const versionedUrl = `${baseResultUrl}?v=${Date.now()}`;

      dispatch({ type: 'UPDATE_PANEL', id, updates: { resultUrl: versionedUrl } });
      if (projectId) {
        updatePanelEditorPanelResult(projectId, id, versionedUrl, ProcessingStatus.Success)
          .catch((err) => console.error('Failed to persist remix result:', err));
      }
    },
    [projectId],
  );

  // ── Computed values ──────────────────────────────────────────────────
  const successCount = state.panels.filter(
    (p) => p.status === ProcessingStatus.Success
  ).length;

  const hasResults = successCount > 0;

  return {
    state,
    sessionId,
    provider,
    setProvider,
    isLoadingSplitterPanels,
    isLoadingPanels,
    addFilesToLibrary,
    removeFileFromLibrary,
    clearFileLibrary,
    importFileFromLibrary,
    importAllFromLibrary,
    addPanelsFromManifest,
    addPanels,
    loadPanels,
    removePanel,
    updateConfig,
    processSinglePanel,
    extractBackground,
    processAllPanels,
    cancelProcessing,
    cancelPanel,
    retryPanel,
    refinePanel,
    inpaintPanel,
    remixPanel,
    clearPanels,
    successCount,
    hasResults,
  };
}
