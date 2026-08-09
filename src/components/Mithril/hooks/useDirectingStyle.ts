"use client";

import { useCallback } from "react";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { getStyleEntry } from "@/lib/ai/directing-style";
import { updateProject } from "../services/firestore/projects";

/**
 * Shared access to the project-root directing style (`project.styleId`).
 *
 * Surfaced on both Story Adaptation (생성 구성, #594) and the Storyboard stage
 * that resolves it into `styleHint`. There is exactly one value per project, so
 * this reads straight from ProjectContext instead of keeping local state —
 * a stage-local copy is what lets the two screens disagree.
 */
export function useDirectingStyle() {
  const { currentProjectId, currentProject, setCurrentProject } = useProject();
  const { language, dictionary } = useLanguage();

  const styleId = currentProject?.styleId ?? undefined;

  const setStyleId = useCallback(
    (nextStyleId: string | undefined) => {
      if (!currentProjectId) return;
      // Update the context first so every mounted stage re-renders with the new
      // value; the Firestore write is fire-and-forget, as elsewhere.
      if (currentProject) {
        setCurrentProject({ ...currentProject, styleId: nextStyleId });
      }
      void updateProject(currentProjectId, { styleId: nextStyleId ?? null });
    },
    [currentProjectId, currentProject, setCurrentProject]
  );

  /** Localized "preset / card" label for a registry id. */
  const styleLabel = useCallback(
    (id: string) => {
      const entry = getStyleEntry(id);
      if (!entry) return id;
      const title = phrase(dictionary, entry.card.titleKey, language) || entry.card.filmTitle;
      return `${entry.preset.displayName} / ${title}`;
    },
    [dictionary, language]
  );

  return { styleId, setStyleId, styleLabel };
}
