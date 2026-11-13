'use client';

import { useGSAP } from '@gsap/react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { motion } from 'motion/react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { DURATION, EASE_OUT_EXPO, REVEAL_VIEWPORT, STAGGER, cn } from '@/ui';

gsap.registerPlugin(ScrollTrigger, useGSAP);

/** Small uppercase label above a section heading. */
export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn('font-label text-[11px] uppercase tracking-[0.22em] text-brand-strong', className)}>{children}</p>;
}

/**
 * Headline whose lines slide up from behind a mask when scrolled into view —
 * the single reveal used for every section heading.
 */
export function MaskedLines({
  lines,
  as: Tag = 'h2',
  className,
  lineClassName,
  delay = 0,
  immediate = false,
}: {
  lines: ReactNode[];
  as?: 'h1' | 'h2' | 'h3' | 'p';
  className?: string;
  lineClassName?: (index: number) => string | undefined;
  delay?: number;
  /** Animate on mount instead of on scroll (hero). */
  immediate?: boolean;
}) {
  const trigger = immediate ? { animate: 'visible' } : { whileInView: 'visible', viewport: REVEAL_VIEWPORT };
  return (
    <Tag className={className}>
      <motion.span className="block" initial="hidden" {...trigger} transition={{ staggerChildren: STAGGER * 1.5, delayChildren: delay }}>
        {lines.map((line, i) => (
          <span key={i} className="-mx-[0.08em] -mb-[0.1em] block overflow-hidden px-[0.08em] pb-[0.1em]">
            <motion.span
              className={cn('block', lineClassName?.(i))}
              variants={{
                hidden: { y: '108%' },
                visible: { y: '0%', transition: { duration: DURATION.cinematic, ease: EASE_OUT_EXPO } },
              }}
            >
              {line}
            </motion.span>
          </span>
        ))}
      </motion.span>
    </Tag>
  );
}

/**
 * Statement whose words light up one by one as it scrolls through the
 * viewport (GSAP, scrubbed). Static and fully lit under reduced motion.
 */
export function ScrollWords({ text, className }: { text: string; className?: string }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add('(prefers-reduced-motion: no-preference)', () => {
        gsap.fromTo(
          '[data-word]',
          { opacity: 0.14 },
          {
            opacity: 1,
            ease: 'none',
            stagger: 0.12,
            scrollTrigger: { trigger: ref.current, start: 'top 82%', end: 'bottom 45%', scrub: 0.5 },
          },
        );
      });
      return () => mm.revert();
    },
    { scope: ref, dependencies: [text] },
  );
  return (
    <p ref={ref} className={className}>
      {text.split(' ').map((word, i) => (
        <span key={`${word}-${i}`} data-word className="inline-block">
          {word}
          {' '}
        </span>
      ))}
    </p>
  );
}

/** Static film grain over the page (texture, not motion). */
export function Grain() {
  return (
    <div
      aria-hidden
      className="pointer-events-none fixed inset-0 z-30 opacity-[0.045] mix-blend-overlay"
      style={{
        backgroundImage:
          "url(\"data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='3' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")",
      }}
    />
  );
}

/**
 * Which of the given section ids spans the middle of the viewport (null when
 * none does, e.g. over the hero or the closing credits). Measured once per
 * frame while scrolling, so jumps and pinned sections stay correct.
 */
export function useScrollSpy(ids: readonly string[]) {
  const [active, setActive] = useState<string | null>(null);
  useEffect(() => {
    let raf = 0;
    const measure = () => {
      raf = 0;
      const mid = window.innerHeight / 2;
      let next: string | null = null;
      for (const id of ids) {
        const rect = document.getElementById(id)?.getBoundingClientRect();
        if (rect && rect.top <= mid && rect.bottom > mid) next = id;
      }
      setActive(next);
    };
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, [ids]);
  return active;
}

/** True while the element is on screen — used to pause loops that are not visible. */
export function useOnScreen<T extends Element>(margin = '0px') {
  const ref = useRef<T>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: margin });
    observer.observe(el);
    return () => observer.disconnect();
  }, [margin]);
  return [ref, visible] as const;
}
