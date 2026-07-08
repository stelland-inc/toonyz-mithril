"use client";

import { useState } from "react";
import type { AdaptedClip, ShotType, CameraMovement, TransitionType } from "../../services/firestore/types";

interface ClipRowProps {
  clip: AdaptedClip;
  /** 1-based position within the scene, used for display numbering.
   *  Positional rather than clip.clipIndex, which the model emits 1-based
   *  (and sometimes as a running counter across scenes). */
  number: number;
  onChange: (patch: Partial<AdaptedClip>) => void;
}

const SHOT_TYPE_OPTIONS: ShotType[] = [
  "extreme_close_up", "close_up", "medium_close_up", "medium",
  "medium_wide", "wide", "extreme_wide", "over_shoulder", "pov",
];

const CAMERA_MOVEMENT_OPTIONS: CameraMovement[] = [
  "static", "pan", "tilt", "zoom_in", "zoom_out", "dolly", "tracking", "handheld",
];

const TRANSITION_TYPE_OPTIONS: TransitionType[] = [
  "cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve",
];

function formatEnumLabel(value: string): string {
  return value.replace(/_/g, " ");
}

interface CharacterEmotionEditorProps {
  emotions: Record<string, string>;
  onChange: (emotions: Record<string, string>) => void;
}

function CharacterEmotionEditor({ emotions, onChange }: CharacterEmotionEditorProps) {
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");

  const entries = Object.entries(emotions);

  const handleStartEdit = (key: string, value: string) => {
    setEditingKey(key);
    setEditValue(value);
  };

  const handleCommitEdit = (key: string) => {
    if (editingKey !== key) return;
    const next = { ...emotions, [key]: editValue };
    onChange(next);
    setEditingKey(null);
  };

  if (entries.length === 0) {
    return <span className="text-xs text-gray-400 dark:text-gray-600">—</span>;
  }

  return (
    <div className="flex flex-wrap gap-1">
      {entries.map(([char, emotion]) => (
        <span
          key={char}
          className="inline-flex items-center gap-0.5 rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 text-[10px] dark:border-gray-700 dark:bg-gray-800 cursor-pointer hover:border-[#619CD1]"
          title="Click to edit emotion"
          onClick={() => handleStartEdit(char, emotion)}
        >
          <span className="font-semibold text-gray-700 dark:text-gray-300">{char}:</span>
          {editingKey === char ? (
            <input
              autoFocus
              className="w-20 bg-transparent text-gray-200 outline-none"
              value={editValue}
              onChange={(e) => setEditValue(e.target.value)}
              onBlur={() => handleCommitEdit(char)}
              onKeyDown={(e) => { if (e.key === "Enter") handleCommitEdit(char); }}
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <span className="text-gray-500 dark:text-gray-400">{emotion}</span>
          )}
        </span>
      ))}
    </div>
  );
}

