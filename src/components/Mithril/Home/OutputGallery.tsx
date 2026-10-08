'use client';

import { motion } from 'framer-motion';
import Image from 'next/image';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ImageOff, Loader2 } from 'lucide-react';
import {
  listProjects,
  getVideoClips,
  getClips,
  ProjectMetadata,
} from '../services/firestore';
import { useMithrilAuth } from '../auth';
import {
  TYPE_CATEGORY_MAP,
  CATEGORY_CONFIG,
  TypeCategory,
} from '../ProjectListPage';
import { Button } from '@/components/shadcnUI/Button';

type GuidedCategory = Extract<
  TypeCategory,
  'webnovel-trailer' | 'novel-to-video'
>;

// Guided categories, in display order.
const GUIDED_CATEGORIES: GuidedCategory[] = [
  'webnovel-trailer',
  'novel-to-video',
];

// Short labels for the guided gallery chrome.
const CATEGORY_SHORT_LABEL: Record<GuidedCategory, string> = {
  'webnovel-trailer': 'Trailer',
  'novel-to-video': 'Novel → Video',
};

// Sample fallback thumbnails (local, safe for next/image) — mirrors Home.tsx.
const SAMPLE_THUMBNAILS = [
  '/samples/thumbnails/내 딸이 검술 천재.webp',
  '/samples/thumbnails/리더-읽는 자.webp',
  '/samples/thumbnails/손님.jpg',
  '/samples/thumbnails/전생의 프로가 꿀 빠는 법.webp',
  '/samples/thumbnails/맛있는 스캔들.jpg',
  '/samples/thumbnails/마성의 신입사원.jpg',
  '/samples/thumbnails/이세계의 정령사가 되었다.webp',
  '/samples/thumbnails/레벨업하는 무신님.webp',
];

type CategoryFilter = GuidedCategory | 'all';

function isGuidedCategory(cat: TypeCategory | undefined): cat is GuidedCategory {
  return cat != null && (GUIDED_CATEGORIES as TypeCategory[]).includes(cat);
}

// A preview is either an S3 image, an S3 video (first frame as poster), or none.
type PreviewKind = 'image' | 'video' | 'none';
interface PreviewState {
  kind: PreviewKind;
  src: string;
}

const CONCURRENCY = 3;

/**
 * Best-effort bounded enrichment for a single project: find a thumbnail when
 * `thumbnailRef` is absent. Prefers a generated video first-frame, then a
 * storyboard image. Swallows per-project errors.
 */
async function resolvePreview(project: ProjectMetadata): Promise<PreviewState> {
  if (project.thumbnailRef) {
    return { kind: 'image', src: project.thumbnailRef };
  }

  try {
    const videoClips = await getVideoClips(project.id);
    const withVideo = videoClips.find((c) => !!c.videoRef);
    if (withVideo?.videoRef) {
      return { kind: 'video', src: withVideo.videoRef };
    }
  } catch (err) {
    console.warn(`OutputGallery: getVideoClips failed for ${project.id}`, err);
  }

  try {
    const clips = await getClips(project.id, 0);
    const withImage = clips.find((c) => !!c.imageRef);
    if (withImage?.imageRef) {
      return { kind: 'image', src: withImage.imageRef };
    }
  } catch (err) {
    console.warn(`OutputGallery: getClips failed for ${project.id}`, err);
  }

  return { kind: 'none', src: '' };
}

interface OutputGalleryProps {
  onBack: () => void;
}

