'use client';

import { ArrowUpRight, Globe, LogOut, Menu as MenuIcon, X } from 'lucide-react';
import { AnimatePresence, LayoutGroup, motion, useMotionValueEvent, useScroll, useSpring } from 'motion/react';
import Image from 'next/image';
import { useEffect, useRef, useState } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import type { Language } from '@/components/Types';
import {
  Avatar,
  Button,
  DURATION,
  EASE_IN_OUT,
  EASE_OUT_EXPO,
  IconButton,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
  SPRING_SNAPPY,
  SegmentedControl,
  STAGGER,
  cn,
} from '@/ui';
import { NAV_LINKS } from '../data';
import { useGatedHref } from '../hooks/useGatedHref';
import type { PageT } from '../hooks/usePageLanguage';
import { TransitionLink } from '../motion/PageTransition';
import { useScrollSpy } from '../motion/Kit';

const SECTION_IDS = NAV_LINKS.map((l) => l.href.slice(1));
const COMPACT_AT = 56;

type Props = { t: PageT; language: Language; onLanguageChange: (language: Language) => void };

/**
 * Two states, one continuous motion:
 * - expanded (top of page): full-width, transparent, airy;
 * - compact (scrolled): a floating glass capsule that narrows, lowers and
 *   blurs what is behind it, with a scroll-progress hairline.
 * The active section is tracked by a sliding pill behind its nav link.
 */
export function StudioHeader({ t, language, onLanguageChange }: Props) {
  const { scrollY, scrollYProgress } = useScroll();
  const [compact, setCompact] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const active = useScrollSpy(SECTION_IDS);
  const progress = useSpring(scrollYProgress, { stiffness: 200, damping: 40, mass: 0.4 });

  useMotionValueEvent(scrollY, 'change', (y) => setCompact(y > COMPACT_AT));
  useEffect(() => setCompact(window.scrollY > COMPACT_AT), []);

  const state = compact ? 'compact' : 'expanded';

  return (
    <header className="pointer-events-none fixed inset-x-0 top-0 z-40 flex justify-center px-3 sm:px-4">
      <motion.div
        initial={false}
        animate={state}
        variants={{
          expanded: {
            maxWidth: 1360,
            marginTop: 0,
            height: 76,
            borderRadius: 0,
            paddingLeft: 12,
            paddingRight: 12,
            backgroundColor: 'rgba(19, 16, 28, 0)',
            borderColor: 'rgba(255, 255, 255, 0)',
            backdropFilter: 'blur(0px) saturate(100%)',
            boxShadow: '0 0 0 0 rgba(0, 0, 0, 0)',
          },
          compact: {
            maxWidth: 940,
            marginTop: 12,
            height: 56,
            borderRadius: 28,
            paddingLeft: 8,
            paddingRight: 8,
            backgroundColor: 'rgba(19, 16, 28, 0.72)',
            borderColor: 'rgba(255, 255, 255, 0.1)',
            backdropFilter: 'blur(18px) saturate(140%)',
            boxShadow: '0 18px 48px -18px rgba(0, 0, 0, 0.75)',
          },
        }}
        transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }}
        className="pointer-events-auto relative flex w-full items-center justify-between gap-3 border"
      >
        <TransitionLink
          href="/"
          className="flex shrink-0 items-center gap-2.5 rounded-full px-2 py-1.5 outline-none transition-opacity duration-200 hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70"
        >
          <motion.span animate={{ scale: compact ? 0.92 : 1 }} transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }} className="flex origin-left">
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
          </motion.span>
          <span className="hidden font-label text-[10px] uppercase tracking-[0.2em] text-brand-strong sm:inline">
            {t('mithril_home_studio_badge')}
          </span>
        </TransitionLink>

        <LayoutGroup id="landing-nav">
          <nav className="hidden items-center md:flex">
            {NAV_LINKS.map((link) => {
              const isActive = active === link.href.slice(1);
              return (
                <a
                  key={link.href}
                  href={link.href}
                  aria-current={isActive ? 'location' : undefined}
                  className={cn(
                    'relative rounded-full px-3.5 py-2 text-small font-medium outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                    isActive ? 'text-ink' : 'text-ink-muted hover:text-ink',
                  )}
                >
                  {isActive && (
                    <motion.span layoutId="nav-active" transition={SPRING_SNAPPY} className="absolute inset-0 rounded-full bg-white/[0.08]" aria-hidden />
                  )}
                  <span className="relative">{t(link.labelKey)}</span>
                </a>
              );
            })}
          </nav>
        </LayoutGroup>

        <div className="flex items-center gap-2">
          {/* On mobile the language switch lives in the menu; the bar keeps the account actions. */}
          <LanguageSwitch t={t} language={language} onLanguageChange={onLanguageChange} className="hidden md:inline-flex" />
          <AccountEntry t={t} />
          <IconButton
            label={menuOpen ? t('close') : t('mithril_home_menu_open')}
            size="icon-sm"
            variant="subtle"
            className="md:hidden"
            aria-expanded={menuOpen}
            aria-controls="landing-mobile-menu"
            onClick={() => setMenuOpen((v) => !v)}
          >
            {menuOpen ? <X /> : <MenuIcon />}
          </IconButton>
        </div>

        {/* Scroll progress hairline, only in the compact capsule */}
        <motion.span
          aria-hidden
          className="absolute inset-x-6 -bottom-px h-px origin-left bg-gradient-to-r from-brand-strong to-brand"
          style={{ scaleX: progress }}
          animate={{ opacity: compact ? 1 : 0 }}
          transition={{ duration: DURATION.base }}
        />
      </motion.div>

      <MobileMenu
        t={t}
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        language={language}
        onLanguageChange={onLanguageChange}
      />
    </header>
  );
}

