"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Prop } from "./types";

/**
 * Role / age / gender / personality chips on a character card, plus (#968, FR8) the basis
 * of a source-backed gender: a "from source" qualifier and the quote it came from. An unset
 * gender stays an empty value with no label, and a prop saved before #968 has no
 * `genderSource`, so it renders exactly as before.
 */
export function CharacterAttributeChips({ prop }: { prop: Prop }) {
  const { t } = useLanguage();
  if (!prop.role) return null;

  const fromSource = prop.genderSource === "source" && Boolean(prop.gender);
  const evidence = fromSource && prop.genderEvidence
    ? interpolate(t("propdesigner_gender_evidence"), { quote: prop.genderEvidence })
    : "";

  return (
    <>
      <div className="flex flex-wrap gap-x-4 gap-y-1 bg-black/40 rounded px-3 py-2 text-[10px] text-gray-400">
        <span>
          {t("propdesigner_role_prefix")}<b className="text-gray-200">{prop.role}</b>
        </span>
        <span>
          {t("propdesigner_age_prefix")}<b className="text-gray-200">{prop.age}</b>
        </span>
        <span>
          {t("propdesigner_gender_prefix")}<b className="text-gray-200">{prop.gender}</b>
          {fromSource ? (
            <span className="ml-1 text-gray-500" data-testid="gender-from-source">
              ({t("propdesigner_gender_from_source")})
            </span>
          ) : null}
        </span>
        <span>
          {t("propdesigner_personality_prefix")}<b className="text-gray-200">{prop.personality}</b>
        </span>
      </div>
      {evidence ? (
        <div className="text-[10px] text-gray-500 line-clamp-1 px-3" title={evidence} data-testid="gender-evidence">
          {evidence}
        </div>
      ) : null}
    </>
  );
}
