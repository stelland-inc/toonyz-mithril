'use client'

import { motion, AnimatePresence, useInView, useScroll, useTransform, useMotionTemplate } from 'framer-motion'
import Link from 'next/link'
import Image from 'next/image'
import { useRouter } from 'next/navigation'
import { useRef, useState, useEffect } from 'react'
import { createPortal } from 'react-dom'
import { Instrument_Sans } from 'next/font/google'
import localFont from 'next/font/local'
import { useMithrilAuth } from '@/components/Mithril/auth'
import { createProject } from '@/components/Mithril/services/firestore'
import { savePipelineSettings } from '@/components/Mithril/services/firestore/pipelineSettings'
import { translate, interpolate, type TranslationKey } from '@/lib/i18n'
import type { Language } from '@/components/Types'
import { isMockPipelineEnabled } from '@/components/Mithril/Studio/mockPipeline'
import type { AspectRatio } from '@/components/Mithril/VideoGenerator/providers/types'
import { ALL_STYLE_IDS, getStyleEntry } from '@/lib/ai/directing-style'
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from '@/components/Mithril/Studio/styleConfig'
import VisualStylePackGrid from '@/components/Mithril/Studio/VisualStylePackGrid'
import { BorderBeam } from 'border-beam'
import { Button } from '@/components/shadcnUI/Button'
import { Marquee } from '@/components/magicui/marquee'
import GlassButton from '@/components/GlassButton'
import SideNav from '@/components/Mithril/SideNav'

const instrumentSans = Instrument_Sans({ subsets: ['latin'], weight: ['400', '500', '600', '700'], style: ['normal', 'italic'] })
const cinzel = instrumentSans
const dmSans = instrumentSans
// Variable font (weight 200-700 in one file) — section display headings.
const clashDisplay = localFont({ src: '../fonts/ClashDisplay/ClashDisplay-Variable.woff2', display: 'swap' })
// Hero title only ("Story In, Moving Out.") — licensed for this org's private repo/site use.
const heroTitleFont = localFont({ src: '../fonts/LastikFreeFont/LastikFreeFont-Free.woff2', display: 'swap' })
const exo2 = clashDisplay

// ── Cover art infinite scroll columns ──────────────────────────────────────

const THUMBNAILS = [
  '/samples/thumbnails/내 딸이 검술 천재.webp',
  '/samples/thumbnails/리더-읽는 자.webp',
  '/samples/thumbnails/손님.jpg',
  '/samples/thumbnails/전생의 프로가 꿀 빠는 법.webp',
  '/samples/thumbnails/맛있는 스캔들.jpg',
  '/samples/thumbnails/마성의 신입사원.jpg',
  '/samples/thumbnails/이세계의 정령사가 되었다.webp',
  '/samples/thumbnails/레벨업하는 무신님.webp',
  '/samples/thumbnails/주인공들이 동물센터로 쳐들어왔다.jpg',
  '/samples/thumbnails/언니의인생을연기중입니다.jpg',
]

const COLS: number[][] = [
  [0, 3, 6, 9, 1, 4, 7],
  [2, 5, 8, 0, 3, 6, 9],
  [1, 4, 7, 2, 5, 8, 0],
  [6, 9, 2, 5, 1, 4, 7],
]
const DURATIONS = [28, 22, 32, 25]
const ITEM_H = 192

// Marketing assets served from the public videos CloudFront distribution
const VIDEOS_CDN = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || 'd3uvbun1kv4j3g.cloudfront.net'
const HOW_IT_WORKS_VIDEO = `https://${VIDEOS_CDN}/marketing/how-it-works/${encodeURIComponent('미스릴 가이드 영상.mp4')}`
// Local static frame — the source video is ~120MB, so without this the demo
// player sits blank for several seconds while it buffers before first paint.
const HOW_IT_WORKS_POSTER = '/marketing/how-it-works-poster.jpg'

function ScrollColumn({ indices, duration, reversed }: { indices: number[]; duration: number; reversed?: boolean }) {
  const totalH = indices.length * (ITEM_H + 8)
  return (
    <div className="relative overflow-hidden flex-1" style={{ height: '100vh' }}>
      <motion.div
        className="flex flex-col gap-2 will-change-transform"
        animate={{ y: reversed ? [-totalH, 0] : [0, -totalH] }}
        transition={{ duration, repeat: Infinity, ease: 'linear' }}
      >
        {[...indices, ...indices].map((idx, i) => (
          <div key={i} className="flex-shrink-0 rounded-xl overflow-hidden" style={{ height: ITEM_H }}>
            <Image
              src={THUMBNAILS[idx]}
              alt=""
              width={180}
              height={ITEM_H}
              className="object-cover w-full h-full"
            />
          </div>
        ))}
      </motion.div>
    </div>
  )
}

// ── Fade-in on scroll ───────────────────────────────────────────────────────

function FadeIn({ children, delay = 0, className = '' }: { children: React.ReactNode; delay?: number; className?: string }) {
  const ref = useRef(null)
  const inView = useInView(ref, { once: true, margin: '-80px' })
  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 28 }}
      animate={inView ? { opacity: 1, y: 0 } : {}}
      transition={{ duration: 0.75, delay, ease: [0.16, 1, 0.3, 1] }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

// ── Data ────────────────────────────────────────────────────────────────────

const FEATURES = [
  {
    titleKey: 'mithril_home_feature1_title',
    descKey: 'mithril_home_feature1_desc',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} className="w-5 h-5">
        <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6A2.25 2.25 0 016 3.75h2.25A2.25 2.25 0 0110.5 6v2.25a2.25 2.25 0 01-2.25 2.25H6a2.25 2.25 0 01-2.25-2.25V6zM3.75 15.75A2.25 2.25 0 016 13.5h2.25a2.25 2.25 0 012.25 2.25V18a2.25 2.25 0 01-2.25 2.25H6A2.25 2.25 0 013.75 18v-2.25zM13.5 6a2.25 2.25 0 012.25-2.25H18A2.25 2.25 0 0120.25 6v2.25A2.25 2.25 0 0118 10.5h-2.25a2.25 2.25 0 01-2.25-2.25V6zM13.5 15.75a2.25 2.25 0 012.25-2.25H18a2.25 2.25 0 012.25 2.25V18A2.25 2.25 0 0118 20.25h-2.25A2.25 2.25 0 0113.5 18v-2.25z" />
      </svg>
    ),
    accent: '#619CD1',
    glow: 'rgba(97,156,209,0.2)',
    formatKeys: ['mithril_home_feature1_fmt1', 'mithril_home_feature1_fmt2', 'mithril_home_feature1_fmt3', 'mithril_home_feature1_fmt4'],
    previewImages: [
      '/samples/features/source-structuring/01.webp',
      '/samples/features/source-structuring/02.webp',
      '/samples/features/source-structuring/03.webp',
      '/samples/features/source-structuring/04.webp',
    ],
  },
  {
    titleKey: 'mithril_home_feature2_title',
    descKey: 'mithril_home_feature2_desc',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} className="w-5 h-5">
        <path strokeLinecap="round" strokeLinejoin="round" d="M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09z" />
      </svg>
    ),
    accent: '#7C3AED',
    glow: 'rgba(124,58,237,0.2)',
    formatKeys: ['mithril_home_feature2_fmt1', 'mithril_home_feature2_fmt2', 'mithril_home_feature2_fmt3', 'mithril_home_feature2_fmt4'],
    previewImages: [
      '/samples/features/scene-script/01.webp',
      '/samples/features/scene-script/02.webp',
      '/samples/features/scene-script/03.webp',
    ],
  },
  {
    titleKey: 'mithril_home_feature3_title',
    descKey: 'mithril_home_feature3_desc',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.5} className="w-5 h-5">
        <path strokeLinecap="round" strokeLinejoin="round" d="M3.375 19.5h17.25m-17.25 0a1.125 1.125 0 01-1.125-1.125M3.375 19.5h7.5c.621 0 1.125-.504 1.125-1.125m-9.75 0V5.625m0 12.75v-1.5c0-.621.504-1.125 1.125-1.125m18.375 2.625V5.625m0 12.75c0 .621-.504 1.125-1.125 1.125m1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125m0 3.75h-7.5A1.125 1.125 0 0112 18.375m9.75-12.75c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125m19.5 0v1.5c0 .621-.504 1.125-1.125 1.125M2.25 5.625v1.5c0 .621.504 1.125 1.125 1.125m0 0h17.25m-17.25 0h7.5c.621 0 1.125.504 1.125 1.125M3.375 8.25c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375z" />
      </svg>
    ),
    accent: '#0EA5E9',
    glow: 'rgba(14,165,233,0.2)',
    formatKeys: ['mithril_home_feature3_fmt1', 'mithril_home_feature3_fmt2', 'mithril_home_feature3_fmt3', 'mithril_home_feature3_fmt4'],
    previewImages: [
      '/samples/features/draft-output/01.webp',
      '/samples/features/draft-output/02.webp',
      '/samples/features/draft-output/03.webp',
      '/samples/features/draft-output/04.webp',
      '/samples/features/draft-output/05.webp',
      '/samples/features/draft-output/06.webp',
      '/samples/features/draft-output/07.webp',
    ],
  },
] as const

const STEPS = [
  { n: '01', titleKey: 'mithril_home_step1_title', descKey: 'mithril_home_step1_desc' },
  { n: '02', titleKey: 'mithril_home_step2_title', descKey: 'mithril_home_step2_desc' },
  { n: '03', titleKey: 'mithril_home_step3_title', descKey: 'mithril_home_step3_desc' },
  { n: '04', titleKey: 'mithril_home_step4_title', descKey: 'mithril_home_step4_desc' },
  { n: '05', titleKey: 'mithril_home_step5_title', descKey: 'mithril_home_step5_desc' },
] as const

const AUDIENCES = [
  { labelKey: 'mithril_home_audience1_label', descKey: 'mithril_home_audience1_desc', icon: '✦' },
  { labelKey: 'mithril_home_audience2_label', descKey: 'mithril_home_audience2_desc', icon: '✦' },
  { labelKey: 'mithril_home_audience3_label', descKey: 'mithril_home_audience3_desc', icon: '✦' },
] as const

// Priced per finished delivery — the two B2B production formats
const B2B_ITEMS = [
  { nameKey: 'mithril_home_b2b1_name', descKey: 'mithril_home_b2b1_desc', price: '$250' },
  { nameKey: 'mithril_home_b2b2_name', descKey: 'mithril_home_b2b2_desc', price: '$700–1,000' },
] as const

const CONTACT: { labelKey: TranslationKey; value: string; href?: string }[] = [
  { labelKey: 'mithril_home_contact_call', value: '+82 2-6952-7933', href: 'tel:+82269527933' },
  { labelKey: 'mithril_home_contact_email', value: 'hello@stelland.io', href: 'mailto:hello@stelland.io' },
  { labelKey: 'mithril_home_contact_office', value: '12th Floor, 503 Teheran-ro, Gangnam-gu, Seoul' },
]

