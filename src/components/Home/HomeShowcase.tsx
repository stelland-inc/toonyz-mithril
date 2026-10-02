'use client'

import { useRef, useState } from 'react'
import Image from 'next/image'
import { motion, AnimatePresence, useInView } from 'framer-motion'
import type { TranslationKey } from '@/lib/i18n'

type T = (key: TranslationKey) => string

const BRAND = '#619CD1'
const VIDEOS_CDN = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || 'd3uvbun1kv4j3g.cloudfront.net'
const HOW_IT_WORKS_VIDEO = `https://${VIDEOS_CDN}/marketing/how-it-works/${encodeURIComponent('미스릴 가이드 영상.mp4')}`
const HOW_IT_WORKS_POSTER = '/marketing/how-it-works-poster.jpg'

function Reveal({ children, delay = 0, className = '' }: { children: React.ReactNode; delay?: number; className?: string }) {
  const ref = useRef(null)
  const inView = useInView(ref, { once: true, margin: '-80px' })
  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 28 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.7, delay, ease: [0.16, 1, 0.3, 1] }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

function SectionHeader({ eyebrow, title, sub, center = false }: { eyebrow: string; title: string; sub?: string; center?: boolean }) {
  return (
    <Reveal className={`mb-14 max-w-3xl ${center ? 'mx-auto text-center' : ''}`}>
      <span
        className="inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] tracking-[0.2em] uppercase mb-5"
        style={{ borderColor: `${BRAND}40`, background: `${BRAND}14`, color: BRAND }}
      >
        <span className="h-1.5 w-1.5 rounded-full" style={{ background: BRAND }} />
        {eyebrow}
      </span>
      <h2 className="break-keep font-semibold text-white leading-[1.15]" style={{ fontSize: 'clamp(30px, 4.4vw, 52px)', letterSpacing: '-0.035em' }}>
        {title}
      </h2>
      {sub && <p className="mt-5 text-[16px] md:text-[17px] leading-relaxed text-[#8A8480]">{sub}</p>}
    </Reveal>
  )
}

// ── 1. Showcase (bento) ──────────────────────────────────────────────────────

const BENTO = [
  { img: '/marketing/intro-trailer-poster.jpg', tag: 'tile1_tag', title: 'tile1_title', cls: 'md:col-span-2 md:row-span-2', big: true },
  { img: '/samples/features/source-structuring/01.webp', tag: 'tile2_tag', title: 'tile2_title', cls: '' },
  { img: '/samples/features/scene-script/01.webp', tag: 'tile3_tag', title: 'tile3_title', cls: '' },
  { img: '/samples/features/draft-output/03.webp', tag: 'tile4_tag', title: 'tile4_title', cls: '' },
  { img: '/samples/features/draft-output/06.webp', tag: 'tile5_tag', title: 'tile5_title', cls: '' },
  { img: '/marketing/intro-series-poster.jpg', tag: 'tile6_tag', title: 'tile6_title', cls: 'md:col-span-4' },
] as const

