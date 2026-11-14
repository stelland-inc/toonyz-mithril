"use client";

import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";

/** Audit P1.1: one quoted source line the PD can lock. */
export interface FidelityLine {
  lineId: string;
  text: string;
  sourceRef: string | null;
  speakerName?: string | null;
}

/** Audit P1.1: a moment of the source (its paragraphs) at least one beat must cite. */
export interface FidelityMoment {
  momentId: string;
  sourceRefs: string[];
  description: string;
}

export interface FidelityContract {
  lockedLines: FidelityLine[];
  requiredMoments: FidelityMoment[];
  dialoguePolicy: "verbatim_default" | "light_edit" | "free";
  version?: number;
}

interface FidelityResponse {
  contract: FidelityContract | null;
  candidates: { lines: FidelityLine[]; moments: FidelityMoment[] };
  verbatim: Record<string, { class: string }>;
  /** Follow-up to audit P1.1: what putting each changed locked line back would change, per beat. */
  restorable?: Array<{ beatId: string; lineIds: string[]; from: string; to: string }>;
}

const CLASSES = ["verbatim", "trimmed", "merged", "paraphrased", "invented", "unquoted"] as const;

/**
 * What must survive adaptation, for one part of the project (audit P1.1): source lines locked word for
 * word, source moments that must be cited, and how freely dialogue may be rewritten. The next script
 * run and every edit are checked against it. Also shows how this run's dialogue relates to the source.
 */