// ── Hero chat mockup: typewriter cycling randomly between KO/EN prompts ─────

const HERO_CHAT_PROMPTS = [
  '웹소설을 업로드하거나 스토리 아이디어를 입력하세요. 미쓰릴이 기획하고 영상을 제작합니다.',
  'Upload a web novel or enter your story idea. Mithril plans it and produces the video.',
]

// Mirrors the real Stage 1 (ID Converter) options — src/components/Mithril/IdConverter.tsx
const QUICKSTART_DURATIONS = [
  { value: '30s', labelKey: 'mithril_home_duration_30s' },
  { value: '60s', labelKey: 'mithril_home_duration_60s' },
  { value: '90s', labelKey: 'mithril_home_duration_90s' },
] as const
const QUICKSTART_EPISODE_DEFAULT = 8

// Values match the provider ids in VideoGenerator/providers/index.ts's registry —
// Stage 7 (VideoGenerator) reads this back as its initial provider via pipelineSettings.
const MODEL_OPTIONS = [
  { value: 'seedance', label: 'Seedance 2.5' },
  { value: 'veo3', label: 'Veo 3' },
] as const

function nextRandomIndex(current: number, length: number) {
  if (length <= 1) return 0
  let next = Math.floor(Math.random() * length)
  while (next === current) next = Math.floor(Math.random() * length)
  return next
}

/** Cycles the hero chat box's placeholder between KO/EN prompts, typewriter-style. */
function useHeroChatPlaceholder() {
  const [text, setText] = useState('')
  const [promptIndex, setPromptIndex] = useState(() => Math.floor(Math.random() * HERO_CHAT_PROMPTS.length))

  useEffect(() => {
    let charIndex = 0
    let timeout: ReturnType<typeof setTimeout>
    const full = HERO_CHAT_PROMPTS[promptIndex]

    const type = () => {
      charIndex++
      setText(full.slice(0, charIndex))
      timeout = charIndex < full.length
        ? setTimeout(type, 34)
        : setTimeout(() => { setText(''); setPromptIndex(i => nextRandomIndex(i, HERO_CHAT_PROMPTS.length)) }, 2600)
    }
    timeout = setTimeout(type, 34)
    return () => clearTimeout(timeout)
  }, [promptIndex])

  return text
}

// ── Side menu ─────────────────────────────────────────────────────────────

type SideNavIcon = 'book' | 'image' | 'layers' | 'play' | 'video' | 'folder'

const SIDE_NAV_ITEMS: { labelKey: TranslationKey; href: string; icon: SideNavIcon }[] = [
  { labelKey: 'mithril_home_side_novel', href: '/projects?category=novel-to-video', icon: 'book' },
  { labelKey: 'mithril_home_side_manga', href: '/projects?category=manga-to-video', icon: 'image' },
  { labelKey: 'mithril_home_side_webtoon', href: '/projects?category=webtoon-to-video', icon: 'layers' },
  { labelKey: 'mithril_home_side_trailer', href: '/projects?category=webnovel-trailer', icon: 'play' },
]


// Display-only aspect ratios for the quickstart popup's picker. 3:4/4:3 aren't
// wired to real generation yet (VideoGenerator's AspectRatio type + Seedance/
// Veo3 provider configs only define "16:9"/"9:16") — picking one still shows
// its shape here, but is clamped back to a supported ratio before it's saved
// to pipeline settings. Drop the clamp once the providers gain real support.
export type DisplayAspectRatio = AspectRatio | '3:4' | '4:3'
const QUICKSTART_ASPECT_RATIOS: { value: DisplayAspectRatio; dims: { w: number; h: number } }[] = [
  { value: '16:9', dims: { w: 16, h: 9 } },
  { value: '9:16', dims: { w: 9, h: 16 } },
  { value: '4:3', dims: { w: 15, h: 11.25 } },
  { value: '3:4', dims: { w: 11.25, h: 15 } },
]

// Small rectangle sized to the actual aspect ratio, so the dropdown trigger
// and its options show the shape at a glance instead of just the "16:9" text.
function AspectRatioIcon({ ratio }: { ratio: DisplayAspectRatio }) {
  const dims = QUICKSTART_ASPECT_RATIOS.find(ar => ar.value === ratio)?.dims ?? { w: 16, h: 9 }
  return (
    <span className="inline-flex items-center justify-center w-5 h-5 shrink-0">
      <span className="rounded-[2px] border-[1.5px] border-current" style={{ width: dims.w, height: dims.h }} />
    </span>
  )
}

// Billing rhythm marker — the one thing that separates the three offers
function Cadence({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span className="w-6 h-px bg-[#619CD160]" />
      <span className={`${cinzel.className} text-[10px] font-bold tracking-[0.28em] uppercase text-[#619CD1]`}>
        {children}
      </span>
    </span>
  )
}

// ── Page ────────────────────────────────────────────────────────────────────

