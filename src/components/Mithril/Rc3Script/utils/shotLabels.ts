import { interpolate, type TranslationKey } from '@/lib/i18n';
import { spellId } from './entityLabels';

type T = (key: TranslationKey) => string;

const SHOT_ID = /^S(\d+)_SH(?:OT)?(\d+)$/i;

/** "S01_SH03" or "S01_SHOT03" -> "Scene 1 · Shot 3". Any other id is shown as it is. */
export function shotLabel(t: T, shotId: string): string {
  const match = SHOT_ID.exec(shotId);
  return match ? interpolate(t('rc3_shot_label'), { scene: String(Number(match[1])), shot: String(Number(match[2])) }) : shotId;
}

/** "S01_SH03" -> "1-3", for a thumbnail corner. Any other id is shown as it is. */
export function shotShortLabel(shotId: string): string {
  const match = SHOT_ID.exec(shotId);
  return match ? `${Number(match[1])}-${Number(match[2])}` : shotId;
}

/** "S01_DREAM_PROMISE" -> "1 · Dream promise" (with the scene word from the copy). Any other id is spelled out. */
export function sceneLabel(t: T, sceneId: string): string {
  const match = /^S(\d+)_(.+)$/i.exec(sceneId);
  if (!match) return spellId(sceneId);
  const words = spellId(match[2]);
  const name = words.charAt(0) + words.slice(1).toLowerCase();
  return interpolate(t('rc3_scene_label'), { scene: String(Number(match[1])), name });
}
