"use client";

import { AlertTriangle } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { humanizeIdTokens } from "./displayName";
import { missingCharacterSheets, type SheetLike } from "./sheetMatching";

interface Props {
  /** Prompts of the frames about to be generated. */
  prompts: string[];
  /** Sheets that exist (characters and items). */
  assets: SheetLike[];
  /** Hide until the sheets have loaded, so the notice does not flash while they are fetched. */
  ready: boolean;
}

/**
 * Frames refer to characters by token. A character without a design sheet is drawn from the text alone,
 * so it can look different in every frame — say so before the images are generated.
 */
export default function MissingSheetsNotice({ prompts, assets, ready }: Props) {
  const { t } = useLanguage();
  if (!ready || prompts.length === 0) return null;
  const missing = missingCharacterSheets(prompts, assets);
  if (missing.length === 0) return null;
  const names = [...new Set(missing.map((token) => humanizeIdTokens(token)))];

  return (
    <div role="status" className="flex items-start gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
      <div className="min-w-0">
        <p className="font-semibold">{t("sheets_missing_title")}</p>
        <p className="mt-0.5 text-amber-100/80">
          <span className="font-medium">{names.join(", ")}</span> — {t("sheets_missing_body")}
        </p>
      </div>
    </div>
  );
}
