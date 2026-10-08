"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { LayoutGrid, List, Loader2, Plus } from "lucide-react";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { getProps } from "../services/firestore/propDesigner";
import type { PropDocument } from "../services/firestore/types";
import {
  deleteIpVideoClip,
  listIpVideoClips,
  saveIpVideoClip,
  type IpVideoClipDocument,
  type IpVideoHistoryEntry,
} from "../services/firestore/ipVideoClips";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { getProviderOptions, getDefaultProviderId } from "../VideoGenerator/providers";
import { Button } from "@/components/shadcnUI/Button";
import IpVideoClipCard from "./IpVideoClipCard";
import { MULTI_REFERENCE_PROVIDERS, buildClipSubmission, visibleEntry, type IpProviderId } from "./ipVideoUtils";

/** Display-only estimate mirroring mithril-backend/app/services/credits.py's
 *  VIDEO_COST_PER_SECOND. Seedance is deliberately absent — it's priced by
 *  actual output tokens, not a flat per-second rate. */
const VIDEO_COST_PER_SECOND_USD: Record<string, number> = {
  sora: 0.10,
  veo3: 0.4,
  grok_i2v: 0.05,
  grok_imagine_i2v: 0.05,
};

// Every card's jobs share one scene; the card's own `seq` is the job's clip index.
const SCENE_INDEX = 0;
const SAVE_DEBOUNCE_MS = 600;

type ViewMode = "list" | "grid";

/**
 * "IP → Video" workspace: any number of video cards, each with its own prompt, characters,
 * reference images and model settings, plus the history of videos generated from it. "New video"
 * adds a card that starts from the previous card's characters and settings.
 */
