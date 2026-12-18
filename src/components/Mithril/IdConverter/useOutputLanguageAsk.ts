"use client";

import { createElement, useCallback, useRef, useState } from "react";
import { useProject } from "@/contexts/ProjectContext";
import { readsAsEnglish, readsAsKorean, type OutputLanguage } from "@/lib/rc3/outputLanguage";
import { isRc3ProjectType } from "../config/projectTypes";
import { updateProject } from "../services/firestore";
import { OutputLanguageAskDialog } from "./OutputLanguageAskDialog";

type LanguageFields = { outputLanguage?: OutputLanguage; outputLanguageKept?: OutputLanguage };
type Answer = (answer: OutputLanguage | null) => void;

/**
 * #1122 D11: before a glossary job, ask which language to write in when an RC3 project has none stored and the story
 * reads as English. #1148: also ask when the story disagrees with the stored language, until the producer keeps it.
 * The answer is saved before the job starts, so each choice is asked once.
 *
 * `ensureLanguage` resolves false when the producer closes the question or the answer cannot be saved: the caller then
 * starts nothing and changes nothing. `dialog` is rendered once by the caller.
 */
export function useOutputLanguageAsk(onSaveError: (error: unknown) => void) {
  const { currentProjectId, currentProject, setCurrentProject } = useProject();
  const latest = useRef({ currentProjectId, currentProject, setCurrentProject, onSaveError });
  latest.current = { currentProjectId, currentProject, setCurrentProject, onSaveError };
  // The last saved answer, used until the project context changes: a second upload does not ask before it has the answer.
  const saved = useRef<{ id: string; before: LanguageFields; after: LanguageFields } | null>(null);
  if (
    saved.current &&
    (saved.current.id !== currentProjectId ||
      saved.current.before.outputLanguage !== currentProject?.outputLanguage ||
      saved.current.before.outputLanguageKept !== currentProject?.outputLanguageKept)
  ) {
    saved.current = null;
  }
  const resolver = useRef<Answer | null>(null);
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState<OutputLanguage | null>(null);

  const answer = useCallback<Answer>((value) => {
    const resolve = resolver.current;
    resolver.current = null;
    setOpen(false);
    resolve?.(value);
  }, []);

  const ensureLanguage = useCallback(
    async (sample: string): Promise<boolean> => {
      const { currentProjectId: id, currentProject: project } = latest.current;
      if (!id || !project || !isRc3ProjectType(project.projectType)) return true;
      const before: LanguageFields = {
        outputLanguage: project.outputLanguage,
        outputLanguageKept: project.outputLanguageKept,
      };
      const { outputLanguage: stored, outputLanguageKept: kept } = saved.current?.after ?? before;
      const story: OutputLanguage = stored === "en" ? "ko" : "en";
      if (stored && kept === stored) return true;
      if (!(story === "en" ? readsAsEnglish(sample) : readsAsKorean(sample))) return true;

      resolver.current?.(null);
      const chosen = await new Promise<OutputLanguage | null>((resolve) => {
        resolver.current = resolve;
        setAsked(stored ?? null);
        setOpen(true);
      });
      if (!chosen) return false;
      const updates: LanguageFields = {
        ...(chosen !== stored ? { outputLanguage: chosen } : {}),
        ...(chosen !== story ? { outputLanguageKept: chosen } : {}),
      };
      try {
        await updateProject(id, updates);
      } catch (error) {
        console.error("[IdConverter] Failed to save the content language:", error);
        latest.current.onSaveError(error);
        return false;
      }
      const { currentProjectId: currentId, currentProject: current } = latest.current;
      if (currentId === id) {
        saved.current = { id, before, after: { outputLanguage: stored, outputLanguageKept: kept, ...updates } };
        if (current) latest.current.setCurrentProject?.({ ...current, ...updates });
      }
      return true;
    },
    []
  );

  return { ensureLanguage, dialog: createElement(OutputLanguageAskDialog, { open, stored: asked, onAnswer: answer }) };
}
