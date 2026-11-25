import type { PipelineSettings } from "../services/firestore/types";

/** Which writes have started and which one the screen shows (audit F8). One per project. */
export interface SettingsWriteCounter {
  started: number;
  applied: number;
}

export function newSettingsWriteCounter(): SettingsWriteCounter {
  return { started: 0, applied: 0 };
}

/**
 * Write a Story setup settings patch and show it in the project state (`MithrilContext.pipelineSettings`).
 *
 * - Old workflow (`savedFirst: false`): unchanged. The value is shown at once and stays when the save fails.
 * - RC3 (`savedFirst: true`, audit F8): the value is shown only once it is saved, so the gate, Next and the Script
 *   brief never act on a value that is not stored. A failed save shows nothing and rethrows. When two saves
 *   finish out of order, a save that started earlier never replaces one that started later.
 */
export async function writePipelineSettings(
  patch: PipelineSettings,
  opts: {
    savedFirst: boolean;
    counter: SettingsWriteCounter;
    save: (patch: PipelineSettings) => Promise<void>;
    apply: (patch: PipelineSettings) => void;
  }
): Promise<void> {
  const { savedFirst, counter, save, apply } = opts;
  if (!savedFirst) {
    apply(patch);
    await save(patch);
    return;
  }
  const sequence = ++counter.started;
  await save(patch);
  if (sequence > counter.applied) {
    counter.applied = sequence;
    apply(patch);
  }
}