/** EN | KO for the homepage's own language (usePageLanguage). */
function LanguageSwitch({
  t,
  language,
  onLanguageChange,
  className,
  size = 'sm',
}: Props & { className?: string; size?: 'sm' | 'md' }) {
  return (
    <SegmentedControl
      size={size}
      label={t('language')}
      value={language === 'en' ? 'en' : 'ko'}
      onChange={onLanguageChange}
      className={className}
      options={[
        { value: 'en', label: 'EN' },
        { value: 'ko', label: 'KO' },
      ]}
    />
  );
}

/**
 * The account avatar is dark glass with violet initials, so it never reads as a
 * second gradient button next to "Studio" (the one filled call to action).
 */
const ACCOUNT_AVATAR_CLASS = cn(
  'bg-none bg-[linear-gradient(145deg,rgb(var(--m-surface-raised)),rgb(var(--m-canvas)))]',
  'text-brand-strong ring-1 ring-brand-strong/35',
);

/**
 * Signed in: a "Studio" button (to /mithril) and the avatar, which opens the
 * account menu (who is signed in, sign out). Signed out: the sign-in button,
 * straight to the login page (see useGatedHref).
 */
function AccountEntry({ t }: { t: PageT }) {
  const { user, isAuthenticated, logout } = useMithrilAuth();
  const signInHref = useGatedHref('/mithril');
  if (isAuthenticated && user) {
    const name = user.displayName || user.email || '?';
    return (
      <>
        <Button asChild size="sm">
          <TransitionLink href="/mithril">
            {t('mithril_home_footer_studio')}
            <ArrowUpRight />
          </TransitionLink>
        </Button>
        <Menu modal={false}>
          <MenuTrigger
            aria-label={t('mithril_home_account_menu')}
            className={cn(
              'group relative rounded-full outline-none transition-[box-shadow,transform] duration-200 ease-out-expo active:scale-95',
              'shadow-[0_0_0_2px_rgb(255_255_255/0.08)] hover:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.45)]',
              'data-[state=open]:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.85),0_0_24px_-4px_rgb(var(--m-brand)/0.8)]',
              'focus-visible:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.85)]',
            )}
          >
            <Avatar name={name} size="md" className={ACCOUNT_AVATAR_CLASS} />
          </MenuTrigger>
          <MenuContent className="w-[280px]">
            {/* Who is signed in */}
            <div className="relative mb-1 overflow-hidden rounded-xl px-3 py-3">
              <span
                aria-hidden
                className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_120%_at_0%_0%,rgb(var(--m-brand)/0.22),transparent_60%)]"
              />
              <div className="relative flex items-center gap-3">
                <Avatar name={name} size="lg" className={ACCOUNT_AVATAR_CLASS} />
                <div className="min-w-0">
                  <p className="font-label text-[10px] uppercase tracking-[0.2em] text-brand-strong">{t('mithril_home_signed_in_as')}</p>
                  <p className="mt-0.5 truncate text-body font-semibold text-ink">{user.displayName || user.email}</p>
                  {user.displayName && user.email && <p className="truncate text-small text-ink-subtle">{user.email}</p>}
                </div>
              </div>
            </div>
            <MenuSeparator />
            <MenuItem tone="danger" icon={<LogOut />} onSelect={() => void logout()}>
              {t('logout')}
            </MenuItem>
          </MenuContent>
        </Menu>
      </>
    );
  }
  return (
    <Button asChild size="sm">
      <TransitionLink href={signInHref}>{t('mithril_home_nav_sign_in')}</TransitionLink>
    </Button>
  );
}

