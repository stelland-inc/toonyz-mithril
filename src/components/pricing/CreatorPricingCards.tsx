'use client';

// Ported from annnimate-starter-pack/pricing (pricing.jsx) — a monthly/yearly
// toggle that rolls every price digit-by-digit and pops a savings chip,
// adapted here for Mithril's Creator subscription tier (Starter / Creator / Studio,
// priced in KRW with a monthly credit grant) instead of the reference's
// Club / Pro / Elite gym-membership copy.
// Dropped from the source: the built-in logo + "Membership" heading — this
// section already has its own #pricing heading, so rendering another one
// here would be redundant.
import { useCallback, useRef } from 'react';
import gsap from 'gsap';
import { useGSAP } from '@gsap/react';
import { CustomEase } from 'gsap/CustomEase';
import './CreatorPricingCards.css';

if (typeof window !== 'undefined') {
  gsap.registerPlugin(useGSAP, CustomEase);
  if (!gsap.parseEase('annnimateInOut')) {
    CustomEase.create('annnimateInOut', 'M0,0 C0.7,0 0.16,1 1,1');
  }
}

interface Plan {
  name: string;
  nameClass: string;
  /** KRW per month when billed monthly. */
  monthly: number;
  /** KRW per month (rounded) when billed yearly — shown while the yearly toggle is on. */
  yearly: number;
  /** KRW charged once a year. */
  yearlyTotal: number;
  /** Yearly discount vs. paying monthly, in percent. */
  discountPct: number;
  /** Credits granted every month (also on yearly billing); they do not roll over. */
  credits: number;
  /** Roughly how many 720p 60-second episodes the monthly credits cover. */
  episodes: string;
  popular: boolean;
  features: string[];
  ctaLabel: string;
}

// Source of truth for the subscription plans (prices in KRW, credits per month).
const CREATOR_PLANS: Plan[] = [
  {
    name: 'Starter',
    nameClass: 'prc_name_silver',
    monthly: 29000,
    yearly: 28100,
    yearlyTotal: 337600,
    discountPct: 3,
    credits: 670,
    episodes: '1.0',
    popular: false,
    features: ['작품당 첫 시트 생성 무료 (월 프로젝트 1개)', '480p 초안 모드로 부담 없이 시작'],
    ctaLabel: 'Starter 시작하기',
  },
  {
    name: 'Creator',
    nameClass: 'prc_name_champagne',
    monthly: 99000,
    yearly: 94100,
    yearlyTotal: 1128600,
    discountPct: 5,
    credits: 2300,
    episodes: '3.5',
    popular: true,
    features: ['1080p 영상 생성', '프리미엄 모델(Veo Quality) 이용'],
    ctaLabel: 'Creator 시작하기',
  },
  {
    name: 'Studio',
    nameClass: 'prc_name_ice',
    monthly: 298000,
    yearly: 277100,
    yearlyTotal: 3325700,
    discountPct: 7,
    credits: 7000,
    episodes: '10.5',
    popular: false,
    features: ['1080p 영상 생성', '프리미엄 모델(Veo Quality) 이용', '가장 큰 월 크레딧'],
    ctaLabel: 'Studio 시작하기',
  },
];

const formatKrw = (value: number) => value.toLocaleString('ko-KR');

type Period = 'monthly' | 'yearly';

interface Card {
  monthly: number;
  yearly: number;
  priceEl: HTMLSpanElement;
  periodSwap: { mask: HTMLSpanElement; a: HTMLSpanElement; b: HTMLSpanElement };
}

