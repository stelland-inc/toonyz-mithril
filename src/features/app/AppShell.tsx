'use client';

import { FolderKanban, Gauge, Plus, Search, Shield, Sparkles, X, type LucideIcon } from 'lucide-react';
import { AnimatePresence, LayoutGroup, motion } from 'motion/react';
import Image from 'next/image';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import type { Language } from '@/components/Types';
import { useLanguage } from '@/contexts/LanguageContext';
import { langPairList } from '@/utils/phrases';
import type { Translate, TranslationKey } from '@/lib/i18n';
import {
  Button,
  DURATION,
  EASE_OUT_EXPO,
  IconButton,
  MenuCheckboxItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  SPRING_SNAPPY,
  SegmentedControl,
  cn,
} from '@/ui';
import { AccountMenu } from './AccountMenu';
import { useExpertMode, useMediaQuery } from './hooks';

const SIDEBAR_WIDTH = 'lg:pl-[256px]';
const PROMO_ART = '/samples/thumbnails/리더-읽는 자.webp';

type NavItem = {
  id: 'projects' | 'create' | 'usage' | 'admin';
  labelKey: TranslationKey;
  icon: LucideIcon;
  /** Destination; `create` has none and runs the page's own New Project action. */
  href?: string;
  adminOnly?: boolean;
};

/** Only destinations that exist today (see docs/redesign/projects-studio-redesign.md §3.2). */
const NAV: NavItem[] = [
  { id: 'projects', labelKey: 'mithril_app_nav_projects', icon: FolderKanban, href: '/projects' },
  { id: 'create', labelKey: 'mithril_app_nav_create', icon: Sparkles },
  { id: 'usage', labelKey: 'mithril_app_nav_usage', icon: Gauge, href: '/mithril/credits' },
  { id: 'admin', labelKey: 'mithril_app_nav_admin', icon: Shield, href: '/mithril/admin', adminOnly: true },
];

const isActive = (item: NavItem, pathname: string) => Boolean(item.href) && (pathname === item.href || pathname.startsWith(`${item.href}/`));

type AppShellProps = {
  children: ReactNode;
  /** The page's New Project action, so Create keeps the page's routing (category-aware on /projects). */
  onCreate: () => void;
  /** Search over the page's own list. Omit on pages without one. */
  search?: { value: string; onChange: (value: string) => void };
};

/**
 * Signed-in app frame: sidebar (≥1024px), sticky top bar with search, language,
 * Expert mode and the account menu, and a bottom tab bar on smaller screens.
 * Presentation only — every control calls the same function the old header did.
 */
export function AppShell({ children, onCreate, search }: AppShellProps) {
  const { t, language } = useLanguage();
  const { isAdmin } = useMithrilAuth();
  const pathname = usePathname() ?? '';
  const items = NAV.filter((item) => !item.adminOnly || isAdmin);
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

      {/* Ambient light behind the content */}
      <div aria-hidden className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-56 left-1/3 size-[720px] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.14),transparent)] blur-2xl" />
        <div className="absolute -right-40 top-1/3 size-[520px] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand-deep)/0.1),transparent)] blur-2xl" />
      </div>

      <Sidebar items={items} pathname={pathname} onCreate={onCreate} t={t} />

      <div className={cn('relative', SIDEBAR_WIDTH)}>
        <TopBar t={t} search={search} />
        <main id="main" tabIndex={-1} className="relative px-4 pb-32 pt-6 outline-none sm:px-6 sm:pt-8 lg:px-10 lg:pb-16">
          {children}
        </main>
      </div>

      <BottomTabs items={items} pathname={pathname} onCreate={onCreate} t={t} />
    </div>
  );
}

/* ───────────────────────────── Sidebar ───────────────────────────── */

