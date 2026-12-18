import { PutObjectCommand } from "@aws-sdk/client-s3";
import { randomUUID } from "crypto";
import { s3Client } from "@/utils/s3";

/**
 * If the given URL is a data URL (from a browser file upload), upload the image
 * to S3 and return the CDN URL. Otherwise return the URL unchanged.
 * This prevents Firestore from rejecting large field values (limit ~1 MB).
 */
export async function resolveImageUrl(dataOrUrl: string, s3Prefix: string): Promise<string> {
  if (!dataOrUrl.startsWith("data:")) return dataOrUrl;

  const [header, base64] = dataOrUrl.split(",", 2);
  const mimeMatch = header.match(/data:([^;]+)/);
  const mimeType = mimeMatch ? mimeMatch[1] : "image/jpeg";
  const ext = mimeType.split("/")[1] ?? "jpg";

  const buffer = Buffer.from(base64, "base64");
  const s3Key = `${s3Prefix}/${randomUUID()}.${ext}`;

  await s3Client.send(
    new PutObjectCommand({
      Bucket: process.env.NEXT_PUBLIC_AWS_BUCKET_NAME || "",
      Key: s3Key,
      Body: buffer,
      ContentType: mimeType,
    })
  );

  return `https://${process.env.NEXT_PUBLIC_PICTURES_S3 || ""}/${s3Key}`;
}
