"use client";

import React, { useState, useCallback, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { resolveS3Url } from '../../services/s3/images';
import type { ComposerPanel } from './types';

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
  const [popoverPos, setPopoverPos] = useState({ top: 0, left: 0 });
  const popoverRef = useRef<HTMLDivElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);

  const openPopover = useCallback(() => {
    if (!btnRef.current) return;
    const rect = btnRef.current.getBoundingClientRect();
    setPopoverPos({ top: rect.top + window.scrollY, left: rect.right + window.scrollX + 6 });
    setPopoverOpen(true);
  }, []);

  useEffect(() => {
    if (!popoverOpen) return;
    const onDown = (e: MouseEvent) => {
      if (
        popoverRef.current && !popoverRef.current.contains(e.target as Node) &&
        btnRef.current && !btnRef.current.contains(e.target as Node)
      ) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [popoverOpen]);

  const hasStyling = !bgIsDefault || borderWidth > 0;

  return (
    <>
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
        <button
          ref={btnRef}
          type="button"
          title={`Panel ${position + 1} style settings`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => popoverOpen ? setPopoverOpen(false) : openPopover()}
          className={`shrink-0 w-7 h-7 flex items-center justify-center rounded border text-[13px] transition-colors ${
            popoverOpen
              ? 'bg-blue-500 border-blue-500 text-white'
              : hasStyling
              ? 'bg-white dark:bg-gray-700 border-blue-400 text-blue-500 dark:text-blue-400'
              : 'bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500 hover:border-gray-400 hover:text-gray-600'
          }`}
        >
          ✦
        </button>
      </div>

      {popoverOpen && createPortal(
        <div
          ref={popoverRef}
          onPointerDown={(e) => e.stopPropagation()}
          style={{ position: 'absolute', top: popoverPos.top, left: popoverPos.left }}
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
                <input
                  type="number"
                  min={0}
                  max={20}
                  step={1}
                  value={borderWidth}
                  onPointerDown={(e) => e.stopPropagation()}
                  onChange={(e) => onBorderChange(Math.min(20, Math.max(0, Number(e.target.value))), borderColor, borderSides, borderTarget)}
                  className="w-14 px-1.5 py-0.5 text-[11px] bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-gray-700 dark:text-gray-300 focus:outline-none"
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
                      <button
                        type="button"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'top-bottom', borderTarget)}
                        className={`px-2 py-1 transition-colors ${
                          borderSides === 'top-bottom'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ↕ Top & Bottom
                      </button>
                      <button
                        type="button"
                        onClick={() => onBorderChange(borderWidth, borderColor, 'all', borderTarget)}
                        className={`px-2 py-1 border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderSides === 'all'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▦ All 4
                      </button>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <label className="text-[11px] text-gray-500 dark:text-gray-400 w-10 shrink-0">Frame</label>
                    <div className="flex rounded overflow-hidden border border-gray-300 dark:border-gray-600 text-[10px]">
                      <button
                        type="button"
                        title="Outline the full panel image"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'art')}
                        className={`px-2 py-1 transition-colors ${
                          borderTarget === 'art'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ▢ Image
                      </button>
                      <button
                        type="button"
                        title="Trim white margins and outline only the artwork"
                        onClick={() => onBorderChange(borderWidth, borderColor, borderSides, 'content')}
                        className={`px-2 py-1 border-l border-gray-300 dark:border-gray-600 transition-colors ${
                          borderTarget === 'content'
                            ? 'bg-blue-500 text-white'
                            : 'bg-white dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-600'
                        }`}
                      >
                        ⊡ Content
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}

