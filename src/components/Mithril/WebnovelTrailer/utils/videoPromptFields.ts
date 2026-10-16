/**
 * A video prompt as a handful of plain fields (action, camera, angle, characters, dialogue, style, direction)
 * and back. The director edits the fields; the prompt string the video model receives is rebuilt from them,
 * so nobody has to read or hand-edit "Action: ... Camera: ... Setting: ..." text.
 *
 * Two prompt formats, both assembled by DirectionAnalysis (see VideoGenerator/utils/assembleSeedancePrompt):
 * - labelled: segments joined by a space ("Action: ... Camera: ... Setting: ..."). Prompts with no labels at all
 *   are treated as one action field and are written back unchanged until a field is edited.
 * - beats (#923): one line per part — "<setting>, one continuous shot." then one line per timed beat, then
 *   "Camera: / Light: / Style: / Audio: / Avoid:" lines. The beats are the action field, the setting the
 *   direction field, and Light / Avoid get fields of their own.
 */

/** Fields only the beat format has. */
type BeatOnlyFieldKey = "light" | "avoid";

export type VideoPromptFieldKey = "action" | "camera" | "angle" | "characters" | "dialogue" | "style" | "direction" | BeatOnlyFieldKey;

export type VideoPromptFormat = "labelled" | "beats";

/** Order the editor shows the fields in. */
export const VIDEO_PROMPT_FIELD_ORDER: VideoPromptFieldKey[] = ["action", "camera", "angle", "characters", "dialogue", "style", "direction"];

/** Beat format: the setting first, then the beats, then the labelled lines in prompt order. */
const BEAT_PROMPT_FIELD_ORDER: VideoPromptFieldKey[] = ["direction", "action", "camera", "angle", "light", "style", "characters", "dialogue", "avoid"];

export function fieldOrderFor(format: VideoPromptFormat): VideoPromptFieldKey[] {
  return format === "beats" ? BEAT_PROMPT_FIELD_ORDER : VIDEO_PROMPT_FIELD_ORDER;
}

/** Order they are written into the prompt: the DirectionAnalysis order (Action, Camera, Setting, Style & Mood, Audio). */
const PROMPT_WRITE_ORDER: Array<Exclude<VideoPromptFieldKey, BeatOnlyFieldKey>> = ["action", "camera", "angle", "characters", "direction", "style", "dialogue"];

/** Beat format: the labelled lines after the beats, in `direction_beats.py` order (Camera, Light, Style, Audio, Avoid). */
const BEAT_LINE_WRITE_ORDER: VideoPromptFieldKey[] = ["camera", "angle", "light", "style", "characters", "dialogue", "avoid"];

export type VideoPromptFields = Record<Exclude<VideoPromptFieldKey, BeatOnlyFieldKey>, string> & Partial<Record<BeatOnlyFieldKey, string>>;

/* eslint-disable mithril/no-raw-hangul -- prompt label vocabulary (data), not UI copy */
/** Canonical labels written into the prompt, per language of the text being edited. */
const LABELS: Record<"en" | "ko", Record<Exclude<VideoPromptFieldKey, BeatOnlyFieldKey>, string>> = {
  en: {
    action: "Action",
    camera: "Camera",
    angle: "Camera Angle",
    characters: "Characters",
    dialogue: "Audio",
    style: "Style & Mood",
    direction: "Setting",
  },
  ko: {
    action: "액션",
    camera: "카메라 무빙",
    angle: "카메라 각도",
    characters: "출연 캐릭터",
    dialogue: "대사",
    style: "스타일",
    direction: "연출",
  },
};

/** Beat-format line labels (action and direction have none: they are the beats and the header). */
const BEAT_LABELS: Record<"en" | "ko", Partial<Record<VideoPromptFieldKey, string>>> = {
  en: { camera: "Camera", angle: "Camera Angle", light: "Light", style: "Style", characters: "Characters", dialogue: "Audio", avoid: "Avoid" },
  ko: { camera: "카메라", angle: "카메라 각도", light: "조명", style: "스타일", characters: "출연 캐릭터", dialogue: "대사", avoid: "피할 것" },
};

