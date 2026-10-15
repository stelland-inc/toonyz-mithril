"use client";

import type { ReactNode } from "react";
import { motion } from "framer-motion";
import { useLanguage } from "@/contexts/LanguageContext";

// Modal shell shared by the quickstart story-settings and video-settings popups.
export default function SettingsDialog({
  title,
  subtitle,
  saving,
  error,
  onSubmit,
  onCancel,
  canSubmit = true,
  children,
}: {
  title: string;
  subtitle: string;
  saving: boolean;
  error: string | null;
  onSubmit: () => void;
  onCancel: () => void;
  /** False while a required field is still empty. */
  canSubmit?: boolean;
  children: ReactNode;
}) {
  const { t } = useLanguage();
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
      onClick={() => !saving && onCancel()}
    >
      <motion.div
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 16, scale: 0.98 }}
        transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-[600px] rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
      >
        <div className="px-6 pt-6 pb-5 border-b border-white/[0.08]">
          <h3 className="text-[18px] font-semibold text-white">{title}</h3>
          <p className="text-[13px] text-[#8A8480] mt-1">{subtitle}</p>
        </div>

        <div className="px-6 py-5 flex flex-col gap-5 max-h-[60vh] overflow-y-auto">
          {children}
          {error && <p className="text-[12px] text-red-400">{error}</p>}
        </div>

        <div className="px-6 pb-6 pt-1 flex items-center gap-3">
          <button
            onClick={onSubmit}
            disabled={saving || !canSubmit}
            className="flex-1 flex items-center justify-center gap-2 py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed text-white text-[14px] font-semibold transition-colors duration-150"
          >
            {saving ? t("mithril_home_quickstart_submitting") : t("mithril_home_quickstart_start")}
          </button>
          <button
            onClick={onCancel}
            disabled={saving}
            className="px-5 py-3 rounded-xl border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[14px] transition-colors duration-150 disabled:opacity-60"
          >
            {t("mithril_home_cancel")}
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
}
