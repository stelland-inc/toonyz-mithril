"use client";

import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3Run, Rc3VideoPlan } from "../../services/firestore/types";
import { dialogueBeatIds } from "../utils/direction";

/** Seconds as the page shows them: one decimal, no trailing ".0" on whole numbers. */
const sec = (value: number) => (Number.isInteger(value) ? String(value) : value.toFixed(1));

/** The dialogue beats a shot speaks, script order (the first is the one the link opens). */
export function shotDialogueBeats(run: Rc3Run, direction: Rc3Direction, shotId: string): string[] {
  const dialogue = dialogueBeatIds(run.script);
  const shot = direction.direction?.shots.find((s) => s.shot_id === shotId);
  return (shot?.primary_beat_ids ?? []).filter((id) => dialogue.has(id));
}

interface DialogueFitPanelProps {
  plan: Rc3VideoPlan;
  run: Rc3Run;
  direction: Rc3Direction;
  /** Opens the script step with this beat in the beat editor (#1030 R8). No link when absent. */
  onShortenLine?: (beatId: string) => void;
}

/**
 * #1030 R7, R8: which shots the plan lengthened for their dialogue, and the shots whose
 * dialogue fits no clip length (`DIALOGUE_TOO_LONG`). Each offers "Shorten the line", which
 * opens that beat in the script step. A shot cannot be split in the page (D11), so the
 * stopped panel only says "or re-run Direction".
 */
export function DialogueFitPanel({ plan, run, direction, onShortenLine }: DialogueFitPanelProps) {
  const { t } = useLanguage();
  const fit = plan.dialogueFit ?? {};
  const lengthened = Object.entries(fit)
    .filter(([, f]) => f.minSec > f.plannedSec)
    .sort(([a], [b]) => {
      const order = plan.plan?.jobs.map((j) => j.shot_ids[0]) ?? [];
      return order.indexOf(a) - order.indexOf(b);
    });
  const tooLong = plan.dialogueTooLong ?? [];
  if (lengthened.length === 0 && tooLong.length === 0) return null;

  const link = (shotId: string, beatIds: string[], labelKey: "rc3_video_dialogue_shorten" | "rc3_video_dialogue_shorten_instead") => {
    const beatId = beatIds[0] ?? shotDialogueBeats(run, direction, shotId)[0];
    if (!onShortenLine || !beatId) return null;
    return (
      <Button
        variant="outline"
        className="h-auto px-2 py-0.5 text-xs"
        data-testid={`dialogue-shorten-${shotId}`}
        onClick={() => onShortenLine(beatId)}
      >
        {t(labelKey)}
      </Button>
    );
  };

  return (
    <div className="space-y-3">
      {lengthened.length > 0 && (
        <section className="space-y-1 text-sm text-gray-700 dark:text-gray-300" data-testid="dialogue-lengthened">
          <div className="font-bold">
            {interpolate(t("rc3_video_dialogue_lengthened"), { n: String(lengthened.length) })}
          </div>
          <ul className="space-y-1">
            {lengthened.map(([shotId, f]) => (
              <li key={shotId} className="flex flex-wrap items-center gap-2" data-testid={`dialogue-lengthened-${shotId}`}>
                <span>
                  {interpolate(t("rc3_video_dialogue_row"), {
                    shot: shotId,
                    line: sec(f.lineSec),
                    planned: sec(f.plannedSec),
                    length: sec(f.lengthSec),
                  })}
                </span>
                {link(shotId, [], "rc3_video_dialogue_shorten_instead")}
              </li>
            ))}
          </ul>
        </section>
      )}

      {tooLong.length > 0 && (
        <section
          className="space-y-1 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300"
          data-testid="dialogue-too-long"
        >
          <div className="font-bold">{t("rc3_video_dialogue_too_long_title")}</div>
          <ul className="space-y-1">
            {tooLong.map((row) => (
              <li key={row.shotId} className="flex flex-wrap items-center gap-2" data-testid={`dialogue-too-long-${row.shotId}`}>
                <span>
                  {interpolate(t("rc3_video_dialogue_too_long_row"), {
                    shot: row.shotId,
                    line: sec(row.lineSec),
                    limit: sec(row.limitSec),
                  })}
                </span>
                {link(row.shotId, row.beatIds, "rc3_video_dialogue_shorten")}
              </li>
            ))}
          </ul>
          <p className="text-xs">{t("rc3_video_dialogue_or_redirect")}</p>
        </section>
      )}
    </div>
  );
}
