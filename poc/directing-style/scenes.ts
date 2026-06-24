export interface Scene {
  id: string;
  subject: string;
  location: string;
  action: string;
}

export const SCENES: Scene[] = [
  {
    id: "scene-a",
    subject: "a woman in a red cheongsam, late 30s",
    location: "narrow apartment corridor, single tungsten lamp, Hong Kong 1962",
    action: "pausing mid-step, glancing back over her shoulder",
  },
  {
    id: "scene-b",
    subject: "a man and a woman, formally dressed, facing each other",
    location: "cramped stairwell, rain-slicked walls, single bare bulb overhead",
    action: "standing in silence, hands almost touching, not quite meeting eyes",
  },
  {
    id: "scene-c",
    subject: "a young courier on a bicycle",
    location: "neon-lit night market alley, Hong Kong 1994, pedestrians streaming",
    action: "weaving at speed through the crowd, step-printed motion",
  },
];
