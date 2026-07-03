"use client";

import { useReducer, useCallback, useEffect, useRef, useState } from 'react';
import JSZip from 'jszip';
import * as pdfjsLib from 'pdfjs-dist';
import { useToast } from '@/hooks/use-toast';
import { useMithril } from '../../MithrilContext';
import { imageSplitterReducer, initialState } from './reducer';
import { analyzeBatchQuality } from './triage';
import type { ImageSplitterState, MangaPage, MangaPanel, ReadingDirection, ProcessingStatus } from './types';
import {
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
  clearImageSplitter,
  resetImageSplitterAnalysis,
  resetMangaPageAnalysis,
  replaceMangaPanels,
  deleteMangaPage,
  saveMangaPage,
  saveMangaPanel,
  saveImageSplitterMeta,
  updateMangaPagePanelCount,
} from '../../services/firestore';
import {
  deleteI2VPageImage,
  deleteI2VPanelImage,
  clearAllI2VImages,
  uploadI2VPageImage,
  uploadI2VPanelImage,
  uploadI2VCharacterRefImage,
} from '../../services/s3/images';
import { cropBase64ByBox2d } from './useCharacterRoster';
import { saveCharacterRoster, updateCharacterPaletteColors } from '../../services/firestore/panelColorizer';
import { compressImage } from '../ImageToScriptWriter/utils/imageCompression';
import type { CameraComposition } from '../ImageToScriptWriter/types';
import { usePanelSplitterOrchestrator, PanelSplitterJobUpdate } from './usePanelSplitterOrchestrator';
import {
  PanelSplitterJobStatus,
  getAllProjectPanelSplitterJobs,
  mapPanelSplitterJobToUpdate,
} from '../../services/firestore/jobQueue';

// Configure pdf.js worker
pdfjsLib.GlobalWorkerOptions.workerSrc = `//cdnjs.cloudflare.com/ajax/libs/pdf.js/${pdfjsLib.version}/pdf.worker.min.mjs`;

// Image file extensions we support
const IMAGE_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'];

// MIME type mapping
const MIME_TYPES: Record<string, string> = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
  gif: 'image/gif',
  bmp: 'image/bmp',
};

// Helper: Check if filename is an image
function isImageFile(filename: string): boolean {
  const lowerName = filename.toLowerCase();
  return IMAGE_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
}

// Helper: Get MIME type from filename
function getMimeType(filename: string): string {
  const ext = filename.toLowerCase().split('.').pop();
  return MIME_TYPES[ext || ''] || 'image/jpeg';
}

// Helper: Generate unique ID
function generateId(): string {
  return `page-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
}

function getHostname(url: string): string | null {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return null;
  }
}

function isS3OrCloudfrontUrl(url: string): boolean {
  const hostname = getHostname(url);
  if (!hostname) return false;
  return (
    hostname === 's3.amazonaws.com' ||
    hostname.endsWith('.s3.amazonaws.com') ||
    hostname === 's3.ap-northeast-2.amazonaws.com' ||
    hostname.endsWith('.s3.ap-northeast-2.amazonaws.com') ||
    hostname.endsWith('.cloudfront.net')
  );
}

// Helper: Get image dimensions from File
function getImageDimensions(file: File): Promise<{ w: number; h: number }>;
// Helper: Get image dimensions from URL (overload)
function getImageDimensions(fileOrUrl: string): Promise<{ w: number; h: number }>;
// Implementation
function getImageDimensions(fileOrUrl: File | string): Promise<{ w: number; h: number }> {
  return new Promise(async (resolve) => {
    const img = new Image();
    let objectUrl: string | null = null;

    if (typeof fileOrUrl === 'string') {
      // Check if URL is S3/CloudFront URL that needs proxying
      if (isS3OrCloudfrontUrl(fileOrUrl)) {
        // Use proxy for S3 URLs to avoid CORS issues
        try {
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(fileOrUrl)}`;
          const response = await fetch(proxyUrl);
          if (!response.ok) {
            console.error('Failed to fetch image through proxy for dimensions');
            resolve({ w: 0, h: 0 });
            return;
          }
          const blob = await response.blob();
          objectUrl = URL.createObjectURL(blob);
          img.src = objectUrl;
        } catch (error) {
          console.error('Error fetching image through proxy for dimensions:', error);
          resolve({ w: 0, h: 0 });
          return;
        }
      } else {
        // Other remote URLs - use directly with crossOrigin
        img.crossOrigin = 'anonymous';
        img.src = fileOrUrl;
      }
    } else {
      // File object - create blob URL
      objectUrl = URL.createObjectURL(fileOrUrl);
      img.src = objectUrl;
    }

    img.onload = () => {
      resolve({ w: img.naturalWidth || img.width, h: img.naturalHeight || img.height });
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
    img.onerror = () => {
      resolve({ w: 0, h: 0 });
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  });
}

// Helper: Apply padding to panel box coordinates (0-1000 scale)
function applyPaddingToBox(box_2d: number[], padding: number): number[] {
  const [ymin, xmin, ymax, xmax] = box_2d;

  // Apply padding (padding is in pixels, need to convert based on image scale)
  // Assuming 0-1000 scale, convert pixel padding to scale units
  const paddingScale = padding; // Direct padding in scale units for simplicity

  return [
    Math.max(0, ymin - paddingScale),     // ymin
    Math.max(0, xmin - paddingScale),     // xmin
    Math.min(1000, ymax + paddingScale),  // ymax
    Math.min(1000, xmax + paddingScale),  // xmax
  ];
}

// Helper: Map orchestrator status to local processing status
function mapOrchestratorStatus(status: PanelSplitterJobStatus): ProcessingStatus {
  switch (status) {
    case 'pending':
    case 'preparing':
    case 'retrying':
      return 'pending';
    case 'generating':
    case 'cropping':
    case 'uploading':
      return 'processing';
    case 'completed':
      return 'completed';
    case 'failed':
    case 'cancelled':
      return 'error';
    default:
      return 'pending';
  }
}

function normalizePanels(panels: MangaPanel[]): MangaPanel[] {
  return panels.map((panel, idx) => ({
    ...panel,
    label: String(idx + 1),
  }));
}

