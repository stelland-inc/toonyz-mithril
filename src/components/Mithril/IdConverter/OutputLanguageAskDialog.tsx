"use client";

import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { OutputLanguage } from "@/lib/rc3/outputLanguage";

interface OutputLanguageAskDialogProps {
  open: boolean;
  /** Null when the dialog is closed without an answer. */
  onAnswer: (answer: OutputLanguage | null) => void;
}

/** Asked before the first analysis of an English story (#1122). Korean is preselected. */
export function OutputLanguageAskDialog({ open, onAnswer }: OutputLanguageAskDialogProps) {
  const { t } = useLanguage();
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onAnswer(null)}>
      <DialogContent size="sm" closeLabel={t("mithril_projects_close")} className="font-ui">
        <DialogTitle>{t("mithril_output_language_ask_title")}</DialogTitle>
        <DialogDescription>{t("mithril_output_language_ask_body")}</DialogDescription>
        <div className="mt-7 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button type="button" variant="secondary" onClick={() => onAnswer("en")}>
            {t("mithril_output_language_ask_en")}
          </Button>
          <Button type="button" autoFocus onClick={() => onAnswer("ko")}>
            {t("mithril_output_language_ask_ko")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
