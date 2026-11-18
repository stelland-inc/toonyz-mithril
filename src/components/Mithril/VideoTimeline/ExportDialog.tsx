"use client";

import { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import {
  DEFAULT_EXPORT_OPTIONS,
  EXPORT_ASPECTS,
  EXPORT_FORMATS,
  EXPORT_RESOLUTIONS,
  type ExportOptions,
} from "@/utils/video/exportSpec";

interface ExportDialogProps {
  open: boolean;
  isExporting: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: (options: ExportOptions) => void;
}

function OptionGroup<T extends string | number>({
  label,
  values,
  value,
  onChange,
  render,
  disabled,
}: {
  label: string;
  values: readonly T[];
  value: T;
  onChange: (v: T) => void;
  render: (v: T) => string;
  disabled: boolean;
}) {
  return (
    <div>
      <p className="mb-2 text-xs font-medium text-white/60">{label}</p>
      <div role="radiogroup" aria-label={label} className="flex gap-1 rounded-lg border border-white/10 p-1">
        {values.map((v) => (
          <button
            key={String(v)}
            type="button"
            role="radio"
            aria-checked={value === v}
            disabled={disabled}
            onClick={() => onChange(v)}
            className={`flex-1 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:opacity-60 ${
              value === v ? "bg-brand text-white" : "text-white/60 hover:bg-white/10 hover:text-white"
            }`}
          >
            {render(v)}
          </button>
        ))}
      </div>
    </div>
  );
}

export default function ExportDialog({ open, isExporting, onOpenChange, onConfirm }: ExportDialogProps) {
  const { t } = useLanguage();
  const [options, setOptions] = useState<ExportOptions>(DEFAULT_EXPORT_OPTIONS);
  const set = <K extends keyof ExportOptions>(key: K, v: ExportOptions[K]) => setOptions((o) => ({ ...o, [key]: v }));

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!isExporting) onOpenChange(next); }}>
      <DialogContent showCloseButton={!isExporting} className="max-w-md rounded-3xl border-line bg-surface-overlay text-ink">
        <DialogHeader>
          <DialogTitle>{t("timeline_export_dialog_title")}</DialogTitle>
          <DialogDescription className="text-white/50">{t("timeline_export_dialog_desc")}</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          <OptionGroup
            label={t("timeline_export_format")}
            values={EXPORT_FORMATS}
            value={options.format}
            onChange={(v) => set("format", v)}
            render={(v) => v.toUpperCase()}
            disabled={isExporting}
          />
          <OptionGroup
            label={t("timeline_export_aspect")}
            values={EXPORT_ASPECTS}
            value={options.aspect}
            onChange={(v) => set("aspect", v)}
            render={(v) => v}
            disabled={isExporting}
          />
          <OptionGroup
            label={t("timeline_export_resolution")}
            values={EXPORT_RESOLUTIONS}
            value={options.resolution}
            onChange={(v) => set("resolution", v)}
            render={(v) => `${v}p`}
            disabled={isExporting}
          />
          {options.format === "mov" && (
            <p className="text-xs text-white/40">{t("timeline_export_mov_hint")}</p>
          )}
        </div>

        <Button
          onClick={() => onConfirm(options)}
          disabled={isExporting}
          className="mt-2 rounded-xl bg-brand text-white hover:bg-brand-hover"
        >
          {isExporting ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
          {isExporting ? t("timeline_exporting") : t("timeline_export_start")}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
