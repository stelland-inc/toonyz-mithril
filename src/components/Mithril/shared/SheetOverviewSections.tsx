"use client";

import React, { useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { useMithril } from "../MithrilContext";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import { shortDisplayName } from "./displayName";
import { SheetGrid, SheetSectionHeader, type SheetGridItem } from "./SheetViews";

/**
 * Items and background sheets as read-only grids, shown under the character sheets so one scroll covers the
 * whole design set. Editing and generating stay in the item and background steps.
 */
export function SheetOverviewSections() {
  const { t } = useLanguage();
  const { propDesignerGenerator, getStageResult } = useMithril();

  const items = useMemo<SheetGridItem[]>(
    () =>
      (propDesignerGenerator.result?.props ?? [])
        .filter((p) => p.category === "object")
        .map((p) => ({
          key: p.id,
          name: shortDisplayName(p.name),
          imageSrc: p.designSheetImageRef || p.referenceImageRef || null,
          prompt: p.designSheetPrompt || "",
          details: p.description ? [["", p.description] as [string, string]] : [],
        })),
    [propDesignerGenerator.result]
  );

  const backgrounds = useMemo<SheetGridItem[]>(() => {
    const result = getStageResult(6) as BgSheetResultMetadata | null;
    return (result?.backgrounds ?? []).map((bg) => ({
      key: bg.id,
      name: shortDisplayName(bg.name),
      imageSrc: bg.referenceImageUrl || null,
      prompt: bg.description || "",
    }));
  }, [getStageResult, propDesignerGenerator.result]);

  return (
    <div className="space-y-8 border-t border-white/[0.08] pt-8">
      <section className="space-y-4">
        <SheetSectionHeader title={t("sheetgrid_items")} count={items.length} />
        <SheetGrid items={items} />
      </section>
      <section className="space-y-4">
        <SheetSectionHeader title={t("sheetgrid_backgrounds")} count={backgrounds.length} />
        <SheetGrid items={backgrounds} />
      </section>
    </div>
  );
}