export default function CreatorPricingCards({
  plans = CREATOR_PLANS,
  rollDuration = 0.6,
  digitStagger = 0.04,
  toggleDuration = 0.4,
  shimmerDuration = 2.4,
  savingsLabel = '연간 결제 시 최대 7% 할인',
  defaultPeriod = 'monthly',
  currency = '₩',
}: {
  plans?: Plan[];
  rollDuration?: number;
  digitStagger?: number;
  toggleDuration?: number;
  shimmerDuration?: number;
  savingsLabel?: string;
  defaultPeriod?: Period;
  currency?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const knobRef = useRef<HTMLSpanElement>(null);
  const chipRef = useRef<HTMLSpanElement>(null);
  const chipInnerRef = useRef<HTMLSpanElement>(null);
  const priceRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const periodRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const currencyRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const nameRefs = useRef<(HTMLDivElement | null)[]>([]);
  const cardsRef = useRef<Card[]>([]);

  useGSAP(
    (_context, contextSafe) => {
      if (!toggleRef.current || !knobRef.current || !plans.length || !contextSafe) return;

      const KNOB_STRETCH_DUR = toggleDuration * 0.35;
      const KNOB_SETTLE_DUR = toggleDuration * 0.45;
      const KNOB_SMEAR_SCALE = 1.18;
      const CHIP_DUR = 0.28;
      const DIGIT_WIDTH = '0.6em';
      const PERIOD_ROLL_DUR = 0.4;

      let period: Period = defaultPeriod;
      let activeTl: gsap.core.Timeline | null = null;

      function digitsOf(value: number) {
        return String(Math.round(value)).split('');
      }

      function buildDigitColumn(digitChar: string) {
        const col = document.createElement('span');
        col.className = 'prc_digit_col';
        const roller = document.createElement('span');
        roller.className = 'prc_digit_roller';
        for (let d = 0; d <= 9; d++) {
          const face = document.createElement('span');
          face.className = 'prc_digit_face';
          face.textContent = String(d);
          roller.appendChild(face);
        }
        col.appendChild(roller);
        gsap.set(roller, { y: -parseInt(digitChar, 10) + 'em' });
        return col;
      }

      // Thousands separators are static nodes between the digit columns. The digit count of a
      // plan is the same for monthly and yearly pricing, so the roll below never has to move them.
      function setPriceValue(priceEl: HTMLElement, value: number) {
        priceEl.innerHTML = '';
        const digits = digitsOf(value);
        digits.forEach((ch, i) => {
          priceEl.appendChild(buildDigitColumn(ch));
          const remaining = digits.length - i - 1;
          if (remaining > 0 && remaining % 3 === 0) {
            const sep = document.createElement('span');
            sep.className = 'prc_digit_sep';
            sep.textContent = ',';
            priceEl.appendChild(sep);
          }
        });
      }

      function addPriceRoll(tl: gsap.core.Timeline, priceEl: HTMLElement, value: number, pos: number, label: string) {
        const newDigits = digitsOf(value);
        const cols = Array.prototype.slice.call(priceEl.querySelectorAll(':scope > .prc_digit_col')) as HTMLElement[];
        const diff = newDigits.length - cols.length;

        if (diff > 0) {
          for (let i = 0; i < diff; i++) {
            const col = buildDigitColumn('0');
            gsap.set(col, { width: 0 });
            priceEl.insertBefore(col, priceEl.firstChild);
            tl.to(col, { width: DIGIT_WIDTH, duration: rollDuration, ease: 'expo.out', overwrite: true }, pos);
          }
        } else if (diff < 0) {
          for (let i = 0; i < -diff; i++) {
            const col = cols[i];
            col.dataset.dropping = '1';
            tl.to(col, {
              width: 0, duration: rollDuration * 0.7, ease: 'expo.inOut', overwrite: true,
              onComplete: () => { col.remove(); },
            }, pos);
          }
        }

        const remaining = diff < 0
          ? cols.slice(-diff)
          : (Array.prototype.slice.call(priceEl.querySelectorAll(':scope > .prc_digit_col')) as HTMLElement[]);
        const rollers = remaining.map((col) => col.querySelector('.prc_digit_roller') as HTMLElement);

        tl.to(rollers, {
          y: (i: number) => -parseInt(newDigits[i], 10) + 'em',
          duration: rollDuration,
          ease: 'expo.out',
          stagger: { each: digitStagger, from: 'end' },
          force3D: true,
          overwrite: true,
        }, pos);
        void label;
      }

      // `mask` is a static clip window (overflow:clip, 1em tall); `roller` is
      // the element that actually animates (yPercent), sliding the two
      // stacked faces past it — same technique as the digit roller above.
      // Animating the clip box itself (like the reference component does)
      // can't work: transforming a box moves it and its clipped content
      // together as one rigid unit, so a face parked outside the window
      // stays exactly as clipped after the whole assembly translates.
      function buildSwap(el: HTMLElement, textA: string, textB: string, startOnB: boolean) {
        el.innerHTML = '';
        const mask = document.createElement('span');
        mask.className = 'prc_swap';
        const roller = document.createElement('span');
        roller.className = 'prc_swap_roller';
        const a = document.createElement('span');
        a.className = 'prc_swap_face';
        a.textContent = textA;
        const b = document.createElement('span');
        b.className = 'prc_swap_face';
        b.textContent = textB;
        roller.appendChild(a);
        roller.appendChild(b);
        mask.appendChild(roller);
        el.appendChild(mask);
        // Roller is 2 stacked 1em faces (2em tall) — -50% of its own height is exactly 1em.
        gsap.set(roller, { yPercent: startOnB ? -50 : 0 });
        return { mask: roller, a, b };
      }

      function startShimmerLoop(nameEl: HTMLElement | null, index: number) {
        if (!nameEl || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return null;
        const tween = gsap.fromTo(nameEl, { backgroundPosition: '100% 0%' }, {
          backgroundPosition: '0% 0%',
          duration: shimmerDuration,
          ease: 'none',
          repeat: -1,
        });
        tween.progress((index / 3) % 1);
        return tween;
      }

      function buildCard(index: number): Card | null {
        const priceEl = priceRefs.current[index];
        const periodEl = periodRefs.current[index];
        const currencyEl = currencyRefs.current[index];
        const plan = plans[index];
        if (!priceEl || !periodEl) return null;

        if (currencyEl) currencyEl.textContent = currency;
        const startOnYearly = period === 'yearly';
        const periodSwap = buildSwap(periodEl, '/월', '/월', startOnYearly);
        setPriceValue(priceEl, startOnYearly ? plan.yearly : plan.monthly);

        return { monthly: plan.monthly, yearly: plan.yearly, priceEl, periodSwap };
      }

      function applyPeriod(newPeriod: Period) {
        if (newPeriod === period || !knobRef.current) return;
        if (activeTl) { activeTl.kill(); activeTl = null; }
        const toYearly = newPeriod === 'yearly';
        period = newPeriod;
        containerRef.current?.setAttribute('data-period', newPeriod);
        toggleRef.current?.setAttribute('aria-checked', String(toYearly));

        const originSide = toYearly ? 'left' : 'right';
        gsap.set(knobRef.current, { transformOrigin: originSide + ' center' });

        const tl = gsap.timeline({ defaults: { force3D: true }, onComplete: () => { activeTl = null; } });
        activeTl = tl;

        tl.to(knobRef.current, { x: toYearly ? '100%' : '0%', duration: toggleDuration, ease: 'annnimateInOut' }, 0);
        tl.to(knobRef.current, { scaleX: KNOB_SMEAR_SCALE, duration: KNOB_STRETCH_DUR, ease: 'power2.out' }, 0);
        tl.to(knobRef.current, { scaleX: 1, duration: KNOB_SETTLE_DUR, ease: 'power2.inOut' }, KNOB_STRETCH_DUR);

        if (chipRef.current) {
          if (toYearly) {
            gsap.set(chipRef.current, { autoAlpha: 1 });
            tl.to(chipRef.current, { scale: 1, duration: CHIP_DUR, ease: 'back.out(1.7)' }, 0.05);
          } else {
            tl.to(chipRef.current, {
              scale: 0, duration: CHIP_DUR * 0.8, ease: 'power3.out',
              onComplete: () => { gsap.set(chipRef.current, { autoAlpha: 0 }); },
            }, 0);
          }
        }

        cardsRef.current.forEach((card, i) => {
          addPriceRoll(tl, card.priceEl, toYearly ? card.yearly : card.monthly, 0, 'Card ' + (i + 1));
          tl.to(card.periodSwap.mask, { yPercent: toYearly ? -50 : 0, duration: PERIOD_ROLL_DUR, ease: 'annnimateInOut' }, 0.05);
        });
      }

      const safeApplyPeriod = contextSafe((p: Period) => applyPeriod(p));

      cardsRef.current = plans.map((_, i) => buildCard(i)).filter((c): c is Card => c !== null);
      if (!cardsRef.current.length) return;

      function handleToggleClick() {
        safeApplyPeriod(period === 'monthly' ? 'yearly' : 'monthly');
      }
      toggleRef.current.addEventListener('click', handleToggleClick);

      toggleRef.current.setAttribute('role', 'switch');
      toggleRef.current.setAttribute('aria-checked', String(period === 'yearly'));
      toggleRef.current.setAttribute('aria-label', '결제 주기');

      const startOnYearly = period === 'yearly';
      gsap.set(knobRef.current, {
        transformOrigin: (startOnYearly ? 'left' : 'right') + ' center',
        x: startOnYearly ? '100%' : '0%',
        scaleX: 1,
      });
      if (chipRef.current) {
        if (chipInnerRef.current) chipInnerRef.current.textContent = savingsLabel;
        gsap.set(chipRef.current, {
          transformOrigin: 'center center',
          yPercent: -50,
          scale: startOnYearly ? 1 : 0,
          autoAlpha: startOnYearly ? 1 : 0,
        });
      }

      const shimmerLoops = cardsRef.current
        .map((_, i) => startShimmerLoop(nameRefs.current[i], i))
        .filter((t): t is gsap.core.Tween => t !== null);

      return () => {
        toggleRef.current?.removeEventListener('click', handleToggleClick);
        shimmerLoops.forEach((tw) => tw.kill());
        if (activeTl) activeTl.kill();
      };
    },
    { scope: containerRef, dependencies: [plans, rollDuration, digitStagger, toggleDuration, shimmerDuration, savingsLabel, defaultPeriod, currency] }
  );

  const setPriceRef = useCallback((i: number) => (el: HTMLSpanElement | null) => { priceRefs.current[i] = el; }, []);
  const setPeriodRef = useCallback((i: number) => (el: HTMLSpanElement | null) => { periodRefs.current[i] = el; }, []);
  const setCurrencyRef = useCallback((i: number) => (el: HTMLSpanElement | null) => { currencyRefs.current[i] = el; }, []);
  const setNameRef = useCallback((i: number) => (el: HTMLDivElement | null) => { nameRefs.current[i] = el; }, []);

  return (
    <div ref={containerRef} className="prc_wrap" data-anm-pricing data-period={defaultPeriod}>
      <div className="prc_toggle_row">
        <button type="button" className="prc_toggle" ref={toggleRef} data-anm-prc-toggle>
          <span className="prc_toggle_knob" ref={knobRef} data-anm-prc-knob aria-hidden="true" />
          <span className="prc_toggle_label">월간</span>
          <span className="prc_toggle_label">연간</span>
        </button>
        <span className="prc_chip" ref={chipRef} data-anm-prc-chip>
          <span ref={chipInnerRef} data-anm-prc-chip-inner />
        </span>
      </div>

      <div className="prc_cards">
        {plans.map((plan, i) => (
          <div
            key={plan.name}
            className={`prc_card${plan.popular ? ' prc_card_popular' : ''}`}
            data-anm-prc-card
          >
            {plan.popular && <span className="prc_card_badge">인기</span>}
            <div className={`prc_card_name ${plan.nameClass || ''}`.trim()} data-anm-prc-name ref={setNameRef(i)}>
              {plan.name}
            </div>
            <div className="prc_card_price">
              <span className="prc_price_currency" data-anm-prc-currency ref={setCurrencyRef(i)} />
              <span className="prc_price_value" data-anm-prc-price ref={setPriceRef(i)} />
              <span className="prc_price_period" data-anm-prc-period ref={setPeriodRef(i)} />
            </div>
            <div className="prc_credits">
              월 {formatKrw(plan.credits)} 크레딧
              <span className="prc_credits_sub">720p 60초 에피소드 약 {plan.episodes}편</span>
            </div>
            <div className="prc_billing_note">
              <span className="prc_note_monthly">월 단위 결제</span>
              <span className="prc_note_yearly">
                연 {formatKrw(plan.yearlyTotal)}원 결제 · {plan.discountPct}% 할인
              </span>
            </div>
            <ul className="prc_features">
              {plan.features.map((feature) => (
                <li key={feature} className="prc_feature" data-anm-prc-feature>
                  {feature}
                </li>
              ))}
            </ul>
            <button type="button" className={`prc_cta${plan.popular ? ' prc_cta_popular' : ''}`}>
              {plan.ctaLabel}
            </button>
          </div>
        ))}
      </div>
      <p className="prc_footnote">
        월 크레딧은 이월되지 않아요. 연간 결제도 크레딧은 매달 나눠서 지급돼요.
      </p>
    </div>
  );
}