export default function HomePage() {
  const router = useRouter()
  const { user, isAuthenticated, login, register } = useMithrilAuth()
  const heroRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({ target: heroRef, offset: ['start start', 'end start'] })
  const heroOpacity = useTransform(scrollYProgress, [0, 0.8], [1, 0])
  const heroY = useTransform(scrollYProgress, [0, 1], [0, 60])
  // The header is fixed over every section, not just the hero — without this it
  // stays on its hero-only transparent gradient and scrolled content shows
  // through/collides with the nav bar. Solidify it as the hero scrolls away.
  const headerBgOpacity = useTransform(scrollYProgress, [0, 1], [0, 0.96])
  const headerBg = useMotionTemplate`rgba(8,8,8,${headerBgOpacity})`
  const headerBorderOpacity = useTransform(scrollYProgress, [0, 1], [0, 0.08])
  const headerBorderColor = useMotionTemplate`rgba(255,255,255,${headerBorderOpacity})`
  const [mounted, setMounted] = useState(false)
  const [uploadedFile, setUploadedFile] = useState<File | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [isDragOver, setIsDragOver] = useState(false)
  const heroPlaceholder = useHeroChatPlaceholder()
  // Active feature card whose preview slider is revealed (hover on desktop, tap on mobile)
  const [activeFeature, setActiveFeature] = useState<number | null>(null)
  const sliderRef = useRef<HTMLDivElement>(null)
  const scrollSlider = (dir: number) =>
    sliderRef.current?.scrollBy({ left: dir * 460, behavior: 'smooth' })

  // ── Quick-start: chat box → project creation ────────────────────────────
  const [storyText, setStoryText] = useState('')
  const [uploadType, setUploadType] = useState<'novel' | 'chapter'>('novel')
  const [selectedModel, setSelectedModel] = useState<typeof MODEL_OPTIONS[number]['value']>(MODEL_OPTIONS[0].value)
  const [modelMenuOpen, setModelMenuOpen] = useState(false)
  const [modelMenuPos, setModelMenuPos] = useState<{ top: number; left: number } | null>(null)
  const modelButtonRef = useRef<HTMLButtonElement>(null)

  // Portalled to <body> — the chat card clips overflow for its rounded corners, and several
  // ancestor motion.divs apply a CSS transform (for scroll fade/parallax), which would trap a
  // plain `position: fixed` dropdown inside their box instead of the viewport.
  function toggleModelMenu() {
    if (!modelMenuOpen) {
      const rect = modelButtonRef.current?.getBoundingClientRect()
      if (rect) setModelMenuPos({ top: rect.bottom + 8, left: rect.left })
    }
    setModelMenuOpen(v => !v)
  }
  const [quickstartOpen, setQuickstartOpen] = useState(false)
  const [targetDuration, setTargetDuration] = useState<typeof QUICKSTART_DURATIONS[number]['value']>(QUICKSTART_DURATIONS[0].value)
  const [episodeCount, setEpisodeCount] = useState(QUICKSTART_EPISODE_DEFAULT)
  // Mirrors the field's raw text so clearing it to retype doesn't snap back to the
  // default mid-edit — only committed (parseable) values update `episodeCount`,
  // and the display re-syncs to the clamped value on blur.
  const [episodeCountInput, setEpisodeCountInput] = useState(String(QUICKSTART_EPISODE_DEFAULT))
  const [aspectRatio, setAspectRatio] = useState<DisplayAspectRatio>('16:9')
  const [durationMenuOpen, setDurationMenuOpen] = useState(false)
  const [aspectMenuOpen, setAspectMenuOpen] = useState(false)
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(undefined)
  // ── Visual style pack (art-look reference cards, e.g. Vintage / Watercolor) ──
  // Separate from `selectedStyleId` above (camera/directing-grammar preset) —
  // different concepts, different registries, but both resolve to the same
  // project.styleId field, so only one can be active at a time.
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined)
  const visualStylePackOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack)
  // Full 12-pack grid lives in a flyout, not inline — inline at 3 cols x 4 rows
  // it alone is 1200px+ tall, which is what forced the whole quickstart popup
  // to scroll. The popup body now only shows a compact "currently selected"
  // trigger row; the flyout is portalled to <body> (same reasoning as
  // `toggleModelMenu` above) so it can sit to the right of the popup instead
  // of being clipped by the popup's own `overflow-hidden`/`overflow-y-auto`.
  const [styleFlyoutOpen, setStyleFlyoutOpen] = useState(false)
  const [styleFlyoutPos, setStyleFlyoutPos] = useState<{ top: number; left: number; maxHeight: number } | null>(null)
  const styleFlyoutTriggerRef = useRef<HTMLButtonElement>(null)
  const styleFlyoutPanelRef = useRef<HTMLDivElement>(null)

  function computeStyleFlyoutPos() {
    const rect = styleFlyoutTriggerRef.current?.getBoundingClientRect()
    if (!rect) return null
    const panelWidth = 300
    const gap = 12
    const spaceRight = window.innerWidth - rect.right - gap
    if (spaceRight >= panelWidth) {
      return { top: rect.top, left: rect.right + gap, maxHeight: Math.min(window.innerHeight - rect.top - 24, 560) }
    }
    // Not enough room to the right (narrow viewport) — drop below the trigger instead.
    const left = Math.max(12, Math.min(rect.left, window.innerWidth - panelWidth - 12))
    return { top: rect.bottom + 8, left, maxHeight: Math.min(window.innerHeight - rect.bottom - 24, 420) }
  }
  function toggleStyleFlyout() {
    if (!styleFlyoutOpen) {
      const pos = computeStyleFlyoutPos()
      if (pos) setStyleFlyoutPos(pos)
    }
    setStyleFlyoutOpen(v => !v)
  }
  useEffect(() => {
    if (!styleFlyoutOpen) return
    const reposition = () => { const pos = computeStyleFlyoutPos(); if (pos) setStyleFlyoutPos(pos) }
    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (styleFlyoutPanelRef.current?.contains(target)) return
      if (styleFlyoutTriggerRef.current?.contains(target)) return
      setStyleFlyoutOpen(false)
    }
    window.addEventListener('resize', reposition)
    document.addEventListener('mousedown', handlePointerDown)
    return () => {
      window.removeEventListener('resize', reposition)
      document.removeEventListener('mousedown', handlePointerDown)
    }
  }, [styleFlyoutOpen])
  useEffect(() => { if (!quickstartOpen) setStyleFlyoutOpen(false) }, [quickstartOpen])
  const [customInstruction, setCustomInstruction] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [loginOpen, setLoginOpen] = useState(false)
  const [loginEmail, setLoginEmail] = useState('')
  const [loginPassword, setLoginPassword] = useState('')
  const [loginError, setLoginError] = useState<string | null>(null)
  const [loginSubmitting, setLoginSubmitting] = useState(false)
  const pendingSubmitRef = useRef(false)

  // ── Inline sign-up: same modal, toggled from the login form ──────────────
  // Registration always lands in pendingApproval (see /api/mithril/auth/register) —
  // there's no self-serve instant account, so success shows a message instead of
  // logging the user in or continuing any pending quick-start submit.
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login')
  const [registerName, setRegisterName] = useState('')
  const [registerSubmitted, setRegisterSubmitted] = useState(false)

  // ── First-visit intro: trailer vs series choice, over a blurred homepage ──
  // Shown once per browser (localStorage-gated) so a first-time visitor picks
  // their path immediately instead of having to find it in the page below.
  const [introOpen, setIntroOpen] = useState(false)

  useEffect(() => {
    // Local UI/UX preview: always reopen the intro on load so it's easy to
    // re-check repeatedly, instead of the normal once-per-browser gate.
    if (isMockPipelineEnabled()) {
      setIntroOpen(true)
      return
    }
    try {
      if (!localStorage.getItem('mithril_intro_seen')) setIntroOpen(true)
    } catch {
      // Storage unavailable (e.g. private browsing) — just skip the intro.
    }
  }, [])

  function dismissIntro() {
    setIntroOpen(false)
    try {
      localStorage.setItem('mithril_intro_seen', '1')
    } catch {
      // Non-fatal — worst case the intro reappears next visit.
    }
  }

  function chooseTrailerIntro() {
    dismissIntro()
    setSubmitError(null)
    setQuickstartOpen(true)
  }

  // Series (Novel/Manga/Webtoon → Video): goes straight to the existing
  // /mithril/video quickstart chat box (QuickstartChatBox), which already has
  // its own Novel/Webtoon/Manga source tabs, project creation, and auth gate —
  // no separate picker step or project-creation logic needed here.
  function chooseSeriesIntro() {
    dismissIntro()
    router.push('/mithril/video')
  }

  // ── Page language: defaults to English regardless of the site-wide auto-detected
  // language, so this stays a manual EN/KO toggle rather than flipping on IP/browser
  // detection. Shares the same localStorage key as the rest of the site.
  const [pageLanguage, setPageLanguage] = useState<Language>('ko')
  const t = (key: TranslationKey) => translate(key, pageLanguage)

  useEffect(() => {
    const override = localStorage.getItem('language_override')
    if (override === 'en' || override === 'ko') setPageLanguage(override)
  }, [])

  function switchLanguage(lang: Language) {
    setPageLanguage(lang)
    localStorage.setItem('language_override', lang)
  }

  useEffect(() => setMounted(true), [])

  async function createQuickstartProject() {
    if (!user) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const projectId = await createProject({
        name: storyText.trim().slice(0, 40) || 'New project',
        // This is the homepage's "Make a trailer" entry point — it belongs on
        // the reduced webnovel-trailer pipeline (3-step stage rail, character
        // hub sidebar, video-gen → timeline export), not the full text-to-video
        // stepper. useGuidedAdaptation already branches on this projectType to
        // pick 'trailer' adaptation mode, so the rest of the guided flow (in
        // QuickstartIngest.tsx) already expects it.
        projectType: 'webnovel-trailer',
        ownerId: user.id,
        ...(selectedStyleId ? { styleId: selectedStyleId } : visualStyleId ? { styleId: visualStyleId } : {}),
      })
      // Firestore's setDoc rejects explicit `undefined` field values, so only
      // include the optional ones when they actually have a value.
      await savePipelineSettings(projectId, {
        targetDuration,
        videoProvider: selectedModel,
        // 3:4/4:3 aren't real generation ratios yet (see QUICKSTART_ASPECT_RATIOS) —
        // clamp to a supported one so we never persist a value the video
        // providers don't know how to size for.
        aspectRatio: aspectRatio === '16:9' || aspectRatio === '9:16' ? aspectRatio : '16:9',
        ...(uploadType === 'novel' ? { episodeCount } : {}),
        ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
      })
      // sessionStorage has a quota (and can be unavailable in private browsing).
      // Guard it separately from createProject/savePipelineSettings above so a
      // storage failure surfaces as its own error instead of navigating to a
      // quickstart page with no staged text to work from.
      try {
        sessionStorage.setItem(
          `mithril_quickstart_text_${projectId}`,
          JSON.stringify({ text: storyText, fileName: uploadedFile?.name || 'Story text' })
        )
      } catch (storageErr) {
        console.error('Failed to stage quickstart text in sessionStorage:', storageErr)
        setSubmitError(t('mithril_home_error_project_create'))
        setSubmitting(false)
        return
      }
      router.push(`/mithril/quickstart?project=${projectId}`)
    } catch (err) {
      console.error('Failed to start quick project:', err)
      setSubmitError(t('mithril_home_error_project_create'))
      setSubmitting(false)
    }
  }

  function handleSendClick() {
    if (!storyText.trim()) {
      setSubmitError(t('mithril_home_error_no_text'))
      return
    }
    setSubmitError(null)
    setQuickstartOpen(true)
  }

  function handleQuickstartSubmit() {
    if (!storyText.trim()) {
      setSubmitError(t('mithril_home_error_no_text'))
      return
    }
    if (!isAuthenticated) {
      pendingSubmitRef.current = true
      setLoginOpen(true)
      return
    }
    void createQuickstartProject()
  }

  async function handleLoginSubmit() {
    if (!loginEmail.trim() || !loginPassword) {
      setLoginError(t('mithril_home_error_login_fields'))
      return
    }
    setLoginSubmitting(true)
    setLoginError(null)
    try {
      const result = await login(loginEmail.trim(), loginPassword)
      if (!result.success) {
        setLoginError(result.error || t('mithril_home_error_login_failed'))
        return
      }
      setLoginOpen(false)
      setLoginEmail('')
      setLoginPassword('')
    } catch {
      setLoginError(t('mithril_home_error_login_failed'))
    } finally {
      setLoginSubmitting(false)
    }
  }

  async function handleRegisterSubmit() {
    if (!loginEmail.trim() || !loginPassword || !registerName.trim()) {
      setLoginError(t('mithril_home_error_register_fields'))
      return
    }
    if (loginPassword.length < 8) {
      setLoginError(t('mithril_home_error_register_password_length'))
      return
    }
    setLoginSubmitting(true)
    setLoginError(null)
    try {
      const result = await register(loginEmail.trim(), loginPassword, registerName.trim())
      if (!result.success) {
        setLoginError(result.error || t('mithril_home_error_register_failed'))
        return
      }
      // Always pendingApproval — there's no instant account, so just show the
      // confirmation state instead of closing the modal or logging in.
      setRegisterSubmitted(true)
    } catch {
      setLoginError(t('mithril_home_error_register_failed'))
    } finally {
      setLoginSubmitting(false)
    }
  }

  function closeAuthModal() {
    setLoginOpen(false)
    setAuthMode('login')
    setLoginEmail('')
    setLoginPassword('')
    setRegisterName('')
    setLoginError(null)
    setRegisterSubmitted(false)
  }

  function switchAuthMode(mode: 'login' | 'register') {
    setAuthMode(mode)
    setLoginError(null)
    setRegisterSubmitted(false)
  }

  // Once login succeeds while a submit was pending, continue automatically.
  useEffect(() => {
    if (!isAuthenticated) return
    if (pendingSubmitRef.current) {
      pendingSubmitRef.current = false
      void createQuickstartProject()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated])

  async function handleFileSelected(file: File | null) {
    setUploadedFile(file)
    if (!file) return
    try {
      const text = await file.text()
      setStoryText(text)
    } catch {
      // Non-text files (e.g. images) are left for the user to describe via the textarea.
    }
  }

  function handleTextDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setIsDragOver(false)
    const file = e.dataTransfer.files?.[0]
    if (file) void handleFileSelected(file)
  }

  return (
    <div className="bg-[#080808] text-[#E2DED8] overflow-x-hidden md:pl-[230px]">
      <style>{`
        @keyframes grain {
          0%,100%{transform:translate(0,0)}
          10%{transform:translate(-2%,-2%)}
          30%{transform:translate(-1%,1%)}
          50%{transform:translate(-2%,1%)}
          70%{transform:translate(-1%,2%)}
          90%{transform:translate(-2%,-1%)}
        }
        @keyframes glow-pulse {
          0%,100%{opacity:.35;transform:scale(1)}
          50%{opacity:.6;transform:scale(1.06)}
        }
        .no-scrollbar { -ms-overflow-style: none; scrollbar-width: none; }
        .no-scrollbar::-webkit-scrollbar { display: none; }
        html { scroll-behavior: smooth; }
        ::selection { background: #9DCBF5; color: #080808; }
        ::-moz-selection { background: #9DCBF5; color: #080808; }
      `}</style>

      {/* ── Navbar ── */}
      <motion.header
        className="fixed top-0 left-0 right-0 z-50 backdrop-blur-md border-b"
        style={{ background: headerBg, borderColor: headerBorderColor }}
      >
        <div className="relative pl-3 pr-6 md:pl-5 md:pr-10 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5 hover:opacity-80 transition-opacity">
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
            <span className="text-[11px] font-medium tracking-[0.18em] text-[#619CD1] border border-[#619CD140] px-1.5 py-0.5 rounded uppercase">{t('mithril_home_studio_badge')}</span>
          </Link>

          {/* Absolutely centered — with justify-between, a plain middle flex item
              drifts toward whichever side block (logo vs EN/KO + sign-in) is
              narrower, instead of sitting at true center. The header itself spans
              the full viewport (it doesn't share the page's md:pl-[230px] sidebar
              offset), so centering on the header's own width would still sit left
              of the actual visible content area on desktop — account for the
              sidebar there so the nav centers on what's actually visible. */}
          <nav className="hidden md:flex items-center gap-8 text-[15px] text-[#7A7672] absolute left-1/2 -translate-x-1/2 md:left-[calc(230px+(100%-230px)/2-30px)]">
            <a href="#features" className="text-[#9A9490] font-medium hover:text-white transition-colors duration-200">{t('mithril_home_nav_features')}</a>
            <a href="#how-it-works" className="text-[#9A9490] font-medium hover:text-white transition-colors duration-200">{t('mithril_home_nav_how')}</a>
            <a href="#for-who" className="text-[#9A9490] font-medium hover:text-white transition-colors duration-200">{t('mithril_home_nav_for_who')}</a>
            <a href="#pricing" className="text-[#9A9490] font-medium hover:text-white transition-colors duration-200">{t('mithril_home_nav_pricing')}</a>
          </nav>

          <div className="flex items-center gap-3">
            {/* EN/KO toggle */}
            <div className="flex items-center rounded-full border border-white/[0.14] p-0.5 text-[12px] font-medium">
              {(['en', 'ko'] as const).map(lang => (
                <button
                  key={lang}
                  onClick={() => switchLanguage(lang)}
                  aria-pressed={pageLanguage === lang}
                  className={`px-2.5 py-1 rounded-full transition-colors duration-150 ${
                    pageLanguage === lang ? 'bg-[#619CD1] text-white' : 'text-[#7A7672] hover:text-white'
                  }`}
                >
                  {lang === 'en' ? 'EN' : 'KO'}
                </button>
              ))}
            </div>

            <Link
              href="/mithril"
              className="text-[15px] font-semibold px-4 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white transition-all duration-200 hover:shadow-[0_0_20px_rgba(97,156,209,0.4)]"
            >
              {t('mithril_home_nav_sign_in')}
            </Link>
          </div>
        </div>
      </motion.header>

      {/* ── Side menu ── */}
      <SideNav t={t} />

      {/* ── Hero ── */}
      <section ref={heroRef} className="relative min-h-screen pt-16 flex items-center justify-center overflow-hidden">

        {/* Scrolling cover art columns */}
        {mounted && (
          <div className="absolute inset-0 flex gap-2 px-2" style={{ opacity: 0.28 }}>
            {COLS.map((col, i) => (
              <ScrollColumn key={i} indices={col} duration={DURATIONS[i]} reversed={i % 2 === 1} />
            ))}
          </div>
        )}

        {/* Gradient overlays */}
        <div className="absolute inset-0 bg-gradient-to-t from-[#080808] via-[#08080890] to-[#08080850]" />
        <div className="absolute inset-0 bg-gradient-to-r from-[#080808] via-transparent to-[#080808]" />

        {/* Pink ambient glow */}
        <div
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[700px] h-[500px] rounded-full pointer-events-none"
          style={{
            background: 'radial-gradient(ellipse, rgba(97,156,209,0.14) 0%, transparent 68%)',
            animation: 'glow-pulse 7s ease-in-out infinite',
          }}
        />

        {/* Grain */}
        <div
          className="absolute inset-0 pointer-events-none"
          style={{
            opacity: 0.03,
            backgroundImage: `url("data:image/svg+xml,%3Csvg viewBox='0 0 200 200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")`,
            animation: 'grain 0.4s steps(1) infinite',
          }}
        />

        {/* Hero content */}
        <motion.div
          style={{ opacity: heroOpacity, y: heroY }}
          className="relative z-10 text-center px-6 w-full max-w-6xl mx-auto md:right-[50px]"
        >
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.1, ease: [0.16, 1, 0.3, 1] }}
            className="inline-flex items-center gap-2 text-[10px] tracking-[0.28em] uppercase text-[#619CD1] border border-[#619CD128] rounded-full px-4 py-1.5 mb-8 bg-[#619CD10D]"
          >
            <span className="w-1.5 h-1.5 rounded-full bg-[#619CD1] animate-pulse" />
            {t('mithril_home_hero_badge')}
          </motion.div>

          <motion.h1
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 1, delay: 0.2, ease: [0.16, 1, 0.3, 1] }}
            className={`${heroTitleFont.className} leading-[0.92] ${pageLanguage === 'ko' ? 'font-bold' : 'font-extrabold'} text-white mb-6`}
            style={{ fontSize: 'clamp(40px, 7vw, 76px)', letterSpacing: '-0.03em' }}
          >
            {t('mithril_home_hero_title_line1')}<br />
            <em style={{ color: '#619CD1', fontStyle: 'italic' }}>{t('mithril_home_hero_title_emphasis')}</em>
          </motion.h1>

          <motion.p
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.38, ease: [0.16, 1, 0.3, 1] }}
            className={`${dmSans.className} ${
              pageLanguage === 'en' ? 'whitespace-nowrap' : 'text-[14px] md:text-[16px] max-w-2xl'
            } text-[#8A8480] mx-auto mb-10 leading-[1.3] font-light`}
            style={pageLanguage === 'en' ? { fontSize: 'clamp(10px, 2.5vw, 16px)' } : undefined}
          >
            {t('mithril_home_hero_subtitle')}
          </motion.p>

          {/* ── Trailer / Series quick-pick — same two paths as the first-visit intro,
              always visible here as wide horizontal cards instead of a one-time modal. ── */}
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, delay: 0.44, ease: [0.16, 1, 0.3, 1] }}
            className="flex flex-col sm:flex-row items-stretch justify-center gap-4 mb-8"
          >
            <button
              onClick={chooseTrailerIntro}
              className="group flex items-center gap-4 text-left w-full sm:w-[380px] px-6 py-5 rounded-2xl border border-white/[0.14] bg-white/[0.03] hover:border-[#619CD1]/70 hover:bg-[#619CD1]/[0.08] hover:shadow-[0_0_28px_rgba(97,156,209,0.3)] transition-all duration-300"
            >
              <span className="flex-shrink-0 w-11 h-11 rounded-full bg-[#619CD1]/15 text-[#619CD1] flex items-center justify-center group-hover:bg-[#619CD1]/25 transition-colors">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className="w-5 h-5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M5.25 5.653c0-.856.917-1.398 1.667-.986l11.54 6.348a1.125 1.125 0 010 1.971l-11.54 6.347a1.125 1.125 0 01-1.667-.985V5.653z" />
                </svg>
              </span>
              <span>
                <span className={`${dmSans.className} block text-[15px] font-semibold text-white mb-0.5`}>{t('mithril_home_intro_trailer_title')}</span>
                <span className={`${dmSans.className} block text-[12.5px] text-[#8A8480] leading-[1.4]`}>{t('mithril_home_intro_trailer_desc')}</span>
              </span>
            </button>

            <button
              onClick={chooseSeriesIntro}
              className="group flex items-center gap-4 text-left w-full sm:w-[380px] px-6 py-5 rounded-2xl border border-white/[0.14] bg-white/[0.03] hover:border-[#619CD1]/70 hover:bg-[#619CD1]/[0.08] hover:shadow-[0_0_28px_rgba(97,156,209,0.3)] transition-all duration-300"
            >
              <span className="flex-shrink-0 w-11 h-11 rounded-full bg-[#619CD1]/15 text-[#619CD1] flex items-center justify-center group-hover:bg-[#619CD1]/25 transition-colors">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} className="w-5 h-5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M3.375 19.5h17.25m-17.25 0a1.125 1.125 0 01-1.125-1.125M3.375 19.5h7.5c.621 0 1.125-.504 1.125-1.125m-9.75 0V5.625m0 12.75v-1.5c0-.621.504-1.125 1.125-1.125m18.375 2.625V5.625m0 12.75c0 .621-.504 1.125-1.125 1.125m1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125m0 3.75h-7.5A1.125 1.125 0 0112 18.375m9.75-12.75c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125m19.5 0v1.5c0 .621-.504 1.125-1.125 1.125M2.25 5.625v1.5c0 .621.504 1.125 1.125 1.125m0 0h17.25m-17.25 0h7.5c.621 0 1.125.504 1.125 1.125M3.375 8.25c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375z" />
                </svg>
              </span>
              <span>
                <span className={`${dmSans.className} block text-[15px] font-semibold text-white mb-0.5`}>{t('mithril_home_intro_series_title')}</span>
                <span className={`${dmSans.className} block text-[12.5px] text-[#8A8480] leading-[1.4]`}>{t('mithril_home_intro_series_desc')}</span>
              </span>
            </button>
          </motion.div>

          {/* ── Cover art marquee (visual break) with Get Started overlaid on top ── */}
          {/* Full-bleed: breaks out of the max-w-6xl hero container to span the full viewport width */}
          <div className="relative left-1/2 -translate-x-1/2 w-screen py-4 overflow-hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.8, delay: 0.46 }}
            >
              <Marquee pauseOnHover repeat={4} className="[--duration:36s] [--gap:0.5rem]">
                {THUMBNAILS.map((src, i) => (
                  <div key={i} className="flex-shrink-0 rounded-xl overflow-hidden" style={{ width: 80, height: 108 }}>
                    <Image
                      src={src}
                      alt=""
                      width={80}
                      height={108}
                      className="object-cover w-full h-full opacity-40 hover:opacity-70 transition-opacity duration-300"
                    />
                  </div>
                ))}
              </Marquee>
            </motion.div>

            {/* Darken backdrop — sized to the marquee wrapper itself, same width as the hero container */}
            <div className="absolute inset-0 w-full bg-gradient-to-b from-[#080808]/70 via-[#080808]/35 to-[#080808]/70 pointer-events-none" />

            {/* Overlay: CTA buttons float on top of the marquee */}
            <motion.div
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.7, delay: 0.52 }}
              className="absolute inset-0 w-full flex flex-col sm:flex-row items-center justify-center gap-3 pointer-events-none [&>*]:pointer-events-auto"
            >
              <Link
                href="/mithril"
                className="relative group flex items-center gap-2.5 px-7 py-3.5 bg-[#619CD1] hover:bg-[#4A85BA] text-white rounded-xl text-[14px] font-semibold transition-all duration-200 hover:shadow-[0_0_32px_rgba(97,156,209,0.45)] hover:-translate-y-0.5"
              >
                {t('mithril_home_cta_get_started')}
                <svg className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M13.5 4.5L21 12m0 0l-7.5 7.5M21 12H3" />
                </svg>
              </Link>
              <GlassButton
                href="#how-it-works"
                className="px-7 py-3 opacity-90 hover:opacity-100"
                labelClassName="text-[14px] font-medium normal-case tracking-normal text-white/90"
              >
                {t('mithril_home_cta_how_it_works')}
              </GlassButton>
            </motion.div>
          </div>
        </motion.div>

        {/* Scroll cue */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 1.4 }}
          className="absolute bottom-8 left-1/2 -translate-x-1/2 flex flex-col items-center gap-2"
        >
          <motion.div
            animate={{ y: [0, 7, 0] }}
            transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
            className="w-px h-10 bg-gradient-to-b from-[#619CD140] to-transparent"
          />
        </motion.div>
      </section>

      {/* ── First-visit intro: trailer vs series choice over a blurred homepage ──
          Portalled to <body> — several ancestor motion.divs in the hero apply a CSS
          transform (for scroll fade/parallax), which would trap a plain
          `position: fixed` overlay inside their box instead of the viewport (same
          issue the model dropdown menu above solves the same way). z-[200] keeps it
          above the homepage, but still below the quickstart/login modals (z-100/110)
          it can hand off to, so a mid-transition crossfade never shows the intro
          overlay covering the modal it just opened. */}
      {mounted && createPortal(
      <AnimatePresence>
        {introOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[90] flex items-center justify-center bg-[#080808]/50 backdrop-blur-sm px-6"
            onClick={dismissIntro}
          >
            <motion.div
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 16, scale: 0.98 }}
              transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
              onClick={(e) => e.stopPropagation()}
              className="relative w-full max-w-5xl rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
            >
              <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="absolute top-5 left-6 h-4 w-auto z-10" />

              <button
                onClick={dismissIntro}
                aria-label="Close"
                className="absolute top-5 right-5 w-9 h-9 flex items-center justify-center rounded-full text-white/40 hover:text-white hover:bg-white/[0.06] transition-colors"
              >
                ✕
              </button>

              <div className="px-10 pt-11 pb-10">
                <h3 className={`${exo2.className} text-[26px] font-semibold text-white mb-2`}>{t('mithril_home_intro_heading')}</h3>
                <p className={`${dmSans.className} text-[14px] text-[#8A8480] mb-8`}>{t('mithril_home_intro_subheading')}</p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  <button
                    onClick={chooseTrailerIntro}
                    className="group text-left rounded-xl border border-white/[0.14] hover:border-[#619CD1]/70 bg-white/[0.02] hover:bg-[#619CD1]/[0.12] hover:shadow-[0_0_28px_rgba(97,156,209,0.35)] hover:scale-[1.02] transition-all duration-300 ease-out overflow-hidden"
                  >
                    <video
                      src="/images/동물센터.mp4"
                      className="w-full aspect-video object-cover bg-black"
                      autoPlay
                      muted
                      loop
                      playsInline
                    />
                    <div className="p-7">
                      <p className={`${dmSans.className} text-[18px] font-semibold text-white mb-1.5`}>{t('mithril_home_intro_trailer_title')}</p>
                      <p className={`${dmSans.className} text-[13px] text-[#8A8480] leading-[1.5]`}>{t('mithril_home_intro_trailer_desc')}</p>
                    </div>
                  </button>

                  <button
                    onClick={chooseSeriesIntro}
                    className="group text-left rounded-xl border border-white/[0.14] hover:border-[#619CD1]/70 bg-white/[0.02] hover:bg-[#619CD1]/[0.12] hover:shadow-[0_0_28px_rgba(97,156,209,0.35)] hover:scale-[1.02] transition-all duration-300 ease-out overflow-hidden"
                  >
                    <video
                      src="/images/팔찌의%20주인.mp4"
                      className="w-full aspect-video object-cover bg-black"
                      autoPlay
                      muted
                      loop
                      playsInline
                    />
                    <div className="p-7">
                      <p className={`${dmSans.className} text-[18px] font-semibold text-white mb-1.5`}>{t('mithril_home_intro_series_title')}</p>
                      <p className={`${dmSans.className} text-[13px] text-[#8A8480] leading-[1.5]`}>{t('mithril_home_intro_series_desc')}</p>
                    </div>
                  </button>
                </div>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>,
      document.body
      )}

      {/* ── Quick-start popup: Stage 1 inputs before creating the project ── */}
      <AnimatePresence>
        {quickstartOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
            onClick={() => !submitting && setQuickstartOpen(false)}
          >
            <motion.div
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 16, scale: 0.98 }}
              transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-[750px] rounded-xl border border-white/[0.14] bg-[#0E0E0E] text-white shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
            >
              <div className="px-6 pt-6 pb-5 border-b border-white/[0.08]">
                <h3 className={`${exo2.className} text-[18px] font-semibold text-white`}>{t('mithril_home_quickstart_title')}</h3>
                <p className={`${dmSans.className} text-[13px] text-[#8A8480] mt-1`}>{t('mithril_home_quickstart_subtitle')}</p>
              </div>

              <div className="px-6 py-5 flex flex-col gap-5 max-h-[60vh] overflow-y-auto">
                <div>
                  <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_text_label')}</p>

                  {uploadedFile ? (
                    <div className="flex items-center gap-3 px-3.5 py-3 rounded-lg border border-white/[0.14] bg-white/[0.03]">
                      <div className="w-8 h-8 rounded-md bg-[#619CD1]/15 flex items-center justify-center text-[#619CD1] flex-shrink-0">
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                          <polyline points="14 2 14 8 20 8" />
                        </svg>
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className={`${dmSans.className} text-[13px] text-white truncate`}>{uploadedFile.name}</p>
                        <p className={`${dmSans.className} text-[11px] text-white/40`}>{(uploadedFile.size / 1024).toFixed(0)} KB</p>
                      </div>
                      <button
                        onClick={() => { setUploadedFile(null); setStoryText(''); if (fileInputRef.current) fileInputRef.current.value = '' }}
                        className="text-white/40 hover:text-white flex-shrink-0 p-1"
                        aria-label={t('mithril_home_quickstart_remove_file')}
                      >
                        ✕
                      </button>
                    </div>
                  ) : (
                    <BorderBeam size="line" colorVariant="ocean" theme="dark" strength={0.6} active={!storyText.trim()} borderRadius={8}>
                      <div
                        onDragOver={(e) => { e.preventDefault(); setIsDragOver(true) }}
                        onDragLeave={() => setIsDragOver(false)}
                        onDrop={handleTextDrop}
                        className={`relative rounded-lg border transition-colors duration-150 ${
                          isDragOver ? 'border-[#619CD1] bg-[#619CD1]/[0.06]' : 'border-white/[0.14] bg-white/[0.03] focus-within:border-[#619CD1]/60'
                        }`}
                      >
                        <textarea
                          value={storyText}
                          onChange={(e) => setStoryText(e.target.value)}
                          placeholder={t('mithril_home_quickstart_text_placeholder')}
                          rows={3}
                          className={`${dmSans.className} w-full resize-none bg-transparent px-3.5 pt-3 pb-2 text-[13px] text-white placeholder:text-white/25 outline-none`}
                        />
                        <div className="flex items-center justify-between px-3.5 pb-2.5 pt-1 border-t border-white/[0.06]">
                          <span className={`${dmSans.className} text-[11px] text-white/25`}>{t('mithril_home_quickstart_dropzone_hint')}</span>
                          <button
                            type="button"
                            onClick={() => fileInputRef.current?.click()}
                            className={`${dmSans.className} flex items-center gap-1.5 text-[12px] text-white/50 hover:text-white transition-colors`}
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                              <polyline points="17 8 12 3 7 8" />
                              <line x1="12" y1="3" x2="12" y2="15" />
                            </svg>
                            {t('mithril_home_quickstart_upload_file')}
                          </button>
                        </div>
                        {isDragOver && (
                          <div className="absolute inset-0 rounded-lg flex items-center justify-center bg-[#0E0E0E]/90 pointer-events-none">
                            <p className={`${dmSans.className} text-[13px] text-[#619CD1] font-medium`}>{t('mithril_home_quickstart_drop_here')}</p>
                          </div>
                        )}
                      </div>
                    </BorderBeam>
                  )}
                </div>

                <div>
                  <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_model_label')}</p>
                  <div className="flex gap-2">
                    {MODEL_OPTIONS.map(opt => (
                      <button
                        key={opt.value}
                        onClick={() => setSelectedModel(opt.value)}
                        className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                          selectedModel === opt.value
                            ? 'border-[#619CD1] bg-[#619CD1]/15 text-white'
                            : 'border-white/[0.14] text-white/60 hover:text-white hover:border-white/30'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_upload_type_label')}</p>
                  <div className="flex items-center rounded-[10px] border border-white/[0.14] p-0.5 w-fit">
                    {([
                      { value: 'novel', labelKey: 'mithril_home_upload_type_novel' },
                      { value: 'chapter', labelKey: 'mithril_home_upload_type_chapter' },
                    ] as const).map(opt => (
                      <button
                        key={opt.value}
                        onClick={() => setUploadType(opt.value)}
                        className={`px-3.5 py-[7px] rounded-[8px] text-[13px] font-medium whitespace-nowrap transition-colors duration-150 ${
                          uploadType === opt.value ? 'bg-[#619CD1] text-white' : 'text-white/50 hover:text-white'
                        }`}
                      >
                        {t(opt.labelKey)}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="flex gap-3">
                  <div className="flex-1 relative">
                    <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_duration_label')}</p>
                    <button
                      type="button"
                      onClick={() => { setDurationMenuOpen(v => !v); setAspectMenuOpen(false) }}
                      className="w-full flex items-center justify-between gap-2 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[13px] text-white hover:border-white/30 transition-colors"
                    >
                      <span>{t(QUICKSTART_DURATIONS.find(opt => opt.value === targetDuration)?.labelKey ?? QUICKSTART_DURATIONS[0].labelKey)}</span>
                      <svg className={`w-3 h-3 text-white/40 transition-transform ${durationMenuOpen ? 'rotate-180' : ''}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 9l6 6 6-6" />
                      </svg>
                    </button>
                    <AnimatePresence>
                      {durationMenuOpen && (
                        <motion.div
                          initial={{ opacity: 0, y: -4 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, y: -4 }}
                          transition={{ duration: 0.15 }}
                          className="relative z-20 mt-1.5 w-full rounded-lg border border-white/[0.14] bg-[#161616] shadow-[0_12px_32px_rgba(0,0,0,0.5)] overflow-hidden"
                        >
                          {QUICKSTART_DURATIONS.map(opt => (
                            <button
                              key={opt.value}
                              type="button"
                              onClick={() => { setTargetDuration(opt.value); setDurationMenuOpen(false) }}
                              className={`w-full text-left px-3.5 py-2.5 text-[13px] transition-colors ${
                                targetDuration === opt.value ? 'bg-[#619CD1]/15 text-white' : 'text-white/60 hover:bg-white/[0.05] hover:text-white'
                              }`}
                            >
                              {t(opt.labelKey)}
                            </button>
                          ))}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  <div className="flex-1 relative">
                    <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('trailer_aspect_ratio')}</p>
                    <button
                      type="button"
                      onClick={() => { setAspectMenuOpen(v => !v); setDurationMenuOpen(false) }}
                      className="w-full flex items-center justify-between gap-2 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[13px] text-white hover:border-white/30 transition-colors"
                    >
                      <span className="flex items-center gap-2 text-white/70">
                        <AspectRatioIcon ratio={aspectRatio} />
                        <span className="text-white">{aspectRatio}</span>
                      </span>
                      <svg className={`w-3 h-3 text-white/40 transition-transform ${aspectMenuOpen ? 'rotate-180' : ''}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 9l6 6 6-6" />
                      </svg>
                    </button>
                    <AnimatePresence>
                      {aspectMenuOpen && (
                        <motion.div
                          initial={{ opacity: 0, y: -4 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, y: -4 }}
                          transition={{ duration: 0.15 }}
                          className="relative z-20 mt-1.5 w-full rounded-lg border border-white/[0.14] bg-[#161616] shadow-[0_12px_32px_rgba(0,0,0,0.5)] overflow-hidden"
                        >
                          {QUICKSTART_ASPECT_RATIOS.map(ar => (
                            <button
                              key={ar.value}
                              type="button"
                              onClick={() => { setAspectRatio(ar.value); setAspectMenuOpen(false) }}
                              className={`w-full flex items-center gap-2.5 text-left px-3.5 py-2.5 text-[13px] transition-colors ${
                                aspectRatio === ar.value ? 'bg-[#619CD1]/15 text-white' : 'text-white/60 hover:bg-white/[0.05] hover:text-white'
                              }`}
                            >
                              <AspectRatioIcon ratio={ar.value} />
                              {ar.value}
                            </button>
                          ))}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  {uploadType === 'novel' && (
                    <div className="flex-1">
                      <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_episode_label')}</p>
                      <input
                        type="number"
                        min={2}
                        max={50}
                        value={episodeCountInput}
                        onChange={(e) => {
                          const raw = e.target.value
                          setEpisodeCountInput(raw)
                          const parsed = parseInt(raw, 10)
                          if (!Number.isNaN(parsed)) setEpisodeCount(Math.max(2, Math.min(50, parsed)))
                        }}
                        onBlur={() => setEpisodeCountInput(String(episodeCount))}
                        className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[13px] text-white outline-none focus:border-[#619CD1]/60"
                      />
                    </div>
                  )}
                </div>

                <div>
                  <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('trailer_directing_style')}</p>
                  <select
                    value={selectedStyleId ?? ''}
                    onChange={(e) => {
                      setSelectedStyleId(e.target.value || undefined)
                      if (e.target.value) setVisualStyleId(undefined)
                    }}
                    className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white outline-none focus:border-[#619CD1]/60"
                  >
                    <option value="" className="bg-[#0E0E0E]">{t('trailer_style_none')}</option>
                    {ALL_STYLE_IDS.map(id => {
                      const entry = getStyleEntry(id)
                      if (!entry) return null
                      return (
                        <option key={id} value={id} className="bg-[#0E0E0E]">
                          {entry.preset.displayName} / {t(entry.card.titleKey)}
                        </option>
                      )
                    })}
                  </select>
                </div>

                {visualStylePackOptions.length > 0 && (
                  <div>
                    <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('trailer_visual_style_pack')}</p>
                    <button
                      ref={styleFlyoutTriggerRef}
                      type="button"
                      onClick={toggleStyleFlyout}
                      aria-expanded={styleFlyoutOpen}
                      className="w-full flex items-center gap-3 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2.5 text-left hover:border-white/30 transition-colors"
                    >
                      {visualStyleId ? (
                        <>
                          <div className="relative w-9 h-12 flex-shrink-0 rounded-md overflow-hidden bg-white/[0.05]">
                            {GUIDED_STYLES[visualStyleId].thumbnail && (
                              <Image src={GUIDED_STYLES[visualStyleId].thumbnail!} alt="" fill unoptimized className="object-cover" />
                            )}
                          </div>
                          <span className={`${dmSans.className} min-w-0 flex-1 text-[13px] text-white truncate`}>
                            {GUIDED_STYLES[visualStyleId].labelKey ? t(GUIDED_STYLES[visualStyleId].labelKey!) : GUIDED_STYLES[visualStyleId].label}
                          </span>
                        </>
                      ) : (
                        <span className={`${dmSans.className} flex-1 text-[13px] text-white/40`}>{t('trailer_style_none')}</span>
                      )}
                      <svg className={`w-3 h-3 text-white/40 flex-shrink-0 transition-transform ${styleFlyoutOpen ? 'rotate-180' : ''}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 9l6 6 6-6" />
                      </svg>
                    </button>
                  </div>
                )}

                <div>
                  <p className={`${dmSans.className} text-[12px] text-[#8A8480] mb-2`}>{t('mithril_home_quickstart_instruction_label')} <span className="text-white/30">{t('mithril_home_optional')}</span></p>
                  <textarea
                    value={customInstruction}
                    onChange={(e) => setCustomInstruction(e.target.value)}
                    placeholder={t('mithril_home_quickstart_instruction_placeholder')}
                    rows={2}
                    className={`${dmSans.className} w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-[#619CD1]/60`}
                  />
                </div>

                {submitError && <p className={`${dmSans.className} text-[12px] text-red-400`}>{submitError}</p>}
              </div>

              <div className="px-6 pb-6 pt-1 flex items-center gap-3">
                <Button
                  onClick={handleQuickstartSubmit}
                  disabled={submitting}
                  className="flex-1 h-auto py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[14px] font-semibold shadow-none"
                >
                  {submitting ? t('mithril_home_quickstart_submitting') : t('mithril_home_quickstart_start')}
                </Button>
                <Button
                  variant="outline"
                  onClick={() => setQuickstartOpen(false)}
                  disabled={submitting}
                  className="h-auto px-5 py-3 rounded-xl border-white/[0.14] bg-transparent text-white/60 font-normal shadow-none hover:bg-transparent hover:text-white hover:border-white/30"
                >
                  {t('mithril_home_cancel')}
                </Button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Visual style pack flyout: portalled to <body> so it can sit to the
          right of the quickstart popup instead of being clipped by the
          popup's own overflow-hidden/overflow-y-auto (same reasoning as
          `toggleModelMenu` above). ── */}
      {mounted && styleFlyoutPos && createPortal(
        <AnimatePresence>
          {styleFlyoutOpen && (
            <motion.div
              ref={styleFlyoutPanelRef}
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.15 }}
              style={{ position: 'fixed', top: styleFlyoutPos.top, left: styleFlyoutPos.left, width: 300, maxHeight: styleFlyoutPos.maxHeight }}
              className="z-[120] rounded-xl border border-white/[0.14] bg-[#161616] shadow-[0_20px_60px_rgba(0,0,0,0.55)] overflow-y-auto p-3"
            >
              <VisualStylePackGrid
                options={visualStylePackOptions}
                selectedId={visualStyleId}
                onSelect={(id) => {
                  setVisualStyleId(id)
                  setSelectedStyleId(undefined)
                  setStyleFlyoutOpen(false)
                }}
              />
            </motion.div>
          )}
        </AnimatePresence>,
        document.body
      )}

      {/* ── Inline login modal: keeps the user on the homepage instead of bouncing to /mithril/login ── */}
      <AnimatePresence>
        {loginOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
            onClick={() => !loginSubmitting && closeAuthModal()}
          >
            <motion.div
              initial={{ opacity: 0, y: 16, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 16, scale: 0.98 }}
              transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-sm rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
            >
              {registerSubmitted ? (
                <div className="px-6 pt-8 pb-7 text-center">
                  <div className="w-11 h-11 rounded-full bg-[#619CD1]/15 flex items-center justify-center mx-auto mb-4 text-[#619CD1]">
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
                      <polyline points="22 4 12 14.01 9 11.01" />
                    </svg>
                  </div>
                  <h3 className={`${exo2.className} text-[17px] font-semibold text-white mb-1.5`}>{t('mithril_home_register_pending_title')}</h3>
                  <p className={`${dmSans.className} text-[13px] text-[#8A8480] mb-6`}>{t('mithril_home_register_pending_body')}</p>
                  <button
                    onClick={() => switchAuthMode('login')}
                    className="w-full py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[14px] font-semibold transition-colors duration-150"
                  >
                    {t('mithril_home_login_submit')}
                  </button>
                </div>
              ) : (
                <>
                  <div className="px-6 pt-6 pb-5 border-b border-white/[0.08]">
                    <h3 className={`${exo2.className} text-[18px] font-semibold text-white`}>
                      {authMode === 'login' ? t('mithril_home_login_title') : t('mithril_home_register_title')}
                    </h3>
                    <p className={`${dmSans.className} text-[13px] text-[#8A8480] mt-1`}>
                      {authMode === 'login' ? t('mithril_home_login_subtitle') : t('mithril_home_register_subtitle')}
                    </p>
                  </div>

                  <div className="px-6 py-5 flex flex-col gap-3">
                    {authMode === 'register' && (
                      <input
                        type="text"
                        value={registerName}
                        onChange={(e) => setRegisterName(e.target.value)}
                        placeholder={t('mithril_home_register_name_placeholder')}
                        className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[14px] text-white placeholder:text-white/30 outline-none focus:border-[#619CD1]/60"
                      />
                    )}
                    <input
                      type="email"
                      value={loginEmail}
                      onChange={(e) => setLoginEmail(e.target.value)}
                      placeholder={t('mithril_home_login_email_placeholder')}
                      className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[14px] text-white placeholder:text-white/30 outline-none focus:border-[#619CD1]/60"
                    />
                    <input
                      type="password"
                      value={loginPassword}
                      onChange={(e) => setLoginPassword(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key !== 'Enter' || loginSubmitting) return
                        if (authMode === 'login') void handleLoginSubmit()
                        else void handleRegisterSubmit()
                      }}
                      placeholder={t('mithril_home_login_password_placeholder')}
                      className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3.5 py-2.5 text-[14px] text-white placeholder:text-white/30 outline-none focus:border-[#619CD1]/60"
                    />
                    {loginError && <p className={`${dmSans.className} text-[12px] text-red-400`}>{loginError}</p>}

                    <p className={`${dmSans.className} text-[12px] text-white/40`}>
                      {authMode === 'login' ? (
                        <>
                          {t('mithril_home_register_prompt')}{' '}
                          <button onClick={() => switchAuthMode('register')} className="text-[#619CD1] hover:text-[#8AB6E0] font-medium transition-colors">
                            {t('mithril_home_register_cta')}
                          </button>
                        </>
                      ) : (
                        <>
                          {t('mithril_home_login_prompt')}{' '}
                          <button onClick={() => switchAuthMode('login')} className="text-[#619CD1] hover:text-[#8AB6E0] font-medium transition-colors">
                            {t('mithril_home_login_cta')}
                          </button>
                        </>
                      )}
                    </p>
                  </div>

                  <div className="px-6 pb-6 pt-1 flex items-center gap-3">
                    <button
                      onClick={() => void (authMode === 'login' ? handleLoginSubmit() : handleRegisterSubmit())}
                      disabled={loginSubmitting}
                      className="flex-1 py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed text-white text-[14px] font-semibold transition-colors duration-150"
                    >
                      {loginSubmitting
                        ? t('mithril_home_login_submitting')
                        : authMode === 'login' ? t('mithril_home_login_submit') : t('mithril_home_register_submit')}
                    </button>
                    <button
                      onClick={closeAuthModal}
                      disabled={loginSubmitting}
                      className="px-5 py-3 rounded-xl border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[14px] transition-colors duration-150 disabled:opacity-60"
                    >
                      {t('mithril_home_cancel')}
                    </button>
                  </div>
                </>
              )}
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Features ── */}
      <section id="features" className="pt-12 pb-32 px-6 md:px-10">
        <div className="max-w-6xl mx-auto">
          <FadeIn className="mb-16 max-w-2xl">
            <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-4">{t('mithril_home_features_eyebrow')}</p>
            <h2 className={`${exo2.className} font-light text-white leading-tight`} style={{ fontSize: 'clamp(20px, 2.4vw, 36px)', letterSpacing: '-0.03em' }}>
              {t('mithril_home_features_heading_1')} <span>{t('mithril_home_features_heading_2')}</span>
            </h2>
          </FadeIn>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {FEATURES.map((f, i) => {
              const isActive = activeFeature === i
              return (
              <FadeIn key={f.titleKey} delay={i * 0.1}>
                <button
                  type="button"
                  aria-expanded={isActive}
                  onMouseEnter={() => setActiveFeature(i)}
                  onMouseLeave={() => setActiveFeature((prev) => (prev === i ? null : prev))}
                  onClick={() => setActiveFeature((prev) => (prev === i ? null : i))}
                  onFocus={() => setActiveFeature(i)}
                  className={`group relative w-full text-left rounded-2xl border p-7 h-full overflow-hidden transition-all duration-300 cursor-pointer ${
                    isActive ? '' : 'border-white/[0.07] hover:border-white/[0.13]'
                  }`}
                  style={{
                    background: '#0F0E0E',
                    borderColor: isActive ? `${f.accent}66` : undefined,
                    boxShadow: isActive ? `0 0 0 1px ${f.accent}40, 0 20px 60px -30px ${f.accent}` : undefined,
                  }}
                >
                  {/* Hover glow */}
                  <div
                    className={`absolute -top-16 -right-16 w-48 h-48 rounded-full transition-opacity duration-500 pointer-events-none ${
                      isActive ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
                    }`}
                    style={{ background: `radial-gradient(circle, ${f.glow} 0%, transparent 70%)` }}
                  />

                  <div className="relative z-10">
                    {/* Icon */}
                    <div
                      className="w-9 h-9 rounded-xl flex items-center justify-center mb-6"
                      style={{ background: `${f.accent}18`, color: f.accent }}
                    >
                      {f.icon}
                    </div>

                    <h3 className="text-[17px] font-semibold text-white mb-3 leading-snug">{t(f.titleKey)}</h3>
                    <p className={`${dmSans.className} text-[16px] text-[#7E7B78] leading-[1.3] mb-6`}>{t(f.descKey)}</p>

                    {/* Format pills */}
                    <div className="flex flex-wrap gap-1.5">
                      {f.formatKeys.map((tagKey) => (
                        <span
                          key={tagKey}
                          className="text-[10px] tracking-[0.15em] uppercase px-2.5 py-1 rounded-full font-medium"
                          style={{ background: `${f.accent}12`, color: f.accent }}
                        >
                          {t(tagKey)}
                        </span>
                      ))}
                    </div>
                  </div>
                </button>
              </FadeIn>
              )
            })}
          </div>

          {/* Preview projection strip — hidden until a card is hovered (desktop) or tapped (mobile) */}
          <AnimatePresence initial={false} mode="wait">
            {activeFeature !== null && FEATURES[activeFeature].previewImages.length > 0 && (() => {
              const af = FEATURES[activeFeature]
              return (
              <motion.div
                key={activeFeature}
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
                className="overflow-hidden"
                onMouseEnter={() => setActiveFeature(activeFeature)}
                onMouseLeave={() => setActiveFeature(null)}
              >
                <div className="relative pt-5">
                  {/* Caret pointing up to the active card (desktop 3-col only) */}
                  <div
                    className="hidden md:block absolute -top-0.5 w-3 h-3 rotate-45 border-l border-t transition-[left] duration-500 ease-out"
                    style={{
                      left: `calc(${((activeFeature + 0.5) / FEATURES.length) * 100}% - 6px)`,
                      background: '#0C0B0B',
                      borderColor: `${af.accent}66`,
                    }}
                  />

                  <motion.div
                    initial={{ y: -8 }}
                    animate={{ y: 0 }}
                    transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
                    className="relative rounded-2xl border overflow-hidden"
                    style={{
                      borderColor: `${af.accent}33`,
                      background:
                        `radial-gradient(120% 140% at 50% -20%, ${af.glow} 0%, transparent 55%), #0C0B0B`,
                      boxShadow: `inset 0 1px 0 0 ${af.accent}1f`,
                    }}
                  >
                    {/* Header */}
                    <div className="flex items-center justify-between px-5 pt-4 pb-3">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="relative flex h-1.5 w-1.5 flex-shrink-0">
                          <span className="absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping" style={{ background: af.accent }} />
                          <span className="relative inline-flex h-1.5 w-1.5 rounded-full" style={{ background: af.accent }} />
                        </span>
                        <span className="text-[10px] tracking-[0.28em] uppercase font-medium truncate" style={{ color: af.accent }}>
                          {interpolate(t('mithril_home_preview_label'), { name: t(af.titleKey) })}
                        </span>
                      </div>
                      {/* Scroll controls (desktop) */}
                      <div className="hidden sm:flex items-center gap-1.5">
                        {[-1, 1].map((dir) => (
                          <button
                            key={dir}
                            type="button"
                            aria-label={dir < 0 ? 'Scroll left' : 'Scroll right'}
                            onClick={() => scrollSlider(dir)}
                            className="w-7 h-7 rounded-full flex items-center justify-center border border-white/10 text-white/60 hover:text-white hover:border-white/25 transition-colors"
                          >
                            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={`w-3.5 h-3.5 ${dir < 0 ? '' : 'rotate-180'}`}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
                            </svg>
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Film strip */}
                    <div className="relative">
                      {/* Edge fades — also signal horizontal scroll */}
                      <div className="pointer-events-none absolute inset-y-0 left-0 w-12 z-10" style={{ background: 'linear-gradient(90deg, #0C0B0B, transparent)' }} />
                      <div className="pointer-events-none absolute inset-y-0 right-0 w-12 z-10" style={{ background: 'linear-gradient(270deg, #0C0B0B, transparent)' }} />

                      <div ref={sliderRef} className="no-scrollbar flex gap-4 overflow-x-auto snap-x snap-mandatory px-5 pb-5">
                        {af.previewImages.map((src, idx) => (
                          <motion.div
                            key={src}
                            initial={{ opacity: 0, y: 16, scale: 0.98 }}
                            animate={{ opacity: 1, y: 0, scale: 1 }}
                            transition={{ duration: 0.45, delay: 0.08 + idx * 0.07, ease: [0.16, 1, 0.3, 1] }}
                            className="group/frame relative flex-shrink-0 snap-start rounded-xl overflow-hidden w-[78vw] sm:w-[440px]"
                            style={{ aspectRatio: '16 / 10', boxShadow: 'inset 0 0 0 1px rgba(255,255,255,0.06)' }}
                          >
                            <Image
                              src={src}
                              alt={`${t(af.titleKey)} preview ${idx + 1}`}
                              fill
                              sizes="(max-width: 640px) 78vw, 440px"
                              className="object-cover transition-transform duration-[1.2s] ease-out group-hover/frame:scale-[1.04]"
                            />
                            {/* Accent ring on hover */}
                            <div
                              className="pointer-events-none absolute inset-0 rounded-xl opacity-0 group-hover/frame:opacity-100 transition-opacity duration-300"
                              style={{ boxShadow: `inset 0 0 0 1px ${af.accent}80` }}
                            />
                          </motion.div>
                        ))}
                      </div>
                    </div>
                  </motion.div>
                </div>
              </motion.div>
              )
            })()}
          </AnimatePresence>
        </div>
      </section>

      {/* ── How it works ── */}
      <section id="how-it-works" className="py-32 px-6 md:px-10 border-t border-white/[0.06]">
        <div className="max-w-6xl mx-auto">
          <FadeIn className="mb-16 max-w-2xl">
            <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-4">{t('mithril_home_process_eyebrow')}</p>
            <h2 className={`${exo2.className} font-light text-white leading-tight`} style={{ fontSize: 'clamp(36px, 5vw, 56px)', letterSpacing: '-0.03em' }}>
              {t('mithril_home_process_heading_1')}<br />
              <span>{t('mithril_home_process_heading_2')}</span>
            </h2>
          </FadeIn>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-12 lg:gap-16 items-start">
            {/* Steps */}
            <div className="max-w-2xl">
              {STEPS.map((step, i) => (
                <FadeIn key={step.n} delay={i * 0.1}>
                  <div className="flex gap-6 pb-10 last:pb-0">
                    {/* Step indicator + connector */}
                    <div className="flex flex-col items-center flex-shrink-0">
                      <div
                        className="w-10 h-10 rounded-xl flex items-center justify-center border border-[#619CD130] bg-[#619CD10D] flex-shrink-0"
                      >
                        <span className={`${cinzel.className} text-[11px] font-bold text-[#619CD1]`}>{step.n}</span>
                      </div>
                      {i < STEPS.length - 1 && (
                        <div className="w-px flex-1 mt-2" style={{ background: 'linear-gradient(to bottom, #619CD128, transparent)' }} />
                      )}
                    </div>

                    {/* Content */}
                    <div className="pt-1.5 pb-2">
                      <h3 className="text-[17px] font-semibold text-white mb-2">{t(step.titleKey)}</h3>
                      <p className={`${dmSans.className} text-[16px] text-[#8A8480] leading-[1.3]`}>{t(step.descKey)}</p>
                    </div>
                  </div>
                </FadeIn>
              ))}
            </div>

            {/* Demo video — sticky alongside the steps */}
            <FadeIn delay={0.15} className="md:sticky md:top-24">
              <div
                className="relative rounded-2xl border overflow-hidden"
                style={{
                  borderColor: '#619CD133',
                  background: 'radial-gradient(120% 140% at 50% -20%, rgba(97,156,209,0.18) 0%, transparent 55%), #0C0B0B',
                  boxShadow: 'inset 0 1px 0 0 rgba(97,156,209,0.12)',
                }}
              >
                {/* Header */}
                <div className="flex items-center gap-2.5 px-5 pt-4 pb-3">
                  <span className="relative flex h-1.5 w-1.5 flex-shrink-0">
                    <span className="absolute inline-flex h-full w-full rounded-full opacity-60 animate-ping bg-[#619CD1]" />
                    <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-[#619CD1]" />
                  </span>
                  <span className="text-[10px] tracking-[0.28em] uppercase font-medium text-[#619CD1]">
                    {t('mithril_home_watch_pipeline')}
                  </span>
                </div>

                {/* Video frame */}
                <div className="relative mx-5 mb-5 rounded-xl overflow-hidden" style={{ aspectRatio: '16 / 9', boxShadow: 'inset 0 0 0 1px rgba(255,255,255,0.06)' }}>
                  <video
                    className="absolute inset-0 w-full h-full object-contain"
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
            </FadeIn>
          </div>
        </div>
      </section>

      {/* ── Who it's for ── */}
      <section id="for-who" className="py-32 px-6 md:px-10">
        <div className="max-w-6xl mx-auto">
          <FadeIn className="mb-16 text-center">
            <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-4">{t('mithril_home_forwho_eyebrow')}</p>
            <h2 className={`${exo2.className} font-light text-white leading-tight`} style={{ fontSize: 'clamp(36px, 5vw, 56px)', letterSpacing: '-0.03em' }}>
              {t('mithril_home_forwho_heading_1')}<br />
              <span>{t('mithril_home_forwho_heading_2')}</span>
            </h2>
          </FadeIn>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {AUDIENCES.map((a, i) => (
              <FadeIn key={a.labelKey} delay={i * 0.1}>
                <div
                  className="rounded-2xl border border-white/[0.07] p-8 h-full transition-all duration-300 hover:border-white/[0.12]"
                  style={{ background: '#0F0E0E' }}
                >
                  <span className="text-[#619CD1] text-lg mb-5 block">✦</span>
                  <h3 className={`${exo2.className} text-[28px] font-semibold text-white mb-3`}>{t(a.labelKey)}</h3>
                  <p className={`${dmSans.className} text-[16px] text-[#8A8480] leading-[1.3]`}>{t(a.descKey)}</p>
                </div>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── Pricing ── */}
      <section id="pricing" className="py-32 px-6 md:px-10 border-t border-white/[0.06]">
        <div className="max-w-6xl mx-auto">
          <FadeIn className="mb-16 max-w-2xl">
            <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-4">{t('mithril_home_pricing_eyebrow')}</p>
            <h2 className={`${exo2.className} font-light text-white leading-tight`} style={{ fontSize: 'clamp(36px, 5vw, 56px)', letterSpacing: '-0.03em' }}>
              {t('mithril_home_pricing_heading_1')}<br />
              <span>{t('mithril_home_pricing_heading_2')}</span>
            </h2>
          </FadeIn>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* B2B production — two line items, priced per finished piece */}
            <FadeIn className="md:col-span-2">
              <div
                className="relative rounded-2xl border p-8 h-full overflow-hidden"
                style={{ background: '#0F0E0E', borderColor: '#619CD13d' }}
              >
                <div
                  className="absolute -top-20 -right-20 w-56 h-56 rounded-full pointer-events-none"
                  style={{ background: 'radial-gradient(circle, rgba(97,156,209,0.14) 0%, transparent 70%)' }}
                />

                <div className="relative z-10">
                  <Cadence>{t('mithril_home_cadence_delivery')}</Cadence>
                  <h3 className={`${exo2.className} text-[26px] md:text-[28px] font-semibold text-white mt-5 mb-2`}>
                    {t('mithril_home_prod_title')}
                  </h3>
                  <p className={`${dmSans.className} text-[16px] text-[#8A8480] leading-[1.3] mb-8 max-w-md`}>
                    {t('mithril_home_prod_desc')}
                  </p>

                  <div className="border-t border-white/[0.06] divide-y divide-white/[0.06]">
                    {B2B_ITEMS.map((item) => (
                      <div key={item.nameKey} className="flex items-baseline justify-between gap-6 py-5">
                        <div className="min-w-0">
                          <p className="text-[15px] font-semibold text-white mb-1">{t(item.nameKey)}</p>
                          <p className={`${dmSans.className} text-[14px] text-[#6A6663] leading-[1.3]`}>{t(item.descKey)}</p>
                        </div>
                        <p
                          className={`${exo2.className} text-[24px] md:text-[30px] font-extrabold text-[#619CD1] whitespace-nowrap`}
                          style={{ letterSpacing: '-0.02em' }}
                        >
                          {item.price}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </FadeIn>

            {/* Creator subscription */}
            <FadeIn delay={0.1}>
              <div
                className="rounded-2xl border border-white/[0.07] p-8 h-full flex flex-col transition-colors duration-300 hover:border-white/[0.12]"
                style={{ background: '#0F0E0E' }}
              >
                <Cadence>{t('mithril_home_cadence_month')}</Cadence>
                <h3 className={`${exo2.className} text-[26px] md:text-[28px] font-semibold text-white mt-5 mb-2`}>
                  {t('mithril_home_creator_title')}
                </h3>
                <p className={`${dmSans.className} text-[16px] text-[#8A8480] leading-[1.3]`}>
                  {t('mithril_home_creator_desc')}
                </p>

                <div className="mt-auto pt-10 flex items-baseline gap-1.5">
                  <span className={`${exo2.className} text-[52px] font-extrabold text-white`} style={{ letterSpacing: '-0.03em' }}>
                    $39
                  </span>
                  <span className={`${dmSans.className} text-[14px] text-[#6A6663]`}>{t('mithril_home_per_month')}</span>
                </div>
              </div>
            </FadeIn>

            {/* OEM licensing — different in kind, so a different shape */}
            <FadeIn delay={0.2} className="md:col-span-3">
              <div
                className="rounded-2xl border border-white/[0.07] p-8 md:px-10 md:py-9 flex flex-col md:flex-row md:items-center justify-between gap-8 transition-colors duration-300 hover:border-white/[0.12]"
                style={{ background: '#0F0E0E' }}
              >
                <div>
                  <Cadence>{t('mithril_home_cadence_year')}</Cadence>
                  <h3 className={`${exo2.className} text-[26px] md:text-[28px] font-semibold text-white mt-5 mb-2`}>
                    {t('mithril_home_oem_title')}
                  </h3>
                  <p className={`${dmSans.className} text-[16px] text-[#8A8480] leading-[1.3] max-w-xl`}>
                    {t('mithril_home_oem_desc')}
                  </p>
                </div>

                <div className="flex items-baseline gap-1.5 flex-shrink-0">
                  <span className={`${exo2.className} text-[40px] md:text-[48px] font-extrabold text-white`} style={{ letterSpacing: '-0.03em' }}>
                    $50,000
                  </span>
                  <span className={`${dmSans.className} text-[14px] text-[#6A6663]`}>{t('mithril_home_per_year')}</span>
                </div>
              </div>
            </FadeIn>
          </div>
        </div>
      </section>

      {/* ── Contact ── */}
      <section id="contact" className="px-6 md:px-10 pb-8">
        <div className="max-w-6xl mx-auto border-t border-white/[0.06] pt-14">
          <FadeIn>
            <div className="grid grid-cols-1 md:grid-cols-[minmax(0,1fr),minmax(0,1.6fr)] gap-10 md:gap-16 items-start">
              <div>
                <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-4">{t('mithril_home_contact_eyebrow')}</p>
                <h2
                  className={`${exo2.className} font-light text-white leading-tight`}
                  style={{ fontSize: 'clamp(28px, 3vw, 38px)', letterSpacing: '-0.03em' }}
                >
                  {t('mithril_home_contact_heading')}
                </h2>
              </div>

              <dl className="grid grid-cols-1 sm:grid-cols-3 gap-8">
                {CONTACT.map((c) => (
                  <div key={c.labelKey}>
                    <dt className={`${cinzel.className} text-[10px] font-bold tracking-[0.28em] uppercase text-[#4A4744] mb-3`}>
                      {t(c.labelKey)}
                    </dt>
                    <dd className={`${dmSans.className} text-[15px] leading-[1.4]`}>
                      {c.href ? (
                        <a
                          href={c.href}
                          className="text-[#9A9490] hover:text-[#619CD1] transition-colors duration-200"
                        >
                          {c.value}
                        </a>
                      ) : (
                        <span className="text-[#9A9490]">{c.value}</span>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </FadeIn>
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="py-32 px-6 md:px-10">
        <FadeIn>
          <div
            className="relative max-w-5xl mx-auto rounded-3xl overflow-hidden border border-white/[0.07] p-14 md:p-24 text-center"
            style={{ background: 'linear-gradient(135deg, #160A10 0%, #0E0A16 50%, #080808 100%)' }}
          >
            {/* Radial glow */}
            <div
              className="absolute inset-0 pointer-events-none"
              style={{ background: 'radial-gradient(ellipse at 50% 0%, rgba(97,156,209,0.18) 0%, transparent 60%)' }}
            />

            {/* Flanking cover arts */}
            <div className="absolute -left-6 top-1/2 -translate-y-1/2 hidden md:block opacity-20 -rotate-6 rounded-xl overflow-hidden">
              <Image src={THUMBNAILS[4]} alt="" width={130} height={176} className="object-cover" />
            </div>
            <div className="absolute -right-6 top-1/2 -translate-y-1/2 hidden md:block opacity-20 rotate-6 rounded-xl overflow-hidden">
              <Image src={THUMBNAILS[8]} alt="" width={130} height={176} className="object-cover" />
            </div>

            <div className="relative z-10">
              <p className="text-[11px] tracking-[0.28em] uppercase text-[#619CD1] mb-5">{t('mithril_home_final_cta_eyebrow')}</p>
              <h2
                className={`${exo2.className} font-light text-white leading-tight mb-6`}
                style={{ fontSize: 'clamp(40px, 7vw, 72px)', letterSpacing: '-0.03em' }}
              >
                {t('mithril_home_final_cta_heading_1')}<br />
                <span>{t('mithril_home_final_cta_heading_2')}</span>
              </h2>
              <p className={`${dmSans.className} text-[#6A6663] text-[16px] mb-10 max-w-sm mx-auto leading-[1.3]`}>
                {t('mithril_home_final_cta_desc')}
              </p>
              <Link
                href="/mithril"
                className="inline-flex items-center gap-2.5 px-8 py-4 bg-[#619CD1] hover:bg-[#4A85BA] text-white rounded-xl text-[14px] font-semibold transition-all duration-200 hover:shadow-[0_0_40px_rgba(97,156,209,0.5)] hover:-translate-y-0.5"
              >
                {t('mithril_home_cta_get_started')}
                <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M13.5 4.5L21 12m0 0l-7.5 7.5M21 12H3" />
                </svg>
              </Link>
            </div>
          </div>
        </FadeIn>
      </section>

      {/* ── Footer ── */}
      <footer className="border-t border-white/[0.06] py-10 px-6 md:px-10">
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-5">
          <div className="flex items-center gap-2.5">
            <Image src="/favicon.png" alt="Rivell" width={20} height={20} className="rounded opacity-50" />
            <span className={`${cinzel.className} text-[11px] font-bold tracking-[0.18em] text-[#3A3835]`}>
              MITHRIL ANIMATION STUDIO
            </span>
          </div>
          <p className="text-[11px] text-[#302E2C] tracking-wide">
            {t('mithril_home_footer_copyright')}
          </p>
          <div className="flex items-center gap-5 text-[12px] text-[#3A3835]">
            <Link href="/mithril" className="hover:text-[#9A9490] transition-colors">{t('mithril_home_footer_studio')}</Link>
            <Link href="/projects" className="hover:text-[#9A9490] transition-colors">{t('mithril_home_footer_projects')}</Link>
          </div>
        </div>
      </footer>
    </div>
  )
}
