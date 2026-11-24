"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Check, CloudOff, FileText, Loader2, RotateCcw, Undo2 } from "lucide-react";
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { AutosaveState } from "./useAutosave";

/** Where the Story setup settings stand: saving, saved, or failed (with a retry). */
export function SaveStatus({ state, pending, onRetry }: { state: AutosaveState; pending: boolean; onRetry: () => void }) {
  const { t } = useLanguage();
  if (state === "error") {
    return (
      <span role="status" className="inline-flex items-center gap-2 text-small text-status-failed">
        <CloudOff className="size-3.5" aria-hidden />
        {t("story_setup_save_failed")}
        <Button variant="link" size="sm" onClick={onRetry} className="text-status-failed">
          {t("story_setup_save_retry")}
        </Button>
      </span>
    );
  }
  if (state === "saving" || pending) {
    return (
      <span role="status" className="inline-flex items-center gap-1.5 text-small text-ink-muted">
        <Loader2 className="size-3.5 animate-spin motion-reduce:animate-none" aria-hidden />
        {t("story_setup_saving")}
      </span>
    );
  }
  if (state === "saved") {
    return (
      <span role="status" className="inline-flex items-center gap-1.5 text-small text-status-completed">
        <Check className="size-3.5" aria-hidden />
        {t("story_setup_saved")}
      </span>
    );
  }
  return (
    <span role="status" className="text-small text-ink-subtle">
      {t("story_setup_autosave_hint")}
    </span>
  );
}

/**
 * Audit F8 (RC3): a settings change could not be saved, so the field went back to the saved value. Next stays
 * disabled until the producer answers: Try again puts the change back and saves it; Keep the saved value closes this.
 */
export function SaveUndoneStatus({ onTryAgain, onKeepSaved }: { onTryAgain: () => void; onKeepSaved: () => void }) {
  const { t } = useLanguage();
  return (
    <span role="status" className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-status-failed">
      <CloudOff className="size-3.5" aria-hidden />
      {t("story_setup_save_undone")}
      <Button variant="link" size="sm" onClick={onTryAgain} className="text-status-failed">
        {t("story_setup_save_retry")}
      </Button>
      <Button variant="link" size="sm" onClick={onKeepSaved} className="text-ink-muted">
        {t("story_setup_save_keep_saved")}
      </Button>
    </span>
  );
}

/**
 * Audit F1 (RC3): a new story's glossary no longer has places that backgrounds use. The previous glossary belongs
 * to the old story, so it is not offered back (bringing it back would pair the new story with the old story's
 * glossary); the producer is told which backgrounds to check.
 */
