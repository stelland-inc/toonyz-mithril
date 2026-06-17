'use client';

import { motion } from 'framer-motion';
import Image from 'next/image';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { Loader2, LayoutGrid } from 'lucide-react';
import { createProject } from '../services/firestore';
import { useMithrilAuth } from '../auth';
import OutputGallery from './OutputGallery';

// ─── Scrolling thumbnail wall (promoted from src/app/poster/page.tsx) ───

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
];

const COLS: number[][] = [
  [0, 3, 6, 9, 1, 4, 7],
  [2, 5, 8, 0, 3, 6, 9],
  [1, 4, 7, 2, 5, 8, 0],
  [6, 9, 2, 5, 1, 4, 7],
];
const DURATIONS = [28, 22, 32, 25];
const ITEM_H = 270;

function ScrollColumn({ indices, duration, reversed }: { indices: number[]; duration: number; reversed?: boolean }) {
  const totalH = indices.length * ITEM_H;
  return (
    <div className="relative overflow-hidden flex-1" style={{ height: '100vh' }}>
      <motion.div
        className="flex flex-col will-change-transform"
        animate={{ y: reversed ? [-totalH, 0] : [0, -totalH] }}
        transition={{ duration, repeat: Infinity, ease: 'linear' }}
      >
        {[...indices, ...indices].map((idx, i) => (
          <div key={i} className="flex-shrink-0 overflow-hidden" style={{ height: ITEM_H }}>
            <Image src={THUMBNAILS[idx]} alt="" width={240} height={ITEM_H} className="object-cover w-full h-full" />
          </div>
        ))}
      </motion.div>
    </div>
  );
}

function ScrollWall() {
  return (
    <div className="absolute inset-0 flex">
      {COLS.map((col, i) => (
        <ScrollColumn key={i} indices={col} duration={DURATIONS[i]} reversed={i % 2 === 1} />
      ))}
    </div>
  );
}

// ─── Guide preview (delivered stills) ───

interface GuideStep {
  src: string;
  label: string;
}

const GUIDE_STEPS: GuideStep[] = [
  { src: '/samples/features/source-structuring/01.webp', label: 'Structure your source' },
  { src: '/samples/features/scene-script/01.webp', label: 'Scene & script' },
  { src: '/samples/features/draft-output/01.webp', label: 'Draft output' },
];

