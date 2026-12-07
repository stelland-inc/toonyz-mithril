import { useEffect, useRef, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Button, Input } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";

const MIN_REASON = 10;

/**
 * Audit P0.3: shown when the server refused an approval because check errors remain that may only
 * be overridden with a reason, or (#1091) when a check card asked for it. The reason is stored on the approval with
 * the codes it overrides.
 */
export function ApproveAnyway({
  testId,
  busy,
  onApprove,
  focusNonce,
}: {
  testId: string;
  busy: boolean;
  onApprove: (reason: string) => void;
  /** #1091: each change brings the box into view and focuses the reason. */
  focusNonce?: number;
}) {
  const { t } = useLanguage();
  const [reason, setReason] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!focusNonce) return;
    input.current?.scrollIntoView?.({ block: "nearest" });
    input.current?.focus();
  }, [focusNonce]);
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid={testId}>
      <Input
        ref={input}
        wrapperClassName="min-w-0 flex-1 basis-[16rem]"
        className="h-9 rounded-lg px-3 text-small"
        placeholder={t("rc3_approve_reason_placeholder")}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        data-testid={`${testId}-reason`}
      />
      <Button
        variant="secondary"
        size="sm"
        disabled={busy || reason.trim().length < MIN_REASON}
        onClick={() => onApprove(reason.trim())}
        data-testid={`${testId}-button`}
      >
        <ShieldCheck aria-hidden />
        {t("rc3_approve_anyway")}
      </Button>
    </div>
  );
}