export function PlacesRemovedDialog({ roomNames, onClose }: { roomNames: string[] | null; onClose: () => void }) {
  const { t } = useLanguage();
  return (
    <Dialog open={roomNames !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="w-[calc(100vw-2rem)] max-w-md">
        <DialogTitle>{t("story_setup_places_removed_title")}</DialogTitle>
        <DialogDescription className="whitespace-pre-wrap">
          {interpolate(t("story_setup_places_removed_body"), { rooms: (roomNames ?? []).join("\n") })}
        </DialogDescription>
        <div className="mt-6 flex justify-end">
          <Button onClick={onClose}>{t("story_setup_places_removed_ok")}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * A story the user added but has not applied. The script and every later step still use the
 * applied story until "Apply changes".
 */
export function PendingStoryNotice({
  fileName,
  charCount,
  busy,
  viewing,
  onToggleView,
  onApply,
  onDiscard,
}: {
  fileName: string;
  charCount: number;
  busy: boolean;
  /** True while the reader shows the pending text instead of the applied one. */
  viewing: boolean;
  onToggleView: () => void;
  onApply: () => void;
  onDiscard: () => void;
}) {
  const { t } = useLanguage();
  return (
    <section
      role="region"
      aria-label={t("story_setup_pending_title")}
      className="space-y-4 rounded-3xl border border-status-draft/35 bg-[linear-gradient(135deg,rgb(245_165_36/0.12),transparent_70%)] p-5"
    >
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-status-draft/15 text-status-draft">
          <AlertTriangle className="size-[18px]" aria-hidden />
        </span>
        <div className="min-w-0 space-y-1">
          <p className="text-small font-semibold text-ink">{t("story_setup_pending_title")}</p>
          <p className="text-small leading-relaxed text-ink-muted">{t("story_setup_pending_body")}</p>
        </div>
      </div>
      <div className="flex min-w-0 items-center gap-3 rounded-2xl border border-line bg-canvas/40 px-3 py-2.5">
        <FileText className="size-4 shrink-0 text-ink-subtle" aria-hidden />
        <span className="min-w-0 flex-1 truncate text-small text-ink">{fileName}</span>
        <span className="shrink-0 text-[12px] tabular-nums text-ink-subtle">
          {charCount.toLocaleString()} {t("chars")}
        </span>
      </div>
      <p className="text-[12px] leading-relaxed text-ink-subtle">{t("story_setup_pending_apply_hint")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={onApply} loading={busy} disabled={busy}>
          {t("story_setup_pending_apply")}
        </Button>
        <Button variant="secondary" size="sm" onClick={onDiscard} disabled={busy}>
          <Undo2 aria-hidden />
          {t("story_setup_pending_discard")}
        </Button>
        <Button variant="ghost" size="sm" onClick={onToggleView} className="sm:ml-auto">
          {viewing ? t("story_setup_pending_view_current") : t("story_setup_pending_view_new")}
        </Button>
      </div>
    </section>
  );
}

export type ResetChoice = "draft" | "all";

/**
 * Reset, with the two scopes spelled out. Nothing made by later steps is deleted by either.
 */
export function ResetSetupDialog({
  open,
  onOpenChange,
  hasPending,
  busy,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  hasPending: boolean;
  busy: boolean;
  onConfirm: (choice: ResetChoice) => void;
}) {
  const { t } = useLanguage();
  const [choice, setChoice] = useState<ResetChoice>(hasPending ? "draft" : "all");
  useEffect(() => {
    if (open) setChoice(hasPending ? "draft" : "all");
  }, [open, hasPending]);

  const options: { id: ResetChoice; title: string; body: string; disabled?: boolean }[] = [
    {
      id: "draft",
      title: t("story_setup_reset_draft_title"),
      body: hasPending ? t("story_setup_reset_draft_body") : t("story_setup_reset_draft_none"),
      disabled: !hasPending,
    },
    { id: "all", title: t("story_setup_reset_all_title"), body: t("story_setup_reset_all_body") },
  ];

  return (
    <Dialog open={open} onOpenChange={(next) => !busy && onOpenChange(next)}>
      <DialogContent className="w-[calc(100vw-2rem)] max-w-lg">
        <DialogTitle>{t("story_setup_reset_title")}</DialogTitle>
        <DialogDescription>{t("story_setup_reset_description")}</DialogDescription>
        <div role="radiogroup" aria-label={t("story_setup_reset_title")} className="mt-5 space-y-2.5">
          {options.map((option) => {
            const selected = choice === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={option.disabled}
                onClick={() => setChoice(option.id)}
                className={cn(
                  "flex w-full items-start gap-3 rounded-2xl border p-4 text-left outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                  option.disabled && "cursor-not-allowed opacity-50",
                  selected ? "border-brand-strong/50 bg-brand/10" : "border-line bg-white/[0.02] hover:border-line-strong"
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border",
                    selected ? "border-brand-strong bg-brand-strong" : "border-line-strong"
                  )}
                >
                  {selected && <span className="size-1.5 rounded-full bg-white" />}
                </span>
                <span className="min-w-0 space-y-1">
                  <span className="block text-small font-semibold text-ink">{option.title}</span>
                  <span className="block text-[13px] leading-relaxed text-ink-muted">{option.body}</span>
                </span>
              </button>
            );
          })}
        </div>
        <p className="mt-4 text-[12px] leading-relaxed text-ink-subtle">{t("story_setup_reset_keeps")}</p>
        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={() => onOpenChange(false)} disabled={busy}>
            {t("cancel")}
          </Button>
          <Button variant={choice === "all" ? "danger" : "primary"} onClick={() => onConfirm(choice)} loading={busy} disabled={busy}>
            <RotateCcw aria-hidden />
            {choice === "all" ? t("story_setup_reset_all_confirm") : t("story_setup_reset_draft_confirm")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** "8,268 characters · About 1 episode". */
export function storyMeta(t: (key: "chars") => string, charCount: number, episodes: number | null, episodeLabel: string): string {
  const chars = `${charCount.toLocaleString()} ${t("chars")}`;
  return episodes === null ? chars : `${chars} · ${interpolate(episodeLabel, { count: episodes })}`;
}
