"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, Film, Clapperboard, Check } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { updateMetadata } from "../../services/firestore/metadata";
import type { GuidedSettings } from "../../services/firestore/types";
import {
  GUIDED_OUTPUT_TYPES,
  GUIDED_OUTPUT_TYPE_ORDER,
  GUIDED_ASPECT_OPTIONS,
  DEFAULT_GUIDED_ASPECT,
  formatDurationSeconds,
  type GuidedAspectRatio,
  type GuidedOutputType,
} from "../guidedConfig";
import { getProjectTypeConfig } from "../../config/projectTypes";

/**
 * Guided step 2 (§4.2): pick output type + duration + optional genre.
 *
 * No generation happens here. Selections are persisted to project metadata
 * (and the in-memory project is updated so `useMithril().projectType` reflects
 * the new type immediately, without a reload). They rehydrate from
 * `currentProject.guidedSettings` on load.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate, same as
 * InputStep. Persistence is debounced so it has landed by the time Next is hit.
 */
export default function TypeGenreStep(props: GuidedStepProps) {
  void props; // shell drives Next; this step only selects + persists.

  const { isLoading: projectLoading, storyboardGenerator } = useMithril();
  const { currentProject, currentProjectId, setCurrentProject } = useProject();

  const saved = currentProject?.guidedSettings;

  const [outputType, setOutputType] = useState<GuidedOutputType>(
    saved?.outputType ?? "trailer"
  );
  const [durationSeconds, setDurationSeconds] = useState<number>(
    saved?.durationSeconds ?? GUIDED_OUTPUT_TYPES.trailer.durations[0]
  );
  const [genre, setGenre] = useState<string>(saved?.genre ?? "");
  const [aspectRatio, setAspectRatio] = useState<GuidedAspectRatio>(
    saved?.aspectRatio ?? DEFAULT_GUIDED_ASPECT
  );

  // Aspect is locked once downstream work exists (resume-safe): changing it
  // mid-pipeline would desync already-generated storyboard/frames/videos.
  const aspectLocked = (storyboardGenerator.scenes?.length ?? 0) > 0;
  // Mirrors the persisted state so we can show a small "Saved" affordance.
  const [savedIndicator, setSavedIndicator] = useState(false);

  // Track mount so the debounced save's async resolution can't set state after
  // unmount (cosmetic dev warning otherwise).
  const isMountedRef = useRef(true);
  useEffect(() => {
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  // Rehydrate once the project's Firestore data finishes loading (resume).
  const hydratedRef = useRef(false);
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return;
    hydratedRef.current = true;
    if (saved) {
      setOutputType(saved.outputType);
      setDurationSeconds(saved.durationSeconds);
      setGenre(saved.genre ?? "");
      setAspectRatio(saved.aspectRatio ?? DEFAULT_GUIDED_ASPECT);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectLoading]);

  const config = GUIDED_OUTPUT_TYPES[outputType];
  const isImagePipeline =
    getProjectTypeConfig(config.projectType).pipeline === "image-to-video";

  // When the output type changes, snap duration into that type's allowed set.
  const handleSelectType = (next: GuidedOutputType) => {
    if (next === outputType) return;
    setOutputType(next);
    const allowed = GUIDED_OUTPUT_TYPES[next].durations;
    if (allowed.length > 0 && !allowed.includes(durationSeconds)) {
      setDurationSeconds(allowed[0]);
    }
  };

  // Debounced persistence so selections survive reload/navigation; the latest
  // values are always flushed well before the user reaches the shell's Next.
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (!currentProjectId || !currentProject) return;
    if (!hydratedRef.current) return; // don't persist before initial rehydrate

    setSavedIndicator(false);
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);

    saveTimerRef.current = setTimeout(() => {
      const currentConfig = GUIDED_OUTPUT_TYPES[outputType];
      const projectType = currentConfig.projectType;
      const currentIsImagePipeline =
        getProjectTypeConfig(projectType).pipeline === "image-to-video";
      const guidedSettings: GuidedSettings = {
        outputType,
        durationSeconds: currentIsImagePipeline ? 0 : durationSeconds,
        aspectRatio,
        ...(genre.trim() && !currentIsImagePipeline ? { genre: genre.trim() } : {}),
        // Preserve style selections persisted by the later design step.
        ...(currentProject.guidedSettings?.styleId
          ? { styleId: currentProject.guidedSettings.styleId }
          : {}),
        ...(currentProject.guidedSettings?.stylePrompt
          ? { stylePrompt: currentProject.guidedSettings.stylePrompt }
          : {}),
      };

      // NOTE: switching output type rewrites projectType (text-to-video ⇄
      // webnovel-trailer). Downstream stage data already tuned to the prior
      // mode/duration is NOT migrated here — acceptable for the guided scaffold.
      void updateMetadata(currentProjectId, { projectType, guidedSettings })
        .then(() => {
          // Update the in-memory project so useMithril().projectType reflects
          // the new type without a reload.
          setCurrentProject({ ...currentProject, projectType, guidedSettings });
          if (isMountedRef.current) setSavedIndicator(true);
        })
        .catch(() => {
          // Leave indicator off; the user can still re-trigger by changing a value.
        });
    }, 500);

    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outputType, durationSeconds, genre, aspectRatio, currentProjectId]);

  if (projectLoading && !hydratedRef.current) {
    return (
      <div className="flex flex-col gap-4 p-6">
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-8 p-6">
      {/* ── Output type ── */}
      <section className="flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            What do you want to create?
          </h3>
          {savedIndicator && (
            <span className="flex items-center gap-1 rounded-full bg-[#619CD1]/10 px-2 py-0.5 text-[11px] font-medium text-[#619CD1]">
              <Check size={12} /> Saved
            </span>
          )}
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {GUIDED_OUTPUT_TYPE_ORDER.map((type) => {
            const c = GUIDED_OUTPUT_TYPES[type];
            const selected = type === outputType;
            const Icon = type === "trailer" ? Film : Clapperboard;
            return (
              <button
                key={type}
                type="button"
                onClick={() => handleSelectType(type)}
                className={`flex flex-col items-start gap-2 rounded-xl border p-4 text-left transition-all duration-200 ${
                  selected
                    ? "border-[#619CD1] bg-[#619CD1]/5 ring-1 ring-[#619CD1]"
                    : "border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 hover:border-gray-300 dark:hover:border-gray-700"
                }`}
              >
                <span
                  className={`flex h-9 w-9 items-center justify-center rounded-lg ${
                    selected
                      ? "bg-[#619CD1] text-white"
                      : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400"
                  }`}
                >
                  <Icon size={18} />
                </span>
                <span className="text-sm font-medium text-gray-900 dark:text-gray-100">
                  {c.label}
                </span>
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  {c.description}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* ── Duration ── */}
      {!isImagePipeline && (
        <section className="flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Duration
          </h3>
          <div className="flex flex-wrap gap-2">
            {config.durations.map((sec) => {
              const selected = sec === durationSeconds;
              return (
                <button
                  key={sec}
                  type="button"
                  onClick={() => setDurationSeconds(sec)}
                  className={`rounded-lg border px-4 py-2 text-sm font-medium transition-all duration-200 ${
                    selected
                      ? "border-[#619CD1] bg-[#619CD1] text-white"
                      : "border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-950 text-gray-700 dark:text-gray-300 hover:border-[#619CD1]"
                  }`}
                >
                  {formatDurationSeconds(sec).label}
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* ── Aspect ratio ── */}
      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
          Aspect ratio
        </h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {GUIDED_ASPECT_OPTIONS.map((opt) => {
            const selected = opt.value === aspectRatio;
            const isPortrait = opt.value === "9:16";
            return (
              <button
                key={opt.value}
                type="button"
                disabled={aspectLocked}
                onClick={() => setAspectRatio(opt.value)}
                className={`flex items-center gap-3 rounded-xl border p-4 text-left transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-50 ${
                  selected
                    ? "border-[#619CD1] bg-[#619CD1]/5 ring-1 ring-[#619CD1]"
                    : "border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 hover:border-gray-300 dark:hover:border-gray-700"
                }`}
              >
                <span
                  className={`flex items-center justify-center rounded-md border ${
                    isPortrait ? "h-9 w-[20px]" : "h-[20px] w-9"
                  } ${
                    selected
                      ? "border-[#619CD1] bg-[#619CD1]/20"
                      : "border-gray-300 dark:border-gray-700"
                  }`}
                />
                <span className="text-sm font-medium text-gray-900 dark:text-gray-100">
                  {opt.label}
                </span>
              </button>
            );
          })}
        </div>
        {aspectLocked && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Aspect ratio is locked because your storyboard has already been
            generated.
          </p>
        )}
      </section>

      {/* ── Genre (optional) ── */}
      {!isImagePipeline && (
        <section className="flex flex-col gap-2">
          <label
            htmlFor="guided-genre"
            className="text-sm font-semibold text-gray-900 dark:text-gray-100"
          >
            Genre
          </label>
          <input
            id="guided-genre"
            type="text"
            value={genre}
            onChange={(e) => setGenre(e.target.value)}
            placeholder="e.g. dark fantasy, romance, thriller…"
            className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-950 px-4 py-2 text-sm text-gray-800 dark:text-gray-200 placeholder-gray-400 dark:placeholder-gray-600 focus:border-[#619CD1] focus:outline-none focus:ring-1 focus:ring-[#619CD1]"
          />
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Optional — AI auto-detects from your text if left blank.
          </p>
        </section>
      )}
    </div>
  );
}
