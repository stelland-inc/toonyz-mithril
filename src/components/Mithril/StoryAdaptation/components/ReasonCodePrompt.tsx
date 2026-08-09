"use client";

import { useCallback, useState } from "react";
import { Check, Loader2, X } from "lucide-react";
import { REASON_CODES } from "../constants/reasonCodes";
import type { AdaptationPairDocument, ReasonCode } from "../../services/firestore/types";

interface ReasonCodePromptProps {
  /** Pairs still missing a reason code. */
  pairs: AdaptationPairDocument[];
  language: string;
  onSubmit: (pairId: string, reasonCode: ReasonCode, reasonNote: string) => Promise<void>;
}

const OP_LABEL: Record<AdaptationPairDocument["op"], { en: string; ko: string }> = {
  delete: { en: "deleted", ko: "삭제" },
  reorder: { en: "reordered", ko: "순서 변경" },
  patch: { en: "edited", ko: "수정" },
};

/**
 * Non-blocking bar under the script table asking why each correction was made.
 *
 * **The edit has already saved by the time this renders — this never gates it.** The
 * dataset-workflow doc is explicit that the loop dies within two weeks if the human load
 * rises, so every control here is skippable and the whole bar is dismissible.
 *
 * The one-line sentence is not overhead: the code gives the count, the sentence tells you
 * whether that count is one pattern or five unrelated calls in the same bucket.
 */
export function ReasonCodePrompt({ pairs, language, onSubmit }: ReasonCodePromptProps) {
  const ko = language === "ko";
  const [dismissed, setDismissed] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, { code: string; note: string }>>({});
  const [savingId, setSavingId] = useState<string | null>(null);

  const setDraft = useCallback((pairId: string, patch: { code?: string; note?: string }) => {
    setDrafts((prev) => ({
      ...prev,
      [pairId]: { code: prev[pairId]?.code ?? "", note: prev[pairId]?.note ?? "", ...patch },
    }));
  }, []);

  const handleSave = useCallback(
    async (pairId: string) => {
      const draft = drafts[pairId];
      if (!draft?.code) return;
      setSavingId(pairId);
      try {
        await onSubmit(pairId, draft.code as ReasonCode, draft.note?.trim() ?? "");
      } finally {
        setSavingId(null);
      }
    },
    [drafts, onSubmit]
  );

  if (dismissed || pairs.length === 0) return null;

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 dark:border-amber-900 dark:bg-amber-950/30">
      <div className="mb-2 flex items-start justify-between gap-2">
        <div className="text-sm text-amber-900 dark:text-amber-200">
          <strong className="font-semibold">
            {ko ? "수정 이유를 남겨주세요" : "Why did you change this?"}
          </strong>{" "}
          <span className="text-amber-800/80 dark:text-amber-200/70">
            {ko
              ? `${pairs.length}건 · 선택 사항이며 건너뛰어도 수정은 이미 저장되었습니다.`
              : `${pairs.length} pending · optional — your edits are already saved.`}
          </span>
        </div>
        <button
          type="button"
          className="shrink-0 rounded p-1 text-amber-700 transition-colors hover:bg-amber-100 dark:text-amber-300 dark:hover:bg-amber-900/40"
          onClick={() => setDismissed(true)}
          title={ko ? "닫기" : "Dismiss"}
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex flex-col gap-2">
        {pairs.map((pair) => {
          const draft = drafts[pair.pairId];
          const title =
            pair.edited?.sceneTitle || pair.original?.sceneTitle || pair.sceneUid;
          const op = OP_LABEL[pair.op];
          return (
            <div
              key={pair.pairId}
              className="flex flex-wrap items-center gap-2 rounded-md bg-white/70 px-2 py-1.5 dark:bg-gray-900/50"
            >
              <span className="min-w-0 flex-1 truncate text-xs text-gray-700 dark:text-gray-300">
                <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-gray-600 dark:bg-gray-800 dark:text-gray-400">
                  {ko ? op.ko : op.en}
                </span>{" "}
                {title}
              </span>

              <select
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs text-gray-800 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                value={draft?.code ?? ""}
                onChange={(e) => setDraft(pair.pairId, { code: e.target.value })}
              >
                <option value="">{ko ? "이유 선택" : "Pick a reason"}</option>
                {REASON_CODES.map((option) => (
                  <option
                    key={option.code}
                    value={option.code}
                    title={ko ? option.hintKo : option.hintEn}
                  >
                    {option.code} — {ko ? option.labelKo : option.labelEn}
                  </option>
                ))}
              </select>

              <input
                type="text"
                className="min-w-[12rem] flex-[2] rounded-md border border-gray-300 bg-white px-2 py-1 text-xs text-gray-800 placeholder:text-gray-400 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
                placeholder={
                  ko ? "한 문장으로 이유를 적어주세요" : "One sentence — why?"
                }
                value={draft?.note ?? ""}
                onChange={(e) => setDraft(pair.pairId, { note: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleSave(pair.pairId);
                }}
              />

              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-md bg-[#619CD1] px-2.5 py-1 text-xs font-medium text-white transition-colors hover:bg-[#4E86B8] disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => handleSave(pair.pairId)}
                disabled={!draft?.code || savingId === pair.pairId}
              >
                {savingId === pair.pairId ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Check className="h-3 w-3" />
                )}
                {ko ? "저장" : "Save"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
