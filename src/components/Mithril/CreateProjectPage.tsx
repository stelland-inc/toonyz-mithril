"use client";

import { Suspense, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { BookText, ImagePlay, Shell, TvMinimalPlay, ScrollText, Clapperboard, ArrowLeft, Loader2 } from 'lucide-react';
import { Input } from '@/components/shadcnUI/Input';
import { Button } from '@/components/shadcnUI/Button';
import { createProject, getProject } from './services/firestore';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { ProjectType } from './config/projectTypes';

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
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function handleCategorySelect(category: CategoryCard) {
    setSelectedCategory(category.id);
    const variants = CATEGORY_VARIANTS[category.id];
    setSelectedType(variants[0].type);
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
      setSelectedType(null);
      setError(null);
    } else {
      router.back();
    }
  }

  async function handleCreate() {
    if (!name.trim()) {
      setError('Project name is required');
      return;
    }
    if (!selectedType) {
      setError('Please select a project type');
      return;
    }
    if (!user) {
      setError('You must be logged in to create a project');
      return;
    }

    try {
      setLoading(true);
      setError(null);
      const projectId = await createProject({ name: name.trim(), projectType: selectedType, ownerId: user.id });
      const newProject = await getProject(projectId);
      if (newProject) {
        router.push('/mithril?project=' + projectId);
      }
    } catch (err) {
      console.error('Failed to create project:', err);
      setError('Failed to create project. Please try again.');
    } finally {
      setLoading(false);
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
          <button
            onClick={handleBack}
            className="p-1.5 rounded-lg text-gray-500 hover:text-white hover:bg-white/[0.06] transition-colors"
            aria-label="Go back"
          >
            <ArrowLeft className="w-5 h-5" />
          </button>
          <h1 className="text-2xl font-bold tracking-tight">New Project</h1>
        </div>
      </div>

      <div className="flex-1 flex flex-col justify-center px-6 pb-12">
        {/* Step 1 — Category selection */}
        {step === 1 && (
          <div key="step-1" className="animate-fade-in">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-10 mx-auto">
              {CATEGORIES.map((category) => (
                <button
                  key={category.id}
                  onClick={() => handleCategorySelect(category)}
                  className="bg-[#14151a] border border-white/[0.06] rounded-2xl p-7 cursor-pointer transition-all duration-200 hover:border-[#619CD1]/40 hover:bg-[#1a1c23] group text-left flex flex-col"
                >
                  <h2 className="text-xl font-bold text-white mb-6">{category.title}</h2>
                  <div className="text-[#619CD1] mb-6 [&>svg]:w-12 [&>svg]:h-12">{category.icon}</div>
                  <p className="text-sm text-gray-400 leading-relaxed">{category.description}</p>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Step 2 — Variant + name */}
        {step === 2 && activeCategoryCard && (
          <div key="step-2" className="animate-fade-in flex flex-col items-center">

            {/* Breadcrumb */}
            <p className="text-xs text-gray-500 mb-6 uppercase tracking-widest">
              {activeCategoryCard.title}
            </p>

            <div className="bg-[#14151a] border border-white/[0.06] rounded-2xl p-8 w-full max-w-xl">

              {/* Variant chips */}
              <div className="mb-6">
                <p className="text-sm text-gray-400 mb-3">Select variant</p>
                <div className="flex flex-wrap gap-2">
                  {variants.map((variant) => {
                    const isSelected = selectedType === variant.type;
                    return (
                      <button
                        key={variant.type}
                        onClick={() => setSelectedType(variant.type)}
                        disabled={loading}
                        className={`flex items-center gap-2 px-4 py-2 rounded-full border text-sm font-medium transition-all duration-150 ${
                          isSelected
                            ? 'bg-[#619CD1]/20 border-[#619CD1] text-white'
                            : 'bg-white/[0.04] border-white/10 text-gray-300 hover:border-white/20'
                        } disabled:opacity-50`}
                      >
                        {variant.label}
                        {variant.isNsfw && (
                          <span className="text-[10px] font-bold px-1 py-0.5 rounded bg-red-900/50 text-red-400 leading-none">
                            18+
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Project name */}
              <div className="mb-6">
                <p className="text-sm text-gray-400 mb-2">Project name</p>
                <Input
                  placeholder="e.g., My Story Chapter 1"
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

              {/* Actions */}
              <div className="flex items-center gap-3">
                <Button
                  onClick={() => void handleCreate()}
                  disabled={loading || !name.trim()}
                  className="bg-[#619CD1] hover:bg-[#4A84BA] text-white"
                >
                  {loading ? (
                    <>
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                      Creating...
                    </>
                  ) : (
                    'Start'
                  )}
                </Button>
                <button
                  onClick={handleBack}
                  disabled={loading}
                  className="text-sm text-gray-500 hover:text-gray-300 transition-colors disabled:opacity-50"
                >
                  Back
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}