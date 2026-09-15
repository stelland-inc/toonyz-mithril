"use client";

/**
 * ImageGeneratorWrapper — used to switch between ./index (grid/list/kanban,
 * the current UI) and the older ./ImageGeneratorOrchestrator behind an env
 * flag. Always renders ./index now: the orchestrator variant predates the
 * view-mode redesign and was confusing worked-on-by-mistake, so it's no
 * longer wired to anything (the flag stays unused rather than removed, in
 * case ImageGeneratorOrchestrator.tsx is revived later).
 */

import ImageGenerator from "./index";

export default function ImageGeneratorWrapper() {
  return <ImageGenerator />;
}
