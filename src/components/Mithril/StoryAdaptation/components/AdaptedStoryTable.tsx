"use client";

import { ChevronDown, ChevronRight, Link as LinkIcon } from "lucide-react";
import { HookTypeBadge } from "./HookTypeBadge";
import { DirectionArchetypeBadge } from "./DirectionArchetypeBadge";
import { ClipRow } from "./ClipRow";
import type { AdaptedScene, AdaptedClip, RagReference } from "../../services/firestore/types";

interface AdaptedStoryTableProps {
  scenes: AdaptedScene[];
  expandedScenes: Set<number>;
  onToggleScene: (index: number) => void;
  onSetAllScenes: (next: Set<number>) => void;
  onUpdateClip: (sceneIndex: number, clipIndex: number, patch: Partial<AdaptedClip>) => void;
  references?: RagReference[];
}

/** Normalize a hook label for taxonomy matching: lowercase, trim,
 *  and treat spaces/hyphens as underscores. */
function normalizeHook(s: string | undefined | null): string {
  return (s ?? "").toLowerCase().trim().replace(/[\s-]+/g, "_");
}

/** Human label for a hook type, matching what HookTypeBadge renders. */
function hookTypeLabel(hookType: string): string {
  return hookType
    .split("_")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : w))
    .join(" ");
}

/** Scroll to a provenance reference anchor and briefly highlight it. */
function scrollToReference(index: number) {
  const el = document.getElementById(`rag-ref-${index}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("ring-2", "ring-[#619CD1]");
  window.setTimeout(() => {
    el.classList.remove("ring-2", "ring-[#619CD1]");
  }, 1500);
}

export function AdaptedStoryTable({
  scenes,
  expandedScenes,
  onToggleScene,
  onSetAllScenes,
  onUpdateClip,
  references,
}: AdaptedStoryTableProps) {
  const allExpanded = scenes.length > 0 && scenes.every((_, i) => expandedScenes.has(i));

  const handleToggleAll = () => {
    if (allExpanded) {
      onSetAllScenes(new Set());
    } else {
      onSetAllScenes(new Set(scenes.map((_, i) => i)));
    }
  };

  return (
    <div className="space-y-2">
      {/* Expand / Collapse all */}
      <div className="flex justify-end">
        <button
          type="button"
          className="text-xs font-medium text-[#619CD1] hover:underline"
          onClick={handleToggleAll}
        >
          {allExpanded ? "Collapse all" : "Expand all"}
        </button>
      </div>

      {/* Scene list */}
      <div className="space-y-2 rounded-lg border border-gray-200 dark:border-gray-800 overflow-hidden">
        {scenes.map((scene, sceneIndex) => {
          const isExpanded = expandedScenes.has(sceneIndex);
          const clips = scene.clips ?? [];

          // Tier 2 — conformance: match this scene's hookType to an approved
          // taxonomy reference by its normalized hookTypeEn.
          const normalizedHook = normalizeHook(scene.hookType);
          const matchedRef = references?.find(
            (ref) => normalizeHook(ref.hookTypeEn) === normalizedHook,
          );
          const hookDefinition =
            matchedRef && matchedRef.hookDefinition ? matchedRef.hookDefinition : undefined;
          const hookConformant = Boolean(hookDefinition);

          // Tier 3 — attribution chip: only when followsReferenceIndex is a
          // valid, in-range, 1-based index into the references array.
          const refIndex = scene.followsReferenceIndex;
          const showChip =
            typeof refIndex === "number" &&
            refIndex >= 1 &&
            refIndex <= (references?.length ?? 0);

          return (
            <div key={sceneIndex} className="border-b border-gray-200 dark:border-gray-800 last:border-b-0">
              {/* Scene header */}
              <button
                type="button"
                className="w-full flex items-center gap-3 bg-gray-100 px-4 py-3 text-left hover:bg-gray-200 dark:bg-gray-900/60 dark:hover:bg-gray-900/80 transition-colors"
                onClick={() => onToggleScene(sceneIndex)}
              >
                {/* Expand icon */}
                <span className="shrink-0 text-gray-400 dark:text-gray-500">
                  {isExpanded ? (
                    <ChevronDown className="h-4 w-4" />
                  ) : (
                    <ChevronRight className="h-4 w-4" />
                  )}
                </span>

                {/* Scene number */}
                <span className="shrink-0 font-mono text-xs text-gray-500 dark:text-gray-500">
                  {sceneIndex + 1}
                </span>

                {/* Scene title */}
                <span className="flex-1 text-sm font-semibold text-gray-900 dark:text-gray-100 truncate">
                  {scene.sceneTitle}
                </span>

                {/* Badges + attribution chip + clip count */}
                <div className="flex shrink-0 items-center gap-2">
                  {showChip && (
                    <span
                      role="button"
                      tabIndex={0}
                      title={`Jump to 사례 ${refIndex} in the references panel`}
                      onClick={(e) => {
                        e.stopPropagation();
                        scrollToReference(refIndex as number);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          e.stopPropagation();
                          scrollToReference(refIndex as number);
                        }
                      }}
                      className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-[#619CD1]/40 bg-[#619CD1]/10 px-2 py-0.5 text-[10px] font-medium text-[#619CD1] underline-offset-2 hover:bg-[#619CD1]/20 hover:underline dark:border-[#619CD1]/40"
                    >
                      <LinkIcon className="h-2.5 w-2.5" />
                      follows 사례 {refIndex} · {hookTypeLabel(scene.hookType)}
                    </span>
                  )}
                  <HookTypeBadge
                    hookType={scene.hookType}
                    conformant={hookConformant}
                    title={hookDefinition}
                  />
                  {scene.directionArchetype && (
                    <DirectionArchetypeBadge archetype={scene.directionArchetype} />
                  )}
                  <span className="rounded-full bg-[#619CD1]/15 px-2 py-0.5 text-[10px] font-semibold text-[#619CD1]">
                    {clips.length} {clips.length === 1 ? "clip" : "clips"}
                  </span>
                </div>
              </button>

              {/* Clip rows — visible when expanded */}
              {isExpanded && (
                <div className="bg-white px-4 py-3 space-y-2 dark:bg-gray-950/40">
                  {/* Scene meta — read-only brief */}
                  {(scene.narrativeBeat || scene.cinematicApproach) && (
                    <div className="rounded bg-gray-50 px-3 py-2 text-xs text-gray-600 dark:bg-gray-800/60 dark:text-gray-400 space-y-0.5">
                      {scene.narrativeBeat && (
                        <p><span className="font-semibold text-gray-500 dark:text-gray-500">Beat: </span>{scene.narrativeBeat}</p>
                      )}
                      {scene.cinematicApproach && (
                        <p><span className="font-semibold text-gray-500 dark:text-gray-500">Cinematic: </span>{scene.cinematicApproach}</p>
                      )}
                    </div>
                  )}

                  {clips.length === 0 ? (
                    <p className="text-xs text-gray-400 dark:text-gray-600">No clips in this scene.</p>
                  ) : (
                    clips.map((clip, clipIndex) => (
                      <ClipRow
                        key={clip.clipIndex}
                        clip={clip}
                        onChange={(patch) => onUpdateClip(sceneIndex, clipIndex, patch)}
                      />
                    ))
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