export default function OutputGallery({ onBack }: OutputGalleryProps) {
  const router = useRouter();
  const { user } = useMithrilAuth();

  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<CategoryFilter>('all');
  // Per-project resolved preview (project.id → PreviewState).
  const [previews, setPreviews] = useState<Record<string, PreviewState>>({});

  // ── Load the user's projects (guided categories only) ──
  useEffect(() => {
    if (!user) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        const all = await listProjects(user);
        // Keep only the 4 guided categories; listProjects is already
        // updatedAt-desc, so group order is preserved by filtering.
        const guided = all.filter((p) =>
          isGuidedCategory(TYPE_CATEGORY_MAP[p.projectType])
        );
        if (!cancelled) setProjects(guided);
      } catch (err) {
        console.error('OutputGallery: failed to list projects', err);
        if (!cancelled) setProjects([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user]);

  // ── Bounded, best-effort thumbnail enrichment (concurrency-capped) ──
  useEffect(() => {
    if (projects.length === 0) return;
    let cancelled = false;

    // thumbnailRef projects resolve synchronously; the rest need a fetch.
    const needsFetch = projects.filter((p) => !p.thumbnailRef);

    // Seed previews for projects that already have a thumbnailRef.
    setPreviews((prev) => {
      const next = { ...prev };
      for (const p of projects) {
        if (p.thumbnailRef && !next[p.id]) {
          next[p.id] = { kind: 'image', src: p.thumbnailRef };
        }
      }
      return next;
    });

    let index = 0;
    async function worker() {
      while (!cancelled && index < needsFetch.length) {
        const current = needsFetch[index++];
        const preview = await resolvePreview(current);
        if (cancelled) return;
        setPreviews((prev) => ({ ...prev, [current.id]: preview }));
      }
    }

    const workers = Array.from(
      { length: Math.min(CONCURRENCY, needsFetch.length) },
      () => worker()
    );
    void Promise.all(workers);

    return () => {
      cancelled = true;
    };
  }, [projects]);

  // ── Filtered view + group counts ──
  const counts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const p of projects) {
      const cat = TYPE_CATEGORY_MAP[p.projectType];
      if (cat) map[cat] = (map[cat] ?? 0) + 1;
    }
    return map;
  }, [projects]);

  const filtered = useMemo(() => {
    if (filter === 'all') return projects;
    return projects.filter((p) => TYPE_CATEGORY_MAP[p.projectType] === filter);
  }, [projects, filter]);

  const showSampleFallback = !loading && filtered.length === 0;

  function openProject(id: string) {
    router.push('/mithril/studio?project=' + id);
  }

  return (
    <div className="min-h-screen w-full bg-[#0d0e10] text-white flex flex-col lg:flex-row">
      {/* ── Left rail ── */}
      <aside className="lg:w-64 shrink-0 border-b lg:border-b-0 lg:border-r border-white/[0.06] px-6 py-8 flex flex-col gap-6">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Your outputs</h1>
          <p className="text-xs text-gray-500 mt-1">Everything you have generated</p>
        </div>

        <Button
          variant="ghost"
          onClick={onBack}
          className="h-auto justify-start gap-2 text-sm text-gray-300 hover:text-white bg-[#14151a] hover:bg-[#14151a] border border-white/[0.06] rounded-lg px-3 py-2 transition-colors hover:border-[#619CD1]/40"
        >
          <ArrowLeft className="w-4 h-4" />
          Home / Create
        </Button>

        {/* Group list with counts */}
        <nav className="flex flex-col gap-1">
          <Button
            variant="ghost"
            onClick={() => setFilter('all')}
            className={`h-auto justify-between text-sm rounded-lg px-3 py-2 transition-colors ${
              filter === 'all'
                ? 'bg-[#619CD1]/15 text-[#619CD1] hover:bg-[#619CD1]/15'
                : 'text-gray-400 hover:text-white hover:bg-white/[0.04]'
            }`}
          >
            <span>All outputs</span>
            <span className="text-xs opacity-70">{projects.length}</span>
          </Button>
          {GUIDED_CATEGORIES.map((cat) => (
            <Button
              key={cat}
              variant="ghost"
              onClick={() => setFilter(cat)}
              className={`h-auto justify-between text-sm rounded-lg px-3 py-2 transition-colors ${
                filter === cat
                  ? 'bg-[#619CD1]/15 text-[#619CD1] hover:bg-[#619CD1]/15'
                  : 'text-gray-400 hover:text-white hover:bg-white/[0.04]'
              }`}
            >
              <span>{CATEGORY_SHORT_LABEL[cat]}</span>
              <span className="text-xs opacity-70">{counts[cat] ?? 0}</span>
            </Button>
          ))}
        </nav>
      </aside>

      {/* ── Right region ── */}
      <main className="flex-1 px-6 sm:px-10 py-8 flex flex-col gap-8">
        {/* Top-right — category icon filter */}
        <div className="flex flex-wrap items-center gap-3">
          <FilterChip
            active={filter === 'all'}
            onClick={() => setFilter('all')}
            label="All"
          />
          {GUIDED_CATEGORIES.map((cat) => {
            const config = CATEGORY_CONFIG[cat];
            return (
              <Button
                key={cat}
                variant="ghost"
                onClick={() => setFilter(cat)}
                title={CATEGORY_SHORT_LABEL[cat]}
                className={`h-auto gap-2 rounded-xl border px-4 py-2.5 transition-all duration-150 ${
                  filter === cat
                    ? 'border-[#619CD1] bg-[#619CD1]/10 hover:bg-[#619CD1]/10'
                    : 'border-white/[0.06] bg-[#14151a] hover:border-[#619CD1]/40 hover:bg-[#1a1c23]'
                }`}
              >
                <span className={`${config.iconBg} ${config.accent} p-1.5 rounded-lg [&>svg]:w-5 [&>svg]:h-5`}>
                  {config.icon}
                </span>
                <span className="text-sm font-medium hidden sm:inline">
                  {CATEGORY_SHORT_LABEL[cat]}
                </span>
              </Button>
            );
          })}
        </div>

        {/* Bottom-right — preview grid */}
        {loading ? (
          <div className="flex-1 flex items-center justify-center text-gray-500">
            <Loader2 className="w-6 h-6 animate-spin" />
          </div>
        ) : showSampleFallback ? (
          <SampleFallback />
        ) : (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.25 }}
            className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-4"
          >
            {filtered.map((project) => (
              <OutputTile
                key={project.id}
                project={project}
                preview={previews[project.id]}
                onOpen={() => openProject(project.id)}
              />
            ))}
          </motion.div>
        )}
      </main>
    </div>
  );
}

