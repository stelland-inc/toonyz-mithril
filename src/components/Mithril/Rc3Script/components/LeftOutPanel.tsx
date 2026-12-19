"use client";

import type { ReactNode } from "react";
import { Checkbox } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { leavesOut, type LeftOut, type LeftOutWhere } from "../utils/leftOut";
import { short } from "../utils/storySource";

const WHERE: Record<LeftOutWhere, TranslationKey> = {
  opening: "rc3_left_out_opening",
  middle: "rc3_left_out_middle",
  ending: "rc3_left_out_ending",
};
/** Enough to see what kind of thing is gone; the rest is counted. */
const SHOWN = 4;

/** What the script leaves out of the story, above the script and never folded (19 Dec 2026). */
export function LeftOutPanel({ found }: { found: LeftOut }) {
  const { t } = useLanguage();
  if (!leavesOut(found)) return null;
  const quotes = (title: TranslationKey, lines: string[], testId: string) =>
    lines.length > 0 && (
      <Block title={interpolate(t(title), { n: lines.length })} testId={testId}>
        {lines.slice(0, SHOWN).map((line, i) => (
          <li key={i}>{`“${short(line, 100)}”`}</li>
        ))}
        {lines.length > SHOWN && <li className="text-ink-subtle">{interpolate(t("rc3_left_out_more"), { n: lines.length - SHOWN })}</li>}
      </Block>
    );
  return (
    <section
      aria-label={t("rc3_left_out_title")}
      className="space-y-4 rounded-2xl border border-status-draft/35 bg-status-draft/[0.07] px-4 py-4"
      data-testid="left-out"
    >
      <div className="space-y-0.5">
        <h4 className="text-small font-semibold text-ink">{t("rc3_left_out_title")}</h4>
        <p className="text-small text-ink-muted">{t("rc3_left_out_hint")}</p>
      </div>
      {found.parts.length > 0 && (
        <ul className="space-y-3 text-small" data-testid="left-out-parts">
          {found.parts.map((part, i) => (
            <li key={i} className="space-y-0.5">
              <p className="font-medium text-ink">{t(WHERE[part.where])}</p>
              {part.quote && <p className="max-w-[70ch] text-ink-muted">{short(part.quote)}</p>}
              {part.reason && (
                <p className="max-w-[70ch] text-ink-subtle">{interpolate(t("rc3_left_out_reason"), { reason: part.reason })}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      {quotes("rc3_left_out_lines", found.lines, "left-out-lines")}
      {quotes("rc3_left_out_thoughts", found.thoughts, "left-out-thoughts")}
      {found.unsettled.length > 0 && (
        <Block title={t("rc3_left_out_unsettled")} testId="left-out-unsettled">
          {found.unsettled.map((message, i) => (
            <li key={i}>{message}</li>
          ))}
        </Block>
      )}
    </section>
  );
}

function Block({ title, testId, children }: { title: string; testId: string; children: ReactNode }) {
  return (
    <div className="space-y-1 text-small" data-testid={testId}>
      <p className="font-medium text-ink">{title}</p>
      <ul className="max-w-[70ch] list-disc space-y-1 pl-5 text-ink-muted">{children}</ul>
    </div>
  );
}

/** The person's own yes to what is left out; "Approve" waits for it. */
export function LeftOutConsent({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  const { t } = useLanguage();
  return (
    <label className="flex cursor-pointer items-start gap-3 text-small text-ink">
      <Checkbox wrapperClassName="mt-0.5" checked={checked} onChange={(event) => onChange(event.target.checked)} data-testid="left-out-consent" />
      <span>{t("rc3_left_out_consent")}</span>
    </label>
  );
}
