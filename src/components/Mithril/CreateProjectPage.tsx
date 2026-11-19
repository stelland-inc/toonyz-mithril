"use client";

import { Suspense, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Image from 'next/image';
import { BookText, ImagePlay, Shell, TvMinimalPlay, ScrollText, Clapperboard, ArrowLeft, Loader2 } from 'lucide-react';
import { Input } from '@/components/shadcnUI/Input';
import { Textarea } from '@/components/shadcnUI/Textarea';
import { Button } from '@/components/shadcnUI/Button';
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

  return (
    <div className="min-h-screen bg-[#0d0e10] text-white flex flex-col">
      {/* Header — pinned to top */}
      <div className="px-6 pt-10 pb-4">
        <div className="flex items-center gap-3">
          <Button
            variant="ghost"
            onClick={handleBack}
            className="h-auto w-auto p-1.5 rounded-lg text-gray-500 hover:text-white hover:bg-white/[0.06] transition-colors"
            aria-label={t("newproj_go_back")}
          >
            <ArrowLeft className="w-5 h-5" />
          </Button>
          <h1 className="text-2xl font-bold tracking-tight">{t("newproj_title")}</h1>
        </div>
      </div>

      <div className="flex-1 flex flex-col justify-center px-6 pb-12">
        {/* Step 1 — Category selection */}
        {step === 1 && (
          <div key="step-1" className="animate-fade-in">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-10 mx-auto">
              {CATEGORIES.map((category) => (
                <Button
                  key={category.id}
                  variant="ghost"
                  onClick={() => handleCategorySelect(category)}
                  className="h-auto bg-[#14151a] border border-white/[0.06] rounded-2xl p-7 cursor-pointer transition-all duration-200 hover:border-[#619CD1]/40 hover:bg-[#1a1c23] group text-left flex flex-col items-start justify-start whitespace-normal"
                >
                  <h2 className="text-xl font-bold text-white mb-6">{t(`newproj_cat_${category.id}_title` as TranslationKey)}</h2>
                  <div className="text-[#619CD1] mb-6 [&>svg]:w-12 [&>svg]:h-12">{category.icon}</div>
                  <p className="text-sm text-gray-400 leading-relaxed">{t(`newproj_cat_${category.id}_desc` as TranslationKey)}</p>
                </Button>
              ))}
            </div>
          </div>
        )}

        {/* Step 2 — Variant + name */}
        {step === 2 && activeCategoryCard && (
          <div key="step-2" className="animate-fade-in flex flex-col items-center">

            {/* Breadcrumb */}
            <p className="text-xs text-gray-500 mb-6 uppercase tracking-widest">
              {t(`newproj_cat_${activeCategoryCard.id}_title` as TranslationKey)}
            </p>

            <div className="bg-[#14151a] border border-white/[0.06] rounded-2xl p-8 w-full max-w-xl">

              {/* Variant chips */}
              <div className="mb-6">
                <p className="text-sm text-gray-400 mb-3">{t("newproj_select_variant")}</p>
                <div className="flex flex-wrap gap-2">
                  {variants.map((variant) => {
                    const isSelected = selectedType === variant.type;
                    // Not the native `disabled` attribute: a disabled button swallows the click,
                    // and the click is what shows the "coming soon" notice.
                    const isUnavailable = isVariantUnavailable(variant);
                    return (
                      <Button
                        key={variant.type}
                        variant="ghost"
                        onClick={() => {
                          if (!isUnavailable) chooseType(variant.type);
                        }}
                        onMouseMove={isUnavailable ? (e) => setComingSoonTip({ x: e.clientX, y: e.clientY }) : undefined}
                        onMouseLeave={isUnavailable ? () => setComingSoonTip(null) : undefined}
                        disabled={loading}
                        aria-disabled={isUnavailable || undefined}
                        className={`h-auto gap-2 px-4 py-2 rounded-full border text-sm font-medium transition-all duration-150 ${
                          isUnavailable
                            ? 'bg-white/[0.02] border-white/10 text-gray-500 opacity-50 cursor-pointer hover:bg-white/[0.02]'
                            : isSelected
                              ? 'bg-[#619CD1]/20 border-[#619CD1] text-white hover:bg-[#619CD1]/20'
                              : 'bg-white/[0.04] border-white/10 text-gray-300 hover:border-white/20 hover:bg-white/[0.04]'
                        } disabled:opacity-50`}
                      >
                        {variantLabel(variant.label)}
                        {variant.isNsfw && (
                          <span className="text-[10px] font-bold px-1 py-0.5 rounded bg-red-900/50 text-red-400 leading-none">
                            18+
                          </span>
                        )}
                      </Button>
                    );
                  })}
                </div>
                {comingSoonTip && (
                  <span
                    role="tooltip"
                    className="pointer-events-none fixed z-50 rounded bg-black/80 px-2 py-1 text-xs text-white"
                    style={{ left: comingSoonTip.x + 14, top: comingSoonTip.y + 14 }}
                  >
                    {t('newproj_variant_coming_soon')}
                  </span>
                )}
              </div>

              {/* Project name */}
              <div className="mb-6">
                <p className="text-sm text-gray-400 mb-2">{t("newproj_project_name")}</p>
                <Input
                  placeholder={t("newproj_name_placeholder")}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  disabled={loading}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && name.trim() && !loading) {
                      void handleCreate();
                    }
                  }}
                  autoFocus
                  className="bg-white/[0.04] border-white/10 text-white placeholder:text-gray-600 focus:border-[#619CD1]/60"
                />
                {error && (
                  <p className="text-sm text-red-400 mt-2">{error}</p>
                )}
              </div>

              {/* Series: required, explicit choice (#986) */}
              {showSeries && selectedType && user && (
                <div className="mb-6">
                  <ContinuitySection
                    value={series}
                    onChange={(patch) => setSeries((prev) => ({ ...prev, ...patch }))}
                    projectType={selectedType}
                    mode="create"
                    user={{ id: user.id, role: user.role }}
                    disabled={loading}
                  />
                  {!seriesChosen && (
                    <p className="text-xs text-gray-500 mt-2">{t('series_required_hint')}</p>
                  )}
                </div>
              )}

              {/* Text-to-video only: story text + video composition settings, inline */}
              {showFullSettings && (
                <div className="space-y-5 mb-6">
                  <div>
                    <p className="text-sm text-gray-400 mb-2">{t("newproj_story_text")}</p>
                    <Textarea
                      value={storyText}
                      onChange={(e) => setStoryText(e.target.value)}
                      placeholder={t("newproj_story_placeholder")}
                      rows={5}
                      className="w-full resize-none rounded-lg border-white/10 bg-white/[0.04] px-3.5 py-3 !text-[13px] text-white placeholder:text-white/25 focus-visible:border-[#619CD1]/60"
                    />
                  </div>

                  <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_video_model")}</p>
                <div className="flex gap-2">
                  {MODEL_OPTIONS.map((opt) => (
                    <Button
                      key={opt.value}
                      type="button"
                      variant="ghost"
                      onClick={() => setSelectedModel(opt.value)}
                      className={`h-auto px-4 py-2 rounded-full border text-[13px] font-medium transition-colors ${
                        selectedModel === opt.value
                          ? 'border-[#619CD1] bg-[#619CD1]/15 text-white hover:bg-[#619CD1]/15'
                          : 'border-white/10 text-white/60 hover:text-white hover:border-white/30 hover:bg-transparent'
                      }`}
                    >
                      {opt.label}
                    </Button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_upload_type")}</p>
                <div className="flex items-center rounded-[10px] border border-white/10 p-0.5 w-fit">
                  {([
                    { value: 'novel', label: t('newproj_full_novel') },
                    { value: 'chapter', label: t('newproj_single_chapter') },
                  ] as const).map((opt) => (
                    <Button
                      key={opt.value}
                      type="button"
                      variant="ghost"
                      onClick={() => setUploadType(opt.value)}
                      className={`h-auto px-3.5 py-[7px] rounded-[8px] text-[13px] font-medium whitespace-nowrap transition-colors ${
                        uploadType === opt.value ? 'bg-[#619CD1] text-white hover:bg-[#619CD1]' : 'text-white/50 hover:text-white hover:bg-transparent'
                      }`}
                    >
                      {opt.label}
                    </Button>
                  ))}
                </div>
              </div>

              <WorkGenreChips value={genre} onChange={setGenre} />

              {uploadType === 'novel' && (
                <div>
                  <p className="text-sm text-gray-400 mb-2">{t("newproj_episode_count")}</p>
                  <Input
                    type="number"
                    min={2}
                    max={50}
                    value={episodeCount}
                    onChange={(e) => {
                      const parsed = parseInt(e.target.value, 10);
                      if (!Number.isNaN(parsed)) setEpisodeCount(Math.max(2, Math.min(50, parsed)));
                    }}
                    className="w-24 h-auto rounded-lg border-white/10 bg-white/[0.04] px-3 py-2 !text-[14px] text-white focus-visible:border-[#619CD1]/60"
                  />
                </div>
              )}

              <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_duration")}</p>
                <div className="flex gap-2">
                  {QUICKSTART_DURATIONS.map((opt) => (
                    <Button
                      key={opt.value}
                      type="button"
                      variant="ghost"
                      onClick={() => setTargetDuration(opt.value)}
                      className={`h-auto px-4 py-2 rounded-full border text-[13px] font-medium transition-colors ${
                        targetDuration === opt.value
                          ? 'border-[#619CD1] bg-[#619CD1]/15 text-white hover:bg-[#619CD1]/15'
                          : 'border-white/10 text-white/60 hover:text-white hover:border-white/30 hover:bg-transparent'
                      }`}
                    >
                      {opt.label}
                    </Button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_aspect_ratio")}</p>
                <div className="flex gap-2">
                  {ASPECT_RATIOS.map((ar) => (
                    <Button
                      key={ar.value}
                      type="button"
                      variant="ghost"
                      onClick={() => setAspectRatio(ar.value)}
                      className={`h-auto px-4 py-2 rounded-full border text-[13px] font-medium transition-colors ${
                        aspectRatio === ar.value
                          ? 'border-[#619CD1] bg-[#619CD1]/15 text-white hover:bg-[#619CD1]/15'
                          : 'border-white/10 text-white/60 hover:text-white hover:border-white/30 hover:bg-transparent'
                      }`}
                    >
                      {ar.value}
                    </Button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_directing_style")}</p>
                <select
                  value={directingStyleId ?? ''}
                  onChange={(e) => {
                    setDirectingStyleId(e.target.value || undefined);
                    if (e.target.value) setVisualStyleId(undefined);
                  }}
                  className="w-full rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2 text-[13px] text-white outline-none focus:border-[#619CD1]/60"
                >
                  <option value="" className="bg-[#0E0E0E]">{t("newproj_style_none")}</option>
                  {ALL_STYLE_IDS.map((id) => {
                    const entry = getStyleEntry(id);
                    if (!entry) return null;
                    return (
                      <option key={id} value={id} className="bg-[#0E0E0E]">
                        {entry.preset.displayName} / {t(entry.card.titleKey)}
                      </option>
                    );
                  })}
                </select>
              </div>

              {packOptions.length > 0 && (
                <div>
                  <p className="text-sm text-gray-400 mb-2">{t("newproj_visual_style_pack")}</p>
                  <VisualStylePackGrid
                    options={packOptions}
                    selectedId={visualStyleId}
                    onSelect={(id) => {
                      setVisualStyleId(id);
                      setDirectingStyleId(undefined);
                    }}
                  />
                </div>
              )}

              <div>
                <p className="text-sm text-gray-400 mb-2">{t("newproj_instructions")} <span className="text-white/30">{t("newproj_optional")}</span></p>
                <Textarea
                  value={customInstruction}
                  onChange={(e) => setCustomInstruction(e.target.value)}
                  placeholder={t("newproj_instructions_placeholder")}
                  rows={2}
                  className="w-full resize-none rounded-lg border-white/10 bg-white/[0.04] px-3 py-2 !text-[13px] text-white placeholder:text-white/25 focus-visible:border-[#619CD1]/60"
                />
              </div>

                </div>
              )}

              {/* Actions */}
              <div className="flex items-center gap-3">
                <Button
                  onClick={() => void handleCreate()}
                  disabled={loading || !name.trim() || (showSeries && !seriesChosen) || (showFullSettings && (!storyText.trim() || !genre))}
                  className="bg-[#619CD1] hover:bg-[#4A84BA] text-white"
                >
                  {loading ? (
                    <>
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                      {t("newproj_creating")}
                    </>
                  ) : (
                    t('newproj_start')
                  )}
                </Button>
                <Button
                  variant="ghost"
                  onClick={handleBack}
                  disabled={loading}
                  className="h-auto p-0 text-sm text-gray-500 hover:text-gray-300 hover:bg-transparent transition-colors disabled:opacity-50"
                >
                  {t("newproj_back")}
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}