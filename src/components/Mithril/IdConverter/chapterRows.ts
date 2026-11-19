/**
 * Pure logic for the Single Chapter rows (#1035). No React, no Firestore, no network:
 * the component wires these to state and the idConverter doc.
 *
 * A row is UI state. Its `rowId` is the React/drag key and survives replacing the file;
 * `file` is null for an empty row. Empty rows are never stored (D6).
 */
import type { ChapterFile, IdConverterDocument, UploadType } from "../services/firestore/types";

export interface ChapterRow {
  rowId: string;
  file: ChapterFile | null;
}

/** 작품분석 is disabled above this many characters across filled rows (D13). */
export const MAX_CHAPTER_CHARS = 300_000;

/** Id of the synthetic file an old single-chapter project shows as its only row (D11). */
export const LEGACY_CHAPTER_ID = "legacy";

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** Natural filename order, so `2.txt` sorts before `10.txt` (R2). */
export function compareFileNames(a: string, b: string): number {
  return collator.compare(a, b);
}

const emptyRow = (rowId: string): ChapterRow => ({ rowId, file: null });

export function addRow(rows: ChapterRow[], rowId: string): ChapterRow[] {
  return [...rows, emptyRow(rowId)];
}

/** Removes a row. The list never goes empty: removing the last row leaves one empty row. */
export function removeRow(rows: ChapterRow[], rowId: string, newRowId: string): ChapterRow[] {
  const next = rows.filter((r) => r.rowId !== rowId);
  return next.length === rows.length ? rows : next.length > 0 ? next : [emptyRow(newRowId)];
}

/** Puts a file in one row, replacing whatever it held. */
export function fillRow(rows: ChapterRow[], rowId: string, file: ChapterFile): ChapterRow[] {
  return rows.map((r) => (r.rowId === rowId ? { ...r, file } : r));
}

/**
 * Several files dropped at once (R2). Sorted by filename (natural order), then placed in
 * the empty rows from the top, then in new rows appended at the end. Existing filled rows
 * keep their place.
 */
export function addFiles(
  rows: ChapterRow[],
  files: ChapterFile[],
  newRowId: () => string,
): ChapterRow[] {
  const sorted = [...files].sort((a, b) => compareFileNames(a.fileName, b.fileName));
  const next = rows.map((r) => ({ ...r }));
  let i = 0;
  for (const row of next) {
    if (i >= sorted.length) break;
    if (row.file === null) row.file = sorted[i++];
  }
  for (; i < sorted.length; i++) next.push({ rowId: newRowId(), file: sorted[i] });
  return next;
}

/**
 * Applies a drag result (the rows in their new order). Only a permutation of the same rows
 * is accepted; anything else leaves the list as it was.
 */
export function reorderRows(rows: ChapterRow[], ordered: ChapterRow[]): ChapterRow[] {
  if (ordered.length !== rows.length) return rows;
  const byId = new Map(rows.map((r) => [r.rowId, r]));
  const next: ChapterRow[] = [];
  for (const o of ordered) {
    const row = byId.get(o.rowId);
    if (!row) return rows;
    byId.delete(o.rowId);
    next.push(row);
  }
  return next;
}

/** The files to store and analyze: filled rows only, in row order. */
export function filledChapters(rows: ChapterRow[]): ChapterFile[] {
  return rows.flatMap((r) => (r.file ? [r.file] : []));
}

export function totalChars(rows: ChapterRow[]): number {
  return filledChapters(rows).reduce((sum, f) => sum + f.charCount, 0);
}

export type AnalyzeBlock = "no_files" | "too_large" | "running";

/** Whether 작품분석 can run (R4). `block` says why not; `total` feeds the size message. */
export function canAnalyze(
  rows: ChapterRow[],
  jobRunning: boolean,
): { enabled: boolean; block?: AnalyzeBlock; total: number } {
  const total = totalChars(rows);
  if (jobRunning) return { enabled: false, block: "running", total };
  if (filledChapters(rows).length === 0) return { enabled: false, block: "no_files", total };
  if (total > MAX_CHAPTER_CHARS) return { enabled: false, block: "too_large", total };
  return { enabled: true, total };
}

/** An old single-chapter project has no `chapters`: show its one file as a row (D11). */
export function legacyChapter(
  doc: Pick<IdConverterDocument, "fileName" | "textFileUrl">,
): ChapterFile | null {
  if (!doc.fileName || !doc.textFileUrl) return null;
  return { id: LEGACY_CHAPTER_ID, fileName: doc.fileName, key: "", url: doc.textFileUrl, charCount: 0 };
}

/** Rows to show for a stored doc. Never empty. */
export function rowsFromDoc(
  doc: Pick<IdConverterDocument, "chapters" | "fileName" | "textFileUrl"> | null,
  newRowId: () => string,
): ChapterRow[] {
  if (doc?.chapters && doc.chapters.length > 0) {
    return doc.chapters.map((file) => ({ rowId: file.id, file }));
  }
  const legacy = doc ? legacyChapter(doc) : null;
  return [legacy ? { rowId: legacy.id, file: legacy } : emptyRow(newRowId())];
}

export type ChapterAnalysisState =
  /** Nothing analyzed yet. */
  | "none"
  /** The result matches the current files, in the same order. */
  | "fresh"
  /** Same files, new order: rewrite the parts, no job (D7). */
  | "reorder-only"
  /** Files added or removed, or analyzed in the other mode: Next is blocked, 작품분석 is on (D7, D12). */
  | "stale";

export interface ChapterAnalysisInput {
  mode: UploadType;
  /** There is a glossary / converted result to be stale or fresh. */
  hasResult: boolean;
  /** Ids of the filled rows now, in row order. */
  currentIds: string[];
  doc: Pick<IdConverterDocument, "chapters" | "analyzedChapterIds" | "analyzedUploadType"> | null;
}

/**
 * Staleness of the analysis against the current files (D7, D12).
 *
 * - A missing `analyzedUploadType` means "analyzed in the current mode" (old projects).
 * - An old chapter project (no `chapters`, no `analyzedChapterIds`) analyzed its one legacy file.
 */
export function chapterAnalysisState(input: ChapterAnalysisInput): ChapterAnalysisState {
  const { mode, hasResult, currentIds, doc } = input;
  if (!hasResult) return "none";

  const analyzedMode = doc?.analyzedUploadType ?? mode;
  if (analyzedMode !== mode) return "stale";
  if (mode === "novel") return "fresh";

  const analyzedIds =
    doc?.analyzedChapterIds ?? (doc?.chapters === undefined ? [LEGACY_CHAPTER_ID] : []);

  const same = new Set(analyzedIds);
  if (same.size !== currentIds.length || currentIds.some((id) => !same.has(id))) return "stale";
  return analyzedIds.every((id, i) => id === currentIds[i]) ? "fresh" : "reorder-only";
}
