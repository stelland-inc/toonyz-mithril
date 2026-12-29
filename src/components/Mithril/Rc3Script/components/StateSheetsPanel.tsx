"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { callRc3World, isRc3StateRefsEnabled, type Rc3StateSheetList, type Rc3StateSheetRow } from "@/lib/rc3/rc3World";
import type { Rc3Direction } from "../../services/firestore/types";
import { useImageModelSetting } from "../../MithrilContext";
import { SwitchAfterFailedDraw } from "./ImageModelField";

const STATUS_KEYS: Record<string, TranslationKey> = {
  draft: "rc3_state_sheet_draft",
  approved: "rc3_state_sheet_approved",
  rejected: "rc3_state_sheet_rejected",
};

const small = "h-auto px-2 py-0.5 text-xs";

/**
 * W4 (intent rc3-lasting-state-never-reaches-the-picture): the lasting states this direction's
 * shots need, and a state sheet for each, drawn on demand (one paid image edit) and approved by the
 * PD. Only an approved sheet drawn from the asset's current sheet replaces it in frames and clips.
 */
export function StateSheetsPanel({ projectId, runId, direction }: { projectId: string; runId: string; direction: Rc3Direction }) {
  const { t } = useLanguage();
  const enabled = isRc3StateRefsEnabled() && Object.keys(direction.shotStates ?? {}).length > 0;
  const { imageModel } = useImageModelSetting();
  const [list, setList] = useState<Rc3StateSheetList | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<TranslationKey | null>(null);

  const load = useCallback(async () => {
    try {
      setList(await callRc3World<Rc3StateSheetList>("stateSheets", { projectId, runId, directionId: direction.id, decision: "list" }));
    } catch {
      setError("rc3_state_sheet_load_failed");
    }
  }, [projectId, runId, direction.id]);

  useEffect(() => {
    if (enabled) void load();
    // the price on the buttons is the picture model's, so a change reads it again
  }, [enabled, load, imageModel]);

  if (!enabled) return null;

  const act = async (row: Rc3StateSheetRow, decision: "draw" | "approve" | "reject") => {
    setBusy(row.sheetId);
    setError(null);
    try {
      await callRc3World(
        "stateSheets",
        decision === "draw"
          ? { projectId, runId, directionId: direction.id, decision, assetId: row.assetId, stateKey: row.stateKey }
          : { projectId, decision, sheetId: row.sheetId }
      );
      await load();
    } catch {
      setError(decision === "draw" ? "rc3_state_sheet_draw_failed" : "rc3_state_sheet_save_failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <details className="space-y-2" open data-testid="state-sheets">
      <summary className="cursor-pointer text-sm font-bold text-ink-muted">{t("rc3_state_sheets_title")}</summary>
      <p className="text-xs text-ink-muted">{t("rc3_state_sheets_note")}</p>
      {error && <p className="text-xs text-status-failed" data-testid="state-sheets-error">{t(error)}</p>}
      {error === "rc3_state_sheet_draw_failed" && <SwitchAfterFailedDraw />}
      <ul className="space-y-2">
        {(list?.states ?? []).map((row) => (
          <li key={row.sheetId} className="flex flex-wrap items-center gap-2 text-xs" data-testid={`state-sheet-${row.sheetId}`}>
            {row.baseImageRef && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={row.baseImageRef} alt="" loading="lazy" className="h-12 w-auto rounded border border-line" />
            )}
            {row.sheet?.imageRef && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={row.sheet.imageRef} alt={row.stateText} loading="lazy" className="h-12 w-auto rounded border border-line" data-testid={`state-sheet-image-${row.sheetId}`} />
            )}
            <span className="font-medium text-ink">{row.name}</span>
            <span className="text-ink-muted">{row.stateText}</span>
            <span className="font-mono text-ink-subtle">{interpolate(t("rc3_state_sheets_shots"), { shots: row.shots.join(", ") })}</span>
            {row.destroyed ? (
              <span className="text-ink-subtle">{t("rc3_state_sheet_destroyed")}</span>
            ) : (
              <>
                {row.sheet && (
                  <span className="text-ink-subtle" data-status={row.sheet.status}>
                    {t(STATUS_KEYS[row.sheet.status] ?? "rc3_state_sheet_draft")}
                    {row.sheet.stale && ` · ${t("rc3_state_sheet_stale")}`}
                  </span>
                )}
                <Button
                  variant="outline"
                  className={small}
                  disabled={busy !== null || !row.baseImageRef}
                  onClick={() => void act(row, "draw")}
                  data-testid={`state-sheet-draw-${row.sheetId}`}
                >
                  {interpolate(t(row.sheet ? "rc3_state_sheet_redraw" : "rc3_state_sheet_draw"), { cost: (list?.costUsd ?? 0).toFixed(2) })}
                </Button>
                {row.sheet && row.sheet.status !== "approved" && (
                  <Button variant="outline" className={small} disabled={busy !== null} onClick={() => void act(row, "approve")} data-testid={`state-sheet-approve-${row.sheetId}`}>
                    {t("rc3_state_sheet_approve")}
                  </Button>
                )}
                {row.sheet && row.sheet.status !== "rejected" && (
                  <Button variant="outline" className={small} disabled={busy !== null} onClick={() => void act(row, "reject")} data-testid={`state-sheet-reject-${row.sheetId}`}>
                    {t("rc3_state_sheet_reject")}
                  </Button>
                )}
              </>
            )}
            {busy === row.sheetId && <span className="text-ink-subtle">{t("rc3_state_sheet_working")}</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}
