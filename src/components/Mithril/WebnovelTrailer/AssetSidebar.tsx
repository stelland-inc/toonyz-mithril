"use client";

import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { useMithril } from "../MithrilContext";
import { getStageIdByKey } from "../config/projectTypes";
import { BACKGROUND_ANGLES } from "../services/firestore/types";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import type { CharacterAssetRef, BackgroundAssetRef } from "../ImageGenerator/types";

/**
 * #598: the video stage carries the same "캐릭터 & 아이템" / "배경" sidebar the
 * image stage has, so the reference assets stay visible while reviewing clips.
 *
 * Read-only on purpose — assets are authored in PropDesigner and BgSheetGenerator;
 * this stage only consumes them, so there is no upload/replace affordance here.
 */

const getBackgroundLocationNumber = (backgroundName: string, fallbackIndex: number): number => {
  const match = backgroundName.match(/\d+/);
  return match ? parseInt(match[0], 10) : fallbackIndex + 1;
};

interface AssetSidebarProps {
  /** Backgrounds carry a partIndex; only the selected part's are relevant. */
  partIndex: number;
  isOpen: boolean;
  /** Stage settings the mockup keeps out of the toolbar, rendered above the assets. */
  children?: React.ReactNode;
}

export default function AssetSidebar({ partIndex, isOpen, children }: AssetSidebarProps) {
  const { language, dictionary } = useLanguage();
  const { propDesignerGenerator, getStageResult, projectType } = useMithril();

  const [isCharacterOpen, setIsCharacterOpen] = useState(true);
  const [isBackgroundOpen, setIsBackgroundOpen] = useState(true);

  const bgStageId = useMemo(
    () => getStageIdByKey(projectType, "bg-sheet"),
    [projectType]
  );

  // A missing upstream result means the stage never completed — report 미완료
  // instead of rendering an empty list that reads like "no assets exist".
  const { characterAssets, charactersMissing } = useMemo(() => {
    const propResult = propDesignerGenerator.result;
    if (!propResult?.props) return { characterAssets: [] as CharacterAssetRef[], charactersMissing: true };
    return {
      characterAssets: propResult.props
        .filter((p) => (p.category === "character" || p.category === "object") && !!p.designSheetImageRef)
        .map((prop) => ({ id: prop.id, name: prop.name, imageUrl: prop.designSheetImageRef })),
      charactersMissing: false,
    };
  }, [propDesignerGenerator.result]);

  const { backgroundAssets, backgroundsMissing } = useMemo(() => {
    const bgResult = bgStageId === undefined
      ? null
      : (getStageResult(bgStageId) as BgSheetResultMetadata | null);
    if (!bgResult?.backgrounds) return { backgroundAssets: [] as BackgroundAssetRef[], backgroundsMissing: true };
    return {
      backgroundAssets: bgResult.backgrounds
        .filter((bg) => bg.partIndex === undefined || bg.partIndex === partIndex)
        .map((bg) => ({
          id: bg.id,
          name: bg.name,
          description: bg.description,
          partIndex: bg.partIndex,
          angles: bg.images.map((img) => ({ angle: img.angle, imageRef: img.imageId || "" })),
        })),
      backgroundsMissing: false,
    };
  }, [bgStageId, getStageResult, partIndex]);

  const backgroundEntries = useMemo(() => {
    // Sorted by name so the slot labels match BgSheetGenerator's numbering.
    const sorted = [...backgroundAssets].sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { numeric: true })
    );
    return sorted.flatMap((bg, bgSortedIndex) =>
      (bg.angles || []).map((angle) => {
        const standardAngleIndex = BACKGROUND_ANGLES.indexOf(angle.angle as (typeof BACKGROUND_ANGLES)[number]);
        const slotLabel = standardAngleIndex >= 0
          ? `${getBackgroundLocationNumber(bg.name, bgSortedIndex)}-${standardAngleIndex + 1}`
          : angle.angle;
        return { key: `${bg.id}-${angle.angle}`, name: bg.name, slotLabel, imageRef: angle.imageRef };
      })
    );
  }, [backgroundAssets]);

  const incompleteBadge = (title: string) => (
    <span
      className="text-[9px] font-black text-rose-300 bg-rose-900/40 border border-rose-500/50 px-2 py-0.5 rounded-full"
      title={title}
    >
      미완료
    </span>
  );

  return (
    <div
      className={`w-full lg:w-72 flex-shrink-0 space-y-4 h-[calc(100vh-6rem)] overflow-y-auto no-scrollbar pt-12 lg:pt-3 lg:absolute lg:inset-y-0 lg:left-0 lg:z-30 lg:bg-slate-900/95 lg:backdrop-blur-md lg:border-r lg:border-slate-700/50 lg:rounded-r-2xl lg:px-3 lg:shadow-2xl ${
        isOpen ? "" : "hidden"
      }`}
    >
      {children}

      {/* 캐릭터 & 아이템 */}
      <div className="bg-slate-800/60 rounded-xl p-4 border border-yellow-500/30">
        <button
          type="button"
          onClick={() => setIsCharacterOpen((prev) => !prev)}
          aria-expanded={isCharacterOpen}
          className="w-full flex items-center gap-1.5"
        >
          <ChevronDown
            className={`w-3.5 h-3.5 text-yellow-500 transition-transform ${isCharacterOpen ? "rotate-180" : ""}`}
          />
          <h3 className="text-[10px] font-black text-yellow-500 uppercase">
            {phrase(dictionary, "assets_characters_items", language) || "캐릭터 & 아이템"} ({characterAssets.length})
          </h3>
          {charactersMissing && incompleteBadge("Character design data could not be loaded from the Prop Designer stage")}
        </button>

        {isCharacterOpen && (characterAssets.length === 0 ? (
          <p className="text-[10px] text-slate-500 italic text-center py-2 mt-2">
            {phrase(dictionary, "assets_characters_empty", language) || "캐릭터 시트 없음 — 캐릭터 & 아이템 단계에서 생성"}
          </p>
        ) : (
          <div className="grid grid-cols-3 gap-2 max-h-40 overflow-y-auto no-scrollbar mt-3">
            {characterAssets.map((char) => (
              <div
                key={char.id}
                className="bg-slate-900 rounded-lg overflow-hidden border border-slate-700"
                title={char.name}
              >
                <div className="aspect-square bg-black/40">
                  {char.imageUrl ? (
                    <img src={char.imageUrl} alt={char.name} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <span className="text-[8px] text-slate-500">No img</span>
                    </div>
                  )}
                </div>
                <p className="px-1 py-0.5 text-[8px] text-slate-400 truncate text-center">{char.name}</p>
              </div>
            ))}
          </div>
        ))}
      </div>

      {/* 배경 */}
      <div className="bg-slate-800/60 rounded-xl p-4 border border-cyan-500/30">
        <button
          type="button"
          onClick={() => setIsBackgroundOpen((prev) => !prev)}
          aria-expanded={isBackgroundOpen}
          className="w-full flex items-center gap-1.5"
        >
          <ChevronDown
            className={`w-3.5 h-3.5 text-cyan-400 transition-transform ${isBackgroundOpen ? "rotate-180" : ""}`}
          />
          <h3 className="text-[10px] font-black text-cyan-400 uppercase">
            {phrase(dictionary, "assets_backgrounds", language) || "배경"} ({backgroundEntries.length})
          </h3>
          {backgroundsMissing && incompleteBadge("Background sheet data could not be loaded from the BG Sheet stage")}
        </button>

        {isBackgroundOpen && (backgroundEntries.length === 0 ? (
          <p className="text-[10px] text-slate-500 italic text-center py-2 mt-2">
            {phrase(dictionary, "assets_backgrounds_empty", language) || "배경 없음 — 배경 단계에서 생성"}
          </p>
        ) : (
          <div className="grid grid-cols-3 gap-2 max-h-48 overflow-y-auto no-scrollbar mt-3">
            {backgroundEntries.map((entry) => (
              <div
                key={entry.key}
                className="bg-slate-900 rounded-lg overflow-hidden border border-slate-700 relative"
                title={`${entry.name} - ${entry.slotLabel}`}
              >
                <div className="aspect-video bg-black/40">
                  {entry.imageRef ? (
                    <img src={entry.imageRef} alt={entry.slotLabel} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <span className="text-[8px] text-slate-500">No img</span>
                    </div>
                  )}
                </div>
                <span className="absolute bottom-0 left-0 right-0 bg-black/60 text-[8px] text-slate-300 text-center">
                  {entry.slotLabel}
                </span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