// ─── Sub-components ───

function FilterChip({
  active,
  onClick,
  label,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
}) {
  return (
    <Button
      variant="ghost"
      onClick={onClick}
      className={`h-auto rounded-xl border px-4 py-2.5 text-sm font-medium transition-all duration-150 ${
        active
          ? 'border-[#619CD1] bg-[#619CD1]/10 text-[#619CD1] hover:bg-[#619CD1]/10'
          : 'border-white/[0.06] bg-[#14151a] text-gray-300 hover:border-[#619CD1]/40 hover:bg-[#1a1c23]'
      }`}
    >
      {label}
    </Button>
  );
}

function OutputTile({
  project,
  preview,
  onOpen,
}: {
  project: ProjectMetadata;
  preview: PreviewState | undefined;
  onOpen: () => void;
}) {
  const cat = TYPE_CATEGORY_MAP[project.projectType];
  const config = cat ? CATEGORY_CONFIG[cat] : null;
  const typeLabel = isGuidedCategory(cat)
    ? CATEGORY_SHORT_LABEL[cat]
    : project.projectType;
  // Undefined preview = still resolving; 'none' = resolved with no media.
  const resolving = preview === undefined;

  return (
    <Button
      variant="ghost"
      onClick={onOpen}
      className="h-auto flex-col items-start justify-start whitespace-normal p-0 text-left bg-[#14151a] hover:bg-[#1a1c23] border border-white/[0.06] rounded-xl overflow-hidden transition-all duration-150 hover:border-[#619CD1]/40 group"
    >
      <div className="relative aspect-video w-full bg-[#0d0e10] overflow-hidden">
        {preview?.kind === 'video' ? (
          // S3 video — first frame acts as the poster.
          // eslint-disable-next-line jsx-a11y/media-has-caption
          <video
            src={preview.src}
            preload="metadata"
            muted
            playsInline
            className="w-full h-full object-cover"
          />
        ) : preview?.kind === 'image' ? (
          // S3-hosted image — plain <img> (matches StoryboardEditor; avoids
          // env-dependent next/image remotePatterns allowlisting).
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={preview.src}
            alt={project.name}
            className="w-full h-full object-cover"
          />
        ) : (
          <div
            className={`w-full h-full flex items-center justify-center ${config?.iconBg ?? 'bg-gray-500/10'} ${config?.accent ?? 'text-gray-500'}`}
          >
            {resolving ? (
              <Loader2 className="w-5 h-5 animate-spin opacity-60" />
            ) : config ? (
              <span className="[&>svg]:w-8 [&>svg]:h-8 opacity-70">{config.icon}</span>
            ) : (
              <ImageOff className="w-6 h-6 opacity-50" />
            )}
          </div>
        )}
      </div>
      <div className="px-3 py-2.5">
        <p className="text-sm font-medium text-white truncate">{project.name}</p>
        <p className="text-xs text-gray-500 mt-0.5">{typeLabel}</p>
      </div>
    </Button>
  );
}

function SampleFallback() {
  return (
    <div className="flex-1 flex flex-col gap-4">
      <p className="text-sm text-gray-500">
        Sample outputs — create your first project to see your own here.
      </p>
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-4">
        {SAMPLE_THUMBNAILS.map((src) => (
          <div
            key={src}
            className="relative aspect-[3/4] w-full rounded-xl overflow-hidden border border-white/[0.06] bg-[#14151a] opacity-70"
          >
            <Image src={src} alt="" fill sizes="240px" className="object-cover" />
          </div>
        ))}
      </div>
    </div>
  );
}
