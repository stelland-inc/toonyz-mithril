import { useReducer, useCallback, useEffect, useRef, useState } from 'react';
import JSZip from 'jszip';
import { webtoonReframeReducer, initialState } from './reducer';
import type { WebtoonPanelState, WebtoonPageState, BubbleItem, PanelBBox } from './types';
import { useWebtoonReframeOrchestrator } from './useWebtoonReframeOrchestrator';
import { getMangaPages, getMangaPanels } from '../../services/firestore/imageSplitter';
import type { MangaPageDocument, MangaPanelDocument } from '../../services/firestore/types';
import {
  getPanelColorizerPanels,
} from '../../services/firestore/panelColorizer';
import {
  getWebtoonBubbles,
  saveWebtoonBubbles,
  normalizeBubble,
} from '../../services/firestore/webtoonBubbles';
import {
  getWebtoonReframe,
  saveWebtoonReframe,
  deleteAllWebtoonReframes,
  deleteWebtoonReframe,
} from '../../services/firestore/webtoonReframe';
import { uploadWebtoonReframeFramedImage } from '../../services/s3/images';
import { rebakeContainedPanel, frameFractions } from './rebake';
import { useMithril } from '../../MithrilContext';

interface UseWebtoonReframeOptions {
  projectId: string;
  isNsfw?: boolean;
}

function box2dToPanelBBox(page: MangaPageDocument, panel: MangaPanelDocument): PanelBBox | null {
  if (!Array.isArray(panel.box_2d) || panel.box_2d.length !== 4) {
    return null;
  }

  const [yminRaw, xminRaw, ymaxRaw, xmaxRaw] = panel.box_2d;
  if ([yminRaw, xminRaw, ymaxRaw, xmaxRaw].some((value) => !Number.isFinite(value))) {
    return null;
  }

  const width = page.width || 1000;
  const height = page.height || 1000;
  const ymin = Math.max(0, Math.min(1000, yminRaw));
  const xmin = Math.max(0, Math.min(1000, xminRaw));
  const ymax = Math.max(ymin, Math.min(1000, ymaxRaw));
  const xmax = Math.max(xmin, Math.min(1000, xmaxRaw));

  const x = Math.round((xmin * width) / 1000);
  const y = Math.round((ymin * height) / 1000);
  const right = Math.round((xmax * width) / 1000);
  const bottom = Math.round((ymax * height) / 1000);

  return {
    x,
    y,
    w: Math.max(1, right - x),
    h: Math.max(1, bottom - y),
  };
}

function getPagePanelBboxes(
  page: MangaPageDocument,
  panelsByPage: Map<number, MangaPanelDocument[]>
): PanelBBox[] {
  return (panelsByPage.get(page.pageIndex) ?? [])
    .map((panel) => box2dToPanelBBox(page, panel))
    .filter((bbox): bbox is PanelBBox => bbox !== null);
}

