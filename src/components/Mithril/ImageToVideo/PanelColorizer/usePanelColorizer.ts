import { useReducer, useCallback, useRef, useEffect, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import { panelColorizerReducer, initialState } from './reducer';
import {
  PanelData,
  PanelColorizerConfig,
  AspectRatio,
  ProcessingStatus,
  ReferenceImage,
  CharacterPalette,
  CharacterColorEntry,
} from './types';
import { usePanelColorizerOrchestrator, PanelColorizerUpdate } from './usePanelColorizerOrchestrator';
import { useMithril } from '../../MithrilContext';
import { compressImage } from '../ImageToScriptWriter/utils/imageCompression';
import { getMangaPages, getMangaPanels } from '../../services/firestore/imageSplitter';
import {
  getPanelColorizerMeta,
  savePanelColorizerMeta,
  getPanelColorizerPanels,
  savePanelColorizerPanel,
  updatePanelColorizerPanelResult,
  updatePanelColorizerPanelStatus,
  updatePanelColorizerPanelTags,
  deletePanelColorizerPanel,
  clearPanelColorizerData,
} from '../../services/firestore/panelColorizer';
import {
  uploadI2VPanelColorizerImage,
  uploadI2VPanelColorizerRefImage,
  deleteI2VPanelColorizerImage,
  deleteI2VPanelColorizerRefImage,
} from '../../services/s3/images';

interface UsePanelColorizerOptions {
  projectId: string;
  toast?: (opts: { title: string; description?: string; variant?: 'default' | 'destructive' }) => void;
}

// A panel's resultUrl may be an S3 URL or an in-memory data: URI (e.g. after a
// client-side Color Replace, which keeps the data URI to dodge stale CDN cache).
// The backend rejects data: URIs as URLs ("Disallowed URL scheme: 'data'"), so
// route a data URI to the base64 field and an https URL to the url field.
const toUrlOrBase64 = (u?: string): { url?: string; base64?: string } =>
  u && u.startsWith('data:') ? { base64: u.split(',')[1] } : { url: u };

const fileToBase64 = (file: File): Promise<string> => {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = reader.result as string;
      resolve(result.split(',')[1]);
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
};

// Run `worker` over `items` with at most `limit` in flight at once, preserving
// input order in the returned array. Used for the ImageSplitter merge, where a
// large project (400+ panels) would otherwise open hundreds of simultaneous S3
// proxy fetches — swamping the browser's connection queue and spiking memory.
async function mapWithConcurrency<T, R>(
  items: T[],
  limit: number,
  worker: (item: T, index: number) => Promise<R>
): Promise<R[]> {
  const results: R[] = new Array(items.length);
  let next = 0;
  const runners = Array(Math.min(limit, items.length))
    .fill(null)
    .map(async () => {
      while (true) {
        const i = next++;
        if (i >= items.length) return;
        results[i] = await worker(items[i], i);
      }
    });
  await Promise.all(runners);
  return results;
}

export function usePanelColorizer({ projectId, toast }: UsePanelColorizerOptions) {
  const [state, dispatch] = useReducer(panelColorizerReducer, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;
  // Warn-once (per character id) that a tagged character has no palette colors and
  // is therefore silently dropped from the colorize request (colors.length > 0 gate).
  const warnedColorlessTagRef = useRef<Set<string>>(new Set());

  const cancelProcessingRef = useRef(false);
  const isMountedRef = useRef(true);
  const isLoadingRef = useRef(false);

  const [sessionId, setSessionId] = useState<string>('');
  const sessionIdRef = useRef<string>('');

  const { customApiKey } = useMithril();

  const [provider, setProviderInternal] = useState<'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev' | 'flux_klein'>('gemini_flash');

  const setProvider = useCallback((p: 'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev' | 'flux_klein') => {
    setProviderInternal(p);
    if (projectId && sessionIdRef.current) {
      savePanelColorizerMeta(projectId, {
        sessionId: sessionIdRef.current,
        targetAspectRatio: stateRef.current.config.targetAspectRatio,
        provider: p,
        globalPrompt: stateRef.current.globalPrompt,
        referenceImageRefs: stateRef.current.referenceImages.map((r) => r.s3Url).filter(Boolean) as string[],
        totalPanels: stateRef.current.panels.length,
        characterPalettes: stateRef.current.characters.map((c) => ({
          id: c.id,
          name: c.name,
          description: c.description,
          referenceS3Url: c.referenceS3Url,
          referenceMimeType: c.referenceMimeType,
          colors: c.colors.map((e) => ({ role: e.role, hex: e.hex })),
        })),
      }).catch(console.error);
    }
  }, [projectId]);

  const [isLoadingSplitterPanels, setIsLoadingSplitterPanels] = useState(false);
  const [isLoadingPanels, setIsLoadingPanels] = useState(false);

  const activeJobsRef = useRef<Map<string, string>>(new Map());

  // Prevents pending Firestore updates from overwriting a restored result with stale job data
  const restoredWithResultRef = useRef<Set<string>>(new Set());

  // Maps splitter panel s3Url -> characterIds extracted by ImageSplitter; populated on mount
  const splitterCharacterIdsRef = useRef<Map<string, string[]>>(new Map());

  // Cleanup on unmount
  useEffect(() => {
    const activeJobs = activeJobsRef.current;
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      activeJobs.clear();
    };
  }, []);

  // ── Load persisted data from Firestore on mount / projectId change ──
  useEffect(() => {
    if (!projectId) return;
    // Reset state for new project
    dispatch({ type: 'RESET_STATE' });
    activeJobsRef.current.clear();
    restoredWithResultRef.current.clear();
    splitterCharacterIdsRef.current.clear();
    isLoadingRef.current = false;
    setSessionId('');
    sessionIdRef.current = '';

    isLoadingRef.current = true;
    let cancelled = false;

    const load = async () => {
      setIsLoadingPanels(true);
      try {
        const meta = await getPanelColorizerMeta(projectId);
        if (cancelled) return;
        // Restore from meta whenever the doc exists — not only when a sessionId
        // was saved. ImageSplitter's character extraction (saveCharacterRoster)
        // merge-writes characterPalettes BEFORE PanelColorizer is ever opened, so
        // that doc has no sessionId yet. Gating restoration on sessionId here left
        // the character panel empty after extraction.
        const sid: string = meta?.sessionId || uuidv4();

        // Apply cheap synchronous meta first (no network) so config/provider are
        // in place before anything renders.
        if (meta) {
          if (meta.targetAspectRatio) {
            dispatch({ type: 'SET_CONFIG', config: { targetAspectRatio: meta.targetAspectRatio as AspectRatio } });
          }
          if (meta.provider) {
            setProvider(meta.provider as 'gemini' | 'gemini_flash' | 'grok' | 'z_image_turbo' | 'flux2_dev' | 'flux_klein');
          }
          if (meta.globalPrompt) {
            dispatch({ type: 'SET_GLOBAL_PROMPT', prompt: meta.globalPrompt });
          }
        }

        sessionIdRef.current = sid;

        // ── Restore saved panels FIRST so the grid renders immediately. ──
        // Panels need no blob fetch — they render from proxy-URL strings — so
        // they must NOT wait behind the reference/character image downloads.
        const savedPanels = await getPanelColorizerPanels(projectId);
        if (cancelled) return;

        // Always restore saved panels; track their S3 keys to avoid library duplication
        const knownS3Keys = new Set<string>();
        if (savedPanels.length > 0) {
          const panels: PanelData[] = savedPanels
            .filter((saved) => !!saved.originalImageRef)
            .map((saved) => ({
              id: saved.id,
              previewUrl: `/api/mithril/s3/proxy?url=${encodeURIComponent(saved.originalImageRef)}`,
              fileName: saved.fileName,
              status: (saved.status as ProcessingStatus) || ProcessingStatus.Idle,
              resultUrl: saved.resultImageRef,
              error: saved.error,
              timeOfDay: saved.timeOfDay,
              originalImageRef: saved.originalImageRef,
              characterIds: saved.characterIds ?? [],
            }));

          if (panels.length > 0) {
            restoredWithResultRef.current = new Set(
              panels.filter((p) => !!p.resultUrl).map((p) => p.id)
            );
            dispatch({ type: 'ADD_PANELS', panels });
            panels.forEach((p) => { if (p.originalImageRef) knownS3Keys.add(p.originalImageRef); });
          }
        }

        if (!cancelled) setSessionId(sid);

        // The workspace grid is fully determined by the saved panels above — it
        // does NOT depend on the reference/character blob downloads or the
        // ImageSplitter merge that follow. Drop the grid's loading gate now so it
        // renders immediately; the remaining work reports via isLoadingSplitterPanels.
        if (!cancelled) setIsLoadingPanels(false);

        // ── Now hydrate reference images and character palettes in parallel. ──
        // These each fetch blobs through the S3 proxy; running them concurrently
        // (instead of the old sequential loops) means the total wait is one
        // round-trip, not N — and the panel grid is already visible by now.
        if (meta) {
          const refsPromise: Promise<(ReferenceImage | null)[]> = meta.referenceImageRefs?.length
            ? Promise.all(
                meta.referenceImageRefs.map(async (s3Url): Promise<ReferenceImage | null> => {
                  try {
                    const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(s3Url)}`;
                    const res = await fetch(proxyUrl);
                    if (!res.ok) return null;
                    const blob = await res.blob();
                    const mimeType = blob.type || 'image/jpeg';
                    const file = new File([blob], 'reference.jpg', { type: mimeType });
                    const base64 = await fileToBase64(file);
                    const id = s3Url.split('/').pop()?.replace('.webp', '') || uuidv4();
                    return { id, previewUrl: URL.createObjectURL(blob), base64, mimeType, s3Url };
                  } catch {
                    return null;
                  }
                })
              )
            : Promise.resolve([]);

          const charsPromise: Promise<CharacterPalette[]> = meta.characterPalettes?.length
            ? Promise.all(
                meta.characterPalettes.map(async (cp): Promise<CharacterPalette> => {
                  let referenceBase64: string | undefined;
                  // Prefer the clean generated sheet over the raw crop as the color reference.
                  const refSourceUrl = cp.sheetS3Url ?? cp.referenceS3Url;
                  if (refSourceUrl) {
                    try {
                      const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(refSourceUrl)}`;
                      const res = await fetch(proxyUrl);
                      if (res.ok) {
                        const blob = await res.blob();
                        const file = new File([blob], 'char-ref.jpg', { type: blob.type || 'image/jpeg' });
                        referenceBase64 = await fileToBase64(file);
                      }
                    } catch {
                      // Skip if blob fetch fails
                    }
                  }
                  return {
                    id: cp.id,
                    name: cp.name,
                    description: cp.description,
                    referenceS3Url: cp.referenceS3Url,
                    sheetS3Url: cp.sheetS3Url,
                    referenceMimeType: cp.referenceMimeType,
                    referenceBase64,
                    colors: cp.colors.map((e) => ({ id: uuidv4(), role: e.role, hex: e.hex })),
                  };
                })
              )
            : Promise.resolve([]);

          const [refsResolved, restoredCharacters] = await Promise.all([refsPromise, charsPromise]);
          if (!cancelled) {
            const refs = refsResolved.filter((r): r is ReferenceImage => r !== null);
            if (refs.length > 0) {
              dispatch({ type: 'SET_REFERENCE_IMAGES', images: refs });
            }
            if (restoredCharacters.length > 0) {
              dispatch({ type: 'SET_CHARACTERS', characters: restoredCharacters });
            }
          }
        }
        if (cancelled) return;

        // Always merge new splitter output into the file library (dedup by S3 key)
        setIsLoadingSplitterPanels(true);
        try {
          const pages = await getMangaPages(projectId);
          if (pages.length > 0 && !cancelled) {
            const sortedPages = [...pages].sort((a, b) => a.pageIndex - b.pageIndex);

            // Fetch every page's panels concurrently instead of one page at a
            // time. Promise.all preserves array order, so the flattened list is
            // still in page order below.
            const panelsPerPage = await Promise.all(
              sortedPages.map((page) =>
                getMangaPanels(projectId, page.pageIndex).then((panels) => ({
                  page,
                  panels: [...panels].sort((a, b) => a.panelIndex - b.panelIndex),
                }))
              )
            );
            if (cancelled) return;

            // Record character tags for every panel, then collect only the new
            // panels (not already in the workspace) that need a blob download.
            const toFetch: { pageIndex: number; panelIndex: number; imageRef: string }[] = [];
            for (const { page, panels } of panelsPerPage) {
              for (const panel of panels) {
                if (!panel.imageRef) continue;
                // Always record character tags so importFromLibrary and existing-panel hydration can use them
                if (panel.characterIds && panel.characterIds.length > 0) {
                  splitterCharacterIdsRef.current.set(panel.imageRef, panel.characterIds);
                }
                if (knownS3Keys.has(panel.imageRef)) continue;
                toFetch.push({ pageIndex: page.pageIndex, panelIndex: panel.panelIndex, imageRef: panel.imageRef });
              }
            }

            // Download new panel blobs in bounded batches (order preserved).
            // Failed fetches resolve to null and are dropped.
            const fetched = await mapWithConcurrency(
              toFetch,
              8,
              async ({ pageIndex, panelIndex, imageRef }): Promise<File | null> => {
                if (cancelled) return null;
                try {
                  const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(imageRef)}`;
                  const res = await fetch(proxyUrl);
                  if (!res.ok) return null;
                  const blob = await res.blob();
                  const mimeType = blob.type || 'image/jpeg';
                  const ext = mimeType.split('/')[1] || 'jpg';
                  const fileName = `page${pageIndex + 1}_panel${panelIndex + 1}.${ext}`;
                  const file = new File([blob], fileName, { type: mimeType });
                  (file as File & { _s3Url?: string })._s3Url = imageRef;
                  return file;
                } catch {
                  // Skip panels that fail to load
                  return null;
                }
              }
            );
            if (cancelled) return;
            const files = fetched.filter((f): f is File => f !== null);

            if (files.length > 0 && !cancelled) {
              dispatch({ type: 'ADD_FILES_TO_LIBRARY', files });
            }
            // Backfill characterIds on already-imported panels that were tagged after import
            if (!cancelled && splitterCharacterIdsRef.current.size > 0) {
              const panelsToTag = stateRef.current.panels.filter(
                (p) =>
                  p.originalImageRef &&
                  splitterCharacterIdsRef.current.has(p.originalImageRef) &&
                  (!p.characterIds || p.characterIds.length === 0)
              );
              for (const p of panelsToTag) {
                if (cancelled) break;
                const cids = splitterCharacterIdsRef.current.get(p.originalImageRef!)!;
                dispatch({ type: 'UPDATE_PANEL', id: p.id, updates: { characterIds: cids } });
                updatePanelColorizerPanelTags(projectId, p.id, cids).catch(console.error);
              }
            }
          }
        } catch {
          // Silently skip if no ImageSplitter data
        } finally {
          if (!cancelled) setIsLoadingSplitterPanels(false);
        }
      } catch {
        if (cancelled) return;
        const sid = uuidv4();
        sessionIdRef.current = sid;
        setSessionId(sid);
      } finally {
        isLoadingRef.current = false;
        if (!cancelled) setIsLoadingPanels(false);
      }
    };

    load();
    return () => { cancelled = true; };
  }, [projectId, setProvider]);

  // ── Persist meta to Firestore ────────────────────────────────────────
  const persistMeta = useCallback(
    (overrides?: {
      globalPrompt?: string;
      referenceImageRefs?: string[];
      characterPalettes?: { id: string; name: string; description?: string; referenceS3Url?: string; sheetS3Url?: string; referenceMimeType?: string; colors: { role: string; hex: string }[] }[];
    }) => {
      if (!projectId || !sessionIdRef.current) return;
      savePanelColorizerMeta(projectId, {
        sessionId: sessionIdRef.current,
        targetAspectRatio: stateRef.current.config.targetAspectRatio,
        provider,
        globalPrompt: overrides?.globalPrompt ?? stateRef.current.globalPrompt,
        referenceImageRefs: overrides?.referenceImageRefs ??
          stateRef.current.referenceImages.map((r) => r.s3Url).filter(Boolean) as string[],
        totalPanels: stateRef.current.panels.length,
        characterPalettes: overrides?.characterPalettes ??
          stateRef.current.characters.map((c) => ({
            id: c.id,
            name: c.name,
            description: c.description,
            referenceS3Url: c.referenceS3Url,
            sheetS3Url: c.sheetS3Url,
            referenceMimeType: c.referenceMimeType,
            colors: c.colors.map((e) => ({ role: e.role, hex: e.hex })),
          })),
      }).catch(console.error);
    },
    [projectId, provider]
  );

  // ── Persist a new panel to S3 + Firestore ───────────────────────────
  const persistNewPanel = useCallback(async (panel: PanelData) => {
    if (!projectId) return;
    try {
      let originalImageRef = panel.originalImageRef;
      if (!originalImageRef) {
        if (!panel.file) return;
        const base64 = await compressImage(panel.file, 1500, 0.8);
        originalImageRef = await uploadI2VPanelColorizerImage(projectId, panel.id, base64, 'image/jpeg');
        dispatch({ type: 'UPDATE_PANEL', id: panel.id, updates: { originalImageRef } });
      }
      await savePanelColorizerPanel(projectId, panel.id, {
        panelIndex: stateRef.current.panels.findIndex((p) => p.id === panel.id),
        fileName: panel.fileName,
        originalImageRef,
        status: panel.status,
        characterIds: panel.characterIds ?? [],
      });
      persistMeta();
    } catch (err) {
      console.error('Failed to persist panel:', err);
    }
  }, [projectId, persistMeta]);

  // ── Handle panel updates from Firestore ─────────────────────────────
  const handlePanelUpdate = useCallback((update: PanelColorizerUpdate) => {
    if (!isMountedRef.current) return;

    const trackedJobId = activeJobsRef.current.get(update.panelId);
    if (!trackedJobId || trackedJobId !== update.jobId) return;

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

    // Persist result on terminal states
    if (update.status === 'completed' && update.imageUrl && projectId) {
      updatePanelColorizerPanelResult(projectId, update.panelId, update.imageUrl, ProcessingStatus.Success)
        .catch((err) => console.error('Failed to persist panel result:', err));
    } else if ((update.status === 'failed' || update.status === 'cancelled') && projectId) {
      updatePanelColorizerPanelStatus(projectId, update.panelId, ProcessingStatus.Error, update.error)
        .catch((err) => console.error('Failed to persist panel status:', err));
    }

    if (update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled') {
      activeJobsRef.current.delete(update.panelId);
    }
  }, [projectId]);

  const { submitJob, cancelJob, pendingUpdates, clearPendingUpdates } = usePanelColorizerOrchestrator({
    sessionId: sessionId || null,
    onPanelUpdate: handlePanelUpdate,
    enabled: !!sessionId,
  });

  // Apply pending updates from initial Firestore snapshot
  useEffect(() => {
    if (pendingUpdates.length === 0) return;
    pendingUpdates.forEach((update) => {
      const isTerminal = update.status === 'completed' || update.status === 'failed' || update.status === 'cancelled';
      if (!isTerminal) {
        activeJobsRef.current.set(update.panelId, update.jobId);
      }
      if (update.status === 'completed' && restoredWithResultRef.current.has(update.panelId)) {
        return;
      }
      handlePanelUpdate(update);
    });
    clearPendingUpdates();
  }, [pendingUpdates, handlePanelUpdate, clearPendingUpdates]);

  // ── Add files to library ─────────────────────────────────────────────
  const addFilesToLibrary = useCallback((files: File[]) => {
    dispatch({ type: 'ADD_FILES_TO_LIBRARY', files });
  }, []);

  // ── Import from library ──────────────────────────────────────────────
  // Imports library files into the workspace, skipping any already-imported
  // panel (deduped by S3 key, or filename as fallback). Pass a list of file
  // names to import a subset; omit it to import everything.
  const importFromLibrary = useCallback((fileNames?: string[]) => {
    const existingS3Keys = new Set(
      stateRef.current.panels.map((p) => p.originalImageRef).filter(Boolean) as string[]
    );
    const existingFileNames = new Set(stateRef.current.panels.map((p) => p.fileName));
    const nameFilter = fileNames ? new Set(fileNames) : null;
    const libraryFiles = (Object.values(stateRef.current.fileLibrary) as (File & { _s3Url?: string })[])
      .filter((file) => {
        if (nameFilter && !nameFilter.has(file.name)) return false;
        if (file._s3Url) return !existingS3Keys.has(file._s3Url);
        return !existingFileNames.has(file.name);
      });
    if (libraryFiles.length === 0) return;
    const newPanels: PanelData[] = libraryFiles.map((file) => {
      const s3Url = file._s3Url;
      const characterIds = s3Url ? splitterCharacterIdsRef.current.get(s3Url) : undefined;
      return {
        id: uuidv4(),
        file,
        previewUrl: URL.createObjectURL(file),
        fileName: file.name,
        status: ProcessingStatus.Idle,
        originalImageRef: s3Url,
        ...(characterIds ? { characterIds } : {}),
      };
    });
    dispatch({ type: 'ADD_PANELS', panels: newPanels });
    newPanels.forEach((p) => persistNewPanel(p));
  }, [persistNewPanel]);

  const importAllFromLibrary = useCallback(() => importFromLibrary(), [importFromLibrary]);

  // ── Add panels directly ──────────────────────────────────────────────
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

  // ── Add reference images ─────────────────────────────────────────────
  const addReferenceImages = useCallback(async (files: File[]) => {
    const refs: ReferenceImage[] = [];
    for (const file of files) {
      const base64 = await fileToBase64(file);
      const id = uuidv4();
      let s3Url: string | undefined;
      try {
        s3Url = await uploadI2VPanelColorizerRefImage(projectId, id, base64, file.type || 'image/png');
      } catch (err) {
        console.error('Failed to upload reference image to S3:', err);
      }
      refs.push({
        id,
        file,
        previewUrl: URL.createObjectURL(file),
        base64,
        mimeType: file.type || 'image/png',
        s3Url,
      });
    }
    dispatch({ type: 'ADD_REFERENCE_IMAGES', images: refs });
    // Persist updated ref list to meta
    const updatedRefs = [
      ...stateRef.current.referenceImages.map((r) => r.s3Url).filter(Boolean) as string[],
      ...refs.map((r) => r.s3Url).filter(Boolean) as string[],
    ];
    persistMeta({ referenceImageRefs: updatedRefs });
  }, [projectId, persistMeta]);

  // ── Remove a reference image ─────────────────────────────────────────
  const removeReferenceImage = useCallback((id: string) => {
    const ref = stateRef.current.referenceImages.find((r) => r.id === id);
    dispatch({ type: 'REMOVE_REFERENCE_IMAGE', id });
    if (ref?.s3Url) {
      deleteI2VPanelColorizerRefImage(projectId, id).catch(console.error);
    }
    const updatedRefs = stateRef.current.referenceImages
      .filter((r) => r.id !== id)
      .map((r) => r.s3Url)
      .filter(Boolean) as string[];
    persistMeta({ referenceImageRefs: updatedRefs });
  }, [projectId, persistMeta]);

  // ── Character palette helpers ─────────────────────────────────────────

  const persistCharacters = useCallback((characters: CharacterPalette[]) => {
    if (!projectId || !sessionIdRef.current) return;
    persistMeta({
      characterPalettes: characters.map((c) => ({
        id: c.id,
        name: c.name,
        description: c.description,
        referenceS3Url: c.referenceS3Url,
        referenceMimeType: c.referenceMimeType,
        colors: c.colors.map((e) => ({ role: e.role, hex: e.hex })),
      })),
    });
  }, [projectId, persistMeta]);

  const addCharacter = useCallback((name: string, description?: string) => {
    const character: CharacterPalette = {
      id: uuidv4(),
      name,
      description,
      colors: [],
    };
    dispatch({ type: 'ADD_CHARACTER', character });
    persistCharacters([...stateRef.current.characters, character]);
  }, [persistCharacters]);

  const removeCharacter = useCallback(async (id: string) => {
    const character = stateRef.current.characters.find((c) => c.id === id);
    if (character?.referenceS3Url) {
      deleteI2VPanelColorizerRefImage(projectId, `char-${id}`).catch(console.error);
    }
    dispatch({ type: 'REMOVE_CHARACTER', id });
    persistCharacters(stateRef.current.characters.filter((c) => c.id !== id));

    // Prune the dead character id from every panel that referenced it, so a
    // deleted character can never leave a panel tagged with a stale id (which
    // would otherwise narrow the cast to a wrong/empty set).
    const affected = stateRef.current.panels.filter((p) => (p.characterIds ?? []).includes(id));
    affected.forEach((p) => {
      const next = (p.characterIds ?? []).filter((cid) => cid !== id);
      dispatch({ type: 'SET_PANEL_CHARACTERS', id: p.id, characterIds: next });
      if (projectId) {
        updatePanelColorizerPanelTags(projectId, p.id, next).catch(console.error);
      }
    });
  }, [projectId, persistCharacters]);

  const updateCharacter = useCallback((id: string, patch: Partial<Pick<CharacterPalette, 'name' | 'description'>>) => {
    dispatch({ type: 'UPDATE_CHARACTER', id, patch });
    const updated = stateRef.current.characters.map((c) => c.id === id ? { ...c, ...patch } : c);
    persistCharacters(updated);
  }, [persistCharacters]);

  const setCharacterReference = useCallback(async (id: string, file: File) => {
    const base64 = await fileToBase64(file);
    const mimeType = file.type || 'image/jpeg';
    let referenceS3Url: string | undefined;
    try {
      referenceS3Url = await uploadI2VPanelColorizerRefImage(projectId, `char-${id}`, base64, mimeType);
    } catch (err) {
      console.error('Failed to upload character reference to S3:', err);
    }
    const patch: Partial<CharacterPalette> = {
      referenceBase64: base64,
      referenceMimeType: mimeType,
      referenceS3Url,
    };
    dispatch({ type: 'UPDATE_CHARACTER', id, patch });
    const updated = stateRef.current.characters.map((c) => c.id === id ? { ...c, ...patch } : c);
    persistCharacters(updated);
  }, [projectId, persistCharacters]);

  const removeCharacterReference = useCallback(async (id: string) => {
    const character = stateRef.current.characters.find((c) => c.id === id);
    if (character?.referenceS3Url) {
      deleteI2VPanelColorizerRefImage(projectId, `char-${id}`).catch(console.error);
    }
    const patch: Partial<CharacterPalette> = {
      referenceBase64: undefined,
      referenceMimeType: undefined,
      referenceS3Url: undefined,
    };
    dispatch({ type: 'UPDATE_CHARACTER', id, patch });
    const updated = stateRef.current.characters.map((c) => c.id === id ? { ...c, ...patch } : c);
    persistCharacters(updated);
  }, [projectId, persistCharacters]);

  const addCharacterColor = useCallback((characterId: string, role: string, hex: string) => {
    const color: CharacterColorEntry = { id: uuidv4(), role, hex };
    dispatch({ type: 'ADD_CHARACTER_COLOR', characterId, color });
    const updated = stateRef.current.characters.map((c) =>
      c.id === characterId ? { ...c, colors: [...c.colors, color] } : c
    );
    persistCharacters(updated);
  }, [persistCharacters]);

  const updateCharacterColor = useCallback((characterId: string, colorId: string, patch: Partial<Pick<CharacterColorEntry, 'role' | 'hex'>>) => {
    dispatch({ type: 'UPDATE_CHARACTER_COLOR', characterId, colorId, patch });
    const updated = stateRef.current.characters.map((c) =>
      c.id === characterId
        ? { ...c, colors: c.colors.map((e) => e.id === colorId ? { ...e, ...patch } : e) }
        : c
    );
    persistCharacters(updated);
  }, [persistCharacters]);

  const removeCharacterColor = useCallback((characterId: string, colorId: string) => {
    dispatch({ type: 'REMOVE_CHARACTER_COLOR', characterId, colorId });
    const updated = stateRef.current.characters.map((c) =>
      c.id === characterId ? { ...c, colors: c.colors.filter((e) => e.id !== colorId) } : c
    );
    persistCharacters(updated);
  }, [persistCharacters]);

  // ── Set global prompt ────────────────────────────────────────────────
  const setGlobalPrompt = useCallback((prompt: string) => {
    dispatch({ type: 'SET_GLOBAL_PROMPT', prompt });
    persistMeta({ globalPrompt: prompt });
  }, [persistMeta]);

  // ── Remove a panel ───────────────────────────────────────────────────
  const removePanel = useCallback((id: string) => {
    const jobId = activeJobsRef.current.get(id);
    if (jobId) {
      cancelJob({ jobId }).catch(console.error);
      activeJobsRef.current.delete(id);
    }
    dispatch({ type: 'REMOVE_PANEL', id });
    if (projectId) {
      deletePanelColorizerPanel(projectId, id).catch(console.error);
      deleteI2VPanelColorizerImage(projectId, id).catch(console.error);
    }
  }, [cancelJob, projectId]);

  // ── Tag a panel with a subset of characters (opt-in cast filter) ─────
  const tagPanel = useCallback((id: string, characterIds: string[]) => {
    dispatch({ type: 'SET_PANEL_CHARACTERS', id, characterIds });
    if (projectId) {
      updatePanelColorizerPanelTags(projectId, id, characterIds).catch(console.error);
    }
  }, [projectId]);

  // ── Bulk-tag many panels with the SAME cast (batch tagging) ──────────
  const tagPanels = useCallback((ids: string[], characterIds: string[]) => {
    if (ids.length === 0) return;
    dispatch({ type: 'SET_PANELS_CHARACTERS', ids, characterIds });
    if (projectId) {
      ids.forEach((id) =>
        updatePanelColorizerPanelTags(projectId, id, characterIds).catch(console.error)
      );
    }
  }, [projectId]);

  // ── Update config ────────────────────────────────────────────────────
  const updateConfig = useCallback((config: Partial<PanelColorizerConfig>) => {
    dispatch({ type: 'SET_CONFIG', config });
    persistMeta();
  }, [persistMeta]);

  // Ensure a panel's source image is available as an S3 URL. Reuses an already
  // persisted original; otherwise compresses + uploads the given file once and
  // caches the resulting URL on the panel. Sending a URL (rather than inline
  // base64) keeps the colorizer submit body under Vercel's 4.5 MB limit.
  const ensurePanelImageUrl = useCallback(async (panel: PanelData, file: File): Promise<string> => {
    if (panel.originalImageRef) return panel.originalImageRef;
    const base64 = await compressImage(file, 1500, 0.8);
    const url = await uploadI2VPanelColorizerImage(projectId, panel.id, base64, 'image/jpeg');
    dispatch({ type: 'UPDATE_PANEL', id: panel.id, updates: { originalImageRef: url } });
    return url;
  }, [projectId]);

  const waitForPanelCompletion = useCallback(async (id: string): Promise<void> => {
    while (isMountedRef.current && !cancelProcessingRef.current) {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel) return;
      if (panel.status === ProcessingStatus.Success || panel.status === ProcessingStatus.Error) {
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
  }, []);

  // ── Process single panel via orchestrator ────────────────────────────
  const processSinglePanel = useCallback(
    async (id: string, waitForCompletion = false) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel) return;

      restoredWithResultRef.current.delete(id);

      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try { await cancelJob({ jobId: existingJobId }); } catch { /* ignore */ }
        activeJobsRef.current.delete(id);
      }

      dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Pending, error: undefined } });

      try {
        // Lazily fetch blob for restored panels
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

        // Upload the panel to S3 and send a URL (not inline base64) so the
        // request body stays well under Vercel's 4.5 MB limit. Reuse an
        // already-persisted original when available.
        const imageUrl = await ensurePanelImageUrl(panel, file);

        // References already live in S3 (s3Url) — send URLs, fall back to base64.
        const referenceImages = stateRef.current.referenceImages.map((ref) => ({
          url: ref.s3Url,
          base64: ref.s3Url ? undefined : ref.base64,
          mimeType: ref.mimeType,
        }));

        // Cascade: find the nearest preceding completed panel's result. Its
        // resultUrl is usually an S3 URL, but a Color-Replaced panel keeps an
        // in-memory data: URI — route that to base64 so the backend accepts it.
        const panels = stateRef.current.panels;
        const panelIndex = panels.findIndex((p) => p.id === id);
        const cascadePanel = panels
          .slice(0, panelIndex)
          .reverse()
          .find((p) => p.status === ProcessingStatus.Success && p.resultUrl);

        const { url: cascadeImageUrl, base64: cascadeImageBase64 } = toUrlOrBase64(cascadePanel?.resultUrl);

        // Assemble user characters (exclude characters with zero colors).
        // Opt-in per-panel filter: an untagged panel sends the full cast (legacy
        // behavior); a tagged panel narrows the cast to only its tagged ids.
        const tagged = panel.characterIds ?? [];

        // Guard: tagged characters with no palette colors are dropped by the
        // colors.length gate below — the tag (and its sheet) then does nothing.
        // Warn once per character so the user knows to suggest/set a palette.
        if (tagged.length > 0 && toast) {
          const colorlessTagged = stateRef.current.characters.filter(
            (c) => tagged.includes(c.id) && c.colors.length === 0 && !warnedColorlessTagRef.current.has(c.id)
          );
          for (const c of colorlessTagged) warnedColorlessTagRef.current.add(c.id);
          if (colorlessTagged.length > 0) {
            toast({
              variant: 'destructive',
              title: 'Tagged character has no colors',
              description: `${colorlessTagged
                .map((c) => c.name)
                .join(', ')} — run Suggest Palette (or set colors) in Character Designer, else the tag and sheet are ignored.`,
            });
          }
        }

        // Reference images (sheet/crop) are perspective-fragile and can be redrawn
        // into the output. Send them ONLY when explicitly opted in AND the panel is
        // multi-character (needs a visual to disambiguate). A solo-character panel
        // (exactly one tag) has no ambiguity, so skip the image and rely on the
        // view-invariant hex palette + swatch. Default: no reference image at all.
        const includeRefImage =
          !!stateRef.current.config.includeCharacterReferenceImages && tagged.length !== 1;

        const userCharacters = stateRef.current.characters
          .filter((c) => c.colors.length > 0)
          .filter((c) => tagged.length === 0 || tagged.includes(c.id))
          .map((c) => {
            // Prefer the clean generated sheet over the raw crop as the color reference.
            const refUrl = includeRefImage ? (c.sheetS3Url ?? c.referenceS3Url) : undefined;
            return {
              name: c.name,
              description: c.description ?? '',
              referenceUrl: refUrl,
              referenceBase64: refUrl ? undefined : (includeRefImage ? c.referenceBase64 : undefined),
              referenceMimeType: c.referenceMimeType ?? 'image/jpeg',
              colors: c.colors.map((e) => ({ role: e.role, hex: e.hex })),
            };
          });

        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: panel.id,
          fileName: panel.fileName,
          imageUrl,
          mimeType: 'image/jpeg',
          referenceImages,
          globalPrompt: stateRef.current.globalPrompt,
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          apiKey: customApiKey || undefined,
          provider,
          cascadeImageUrl,
          cascadeImageBase64,
          userCharacters,
        });

        activeJobsRef.current.set(id, response.jobId);
        if (waitForCompletion) {
          await waitForPanelCompletion(id);
        }
      } catch (error: unknown) {
        if (!isMountedRef.current) return;

        if (cancelProcessingRef.current) {
          dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Idle } });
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
    [projectId, customApiKey, provider, submitJob, cancelJob, ensurePanelImageUrl, waitForPanelCompletion]
  );

  // ── Process all panels ───────────────────────────────────────────────
  const processAllPanels = useCallback(async () => {
    cancelProcessingRef.current = false;
    dispatch({ type: 'SET_PROCESSING', isProcessing: true });

    const pendingPanels = stateRef.current.panels.filter(
      (p) => p.status === ProcessingStatus.Idle || p.status === ProcessingStatus.Error
    );

    const concurrency = 1;
    const queue = [...pendingPanels];

    const worker = async () => {
      while (queue.length > 0) {
        if (cancelProcessingRef.current) break;
        const panel = queue.shift();
        if (panel) {
          if (cancelProcessingRef.current) break;
          await processSinglePanel(panel.id, true);
          await new Promise((resolve) => setTimeout(resolve, 500));
        }
      }
    };

    const workers = Array(concurrency).fill(null).map(() => worker());
    await Promise.all(workers);

    if (cancelProcessingRef.current) {
      stateRef.current.panels.forEach((p) => {
        if (p.status === ProcessingStatus.Pending) {
          dispatch({ type: 'UPDATE_PANEL', id: p.id, updates: { status: ProcessingStatus.Idle } });
        }
      });
    }

    dispatch({ type: 'SET_PROCESSING', isProcessing: false });
    cancelProcessingRef.current = false;
  }, [processSinglePanel]);

  // ── Cancel processing ────────────────────────────────────────────────
  const cancelProcessing = useCallback(async () => {
    cancelProcessingRef.current = true;

    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    stateRef.current.panels.forEach((p) => {
      if (p.status === ProcessingStatus.Pending) {
        dispatch({ type: 'UPDATE_PANEL', id: p.id, updates: { status: ProcessingStatus.Idle } });
      }
    });
    dispatch({ type: 'SET_PROCESSING', isProcessing: false });
  }, [cancelJob]);

  // ── Retry a single panel ─────────────────────────────────────────────
  const retryPanel = useCallback((id: string) => { processSinglePanel(id); }, [processSinglePanel]);

  // ── Helper: fetch an image URL and return compressed base64 ──────────

  // ── Remix panel ──────────────────────────────────────────────────────
  const remixPanel = useCallback(
    async (id: string, remixPrompt: string) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel?.resultUrl) return;

      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try { await cancelJob({ jobId: existingJobId }); } catch { /* ignore */ }
        activeJobsRef.current.delete(id);
      }

      restoredWithResultRef.current.delete(id);
      dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Pending, error: undefined } });

      try {
        const src = toUrlOrBase64(panel.resultUrl);
        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: id,
          fileName: panel.fileName,
          imageUrl: src.url,
          imageBase64: src.base64,
          mimeType: 'image/jpeg',
          referenceImages: [],
          globalPrompt: remixPrompt,
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          apiKey: customApiKey || undefined,
          provider,
          mode: 'remix',
        });

        activeJobsRef.current.set(id, response.jobId);
      } catch (error: unknown) {
        if (!isMountedRef.current) return;
        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            status: ProcessingStatus.Error,
            error: error instanceof Error ? error.message : 'Remix failed',
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob]
  );

  // ── Cleanup panel (remove text/bubbles) ─────────────────────────────
  const cleanupPanel = useCallback(
    async (id: string) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel?.resultUrl) return;

      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try { await cancelJob({ jobId: existingJobId }); } catch { /* ignore */ }
        activeJobsRef.current.delete(id);
      }

      restoredWithResultRef.current.delete(id);
      dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Pending, error: undefined } });

      try {
        const src = toUrlOrBase64(panel.resultUrl);
        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: id,
          fileName: panel.fileName,
          imageUrl: src.url,
          imageBase64: src.base64,
          mimeType: 'image/jpeg',
          referenceImages: [],
          globalPrompt: '',
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          apiKey: customApiKey || undefined,
          provider,
          mode: 'cleanup',
        });

        activeJobsRef.current.set(id, response.jobId);
      } catch (error: unknown) {
        if (!isMountedRef.current) return;
        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            status: ProcessingStatus.Error,
            error: error instanceof Error ? error.message : 'Cleanup failed',
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob]
  );

  // ── Cleanup all panels ───────────────────────────────────────────────
  const cleanupAllPanels = useCallback(async () => {
    cancelProcessingRef.current = false;
    dispatch({ type: 'SET_PROCESSING', isProcessing: true });

    const readyPanels = stateRef.current.panels.filter(
      (p) => p.status === ProcessingStatus.Success && p.resultUrl
    );

    const concurrency = 2;
    const queue = [...readyPanels];

    const worker = async () => {
      while (queue.length > 0) {
        if (cancelProcessingRef.current) break;
        const panel = queue.shift();
        if (panel) {
          if (cancelProcessingRef.current) break;
          await cleanupPanel(panel.id);
          await new Promise((resolve) => setTimeout(resolve, 500));
        }
      }
    };

    const workers = Array(concurrency).fill(null).map(() => worker());
    await Promise.all(workers);

    if (cancelProcessingRef.current) {
      stateRef.current.panels.forEach((p) => {
        if (p.status === ProcessingStatus.Pending) {
          dispatch({ type: 'UPDATE_PANEL', id: p.id, updates: { status: ProcessingStatus.Success } });
        }
      });
    }

    dispatch({ type: 'SET_PROCESSING', isProcessing: false });
    cancelProcessingRef.current = false;
  }, [cleanupPanel]);

  // ── Convert time of day ──────────────────────────────────────────────
  const convertTimeOfDay = useCallback(
    async (id: string, time: string) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel?.resultUrl) return;

      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try { await cancelJob({ jobId: existingJobId }); } catch { /* ignore */ }
        activeJobsRef.current.delete(id);
      }

      restoredWithResultRef.current.delete(id);
      dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Pending, error: undefined, timeOfDay: time } });

      try {
        // Lazily fetch original blob for restored panels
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

        const imageUrl = await ensurePanelImageUrl(panel, file);

        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: id,
          fileName: panel.fileName,
          imageUrl,
          mimeType: 'image/jpeg',
          referenceImages: [{ url: panel.resultUrl, mimeType: 'image/jpeg' }],
          globalPrompt: `Change the time of day to ${time}. Maintain the character colors from the reference image exactly.`,
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          apiKey: customApiKey || undefined,
          provider,
          timeOfDay: time,
        });

        activeJobsRef.current.set(id, response.jobId);
      } catch (error: unknown) {
        if (!isMountedRef.current) return;
        dispatch({
          type: 'UPDATE_PANEL',
          id,
          updates: {
            status: ProcessingStatus.Error,
            error: error instanceof Error ? error.message : 'Time conversion failed',
            timeOfDay: undefined,
          },
        });
      }
    },
    [projectId, customApiKey, provider, submitJob, cancelJob, ensurePanelImageUrl]
  );

  // ── Inpaint panel ────────────────────────────────────────────────────
  const inpaintPanel = useCallback(
    async (id: string, maskDataUrl: string, prompt: string, strength: number, width: number, height: number) => {
      const panel = stateRef.current.panels.find((p) => p.id === id);
      if (!panel?.resultUrl) return;

      const existingJobId = activeJobsRef.current.get(id);
      if (existingJobId) {
        try { await cancelJob({ jobId: existingJobId }); } catch { /* ignore */ }
        activeJobsRef.current.delete(id);
      }

      restoredWithResultRef.current.delete(id);
      dispatch({ type: 'UPDATE_PANEL', id, updates: { status: ProcessingStatus.Pending, error: undefined } });

      try {
        const maskBase64 = maskDataUrl.split(',')[1];

        const response = await submitJob({
          projectId,
          sessionId: sessionIdRef.current,
          panelId: id,
          fileName: panel.fileName,
          imageBase64: '',
          mimeType: 'image/jpeg',
          referenceImages: [],
          globalPrompt: prompt,
          targetAspectRatio: stateRef.current.config.targetAspectRatio,
          apiKey: customApiKey || undefined,
          provider,
          mode: 'inpaint',
          inpaintMaskBase64: maskBase64,
          inpaintPrompt: prompt,
          inpaintStrength: strength,
          inpaintWidth: width,
          inpaintHeight: height,
          inpaintSourceUrl: panel.resultUrl,
        });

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

  // ── Color-replace: apply a locally-edited PNG back to the panel ──────
  const colorReplacePanel = useCallback(
    async (id: string, dataUrl: string) => {
      if (!projectId) return;

      // Immediate optimistic update with the data URL
      dispatch({ type: 'UPDATE_PANEL', id, updates: { resultUrl: dataUrl } });

      try {
        // Strip the data URL prefix to get raw base64
        const base64 = dataUrl.split(',')[1];

        // Upload to S3 using the same helper as other panel results
        const s3Url = await uploadI2VPanelColorizerImage(projectId, id, base64, 'image/png');

        // Keep the data URL in memory so subsequent opens always load the latest
        // local edit (avoids stale CloudFront cache on the same deterministic S3 key).
        // Persist the S3 URL to Firestore for recovery on reload.
        await updatePanelColorizerPanelResult(projectId, id, s3Url, ProcessingStatus.Success);
      } catch (err) {
        console.error('colorReplacePanel: failed to upload or persist', err);
        // Leave the optimistic data URL in place — user can save via ZIP
      }
    },
    [projectId]
  );

  // ── Clear all panels ─────────────────────────────────────────────────
  const clearPanels = useCallback(async () => {
    const panelsToDelete = [...stateRef.current.panels];

    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach((jobId) => {
      cancelPromises.push(cancelJob({ jobId }).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();

    dispatch({ type: 'CLEAR_PANELS' });

    if (projectId && panelsToDelete.length > 0) {
      await Promise.all(
        panelsToDelete.map((panel) =>
          deleteI2VPanelColorizerImage(projectId, panel.id).catch((err) =>
            console.warn(`Failed to delete colorizer image ${panel.id}:`, err)
          )
        )
      );
      clearPanelColorizerData(projectId).catch(console.error);
    }
  }, [cancelJob, projectId]);

  const successCount = state.panels.filter((p) => p.status === ProcessingStatus.Success).length;
  const hasResults = successCount > 0;

  return {
    state,
    sessionId,
    isLoadingSplitterPanels,
    isLoadingPanels,
    addFilesToLibrary,
    importAllFromLibrary,
    importFromLibrary,
    addPanels,
    addReferenceImages,
    removeReferenceImage,
    addCharacter,
    removeCharacter,
    updateCharacter,
    setCharacterReference,
    removeCharacterReference,
    addCharacterColor,
    updateCharacterColor,
    removeCharacterColor,
    setGlobalPrompt,
    removePanel,
    tagPanel,
    tagPanels,
    updateConfig,
    processSinglePanel,
    processAllPanels,
    cancelProcessing,
    retryPanel,
    remixPanel,
    inpaintPanel,
    cleanupPanel,
    cleanupAllPanels,
    convertTimeOfDay,
    colorReplacePanel,
    clearPanels,
    provider,
    setProvider,
    successCount,
    hasResults,
  };
}
