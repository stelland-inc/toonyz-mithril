"use client";

import { useState } from "react";
import { DoorOpen, X } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { NativeSelect } from "@/ui";
import type { Rc3SheetRow } from "../utils/sheets";

/**
 * Owner, 18 Dec 2026: in place of drawing a room layout by hand, a place only says which places it opens onto. The AI is
 * told those names, and draws this place beside the picture of one of them, so a door leads to the same home it left.
 */
export function ConnectedPlaces({
  row,
  connected,
  others,
  nameOf,
  onChange,
  disabled,
}: {
  row: Rc3SheetRow;
  connected: Rc3SheetRow[];
  /** Every other place of the script. */
  others: Rc3SheetRow[];
  nameOf: (row: Rc3SheetRow) => string;
  onChange: (ids: string[]) => Promise<void>;
  disabled: boolean;
}) {
  const { t } = useLanguage();
  const [failed, setFailed] = useState(false);
  const ids = connected.map((r) => r.id);
  const left = others.filter((r) => r.id !== row.id && !ids.includes(r.id));
  const save = (next: string[]) => {
    setFailed(false);
    onChange(next).catch(() => setFailed(true));
  };
  return (
    <section className="space-y-2.5" data-testid={`connected-places-${row.id}`} aria-label={t("rc3_places_connected")}>
      <h5 className="flex items-center gap-2 text-small font-semibold text-ink">
        <DoorOpen aria-hidden className="size-4 text-brand-strong" />
        {t("rc3_places_connected")}
      </h5>
      <div className="flex flex-wrap items-center gap-2">
        {connected.map((r) => (
          <span key={r.id} className="inline-flex items-center gap-1 rounded-full border border-brand-strong/30 bg-brand/10 py-1 pl-3 pr-1 text-small text-ink">
            {nameOf(r)}
            <button
              type="button"
              disabled={disabled}
              aria-label={interpolate(t("rc3_places_connected_remove"), { name: nameOf(r) })}
              onClick={() => save(ids.filter((id) => id !== r.id))}
              className="flex size-6 items-center justify-center rounded-full text-ink-subtle outline-none transition-colors hover:bg-white/10 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60 disabled:opacity-40"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          </span>
        ))}
        {connected.length === 0 && <span className="text-small text-ink-subtle">{t("rc3_places_connected_none")}</span>}
        {left.length > 0 && (
          <NativeSelect
            size="sm"
            className="w-auto"
            value=""
            disabled={disabled}
            aria-label={t("rc3_places_connected_add")}
            onChange={(event) => event.target.value && save([...ids, event.target.value])}
          >
            <option value="">{t("rc3_places_connected_add")}</option>
            {left.map((r) => (
              <option key={r.id} value={r.id}>
                {nameOf(r)}
              </option>
            ))}
          </NativeSelect>
        )}
      </div>
      <p className="text-[12px] leading-relaxed text-ink-subtle">{t("rc3_places_connected_hint")}</p>
      {failed && (
        <p role="alert" className="text-small text-status-failed">
          {t("rc3_places_connected_failed")}
        </p>
      )}
    </section>
  );
}
