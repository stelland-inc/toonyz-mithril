'use client';

import { Check } from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import Image from 'next/image';
import { GUIDED_STYLES, type GuidedStyleId } from '@/components/Mithril/Studio/styleConfig';
import { DURATION, EASE_OUT_EXPO, SPRING_SNAPPY, cn } from '@/ui';
import type { PageT } from '../hooks/usePageLanguage';

/**
 * Visual style pack cards (3:4 posters). Selecting one is single-choice.
 *
 * Cards never change size: the selection is drawn by an overlay ring and a check
 * badge that fade/pop in on top, and the hover lift applies in both states so a
 * card does not drop when it is picked. The full description shows on hover or
 * keyboard focus inside the card (no native title tooltip).
 */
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
            aria-pressed={selected}
            onClick={() => onSelect(id)}
            className={cn(
              'group relative aspect-[3/4] overflow-hidden rounded-2xl border text-left outline-none',
              'transition-[border-color,transform,box-shadow] duration-300 ease-out-expo hover:-translate-y-0.5 motion-reduce:hover:translate-y-0',
              'focus-visible:ring-2 focus-visible:ring-brand-strong/70 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
              selected
                ? 'border-transparent shadow-[0_18px_40px_-18px_rgb(var(--m-brand)/0.9)]'
                : style.thumbnail
                  ? 'border-line-strong hover:border-white/30'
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
                  className="object-cover transition-transform duration-500 ease-out-expo group-hover:scale-[1.04]"
                />
                {/* Scrim strong enough for white text on bright posters; darker on hover so the
                    longer description stays readable. line-clamp sets its own display, so the
                    text spans must not also get `block` (that breaks the clamp). */}
                <span className="absolute inset-0 bg-[linear-gradient(to_top,rgb(0_0_0/0.92)_0%,rgb(0_0_0/0.7)_32%,rgb(0_0_0/0.15)_62%,transparent_80%)]" />
                <span className="absolute inset-0 bg-[linear-gradient(to_top,rgb(0_0_0/0.9)_0%,rgb(0_0_0/0.75)_55%,rgb(0_0_0/0.35)_100%)] opacity-0 transition-opacity duration-300 group-hover:opacity-100 group-focus-visible:opacity-100" />
                <span className="absolute inset-x-0 bottom-0 p-2.5">
                  <span className="line-clamp-1 text-[12px] font-semibold leading-tight text-white">{name}</span>
                  <span className="mt-1 line-clamp-2 text-[10.5px] leading-snug text-white/70 group-hover:line-clamp-6 group-focus-visible:line-clamp-6">
                    {description}
                  </span>
                </span>
              </>
            ) : (
              <span className="absolute inset-0 flex flex-col items-center justify-center gap-1 p-2.5 text-center">
                <span className="text-small font-semibold text-ink">{name}</span>
                <span className="line-clamp-3 text-[10px] text-ink-subtle">{description}</span>
              </span>
            )}

            <AnimatePresence initial={false}>
              {selected && (
                <motion.span
                  key="ring"
                  aria-hidden
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
                  className="pointer-events-none absolute inset-0 rounded-2xl shadow-[inset_0_0_0_2px_rgb(var(--m-brand-strong)),inset_0_0_0_3px_rgb(0_0_0/0.35),inset_0_-40px_60px_-30px_rgb(var(--m-brand)/0.55)]"
                />
              )}
              {selected && (
                <motion.span
                  key="check"
                  aria-hidden
                  initial={{ opacity: 0, scale: 0.4 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.4 }}
                  transition={SPRING_SNAPPY}
                  className="absolute right-2 top-2 flex size-6 items-center justify-center rounded-full bg-brand-gradient text-white shadow-[0_0_0_2px_rgb(0_0_0/0.35),0_6px_18px_-4px_rgb(var(--m-brand)/0.9)]"
                >
                  <Check size={13} strokeWidth={3} />
                </motion.span>
              )}
            </AnimatePresence>
          </button>
        );
      })}
    </div>
  );
}
