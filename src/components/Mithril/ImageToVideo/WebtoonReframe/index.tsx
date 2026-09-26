"use client";

import React, { useCallback, useEffect, useState } from 'react';
import { useWebtoonReframe } from './useWebtoonReframe';
import { useMithril } from '../../MithrilContext';
import { getProjectTypeConfig } from '../../config/projectTypes';
import { frameFractions } from './rebake';
import type { WebtoonPanelState, WebtoonPlacement } from './types';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Slider } from '@/components/shadcnUI/Slider';

/** One labeled resize slider (width or height). */
function AxisSlider({
  label,
  pct,
  disabled,
  onInput,
  onCommit,
}: {
  label: string;
  pct: number;
  disabled: boolean;
  onInput: (pct: number) => void;
  onCommit: (pct: number) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-[10px] text-gray-500 dark:text-gray-400 w-3">{label}</span>
      <Slider
        min={20}
        max={100}
        step={5}
        value={[pct]}
        disabled={disabled}
        onValueChange={([v]) => onInput(v)}
        onValueCommit={([v]) => onCommit(v)}
        className="flex-1 data-[disabled]:opacity-50"
      />
      <span className="text-[10px] tabular-nums text-gray-600 dark:text-gray-300 w-8 text-right">
        {pct}%
      </span>
    </div>
  );
}

/**
 * Independent width/height resize of the panel art within its white portrait
 * frame. Each slider is a fraction of the frame dimension. Re-bakes on release
 * (not on every drag tick) so we don't spam S3 uploads while dragging. Defaults
 * come from the canonical "contain" size when the panel hasn't been resized yet.
 */
function ResizeControls({
  panelIndex,
  basePlacement,
  containScaleX,
  containScaleY,
  onAdjustSize,
}: {
  panelIndex: number;
  basePlacement: WebtoonPlacement;
  containScaleX?: number;
  containScaleY?: number;
  onAdjustSize: (panelIndex: number, wFrac: number, hFrac: number) => Promise<void>;
}) {
  const defaults = frameFractions(basePlacement);
  const committedW = Math.round((containScaleX ?? defaults.wFrac) * 100);
  const committedH = Math.round((containScaleY ?? defaults.hFrac) * 100);

  const [wPct, setWPct] = useState(committedW);
  const [hPct, setHPct] = useState(committedH);
  const [busy, setBusy] = useState(false);

  // Resync when the stored size changes elsewhere (reload, re-reframe reset),
  // but not mid-rebake.
  useEffect(() => {
    if (!busy) {
      setWPct(committedW);
      setHPct(committedH);
    }
  }, [committedW, committedH, busy]);

  const commit = useCallback(
    async (w: number, h: number) => {
      setBusy(true);
      try {
        await onAdjustSize(panelIndex, w / 100, h / 100);
      } finally {
        setBusy(false);
      }
    },
    [onAdjustSize, panelIndex]
  );

  return (
    <div className="px-3 py-2 border-t border-gray-200 dark:border-gray-700 space-y-1.5">
      <div className="flex items-center justify-between">
        <span className="text-[10px] font-medium text-gray-500 dark:text-gray-400">
          Resize art
        </span>
        {busy && (
          <span className="inline-block w-3 h-3 border border-indigo-500 border-t-transparent rounded-full animate-spin" />
        )}
      </div>
      <AxisSlider
        label="W"
        pct={wPct}
        disabled={busy}
        onInput={setWPct}
        onCommit={(w) => commit(w, hPct)}
      />
      <AxisSlider
        label="H"
        pct={hPct}
        disabled={busy}
        onInput={setHPct}
        onCommit={(h) => commit(wPct, h)}
      />
    </div>
  );
}

