import type { GenerationResult, AdaptationLogEntry } from "../../StoryboardGenerator/types";
import type { AdaptedScene } from "../firestore/types";
import type { D1Record, D2Record, D1Shot, D1Character, D1AdaptationEntry } from "./types";

// Maps backgroundId second digit → shot type label
const SHOT_TYPE_MAP: Record<string, string> = {
  "1": "Full shot",
  "2": "Full shot from below",
  "3": "Close-up (A)",
  "4": "Close-up (B)",
  "5": "Medium shot",
  "6": "Bird's eye view",
  "7": "Over the shoulder (A)",
  "8": "Over the shoulder (B)",
  "9": "Close-up of hand/feet",
};

// Maps backgroundId second digit → angle
const ANGLE_MAP: Record<string, string> = {
  "2": "aori",
  "6": "bird_eye",
};

function parseShotType(backgroundId: string): string {
  const parts = backgroundId.split("-");
  const digit = parts[1] ?? "";
  return SHOT_TYPE_MAP[digit] ?? "standard";
}

function parseAngle(backgroundId: string): string {
  const parts = backgroundId.split("-");
  const digit = parts[1] ?? "";
  return ANGLE_MAP[digit] ?? "standard";
}

function parseFormatSec(lastAccumulatedTime: string): number {
  const [mm, ss] = lastAccumulatedTime.split(":").map(Number);
  return (mm || 0) * 60 + (ss || 0);
}

function normalizeString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function normalizeStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function normalizeAdaptationAction(value: unknown): D1AdaptationEntry["action"] {
  switch (value) {
    case "keep":
    case "compress":
    case "transform":
    case "remove":
      return value;
    default:
      return "keep";
  }
}

