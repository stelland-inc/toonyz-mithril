import { saveBgSheetSettings, saveBackground } from "../services/firestore/bgSheet";
import { savePropDesignerSettings, saveProp } from "../services/firestore/propDesigner";
import {
  savePartMeta,
  savePartScene,
  savePartClip,
  saveStoryboardMeta,
  saveScene,
  saveClip,
} from "../services/firestore/storyboard";
import { saveImageGenMeta, saveImageGenFrames } from "../services/firestore/imageGen";
import {
  saveWebnovelTrailerMeta,
  saveWebnovelTrailerClip,
  updateWebnovelTrailerClipStatus,
} from "../services/firestore/webnovelTrailer";
import { updateProject } from "../services/firestore/projects";
import { BACKGROUND_ANGLES, type SaveClipInput, type SaveImageGenFrameInput } from "../services/firestore/types";
import { isMockPipelineEnabled, getMockImageUrl } from "./mockPipeline";

const TEST_VIDEOS_BASE = "https://test-videos.co.uk/vids";
const MOCK_VIDEO_URLS = [
  `${TEST_VIDEOS_BASE}/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/sintel/mp4/h264/360/Sintel_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/jellyfish/mp4/h264/360/Jellyfish_360_10s_1MB.mp4`,
  "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
];

const MOCK_BACKGROUNDS = [
  { name: "골목길", description: "좁고 어두운 도심 골목길, 젖은 아스팔트에 네온사인이 반사된다." },
  { name: "막다른 길", description: "높은 벽으로 둘러싸인 막다른 골목, 긴장감이 감도는 좁은 공간." },
];

const MOCK_PROPS = [
  { name: "낡은 열쇠", description: "녹슨 황동 열쇠, 오래된 자물쇠에 맞는 골동품." },
  { name: "가로등", description: "깜빡이는 노란 불빛의 낡은 철제 가로등." },
  { name: "낡은 지도", description: "손으로 그린 낡은 종이 지도, 모서리가 타 있다." },
];

const MOCK_SCENES = [
  {
    sceneTitle: "오프닝 — 첫 만남",
    clips: ["골목에서 마주치다 — 여름이 놀란 얼굴로 도현을 바라본다.", "서로를 알아보다 — 도현이 천천히 다가온다."],
  },
  {
    sceneTitle: "위기 — 추격전",
    clips: ["뒤쫓기 시작 — 여름이 골목을 따라 달린다.", "막다른 길 — 도현이 막다른 벽 앞에 멈춰 선다."],
  },
];

const PART_INDEX = 0;

/**
 * Dev-only: fills a freshly created guided project with fixture data for every
 * stage past character design (storyboard, props, backgrounds, image frames,
 * video clips) so the stepper is immediately explorable instead of needing a
 * manual "generate" click through each stage. Mirrors the fixture shapes
 * already proven by scripts/seed-mock-project.ts and
 * scripts/seed-mock-bg-props-video.ts, run in-app instead of via CLI, and
 * written through the same save functions the real flow uses.
 *
 * No-op outside NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE=true (see mockPipeline.ts) —
 * never touches a real project.
 */
