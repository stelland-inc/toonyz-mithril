"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import type { HardSceneState } from "../utils/hardSceneLookup";
import {
  HARD_SCENE_BUCKET_LABEL_KEYS,
  HARD_SCENE_CODE_LABEL_KEYS,
  HARD_SCENE_REASON_KEYS,
  hardSceneBucket,
  type HardSceneBucket,
} from "./hardSceneLabels";

const BUCKET_CLASS: Record<HardSceneBucket, string> = {
  priority: "border-red-500/60 bg-red-500/15 text-red-300",
  caution: "border-amber-500/60 bg-amber-500/10 text-amber-300",
  clear: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
  unassessed: "border-gray-600 bg-gray-800 text-gray-400",
};

/** Each state has its own shape as well as its own label, so colour is never the only signal. */
export function HardSceneMark({ bucket }: { bucket: HardSceneBucket }) {
  const common = { width: 12, height: 12, viewBox: "0 0 24 24", "aria-hidden": true, className: "shrink-0" } as const;
  if (bucket === "priority" || bucket === "caution") {
    return (
      <svg {...common} data-shape={bucket === "priority" ? "triangle-filled" : "triangle-outline"} fill={bucket === "priority" ? "currentColor" : "none"} stroke="currentColor" strokeWidth={2} strokeLinejoin="round">
        <path d="M12 3 22 20H2z" />
      </svg>
    );
  }
  if (bucket === "clear") return null;
  return (
    <svg {...common} data-shape="circle-dashed" fill="none" stroke="currentColor" strokeWidth={2} strokeDasharray="3 3">
      <circle cx="12" cy="12" r="9" />
    </svg>
  );
}

/** Warn-only badge for one clip (#971). Opens a panel with the quotes, or the reason it was not assessed. */
export function HardSceneBadge({ state }: { state: HardSceneState }) {
  const { t } = useLanguage();
  const bucket = hardSceneBucket(state);
  const label = t(HARD_SCENE_BUCKET_LABEL_KEYS[bucket]);

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`${t("hard_scene_badge_label")}: ${label}`}
          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400 ${BUCKET_CLASS[bucket]}`}
        >
          <HardSceneMark bucket={bucket} />
          {label}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 space-y-2 border-gray-700 bg-gray-900 text-xs text-gray-200">
        <p className="font-semibold text-white">{label}</p>
        {state.state === "assessed" && state.level > 0 && (
          <>
            <ul className="space-y-1.5">
              {state.codes.map((code) => {
                const quote = state.evidence.find((e) => e.code === code)?.quote;
                return (
                  <li key={code}>
                    <span className="font-medium">{t(HARD_SCENE_CODE_LABEL_KEYS[code])}</span>
                    {quote && <q className="mt-0.5 block text-gray-400">{quote}</q>}
                  </li>
                );
              })}
            </ul>
            {state.level === 2 && <p>{t("hard_scene_rewrite_hint")}</p>}
          </>
        )}
        {state.state === "assessed" && state.level === 0 && <p>{t("hard_scene_clear_note")}</p>}
        {state.state === "withheld" && (
          <>
            <p>{t(HARD_SCENE_REASON_KEYS[state.reason])}</p>
            {state.reviewReasons.length > 0 && (
              <ul className="list-disc pl-4 text-gray-400">
                {state.reviewReasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
          </>
        )}
        {state.state === "stale" && <p>{t("hard_scene_stale_note")}</p>}
        {state.state === "none" && <p>{t("hard_scene_none_note")}</p>}
        <p className="border-t border-gray-800 pt-2 text-[10px] text-gray-500">{t("hard_scene_advisory")}</p>
      </PopoverContent>
    </Popover>
  );
}
