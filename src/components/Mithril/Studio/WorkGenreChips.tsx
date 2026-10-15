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
      <p className="text-[12px] text-[#8A8480] mb-2">
        {t("charsheet_genre_label")} <span className="text-amber-400">*</span>
      </p>
      <div className="flex flex-wrap gap-2">
        {WORK_GENRES.map((opt) => (
          <button
            key={opt.id}
            type="button"
            onClick={() => onChange(opt.id)}
            className={`px-3.5 py-1.5 rounded-full text-[13px] font-medium border transition-colors duration-150 ${
              value === opt.id
                ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
            }`}
          >
            {t(opt.labelKey)}
          </button>
        ))}
      </div>
      {value === null && <p className="text-[11px] text-amber-400/80 mt-2">{t("genre_select_required")}</p>}
    </div>
  );
}
