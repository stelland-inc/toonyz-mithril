'use client';

import { ArrowRight } from 'lucide-react';
import Image from 'next/image';
import { Aurora, Button, Magnet, Reveal, Stagger, StaggerItem } from '@/ui';
import { CONTACT } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { Eyebrow, MaskedLines } from '../motion/Kit';
import { useGatedHref } from '../hooks/useGatedHref';
import { TransitionLink } from '../motion/PageTransition';
import { StudioConsole } from './StudioConsole';

/**
 * Closing call to action: the title and button beside the studio console
 * running the pipeline, then contact details set like credits.
 */
export function EndCredits({ t }: { t: PageT }) {
  const studioHref = useGatedHref('/mithril');
  return (
    <section id="contact" className="relative isolate scroll-mt-24 overflow-hidden pb-24 pt-28 md:pb-32 md:pt-40">
      <Aurora intensity="sm" className="-z-10" />
      <div
        aria-hidden
        className="pointer-events-none absolute left-1/2 top-0 -z-10 h-[80%] w-[120%] -translate-x-1/2 bg-[radial-gradient(ellipse_at_50%_0%,rgb(var(--m-brand)/0.24),transparent_62%)]"
      />

      <div className="mx-auto max-w-[1280px] px-4 sm:px-8">
        <div className="grid items-center gap-14 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:gap-16 xl:gap-24">
          <div className="flex flex-col items-center text-center lg:items-start lg:text-left">
            <Eyebrow>{t('mithril_home_final_cta_eyebrow')}</Eyebrow>
            <MaskedLines
              className="mt-6 font-display text-[clamp(3rem,7vw,6.5rem)] font-medium leading-[0.95] tracking-[-0.035em] text-ink"
              lines={[t('mithril_home_final_cta_heading_1'), t('mithril_home_final_cta_heading_2')]}
              lineClassName={(i) => (i === 1 ? 'm-italic text-brand-strong' : undefined)}
            />
            <Reveal delay={0.15}>
              <p className="mt-8 max-w-md text-body-lg text-ink-muted">{t('mithril_home_final_cta_desc')}</p>
              <div className="mt-10 flex justify-center lg:justify-start">
                <Magnet>
                  <Button asChild size="lg">
                    <TransitionLink href={studioHref}>
                      {t('mithril_home_cta_get_started')}
                      <ArrowRight />
                    </TransitionLink>
                  </Button>
                </Magnet>
              </div>
            </Reveal>
          </div>

          <Reveal delay={0.2} className="relative mx-auto w-full max-w-[460px] lg:mr-0">
            <div aria-hidden className="pointer-events-none absolute -inset-12 -z-10 bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.28),transparent)] blur-2xl" />
            <StudioConsole t={t} />
          </Reveal>
        </div>

        {/* Contact, set like credits */}
        <div className="mt-28 w-full border-t border-line pt-14 text-center">
          <Reveal>
            <p className="font-label text-[11px] uppercase tracking-[0.22em] text-ink-subtle">{t('mithril_home_contact_eyebrow')}</p>
            <h2 className="mt-3 font-display text-display-md font-medium text-ink">{t('mithril_home_contact_heading')}</h2>
          </Reveal>
          <Stagger className="mx-auto mt-10 grid max-w-4xl grid-cols-1 gap-10 sm:grid-cols-3">
            {CONTACT.map((item) => (
              <StaggerItem key={item.labelKey}>
                <p className="font-label text-[10px] uppercase tracking-[0.22em] text-brand-strong">{t(item.labelKey)}</p>
                <p className="mt-3 text-body text-ink-muted">
                  {item.href ? (
                    <a href={item.href} className="rounded-sm outline-none transition-colors duration-200 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70">
                      {item.value}
                    </a>
                  ) : (
                    item.value
                  )}
                </p>
              </StaggerItem>
            ))}
          </Stagger>
        </div>
      </div>
    </section>
  );
}

/** Site footer (a top-level landmark, outside the credits section). */
export function SiteFooter({ t }: { t: PageT }) {
  const studioHref = useGatedHref('/mithril');
  const projectsHref = useGatedHref('/projects');
  return (
    <footer className="border-t border-line px-4 py-10 sm:px-8">
      <div className="mx-auto flex max-w-[1280px] flex-col items-center justify-between gap-5 md:flex-row">
        <div className="flex items-center gap-2.5">
          <Image src="/favicon.png" alt="Rivell" width={20} height={20} className="rounded opacity-60" />
          <span className="font-label text-[11px] uppercase tracking-[0.2em] text-ink-subtle">Mithril Animation Studio</span>
        </div>
        <p className="text-small text-ink-subtle">{t('mithril_home_footer_copyright')}</p>
        <nav className="flex items-center gap-6 text-small">
          <TransitionLink href={studioHref} className="text-ink-subtle transition-colors duration-200 hover:text-ink">
            {t('mithril_home_footer_studio')}
          </TransitionLink>
          <TransitionLink href={projectsHref} className="text-ink-subtle transition-colors duration-200 hover:text-ink">
            {t('mithril_home_footer_projects')}
          </TransitionLink>
        </nav>
      </div>
    </footer>
  );
}
