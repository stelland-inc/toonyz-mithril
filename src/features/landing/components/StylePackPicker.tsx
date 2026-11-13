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
              'group relative aspect-[3/4] overflow-hidden rounded-2xl border text-left outline-none transition-[border-color,box-shadow,transform] duration-200 ease-out-expo',
              'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
              selected
                ? 'border-brand-strong ring-2 ring-brand-strong/70 shadow-glow'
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
                {/* Scrim strong enough for white text on bright posters. line-clamp sets its own
                    display, so the spans must not also get `block` (that breaks the clamp). */}
                <span className="absolute inset-0 bg-[linear-gradient(to_top,rgb(0_0_0/0.92)_0%,rgb(0_0_0/0.7)_32%,rgb(0_0_0/0.15)_62%,transparent_80%)]" />
                <span className="absolute inset-x-0 bottom-0 p-2.5">
                  <span className="line-clamp-1 text-[12px] font-semibold leading-tight text-white">{name}</span>
                  <span className="mt-1 line-clamp-2 text-[10.5px] leading-snug text-white/70">{description}</span>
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