export default function IpVideoGenerator() {
  const { t } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);
  const { currentProject, currentProjectId } = useProject();
  const providerOptions = getProviderOptions();

  const [clips, setClips] = useState<IpVideoClipDocument[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [characters, setCharacters] = useState<PropDocument[]>([]);
  const [view, setView] = useState<ViewMode>("list");
  const [confirmClipId, setConfirmClipId] = useState<string | null>(null);

  // Latest clips for the debounced saves and the job-update handler (both run outside render).
  const clipsRef = useRef<IpVideoClipDocument[]>([]);
  const saveTimers = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  const persist = useCallback(
    (clipId: string, debounce: boolean) => {
      if (!currentProjectId) return;
      const run = () => {
        saveTimers.current.delete(clipId);
        const clip = clipsRef.current.find((c) => c.id === clipId);
        if (clip) void saveIpVideoClip(currentProjectId, clip).catch((err) => console.error("Failed to save IP video card", err));
      };
      const existing = saveTimers.current.get(clipId);
      if (existing) clearTimeout(existing);
      if (debounce) saveTimers.current.set(clipId, setTimeout(run, SAVE_DEBOUNCE_MS));
      else run();
    },
    [currentProjectId]
  );

  const commit = useCallback(
    (next: IpVideoClipDocument[], changedId?: string, debounce = false) => {
      clipsRef.current = next;
      setClips(next);
      if (changedId) persist(changedId, debounce);
    },
    [persist]
  );

  // Flush any pending debounced save when leaving the screen.
  useEffect(() => {
    const timers = saveTimers.current;
    return () => {
      for (const [clipId, timer] of timers) {
        clearTimeout(timer);
        const clip = clipsRef.current.find((c) => c.id === clipId);
        if (clip && currentProjectId) void saveIpVideoClip(currentProjectId, clip).catch(() => {});
      }
      timers.clear();
    };
  }, [currentProjectId]);

  // Characters designed in this project's character stage (picked from the dropdown or @-mentioned).
  useEffect(() => {
    if (!currentProjectId) return;
    getProps(currentProjectId)
      .then((props) => setCharacters(props.filter((p) => p.category === "character")))
      .catch(() => {
        // Non-fatal: nothing to pick or mention.
      });
  }, [currentProjectId]);

  const defaultSettings = useCallback(() => {
    const provider = providerOptions.find((p) => p.id === getDefaultProviderId()) ?? providerOptions[0];
    return { providerId: provider.id as string, duration: provider.constraints.durations[0] ?? 5 };
  }, [providerOptions]);

  // Load the cards; a project without any starts with one, prefilled from the prompt typed at creation.
  const loadStartedRef = useRef(false);
  useEffect(() => {
    if (!currentProjectId || !currentProject || loadStartedRef.current) return;
    loadStartedRef.current = true;
    (async () => {
      let list: IpVideoClipDocument[] = [];
      try {
        list = await listIpVideoClips(currentProjectId);
      } catch (err) {
        console.error("Failed to load IP video cards", err);
      }
      if (list.length === 0) {
        const now = Date.now();
        const first: IpVideoClipDocument = {
          id: "first-card", // fixed id: a double mount (dev StrictMode, two tabs) writes the same document instead of two cards
          seq: 0, // legacy single-clip projects addressed their job as clip 0, so old runs reconcile into this card
          order: 0,
          prompt: currentProject.ipPrompt ?? "",
          ...defaultSettings(),
          aspectRatio: "16:9",
          characterIds: [],
          referenceImageUrls: [],
          history: [],
          selectedJobId: null,
          createdAt: now,
          updatedAt: now,
        };
        list = [first];
        clipsRef.current = list;
        void saveIpVideoClip(currentProjectId, first).catch(() => {});
      }
      clipsRef.current = list;
      setClips(list);
      setLoaded(true);
    })();
  }, [currentProjectId, currentProject, defaultSettings]);

  // ── job updates → the matching card's history ──
  const applyUpdate = useCallback(
    (update: ClipUpdate) => {
      if (update.sceneIndex !== SCENE_INDEX) return;
      const current = clipsRef.current;
      const clip = current.find((c) => c.seq === update.clipIndex);
      if (!clip) return;
      const status = update.status === "retrying" ? "generating" : update.status;
      const existing = clip.history.find((h) => h.jobId === update.jobId);
      const base: IpVideoHistoryEntry = existing ?? {
        jobId: update.jobId,
        status,
        videoUrl: null,
        createdAt: Date.now(),
        prompt: clip.prompt,
        providerId: update.providerId || clip.providerId,
        duration: clip.duration ?? 5,
        aspectRatio: clip.aspectRatio,
      };
      const entry: IpVideoHistoryEntry = { ...base, status, videoUrl: update.videoUrl ?? base.videoUrl, error: update.error ?? null };
      if (existing && existing.status === entry.status && existing.videoUrl === entry.videoUrl && (existing.error ?? null) === entry.error) return;
      const history = existing ? clip.history.map((h) => (h.jobId === update.jobId ? entry : h)) : [...clip.history, entry];
      commit(current.map((c) => (c.id === clip.id ? { ...c, history } : c)), clip.id);
    },
    [commit]
  );

  const { submitJob, pendingUpdates, clearPendingUpdates } = useVideoOrchestrator({
    projectId: currentProjectId,
    onClipUpdate: applyUpdate,
  });

  // Updates already queued when the project was opened (revisiting mid-generation, or runs from before the history existed).
  useEffect(() => {
    if (!loaded || pendingUpdates.length === 0) return;
    pendingUpdates.forEach(applyUpdate);
    clearPendingUpdates();
  }, [loaded, pendingUpdates, applyUpdate, clearPendingUpdates]);

  // ── card actions ──
  const updateClip = useCallback(
    (clipId: string, patch: Partial<IpVideoClipDocument>) => {
      const debounce = Object.keys(patch).length === 1 && "prompt" in patch;
      commit(clipsRef.current.map((c) => (c.id === clipId ? { ...c, ...patch } : c)), clipId, debounce);
    },
    [commit]
  );

  const addClip = useCallback(
    (source: IpVideoClipDocument | undefined, keepPrompt: boolean) => {
      const current = clipsRef.current;
      const now = Date.now();
      const next: IpVideoClipDocument = {
        id: crypto.randomUUID(),
        seq: Math.max(-1, ...current.map((c) => c.seq)) + 1,
        order: Math.max(-1, ...current.map((c) => c.order)) + 1,
        prompt: keepPrompt ? (source?.prompt ?? "") : "",
        providerId: source?.providerId ?? defaultSettings().providerId,
        duration: source?.duration ?? defaultSettings().duration,
        aspectRatio: source?.aspectRatio ?? "16:9",
        characterIds: source ? [...source.characterIds] : [],
        referenceImageUrls: source ? [...source.referenceImageUrls] : [],
        history: [],
        selectedJobId: null,
        createdAt: now,
        updatedAt: now,
      };
      commit([...current, next], next.id);
      requestAnimationFrame(() => document.getElementById(`ip-video-${next.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
    },
    [commit, defaultSettings]
  );

  const deleteClip = useCallback(
    (clipId: string) => {
      if (clipsRef.current.length <= 1 || !currentProjectId) return;
      if (!confirm(tr("ipv_delete_confirm"))) return;
      commit(clipsRef.current.filter((c) => c.id !== clipId));
      void deleteIpVideoClip(currentProjectId, clipId).catch((err) => console.error("Failed to delete IP video card", err));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [commit, currentProjectId]
  );

  const doSubmit = useCallback(
    async (clipId: string) => {
      const clip = clipsRef.current.find((c) => c.id === clipId);
      if (!clip || !currentProjectId || clip.duration === null || !clip.prompt.trim()) return;
      const submission = buildClipSubmission(clip, characters);
      const multi = MULTI_REFERENCE_PROVIDERS.includes(clip.providerId);
      const pendingEntry = (jobId: string, status: IpVideoHistoryEntry["status"], error?: string): IpVideoHistoryEntry => ({
        jobId,
        status,
        videoUrl: null,
        error: error ?? null,
        createdAt: Date.now(),
        prompt: clip.prompt,
        providerId: clip.providerId,
        duration: clip.duration ?? 5,
        aspectRatio: clip.aspectRatio,
      });
      try {
        const response = await submitJob({
          projectId: currentProjectId,
          sceneIndex: SCENE_INDEX,
          clipIndex: clip.seq,
          providerId: clip.providerId as IpProviderId,
          prompt: submission.prompt,
          duration: clip.duration,
          aspectRatio: clip.aspectRatio,
          ...(submission.imageUrl ? { imageUrl: submission.imageUrl } : {}),
          ...(multi && submission.referenceImageUrls.length > 1 ? { referenceImageUrls: submission.referenceImageUrls } : {}),
        });
        const jobId = (response as { jobId?: string } | undefined)?.jobId ?? `local-${Date.now()}`;
        const fresh = clipsRef.current.find((c) => c.id === clipId) ?? clip;
        if (!fresh.history.some((h) => h.jobId === jobId)) {
          commit(
            clipsRef.current.map((c) => (c.id === clipId ? { ...fresh, history: [...fresh.history, pendingEntry(jobId, "pending")], selectedJobId: null } : c)),
            clipId
          );
        }
      } catch (err) {
        const fresh = clipsRef.current.find((c) => c.id === clipId) ?? clip;
        const message = err instanceof Error ? err.message : String(err);
        commit(
          clipsRef.current.map((c) =>
            c.id === clipId ? { ...fresh, history: [...fresh.history, pendingEntry(`error-${Date.now()}`, "failed", message)], selectedJobId: null } : c
          ),
          clipId
        );
      }
    },
    [currentProjectId, characters, submitJob, commit]
  );

  const confirmClip = clips.find((c) => c.id === confirmClipId) ?? null;
  const confirmSubmission = useMemo(() => (confirmClip ? buildClipSubmission(confirmClip, characters) : null), [confirmClip, characters]);
  const confirmProvider = confirmClip ? providerOptions.find((p) => p.id === confirmClip.providerId) : undefined;

  if (!loaded) {
    return (
      <div className="flex justify-center py-16 text-white/40">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-[1100px]">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <span className="text-[13px] text-white/50">
          {tr("ipv_video_title")} {clips.length}
        </span>
        <div className="flex items-center gap-2">
          <div role="tablist" className="inline-flex items-center gap-0.5 rounded-lg border border-white/[0.14] bg-[#161616] p-0.5">
            {([
              { id: "list" as const, icon: List, label: tr("ipv_view_list") },
              { id: "grid" as const, icon: LayoutGrid, label: tr("ipv_view_grid") },
            ]).map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={view === item.id}
                onClick={() => setView(item.id)}
                title={item.label}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] transition-colors ${
                  view === item.id ? "bg-[#4A70A9] text-white" : "text-white/60 hover:text-white"
                }`}
              >
                <item.icon size={14} />
                {item.label}
              </button>
            ))}
          </div>
          <Button
            onClick={() => addClip(clips[clips.length - 1], false)}
            className="h-auto gap-1.5 rounded-full bg-[#4A70A9] px-4 py-2 text-[13px] font-semibold text-white hover:bg-[#3A5A87]"
          >
            <Plus size={15} />
            {tr("ipv_new_video")}
          </Button>
        </div>
      </div>

      {view === "list" ? (
        <div className="flex flex-col gap-5">
          {clips.map((clip, index) => (
            <IpVideoClipCard
              key={clip.id}
              clip={clip}
              index={index}
              projectId={currentProjectId ?? ""}
              characters={characters}
              providerOptions={providerOptions}
              canDelete={clips.length > 1}
              onChange={(patch) => updateClip(clip.id, patch)}
              onGenerate={() => setConfirmClipId(clip.id)}
              onDuplicate={() => addClip(clip, true)}
              onDelete={() => deleteClip(clip.id)}
            />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {clips.map((clip, index) => {
            const entry = visibleEntry(clip);
            const busy = entry?.status === "pending" || entry?.status === "generating";
            return (
              <button
                key={clip.id}
                type="button"
                onClick={() => {
                  setView("list");
                  requestAnimationFrame(() => document.getElementById(`ip-video-${clip.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
                }}
                className="group flex flex-col overflow-hidden rounded-xl border border-white/[0.14] bg-[#0E0E0E]/90 text-left transition-colors hover:border-[#619CD1]/60"
              >
                <div className="relative w-full bg-black/40" style={{ aspectRatio: clip.aspectRatio === "16:9" ? "16 / 9" : "9 / 16", maxHeight: 260 }}>
                  {entry?.status === "completed" && entry.videoUrl ? (
                    <video src={entry.videoUrl} muted loop playsInline preload="metadata" onMouseEnter={(e) => void e.currentTarget.play()} onMouseLeave={(e) => e.currentTarget.pause()} className="h-full w-full object-cover" />
                  ) : (
                    <div className="flex h-full w-full items-center justify-center text-[12px] text-white/40">
                      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : entry?.status === "failed" ? tr("mithril_ip_status_failed") : tr("mithril_ip_status_idle")}
                    </div>
                  )}
                  <span className="absolute left-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-white">{index + 1}</span>
                  {clip.history.length > 1 && (
                    <span className="absolute right-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] text-white/80">×{clip.history.length}</span>
                  )}
                </div>
                <p className="line-clamp-2 min-h-[2.75rem] px-3 py-2 text-[12px] text-white/70">{clip.prompt || "—"}</p>
              </button>
            );
          })}
        </div>
      )}

      {/* Confirm-before-submit summary: a failed generation costs real provider credits to redo. */}
      {confirmClip && confirmSubmission && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 px-6 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-white/[0.14] bg-[#0E0E0E] p-6 shadow-[0_30px_90px_rgba(0,0,0,0.6)]">
            <h3 className="mb-4 text-[17px] font-semibold text-white">{tr("mithril_ip_confirm_title")}</h3>
            <div className="flex flex-col gap-3">
              {confirmSubmission.referenceImageUrls.length > 0 && (
                <div className="flex flex-wrap justify-center gap-2">
                  {confirmSubmission.referenceImageUrls.slice(0, 6).map((url) => (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img key={url} src={url} alt="" className="h-16 w-16 rounded-lg border border-white/[0.14] object-cover" />
                  ))}
                </div>
              )}
              <p className="line-clamp-4 whitespace-pre-wrap text-[13px] text-white/70">{confirmClip.prompt}</p>
              <div className="flex items-center gap-2 text-[12px] text-white/40">
                <span>{confirmProvider?.name}</span>
                <span>·</span>
                <span>{confirmClip.duration}s</span>
                <span>·</span>
                <span>{confirmClip.aspectRatio}</span>
                {confirmSubmission.referenceImageUrls.length > 0 && (
                  <>
                    <span>·</span>
                    <span>{interpolate(tr("ipv_confirm_refs"), { count: String(confirmSubmission.referenceImageUrls.length) })}</span>
                  </>
                )}
              </div>
              <div className="text-[11px] text-white/30">
                {confirmProvider && confirmClip.duration !== null && VIDEO_COST_PER_SECOND_USD[confirmProvider.id] !== undefined
                  ? interpolate(tr("propdesigner_estimated_cost"), { cost: `$${(VIDEO_COST_PER_SECOND_USD[confirmProvider.id] * confirmClip.duration).toFixed(2)}` })
                  : tr("mithril_ip_cost_pending")}
              </div>
            </div>
            <div className="mt-5 flex gap-2">
              <Button variant="outline" onClick={() => setConfirmClipId(null)} className="min-h-[44px] flex-1 rounded-full border-white/[0.14] text-white/70 hover:bg-white/5 hover:text-white">
                {tr("mithril_ip_confirm_cancel")}
              </Button>
              <Button
                onClick={() => {
                  const id = confirmClip.id;
                  setConfirmClipId(null);
                  void doSubmit(id);
                }}
                className="min-h-[44px] flex-1 rounded-full bg-[#4A70A9] font-semibold text-white hover:bg-[#3A5A87]"
              >
                {tr("mithril_ip_confirm_submit")}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
