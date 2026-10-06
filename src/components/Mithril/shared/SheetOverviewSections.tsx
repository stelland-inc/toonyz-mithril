"use client";

import React, { useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { useMithril } from "../MithrilContext";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import { shortDisplayName } from "./displayName";
import { SheetGrid, SheetSectionHeader, type SheetGridItem } from "./SheetViews";

export type OverviewSection = "characters" | "items" | "backgrounds";

interface Props {
  /** Which sets to show, in the order they are drawn (always characters → items → backgrounds). */
  sections: OverviewSection[];
  /** Where the block sits relative to the page's own content: the divider goes on the facing edge. */
  edge: "above" | "below";
}

const SECTION_ORDER: OverviewSection[] = ["characters", "items", "backgrounds"];

/**
 * The other two sheet sets as read-only grids, so the character, item and background pages all scroll through
 * the same three sets: characters, then items, then backgrounds. The page's own set is the editable one; editing
 * happens there (the sidebar tabs switch pages).
 */
export function SheetOverviewSections({ sections, edge }: Props) {
  const { t } = useLanguage();
  const { propDesignerGenerator, characterSheetGenerator, getStageResult } = useMithril();

  const characters = useMemo<SheetGridItem[]>(
    () =>
      (characterSheetGenerator.result?.characters ?? []).map((c) => ({
        key: c.id,
        name: shortDisplayName(c.name),
        imageSrc: c.masterSheetImageId || c.imageId || null,
        prompt: c.masterSheetImagePrompt || c.imagePrompt || "",
        details: [
          ...(c.role && c.role !== "unknown" ? [[t("charsheet_grid_role"), c.role] as [string, string]] : []),
          ...(c.appearance ? [[t("charsheet_grid_appearance"), c.appearance] as [string, string]] : []),
        ],
      })),
    [characterSheetGenerator.result, t]
  );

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

  const data: Record<OverviewSection, { title: string; items: SheetGridItem[] }> = {
    characters: { title: t("charsheet_characters"), items: characters },
    items: { title: t("sheetgrid_items"), items },
    backgrounds: { title: t("sheetgrid_backgrounds"), items: backgrounds },
  };
  const shown = SECTION_ORDER.filter((s) => sections.includes(s));
  if (shown.length === 0) return null;

  return (
    <div className={`space-y-8 ${edge === "below" ? "border-t pt-8" : "border-b pb-8"} border-white/[0.08]`}>
      {shown.map((section) => (
        <section key={section} className="space-y-4">
          <SheetSectionHeader title={data[section].title} count={data[section].items.length} />
          <SheetGrid items={data[section].items} />
        </section>
      ))}
    </div>
  );
}
