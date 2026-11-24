"use client";

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { Collapse, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { checkFamily, familyKey, severityKey, shotNumber } from "@/lib/rc3/checkWording";
import { sceneLabel } from "../utils/shotLabels";

/**
 * One finding of a staging check list in plain words (owner decisions CL-1 to CL-8, 2026-11-18). The main line says
 * what kind of problem it is (its family's sentence), then where (the scene, the shot) and who (a readable name), and
 * never a rule code or a raw ID. The code, the IDs and the backend's own sentence stay one click away, under
 * "Technical details", closed by default.
 */
export function CheckLine({
  code,
  message,
  level,
  showSeverity = false,
  sceneId,
  shotId,
  name,
  className,
}: {
  code: string;
  message: string;
  /** `error` or `warning`; kept on the item as `data-level`. */
  level?: string | null;
  /** CL-7: the short "Must fix" / "Worth a look" word, for lists that mix errors and warnings. */
  showSeverity?: boolean;
  /** For lines of the direction-level lists; a scene's own list leaves it out. */
  sceneId?: string | null;
  shotId?: string | null;
  /** A readable name, already resolved; leave it out when only an ID is known. */
  name?: string | null;
  className?: string;
}) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const family = checkFamily(code);
  const shot = shotNumber(shotId);
  const where = [
    sceneId ? sceneName(t, sceneId) : null,
    shot ? interpolate(t("rc3_state_review_shot"), { shot }) : null,
    name || null,
  ].filter((part): part is string => Boolean(part));
  const ids = [sceneId, shotId].filter(Boolean).join(" ");
  return (
    <li className={cn("space-y-0.5", className)} data-level={level ?? undefined} data-code={code} data-family={family}>
      <p data-testid="check-line-main">
        {showSeverity && (
          <>
            <span className="font-semibold">{t(severityKey(level))}</span>
            {" · "}
          </>
        )}
        {t(familyKey(family))}
        {where.length > 0 && <span className="opacity-80"> ({where.join(" · ")})</span>}
      </p>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 rounded-md text-[11px] text-ink-subtle transition-colors duration-200 hover:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
      >
        <ChevronRight aria-hidden className={cn("size-3 transition-transform duration-200 ease-out-expo", open && "rotate-90")} />
        {t("rc3_state_review_details")}
      </button>
      <Collapse open={open} unmountOnExit>
        <div className="mt-0.5 space-y-0.5 border-l border-line pl-3 text-[11px] text-ink-subtle" data-testid="check-line-details">
          <div className="font-label">
            {code}
            {ids ? ` ${ids}` : ""}
          </div>
          <div>{message}</div>
        </div>
      </Collapse>
    </li>
  );
}

/** "S02_MEETING" -> "2 · Meeting"; "S03" -> "Scene 3"; anything else is left out (no raw ID in the main line). */
function sceneName(t: Parameters<typeof sceneLabel>[0], sceneId: string): string | null {
  if (/^S\d+_.+$/i.test(sceneId)) return sceneLabel(t, sceneId);
  const match = /^S0*(\d+)$/i.exec(sceneId);
  return match ? interpolate(t("rc3_check_scene"), { n: match[1] }) : null;
}