export default function Home() {
  const router = useRouter();
  const { user } = useMithrilAuth();
  const [mounted, setMounted] = useState(false);
  const [creating, setCreating] = useState(false);
  const [creatingWebtoon, setCreatingWebtoon] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [createWebtoonError, setCreateWebtoonError] = useState<string | null>(null);
  const [view, setView] = useState<'create' | 'gallery'>('create');

  useEffect(() => setMounted(true), []);

  if (view === 'gallery') {
    return <OutputGallery onBack={() => setView('create')} />;
  }

  async function handleCreate() {
    if (!user || creating) return;
    setCreateError(null);
    try {
      setCreating(true);
      const projectId = await createProject({
        name: 'New project',
        projectType: 'text-to-video',
        ownerId: user.id,
      });
      router.push('/mithril/studio?project=' + projectId);
    } catch (err) {
      console.error('Failed to create project:', err);
      setCreating(false);
      setCreateError('Failed to create project. Try again.');
    }
  }

  async function handleCreateWebtoon() {
    if (!user || creatingWebtoon) return;
    setCreateWebtoonError(null);
    try {
      setCreatingWebtoon(true);
      const projectId = await createProject({
        name: 'New webtoon project',
        projectType: 'webtoon-to-video',
        ownerId: user.id,
      });
      router.push('/mithril/studio?project=' + projectId);
    } catch (err) {
      console.error('Failed to create webtoon project:', err);
      setCreatingWebtoon(false);
      setCreateWebtoonError('Failed to create project. Try again.');
    }
  }

  return (
    <div className="min-h-screen w-full bg-[#0d0e10] text-white flex flex-col lg:flex-row overflow-hidden">
      {/* Left — guide preview + CTA + entries */}
      <div className="flex-1 flex flex-col justify-center px-6 sm:px-10 lg:px-16 py-12 lg:py-0 max-w-3xl">
        <button
          onClick={() => setView('gallery')}
          className="self-start mb-6 flex items-center gap-2 text-sm text-gray-300 hover:text-white bg-[#14151a] border border-white/[0.06] rounded-lg px-3 py-2 transition-colors hover:border-[#619CD1]/40"
        >
          <LayoutGrid className="w-4 h-4" />
          Gallery
        </button>
        <h1 className="text-3xl sm:text-4xl font-bold tracking-tight mb-3">
          Turn your story into video
        </h1>
        <p className="text-gray-400 text-base mb-10 leading-relaxed">
          A guided path from raw source to a production-ready draft.
        </p>

        {/* Guide preview — 3-step pipeline */}
        <div className="flex items-stretch gap-3 mb-12">
          {GUIDE_STEPS.map((step, i) => (
            <div key={step.src} className="flex items-center gap-3">
              <div className="flex flex-col gap-2">
                <div className="relative w-28 sm:w-36 aspect-video rounded-xl overflow-hidden border border-white/[0.06] bg-[#14151a]">
                  <Image src={step.src} alt={step.label} fill sizes="144px" className="object-cover" />
                </div>
                <span className="text-xs text-gray-400 text-center px-1">{step.label}</span>
              </div>
              {i < GUIDE_STEPS.length - 1 && (
                <span className="text-gray-600 text-xl select-none">→</span>
              )}
            </div>
          ))}
        </div>

        {/* Create CTAs */}
        <div className="flex flex-col gap-3">
          <button
            onClick={() => void handleCreate()}
            disabled={creating}
            className="flex items-center justify-between gap-2 bg-[#619CD1] hover:bg-[#4f87be] disabled:opacity-50 disabled:cursor-not-allowed text-white font-semibold rounded-xl px-6 py-4 transition-colors duration-150"
          >
            <div className="flex flex-col items-start gap-0.5">
              <span>Story → Video</span>
              <span className="text-xs font-normal text-blue-100/70">Novel or script to animated video</span>
            </div>
            {creating ? (
              <Loader2 className="w-4 h-4 animate-spin flex-shrink-0" />
            ) : (
              <span className="text-lg flex-shrink-0">→</span>
            )}
          </button>
          {createError && (
            <p className="text-xs text-red-400 px-1">{createError}</p>
          )}

          <button
            onClick={() => void handleCreateWebtoon()}
            disabled={creatingWebtoon}
            className="flex items-center justify-between gap-2 bg-[#14151a] hover:bg-[#1c1e24] disabled:opacity-50 disabled:cursor-not-allowed text-white font-semibold rounded-xl px-6 py-4 border border-white/[0.08] hover:border-[#619CD1]/40 transition-colors duration-150"
          >
            <div className="flex flex-col items-start gap-0.5">
              <span>Webtoon → Video</span>
              <span className="text-xs font-normal text-gray-400">Webtoon panels to animated video</span>
            </div>
            {creatingWebtoon ? (
              <Loader2 className="w-4 h-4 animate-spin flex-shrink-0" />
            ) : (
              <span className="text-lg flex-shrink-0">→</span>
            )}
          </button>
          {createWebtoonError && (
            <p className="text-xs text-red-400 px-1">{createWebtoonError}</p>
          )}
        </div>
      </div>

      {/* Right — scrolling thumbnail wall (hidden on small screens) */}
      <div className="hidden lg:block relative w-[40%] max-w-[720px] border-l border-white/[0.06]">
        {mounted && <ScrollWall />}
        {/* fade overlays for a softer edge */}
        <div className="pointer-events-none absolute inset-y-0 left-0 w-24 bg-gradient-to-r from-[#0d0e10] to-transparent" />
      </div>
    </div>
  );
}
