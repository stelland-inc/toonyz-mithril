/**
 * Fixes the mock video-gen clips seeded by seed-mock-bg-props-video.ts: they
 * all used the same single BigBuckBunny URL, so every clip in the video
 * timeline played identical footage. Reassigns a distinct sample video per
 * clip (same rotation used by VideoTimeline/mockClips.ts), ordered by
 * sceneIndex/clipIndex so the assignment is stable.
 *
 * Usage: npx tsx scripts/fix-mock-clip-video-variety.ts <projectId> [projectId...]
 */
import { initializeApp } from "firebase/app";
import { getFirestore, connectFirestoreEmulator, collection, getDocs, setDoc } from "firebase/firestore";

const TEST_VIDEOS_BASE = "https://test-videos.co.uk/vids";
const MOCK_VIDEO_URLS = [
  `${TEST_VIDEOS_BASE}/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/sintel/mp4/h264/360/Sintel_360_10s_1MB.mp4`,
  `${TEST_VIDEOS_BASE}/jellyfish/mp4/h264/360/Jellyfish_360_10s_1MB.mp4`,
  "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
];
const VARIANTS = ["A", "B", "C", "D"] as const;

async function main() {
  const projectIds = process.argv.slice(2);
  if (projectIds.length === 0) {
    console.error("Usage: npx tsx scripts/fix-mock-clip-video-variety.ts <projectId> [projectId...]");
    process.exit(1);
  }

  const app = initializeApp({ projectId: "toonyz-mithril" }, "fix-clip-video-variety");
  const db = getFirestore(app);
  connectFirestoreEmulator(db, "localhost", 8080);

  for (const projectId of projectIds) {
    const clipsCol = collection(db, "projects", projectId, "webnovelTrailer", "data", "clips");
    const snapshot = await getDocs(clipsCol);
    const docs = snapshot.docs
      .map((d) => ({ ref: d.ref, data: d.data() }))
      .sort((a, b) => {
        const sceneDiff = (a.data.sceneIndex ?? 0) - (b.data.sceneIndex ?? 0);
        if (sceneDiff !== 0) return sceneDiff;
        return (a.data.clipIndex ?? 0) - (b.data.clipIndex ?? 0);
      });

    for (const [i, { ref }] of docs.entries()) {
      const videoUrl = MOCK_VIDEO_URLS[i % MOCK_VIDEO_URLS.length];
      const update: Record<string, unknown> = {};
      for (const v of VARIANTS) update[`videoRef${v}`] = videoUrl;
      await setDoc(ref, update, { merge: true });
    }
    console.log(`Reassigned distinct sample video to ${docs.length} clip(s) in project ${projectId}`);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
