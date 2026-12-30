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
import { Button } from "@/components/shadcnUI/Button";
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
  /** A comic's files (#1209): order and analyze only, with a link back to the step that makes them. */
  onOpenComic?: () => void;
}

const formatChars = (n: number) => n.toLocaleString();

function ChapterRowItem({
  row,
  index,
  uploading,
  onRemove,
  onPick,
  onDragEnd,
  locked,
}: {
  row: ChapterRow;
  index: number;
  uploading: boolean;
  onRemove: () => void;
  onPick: (file: File) => void;
  onDragEnd: () => void;
  locked: boolean;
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
      className="flex items-center gap-3 rounded-lg border border-gray-200 bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-800"
    >
      <button
        type="button"
        aria-label={t("id_converter_chapter_drag_handle")}
        title={t("id_converter_chapter_drag_handle")}
        onPointerDown={(e) => controls.start(e)}
        className="cursor-grab touch-none text-gray-400 hover:text-gray-600 active:cursor-grabbing"
      >
        <GripVertical className="h-5 w-5" />
      </button>

      <span className="w-20 shrink-0 text-sm font-semibold text-gray-700 dark:text-gray-300">
        {interpolate(t("id_converter_chapter_row_label"), { n: index + 1 })}
      </span>

      <div className="flex min-w-0 flex-1 items-center gap-2 text-sm">
        {uploading ? (
          <span className="inline-flex items-center gap-2 text-[#619CD1]">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t("id_converter_chapter_uploading")}
          </span>
        ) : row.file ? (
          <>
            <FileText className="h-4 w-4 shrink-0 text-gray-400" />
            <span className="truncate text-gray-900 dark:text-gray-100" title={row.file.fileName}>
              {row.file.fileName}
            </span>
            {row.file.charCount > 0 && (
              <span className="shrink-0 text-xs text-gray-500">{formatChars(row.file.charCount)}</span>
            )}
          </>
        ) : null}
      </div>

      {!locked && (
        <>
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
        </>
      )}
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
  onOpenComic,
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
      {onOpenComic ? (
        <Button type="button" variant="outline" size="sm" onClick={onOpenComic}>
          {t("rc3_comic_back")}
        </Button>
      ) : (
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
          // Merge 2026-11-24: Story setup also listens for drops on the whole page.
          e.stopPropagation();
          setDragActive(false);
          const files = Array.from(e.dataTransfer.files ?? []);
          if (files.length > 0) onDropFiles(files);
        }}
        onClick={() => multiInputRef.current?.click()}
        className={`cursor-pointer rounded-lg border-2 border-dashed p-8 text-center transition-all duration-200 ${
          dragActive
            ? "border-[#619CD1] bg-[#619CD1]/5"
            : "border-gray-300 hover:border-[#619CD1] hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-800/50"
        }`}
      >
        {busy ? (
          <Loader2 className="mx-auto mb-3 h-10 w-10 animate-spin text-[#619CD1]" />
        ) : (
          <Upload className={`mx-auto mb-3 h-10 w-10 ${dragActive ? "text-[#619CD1]" : "text-gray-400"}`} />
        )}
        <p className="mb-1 text-sm font-semibold text-gray-700 dark:text-gray-300">
          {t("id_converter_chapter_dropzone_text")}
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-400">{t("id_converter_chapter_drop_hint")}</p>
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
      )}

      <div className="space-y-2">
        <Reorder.Group axis="y" values={rows} onReorder={onReorder} className="space-y-2">
          {rows.filter((row) => !onOpenComic || row.file).map((row, i) => (
            <ChapterRowItem
              key={row.rowId}
              row={row}
              index={i}
              uploading={uploadingRowIds.has(row.rowId)}
              onRemove={() => onRemoveRow(row.rowId)}
              onPick={(file) => onPickFile(row.rowId, file)}
              onDragEnd={onReorderCommit}
              locked={!!onOpenComic}
            />
          ))}
        </Reorder.Group>

        {!onOpenComic && (
          <Button type="button" variant="outline" size="sm" onClick={onAddRow} className="gap-1">
            <Plus className="h-4 w-4" />
            {t("id_converter_chapter_add_row")}
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1 text-xs">
          <p className="text-gray-500 dark:text-gray-400">
            {interpolate(t("id_converter_chapter_total"), {
              total: formatChars(analyze.total),
              max: formatChars(MAX_CHAPTER_CHARS),
            })}
          </p>
          {message && <p className="text-amber-600 dark:text-amber-400">{message}</p>}
          {stale && <p className="text-amber-600 dark:text-amber-400">{t("id_converter_chapter_stale")}</p>}
        </div>
        <Button
          type="button"
          onClick={onAnalyze}
          disabled={!analyze.enabled}
          className="h-auto gap-2 rounded-lg bg-[#619CD1] px-5 py-2 hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:bg-gray-400"
        >
          {(jobRunning || busy) && <Loader2 className="h-4 w-4 animate-spin" />}
          {t("id_converter_chapter_analyze")}
        </Button>
      </div>
    </div>
  );
}