export function FidelityContractPanel({
  projectId,
  partIndex,
  runId,
  editorName,
  scriptDigest,
}: {
  projectId: string;
  partIndex: number;
  runId: string;
  editorName: string;
  /** The run's current script digest: the optimistic lock for "Put back" (a script edit). */
  scriptDigest?: string;
}) {
  const { t } = useLanguage();
  const [data, setData] = useState<FidelityResponse | null>(null);
  const [locked, setLocked] = useState<Record<string, FidelityLine>>({});
  const [moments, setMoments] = useState<Record<string, FidelityMoment>>({});
  const [policy, setPolicy] = useState<FidelityContract["dialoguePolicy"]>("light_edit");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const query = new URLSearchParams({ projectId, partIndex: String(partIndex), runId });
    fetch(`/api/rc3-fidelity?${query}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((value: FidelityResponse | null) => {
        if (!live || !value) return;
        setData(value);
        const contract = value.contract;
        setPolicy(contract?.dialoguePolicy ?? "light_edit");
        // A stored line is matched to a candidate by its text; one no longer quoted stays as stored.
        setLocked(Object.fromEntries((contract?.lockedLines ?? []).map((line) => [line.text, line])));
        setMoments(Object.fromEntries((contract?.requiredMoments ?? []).map((m) => [m.sourceRefs.join(","), m])));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [projectId, partIndex, runId, scriptDigest]);

  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    for (const record of Object.values(data?.verbatim ?? {})) out[record.class] = (out[record.class] ?? 0) + 1;
    return out;
  }, [data]);

  if (!data) return null;

  const toggleLine = (line: FidelityLine) =>
    setLocked((prev) => {
      const next = { ...prev };
      if (next[line.text]) delete next[line.text];
      else next[line.text] = { ...line, speakerName: null };
      return next;
    });
  const toggleMoment = (moment: FidelityMoment) =>
    setMoments((prev) => {
      const key = moment.sourceRefs.join(",");
      const next = { ...prev };
      if (next[key]) delete next[key];
      else next[key] = moment;
      return next;
    });

  // Each repair goes through the script edit route, so it is checked and recorded like any edit.
  const putBack = async (item: NonNullable<FidelityResponse["restorable"]>[number]) => {
    if (!scriptDigest) return;
    setRestoring(item.beatId);
    setMessage(null);
    const response = await fetch("/api/rc3-script/orchestrator/edit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectId,
        runId,
        baseDigest: scriptDigest,
        beatId: item.beatId,
        text: item.to,
        reason: t("rc3_fidelity_restore_reason"),
      }),
    }).catch(() => null);
    const body = response ? await response.json().catch(() => ({})) : {};
    setRestoring(null);
    setMessage(response?.ok ? t("rc3_fidelity_restored") : body.error || t("rc3_fidelity_restore_failed"));
  };

  const save = async () => {
    setSaving(true);
    setMessage(null);
    const response = await fetch("/api/rc3-fidelity", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectId,
        partIndex,
        runId,
        editorName,
        dialoguePolicy: policy,
        lockedLines: Object.values(locked),
        requiredMoments: Object.values(moments),
      }),
    }).catch(() => null);
    const body = response ? await response.json().catch(() => ({})) : {};
    setSaving(false);
    setMessage(
      response?.ok
        ? interpolate(t("rc3_fidelity_saved"), { version: String(body.contract?.version ?? "") })
        : body.error || t("rc3_fidelity_save_failed")
    );
  };

  return (
    <details className="rounded border border-gray-200 p-3 text-sm dark:border-gray-700" data-testid="fidelity-panel">
      <summary className="cursor-pointer font-bold">
        {interpolate(t("rc3_fidelity_title"), {
          lines: String(Object.keys(locked).length),
          moments: String(Object.keys(moments).length),
        })}
      </summary>
      <p className="mt-2 text-xs text-gray-600 dark:text-gray-400">{t("rc3_fidelity_hint")}</p>

      <p className="mt-2 text-xs" data-testid="fidelity-verbatim">
        {CLASSES.filter((c) => counts[c]).map((c) => `${c} ${counts[c]}`).join(" · ") || t("rc3_fidelity_no_dialogue")}
      </p>

      {(data.restorable ?? []).length > 0 && (
        <div className="mt-3 space-y-1" data-testid="fidelity-restorable">
          <h5 className="text-xs font-bold text-amber-700 dark:text-amber-300">{t("rc3_fidelity_restorable")}</h5>
          {(data.restorable ?? []).map((item) => (
            <div key={item.beatId} className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-mono text-gray-500">{item.beatId}</span>
              <span className="text-gray-500 line-through">{item.from}</span>
              <span>→ {item.to}</span>
              <Button
                variant="outline"
                className="h-auto px-2 py-0.5 text-xs"
                disabled={!scriptDigest || restoring !== null}
                onClick={() => void putBack(item)}
                data-testid={`fidelity-restore-${item.beatId}`}
              >
                {t("rc3_fidelity_restore")}
              </Button>
            </div>
          ))}
        </div>
      )}

      <label className="mt-3 block text-xs font-bold">
        {t("rc3_fidelity_policy")}
        <select
          className="ml-2 rounded border border-gray-300 px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
          value={policy}
          onChange={(e) => setPolicy(e.target.value as FidelityContract["dialoguePolicy"])}
          data-testid="fidelity-policy"
        >
          <option value="verbatim_default">{t("rc3_fidelity_policy_verbatim")}</option>
          <option value="light_edit">{t("rc3_fidelity_policy_light")}</option>
          <option value="free">{t("rc3_fidelity_policy_free")}</option>
        </select>
      </label>

      <h5 className="mt-3 text-xs font-bold">{t("rc3_fidelity_lines")}</h5>
      <ul className="mt-1 space-y-1">
        {data.candidates.lines.map((line) => (
          <li key={line.lineId} className="flex flex-wrap items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(locked[line.text])}
              onChange={() => toggleLine(line)}
              data-testid={`fidelity-line-${line.lineId}`}
            />
            <span>“{line.text}”</span>
            <span className="text-xs text-gray-500">{line.sourceRef}</span>
            {locked[line.text] && (
              <input
                className="w-32 rounded border border-gray-300 px-1 text-xs dark:border-gray-600 dark:bg-gray-900"
                placeholder={t("rc3_fidelity_speaker")}
                value={locked[line.text].speakerName ?? ""}
                onChange={(e) =>
                  setLocked((prev) => ({ ...prev, [line.text]: { ...prev[line.text], speakerName: e.target.value || null } }))
                }
              />
            )}
          </li>
        ))}
      </ul>

      <h5 className="mt-3 text-xs font-bold">{t("rc3_fidelity_moments")}</h5>
      <ul className="mt-1 space-y-1">
        {data.candidates.moments.map((moment) => (
          <li key={moment.momentId} className="flex flex-wrap items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(moments[moment.sourceRefs.join(",")])}
              onChange={() => toggleMoment(moment)}
              data-testid={`fidelity-moment-${moment.momentId}`}
            />
            <span>{moment.description}</span>
            <span className="text-xs text-gray-500">{moment.sourceRefs.join(", ")}</span>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex items-center gap-2">
        <Button className="h-auto px-3 py-1.5 text-sm" onClick={save} disabled={saving} data-testid="fidelity-save">
          {t("rc3_fidelity_save")}
        </Button>
        {message && <span className="text-xs" data-testid="fidelity-message">{message}</span>}
      </div>
    </details>
  );
}
