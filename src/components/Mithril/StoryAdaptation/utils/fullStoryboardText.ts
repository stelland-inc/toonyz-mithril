import { joinActionScript } from '../../services/firestore/types';
import type { AdaptedClip, AdaptedScene } from '../../services/firestore/types';

/** Localized field labels, resolved by the caller (keeps this file pure / i18n-free). */
export interface FullStoryboardLabels {
  scene: string;
  clip: string;
  summary: string;
  characters: string;
  location: string;
  timeOfDay: string;
  weather: string;
  duration: string;
  seconds: string;
  hookType: string;
  intent: string;
  emotion: string;
  approach: string;
  actionScript: string;
  sourceExcerpt: string;
  compressionNote: string;
  sourceSegmentId: string;
  rhythm: string;
  movement: string;
  transition: string;
  soundCue: string;
  conversionReason: string;
  action: string;
  narrative: string;
  dialogue: string;
  narration: string;
  emotionalBeat: string;
  characterEmotions: string;
  shot: string;
  /** Label for the shot read from the finished prompts (#969), kept apart from the declared `shot`. */
  finalShot: string;
  camera: string;
  cameraSpeed: string;
  background: string;
  atmosphere: string;
  lighting: string;
  palette: string;
  props: string;
  sound: string;
  noClips: string;
}

export interface StoryboardField {
  label: string;
  value: string;
}

export interface StoryboardClipSection {
  heading: string;
  fields: StoryboardField[];
}

export interface StoryboardSceneSection {
  heading: string;
  fields: StoryboardField[];
  clips: StoryboardClipSection[];
}

type Raw = string | number | string[] | undefined | null;

/**
 * A clip's final shot (#969), already rendered to display text by the caller (labels and
 * "A, then B" wording come from i18n, which this file stays free of), keyed by `clipUid`.
 */
export type FinalShotTexts = Record<string, { shot: string; camera?: string }>;

function push(fields: StoryboardField[], label: string, raw: Raw): void {
  if (raw === undefined || raw === null) return;
  const value = Array.isArray(raw) ? raw.filter((v) => v?.trim()).join(', ') : String(raw);
  if (!value.trim()) return;
  fields.push({ label, value });
}

function emotionsText(emotions: Record<string, string> | undefined): string {
  return Object.entries(emotions ?? {})
    .map(([name, emotion]) => `${name}: ${emotion}`)
    .join(', ');
}

function clipSection(
  scene: AdaptedScene,
  clip: AdaptedClip,
  sceneNo: number,
  clipNo: number,
  l: FullStoryboardLabels,
  finalShots?: FinalShotTexts
): StoryboardClipSection {
  const f: StoryboardField[] = [];
  push(f, l.action, clip.action);
  push(f, l.narrative, clip.clipNarrative);
  const dialogue = clip.dialogue?.trim();
  if (dialogue) f.push({ label: clip.focusCharacter ? `${l.dialogue} (${clip.focusCharacter})` : l.dialogue, value: dialogue });
  push(f, l.narration, clip.internalThought);
  push(f, l.emotionalBeat, clip.emotionalBeat);
  push(f, l.characters, clip.charactersFeatured);
  push(f, l.characterEmotions, emotionsText(clip.characterEmotions));
  // Stage 05 stores `medium` / `static` on every clip as a placeholder, so the pair is never
  // printed as the clip's shot. A split clip's shot was declared, and the final shot (read from
  // the finished prompts) is what the clip is rendered with (#969).
  if (clip.clipSplit) {
    push(f, l.shot, clip.shotType);
    push(f, l.camera, clip.cameraMovement);
  }
  const final = clip.clipUid ? finalShots?.[clip.clipUid] : undefined;
  if (final) {
    push(f, l.finalShot, final.shot);
    push(f, l.camera, final.camera);
  }
  push(f, l.cameraSpeed, clip.movementSpeed);
  push(f, l.transition, clip.transitionOut);
  push(f, l.location, clip.location ?? scene.environment?.location);
  push(f, l.timeOfDay, clip.timeOfDay ?? scene.environment?.timeOfDay);
  push(f, l.weather, clip.weather ?? scene.environment?.weather);
  push(f, l.background, clip.backgroundContext);
  push(f, l.atmosphere, clip.atmosphere);
  push(f, l.lighting, [clip.lightingMood, clip.lightingStyle].filter(Boolean).join(' / '));
  push(f, l.palette, clip.colorPalette);
  push(f, l.props, clip.propNotes);
  push(f, l.sound, clip.soundDesignHint);
  const seconds = Number(clip.estimatedDurationSeconds);
  if (Number.isFinite(seconds) && seconds > 0) f.push({ label: l.duration, value: `${seconds}${l.seconds}` });
  return { heading: `${l.clip} ${sceneNo}-${clipNo}`, fields: f };
}

