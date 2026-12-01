import { s3Client } from '@/utils/s3';
import { PutObjectCommand } from '@aws-sdk/client-s3';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';
/**
 * P4b-L2 (Phase 0, P0-4c): the speech service's voice IDs are letters and digits. Anything else is refused before any
 * call, so a request's voice ID can never steer the server's key to another path of the service (an encoded `..` stays
 * a dot segment, so encoding alone is not enough).
 */
const VOICE_ID = /^[A-Za-z0-9]{1,64}$/;

export interface TtsResult {
  s3FileName: string;
  audioUrl: string;
  durationSeconds: number;
}

/**
 * The key a clip's speech file is written to (videos bucket). P0-4b: `/api/audio/export-with-audio` checks this exact
 * key before anything is synthesized, written or read.
 */
export function ttsAudioKey(projectId: string, sceneIndex: number, clipIndex: number): string {
  return `projects/${projectId}/audio/s${sceneIndex}_c${clipIndex}.mp3`;
}

/**
 * Synthesize dialogue text to MP3 via ElevenLabs TTS and upload to S3.
 * Returns the S3 file name and a CloudFront URL.
 *
 * @param text        - Dialogue text to synthesize
 * @param voiceId     - ElevenLabs voice ID
 * @param projectId   - Project ID (used as S3 path prefix)
 * @param sceneIndex  - Scene index (used in S3 key)
 * @param clipIndex   - Clip index (used in S3 key)
 * @param apiKey      - ElevenLabs API key (falls back to ELEVENLABS_API_KEY env var)
 */
export async function synthesizeDialogue(
  text: string,
  voiceId: string,
  projectId: string,
  sceneIndex: number,
  clipIndex: number,
  apiKey?: string
): Promise<TtsResult> {
  if (typeof voiceId !== 'string' || !VOICE_ID.test(voiceId)) {
    throw new Error('The voice ID is malformed');
  }
  const key = apiKey ?? process.env.ELEVENLABS_API_KEY;
  if (!key) {
    throw new Error('No ElevenLabs API key available for TTS synthesis');
  }

  const ttsRes = await fetch(
    `https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(voiceId)}`,
    {
      method: 'POST',
      headers: {
        'xi-api-key': key,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        text,
        model_id: 'eleven_multilingual_v2',
      }),
    }
  );

  if (!ttsRes.ok) {
    const errText = await ttsRes.text();
    throw new Error(`ElevenLabs TTS error ${ttsRes.status}: ${errText}`);
  }

  const audioBuffer = Buffer.from(await ttsRes.arrayBuffer());
  const s3FileName = ttsAudioKey(projectId, sceneIndex, clipIndex);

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
