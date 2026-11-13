'use client';

import { CircleCheck, Star } from 'lucide-react';
import { AnimatePresence, motion, type PanInfo } from 'motion/react';
import { useState, type CSSProperties } from 'react';
import { interpolate } from '@/lib/i18n';
import { Button, DURATION, EASE_OUT_EXPO, SegmentedControl, Stagger, StaggerItem, cn } from '@/ui';
import { B2B_ITEMS, CREATOR_PLANS, OEM_PRICE, formatKrw } from '../data';
import type { PageT } from '../hooks/usePageLanguage';
import { MaskedLines, Eyebrow } from '../motion/Kit';

type Period = 'monthly' | 'yearly';

/** Price that rolls vertically when the billing period changes. */
function RollingNumber({ value }: { value: string }) {
  return (
    <span className="relative inline-flex overflow-hidden tabular-nums">
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span
          key={value}
          initial={{ y: '70%', opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={{ y: '-70%', opacity: 0 }}
          transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }}
          className="inline-block"
        >
          {value}
        </motion.span>
      </AnimatePresence>
    </span>
  );
}

type Plan = (typeof CREATOR_PLANS)[number];

/** Each plan has its own light: teal, violet, magenta (RGB channels). */
const THEMES: Record<string, { tint: string; glow: string; ink: string }> = {
  Starter: { tint: '45 212 191', glow: '13 148 136', ink: '153 246 228' },
  Creator: { tint: '139 120 255', glow: '92 84 240', ink: '206 199 255' },
  Studio: { tint: '236 72 153', glow: '219 39 119', ink: '251 182 214' },
};

/** Faint dust specks inside the glass (x%, y%, size px, opacity). */
const SPECKS: ReadonlyArray<[number, number, number, number]> = [
  [18, 12, 2, 0.35], [72, 8, 1.5, 0.3], [86, 30, 2, 0.25], [9, 44, 1.5, 0.2], [62, 52, 2, 0.2],
  [92, 68, 1.5, 0.3], [30, 74, 2, 0.15], [78, 88, 1.5, 0.25], [48, 22, 1, 0.3], [24, 92, 1.5, 0.2],
];

/**
 * Pricing. Each plan is a pane of tinted glass inside a thin frame of its own
 * colour, lit from below; Creator sits in the middle, larger and raised, with the
 * "Popular" tab on its frame. Below lg the plans are tabs (and swipeable)
 * instead of a stack. Plan buttons are unchanged from before the redesign
 * (no billing flow is wired yet).
 */
