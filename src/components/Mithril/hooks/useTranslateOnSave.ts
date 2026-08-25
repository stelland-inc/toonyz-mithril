"use client";

import { useCallback, useState } from "react";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { containsHangul } from "@/lib/promptTranslate";

export interface TranslateOnSaveResult {
  /** The value to persist as the canonical (English) field. */
  finalValue: string;
  /** The Korean source to store in `promptSourceKo[field]`, or `null` to clear it. */
  sourceKo: string | null;
  /** Whether the value was actually translated by the model. */
  translated: boolean;
}

type PromptTranslateSkipReason =
  | "not_korean"
  | "safety_blocked"
  | "glossary_unavailable"
  | "no_api_key"
  | "provider_error";

interface PromptTranslateResponse {
  text: string;
  translated: boolean;
  maskedTokens: string[];
  reason?: PromptTranslateSkipReason;
}

/**
 * A safety block is the expected outcome on NSFW project types: the prompt
 * simply stays Korean. Toasting it as an error on every save would make the
 * whole stage feel broken, so it degrades quietly.
 */
function isExpectedSkip(reason?: PromptTranslateSkipReason): boolean {
  return reason === "safety_blocked";
}

/**
 * Shared translate-on-save helper for #803. Wraps the `/api/prompt-translate`
 * call: detects Korean, posts to the route, and returns the value that
 * should be persisted as the canonical field plus the Korean source (if any)
 * to keep for redisplay.
 *
 * English-only input never calls the network (mirrors the route's own
 * short-circuit, so the caller-side check here is just an optimization).
 */
export function useTranslateOnSave() {
  const [isTranslating, setIsTranslating] = useState(false);
  const { toast } = useToast();
  const { t } = useLanguage();

  const save = useCallback(
    async (
      value: string,
      kind: "image" | "video",
      projectId: string
    ): Promise<TranslateOnSaveResult> => {
      if (!containsHangul(value)) {
        return { finalValue: value, sourceKo: null, translated: false };
      }

      setIsTranslating(true);
      try {
        const res = await fetch("/api/prompt-translate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId, text: value, kind }),
        });

        if (!res.ok) {
          toast({
            title: t("prompt_translate_failed_toast"),
            description: t("prompt_translate_failed_toast_desc"),
            variant: "destructive",
          });
          // Canonical field keeps the Korean text as-is; there is no
          // translation to reveal, so no Korean *source* is stored.
          return { finalValue: value, sourceKo: null, translated: false };
        }

        const data = (await res.json()) as PromptTranslateResponse;
        if (!data.translated) {
          if (!isExpectedSkip(data.reason)) {
            toast({
              title: t("prompt_translate_failed_toast"),
              description: t("prompt_translate_failed_toast_desc"),
              variant: "destructive",
            });
          }
          // Canonical field keeps the Korean text as-is; there is no
          // translation to reveal, so no Korean *source* is stored.
          return { finalValue: value, sourceKo: null, translated: false };
        }

        return { finalValue: data.text, sourceKo: value, translated: true };
      } catch {
        toast({
          title: t("prompt_translate_failed_toast"),
          description: t("prompt_translate_failed_toast_desc"),
          variant: "destructive",
        });
        // Same as the two branches above: the canonical field keeps the
        // Korean, so there is no translation to reveal. Returning the Korean
        // as `sourceKo` too would render a badge claiming a translation
        // happened and make "keep Korean" a no-op that rewrites the same text.
        return { finalValue: value, sourceKo: null, translated: false };
      } finally {
        setIsTranslating(false);
      }
    },
    [toast, t]
  );

  return { save, isTranslating };
}
