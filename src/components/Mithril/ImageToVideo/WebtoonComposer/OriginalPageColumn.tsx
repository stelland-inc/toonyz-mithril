"use client";

import { useState } from 'react';
import type { OriginalPageReference } from './types';
import { Button } from '@/components/shadcnUI/Button';

/** Solid kind colours for reference-overlay chips (matches KIND_OUTLINE hues). */
const KIND_CHIP: Record<OriginalPageReference['bubbles'][number]['kind'], string> = {
  speech: '#3b82f6',
  thought: '#8b5cf6',
  narration: '#f59e0b',
};

/**
 * One original manga page rendered with its detected bubble boxes outlined, as a
 * read-only placement reference. Bubble boxes are positioned as percentages of
 * the image's natural size (captured on load), so they track any display width.
 */
function OriginalPageView({
  page,
  onEditBubble,
}: {
  page: OriginalPageReference;
  onEditBubble: (bubbleId: string) => void;
}) {
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);

  return (
    <div className="rounded-lg overflow-hidden border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
      <div className="flex items-center justify-between px-2.5 py-1.5 border-b border-gray-100 dark:border-gray-700/70">
        <span className="text-[11px] font-semibold text-gray-600 dark:text-gray-300">
          Page {page.pageIndex + 1}
        </span>
        <span className="text-[10px] text-gray-400 dark:text-gray-500">
          {page.bubbles.length > 0
            ? `${page.bubbles.length} bubble${page.bubbles.length === 1 ? '' : 's'}`
            : 'no bubbles'}
        </span>
      </div>
      <div className="relative bg-gray-100 dark:bg-gray-900">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={page.src}
          alt={`Original manga page ${page.pageIndex + 1}`}
          draggable={false}
          onLoad={(e) =>
            setNatural({
              w: e.currentTarget.naturalWidth,
              h: e.currentTarget.naturalHeight,
            })
          }
          className="block w-full select-none"
        />
        {natural &&
          page.bubbles.map((b, i) => {
            const color = KIND_CHIP[b.kind];
            const left = (b.bboxOnPage.x / natural.w) * 100;
            const top = (b.bboxOnPage.y / natural.h) * 100;
            const width = (b.bboxOnPage.w / natural.w) * 100;
            const height = (b.bboxOnPage.h / natural.h) * 100;
            return (
              <div
                key={b.id}
                title={b.text || b.kind}
                className="group absolute"
                style={{
                  left: `${left}%`,
                  top: `${top}%`,
                  width: `${width}%`,
                  height: `${height}%`,
                  outline: `2px solid ${color}`,
                  outlineOffset: '-1px',
                  borderRadius: 4,
                  boxShadow: `0 0 0 1px rgba(0,0,0,0.35)`,
                }}
              >
                <span
                  className="absolute -top-1.5 -left-1.5 min-w-[14px] h-[14px] px-1 flex items-center justify-center rounded-full text-[9px] font-bold text-white leading-none shadow"
                  style={{ backgroundColor: color }}
                >
                  {i + 1}
                </span>
                {b.text && (
                  <span className="pointer-events-none absolute left-0 top-full mt-0.5 z-10 hidden group-hover:block max-w-[180px] px-1.5 py-0.5 rounded bg-gray-900/90 text-white text-[10px] leading-tight whitespace-pre-wrap shadow-lg">
                    {b.text}
                  </span>
                )}
                <Button
                  type="button"
                  variant="ghost"
                  title="Re-crop this bubble"
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    onEditBubble(b.id);
                  }}
                  className="h-auto w-auto absolute bottom-0.5 right-0.5 hidden group-hover:flex px-1.5 py-0.5 rounded text-[9px] font-semibold text-white bg-blue-600/90 hover:bg-blue-700"
                >
                  Edit
                </Button>
              </div>
            );
          })}
      </div>
    </div>
  );
}

/** The read-only reference column listing every original page beside the preview. */
export function OriginalPageColumn({
  pages,
  onEditBubble,
}: {
  pages: OriginalPageReference[];
  onEditBubble: (bubbleId: string, pageIndex: number) => void;
}) {
  if (pages.length === 0) {
    return (
      <p className="text-[11px] text-gray-400 dark:text-gray-500 text-center py-8">
        Original pages unavailable.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      {pages.map((page) => (
        <OriginalPageView
          key={page.pageIndex}
          page={page}
          onEditBubble={(bubbleId) => onEditBubble(bubbleId, page.pageIndex)}
        />
      ))}
    </div>
  );
}

