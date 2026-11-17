import { useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";

const MIN_REASON = 10;

/**
 * Audit P0.3: shown when the server refused an approval because check errors remain that may only
 * be overridden with a reason. The reason is stored on the approval with the codes it overrides.
 */
export function ApproveAnyway({
  testId,
  busy,
  onApprove,
}: {
  testId: string;
  busy: boolean;
  onApprove: (reason: string) => void;
}) {
  const { t } = useLanguage();
  const [reason, setReason] = useState("");
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid={testId}>
      <input
        className="min-w-[16rem] flex-1 rounded border border-gray-300 px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
        placeholder={t("rc3_approve_reason_placeholder")}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        data-testid={`${testId}-reason`}
      />
      <Button
        variant="outline"
        className="h-auto px-3 py-1.5 text-sm"
        disabled={busy || reason.trim().length < MIN_REASON}
        onClick={() => onApprove(reason.trim())}
        data-testid={`${testId}-button`}
      >
        {t("rc3_approve_anyway")}
      </Button>
    </span>
  );
}