function Sidebar({ items, pathname, onCreate, t }: { items: NavItem[]; pathname: string; onCreate: () => void; t: Translate }) {
  return (
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-[256px] flex-col border-r border-line bg-[linear-gradient(180deg,rgb(var(--m-surface)/0.92),rgb(var(--m-canvas)/0.96))] backdrop-blur-xl lg:flex">
      <div className="flex h-16 shrink-0 items-center px-6">
        <Link href="/" aria-label={t('mithril_app_home')} className="rounded-md outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-[18px] w-auto" priority />
        </Link>
      </div>

      <nav aria-label={t('mithril_app_nav_label')} className="flex flex-col gap-1 px-3 pt-4">
        <LayoutGroup id="app-sidebar">
          {items.map((item) => (
            <SidebarLink key={item.id} item={item} active={isActive(item, pathname)} onCreate={onCreate} label={t(item.labelKey)} />
          ))}
        </LayoutGroup>
      </nav>

      <div className="mt-auto p-4">
        <PromoCard onCreate={onCreate} t={t} />
      </div>
    </aside>
  );
}

function SidebarLink({ item, active, onCreate, label }: { item: NavItem; active: boolean; onCreate: () => void; label: string }) {
  const Icon = item.icon;
  const className = cn(
    'group relative flex h-11 items-center gap-3 rounded-xl px-3 text-body font-medium outline-none transition-colors duration-200',
    'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
    active ? 'text-ink' : 'text-ink-muted hover:bg-white/[0.04] hover:text-ink',
  );
  const content = (
    <>
      {active && (
        <motion.span
          layoutId="sidebar-active"
          transition={SPRING_SNAPPY}
          aria-hidden
          className="absolute inset-0 rounded-xl border border-white/[0.06] bg-[linear-gradient(90deg,rgb(var(--m-brand)/0.2),rgb(var(--m-brand)/0.04))]"
        >
          <span className="absolute inset-y-2.5 -left-3 w-[3px] rounded-r-full bg-brand-gradient shadow-[0_0_12px_rgb(var(--m-brand)/0.9)]" />
        </motion.span>
      )}
      <Icon className={cn('relative size-[18px] shrink-0 transition-colors', active ? 'text-brand-strong' : 'text-ink-subtle group-hover:text-ink-muted')} aria-hidden />
      <span className="relative">{label}</span>
    </>
  );
  if (!item.href) {
    return (
      <button type="button" onClick={onCreate} className={className}>
        {content}
      </button>
    );
  }
  return (
    <Link href={item.href} aria-current={active ? 'page' : undefined} className={className}>
      {content}
    </Link>
  );
}

/** "Create a new animation" — the same New Project action, with some artwork. */
function PromoCard({ onCreate, t }: { onCreate: () => void; t: Translate }) {
  return (
    <div className="group relative isolate overflow-hidden rounded-2xl border border-line-strong p-4 shadow-card">
      <Image
        src={PROMO_ART}
        alt=""
        fill
        sizes="256px"
        quality={60}
        className="-z-10 object-cover opacity-60 transition-transform duration-700 ease-out-expo group-hover:scale-105"
      />
      <div aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,rgb(var(--m-canvas)/0.35)_0%,rgb(var(--m-canvas)/0.82)_55%,rgb(var(--m-canvas)/0.96)_100%)]" />
      <div aria-hidden className="absolute -right-10 -top-10 -z-10 size-40 rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.55),transparent)] blur-xl" />
      <p className="font-label text-[10px] uppercase tracking-[0.2em] text-brand-strong">{t('mithril_app_promo_eyebrow')}</p>
      <p className="mt-1.5 font-display text-[1.375rem] font-medium leading-tight text-ink">{t('mithril_app_promo_title')}</p>
      <p className="mt-1.5 text-small leading-snug text-ink-muted">{t('mithril_app_promo_body')}</p>
      {/* Label stays English everywhere, like the page's New Project button (product request). */}
      <Button size="sm" className="mt-4 w-full shadow-glow" onClick={onCreate}>
        <Plus />
        New Project
      </Button>
    </div>
  );
}

