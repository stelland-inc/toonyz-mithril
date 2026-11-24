"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3GlossaryGap, Rc3SheetKind } from "../utils/sheets";

/** Count labels, in the order the sheet rows come (characters, places, items). */
const COUNT_KEYS: Array<[Rc3SheetKind, TranslationKey]> = [
  ["character", "rc3_glossary_gaps_characters"],
  ["background", "rc3_glossary_gaps_places"],
  ["item", "rc3_glossary_gaps_items"],
];

/** Facts without the leading name: a place is named by the first sentence of its own facts. */
function factsAfterName(gap: Rc3GlossaryGap): string {
  const facts = gap.facts.trim();
  return facts.startsWith(gap.name)
    ? facts.slice(gap.name.length).trim()
    : facts;
}

/**
 * Characters, places and items the script uses that the IdConverter glossary has no entry for
 * (#1013). Warn and view only: it never blocks approval. Renders nothing for an empty list.
 */
export function GlossaryGaps({ gaps }: { gaps: Rc3GlossaryGap[] }) {
  const { t } = useLanguage();
  if (gaps.length === 0) return null;

  const counts = COUNT_KEYS.map(([kind, key]) => ({
    key,
    n: gaps.filter((g) => g.kind === kind).length,
  }))
    .filter((c) => c.n > 0)
    .map((c) => interpolate(t(c.key), { n: String(c.n) }));

  return (
    <section
      className="space-y-1.5 rounded-xl border border-status-draft/25 bg-status-draft/[0.07] p-3"
      data-testid="rc3-glossary-gaps"
    >
      <h4 className="text-sm font-bold text-status-draft">
        {t("rc3_glossary_gaps_title")}
        <span
          className="ml-2 font-normal"
          data-testid="rc3-glossary-gaps-counts"
        >
          {counts.join(", ")}
        </span>
      </h4>
      <p className="text-xs text-status-draft">
        {t("rc3_glossary_gaps_hint")}
      </p>
      <ul className="space-y-0.5">
        {gaps.map((gap) => {
          const facts = factsAfterName(gap);
          return (
            <li
              key={`${gap.kind}:${gap.id}`}
              className="flex min-w-0 items-baseline gap-2 text-sm text-status-draft"
              data-testid={`rc3-glossary-gap-${gap.id}`}
            >
              <span className="shrink-0 font-semibold">{gap.name}</span>
              {/* #1013: the id stays visible; the PD adds it to the glossary in Story setup. */}
              <span className="shrink-0 font-mono text-[11px] opacity-60">{gap.id}</span>
              {facts && (
                <span className="truncate text-xs opacity-80">{facts}</span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
