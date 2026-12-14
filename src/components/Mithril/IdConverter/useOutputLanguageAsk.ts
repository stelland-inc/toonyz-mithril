"use client";

import { createElement, useCallback, useRef, useState } from "react";
import { useProject } from "@/contexts/ProjectContext";
import { readsAsEnglish, type OutputLanguage } from "@/lib/rc3/outputLanguage";
import { isRc3ProjectType } from "../config/projectTypes";
import { updateProject } from "../services/firestore";
import { OutputLanguageAskDialog } from "./OutputLanguageAskDialog";

type Answer = (answer: OutputLanguage | null) => void;

/**
 * #1122 D11: before a glossary job, ask which language to write in when an RC3 project has none stored and the story
 * reads as English. The answer is saved before the job starts, so it is asked once.
 *
 * `ensureLanguage` resolves false when the producer closes the question or the answer cannot be saved: the caller then
 * starts nothing and changes nothing. `dialog` is rendered once by the caller.
 */
export function useOutputLanguageAsk(onSaveError: (error: unknown) => void) {
  const { currentProjectId, currentProject, setCurrentProject } = useProject();
  const latest = useRef({ currentProjectId, currentProject, setCurrentProject, onSaveError });
  latest.current = { currentProjectId, currentProject, setCurrentProject, onSaveError };
  // Answered in this session: a second upload does not ask before the project context has the answer.
  const answered = useRef(false);
  const resolver = useRef<Answer | null>(null);
  const [open, setOpen] = useState(false);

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
      if (project.outputLanguage || answered.current || !readsAsEnglish(sample)) return true;

      resolver.current?.(null);
      const chosen = await new Promise<OutputLanguage | null>((resolve) => {
        resolver.current = resolve;
        setOpen(true);
      });
      if (!chosen) return false;
      try {
        await updateProject(id, { outputLanguage: chosen });
      } catch (error) {
        console.error("[IdConverter] Failed to save the content language:", error);
        latest.current.onSaveError(error);
        return false;
      }
      answered.current = true;
      const current = latest.current.currentProject;
      if (current) latest.current.setCurrentProject?.({ ...current, outputLanguage: chosen });
      return true;
    },
    []
  );

  return { ensureLanguage, dialog: createElement(OutputLanguageAskDialog, { open, onAnswer: answer }) };
}