/** Every human-readable field the data model holds for each scene/clip, nothing truncated. */
export function buildStoryboardSections(
  scenes: AdaptedScene[],
  l: FullStoryboardLabels,
  finalShots?: FinalShotTexts
): StoryboardSceneSection[] {
  return scenes.map((scene, i) => {
    const f: StoryboardField[] = [];
    push(f, l.summary, scene.narrativeBeat);
    push(f, l.characters, scene.charactersFeatured);
    push(f, l.location, scene.environment?.location);
    push(f, l.timeOfDay, scene.environment?.timeOfDay);
    push(f, l.weather, scene.environment?.weather);
    const total = (scene.clips ?? []).reduce((sum, c) => sum + (Number(c.estimatedDurationSeconds) > 0 ? Number(c.estimatedDurationSeconds) : 0), 0);
    if (total > 0) f.push({ label: l.duration, value: `${total}${l.seconds}` });
    push(f, l.hookType, scene.hookType);
    push(f, l.intent, scene.directingIntent);
    push(f, l.emotion, scene.emotion);
    push(f, l.approach, scene.cinematicApproach);
    push(f, l.rhythm, scene.rhythm);
    push(f, l.movement, scene.movement);
    push(f, l.transition, scene.shotTransition);
    push(f, l.soundCue, scene.soundCue);
    push(f, l.actionScript, Array.isArray(scene.actionScript) ? scene.actionScript.join('\n') : joinActionScript(scene.actionScript));
    push(f, l.sourceExcerpt, scene.sourceExcerpt);
    push(f, l.compressionNote, scene.compressionNote);
    push(f, l.sourceSegmentId, scene.sourceSegmentId);
    push(f, l.conversionReason, scene.conversionReason);
    return {
      heading: `${l.scene} ${i + 1}${scene.sceneTitle ? `. ${scene.sceneTitle}` : ''}`,
      fields: f,
      clips: (scene.clips ?? []).map((clip, ci) => clipSection(scene, clip, i + 1, ci + 1, l, finalShots)),
    };
  });
}

export type StoryboardTextFormat = 'md' | 'txt';

/** Renders the sections as a Markdown or plain-text document. */
export function buildFullStoryboardText(
  scenes: AdaptedScene[],
  opts: { format: StoryboardTextFormat; labels: FullStoryboardLabels; title?: string; note?: string; finalShots?: FinalShotTexts }
): string {
  const md = opts.format === 'md';
  const out: string[] = [];
  if (opts.title) out.push(md ? `# ${opts.title}` : opts.title, '');
  if (opts.note) out.push(md ? `> ${opts.note}` : `[${opts.note}]`, '');
  const bar = '='.repeat(40);
  const sub = '-'.repeat(40);
  for (const section of buildStoryboardSections(scenes, opts.labels, opts.finalShots)) {
    out.push(md ? `## ${section.heading}` : `${bar}\n${section.heading}\n${bar}`, '');
    for (const field of section.fields) out.push(md ? `- **${field.label}**: ${field.value.replace(/\n/g, '\n  ')}` : `${field.label}: ${field.value}`);
    if (section.fields.length) out.push('');
    if (section.clips.length === 0) out.push(opts.labels.noClips, '');
    for (const clip of section.clips) {
      out.push(md ? `### ${clip.heading}` : `${sub}\n${clip.heading}\n${sub}`, '');
      for (const field of clip.fields) out.push(md ? `- **${field.label}**: ${field.value.replace(/\n/g, '\n  ')}` : `${field.label}: ${field.value}`);
      out.push('');
    }
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n';
}

/** `<project>_part<N>_storyboard_full.<ext>`, with filesystem-hostile characters removed. */
export function buildStoryboardFileName(projectName: string | undefined, partNumber: number, format: StoryboardTextFormat): string {
  const safe = (projectName ?? '').replace(/[\\/:*?"<>|\u0000-\u001f]/g, '').trim().replace(/\s+/g, '_') || 'storyboard';
  return `${safe}_part${partNumber}_storyboard_full.${format}`;
}
