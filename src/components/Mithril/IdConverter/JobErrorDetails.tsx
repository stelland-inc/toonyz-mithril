"use client";

import { useLanguage } from "@/contexts/LanguageContext";

/**
 * Diagnostics for a failed ID-converter job. Never rendered inline — #593 turned
 * conversion into a background process, so the user gets one generic message; a
 * provider or slot-validation string is noise to someone who never asked to see
 * chunking. This keeps the detail one click away for whoever debugs it.
 * An empty object means "failed, no detail available".
 */
export interface JobErrorDetail {
  message?: string;
  code?: string;
  stage?: string;
}

export const hasErrorDetail = (error?: JobErrorDetail | null): boolean =>
  !!error && (!!error.message || !!error.code || !!error.stage);

/**
 * Collapsed-by-default disclosure. Renders nothing when there is no detail, so
 * a bare failure keeps the clean generic surface.
 */
export function JobErrorDetails({ error }: { error?: JobErrorDetail | null }) {
  const { t } = useLanguage();

  if (!hasErrorDetail(error)) return null;

  const rows: Array<[string, string]> = [];
  if (error?.code) rows.push(["code", error.code]);
  if (error?.stage) rows.push(["stage", error.stage]);
  if (error?.message) rows.push(["message", error.message]);

  return (
    <details className="w-full max-w-xl text-left">
      <summary className="cursor-pointer text-xs text-gray-400 dark:text-gray-500 hover:text-gray-600 dark:hover:text-gray-300 select-none">
        {t("id_converter_error_details")}
      </summary>
      <div className="mt-2 p-3 rounded-lg bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 space-y-1">
        {rows.map(([label, value]) => (
          <div key={label} className="flex gap-2 text-xs font-mono">
            <span className="shrink-0 text-gray-400 dark:text-gray-500">{label}</span>
            <span className="text-gray-600 dark:text-gray-300 break-all select-all">{value}</span>
          </div>
        ))}
      </div>
    </details>
  );
}