/* ───────────────────────────── Top bar ───────────────────────────── */

function TopBar({ t, search }: { t: Translate; search?: AppShellProps['search'] }) {
  const { language, setLanguageOverride } = useLanguage();
  const { expert, setExpert } = useExpertMode();
  const wide = useMediaQuery('(min-width: 768px)');
  const [searchOpen, setSearchOpen] = useState(false);
  const uiLanguage = language === 'en' ? 'en' : 'ko';
  const setLanguage = (next: string) => setLanguageOverride(next as Language);

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-canvas/75 backdrop-blur-xl">
      <div className="flex h-16 items-center gap-3 px-4 sm:px-6 lg:px-10">
        <Link href="/" aria-label={t('mithril_app_home')} className="shrink-0 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70 lg:hidden">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
        </Link>

        {search && <SearchField t={t} {...search} className="hidden max-w-md flex-1 md:flex" />}

        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          {search && (
            <IconButton
              variant="ghost"
              size="icon-sm"
              label={t('mithril_app_search_label')}
              aria-expanded={searchOpen}
              onClick={() => setSearchOpen((v) => !v)}
              className="md:hidden"
            >
              {searchOpen ? <X /> : <Search />}
            </IconButton>
          )}
          <SegmentedControl
            size="sm"
            label={t('language')}
            value={uiLanguage}
            onChange={setLanguage}
            className="hidden md:inline-flex"
            options={[
              { value: 'en', label: 'EN' },
              { value: 'ko', label: 'KO' },
            ]}
          />
          <ExpertSwitch checked={expert} onChange={setExpert} label={t('mithril_app_expert_mode')} className="hidden md:inline-flex" />
          <AccountMenu labels={{ menu: t('mithril_home_account_menu'), signedInAs: t('mithril_home_signed_in_as'), logout: t('logout') }}>
            {/* On phones the bar has no room for these; they live in the menu instead. */}
            {!wide && (
              <>
                <MenuCheckboxItem checked={expert} onCheckedChange={setExpert} onSelect={(e) => e.preventDefault()}>
                  <span className="block text-ink">{t('mithril_app_expert_mode')}</span>
                  <span className="block text-small text-ink-subtle">{t('mithril_app_expert_mode_hint')}</span>
                </MenuCheckboxItem>
                <MenuLabel>{t('language')}</MenuLabel>
                <MenuRadioGroup value={uiLanguage} onValueChange={setLanguage}>
                  {langPairList.map((pair) => (
                    <MenuRadioItem key={pair.code} value={pair.code} onSelect={(e) => e.preventDefault()}>
                      {pair.name}
                    </MenuRadioItem>
                  ))}
                </MenuRadioGroup>
              </>
            )}
          </AccountMenu>
        </div>
      </div>

      {/* Phones: search drops down under the bar */}
      <AnimatePresence initial={false}>
        {search && searchOpen && (
          <motion.div
            key="search"
            className="overflow-hidden md:hidden"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
          >
            <div className="px-4 pb-3 sm:px-6">
              <SearchField t={t} {...search} autoFocus />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </header>
  );
}

function SearchField({
  t,
  value,
  onChange,
  autoFocus,
  className,
}: {
  t: Translate;
  value: string;
  onChange: (value: string) => void;
  autoFocus?: boolean;
  className?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const id = useId();

  // "/" jumps to search from anywhere that is not already a text field.
  useEffect(() => {
    if (autoFocus) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      const input = inputRef.current;
      if (!input || input.offsetParent === null) return;
      event.preventDefault();
      input.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [autoFocus]);

  return (
    <div role="search" className={cn('group relative flex items-center', className)}>
      <label htmlFor={id} className="sr-only">
        {t('mithril_app_search_label')}
      </label>
      <Search className="pointer-events-none absolute left-3.5 size-4 text-ink-subtle transition-colors group-focus-within:text-brand-strong" aria-hidden />
      <input
        ref={inputRef}
        id={id}
        type="search"
        value={value}
        autoFocus={autoFocus}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && value) {
            e.preventDefault();
            onChange('');
          }
        }}
        placeholder={t('mithril_app_search_placeholder')}
        autoComplete="off"
        className={cn(
          'h-10 w-full rounded-full border border-line bg-white/[0.03] pl-10 pr-10 text-small text-ink placeholder:text-ink-subtle',
          'outline-none transition-[border-color,background-color,box-shadow] duration-200',
          'hover:border-line-strong focus:border-brand-strong/60 focus:bg-white/[0.05] focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)] focus:ring-0',
          '[&::-webkit-search-cancel-button]:appearance-none',
        )}
      />
      {value ? (
        <button
          type="button"
          aria-label={t('mithril_app_search_clear')}
          onClick={() => {
            onChange('');
            inputRef.current?.focus();
          }}
          className="absolute right-2 flex size-7 items-center justify-center rounded-full text-ink-subtle outline-none transition-colors hover:bg-white/[0.08] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
        >
          <X className="size-3.5" aria-hidden />
        </button>
      ) : (
        !autoFocus && (
          <kbd aria-hidden className="pointer-events-none absolute right-3 rounded-md border border-line-strong px-1.5 font-ui text-[11px] leading-5 text-ink-subtle">
            /
          </kbd>
        )
      )}
    </div>
  );
}