function Showcase({ t }: { t: T }) {
  const k = (s: string) => `mithril_home_v2_${s}` as TranslationKey
  return (
    <section id="features" className="pt-16 pb-24 px-6 md:px-10">
      <div className="max-w-6xl mx-auto">
        <SectionHeader eyebrow={t(k('showcase_eyebrow'))} title={t(k('showcase_title'))} sub={t(k('showcase_sub'))} />
        <div className="grid grid-cols-1 md:grid-cols-4 md:auto-rows-[200px] gap-4">
          {BENTO.map((b, i) => (
            <Reveal key={b.tag} delay={i * 0.06} className={`${b.cls} min-h-[220px]`}>
              <div className="group relative h-full w-full overflow-hidden rounded-3xl border border-white/[0.08] bg-[#0F0E0E]">
                <Image
                  src={b.img}
                  alt=""
                  fill
                  sizes="(max-width: 768px) 100vw, 50vw"
                  className="object-cover transition-transform duration-700 group-hover:scale-[1.06]"
                />
                <span className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/20 to-transparent" />
                <span
                  className="absolute left-4 top-4 rounded-full px-3 py-1 text-[11px] font-medium backdrop-blur-md"
                  style={{ background: 'rgba(0,0,0,0.45)', color: '#fff', border: '1px solid rgba(255,255,255,0.18)' }}
                >
                  {t(k(b.tag))}
                </span>
                <div className="absolute inset-x-0 bottom-0 p-5 md:p-6">
                  <h3 className={`break-keep font-semibold text-white leading-snug ${'big' in b ? 'text-[22px] md:text-[28px]' : 'text-[16px] md:text-[18px]'}`}>
                    {t(k(b.title))}
                  </h3>
                </div>
                <span
                  className="pointer-events-none absolute inset-0 rounded-3xl opacity-0 transition-opacity duration-300 group-hover:opacity-100"
                  style={{ boxShadow: `inset 0 0 0 1px ${BRAND}99` }}
                />
              </div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  )
}

// ── 2. Feature rows (zigzag) ─────────────────────────────────────────────────

const FEATURE_ROWS = [
  { n: 1, imgs: ['/samples/features/source-structuring/02.webp', '/samples/features/source-structuring/03.webp', '/samples/features/source-structuring/04.webp'], accent: '#619CD1' },
  { n: 2, imgs: ['/samples/features/scene-script/01.webp', '/samples/features/scene-script/02.webp', '/samples/features/scene-script/03.webp'], accent: '#8B5CF6' },
  { n: 3, imgs: ['/samples/features/draft-output/01.webp', '/samples/features/draft-output/04.webp', '/samples/features/draft-output/07.webp'], accent: '#0EA5E9' },
] as const

function FeatureRows({ t }: { t: T }) {
  const k = (s: string) => `mithril_home_v2_${s}` as TranslationKey
  return (
    <section className="pb-28 px-6 md:px-10">
      <div className="max-w-6xl mx-auto space-y-24 md:space-y-32">
        {FEATURE_ROWS.map((f, i) => {
          const reversed = i % 2 === 1
          return (
            <div key={f.n} className="grid grid-cols-1 md:grid-cols-2 items-center gap-10 md:gap-16">
              <Reveal className={reversed ? 'md:order-2' : ''}>
                <span className="text-[13px] font-semibold tracking-widest" style={{ color: f.accent }}>
                  0{f.n}
                </span>
                <h3 className="break-keep mt-3 text-white font-semibold leading-tight" style={{ fontSize: 'clamp(26px, 3.2vw, 38px)', letterSpacing: '-0.03em' }}>
                  {t(k(`feat${f.n}_title`))}
                </h3>
                <p className="mt-4 text-[16px] leading-relaxed text-[#8A8480] max-w-md">{t(k(`feat${f.n}_desc`))}</p>
                <ul className="mt-6 flex flex-wrap gap-2">
                  {[1, 2, 3].map((b) => (
                    <li
                      key={b}
                      className="rounded-full border px-3.5 py-1.5 text-[13px]"
                      style={{ borderColor: `${f.accent}40`, background: `${f.accent}12`, color: '#E8E8E8' }}
                    >
                      {t(k(`feat${f.n}_b${b}`))}
                    </li>
                  ))}
                </ul>
              </Reveal>

              <Reveal delay={0.1} className={reversed ? 'md:order-1' : ''}>
                <div
                  className="relative aspect-[4/3] rounded-[28px] border border-white/[0.08] p-3"
                  style={{ background: `radial-gradient(90% 90% at 70% 0%, ${f.accent}30 0%, transparent 60%), #0C0B0B` }}
                >
                  <div className="relative h-full w-full overflow-hidden rounded-2xl">
                    <Image src={f.imgs[0]} alt="" fill sizes="(max-width: 768px) 100vw, 560px" className="object-cover" />
                  </div>
                  <div className="absolute -bottom-6 -right-2 md:-right-6 w-[38%] aspect-[4/3] overflow-hidden rounded-xl border-2 border-[#0C0B0B] shadow-2xl">
                    <Image src={f.imgs[1]} alt="" fill sizes="220px" className="object-cover" />
                  </div>
                  <div className="absolute -top-5 -left-2 md:-left-6 w-[30%] aspect-[4/3] overflow-hidden rounded-xl border-2 border-[#0C0B0B] shadow-2xl">
                    <Image src={f.imgs[2]} alt="" fill sizes="180px" className="object-cover" />
                  </div>
                </div>
              </Reveal>
            </div>
          )
        })}
      </div>
    </section>
  )
}

// ── 3. Workflow ──────────────────────────────────────────────────────────────

function Workflow({ t }: { t: T }) {
  const k = (s: string) => `mithril_home_v2_${s}` as TranslationKey
  return (
    <section id="how-it-works" className="py-28 px-6 md:px-10 border-t border-white/[0.06]">
      <div className="max-w-6xl mx-auto">
        <SectionHeader center eyebrow={t(k('flow_eyebrow'))} title={t(k('flow_title'))} sub={t(k('flow_sub'))} />

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
          {[1, 2, 3, 4, 5].map((n, i) => (
            <Reveal key={n} delay={i * 0.07}>
              <div className="relative h-full rounded-2xl border border-white/[0.08] bg-[#0F0E0E] p-6">
                <div
                  className="mb-5 flex h-10 w-10 items-center justify-center rounded-full text-[14px] font-semibold"
                  style={{ background: `${BRAND}1f`, color: BRAND, border: `1px solid ${BRAND}55` }}
                >
                  {n}
                </div>
                <h3 className="text-[17px] font-semibold text-white mb-2">{t(k(`flow${n}_title`))}</h3>
                <p className="text-[14px] leading-relaxed text-[#8A8480]">{t(k(`flow${n}_desc`))}</p>
                {n < 5 && (
                  <span className="hidden lg:block absolute top-[42px] -right-[10px] h-px w-4" style={{ background: `${BRAND}66` }} />
                )}
              </div>
            </Reveal>
          ))}
        </div>

        <Reveal delay={0.1} className="mt-14">
          <div
            className="relative overflow-hidden rounded-[28px] border p-3 md:p-4"
            style={{
              borderColor: `${BRAND}33`,
              background: `radial-gradient(120% 140% at 50% -20%, ${BRAND}2e 0%, transparent 55%), #0C0B0B`,
            }}
          >
            <div className="flex items-center gap-1.5 px-2 pb-3">
              <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
              <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
              <span className="h-2.5 w-2.5 rounded-full bg-white/15" />
              <span className="ml-3 text-[11px] tracking-[0.2em] uppercase" style={{ color: BRAND }}>
                {t('mithril_home_watch_pipeline')}
              </span>
            </div>
            <div className="relative overflow-hidden rounded-2xl" style={{ aspectRatio: '16 / 9' }}>
              <video
                className="absolute inset-0 h-full w-full object-contain bg-black"
                autoPlay
                muted
                loop
                playsInline
                preload="metadata"
                poster={HOW_IT_WORKS_POSTER}
              >
                <source src={HOW_IT_WORKS_VIDEO} type="video/mp4" />
              </video>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  )
}

// ── 4. Who it's for (tabs) ───────────────────────────────────────────────────

const AUDIENCE_TABS = [
  { n: 1, imgs: ['/samples/thumbnails/내 딸이 검술 천재.webp', '/samples/thumbnails/레벨업하는 무신님.webp', '/samples/thumbnails/이세계의 정령사가 되었다.webp'] },
  { n: 2, imgs: ['/samples/thumbnails/리더-읽는 자.webp', '/samples/thumbnails/전생의 프로가 꿀 빠는 법.webp', '/samples/thumbnails/손님.jpg'] },
  { n: 3, imgs: ['/samples/thumbnails/맛있는 스캔들.jpg', '/samples/thumbnails/마성의 신입사원.jpg', '/samples/thumbnails/주인공들이 동물센터로 쳐들어왔다.jpg'] },
] as const

function Audience({ t }: { t: T }) {
  const k = (s: string) => `mithril_home_v2_${s}` as TranslationKey
  const [active, setActive] = useState(0)
  const cur = AUDIENCE_TABS[active]
  return (
    <section id="for-who" className="py-28 px-6 md:px-10">
      <div className="max-w-6xl mx-auto">
        <SectionHeader center eyebrow={t(k('who_eyebrow'))} title={t(k('who_title'))} />

        <Reveal>
          <div role="tablist" className="mx-auto mb-10 flex w-fit max-w-full flex-wrap justify-center gap-1 rounded-full border border-white/[0.08] bg-[#0F0E0E] p-1.5">
            {AUDIENCE_TABS.map((a, i) => (
              <button
                key={a.n}
                role="tab"
                aria-selected={active === i}
                type="button"
                onClick={() => setActive(i)}
                className={`rounded-full px-5 py-2 text-[14px] font-medium transition-colors ${
                  active === i ? 'text-white' : 'text-[#8A8480] hover:text-white'
                }`}
                style={active === i ? { background: BRAND } : undefined}
              >
                {t(k(`who${a.n}_label`))}
              </button>
            ))}
          </div>

          <div className="overflow-hidden rounded-[28px] border border-white/[0.08] bg-[#0C0B0B]">
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={active}
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -8 }}
                transition={{ duration: 0.3 }}
                className="grid grid-cols-1 md:grid-cols-2"
              >
                <div className="flex flex-col justify-center p-8 md:p-12">
                  <h3 className="break-keep text-white font-semibold leading-tight" style={{ fontSize: 'clamp(24px, 3vw, 34px)', letterSpacing: '-0.03em' }}>
                    {t(k(`who${cur.n}_title`))}
                  </h3>
                  <p className="mt-4 text-[16px] leading-relaxed text-[#8A8480]">{t(k(`who${cur.n}_desc`))}</p>
                  <p className="mt-6 inline-flex items-center gap-2 text-[14px]" style={{ color: BRAND }}>
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: BRAND }} />
                    {t(k(`who${cur.n}_outcome`))}
                  </p>
                </div>
                <div className="relative min-h-[280px] md:min-h-[380px] bg-[radial-gradient(90%_90%_at_30%_0%,rgba(97,156,209,0.22),transparent_60%)]">
                  <div className="absolute inset-0 flex items-center justify-center gap-3 p-6 md:p-10">
                    {cur.imgs.map((src, i) => (
                      <div
                        key={src}
                        className="relative w-1/3 max-w-[150px] aspect-[3/4] overflow-hidden rounded-xl border border-white/10 shadow-2xl"
                        style={{ transform: `translateY(${i === 1 ? '-14px' : '14px'})` }}
                      >
                        <Image src={src} alt="" fill sizes="150px" className="object-cover" />
                      </div>
                    ))}
                  </div>
                </div>
              </motion.div>
            </AnimatePresence>
          </div>
        </Reveal>
      </div>
    </section>
  )
}

export default function HomeShowcase({ t }: { t: T }) {
  return (
    <>
      <Showcase t={t} />
      <FeatureRows t={t} />
      <Workflow t={t} />
      <Audience t={t} />
    </>
  )
}
