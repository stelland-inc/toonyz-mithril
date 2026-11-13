'use client';

import { ChevronDown, Gauge, Plus, Search, Shield, X } from 'lucide-react';
import { AnimatePresence, LayoutGroup, motion, useMotionValueEvent, useScroll } from 'motion/react';
import Image from 'next/image';
import Link from 'next/link';
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import type { Language } from '@/components/Types';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Translate } from '@/lib/i18n';
import { langPairList } from '@/utils/phrases';
import {
  Button,
  DURATION,
  EASE_OUT_EXPO,
  Menu,
  MenuCheckboxItem,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
  SPRING_SNAPPY,
  cn,
} from '@/ui';
import { AccountMenu } from './AccountMenu';
import { ExpertSwitch } from './ExpertSwitch';
import { useExpertMode, useMediaQuery } from './hooks';

/** Horizontal page gutter shared by the bar and the page sections under it. */
export const GUTTER = 'px-4 sm:px-8 lg:px-12';

export type SearchControl = {
  value: string;
  onChange: (value: string) => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

export type AppNav = {
  /** Accessible name of the nav (e.g. "Project type"). */
  label: string;
  items: { value: string; label: string }[];
  value: string;
  onChange: (value: string) => void;
};

type AppShellProps = {
  children: ReactNode;
  /** The page's New Project action, so it keeps the page's routing (category-aware on /projects). */
  onCreate: () => void;
  /**
   * Search over the page's own list. `open` is owned by the page: an open search is a mode
   * (the page shows its results / management view even before anything is typed).
   */
  search?: SearchControl;
  /** Browse sections shown in the bar (on /projects: the project types). */
  nav?: AppNav;
};

/**
 * Signed-in frame in the style of a streaming catalogue: one top bar (logo, the
 * page's sections, search that opens in place, New Project, the account menu)
 * over full-width content. Usage, Admin, Expert mode and language live in the
 * account menu. Presentation only — every control calls what the old header did.
 */
export function AppShell({ children, onCreate, search, nav }: AppShellProps) {
  const { t, language } = useLanguage();
  const uiLanguage = language === 'en' ? 'en' : 'ko';

  // Same title the studio header sets outside /mithril.
  useEffect(() => {
    document.title = 'Mithril';
  }, []);

  return (
    <div lang={uiLanguage} className="relative min-h-[100svh] bg-canvas font-ui text-ink selection:bg-brand/40 selection:text-white">
      <a
        href="#main"
        className="sr-only z-[100] rounded-full bg-brand px-4 py-2 text-small font-semibold text-white focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        {t('mithril_app_skip_to_content')}
      </a>

      {/* Violet light washing down from the top, like a marquee glow */}
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-[720px] overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(90%_70%_at_50%_-10%,rgb(var(--m-brand-deep)/0.32),transparent_70%)]" />
        <div className="absolute -left-40 top-10 size-[560px] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.14),transparent)] blur-2xl" />
      </div>

      <TopBar t={t} search={search} nav={nav} onCreate={onCreate} />

      <main id="main" tabIndex={-1} className="relative pb-24 outline-none">
        {children}
      </main>
    </div>
  );
}

/* ───────────────────────────── Top bar ───────────────────────────── */

