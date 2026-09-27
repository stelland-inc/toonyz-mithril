"use client";

import React, { useCallback } from 'react';
import { SFX_FONTS } from './types';
import type { ComposerPanel, SfxItem, SfxWarp } from './types';
import { Button } from '@/components/shadcnUI/Button';
import { Textarea } from '@/components/shadcnUI/Textarea';
import { Slider } from '@/components/shadcnUI/Slider';

/** A labelled range slider row used throughout the SFX effect controls. */
function SfxSlider({
  label,
  value,
  min,
  max,
  step,
  suffix,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  suffix?: string;
  onChange: (n: number) => void;
}) {
  return (
    <div>
      <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
        {label}: {value}
        {suffix ?? ''}
      </label>
      <Slider
        min={min}
        max={max}
        step={step}
        value={[value]}
        onValueChange={([v]) => onChange(v)}
        className="w-full"
      />
    </div>
  );
}

/** A collapsible effect section with an enable toggle in its header. */
function SfxEffectSection({
  title,
  enabled,
  onToggle,
  children,
}: {
  title: string;
  enabled: boolean;
  onToggle: (next: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <div className="border border-gray-200 dark:border-gray-700 rounded-md overflow-hidden">
      <label className="flex items-center justify-between gap-2 px-2 py-1.5 bg-white dark:bg-gray-800 cursor-pointer">
        <span className="text-gray-600 dark:text-gray-300 font-medium">{title}</span>
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => onToggle(e.target.checked)}
          className="accent-pink-500"
        />
      </label>
      {enabled && <div className="px-2 py-2 space-y-2 bg-gray-50 dark:bg-gray-800/40">{children}</div>}
    </div>
  );
}