function StatusBadge({ status }: { status: string | undefined }) {
  if (!status || status === 'idle') return null;

  const variants: Record<string, string> = {
    pending: 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400 animate-pulse',
    preparing: 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400 animate-pulse',
    generating: 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 animate-pulse',
    uploading: 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 animate-pulse',
    retrying: 'bg-orange-100 dark:bg-orange-900/30 text-orange-700 dark:text-orange-400 animate-pulse',
    completed: 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400',
    failed: 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400',
    cancelled: 'bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400',
  };

  const label: Record<string, string> = {
    pending: 'Queued',
    preparing: 'Preparing',
    generating: 'Generating',
    uploading: 'Uploading',
    retrying: 'Retrying',
    completed: 'Completed',
    failed: 'Failed',
    cancelled: 'Cancelled',
  };

  const className = variants[status] ?? 'bg-gray-100 text-gray-600';
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${className}`}>
      {label[status] ?? status}
    </span>
  );
}

function PanelCard({
  panel,
  bubbleStatus,
  onRetry,
  onReframe,
  onClear,
  onAdjustSize,
}: {
  panel: WebtoonPanelState;
  bubbleStatus?: string;
  onRetry: (panelIndex: number) => void;
  onReframe: (panelIndex: number) => void;
  onClear: (panelIndex: number) => void;
  onAdjustSize: (panelIndex: number, wFrac: number, hFrac: number) => Promise<void>;
}) {
  const sourceSrc = panel.sourceImageRef?.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(panel.sourceImageRef)}`
    : panel.sourceImageRef;

  const rawResultUrl = panel.imageUrl || panel.reframedImageRef;
  // The backend writes every reframe to a deterministic S3 key, so re-reframing a
  // panel yields the exact same URL string. Without a cache-buster the <img> src
  // never changes and the browser keeps showing the stale cached image until a full
  // page reload. Key the bust on reframeJobId, which is unique per run.
  const cacheBust = panel.reframeJobId
    ? `cb=${encodeURIComponent(panel.reframeJobId)}`
    : '';
  const resultSrc = rawResultUrl
    ? rawResultUrl.startsWith('http')
      ? `/api/mithril/s3/proxy?url=${encodeURIComponent(rawResultUrl)}${cacheBust ? `&${cacheBust}` : ''}`
      : `${rawResultUrl}${cacheBust ? `${rawResultUrl.includes('?') ? '&' : '?'}${cacheBust}` : ''}`
    : undefined;

  const isGenerating =
    panel.reframeStatus === 'pending' ||
    panel.reframeStatus === 'preparing' ||
    panel.reframeStatus === 'generating' ||
    panel.reframeStatus === 'uploading' ||
    panel.reframeStatus === 'retrying';

  return (
    <div className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden flex flex-col">
      {/* Card header */}
      <div className="flex items-center justify-between px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border-b border-gray-200 dark:border-gray-700">
        <span className="text-xs font-medium text-gray-600 dark:text-gray-400">
          Panel {panel.panelIndex + 1}
        </span>
        <div className="flex items-center gap-1.5">
          <StatusBadge status={panel.reframeStatus} />
          {panel.reframeStatus === 'failed' && (
            <Button
              onClick={() => onRetry(panel.panelIndex)}
              className="h-auto text-xs px-2 py-0.5 text-white bg-blue-500 hover:bg-blue-600 rounded"
            >
              Retry
            </Button>
          )}
          {!isGenerating && panel.sourceImageRef && (
            <Button
              onClick={() => onReframe(panel.panelIndex)}
              className="h-auto text-xs px-2 py-0.5 text-white bg-[#619CD1] hover:bg-[#4A84BA] rounded"
            >
              Reframe
            </Button>
          )}
          {!isGenerating && (panel.reframeStatus || panel.reframedImageRef || panel.imageUrl) && (
            <Button
              variant="ghost"
              onClick={() => onClear(panel.panelIndex)}
              className="h-auto text-xs px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 rounded"
            >
              Clear
            </Button>
          )}
        </div>
      </div>

      {/* Images */}
      <div className="grid grid-cols-2 gap-0 flex-1">
        {/* Source */}
        <div className="border-r border-gray-200 dark:border-gray-700">
          <div className="px-2 py-1 bg-gray-100 dark:bg-gray-900/40 flex items-center justify-center gap-1.5">
            <span className="text-[10px] text-gray-400">Source</span>
            {bubbleStatus && bubbleStatus !== 'completed' && bubbleStatus !== 'failed' && bubbleStatus !== 'cancelled' && (
              <span className="flex items-center gap-1 text-[10px] text-purple-600 dark:text-purple-400">
                <span className="w-2 h-2 border border-purple-500 border-t-transparent rounded-full animate-spin inline-block" />
                bubbles
              </span>
            )}
            {bubbleStatus === 'completed' && (
              <span className="text-[10px] text-green-600 dark:text-green-400">✓ bubbles</span>
            )}
          </div>
          <div className="aspect-[3/4] bg-gray-100 dark:bg-gray-900 flex items-center justify-center overflow-hidden">
            {sourceSrc ? (
              <img
                src={sourceSrc}
                alt={`Panel ${panel.panelIndex + 1} source`}
                loading="lazy"
                decoding="async"
                className="max-w-full max-h-full object-contain"
              />
            ) : (
              <span className="text-xs text-gray-400">No source</span>
            )}
          </div>
        </div>

        {/* Reframed */}
        <div>
          <div className="px-2 py-1 bg-gray-100 dark:bg-gray-900/40 text-center">
            <span className="text-[10px] text-gray-400">Reframed</span>
          </div>
          <div className="aspect-[3/4] bg-gray-100 dark:bg-gray-900 flex items-center justify-center overflow-hidden">
            {isGenerating ? (
              <div className="flex flex-col items-center gap-2">
                <div className="w-6 h-6 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
                <span className="text-xs text-gray-400">Processing...</span>
              </div>
            ) : resultSrc ? (
              <img
                src={resultSrc}
                alt={`Panel ${panel.panelIndex + 1} reframed`}
                loading="lazy"
                decoding="async"
                className="max-w-full max-h-full object-contain"
              />
            ) : panel.reframeStatus === 'failed' ? (
              <span className="text-xs text-red-400 px-2 text-center">Failed</span>
            ) : (
              <span className="text-xs text-gray-400">Not processed</span>
            )}
          </div>
        </div>
      </div>

      {/* Resize control — independent W/H of the art within the white frame */}
      {!isGenerating && resultSrc && (panel.basePlacement || panel.placement) && (
        <ResizeControls
          panelIndex={panel.panelIndex}
          basePlacement={(panel.basePlacement || panel.placement) as WebtoonPlacement}
          containScaleX={panel.containScaleX}
          containScaleY={panel.containScaleY}
          onAdjustSize={onAdjustSize}
        />
      )}
    </div>
  );
}

