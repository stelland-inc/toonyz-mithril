/**
 * A video prompt as a handful of plain fields (action, camera, angle, characters, dialogue, style, direction)
 * and back. The director edits the fields; the prompt string the video model receives is rebuilt from them,
 * so nobody has to read or hand-edit "Action: ... Camera: ... Setting: ..." text.
 *
 * The prompt format is the one DirectionAnalysis assembles (see VideoGenerator/utils/assembleSeedancePrompt):
 * labelled segments joined by a space. Prompts with no labels at all are treated as one action field and are
 * written back unchanged until a field is edited.
 */

export type VideoPromptFieldKey = "action" | "camera" | "angle" | "characters" | "dialogue" | "style" | "direction";

/** Order the editor shows the fields in. */
export const VIDEO_PROMPT_FIELD_ORDER: VideoPromptFieldKey[] = ["action", "camera", "angle", "characters", "dialogue", "style", "direction"];

/** Order they are written into the prompt: the DirectionAnalysis order (Action, Camera, Setting, Style & Mood, Audio). */
const PROMPT_WRITE_ORDER: VideoPromptFieldKey[] = ["action", "camera", "angle", "characters", "direction", "style", "dialogue"];

export type VideoPromptFields = Record<VideoPromptFieldKey, string>;

/* eslint-disable mithril/no-raw-hangul -- prompt label vocabulary (data), not UI copy */
/** Canonical labels written into the prompt, per language of the text being edited. */
const LABELS: Record<"en" | "ko", Record<VideoPromptFieldKey, string>> = {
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

/* eslint-enable mithril/no-raw-hangul */
const escapeRe = (v: string) => v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const LABEL_RE = new RegExp(`(?:^|(?<=[\\s.!?。]))(${ALIASES.map(([l]) => escapeRe(l)).join("|")})\\s*:\\s*`, "g");

const emptyFields = (): VideoPromptFields => ({ action: "", camera: "", angle: "", characters: "", dialogue: "", style: "", direction: "" });

export interface ParsedVideoPrompt {
  fields: VideoPromptFields;
  /** Text before the first label, kept so it survives an edit. */
  lead: string;
  /** False when the prompt had no labels: it is shown as one action field. */
  labelled: boolean;
  lang: "en" | "ko";
}

export function parseVideoPrompt(text: string): ParsedVideoPrompt {
  const fields = emptyFields();
  const source = text ?? "";
  const matches = [...source.matchAll(LABEL_RE)];
  const lang: "en" | "ko" = matches.some((m) => /[\uAC00-\uD7A3]/.test(m[1])) ? "ko" : /[\uAC00-\uD7A3]/.test(source) && matches.length === 0 ? "ko" : "en";

  if (matches.length === 0) {
    fields.action = source.trim();
    return { fields, lead: "", labelled: false, lang };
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
  return { fields, lead, labelled: true, lang };
}

/** Rebuilds the prompt string from edited fields. Empty fields are left out. */
export function composeVideoPrompt(fields: VideoPromptFields, options: { lead?: string; lang?: "en" | "ko" } = {}): string {
  const labels = LABELS[options.lang ?? "en"];
  const parts: string[] = [];
  if (options.lead?.trim()) parts.push(options.lead.trim());
  for (const key of PROMPT_WRITE_ORDER) {
    const value = fields[key]?.trim();
    if (value) parts.push(`${labels[key]}: ${value}`);
  }
  return parts.join(" ");
}