export function RateCardSection({ t }: { t: PageT }) {
  const [period, setPeriod] = useState<Period>('monthly');
  const yearly = period === 'yearly';

  return (
    <section id="pricing" className="relative scroll-mt-24 overflow-hidden px-4 py-24 sm:px-8 md:py-36">
      {/* Concentric light behind the plans */}
      <div aria-hidden className="pointer-events-none absolute left-1/2 top-[58%] -z-10 size-[1100px] -translate-x-1/2 -translate-y-1/2 rounded-full border border-white/[0.04]" />
      <div aria-hidden className="pointer-events-none absolute left-1/2 top-[58%] -z-10 size-[760px] -translate-x-1/2 -translate-y-1/2 rounded-full border border-white/[0.05] bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.12),transparent)]" />

      <div className="mx-auto max-w-[1280px]">
        <div className="flex flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <Eyebrow>{t('mithril_home_pricing_eyebrow')}</Eyebrow>
            <MaskedLines
              className="mt-6 max-w-3xl font-display text-display-lg font-medium text-ink"
              lines={[t('mithril_home_pricing_heading_1'), t('mithril_home_pricing_heading_2')]}
            />
          </div>
          {/* On mobile the billing toggle sits under the plan tabs instead */}
          <BillingToggle t={t} period={period} onChange={setPeriod} className="hidden self-start lg:inline-flex lg:self-auto" />
        </div>

        {/* Desktop: three panes side by side, the popular one larger and raised */}
        <Stagger className="mt-20 hidden grid-cols-[minmax(0,1fr)_minmax(0,1.12fr)_minmax(0,1fr)] items-center gap-6 lg:grid xl:gap-8">
          {CREATOR_PLANS.map((plan) => (
            <StaggerItem key={plan.name}>
              <PlanCard t={t} plan={plan} yearly={yearly} featured={plan.popular} />
            </StaggerItem>
          ))}
        </Stagger>

        {/* Mobile and tablet: one plan at a time, chosen with tabs or a swipe */}
        <PlanTabs t={t} period={period} onPeriodChange={setPeriod} />

        <p className="mt-10 text-center text-small text-ink-subtle lg:mt-14">{t('mithril_pricing_credits_footnote')}</p>
      </div>

      <div className="mx-auto max-w-[1280px]">
        <Stagger className="mt-16 grid gap-5 lg:mt-24 lg:grid-cols-[1.35fr_1fr] lg:gap-6">
          <StaggerItem>
            <div className="relative h-full overflow-hidden rounded-[28px] border border-line bg-surface p-8 shadow-card md:p-9">
              <p className="font-label text-[11px] uppercase tracking-[0.2em] text-brand-strong">{t('mithril_home_cadence_delivery')}</p>
              <h3 className="mt-4 font-display text-display-md font-medium text-ink">{t('mithril_home_prod_title')}</h3>
              <p className="mt-2 max-w-md text-body text-ink-muted">{t('mithril_home_prod_desc')}</p>
              <dl className="mt-8 divide-y divide-line border-y border-line">
                {B2B_ITEMS.map((item) => (
                  <div key={item.nameKey} className="flex items-baseline justify-between gap-6 py-5">
                    <dt className="min-w-0">
                      <span className="block text-body font-semibold text-ink">{t(item.nameKey)}</span>
                      <span className="mt-1 block text-small text-ink-subtle">{t(item.descKey)}</span>
                    </dt>
                    <dd className="whitespace-nowrap font-display text-display-md font-medium text-brand-strong">{item.price}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </StaggerItem>
          <StaggerItem>
            <div className="relative flex h-full flex-col overflow-hidden rounded-[28px] border border-brand-strong/25 bg-gradient-to-br from-surface-raised to-surface p-8 shadow-card md:p-9">
              <span aria-hidden className="pointer-events-none absolute -right-24 -top-24 size-64 rounded-full bg-brand/20 blur-3xl" />
              <p className="relative font-label text-[11px] uppercase tracking-[0.2em] text-brand-strong">{t('mithril_home_cadence_year')}</p>
              <h3 className="relative mt-4 font-display text-display-md font-medium text-ink">{t('mithril_home_oem_title')}</h3>
              <p className="relative mt-2 text-body text-ink-muted">{t('mithril_home_oem_desc')}</p>
              <p className="relative mt-auto flex items-baseline gap-2 pt-10">
                <span className="font-display text-[clamp(2.5rem,4vw,3.5rem)] font-medium leading-none tracking-[-0.03em] text-ink">{OEM_PRICE}</span>
                <span className="text-small text-ink-subtle">{t('mithril_home_per_year')}</span>
              </p>
            </div>
          </StaggerItem>
        </Stagger>
      </div>
    </section>
  );
}

/** Monthly | Yearly. */
function BillingToggle({
  t,
  period,
  onChange,
  size,
  className,
}: {
  t: PageT;
  period: Period;
  onChange: (period: Period) => void;
  size?: 'sm' | 'md';
  className?: string;
}) {
  return (
    <SegmentedControl
      label={t('mithril_pricing_billing_period')}
      value={period}
      onChange={onChange}
      size={size}
      className={className}
      options={[
        { value: 'monthly', label: t('mithril_pricing_monthly') },
        { value: 'yearly', label: t('mithril_pricing_yearly') },
      ]}
    />
  );
}

/**
 * Below lg: plan tabs (Creator first selected), the compact billing toggle under
 * them, then the chosen pane; swipe to move between plans.
 */
function PlanTabs({ t, period, onPeriodChange }: { t: PageT; period: Period; onPeriodChange: (period: Period) => void }) {
  const yearly = period === 'yearly';
  const names = CREATOR_PLANS.map((p) => p.name);
  const [selected, setSelected] = useState(() => CREATOR_PLANS.find((p) => p.popular)?.name ?? names[0]);
  const [direction, setDirection] = useState(1);
  const index = names.indexOf(selected);
  const plan = CREATOR_PLANS[index];

  const select = (name: string) => {
    setDirection(names.indexOf(name) > index ? 1 : -1);
    setSelected(name);
  };
  const onSwipe = (_: unknown, info: PanInfo) => {
    if ((info.offset.x < -50 || info.velocity.x < -400) && index < names.length - 1) select(names[index + 1]);
    else if ((info.offset.x > 50 || info.velocity.x > 400) && index > 0) select(names[index - 1]);
  };

  return (
    <div className="mt-12 lg:hidden">
      <SegmentedControl
        label={t('mithril_pricing_choose_plan')}
        value={selected}
        onChange={select}
        fullWidth
        options={CREATOR_PLANS.map((p) => ({
          value: p.name,
          label: (
            <span className="inline-flex items-center gap-2">
              <span aria-hidden className="size-1.5 rounded-full" style={{ backgroundColor: `rgb(${THEMES[p.name].tint})` }} />
              {p.name}
            </span>
          ),
        }))}
      />
      <div className="mt-4 flex justify-center">
        <BillingToggle t={t} period={period} onChange={onPeriodChange} size="sm" />
      </div>
      <div className="relative mx-auto mt-8 max-w-md">
        <AnimatePresence mode="popLayout" initial={false} custom={direction}>
          <motion.div
            key={plan.name}
            custom={direction}
            variants={{
              enter: (dir: number) => ({ opacity: 0, x: dir * 48, scale: 0.98 }),
              center: { opacity: 1, x: 0, scale: 1 },
              exit: (dir: number) => ({ opacity: 0, x: dir * -48, scale: 0.98 }),
            }}
            initial="enter"
            animate="center"
            exit="exit"
            transition={{ duration: DURATION.slow, ease: EASE_OUT_EXPO }}
            drag="x"
            dragConstraints={{ left: 0, right: 0 }}
            dragElastic={0.14}
            onDragEnd={onSwipe}
            className="touch-pan-y"
          >
            <PlanCard t={t} plan={plan} yearly={yearly} featured={false} />
          </motion.div>
        </AnimatePresence>
        <div aria-hidden className="mt-6 flex justify-center gap-1.5">
          {names.map((name, i) => (
            <span key={name} className={cn('h-1.5 rounded-full transition-all duration-300', i === index ? 'w-6 bg-ink' : 'w-1.5 bg-white/20')} />
          ))}
        </div>
      </div>
    </div>
  );
}

/** One plan: tinted glass inside a thin frame of the same colour, lit from below. */
function PlanCard({ t, plan, yearly, featured }: { t: PageT; plan: Plan; yearly: boolean; featured: boolean }) {
  const theme = THEMES[plan.name] ?? THEMES.Creator;
  // Yearly billing shows the per-month equivalent, as before.
  const price = formatKrw(yearly ? plan.yearly : plan.monthly);
  const saving = yearly && plan.discountPct > 0;
  const vars = { '--tint': theme.tint, '--glow': theme.glow, '--ink': theme.ink } as CSSProperties;

  return (
    <div className={cn('relative rounded-[48px] p-3.5 sm:p-4', featured && 'lg:-translate-y-5 lg:p-5')} style={vars}>
      {/* Frame: a thin line in the plan's colour, fading out towards the bottom, with two nodes on it */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 rounded-[48px] border-[1.5px] border-[rgb(var(--tint)/0.55)] [mask-image:linear-gradient(to_bottom,black_25%,transparent_92%)]"
      />
      <span aria-hidden className="absolute -left-[5px] top-[22%] size-2.5 rounded-full border-[1.5px] border-[rgb(var(--tint)/0.85)] bg-canvas" />
      <span aria-hidden className="absolute -right-[5px] top-[52%] size-2.5 rounded-full border-[1.5px] border-[rgb(var(--tint)/0.6)] bg-canvas" />
      {plan.popular && (
        <span className="absolute -top-3.5 left-1/2 z-10 inline-flex h-7 -translate-x-1/2 items-center gap-1.5 whitespace-nowrap rounded-full bg-[linear-gradient(90deg,rgb(var(--tint)),rgb(var(--glow)))] px-3.5 text-small font-semibold text-white shadow-[0_8px_24px_-8px_rgb(var(--glow))]">
          <Star className="size-3.5" fill="currentColor" aria-hidden />
          {t('mithril_pricing_popular')}
        </span>
      )}

      {/* The glass pane */}
      <div
        className={cn('relative flex flex-col overflow-hidden rounded-[38px] border border-white/10 p-8 text-white sm:p-9', featured && 'lg:p-11')}
        style={{
          backgroundColor: 'rgb(var(--m-canvas))',
          backgroundImage: [
            'radial-gradient(70% 26% at 50% 104%, rgb(var(--tint) / 0.75), transparent 75%)',
            'radial-gradient(100% 60% at 50% 120%, rgb(var(--glow) / 0.95), transparent 72%)',
            'radial-gradient(50% 38% at 96% 0%, rgb(255 255 255 / 0.1), transparent 70%)',
            'linear-gradient(118deg, transparent 34%, rgb(255 255 255 / 0.045) 47%, transparent 60%)',
            'linear-gradient(165deg, rgb(var(--tint) / 0.16), rgb(var(--m-canvas) / 0.92) 46%, rgb(var(--tint) / 0.18))',
          ].join(', '),
          boxShadow: [
            'inset 0 1px 0 rgb(255 255 255 / 0.14)',
            'inset 0 0 0 1px rgb(var(--tint) / 0.12)',
            'inset 0 -2px 0 rgb(var(--tint) / 0.7)',
            'inset 0 -24px 48px -28px rgb(var(--tint) / 0.9)',
            '0 40px 90px -40px rgb(var(--glow) / 0.6)',
          ].join(', '),
        }}
      >
        {SPECKS.map(([x, y, size, opacity], i) => (
          <span
            key={i}
            aria-hidden
            className="pointer-events-none absolute rounded-full bg-white"
            style={{ left: `${x}%`, top: `${y}%`, width: size, height: size, opacity }}
          />
        ))}

        <p className={cn('relative text-[1.625rem] font-medium tracking-[-0.01em] text-white/90', featured && 'lg:text-[1.875rem]')}>{plan.name}</p>

        <div className="relative mt-6 flex flex-wrap items-end gap-x-2.5 gap-y-1">
          <span className="flex items-start font-semibold leading-none tracking-[-0.04em] text-white">
            <span className="mt-1.5 text-[1.6rem]">₩</span>
            <span className={cn('text-[3.25rem]', featured && 'lg:text-[3.75rem]')}>
              <RollingNumber value={price} />
            </span>
          </span>
          <span className="pb-1.5 text-body-lg text-[rgb(var(--ink))]">{t('mithril_pricing_per_month')}</span>
          <AnimatePresence>
            {saving && (
              <motion.span
                initial={{ opacity: 0, x: -6 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -6 }}
                transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
                className="pb-1.5 text-body text-white/40 line-through"
              >
                ₩{formatKrw(plan.monthly)}
              </motion.span>
            )}
          </AnimatePresence>
        </div>
        <div className="relative mt-3 flex h-7 items-center gap-2">
          <span className="text-small text-white/60">
            {yearly
              ? interpolate(t('mithril_pricing_billed_yearly'), { total: formatKrw(plan.yearlyTotal), pct: plan.discountPct })
              : t('mithril_pricing_billed_monthly')}
          </span>
          <AnimatePresence>
            {saving && (
              <motion.span
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 4 }}
                transition={{ duration: DURATION.base, ease: EASE_OUT_EXPO }}
                className="inline-flex h-7 items-center rounded-full border border-[rgb(var(--tint)/0.4)] bg-[rgb(var(--tint)/0.12)] px-3 text-small font-medium text-[rgb(var(--ink))]"
              >
                {interpolate(t('mithril_pricing_discount'), { pct: plan.discountPct })}
              </motion.span>
            )}
          </AnimatePresence>
        </div>

        <div className="relative mt-5 rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-3">
          <p className="text-body font-semibold text-white">
            {interpolate(t('mithril_pricing_credits'), { credits: formatKrw(plan.credits) })}
          </p>
          <p className="mt-0.5 text-small text-white/60">{interpolate(t('mithril_pricing_episodes'), { episodes: plan.episodes })}</p>
        </div>

        <p className="relative mt-5 text-body-lg text-white/85">{t('mithril_pricing_includes')}</p>
        <ul className="relative mt-4 flex flex-col gap-3.5">
          {plan.featureKeys.map((key) => (
            <li key={key} className="flex items-center gap-3 text-body text-white/85">
              <CircleCheck className="size-5 shrink-0 text-[rgb(var(--tint))]" strokeWidth={1.75} aria-hidden />
              {t(key)}
            </li>
          ))}
        </ul>

        <button
          type="button"
          className="relative mt-10 inline-flex h-12 w-full items-center justify-center rounded-2xl border border-white/15 bg-white/[0.04] px-7 text-body font-medium text-[rgb(var(--ink))] shadow-[inset_0_1px_0_rgb(255_255_255/0.08)] backdrop-blur-md transition-colors duration-200 hover:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[rgb(var(--tint))] sm:w-auto sm:self-start"
        >
          {t(plan.ctaKey)}
          <span aria-hidden className="pointer-events-none absolute inset-x-5 -bottom-px h-px bg-[linear-gradient(90deg,transparent,rgb(var(--tint)),transparent)]" />
          <span aria-hidden className="pointer-events-none absolute inset-x-6 -bottom-4 h-6 rounded-full bg-[rgb(var(--tint)/0.6)] blur-xl" />
        </button>
      </div>
    </div>
  );
}