export default function WebtoonReframe() {
  const { currentProjectId, projectType } = useMithril();
  const projectId = currentProjectId || '';
  const isNsfw = getProjectTypeConfig(projectType).isNsfw;

  const {
    state,
    dispatch,
    runDetection,
    runReframe,
    retryPanel,
    clearPanel,
    adjustPanelSize,
    downloadAll,
    refreshSources,
    isRefreshing,
    isLoading,
    completedCount,
    hasResults,
  } = useWebtoonReframe({ projectId, isNsfw });

  const {
    pages,
    panels,
    targetWidth,
    isDetecting,
    isReframing,
  } = state;

  const handleRunAll = useCallback(async () => {
    await runDetection();
    await runReframe();
  }, [runDetection, runReframe]);

  const detectedBubbleCount = pages.reduce(
    (sum, p) => sum + (p.bubbles?.length ?? 0),
    0
  );
  const pagesDetected = pages.filter((p) => p.bubbleStatus === 'completed').length;
  const pagesDetecting = pages.filter((p) =>
    p.bubbleStatus === 'pending' ||
    p.bubbleStatus === 'preparing' ||
    p.bubbleStatus === 'generating' ||
    p.bubbleStatus === 'uploading'
  ).length;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold text-gray-800 dark:text-gray-200">
          Webtoon Reframe
        </h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm mt-1">
          Detect speech bubbles and reframe panels into webtoon format
        </p>
      </div>

      {/* Config bar */}
      {/*
        Only the target column WIDTH is exposed. The backend contains each panel
        inside a uniform PORTRAIT frame of this width (height from the
        targetAspectRatio in reducer state, default 0.75 == 3:4), centered on a
        white background with the panel's native aspect preserved. The old "Target
        Aspect Ratio" and "Style Prompt" inputs were removed; targetAspectRatio
        still lives in reducer state and now drives the portrait frame's height.
      */}
      <div className="p-4 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        <div className="max-w-xs">
          {/* Target width — the webtoon column width (the only meaningful control) */}
          <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
            Target Width (px)
          </label>
          <Input
            type="number"
            min={200}
            max={4000}
            step={50}
            value={targetWidth}
            onChange={(e) =>
              dispatch({
                type: 'SET_CONFIG',
                targetWidth: Math.max(200, Number(e.target.value)),
              })
            }
            className="w-full h-auto px-3 py-1.5 !text-sm bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 focus-visible:ring-2 focus-visible:ring-blue-500"
          />
          <p className="text-[10px] text-gray-400 mt-1">
            Panels are fit into a portrait frame of this width, centered on a white background.
          </p>
        </div>
      </div>

      {/* Action bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 p-3 bg-gray-50 dark:bg-gray-800/50 border border-gray-200 dark:border-gray-700 rounded-lg">
        {/* Stats */}
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {panels.length} panels
          </span>
          {pages.length > 0 && (
            <span className="text-xs text-gray-500 dark:text-gray-500">
              {pagesDetected}/{pages.length} pages detected
              {detectedBubbleCount > 0 && ` · ${detectedBubbleCount} bubbles`}
            </span>
          )}
          {pagesDetecting > 0 && (
            <span className="flex items-center gap-1.5 text-xs text-purple-600 dark:text-purple-400">
              <span className="w-3 h-3 border border-purple-500 border-t-transparent rounded-full animate-spin inline-block" />
              Detecting bubbles on {pagesDetecting} page{pagesDetecting > 1 ? 's' : ''}…
            </span>
          )}
          {completedCount > 0 && (
            <span className="text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 px-2 py-0.5 rounded-full">
              {completedCount} reframed
            </span>
          )}
        </div>

        {/* Actions */}
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            onClick={refreshSources}
            disabled={isRefreshing || isDetecting || isReframing}
            className="h-auto px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 rounded-md hover:bg-gray-50 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed gap-1.5"
          >
            {isRefreshing && (
              <span className="w-3 h-3 border border-gray-500 border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Refresh Sources
          </Button>
          {hasResults && (
            <Button
              variant="outline"
              onClick={downloadAll}
              className="h-auto px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 rounded-md hover:bg-gray-50 dark:hover:bg-gray-600"
            >
              Download ZIP
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => runDetection({ force: true })}
            disabled={isDetecting || pages.length === 0}
            className="h-auto px-3 py-1.5 text-xs font-medium text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-900/20 border-purple-200 dark:border-purple-700 rounded-md hover:bg-purple-100 dark:hover:bg-purple-900/40 disabled:opacity-50 disabled:cursor-not-allowed gap-1.5"
          >
            {isDetecting && (
              <span className="w-3 h-3 border border-purple-500 border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Detect Bubbles
          </Button>
          <Button
            onClick={handleRunAll}
            disabled={isReframing || isDetecting || panels.length === 0}
            className="h-auto px-4 py-1.5 text-xs font-medium text-white bg-blue-500 hover:bg-blue-600 rounded-md disabled:opacity-50 disabled:cursor-not-allowed gap-1.5"
          >
            {isReframing && (
              <span className="w-3 h-3 border border-white border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Reframe All
          </Button>
        </div>
      </div>

      {/* Panel grid */}
      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
          <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin mb-3" />
          <p className="text-sm">Loading panels…</p>
        </div>
      ) : panels.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-gray-500 dark:text-gray-400">
          <p className="text-lg">No panels found.</p>
          <p className="text-sm mt-1">
            Complete the Panel Colorizer or ImageSplitter step first.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {panels.map((panel) => (
            <PanelCard
              key={panel.panelIndex}
              panel={panel}
              bubbleStatus={pages.find((p) => p.pageIndex === panel.pageIndex)?.bubbleStatus}
              onRetry={retryPanel}
              onReframe={runReframe}
              onClear={clearPanel}
              onAdjustSize={adjustPanelSize}
            />
          ))}
        </div>
      )}
    </div>
  );
}