/**
 * Mobile menu: section links and the language switch. Studio / Sign in and the
 * avatar stay in the bar itself, so they are one tap away on every width.
 */
function MobileMenu({
  t,
  open,
  onClose,
  language,
  onLanguageChange,
}: {
  t: PageT;
  open: boolean;
  onClose: () => void;
  language: Language;
  onLanguageChange: (language: Language) => void;
}) {
  const firstLink = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    if (!open) return;
    firstLink.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            aria-hidden
            className="pointer-events-auto fixed inset-0 -z-10 bg-canvas/70 backdrop-blur-sm md:hidden"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1, transition: { duration: DURATION.base } }}
            exit={{ opacity: 0, transition: { duration: DURATION.fast } }}
            onClick={onClose}
          />
          <motion.nav
            id="landing-mobile-menu"
            className="pointer-events-auto absolute inset-x-3 top-[76px] overflow-hidden rounded-3xl border border-line-strong bg-surface-overlay/95 p-3 shadow-overlay backdrop-blur-xl md:hidden"
            initial={{ opacity: 0, y: -12, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1, transition: { duration: DURATION.slow, ease: EASE_OUT_EXPO } }}
            exit={{ opacity: 0, y: -8, scale: 0.98, transition: { duration: DURATION.fast, ease: EASE_IN_OUT } }}
          >
            <motion.ul initial="hidden" animate="visible" transition={{ staggerChildren: STAGGER * 0.6, delayChildren: 0.05 }}>
              {NAV_LINKS.map((link, i) => (
                <motion.li
                  key={link.href}
                  variants={{ hidden: { opacity: 0, x: -10 }, visible: { opacity: 1, x: 0, transition: { duration: DURATION.base, ease: EASE_OUT_EXPO } } }}
                >
                  <a
                    ref={i === 0 ? firstLink : undefined}
                    href={link.href}
                    onClick={onClose}
                    className="flex items-baseline gap-4 rounded-2xl px-4 py-3.5 outline-none transition-colors hover:bg-white/[0.05] focus-visible:ring-2 focus-visible:ring-brand-strong/70"
                  >
                    <span className="font-label text-[11px] text-brand-strong">0{i + 1}</span>
                    <span className="font-display text-title-lg text-ink">{t(link.labelKey)}</span>
                  </a>
                </motion.li>
              ))}
            </motion.ul>
            <div className="mt-2 flex items-center justify-between gap-4 border-t border-line px-4 pb-2 pt-4">
              <span className="flex items-center gap-2 text-small font-medium text-ink-muted">
                <Globe className="size-4 text-ink-subtle" aria-hidden />
                {t('language')}
              </span>
              <LanguageSwitch t={t} language={language} onLanguageChange={onLanguageChange} />
            </div>
          </motion.nav>
        </>
      )}
    </AnimatePresence>
  );
}
