"use client";

import { useId, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { FrameReferenceSnapshot } from "../services/firestore/types";
import { humanizeIdTokens } from "./displayName";
import { REFERENCE_ROLES, type ReferenceRole } from "./frameReferences";

// #967. Masters and local uploads are character references too, and a ref frame is an earlier frame.
const ROLE_KEYS: Record<ReferenceRole, TranslationKey> = {
  sheet: "imagegen_refs_role_sheet",
  upload: "imagegen_refs_role_sheet",
  master: "imagegen_refs_role_sheet",
  background: "imagegen_refs_role_background",
  prior_frame: "imagegen_refs_role_prior_frame",
  ref_frame: "imagegen_refs_role_prior_frame",
};

const isReferenceRole = (role: string | undefined): role is ReferenceRole =>
  !!role && (REFERENCE_ROLES as readonly string[]).includes(role);

const isFrameRole = (role: ReferenceRole | null) => role === "prior_frame" || role === "ref_frame";

/** "C_TAEUK_PRESENT (Taeuk)" -> "Taeuk"; "Background: Throne room" -> "Throne room"; a bare token is humanized. */
function referenceName(label: string): string {
  const trimmed = label.trim();
  const readable = /\(([^()]+)\)\s*$/.exec(trimmed);
  if (readable) return readable[1].trim();
  return humanizeIdTokens(trimmed.replace(/^(Background|Character):\s*/i, ""));
}

interface FrameReferenceStripProps {
  /** The references of the frame's latest image job; undefined for a frame from before they were recorded. */
  references?: FrameReferenceSnapshot[];
  /** Character tokens in the prompt or the clip roster that no sheet covers. */
  missingSheets?: string[];
  onOpenImage: (url: string) => void;
}

/**
 * Read-only: what the backend was sent for this frame's image, and whether each one loaded. No add, remove
 * or reorder (#967). Collapsed to one line by default; the missing-sheet warning stays visible because
 * it is the part the director can act on.
 */
export default function FrameReferenceStrip({ references, missingSheets = [], onOpenImage }: FrameReferenceStripProps) {
  const { t } = useLanguage();
  const [isOpen, setIsOpen] = useState(false);
  const listId = useId();

  if (references === undefined && missingSheets.length === 0) return null;

  return (
    <div className="space-y-1">
      {references !== undefined && (
        <>
          <button
            type="button"
            onClick={() => setIsOpen((open) => !open)}
            aria-expanded={isOpen}
            aria-controls={listId}
            className="flex w-full items-center justify-between text-[11px] font-bold text-slate-200 hover:text-white focus:outline-none focus-visible:ring-1 focus-visible:ring-blue-400 rounded"
          >
            <span>{interpolate(t("imagegen_refs_title"), { n: references.length })}</span>
            {isOpen ? <ChevronUp className="h-3 w-3" aria-hidden="true" /> : <ChevronDown className="h-3 w-3" aria-hidden="true" />}
          </button>

          <div id={listId} hidden={!isOpen}>
            {references.length === 0 ? (
              <p className="text-[10px] text-slate-400 bg-slate-900/60 p-2 rounded border border-slate-700">
                {t("imagegen_refs_none")}
              </p>
            ) : (
              <ul className="flex flex-wrap gap-2 bg-slate-900/60 p-2 rounded border border-slate-700">
                {references.map((ref, i) => {
                  const role = isReferenceRole(ref.role) ? ref.role : null;
                  const name = referenceName(ref.label);
                  const frameLabel = ref.label.replace(/^Frame\s+/i, "");
                  const roleText = role
                    ? interpolate(t(ROLE_KEYS[role]), { label: frameLabel })
                    : null;
                  // An earlier frame is named by its role line ("Earlier frame 2A"); everything else by what it shows.
                  const caption = isFrameRole(role) ? roleText : name;
                  const accessibleName = [roleText, isFrameRole(role) ? null : name].filter(Boolean).join(": ");
                  const notLoaded = ref.loaded === false;

                  return (
                    <li key={`${ref.url}-${i}`} className="flex w-14 flex-col items-center gap-0.5">
                      {notLoaded ? (
                        <div
                          role="img"
                          aria-label={`${accessibleName || name}: ${t("imagegen_refs_not_loaded")}`}
                          className="flex h-10 w-10 items-center justify-center rounded border border-rose-500/60 bg-rose-950/40"
                        >
                          <AlertTriangle className="h-4 w-4 text-rose-400" aria-hidden="true" />
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onOpenImage(ref.url)}
                          aria-label={accessibleName || name}
                          className="rounded focus:outline-none focus-visible:ring-1 focus-visible:ring-blue-400"
                        >
                          <img
                            src={ref.url}
                            alt={roleText ?? name}
                            loading="lazy"
                            className="h-10 w-10 rounded border border-slate-700 object-cover"
                          />
                        </button>
                      )}
                      <span className="w-full truncate text-center text-[10px] text-slate-400" title={caption ?? name}>
                        {caption}
                      </span>
                      {role && !isFrameRole(role) && (
                        <span className="w-full truncate text-center text-[9px] text-slate-500">{roleText}</span>
                      )}
                      {notLoaded && (
                        <span className="w-full truncate text-center text-[9px] text-rose-400">
                          {t("imagegen_refs_not_loaded")}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}

      {missingSheets.map((token) => (
        <p key={token} className="flex items-start gap-1 text-[10px] text-amber-400">
          <AlertTriangle className="mt-px h-3 w-3 shrink-0" aria-hidden="true" />
          <span>{interpolate(t("imagegen_refs_missing_sheet"), { name: humanizeIdTokens(token) })}</span>
        </p>
      ))}
    </div>
  );
}
