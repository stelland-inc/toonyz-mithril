"use client";

import { Info, Route, Timer } from "lucide-react";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction } from "../../services/firestore/types";
import {
  STORY_FLOW_GROUP_KEYS,
  STORY_PART_KEYS,
  groupStoryFlow,
  readShotTime,
  readStoryFlow,
  shotTimeLabel,
  shotTimeVerdict,
} from "../utils/storyFlow";
import { sceneLabel, shotLabel } from "../utils/shotLabels";

/**
 * Stream C: "Story flow checks". What the story plan noticed about this direction (who knows what too early, feelings
 * that jump, scene changes with no reason, pay-offs without their set-up), grouped by kind, each with where it is.
 * Notes only: a calm look, never an error, never blocks approval. Renders nothing without notes.
 */
export function StoryFlowPanel({ direction, onOpenShot }: { direction: Rc3Direction; onOpenShot?: (shotId: string) => void }) {
  const { t, language } = useLanguage();
  const groups = groupStoryFlow(t, readStoryFlow(direction), language);
  if (groups.length === 0) return null;
  const count = groups.reduce((sum, g) => sum + g.notes.length, 0);
  return (
    <Disclosure
      title={t("rc4_flow_title")}
      icon={Route}
      aside={<span className="text-xs tabular-nums text-ink-muted">{count}</span>}
      className="rounded-2xl"
      bodyClassName="space-y-5 p-4 sm:p-5"
    >
      <div data-testid="story-flow-checks" className="space-y-5">
        <p className="text-sm leading-relaxed text-ink-muted">{t("rc4_flow_hint")}</p>
        {groups.map(({ group, notes }) => (
          <section key={group} className="space-y-2.5" data-testid={`story-flow-group-${group}`}>
            <h4 className="flex items-center gap-2 text-[13px] font-semibold text-ink">
              {t(STORY_FLOW_GROUP_KEYS[group])}
              <span className="font-normal tabular-nums text-ink-muted">{notes.length}</span>
            </h4>
            <ul className="space-y-2.5">
              {notes.map((note) => (
                <li key={note.key} className="space-y-1.5 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3" data-code={note.code}>
                  <p className="flex items-start gap-2 text-sm leading-relaxed text-ink">
                    <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-status-info" />
                    <span>{note.text}</span>
                  </p>
                  {(note.sceneIds.length > 0 || note.shotIds.length > 0) && (
                    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 pl-6 text-xs text-ink-muted">
                      {note.sceneIds.length > 0 && (
                        <span>{interpolate(t("rc3_source_checks_where"), { where: note.sceneIds.map((id) => sceneLabel(t, id)).join(", ") })}</span>
                      )}
                      {note.shotIds.map((id) =>
                        onOpenShot ? (
                          <button
                            key={id}
                            type="button"
                            onClick={() => onOpenShot(id)}
                            className="inline-flex min-h-6 items-center rounded font-medium text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                          >
                            {shotLabel(t, id)}
                          </button>
                        ) : (
                          <span key={id}>{shotLabel(t, id)}</span>
                        ),
                      )}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
        <p className="text-xs leading-relaxed text-ink-muted">{t("rc4_flow_limits")}</p>
      </div>
    </Disclosure>
  );
}

/**
 * Stream C: "Time per shot". The seconds the story plan gave each shot by how much its moment matters, the total
 * against the chosen length, the climax and the ending marked. When the scenes could not all fit, one plain line says
 * so (each shot then keeps its own length). Renders nothing without the record.
 */
export function ShotTimePanel({ direction }: { direction: Rc3Direction }) {
  const { t } = useLanguage();
  const time = readShotTime(direction);
  if (!time) return null;
  if (time.kind === "skipped") {
    return (
      <Disclosure title={t("rc4_shot_time_title")} icon={Timer} className="rounded-2xl" bodyClassName="p-4 sm:p-5">
        <p className="text-sm leading-relaxed text-ink-muted" data-testid="shot-time-skipped">
          {interpolate(t("rc4_shot_time_skipped"), { n: time.targetSec ?? "-" })}
        </p>
      </Disclosure>
    );
  }
  const verdict = shotTimeVerdict(t, time);
  return (
    <Disclosure
      title={t("rc4_shot_time_title")}
      icon={Timer}
      aside={<span className="text-xs tabular-nums text-ink-muted">{interpolate(t("rc3_story_plan_seconds"), { seconds: time.totalSec })}</span>}
      className="rounded-2xl"
      bodyClassName="space-y-3 p-4 sm:p-5"
    >
      <div data-testid="shot-time" className="space-y-3">
        <p className="text-sm leading-relaxed text-ink-muted">{t("rc4_shot_time_hint")}</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs text-ink-muted">
                <th className="py-1.5 pr-3 font-medium">{t("rc4_shot_time_col_shot")}</th>
                <th className="py-1.5 pr-3 font-medium">{t("rc4_shot_time_col_moment")}</th>
                <th className="py-1.5 pr-3 font-medium">{t("rc4_shot_time_col_part")}</th>
                <th className="py-1.5 text-right font-medium">{t("rc4_shot_time_col_time")}</th>
              </tr>
            </thead>
            <tbody>
              {time.rows.map((row) => (
                <tr
                  key={row.key}
                  className="border-b border-line/60 align-top last:border-0"
                  data-testid="shot-time-row"
                  data-climax={row.climax || undefined}
                  data-resolution={row.resolution || undefined}
                >
                  <td className="whitespace-nowrap py-2 pr-3 text-ink">{shotTimeLabel(t, row)}</td>
                  <td className="py-2 pr-3 leading-relaxed text-ink">{row.moment || "-"}</td>
                  <td className="py-2 pr-3">
                    <span className="flex flex-wrap items-center gap-1.5">
                      {row.part && !(row.climax && row.part === "climax") && !(row.resolution && row.part === "resolution") && (
                        <span className="text-ink-muted">{t(STORY_PART_KEYS[row.part])}</span>
                      )}
                      {row.climax && (
                        <span className="rounded-md border border-brand-strong/30 bg-brand-strong/[0.08] px-1.5 py-0.5 text-xs font-medium text-brand-strong">
                          {t("rc3_story_plan_part_climax")}
                        </span>
                      )}
                      {row.resolution && (
                        <span className="rounded-md border border-line bg-white/[0.04] px-1.5 py-0.5 text-xs font-medium text-ink">
                          {t("rc3_story_plan_part_resolution")}
                        </span>
                      )}
                    </span>
                  </td>
                  <td className="whitespace-nowrap py-2 text-right tabular-nums text-ink">
                    {interpolate(t("rc3_story_plan_seconds"), { seconds: row.seconds })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-sm font-medium text-ink" data-testid="shot-time-total">
          {time.targetSec === null
            ? interpolate(t("rc4_shot_time_total_only"), { total: time.totalSec })
            : interpolate(t("rc4_shot_time_total"), { total: time.totalSec, target: time.targetSec })}
        </p>
        {verdict && <p className="text-xs text-ink-muted" data-testid="shot-time-verdict">{verdict}</p>}
      </div>
    </Disclosure>
  );
}