function normalizeSearchText(value: string): string {
  return value
    .toLowerCase()
    .replace(/[_-]+/g, " ")
    .replace(/[^a-z0-9\u3131-\u318e\uac00-\ud7a3\s]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function includesCharacter(text: string, characterName: string): boolean {
  const normalizedText = normalizeSearchText(text);
  const normalizedName = normalizeSearchText(characterName);
  return Boolean(normalizedText && normalizedName && normalizedText.includes(normalizedName));
}

function collectSourceSentences(sourceText: string, characterName: string): string[] {
  if (!sourceText) return [];

  return sourceText
    .split(/[.!?。！？\n]+/)
    .map(sentence => sentence.trim())
    .filter(Boolean)
    .filter(sentence => includesCharacter(sentence, characterName))
    .slice(0, 4);
}

function collectStoryboardEvidence(result: GenerationResult, characterName: string): string[] {
  const evidence: string[] = [];

  for (const scene of result.scenes) {
    for (const clip of scene.clips) {
      const candidates = [
        normalizeString(clip.story),
        normalizeString(clip.dialogue),
        normalizeString(clip.videoPrompt),
        normalizeString(clip.imagePrompt),
      ];

      if (candidates.some(candidate => includesCharacter(candidate, characterName))) {
        evidence.push(...candidates.filter(Boolean));
      }
    }
  }

  return evidence.slice(0, 6);
}

function collectAdaptationEvidence(adaptedScenes: AdaptedScene[], characterName: string): string[] {
  return adaptedScenes
    .filter(scene => scene.charactersFeatured.some(featured => includesCharacter(featured, characterName)))
    .flatMap(scene => [
      normalizeString(scene.sceneTitle),
      normalizeString(scene.narrativeBeat),
      normalizeString(scene.keyDialogue),
      normalizeString(scene.cinematicApproach),
    ])
    .filter(Boolean)
    .slice(0, 6);
}

function extractGoalPhrase(evidence: string): string {
  const directPatterns = [
    /\b(?:wants?|wanted|tries?|trying|attempts?|attempting|seeks?|seeking|hopes?|hoping|plans?|planning|decides?|deciding|vows?|vowing|fights?|fighting|struggles?|struggling|needs?|needing|must)\s+to\s+([^.;,!?\n]+)/i,
    /\b(?:goal|mission|plan|decision|attempt)\s+(?:is|to)\s+([^.;,!?\n]+)/i,
  ];

  for (const pattern of directPatterns) {
    const match = evidence.match(pattern);
    if (match?.[1]) {
      return match[1].trim().replace(/\s+/g, " ");
    }
  }

  const semanticGoals: Array<{ keywords: string[]; value: string }> = [
    { keywords: ["protect", "save", "rescue", "guard", "defend", "지키", "구하"], value: "protect someone important" },
    { keywords: ["escape", "run away", "hide", "survive", "flee", "도망", "숨", "탈출", "살아남"], value: "escape danger and survive" },
    { keywords: ["find", "search", "seek", "track", "truth", "찾", "진실"], value: "find the truth" },
    { keywords: ["revenge", "avenge", "defeat", "kill", "beat", "복수", "쓰러뜨", "죽이"], value: "defeat the enemy" },
    { keywords: ["prove", "win", "succeed", "earn", "achieve", "증명", "이기", "성공"], value: "prove themselves" },
    { keywords: ["love", "confess", "stay with", "keep", "romance", "사랑", "고백"], value: "be with someone they love" },
    { keywords: ["rule", "power", "throne", "kingdom", "권력", "왕좌"], value: "gain power or control" },
  ];

  const normalizedEvidence = normalizeSearchText(evidence);
  const match = semanticGoals.find(({ keywords }) => keywords.some(keyword => normalizedEvidence.includes(normalizeSearchText(keyword))));
  return match?.value ?? "";
}

function extractNeed(evidence: string, want: string): string {
  const normalizedEvidence = normalizeSearchText(evidence);
  const normalizedWant = normalizeSearchText(want);

  const needSignals: Array<{ keywords: string[]; value: string }> = [
    { keywords: ["revenge", "avenge", "anger", "rage", "hatred", "복수", "분노"], value: "let go of revenge" },
    { keywords: ["fear", "afraid", "hide", "escape", "coward", "두려", "도망", "숨"], value: "face their fear" },
    { keywords: ["alone", "lonely", "distrust", "refuse help", "isolated", "혼자", "불신"], value: "trust others" },
    { keywords: ["prove", "pride", "control", "perfect", "strong", "증명", "자존심", "통제"], value: "accept vulnerability" },
    { keywords: ["grief", "loss", "guilt", "mourning", "상실", "죄책감", "슬픔"], value: "accept grief and move forward" },
    { keywords: ["power", "rule", "throne", "ambition", "권력", "왕좌"], value: "choose people over power" },
    { keywords: ["truth", "lie", "secret", "진실", "비밀", "거짓"], value: "face the truth honestly" },
  ];

  const signaledNeed = needSignals.find(({ keywords }) =>
    keywords.some(keyword => normalizedEvidence.includes(normalizeSearchText(keyword)))
  )?.value;

  if (signaledNeed) return signaledNeed;
  if (normalizedWant.includes("protect")) return "trust others instead of carrying everything alone";
  if (normalizedWant.includes("escape")) return "find the courage to face the situation";
  if (normalizedWant.includes("prove")) return "accept vulnerability";
  if (normalizedWant.includes("power")) return "value people over control";

  return "";
}

function draftCharacterArc(
  characterName: string,
  description: string,
  result: GenerationResult,
  sourceText: string,
  adaptedScenes: AdaptedScene[],
): Pick<D1Character, "want" | "need"> {
  const evidence = [
    description,
    ...collectAdaptationEvidence(adaptedScenes, characterName),
    ...collectStoryboardEvidence(result, characterName),
    ...collectSourceSentences(sourceText, characterName),
  ]
    .filter(Boolean)
    .join(". ");

  if (!evidence) {
    return { want: "", need: "" };
  }

  const want = extractGoalPhrase(evidence);
  const need = extractNeed(evidence, want);

  return { want, need };
}

function deriveEmotion(genre: string): string {
  const g = genre.toLowerCase();
  if (g.includes("horror") || g.includes("thriller")) return "fear";
  if (g.includes("romance")) return "love";
  if (g.includes("action") || g.includes("fantasy")) return "excitement";
  if (g.includes("comedy")) return "joy";
  if (g.includes("drama")) return "sorrow";
  return "neutral";
}

const CLIP_EMOTION_SIGNALS: Array<{ keywords: string[]; value: string }> = [
  { keywords: ["cry", "tears", "sob", "weep", "grief", "mourn", "울", "눈물", "슬픔", "비탄", "흐느"], value: "sorrow" },
  { keywords: ["scream", "terrified", "horror", "afraid", "dread", "shiver", "공포", "두려", "무서", "겁", "떨"], value: "fear" },
  { keywords: ["laugh", "smile", "joke", "funny", "playful", "웃", "유머", "재미", "장난"], value: "joy" },
  { keywords: ["angry", "rage", "furious", "wrath", "shout", "glare", "분노", "화가", "격노", "노려", "소리쳤"], value: "anger" },
  { keywords: ["love", "kiss", "embrace", "tender", "longing", "사랑", "키스", "포옹", "그리움", "설렘"], value: "love" },
  { keywords: ["surprised", "shocked", "startled", "gasp", "sudden", "놀라", "충격", "갑자기", "경악"], value: "surprise" },
  { keywords: ["tense", "nervous", "anxious", "suspense", "hesitate", "긴장", "불안", "조마조마", "망설"], value: "tension" },
  { keywords: ["fight", "battle", "clash", "combat", "charge", "전투", "싸움", "격돌", "돌격", "충돌"], value: "excitement" },
  { keywords: ["hope", "dream", "wish", "believe", "determined", "희망", "꿈", "소원", "믿음", "다짐"], value: "hope" },
  { keywords: ["despair", "hopeless", "give up", "abandon", "collapse", "절망", "포기", "쓰러", "무너"], value: "despair" },
];

function deriveClipEmotion(story: string, dialogue: string, narration: string, genreEmotion: string): string {
  const text = normalizeSearchText(`${story} ${dialogue} ${narration}`);
  if (!text) return genreEmotion;
  const match = CLIP_EMOTION_SIGNALS.find(({ keywords }) =>
    keywords.some(keyword => text.includes(normalizeSearchText(keyword)))
  );
  return match?.value ?? genreEmotion;
}

const NON_SENTIENT_SIGNALS = [
  "monster", "undead", "creature", "beast", "minion", "wyvern", "dragon",
  "orc", "zombie", "puppet", "summon", "demon", "golem", "skeleton",
  "몬스터", "언데드", "마물", "야수", "소환", "꼭두각시",
];

function isNonSentient(characterId: string, description: string): boolean {
  if (characterId.startsWith("I_")) return true;
  const text = normalizeSearchText(`${characterId} ${description}`);
  return NON_SENTIENT_SIGNALS.some(signal => text.includes(normalizeSearchText(signal)));
}

function qaCheck(shots: D1Shot[]): { score: number; fails: string[] } {
  const fails: string[] = [];
  if (shots.length === 0) fails.push("no_shots");
  const missingIds = shots.filter(s => !s.cut_id).length;
  if (missingIds > 0) fails.push(`missing_cut_id:${missingIds}`);
  const score = Math.max(0, 100 - fails.length * 20);
  return { score, fails };
}

export function buildD1(
  result: GenerationResult,
  adaptationLog: AdaptationLogEntry[],
  projectName: string,
  partIndex: number,
  options?: {
    sourceText?: string;
    adaptedScenes?: AdaptedScene[];
  },
): D1Record {
  const timestamp = Date.now();
  const dataset_id = `d1_${projectName.replace(/\s+/g, "_")}_${partIndex}_${timestamp}`;

  // Flatten all clips into shots
  const shots: D1Shot[] = [];
  let lastAccumulatedTime = "00:00";

  for (const scene of result.scenes) {
    for (const clip of scene.clips) {
      const cutId = normalizeString(clip.backgroundId);
      const time = normalizeString(clip.accumulatedTime);
      const videoPrompt = normalizeString(clip.videoPrompt);

      if (time) lastAccumulatedTime = time;

      shots.push({
        cut_id: cutId,
        time,
        shot_type: cutId ? parseShotType(cutId) : "standard",
        angle: cutId ? parseAngle(cutId) : "standard",
        movement: videoPrompt.toLowerCase().includes("tracking") ? "tracking" : "static",
        key_pose: normalizeString(clip.story),
        emotion: deriveClipEmotion(
          normalizeString(clip.story),
          normalizeString(clip.dialogue),
          normalizeString((clip as { narration?: unknown }).narration),
          deriveEmotion(result.genre ?? ""),
        ),
        color_hex: "",
        technique: [],
        dialogue: normalizeString(clip.dialogue),
        sound: [normalizeString(clip.sfx), normalizeString(clip.bgm)].filter(Boolean).join("; "),
        hook_type: normalizeString((clip as { hookType?: unknown }).hookType) || null,
        render_complexity: normalizeString((clip as { renderComplexity?: unknown }).renderComplexity) || "medium",
        transition: normalizeString((clip as { transition?: unknown }).transition) || "hard_cut",
      });
    }
  }

  // Build characters from characterIdSummary
  const sourceText = normalizeString(options?.sourceText);
  const adaptedScenes = options?.adaptedScenes ?? [];

  const characters: D1Character[] = (result.characterIdSummary ?? []).map(c => {
    const name = normalizeString(c.characterId);
    const description = normalizeString(c.description);
    const { want, need } = isNonSentient(name, description)
      ? { want: "", need: "" }
      : draftCharacterArc(name, description, result, sourceText, adaptedScenes);

    return {
      name,
      description,
      want,
      need,
      speech: "",
    };
  });

  const genre = result.genre ?? "";
  const format_sec = parseFormatSec(lastAccumulatedTime);

  const meta = {
    ip: projectName,
    genre,
    episode: partIndex + 1,
    format_sec,
    platform: "TikTok_Reels",
    central_emotion: deriveEmotion(genre),
  };

  const adaptation_log: D1AdaptationEntry[] = adaptationLog.map(entry => ({
    id: normalizeString(entry.id),
    original: normalizeString(entry.original),
    action: normalizeAdaptationAction(entry.action),
    reason: normalizeString(entry.reason),
    output_cuts: normalizeStringArray(entry.output_cuts),
  }));

  return {
    dataset_id,
    review_status: "pending",
    meta,
    adaptation_log,
    characters,
    shots,
    qa: qaCheck(shots),
  };
}

export function buildD2(d1: D1Record): D2Record {
  const dataset_id = d1.dataset_id.replace(/^d1_/, "d2_");

  const rules = d1.shots.map(shot => ({
    cut_id: shot.cut_id,
    shot_type: shot.shot_type,
    angle: shot.angle,
    movement: shot.movement,
    emotion: shot.emotion,
    hook_type: shot.hook_type,
    transition: shot.transition,
    render_complexity: shot.render_complexity,
  }));

  return {
    dataset_id,
    source_d1_id: d1.dataset_id,
    rules,
  };
}
