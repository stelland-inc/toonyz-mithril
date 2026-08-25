"use client";

import React from "react";
import type { Continuity } from "../types";
import type { EditableClipField } from "../../MithrilContext";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import type { StoryboardColumnDef } from "./storyboardColumns";

interface ClipTableRowProps {
  row: Continuity;
  sceneIndex: number;
  clipIndex: number;
  columns: StoryboardColumnDef[];
  onUpdatePrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string) => void;
  getOriginalPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField) => string | null;
  onUpdatePromptSourceKo: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string | null) => void;
  projectId: string | null;
  readTranslation: PromptReadingTranslation;
  showOriginals: boolean;
}

const ClipTableRow = React.memo(function ClipTableRow({
  row,
  sceneIndex,
  clipIndex,
  columns,
  onUpdatePrompt,
  getOriginalPrompt,
  onUpdatePromptSourceKo,
  projectId,
  readTranslation,
  showOriginals,
}: ClipTableRowProps) {
  const ctx = { onUpdatePrompt, getOriginalPrompt, onUpdatePromptSourceKo, projectId, readTranslation, showOriginals };
  return (
    <tr className="hover:bg-gray-50 dark:hover:bg-gray-800/50 transition-colors duration-150">
      {columns.map((col) => (
        <td key={col.key} className={col.tdClassName}>
          {col.render(row, sceneIndex, clipIndex, ctx)}
        </td>
      ))}
    </tr>
  );
});

export default ClipTableRow;