export function useImageSplitter() {
  const { setStageResult, currentProjectId, customApiKey, projectType, notifySplitterCropSaved, uiMode, uiModeHydrated } = useMithril();
  const isNsfw = projectType ? (projectType as string).includes('nsfw') : false;
  const { toast } = useToast();
  const [state, dispatch] = useReducer(imageSplitterReducer, initialState);
  const isLoadingRef = useRef(false);
  const processingStartTimeRef = useRef<number | null>(null);
  // Guard against race condition: upload-time persist loop aborts if Clear All is in progress
  const isClearingRef = useRef(false);
  const [pdfParseProgress, setPdfParseProgress] = useState<{ current: number; total: number } | null>(null);
  // Tracks the S3 + Firestore persist loop that runs after pages are added on upload
  const [uploadPersistProgress, setUploadPersistProgress] = useState<{ current: number; total: number } | null>(null);

  // Track active jobs: pageId -> jobId
  const [activeJobs, setActiveJobs] = useState<Record<string, string>>({});

  // Auto-transcription state
  const [isAnalyzingScript, setIsAnalyzingScript] = useState(false);
  const [scriptProgress, setScriptProgress] = useState('');
  // Per-panel re-transcribe in-flight tracking (panelId or null)
  const [retranscribingPanelId, setRetranscribingPanelId] = useState<string | null>(null);

  // Character extraction state
  const [isExtractingCharacters, setIsExtractingCharacters] = useState(false);
  const [extractProgress, setExtractProgress] = useState('');

  // Auto-pipeline (uiMode-derived) — wire upload → detect → transcribe.
  // `autoDetectArmed` is set true by `upload()` when a fresh batch lands; an
  // effect fires detection once the page list/PDF-parse/processing settle. It
  // is NOT armed by Firestore loads, so prior-session pending pages are left
  // alone. When detection runs, `autoTranscribeArmedRef` is armed so the
  // completion effect can auto-transcribe in simple (guided) mode only.
  const [autoDetectArmed, setAutoDetectArmed] = useState(false);
  const autoTranscribeArmedRef = useRef(false);

  // Panel padding state (in 0-1000 scale units, ~50 units ≈ 5% of image)
  const [panelPadding, setPanelPadding] = useState(50);

  // Control when Firestore subscription starts (prevents race condition with loadFromFirestore)
  const [subscriptionEnabled, setSubscriptionEnabled] = useState(false);

  // Counter to trigger re-load after project switch reset
  const [loadTrigger, setLoadTrigger] = useState(0);

  // Reset state when project changes (prevents stale data from old project)
  const prevProjectIdRef = useRef(currentProjectId);
  useEffect(() => {
    setSubscriptionEnabled(false);
    if (prevProjectIdRef.current !== currentProjectId && prevProjectIdRef.current !== null) {
      // Project switched — reset all local state
      dispatch({ type: 'RESET' });
      setActiveJobs({});
      isLoadingRef.current = false;
      // Bump loadTrigger so the load effect re-fires after reset
      setLoadTrigger((c) => c + 1);
    }
    prevProjectIdRef.current = currentProjectId;
  }, [currentProjectId]);

  // Keep a ref to current state for cleanup and async operations
  const stateRef = useRef<ImageSplitterState>(state);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);


  // Track active jobs ref for use in callback
  const activeJobsRef = useRef<Record<string, string>>({});
  useEffect(() => {
    activeJobsRef.current = activeJobs;
  }, [activeJobs]);

  // Persist completed page results to Firestore
  const persistPageResults = useCallback(async (
    pageId: string,
    pageIndex: number,
    fileName: string,
    pageImageUrl: string | undefined,
    panels: Array<{ id: string; box_2d: number[]; label: string; imageUrl?: string }>,
    readingDirection: ReadingDirection,
    width?: number,
    height?: number
  ) => {
    if (!currentProjectId) return;

    try {
      // Save the manga page (update existing or create new)
      await saveMangaPage(currentProjectId, pageIndex, {
        fileName,
        imageRef: pageImageUrl || '',
        readingDirection,
        status: 'completed',
        originalPageId: pageId, // Preserve original ID for matching with job queue
        width, // Save dimensions for resize calculations
        height,
      });

      // Save each panel
      for (let i = 0; i < panels.length; i++) {
        const panel = panels[i];
        await saveMangaPanel(currentProjectId, pageIndex, i, {
          box_2d: panel.box_2d,
          label: panel.label,
          imageRef: panel.imageUrl || '',
        });
      }

      // Update page panel count
      await updateMangaPagePanelCount(currentProjectId, pageIndex, panels.length);

    } catch (error) {
      console.error(`[ImageSplitter] Failed to persist page ${pageIndex}:`, error);
    }
  }, [currentProjectId]);

  // Handle page updates from orchestrator
  const handlePageUpdate = useCallback((update: PanelSplitterJobUpdate) => {
    const { pageId, pageIndex, fileName, status, panels, pageImageUrl } = update;

    // Find page in state
    const page = stateRef.current.pages.find((p) => p.id === pageId);
    if (!page) {
      console.warn('[ImageSplitter] handlePageUpdate: page not found in state for id', pageId,
        '| pages in state:', stateRef.current.pages.map(p => ({ id: p.id, status: p.status, previewUrl: p.previewUrl?.slice(0, 60) })));
      return;
    }

    // Only process updates for pages that are still processing
    if (page.status !== 'processing') {
      return;
    }

    // Map orchestrator status to local status
    const localStatus = mapOrchestratorStatus(status);

    if (localStatus === 'completed' && panels) {
      // Update page with detected panels from backend (already includes S3 URLs)
      const mappedPanels = panels.map((p) => ({
        id: p.id,
        box_2d: p.box_2d,
        label: p.label,
        imageUrl: p.imageUrl, // S3 URL from backend
      }));
      const normalizedPanels = normalizePanels(mappedPanels);

      // Keep the existing blob previewUrl during the current session — it already
      // shows the correct image. Only fall back to the S3 URL when there is no
      // blob URL (e.g. the page was loaded from Firestore without a local blob).
      const keepBlobUrl = page.previewUrl?.startsWith('blob:');
      const newPreviewUrl = keepBlobUrl ? undefined : pageImageUrl

      dispatch({
        type: 'SET_PAGE_PANELS',
        id: pageId,
        panels: normalizedPanels,
        previewUrl: newPreviewUrl,
      });

      // Persist results to Firestore (async, fire-and-forget)
      persistPageResults(
        pageId,
        pageIndex,
        fileName,
        pageImageUrl,
        normalizedPanels.map((panel) => ({
          id: panel.id,
          box_2d: panel.box_2d,
          label: panel.label || '',
          imageUrl: panel.imageUrl,
        })),
        page.readingDirection,
        page.width,
        page.height
      );

    } else if (localStatus === 'error') {
      dispatch({ type: 'UPDATE_PAGE_STATUS', id: pageId, status: 'error' });
    } else if (localStatus === 'processing' && page.status !== 'processing') {
      dispatch({ type: 'UPDATE_PAGE_STATUS', id: pageId, status: 'processing' });
    }
  }, [persistPageResults]);

  // Track the number of pages submitted for processing (for stats)
  const submittedPageCountRef = useRef<number>(0);

  // Check if all jobs are complete and finish processing
  // Simplified: just check page statuses, ignore activeJobs for completion detection
  useEffect(() => {
    if (!state.isProcessing) return;

    const processingPages = state.pages.filter((p) => p.status === 'processing');
    const pendingPages = state.pages.filter((p) => p.status === 'pending');

    // Finish when no pages are 'processing' or 'pending' and we have pages
    if (processingPages.length === 0 && state.pages.length > 0 && pendingPages.length === 0) {
      // All jobs completed
      const endTime = Date.now();
      const startTime = processingStartTimeRef.current || endTime;
      const durationMinutes = ((endTime - startTime) / 60000).toFixed(2);

      const completedPages = state.pages.filter((p) => p.status === 'completed');
      const totalPanels = completedPages.reduce((acc, p) => acc + p.panels.length, 0);

      // Save metadata to Firestore
      if (currentProjectId && completedPages.length > 0) {
        saveImageSplitterMeta(
          currentProjectId,
          state.readingDirection,
          completedPages.length,
          totalPanels
        ).catch((error) => {
          console.error('[ImageSplitter] Failed to save metadata:', error);
        });
      }

      // Update stage result for downstream stages
      setStageResult(1, { pages: completedPages });

      dispatch({
        type: 'FINISH_PROCESSING',
        stats: {
          duration: durationMinutes,
          pageCount: submittedPageCountRef.current,
          panelCount: totalPanels,
        },
      });

      processingStartTimeRef.current = null;
      submittedPageCountRef.current = 0;

      // Auto-transcribe after detection completes. Simple (guided) mode always
      // proceeds (Option B). Expert mode proceeds only when triage finds no
      // page needing review — the "auto once no flags remain" gate (Option A);
      // if any page is flagged, transcription stays manual so the user reviews
      // first. Fires once per detected batch; analyzeScriptAll self-guards on
      // isAnalyzingScript and skips pages without panels.
      if (autoTranscribeArmedRef.current) {
        autoTranscribeArmedRef.current = false;
        if (uiModeHydrated && totalPanels > 0) {
          const quality = analyzeBatchQuality(
            completedPages.map((p) => ({ id: p.id, panels: p.panels }))
          );
          const anyNeedsReview = Object.values(quality).some((q) => q.needsReview);
          const shouldAutoTranscribe = uiMode === 'simple' || !anyNeedsReview;
          if (shouldAutoTranscribe) {
            // Incremental: only transcribe pages still missing scripts, so a
            // re-upload never re-pays Gemini for already-transcribed pages.
            void analyzeScriptAllRef.current?.({ skipTranscribed: true });
          }
        }
      }
    }
  }, [state.isProcessing, state.pages, state.readingDirection, currentProjectId, setStageResult, uiMode, uiModeHydrated]);

  // Initialize orchestrator (subscription controlled by subscriptionEnabled to prevent race condition)
  const { submitBatch, cancelAllJobs, pendingUpdates, clearPendingUpdates } = usePanelSplitterOrchestrator({
    projectId: currentProjectId,
    customApiKey,
    onPageUpdate: handlePageUpdate,
    enabled: subscriptionEnabled,
  });

  // Apply pending updates from orchestrator (in-flight jobs detected on initial snapshot)
  useEffect(() => {
    if (pendingUpdates.length === 0) return;
    // Only apply once pages are loaded (stateRef has content or no Firestore data)
    if (stateRef.current.pages.length === 0 && isLoadingRef.current) return;

    for (const update of pendingUpdates) {
      handlePageUpdate(update);
    }
    clearPendingUpdates();
  }, [pendingUpdates, handlePageUpdate, clearPendingUpdates]);

  // Load data from Firestore when project changes
  useEffect(() => {
    if (!currentProjectId || isLoadingRef.current) return;

    // Don't reload if we're actively processing or already have pages
    if (stateRef.current.isProcessing || stateRef.current.pages.length > 0) {
      setSubscriptionEnabled(true);
      return;
    }

    const loadFromFirestore = async () => {
      isLoadingRef.current = true;
      try {
        const meta = await getImageSplitterMeta(currentProjectId);
        if (!meta) {
          isLoadingRef.current = false;
          // Enable subscription even with no data (user might start new processing)
          setSubscriptionEnabled(true);
          return;
        }

        // Load pages
        const firestorePages = await getMangaPages(currentProjectId);
        const loadedPages: MangaPage[] = [];

        for (const page of firestorePages) {
          // Load panels for this page
          const firestorePanels = await getMangaPanels(currentProjectId, page.pageIndex);
          const panels: MangaPanel[] = firestorePanels.map((p) => ({
            id: p.id,
            box_2d: p.box_2d,
            label: p.label,
            imageUrl: p.imageRef, // S3 URL stored as imageRef
            storyboard: p.storyboard, // Load storyboard data if exists
            characterIds: p.characterIds, // Load character roster assignments if extracted
          }));

          // Load dimensions from Firestore or get from image if missing
          let width = page.width;
          let height = page.height;

          // If dimensions are missing (backward compatibility), load image to get them
          if (!width || !height) {
            try {
              const dims = await getImageDimensions(page.imageRef);
              width = dims.w;
              height = dims.h;
            } catch (error) {
              console.warn(`Failed to get dimensions for page ${page.pageIndex}:`, error);
            }
          }

          loadedPages.push({
            // Use originalPageId if available (for matching with job queue), otherwise fall back to Firestore id
            id: page.originalPageId || page.id,
            pageIndex: page.pageIndex, // Store original index for deletion
            // Append cache-busting param so CloudFront serves the latest version on load
            previewUrl: (() => {
              const url = page.imageRef ? `${page.imageRef}?t=${Date.now()}` : page.imageRef;
              return url;
            })(),
            fileName: page.fileName,
            panels,
            status: page.status as 'pending' | 'processing' | 'completed' | 'error',
            readingDirection: page.readingDirection as ReadingDirection,
            width,
            height,
          });
        }

        if (loadedPages.length > 0) {
          dispatch({ type: 'ADD_PAGES', pages: loadedPages });
          dispatch({ type: 'SET_READING_DIRECTION', direction: meta.readingDirection as ReadingDirection });
          // Also set stage result for downstream stages
          setStageResult(1, { pages: loadedPages.filter((p) => p.status === 'completed') });
        }

        // Check for jobs and restore state
        const allJobDocs = await getAllProjectPanelSplitterJobs(currentProjectId);

        // Separate active and completed jobs
        const terminalStatuses = ['completed', 'failed', 'cancelled'];
        const activeJobDocs = allJobDocs.filter((job) => !terminalStatuses.includes(job.status));
        const completedJobDocs = allJobDocs.filter((job) => job.status === 'completed');

        // Find pages that are marked as processing but have completed jobs
        const processingPageIds = loadedPages
          .filter((p) => p.status === 'processing')
          .map((p) => p.id);

        const jobsCompletedWhileAway = completedJobDocs.filter(
          (job) => job.page_id && processingPageIds.includes(job.page_id)
        );

        // Process completed jobs that weren't persisted (job completed while user was away)
        for (const job of jobsCompletedWhileAway) {
          if (!job.page_id) continue;
          const update = mapPanelSplitterJobToUpdate(job);

          if (update.panels && update.panels.length > 0) {
            // Update local state with panels
            dispatch({
              type: 'SET_PAGE_PANELS',
              id: job.page_id,
              panels: update.panels.map((p) => ({
                id: p.id,
                box_2d: p.box_2d,
                label: p.label,
                imageUrl: p.imageUrl,
              })),
              previewUrl: update.pageImageUrl,
            });

            // Persist to Firestore
            try {
              await saveMangaPage(currentProjectId, update.pageIndex, {
                fileName: update.fileName,
                imageRef: update.pageImageUrl || '',
                readingDirection: loadedPages.find((p) => p.id === job.page_id)?.readingDirection || 'rtl',
                status: 'completed',
                originalPageId: job.page_id,
              });

              for (let i = 0; i < update.panels.length; i++) {
                const panel = update.panels[i];
                await saveMangaPanel(currentProjectId, update.pageIndex, i, {
                  box_2d: panel.box_2d,
                  label: panel.label,
                  imageRef: panel.imageUrl || '',
                });
              }

              await updateMangaPagePanelCount(currentProjectId, update.pageIndex, update.panels.length);
            } catch (error) {
              console.error(`[ImageSplitter] Failed to persist completed job for page ${job.page_id}:`, error);
            }
          }
        }

        // Simplified restoration: just check if any pages are still processing
        const processingPages = loadedPages.filter((p) => p.status === 'processing');

        if (processingPages.length > 0) {
          // There are pages still processing - enter processing mode
          dispatch({ type: 'START_PROCESSING', total: processingPages.length });
          processingStartTimeRef.current = Date.now();
          // The Firestore subscription will handle updates
        }
      } catch (error) {
        console.error('Error loading ImageSplitter data from Firestore:', error);
      } finally {
        isLoadingRef.current = false;
        // Enable subscription after loading completes (prevents race condition)
        // This ensures activeJobsRef.current is set before any subscription events are processed
        setSubscriptionEnabled(true);
      }
    };

    loadFromFirestore();
  }, [currentProjectId, setStageResult, loadTrigger]);

  // Cleanup preview URLs on unmount
  useEffect(() => {
    return () => {
      stateRef.current.pages.forEach((page) => {
        if (page.previewUrl && page.previewUrl.startsWith('blob:')) {
          URL.revokeObjectURL(page.previewUrl);
        }
      });
    };
  }, []); // Only on unmount

  // Extract images from ZIP file
  const extractImagesFromZip = useCallback(
    async (zipFile: File, readingDirection: ReadingDirection): Promise<MangaPage[]> => {
      const zip = await JSZip.loadAsync(zipFile);
      const extractedPages: MangaPage[] = [];

      const imageFiles = Object.keys(zip.files)
        .filter((filename) => {
          const file = zip.files[filename];
          return (
            !file.dir &&
            !filename.startsWith('__') &&
            !filename.includes('/__') &&
            isImageFile(filename)
          );
        })
        .sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));

      for (const filename of imageFiles) {
        const zipEntry = zip.files[filename];
        const blob = await zipEntry.async('blob');
        const mimeType = getMimeType(filename);
        const file = new File([blob], filename.split('/').pop() || filename, { type: mimeType });

        const dims = await getImageDimensions(file);

        extractedPages.push({
          id: generateId(),
          file,
          previewUrl: URL.createObjectURL(blob),
          fileName: file.name,
          panels: [],
          status: 'pending',
          readingDirection,
          width: dims.w,
          height: dims.h,
        });
      }

      return extractedPages;
    },
    []
  );

  // Extract pages from PDF file — each PDF page becomes one MangaPage
  const extractPagesFromPdf = useCallback(
    async (
      pdfFile: File,
      readingDirection: ReadingDirection,
      onProgress: (current: number, total: number) => void
    ): Promise<MangaPage[]> => {
      console.log('[PDF] Starting extraction. file:', pdfFile.name, 'size:', pdfFile.size, 'type:', pdfFile.type);
      console.log('[PDF] pdfjs version:', pdfjsLib.version, 'workerSrc:', pdfjsLib.GlobalWorkerOptions.workerSrc);

      const arrayBuffer = await pdfFile.arrayBuffer();
      console.log('[PDF] ArrayBuffer loaded. byteLength:', arrayBuffer.byteLength);

      const pdf = await pdfjsLib.getDocument({ data: arrayBuffer }).promise;
      console.log('[PDF] Document loaded. numPages:', pdf.numPages);
      onProgress(0, pdf.numPages);

      const pages: MangaPage[] = [];

      for (let pageNum = 1; pageNum <= pdf.numPages; pageNum++) {
        console.log(`[PDF] Rendering page ${pageNum}/${pdf.numPages}...`);
        const page = await pdf.getPage(pageNum);
        const viewport = page.getViewport({ scale: 2 }); // 2x for crisp panel detection
        console.log(`[PDF] Page ${pageNum} viewport: ${viewport.width}x${viewport.height}`);

        const canvas = document.createElement('canvas');
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          console.error(`[PDF] Failed to get 2D context for page ${pageNum}`);
          continue;
        }

        await page.render({ canvasContext: ctx, viewport }).promise;
        console.log(`[PDF] Page ${pageNum} rendered to canvas.`);

        const blob = await new Promise<Blob | null>((resolve) =>
          canvas.toBlob((b) => resolve(b), 'image/jpeg', 0.92)
        );

        if (!blob) {
          console.error(`[PDF] canvas.toBlob returned null for page ${pageNum}`);
          continue;
        }
        console.log(`[PDF] Page ${pageNum} blob created. size:`, blob.size, 'type:', blob.type);

        const fileName = `${pdfFile.name.replace(/\.pdf$/i, '')}_p${pageNum}.jpg`;
        const file = new File([blob], fileName, { type: 'image/jpeg' });
        const previewUrl = URL.createObjectURL(blob);
        console.log(`[PDF] Page ${pageNum} previewUrl:`, previewUrl);

        pages.push({
          id: generateId(),
          file,
          previewUrl,
          fileName: file.name,
          panels: [],
          status: 'pending',
          readingDirection,
          width: viewport.width,
          height: viewport.height,
        });

        onProgress(pageNum, pdf.numPages);
      }

      console.log('[PDF] Extraction complete. pages extracted:', pages.length);
      return pages;
    },
    []
  );

  // Handle file upload
  const upload = useCallback(
    async (files: FileList | File[]) => {
      const newPages: MangaPage[] = [];
      const fileList = Array.from(files);

      for (const file of fileList) {
        // Handle ZIP files
        if (
          file.type === 'application/zip' ||
          file.type === 'application/x-zip-compressed' ||
          file.name.endsWith('.zip')
        ) {
          try {
            const extractedPages = await extractImagesFromZip(file, state.readingDirection);
            newPages.push(...extractedPages);
          } catch (error) {
            console.error('Failed to extract ZIP file:', error);
            toast({
              variant: 'destructive',
              title: 'Failed to extract ZIP file',
              description: 'The ZIP file may be corrupted or use an unsupported compression format. Try re-creating it with standard ZIP compression.',
            });
          }
          continue;
        }

        // Handle PDF files
        if (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')) {
          try {
            const extractedPages = await extractPagesFromPdf(
              file,
              state.readingDirection,
              (current, total) => setPdfParseProgress({ current, total })
            );
            newPages.push(...extractedPages);
          } catch (error) {
            console.error('Failed to extract PDF file:', error);
            toast({
              variant: 'destructive',
              title: 'Failed to read PDF file',
              description: 'The PDF may be password-protected or corrupted.',
            });
          } finally {
            setPdfParseProgress(null);
          }
          continue;
        }

        // Handle image files
        if (file.type.startsWith('image/')) {
          const dims = await getImageDimensions(file);

          newPages.push({
            id: generateId(),
            file,
            previewUrl: URL.createObjectURL(file),
            fileName: file.name,
            panels: [],
            status: 'pending',
            readingDirection: state.readingDirection,
            width: dims.w,
            height: dims.h,
          });
        }
      }

      if (newPages.length > 0) {
        // Calculate starting index BEFORE dispatch so indices are stable
        const startingIndex = stateRef.current.pages.length;
        console.log('[ImageSplitter:upload] Starting persist. newPages:', newPages.length, 'startingIndex:', startingIndex, 'isClearingRef:', isClearingRef.current);

        dispatch({ type: 'ADD_PAGES', pages: newPages });

        // Persist images to S3 + Firestore immediately on upload
        if (currentProjectId) {
          try {
            // Save/create meta so pages survive a page refresh before Auto-Detect
            const totalPages = startingIndex + newPages.length;
            console.log('[ImageSplitter:upload] Saving meta. totalPages:', totalPages);
            await saveImageSplitterMeta(
              currentProjectId,
              state.readingDirection,
              totalPages,
              0 // panels not yet analyzed
            );
            console.log('[ImageSplitter:upload] Meta saved.');
          } catch (error) {
            console.error('[ImageSplitter:upload] Failed to save meta:', error);
          }

          setUploadPersistProgress({ current: 0, total: newPages.length });
          for (let i = 0; i < newPages.length; i++) {
            const page = newPages[i];
            if (!page.file) { console.log('[ImageSplitter:upload] Skipping page (no file):', page.id); setUploadPersistProgress({ current: i + 1, total: newPages.length }); continue; }
            // Abort if Clear All was triggered while this loop is running
            if (isClearingRef.current) {
              console.log('[ImageSplitter:upload] ABORTED by isClearingRef at i:', i);
              break;
            }
            const pageIndex = startingIndex + i;
            console.log(`[ImageSplitter:upload] Persisting page ${i} → pageIndex ${pageIndex} (${page.fileName})`);

            try {
              // Compress and upload to S3
              const base64Image = await compressImage(page.file, 1500, 0.8);
              const imageUrl = await uploadI2VPageImage(currentProjectId, pageIndex, base64Image, 'image/jpeg');
              console.log(`[ImageSplitter:upload] S3 upload done for pageIndex ${pageIndex}:`, imageUrl);

              // Save page to Firestore with status 'pending'
              await saveMangaPage(currentProjectId, pageIndex, {
                fileName: page.fileName,
                imageRef: imageUrl,
                readingDirection: page.readingDirection,
                status: 'pending',
                originalPageId: page.id,
                width: page.width,
                height: page.height,
              });
              console.log(`[ImageSplitter:upload] Firestore saved for pageIndex ${pageIndex}`);

              // Store pageIndex in local state for later reference
              dispatch({ type: 'SET_PAGE_INDEX', id: page.id, pageIndex });
            } catch (error) {
              console.error(`[ImageSplitter:upload] Failed to persist page at index ${pageIndex}:`, error);
            } finally {
              setUploadPersistProgress({ current: i + 1, total: newPages.length });
            }
          }
          setUploadPersistProgress(null);
          console.log('[ImageSplitter:upload] Persist loop done. isClearingRef:', isClearingRef.current);
        } else {
          console.log('[ImageSplitter:upload] No projectId — skipping persist.');
        }

        // Arm uiMode-derived auto-detect for this freshly uploaded batch.
        // The effect below fires detection once parsing/processing settle.
        setAutoDetectArmed(true);
      }
    },
    [state.readingDirection, extractImagesFromZip, currentProjectId]
  );

  // Start processing all pending/error pages via orchestrator
  const process = useCallback(async () => {
    const pendingPages = stateRef.current.pages.filter((p) => p.status === 'pending' || p.status === 'error');
    if (pendingPages.length === 0) return;

    // Any detection run (manual button or upload auto-detect) arms the
    // post-detection transcribe gate. The completion effect decides whether to
    // actually transcribe: always in simple mode, and in expert mode only when
    // triage finds no page needing review ("auto once no flags remain").
    autoTranscribeArmedRef.current = true;

    // Reset error pages to pending before processing
    pendingPages
      .filter((p) => p.status === 'error')
      .forEach((p) => dispatch({ type: 'UPDATE_PAGE_STATUS', id: p.id, status: 'pending' }));

    dispatch({ type: 'START_PROCESSING', total: pendingPages.length });
    processingStartTimeRef.current = Date.now();
    submittedPageCountRef.current = 0; // Will be set after successful submission

    // Upload images to S3 first, then submit with URLs (avoids Vercel 4.5 MB body limit)
    const pagesToSubmit: Array<{
      pageId: string;
      pageIndex: number;
      fileName: string;
      imageUrl: string;
      readingDirection: ReadingDirection;
    }> = [];

    for (let i = 0; i < pendingPages.length; i++) {
      const page = pendingPages[i];
      const pageIndex = page.pageIndex ?? stateRef.current.pages.findIndex((p) => p.id === page.id);

      try {
        let imageUrl: string;

        if (page.file) {
          // Local file available — compress and upload to S3 (upload-time persist may have already done this,
          // but re-uploading to the same key is safe and ensures the job gets the freshest version)
          const base64Image = await compressImage(page.file, 1500, 0.8);
          imageUrl = await uploadI2VPageImage(currentProjectId!, pageIndex, base64Image, 'image/jpeg');
        } else if (page.previewUrl && (page.previewUrl.startsWith('http://') || page.previewUrl.startsWith('https://'))) {
          // Page was loaded from Firestore (no local File) — reuse the already-stored S3 URL
          imageUrl = page.previewUrl.split('?')[0]; // strip cache-buster query param
        } else {
          console.warn(`Page ${page.id} has no file and no S3 URL, skipping`);
          continue;
        }

        pagesToSubmit.push({
          pageId: page.id,
          pageIndex,
          fileName: page.fileName,
          imageUrl,
          readingDirection: page.readingDirection,
        });
      } catch (error) {
        console.error(`Failed to upload page ${page.id}:`, error);
        dispatch({ type: 'UPDATE_PAGE_STATUS', id: page.id, status: 'error' });
      }
    }

    if (pagesToSubmit.length === 0) {
      dispatch({
        type: 'FINISH_PROCESSING',
        stats: { duration: '0', pageCount: 0, panelCount: 0 },
      });
      return;
    }

    // Submit batch to orchestrator
    const result = await submitBatch({
      pages: pagesToSubmit,
      readingDirection: stateRef.current.readingDirection,
    });

    if (!result.success) {
      console.error('Failed to submit batch:', result.error);
      // Mark all pages as error
      pagesToSubmit.forEach((page) => {
        dispatch({ type: 'UPDATE_PAGE_STATUS', id: page.pageId, status: 'error' });
      });
      dispatch({
        type: 'FINISH_PROCESSING',
        stats: { duration: '0', pageCount: 0, panelCount: 0 },
      });
      return;
    }

    // Track active jobs: pageId -> jobId
    const jobMap: Record<string, string> = {};
    result.jobs?.forEach((job, idx) => {
      if (pagesToSubmit[idx]) {
        jobMap[pagesToSubmit[idx].pageId] = job.jobId;
      }
    });
    setActiveJobs(jobMap);
    submittedPageCountRef.current = pagesToSubmit.length; // Track for completion stats

    // Mark all submitted pages as processing
    pagesToSubmit.forEach((page) => {
      dispatch({ type: 'UPDATE_PAGE_STATUS', id: page.pageId, status: 'processing' });
    });

    // Save pages to Firestore with status='processing' so they persist across navigation
    if (currentProjectId) {
      try {
        // Save metadata first
        await saveImageSplitterMeta(
          currentProjectId,
          stateRef.current.readingDirection,
          pagesToSubmit.length,
          0 // panels will be counted after completion
        );

        // Save each page with processing status (no imageRef yet - will be set on completion)
        for (const page of pagesToSubmit) {
          const pageData = stateRef.current.pages.find((p) => p.id === page.pageId);
          await saveMangaPage(currentProjectId, page.pageIndex, {
            fileName: page.fileName,
            imageRef: '', // Will be populated when job completes
            readingDirection: page.readingDirection,
            status: 'processing',
            originalPageId: page.pageId, // Store original ID for matching with job queue
            width: pageData?.width, // Store dimensions for resize calculations
            height: pageData?.height,
          });
          // Also store pageIndex in local state for later reference
          dispatch({ type: 'SET_PAGE_INDEX', id: page.pageId, pageIndex: page.pageIndex });
        }
      } catch (error) {
        console.error('[ImageSplitter] Failed to save pages to Firestore:', error);
      }
    }

    // Processing will complete via Firestore updates handled by handlePageUpdate
  }, [submitBatch, currentProjectId]);

  // Auto-detect on upload (uiMode-derived). Fires `process()` for a freshly
  // uploaded batch once preconditions clear. Runs in both modes — detection is
  // automatic on upload regardless of simple/expert; only post-detection
  // transcription differs by mode (handled in the completion effect below).
  useEffect(() => {
    if (!autoDetectArmed) return;
    if (!uiModeHydrated) return;       // wait until the mode is known
    if (pdfParseProgress) return;       // let any in-flight PDF parse finish first
    if (uploadPersistProgress) return;  // let the upload persist (S3 + Firestore) loop finish first
    if (state.isProcessing || isAnalyzingScript) return; // don't stack runs

    const hasPending = state.pages.some(
      (p) => p.status === 'pending' || p.status === 'error'
    );

    // Disarm now that preconditions are met; bail if nothing to detect.
    setAutoDetectArmed(false);
    if (!hasPending) return;

    // process() arms the post-detection transcribe gate itself.
    void process();
  }, [
    autoDetectArmed,
    uiModeHydrated,
    pdfParseProgress,
    uploadPersistProgress,
    state.isProcessing,
    state.pages,
    isAnalyzingScript,
    process,
  ]);

  // Cancel ongoing processing via orchestrator
  const cancelProcessing = useCallback(async () => {
    const jobIds = Object.values(activeJobsRef.current);
    if (jobIds.length > 0) {
      await cancelAllJobs(jobIds);
    }
    setActiveJobs({});

    // Reset processing pages to pending
    stateRef.current.pages
      .filter((p) => p.status === 'processing')
      .forEach((page) => {
        dispatch({ type: 'UPDATE_PAGE_STATUS', id: page.id, status: 'pending' });
      });

    dispatch({
      type: 'FINISH_PROCESSING',
      stats: null as unknown as { duration: string; pageCount: number; panelCount: number },
    });
    processingStartTimeRef.current = null;
  }, [cancelAllJobs]);

  // Remove a page
  const remove = useCallback(async (id: string) => {
    // Find page by ID
    const page = stateRef.current.pages.find((p) => p.id === id);
    if (!page) return;

    // Use stored pageIndex (from Firestore) or fall back to array position for new uploads
    const pageIndex = page.pageIndex ?? stateRef.current.pages.findIndex((p) => p.id === id);

    // Revoke preview URL if it's a blob
    if (page.previewUrl?.startsWith('blob:')) {
      URL.revokeObjectURL(page.previewUrl);
    }

    dispatch({ type: 'REMOVE_PAGE', id });

    // Delete from Firestore and S3 (only if page was saved to Firestore)
    if (currentProjectId && page.pageIndex !== undefined) {
      try {
        // Delete panel images from S3
        if (page.panels?.length > 0) {
          await Promise.all(
            page.panels.map((_, panelIndex) =>
              deleteI2VPanelImage(currentProjectId, pageIndex, panelIndex).catch((err) =>
                console.error(`Error deleting panel ${panelIndex} from S3:`, err)
              )
            )
          );
        }

        // Delete page image from S3
        await deleteI2VPageImage(currentProjectId, pageIndex).catch((err) =>
          console.error('Error deleting page image from S3:', err)
        );

        // Delete from Firestore
        await deleteMangaPage(currentProjectId, pageIndex);
      } catch (error) {
        console.error('Error deleting page from Firestore:', error);
      }
    }
  }, [currentProjectId]);

  // Clear all data
  const clear = useCallback(async () => {
    // Signal any in-flight upload-time persist loop to stop
    console.log('[ImageSplitter:clear] Called. Setting isClearingRef=true');
    isClearingRef.current = true;

    // Revoke all blob URLs
    stateRef.current.pages.forEach((page) => {
      if (page.previewUrl?.startsWith('blob:')) {
        URL.revokeObjectURL(page.previewUrl);
      }
    });

    dispatch({ type: 'RESET' });
    console.log('[ImageSplitter:clear] State reset. Starting S3+Firestore deletion...');

    // Clear from Firestore and S3 — run independently so S3 failure doesn't block Firestore
    if (currentProjectId) {
      // S3 delete (best-effort — failure here must NOT prevent Firestore from being cleared)
      try {
        console.log('[ImageSplitter:clear] Calling clearAllI2VImages...');
        await clearAllI2VImages(currentProjectId);
        console.log('[ImageSplitter:clear] S3 clear done.');
      } catch (error) {
        console.warn('[ImageSplitter:clear] S3 delete failed (non-fatal, continuing with Firestore clear):', error);
      }

      // Firestore delete — always run regardless of S3 result
      try {
        console.log('[ImageSplitter:clear] Calling clearImageSplitter...');
        await clearImageSplitter(currentProjectId);
        console.log('[ImageSplitter:clear] Firestore clear done.');
      } catch (error) {
        console.error('[ImageSplitter:clear] Firestore clear failed:', error);
      }
    } else {
      console.log('[ImageSplitter:clear] No projectId — skipped Firestore/S3 delete.');
    }

    // Reset the clearing flag so subsequent uploads persist correctly
    console.log('[ImageSplitter:clear] Done. Resetting isClearingRef=false');
    isClearingRef.current = false;
  }, [currentProjectId]);

  // Reset analyzed data while keeping uploaded pages
  const resetAnalyzedData = useCallback(async () => {
    if (stateRef.current.isProcessing || isAnalyzingScript) {
      toast({
        variant: 'destructive',
        title: 'Please wait',
        description: 'Reset is unavailable while processing or transcription is running.',
      });
      return;
    }

    // Stop active jobs first so stale updates do not repopulate state
    const jobIds = Object.values(activeJobsRef.current);
    if (jobIds.length > 0) {
      await cancelAllJobs(jobIds);
    }
    setActiveJobs({});

    setIsAnalyzingScript(false);
    setScriptProgress('');

    const currentPages = stateRef.current.pages;
    if (currentPages.length === 0) return;

    if (currentProjectId) {
      // Delete persisted panel images from S3 (best effort)
      await Promise.all(
        currentPages
          .filter((page) => page.pageIndex !== undefined && page.panels.length > 0)
          .flatMap((page) =>
            page.panels.map((_, panelIndex) =>
              deleteI2VPanelImage(currentProjectId, page.pageIndex as number, panelIndex).catch((err) =>
                console.error(`[ImageSplitter] Error deleting panel image ${panelIndex}:`, err)
              )
            )
          )
      );

      try {
        await resetImageSplitterAnalysis(currentProjectId, stateRef.current.readingDirection);
      } catch (error) {
        console.error('[ImageSplitter] Failed to reset analysis in Firestore:', error);
      }
    }

    dispatch({ type: 'RESET_ANALYZED_DATA' });
    setStageResult(1, { pages: [] });

    toast({
      title: 'Analysis cleared',
      description: 'Detected panels and transcripts were removed. You can run Auto-Detect again.',
    });
  }, [cancelAllJobs, currentProjectId, isAnalyzingScript, setStageResult, toast]);

  // Set reading direction
  const setReadingDirection = useCallback((direction: ReadingDirection) => {
    dispatch({ type: 'SET_READING_DIRECTION', direction });
  }, []);

  // Helper to crop panel from source image using box_2d coordinates
  const cropPanelFromSource = useCallback(async (
    sourceImageUrl: string,
    box_2d: number[],
    width: number,
    height: number
  ): Promise<string> => {
    return new Promise(async (resolve, reject) => {
      const img = new Image();

      // Load source image through proxy if needed
      let imageSrc = sourceImageUrl;
      if (isS3OrCloudfrontUrl(sourceImageUrl)) {
        try {
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(sourceImageUrl)}`;
          const response = await fetch(proxyUrl);
          if (!response.ok) {
            reject(new Error('Failed to fetch image through proxy'));
            return;
          }
          const blob = await response.blob();
          imageSrc = URL.createObjectURL(blob);
        } catch (error) {
          reject(error);
          return;
        }
      } else if (!sourceImageUrl.startsWith('blob:') && !sourceImageUrl.startsWith('data:')) {
        img.crossOrigin = 'anonymous';
      }

      img.onload = () => {
        try {
          const [ymin, xmin, ymax, xmax] = box_2d;

          // Convert from 0-1000 scale to pixel coordinates
          const cropX = (xmin / 1000) * width;
          const cropY = (ymin / 1000) * height;
          const cropWidth = ((xmax - xmin) / 1000) * width;
          const cropHeight = ((ymax - ymin) / 1000) * height;

          // Create canvas and crop
          const canvas = document.createElement('canvas');
          canvas.width = cropWidth;
          canvas.height = cropHeight;
          const ctx = canvas.getContext('2d');

          if (!ctx) {
            reject(new Error('Failed to get canvas context'));
            return;
          }

          // Draw cropped section
          ctx.drawImage(
            img,
            cropX, cropY, cropWidth, cropHeight,
            0, 0, cropWidth, cropHeight
          );

          const result = canvas.toDataURL('image/jpeg', 0.9);

          // Clean up blob URL if we created one
          if (imageSrc.startsWith('blob:') && imageSrc !== sourceImageUrl) {
            URL.revokeObjectURL(imageSrc);
          }

          resolve(result);
        } catch (error) {
          reject(error);
        }
      };

      img.onerror = () => {
        if (imageSrc.startsWith('blob:') && imageSrc !== sourceImageUrl) {
          URL.revokeObjectURL(imageSrc);
        }
        reject(new Error('Failed to load image'));
      };

      img.src = imageSrc;
    });
  }, []);

  // Download panels as ZIP
  const downloadZip = useCallback(async () => {
    const completedPages = state.pages.filter(
      (p) => p.status === 'completed' && p.panels.length > 0
    );
    if (completedPages.length === 0) return;

    const zip = new JSZip();
    let hasContent = false;

    // Calculate total panel count across all completed pages
    const totalPanelCount = completedPages.reduce((acc, p) => acc + p.panels.length, 0);

    // Collect storyboard scripts for export
    const scriptLines: string[] = [];
    // Notice header (required)
    scriptLines.push(`총 분석된 패널 수: ${totalPanelCount}개`);
    scriptLines.push('**스크립트 생성기 는 해당 패널수를 엄격히 준수하여 만들어내지말고 패널별로 총 갯수 맞춰 생성해야 함.');
    scriptLines.push('');

    // Global panel counter (001, 002, 003, ...)
    let globalPanelCounter = 0;

    for (let pageIdx = 0; pageIdx < completedPages.length; pageIdx++) {
      const page = completedPages[pageIdx];

      for (let idx = 0; idx < page.panels.length; idx++) {
        const panel = page.panels[idx];
        globalPanelCounter++;
        const panelLabel = String(globalPanelCounter).padStart(3, '0');
        const filename = `${panelLabel}.jpg`;

        // Add panel info to script (no page filename, no per-page metadata)
        scriptLines.push(`[PANEL ${panelLabel}]`);
        if (panel.storyboard?.text) {
          scriptLines.push(panel.storyboard.text);
        } else {
          scriptLines.push('(No script available)');
        }
        scriptLines.push('');

        // Add panel image to ZIP - use current box_2d to crop from source
        try {
          // Always re-crop from source using current box_2d to respect manual resizing
          if (page.previewUrl && page.width && page.height) {
            const croppedImage = await cropPanelFromSource(
              page.previewUrl,
              panel.box_2d,
              page.width,
              page.height
            );

            // Remove data URL prefix
            const base64Data = croppedImage.includes(',')
              ? croppedImage.split(',')[1]
              : croppedImage;

            zip.file(filename, base64Data, { base64: true });
            hasContent = true;
          } else if (panel.imageUrl) {
            // Fallback to stored panel image if source not available
            if (panel.imageUrl.startsWith('http://') || panel.imageUrl.startsWith('https://')) {
              const fetchUrl = isS3OrCloudfrontUrl(panel.imageUrl)
                ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.imageUrl)}`
                : panel.imageUrl;

              const response = await fetch(fetchUrl);
              if (response.ok) {
                const blob = await response.blob();
                zip.file(filename, blob);
                hasContent = true;
              }
            } else {
              const base64Data = panel.imageUrl.includes(',')
                ? panel.imageUrl.split(',')[1]
                : panel.imageUrl;
              zip.file(filename, base64Data, { base64: true });
              hasContent = true;
            }
          }
        } catch (error) {
          console.error(`Failed to add panel ${idx} from ${page.fileName} to ZIP:`, error);
        }
      }
    }

    // Add storyboard script text file to ZIP
    const scriptContent = scriptLines.join('\n');
    zip.file('storyboard_script.txt', scriptContent);

    if (hasContent) {
      const blob = await zip.generateAsync({ type: 'blob' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'manga_panels.zip';
      a.click();
      URL.revokeObjectURL(url);
    }
  }, [state.pages, cropPanelFromSource]);

  // Export panels as JSON
  const exportJSON = useCallback(() => {
    const completedPages = state.pages.filter(
      (p) => p.status === 'completed' && p.panels.length > 0
    );
    if (completedPages.length === 0) return;

    const exportData = {
      meta: {
        app: 'Toonyz Mithril',
        version: '1.0',
        exportedAt: new Date().toISOString(),
        totalPages: completedPages.length,
        totalPanels: completedPages.reduce((acc, p) => acc + p.panels.length, 0),
      },
      storyboard: completedPages.flatMap((page, pageIdx) =>
        page.panels.map((panel, panelIdx) => ({
          id: panel.id,
          sourcePage: page.fileName,
          pageOrder: pageIdx + 1,
          panelOrder: panelIdx + 1,
          readingDirection: page.readingDirection,
          box_2d: panel.box_2d,
          label: panel.label,
          imageBase64: panel.imageUrl,
        }))
      ),
      pages: completedPages.map((page, pageIdx) => ({
        fileName: page.fileName,
        pageOrder: pageIdx + 1,
        readingDirection: page.readingDirection,
        panels: page.panels.map((panel, panelIdx) => ({
          id: panel.id,
          panelOrder: panelIdx + 1,
          box_2d: panel.box_2d,
          label: panel.label,
          imageBase64: panel.imageUrl,
        })),
      })),
    };

    const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'manga_panels_sequence.json';
    a.click();
    URL.revokeObjectURL(url);
  }, [state.pages]);

  // Save completed results to MithrilContext for next stage
  const saveToStageResult = useCallback(() => {
    const completedPages = state.pages.filter((p) => p.status === 'completed');
    setStageResult(1, { pages: completedPages });
  }, [state.pages, setStageResult]);

  // Set active page
  const setActivePage = useCallback((id: string | null) => {
    dispatch({ type: 'SET_ACTIVE_PAGE', id });
  }, []);

  // Add panel manually
  const addPanel = useCallback(async (panel: MangaPanel) => {
    if (!state.activePageId) return;

    const page = stateRef.current.pages.find((p) => p.id === state.activePageId);
    dispatch({ type: 'ADD_PANEL', pageId: state.activePageId, panel });

    if (!page || !currentProjectId || page.pageIndex === undefined) return;

    const nextPanels = normalizePanels([...page.panels, panel]);
    try {
      await replaceMangaPanels(
        currentProjectId,
        page.pageIndex,
        nextPanels.map((nextPanel) => ({
          box_2d: nextPanel.box_2d,
          label: nextPanel.label || '',
          imageRef: nextPanel.imageUrl || '',
          storyboard: nextPanel.storyboard,
        }))
      );
    } catch (error) {
      console.error('[ImageSplitter] Failed to persist added panel:', error);
    }
  }, [currentProjectId, state.activePageId]);

  // Delete panel
  const deletePanel = useCallback(async (panelId: string) => {
    if (!state.activePageId) return;

    const page = stateRef.current.pages.find((p) => p.id === state.activePageId);
    if (!page) return;

    const removedPanelIndex = page.panels.findIndex((panel) => panel.id === panelId);
    if (removedPanelIndex === -1) return;

    dispatch({ type: 'DELETE_PANEL', pageId: state.activePageId, panelId });

    if (!currentProjectId || page.pageIndex === undefined) return;

    const remainingPanels = normalizePanels(
      page.panels.filter((panel) => panel.id !== panelId)
    );

    try {
      await deleteI2VPanelImage(currentProjectId, page.pageIndex, removedPanelIndex).catch((error) => {
        console.error('[ImageSplitter] Failed to delete removed panel image from S3:', error);
      });

      await replaceMangaPanels(
        currentProjectId,
        page.pageIndex,
        remainingPanels.map((remainingPanel) => ({
          box_2d: remainingPanel.box_2d,
          label: remainingPanel.label || '',
          imageRef: remainingPanel.imageUrl || '',
          storyboard: remainingPanel.storyboard,
        }))
      );
    } catch (error) {
      console.error('[ImageSplitter] Failed to persist deleted panel state:', error);
    }
  }, [currentProjectId, state.activePageId]);

  const clearActivePagePanels = useCallback(async () => {
    const page = stateRef.current.pages.find((p) => p.id === stateRef.current.activePageId);
    if (!page || page.panels.length === 0) return;

    if (stateRef.current.isProcessing || isAnalyzingScript) {
      toast({
        variant: 'destructive',
        title: 'Please wait',
        description: 'Clear page panels is unavailable while processing or transcription is running.',
      });
      return;
    }

    if (currentProjectId && page.pageIndex !== undefined) {
      await Promise.all(
        page.panels.map((_, panelIndex) =>
          deleteI2VPanelImage(currentProjectId, page.pageIndex as number, panelIndex).catch((error) => {
            console.error(`[ImageSplitter] Failed to delete panel image ${panelIndex}:`, error);
          })
        )
      );

      try {
        await resetMangaPageAnalysis(currentProjectId, page.pageIndex);
      } catch (error) {
        console.error('[ImageSplitter] Failed to reset page analysis:', error);
      }
    }

    dispatch({ type: 'RESET_PAGE_ANALYSIS', pageId: page.id });
    setStageResult(1, { pages: stateRef.current.pages.filter((p) => p.id !== page.id && p.status === 'completed') });

    toast({
      title: 'Page panels cleared',
      description: `Removed all cropped panels from ${page.fileName}. You can detect this page again.`,
    });
  }, [currentProjectId, isAnalyzingScript, setStageResult, toast]);

  // Update panel
  const updatePanel = useCallback((panelId: string, updates: Partial<MangaPanel>) => {
    if (!state.activePageId) return;
    dispatch({ type: 'UPDATE_PANEL', pageId: state.activePageId, panelId, panel: updates });
  }, [state.activePageId]);

  // Re-crop a panel's imageUrl from source using its current box_2d,
  // upload the result to S3 (overwriting the old panel image) and persist
  // the new imageRef to Firestore so PanelEditor picks up the change.
  const cropAndUpdatePanelImage = useCallback(async (panelId: string) => {
    const page = stateRef.current.pages.find(p => p.id === stateRef.current.activePageId);
    if (!page || !page.previewUrl || !page.width || !page.height) return;

    const panelIndex = page.panels.findIndex(p => p.id === panelId);
    if (panelIndex === -1) return;
    const panel = page.panels[panelIndex];

    try {
      // 1. Crop from the full source image using the current box_2d
      const croppedBase64 = await cropPanelFromSource(
        page.previewUrl,
        panel.box_2d,
        page.width,
        page.height
      );

      // 2. Strip the data-URL prefix to get raw base64
      const base64 = croppedBase64.includes(',') ? croppedBase64.split(',')[1] : croppedBase64;

      // 3. Update in-memory imageUrl immediately for instant UI feedback
      dispatch({ type: 'UPDATE_PANEL', pageId: page.id, panelId, panel: { imageUrl: croppedBase64 } });

      // 4. Upload to S3 and persist to Firestore (if the page has been saved)
      if (currentProjectId && page.pageIndex !== undefined) {
        const s3Url = await uploadI2VPanelImage(
          currentProjectId,
          page.pageIndex,
          panelIndex,
          base64,
          'image/jpeg'
        );

        // Update in-memory imageUrl with the canonical S3 URL
        dispatch({ type: 'UPDATE_PANEL', pageId: page.id, panelId, panel: { imageUrl: s3Url } });

        // Notify PanelEditor so it can refresh the workspace panel in-place
        notifySplitterCropSaved(page.pageIndex, panelIndex, s3Url);

        // Persist updated imageRef + box_2d to Firestore
        await saveMangaPanel(currentProjectId, page.pageIndex, panelIndex, {
          box_2d: panel.box_2d,
          label: panel.label || '',
          imageRef: s3Url,
          storyboard: panel.storyboard,
        });
      }
    } catch (error) {
      console.error('[ImageSplitter] Failed to re-crop panel image:', error);
    }
  }, [cropPanelFromSource, currentProjectId, notifySplitterCropSaved]);

  // Update panel storyboard
  const updatePanelStoryboard = useCallback((panelId: string, text: string) => {
    if (!state.activePageId) return;
    dispatch({ type: 'UPDATE_PANEL_STORYBOARD', pageId: state.activePageId, panelId, text });
  }, [state.activePageId]);

  // Apply padding to all panels in active page
  const applyPaddingToActivePage = useCallback(async () => {
    const page = stateRef.current.pages.find(p => p.id === stateRef.current.activePageId);
    if (!page || page.panels.length === 0) return;

    // Apply padding to all panels
    const paddedPanels = page.panels.map(panel => ({
      ...panel,
      box_2d: applyPaddingToBox(panel.box_2d, panelPadding)
    }));

    // Update state
    dispatch({
      type: 'SET_PAGE_PANELS',
      id: page.id,
      panels: paddedPanels,
    });

    // Persist to Firestore if page has pageIndex
    if (currentProjectId && page.pageIndex !== undefined) {
      try {
        for (let i = 0; i < paddedPanels.length; i++) {
          const panel = paddedPanels[i];
          await saveMangaPanel(currentProjectId, page.pageIndex, i, {
            box_2d: panel.box_2d,
            label: panel.label || '',
            imageRef: panel.imageUrl || '',
            storyboard: panel.storyboard,
          });
        }
        toast({
          title: 'Padding applied',
          description: `Applied ${panelPadding} units of padding to ${paddedPanels.length} panels.`,
        });
      } catch (error) {
        console.error('Failed to persist padded panels to Firestore:', error);
      }
    }
  }, [panelPadding, currentProjectId, toast]);

  // Create annotated image with panel boxes drawn for AI analysis
  const createAnnotatedImage = useCallback(async (page: MangaPage): Promise<string> => {
    return new Promise(async (resolve) => {
      const img = new Image();

      // Use proxy for S3 URLs to avoid CORS issues, otherwise use direct URL
      let imageSrc = page.previewUrl;
      if (isS3OrCloudfrontUrl(page.previewUrl)) {
        // For S3 URLs, fetch through proxy and convert to blob URL
        try {
          const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(page.previewUrl)}`;
          const response = await fetch(proxyUrl);
          if (!response.ok) {
            console.error('Failed to fetch image through proxy');
            resolve('');
            return;
          }
          const blob = await response.blob();
          imageSrc = URL.createObjectURL(blob);
        } catch (error) {
          console.error('Error fetching image through proxy:', error);
          resolve('');
          return;
        }
      } else if (!page.previewUrl.startsWith('blob:') && !page.previewUrl.startsWith('data:')) {
        // For other remote URLs (not blob or data), set crossOrigin
        img.crossOrigin = 'anonymous';
      }

      img.src = imageSrc;

      await new Promise((r) => {
        img.onload = r;
        img.onerror = () => {
          console.error('Failed to load image for annotation');
          // Clean up blob URL if we created one
          if (imageSrc.startsWith('blob:') && imageSrc !== page.previewUrl) {
            URL.revokeObjectURL(imageSrc);
          }
          resolve('');
        };
      });

      // Limit dimension to 2000px for good OCR but reasonable payload
      const MAX_DIM = 2000;
      let width = img.naturalWidth || img.width;
      let height = img.naturalHeight || img.height;
      let scale = 1;

      if (width > MAX_DIM || height > MAX_DIM) {
        const ratio = width / height;
        if (width > height) {
          width = MAX_DIM;
          height = MAX_DIM / ratio;
        } else {
          height = MAX_DIM;
          width = MAX_DIM * ratio;
        }
        scale = width / (img.naturalWidth || img.width);
      }

      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      if (!ctx) {
        resolve('');
        return;
      }

      // Draw scaled image
      ctx.drawImage(img, 0, 0, width, height);

      // Draw panel boxes and labels
      ctx.strokeStyle = '#00FF00';
      ctx.lineWidth = 4;
      ctx.font = 'bold 24px Arial';

      page.panels.forEach((panel, idx) => {
        const [ymin, xmin, ymax, xmax] = panel.box_2d;

        // Convert from 0-1000 scale to pixel coordinates
        const imgWidth = img.naturalWidth || img.width;
        const imgHeight = img.naturalHeight || img.height;

        const s_xmin = (xmin / 1000) * imgWidth * scale;
        const s_ymin = (ymin / 1000) * imgHeight * scale;
        const s_w = ((xmax - xmin) / 1000) * imgWidth * scale;
        const s_h = ((ymax - ymin) / 1000) * imgHeight * scale;

        // Draw box
        ctx.strokeRect(s_xmin, s_ymin, s_w, s_h);

        // Draw label background
        ctx.fillStyle = 'rgba(0,0,0,0.7)';
        ctx.fillRect(s_xmin, s_ymin - 30, 40, 30);

        // Draw numeric label to match the API request/response mapping (1, 2, 3...)
        ctx.fillStyle = '#00FF00';
        ctx.fillText(String(idx + 1), s_xmin + 8, s_ymin - 7);
      });

      const result = canvas.toDataURL('image/jpeg', 0.8);

      // Clean up blob URL if we created one for S3 proxy
      if (imageSrc.startsWith('blob:') && imageSrc !== page.previewUrl) {
        URL.revokeObjectURL(imageSrc);
      }

      resolve(result);
    });
  }, []);

  // Analyze all pages with storyboard transcription.
  // `skipTranscribed` (used by the auto-pipeline) limits the pass to pages that
  // still have at least one un-transcribed panel, so re-uploading a batch never
  // re-pays Gemini for pages already scripted. The manual button passes no opts
  // and re-transcribes every completed page (explicit redo).
  const analyzeScriptAll = useCallback(async (opts?: { skipTranscribed?: boolean }) => {
    if (isAnalyzingScript || stateRef.current.pages.length === 0) return;

    // Only analyze completed pages with panels (optionally skipping fully-transcribed ones)
    const pagesWithPanels = stateRef.current.pages.filter(
      (p) =>
        p.status === 'completed' &&
        p.panels.length > 0 &&
        (!opts?.skipTranscribed || p.panels.some((panel) => !panel.storyboard?.text))
    );

    if (pagesWithPanels.length === 0) {
      // On the auto path, "nothing left to transcribe" is the success case — stay silent.
      if (!opts?.skipTranscribed) {
        toast({
          variant: 'destructive',
          title: 'No panels to analyze',
          description: 'Please detect panels first using Auto-Detect.',
        });
      }
      return;
    }

    setIsAnalyzingScript(true);

    // Process pages sequentially to avoid rate limits
    for (let i = 0; i < pagesWithPanels.length; i++) {
      const page = pagesWithPanels[i];
      setScriptProgress(`${i + 1}/${pagesWithPanels.length}`);

      try {
        // Create annotated image with panel boxes
        const annotatedImageBase64 = await createAnnotatedImage(page);
        if (!annotatedImageBase64) {
          console.error(`Failed to create annotated image for page ${page.id}`);
          continue;
        }

        // Remove data URL prefix if present
        const base64Data = annotatedImageBase64.includes(',')
          ? annotatedImageBase64.split(',')[1]
          : annotatedImageBase64;

        const panelCrops = page.width && page.height
          ? await Promise.all(
              page.panels.map(async (panel, idx) => {
                const croppedPanelBase64 = await cropPanelFromSource(
                  page.previewUrl,
                  panel.box_2d,
                  page.width as number,
                  page.height as number
                );

                return {
                  label: String(idx + 1),
                  image: croppedPanelBase64.includes(',')
                    ? croppedPanelBase64.split(',')[1]
                    : croppedPanelBase64,
                };
              })
            )
          : [];

        // Call API to analyze storyboard
        // Send numeric labels (1, 2, 3...) to match what AI returns
        const response = await fetch('/api/manga/analyze-storyboard', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            image: base64Data,
            panels: page.panels.map((_, idx) => ({ label: String(idx + 1) })),
            panelCrops,
            apiKey: customApiKey,
            isNsfw,
          }),
        });

        if (!response.ok) {
          const error = await response.json();
          console.error('Storyboard analysis failed:', error);
          continue;
        }

        const result = await response.json();

        // Update panels with storyboard data
        if (result.success && result.panels) {
          const storyboardMap: Record<string, { script: string; cameraComposition?: CameraComposition }> = {};
          result.panels.forEach((p: { label: string; script: string; cameraComposition?: CameraComposition }) => {
            storyboardMap[p.label] = { script: p.script, cameraComposition: p.cameraComposition };
          });


          // Create updated panels with storyboard - match by index position
          const updatedPanels = page.panels.map((panel, idx) => {
            const numericLabel = String(idx + 1); // 1, 2, 3...
            const entry = storyboardMap[numericLabel];
            const script = entry?.script;
            return {
              ...panel,
              storyboard: script
                ? { text: script, cameraComposition: entry?.cameraComposition }
                : panel.storyboard,
            };
          });

          // Update state with storyboard data
          dispatch({
            type: 'SET_PAGE_PANELS',
            id: page.id,
            panels: updatedPanels,
          });

          // Persist to Firestore if page has pageIndex
          if (currentProjectId && page.pageIndex !== undefined) {
            try {
              for (let j = 0; j < updatedPanels.length; j++) {
                const panel = updatedPanels[j];
                if (panel.storyboard) {
                  await saveMangaPanel(currentProjectId, page.pageIndex, j, {
                    box_2d: panel.box_2d,
                    label: panel.label || '',
                    imageRef: panel.imageUrl || '',
                    storyboard: panel.storyboard,
                  });
                }
              }
            } catch (error) {
              console.error('Failed to persist storyboard to Firestore:', error);
            }
          }
        }
      } catch (error) {
        console.error(`Error analyzing page ${page.id}:`, error);
      }
    }

    setIsAnalyzingScript(false);
    setScriptProgress('');

    toast({
      title: 'Transcription complete',
      description: `Analyzed ${pagesWithPanels.length} pages.`,
    });
  }, [isAnalyzingScript, createAnnotatedImage, customApiKey, currentProjectId, toast]);

  // Stable ref to analyzeScriptAll so the completion effect (declared earlier)
  // can auto-transcribe without listing analyzeScriptAll as a dependency, which
  // would hit a temporal-dead-zone error in that effect's dep array.
  const analyzeScriptAllRef = useRef(analyzeScriptAll);
  useEffect(() => {
    analyzeScriptAllRef.current = analyzeScriptAll;
  }, [analyzeScriptAll]);

  // Stable ref so the auto-run effect below can call extractCharactersAll without
  // listing it as a dependency (avoids a temporal-dead-zone error).
  const extractCharactersAllRef = useRef<((opts?: { skipExtracted?: boolean }) => Promise<void>) | null>(null);

  // Extract stable character roster from transcribed panels and persist characterIds +
  // project-level roster to Firestore. `skipExtracted` skips pages where every panel
  // already has characterIds (idempotency guard for auto-runs).
  const extractCharactersAll = useCallback(async (opts?: { skipExtracted?: boolean; artDirection?: string }) => {
    if (isExtractingCharacters) return;

    const pagesWithPanels = stateRef.current.pages.filter(
      (p) => p.status === 'completed' && p.panels.length > 0
    );
    if (pagesWithPanels.length === 0) return;

    if (opts?.skipExtracted) {
      const allHaveIds = pagesWithPanels.every((p) =>
        p.panels.every((panel) => panel.storyboard?.text && panel.characterIds && panel.characterIds.length >= 0)
      );
      if (allHaveIds) return;
    }

    setIsExtractingCharacters(true);
    setExtractProgress('0');

    try {
      // Build flat InputPanel list from all pages. Prefer the panel's existing S3
      // crop URL (panel.imageUrl) so the request body stays small — sending every
      // panel's base64 inline overflows Vercel's 4.5 MB request limit (HTTP 413).
      // Only crop client-side as a fallback for panels without an S3 crop.
      type InputPanel = { panel_id: string; crop_url?: string; crop_image?: string; script_text: string };
      const inputPanels: InputPanel[] = [];

      for (const page of pagesWithPanels) {
        for (let i = 0; i < page.panels.length; i++) {
          const panel = page.panels[i];
          if (!panel.storyboard?.text) continue;

          if (panel.imageUrl) {
            inputPanels.push({
              panel_id: panel.id,
              crop_url: panel.imageUrl,
              script_text: panel.storyboard.text,
            });
            continue;
          }

          // Fallback: no S3 crop — crop from the page preview and send base64.
          if (!page.width || !page.height || !page.previewUrl) continue;
          try {
            const croppedBase64 = await cropPanelFromSource(
              page.previewUrl,
              panel.box_2d,
              page.width,
              page.height
            );
            inputPanels.push({
              panel_id: panel.id,
              crop_image: croppedBase64.includes(',') ? croppedBase64.split(',')[1] : croppedBase64,
              script_text: panel.storyboard.text,
            });
          } catch (e) {
            console.error(`Failed to crop panel ${panel.id} for extraction:`, e);
          }
        }
      }

      if (inputPanels.length === 0) return;

      setExtractProgress(`0/${inputPanels.length}`);

      // Window the panels on the CLIENT, one Gemini call per request, carrying the
      // accumulating roster forward. Processing the whole chapter in a single
      // request runs many sequential Gemini calls server-side and overruns the
      // function timeout (HTTP 504). One window per request keeps each call short
      // and lets us show real progress.
      const EXTRACT_WINDOW_SIZE = 12;
      type RosterMember = { id: string; name: string; description: string; reference_panel_id: string };
      let roster: RosterMember[] = [];
      const assignMap = new Map<string, string[]>();

      for (let start = 0; start < inputPanels.length; start += EXTRACT_WINDOW_SIZE) {
        const window = inputPanels.slice(start, start + EXTRACT_WINDOW_SIZE);

        const response = await fetch('/api/manga/extract-characters', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            roster_so_far: roster,
            panels: window,
            apiKey: customApiKey,
          }),
        });

        if (!response.ok) {
          const err = await response.json().catch(() => ({}));
          throw new Error(err.error || 'Character extraction failed');
        }

        const result = await response.json();
        if (!result.success) throw new Error(result.error || 'Extraction failed');

        const windowResult = result as {
          roster: RosterMember[];
          panel_assignments: { panel_id: string; character_ids: string[] }[];
        };

        roster = windowResult.roster;
        for (const a of windowResult.panel_assignments) {
          assignMap.set(a.panel_id, a.character_ids);
        }

        setExtractProgress(`${Math.min(start + window.length, inputPanels.length)}/${inputPanels.length}`);
      }

      if (currentProjectId) {
        // Persist characterIds to each panel in Firestore
        for (const page of pagesWithPanels) {
          if (page.pageIndex === undefined) continue;
          for (let i = 0; i < page.panels.length; i++) {
            const panel = page.panels[i];
            const ids = assignMap.get(panel.id);
            if (ids !== undefined) {
              await saveMangaPanel(currentProjectId, page.pageIndex, i, {
                box_2d: panel.box_2d,
                label: panel.label || '',
                imageRef: panel.imageUrl || '',
                storyboard: panel.storyboard,
                characterIds: ids,
              });
            }
          }
        }

        // Tight-crop pass: for each roster member, detect a tight character bbox
        // within their reference panel crop and upload the result to S3.
        const cropBase64Map = new Map<string, string>();
        const rosterEntries = await Promise.all(
          roster.map(async (member) => {
            // Find the reference panel's page and box_2d
            let referenceS3Url: string | undefined;
            let refPage: typeof pagesWithPanels[number] | undefined;
            let refPanel: (typeof pagesWithPanels[number]['panels'])[number] | undefined;

            for (const page of pagesWithPanels) {
              const match = page.panels.find((p) => p.id === member.reference_panel_id);
              if (match) {
                refPage = page;
                refPanel = match;
                referenceS3Url = match.imageUrl;
                break;
              }
            }

            // Attempt tight crop + S3 upload
            if (refPage?.previewUrl && refPage.width && refPage.height && refPanel) {
              try {
                // 1. Crop the full panel from the page source
                const panelCropDataUri = await cropPanelFromSource(
                  refPage.previewUrl,
                  refPanel.box_2d,
                  refPage.width,
                  refPage.height
                );
                const panelCropBase64 = panelCropDataUri.includes(',')
                  ? panelCropDataUri.split(',')[1]
                  : panelCropDataUri;

                // 2. Ask Gemini for a tight character bounding box
                const detectRes = await fetch('/api/manga/detect-character-bbox', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({
                    image: panelCropBase64,
                    character_name: member.name,
                    character_description: member.description,
                    apiKey: customApiKey,
                  }),
                });
                const detectData = await detectRes.json() as { success: boolean; box_2d: number[] | null };

                let finalBase64: string;
                if (detectData.success && detectData.box_2d) {
                  // 3. Crop tight within the panel crop
                  finalBase64 = await cropBase64ByBox2d(panelCropBase64, detectData.box_2d);
                } else {
                  finalBase64 = panelCropBase64;
                }

                if (finalBase64) cropBase64Map.set(member.id, finalBase64);

                // 4. Upload tight crop to S3
                const s3Url = await uploadI2VCharacterRefImage(
                  currentProjectId,
                  member.id,
                  finalBase64,
                  'image/jpeg'
                );
                referenceS3Url = s3Url;
              } catch (cropErr) {
                console.warn(`[ImageSplitter] Tight-crop failed for ${member.id}, using panel crop URL:`, cropErr);
              }
            }

            return { id: member.id, name: member.name, description: member.description, referenceS3Url };
          })
        );

        await saveCharacterRoster(currentProjectId, rosterEntries);

        // Auto-suggest palette for the newly extracted roster (non-fatal)
        try {
          // Fill cropBase64Map for characters whose tight-crop was skipped (missing
          // previewUrl / dimensions on reload) by proxy-fetching their S3 panel crop.
          const missingCrops = rosterEntries.filter(
            (e) => !cropBase64Map.has(e.id) && e.referenceS3Url
          );
          if (missingCrops.length > 0) {
            await Promise.all(
              missingCrops.map(async (entry) => {
                try {
                  const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(entry.referenceS3Url!)}`;
                  const res = await fetch(proxyUrl);
                  if (res.ok) {
                    const blob = await res.blob();
                    const base64 = await new Promise<string>((resolve) => {
                      const reader = new FileReader();
                      reader.onload = () => {
                        const dataUrl = reader.result as string;
                        resolve(dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl);
                      };
                      reader.readAsDataURL(blob);
                    });
                    if (base64) cropBase64Map.set(entry.id, base64);
                  }
                } catch {
                  // skip on individual failure
                }
              })
            );
          }

          const paletteCharacters = rosterEntries
            .map((entry) => ({
              id: entry.id,
              name: entry.name,
              description: entry.description ?? '',
              reference_crop: cropBase64Map.get(entry.id) ?? '',
            }))
            .filter((c) => c.reference_crop !== '');

          if (paletteCharacters.length > 0) {
            const paletteRes = await fetch('/api/manga/suggest-palette', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ characters: paletteCharacters, apiKey: customApiKey, artDirection: opts?.artDirection }),
            });
            if (paletteRes.ok) {
              const paletteResult = await paletteRes.json();
              if (paletteResult.success && Array.isArray(paletteResult.palettes)) {
                await updateCharacterPaletteColors(
                  currentProjectId,
                  paletteResult.palettes.map(
                    (p: { character_id: string; colors: { role: string; hex: string }[] }) => ({
                      id: p.character_id,
                      colors: p.colors,
                    })
                  )
                );
              }
            }
          }
        } catch (paletteErr) {
          console.warn('[ImageSplitter] Auto-suggest palette failed (non-fatal):', paletteErr);
        }
      }

      toast({
        title: 'Characters extracted',
        description: `Roster: ${roster.length} character${roster.length !== 1 ? 's' : ''} across ${inputPanels.length} panels.`,
      });
    } catch (error) {
      console.error('Character extraction failed:', error);
      toast({
        variant: 'destructive',
        title: 'Character extraction failed',
        description: String(error),
      });
    } finally {
      setIsExtractingCharacters(false);
      setExtractProgress('');
    }
  }, [isExtractingCharacters, cropPanelFromSource, customApiKey, currentProjectId, toast]);

  useEffect(() => {
    extractCharactersAllRef.current = extractCharactersAll;
  }, [extractCharactersAll]);

  // Auto-run character extraction after a full transcription pass completes.
  // Fires only when isAnalyzingScript flips from true → false, guarded by skipExtracted.
  const prevIsAnalyzingScriptRef = useRef(false);
  useEffect(() => {
    const wasAnalyzing = prevIsAnalyzingScriptRef.current;
    prevIsAnalyzingScriptRef.current = isAnalyzingScript;
    if (wasAnalyzing && !isAnalyzingScript) {
      void extractCharactersAllRef.current?.({ skipExtracted: true });
    }
  }, [isAnalyzingScript]);

  // Re-transcribe a single panel. Factored from analyzeScriptAll but with
  // exactly one entry in `panels`/`panelCrops`. The crop and the panels entry
  // share the same numeric label — that panel's 1-based index within the page —
  // so the API response maps back to this exact panel (analyzeScriptAll keys
  // panels by position, not by panel.label).
  const analyzeScriptForPanel = useCallback(async (pageId: string, panelId: string) => {
    // Don't overlap a full-page transcription pass.
    if (isAnalyzingScript || retranscribingPanelId) return;

    const page = stateRef.current.pages.find((p) => p.id === pageId);
    if (!page) return;

    const panelIndex = page.panels.findIndex((p) => p.id === panelId);
    if (panelIndex === -1) return;
    const panel = page.panels[panelIndex];

    if (!page.width || !page.height || !page.previewUrl) {
      toast({
        variant: 'destructive',
        title: 'Cannot transcribe panel',
        description: 'This page is missing image dimensions. Re-detect panels first.',
      });
      return;
    }

    setRetranscribingPanelId(panelId);

    try {
      // Annotated whole-page image (the route keys off the crop + label).
      const annotatedImageBase64 = await createAnnotatedImage(page);
      if (!annotatedImageBase64) {
        throw new Error('Failed to create annotated image');
      }
      const base64Data = annotatedImageBase64.includes(',')
        ? annotatedImageBase64.split(',')[1]
        : annotatedImageBase64;

      // Use the panel's 1-based position as the label for both the crop and the
      // panels entry so the response maps back correctly.
      const label = String(panelIndex + 1);

      const croppedPanelBase64 = await cropPanelFromSource(
        page.previewUrl,
        panel.box_2d,
        page.width,
        page.height
      );
      const panelCrops = [
        {
          label,
          image: croppedPanelBase64.includes(',')
            ? croppedPanelBase64.split(',')[1]
            : croppedPanelBase64,
        },
      ];

      const response = await fetch('/api/manga/analyze-storyboard', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image: base64Data,
          panels: [{ label }],
          panelCrops,
          apiKey: customApiKey,
          isNsfw,
        }),
      });

      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        console.error('Single-panel storyboard analysis failed:', error);
        throw new Error('Storyboard analysis failed');
      }

      const result = await response.json();
      if (!result.success || !result.panels) {
        throw new Error('Storyboard analysis returned no panels');
      }

      const match = (
        result.panels as { label: string; script: string; cameraComposition?: CameraComposition }[]
      ).find((p) => p.label === label);
      const script = match?.script;
      if (!script) {
        throw new Error('No script returned for this panel');
      }
      const cameraComposition = match?.cameraComposition;

      // Dispatch the storyboard update for this specific page (do not rely on
      // activePageId).
      dispatch({ type: 'UPDATE_PANEL_STORYBOARD', pageId, panelId, text: script, cameraComposition });

      // Persist to Firestore if the page has a pageIndex.
      if (currentProjectId && page.pageIndex !== undefined) {
        try {
          await saveMangaPanel(currentProjectId, page.pageIndex, panelIndex, {
            box_2d: panel.box_2d,
            label: panel.label || '',
            imageRef: panel.imageUrl || '',
            storyboard: { text: script, cameraComposition },
          });
        } catch (error) {
          console.error('Failed to persist re-transcribed panel to Firestore:', error);
        }
      }

      toast({
        title: 'Panel re-transcribed',
        description: `Updated transcription for panel ${label}.`,
      });
    } catch (error) {
      console.error(`Error re-transcribing panel ${panelId}:`, error);
      toast({
        variant: 'destructive',
        title: 'Re-transcribe failed',
        description: error instanceof Error ? error.message : 'Unknown error.',
      });
    } finally {
      setRetranscribingPanelId(null);
    }
  }, [
    isAnalyzingScript,
    retranscribingPanelId,
    createAnnotatedImage,
    cropPanelFromSource,
    customApiKey,
    isNsfw,
    currentProjectId,
    toast,
  ]);

  // Derived state
  const hasResults = state.pages.some((p) => p.panels.length > 0);
  const pendingCount = state.pages.filter((p) => p.status === 'pending').length;
  const activePage = state.pages.find((p) => p.id === state.activePageId);

  return {
    // State
    state,

    // Derived state
    hasResults,
    pendingCount,
    activePage,

    // Transcription state
    isAnalyzingScript,
    scriptProgress,
    retranscribingPanelId,

    // Character extraction state
    isExtractingCharacters,
    extractProgress,

    // PDF parsing state
    pdfParseProgress,
    // Upload persist (S3 + Firestore) state
    uploadPersistProgress,

    // Padding state
    panelPadding,
    setPanelPadding,

    // Actions
    upload,
    process,
    cancelProcessing,
    remove,
    clear,
    resetAnalyzedData,
    clearActivePagePanels,
    setReadingDirection,
    setActivePage,
    addPanel,
    deletePanel,
    updatePanel,
    cropAndUpdatePanelImage,
    updatePanelStoryboard,
    applyPaddingToActivePage,
    downloadZip,
    exportJSON,
    saveToStageResult,
    analyzeScriptAll,
    analyzeScriptForPanel,
    extractCharactersAll,
    cropPanelFromSource,
  };
}
