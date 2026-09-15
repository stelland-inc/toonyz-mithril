import type { AdaptedClip, AdaptedScene } from "../services/firestore/types";

/**
 * Dev-only escape hatch for the guided quick-start hooks (ingest, adaptation,
 * storyboard, frames) and video generation: when the external Mithril backend
 * (MITHRIL_BACKEND_URL) isn't reachable — e.g. previewing the frontend flow
 * alone, with no backend microservices running — each hook can short-circuit
 * its real orchestrator call and write plausible placeholder content straight
 * to Firestore instead, via the exact same save functions the real flow uses.
 *
 * Toggle with NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE=true (see .env.development).
 * Never touches production: this only ever runs where that flag is set.
 */
export function isMockPipelineEnabled(): boolean {
  return process.env.NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE === "true";
}

/** Small artificial pause so a mocked step still feels like it "ran". */
export function mockDelay(ms = 500): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export const MOCK_CHARACTER_NAMES = ["여름", "도현"];

/** Matches the two locations used by buildMockAdaptedScenes below (opening
 *  alley encounter, dead-end chase), so a background sheet mock stays
 *  consistent with the rest of the mocked story. */
export const MOCK_BACKGROUND_NAMES = ["골목길", "막다른 길"];

/** Item ("object") props for the guided prop/bg design mock branch — same
 *  props scripts/seed-mock-bg-props-video.ts hand-seeds for manual testing. */
export const MOCK_PROP_ITEMS = [
  { name: "낡은 열쇠", description: "녹슨 황동 열쇠, 오래된 자물쇠에 맞는 골동품." },
  { name: "가로등", description: "깜빡이는 노란 불빛의 낡은 철제 가로등." },
  { name: "낡은 지도", description: "손으로 그린 낡은 종이 지도, 모서리가 타 있다." },
];

/** Local anime stills used for every mock frame/thumbnail preview across image
 *  and video generation — swapped in for the old placehold.co box so mock
 *  previews look like plausible generated output instead of a gray rectangle. */
export const MOCK_IMAGE_URLS = ["/mock/1.png", "/mock/2.png", "/mock/3.png", "/mock/4.png"];

export const MOCK_IMAGE_URL = MOCK_IMAGE_URLS[0];

/** Picks a mock image by index (e.g. a frame or clip index) so the same mock
 *  frame renders the same image across re-renders, while different frames in
 *  the same batch still get visual variety instead of all showing image 1. */
export function getMockImageUrl(seed = 0): string {
  const idx = ((seed % MOCK_IMAGE_URLS.length) + MOCK_IMAGE_URLS.length) % MOCK_IMAGE_URLS.length;
  return MOCK_IMAGE_URLS[idx];
}

export const MOCK_VIDEO_URL =
  "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4";

function buildMockClip(clipIndex: number, action: string, focusCharacter: string): AdaptedClip {
  return {
    clipIndex,
    action,
    dialogue: "",
    emotionalBeat: "tension",
    charactersFeatured: [focusCharacter],
    characterEmotions: { [focusCharacter]: "determined" },
    focusCharacter,
    shotType: "medium",
    cameraMovement: "static",
    transitionOut: "cut",
    colorPalette: ["#1a1c23", "#619CD1"],
    lightingMood: "soft_ambient",
    atmosphere: "calm",
    estimatedDurationSeconds: 5,
  };
}

/** Two scenes, two clips each, built entirely from MOCK_CHARACTER_NAMES —
 *  reused by both the adaptation and storyboard mocks so downstream stages
 *  (character design, frames) always have matching characters to work from. */
export function buildMockAdaptedScenes(): AdaptedScene[] {
  const [first, second] = MOCK_CHARACTER_NAMES;
  return [
    {
      sceneTitle: "오프닝 — 첫 만남",
      narrativeBeat: "opening_hook",
      hookType: "opening_hook",
      charactersFeatured: [first, second],
      clips: [
        buildMockClip(0, "골목에서 마주치다", first),
        buildMockClip(1, "서로를 알아보다", second),
      ],
    },
    {
      sceneTitle: "위기 — 추격전",
      narrativeBeat: "escalation",
      hookType: "escalation",
      charactersFeatured: [first, second],
      clips: [
        buildMockClip(0, "뒤쫓기 시작", first),
        buildMockClip(1, "막다른 길", second),
      ],
    },
  ];
}
