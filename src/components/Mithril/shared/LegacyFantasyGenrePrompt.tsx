"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { useMithril } from "../MithrilContext";
import { FANTASY_SPLIT, WORK_GENRES, planGenreMigration, type WorkGenreId } from "../config/workGenres";

const LABEL_KEYS = Object.fromEntries(WORK_GENRES.map((g) => [g.id, g.labelKey])) as Record<
  WorkGenreId,
  (typeof WORK_GENRES)[number]["labelKey"]
>;

/**
 * #920 step 5: v1.1 splits "Fantasy" into romance_fantasy / battle_fantasy, so a project
 * saved as "Fantasy" can't be migrated silently. Asks once per open; "later" leaves it
 * as is, and the backend runs the `default` direction rules until the user answers.
 */
export default function LegacyFantasyGenrePrompt() {
  const { t } = useLanguage();
  const { currentProjectId, pipelineSettings, setPipelineSettings } = useMithril();
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  if (!currentProjectId || dismissedFor === currentProjectId) return null;
  if (planGenreMigration(pipelineSettings.genreHint).kind !== "ask") return null;

  const choose = async (genre: WorkGenreId) => {
    setSaving(true);
    try {
      await setPipelineSettings({ genreHint: genre });
    } catch (err) {
      console.error("[LegacyFantasyGenrePrompt] Failed to save genre:", err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 px-6">
      <div className="w-full max-w-md rounded-2xl border border-gray-200 dark:border-white/[0.14] bg-white dark:bg-[#0E0E0E] p-6 shadow-xl">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">{t("genre_fantasy_split_title")}</h3>
        <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">{t("genre_fantasy_split_body")}</p>
        <div className="mt-5 flex gap-2">
          {FANTASY_SPLIT.map((genre) => (
            <button
              key={genre}
              type="button"
              disabled={saving}
              onClick={() => void choose(genre)}
              className="flex-1 rounded-xl bg-[#619CD1] py-2.5 text-sm font-semibold text-white hover:bg-[#4A85BA] disabled:opacity-60"
            >
              {t(LABEL_KEYS[genre])}
            </button>
          ))}
        </div>
        <button
          type="button"
          disabled={saving}
          onClick={() => setDismissedFor(currentProjectId)}
          className="mt-3 w-full text-sm text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 disabled:opacity-60"
        >
          {t("genre_fantasy_split_later")}
        </button>
      </div>
    </div>
  );
}