export async function seedMockLaterStages(projectId: string): Promise<void> {
  if (!isMockPipelineEnabled()) return;

  // ── Backgrounds ────────────────────────────────────────────────────────
  await saveBgSheetSettings(projectId, {
    styleKeyword: "2D Anime, High Quality, Cinematic Lighting",
    backgroundBasePrompt: "A detailed background illustration, Masterpiece, Best quality",
  });
  const backgroundIds = await Promise.all(
    MOCK_BACKGROUNDS.map((bg, bgIdx) =>
      saveBackground(projectId, {
        name: bg.name,
        description: bg.description,
        angles: BACKGROUND_ANGLES.map((angle, angleIdx) => ({
          angle,
          imageRef: getMockImageUrl(bgIdx + angleIdx),
          prompt: `${bg.description} — ${angle}`,
        })),
      })
    )
  );

  // ── Props ──────────────────────────────────────────────────────────────
  await savePropDesignerSettings(projectId, {
    styleKeyword: "anime 2d style",
    propBasePrompt: "An anime-style object illustration, Masterpiece, Best quality",
    genre: "fantasy",
  });
  await Promise.all(
    MOCK_PROPS.map((item, itemIdx) =>
      saveProp(projectId, {
        name: item.name,
        category: "object",
        description: item.description,
        descriptionKo: item.description,
        appearingClips: [],
        designSheetPrompt: `${item.description}, anime 2d style, object design sheet`,
        designSheetImageRef: getMockImageUrl(itemIdx),
      })
    )
  );

  // ── Storyboard (part 0, dual-written to the flat legacy path too — some
  //    ImageGen variants fall back to the flat path via getStageResult(4)) ──
  await savePartMeta(projectId, PART_INDEX, { genre: "fantasy" });
  await saveStoryboardMeta(projectId, "16:9", undefined, undefined, "fantasy");

  const frameInputs: { id: string; input: SaveImageGenFrameInput }[] = [];
  let shotGroup = 1;
  let bgCursor = 0;

  for (const [sceneIndex, scene] of MOCK_SCENES.entries()) {
    await Promise.all([
      savePartScene(projectId, PART_INDEX, sceneIndex, { sceneTitle: scene.sceneTitle }),
      saveScene(projectId, sceneIndex, { sceneTitle: scene.sceneTitle }),
    ]);

    for (const [clipIndex, action] of scene.clips.entries()) {
      const bgIndex = bgCursor % backgroundIds.length;
      bgCursor++;
      const backgroundId = backgroundIds[bgIndex];
      const imagePrompt = `${action}, anime style`;

      const clipInput: SaveClipInput = {
        story: action,
        imagePrompt,
        imagePromptA: imagePrompt,
        videoPrompt: action,
        soraVideoPrompt: action,
        veoVideoPrompt: action,
        backgroundPrompt: MOCK_BACKGROUNDS[bgIndex].description,
        backgroundId,
        backgroundIdA: backgroundId,
        dialogue: "",
        dialogueEn: "",
        sfx: "",
        sfxEn: "",
        bgm: "",
        bgmEn: "",
        length: "5",
        accumulatedTime: "0:05",
      };

      await Promise.all([
        savePartClip(projectId, PART_INDEX, sceneIndex, clipIndex, clipInput),
        saveClip(projectId, sceneIndex, clipIndex, clipInput),
      ]);

      const frameNumber = `${String(sceneIndex + 1).padStart(2, "0")}${String(clipIndex + 1).padStart(2, "0")}`;
      frameInputs.push({
        id: `${sceneIndex}_${clipIndex}_A`,
        input: {
          sceneIndex,
          clipIndex,
          partIndex: PART_INDEX,
          frameLabel: `${shotGroup}A`,
          frameNumber: `${frameNumber}A`,
          shotGroup,
          prompt: imagePrompt,
          story: action,
          backgroundId,
          refFrame: "",
          imageRef: getMockImageUrl(sceneIndex * 2 + clipIndex),
          status: "completed",
        },
      });
      shotGroup++;
    }
  }

  // ── Image generation frames ───────────────────────────────────────────
  await saveImageGenMeta(projectId, "2D Anime, High Quality, Cinematic Lighting", "16:9", undefined, "storyboard");
  await saveImageGenFrames(projectId, frameInputs);

  // ── Video clips ────────────────────────────────────────────────────────
  await saveWebnovelTrailerMeta(projectId, "16:9", "seedance");
  let clipOrder = 0;
  for (const [sceneIndex, scene] of MOCK_SCENES.entries()) {
    for (const [clipIndex, action] of scene.clips.entries()) {
      const clipId = `${sceneIndex}_${clipIndex}`;
      const videoUrl = MOCK_VIDEO_URLS[clipOrder % MOCK_VIDEO_URLS.length];
      const clipImage = getMockImageUrl(clipOrder);
      clipOrder++;

      await saveWebnovelTrailerClip(projectId, clipId, {
        clipIndex,
        sceneIndex,
        sceneTitle: scene.sceneTitle,
        videoPrompt: action,
        length: "5",
        videoApi: "seedance",
        imageUrl: clipImage,
        imageUrlA: clipImage,
        imageUrlB: getMockImageUrl(clipOrder + 1),
        imageUrlC: getMockImageUrl(clipOrder + 2),
        imageUrlD: getMockImageUrl(clipOrder + 3),
        selectedVariant: "A",
        shotGroup: clipOrder,
        partIndex: PART_INDEX,
        imagePromptA: `${action}, anime style`,
        videoPromptA: action,
        attentionDevice: "Device",
        attentionAction: "Action",
        attentionExpression: "Expression",
        attentionMood: "Mood",
      });
      await updateWebnovelTrailerClipStatus(projectId, clipId, {
        videoRef: videoUrl,
        status: "completed",
        videoRefA: videoUrl,
        videoRefB: videoUrl,
        videoRefC: videoUrl,
        videoRefD: videoUrl,
        statusA: "completed",
        statusB: "completed",
        statusC: "completed",
        statusD: "completed",
      });
    }
  }

  // ── Unlock the stepper straight through to video-gen ─────────────────
  await updateProject(projectId, { currentStage: 8 });
}