function TopBar({ t, search, nav, onCreate }: { t: Translate; search?: SearchControl; nav?: AppNav; onCreate: () => void }) {
  const { language, setLanguageOverride } = useLanguage();
  const { isAdmin } = useMithrilAuth();
  const { expert, setExpert } = useExpertMode();
  const wide = useMediaQuery('(min-width: 1536px)');
  const uiLanguage = language === 'en' ? 'en' : 'ko';
  const setLanguage = (next: string) => setLanguageOverride(next as Language);

  // Clear over the page glow at the top, solid once the page scrolls under it.
  const { scrollY } = useScroll();
  const [scrolled, setScrolled] = useState(false);
  useMotionValueEvent(scrollY, 'change', (y) => setScrolled(y > 8));

  return (
    <header
      className={cn(
        'sticky top-0 z-30 transition-[background-color,border-color] duration-300',
        scrolled ? 'border-b border-line bg-canvas/85 backdrop-blur-xl' : 'border-b border-transparent bg-transparent',
      )}
    >
      <div className={cn('flex h-16 items-center gap-3 sm:gap-4 xl:gap-8', GUTTER)}>
        <Link href="/" aria-label={t('mithril_app_home')} className="shrink-0 rounded-md outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto sm:h-[18px]" priority />
        </Link>

        {nav && (
          <>
            <BarNav nav={nav} className="hidden xl:flex" />
            <BrowseMenu nav={nav} t={t} className="xl:hidden" />
          </>
        )}

        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          {search && <SearchBox t={t} {...search} />}
          <Button size="sm" onClick={onCreate} className="group h-9 shrink-0 whitespace-nowrap px-3 shadow-glow sm:px-4">
            <Plus className="transition-transform duration-300 ease-out-expo group-hover:rotate-90" />
            {/* Label stays English everywhere (product request); on phones it is the icon's name. */}
            <span className="sr-only sm:not-sr-only">New Project</span>
          </Button>
          <ExpertSwitch checked={expert} onChange={setExpert} label={t('mithril_app_expert_mode')} className="hidden shrink-0 whitespace-nowrap 2xl:inline-flex" />
          <AccountMenu labels={{ menu: t('mithril_home_account_menu'), signedInAs: t('mithril_home_signed_in_as'), logout: t('logout') }}>
            <MenuItem asChild>
              <Link href="/mithril/credits">
                <Gauge />
                {t('mithril_app_nav_usage')}
              </Link>
            </MenuItem>
            {isAdmin && (
              <MenuItem asChild>
                <Link href="/mithril/admin">
                  <Shield />
                  {t('mithril_app_nav_admin')}
                </Link>
              </MenuItem>
            )}
            <MenuSeparator />
            {!wide && (
              <MenuCheckboxItem checked={expert} onCheckedChange={setExpert} onSelect={(e) => e.preventDefault()}>
                <span className="block text-ink">{t('mithril_app_expert_mode')}</span>
                <span className="block text-small text-ink-subtle">{t('mithril_app_expert_mode_hint')}</span>
              </MenuCheckboxItem>
            )}
            <MenuLabel>{t('language')}</MenuLabel>
            <MenuRadioGroup value={uiLanguage} onValueChange={setLanguage}>
              {langPairList.map((pair) => (
                <MenuRadioItem key={pair.code} value={pair.code} onSelect={(e) => e.preventDefault()}>
                  {pair.name}
                </MenuRadioItem>
              ))}
            </MenuRadioGroup>
          </AccountMenu>
        </div>
      </div>
    </header>
  );
}

