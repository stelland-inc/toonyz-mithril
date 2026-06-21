import { s3Client } from '@/utils/s3';
import { PutObjectCommand } from '@aws-sdk/client-s3';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';

export interface TtsResult {
  s3FileName: string;
  audioUrl: string;
  durationSeconds: number;
}

/**
 * Synthesize dialogue text to MP3 via OpenAI TTS and upload to S3.
 * Returns the S3 file name and a CloudFront URL.
 *
 * @param text        - Dialogue text to synthesize
 * @param voiceId     - OpenAI voice ID (alloy, echo, fable, onyx, nova, shimmer)
 * @param projectId   - Project ID (used as S3 path prefix)
 * @param sceneIndex  - Scene index (used in S3 key)
 * @param clipIndex   - Clip index (used in S3 key)
 * @param apiKey      - OpenAI API key (falls back to SORA_API_KEY env var)
 */
export async function synthesizeDialogue(
  text: string,
  voiceId: string,
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  apiKey?: string
): Promise<TtsResult> {
  const key = apiKey ?? process.env.SORA_API_KEY;
  if (!key) {
    throw new Error('No OpenAI API key available for TTS synthesis');
  }

  const ttsRes = await fetch('https://api.openai.com/v1/audio/speech', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${key}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model: 'tts-1',
      input: text,
      voice: voiceId,
    }),
  });

  if (!ttsRes.ok) {
    const errText = await ttsRes.text();
    throw new Error(`OpenAI TTS error ${ttsRes.status}: ${errText}`);
  }

  const audioBuffer = Buffer.from(await ttsRes.arrayBuffer());
  const s3FileName = `projects/${projectId}/audio/s${sceneIndex}_c${clipIndex}.mp3`;

  await s3Client.send(
    new PutObjectCommand({
      Bucket: VIDEOS_BUCKET_NAME,
      Key: s3FileName,
      Body: audioBuffer,
      ContentType: 'audio/mpeg',
    })
  );

  const videosCdn = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? '';
  const audioUrl = `https://${videosCdn}/${s3FileName}`;

  return { s3FileName, audioUrl, durationSeconds: 0 };
}
