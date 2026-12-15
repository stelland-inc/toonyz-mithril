"use client";

import { Suspense, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { BookText, ImagePlay, Shell, TvMinimalPlay, ScrollText, Clapperboard, ArrowLeft, ArrowRight, Box, Check, Flame, Minus, Plus, Sparkles, TriangleAlert } from 'lucide-react';
import { Button as UiButton, IconButton, Input, SegmentedControl, Select, Textarea, cn } from '@/ui';
import { interpolate } from '@/lib/i18n';
import { CATEGORY_UI } from '@/features/projects/projectDisplay';
import { CreateBackdrop, ProductionFlow, ProjectPoster, TypeCard, VariantTile, type PosterChip } from '@/features/create/CreateVisuals';
import { createProject, getProject } from './services/firestore';
import { savePipelineSettings } from './services/firestore/pipelineSettings';
import { updateProject } from './services/firestore/projects';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import { ProjectType, getPipelineStages, isRc3ProjectType, isTextToVideoType, toRc3ProjectType } from './config/projectTypes';
import { useUiMode } from './hooks/useUiMode';
import { isRc3Enabled } from '@/lib/rc3/rc3Enabled';
import ContinuitySection, { type ContinuityValue } from './ContinuitySection';
import OutputLanguageField from './OutputLanguageField';
import type { OutputLanguage } from '@/lib/rc3/outputLanguage';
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
    { type: 'text-to-video-nsfw', label: 'NSFW', isNsfw: true },
    { type: 'text-to-video-anime-bg', label: 'General (3D BG)', isNsfw: false },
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
  const { uiMode } = useUiMode();

  /**
   * The stage names a project of this type will show in the studio, in order. Display only:
   * the same mapping `createProject` applies (RC3 twin when the RC3 switch is on) and the same
   * stage list the studio rail uses.
   */
  const stageNamesFor = (type: ProjectType): string[] =>
    getPipelineStages(isRc3Enabled() ? toRc3ProjectType(type) : type, uiMode).map((stage) => t(stage.labelKey as TranslationKey));
  const stageCountLabel = (count: number) => interpolate(t('newproj_flow_count'), { count: String(count) });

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
  // Content language (#1122). Null until the control is touched: an untouched default is not stored, so the story
  // upload still asks about an English story.
  const [outputLanguage, setOutputLanguage] = useState<OutputLanguage | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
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
  // Only the RC3 stages read it, so only a project that will be RC3 is asked (the mapping `createProject` applies).
  const showLanguage = Boolean(
    showSeries && selectedType && isRc3ProjectType(isRc3Enabled() ? toRc3ProjectType(selectedType) : selectedType)
  );
  const goToQuickstartIngest = selectedCategory === 'webnovel-trailer';

  // Each step starts at the top of the page (the type grid is taller than one screen).
  useEffect(() => {
    try {
      window.scrollTo({ top: 0 });
    } catch {
      // not available (tests)
    }
  }, [step]);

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
          ...(showLanguage && outputLanguage ? { outputLanguage } : {}),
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

  // ── Presentation only: what the live preview shows ─────────────────────────
  const ActiveIcon = activeCategoryCard ? CATEGORY_UI[activeCategoryCard.id].icon : null;
  const activeTitle = activeCategoryCard ? t(`newproj_cat_${activeCategoryCard.id}_title` as TranslationKey) : '';
  const flowStages = selectedType ? stageNamesFor(selectedType) : [];
  const posterChips: PosterChip[] = [];
  if (selectedVariant) {
    posterChips.push({ label: variantLabel(selectedVariant.label) + (selectedVariant.isNsfw ? ' · 18+' : '') });
  }
  if (showSeries) {
    posterChips.push(
      series.seriesId
        ? { label: t('newproj_series_selected'), tone: 'ok' }
        : series.standalone
          ? { label: t('newproj_series_standalone'), tone: 'ok' }
          : { label: t('newproj_series_pending'), tone: 'attention' },
    );
  }
  if (showFullSettings) {
    posterChips.push(
      { label: targetDuration },
      { label: aspectRatio },
      { label: MODEL_OPTIONS.find((m) => m.value === selectedModel)?.label ?? selectedModel },
    );
  }
  const variantIcon = (variant: VariantOption) => (variant.label.includes('3D') ? Box : variant.isNsfw ? Flame : Sparkles);
  const changeTypeButton = !initialCategory ? (
    <button
      type="button"
      onClick={handleBack}
      disabled={loading}
      className="shrink-0 rounded-full border border-white/15 bg-canvas/50 px-3.5 py-1.5 text-small font-medium text-white/90 outline-none backdrop-blur-md transition-colors hover:bg-canvas/75 hover:text-white focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:opacity-50"
    >
      {t('newproj_change_type')}
    </button>
  ) : undefined;

  return (
    <div className="relative isolate min-h-[100svh] overflow-x-clip bg-canvas font-ui text-ink selection:bg-brand/40 selection:text-white">
      <CreateBackdrop />

      {/* Top bar: back, title, where you are */}
      <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-canvas/70 backdrop-blur-2xl">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:px-8">
          <IconButton variant="ghost" size="icon-sm" label={t('newproj_go_back')} onClick={handleBack} disabled={loading}>
            <ArrowLeft />
          </IconButton>
          <Link href="/" className="hidden shrink-0 rounded-md outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70 sm:block">
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
          </Link>
          <span aria-hidden className="hidden h-5 w-px bg-line-strong sm:block" />
          <h1 className="truncate text-body font-semibold">{t('newproj_title')}</h1>
          <ol aria-label={t('newproj_steps')} className="ml-auto flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] p-1 text-small">
            {([
              { n: 1, label: t('newproj_step_type') },
              { n: 2, label: t('newproj_step_details') },
            ] as const).map((s, i) => {
              const current = step === s.n;
              const done = step > s.n;
              return (
                <li key={s.n} aria-current={current ? 'step' : undefined} className="flex items-center gap-1.5">
                  {i > 0 && <span aria-hidden className={cn('h-px w-4 sm:w-6', done || current ? 'bg-brand-strong/60' : 'bg-line-strong')} />}
                  <span
                    className={cn(
                      'flex items-center gap-2 rounded-full py-1 pl-1 pr-1 transition-colors sm:pr-3',
                      current && 'bg-white/[0.06]',
                    )}
                  >
                    <span
                      className={cn(
                        'flex size-6 items-center justify-center rounded-full text-[12px] font-semibold tabular-nums transition-colors',
                        current ? 'bg-brand-gradient text-white shadow-[0_4px_14px_-4px_rgb(var(--m-brand)/0.9)]' : done ? 'bg-brand/20 text-brand-strong' : 'bg-white/[0.06] text-ink-subtle',
                      )}
                    >
                      {done ? <Check className="size-3.5" strokeWidth={3} aria-hidden /> : s.n}
                    </span>
                    <span className={cn('hidden sm:inline', current ? 'font-semibold text-ink' : 'text-ink-subtle')}>{s.label}</span>
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      </header>

      {/* Step 1 — what to make */}
      {step === 1 && (
        <main key="step-1" className="relative mx-auto max-w-7xl px-4 pb-24 pt-12 sm:px-8 sm:pt-16">
          <div className="max-w-3xl animate-in fade-in-0 slide-in-from-bottom-3 fill-mode-both duration-700">
            <p className="inline-flex items-center gap-2 rounded-full border border-brand-strong/25 bg-brand/10 px-3 py-1 font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong [&_svg]:size-3.5">
              <Sparkles aria-hidden />
              {t('mithril_app_promo_eyebrow')}
            </p>
            <h2 className="mt-5 bg-[linear-gradient(180deg,rgb(var(--m-ink))_35%,rgb(var(--m-ink-muted)))] bg-clip-text pb-1 font-display text-[clamp(2.75rem,6vw,4.75rem)] font-medium leading-[1.02] tracking-[-0.025em] text-transparent">
              {t('newproj_pick_title')}
            </h2>
            <p className="mt-4 max-w-xl text-body-lg text-ink-muted">{t('newproj_pick_body')}</p>
          </div>

          <ul className="mt-12 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-12 lg:gap-5">
            {CATEGORIES.map((category, i) => {
              // The two text-to-video flows lead; the panel and video flows follow.
              const featured = i < 2;
              const stages = stageNamesFor(CATEGORY_VARIANTS[category.id][0].type);
              return (
                <li
                  key={category.id}
                  className={cn('animate-in fade-in-0 slide-in-from-bottom-4 fill-mode-both duration-700', featured ? 'sm:col-span-2 lg:col-span-6' : 'lg:col-span-3')}
                  style={{ animationDelay: `${120 + i * 70}ms` }}
                >
                  <TypeCard
                    id={category.id}
                    title={t(`newproj_cat_${category.id}_title` as TranslationKey)}
                    description={t(`newproj_cat_${category.id}_desc` as TranslationKey)}
                    art={CATEGORY_ART[category.id]}
                    icon={CATEGORY_UI[category.id].icon}
                    stageCount={stageCountLabel(stages.length)}
                    stages={stages}
                    featured={featured}
                    onSelect={() => handleCategorySelect(category)}
                  />
                </li>
              );
            })}
          </ul>
        </main>
      )}

      {/* Step 2 — the details for that type */}
      {step === 2 && activeCategoryCard && ActiveIcon && (
        <main key="step-2" className="relative mx-auto max-w-7xl px-4 pb-40 pt-8 sm:px-8 sm:pt-12">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)] lg:gap-12">
            {/* Live preview of the project, and the stages it will go through */}
            <aside className="hidden animate-in fade-in-0 slide-in-from-left-4 fill-mode-both duration-700 lg:block">
              <div className="sticky top-[5.5rem] space-y-4">
                <ProjectPoster
                  art={CATEGORY_ART[activeCategoryCard.id]}
                  icon={ActiveIcon}
                  typeTitle={activeTitle}
                  eyebrow={t('newproj_preview_label')}
                  name={name}
                  untitled={t('newproj_preview_untitled')}
                  chips={posterChips}
                  action={changeTypeButton}
                />
                <ProductionFlow
                  title={t('newproj_flow_title')}
                  count={stageCountLabel(flowStages.length)}
                  startLabel={t('newproj_flow_start')}
                  stages={flowStages}
                />
              </div>
            </aside>

            <div className="min-w-0 animate-in fade-in-0 slide-in-from-bottom-3 fill-mode-both duration-700">
              <div className="lg:hidden">
                <ProjectPoster
                  compact
                  art={CATEGORY_ART[activeCategoryCard.id]}
                  icon={ActiveIcon}
                  typeTitle={activeTitle}
                  eyebrow={t('newproj_preview_label')}
                  name={name}
                  untitled={t('newproj_preview_untitled')}
                  chips={posterChips}
                  action={changeTypeButton}
                />
              </div>

              <header className="mt-8 lg:mt-1">
                <p className="font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">02 · {t('newproj_step_details')}</p>
                <h2 className="mt-3 font-display text-[clamp(2rem,4vw,3rem)] font-medium leading-[1.05] tracking-[-0.02em] text-ink">
                  {t('newproj_details_heading')}
                </h2>
                <p className="mt-3 max-w-2xl text-body text-ink-muted">{t(`newproj_cat_${activeCategoryCard.id}_desc` as TranslationKey)}</p>
              </header>

              <div className="mt-8 divide-y divide-line overflow-hidden rounded-[28px] border border-line bg-surface/55 shadow-card backdrop-blur-xl">
                {/* Variant */}
                <FormSection index={nextSection()} title={t('newproj_select_variant')}>
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    {variants.map((variant) => (
                      <VariantTile
                        key={variant.type}
                        label={variantLabel(variant.label)}
                        icon={variantIcon(variant)}
                        selected={selectedType === variant.type}
                        adult={variant.isNsfw}
                        adultTitle={t('newproj_adult')}
                        disabled={loading}
                        onSelect={() => chooseType(variant.type)}
                      />
                    ))}
                  </div>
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
                    className="h-14 rounded-2xl px-5 text-title-md font-medium focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.16)]"
                  />
                </FormSection>

                {/* Series: required, explicit choice (#986) */}
                {showSeries && selectedType && user && (
                  <FormSection index={nextSection()} title={t('series_section_title')} hint={t('series_section_hint')}>
                    <ContinuitySection
                      value={series}
                      onChange={(patch) => setSeries((prev) => ({ ...prev, ...patch }))}
                      projectType={selectedType}
                      mode="create"
                      user={{ id: user.id, role: user.role }}
                      disabled={loading}
                      bare
                    />
                    {!seriesChosen && (
                      <p className="mt-3 flex items-center gap-2 text-small text-status-draft">
                        <TriangleAlert className="size-4 shrink-0" aria-hidden />
                        {t('series_required_hint')}
                      </p>
                    )}
                  </FormSection>
                )}

                {/* Content language (#1122) */}
                {showLanguage && (
                  <FormSection index={nextSection()} title={t('mithril_project_output_language')} hint={t('mithril_project_output_language_hint')}>
                    <OutputLanguageField
                      value={outputLanguage ?? 'ko'}
                      onChange={setOutputLanguage}
                      disabled={loading}
                      bare
                    />
                  </FormSection>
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
                        rows={8}
                        aria-label={t('newproj_story_text')}
                        className="min-h-48 resize-y rounded-2xl leading-relaxed focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]"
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
                            className="min-h-20 resize-y rounded-2xl focus:ring-0 focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]"
                          />
                        </Setting>
                      </div>
                    </FormSection>
                  </>
                )}
              </div>

              {error && (
                <p role="alert" className="mt-4 flex items-start gap-2 rounded-2xl border border-status-failed/30 bg-status-failed/10 px-4 py-3 text-small text-status-failed">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {error}
                </p>
              )}

              <div className="mt-6 lg:hidden">
                <ProductionFlow
                  title={t('newproj_flow_title')}
                  count={stageCountLabel(flowStages.length)}
                  startLabel={t('newproj_flow_start')}
                  stages={flowStages}
                />
              </div>
            </div>
          </div>

          {/* Actions, always in reach */}
          <div className="fixed inset-x-0 bottom-0 z-20 border-t border-white/[0.06] bg-canvas/75 pb-[env(safe-area-inset-bottom)] backdrop-blur-2xl">
            <span aria-hidden className="absolute inset-x-0 -top-px h-px bg-[linear-gradient(90deg,transparent,rgb(var(--m-brand-strong)/0.35),transparent)]" />
            <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-3.5 sm:px-8">
              <span className="relative hidden size-11 shrink-0 overflow-hidden rounded-xl border border-white/10 sm:block">
                <Image src={CATEGORY_ART[activeCategoryCard.id]} alt="" fill sizes="44px" className="object-cover" />
              </span>
              <p className="hidden min-w-0 flex-1 truncate text-small text-ink-muted sm:block">
                <span className="font-semibold text-ink">{activeTitle}</span>
                {selectedVariant && <> · {variantLabel(selectedVariant.label)}</>}
                {name.trim() && <> · {name.trim()}</>}
              </p>
              <UiButton variant="ghost" onClick={handleBack} disabled={loading} className="ml-auto sm:ml-0">
                {t('newproj_back')}
              </UiButton>
              <UiButton
                size="lg"
                onClick={() => void handleCreate()}
                disabled={startDisabled}
                loading={loading}
                className="min-w-[10rem] disabled:bg-none disabled:bg-white/[0.06] disabled:text-ink-subtle disabled:opacity-100 disabled:shadow-none"
              >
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

/** One numbered part of the form, inside the shared glass panel. */
function FormSection({ index, title, hint, aside, children }: { index: string; title?: string; hint?: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="px-5 py-6 sm:px-7 sm:py-7">
      {title && (
        <div className="mb-4 flex items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <span className="mt-0.5 flex h-6 min-w-[2.25rem] items-center justify-center rounded-full border border-brand-strong/25 bg-brand/10 px-2 font-label text-[11px] tracking-[0.12em] text-brand-strong">
              {index}
            </span>
            <div className="min-w-0">
              <h2 className="text-body-lg font-semibold text-ink">{title}</h2>
              {hint && <p className="mt-0.5 text-small text-ink-subtle">{hint}</p>}
            </div>
          </div>
          {aside && <span className="shrink-0 pt-1 text-small text-ink-subtle">{aside}</span>}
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