export function ClipRow({ clip, number, onChange }: ClipRowProps) {
  const [showMore, setShowMore] = useState(false);

  const inputCls =
    "w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-800 outline-none transition focus:border-[#619CD1] focus:ring-1 focus:ring-[#619CD1]/30 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200";

  const selectCls =
    "w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-800 outline-none transition focus:border-[#619CD1] focus:ring-1 focus:ring-[#619CD1]/30 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 capitalize";

  const labelCls = "block text-[10px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500 mb-0.5";

  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3 dark:border-gray-700 dark:bg-gray-800/50 space-y-2">
      {/* Header row */}
      <div className="flex items-center gap-2">
        <span className="shrink-0 rounded bg-gray-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-gray-600 dark:bg-gray-700 dark:text-gray-400">
          #{number}
        </span>
        <span className="text-[10px] text-gray-400 dark:text-gray-600">
          {clip.estimatedDurationSeconds}s · {formatEnumLabel(clip.shotType)} · {formatEnumLabel(clip.cameraMovement)} · → {formatEnumLabel(clip.transitionOut)}
        </span>
      </div>

      {/* Primary fields — always visible */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label className={labelCls}>Action</label>
          <textarea
            className={`${inputCls} min-h-[48px] resize-y`}
            rows={2}
            value={clip.action}
            onChange={(e) => onChange({ action: e.target.value })}
            onBlur={(e) => onChange({ action: e.target.value })}
          />
        </div>

        <div>
          <label className={labelCls}>Dialogue</label>
          <input
            type="text"
            className={inputCls}
            value={clip.dialogue ?? ""}
            placeholder="Optional dialogue..."
            onChange={(e) => onChange({ dialogue: e.target.value || undefined })}
            onBlur={(e) => onChange({ dialogue: e.target.value || undefined })}
          />
        </div>

        <div>
          <label className={labelCls}>Emotional Beat</label>
          <input
            type="text"
            className={inputCls}
            value={clip.emotionalBeat}
            onChange={(e) => onChange({ emotionalBeat: e.target.value })}
            onBlur={(e) => onChange({ emotionalBeat: e.target.value })}
          />
        </div>

        <div>
          <label className={labelCls}>Shot Type</label>
          <select
            className={selectCls}
            value={clip.shotType}
            onChange={(e) => onChange({ shotType: e.target.value as ShotType })}
          >
            {SHOT_TYPE_OPTIONS.map((v) => (
              <option key={v} value={v}>{formatEnumLabel(v)}</option>
            ))}
          </select>
        </div>

        <div>
          <label className={labelCls}>Camera Movement</label>
          <select
            className={selectCls}
            value={clip.cameraMovement}
            onChange={(e) => onChange({ cameraMovement: e.target.value as CameraMovement })}
          >
            {CAMERA_MOVEMENT_OPTIONS.map((v) => (
              <option key={v} value={v}>{formatEnumLabel(v)}</option>
            ))}
          </select>
        </div>
      </div>

      {/* More toggle */}
      <button
        type="button"
        className="flex items-center gap-1 text-[10px] font-medium text-[#619CD1] hover:underline"
        onClick={() => setShowMore((prev) => !prev)}
      >
        {showMore ? "Less" : "More"}
        <svg
          className={`h-3 w-3 transition-transform ${showMore ? "rotate-180" : ""}`}
          viewBox="0 0 12 12"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        >
          <path d="M2 4l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>

      {/* Optional fields */}
      {showMore && (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 border-t border-dashed border-gray-200 dark:border-gray-700 pt-2">
          <div>
            <label className={labelCls}>Focus Character</label>
            <input
              type="text"
              className={inputCls}
              value={clip.focusCharacter ?? ""}
              placeholder="Optional..."
              onChange={(e) => onChange({ focusCharacter: e.target.value || undefined })}
              onBlur={(e) => onChange({ focusCharacter: e.target.value || undefined })}
            />
          </div>

          <div>
            <label className={labelCls}>Transition Out</label>
            <select
              className={selectCls}
              value={clip.transitionOut}
              onChange={(e) => onChange({ transitionOut: e.target.value as TransitionType })}
            >
              {TRANSITION_TYPE_OPTIONS.map((v) => (
                <option key={v} value={v}>{formatEnumLabel(v)}</option>
              ))}
            </select>
          </div>

          <div>
            <label className={labelCls}>Est. Duration (s)</label>
            <input
              type="number"
              className={inputCls}
              min={2}
              max={8}
              value={clip.estimatedDurationSeconds}
              onChange={(e) => onChange({ estimatedDurationSeconds: Number(e.target.value) })}
              onBlur={(e) => onChange({ estimatedDurationSeconds: Number(e.target.value) })}
            />
          </div>

          <div>
            <label className={labelCls}>Lighting Mood</label>
            <input
              type="text"
              className={inputCls}
              value={clip.lightingMood}
              onChange={(e) => onChange({ lightingMood: e.target.value })}
              onBlur={(e) => onChange({ lightingMood: e.target.value })}
            />
          </div>

          <div>
            <label className={labelCls}>Atmosphere</label>
            <input
              type="text"
              className={inputCls}
              value={clip.atmosphere}
              onChange={(e) => onChange({ atmosphere: e.target.value })}
              onBlur={(e) => onChange({ atmosphere: e.target.value })}
            />
          </div>

          <div>
            <label className={labelCls}>Color Palette</label>
            <input
              type="text"
              className={inputCls}
              value={clip.colorPalette.join(", ")}
              placeholder="e.g. deep blue, gold, shadow"
              onChange={(e) => onChange({ colorPalette: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })}
              onBlur={(e) => onChange({ colorPalette: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })}
            />
          </div>

          <div>
            <label className={labelCls}>Background Context</label>
            <input
              type="text"
              className={inputCls}
              value={clip.backgroundContext ?? ""}
              placeholder="Optional..."
              onChange={(e) => onChange({ backgroundContext: e.target.value || undefined })}
              onBlur={(e) => onChange({ backgroundContext: e.target.value || undefined })}
            />
          </div>

          <div>
            <label className={labelCls}>Sound Design Hint</label>
            <input
              type="text"
              className={inputCls}
              value={clip.soundDesignHint ?? ""}
              placeholder="Optional..."
              onChange={(e) => onChange({ soundDesignHint: e.target.value || undefined })}
              onBlur={(e) => onChange({ soundDesignHint: e.target.value || undefined })}
            />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>Character Emotions</label>
            <CharacterEmotionEditor
              emotions={clip.characterEmotions}
              onChange={(emotions) => onChange({ characterEmotions: emotions })}
            />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>Characters Featured</label>
            {clip.charactersFeatured.length === 0 ? (
              <span className="text-xs text-gray-400 dark:text-gray-600">—</span>
            ) : (
              <div className="flex flex-wrap gap-1">
                {clip.charactersFeatured.map((name) => (
                  <span
                    key={name}
                    className="inline-block rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 text-[10px] font-medium text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300"
                  >
                    {name}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>Internal Thought</label>
            <input
              type="text"
              className={inputCls}
              value={clip.internalThought ?? ""}
              placeholder="Optional..."
              onChange={(e) => onChange({ internalThought: e.target.value || undefined })}
              onBlur={(e) => onChange({ internalThought: e.target.value || undefined })}
            />
          </div>

          <div className="sm:col-span-2">
            <label className={labelCls}>Prop Notes</label>
            <input
              type="text"
              className={inputCls}
              value={clip.propNotes ?? ""}
              placeholder="Optional..."
              onChange={(e) => onChange({ propNotes: e.target.value || undefined })}
              onBlur={(e) => onChange({ propNotes: e.target.value || undefined })}
            />
          </div>
        </div>
      )}
    </div>
  );
}
