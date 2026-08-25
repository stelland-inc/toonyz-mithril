"use client";

import { Languages } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/shadcnUI/Popover";
import { Button } from "@/components/shadcnUI/Button";

interface TranslationBadgeProps {
  /** The Korean text the director originally typed. */
  sourceKo: string;
  /**
   * "Keep Korean" — writes the Korean value back as the canonical
   * (English-field) value and clears the stored Korean source. This is a
   * simplified version of the issue's suggested behavior: it does not
   * persist a separate "translation-exempt" flag, so a subsequent edit of
   * the same field will still attempt translation.
   */
  onKeepKorean: () => void;
}

/**
 * Small "KO→EN" badge shown next to a field whose canonical (English) value
 * was translated from a Korean source (#803). Click reveals the Korean text
 * in a popover with a "keep Korean" button.
 */
export default function TranslationBadge({ sourceKo, onKeepKorean }: TranslationBadgeProps) {
  const { t } = useLanguage();

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded-full border border-blue-400/50 bg-blue-500/10 px-1.5 py-0.5 text-[10px] font-medium text-blue-400 hover:bg-blue-500/20 transition-colors"
          title={t("prompt_translate_reveal_korean")}
        >
          <Languages className="w-3 h-3" />
          {t("prompt_translate_badge")}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80 space-y-2 text-sm">
        <div className="font-medium text-muted-foreground">
          {t("prompt_translate_reveal_korean")}
        </div>
        <div className="whitespace-pre-wrap rounded border border-border bg-muted/40 p-2 text-foreground">
          {sourceKo}
        </div>
        <Button size="sm" variant="secondary" onClick={onKeepKorean}>
          {t("prompt_translate_keep_korean")}
        </Button>
      </PopoverContent>
    </Popover>
  );
}