/** Expert mode as a labelled switch pill (role="switch"). */
function ExpertSwitch({ checked, onChange, label, className }: { checked: boolean; onChange: (checked: boolean) => void; label: string; className?: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={cn(
        'group h-9 items-center gap-2.5 rounded-full border px-3 text-small font-medium outline-none transition-colors duration-200',
        'focus-visible:ring-2 focus-visible:ring-brand-strong/70',
        checked ? 'border-brand-strong/35 bg-brand/[0.12] text-ink' : 'border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink',
        className,
      )}
    >
      {label}
      <span
        aria-hidden
        className={cn(
          'flex h-5 w-9 items-center rounded-full p-0.5 transition-colors duration-200',
          checked ? 'bg-brand-gradient shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.8)]' : 'bg-white/[0.12]',
        )}
      >
        <span className={cn('size-4 rounded-full bg-white shadow transition-transform duration-200 ease-out-expo', checked ? 'translate-x-4' : 'translate-x-0')} />
      </span>
    </button>
  );
}

/* ───────────────────────────── Bottom tabs (<1024px) ───────────────────────────── */

function BottomTabs({ items, pathname, onCreate, t }: { items: NavItem[]; pathname: string; onCreate: () => void; t: Translate }) {
  return (
    <nav
      aria-label={t('mithril_app_nav_label')}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-canvas/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl lg:hidden"
    >
      <ul className="mx-auto flex h-16 max-w-lg items-stretch justify-around px-2">
        {items.map((item) => {
          const Icon = item.icon;
          const active = isActive(item, pathname);
          if (!item.href) {
            return (
              <li key={item.id} className="flex flex-1 items-center justify-center">
                <button
                  type="button"
                  onClick={onCreate}
                  aria-label={t(item.labelKey)}
                  className="-mt-6 flex size-14 items-center justify-center rounded-full bg-brand-gradient text-white shadow-glow outline-none ring-4 ring-canvas transition-transform duration-200 active:scale-95 focus-visible:ring-brand-strong/70"
                >
                  <Plus className="size-6" aria-hidden />
                </button>
              </li>
            );
          }
          return (
            <li key={item.id} className="flex flex-1">
              <Link
                href={item.href}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'flex flex-1 flex-col items-center justify-center gap-1 rounded-xl text-[11px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/70',
                  active ? 'text-ink' : 'text-ink-subtle hover:text-ink-muted',
                )}
              >
                <Icon className={cn('size-5', active && 'text-brand-strong')} aria-hidden />
                {t(item.labelKey)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
