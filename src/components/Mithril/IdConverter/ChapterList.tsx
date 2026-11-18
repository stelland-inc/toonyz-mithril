"use client";

/**
 * Single Chapter rows (#1035): one row per chapter file, drag to reorder, + / − to add or
 * remove, a multi-file drop zone and the 작품분석 button. Presentational only — every
 * change is handed to the parent, which owns the rows, storage and the analysis job.
 */
import { useRef, useState } from "react";
import { Reorder, useDragControls } from "framer-motion";
import { GripVertical, Loader2, Minus, Plus, FileText, Upload } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { Button } from "@/features/studio/StudioButton";
import { MAX_CHAPTER_CHARS, canAnalyze, type ChapterRow } from "./chapterRows";

export interface ChapterListProps {
  rows: ChapterRow[];
  /** Row ids whose file is uploading right now. */
  uploadingRowIds: ReadonlySet<string>;
  /** A glossary / batch job is running. */
  jobRunning: boolean;
  /** The result no longer matches the files (D7, D12). */
  stale: boolean;
  onReorder: (ordered: ChapterRow[]) => void;
  /** The drag ended: store the new order. */
  onReorderCommit: () => void;
  onAddRow: () => void;
  onRemoveRow: (rowId: string) => void;
  onPickFile: (rowId: string, file: File) => void;
  onDropFiles: (files: File[]) => void;
  onAnalyze: () => void;
}

const formatChars = (n: number) => n.toLocaleString();

function ChapterRowItem({
  row,
  index,
  uploading,
  onRemove,
  onPick,
  onDragEnd,
}: {
  row: ChapterRow;
  index: number;
  uploading: boolean;
  onRemove: () => void;
  onPick: (file: File) => void;
  onDragEnd: () => void;
}) {
  const { t } = useLanguage();
  const controls = useDragControls();
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <Reorder.Item
      value={row}
      dragListener={false}
      dragControls={controls}
      onDragEnd={onDragEnd}
      className="flex items-center gap-3 rounded-2xl border border-line bg-white/[0.03] px-3 py-2.5"
    >
      <button
        type="button"
        aria-label={t("id_converter_chapter_drag_handle")}
        title={t("id_converter_chapter_drag_handle")}
        onPointerDown={(e) => controls.start(e)}
        className="cursor-grab touch-none text-ink-subtle hover:text-ink-muted active:cursor-grabbing"
      >
        <GripVertical className="h-5 w-5" />
      </button>

      <span className="w-20 shrink-0 text-sm font-semibold text-ink-muted">
        {interpolate(t("id_converter_chapter_row_label"), { n: index + 1 })}
      </span>

      <div className="flex min-w-0 flex-1 items-center gap-2 text-sm">
        {uploading ? (
          <span className="inline-flex items-center gap-2 text-brand-strong">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t("id_converter_chapter_uploading")}
          </span>
        ) : row.file ? (
          <>
            <FileText className="h-4 w-4 shrink-0 text-ink-subtle" />
            <span className="truncate text-ink" title={row.file.fileName}>
              {row.file.fileName}
            </span>
            {row.file.charCount > 0 && (
              <span className="shrink-0 text-xs text-ink-subtle">{formatChars(row.file.charCount)}</span>
            )}
          </>
        ) : null}
      </div>

      <input
        ref={inputRef}
        type="file"
        accept=".txt,text/plain"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onPick(file);
          e.target.value = "";
        }}
      />
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={uploading}
        onClick={() => inputRef.current?.click()}
      >
        {row.file ? t("id_converter_chapter_replace_file") : t("id_converter_chapter_pick_file")}
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={t("id_converter_chapter_remove_row")}
        title={t("id_converter_chapter_remove_row")}
        disabled={uploading}
        onClick={onRemove}
      >
        <Minus className="h-4 w-4" />
      </Button>
    </Reorder.Item>
  );
}

