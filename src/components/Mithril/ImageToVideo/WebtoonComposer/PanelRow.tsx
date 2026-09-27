"use client";

import React, { useState } from 'react';
import { resolveS3Url } from '../../services/s3/images';
import type { ComposerPanel } from './types';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/shadcnUI/Popover';

function panelThumbSrc(ref: string): string {
  const absolute = resolveS3Url(ref);
  return absolute.startsWith('http')
    ? `/api/mithril/s3/proxy?url=${encodeURIComponent(absolute)}`
    : absolute;
}

export function PanelRow({
  panel,
  position,
  isDragging,
  bgColor,
  bgIsDefault,
  defaultBgColor,
  onBgChange,
  borderWidth,
  borderColor,
  borderSides,
  borderTarget,
  onBorderChange,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  panel: ComposerPanel;
  position: number;
  isDragging: boolean;
  bgColor: string;
  bgIsDefault: boolean;
  defaultBgColor: string;
  onBgChange: (color: string) => void;
  borderWidth: number;
  borderColor: string;
  borderSides: 'all' | 'top-bottom';
  borderTarget: 'art' | 'content';
  onBorderChange: (
    width: number,
    color: string,
    sides: 'all' | 'top-bottom',
    target: 'art' | 'content'
  ) => void;
  onDragStart: () => void;
  onDragOver: (e: React.DragEvent) => void;
  onDrop: () => void;
  onDragEnd: () => void;
}) {
  const [popoverOpen, setPopoverOpen] = useState(false);

  const hasStyling = !bgIsDefault || borderWidth > 0;

  return (
    <div
      draggable
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
      className={`flex items-center gap-2 px-2 py-1.5 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-md cursor-move select-none ${
        isDragging ? 'opacity-40 ring-2 ring-blue-500' : ''
      }`}
    >
      <span className="text-gray-400 text-xs" aria-hidden>⠿</span>
      <span className="text-[11px] font-mono text-gray-400 dark:text-gray-500 w-5 text-right shrink-0">
        {position + 1}
      </span>
      <div className="flex-1 min-w-0 h-9 bg-gray-100 dark:bg-gray-900 rounded overflow-hidden flex items-center justify-center">
        <img
          src={panelThumbSrc(panel.imageRef)}
          alt={`Panel ${panel.panelIndex + 1}`}
          className="max-w-full max-h-full object-contain"
        />
      </div>
      <Popover open={popoverOpen} onOpenChange={setPopoverOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            title={`Panel ${position + 1} style settings`}
            onPointerDown={(e) => e.stopPropagation()}
            className={`h-auto shrink-0 w-7 h-7 rounded border text-[13px] transition-colors ${
              popoverOpen
                ? 'bg-blue-500 border-blue-500 text-white hover:bg-blue-500'
                : hasStyling
                ? 'bg-white dark:bg-gray-700 border-blue-400 text-blue-500 dark:text-blue-400 hover:bg-white dark:hover:bg-gray-700'
                : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500 hover:border-gray-400 hover:text-gray-600 hover:bg-white dark:hover:bg-gray-700'
            }`}
          >
            ✦
          </Button>
        </PopoverTrigger>
        <PopoverContent
          side="right"
          align="start"
          onPointerDown={(e) => e.stopPropagation()}
          className="z-[9999] w-56 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg p-3 flex flex-col gap-3"
        >
          {/* Background */}
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500 mb-1.5">
              Background
            </p>
            <div className="flex items-center gap-2">
              <input
                type="color"
                value={bgIsDefault ? defaultBgColor : bgColor}
                onPointerDown={(e) => e.stopPropagation()}
                onChange={(e) => onBgChange(e.target.value)}
                className="w-7 h-7 rounded cursor-pointer bg-transparent border border-gray-300 dark:border-gray-600"
              />
              <span className="text-[11px] text-gray-500 dark:text-gray-400 flex-1">
                {bgIsDefault ? 'Inherits canvas default' : 'Custom color'}
              </span>
            </div>
          </div>

          <div className="border-t border-gray-100 dark:border-gray-700" />

          {/* Border */}
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500 mb-1.5">
              Border
            </p>
            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-2">
                <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Width</label>
                <Input
                  type="number"
                  min={0}
                  max={20}
                  step={1}
                  value={borderWidth}
                  onPointerDown={(e) => e.stopPropagation()}
                  onChange={(e) => onBorderChange(Math.min(20, Math.max(0, Number(e.target.value))), borderColor, borderSides, borderTarget)}
                  className="w-14 h-auto px-1.5 py-0.5 !text-[11px] bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300"
                />
                <span className="text-[10px] text-gray-400">px</span>
              </div>

              {borderWidth > 0 && (
                <>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Color</label>
                    <input
                      type="color"
                      value={borderColor}
                      onPointerDown={(e) => e.stopPropagation()}
                      onChange={(e) => onBorderChange(borderWidth, e.target.value, borderSides, borderTarget)}
                      className="w-7 h-7 rounded cursor-pointer bg-transparent border border-gray-300 dark:border-gray-600"
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Sides</label>
                    <div className="flex rounded overflow-hidden border border-gray-300 dark:border-gray-600 text-[10px]">
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'top-bottom', borderTarget)}
                        className={`h-auto px-2 py-1 rounded-none transition-colors ${
                          borderSides === 'top-bottom'
                            ? 'bg-blue-500 text-white hover:bg-blue-500'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ↕ Top & Bottom
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'all', borderTarget)}
                        className={`h-auto px-2 py-1 rounded-none border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderSides === 'all'
                            ? 'bg-blue-500 text-white hover:bg-blue-500'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▦ All 4
                      </Button>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Frame</label>
                    <div className="flex rounded overflow-hidden border border-gray-300 dark:border-gray-600 text-[10px]">
                      <Button
                        type="button"
                        variant="ghost"
                        title="Outline the full panel image"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'art')}
                        className={`h-auto px-2 py-1 rounded-none transition-colors ${
                          borderTarget === 'art'
                            ? 'bg-blue-500 text-white hover:bg-blue-500'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▢ Image
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        title="Trim white margins and outline only the artwork"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'content')}
                        className={`h-auto px-2 py-1 rounded-none border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderTarget === 'content'
                            ? 'bg-blue-500 text-white hover:bg-blue-500'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ⊡ Content
                      </Button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}