/** Section links in the bar; the current one sits on a soft pill that slides between them. */
function BarNav({ nav, className }: { nav: AppNav; className?: string }) {
  const id = useId();
  return (
    <nav aria-label={nav.label} className={cn('min-w-0', className)}>
      <LayoutGroup id={id}>
        <ul className="flex items-center gap-1">
          {nav.items.map((item) => {
            const active = item.value === nav.value;
            return (
              <li key={item.value}>
                <button
                  type="button"
                  aria-pressed={active}
                  onClick={() => nav.onChange(item.value)}
                  className={cn(
                    'relative h-8 whitespace-nowrap rounded-full px-3 text-small font-medium outline-none transition-colors duration-200',
                    'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                    active ? 'text-ink' : 'text-ink-muted hover:text-ink',
                  )}
                >
                  {active && <motion.span layoutId="bar-nav-active" transition={SPRING_SNAPPY} aria-hidden className="absolute inset-0 rounded-full bg-white/[0.1]" />}
                  <span className="relative">{item.label}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </LayoutGroup>
    </nav>
  );
}

/** Below 1280px the sections collapse into one "Browse" menu showing the current one. */
function BrowseMenu({ nav, t, className }: { nav: AppNav; t: Translate; className?: string }) {
  const current = nav.items.find((item) => item.value === nav.value);
  return (
    <Menu modal={false}>
      <MenuTrigger
        aria-label={`${t('mithril_projects_browse')}: ${current?.label ?? ''}`}
        className={cn(
          'group flex h-9 min-w-0 max-w-[10rem] shrink-0 items-center gap-1.5 rounded-full px-2.5 text-small font-semibold text-ink outline-none transition-colors hover:bg-white/[0.06] focus-visible:ring-2 focus-visible:ring-brand-strong/70',
          className,
        )}
      >
        <span className="truncate">{current?.label ?? t('mithril_projects_browse')}</span>
        <ChevronDown className="size-4 shrink-0 opacity-70 transition-transform duration-200 group-data-[state=open]:rotate-180" aria-hidden />
      </MenuTrigger>
      <MenuContent align="start" className="w-60">
        <MenuLabel>{t('mithril_projects_browse')}</MenuLabel>
        <MenuRadioGroup value={nav.value} onValueChange={nav.onChange}>
          {nav.items.map((item) => (
            <MenuRadioItem key={item.value} value={item.value}>
              {item.label}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  );
}

/**
 * Search that opens in place from its icon. Opening it switches the page into its search
 * mode (open is controlled by the page); ✕ or Escape clears it and leaves that mode, and
 * "/" opens it from anywhere outside a text field.
 */
function SearchBox({ t, value, onChange, open, onOpenChange }: { t: Translate } & SearchControl) {
  const inputRef = useRef<HTMLInputElement>(null);
  const focusOnOpen = useRef(false);
  const id = useId();

  const openAndFocus = () => {
    focusOnOpen.current = true;
    if (open) inputRef.current?.focus();
    else onOpenChange(true);
  };

  // Focus only when the person opened it (not when the page starts with ?q=).
  useEffect(() => {
    if (open && focusOnOpen.current) {
      focusOnOpen.current = false;
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      event.preventDefault();
      openAndFocus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const close = () => {
    onChange('');
    onOpenChange(false);
  };

  return (
    <div role="search" className="relative flex items-center">
      <AnimatePresence initial={false} mode="popLayout">
        {open ? (
          <motion.div
            key="field"
            initial={{ opacity: 0, scaleX: 0.6 }}
            animate={{ opacity: 1, scaleX: 1 }}
            exit={{ opacity: 0, scaleX: 0.6 }}
            transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
            style={{ originX: 1 }}
            // Phones: the open field covers the bar; from sm up it sits in the bar.
            className="relative flex items-center max-sm:fixed max-sm:inset-x-3 max-sm:top-3 max-sm:z-40 sm:w-64 2xl:w-80"
          >
            <label htmlFor={id} className="sr-only">
              {t('mithril_app_search_label')}
            </label>
            {/* z-10: the input's backdrop blur paints it above earlier positioned siblings */}
            <Search className="pointer-events-none absolute left-3 z-10 size-4 text-brand-strong" aria-hidden />
            <input
              ref={inputRef}
              id={id}
              type="search"
              value={value}
              onChange={(e) => onChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') {
                  e.preventDefault();
                  close();
                }
              }}
              placeholder={t('mithril_app_search_placeholder')}
              autoComplete="off"
              className={cn(
                'h-10 w-full rounded-full border border-brand-strong/40 bg-canvas/70 pl-9 pr-10 text-small text-ink placeholder:text-ink-subtle backdrop-blur-md max-sm:bg-surface-overlay/95 max-sm:shadow-overlay',
                'shadow-[0_0_0_4px_rgb(var(--m-brand)/0.1)] outline-none transition-[border-color,box-shadow] duration-200 focus:border-brand-strong/70 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.18)] focus:ring-0',
                '[&::-webkit-search-cancel-button]:appearance-none',
              )}
            />
            <button
              type="button"
              aria-label={t('mithril_projects_search_close')}
              title={t('mithril_projects_search_close')}
              onClick={close}
              className="absolute right-1.5 z-10 flex size-7 items-center justify-center rounded-full text-ink-muted outline-none transition-colors hover:bg-white/[0.08] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
            >
              <X className="size-4" aria-hidden />
            </button>
          </motion.div>
        ) : (
          <motion.button
            key="icon"
            type="button"
            aria-label={t('mithril_app_search_open')}
            title={t('mithril_app_search_open')}
            onClick={openAndFocus}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="flex size-10 items-center justify-center rounded-full text-ink outline-none transition-colors hover:bg-white/[0.08] focus-visible:ring-2 focus-visible:ring-brand-strong/70"
          >
            <Search className="size-5" aria-hidden />
          </motion.button>
        )}
      </AnimatePresence>
    </div>
  );
}