export function useWebtoonReframe({ projectId, isNsfw = false }: UseWebtoonReframeOptions) {
  const [state, dispatch] = useReducer(webtoonReframeReducer, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;

  const activeJobsRef = useRef<
    Map<string, { jobId: string; type: 'bubble' | 'reframe' }>
  >(new Map());

  const [dataReady, setDataReady] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const loadCancelledRef = useRef(false);

  const { customApiKey } = useMithril();

  // ── Handle bubble-detect completion: fetch result and persist ────────
  const handleBubbleDetectComplete = useCallback(
    async (pageIndex: number, jobId: string) => {
      try {
        const response = await fetch(
          `/api/webtoon-bubble-detect/orchestrator/status?jobId=${encodeURIComponent(jobId)}`
        );
        if (!response.ok) return;
        const data = await response.json();
        // Backend returns snake_case bubble fields; normalize to the camelCase
        // BubbleItem contract before storing/using them.
        const bubbles = ((data.bubbles ?? []) as BubbleItem[]).map(normalizeBubble);
        // The backend persists bubbles durably to the same page doc. Only
        // overwrite state/Firestore when we actually got bubbles back, so a
        // late status refetch with a cleared result can't clobber good data
        // with an empty array.
        if (bubbles.length === 0) {
          dispatch({ type: 'UPDATE_PAGE', pageIndex, updates: { bubbleStatus: 'completed' } });
          return;
        }
        dispatch({ type: 'UPDATE_PAGE', pageIndex, updates: { bubbles, bubbleStatus: 'completed' } });
        await saveWebtoonBubbles(projectId, pageIndex, bubbles);
      } catch (err) {
        console.error('Failed to fetch bubble detect result:', err);
      }
    },
    [projectId]
  );

  const {
    pendingUpdates,
    clearPendingUpdates,
    applyUpdate,
    submitBubbleDetectJob,
    submitReframeJob,
    cancelJob,
  } = useWebtoonReframeOrchestrator({
    projectId: projectId || null,
    dispatch,
    onBubbleDetectComplete: handleBubbleDetectComplete,
    enabled: !!projectId,
  });

  // Apply pending updates from initial Firestore snapshot once data is loaded
  useEffect(() => {
    if (!dataReady) return;
    if (pendingUpdates.length === 0) return;
    pendingUpdates.forEach((update) => {
      const isTerminal =
        update.status === 'completed' ||
        update.status === 'failed' ||
        update.status === 'cancelled';
      if (!isTerminal) {
        const key =
          update.jobType === 'webtoon_bubble_detect'
            ? `bubble_${update.pageIndex}`
            : `panel_${update.panelIndex}`;
        activeJobsRef.current.set(key, {
          jobId: update.jobId,
          type: update.jobType === 'webtoon_bubble_detect' ? 'bubble' : 'reframe',
        });
      }
      applyUpdate(update);
    });
    clearPendingUpdates();
  }, [dataReady, pendingUpdates, applyUpdate, clearPendingUpdates]);

  // ── Load source data + restore persisted state ───────────────────────────
  const loadData = useCallback(async () => {
    if (!projectId) return;
    setDataReady(false);
    activeJobsRef.current.clear();
    dispatch({ type: 'SET_PAGES', pages: [] });
    dispatch({ type: 'SET_PANELS', panels: [] });

    try {
      const savedBubbles = await getWebtoonBubbles(projectId);
      if (loadCancelledRef.current) return;

      const savedReframes = await getWebtoonReframe(projectId);
      if (loadCancelledRef.current) return;

      let panels: WebtoonPanelState[] = [];
      const colorizerPanels = await getPanelColorizerPanels(projectId);
      if (loadCancelledRef.current) return;

      const allMangaPages = await getMangaPages(projectId);
      if (loadCancelledRef.current) return;

      const panelsByPage = new Map<number, MangaPanelDocument[]>();
      for (const page of allMangaPages) {
        const pagePanels = await getMangaPanels(projectId, page.pageIndex);
        if (loadCancelledRef.current) return;
        panelsByPage.set(page.pageIndex, pagePanels);
      }

      if (colorizerPanels.length > 0) {
        panels = colorizerPanels
          .filter((cp) => !!cp.originalImageRef)
          .map((cp, idx) => {
            const savedReframe = savedReframes.find((r) => r.panelIndex === idx);
            return {
              panelIndex: idx,
              pageIndex: 0,
              sourceImageRef: cp.resultImageRef || cp.originalImageRef,
              reframeJobId: savedReframe?.reframeJobId,
              reframeStatus: savedReframe?.reframeStatus,
              reframedImageRef: savedReframe?.reframedImageRef,
              imageUrl: savedReframe?.imageUrl,
              placement: savedReframe?.placement,
              baseImageRef: savedReframe?.baseImageRef,
              basePlacement: savedReframe?.basePlacement,
              containScaleX: savedReframe?.containScaleX,
              containScaleY: savedReframe?.containScaleY,
            } satisfies WebtoonPanelState;
          });
      } else {
        let panelIdx = 0;
        for (const page of allMangaPages) {
          const pagePanels = panelsByPage.get(page.pageIndex) ?? [];
          for (const mp of pagePanels) {
            if (!mp.imageRef) continue;
            const savedReframe = savedReframes.find(
              (r) => r.panelIndex === panelIdx
            );
            panels.push({
              panelIndex: panelIdx,
              pageIndex: page.pageIndex,
              sourceImageRef: mp.imageRef,
              reframeJobId: savedReframe?.reframeJobId,
              reframeStatus: savedReframe?.reframeStatus,
              reframedImageRef: savedReframe?.reframedImageRef,
              imageUrl: savedReframe?.imageUrl,
              placement: savedReframe?.placement,
              baseImageRef: savedReframe?.baseImageRef,
              basePlacement: savedReframe?.basePlacement,
              containScaleX: savedReframe?.containScaleX,
              containScaleY: savedReframe?.containScaleY,
            });
            panelIdx++;
          }
        }
      }

      if (loadCancelledRef.current) return;
      dispatch({ type: 'SET_PANELS', panels });

      const pages: WebtoonPageState[] = allMangaPages
        .filter((mp) => !!mp.imageRef)
        .map((mp) => ({
          pageIndex: mp.pageIndex,
          pageImageRef: mp.imageRef as string,
          panelBboxes: getPagePanelBboxes(mp, panelsByPage),
          bubbles: savedBubbles[mp.pageIndex],
          bubbleStatus: savedBubbles[mp.pageIndex]?.length ? 'completed' : undefined,
        }));
      if (!loadCancelledRef.current) {
        dispatch({ type: 'SET_PAGES', pages });
      }
    } catch (err) {
      console.error('Failed to load WebtoonReframe data:', err);
    } finally {
      if (!loadCancelledRef.current) {
        setDataReady(true);
      }
    }
  }, [projectId]);

  useEffect(() => {
    loadCancelledRef.current = false;
    loadData();
    return () => { loadCancelledRef.current = true; };
  }, [loadData]);

  // ── Refresh sources: delete all reframe results and reload ────────────
  const refreshSources = useCallback(async () => {
    if (!projectId) return;
    setIsRefreshing(true);
    try {
      await deleteAllWebtoonReframes(projectId);
      loadCancelledRef.current = false;
      await loadData();
    } finally {
      setIsRefreshing(false);
    }
  }, [projectId, loadData]);

  // ── Run bubble detection ──────────────────────────────────────────────
  // By default skips pages already detected/in-flight (used by the combined
  // "Reframe All" flow). Pass { force: true } to re-detect every page — e.g.
  // the explicit "Detect Bubbles" button, so a user can re-run after a bad/
  // empty result.
  const runDetection = useCallback(async (options?: { force?: boolean }) => {
    const force = options?.force ?? false;
    const pages = stateRef.current.pages;
    if (pages.length === 0) return;

    dispatch({ type: 'SET_DETECTING', isDetecting: true });
    try {
      for (const page of pages) {
        const inFlight =
          page.bubbleStatus === 'generating' ||
          page.bubbleStatus === 'pending' ||
          page.bubbleStatus === 'preparing';
        // Always skip in-flight jobs; skip completed ones only when not forced.
        if (inFlight || (!force && page.bubbleStatus === 'completed')) {
          continue;
        }
        try {
          const result = await submitBubbleDetectJob({
            projectId,
            pageIndex: page.pageIndex,
            pageImageRef: page.pageImageRef,
            panelBboxes: page.panelBboxes,
            apiKey: customApiKey || undefined,
          });
          const key = `bubble_${page.pageIndex}`;
          activeJobsRef.current.set(key, { jobId: result.jobId, type: 'bubble' });
          dispatch({
            type: 'UPDATE_PAGE',
            pageIndex: page.pageIndex,
            updates: { bubbleJobId: result.jobId, bubbleStatus: 'pending' },
          });
        } catch (err) {
          console.error(`Failed to submit bubble detect for page ${page.pageIndex}:`, err);
        }
      }
    } finally {
      dispatch({ type: 'SET_DETECTING', isDetecting: false });
    }
  }, [projectId, submitBubbleDetectJob, customApiKey]);

  // ── Run reframe jobs ──────────────────────────────────────────────────
  const runReframe = useCallback(
    async (singlePanelIndex?: number) => {
      const panels = stateRef.current.panels;
      const targetPanels =
        singlePanelIndex !== undefined
          ? panels.filter((p) => p.panelIndex === singlePanelIndex)
          : panels.filter(
              (p) =>
                p.reframeStatus !== 'completed' &&
                p.reframeStatus !== 'generating' &&
                p.reframeStatus !== 'pending' &&
                p.reframeStatus !== 'preparing'
            );

      if (targetPanels.length === 0) return;

      if (singlePanelIndex === undefined) {
        dispatch({ type: 'SET_REFRAMING', isReframing: true });
      }

      try {
        for (const panel of targetPanels) {
          const correspondingPage = stateRef.current.pages.find(
            (pg) => pg.pageIndex === panel.pageIndex
          );
          const bubbles = correspondingPage?.bubbles ?? [];

          try {
            const result = await submitReframeJob({
              projectId,
              panelIndex: panel.panelIndex,
              pageIndex: panel.pageIndex,
              sourceImageRef: panel.sourceImageRef,
              targetWidth: stateRef.current.targetWidth,
              targetAspectRatio: stateRef.current.targetAspectRatio,
              stylePrompt: stateRef.current.stylePrompt,
              bubbles,
              apiKey: customApiKey || undefined,
              isNsfw,
            });
            const key = `panel_${panel.panelIndex}`;
            activeJobsRef.current.set(key, { jobId: result.jobId, type: 'reframe' });
            dispatch({
              type: 'UPDATE_PANEL',
              panelIndex: panel.panelIndex,
              updates: {
                reframeJobId: result.jobId,
                reframeStatus: 'pending',
                // Drop any prior manual-resize snapshot: the incoming reframe
                // produces a new canonical image, so the old base/sizes are stale.
                baseImageRef: undefined,
                basePlacement: undefined,
                containScaleX: undefined,
                containScaleY: undefined,
              },
            });
            // Persist job id to Firestore (and clear the stale resize snapshot).
            await saveWebtoonReframe(projectId, panel.pageIndex, panel.panelIndex, {
              reframeJobId: result.jobId,
              reframeStatus: 'pending',
              sourceImageRef: panel.sourceImageRef,
              baseImageRef: null,
              basePlacement: null,
              containScaleX: null,
              containScaleY: null,
            }).catch(console.error);
          } catch (err) {
            console.error(
              `Failed to submit reframe for panel ${panel.panelIndex}:`,
              err
            );
            dispatch({
              type: 'UPDATE_PANEL',
              panelIndex: panel.panelIndex,
              updates: { reframeStatus: 'failed' },
            });
          }
        }
      } finally {
        if (singlePanelIndex === undefined) {
          dispatch({ type: 'SET_REFRAMING', isReframing: false });
        }
      }
    },
    [projectId, submitReframeJob, customApiKey, isNsfw]
  );

  // ── Retry a single panel ─────────────────────────────────────────────
  const retryPanel = useCallback(
    async (panelIndex: number) => {
      dispatch({
        type: 'UPDATE_PANEL',
        panelIndex,
        updates: { reframeStatus: undefined },
      });
      await runReframe(panelIndex);
    },
    [runReframe]
  );

  // ── Clear a single panel's reframe result ────────────────────────────
  const clearPanel = useCallback(
    async (panelIndex: number) => {
      const panel = stateRef.current.panels.find((p) => p.panelIndex === panelIndex);
      if (!panel) return;
      dispatch({
        type: 'UPDATE_PANEL',
        panelIndex,
        updates: {
          reframeJobId: undefined,
          reframeStatus: undefined,
          reframedImageRef: undefined,
          imageUrl: undefined,
          placement: undefined,
          baseImageRef: undefined,
          basePlacement: undefined,
          containScaleX: undefined,
          containScaleY: undefined,
        },
      });
      await deleteWebtoonReframe(projectId, panel.pageIndex, panelIndex).catch(console.error);
    },
    [projectId]
  );

  // ── Manually resize the panel art within its white portrait frame ─────
  // wFrac/hFrac are 0–1: the fraction of the frame WIDTH and HEIGHT the art
  // occupies, set independently (so the art can be stretched horizontally and
  // vertically on its own). The first adjustment snapshots the current canonical
  // reframe as the immutable re-bake source, so repeated resizing never compounds
  // quality loss.
  const adjustPanelSize = useCallback(
    async (panelIndex: number, wFrac: number, hFrac: number) => {
      const panel = stateRef.current.panels.find((p) => p.panelIndex === panelIndex);
      if (!panel) return;

      // Resolve the canonical source: a prior snapshot if present, otherwise the
      // current completed reframe (which is itself canonical).
      const baseRef = panel.baseImageRef ?? panel.imageUrl ?? panel.reframedImageRef;
      const basePlacement = panel.basePlacement ?? panel.placement;
      if (!baseRef || !basePlacement) {
        console.warn(
          `Panel ${panelIndex} has no placement to resize (older data — re-reframe first).`
        );
        return;
      }

      const w = Math.max(0.05, Math.min(1, wFrac));
      const h = Math.max(0.05, Math.min(1, hFrac));
      dispatch({
        type: 'UPDATE_PANEL',
        panelIndex,
        updates: { containScaleX: w, containScaleY: h },
      });

      try {
        const baseUrl = baseRef.startsWith('http')
          ? `/api/mithril/s3/proxy?url=${encodeURIComponent(baseRef)}`
          : baseRef;
        const { blob, placement, width, height } = await rebakeContainedPanel(
          baseUrl,
          basePlacement,
          w,
          h
        );

        const { url, key } = await uploadWebtoonReframeFramedImage(
          projectId,
          panel.pageIndex,
          panelIndex,
          Math.round(w * 100),
          Math.round(h * 100),
          blob
        );

        dispatch({
          type: 'UPDATE_PANEL',
          panelIndex,
          updates: {
            reframedImageRef: key,
            imageUrl: url,
            placement,
            imageW: width,
            imageH: height,
            // Persist the snapshot so future re-bakes use the canonical source.
            baseImageRef: baseRef,
            basePlacement,
            containScaleX: w,
            containScaleY: h,
          },
        });

        await saveWebtoonReframe(projectId, panel.pageIndex, panelIndex, {
          reframedImageRef: key,
          imageUrl: url,
          reframeStatus: 'completed',
          placement,
          imageW: width,
          imageH: height,
          baseImageRef: baseRef,
          basePlacement,
          containScaleX: w,
          containScaleY: h,
        }).catch(console.error);
      } catch (err) {
        console.error(`Failed to resize panel ${panelIndex}:`, err);
      }
    },
    [projectId]
  );

  // ── Cancel all active jobs ────────────────────────────────────────────
  const cancelAll = useCallback(async () => {
    const cancelPromises: Promise<void>[] = [];
    activeJobsRef.current.forEach(({ jobId, type }) => {
      cancelPromises.push(cancelJob(jobId, type).catch(console.error));
    });
    await Promise.all(cancelPromises);
    activeJobsRef.current.clear();
  }, [cancelJob]);

  // ── Download all completed reframed panels as ZIP ────────────────────
  const downloadAll = useCallback(async () => {
    const completedPanels = stateRef.current.panels.filter(
      (p) => p.reframeStatus === 'completed' && (p.imageUrl || p.reframedImageRef)
    );
    if (completedPanels.length === 0) return;

    const zip = new JSZip();
    const usedNames = new Set<string>();

    for (const panel of completedPanels) {
      const rawUrl = panel.imageUrl || panel.reframedImageRef;
      if (!rawUrl) continue;

      let baseName = `panel_${panel.panelIndex + 1}`;
      let fileName = `${baseName}-reframed.png`;
      let counter = 1;
      while (usedNames.has(fileName)) {
        fileName = `${baseName}-reframed-${counter}.png`;
        counter++;
      }
      usedNames.add(fileName);

      try {
        const fetchUrl = rawUrl.startsWith('http')
          ? `/api/mithril/s3/proxy?url=${encodeURIComponent(rawUrl)}`
          : rawUrl;
        const response = await fetch(fetchUrl);
        if (!response.ok) continue;
        const blob = await response.blob();
        zip.file(fileName, blob);
      } catch (err) {
        console.error(`Failed to fetch panel ${panel.panelIndex} for ZIP:`, err);
      }
    }

    try {
      const content = await zip.generateAsync({ type: 'blob' });
      const url = URL.createObjectURL(content);
      const a = document.createElement('a');
      a.href = url;
      a.download = `reframed-panels-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to generate ZIP:', err);
    }
  }, []);

  const completedCount = state.panels.filter(
    (p) => p.reframeStatus === 'completed'
  ).length;
  const hasResults = completedCount > 0;

  return {
    state,
    dispatch,
    runDetection,
    runReframe,
    retryPanel,
    clearPanel,
    adjustPanelSize,
    cancelAll,
    downloadAll,
    refreshSources,
    isRefreshing,
    isLoading: !dataReady,
    completedCount,
    hasResults,
  };
}
