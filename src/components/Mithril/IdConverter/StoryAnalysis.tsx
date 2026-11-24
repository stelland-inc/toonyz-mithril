"use client";

import { MapPin, Package, Sparkles, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { IdConverterEntity } from "../services/firestore/types";

export interface AnalysisPart {
  label: string;
  charCount: number;
  cliffhanger?: string;
}

const GROUPS: { type: string; icon: LucideIcon; titleKey: TranslationKey }[] = [
  { type: "CHARACTER", icon: Users, titleKey: "story_analysis_characters" },
  { type: "LOCATION", icon: MapPin, titleKey: "story_analysis_places" },
  { type: "ITEM", icon: Package, titleKey: "story_analysis_items" },
];

/**
 * What the story preparation found: the people, places and items the script and the sheets will
 * use (the glossary), and how the story was split into episodes. Read-only.
 */
export function StoryAnalysis({
  glossary,
  parts,
  preparing,
}: {
  glossary: IdConverterEntity[];
  parts: AnalysisPart[];
  preparing: boolean;
}) {
  const { t } = useLanguage();

  if (glossary.length === 0 && parts.length === 0) {
    return (
      <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 text-center">
        <span className="flex size-11 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong">
          <Sparkles className="size-5" aria-hidden />
        </span>
        <p className="max-w-sm text-small text-ink-muted">
          {preparing ? t("story_analysis_preparing") : t("story_analysis_empty")}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {GROUPS.map(({ type, icon: Icon, titleKey }) => {
        const entities = glossary.filter((entity) => entity.type === type);
        if (entities.length === 0) return null;
        return (
          <section key={type} className="space-y-3">
            <h4 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">
              <Icon className="size-3.5 text-brand-strong" aria-hidden />
              {t(titleKey)}
              <span className="font-label tabular-nums text-ink-subtle/80">{entities.length}</span>
              <span aria-hidden className="h-px flex-1 bg-line" />
            </h4>
            <ul className="grid gap-2 sm:grid-cols-2">
              {entities.map((entity) => {
                const description = entity.variants.find((variant) => variant.description)?.description;
                return (
                  <li key={`${type}-${entity.name}`} className="rounded-2xl border border-line bg-white/[0.02] px-3.5 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-small font-semibold text-ink">{entity.name}</span>
                      {entity.variants.length > 1 && (
                        <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[11px] text-ink-subtle">
                          {interpolate(t("story_analysis_variants"), { count: entity.variants.length })}
                        </span>
                      )}
                    </div>
                    {description && <p className="mt-1 line-clamp-3 text-[12px] leading-relaxed text-ink-muted">{description}</p>}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}

      {parts.length > 0 && (
        <section className="space-y-3">
          <h4 className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">
            {t("story_analysis_episodes")}
            <span className="font-label tabular-nums text-ink-subtle/80">{parts.length}</span>
            <span aria-hidden className="h-px flex-1 bg-line" />
          </h4>
          <ol className="space-y-2">
            {parts.map((part) => (
              <li key={part.label} className="rounded-2xl border border-line bg-white/[0.02] px-3.5 py-3">
                <div className="flex items-center justify-between gap-3">
                  <span className="rounded-md bg-brand/15 px-2 py-0.5 font-label text-[11px] uppercase tracking-[0.12em] text-brand-strong">{part.label}</span>
                  <span className="text-[12px] tabular-nums text-ink-subtle">
                    {part.charCount.toLocaleString()} {t("chars")}
                  </span>
                </div>
                {part.cliffhanger && (
                  <p className="mt-2 border-l-2 border-brand-strong/50 pl-3 text-small italic leading-relaxed text-ink">&ldquo;{part.cliffhanger}&rdquo;</p>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
