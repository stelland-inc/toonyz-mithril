"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { AdaptationPlaceContext } from "../../services/firestore/types";
import { placeName } from "../utils/scenePlace";

interface Props {
  placeContext: AdaptationPlaceContext | null | undefined;
  /** The part on screen (0-based). */
  partIndex: number;
}

/** #970: a quiet line in the part header naming the place this part continues from. Information,
 *  not a problem: neutral styling, no `role="alert"`, and it is not part of `PartSeamSummary`.
 *  Renders nothing when there is no carried place (the first part, or an untagged previous part). */
export function CarriedPlaceNote({ placeContext, partIndex }: Props) {
  const { t } = useLanguage();
  const carried = placeContext?.carriedPlaceId;
  if (!placeContext || !carried) return null;
  const from = (placeContext.carriedFromPart ?? partIndex - 1) + 1;
  return (
    <p className="text-xs text-gray-500 dark:text-gray-400">
      {interpolate(t("story_adaptation_place_carried_note"), {
        to: partIndex + 1,
        from,
        place: placeName(carried, placeContext),
      })}
    </p>
  );
}
