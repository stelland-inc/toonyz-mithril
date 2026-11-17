"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3DurationPlan } from "../../services/firestore/types";

const VERDICT_KEYS: Record<string, TranslationKey> = {
  fits: "rc3_duration_fits",
  over_infeasible: "rc3_duration_over",
  under: "rc3_duration_under",
};

function remedyText(t: (key: TranslationKey) => string, r: Rc3DurationPlan["remedies"][number]): string {
  const shots = (r.shots ?? []).join(", ");
  switch (r.kind) {
    case "split_shot":
      return interpolate(t("rc3_duration_remedy_split"), { shots });
    case "drop_shot":
      return interpolate(t("rc3_duration_remedy_drop"), { shots, sec: r.savesSec ?? 0 });
    case "merge_shots":
      return interpolate(t("rc3_duration_remedy_merge"), { shots, sec: r.savesSec ?? 0 });
    case "shorten_line":
      return interpolate(t("rc3_duration_remedy_shorten"), { shots, sec: r.savesSec ?? 0 });
    case "raise_target":
      return interpolate(t("rc3_duration_remedy_raise"), { sec: r.toSec ?? 0 });
    case "add_shots":
      return interpolate(t("rc3_duration_remedy_add"), { sec: r.missingSec ?? 0 });
    default:
      return r.kind;
  }
}

/**
 * Audit P1.5 (DUR-01/02/03/05): the speech-first duration plan. It shows the verdict against the
 * target and each shot's speech and render length. When the plan does not fit, it lists the ranked
 * remedies; nothing is fitted by playback speed.
 */
export function DurationPlanPanel({ duration }: { duration: Rc3DurationPlan | null | undefined }) {
  const { t } = useLanguage();
  if (!duration) return null;
  const bad = duration.verdict !== "fits" || duration.lineTooLong.length > 0;
  return (
    <div className="space-y-1 text-xs" data-testid="duration-plan">
      <p className={bad ? "font-bold text-amber-700 dark:text-amber-300" : "text-green-700 dark:text-green-400"} data-testid="duration-verdict">
        {interpolate(t(VERDICT_KEYS[duration.verdict] ?? "rc3_duration_fits"), {
          total: duration.plannedTotalSec,
          target: duration.targetSec ?? 0,
          tol: duration.toleranceSec ?? 0,
        })}
      </p>
      <p className="text-gray-600 dark:text-gray-400">
        {interpolate(t("rc3_duration_speech"), {
          sec: duration.speech.totalSec,
          measured: duration.speech.measuredLines,
          estimated: duration.speech.estimatedLines,
        })}
      </p>
      {duration.lineTooLong.length > 0 && (
        <p className="font-bold text-red-600 dark:text-red-400">
          {interpolate(t("rc3_duration_line_too_long"), { shots: duration.lineTooLong.join(", ") })}
        </p>
      )}
      {duration.remedies.length > 0 && (
        <div>
          <div className="font-bold text-gray-700 dark:text-gray-300">{t("rc3_duration_remedies")}</div>
          <ol className="list-decimal pl-5" data-testid="duration-remedies">
            {duration.remedies.map((r, i) => (
              <li key={i}>{remedyText(t, r)}</li>
            ))}
          </ol>
        </div>
      )}
      <details>
        <summary className="cursor-pointer text-gray-600 dark:text-gray-400">{t("rc3_duration_shots")}</summary>
        <table className="mt-1">
          <tbody>
            {duration.shots.map((s) => (
              <tr key={s.shotId}>
                <td className="pr-2 font-mono">{s.shotId}</td>
                <td className="pr-2">{s.speechSec ? `${s.speechSec}s (${s.speechSource})` : "-"}</td>
                <td className="pr-2">{interpolate(t("rc3_duration_need"), { sec: s.needSec })}</td>
                <td className="font-mono">{s.renderSec}s</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
