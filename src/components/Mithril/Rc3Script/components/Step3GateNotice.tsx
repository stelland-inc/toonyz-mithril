"use client";

import { useState } from "react";
import { ArrowRight, Play, TriangleAlert } from "lucide-react";
import { requestFix } from "@/lib/nav/fixTarget";
import { Input } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { step3Names, step3ReasonOk, type Rc3Step3Gate } from "../utils/step3Gate";

/**
 * E-04b (S3-110): shown only when the backend's character approval check stopped Direction (its switch is on; off,
 * the check never answers and this never renders). Names who is not approved yet, in the story's names, and offers
 * a start anyway with a written reason, which the backend records with who and when.
 */
export function Step3GateNotice({
  gate,
  nameOf,
  busy,
  onStartAnyway,
}: {
  gate: Rc3Step3Gate;
  nameOf: (id: string) => string;
  busy: boolean;
  onStartAnyway: (reason: string) => void;
}) {
  const { t } = useLanguage();
  const [reason, setReason] = useState("");
  const names = step3Names(gate.required, nameOf);
  const fixTargets: { id: string; name: string }[] = [];
  for (const item of gate.required) {
    const name = nameOf(item.ids[0]);
    if (item.ids[0] && !fixTargets.some((f) => f.name === name)) fixTargets.push({ id: item.ids[0], name });
  }
  return (
    <section
      role="alert"
      data-testid="step3-gate-notice"
      className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3"
    >
      <h5 className="flex items-center gap-2 text-sm font-semibold text-status-draft">
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
        {t(gate.failed ? "rc3_step3_gate_failed_title" : "rc3_step3_gate_title")}
      </h5>
      {names.length > 0 && (
        <p className="text-sm font-medium text-ink" data-testid="step3-gate-names">
          {names.join(", ")}
        </p>
      )}
      {/* Handoff §4.4: each name opens its own card in Characters & Places, so the way forward is one click. */}
      {fixTargets.length > 0 && (
        <ul className="flex flex-wrap gap-2" data-testid="step3-gate-fix">
          {fixTargets.map(({ id, name }) => (
            <li key={id}>
              <button
                type="button"
                onClick={() => requestFix({ stage: 41, id: `sheet:${id}` })}
                className="inline-flex items-center gap-1.5 rounded-full border border-status-draft/40 bg-status-draft/10 px-3 py-1 text-xs font-medium text-ink transition-colors hover:border-status-draft hover:bg-status-draft/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
              >
                {interpolate(t("fix_open_named"), { name })}
                <ArrowRight aria-hidden className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="text-sm text-ink-muted">{t(gate.failed ? "rc3_step3_gate_failed_hint" : "rc3_step3_gate_hint")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          wrapperClassName="min-w-0 flex-1 basis-[16rem]"
          className="h-9 rounded-lg px-3 text-small"
          placeholder={t("rc3_step3_gate_reason_placeholder")}
          value={reason}
          maxLength={1000}
          onChange={(e) => setReason(e.target.value)}
          data-testid="step3-gate-reason"
        />
        <Button
          variant="outline"
          className="gap-2"
          disabled={busy || !step3ReasonOk(reason)}
          onClick={() => onStartAnyway(reason.trim())}
          data-testid="step3-gate-start"
        >
          <Play className="h-4 w-4" />
          {t("rc3_step3_gate_start_anyway")}
        </Button>
      </div>
    </section>
  );
}

/** E-04b: after a start, the extras or groups that are not approved yet (a warning only). */
export function Step3GateWarning({ gate, nameOf }: { gate: Rc3Step3Gate; nameOf: (id: string) => string }) {
  const { t } = useLanguage();
  const names = step3Names(gate.optional, nameOf);
  if (names.length === 0) return null;
  return (
    <p role="status" data-testid="step3-gate-warning" className="text-sm text-status-draft">
      {interpolate(t("rc3_step3_gate_warning"), { names: names.join(", ") })}
    </p>
  );
}
