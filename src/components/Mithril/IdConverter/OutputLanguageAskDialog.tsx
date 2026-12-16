"use client";

import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { OutputLanguage } from "@/lib/rc3/outputLanguage";

interface OutputLanguageAskDialogProps {
  open: boolean;
  /** The project's stored language, when the story disagrees with it (#1148). Null when none is stored (#1122). */
  stored?: OutputLanguage | null;
  /** Null when the dialog is closed without an answer. */
  onAnswer: (answer: OutputLanguage | null) => void;
}

const COPY = {
  unset: {
    title: "mithril_output_language_ask_title",
    body: "mithril_output_language_ask_body",
    ko: "mithril_output_language_ask_ko",
    en: "mithril_output_language_ask_en",
  },
  ko: {
    title: "mithril_output_language_mismatch_ko_title",
    body: "mithril_output_language_mismatch_ko_body",
    ko: "mithril_output_language_keep_ko",
    en: "mithril_output_language_switch_en",
  },
  en: {
    title: "mithril_output_language_mismatch_en_title",
    body: "mithril_output_language_mismatch_en_body",
    ko: "mithril_output_language_switch_ko",
    en: "mithril_output_language_keep_en",
  },
} as const;

/**
 * Asked before an analysis: of an English story when no language is stored (#1122), or of a story that disagrees with
 * the stored one (#1148). The stored language is preselected, Korean when there is none.
 */
export function OutputLanguageAskDialog({ open, stored = null, onAnswer }: OutputLanguageAskDialogProps) {
  const { t } = useLanguage();
  const copy = COPY[stored ?? "unset"];
  const preselected = stored ?? "ko";
  const other = preselected === "ko" ? "en" : "ko";
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onAnswer(null)}>
      <DialogContent size="sm" closeLabel={t("mithril_projects_close")} className="font-ui">
        <DialogTitle>{t(copy.title)}</DialogTitle>
        <DialogDescription>{t(copy.body)}</DialogDescription>
        <div className="mt-7 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button type="button" variant="secondary" onClick={() => onAnswer(other)}>
            {t(copy[other])}
          </Button>
          <Button type="button" autoFocus onClick={() => onAnswer(preselected)}>
            {t(copy[preselected])}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
