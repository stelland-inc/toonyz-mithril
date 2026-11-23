/**
 * Homepage content. All copy is i18n keys (public/translations.csv); prices,
 * contact details and brand names are literal, as before the redesign.
 */
import type { TranslationKey } from '@/lib/i18n';

/** Partner cover art used for the hero wall and the final CTA. */
export const COVERS = [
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
] as const;

/** One real product screenshot per pipeline step (from the feature previews). */
export const STEP_IMAGES = [
  '/samples/features/source-structuring/01.webp',
  '/samples/features/source-structuring/03.webp',
  '/samples/features/scene-script/01.webp',
  '/samples/features/draft-output/02.webp',
  '/samples/features/draft-output/05.webp',
] as const;

// Marketing video from the public videos CloudFront distribution (~120 MB, so
// it ships with a local poster frame and only buffers metadata up front).
const VIDEOS_CDN = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT || 'd3uvbun1kv4j3g.cloudfront.net';
export const HOW_IT_WORKS_VIDEO = `https://${VIDEOS_CDN}/marketing/how-it-works/${encodeURIComponent('미스릴 가이드 영상.mp4')}`;
export const HOW_IT_WORKS_POSTER = '/marketing/how-it-works-poster.jpg';

/** Intro chooser preview clips: the compressed copies with their first-frame posters (60b6563e). */
export const INTRO_VIDEOS = {
  trailer: { src: '/images/intro/intro-trailer.mp4', poster: '/images/intro/intro-trailer-poster.jpg' },
  series: { src: '/images/intro/intro-series.mp4', poster: '/images/intro/intro-series-poster.jpg' },
} as const;

/** Intro dialog series strip (#1029). Thumbs are designer-supplied; a missing file hides its <img>. */
export const INTRO_SERIES_EPISODES: ReadonlyArray<{ img: string; label: TranslationKey }> = [
  { img: '/images/intro/intro-series-ep1.png', label: 'mithril_home_intro_series_ep1' },
  { img: '/images/intro/intro-series-ep2.png', label: 'mithril_home_intro_series_ep2' },
  { img: '/images/intro/intro-series-ep3.png', label: 'mithril_home_intro_series_ep3' },
];

export type Feature = {
  titleKey: TranslationKey;
  descKey: TranslationKey;
  icon: 'structure' | 'script' | 'output';
  formatKeys: readonly TranslationKey[];
  previewImages: readonly string[];
};

export const FEATURES: readonly Feature[] = [
  {
    titleKey: 'mithril_home_feature1_title',
    descKey: 'mithril_home_feature1_desc',
    icon: 'structure',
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
    icon: 'script',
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
    icon: 'output',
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
];

export const STEPS: ReadonlyArray<{ n: string; titleKey: TranslationKey; descKey: TranslationKey }> = [
  { n: '01', titleKey: 'mithril_home_step1_title', descKey: 'mithril_home_step1_desc' },
  { n: '02', titleKey: 'mithril_home_step2_title', descKey: 'mithril_home_step2_desc' },
  { n: '03', titleKey: 'mithril_home_step3_title', descKey: 'mithril_home_step3_desc' },
  { n: '04', titleKey: 'mithril_home_step4_title', descKey: 'mithril_home_step4_desc' },
  { n: '05', titleKey: 'mithril_home_step5_title', descKey: 'mithril_home_step5_desc' },
];

/**
 * Creator subscription, in KRW with a monthly credit grant. Same plans, prices and
 * copy as the previous pricing cards (src/components/pricing/CreatorPricingCards.tsx,
 * KRW plans from 2dea3c71); only the copy moved into translations.csv.
 */
export const CREATOR_PLANS: ReadonlyArray<{
  name: string;
  /** KRW per month when billed monthly. */
  monthly: number;
  /** KRW per month (rounded) when billed yearly. */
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
  featureKeys: readonly TranslationKey[];
  ctaKey: TranslationKey;
}> = [
  {
    name: 'Starter',
    monthly: 29000,
    yearly: 28100,
    yearlyTotal: 337600,
    discountPct: 3,
    credits: 670,
    episodes: '1.0',
    popular: false,
    featureKeys: ['mithril_pricing_starter_f1', 'mithril_pricing_starter_f2'],
    ctaKey: 'mithril_pricing_starter_cta',
  },
  {
    name: 'Creator',
    monthly: 99000,
    yearly: 94100,
    yearlyTotal: 1128600,
    discountPct: 5,
    credits: 2300,
    episodes: '3.5',
    popular: true,
    featureKeys: ['mithril_pricing_creator_f1', 'mithril_pricing_creator_f2'],
    ctaKey: 'mithril_pricing_creator_cta',
  },
  {
    name: 'Studio',
    monthly: 298000,
    yearly: 277100,
    yearlyTotal: 3325700,
    discountPct: 7,
    credits: 7000,
    episodes: '10.5',
    popular: false,
    featureKeys: ['mithril_pricing_creator_f1', 'mithril_pricing_creator_f2', 'mithril_pricing_studio_f3'],
    ctaKey: 'mithril_pricing_studio_cta',
  },
];

export const formatKrw = (value: number) => value.toLocaleString('ko-KR');

/** Priced per finished delivery — the two B2B production formats. */
export const B2B_ITEMS: ReadonlyArray<{ nameKey: TranslationKey; descKey: TranslationKey; price: string }> = [
  { nameKey: 'mithril_home_b2b1_name', descKey: 'mithril_home_b2b1_desc', price: '$250' },
  { nameKey: 'mithril_home_b2b2_name', descKey: 'mithril_home_b2b2_desc', price: '$700–1,000' },
];

export const OEM_PRICE = '$50,000';

export const CONTACT: ReadonlyArray<{ labelKey: TranslationKey; value: string; href?: string }> = [
  { labelKey: 'mithril_home_contact_call', value: '+82 2-6952-7933', href: 'tel:+82269527933' },
  { labelKey: 'mithril_home_contact_email', value: 'hello@stelland.io', href: 'mailto:hello@stelland.io' },
  { labelKey: 'mithril_home_contact_office', value: '12th Floor, 503 Teheran-ro, Gangnam-gu, Seoul' },
];

export const NAV_LINKS: ReadonlyArray<{ href: string; labelKey: TranslationKey }> = [
  { href: '#features', labelKey: 'mithril_home_nav_features' },
  { href: '#how-it-works', labelKey: 'mithril_home_nav_how' },
  { href: '#pricing', labelKey: 'mithril_home_nav_pricing' },
];
