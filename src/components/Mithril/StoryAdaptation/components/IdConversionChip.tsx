"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle, ExternalLink, Loader2, RefreshCw } from "lucide-react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "../../../../contexts/LanguageContext";
import { getIdConverter } from "../../services/firestore";
import type { IdConverterDocument, IdConverterEntityType } from "../../services/firestore/types";
import { getStageIdByKey } from "../../config/projectTypes";
import { useGuidedIngest } from "../../Studio/hooks/useGuidedIngest";
import { deriveIdConversionStatus } from "../utils/idConversionStatus";
import { Button } from "@/components/shadcnUI/Button";
import { Progress } from "@/components/shadcnUI/Progress";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/shadcnUI/Dialog";

/** How often the chip re-reads the doc while a conversion is in flight (dialog closed). */
const STATUS_POLL_MS = 5000;

/**
 * Read the ORIGINAL uploaded text for a re-run. `textFileUrl` (S3) / the legacy
 * `originalFullText` are always the pre-conversion source — the chapter doc holds
 * the CONVERTED text, which must never be fed back into the converter.
 */
async function loadOriginalText(doc: IdConverterDocument | null): Promise<string> {
  let text = doc?.originalFullText ?? "";
  if (doc?.textFileUrl) {
    try {
      // Proxy avoids CORS issues on Vercel (same pattern as IdConverter.tsx).
      const res = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(doc.textFileUrl)}`);
      if (res.ok) text = await res.text();
    } catch (err) {
      console.error("[IdConversionChip] failed to fetch original text from S3:", err);
    }
  }
  return text;
}

/**
 * Small ID-conversion status chip + dialog for the Story Adaptation page
 * (simple mode only). Replaces the full ID Converter as a numbered step: ID
 * conversion already ran headlessly during the guided ingest, so here the user
 * can just check it and, if wanted, re-run it. It never blocks adaptation.
 */
export function IdConversionChip() {
  const { currentProjectId } = useProject();
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [doc, setDoc] = useState<IdConverterDocument | null>(null);

  const refresh = useCallback(async () => {
    if (!currentProjectId) return;
    try {
      setDoc(await getIdConverter(currentProjectId));
    } catch (err) {
      console.error("[IdConversionChip] failed to load id-converter doc:", err);
    }
  }, [currentProjectId]);

  useEffect(() => {
    setDoc(null);
    void refresh();
  }, [refresh]);

  const status = deriveIdConversionStatus(doc);

  // Keep the chip fresh while a conversion started elsewhere is still in flight.
  useEffect(() => {
    if (open || status.state !== "running") return;
    const timer = setInterval(() => void refresh(), STATUS_POLL_MS);
    return () => clearInterval(timer);
  }, [open, status.state, refresh]);

  const statusText =
    status.state === "done"
      ? `${t("story_adaptation_id_status_done")} · ${t("story_adaptation_id_characters")} ${status.characters} · ${t("story_adaptation_id_locations")} ${status.locations}`
      : status.state === "running"
        ? `${t("story_adaptation_id_status_running")}${status.percent !== null ? ` ${status.percent}%` : ""}`
        : t("story_adaptation_id_status_none");

  const tone =
    status.state === "done"
      ? "border-emerald-300 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
      : status.state === "running"
        ? "border-sky-300 bg-sky-50 text-sky-700 hover:bg-sky-100 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-300"
        : "border-gray-300 bg-gray-50 text-gray-600 hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300";

  return (
    <>
      <div className="flex justify-end">
        <Button
          variant="outline"
          onClick={() => setOpen(true)}
          className={`h-auto gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${tone} active:!border-white/20 active:!bg-black active:!text-white ${
            open ? "!border-white/20 !bg-black !text-white" : ""
          }`}
          title={t("story_adaptation_id_button_hint")}
        >
          {status.state === "running" ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : status.state === "done" ? (
            <CheckCircle className="h-3.5 w-3.5" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          <span>{t("story_adaptation_id_button")}</span>
          <span className="opacity-80">· {statusText}</span>
        </Button>
      </div>

      <Dialog
        open={open}
        // A running conversion is driven client-side by the hook inside the dialog
        // body — closing mid-run would unmount it and strand the chain.
        onOpenChange={(next) => {
          if (!next && busy) return;
          setOpen(next);
          if (!next) void refresh();
        }}
      >
        <DialogContent showCloseButton={!busy} onEscapeKeyDown={(e) => busy && e.preventDefault()}>
          <IdConversionDialogBody
            doc={doc}
            onBusyChange={setBusy}
            onFinished={refresh}
            onClose={() => setOpen(false)}
          />
        </DialogContent>
      </Dialog>
    </>
  );
}

const KIND_LABEL_KEYS = {
  CHARACTER: "story_adaptation_id_characters",
  LOCATION: "story_adaptation_id_locations",
  ITEM: "story_adaptation_id_items",
} as const satisfies Record<IdConverterEntityType, string>;

interface BodyProps {
  doc: IdConverterDocument | null;
  onBusyChange: (busy: boolean) => void;
  onFinished: () => void | Promise<void>;
  onClose: () => void;
}

/**
 * Mounted only while the dialog is open, so `useGuidedIngest` (which subscribes to
 * the project's jobs) is never alive twice on the page.
 */
function IdConversionDialogBody({ doc, onBusyChange, onFinished, onClose }: BodyProps) {
  const { projectType, setCurrentStage } = useMithril();
  const { t } = useLanguage();
  const ingest = useGuidedIngest();

  const [confirming, setConfirming] = useState(false);
  const [started, setStarted] = useState(false);
  const [loadingSource, setLoadingSource] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const status = deriveIdConversionStatus(doc);
  const fullConverterStageId = getStageIdByKey(projectType, "id-converter");

  // Ignore phases adopted from a job left over by a previous session: only a run
  // started from this dialog counts as ours.
  const running =
    loadingSource || (started && ["uploading", "converting", "splitting"].includes(ingest.phase));
  const finished = started && ingest.phase === "done";
  const error = localError ?? (started && ingest.phase === "error" ? ingest.error : null);

  useEffect(() => {
    onBusyChange(running);
    return () => onBusyChange(false);
  }, [running, onBusyChange]);

  const finishedRef = useRef(false);
  useEffect(() => {
    if (finished && !finishedRef.current) {
      finishedRef.current = true;
      void onFinished();
    }
  }, [finished, onFinished]);

  const handleRerun = async () => {
    setConfirming(false);
    setLocalError(null);
    finishedRef.current = false;
    setLoadingSource(true);
    try {
      const text = await loadOriginalText(doc);
      if (!text.trim()) {
        setLocalError(t("story_adaptation_id_no_source"));
        return;
      }
      setStarted(true);
      await ingest.run(text, { fileName: doc?.fileName });
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : t("story_adaptation_unknown_error"));
    } finally {
      setLoadingSource(false);
    }
  };

  const handleOpenFull = () => {
    if (running) return;
    onClose();
    setCurrentStage(fullConverterStageId ?? 1);
  };

  const percent =
    ingest.progress && ingest.progress.totalChunks > 0
      ? Math.round((ingest.progress.completedChunks / ingest.progress.totalChunks) * 100)
      : null;
  const phaseLabel =
    ingest.phase === "uploading"
      ? t("story_adaptation_id_phase_uploading")
      : ingest.phase === "splitting"
        ? t("story_adaptation_id_phase_splitting")
        : t("story_adaptation_id_phase_converting");

  const entities = doc?.glossary ?? [];

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("story_adaptation_id_title")}</DialogTitle>
        <DialogDescription>{t("story_adaptation_id_desc")}</DialogDescription>
      </DialogHeader>

      {/* Status summary */}
      <div className="rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200">
        {status.state === "done" ? (
          <span>
            {t("story_adaptation_id_status_done")} · {t("story_adaptation_id_characters")} {status.characters} · {t("story_adaptation_id_locations")} {status.locations}
            {status.items > 0 && ` · ${t("story_adaptation_id_items")} ${status.items}`}
          </span>
        ) : status.state === "running" ? (
          <span>
            {t("story_adaptation_id_status_running")}
            {status.percent !== null && ` ${status.percent}%`}
          </span>
        ) : (
          <span>{t("story_adaptation_id_status_none")}</span>
        )}
      </div>

      {/* Detected entities (read-only) */}
      <div className="space-y-1.5">
        <p className="text-xs font-semibold text-gray-500 dark:text-gray-400">
          {t("story_adaptation_id_entities_title")}
        </p>
        {entities.length === 0 ? (
          <p className="text-xs text-gray-400 dark:text-gray-500">{t("story_adaptation_id_entities_empty")}</p>
        ) : (
          <ul className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-gray-200 p-2 text-sm dark:border-gray-700">
            {entities.map((entity, index) => (
              <li key={`${entity.type}-${entity.name}-${index}`} className="flex items-center justify-between gap-2">
                <span className="truncate text-gray-800 dark:text-gray-100">{entity.name}</span>
                <span className="shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-gray-600 dark:bg-gray-700 dark:text-gray-300">
                  {t(KIND_LABEL_KEYS[entity.type])}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Run progress */}
      {running && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-sm text-sky-700 dark:text-sky-300">
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>{phaseLabel}{percent !== null && ingest.phase === "converting" ? ` ${percent}%` : ""}</span>
          </div>
          {percent !== null && ingest.phase === "converting" && <Progress value={percent} />}
          <p className="text-xs text-gray-500 dark:text-gray-400">{t("story_adaptation_id_running_busy")}</p>
        </div>
      )}

      {finished && (
        <div className="flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-300">
          <CheckCircle className="h-4 w-4" />
          <span>{t("story_adaptation_id_done_msg")}</span>
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span className="break-words">{error}</span>
        </div>
      )}

      {/* Confirm step: re-running replaces converted text + split parts */}
      {confirming && !running && (
        <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <p className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="h-4 w-4" />
            {t("story_adaptation_id_rerun_warning_title")}
          </p>
          <p>{t("story_adaptation_id_rerun_warning")}</p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" className="h-8 px-3 text-xs" onClick={() => setConfirming(false)}>
              {t("story_adaptation_id_cancel")}
            </Button>
            <Button className="h-8 px-3 text-xs" onClick={() => void handleRerun()}>
              {t("story_adaptation_id_confirm")}
            </Button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={handleOpenFull}
          disabled={running}
          className="inline-flex items-center gap-1 text-xs text-gray-500 underline-offset-2 hover:text-gray-800 hover:underline disabled:cursor-not-allowed disabled:opacity-50 dark:text-gray-400 dark:hover:text-gray-200"
        >
          <ExternalLink className="h-3.5 w-3.5" />
          {t("story_adaptation_id_open_full")}
        </button>
        <div className="flex gap-2">
          <Button variant="outline" onClick={onClose} disabled={running}>
            {t("story_adaptation_id_close")}
          </Button>
          {!confirming && (
            <Button onClick={() => setConfirming(true)} disabled={running} className="gap-1.5">
              <RefreshCw className="h-4 w-4" />
              {error ? t("story_adaptation_id_retry") : t("story_adaptation_id_rerun")}
            </Button>
          )}
        </div>
      </div>
    </>
  );
}
