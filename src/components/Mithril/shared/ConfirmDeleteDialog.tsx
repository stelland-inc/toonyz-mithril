"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";

/**
 * #598: every delete in the Mithril pipeline has to confirm before it runs —
 * "삭제하시면 다시 되돌릴 수 없습니다. 정말 삭제하시겠습니까?".
 *
 * Plain overlay rather than shadcnUI/AlertDialog: the Radix dialog is themed for
 * the light/dark marketing surface, while the pipeline stages are fixed dark
 * slate. Matching the stage modals keeps it visually consistent.
 */

export interface ConfirmDeleteOptions {
  title?: string;
  message?: string;
  confirmLabel?: string;
}

interface ConfirmDeleteDialogProps extends ConfirmDeleteOptions {
  open: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDeleteDialog({
  open,
  title,
  message,
  confirmLabel,
  onConfirm,
  onCancel,
}: ConfirmDeleteDialogProps) {
  const { language, dictionary } = useLanguage();

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/80 p-4"
      onClick={onCancel}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        className="w-full max-w-sm rounded-xl border border-slate-700 bg-[#0f172a] p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-3">
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-red-500/15">
            <AlertTriangle className="h-4 w-4 text-red-400" />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-bold text-white">
              {title || phrase(dictionary, "confirm_delete_title", language) || "삭제 확인"}
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-400 whitespace-pre-wrap">
              {message ||
                phrase(dictionary, "confirm_delete_message", language) ||
                "삭제하시면 다시 되돌릴 수 없습니다. 정말 삭제하시겠습니까?"}
            </p>
          </div>
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-slate-600 px-4 py-1.5 text-xs font-bold text-slate-300 transition-colors hover:bg-slate-800"
          >
            {phrase(dictionary, "confirm_delete_cancel", language) || "취소"}
          </button>
          <button
            type="button"
            autoFocus
            onClick={onConfirm}
            className="rounded-lg bg-red-600 px-4 py-1.5 text-xs font-bold text-white transition-colors hover:bg-red-500"
          >
            {confirmLabel || phrase(dictionary, "confirm_delete_confirm", language) || "삭제"}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Wraps the dialog so a stage only has to call `requestDelete(() => doTheDelete())`
 * and render `{confirmDeleteDialog}` once. The pending action is held until the
 * user answers, so nothing destructive runs before confirmation.
 */
export function useConfirmDelete() {
  const [pending, setPending] = useState<
    (ConfirmDeleteOptions & { onConfirm: () => void }) | null
  >(null);

  const requestDelete = useCallback(
    (onConfirm: () => void, options?: ConfirmDeleteOptions) => {
      setPending({ ...options, onConfirm });
    },
    []
  );

  const handleConfirm = useCallback(() => {
    const action = pending?.onConfirm;
    setPending(null);
    action?.();
  }, [pending]);

  const confirmDeleteDialog = (
    <ConfirmDeleteDialog
      open={!!pending}
      title={pending?.title}
      message={pending?.message}
      confirmLabel={pending?.confirmLabel}
      onConfirm={handleConfirm}
      onCancel={() => setPending(null)}
    />
  );

  return { requestDelete, confirmDeleteDialog };
}

export default ConfirmDeleteDialog;
