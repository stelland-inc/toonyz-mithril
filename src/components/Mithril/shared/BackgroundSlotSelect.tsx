"use client";

import { useMemo, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import { useLanguage } from "@/contexts/LanguageContext";
import { getBackgroundSlotNumber } from "./backgroundResolution";

// Same order the asset panels use to turn an angle name into the "-N" half of a slot.
const BACKGROUND_ANGLES = [
  "Front View",
  "Worm View",
  "Character A View",
  "Character B View",
  "Rear View",
  "Bird's Eye View",
  "Over-Shoulder A",
  "Over-Shoulder B",
  "Floor Close-up",
];

interface BackgroundLike {
  id: string;
  name: string;
  locationNumber?: string;
  angles: { angle: string; imageRef: string }[];
}

export interface BackgroundSlotOption {
  /** "<locationNumber>-<angleIndex>" — the format a frame's backgroundId uses. */
  value: string;
  name: string;
  imageRef: string;
}

/** Generated backgrounds (those with an image) flattened into selectable slots. */
export function buildBackgroundSlotOptions(backgrounds: BackgroundLike[]): BackgroundSlotOption[] {
  const sorted = [...backgrounds].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const seen = new Set<string>();
  const options: BackgroundSlotOption[] = [];
  sorted.forEach((bg, bgSortedIndex) => {
    const slotNumber = getBackgroundSlotNumber(bg, bgSortedIndex);
    (bg.angles || []).forEach((angle, i) => {
      if (!angle.imageRef) return;
      const std = BACKGROUND_ANGLES.indexOf(angle.angle);
      const value = `${slotNumber}-${std >= 0 ? std + 1 : i + 1}`;
      if (seen.has(value)) return;
      seen.add(value);
      options.push({ value, name: bg.name, imageRef: angle.imageRef });
    });
  });
  return options;
}

interface Props {
  backgrounds: BackgroundLike[];
  value: string;
  onChange: (value: string) => void;
  className?: string;
  /** Classes for the trigger (width). */
  triggerClassName?: string;
}

export default function BackgroundSlotSelect({ backgrounds, value, onChange, className, triggerClassName }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const options = useMemo(() => buildBackgroundSlotOptions(backgrounds), [backgrounds]);
  const selected = options.find((o) => o.value === value);

  const pick = (v: string) => {
    onChange(v);
    setOpen(false);
  };

  return (
    <div className={className}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            title={t("imagegen_bulk_bg_select_placeholder")}
            className={`flex items-center gap-1.5 h-7 px-1.5 text-xs bg-slate-900/80 border border-slate-700 rounded-md outline-none text-slate-200 focus:border-[#619CD1] transition-colors ${triggerClassName ?? "w-40"}`}
          >
            {selected ? (
              <>
                <img src={selected.imageRef} alt="" className="w-6 h-4 rounded-sm object-cover shrink-0" />
                <span className="truncate">{selected.name}</span>
                <span className="text-slate-500 shrink-0">{selected.value}</span>
              </>
            ) : (
              <span className="truncate text-slate-500">{t("imagegen_bulk_bg_select_placeholder")}</span>
            )}
            <ChevronDown className="w-3 h-3 ml-auto shrink-0 text-slate-500" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="w-64 max-h-72 overflow-y-auto p-1 bg-[#14141A] border-white/10 text-xs text-slate-200"
        >
          <button
            type="button"
            onClick={() => pick("")}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left text-xs text-slate-400 hover:bg-white/5"
          >
            <span className="flex-1">{t("imagegen_bulk_bg_none")}</span>
            {!value && <Check className="w-3 h-3 text-[#619CD1]" />}
          </button>
          {options.length === 0 ? (
            <p className="px-2 py-3 text-xs text-slate-500 text-center">{t("imagegen_bulk_bg_empty")}</p>
          ) : (
            options.map((o) => (
              <button
                key={o.value}
                type="button"
                onClick={() => pick(o.value)}
                className={`w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left text-xs hover:bg-white/5 ${
                  o.value === value ? "bg-white/5" : ""
                }`}
              >
                <img src={o.imageRef} alt="" className="w-10 h-6 rounded-sm object-cover shrink-0 bg-black/40" />
                <span className="flex-1 min-w-0 truncate">{o.name}</span>
                <span className="text-slate-500 shrink-0">{o.value}</span>
                {o.value === value && <Check className="w-3 h-3 text-[#619CD1] shrink-0" />}
              </button>
            ))
          )}
        </PopoverContent>
      </Popover>
    </div>
  );
}
