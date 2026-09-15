/**
 * One-off dev seed script: writes a fully-populated webnovel-trailer project
 * straight into the LOCAL Firestore emulator, so the character sheet + video
 * generation workflow can be reviewed without clicking through every mock
 * button by hand.
 *
 * Writes its own Firestore client connected directly to the emulator —
 * intentionally does NOT reuse src/lib/firestore.ts, which only calls
 * connectFirestoreEmulator() in a browser (`typeof window !== 'undefined'`)
 * and would otherwise try to hit the real project from this Node script.
 *
 * Usage: npx tsx scripts/seed-mock-project.ts <ownerId>
 * (ownerId = the real MithrilUser id, e.g. from fetching /api/mithril/auth/session)
 */
import { initializeApp } from "firebase/app";
import {
  getFirestore,
  connectFirestoreEmulator,
  doc,
  setDoc,
  collection,
  Timestamp,
} from "firebase/firestore";

const MOCK_IMAGE_URL = "https://placehold.co/768x1024/1a1c23/e2ded8?text=Mock+Preview";
const MOCK_VIDEO_URL = "https://commondatastorage.googleapis.com/gtv-videos-bucket/sample/BigBuckBunny.mp4";
const MOCK_CHAPTER_TEXT = `여름은 골목 끝에서 도현과 마주쳤다. 두 사람은 서로를 알아보고 얼어붙었다.
그날 밤, 누군가 그들을 뒤쫓기 시작했다. 여름과 도현은 막다른 길에 몰렸다.`;

async function main() {
  const ownerId = process.argv[2];
  if (!ownerId) {
    console.error("Usage: npx tsx scripts/seed-mock-project.ts <ownerId>");
    process.exit(1);
  }

  const app = initializeApp({ projectId: "toonyz-mithril" }, "seed-script");
  const db = getFirestore(app);
  connectFirestoreEmulator(db, "localhost", 8080);

  const now = Timestamp.now();

  // 1. Project
  const projectRef = doc(collection(db, "projects"));
  const projectId = projectRef.id;
  await setDoc(projectRef, {
    name: "미쓰릴 목업 트레일러",
    projectType: "webnovel-trailer",
    ownerId,
    createdAt: now,
    updatedAt: now,
    currentStage: 8,
    finalVideoUrl: MOCK_VIDEO_URL,
  });

  // 2. ID converter — mirrors the mock branch in useGuidedIngest.ts
  await setDoc(doc(db, "projects", projectId, "idConverter", "data"), {
    fileName: "mock-sample.txt",
    glossary: [],
    chunks: [],
    currentStep: "completed",
    uploadType: "novel",
    generatedAt: now,
  });

  // 3. Chapter (converted text)
  await setDoc(doc(db, "projects", projectId, "chapter", "data"), {
    content: MOCK_CHAPTER_TEXT,
    filename: "mock-sample.txt",
    uploadType: "novel",
    uploadedAt: now,
  });

  // 4. Pipeline settings
  await setDoc(doc(db, "projects", projectId, "settings", "pipeline"), {
    targetDuration: "30s",
    aspectRatio: "16:9",
    videoProvider: "seedance",
    genreHint: "fantasy",
  });

  // 5. Character sheet settings
  await setDoc(doc(db, "projects", projectId, "characterSheet", "settings"), {
    styleKeyword: "2020 Japanese Anime Style, Pastel Color",
    characterBasePrompt: "An anime-style full-body illustration, Masterpiece, Best quality",
    genre: "fantasy",
    generatedAt: now,
  });

  // 6. Characters — mirrors the mock branch in MithrilContext's startCharacterSheetAnalysis
  const characters = [
    {
      name: "여름",
      role: "protagonist",
      isProtagonist: true,
      age: "20",
      gender: "female",
      traits: "determined, resourceful",
      appearance: "Mock preview appearance — no real analysis ran.",
      clothing: "Mock preview outfit.",
      personality: "Mock preview personality.",
      backgroundStory: "Mock preview background story.",
    },
    {
      name: "도현",
      role: "supporting",
      isProtagonist: false,
      age: "20",
      gender: "male",
      traits: "determined, resourceful",
      appearance: "Mock preview appearance — no real analysis ran.",
      clothing: "Mock preview outfit.",
      personality: "Mock preview personality.",
      backgroundStory: "Mock preview background story.",
    },
  ];
  const charactersCol = collection(db, "projects", projectId, "characterSheet", "settings", "characters");
  for (const char of characters) {
    const ref = doc(charactersCol);
    await setDoc(ref, {
      ...char,
      profileImageRef: MOCK_IMAGE_URL,
      profileImagePrompt: "Mock profile prompt",
      masterSheetImageRef: MOCK_IMAGE_URL,
      masterSheetImagePrompt: "Mock master sheet prompt",
      imageRef: MOCK_IMAGE_URL,
      imagePrompt: "Mock master sheet prompt",
      identitySheetSource: "local",
    });
  }

  // 7. Video-gen clips (webnovel-trailer stage 8) — two scenes, two clips each,
  // matching buildMockAdaptedScenes; all pre-completed with mock media.
  const clips = [
    { sceneIndex: 0, clipIndex: 0, sceneTitle: "오프닝 — 첫 만남", prompt: "골목에서 마주치다 — 여름이 놀란 얼굴로 도현을 바라본다." },
    { sceneIndex: 0, clipIndex: 1, sceneTitle: "오프닝 — 첫 만남", prompt: "서로를 알아보다 — 도현이 천천히 다가온다." },
    { sceneIndex: 1, clipIndex: 0, sceneTitle: "위기 — 추격전", prompt: "뒤쫓기 시작 — 여름이 골목을 따라 달린다." },
    { sceneIndex: 1, clipIndex: 1, sceneTitle: "위기 — 추격전", prompt: "막다른 길 — 도현이 막다른 벽 앞에 멈춰 선다." },
  ];
  const clipsCol = collection(db, "projects", projectId, "webnovelTrailer", "data", "clips");
  for (const clip of clips) {
    const ref = doc(clipsCol);
    await setDoc(ref, {
      sceneIndex: clip.sceneIndex,
      clipIndex: clip.clipIndex,
      sceneTitle: clip.sceneTitle,
      videoPrompt: clip.prompt,
      length: "5",
      imageUrl: MOCK_IMAGE_URL,
      imageUrlA: MOCK_IMAGE_URL,
      videoPromptA: clip.prompt,
      selectedVariant: "A",
      videoRefA: MOCK_VIDEO_URL,
      statusA: "completed",
      providerId: "seedance",
    });
  }

  console.log(`Seed complete. Project ID: ${projectId}`);
  console.log(`Open: http://localhost:3000/mithril?project=${projectId}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
