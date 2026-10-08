import JSZip from "jszip";
import { saveAs } from "file-saver";

/** The slice of an image frame the zip needs. Both image generators' frames satisfy it. */
export interface ZipFrame {
  partIndex?: number;
  sceneIndex: number;
  clipIndex: number;
  frameLabel: string;
  imageUrl: string | null;
  imageBase64?: string | null;
  /** A remix / drawing edit that replaced the image; wins over the original when present. */
  editedImageUrl?: string | null;
  remixImageUrl?: string | null;
}

const pad = (n: number, width = 2) => String(n + 1).padStart(width, "0");

/** The image the director currently sees for a frame (an edit or remix wins over the original). */
export function currentFrameImage(frame: ZipFrame): { url: string | null; base64: string | null } {
  const url = frame.editedImageUrl || frame.remixImageUrl || frame.imageUrl;
  return { url: url || null, base64: url ? null : frame.imageBase64 || null };
}

/** `P1_S02_C03_2A.png` — sorts in story order and says where the frame belongs. */
export function frameZipName(frame: ZipFrame, extension = "png"): string {
  const label = (frame.frameLabel || "frame").replace(/[^A-Za-z0-9가-힣_-]/g, "");
  return `P${(frame.partIndex ?? 0) + 1}_S${pad(frame.sceneIndex)}_C${pad(frame.clipIndex)}_${label}.${extension}`;
}

const safeName = (value: string) => value.replace(/[\\/:*?"<>|]+/g, "").trim() || "frames";

async function fetchImage(url: string): Promise<{ data: Blob; extension: string } | null> {
  try {
    const res = await fetch(`/api/image-proxy?url=${encodeURIComponent(url)}`);
    if (!res.ok) return null;
    const { base64, contentType } = (await res.json()) as { base64?: string; contentType?: string };
    if (!base64) return null;
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    const type = contentType || "image/png";
    const extension = type.includes("jpeg") || type.includes("jpg") ? "jpg" : type.includes("webp") ? "webp" : "png";
    return { data: new Blob([bytes], { type }), extension };
  } catch {
    return null;
  }
}

export interface FrameZipResult {
  added: number;
  skipped: number;
}

/** Downloads every frame that has an image as one zip. Frames without an image are skipped, not an error. */
export async function downloadFramesZip(frames: ZipFrame[], projectName: string): Promise<FrameZipResult> {
  const zip = new JSZip();
  const ordered = [...frames].sort(
    (a, b) =>
      (a.partIndex ?? 0) - (b.partIndex ?? 0) ||
      a.sceneIndex - b.sceneIndex ||
      a.clipIndex - b.clipIndex ||
      a.frameLabel.localeCompare(b.frameLabel, undefined, { numeric: true })
  );

  let added = 0;
  let skipped = 0;
  // A handful at a time: a hundred frames at once would hammer the image proxy.
  const BATCH = 6;
  for (let i = 0; i < ordered.length; i += BATCH) {
    await Promise.all(
      ordered.slice(i, i + BATCH).map(async (frame) => {
        const { url, base64 } = currentFrameImage(frame);
        if (url) {
          const image = await fetchImage(url);
          if (!image) {
            skipped += 1;
            return;
          }
          zip.file(frameZipName(frame, image.extension), image.data);
          added += 1;
        } else if (base64) {
          zip.file(frameZipName(frame), base64.replace(/^data:image\/\w+;base64,/, ""), { base64: true });
          added += 1;
        } else {
          skipped += 1;
        }
      })
    );
  }

  if (added > 0) {
    const content = await zip.generateAsync({ type: "blob" });
    saveAs(content, `${safeName(projectName)}_images.zip`);
  }
  return { added, skipped };
}