/** The header's closing phrase, per language. */
const CONTINUOUS_SHOT: Record<"en" | "ko", { suffix: string; sentence: string }> = {
  en: { suffix: "one continuous shot.", sentence: "One continuous shot." },
  ko: { suffix: "하나의 연속 샷.", sentence: "하나의 연속 샷." },
};
const CONTINUOUS_SHOT_RE = [/,?\s*one continuous shot\.?$/i, /,?\s*(?:하나의\s*)?(?:끊김\s*없는\s*)?연속(?:된)?\s*(?:샷|숏|쇼트)\.?$/];

/** Every spelling of a label that parses to a field (longest first so "Style & Mood" wins over "Style"). */
const ALIASES: Array<[string, VideoPromptFieldKey]> = [
  ["Dynamic Description", "camera"],
  ["Static Description", "direction"],
  ["Camera Angle", "angle"],
  ["Style & Mood", "style"],
  ["카메라 무빙", "camera"],
  ["카메라 각도", "angle"],
  ["출연 캐릭터", "characters"],
  ["Characters", "characters"],
  ["Direction", "direction"],
  ["Dialogue", "dialogue"],
  ["Setting", "direction"],
  ["Camera", "camera"],
  ["Action", "action"],
  ["Audio", "dialogue"],
  ["Style", "style"],
  ["액션", "action"],
  ["카메라", "camera"],
  ["스타일", "style"],
  ["연출", "direction"],
  ["대사", "dialogue"],
  ["배경", "direction"],
].sort((a, b) => b[0].length - a[0].length) as Array<[string, VideoPromptFieldKey]>;

/** Line labels of the beat format, read only at the start of a line. */
const BEAT_ALIASES: Array<[string, VideoPromptFieldKey]> = [
  ["Camera Angle", "angle"],
  ["Style & Mood", "style"],
  ["Characters", "characters"],
  ["Lighting", "light"],
  ["Camera", "camera"],
  ["Light", "light"],
  ["Style", "style"],
  ["Audio", "dialogue"],
  ["Avoid", "avoid"],
  ["카메라 무빙", "camera"],
  ["카메라 각도", "angle"],
  ["출연 캐릭터", "characters"],
  ["피할 것", "avoid"],
  ["카메라", "camera"],
  ["스타일", "style"],
  ["조명", "light"],
  ["대사", "dialogue"],
  ["금지", "avoid"],
].sort((a, b) => b[0].length - a[0].length) as Array<[string, VideoPromptFieldKey]>;

/* eslint-enable mithril/no-raw-hangul */
const escapeRe = (v: string) => v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const LABEL_RE = new RegExp(`(?:^|(?<=[\\s.!?。]))(${ALIASES.map(([l]) => escapeRe(l)).join("|")})\\s*:\\s*`, "g");
const BEAT_LINE_RE = new RegExp(`^(${BEAT_ALIASES.map(([l]) => escapeRe(l)).join("|")})\\s*:\\s*(.*)$`);
/** Labels only the beat format writes on their own line; one of them marks a prompt as beat format. */
const BEAT_ONLY_LINE_RE = /^(Avoid|Light|Lighting|피할 것|금지|조명)\s*:/m;
const HANGUL_RE = /[가-힣]/;

const emptyFields = (): VideoPromptFields => ({ action: "", camera: "", angle: "", characters: "", dialogue: "", style: "", direction: "" });

export interface ParsedVideoPrompt {
  fields: VideoPromptFields;
  /** Text before the first label (labelled), or a header that could not be split (beats), kept so it survives an edit. */
  lead: string;
  /** False when the prompt had no labels: it is shown as one action field. */
  labelled: boolean;
  lang: "en" | "ko";
  format: VideoPromptFormat;
}

