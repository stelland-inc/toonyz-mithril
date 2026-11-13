"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { WORK_GENRES, type WorkGenreId } from "../config/workGenres";

/**
 * Required work-genre picker (#920) for the quickstart and New Project screens.
 * Stage 1 (IdConverter) and the StoryAdaptation stage show the same list as a select.
 */
export default function WorkGenreChips({
  value,
  onChange,
  translate,
}: {
  value: WorkGenreId | null;
  onChange: (next: WorkGenreId) => void;
  /** The homepage keeps its own page language; everywhere else uses the context's. */
  translate?: (key: TranslationKey) => string;
}) {
  const { t: contextT } = useLanguage();
  const t = translate ?? contextT;
  return (
    <div>
      <p className="mb-2 text-small font-medium text-ink-muted">
        {t("charsheet_genre_label")} <span className="text-status-draft">*</span>
      </p>
      <div className="flex flex-wrap gap-2">
        {WORK_GENRES.map((opt) => (
          <button
            key={opt.id}
            type="button"
            onClick={() => onChange(opt.id)}
            aria-pressed={value === opt.id}
            className={`h-9 px-3.5 rounded-full text-small font-medium border outline-none transition-[background-color,border-color,color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/70 ${
              value === opt.id
                ? "border-brand-strong/60 bg-brand/20 text-ink shadow-[0_6px_18px_-8px_rgb(var(--m-brand)/0.9)]"
                : "border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink hover:border-white/25"
            }`}
          >
            {t(opt.labelKey)}
          </button>
        ))}
      </div>
      {value === null && <p className="mt-2 text-small text-status-draft">{t("genre_select_required")}</p>}
    </div>
  );
}
