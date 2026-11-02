"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { AdaptationPlaceContext, AdaptedScene } from "../../services/firestore/types";
import { placeName, placeOptions, placePatch } from "../utils/scenePlace";

interface Props {
  placeId?: string | null;
  placeContext: AdaptationPlaceContext;
  onChange: (patch: Pick<AdaptedScene, "placeId" | "placeSource">) => void;
}

/** #970: lets a director set or change the scene's place from this part's places and the carried
 *  one. A native select, so it keeps keyboard focus and a label. It writes `placeId` and
 *  `placeSource` only; `backgroundContext` stays the director's to edit. */
export function ScenePlaceControl({ placeId, placeContext, onChange }: Props) {
  const { t } = useLanguage();
  const options = placeOptions(placeContext);
  const current = placeId?.trim() || "";
  const listed = options.some((option) => option.id === current);

  return (
    // The control sits in a clickable scene header; neither a click nor Enter/Space may toggle it.
    <label
      className="flex items-center gap-1 text-[10px] font-semibold text-gray-500 dark:text-gray-400"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
    >
      {t("story_adaptation_place_label")}
      <select
        value={current}
        onChange={(e) => onChange(placePatch(e.target.value || null, placeContext))}
        className="max-w-[10rem] rounded border border-gray-300 bg-white px-1 py-0.5 text-[10px] font-normal text-gray-700 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
      >
        <option value="">{t("story_adaptation_place_unset")}</option>
        {/* A place the source does not support stays selectable so the select shows what is saved. */}
        {current && !listed && <option value={current}>{placeName(current, placeContext)}</option>}
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.kind === "carried"
              ? interpolate(t("story_adaptation_place_option_carried"), { place: option.name })
              : option.name}
          </option>
        ))}
      </select>
    </label>
  );
}