export function ChapterList({
  rows,
  uploadingRowIds,
  jobRunning,
  stale,
  onReorder,
  onReorderCommit,
  onAddRow,
  onRemoveRow,
  onPickFile,
  onDropFiles,
  onAnalyze,
}: ChapterListProps) {
  const { t } = useLanguage();
  const [dragActive, setDragActive] = useState(false);
  const multiInputRef = useRef<HTMLInputElement>(null);
  const busy = uploadingRowIds.size > 0;
  const analyze = canAnalyze(rows, jobRunning || busy);

  const message =
    analyze.block === "too_large"
      ? interpolate(t("id_converter_chapter_too_large"), {
          total: formatChars(analyze.total),
          max: formatChars(MAX_CHAPTER_CHARS),
        })
      : analyze.block === "no_files"
        ? t("id_converter_chapter_no_files")
        : null;

  return (
    <div className="space-y-3">
      <div
        onDragEnter={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragOver={(e) => e.preventDefault()}
        onDragLeave={(e) => {
          e.preventDefault();
          setDragActive(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDragActive(false);
          const files = Array.from(e.dataTransfer.files ?? []);
          if (files.length > 0) onDropFiles(files);
        }}
        onClick={() => multiInputRef.current?.click()}
        className={`group cursor-pointer rounded-3xl border-2 border-dashed px-6 py-8 text-center transition-all duration-200 ${
          dragActive
            ? "border-brand-strong bg-brand/10 shadow-[0_0_0_4px_rgb(var(--m-brand)/0.12)]"
            : "border-line-strong bg-white/[0.015] hover:border-brand-strong/60 hover:bg-brand/[0.05]"
        }`}
      >
        {busy ? (
          <Loader2 className="mx-auto mb-3 h-10 w-10 animate-spin text-brand-strong" />
        ) : (
          <Upload className={`mx-auto mb-3 h-10 w-10 ${dragActive ? "text-brand-strong" : "text-ink-subtle"}`} />
        )}
        <p className="mb-1 text-sm font-semibold text-ink-muted">
          {t("id_converter_chapter_dropzone_text")}
        </p>
        <p className="text-xs text-ink-muted">{t("id_converter_chapter_drop_hint")}</p>
        <input
          ref={multiInputRef}
          type="file"
          multiple
          accept=".txt,text/plain"
          className="hidden"
          onClick={(e) => e.stopPropagation()}
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            if (files.length > 0) onDropFiles(files);
            e.target.value = "";
          }}
        />
      </div>

      <div className="space-y-2">
        <Reorder.Group axis="y" values={rows} onReorder={onReorder} className="space-y-2">
          {rows.map((row, i) => (
            <ChapterRowItem
              key={row.rowId}
              row={row}
              index={i}
              uploading={uploadingRowIds.has(row.rowId)}
              onRemove={() => onRemoveRow(row.rowId)}
              onPick={(file) => onPickFile(row.rowId, file)}
              onDragEnd={onReorderCommit}
            />
          ))}
        </Reorder.Group>

        <Button type="button" variant="outline" size="sm" onClick={onAddRow} className="gap-1">
          <Plus className="h-4 w-4" />
          {t("id_converter_chapter_add_row")}
        </Button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1 text-xs">
          <p className="text-ink-muted">
            {interpolate(t("id_converter_chapter_total"), {
              total: formatChars(analyze.total),
              max: formatChars(MAX_CHAPTER_CHARS),
            })}
          </p>
          {message && <p className="text-status-draft">{message}</p>}
          {stale && <p className="text-status-draft">{t("id_converter_chapter_stale")}</p>}
        </div>
        <Button
          type="button"
          onClick={onAnalyze}
          disabled={!analyze.enabled}
          className="gap-2 px-5 disabled:cursor-not-allowed"
        >
          {(jobRunning || busy) && <Loader2 className="h-4 w-4 animate-spin" />}
          {t("id_converter_chapter_analyze")}
        </Button>
      </div>
    </div>
  );
}
