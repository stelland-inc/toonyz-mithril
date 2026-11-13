'use client';

import { motion } from 'motion/react';
import { REVEAL_VIEWPORT, fadeUp, staggerContainer } from '@/ui';
import { AUDIENCES } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { MaskedLines, Eyebrow } from '../motion/Kit';

/**
 * SC.05 — The cast: who Mithril is for, as an editorial list. The rows are
 * content, not controls, so they have no hover behavior — they simply reveal
 * in sequence as the list scrolls in.
 */
export function CastSection({ t }: { t: PageT }) {
  return (
    <section id="for-who" className="scroll-mt-24 px-4 py-24 sm:px-8 md:py-36">
      <div className="mx-auto max-w-[1280px]">
        <Eyebrow>{t('mithril_home_forwho_eyebrow')}</Eyebrow>
        <MaskedLines
          className="mt-6 max-w-4xl font-display text-display-xl font-medium text-ink"
          lines={[t('mithril_home_forwho_heading_1'), t('mithril_home_forwho_heading_2')]}
        />

        <motion.ul
          className="mt-14 border-t border-line"
          initial="hidden"
          whileInView="visible"
          viewport={REVEAL_VIEWPORT}
          variants={staggerContainer()}
        >
          {AUDIENCES.map((audience, i) => (
            <motion.li
              key={audience.labelKey}
              variants={fadeUp}
              className="grid grid-cols-[3rem_1fr] gap-x-4 gap-y-3 border-b border-line py-8 md:grid-cols-[5rem_minmax(0,1fr)_minmax(0,1.1fr)] md:items-center md:py-10"
            >
              <span className="font-label text-[11px] tracking-[0.2em] text-brand-strong md:self-start md:pt-3">0{i + 1}</span>
              <h3 className="font-display text-display-lg font-medium text-ink">{t(audience.labelKey)}</h3>
              <p className="col-start-2 max-w-xl text-body-lg text-ink-muted md:col-start-3">{t(audience.descKey)}</p>
            </motion.li>
          ))}
        </motion.ul>
      </div>
    </section>
  );
}
