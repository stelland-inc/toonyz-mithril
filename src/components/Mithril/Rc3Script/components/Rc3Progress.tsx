"use client";

import { useEffect, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3JobProgress } from "../../services/firestore/types";

const PHASE_KEYS: Record<string, TranslationKey> = {
  understanding: "rc3_phase_understanding",
  writing: "rc3_phase_writing",
  checking: "rc3_phase_checking",
  directing: "rc3_phase_directing",
  staging: "rc3_phase_staging",
  references: "rc3_phase_references",
  drawing: "rc3_phase_drawing",
  voicing: "rc3_phase_voicing",
  rendering: "rc3_phase_rendering",
  syncing: "rc3_phase_syncing",
  shipping: "rc3_phase_shipping",
};

/** "about 2 min" / "about 40 s"; null once the ETA has passed. */
export function etaText(etaAt: string | null | undefined, now: number): { n: number; unit: "min" | "s" } | null {
  if (!etaAt) return null;
  const left = Math.round((Date.parse(etaAt) - now) / 1000);
  if (!Number.isFinite(left) || left <= 0) return null;
  return left >= 90 ? { n: Math.round(left / 60), unit: "min" } : { n: left, unit: "s" };
}

/**
 * Audit P2.2 (PERF-20): what a running job is doing, and about how long it has left. The ETA is the
 * median of that job type over the last day; past it, only the phase shows.
 */
export function Rc3Progress({ progress, busy, testId }: { progress?: Rc3JobProgress | null; busy: boolean; testId?: string }) {
  const { t } = useLanguage();
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!busy || !progress?.etaAt) return;
    const timer = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(timer);
  }, [busy, progress?.etaAt]);

  if (!busy || !progress?.phase) return null;
  const phase = PHASE_KEYS[progress.phase] ? t(PHASE_KEYS[progress.phase]) : progress.phase;
  const eta = etaText(progress.etaAt, now);
  return (
    <span className="text-xs text-gray-500 dark:text-gray-400" data-testid={testId}>
      {eta
        ? interpolate(t(eta.unit === "min" ? "rc3_phase_eta_min" : "rc3_phase_eta_sec"), { phase, n: eta.n })
        : phase}
    </span>
  );
}
