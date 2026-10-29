import type { Rc3Run } from '../../services/firestore/types';

/**
 * Beat id -> beat text, read from the run's script. `script` is the package payload the page
 * otherwise treats as opaque JSON; only `scenes[].beats[].{beat_id,text}` is read here, and
 * anything that does not have that shape is skipped.
 */
export function beatTextById(script: Rc3Run['script']): Record<string, string> {
  const texts: Record<string, string> = {};
  const scenes = Array.isArray(script?.scenes) ? (script.scenes as unknown[]) : [];
  for (const scene of scenes) {
    const beats = (scene as { beats?: unknown })?.beats;
    if (!Array.isArray(beats)) continue;
    for (const beat of beats as Array<{ beat_id?: unknown; text?: unknown }>) {
      if (typeof beat?.beat_id === 'string' && typeof beat.text === 'string') {
        texts[beat.beat_id] = beat.text;
      }
    }
  }
  return texts;
}

/** Link to a sheet image: the stored S3/CloudFront URL, served as is. */
export function sheetImageUrl(imageRef: string | undefined): string | null {
  return imageRef && /^https?:\/\//.test(imageRef) ? imageRef : null;
}
