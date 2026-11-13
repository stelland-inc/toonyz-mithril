'use client';

import { Check } from 'lucide-react';
import Image from 'next/image';
import { GUIDED_STYLES, type GuidedStyleId } from '@/components/Mithril/Studio/styleConfig';
import { cn } from '@/ui';
import type { PageT } from '../hooks/usePageLanguage';

/** Visual style pack cards (3:4 posters). Selecting one is single-choice. */
export function StylePackPicker({
  t,
  options,
  selectedId,
  onSelect,
  label,
}: {
  t: PageT;
  options: GuidedStyleId[];
  selectedId: GuidedStyleId | undefined;
  onSelect: (id: GuidedStyleId) => void;
  label: string;
}) {
  return (
    <div role="group" aria-label={label} className="grid grid-cols-3 gap-2.5 sm:grid-cols-4">
      {options.map((id) => {
        const style = GUIDED_STYLES[id];
        const name = style.labelKey ? t(style.labelKey) : style.label;
        const description = style.descriptionKey ? t(style.descriptionKey) : style.description;
        const selected = selectedId === id;
        return (
          <button
            key={id}
            type="button"
            title={description}
            aria-pressed={selected}
            onClick={() => onSelect(id)}
            className={cn(
              'group relative aspect-[3/4] overflow-hidden rounded-xl border text-left outline-none transition-[border-color,box-shadow,transform] duration-200 ease-out-expo',
              'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
              selected
                ? 'border-brand-strong ring-1 ring-brand-strong shadow-glow'
                : style.thumbnail
                  ? 'border-line-strong hover:-translate-y-0.5 hover:border-white/30 motion-reduce:hover:translate-y-0'
                  : 'border-dashed border-line-strong bg-white/[0.02] hover:border-white/30',
            )}
          >
            {style.thumbnail ? (
              <>
                <Image
                  src={style.thumbnail}
                  alt=""
                  fill
                  sizes="(min-width: 640px) 160px, 30vw"
                  className="object-cover transition-transform duration-300 group-hover:scale-[1.04]"
                />
                <span className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/5 to-transparent" />
                <span className="absolute inset-x-0 bottom-0 p-2">
                  <span className="line-clamp-1 block text-[11px] font-semibold text-white">{name}</span>
                  <span className="mt-0.5 line-clamp-2 block text-[10px] leading-snug text-white/65">{description}</span>
                </span>
              </>
            ) : (
              <span className="absolute inset-0 flex flex-col items-center justify-center gap-1 p-2.5 text-center">
                <span className="text-small font-semibold text-ink">{name}</span>
                <span className="line-clamp-3 text-[10px] text-ink-subtle">{description}</span>
              </span>
            )}
            {selected && (
              <span className="absolute right-1.5 top-1.5 flex size-5 items-center justify-center rounded-full bg-brand text-white shadow-card" aria-hidden>
                <Check size={12} strokeWidth={3} />
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
