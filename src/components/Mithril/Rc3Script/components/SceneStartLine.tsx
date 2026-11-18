"use client";

import { Badge } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { SCENE_START, type SceneStartMode } from "@/lib/rc3/sceneStart";

/**
 * RC4 U-E4-8: how this scene starts (what carries over from the scene before), as a badge and one plain line. Shown
 * only for a known v4 mode (`sceneStartMode`); the caller renders nothing otherwise.
 */
export function SceneStartLine({ sceneId, mode }: { sceneId: string; mode: SceneStartMode }) {
  const { t } = useLanguage();
  const { title, line, icon: Icon } = SCENE_START[mode];
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1" data-testid={`scene-start-${sceneId}`} data-mode={mode}>
      <Badge tone="brand" className="shrink-0">
        <Icon aria-hidden className="size-3.5" />
        {t(title)}
      </Badge>
      <span className="text-small text-ink-muted">{t(line)}</span>
    </div>
  );
}
