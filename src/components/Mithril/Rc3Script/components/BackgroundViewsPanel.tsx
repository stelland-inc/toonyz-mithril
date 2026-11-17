"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import {
  callRc3World,
  isRc3ZoneViewsEnabled,
  Rc3WorldError,
  type Rc3BackgroundView,
  type Rc3BackgroundViewList,
} from "@/lib/rc3/rc3World";

const small = "h-auto px-2 py-0.5 text-xs";
const field =
  "w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100";
// Same rule as the backend (`rc3_zone_views.NAME_PATTERN`): it becomes part of an angle name and an S3 key.
const NAME = /^[a-z0-9][a-z0-9-]{0,31}$/;

type Busy = { name: string; what: "draw" | "describe" | "remove" } | null;

/**
 * Intent rc3-one-background-for-every-zone: a background's views for other zones of its place
 * (the hallway outside the flat's door). Each view is drawn from this background's image (one paid
 * image), so the door and materials stay the same; a keyframe is sent the view whose description
 * best fits the zone on screen.
 */
export function BackgroundViewsPanel({ projectId, backgroundId }: { projectId: string; backgroundId: string }) {
  const { t } = useLanguage();
  const enabled = isRc3ZoneViewsEnabled();
  const [list, setList] = useState<Rc3BackgroundViewList | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setList(await callRc3World<Rc3BackgroundViewList>("backgroundViews", { projectId, backgroundId, decision: "list" }));
    } catch {
      setError(t("rc3_bg_views_load_failed"));
    }
  }, [projectId, backgroundId, t]);

  useEffect(() => {
    if (enabled) void load();
  }, [enabled, load]);

  if (!enabled) return null;

  const cost = (list?.costUsd ?? 0).toFixed(2);

  const act = async (name: string, what: "draw" | "describe" | "remove", description?: string) => {
    setBusy({ name, what });
    setError(null);
    try {
      await callRc3World("backgroundViews", { projectId, backgroundId, decision: what, viewName: name, description });
      if (what === "draw" && name === newName) {
        setNewName("");
        setNewDescription("");
      }
      setEdits((e) => {
        const { [name]: _dropped, ...rest } = e;
        return rest;
      });
      setConfirming(null);
      await load();
    } catch (err) {
      const reason = err instanceof Rc3WorldError ? err.message : "";
      setError(reason ? `${t("rc3_bg_views_failed")}: ${reason}` : t("rc3_bg_views_failed"));
    } finally {
      setBusy(null);
    }
  };

  const nameTaken = (list?.views ?? []).some((v) => v.name === newName);
  const nameOk = NAME.test(newName);
  const working = (view: Rc3BackgroundView, what: NonNullable<Busy>["what"]) =>
    busy?.name === view.name && busy.what === what;

  return (
    <details className="mt-1 w-full space-y-2" data-testid={`bg-views-${backgroundId}`}>
      <summary className="cursor-pointer text-xs font-bold text-gray-700 dark:text-gray-300">
        {interpolate(t("rc3_bg_views_title"), { count: String(list?.views.length ?? 0) })}
      </summary>
      <p className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_bg_views_note")}</p>
      {error && (
        <p className="text-xs text-red-600 dark:text-red-400" data-testid="bg-views-error">
          {error}
        </p>
      )}
      {list && list.views.length === 0 && <p className="text-xs text-gray-500">{t("rc3_bg_views_empty")}</p>}
      <ul className="space-y-2">
        {(list?.views ?? []).map((view) => {
          const text = edits[view.name] ?? view.description;
          return (
            <li key={view.name} className="flex flex-col gap-1 text-xs sm:flex-row sm:items-start" data-testid={`bg-view-${view.name}`}>
              {view.imageRef && (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={view.imageRef} alt={view.description} loading="lazy" className="h-16 w-auto rounded border border-gray-200 dark:border-gray-700" />
              )}
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="font-mono font-medium text-gray-800 dark:text-gray-200">{view.name}</span>
                {view.stale && (
                  <span className="text-amber-700 dark:text-amber-400" data-testid={`bg-view-stale-${view.name}`}>
                    {t("rc3_bg_views_stale")}
                  </span>
                )}
                <textarea
                  className={field}
                  rows={2}
                  value={text}
                  aria-label={t("rc3_bg_views_description")}
                  onChange={(e) => setEdits((all) => ({ ...all, [view.name]: e.target.value }))}
                  data-testid={`bg-view-description-${view.name}`}
                />
                <div className="flex flex-wrap items-center gap-2">
                  {text.trim() !== view.description && (
                    <Button variant="outline" className={small} disabled={busy !== null || text.trim().length < 3}
                      onClick={() => void act(view.name, "describe", text.trim())} data-testid={`bg-view-save-${view.name}`}>
                      {t("rc3_bg_views_save")}
                    </Button>
                  )}
                  <Button variant="outline" className={small} disabled={busy !== null || text.trim().length < 3}
                    onClick={() => void act(view.name, "draw", text.trim())} data-testid={`bg-view-redraw-${view.name}`}>
                    {working(view, "draw") ? t("rc3_bg_views_working") : interpolate(t("rc3_bg_views_redraw"), { cost })}
                  </Button>
                  {confirming === view.name ? (
                    <>
                      <span className="text-gray-700 dark:text-gray-300">{t("rc3_bg_views_remove_confirm")}</span>
                      <Button variant="outline" className={small} disabled={busy !== null}
                        onClick={() => void act(view.name, "remove")} data-testid={`bg-view-remove-yes-${view.name}`}>
                        {t("rc3_bg_views_remove_yes")}
                      </Button>
                      <Button variant="outline" className={small} disabled={busy !== null} onClick={() => setConfirming(null)}>
                        {t("rc3_bg_views_cancel")}
                      </Button>
                    </>
                  ) : (
                    <Button variant="outline" className={small} disabled={busy !== null}
                      onClick={() => setConfirming(view.name)} data-testid={`bg-view-remove-${view.name}`}>
                      {t("rc3_bg_views_remove")}
                    </Button>
                  )}
                  {(working(view, "describe") || working(view, "remove")) && (
                    <span className="text-gray-500">{t("rc3_bg_views_working")}</span>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-col gap-1 rounded border border-dashed border-gray-300 p-2 text-xs dark:border-gray-600" data-testid="bg-view-new">
        <label className="flex flex-col gap-1">
          <span className="text-gray-700 dark:text-gray-300">
            {t("rc3_bg_views_name")} <span className="text-gray-500">({t("rc3_bg_views_name_hint")})</span>
          </span>
          <input className={field} value={newName} onChange={(e) => setNewName(e.target.value.trim())} data-testid="bg-view-new-name" />
        </label>
        {newName && !nameOk && <span className="text-red-600 dark:text-red-400">{t("rc3_bg_views_bad_name")}</span>}
        {nameTaken && <span className="text-amber-700 dark:text-amber-400">{t("rc3_bg_views_name_taken")}</span>}
        <label className="flex flex-col gap-1">
          <span className="text-gray-700 dark:text-gray-300">{t("rc3_bg_views_description")}</span>
          <textarea className={field} rows={2} value={newDescription} placeholder="The hallway outside the apartment door"
            onChange={(e) => setNewDescription(e.target.value)} data-testid="bg-view-new-description" />
        </label>
        <div>
          <Button variant="outline" className={small}
            disabled={busy !== null || !nameOk || nameTaken || newDescription.trim().length < 3 || !list?.mediumImageRef}
            onClick={() => void act(newName, "draw", newDescription.trim())} data-testid="bg-view-new-draw">
            {busy?.name === newName && busy.what === "draw" ? t("rc3_bg_views_working") : interpolate(t("rc3_bg_views_draw"), { cost })}
          </Button>
        </div>
      </div>
    </details>
  );
}
