"use client";

import { Suspense, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { BookText, ImagePlay, Shell, TvMinimalPlay, ScrollText, Clapperboard, ArrowLeft, ArrowRight, Check, Minus, Plus, TriangleAlert } from 'lucide-react';
import { Button as UiButton, IconButton, Input, SegmentedControl, Select, Textarea, cn } from '@/ui';
import { interpolate } from '@/lib/i18n';
import { CATEGORY_UI } from '@/features/projects/projectDisplay';
import { createProject, getProject } from './services/firestore';
import { savePipelineSettings } from './services/firestore/pipelineSettings';
import { updateProject } from './services/firestore/projects';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import { ProjectType, isRc3ProjectType, isTextToVideoType } from './config/projectTypes';
import { isRc3Enabled } from '@/lib/rc3/rc3Enabled';
import ContinuitySection, { type ContinuityValue } from './ContinuitySection';
import { ASPECT_RATIOS } from './VideoGenerator/types';
import type { AspectRatio } from './VideoGenerator/providers/types';
import { getStyleEntry, ALL_STYLE_IDS } from '@/lib/ai/directing-style';
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from './Studio/styleConfig';
import VisualStylePackGrid from './Studio/VisualStylePackGrid';
import WorkGenreChips from './Studio/WorkGenreChips';
import type { WorkGenreId } from './config/workGenres';

// Mirrors the homepage quick-start form (src/app/page.tsx) — same fields, same
// pipelineSettings/sessionStorage contract, reused here so "New Project → Trailer"
// gets the same story-input step instead of dropping into an empty editor.
const QUICKSTART_DURATIONS = [
  { value: '30s', label: '30s' },
  { value: '60s', label: '60s' },
  { value: '90s', label: '90s' },
] as const;
const QUICKSTART_EPISODE_DEFAULT = 8;
// Short demo manuscript (see public/samples) — prefilled for Trailer so a user
// coming from the sidebar's "Trailer" shortcut can hit Start immediately.
const SAMPLE_TRAILER_TEXT_URL = '/samples/sample1.txt';
const SAMPLE_TRAILER_NAME = 'Sample Trailer';
const MODEL_OPTIONS = [
  { value: 'seedance', label: 'Seedance 2.5' },
  { value: 'veo3', label: 'Veo 3' },
] as const;

type CategoryId = 'novel-to-video' | 'manga-to-video' | 'webtoon-to-video' | 'webnovel-trailer' | 'manga-to-webtoon' | 'video-to-video';

interface CategoryCard {
  id: CategoryId;
  icon: React.ReactNode;
  title: string;
  description: string;
}

interface VariantOption {
  type: ProjectType;
  label: string;
  isNsfw: boolean;
}

const CATEGORIES: CategoryCard[] = [
  {
    id: 'webnovel-trailer',
    icon: <TvMinimalPlay className="w-5 h-5" />,
    title: 'Trailer',
    description:
      'Create cinematic book trailers from webnovel text — fast pre-production from source material to production-ready drafts.',
  },
  {
    id: 'novel-to-video',
    icon: <BookText className="w-5 h-5" />,
    title: 'Novel to Video',
    description:
      'Web novel writers who want to visualize their story as an animated short and accelerate the pitch or production process.',
  },
  {
    id: 'manga-to-video',
    icon: <ImagePlay className="w-5 h-5" />,
    title: 'Manga to Video',
    description:
      'Manga and comic creators who need a fast path from their B&W panels to a structured animation draft — without starting from scratch.',
  },
  {
    id: 'webtoon-to-video',
    icon: <Shell className="w-5 h-5" />,
    title: 'Webtoon to Video',
    description:
      'Webtoon artists converting colored panels into dynamic animated video content with AI-assisted storyboarding.',
  },
  {
    id: 'manga-to-webtoon',
    icon: <ScrollText className="w-5 h-5" />,
    title: 'Manga to Webtoon',
    description:
      'Reframe and recompose manga panels into a vertical, scrollable webtoon format with AI-assisted layout.',
  },
  {
    id: 'video-to-video',
    icon: <Clapperboard className="w-5 h-5" />,
    title: 'Video to Video',
    description:
      'Restyle live-action clips into 2D animation — rotoscope and style-transfer keeping the source motion.',
  },
];

const CATEGORY_VARIANTS: Record<CategoryId, VariantOption[]> = {
  'webnovel-trailer': [
    { type: 'webnovel-trailer', label: 'General', isNsfw: false },
    { type: 'webnovel-trailer-nsfw', label: 'NSFW', isNsfw: true },
  ],
  'novel-to-video': [
    { type: 'text-to-video', label: 'General', isNsfw: false },
    { type: 'text-to-video-anime-bg', label: 'General (3D BG)', isNsfw: false },
    { type: 'text-to-video-nsfw', label: 'NSFW', isNsfw: true },
    { type: 'text-to-video-nsfw-anime-bg', label: 'NSFW (3D BG)', isNsfw: true },
  ],
  'manga-to-video': [
    { type: 'manga-to-video', label: 'General', isNsfw: false },
    { type: 'manga-to-video-nsfw', label: 'NSFW', isNsfw: true },
  ],
  'webtoon-to-video': [
    { type: 'webtoon-to-video', label: 'General', isNsfw: false },
    { type: 'webtoon-to-video-nsfw', label: 'NSFW', isNsfw: true },
  ],
  'manga-to-webtoon': [
    { type: 'manga-to-webtoon', label: 'General', isNsfw: false },
    { type: 'manga-to-webtoon-nsfw', label: 'NSFW', isNsfw: true },
  ],
  'video-to-video': [
    { type: 'video-to-video', label: 'General', isNsfw: false },
    { type: 'video-to-video-nsfw', label: 'NSFW', isNsfw: true },
  ],
};

const CATEGORY_IDS = Object.keys(CATEGORY_VARIANTS) as CategoryId[];

// Variants shown but not selectable yet: adult needs identity verification, and the 3D
// background studio isn't available. Clicking one shows a "coming soon" notice.
const isVariantUnavailable = (variant: VariantOption): boolean =>
  variant.isNsfw || variant.type === 'text-to-video-anime-bg';

/** Artwork behind each type card (sample stills shipped in /public). */
const CATEGORY_ART: Record<CategoryId, string> = {
  'webnovel-trailer': '/images/intro/intro-trailer-poster.jpg',
  'novel-to-video': '/samples/thumbnails/novel-bg.jpg',
  'manga-to-video': '/samples/thumbnails/manga-bg.jpg',
  'webtoon-to-video': '/samples/thumbnails/webtoon-bg.jpg',
  'manga-to-webtoon': '/samples/thumbnails/webtoon-sample.jpg',
  'video-to-video': '/images/intro/intro-series-poster.jpg',
};

/** Select needs a value for "no directing style"; it maps back to undefined. */
const NO_DIRECTING_STYLE = '__none__';

export default function CreateProjectPage() {
  return (
    <Suspense fallback={null}>
      <CreateProjectPageContent />
    </Suspense>
  );
}

// useSearchParams() below opts this subtree out of static rendering — Next.js
// 14 requires a Suspense boundary around it or the production build fails
// (see https://nextjs.org/docs/messages/missing-suspense-with-csr-bailout).
function CreateProjectPageContent() {
  const router = useRouter();
  const { user } = useMithrilAuth();
  const { t } = useLanguage();
  const variantLabel = (label: string): string => {
    if (label === 'General') return t('newproj_variant_general');
    if (label === 'NSFW') return t('newproj_variant_nsfw');
    if (label === 'General (3D BG)') return t('newproj_variant_general_3d');
    if (label === 'NSFW (3D BG)') return t('newproj_variant_nsfw_3d');
    return label;
  };
  const searchParams = useSearchParams();

  // Arriving with ?category=... (e.g. from a category-filtered /projects page)
  // skips the category grid and goes straight to variant selection.
  const categoryParam = searchParams.get('category');
  const initialCategory: CategoryId | null =
    categoryParam && CATEGORY_IDS.includes(categoryParam as CategoryId) ? (categoryParam as CategoryId) : null;

  const [step, setStep] = useState<1 | 2>(initialCategory ? 2 : 1);
  const [selectedCategory, setSelectedCategory] = useState<CategoryId | null>(initialCategory);
  const [selectedType, setSelectedType] = useState<ProjectType | null>(
    initialCategory ? CATEGORY_VARIANTS[initialCategory][0].type : null
  );
  const [name, setName] = useState('');
  // Series choice (#986). `standalone` is an explicit "no series"; neither set means not chosen yet.
  const [series, setSeries] = useState<ContinuityValue>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Set when the user clicks a variant that isn't available yet (see isVariantUnavailable).
  const [comingSoonTip, setComingSoonTip] = useState<{ x: number; y: number } | null>(null);
  // `loading` alone doesn't stop a rapid double/triple-click: React batches the
  // state update and re-render, so a second click before that commits can slip
  // through the disabled button and create a duplicate project. This ref is
  // set synchronously, before any await, so it closes that gap.
  const isSubmittingRef = useRef(false);

  // ── Quick-start fields (story text + settings) ────────────────────────────
  // Shown inline on the same screen for any text-to-video pipeline variant
  // (Trailer and Novel to Video, general or NSFW) so the user supplies every
  // input the pipeline needs before it starts — other categories still create
  // the project and land straight in the empty Stage 1 editor as before.
  const [storyText, setStoryText] = useState('');
  const [selectedModel, setSelectedModel] = useState<typeof MODEL_OPTIONS[number]['value']>(MODEL_OPTIONS[0].value);
  const [targetDuration, setTargetDuration] = useState<typeof QUICKSTART_DURATIONS[number]['value']>(QUICKSTART_DURATIONS[0].value);
  const [uploadType, setUploadType] = useState<'novel' | 'chapter'>('novel');
  const [episodeCount, setEpisodeCount] = useState(QUICKSTART_EPISODE_DEFAULT);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('16:9');
  const [directingStyleId, setDirectingStyleId] = useState<string | undefined>(undefined);
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const [customInstruction, setCustomInstruction] = useState('');
  // The work's genre (#920) — required wherever the story settings are collected here.
  const [genre, setGenre] = useState<WorkGenreId | null>(null);
  const packOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);
  // Novel to Video asks only for the variant and the project name here; the story text and the
  // video settings are collected in the pipeline's first stage. Trailer still collects them inline.
  // With the RC3 kill-switch ON (#991) the Trailer behaves like Novel to Video too: its project is
  // an RC3 project, so nothing here would be read and the story is entered in stage 1.
  const showFullSettings = Boolean(
    selectedType && isTextToVideoType(selectedType) && selectedCategory !== 'novel-to-video' && !isRc3Enabled()
  );
  // Only Trailer skips straight to the auto-ingest quickstart flow (the
  // character-sheet/video-gen choice screen) — that bridge (QuickstartIngest)
  // is built around Trailer's reduced pipeline specifically. Novel to Video
  // shares `showFullSettings` (both collect story text/settings inline here)
  // but has its own fuller pipeline, so it must land on the normal Stage 1
  // (ID Converter) instead, same as before this quickstart flow existed.
  const showSeries = Boolean(selectedType && isTextToVideoType(selectedType));
  const seriesChosen = Boolean(series.seriesId || series.standalone);
  const goToQuickstartIngest = selectedCategory === 'webnovel-trailer';

  // Trailer: prefill a sample manuscript + project name so the sidebar's
  // "Trailer" shortcut lands on a screen where Start is immediately clickable.
  // Only fills in fields the user hasn't already touched.
  useEffect(() => {
    if (selectedCategory !== 'webnovel-trailer') return;
    setName((prev) => prev || SAMPLE_TRAILER_NAME);
    fetch(SAMPLE_TRAILER_TEXT_URL)
      .then((res) => res.text())
      .then((text) => setStoryText((prev) => prev || text))
      .catch(() => {
        // Sample fetch failed — leave the field empty, same as before.
      });
  }, [selectedCategory]);

  // A series belongs to one exact project type, so switching variant drops the choice.
  function chooseType(type: ProjectType | null) {
    setSelectedType(type);
    setSeries({});
    setComingSoonTip(null);
  }

  function handleCategorySelect(category: CategoryCard) {
    setSelectedCategory(category.id);
    const variants = CATEGORY_VARIANTS[category.id];
    chooseType(variants[0].type);
    setName('');
    setError(null);
    setStep(2);
  }

  function handleBack() {
    if (step === 2) {
      // Deep-linked straight into a category — there's no category grid to
      // return to, so go back to wherever the user came from instead.
      if (initialCategory) {
        router.back();
        return;
      }
      setStep(1);
      setSelectedCategory(null);
      chooseType(null);
      setError(null);
    } else {
      router.back();
    }
  }

  async function handleCreate() {
    if (isSubmittingRef.current) return;
    if (!name.trim()) {
      setError(t('newproj_err_name'));
      return;
    }
    if (!selectedType) {
      setError(t('newproj_err_type'));
      return;
    }
    if (showFullSettings && !storyText.trim()) {
      setError(t('newproj_err_story'));
      return;
    }
    if (showFullSettings && !genre) {
      setError(t('genre_select_required'));
      return;
    }
    if (!user) {
      setError(t('newproj_err_login'));
      return;
    }
    if (showSeries && !seriesChosen) {
      setError(t('series_required_hint'));
      return;
    }

    isSubmittingRef.current = true;
    try {
      setLoading(true);
      setError(null);
      const projectId = await createProject(
        {
          name: name.trim(),
          projectType: selectedType,
          ownerId: user.id,
          ...(showSeries && series.seriesId ? { seriesId: series.seriesId } : {}),
        },
        { id: user.id, role: user.role }
      );
      const newProject = await getProject(projectId);
      if (!newProject) return;

      // RC3 project (#991): open stage 1 like Novel to Video. Never A's quickstart or QuickstartIngest.
      if (isRc3ProjectType(newProject.projectType)) {
        router.push('/mithril?project=' + projectId);
        return;
      }

      if (!showFullSettings) {
        // Novel to Video: the wizard only took the variant and name, so the next screen asks for the story text
        // (chat-style) and then runs the whole pipeline. Other categories keep their own editor.
        router.push(
          isTextToVideoType(selectedType) ? `/mithril/quickstart?project=${projectId}` : '/mithril?project=' + projectId
        );
        return;
      }

      // Both Trailer and Novel to Video collect story text/settings inline
      // here, so both save them the same way.
      await savePipelineSettings(projectId, {
        targetDuration,
        videoProvider: selectedModel,
        aspectRatio,
        ...(genre ? { genreHint: genre } : {}),
        ...(uploadType === 'novel' ? { episodeCount } : {}),
        ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
      });
      if (directingStyleId) {
        await updateProject(projectId, { styleId: directingStyleId });
      } else if (visualStyleId) {
        await updateProject(projectId, { styleId: visualStyleId });
      }

      if (!goToQuickstartIngest) {
        // Novel to Video etc.: land on the normal Stage 1 (ID Converter) and
        // let the user upload/paste their text there — no auto-ingest bridge
        // exists for this pipeline's stages (story-splitter, character-sheet,
        // full storyboard, prop/bg designer, ...).
        router.push('/mithril?project=' + projectId);
        return;
      }

      // Trailer: also stage the story text, same contract as the homepage
      // quick-start flow, then land on the auto ingest→character-sheet
      // pipeline instead of an empty editor.
      try {
        sessionStorage.setItem(
          `mithril_quickstart_text_${projectId}`,
          JSON.stringify({ text: storyText, fileName: 'Story text' })
        );
      } catch (storageErr) {
        console.error('Failed to stage quickstart text in sessionStorage:', storageErr);
        setError(t('newproj_err_stage'));
        setLoading(false);
        return;
      }
      router.push(`/mithril/quickstart?project=${projectId}`);
    } catch (err) {
      console.error('Failed to create project:', err);
      setError(t('newproj_err_create'));
    } finally {
      setLoading(false);
      isSubmittingRef.current = false;
    }
  }

  const activeCategoryCard = selectedCategory
    ? CATEGORIES.find((c) => c.id === selectedCategory) ?? null
    : null;

  const variants = selectedCategory ? CATEGORY_VARIANTS[selectedCategory] : [];
  const startDisabled =
    loading || !name.trim() || (showSeries && !seriesChosen) || (showFullSettings && (!storyText.trim() || !genre));
  const selectedVariant = variants.find((v) => v.type === selectedType);
  let section = 0;
  const nextSection = () => String(++section).padStart(2, '0');

  return (
    <div className="relative min-h-[100svh] bg-canvas font-ui text-ink selection:bg-brand/40 selection:text-white">
      {/* Violet light from the top */}
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-[640px] overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(80%_70%_at_50%_-10%,rgb(var(--m-brand-deep)/0.3),transparent_70%)]" />
      </div>

      {/* Top bar: back, title, where you are */}
      <header className="sticky top-0 z-30 border-b border-line bg-canvas/80 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:px-8">
          <IconButton variant="ghost" size="icon-sm" label={t('newproj_go_back')} onClick={handleBack} disabled={loading}>
            <ArrowLeft />
          </IconButton>
          <Link href="/" className="hidden shrink-0 rounded-md outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70 sm:block">
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
          </Link>
          <span aria-hidden className="hidden h-5 w-px bg-line-strong sm:block" />
          <h1 className="truncate text-body font-semibold">{t('newproj_title')}</h1>
          <ol aria-label={t('newproj_steps')} className="ml-auto flex items-center gap-2 text-small">
            {([
              { n: 1, label: t('newproj_step_type') },
              { n: 2, label: t('newproj_step_details') },
            ] as const).map((s, i) => {
              const current = step === s.n;
              const done = step > s.n;
              return (
                <li key={s.n} aria-current={current ? 'step' : undefined} className="flex items-center gap-2">
                  {i > 0 && <span aria-hidden className={cn('h-px w-6 sm:w-10', done || current ? 'bg-brand-strong/70' : 'bg-line-strong')} />}
                  <span
                    className={cn(
                      'flex size-6 items-center justify-center rounded-full text-[12px] font-semibold tabular-nums transition-colors',
                      current ? 'bg-brand-gradient text-white shadow-[0_4px_14px_-4px_rgb(var(--m-brand)/0.9)]' : done ? 'bg-brand/20 text-brand-strong' : 'bg-white/[0.06] text-ink-subtle',
                    )}
                  >
                    {done ? <Check className="size-3.5" strokeWidth={3} aria-hidden /> : s.n}
                  </span>
                  <span className={cn('hidden sm:inline', current ? 'font-semibold text-ink' : 'text-ink-subtle')}>{s.label}</span>
                </li>
              );
            })}
          </ol>
        </div>
      </header>

      {/* Step 1 — what to make */}
      {step === 1 && (
        <main key="step-1" className="relative mx-auto max-w-6xl px-4 pb-20 pt-10 animate-in fade-in-0 slide-in-from-bottom-2 duration-500 sm:px-8 sm:pt-14">
          <p className="font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">{t('mithril_app_promo_eyebrow')}</p>
          <h2 className="mt-3 font-display text-[clamp(2.25rem,5vw,3.75rem)] font-medium leading-[1.02] tracking-[-0.02em] text-ink">{t('newproj_pick_title')}</h2>
          <p className="mt-3 max-w-xl text-body-lg text-ink-muted">{t('newproj_pick_body')}</p>

          <ul className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:gap-5">
            {CATEGORIES.map((category, i) => {
              const Icon = CATEGORY_UI[category.id].icon;
              return (
                <li key={category.id} className="animate-in fade-in-0 slide-in-from-bottom-3 fill-mode-both duration-500" style={{ animationDelay: `${i * 60}ms` }}>
                  <button
                    type="button"
                    onClick={() => handleCategorySelect(category)}
                    className="group relative isolate flex aspect-[16/11] w-full flex-col justify-end overflow-hidden rounded-2xl border border-white/[0.07] bg-surface p-5 text-left shadow-card outline-none transition-[transform,box-shadow,border-color] duration-300 ease-out-expo hover:-translate-y-1 hover:border-white/15 hover:shadow-[0_30px_60px_-30px_rgb(var(--m-brand)/0.7)] focus-visible:ring-2 focus-visible:ring-brand-strong/80 motion-reduce:hover:translate-y-0 sm:p-6"
                  >
                    <Image
                      src={CATEGORY_ART[category.id]}
                      alt=""
                      fill
                      sizes="(min-width: 1024px) 33vw, (min-width: 640px) 50vw, 100vw"
                      className="-z-10 object-cover opacity-70 transition-[transform,opacity] duration-700 ease-out-expo group-hover:scale-[1.05] group-hover:opacity-90"
                    />
                    <span aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,rgb(var(--m-canvas)/0.2)_0%,rgb(var(--m-canvas)/0.55)_45%,rgb(var(--m-canvas)/0.95)_100%)]" />
                    <span aria-hidden className="absolute left-5 top-5 flex size-11 items-center justify-center rounded-xl border border-white/15 bg-canvas/50 text-white backdrop-blur-md sm:left-6 sm:top-6 [&_svg]:size-5">
                      <Icon />
                    </span>
                    <span className="flex items-end justify-between gap-4">
                      <span className="min-w-0">
                        <span className="block font-display text-[1.75rem] font-medium leading-tight text-ink">{t(`newproj_cat_${category.id}_title` as TranslationKey)}</span>
                        <span className="mt-1.5 line-clamp-2 text-small leading-snug text-ink-muted">{t(`newproj_cat_${category.id}_desc` as TranslationKey)}</span>
                      </span>
                      <span aria-hidden className="flex size-10 shrink-0 items-center justify-center rounded-full border border-white/25 text-white transition-[background-color,border-color,transform] duration-300 group-hover:translate-x-0.5 group-hover:border-transparent group-hover:bg-brand-gradient">
                        <ArrowRight className="size-4" />
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </main>
      )}

      {/* Step 2 — the details for that type */}
      {step === 2 && activeCategoryCard && (
        <main key="step-2" className="relative mx-auto max-w-3xl px-4 pb-36 pt-8 animate-in fade-in-0 slide-in-from-bottom-2 duration-500 sm:px-8 sm:pt-10">
          {/* The chosen type, with a way back to the grid */}
          <div className="relative isolate flex items-center gap-4 overflow-hidden rounded-2xl border border-white/[0.07] bg-surface p-4 shadow-card sm:p-5">
            <Image src={CATEGORY_ART[activeCategoryCard.id]} alt="" fill sizes="768px" className="-z-10 object-cover opacity-35" />
            <span aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(90deg,rgb(var(--m-canvas)/0.95)_30%,rgb(var(--m-canvas)/0.6))]" />
            <span aria-hidden className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-canvas/50 text-brand-strong backdrop-blur-md [&_svg]:size-5">
              {(() => {
                const Icon = CATEGORY_UI[activeCategoryCard.id].icon;
                return <Icon />;
              })()}
            </span>
            <div className="min-w-0 flex-1">
              <p className="font-display text-title-lg font-medium leading-tight text-ink">{t(`newproj_cat_${activeCategoryCard.id}_title` as TranslationKey)}</p>
              <p className="mt-0.5 line-clamp-1 text-small text-ink-muted">{t(`newproj_cat_${activeCategoryCard.id}_desc` as TranslationKey)}</p>
            </div>
            {!initialCategory && (
              <UiButton variant="secondary" size="sm" onClick={handleBack} disabled={loading} className="shrink-0 bg-canvas/40 backdrop-blur-md">
                {t('newproj_change_type')}
              </UiButton>
            )}
          </div>

          <div className="mt-6 space-y-4">
            {/* Variant */}
            <FormSection index={nextSection()} title={t('newproj_select_variant')}>
              <div className="flex flex-wrap gap-2">
                {variants.map((variant) => {
                  const isSelected = selectedType === variant.type;
                  // Not the native `disabled` attribute: a disabled button swallows the click,
                  // and the click is what shows the "coming soon" notice.
                  const isUnavailable = isVariantUnavailable(variant);
                  return (
                    <button
                      key={variant.type}
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => {
                        if (!isUnavailable) chooseType(variant.type);
                      }}
                      onMouseMove={isUnavailable ? (e) => setComingSoonTip({ x: e.clientX, y: e.clientY }) : undefined}
                      onMouseLeave={isUnavailable ? () => setComingSoonTip(null) : undefined}
                      disabled={loading}
                      aria-disabled={isUnavailable || undefined}
                      className={cn(
                        'inline-flex h-10 items-center gap-2 rounded-full border px-4 text-small font-medium outline-none transition-[background-color,border-color,color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:opacity-50',
                        isUnavailable
                          ? 'cursor-pointer border-line-strong bg-white/[0.02] text-ink-subtle opacity-50'
                          : isSelected
                            ? 'border-brand-strong/60 bg-brand/20 text-ink shadow-[0_6px_18px_-8px_rgb(var(--m-brand)/0.9)]'
                            : 'border-line-strong bg-white/[0.03] text-ink-muted hover:border-white/25 hover:text-ink',
                      )}
                    >
                      {isSelected && <Check className="size-3.5 text-brand-strong" strokeWidth={3} aria-hidden />}
                      {variantLabel(variant.label)}
                      {variant.isNsfw && (
                        <span title={t('newproj_adult')} className="rounded-md bg-status-failed/15 px-1.5 py-0.5 text-[10px] font-bold leading-none text-status-failed">
                          18+
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              {comingSoonTip && (
                <span
                  role="tooltip"
                  className="pointer-events-none fixed z-50 rounded-md border border-white/10 bg-canvas/90 px-2 py-1 text-xs text-ink shadow-card backdrop-blur-md"
                  style={{ left: comingSoonTip.x + 14, top: comingSoonTip.y + 14 }}
                >
                  {t('newproj_variant_coming_soon')}
                </span>
              )}
            </FormSection>

            {/* Name */}
            <FormSection index={nextSection()} title={t('newproj_project_name')}>
              <Input
                placeholder={t('newproj_name_placeholder')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={loading}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && name.trim() && !loading) {
                    void handleCreate();
                  }
                }}
                autoFocus
                aria-label={t('newproj_project_name')}
                className="focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]"
              />
            </FormSection>

            {/* Series: required, explicit choice (#986) */}
            {showSeries && selectedType && user && (
              // ContinuitySection draws its own frame (it is shared with Project settings);
              // here that frame becomes the section card instead of a box inside one.
              <div className="[&>div:first-child]:rounded-2xl [&>div:first-child]:border-line [&>div:first-child]:bg-surface/70 [&>div:first-child]:p-5 [&>div:first-child]:shadow-card [&>div:first-child]:backdrop-blur-sm sm:[&>div:first-child]:p-6">
                <ContinuitySection
                  value={series}
                  onChange={(patch) => setSeries((prev) => ({ ...prev, ...patch }))}
                  projectType={selectedType}
                  mode="create"
                  user={{ id: user.id, role: user.role }}
                  disabled={loading}
                />
                {!seriesChosen && <p className="mt-2 px-1 text-small text-status-draft">{t('series_required_hint')}</p>}
              </div>
            )}

            {/* Trailer: story text + video settings, inline */}
            {showFullSettings && (
              <>
                <FormSection
                  index={nextSection()}
                  title={t('newproj_story_text')}
                  aside={storyText ? <span className="tabular-nums">{interpolate(t('mithril_home_quickstart_chars'), { count: storyText.length.toLocaleString() })}</span> : null}
                >
                  <Textarea
                    value={storyText}
                    onChange={(e) => setStoryText(e.target.value)}
                    placeholder={t('newproj_story_placeholder')}
                    rows={7}
                    aria-label={t('newproj_story_text')}
                    className="min-h-40 resize-y focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]"
                  />
                  <div className="mt-5">
                    <WorkGenreChips value={genre} onChange={setGenre} />
                  </div>
                </FormSection>

                <FormSection index={nextSection()} title={t('mithril_home_quickstart_section_output')}>
                  <div className="grid gap-5 sm:grid-cols-2">
                    <Setting label={t('newproj_video_model')}>
                      <SegmentedControl
                        size="sm"
                        label={t('newproj_video_model')}
                        value={selectedModel}
                        onChange={(v) => setSelectedModel(v)}
                        options={MODEL_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
                      />
                    </Setting>
                    <Setting label={t('newproj_upload_type')}>
                      <SegmentedControl
                        size="sm"
                        label={t('newproj_upload_type')}
                        value={uploadType}
                        onChange={(v) => setUploadType(v)}
                        options={[
                          { value: 'novel', label: t('newproj_full_novel') },
                          { value: 'chapter', label: t('newproj_single_chapter') },
                        ]}
                      />
                    </Setting>
                    <Setting label={t('newproj_duration')}>
                      <SegmentedControl
                        size="sm"
                        label={t('newproj_duration')}
                        value={targetDuration}
                        onChange={(v) => setTargetDuration(v)}
                        options={QUICKSTART_DURATIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
                      />
                    </Setting>
                    <Setting label={t('newproj_aspect_ratio')}>
                      <SegmentedControl
                        size="sm"
                        label={t('newproj_aspect_ratio')}
                        value={aspectRatio}
                        onChange={(v) => setAspectRatio(v as AspectRatio)}
                        options={ASPECT_RATIOS.map((ar) => ({ value: ar.value, label: ar.value }))}
                      />
                    </Setting>
                    {uploadType === 'novel' && (
                      <Setting label={t('newproj_episode_count')}>
                        <div className="inline-flex h-10 items-center rounded-full border border-line-strong bg-white/[0.03] p-1">
                          <button
                            type="button"
                            aria-label={t('mithril_home_quickstart_episode_decrease')}
                            disabled={episodeCount <= 2}
                            onClick={() => setEpisodeCount((n) => Math.max(2, n - 1))}
                            className="flex size-8 items-center justify-center rounded-full text-ink-muted outline-none transition-colors hover:bg-white/[0.08] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:opacity-30"
                          >
                            <Minus className="size-4" aria-hidden />
                          </button>
                          <input
                            type="number"
                            min={2}
                            max={50}
                            value={episodeCount}
                            aria-label={t('newproj_episode_count')}
                            onChange={(e) => {
                              const parsed = parseInt(e.target.value, 10);
                              if (!Number.isNaN(parsed)) setEpisodeCount(Math.max(2, Math.min(50, parsed)));
                            }}
                            className="w-12 border-0 bg-transparent p-0 text-center text-body font-semibold tabular-nums text-ink outline-none focus:ring-0 focus:shadow-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                          />
                          <button
                            type="button"
                            aria-label={t('mithril_home_quickstart_episode_increase')}
                            disabled={episodeCount >= 50}
                            onClick={() => setEpisodeCount((n) => Math.min(50, n + 1))}
                            className="flex size-8 items-center justify-center rounded-full text-ink-muted outline-none transition-colors hover:bg-white/[0.08] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:opacity-30"
                          >
                            <Plus className="size-4" aria-hidden />
                          </button>
                        </div>
                      </Setting>
                    )}
                  </div>
                </FormSection>

                <FormSection index={nextSection()} title={t('mithril_home_quickstart_section_style')}>
                  <Setting label={t('newproj_directing_style')}>
                    <Select
                      value={directingStyleId ?? NO_DIRECTING_STYLE}
                      onValueChange={(value) => {
                        const next = value === NO_DIRECTING_STYLE ? undefined : value;
                        setDirectingStyleId(next);
                        if (next) setVisualStyleId(undefined);
                      }}
                      label={t('newproj_directing_style')}
                      groups={[
                        { options: [{ value: NO_DIRECTING_STYLE, label: t('newproj_style_none') }] },
                        {
                          options: ALL_STYLE_IDS.flatMap((id) => {
                            const entry = getStyleEntry(id);
                            return entry ? [{ value: id, label: `${entry.preset.displayName} / ${t(entry.card.titleKey)}` }] : [];
                          }),
                        },
                      ]}
                    />
                  </Setting>
                  {packOptions.length > 0 && (
                    <div className="mt-5">
                      <Setting label={t('newproj_visual_style_pack')}>
                        <VisualStylePackGrid
                          options={packOptions}
                          selectedId={visualStyleId}
                          onSelect={(id) => {
                            setVisualStyleId(id);
                            setDirectingStyleId(undefined);
                          }}
                        />
                      </Setting>
                    </div>
                  )}
                  <div className="mt-5">
                    <Setting label={t('newproj_instructions')} hint={t('newproj_optional')}>
                      <Textarea
                        value={customInstruction}
                        onChange={(e) => setCustomInstruction(e.target.value)}
                        placeholder={t('newproj_instructions_placeholder')}
                        rows={2}
                        aria-label={t('newproj_instructions')}
                        className="min-h-20 resize-y focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]"
                      />
                    </Setting>
                  </div>
                </FormSection>
              </>
            )}

            {error && (
              <p role="alert" className="flex items-start gap-2 rounded-xl border border-status-failed/30 bg-status-failed/10 px-4 py-3 text-small text-status-failed">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                {error}
              </p>
            )}
          </div>

          {/* Actions, always in reach */}
          <div className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-canvas/85 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl">
            <div className="mx-auto flex max-w-3xl items-center gap-3 px-4 py-3 sm:px-8">
              <p className="hidden min-w-0 flex-1 truncate text-small text-ink-muted sm:block">
                <span className="font-semibold text-ink">{t(`newproj_cat_${activeCategoryCard.id}_title` as TranslationKey)}</span>
                {selectedVariant && <> · {variantLabel(selectedVariant.label)}</>}
                {name.trim() && <> · {name.trim()}</>}
              </p>
              <UiButton variant="ghost" onClick={handleBack} disabled={loading} className="ml-auto sm:ml-0">
                {t('newproj_back')}
              </UiButton>
              <UiButton onClick={() => void handleCreate()} disabled={startDisabled} loading={loading} className="min-w-[8.5rem] shadow-glow disabled:bg-none disabled:bg-white/[0.06] disabled:text-ink-subtle disabled:opacity-100 disabled:shadow-none">
                {loading ? t('newproj_creating') : t('newproj_start')}
                {!loading && <ArrowRight />}
              </UiButton>
            </div>
          </div>
        </main>
      )}
    </div>
  );
}

/** A numbered card holding one part of the form. */
function FormSection({ index, title, aside, children }: { index: string; title?: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-surface/70 p-5 shadow-card backdrop-blur-sm sm:p-6">
      {title && (
        <div className="mb-4 flex items-baseline justify-between gap-4">
          <h2 className="flex items-baseline gap-3 text-body font-semibold text-ink">
            <span className="font-label text-[11px] tracking-[0.2em] text-brand-strong">{index}</span>
            {title}
          </h2>
          {aside && <span className="text-small text-ink-subtle">{aside}</span>}
        </div>
      )}
      {children}
    </section>
  );
}

/** A labelled control inside a section. */
function Setting({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-small font-medium text-ink-muted">
        {label} {hint && <span className="text-ink-subtle">{hint}</span>}
      </p>
      {children}
    </div>
  );
}
