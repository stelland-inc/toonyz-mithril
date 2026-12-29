"use client";

import { useCallback, useEffect, useState } from "react";
import { ImagePlus, Images, RefreshCw, Trash2 } from "lucide-react";
import { Button, Field, Input, Textarea } from "@/ui";
import { Disclosure, StatusPill, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import {
  callRc3World,
  isRc3ZoneViewsEnabled,
  Rc3WorldError,
  type Rc3BackgroundView,
  type Rc3BackgroundViewList,
} from "@/lib/rc3/rc3World";
import { useImageModelSetting } from "../../MithrilContext";
import { SwitchAfterFailedDraw } from "./ImageModelField";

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
  const { imageModel } = useImageModelSetting();
  const [list, setList] = useState<Rc3BackgroundViewList | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [drawFailed, setDrawFailed] = useState(false);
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
    // the price on the buttons is the picture model's, so a change reads it again
  }, [enabled, load, imageModel]);

  if (!enabled) return null;

  const cost = (list?.costUsd ?? 0).toFixed(2);

  const act = async (name: string, what: "draw" | "describe" | "remove", description?: string) => {
    setBusy({ name, what });
    setError(null);
    setDrawFailed(false);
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
      setDrawFailed(what === "draw");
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
    <div className="w-full" data-testid={`bg-views-${backgroundId}`}>
      <Disclosure
        variant="inline"
        icon={Images}
        title={interpolate(t("rc3_bg_views_title"), { count: String(list?.views.length ?? 0) })}
        bodyClassName="space-y-4 p-4"
      >
        <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_bg_views_note")}</p>
        {error && (
          <p className="text-small text-status-failed" data-testid="bg-views-error">
            {error}
          </p>
        )}
        {drawFailed && <SwitchAfterFailedDraw />}
        {list && list.views.length === 0 && (
          <p className="rounded-xl border border-dashed border-line-strong px-3.5 py-3 text-small text-ink-subtle">{t("rc3_bg_views_empty")}</p>
        )}
        <ul className="space-y-3">
          {(list?.views ?? []).map((view) => {
            const text = edits[view.name] ?? view.description;
            return (
              <li
                key={view.name}
                className="flex flex-col gap-4 rounded-2xl border border-line bg-white/[0.02] p-4 sm:flex-row sm:items-start"
                data-testid={`bg-view-${view.name}`}
              >
                {view.imageRef && (
                  <div className="aspect-video w-full shrink-0 overflow-hidden rounded-xl border border-line bg-black/30 sm:w-44">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={view.imageRef} alt={view.description} loading="lazy" className="h-full w-full object-cover" />
                  </div>
                )}
                <div className="flex min-w-0 flex-1 flex-col gap-3">
                  {/* The view's own actions sit on its title row. */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <span className="font-mono text-small font-medium text-ink">{view.name}</span>
                      {view.stale && (
                        <StatusPill tone="blocked" testId={`bg-view-stale-${view.name}`}>
                          {t("rc3_bg_views_stale")}
                        </StatusPill>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        variant="secondary"
                        size="sm"
                        loading={working(view, "draw")}
                        disabled={busy !== null || text.trim().length < 3}
                        onClick={() => void act(view.name, "draw", text.trim())}
                        data-testid={`bg-view-redraw-${view.name}`}
                      >
                        {!working(view, "draw") && <RefreshCw aria-hidden />}
                        {working(view, "draw") ? t("rc3_bg_views_working") : interpolate(t("rc3_bg_views_redraw"), { cost })}
                      </Button>
                      {confirming === view.name ? (
                        <>
                          <span className="text-small text-ink-muted">{t("rc3_bg_views_remove_confirm")}</span>
                          <Button
                            variant="danger"
                            size="sm"
                            disabled={busy !== null}
                            onClick={() => void act(view.name, "remove")}
                            data-testid={`bg-view-remove-yes-${view.name}`}
                          >
                            {t("rc3_bg_views_remove_yes")}
                          </Button>
                          <Button variant="ghost" size="sm" disabled={busy !== null} onClick={() => setConfirming(null)}>
                            {t("rc3_bg_views_cancel")}
                          </Button>
                        </>
                      ) : (
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busy !== null}
                          onClick={() => setConfirming(view.name)}
                          data-testid={`bg-view-remove-${view.name}`}
                        >
                          <Trash2 aria-hidden />
                          {t("rc3_bg_views_remove")}
                        </Button>
                      )}
                      {(working(view, "describe") || working(view, "remove")) && (
                        <span className="text-small text-ink-subtle">{t("rc3_bg_views_working")}</span>
                      )}
                    </div>
                  </div>
                  <Field label={t("rc3_bg_views_description")}>
                    <Textarea
                      autoGrow
                      rows={2}
                      maxRows={8}
                      className="px-3.5 py-2.5 text-small"
                      value={text}
                      aria-label={t("rc3_bg_views_description")}
                      onChange={(e) => setEdits((all) => ({ ...all, [view.name]: e.target.value }))}
                      data-testid={`bg-view-description-${view.name}`}
                    />
                  </Field>
                  {/* One field, so its save sits right under it, only while it differs from the saved text. */}
                  {text.trim() !== view.description && (
                    <div className="flex flex-wrap items-center justify-end gap-3 rounded-xl bg-white/[0.03] px-3 py-2">
                      <span className="mr-auto flex items-center gap-2 text-xs text-ink-muted">
                        <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote>
                      </span>
                      <Button
                        size="sm"
                        disabled={busy !== null || text.trim().length < 3}
                        onClick={() => void act(view.name, "describe", text.trim())}
                        data-testid={`bg-view-save-${view.name}`}
                      >
                        {t("rc3_bg_views_save")}
                      </Button>
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>

        {/* A new view: its own small form, drawn with the button at its end. */}
        <div className="space-y-4 rounded-2xl border border-dashed border-line-strong p-4" data-testid="bg-view-new">
          <div className="grid gap-4 md:grid-cols-[minmax(0,16rem)_minmax(0,1fr)]">
            <div className="space-y-2">
              <Field label={t("rc3_bg_views_name")} hint={t("rc3_bg_views_name_hint")}>
                <Input
                  className="h-9 rounded-lg px-3 font-mono text-small"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value.trim())}
                  data-testid="bg-view-new-name"
                />
              </Field>
              {newName && !nameOk && <p className="text-xs text-status-failed">{t("rc3_bg_views_bad_name")}</p>}
              {nameTaken && <p className="text-xs text-status-draft">{t("rc3_bg_views_name_taken")}</p>}
            </div>
            <Field label={t("rc3_bg_views_description")}>
              <Textarea
                autoGrow
                rows={2}
                maxRows={8}
                className="px-3.5 py-2.5 text-small"
                value={newDescription}
                placeholder={t("rc3_bg_views_description_placeholder")}
                onChange={(e) => setNewDescription(e.target.value)}
                data-testid="bg-view-new-description"
              />
            </Field>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-3 rounded-xl bg-white/[0.03] px-3 py-2">
            <Button
              size="sm"
              loading={busy?.name === newName && busy.what === "draw"}
              disabled={busy !== null || !nameOk || nameTaken || newDescription.trim().length < 3 || !list?.mediumImageRef}
              onClick={() => void act(newName, "draw", newDescription.trim())}
              data-testid="bg-view-new-draw"
            >
              {!(busy?.name === newName && busy.what === "draw") && <ImagePlus aria-hidden />}
              {busy?.name === newName && busy.what === "draw" ? t("rc3_bg_views_working") : interpolate(t("rc3_bg_views_draw"), { cost })}
            </Button>
          </div>
        </div>
      </Disclosure>
    </div>
  );
}
