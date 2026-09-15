"use client";

import Image from "next/image";
import { Check } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { GUIDED_STYLES, type GuidedStyleId } from "./styleConfig";

/**
 * Shared "Visual Style Pack" picker grid — used by every quick-start settings
 * surface (homepage popup, QuickstartChatBox, CreateProjectPage) so the card
 * look/behavior only needs to change in one place. 3:4 cards so a pack's
 * thumbnail (public/images/style-packs/) reads as a small poster rather than
 * a landscape thumbnail; packs without art yet fall back to a label-only
 * dashed placeholder box.
 */
export default function VisualStylePackGrid({
  options,
  selectedId,
  onSelect,
  className,
}: {
  options: GuidedStyleId[];
  selectedId: GuidedStyleId | undefined;
  onSelect: (id: GuidedStyleId) => void;
  className?: string;
}) {
  const { t } = useLanguage();
  return (
    <div className={`grid grid-cols-3 gap-2.5 ${className ?? ""}`}>
      {options.map((id) => {
        const style = GUIDED_STYLES[id];
        const label = style.labelKey ? t(style.labelKey) : style.label;
        const description = style.descriptionKey ? t(style.descriptionKey) : style.description;
        const selected = selectedId === id;
        return (
          <button
            key={id}
            type="button"
            onClick={() => onSelect(id)}
            title={description}
            aria-pressed={selected}
            className={`group relative aspect-[3/4] overflow-hidden rounded-xl border text-left transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#619CD1] focus-visible:ring-offset-2 focus-visible:ring-offset-[#0E0E0E] ${
              selected
                ? "border-[#619CD1] ring-1 ring-[#619CD1]"
                : style.thumbnail
                  ? "border-white/[0.14] hover:border-white/30 hover:-translate-y-0.5 hover:shadow-[0_8px_24px_rgba(0,0,0,0.35)]"
                  : "border-white/[0.14] border-dashed bg-white/[0.02] hover:border-white/30"
            }`}
          >
            {style.thumbnail ? (
              <>
                <Image
                  src={style.thumbnail}
                  alt={label}
                  fill
                  unoptimized
                  className="object-cover transition-transform duration-300 group-hover:scale-[1.04]"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/5 to-transparent" />
                <div className="absolute inset-x-0 bottom-0 p-2">
                  <p className="text-[11px] font-semibold text-white leading-snug line-clamp-1">{label}</p>
                  <p className="text-[9.5px] text-white/60 leading-snug line-clamp-2 mt-0.5">{description}</p>
                </div>
              </>
            ) : (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 p-2.5 text-center">
                <span className="text-[12px] font-semibold text-white/80 leading-snug">{label}</span>
                <span className="text-[10px] text-white/35 leading-snug line-clamp-3">{description}</span>
              </div>
            )}
            {selected && (
              <span className="absolute top-1.5 right-1.5 flex size-5 items-center justify-center rounded-full bg-[#619CD1] text-white shadow-[0_2px_6px_rgba(0,0,0,0.4)]">
                <Check size={12} strokeWidth={3} />
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
