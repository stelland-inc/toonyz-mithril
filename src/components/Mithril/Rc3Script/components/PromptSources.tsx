"use client";

import { ArrowRight, ListTree } from "lucide-react";

import { useLanguage } from "@/contexts/LanguageContext";
import { Disclosure, StatusPill } from "@/features/studio/Workspace";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { requestFix } from "@/lib/nav/fixTarget";

/** One thing a shot's picture is made from, as the backend's `rc3_prompt_sources` lists it. */
export interface Rc3PromptSource {
  part: "camera" | "person" | "action" | "framing" | "place" | "object" | "own";
  step: "step3" | "step4" | "step5";
  id?: string;
  name?: string;
  version?: number;
  /** Null: there is no card to approve. */
  approved: boolean | null;
  /** The approved Direction's own sentence, or the person's own words. */
  said?: string;
}

const PARTS: Record<Rc3PromptSource["part"], TranslationKey> = {
  camera: "rc3_src_camera",
  person: "rc3_src_person",
  action: "rc3_src_action",
  framing: "rc3_src_framing",
  place: "rc3_src_place",
  object: "rc3_src_object",
  own: "rc3_src_own",
};
const STEPS: Record<Rc3PromptSource["step"], TranslationKey> = {
  step3: "rc3_fact_step_characters_places",
  step4: "rc3_fact_step_direction",
  step5: "rc3_fact_step_storyboard",
};

/**
 * Owner, 2026-12-19: a picture is made only from what was approved in Step 3 and Step 4. This says, for one shot, which
 * card or which sentence each part of the next picture comes from, and which still waits for a yes (one click away).
 */
export function PromptSources({ sources, shotId }: { sources?: Rc3PromptSource[]; shotId: string }) {
  const { t } = useLanguage();
  if (!sources || sources.length === 0) return null;
  const waiting = new Set(sources.filter((s) => s.approved === false).map((s) => s.id ?? s.part)).size;
  return (
    <div data-testid={`prompt-sources-${shotId}`}>
      <Disclosure
        variant="inline"
        title={waiting > 0 ? interpolate(t("rc3_src_title_waiting"), { n: String(waiting) }) : t("rc3_src_title")}
        icon={ListTree}
      >
        <ul className="divide-y divide-line px-3.5 py-1">
          {sources.map((source, i) => (
            <li key={`${source.part}:${source.id ?? i}`} className="flex flex-wrap items-start gap-x-3 gap-y-1 py-2.5">
              <div className="min-w-0 flex-1 basis-56 space-y-0.5">
                <p className="text-xs text-ink-subtle">
                  {t(PARTS[source.part])} · {t(STEPS[source.step])}
                </p>
                {source.name && <p className="break-words text-small font-medium text-ink">{source.name}</p>}
                {source.said && <q className="block break-words text-small leading-relaxed text-ink-muted">{source.said}</q>}
              </div>
              {source.approved === false && source.id ? (
                <button
                  type="button"
                  onClick={() => requestFix({ stage: 41, id: `sheet:${source.id?.split(":").slice(1).join(":")}` })}
                  className="inline-flex items-center gap-1.5 rounded-full border border-status-draft/40 bg-status-draft/10 px-3 py-1 text-xs font-medium text-ink transition-colors hover:border-status-draft hover:bg-status-draft/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                >
                  {t("rc3_src_approve")}
                  <ArrowRight aria-hidden className="size-3.5" />
                </button>
              ) : source.approved ? (
                <StatusPill tone="ready">{t("rc3_pplan_approved")}</StatusPill>
              ) : null}
            </li>
          ))}
        </ul>
      </Disclosure>
    </div>
  );
}
