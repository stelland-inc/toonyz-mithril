'use client';

import { ChevronLeft, Image as ImageIcon, Package, Settings, User } from 'lucide-react';
import { useSearchParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import MithrilHeader from '@/components/Mithril/MithrilHeader';
import StageRail from '@/components/Mithril/StageRail';
import { NextBlockedNote, PanelCard, PrevNextButtons } from '@/components/Mithril/StudioChrome';
import { MithrilAuthContext } from '@/components/Mithril/auth/MithrilAuthContext';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { useProject } from '@/contexts/ProjectContext';

/**
 * /design-system/studio — the studio frame (header, stage rail, side panel, footer)
 * with fixture data and placeholder stage content. It mirrors the desktop and mobile
 * layout of Mithril.tsx without mounting MithrilProvider, so nothing is read from or
 * written to Firestore. `?blocked=1` shows the "why Next is disabled" note.
 */

const STEPS = [
  { id: 1, stepNumber: 1, label: 'ID Converter' },
  { id: 2, stepNumber: 2, label: 'Story Split' },
  { id: 4, stepNumber: 3, label: 'Storyboard' },
  { id: 5, stepNumber: 4, label: 'Item' },
  { id: 6, stepNumber: 5, label: 'Background' },
  { id: 7, stepNumber: 6, label: 'Image Generation' },
  { id: 8, stepNumber: 7, label: 'Video Generation' },
];

const PROJECT = {
  id: 'preview',
  name: '리더: 읽는 자 트레일러',
  projectType: 'webnovel-trailer',
  currentStage: 5,
  ownerId: 'preview',
} as unknown as ProjectMetadata;

const HUB = [
  { id: 3, label: 'Character', icon: User },
  { id: 5, label: 'Item', icon: Package },
  { id: 6, label: 'Background', icon: ImageIcon },
];

export default function StudioPreview() {
  const params = useSearchParams();
  const { setCurrentProject } = useProject();
  const [stage, setStage] = useState(5);
  const [collapsed, setCollapsed] = useState(false);
  const blocked = params.get('blocked') ? 'Generate at least one item sheet before moving on.' : null;

  // In-memory only (ProjectContext does not persist), so the header shows a project name.
  useEffect(() => {
    setCurrentProject(PROJECT);
    return () => setCurrentProject(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const auth = {
    user: { id: 'preview', email: 'creator@example.com', role: params.get('admin') ? 'admin' : 'user', displayName: 'Preview Creator' },
    isAuthenticated: true,
    isLoading: false,
    isAdmin: Boolean(params.get('admin')),
    login: async () => ({ success: false }),
    register: async () => ({ success: false }),
    logout: async () => {},
    refreshSession: async () => {},
  } as React.ContextType<typeof MithrilAuthContext>;

  const nav = (
    <PrevNextButtons
      currentStage={stage}
      lastStageId={8}
      onPrev={() => setStage((s) => STEPS[Math.max(0, STEPS.findIndex((x) => x.id === s) - 1)].id)}
      onNext={() => setStage((s) => STEPS[Math.min(STEPS.length - 1, STEPS.findIndex((x) => x.id === s) + 1)].id)}
      onFinish={() => {}}
      prevLabel="Previous"
      nextLabel="Next"
      finishLabel="Finish"
      nextBlockedReason={blocked}
    />
  );
  const title = STEPS.find((s) => s.id === stage)?.label ?? '';
  const placeholder = (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="aspect-[4/3] rounded-xl border border-dashed border-white/10 bg-white/[0.02]" />
      ))}
    </div>
  );

  return (
    <MithrilAuthContext.Provider value={auth}>
      <div className="min-h-screen bg-canvas">
        <MithrilHeader />

        <div className="hidden md:flex flex-col fixed top-16 left-0 right-0 bottom-0 gap-3 p-3 bg-canvas bg-[radial-gradient(60%_40%_at_50%_0%,rgb(var(--m-brand)/0.07),transparent)]">
          <StageRail
            steps={STEPS}
            currentStage={stage}
            onSelect={setStage}
            isStageSkipped={(id) => id === 2}
            skippedHint="Skipped for single-chapter projects"
            title={title}
            description="Design the props that appear across scenes."
          />
          <div className="flex flex-1 min-h-0 gap-3">
            {collapsed ? (
              <button
                type="button"
                onClick={() => setCollapsed(false)}
                aria-label="Settings"
                className="w-9 shrink-0 flex flex-col items-center gap-2 pt-3 bg-surface/70 rounded-2xl border border-line shadow-card text-ink-subtle hover:text-ink"
              >
                <Settings className="w-4 h-4" />
              </button>
            ) : (
              <PanelCard
                title="Settings"
                tone="dark"
                className="w-[280px] shrink-0"
                headerAction={
                  <button
                    type="button"
                    onClick={() => setCollapsed(true)}
                    aria-label="Settings"
                    className="flex size-7 items-center justify-center rounded-full text-ink-subtle hover:bg-white/[0.06] hover:text-ink"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>
                }
              >
                <div className="flex flex-col gap-1 p-4">
                  {HUB.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setStage(item.id)}
                      className={`flex items-center gap-2.5 text-left px-3 py-2.5 rounded-xl font-ui text-sm font-medium transition-colors ${
                        stage === item.id
                          ? 'border border-brand-strong/35 bg-[linear-gradient(90deg,rgb(var(--m-brand)/0.2),rgb(var(--m-brand)/0.05))] text-ink [&>svg]:text-brand-strong'
                          : 'border border-transparent text-ink-muted hover:bg-white/[0.05] hover:text-ink [&>svg]:text-ink-subtle'
                      }`}
                    >
                      <item.icon className="w-4 h-4 shrink-0" />
                      {item.label}
                    </button>
                  ))}
                </div>
              </PanelCard>
            )}
            <PanelCard className="flex-1 min-w-0">
              <div className="flex-1 min-h-0 overflow-y-auto p-6">{placeholder}</div>
              <div className="shrink-0 border-t border-line bg-surface/80 px-6 py-3 flex items-center justify-end gap-4 backdrop-blur-xl">
                <NextBlockedNote reason={blocked} className="mr-auto" />
                {nav}
              </div>
            </PanelCard>
          </div>
        </div>

        <div className="md:hidden flex flex-col min-h-screen pt-16">
          <div className="sticky top-16 z-10">
            <StageRail compact steps={STEPS} currentStage={stage} onSelect={setStage} isStageSkipped={(id) => id === 2} title={title} description="Design the props that appear across scenes." />
          </div>
          <div className="flex-1 flex flex-col p-4 gap-4">
            <div className="bg-surface rounded-2xl border border-line shadow-card p-6">{placeholder}</div>
          </div>
          <div className="flex flex-col gap-3 p-4 pb-8">
            <NextBlockedNote reason={blocked} />
            {nav}
          </div>
        </div>
      </div>
    </MithrilAuthContext.Provider>
  );
}
