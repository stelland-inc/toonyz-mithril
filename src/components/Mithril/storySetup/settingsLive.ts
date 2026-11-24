import { isRc3ProjectType, type ProjectType } from "../config/projectTypes";
import { planGenreMigration } from "../config/workGenres";
import type { PipelineSettings } from "../services/firestore/types";

/**
 * UX follow-up to the final E2E (21 Nov): RC3 projects follow their saved Story setup settings live, so a Script page
 * open in another tab sees a change without a reload. The old workflow keeps its single read when the project opens.
 */
export function followsSavedSettingsLive(projectType: ProjectType | null | undefined): boolean {
  return isRc3ProjectType(projectType);
}

/**
 * Saved settings as the project state holds them: an old genre spelling reads as the current id, exactly as on open
 * (MithrilContext rewrites it there; here nothing is written). A legacy "Fantasy" stays for the producer to choose.
 */
export function settingsFromServer(settings: PipelineSettings): PipelineSettings {
  const migration = planGenreMigration(settings.genreHint);
  return migration.kind === "rewrite" ? { ...settings, genreHint: migration.id } : settings;
}
