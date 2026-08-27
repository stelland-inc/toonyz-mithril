"use client";

import { Sparkles } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/shadcnUI/Popover";

interface PromptReadingBadgeProps {
  /** The canonical English text this cell renders a Korean translation of. */
  englishText: string;
}

/**
 * Marker for a cell showing a machine-translated *rendering* of a canonical
 * English prompt (#804) — distinct from `TranslationBadge`, which marks a
 * canonical field that a director's Korean edit was translated *into*.
 * Hover/click reveals the English original; this never affects what gets
 * persisted or sent to a provider.
 */
export default function PromptReadingBadge({ englishText }: PromptReadingBadgeProps) {
  const { t } = useLanguage();

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded-full border border-gray-400/40 bg-gray-500/10 px-1.5 py-0.5 text-[10px] font-medium text-gray-400 hover:bg-gray-500/20 transition-colors"
          title={t("prompt_reading_show_english")}
        >
          <Sparkles className="w-3 h-3" />
          {t("prompt_reading_badge")}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80 space-y-2 text-sm">
        <div className="font-medium text-muted-foreground">
          {t("prompt_reading_show_english")}
        </div>
        <div className="whitespace-pre-wrap rounded border border-border bg-muted/40 p-2 text-foreground">
          {englishText}
        </div>
      </PopoverContent>
    </Popover>
  );
}