function isBeatPrompt(lines: string[]): boolean {
  if (lines.length < 2) return false;
  return CONTINUOUS_SHOT_RE.some((re) => re.test(lines[0])) || BEAT_ONLY_LINE_RE.test(lines.join("\n"));
}

function parseBeatPrompt(lines: string[], source: string): ParsedVideoPrompt {
  const fields = emptyFields();
  const beats: string[] = [];
  let lead = "";
  lines.forEach((line, i) => {
    const match = line.match(BEAT_LINE_RE);
    if (match) {
      const key = BEAT_ALIASES.find(([label]) => label === match[1])?.[1];
      if (key) fields[key] = fields[key] ? `${fields[key]} ${match[2].trim()}` : match[2].trim();
      return;
    }
    if (i > 0) {
      beats.push(line);
      return;
    }
    const re = CONTINUOUS_SHOT_RE.find((r) => r.test(line));
    if (re) fields.direction = line.replace(re, "").trim().replace(/[.,]+$/, "");
    else lead = line;
  });
  fields.action = beats.join("\n");
  return { fields, lead, labelled: true, lang: HANGUL_RE.test(source) ? "ko" : "en", format: "beats" };
}

export function parseVideoPrompt(text: string): ParsedVideoPrompt {
  const source = text ?? "";
  const lines = source.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (isBeatPrompt(lines)) return parseBeatPrompt(lines, source);

  const fields = emptyFields();
  const matches = [...source.matchAll(LABEL_RE)];
  const lang: "en" | "ko" = matches.some((m) => HANGUL_RE.test(m[1])) ? "ko" : HANGUL_RE.test(source) && matches.length === 0 ? "ko" : "en";

  if (matches.length === 0) {
    fields.action = source.trim();
    return { fields, lead: "", labelled: false, lang, format: "labelled" };
  }

  const lead = source.slice(0, matches[0].index ?? 0).trim();
  matches.forEach((match, i) => {
    const start = (match.index ?? 0) + match[0].length;
    const end = i + 1 < matches.length ? matches[i + 1].index ?? source.length : source.length;
    const key = ALIASES.find(([label]) => label === match[1])?.[1];
    if (!key) return;
    const value = source.slice(start, end).trim();
    // A legacy prompt can carry both Dynamic and Camera; keep both rather than dropping one.
    fields[key] = fields[key] ? `${fields[key]} ${value}` : value;
  });
  return { fields, lead, labelled: true, lang, format: "labelled" };
}

function composeBeatPrompt(fields: VideoPromptFields, lead: string | undefined, lang: "en" | "ko"): string {
  const direction = fields.direction?.trim().replace(/[.,]+$/, "");
  const shot = CONTINUOUS_SHOT[lang];
  const lines = [direction ? `${direction}, ${shot.suffix}` : lead?.trim() || shot.sentence];
  for (const beat of (fields.action ?? "").split(/\r?\n/)) {
    if (beat.trim()) lines.push(beat.trim());
  }
  for (const key of BEAT_LINE_WRITE_ORDER) {
    const value = fields[key]?.trim();
    if (value) lines.push(`${BEAT_LABELS[lang][key]}: ${value}`);
  }
  return lines.join("\n");
}

/** Rebuilds the prompt string from edited fields, in the format it was parsed from. Empty fields are left out. */
export function composeVideoPrompt(
  fields: VideoPromptFields,
  options: { lead?: string; lang?: "en" | "ko"; format?: VideoPromptFormat } = {},
): string {
  if (options.format === "beats") return composeBeatPrompt(fields, options.lead, options.lang ?? "en");
  const labels = LABELS[options.lang ?? "en"];
  const parts: string[] = [];
  if (options.lead?.trim()) parts.push(options.lead.trim());
  for (const key of PROMPT_WRITE_ORDER) {
    const value = fields[key]?.trim();
    if (value) parts.push(`${labels[key]}: ${value}`);
  }
  return parts.join(" ");
}
