"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3RenderContract } from "../../services/firestore/types";
import { TechnicalDetails } from "./DirectionReviewRail";

/**
 * Slice 4: on a drawn keyframe, how many sentences of its storyboard text the render contract left out of the request
 * because they contradicted the approved facts (the camera's room, something this camera does not see, which way an
 * object faces, a wall finish, a person's hair). The sentences and the facts they broke are in the technical fold.
 */
export function ContractRemovedLine({ contract, shotId }: { contract: Rc3RenderContract | null | undefined; shotId: string }) {
  const { t } = useLanguage();
  const removed = contract?.validation?.removed ?? [];
  if (removed.length === 0) return null;
  return (
    <div className="text-xs text-ink-muted" data-testid={`frame-contract-removed-${shotId}`}>
      <p>{interpolate(t("rc3_contract_removed_line"), { n: String(removed.length) })}</p>
      <TechnicalDetails label={t("rc3_fact_technical")}>
        {removed.map((r) => `${r.code}: "${r.sentence}" (${r.fact})`).join("\n")}
      </TechnicalDetails>
    </div>
  );
}
