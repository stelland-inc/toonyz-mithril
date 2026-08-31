/**
 * Extends an already-seeded mock project (see seed-mock-project.ts) with:
 *  - bgSheet settings + 2 backgrounds x 8 angles
 *  - propDesigner settings + 3 item ("object" category) props
 *  - webnovelTrailer clips (video generator), rewritten with the correct
 *    `${sceneIndex}_${clipIndex}` doc-id convention and all 4 A/B/C/D
 *    directing variants marked completed (not just variant A).
 *
 * Usage: npx tsx scripts/seed-mock-bg-props-video.ts <projectId>
 */
import { initializeApp } from "firebase/app";
import {
  getFirestore,
  connectFirestoreEmulator,
  doc,
  setDoc,
  deleteDoc,
  collection,
  getDocs,
  Timestamp,
} from "firebase/firestore";

const MOCK_IMAGE_URL = "https://placehold.co/768x1024/1a1c23/e2ded8?text=Mock+Preview";

// Distinct sample clips per scene (matching VideoTimeline/mockClips.ts) so the
// timeline doesn't show the same single video repeated for every clip.
const TEST_VIDEOS_BASE = "https://test-videos.co.uk/vids";
const MOCK_VIDEO_URLS = [
  `${TEST_VIDEOS_BASE}/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/sintel/mp4/h264/360/Sintel_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/jellyfish/mp4/h264/360/Jellyfish_360_10s_1MB.mp4`,
  "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
];

const BACKGROUND_ANGLES = [
  "Front View",
  "Side View (Left)",
  "Side View (Right)",
  "Rear View",
  "Low Angle",
  "High Angle",
  "Wide Shot",
  "Close-up Detail",
] as const;

async function main() {
  const projectId = process.argv[2];
  if (!projectId) {
    console.error("Usage: npx tsx scripts/seed-mock-bg-props-video.ts <projectId>");
    process.exit(1);
  }

  const app = initializeApp({ projectId: "toonyz-mithril" }, "seed-bg-props-video");
  const db = getFirestore(app);
  connectFirestoreEmulator(db, "localhost", 8080);

  const now = Timestamp.now();

  // ── Background sheet ──
  await setDoc(doc(db, "projects", projectId, "bgSheet", "settings"), {
    styleKeyword: "2D Anime, High Quality, Cinematic Lighting",
    backgroundBasePrompt: "A detailed background illustration, Masterpiece, Best quality",
    generatedAt: now,
  });

  const backgrounds = [
    { name: "골목길", description: "좁고 어두운 도심 골목길, 젖은 아스팔트에 네온사인이 반사된다." },
    { name: "막다른 길", description: "높은 벽으로 둘러싸인 막다른 골목, 긴장감이 감도는 좁은 공간." },
  ];
  const backgroundsCol = collection(db, "projects", projectId, "bgSheet", "settings", "backgrounds");
  for (const bg of backgrounds) {
    const ref = doc(backgroundsCol);
    await setDoc(ref, {
      name: bg.name,
      description: bg.description,
      angles: BACKGROUND_ANGLES.map((angle) => ({
        angle,
        imageRef: MOCK_IMAGE_URL,
        prompt: `${bg.description} — ${angle}`,
      })),
    });
  }

  // ── Prop designer: item ("object" category) props ──
  await setDoc(doc(db, "projects", projectId, "propDesigner", "settings"), {
    styleKeyword: "anime 2d style",
    propBasePrompt: "An anime-style object illustration, Masterpiece, Best quality",
    genre: "fantasy",
    generatedAt: now,
  });

  const items = [
    { name: "낡은 열쇠", description: "녹슨 황동 열쇠, 오래된 자물쇠에 맞는 골동품.", descriptionKo: "녹슨 황동 열쇠, 오래된 자물쇠에 맞는 골동품." },
    { name: "가로등", description: "깜빡이는 노란 불빛의 낡은 철제 가로등.", descriptionKo: "깜빡이는 노란 불빛의 낡은 철제 가로등." },
    { name: "낡은 지도", description: "손으로 그린 낡은 종이 지도, 모서리가 타 있다.", descriptionKo: "손으로 그린 낡은 종이 지도, 모서리가 타 있다." },
  ];
  const propsCol = collection(db, "projects", projectId, "propDesigner", "settings", "props");
  for (const item of items) {
    const ref = doc(propsCol);
    await setDoc(ref, {
      name: item.name,
      category: "object",
      description: item.description,
      descriptionKo: item.descriptionKo,
      csvDescription: null,
      appearingClips: [],
      contextPrompts: [],
      designSheetPrompt: `${item.description}, anime 2d style, object design sheet`,
      designSheetImageRef: MOCK_IMAGE_URL,
      referenceImageRef: "",
      pushedToAssets: true,
    });
  }

  // ── Video generator (webnovelTrailer clips): rewrite with correct doc ids
  //    and all 4 directing variants completed ──
  const clipsCol = collection(db, "projects", projectId, "webnovelTrailer", "data", "clips");
  const existing = await getDocs(clipsCol);
  for (const d of existing.docs) {
    await deleteDoc(d.ref);
  }

  const clips = [
    { sceneIndex: 0, clipIndex: 0, sceneTitle: "오프닝 — 첫 만남", prompt: "골목에서 마주치다 — 여름이 놀란 얼굴로 도현을 바라본다." },
    { sceneIndex: 0, clipIndex: 1, sceneTitle: "오프닝 — 첫 만남", prompt: "서로를 알아보다 — 도현이 천천히 다가온다." },
    { sceneIndex: 1, clipIndex: 0, sceneTitle: "위기 — 추격전", prompt: "뒤쫓기 시작 — 여름이 골목을 따라 달린다." },
    { sceneIndex: 1, clipIndex: 1, sceneTitle: "위기 — 추격전", prompt: "막다른 길 — 도현이 막다른 벽 앞에 멈춰 선다." },
  ];

  const VARIANTS = ["A", "B", "C", "D"] as const;
  for (const [clipOrder, clip] of clips.entries()) {
    const clipId = `${clip.sceneIndex}_${clip.clipIndex}`;
    const clipVideoUrl = MOCK_VIDEO_URLS[clipOrder % MOCK_VIDEO_URLS.length];
    const ref = doc(clipsCol, clipId);
    const data: Record<string, unknown> = {
      clipIndex: clip.clipIndex,
      sceneIndex: clip.sceneIndex,
      sceneTitle: clip.sceneTitle,
      videoPrompt: clip.prompt,
      length: "5",
      videoApi: "seedance",
      partIndex: 0,
      imageUrl: MOCK_IMAGE_URL,
      selectedVariant: "A",
      attentionDevice: "Device",
      attentionAction: "Action",
      attentionExpression: "Expression",
      attentionMood: "Mood",
      providerId: "seedance",
    };
    for (const v of VARIANTS) {
      data[`imageUrl${v}`] = MOCK_IMAGE_URL;
      data[`imagePrompt${v}`] = clip.prompt;
      data[`videoPrompt${v}`] = clip.prompt;
      data[`videoRef${v}`] = clipVideoUrl;
      data[`status${v}`] = "completed";
    }
    await setDoc(ref, data);
  }

  console.log(`Seed complete for project ${projectId}: bgSheet (2x8), propDesigner items (3), webnovelTrailer clips (4x4 variants).`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