/** Inline editor panel for a single SFX item. */
function SfxEditor({
  sfx,
  panels,
  onUpdate,
  onScheduleSave,
}: {
  sfx: SfxItem;
  panels: ComposerPanel[];
  onUpdate: (patch: Partial<Omit<SfxItem, 'id'>>) => void;
  onScheduleSave: () => void;
}) {
  const update = useCallback(
    (patch: Partial<Omit<SfxItem, 'id'>>) => {
      onUpdate(patch);
      onScheduleSave();
    },
    [onUpdate, onScheduleSave]
  );

  const warp = sfx.warp;
  const showFrequency = warp.type === 'wave' || warp.type === 'ripple';

  return (
    <div className="mt-2 p-3 bg-gray-50 dark:bg-gray-800/60 border border-gray-200 dark:border-gray-600 rounded-lg space-y-2 text-xs">
      {/* Text */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Text</label>
        <Textarea
          value={sfx.text}
          rows={2}
          onChange={(e) => update({ text: e.target.value })}
          className="w-full px-2 py-1 !text-sm bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-800 dark:text-gray-200 focus-visible:ring-1 focus-visible:ring-pink-400 resize-none"
        />
      </div>

      {/* Font */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Font</label>
        <select
          value={sfx.fontFamily}
          onChange={(e) => update({ fontFamily: e.target.value })}
          className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
        >
          {SFX_FONTS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </select>
      </div>

      {/* Size */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Size: {sfx.fontSize}px
        </label>
        <Slider
          min={16}
          max={400}
          step={2}
          value={[sfx.fontSize]}
          onValueChange={([v]) => update({ fontSize: v })}
          className="w-full"
        />
      </div>

      {/* Colors */}
      <div className="flex gap-3">
        <div className="flex-1">
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Fill</label>
          <input
            type="color"
            value={sfx.color}
            onChange={(e) => update({ color: e.target.value })}
            className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
          />
        </div>
        <div className="flex-1">
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Stroke</label>
          <input
            type="color"
            value={sfx.strokeColor}
            onChange={(e) => update({ strokeColor: e.target.value })}
            className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
          />
        </div>
      </div>

      {/* Stroke width */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Stroke width: {sfx.strokeWidth}px
        </label>
        <Slider
          min={0}
          max={12}
          step={1}
          value={[sfx.strokeWidth]}
          onValueChange={([v]) => update({ strokeWidth: v })}
          className="w-full"
        />
      </div>

      {/* Rotation */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Rotation: {sfx.rotation}°
        </label>
        <Slider
          min={-45}
          max={45}
          step={1}
          value={[sfx.rotation]}
          onValueChange={([v]) => update({ rotation: v })}
          className="w-full"
        />
      </div>

      {/* SkewX */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">
          Skew X: {sfx.skewX}°
        </label>
        <Slider
          min={-45}
          max={45}
          step={1}
          value={[sfx.skewX]}
          onValueChange={([v]) => update({ skewX: v })}
          className="w-full"
        />
      </div>

      {/* ── Effects ──────────────────────────────────────────────────── */}
      <div className="pt-1 space-y-2">
        <p className="text-[10px] uppercase tracking-wide text-gray-400 dark:text-gray-500">Effects</p>

        {/* Gradient */}
        <SfxEffectSection
          title="Gradient"
          enabled={sfx.gradient.enabled}
          onToggle={(enabled) => update({ gradient: { ...sfx.gradient, enabled } })}
        >
          <div className="flex gap-3">
            <div className="flex-1">
              <label className="block text-gray-500 dark:text-gray-400 mb-0.5">From</label>
              <input
                type="color"
                value={sfx.gradient.from}
                onChange={(e) => update({ gradient: { ...sfx.gradient, from: e.target.value } })}
                className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
              />
            </div>
            <div className="flex-1">
              <label className="block text-gray-500 dark:text-gray-400 mb-0.5">To</label>
              <input
                type="color"
                value={sfx.gradient.to}
                onChange={(e) => update({ gradient: { ...sfx.gradient, to: e.target.value } })}
                className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
              />
            </div>
          </div>
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.gradient.angle}
            min={0}
            max={360}
            step={1}
            onChange={(angle) => update({ gradient: { ...sfx.gradient, angle } })}
          />
        </SfxEffectSection>

        {/* Outer glow */}
        <SfxEffectSection
          title="Outer glow"
          enabled={sfx.outerGlow.enabled}
          onToggle={(enabled) => update({ outerGlow: { ...sfx.outerGlow, enabled } })}
        >
          <div>
            <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Color</label>
            <input
              type="color"
              value={sfx.outerGlow.color}
              onChange={(e) => update({ outerGlow: { ...sfx.outerGlow, color: e.target.value } })}
              className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
            />
          </div>
          <SfxSlider
            label="Blur"
            value={sfx.outerGlow.blur}
            min={0}
            max={40}
            step={1}
            onChange={(blur) => update({ outerGlow: { ...sfx.outerGlow, blur } })}
          />
          <SfxSlider
            label="Opacity"
            value={sfx.outerGlow.opacity}
            min={0}
            max={1}
            step={0.05}
            onChange={(opacity) => update({ outerGlow: { ...sfx.outerGlow, opacity } })}
          />
        </SfxEffectSection>

        {/* Motion blur */}
        <SfxEffectSection
          title="Motion blur"
          enabled={sfx.motionBlur.enabled}
          onToggle={(enabled) => update({ motionBlur: { ...sfx.motionBlur, enabled } })}
        >
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.motionBlur.angle}
            min={0}
            max={360}
            step={1}
            onChange={(angle) => update({ motionBlur: { ...sfx.motionBlur, angle } })}
          />
          <SfxSlider
            label="Distance"
            value={sfx.motionBlur.distance}
            min={0}
            max={40}
            step={1}
            onChange={(distance) => update({ motionBlur: { ...sfx.motionBlur, distance } })}
          />
          <SfxSlider
            label="Opacity"
            value={sfx.motionBlur.opacity}
            min={0}
            max={1}
            step={0.05}
            onChange={(opacity) => update({ motionBlur: { ...sfx.motionBlur, opacity } })}
          />
        </SfxEffectSection>

        {/* Extrude */}
        <SfxEffectSection
          title="Extrude (3D)"
          enabled={!!sfx.extrude?.enabled}
          onToggle={(enabled) =>
            update({
              extrude: {
                color: sfx.extrude?.color ?? '#000000',
                depth: sfx.extrude?.depth ?? 6,
                angle: sfx.extrude?.angle ?? 45,
                enabled,
              },
            })
          }
        >
          <div>
            <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Color</label>
            <input
              type="color"
              value={sfx.extrude?.color ?? '#000000'}
              onChange={(e) =>
                update({
                  extrude: {
                    color: e.target.value,
                    depth: sfx.extrude?.depth ?? 6,
                    angle: sfx.extrude?.angle ?? 45,
                    enabled: true,
                  },
                })
              }
              className="w-full h-7 rounded cursor-pointer border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700"
            />
          </div>
          <SfxSlider
            label="Depth"
            value={sfx.extrude?.depth ?? 6}
            min={0}
            max={30}
            step={1}
            onChange={(depth) =>
              update({
                extrude: {
                  color: sfx.extrude?.color ?? '#000000',
                  angle: sfx.extrude?.angle ?? 45,
                  depth,
                  enabled: true,
                },
              })
            }
          />
          <SfxSlider
            label="Angle"
            suffix="°"
            value={sfx.extrude?.angle ?? 45}
            min={0}
            max={360}
            step={1}
            onChange={(angle) =>
              update({
                extrude: {
                  color: sfx.extrude?.color ?? '#000000',
                  depth: sfx.extrude?.depth ?? 6,
                  angle,
                  enabled: true,
                },
              })
            }
          />
        </SfxEffectSection>
      </div>

      {/* ── Warp ─────────────────────────────────────────────────────── */}
      <div className="pt-1 space-y-2">
        <p className="text-[10px] uppercase tracking-wide text-gray-400 dark:text-gray-500">Warp</p>
        <div>
          <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Type</label>
          <select
            value={warp.type}
            onChange={(e) => {
              const type = e.target.value as SfxWarp['type'];
              update({ warp: { ...warp, type } });
            }}
            className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
          >
            <option value="none">None</option>
            <option value="arc">Arc</option>
            <option value="bulge">Bulge</option>
            <option value="wave">Wave</option>
            <option value="ripple">Ripple</option>
          </select>
        </div>
        {warp.type !== 'none' && (
          <>
            <SfxSlider
              label="Amount"
              value={warp.amount}
              min={0}
              max={1}
              step={0.01}
              onChange={(amount) => update({ warp: { ...warp, amount } })}
            />
            {showFrequency && (
              <SfxSlider
                label="Frequency"
                value={warp.frequency ?? 1}
                min={0.5}
                max={8}
                step={0.5}
                onChange={(frequency) => update({ warp: { ...warp, frequency } })}
              />
            )}
          </>
        )}
      </div>

      {/* Owner panel */}
      <div>
        <label className="block text-gray-500 dark:text-gray-400 mb-0.5">Anchored to panel</label>
        <select
          value={sfx.ownerPanelIndex}
          onChange={(e) => update({ ownerPanelIndex: Number(e.target.value) })}
          className="w-full px-2 py-1 bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded text-sm text-gray-800 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-pink-400"
        >
          {panels.map((p) => (
            <option key={p.panelIndex} value={p.panelIndex}>
              Panel {p.panelIndex + 1} (page {p.pageIndex + 1})
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

/**
 * SFX / onomatopoeia authoring rail. Docks directly beside the preview (its own
 * scroll pane) so editing controls and the live result stay on screen together.
 * SFX flow as compact chips up top; the selected one's editor renders below.
 */
export function SfxSection({
  sfxItems,
  hiddenBubbleIds,
  selectedSfxId,
  setSelectedSfxId,
  panels,
  onClose,
  onAdd,
  onToggleHidden,
  onDelete,
  onUpdate,
  onScheduleSave,
}: {
  sfxItems: SfxItem[];
  hiddenBubbleIds: string[];
  selectedSfxId: string | null;
  setSelectedSfxId: (id: string | null) => void;
  panels: ComposerPanel[];
  onClose: () => void;
  onAdd: () => void;
  onToggleHidden: (id: string) => void;
  onDelete: (id: string) => void;
  onUpdate: (id: string, patch: Partial<Omit<SfxItem, 'id'>>) => void;
  onScheduleSave: () => void;
}) {
  const selected = sfxItems.find((s) => s.id === selectedSfxId) ?? null;
  const selectedHidden = selected ? hiddenBubbleIds.includes(selected.id) : false;

  return (
    <div className="lg:overflow-y-auto lg:pr-1">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
          SFX
          <span className="ml-2 text-[11px] font-normal text-gray-400">
            edits show live in the preview →
          </span>
        </h3>
        <Button
          variant="outline"
          onClick={onClose}
          title="Close the SFX editor"
          className="h-auto text-[11px] px-2 py-0.5 text-gray-600 dark:text-gray-300 bg-white dark:bg-gray-700 hover:bg-gray-50 dark:hover:bg-gray-600"
        >
          Close
        </Button>
      </div>

      {/* Chip row: add + selectable SFX. */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          type="button"
          variant="outline"
          onClick={onAdd}
          className="h-auto px-2 py-1 text-[11px] font-medium text-pink-700 dark:text-pink-300 bg-pink-50 dark:bg-pink-900/20 border-pink-200 dark:border-pink-700 hover:bg-pink-100 dark:hover:bg-pink-900/40"
        >
          + Add
        </Button>
        {sfxItems.map((sfx) => {
          const isHidden = hiddenBubbleIds.includes(sfx.id);
          const isSelected = selectedSfxId === sfx.id;
          return (
            <Button
              key={sfx.id}
              type="button"
              variant="outline"
              onClick={() => setSelectedSfxId(isSelected ? null : sfx.id)}
              title={sfx.text}
              className={`h-auto max-w-[120px] truncate px-2 py-1 text-[11px] rounded-md ${
                isSelected
                  ? 'bg-pink-500 text-white border-pink-500 hover:bg-pink-500'
                  : 'bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-gray-700 hover:border-pink-300 dark:hover:border-pink-700'
              } ${isHidden ? 'opacity-50 line-through' : ''}`}
            >
              {sfx.text || '(empty)'}
            </Button>
          );
        })}
      </div>

      {sfxItems.length === 0 && (
        <p className="text-[11px] text-gray-400 text-center py-3">
          No SFX yet. Click &quot;+ Add&quot; to add onomatopoeia text.
        </p>
      )}

      {/* Editor for the selected SFX. */}
      {selected && (
        <div className="mt-3 border border-pink-200 dark:border-pink-800/60 rounded-lg overflow-hidden">
          <div className="flex items-center gap-2 px-2 py-1.5 bg-pink-50 dark:bg-pink-900/20">
            <span className="flex-1 truncate text-xs font-semibold text-pink-700 dark:text-pink-300">
              {selected.text || '(empty)'}
            </span>
            <Button
              type="button"
              variant="outline"
              title={selectedHidden ? 'Show in preview' : 'Hide from preview'}
              onClick={() => onToggleHidden(selected.id)}
              className={`h-auto text-[10px] px-1.5 py-0.5 ${
                selectedHidden
                  ? 'border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-500'
                  : 'border-pink-300 dark:border-pink-700 text-pink-600 dark:text-pink-400'
              } hover:opacity-80`}
            >
              {selectedHidden ? 'show' : 'hide'}
            </Button>
            <Button
              type="button"
              variant="outline"
              title="Delete SFX"
              onClick={() => {
                onDelete(selected.id);
                onScheduleSave();
                setSelectedSfxId(null);
              }}
              className="h-auto text-[10px] px-1.5 py-0.5 border-red-300 dark:border-red-700 text-red-500 dark:text-red-400 hover:opacity-80"
            >
              delete
            </Button>
          </div>
          <SfxEditor
            sfx={selected}
            panels={panels}
            onUpdate={(patch) => onUpdate(selected.id, patch)}
            onScheduleSave={onScheduleSave}
          />
        </div>
      )}
    </div>
  );
}

