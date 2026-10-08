"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { PipelineSettings } from "../services/firestore/types";

/**
 * Quickstart story settings — the fields that shape the adaptation (duration,
 * genre, episode count, instruction). They are asked BEFORE ingest runs, so the
 * story is split into the right number of episodes before part 1 is adapted.
 */

export const QUICKSTART_DURATIONS = [
  { value: "30s", labelKey: "mithril_home_duration_30s" },
  { value: "60s", labelKey: "mithril_home_duration_60s" },
  { value: "90s", labelKey: "mithril_home_duration_90s" },
] as const;

export const GENRE_OPTIONS = [
  { value: "fantasy", labelKey: "charsheet_genre_fantasy" },
  { value: "sci-fi", labelKey: "charsheet_genre_scifi" },
  { value: "romance", labelKey: "charsheet_genre_romance" },
  { value: "action", labelKey: "charsheet_genre_action" },
  { value: "slice-of-life", labelKey: "charsheet_genre_slice_of_life" },
  { value: "horror", labelKey: "charsheet_genre_horror" },
  { value: "mystery", labelKey: "charsheet_genre_mystery" },
  { value: "isekai", labelKey: "charsheet_genre_isekai" },
] as const;

const UPLOAD_TYPE_OPTIONS = [
  { value: "novel", labelKey: "mithril_home_upload_type_novel" },
  { value: "chapter", labelKey: "mithril_home_upload_type_chapter" },
] as const;

export const DEFAULT_EPISODE_COUNT = 8;
const MIN_EPISODES = 2;
const MAX_EPISODES = 50;

export type StoryUploadType = (typeof UPLOAD_TYPE_OPTIONS)[number]["value"];

export interface StorySettingsValue {
  targetDuration: (typeof QUICKSTART_DURATIONS)[number]["value"];
  genre: (typeof GENRE_OPTIONS)[number]["value"] | null;
  episodeCount: number;
  customInstruction: string;
}

export const DEFAULT_STORY_SETTINGS: StorySettingsValue = {
  targetDuration: QUICKSTART_DURATIONS[0].value,
  genre: null,
  episodeCount: DEFAULT_EPISODE_COUNT,
  customInstruction: "",
};

/**
 * The pipeline-settings patch for these fields. `numParts` is the episode count
 * when the story is split into episodes, undefined otherwise. Firestore's setDoc
 * rejects explicit `undefined` values, so optional fields are only included when set.
 */
export function storySettingsPatch(value: StorySettingsValue, numParts: number | undefined): PipelineSettings {
  const instruction = value.customInstruction.trim();
  return {
    targetDuration: value.targetDuration,
    ...(numParts !== undefined ? { episodeCount: numParts } : {}),
    ...(value.genre ? { genreHint: value.genre } : {}),
    ...(instruction ? { customInstruction: instruction } : {}),
  };
}

export default function StorySettingsFields({
  value,
  onChange,
  showEpisodeCount,
  uploadType,
  onUploadTypeChange,
}: {
  value: StorySettingsValue;
  onChange: (next: StorySettingsValue) => void;
  showEpisodeCount: boolean;
  /** Given together with onUploadTypeChange, a whole-novel / single-chapter toggle is shown. */
  uploadType?: StoryUploadType;
  onUploadTypeChange?: (next: StoryUploadType) => void;
}) {
  const { t } = useLanguage();
  // Raw text of the episode input, so a half-typed value isn't clamped mid-edit.
  const [episodeCountInput, setEpisodeCountInput] = useState(String(value.episodeCount));
  const set = (patch: Partial<StorySettingsValue>) => onChange({ ...value, ...patch });

  return (
    <>
      <div>
        <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_duration_label")}</p>
        <div className="flex gap-2">
          {QUICKSTART_DURATIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => set({ targetDuration: opt.value })}
              className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                value.targetDuration === opt.value
                  ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                  : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
              }`}
            >
              {t(opt.labelKey)}
            </button>
          ))}
        </div>
      </div>

      <div>
        <p className="text-[12px] text-[#8A8480] mb-2">{t("charsheet_genre_label")}</p>
        <div className="flex flex-wrap gap-2">
          {GENRE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => set({ genre: value.genre === opt.value ? null : opt.value })}
              className={`px-3.5 py-1.5 rounded-full text-[13px] font-medium border transition-colors duration-150 ${
                value.genre === opt.value
                  ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                  : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
              }`}
            >
              {t(opt.labelKey)}
            </button>
          ))}
        </div>
      </div>

      {uploadType && onUploadTypeChange && (
        <div className="flex">
          <div className="flex items-center rounded-[10px] border border-white/[0.14] p-0.5">
            {UPLOAD_TYPE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => onUploadTypeChange(opt.value)}
                className={`px-3 py-[7px] rounded-[8px] text-[12px] font-medium whitespace-nowrap transition-colors duration-150 ${
                  uploadType === opt.value ? "bg-[#619CD1] text-white" : "text-white/50 hover:text-white"
                }`}
              >
                {t(opt.labelKey)}
              </button>
            ))}
          </div>
        </div>
      )}

      {showEpisodeCount && (
        <div>
          <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_episode_label")}</p>
          <input
            type="number"
            min={MIN_EPISODES}
            max={MAX_EPISODES}
            value={episodeCountInput}
            onChange={(e) => {
              const raw = e.target.value;
              setEpisodeCountInput(raw);
              const parsed = parseInt(raw, 10);
              if (!Number.isNaN(parsed)) {
                set({ episodeCount: Math.max(MIN_EPISODES, Math.min(MAX_EPISODES, parsed)) });
              }
            }}
            onBlur={() => setEpisodeCountInput(String(value.episodeCount))}
            className="w-24 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[14px] text-white outline-none focus:border-[#619CD1]/60"
          />
        </div>
      )}

      <div>
        <p className="text-[12px] text-[#8A8480] mb-2">
          {t("mithril_home_quickstart_instruction_label")} <span className="text-white/30">{t("mithril_home_optional")}</span>
        </p>
        <textarea
          value={value.customInstruction}
          onChange={(e) => set({ customInstruction: e.target.value })}
          placeholder={t("mithril_home_quickstart_instruction_placeholder")}
          rows={2}
          className="w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-[#619CD1]/60"
        />
      </div>
    </>
  );
}
