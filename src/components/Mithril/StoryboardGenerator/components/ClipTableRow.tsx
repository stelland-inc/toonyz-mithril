"use client";

import React from "react";
import type { Continuity } from "../types";
import type { EditableClipField } from "../../MithrilContext";
import type { StoryboardColumnDef } from "./storyboardColumns";

interface ClipTableRowProps {
  row: Continuity;
  sceneIndex: number;
  clipIndex: number;
  columns: StoryboardColumnDef[];
  onUpdatePrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField, value: string) => void;
  getOriginalPrompt: (sceneIndex: number, clipIndex: number, field: EditableClipField) => string | null;
}

const ClipTableRow = React.memo(function ClipTableRow({
  row,
  sceneIndex,
  clipIndex,
  columns,
  onUpdatePrompt,
  getOriginalPrompt,
}: ClipTableRowProps) {
  return (
    <tr className="hover:bg-gray-50 dark:hover:bg-gray-800/50 transition-colors duration-150">
      {columns.map((col) => (
        <td key={col.key} className={col.tdClassName}>
          {col.render(row, sceneIndex, clipIndex, onUpdatePrompt, getOriginalPrompt)}
        </td>
      ))}
    </tr>
  );
});

export default ClipTableRow;
